from __future__ import annotations

import asyncio
import datetime as dt
from contextlib import suppress
from typing import Any


FEED_MONITOR_RESTART_DELAYS_SECONDS = (10.0, 30.0, 60.0, 120.0, 300.0)
FEED_MONITOR_STABILITY_RESET_SECONDS = 300.0


class RecoveringFeedServiceMixin:
    def _init_monitor_supervision(self, service_name: str) -> None:
        self._monitor_service_name = service_name
        self._monitor_stop_requested = True
        self._monitor_restart_attempts = 0
        self._monitor_restart_delays = FEED_MONITOR_RESTART_DELAYS_SECONDS
        self._monitor_stability_reset_seconds = FEED_MONITOR_STABILITY_RESET_SECONDS
        self._monitor_restart_task: asyncio.Task | None = None
        self._monitor_restart_requested = False
        self._monitor_stability_task: asyncio.Task | None = None
        self._supervised_monitor_task: asyncio.Future | None = None

    def _begin_monitor_supervision(self) -> None:
        self._monitor_stop_requested = False
        self._monitor_restart_attempts = 0
        self._monitor_restart_requested = False

    async def _stop_monitor_supervision(self) -> None:
        self._monitor_stop_requested = True
        self._monitor_restart_requested = False
        for attribute in ("_monitor_restart_task", "_monitor_stability_task"):
            task = getattr(self, attribute, None)
            setattr(self, attribute, None)
            if task is None or task.done():
                continue
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    def _register_monitor_task(self) -> None:
        task = getattr(getattr(self, "monitor", None), "loop_task", None)
        if task is None:
            return
        self._supervised_monitor_task = task
        task.add_done_callback(self._handle_monitor_task_exit)

    def _handle_monitor_task_exit(self, task: asyncio.Future) -> None:
        if task.cancelled():
            return
        try:
            exc = task.exception()
        except asyncio.CancelledError:
            return
        if self._monitor_stop_requested:
            return
        if exc is None:
            error = "monitor loop exited unexpectedly"
            self.logger.error(
                "[%s] monitor loop exited unexpectedly without exception",
                self._monitor_service_name,
            )
        else:
            error = f"{type(exc).__name__}: {exc}"
            self.logger.error(
                "[%s] monitor loop exited unexpectedly",
                self._monitor_service_name,
                exc_info=exc,
            )
        self.last_error = error
        self.last_error_at = dt.datetime.now(dt.timezone.utc)
        stability_task = self._monitor_stability_task
        self._monitor_stability_task = None
        if stability_task is not None and not stability_task.done():
            stability_task.cancel()
        self._monitor_restart_attempts += 1
        self._schedule_monitor_restart()

    def _schedule_monitor_restart(self) -> None:
        if self._monitor_stop_requested or not getattr(self, "enabled", False):
            return
        current = self._monitor_restart_task
        if current is not None and not current.done():
            self._monitor_restart_requested = True
            return
        self._monitor_restart_task = asyncio.create_task(
            self._restart_monitor_after_backoff(),
            name=f"{self._monitor_service_name}-monitor-restart",
        )

    async def _restart_monitor_after_backoff(self) -> None:
        retry_again = False
        delay_index = min(
            max(0, self._monitor_restart_attempts - 1),
            len(self._monitor_restart_delays) - 1,
        )
        delay = self._monitor_restart_delays[delay_index]
        self.logger.warning(
            "[%s] monitor circuit open; restart_in=%ss attempt=%s",
            self._monitor_service_name,
            delay,
            self._monitor_restart_attempts,
        )
        try:
            await asyncio.sleep(delay)
            if (
                self._monitor_stop_requested
                or not getattr(self, "enabled", False)
                or not getattr(self, "started", False)
            ):
                return
            monitor = getattr(self, "monitor", None)
            if monitor is None:
                return
            monitor.started = False
            monitor.loop_task = None
            await monitor.start_once()
            loop_task = getattr(monitor, "loop_task", None)
            if loop_task is None:
                raise RuntimeError("monitor restart did not create a live task")
            if loop_task.done():
                task_error = None if loop_task.cancelled() else loop_task.exception()
                raise RuntimeError("monitor restart task exited immediately") from task_error
            self._register_monitor_task()
            self.last_error = ""
            self.logger.info(
                "[%s] monitor circuit half-open; task restarted",
                self._monitor_service_name,
            )
            self._monitor_stability_task = asyncio.create_task(
                self._reset_monitor_circuit_after_stability(loop_task),
                name=f"{self._monitor_service_name}-monitor-stability",
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_error_at = dt.datetime.now(dt.timezone.utc)
            self._monitor_restart_attempts += 1
            retry_again = True
            self.logger.exception(
                "[%s] monitor task restart failed",
                self._monitor_service_name,
            )
        finally:
            self._monitor_restart_task = None
        if retry_again or self._monitor_restart_requested:
            self._monitor_restart_requested = False
            self._schedule_monitor_restart()

    async def _reset_monitor_circuit_after_stability(self, task: Any) -> None:
        try:
            await asyncio.sleep(self._monitor_stability_reset_seconds)
            if not task.done() and not self._monitor_stop_requested:
                self._monitor_restart_attempts = 0
                self.logger.info(
                    "[%s] monitor circuit closed after stable runtime",
                    self._monitor_service_name,
                )
        finally:
            self._monitor_stability_task = None
