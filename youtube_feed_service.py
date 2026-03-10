from __future__ import annotations

import asyncio
import logging
from typing import Any

from youtube_feed import JsonStateStore, MonitorConfig, YouTubeClient, YouTubeFeedMonitor
from youtube_feed_lock import YouTubeFeedMonitorLock


class YouTubeFeedService:
    def __init__(self, *, discord_client: Any, enabled: bool) -> None:
        self.logger = logging.getLogger(__name__)
        self.discord_client = discord_client
        self.enabled = enabled
        self.started = False
        self.monitor: YouTubeFeedMonitor | None = None
        self.state_store: JsonStateStore | None = None
        self.monitor_lock: YouTubeFeedMonitorLock | None = None
        self.last_error = ""

    async def start(self) -> None:
        if not self.enabled:
            self.logger.info("[youtube_feed] disabled by YOUTUBE_FEED_ENABLED=0")
            return
        if self.started:
            return

        try:
            config = MonitorConfig.from_env()
            self.monitor_lock = YouTubeFeedMonitorLock(config.lock_path)
            self.monitor_lock.acquire()
            self.state_store = JsonStateStore(config.state_path, config.max_notified_ids)
            youtube_client = YouTubeClient(timeout_seconds=config.request_timeout_seconds)
            self.monitor = YouTubeFeedMonitor(
                self.discord_client,
                config,
                youtube_client,
                self.state_store,
            )
            await self.monitor.start_once()
            self._register_monitor_task()
            self.started = True
            self.last_error = ""
            self.logger.info(
                "[youtube_feed] monitor started channels=%s interval=%ss",
                ",".join(config.target_channels),
                config.interval_seconds,
            )
        except (Exception, SystemExit) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.logger.exception("[youtube_feed] failed to start")
            await self.stop()
            raise

    async def stop(self) -> None:
        monitor = self.monitor
        self.monitor = None
        if monitor is not None:
            try:
                await monitor.stop()
            except Exception:
                self.logger.exception("[youtube_feed] monitor stop failed")

        if self.state_store is not None:
            try:
                self.state_store.save(force=True)
            except Exception:
                self.logger.exception("[youtube_feed] state save failed")
            self.state_store = None

        lock = self.monitor_lock
        self.monitor_lock = None
        if lock is not None:
            try:
                lock.release()
            except Exception:
                self.logger.exception("[youtube_feed] lock release failed")

        self.started = False

    def last_status_error(self) -> str:
        errors: list[str] = []
        degraded_targets = self.degraded_targets_summary()
        if degraded_targets:
            errors.append(degraded_targets)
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

    def _register_monitor_task(self) -> None:
        task = getattr(self.monitor, "loop_task", None)
        if task is not None:
            task.add_done_callback(self._handle_monitor_task_exit)

    def _handle_monitor_task_exit(self, task: asyncio.Task) -> None:
        if task.cancelled():
            return
        try:
            exc = task.exception()
        except asyncio.CancelledError:
            return
        self.started = False
        if exc is None:
            self.last_error = "monitor loop exited unexpectedly"
            self.logger.error("[youtube_feed] monitor loop exited unexpectedly without exception")
            return
        self.last_error = f"{type(exc).__name__}: {exc}"
        self.logger.error("[youtube_feed] monitor loop exited unexpectedly", exc_info=exc)
