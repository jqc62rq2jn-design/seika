from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class YearProgressSnapshot:
    year: int
    progress_ratio: float
    milestone_percent: int


def compute_year_progress_snapshot(now: datetime) -> YearProgressSnapshot:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")

    year_start = datetime(now.year, 1, 1, tzinfo=now.tzinfo)
    next_year_start = datetime(now.year + 1, 1, 1, tzinfo=now.tzinfo)
    elapsed_seconds = max(0.0, (now - year_start).total_seconds())
    total_seconds = max(1.0, (next_year_start - year_start).total_seconds())
    progress_ratio = min(1.0, elapsed_seconds / total_seconds)
    milestone_percent = min(100, int((progress_ratio * 100) // 5) * 5)
    return YearProgressSnapshot(
        year=now.year,
        progress_ratio=progress_ratio,
        milestone_percent=milestone_percent,
    )


def build_year_progress_message(snapshot: YearProgressSnapshot) -> str:
    return f"{snapshot.year}年はもう{snapshot.milestone_percent}%終わったのだなも。"


def compute_next_aligned_check_time(now: datetime, interval_seconds: int) -> datetime:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")

    interval_seconds = max(60, interval_seconds)
    day_start = datetime(now.year, now.month, now.day, tzinfo=now.tzinfo)
    elapsed_seconds = max(0.0, (now - day_start).total_seconds())
    next_offset_seconds = (int(elapsed_seconds) // interval_seconds + 1) * interval_seconds
    return day_start + timedelta(seconds=next_offset_seconds)


class YearProgressService:
    def __init__(
        self,
        *,
        discord_client: Any,
        enabled: bool,
        channel_ids: set[int],
        timezone_name: str,
        interval_seconds: int,
        state_path: str,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self.discord_client = discord_client
        self.enabled = enabled
        self.channel_ids = tuple(sorted(channel_ids))
        self.timezone_name = timezone_name
        self.interval_seconds = max(60, interval_seconds)
        self.state_path = Path(state_path).expanduser()
        self.task: asyncio.Task | None = None
        self.started = False

    async def start(self) -> None:
        if not self.enabled:
            self.logger.info("[year_progress] disabled by SEIKA_YEAR_PROGRESS_ENABLED=0")
            return
        if self.started:
            return

        self.task = asyncio.create_task(self._run_loop(), name="seika-year-progress-loop")
        self.started = True
        next_check = compute_next_aligned_check_time(self._local_now(), self.interval_seconds)
        self.logger.info(
            "[year_progress] started channels=%s timezone=%s interval=%ss next_check=%s state_path=%s",
            ",".join(str(channel_id) for channel_id in self.channel_ids) or "none",
            self.timezone_name,
            self.interval_seconds,
            next_check.isoformat(),
            self.state_path,
        )

    async def stop(self) -> None:
        task = self.task
        self.task = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self.started = False

    async def _run_loop(self) -> None:
        while True:
            now = self._local_now()
            next_check = compute_next_aligned_check_time(now, self.interval_seconds)
            await asyncio.sleep(max(0.0, (next_check - now).total_seconds()))
            try:
                await self.check_and_notify(now=next_check)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.logger.exception("[year_progress] loop error")

    async def check_and_notify(self, *, now: datetime | None = None) -> bool:
        if not self.enabled:
            return False
        if not self.channel_ids:
            self.logger.warning("[year_progress] skipped because no channel ids are configured")
            return False

        tz = ZoneInfo(self.timezone_name)
        local_now = now.astimezone(tz) if now is not None else datetime.now(tz)
        snapshot = compute_year_progress_snapshot(local_now)
        if snapshot.milestone_percent < 5:
            return False

        state = self._load_state()
        state_year = int(state.get("year", 0) or 0)
        state_milestone = int(state.get("milestone_percent", 0) or 0)
        if state_year == snapshot.year and state_milestone >= snapshot.milestone_percent:
            return False

        message = build_year_progress_message(snapshot)
        sent_count = 0
        for channel_id in self.channel_ids:
            try:
                channel = self.discord_client.get_channel(channel_id)
                if channel is None:
                    channel = await self.discord_client.fetch_channel(channel_id)
                await channel.send(message)
                sent_count += 1
            except Exception:
                self.logger.exception(
                    "[year_progress] notify failed channel_id=%s year=%s milestone=%s",
                    channel_id,
                    snapshot.year,
                    snapshot.milestone_percent,
                )

        if sent_count <= 0:
            return False

        self._save_state(snapshot)
        self.logger.info(
            "[year_progress] notified year=%s milestone=%s channels=%s",
            snapshot.year,
            snapshot.milestone_percent,
            sent_count,
        )
        return True

    def _local_now(self) -> datetime:
        return datetime.now(ZoneInfo(self.timezone_name))

    def _load_state(self) -> dict[str, int]:
        try:
            raw = self.state_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError:
            self.logger.exception("[year_progress] failed to read state path=%s", self.state_path)
            return {}

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            self.logger.exception("[year_progress] failed to decode state path=%s", self.state_path)
            return {}

        if not isinstance(data, dict):
            return {}
        return data

    def _save_state(self, snapshot: YearProgressSnapshot) -> None:
        payload = {
            "year": snapshot.year,
            "milestone_percent": snapshot.milestone_percent,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError:
            self.logger.exception("[year_progress] failed to write state path=%s", self.state_path)
