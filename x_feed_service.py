from __future__ import annotations

import importlib
from typing import Any

from x_feed_lock import XFeedMonitorLock


class XFeedService:
    def __init__(self, *, discord_client: Any, enabled: bool) -> None:
        self.discord_client = discord_client
        self.enabled = enabled
        self.started = False
        self.monitor: Any = None
        self.state_store: Any = None
        self.playwright_manager: Any = None
        self.browser_context: Any = None
        self.monitor_lock: XFeedMonitorLock | None = None

    async def start(self) -> None:
        if not self.enabled:
            print("[x_feed] disabled by X_FEED_ENABLED=0")
            return
        if self.started:
            return

        try:
            x_feed_module = importlib.import_module("x_feed")
            config = x_feed_module.MonitorConfig.from_env()
            self.monitor_lock = XFeedMonitorLock(config.lock_path)
            self.monitor_lock.acquire()
            self.state_store = x_feed_module.JsonStateStore(
                config.state_path,
                config.max_notified_ids,
            )

            self.playwright_manager = x_feed_module.async_playwright()
            playwright = await self.playwright_manager.__aenter__()
            self.browser_context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(config.user_data_dir),
                headless=config.headless,
                viewport={"width": 1280, "height": 960},
                args=x_feed_module.build_browser_args(),
            )
            scraper = x_feed_module.XScraper(self.browser_context, config.navigation_timeout_ms)
            self.monitor = x_feed_module.XFeedMonitor(
                self.discord_client,
                config,
                scraper,
                self.state_store,
            )
            await self.monitor.start_once()
            self.started = True
            print(
                "[x_feed] monitor started "
                f"accounts={','.join(config.target_accounts)} "
                f"interval={config.interval_seconds}s"
            )
        except (Exception, SystemExit) as exc:
            print(f"[x_feed] failed to start: {exc}")
            await self.stop()
            raise

    async def stop(self) -> None:
        monitor = self.monitor
        self.monitor = None
        if monitor is not None:
            try:
                await monitor.stop()
            except Exception as exc:
                print(f"[x_feed] monitor stop failed: {exc}")

        if self.state_store is not None:
            try:
                self.state_store.save(force=True)
            except Exception as exc:
                print(f"[x_feed] state save failed: {exc}")
            self.state_store = None

        context = self.browser_context
        self.browser_context = None
        if context is not None:
            try:
                await context.close()
            except Exception as exc:
                print(f"[x_feed] browser close failed: {exc}")

        manager = self.playwright_manager
        self.playwright_manager = None
        if manager is not None:
            try:
                await manager.__aexit__(None, None, None)
            except Exception as exc:
                print(f"[x_feed] playwright shutdown failed: {exc}")

        lock = self.monitor_lock
        self.monitor_lock = None
        if lock is not None:
            try:
                lock.release()
            except Exception as exc:
                print(f"[x_feed] lock release failed: {exc}")

        self.started = False
