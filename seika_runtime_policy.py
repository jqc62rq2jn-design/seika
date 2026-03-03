from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo


def should_start_codex_worker(*, leader: bool, worker_enabled: bool) -> bool:
    return leader and worker_enabled


def _parse_hhmm(raw: str) -> int | None:
    parts = raw.split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    hour = int(parts[0])
    minute = int(parts[1])
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        return None
    return hour * 60 + minute


def parse_quiet_hours_spec(raw: str) -> tuple[tuple[int, int], ...]:
    windows: list[tuple[int, int]] = []
    for part in (raw or "").split(","):
        token = part.strip()
        if not token or "-" not in token:
            continue
        start_raw, end_raw = token.split("-", 1)
        start = _parse_hhmm(start_raw.strip())
        end = _parse_hhmm(end_raw.strip())
        if start is None or end is None or start == end:
            continue
        windows.append((start, end))
    return tuple(windows)


def is_feature_in_quiet_hours(
    *,
    feature: str,
    quiet_hours_rules: dict[str, tuple[tuple[int, int], ...]],
    timezone_name: str,
    now: dt.datetime | None = None,
) -> bool:
    windows = quiet_hours_rules.get(feature, ())
    if not windows:
        return False
    current = now or dt.datetime.now(dt.timezone.utc)
    localized = current.astimezone(ZoneInfo(timezone_name))
    minute_of_day = localized.hour * 60 + localized.minute
    for start_minute, end_minute in windows:
        if start_minute < end_minute:
            if start_minute <= minute_of_day < end_minute:
                return True
            continue
        if minute_of_day >= start_minute or minute_of_day < end_minute:
            return True
    return False


def describe_quiet_hours(
    quiet_hours_rules: dict[str, tuple[tuple[int, int], ...]],
) -> str:
    parts: list[str] = []
    for feature in sorted(quiet_hours_rules):
        windows = quiet_hours_rules.get(feature, ())
        if not windows:
            continue
        labels = [
            f"{start_minute // 60:02d}:{start_minute % 60:02d}-{end_minute // 60:02d}:{end_minute % 60:02d}"
            for start_minute, end_minute in windows
        ]
        parts.append(f"{feature}=" + ",".join(labels))
    return " ".join(parts) if parts else "none"


def resolve_codex_output_mode(
    *,
    default_mode: str,
    channel_policy_mode: str | None,
    override_mode: str | None,
) -> str:
    if override_mode in {"stream", "final-only"}:
        return override_mode
    if channel_policy_mode in {"stream", "final-only"}:
        return channel_policy_mode
    if default_mode in {"stream", "final-only"}:
        return default_mode
    return "stream"
