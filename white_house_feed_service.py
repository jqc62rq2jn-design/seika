from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable
from typing import Any

from feed_health import FeedHealthSnapshot, coerce_feed_health_snapshot
from feed_service_supervisor import RecoveringFeedServiceMixin
from white_house_feed import (
    JsonStateStore,
    MonitorConfig,
    WhiteHouseClient,
    WhiteHouseFeedMonitor,
)
from white_house_feed_lock import WhiteHouseFeedMonitorLock


class WhiteHouseFeedService(RecoveringFeedServiceMixin):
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
        self.monitor: WhiteHouseFeedMonitor | None = None
        self.state_store: JsonStateStore | None = None
        self.monitor_lock: WhiteHouseFeedMonitorLock | None = None
        self.last_error = ""
        self.last_error_at: dt.datetime | None = None
        self._health_targets: tuple[str, ...] = ()
        self._init_monitor_supervision("white_house_feed")

    async def start(self) -> None:
        if not self.enabled:
            self.logger.info("[white_house_feed] disabled by WHITE_HOUSE_FEED_ENABLED=0")
            return
        if self.started:
            return
        self._begin_monitor_supervision()

        try:
            config = MonitorConfig.from_env()
            self._health_targets = tuple(
                value for value in (getattr(config, "feed_url", None),) if value
            )
            self.monitor_lock = WhiteHouseFeedMonitorLock(config.lock_path)
            self.monitor_lock.acquire()
            self.state_store = JsonStateStore(config.state_path, config.max_notified_ids)
            white_house = WhiteHouseClient(
                timeout_seconds=config.request_timeout_seconds,
                challenge_cooldown_seconds=config.challenge_cooldown_seconds,
            )
            self.monitor = WhiteHouseFeedMonitor(
                self.discord_client,
                config,
                white_house,
                self.state_store,
                notify_allowed_resolver=self.notify_allowed_resolver,
            )
            await self.monitor.start_once()
            self._register_monitor_task()
            self.started = True
            self.last_error = ""
            self.logger.info(
                "[white_house_feed] monitor started feed=%s interval=%ss",
                config.feed_url,
                config.interval_seconds,
            )
        except (Exception, SystemExit) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_error_at = dt.datetime.now(dt.timezone.utc)
            self.logger.exception("[white_house_feed] failed to start")
            await self.stop()
            raise

    async def stop(self) -> None:
        await self._stop_monitor_supervision()
        monitor = self.monitor
        self.monitor = None
        if monitor is not None:
            try:
                await monitor.stop()
            except Exception:
                self.logger.exception("[white_house_feed] monitor stop failed")

        if self.state_store is not None:
            try:
                self.state_store.save(force=True)
            except Exception:
                self.logger.exception("[white_house_feed] state save failed")
            self.state_store = None

        lock = self.monitor_lock
        self.monitor_lock = None
        if lock is not None:
            try:
                lock.release()
            except Exception:
                self.logger.exception("[white_house_feed] lock release failed")

        self.started = False

    def last_status_error(self) -> str:
        return self.last_error

    def health_snapshot(self) -> FeedHealthSnapshot:
        return coerce_feed_health_snapshot("white_house_feed", self)

    def _register_monitor_task(self) -> None:
        super()._register_monitor_task()

    def _handle_monitor_task_exit(self, task: asyncio.Task) -> None:
        super()._handle_monitor_task_exit(task)
