from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Mapping


@dataclass
class TargetHealth:
    failure_count: int = 0
    consecutive_failures: int = 0
    last_error: str = ""
    last_error_at: dt.datetime | None = None
    last_success_at: dt.datetime | None = None

    def mark_success(self, *, now: dt.datetime) -> None:
        self.consecutive_failures = 0
        self.last_error = ""
        self.last_error_at = None
        self.last_success_at = now

    def mark_failure(self, error_text: str, *, now: dt.datetime) -> None:
        self.failure_count += 1
        self.consecutive_failures += 1
        self.last_error = error_text
        self.last_error_at = now


def log_target_exception(target_name: str, target_value: str, exc: Exception) -> None:
    logging.error(
        "%s=%s のチェック中に例外が発生しました: %s",
        target_name,
        target_value,
        exc,
        exc_info=(type(exc), exc, exc.__traceback__),
    )


def summarize_degraded_targets(
    target_health: Mapping[str, TargetHealth],
    *,
    max_items: int = 3,
) -> str:
    degraded = [
        (target, health)
        for target, health in target_health.items()
        if health.last_error
    ]
    if not degraded:
        return ""

    parts: list[str] = []
    for target, health in degraded[:max_items]:
        parts.append(
            f"{_normalize_text(target)}(consecutive={health.consecutive_failures}, "
            f"last_error={_normalize_text(_truncate_text(health.last_error, 120))})"
        )
    if len(degraded) > max_items:
        parts.append(f"...(+{len(degraded) - max_items})")
    return f"degraded_targets={len(degraded)} [{'; '.join(parts)}]"


def _normalize_text(value: str) -> str:
    return " ".join(str(value).split())


def _truncate_text(value: str, max_length: int) -> str:
    text = str(value)
    if len(text) <= max_length:
        return text
    return text[: max_length - 3] + "..."
