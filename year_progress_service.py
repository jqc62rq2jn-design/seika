from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from json_state_backup import JsonStateFileTooLargeError, backup_corrupt_json_file, read_json_state_text


_YEAR_PROGRESS_NONCE_PERSON = b"seika-year-v1"
_MAX_DISCORD_NONCE = (1 << 63) - 1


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
    if snapshot.milestone_percent >= 100:
        return f"{snapshot.year}年は終わったな。ここまで来ると少し感慨がある。"

    templates = (
        "{year}年ももう{percent}%だ。思ったより早いな。",
        "{year}年はもう{percent}%まで来た。油断しているとすぐ次だぞ。",
        "気づけば{year}年も{percent}%だ。悪くない速さだな。",
        "{year}年の{percent}%が過ぎた。ぼんやりしていると置いていかれるな。",
    )
    template = templates[(snapshot.milestone_percent // 5) % len(templates)]
    return template.format(year=snapshot.year, percent=snapshot.milestone_percent)


def build_year_progress_nonce(
    *,
    year: int,
    milestone_percent: int,
    channel_id: int,
) -> int:
    payload = f"{year}:{milestone_percent}:{channel_id}".encode("utf-8")
    digest = hashlib.blake2b(
        payload,
        digest_size=8,
        person=_YEAR_PROGRESS_NONCE_PERSON,
    ).digest()
    return (int.from_bytes(digest, "big") & _MAX_DISCORD_NONCE) or 1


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
        self._dirty_state: dict[str, Any] | None = None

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

        state, corrupted_state = self._load_effective_state()
        state_year = int(state.get("year", 0) or 0)
        state_milestone = int(state.get("milestone_percent", 0) or 0)
        if corrupted_state:
            # After backup, suppress the current milestone once to avoid duplicate sends
            # from an unreadable state file that may already represent a delivered milestone.
            self._save_state(snapshot, sent_channel_ids=self.channel_ids)
            return False

        prior_sent_channel_ids = self._extract_sent_channel_ids(state)
        has_channel_tracking = "sent_channel_ids" in state
        if (
            state_year == snapshot.year
            and state_milestone > snapshot.milestone_percent
        ):
            return False
        if (
            state_year == snapshot.year
            and state_milestone == snapshot.milestone_percent
            and not has_channel_tracking
        ):
            return False

        if state_year == snapshot.year and state_milestone == snapshot.milestone_percent:
            pending_channel_ids = [
                channel_id
                for channel_id in self.channel_ids
                if channel_id not in prior_sent_channel_ids
            ]
        else:
            pending_channel_ids = list(self.channel_ids)
            prior_sent_channel_ids = set()

        if not pending_channel_ids:
            return False

        message = build_year_progress_message(snapshot)
        sent_channel_ids = set(prior_sent_channel_ids)
        for channel_id in pending_channel_ids:
            try:
                channel = self.discord_client.get_channel(channel_id)
                if channel is None:
                    channel = await self.discord_client.fetch_channel(channel_id)
                await channel.send(
                    message,
                    nonce=build_year_progress_nonce(
                        year=snapshot.year,
                        milestone_percent=snapshot.milestone_percent,
                        channel_id=channel_id,
                    ),
                    enforce_nonce=True,
                )
                sent_channel_ids.add(channel_id)
            except Exception:
                self.logger.exception(
                    "[year_progress] notify failed channel_id=%s year=%s milestone=%s",
                    channel_id,
                    snapshot.year,
                    snapshot.milestone_percent,
                )

        if sent_channel_ids == prior_sent_channel_ids:
            return False

        if not self._save_state(snapshot, sent_channel_ids=sent_channel_ids):
            self.logger.error(
                "[year_progress] notification delivered but state is not durable "
                "year=%s milestone=%s channels=%s/%s",
                snapshot.year,
                snapshot.milestone_percent,
                len(sent_channel_ids),
                len(self.channel_ids),
            )
            return False
        self.logger.info(
            "[year_progress] notified year=%s milestone=%s channels=%s/%s",
            snapshot.year,
            snapshot.milestone_percent,
            len(sent_channel_ids),
            len(self.channel_ids),
        )
        return True

    def _local_now(self) -> datetime:
        return datetime.now(ZoneInfo(self.timezone_name))

    def _load_state(self) -> tuple[dict[str, Any], bool]:
        try:
            raw = read_json_state_text(self.state_path)
        except FileNotFoundError:
            return {}, False
        except OSError:
            self.logger.exception("[year_progress] failed to read state path=%s", self.state_path)
            return {}, False
        except (UnicodeDecodeError, JsonStateFileTooLargeError):
            backup = backup_corrupt_json_file(self.state_path)
            self.logger.warning(
                "[year_progress] unreadable state moved path=%s backup=%s",
                self.state_path,
                backup,
            )
            return {}, True

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            backup = backup_corrupt_json_file(self.state_path)
            self.logger.warning(
                "[year_progress] failed to decode state path=%s backup=%s",
                self.state_path,
                backup,
            )
            return {}, True

        if not isinstance(data, dict):
            backup = backup_corrupt_json_file(self.state_path)
            self.logger.warning(
                "[year_progress] invalid state root path=%s backup=%s",
                self.state_path,
                backup,
            )
            return {}, True
        return dict(data), False

    def _load_effective_state(self) -> tuple[dict[str, Any], bool]:
        if self._dirty_state is None:
            return self._load_state()

        dirty_state = dict(self._dirty_state)
        if self._write_state_payload(dirty_state):
            self._dirty_state = None
        return dirty_state, False

    def _save_state(
        self,
        snapshot: YearProgressSnapshot,
        *,
        sent_channel_ids: set[int] | tuple[int, ...] | list[int],
    ) -> bool:
        payload = {
            "year": snapshot.year,
            "milestone_percent": snapshot.milestone_percent,
            "sent_channel_ids": sorted(
                {
                    int(channel_id)
                    for channel_id in sent_channel_ids
                    if isinstance(channel_id, int)
                }
            ),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if self._write_state_payload(payload):
            self._dirty_state = None
            return True
        self._dirty_state = payload
        return False

    def _write_state_payload(self, payload: dict[str, Any]) -> bool:
        tmp_path = self.state_path.with_suffix(f"{self.state_path.suffix}.tmp")
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            tmp_path.replace(self.state_path)
        except OSError:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            self.logger.exception("[year_progress] failed to write state path=%s", self.state_path)
            return False
        return True

    def _extract_sent_channel_ids(self, state: dict[str, Any]) -> set[int]:
        raw = state.get("sent_channel_ids")
        if not isinstance(raw, list):
            return set()
        return {item for item in raw if isinstance(item, int)}
