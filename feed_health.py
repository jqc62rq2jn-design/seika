from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from typing import Any, Protocol


FEED_FEATURES = (
    "x_feed",
    "pixiv_feed",
    "youtube_feed",
    "cover_feed",
    "coveredge_feed",
    "apple_newsroom_feed",
    "white_house_feed",
    "openai_release_feed",
)


@dataclass(frozen=True)
class FeedHealthSnapshot:
    name: str
    enabled: bool
    started: bool
    loop_alive: bool
    last_success_at: dt.datetime | None
    last_error: str
    last_error_at: dt.datetime | None
    consecutive_failures: int
    degraded_targets: tuple[str, ...] = ()
    failure_count: int = 0


class FeedHealthProvider(Protocol):
    enabled: bool

    def health_snapshot(self) -> FeedHealthSnapshot: ...


def coerce_feed_health_snapshot(
    name: str,
    service: Any,
    *,
    enabled: bool | None = None,
) -> FeedHealthSnapshot:
    health_snapshot = getattr(service, "health_snapshot", None)
    if callable(health_snapshot):
        snapshot = health_snapshot()
        if enabled is None or snapshot.enabled == enabled:
            return snapshot
        return replace(snapshot, enabled=enabled)

    monitor = getattr(service, "monitor", None)
    loop_task = getattr(monitor, "loop_task", None)
    last_status_error = getattr(service, "last_status_error", None)
    last_error = (
        str(last_status_error() or "")
        if callable(last_status_error)
        else str(getattr(service, "last_error", "") or "")
    )
    last_error_at = getattr(service, "last_error_at", None)
    monitor_last_error = str(getattr(monitor, "last_error", "") or "")
    if monitor_last_error:
        last_error = monitor_last_error
        last_error_at = getattr(monitor, "last_error_at", None)
    enabled_value = bool(getattr(service, "enabled", False) if enabled is None else enabled)
    return FeedHealthSnapshot(
        name=name,
        enabled=enabled_value,
        started=bool(getattr(service, "started", False)),
        loop_alive=bool(
            getattr(service, "started", False)
            and loop_task is not None
            and not loop_task.done()
        ),
        last_success_at=getattr(monitor, "last_success_at", None),
        last_error=last_error,
        last_error_at=last_error_at,
        consecutive_failures=_coerce_consecutive_failures(service, monitor, last_error),
        degraded_targets=_coerce_degraded_targets(service, monitor, last_error),
        failure_count=_coerce_failure_count(service, monitor),
    )


def summarize_degraded_targets(
    degraded_targets: tuple[str, ...] | list[str],
    *,
    max_items: int = 3,
) -> str:
    if not degraded_targets:
        return "none"
    values = [str(value) for value in degraded_targets]
    if len(values) <= max_items:
        return ",".join(values)
    preview = ",".join(values[:max_items])
    return f"{preview},...(+{len(values) - max_items})"


def _coerce_consecutive_failures(service: Any, monitor: Any, last_error: str) -> int:
    consecutive_loop_failures = getattr(service, "consecutive_loop_failures", None)
    if callable(consecutive_loop_failures):
        value = int(consecutive_loop_failures() or 0)
        if value > 0:
            return value
    value = int(getattr(monitor, "consecutive_failures", 0) or 0)
    if value > 0:
        return value
    return 1 if last_error else 0


def _coerce_degraded_targets(service: Any, monitor: Any, last_error: str) -> tuple[str, ...]:
    degraded_targets = tuple(str(value) for value in (getattr(monitor, "degraded_targets", ()) or ()))
    if degraded_targets:
        return degraded_targets
    target_health = getattr(monitor, "target_health", None)
    if isinstance(target_health, dict):
        degraded_from_targets = tuple(
            str(target)
            for target, health in target_health.items()
            if str(getattr(health, "last_error", "") or "")
        )
        if degraded_from_targets:
            return degraded_from_targets
    health_targets = tuple(str(value) for value in (getattr(service, "_health_targets", ()) or ()))
    if last_error and health_targets:
        return health_targets
    return ()


def _coerce_failure_count(service: Any, monitor: Any) -> int:
    loop_failure_count = getattr(service, "loop_failure_count", None)
    if callable(loop_failure_count):
        return int(loop_failure_count() or 0)
    return int(getattr(monitor, "failure_count", 0) or getattr(monitor, "loop_failure_count", 0) or 0)
