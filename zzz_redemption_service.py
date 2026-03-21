from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable
from typing import Any

from zzz_redemption import (
    HoyoverseRedeemer,
    JsonStateStore,
    MonitorConfig,
    RedditApiClient,
    RedditApiCodeSource,
    XSearchCodeSource,
    ZZZRedemptionMonitor,
    async_playwright,
    create_browser_context,
)
from x_feed_scraper import XScraper
from zzz_redemption_lock import ZZZRedemptionMonitorLock


STOP_TIMEOUT_SECONDS = 20


class ZZZRedemptionService:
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
        self.monitor: ZZZRedemptionMonitor | None = None
        self.state_store: JsonStateStore | None = None
        self.playwright_manager: Any = None
        self.browser_context: Any = None
        self.monitor_lock: ZZZRedemptionMonitorLock | None = None
        self.last_error = ""
        self.last_error_at: dt.datetime | None = None
        self._health_targets: tuple[str, ...] = ()

    async def start(self) -> None:
        if not self.enabled:
            self.logger.info("[zzz_redemption] disabled by ZZZ_REDEMPTION_ENABLED=0")
            return
        if self.started:
            return

        try:
            config = MonitorConfig.from_env()
            source_kind = str(getattr(config, "source_kind", "reddit_api") or "reddit_api").lower()
            if source_kind == "x_search":
                self._health_targets = tuple(config.x_search_queries)
            else:
                self._health_targets = (config.source_url,)
            self.monitor_lock = ZZZRedemptionMonitorLock(config.lock_path)
            self.monitor_lock.acquire()
            self.state_store = JsonStateStore(config.state_path)
            self.playwright_manager = async_playwright()
            playwright = await self.playwright_manager.__aenter__()
            self.browser_context = await create_browser_context(playwright, config)
            if source_kind == "x_search":
                x_scraper = XScraper(
                    self.browser_context,
                    config.navigation_timeout_ms,
                    login_username=config.x_login_username,
                    login_password=config.x_login_password,
                    login_email=config.x_login_email,
                )
                source = XSearchCodeSource(x_scraper, config)
            else:
                reddit_client = RedditApiClient(
                    client_id=config.reddit_client_id,
                    client_secret=config.reddit_client_secret,
                    user_agent=config.reddit_user_agent,
                    timeout_ms=config.navigation_timeout_ms,
                )
                source = RedditApiCodeSource(reddit_client, config)
            redeemer = HoyoverseRedeemer(
                self.browser_context,
                config.navigation_timeout_ms,
                login_email=config.login_email,
                login_password=config.login_password,
            )
            self.monitor = ZZZRedemptionMonitor(
                self.discord_client,
                config,
                source,
                redeemer,
                self.state_store,
                notify_allowed_resolver=self.notify_allowed_resolver,
            )
            await self.monitor.start_once()
            self.started = True
            self.last_error = ""
            self.last_error_at = None
            self.logger.info(
                "[zzz_redemption] monitor started source=%s interval=%ss",
                config.source_url,
                config.interval_seconds,
            )
        except (Exception, SystemExit) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_error_at = dt.datetime.now(dt.timezone.utc)
            self.logger.exception("[zzz_redemption] failed to start")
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
                    "[zzz_redemption] monitor stop timed out after %ss; continuing shutdown",
                    STOP_TIMEOUT_SECONDS,
                )
            except Exception:
                self.logger.exception("[zzz_redemption] monitor stop failed")

        if self.state_store is not None:
            try:
                self.state_store.save(force=True)
            except Exception:
                self.logger.exception("[zzz_redemption] state save failed")
            self.state_store = None

        context = self.browser_context
        self.browser_context = None
        if context is not None:
            try:
                await asyncio.wait_for(context.close(), timeout=STOP_TIMEOUT_SECONDS)
            except TimeoutError:
                self.logger.warning(
                    "[zzz_redemption] browser close timed out after %ss; continuing shutdown",
                    STOP_TIMEOUT_SECONDS,
                )
            except Exception:
                self.logger.exception("[zzz_redemption] browser close failed")

        manager = self.playwright_manager
        self.playwright_manager = None
        if manager is not None:
            try:
                await asyncio.wait_for(manager.__aexit__(None, None, None), timeout=STOP_TIMEOUT_SECONDS)
            except TimeoutError:
                self.logger.warning(
                    "[zzz_redemption] playwright shutdown timed out after %ss; continuing shutdown",
                    STOP_TIMEOUT_SECONDS,
                )
            except Exception:
                self.logger.exception("[zzz_redemption] playwright shutdown failed")

        lock = self.monitor_lock
        self.monitor_lock = None
        if lock is not None:
            try:
                lock.release()
            except Exception:
                self.logger.exception("[zzz_redemption] lock release failed")

        self.started = False

    def last_status_error(self) -> str:
        errors: list[str] = []
        monitor = self.monitor
        if monitor is not None and getattr(monitor, "last_loop_error", ""):
            errors.append(str(getattr(monitor, "last_loop_error", "") or ""))
        if monitor is not None and getattr(monitor, "last_error", ""):
            errors.append(str(getattr(monitor, "last_error", "") or ""))
        if self.last_error:
            errors.append(self.last_error)
        return " | ".join(dict.fromkeys(error for error in errors if error))
