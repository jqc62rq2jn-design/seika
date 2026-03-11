from __future__ import annotations

import asyncio
import importlib
import datetime as dt
import logging
from collections.abc import Callable
from typing import Any

from x_feed_lock import XFeedMonitorLock
from feed_health import FeedHealthSnapshot, coerce_feed_health_snapshot


STOP_TIMEOUT_SECONDS = 20


class XFeedService:
    def __init__(
        self,
        *,
        discord_client: Any,
        enabled: bool,
        notify_allowed_resolver: Callable[[int], bool] | None = None,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self.discord_client = discord_client
        self.enabled = enabled
        self.notify_allowed_resolver = notify_allowed_resolver
        self.started = False
        self.monitor: Any = None
        self.state_store: Any = None
        self.playwright_manager: Any = None
        self.browser_context: Any = None
        self.monitor_lock: XFeedMonitorLock | None = None
        self.last_error = ""
        self.last_error_at: dt.datetime | None = None
        self._health_targets: tuple[str, ...] = ()

    async def start(self) -> None:
        if not self.enabled:
            self.logger.info("[x_feed] disabled by X_FEED_ENABLED=0")
            return
        if self.started:
            return

        try:
            x_feed_module = importlib.import_module("x_feed")
            config = x_feed_module.MonitorConfig.from_env()
            self._health_targets = tuple(getattr(config, "target_accounts", ()) or ())
            self.monitor_lock = XFeedMonitorLock(config.lock_path)
            self.monitor_lock.acquire()
            self.state_store = x_feed_module.JsonStateStore(
                config.state_path,
                config.max_notified_ids,
            )

            self.playwright_manager = x_feed_module.async_playwright()
            playwright = await self.playwright_manager.__aenter__()
            browser_args = x_feed_module.build_browser_args(
                disable_browser_sandbox=getattr(config, "disable_browser_sandbox", False)
            )
            self.browser_context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(config.user_data_dir),
                headless=config.headless,
                viewport={"width": 1280, "height": 960},
                args=browser_args,
            )
            scraper = x_feed_module.XScraper(
                self.browser_context,
                config.navigation_timeout_ms,
                login_username=getattr(config, "login_username", ""),
                login_password=getattr(config, "login_password", ""),
                login_email=getattr(config, "login_email", ""),
            )
            self.monitor = x_feed_module.XFeedMonitor(
                self.discord_client,
                config,
                scraper,
                self.state_store,
                notify_allowed_resolver=self.notify_allowed_resolver,
            )
            await self.monitor.start_once()
            self.started = True
            self.last_error = ""
            self.last_error_at = None
            self.logger.info(
                "[x_feed] monitor started accounts=%s interval=%ss browser_sandbox=%s",
                ",".join(config.target_accounts),
                config.interval_seconds,
                not getattr(config, "disable_browser_sandbox", False),
            )
        except (Exception, SystemExit) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_error_at = dt.datetime.now(dt.timezone.utc)
            self.logger.exception("[x_feed] failed to start")
            await self.stop()
            raise

    async def stop(self) -> None:
        monitor = self.monitor
        self.monitor = None
        if monitor is not None:
            try:
                await asyncio.wait_for(monitor.stop(), timeout=STOP_TIMEOUT_SECONDS)
            except TimeoutError:
                self.logger.warning(
                    "[x_feed] monitor stop timed out after %ss; continuing shutdown",
                    STOP_TIMEOUT_SECONDS,
                )
            except Exception:
                self.logger.exception("[x_feed] monitor stop failed")

        if self.state_store is not None:
            try:
                self.state_store.save(force=True)
            except Exception:
                self.logger.exception("[x_feed] state save failed")
            self.state_store = None

        context = self.browser_context
        self.browser_context = None
        if context is not None:
            try:
                await asyncio.wait_for(context.close(), timeout=STOP_TIMEOUT_SECONDS)
            except TimeoutError:
                self.logger.warning(
                    "[x_feed] browser close timed out after %ss; continuing shutdown",
                    STOP_TIMEOUT_SECONDS,
                )
            except Exception:
                self.logger.exception("[x_feed] browser close failed")

        manager = self.playwright_manager
        self.playwright_manager = None
        if manager is not None:
            try:
                await asyncio.wait_for(
                    manager.__aexit__(None, None, None),
                    timeout=STOP_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                self.logger.warning(
                    "[x_feed] playwright shutdown timed out after %ss; continuing shutdown",
                    STOP_TIMEOUT_SECONDS,
                )
            except Exception:
                self.logger.exception("[x_feed] playwright shutdown failed")

        lock = self.monitor_lock
        self.monitor_lock = None
        if lock is not None:
            try:
                lock.release()
            except Exception:
                self.logger.exception("[x_feed] lock release failed")

        self.started = False

    def last_status_error(self) -> str:
        errors: list[str] = []
        degraded_targets = self.degraded_targets_summary()
        if degraded_targets:
            errors.append(degraded_targets)
        monitor = self.monitor
        if monitor is not None and getattr(monitor, "last_loop_error", ""):
            errors.append(str(getattr(monitor, "last_loop_error", "") or ""))
        if self.last_error:
            errors.append(self.last_error)
        return " | ".join(dict.fromkeys(error for error in errors if error))

    def degraded_targets_summary(self) -> str:
        monitor = self.monitor
        if monitor is None:
            return ""
        degraded_targets_summary = getattr(monitor, "degraded_targets_summary", None)
        if not callable(degraded_targets_summary):
            return ""
        return str(degraded_targets_summary() or "")

    def loop_failure_count(self) -> int:
        monitor = self.monitor
        if monitor is None:
            return 0
        return int(getattr(monitor, "loop_failure_count", 0) or 0)

    def consecutive_loop_failures(self) -> int:
        monitor = self.monitor
        if monitor is None:
            return 0
        return int(getattr(monitor, "consecutive_loop_failures", 0) or 0)

    def health_snapshot(self) -> FeedHealthSnapshot:
        return coerce_feed_health_snapshot("x_feed", self)
