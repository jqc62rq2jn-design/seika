from __future__ import annotations

import importlib
import logging
from typing import Any

from pixiv_feed_lock import PixivFeedMonitorLock


class PixivFeedService:
    def __init__(self, *, discord_client: Any, enabled: bool) -> None:
        self.logger = logging.getLogger(__name__)
        self.discord_client = discord_client
        self.enabled = enabled
        self.started = False
        self.monitor: Any = None
        self.state_store: Any = None
        self.monitor_lock: PixivFeedMonitorLock | None = None
        self.api_client: Any = None

    async def start(self) -> None:
        if not self.enabled:
            self.logger.info("[pixiv_feed] disabled by PIXIV_FEED_ENABLED=0")
            return
        if self.started:
            return

        try:
            pixiv_module = importlib.import_module("pixiv_feed")
            config = pixiv_module.MonitorConfig.from_env()
            self.monitor_lock = PixivFeedMonitorLock(config.lock_path)
            self.monitor_lock.acquire()
            self.state_store = pixiv_module.JsonStateStore(
                config.state_path,
                config.max_notified_ids,
            )
            self.api_client = pixiv_module.PixivApiClient(
                timeout_seconds=config.request_timeout_seconds,
                user_agent=config.user_agent,
                session_cookie=config.session_cookie,
            )
            self.monitor = pixiv_module.PixivFeedMonitor(
                self.discord_client,
                config,
                self.api_client,
                self.state_store,
            )
            await self.monitor.start_once()
            self.started = True
            self.logger.info(
                "[pixiv_feed] monitor started users=%s interval=%ss",
                ",".join(config.target_user_ids),
                config.interval_seconds,
            )
        except (Exception, SystemExit):
            self.logger.exception("[pixiv_feed] failed to start")
            await self.stop()
            raise

    async def stop(self) -> None:
        monitor = self.monitor
        self.monitor = None
        if monitor is not None:
            try:
                await monitor.stop()
            except Exception:
                self.logger.exception("[pixiv_feed] monitor stop failed")

        if self.state_store is not None:
            try:
                self.state_store.save(force=True)
            except Exception:
                self.logger.exception("[pixiv_feed] state save failed")
            self.state_store = None

        self.api_client = None

        lock = self.monitor_lock
        self.monitor_lock = None
        if lock is not None:
            try:
                lock.release()
            except Exception:
                self.logger.exception("[pixiv_feed] lock release failed")

        self.started = False
