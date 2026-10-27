from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import hashlib
import json
import logging
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping
from zoneinfo import ZoneInfo

from json_state_backup import JsonStateFileTooLargeError, backup_corrupt_json_file, read_json_state_text
from kintai_automation import (
    KintaiAutomationConfig,
    KintaiRunResult,
    describe_kintai_screenshot,
    load_shift_schedule,
    resolve_kintai_preflight,
)


_PLAN_HORIZON_DAYS = 93
_CLOCK_PATTERN = re.compile(r"^(\d{2}):(\d{2})$")
_CLOSING_COMPLETE_MARKERS = (
    "締め承認申請が完了しました",
    "締め状況が申請中",
    "締め状況が承認済",
)
_AUTO_RUN_STARTED_REASON = (
    "勤怠自動実行を開始しました。完了結果を保存できない場合も、重複防止のため同日は自動再実行しません。"
)


@dataclass(frozen=True)
class KintaiAutoRunConfig:
    enabled: bool = False
    window_start: str = "08:30"
    window_end: str = "09:00"
    timezone: str = "Asia/Tokyo"
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)
    send_mail: bool = True
    channel_id: int = 0
    state_path: str = "data/kintai_auto_run_state.json"
    plan_path: str = "data/kintai_auto_run_plan.json"
    history_retention_days: int = 90
    poll_seconds: int = 15
    catch_up_after_window: bool = False


@dataclass(frozen=True)
class KintaiAutoRunStatusSnapshot:
    today_status: str
    today_scheduled_for: str
    next_scheduled_for: str
    last_result: str
    last_reason: str


def parse_clock_hhmm(value: str) -> dt.time:
    text = str(value or "").strip()
    match = _CLOCK_PATTERN.fullmatch(text)
    if match is None:
        raise ValueError(f"invalid clock format: {value}")
    hour, minute = map(int, match.groups())
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"invalid clock value: {value}")
    return dt.time(hour, minute)


def compute_window_bounds_for_date(
    run_date: dt.date,
    *,
    timezone_name: str,
    window_start: str,
    window_end: str,
) -> tuple[dt.datetime, dt.datetime]:
    tz = ZoneInfo(timezone_name)
    start_clock = parse_clock_hhmm(window_start)
    end_clock = parse_clock_hhmm(window_end)
    start_dt = dt.datetime.combine(run_date, start_clock, tzinfo=tz)
    end_dt = dt.datetime.combine(run_date, end_clock, tzinfo=tz)
    if end_dt <= start_dt:
        raise ValueError("window_end must be later than window_start")
    return start_dt, end_dt


def choose_random_run_datetime(
    run_date: dt.date,
    *,
    timezone_name: str,
    window_start: str,
    window_end: str,
    rng: random.Random | None = None,
) -> dt.datetime:
    start_dt, end_dt = compute_window_bounds_for_date(
        run_date,
        timezone_name=timezone_name,
        window_start=window_start,
        window_end=window_end,
    )
    total_seconds = int((end_dt - start_dt).total_seconds())
    if total_seconds <= 0:
        return start_dt
    picker = rng or random.SystemRandom()
    return start_dt + dt.timedelta(seconds=picker.randint(0, total_seconds))


def _compact_reason(reason: str, *, max_chars: int = 96) -> str:
    normalized = " ".join((reason or "").split())
    if not normalized:
        return "-"
    if len(normalized) <= max_chars:
        return normalized
    return normalized[: max_chars - 1] + "…"


class KintaiAutoRunService:
    def __init__(
        self,
        *,
        discord_client: Any,
        config: KintaiAutoRunConfig,
        build_kintai_config: Callable[[], KintaiAutomationConfig],
        execute_run: Callable[[KintaiAutomationConfig, bool, str], Awaitable[KintaiRunResult]],
        execution_lock: asyncio.Lock,
        audit_recorder: Callable[..., None] | None = None,
        failure_email_sender: Callable[..., Awaitable[bool]] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.logger = logger or logging.getLogger(__name__)
        self.discord_client = discord_client
        self.config = config
        self.build_kintai_config = build_kintai_config
        self.execute_run = execute_run
        self.execution_lock = execution_lock
        self.audit_recorder = audit_recorder
        self.failure_email_sender = failure_email_sender
        self.state_path = Path(config.state_path).expanduser()
        self.plan_path = Path(config.plan_path).expanduser()
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.plan_path.parent.mkdir(parents=True, exist_ok=True)
        self.task: asyncio.Task | None = None
        self.started = False
        self._last_status_error = ""
        self._pending_state_payload: dict[str, Any] | None = None

    def last_status_error(self) -> str:
        return self._last_status_error

    async def start(self) -> None:
        if not self.config.enabled:
            self.logger.info("[kintai_auto_run] disabled by KINTAI_AUTO_RUN_ENABLED=0")
            return
        if self.started:
            return
        try:
            self._validate_runtime_config()
            self._refresh_plan_if_needed(self._local_now())
        except Exception as exc:
            self._last_status_error = str(exc)
            raise
        self.task = asyncio.create_task(self._run_loop(), name="seika-kintai-auto-run-loop")
        self.started = True
        self._last_status_error = ""
        snapshot = self.status_snapshot()
        self.logger.info(
            "[kintai_auto_run] started tz=%s days=all window=%s-%s send_mail=%s channel_id=%s next=%s",
            self.config.timezone,
            self.config.window_start,
            self.config.window_end,
            self.config.send_mail,
            self.config.channel_id,
            snapshot.next_scheduled_for or "-",
        )

    async def stop(self) -> None:
        task = self.task
        self.task = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self.started = False

    def status_snapshot(self, *, now: dt.datetime | None = None) -> KintaiAutoRunStatusSnapshot:
        now_local = self._coerce_now(now)
        state = self._load_state_payload()
        plan = self._load_plan_payload()
        today_key = now_local.date().isoformat()
        today_entry = state["days"].get(today_key)
        manual_claim = state["manual_claims"].get(today_key)
        manual_claim_blocks = self._manual_claim_blocks_auto_run(manual_claim)
        today_status = "disabled" if not self.config.enabled else "missing"
        today_scheduled_for = ""
        if today_entry is not None:
            today_status = str(today_entry.get("status", "") or "unknown")
            today_scheduled_for = str(today_entry.get("scheduled_for", "") or "")
        elif manual_claim_blocks:
            today_status = "skip"

        plan_stale = False
        if self.config.enabled:
            plan_stale = self._plan_fingerprint(plan) != self._current_plan_fingerprint()
        today_plan = plan["days"].get(today_key)
        if self.config.enabled and today_entry is None and not manual_claim_blocks:
            if plan_stale:
                today_status = "stale"
            elif isinstance(today_plan, dict):
                today_scheduled_for = str(today_plan.get("scheduled_for", "") or "")
                if str(today_plan.get("decision", "") or "") == "ready":
                    today_status = "pending"
                else:
                    today_status = "skip"

        next_scheduled_for = ""
        if self.config.enabled and not plan_stale:
            next_scheduled_for = self._next_scheduled_for(plan, today_key=today_key)

        last_entry = self._last_state_entry(state)
        if last_entry is None:
            last_result = "-"
            last_reason = "-"
        else:
            run_date, payload = last_entry
            source = str(payload.get("source", "") or "-")
            last_result = f"{run_date}:{payload.get('status', 'unknown')}({source})"
            last_reason = _compact_reason(str(payload.get("reason", "") or ""))

        return KintaiAutoRunStatusSnapshot(
            today_status=today_status,
            today_scheduled_for=today_scheduled_for,
            next_scheduled_for=next_scheduled_for,
            last_result=last_result,
            last_reason=last_reason,
        )

    def status_line(self, *, feature_state: str | None = None) -> str:
        snapshot = self.status_snapshot()
        return (
            "kintai_auto_run: "
            f"{feature_state or 'running'} "
            f"(started={self.started}, enabled={self.config.enabled}, "
            f"today={snapshot.today_status}, "
            f"today_scheduled_for={snapshot.today_scheduled_for or '-'}, "
            f"next_scheduled_for={snapshot.next_scheduled_for or '-'}, "
            f"last_result={snapshot.last_result}, "
            f"last_reason={snapshot.last_reason})"
        )

    def record_manual_claim(
        self,
        *,
        source: str,
        request_send_mail: bool,
        ok: bool,
        skipped: bool,
        reason: str,
        now: dt.datetime | None = None,
    ) -> None:
        now_local = self._coerce_now(now)
        state = self._load_state_payload()
        kintai_config = self.build_kintai_config()
        preview = resolve_kintai_preflight(
            kintai_config,
            run_date=now_local.date(),
            require_schedule=False,
        )
        status = self._result_status(ok=ok, skipped=skipped)
        manual_claims = dict(state["manual_claims"])
        manual_claims[now_local.date().isoformat()] = {
            "source": source,
            "status": status,
            "reason": reason,
            "recorded_at": self._utc_now().isoformat(),
            "request_send_mail": bool(request_send_mail),
            "blocks_auto_run": bool(request_send_mail and status == "success"),
            "target_date": preview.target_date.isoformat() if preview.target_date else "",
            "target_work_dates": list(preview.target_work_dates),
        }
        state["manual_claims"] = manual_claims
        # A completed recovery supersedes the failed attempt for monitoring only.
        # Keep the original attempt as evidence; never clear a claim to retry it.
        previous = state["days"].get(now_local.date().isoformat())
        recovered = manual_claims[now_local.date().isoformat()]
        if (
            request_send_mail and status == "success"
            and isinstance(previous, dict) and previous.get("status") == "failure"
            and previous.get("target_work_dates")
            and set(previous["target_work_dates"]).issubset(recovered["target_work_dates"])
        ):
            state["days"][now_local.date().isoformat()] = {
                **previous,
                "status": "success",
                "source": source,
                "reason": reason,
                "updated_at": recovered["recorded_at"],
                "recovered_by_manual_claim": True,
                "previous_attempt": previous,
            }
        self._prune_state_payload(state, today=now_local.date())
        self._save_state_payload(state)

    async def _run_loop(self) -> None:
        while True:
            try:
                await self.maybe_tick()
                self._last_status_error = ""
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_status_error = str(exc)
                self.logger.exception("[kintai_auto_run] loop error")
            await asyncio.sleep(max(5, int(self.config.poll_seconds)))

    async def maybe_tick(self, *, now: dt.datetime | None = None) -> bool:
        if not self.config.enabled:
            return False
        now_local = self._coerce_now(now)

        self._flush_pending_state_payload()
        state = self._load_state_payload()
        today = now_local.date()
        today_key = today.isoformat()
        if today_key in state["days"]:
            return False

        plan = self._refresh_plan_if_needed(now_local)
        manual_claim = state["manual_claims"].get(today_key)
        if self._manual_claim_blocks_auto_run(manual_claim):
            self._record_auto_state(
                run_date=today,
                status="skip",
                source="manual_claim",
                reason="同日の手動 /kintai 実行済みのため自動実行を行いません。",
                scheduled_for="",
                target_date=str(manual_claim.get("target_date", "") or ""),
                target_work_dates=tuple(manual_claim.get("target_work_dates") or ()),
                send_mail=self.config.send_mail,
                sent_mail=False,
            )
            return False

        window_start, window_end = compute_window_bounds_for_date(
            today,
            timezone_name=self.config.timezone,
            window_start=self.config.window_start,
            window_end=self.config.window_end,
        )
        if now_local < window_start:
            return False

        today_plan = plan["days"].get(today_key)
        if not isinstance(today_plan, dict):
            self._record_auto_state(
                run_date=today,
                status="skip",
                source="auto_run",
                reason="当日 plan が未生成または stale のため自動実行を行いません。",
                scheduled_for="",
                target_date="",
                target_work_dates=(),
                send_mail=self.config.send_mail,
                sent_mail=False,
            )
            return False

        decision = str(today_plan.get("decision", "") or "")
        scheduled_for = str(today_plan.get("scheduled_for", "") or "")
        target_date = str(today_plan.get("target_date", "") or "")
        target_work_dates = tuple(str(item) for item in today_plan.get("target_work_dates", []) if item)
        if decision != "ready":
            self._record_auto_state(
                run_date=today,
                status="skip",
                source="auto_run",
                reason=str(today_plan.get("reason", "") or "申請対象がありません。"),
                scheduled_for=scheduled_for,
                target_date=target_date,
                target_work_dates=target_work_dates,
                send_mail=self.config.send_mail,
                sent_mail=False,
            )
            return False

        scheduled_dt = self._parse_zoned_datetime(scheduled_for) or window_start
        if now_local > window_end and not self.config.catch_up_after_window:
            self._record_auto_state(
                run_date=today,
                status="skip",
                source="auto_run",
                reason="実行窓を過ぎたため catch-up しません。",
                scheduled_for=scheduled_for,
                target_date=target_date,
                target_work_dates=target_work_dates,
                send_mail=self.config.send_mail,
                sent_mail=False,
            )
            return False
        if now_local < scheduled_dt:
            return False

        async with self.execution_lock:
            state = self._load_state_payload()
            if today_key in state["days"]:
                return False
            manual_claim = state["manual_claims"].get(today_key)
            if self._manual_claim_blocks_auto_run(manual_claim):
                self._record_auto_state(
                    run_date=today,
                    status="skip",
                    source="manual_claim",
                    reason="同日の手動 /kintai 実行済みのため自動実行を行いません。",
                    scheduled_for=scheduled_for,
                    target_date=str(manual_claim.get("target_date", "") or ""),
                    target_work_dates=tuple(
                        str(item) for item in manual_claim.get("target_work_dates", []) if item
                    ),
                    send_mail=self.config.send_mail,
                    sent_mail=False,
                )
                return False

            kintai_config = self.build_kintai_config()
            try:
                self._record_auto_state(
                    run_date=today,
                    status="started",
                    source="auto_run",
                    reason=_AUTO_RUN_STARTED_REASON,
                    scheduled_for=scheduled_for,
                    target_date=target_date,
                    target_work_dates=target_work_dates,
                    send_mail=self.config.send_mail,
                    sent_mail=False,
                    record_audit=False,
                )
            except OSError as exc:
                self._last_status_error = str(exc)
                self.logger.exception(
                    "[kintai_auto_run] execution claim save failed; auto-run was not started run_date=%s",
                    today_key,
                )
                return False

            auth_error = self._missing_credentials_reason(kintai_config)
            if auth_error:
                self._record_execution_result(
                    run_date=today,
                    status="failure",
                    reason=auth_error,
                    scheduled_for=scheduled_for,
                    target_date=target_date,
                    target_work_dates=target_work_dates,
                    sent_mail=False,
                )
                await self._notify_failure(
                    run_date=today_key,
                    status="failure",
                    reason=auth_error,
                    scheduled_for=scheduled_for,
                    target_date=target_date,
                    target_work_dates=target_work_dates,
                    screenshot_path="",
                )
                return True

            result = await self.execute_run(
                kintai_config,
                self.config.send_mail,
                "auto_run",
            )

        status = self._result_status(ok=result.ok, skipped=result.skipped)
        self._record_execution_result(
            run_date=today,
            status=status,
            reason=result.reason,
            scheduled_for=scheduled_for,
            target_date=target_date,
            target_work_dates=target_work_dates,
            sent_mail=result.sent_mail,
            screenshot_path=result.screenshot_path,
        )
        if status == "failure":
            await self._notify_failure(
                run_date=today_key,
                status=status,
                reason=result.reason,
                scheduled_for=scheduled_for,
                target_date=target_date,
                target_work_dates=target_work_dates,
                screenshot_path=result.screenshot_path,
            )
        return True

    def _validate_runtime_config(self) -> None:
        compute_window_bounds_for_date(
            dt.date(2026, 1, 1),
            timezone_name=self.config.timezone,
            window_start=self.config.window_start,
            window_end=self.config.window_end,
        )

    def _coerce_now(self, now: dt.datetime | None) -> dt.datetime:
        if now is None:
            return self._local_now()
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        return now.astimezone(ZoneInfo(self.config.timezone))

    def _local_now(self) -> dt.datetime:
        return dt.datetime.now(ZoneInfo(self.config.timezone))

    def _utc_now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone.utc)

    def _default_state_payload(self) -> dict[str, Any]:
        return {
            "version": 1,
            "updated_at": "",
            "days": {},
            "manual_claims": {},
        }

    def _default_plan_payload(self) -> dict[str, Any]:
        return {
            "version": 1,
            "updated_at": "",
            "fingerprint": {},
            "days": {},
        }

    def _load_state_payload(self) -> dict[str, Any]:
        payload = self._load_json_payload(self.state_path, self._default_state_payload)
        payload["days"] = self._normalize_entry_map(payload.get("days"))
        payload["manual_claims"] = self._normalize_entry_map(payload.get("manual_claims"))
        pending = self._pending_state_payload
        if pending is not None:
            days = dict(payload["days"])
            days.update(self._normalize_entry_map(pending.get("days")))
            manual_claims = dict(payload["manual_claims"])
            manual_claims.update(self._normalize_entry_map(pending.get("manual_claims")))
            payload["days"] = days
            payload["manual_claims"] = manual_claims
            payload["updated_at"] = str(pending.get("updated_at", "") or "")
        return payload

    def _load_plan_payload(self) -> dict[str, Any]:
        payload = self._load_json_payload(self.plan_path, self._default_plan_payload)
        payload["fingerprint"] = (
            dict(payload.get("fingerprint")) if isinstance(payload.get("fingerprint"), Mapping) else {}
        )
        payload["days"] = self._normalize_entry_map(payload.get("days"))
        return payload

    def _load_json_payload(
        self,
        path: Path,
        default_factory: Callable[[], dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            raw = read_json_state_text(path)
        except FileNotFoundError:
            return default_factory()
        except OSError:
            self.logger.exception("[kintai_auto_run] failed to read path=%s", path)
            return default_factory()
        except (UnicodeDecodeError, JsonStateFileTooLargeError):
            backup_corrupt_json_file(path)
            self.logger.warning("[kintai_auto_run] unreadable json moved path=%s", path)
            return default_factory()
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError:
            backup_corrupt_json_file(path)
            self.logger.warning("[kintai_auto_run] corrupted json moved path=%s", path)
            return default_factory()
        if not isinstance(loaded, dict):
            backup_corrupt_json_file(path)
            self.logger.warning("[kintai_auto_run] invalid json root moved path=%s", path)
            return default_factory()
        payload = default_factory()
        payload.update(loaded)
        return payload

    def _normalize_entry_map(self, raw: object) -> dict[str, dict[str, Any]]:
        if not isinstance(raw, Mapping):
            return {}
        normalized: dict[str, dict[str, Any]] = {}
        for key, value in raw.items():
            if not isinstance(key, str) or not isinstance(value, Mapping):
                continue
            normalized[key] = dict(value)
        return normalized

    def _save_state_payload(self, payload: Mapping[str, Any]) -> None:
        self._save_json_payload(self.state_path, payload)
        self._pending_state_payload = None

    def _save_plan_payload(self, payload: Mapping[str, Any]) -> None:
        self._save_json_payload(self.plan_path, payload)

    def _save_json_payload(self, path: Path, payload: Mapping[str, Any]) -> None:
        tmp_path = path.with_suffix(f"{path.suffix}.tmp")
        try:
            tmp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            tmp_path.replace(path)
        except OSError:
            with contextlib.suppress(OSError):
                tmp_path.unlink()
            raise

    def _flush_pending_state_payload(self) -> bool:
        if self._pending_state_payload is None:
            return True
        payload = self._load_state_payload()
        try:
            self._save_state_payload(payload)
        except OSError as exc:
            self._last_status_error = str(exc)
            self.logger.exception("[kintai_auto_run] pending result state save failed; execution claim retained")
            return False
        return True

    def _prune_state_payload(self, payload: dict[str, Any], *, today: dt.date) -> None:
        cutoff = today - dt.timedelta(days=max(1, self.config.history_retention_days))
        payload["days"] = self._prune_entry_map(payload.get("days"), cutoff=cutoff)
        payload["manual_claims"] = self._prune_entry_map(payload.get("manual_claims"), cutoff=cutoff)
        payload["updated_at"] = self._utc_now().isoformat()

    def _prune_plan_payload(self, payload: dict[str, Any], *, today: dt.date) -> None:
        cutoff = today - dt.timedelta(days=max(1, self.config.history_retention_days))
        payload["days"] = self._prune_entry_map(payload.get("days"), cutoff=cutoff)
        payload["updated_at"] = self._utc_now().isoformat()

    def _prune_entry_map(self, raw: object, *, cutoff: dt.date) -> dict[str, dict[str, Any]]:
        if not isinstance(raw, Mapping):
            return {}
        pruned: dict[str, dict[str, Any]] = {}
        for key, value in raw.items():
            if not isinstance(key, str) or not isinstance(value, Mapping):
                continue
            try:
                run_date = dt.date.fromisoformat(key)
            except ValueError:
                continue
            if run_date < cutoff:
                continue
            pruned[key] = dict(value)
        return pruned

    def _plan_fingerprint(self, payload: Mapping[str, Any]) -> str:
        fingerprint = payload.get("fingerprint")
        if not isinstance(fingerprint, Mapping):
            return ""
        return json.dumps(dict(fingerprint), ensure_ascii=False, sort_keys=True)

    def _current_plan_fingerprint(self) -> str:
        kintai_config = self.build_kintai_config()
        schedule, schedule_error = self._load_schedule_document(kintai_config.shift_schedule_path)
        payload = {
            "schedule_error": schedule_error,
            "schedule_hash": self._hash_schedule(schedule),
            "shift_schedule_path": (kintai_config.shift_schedule_path or "").strip(),
            "window_start": self.config.window_start,
            "window_end": self.config.window_end,
            "timezone": self.config.timezone,
            "send_mail": self.config.send_mail,
            "default_start_time": kintai_config.start_time,
            "default_end_time": kintai_config.end_time,
            "default_break_minutes": kintai_config.break_minutes,
            "default_night_break_minutes": kintai_config.night_break_minutes,
            "default_workplace": kintai_config.workplace,
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)

    def _load_schedule_document(self, path: str) -> tuple[dict[str, Any] | None, str]:
        schedule_path = (path or "").strip()
        if not schedule_path:
            return None, "シフトJSONが未設定です。"
        return load_shift_schedule(schedule_path)

    def _hash_schedule(self, schedule: Mapping[str, Any] | None) -> str:
        if schedule is None:
            return ""
        encoded = json.dumps(dict(schedule), ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _refresh_plan_if_needed(self, now_local: dt.datetime) -> dict[str, Any]:
        plan = self._load_plan_payload()
        state = self._load_state_payload()
        current_fingerprint = self._current_plan_fingerprint()
        today = now_local.date()
        desired_end = today + dt.timedelta(days=_PLAN_HORIZON_DAYS)
        today_key = today.isoformat()
        plan_stale = self._plan_fingerprint(plan) != current_fingerprint
        latest_planned = self._latest_planned_date(plan)
        today_present = today_key in plan.get("days", {})
        need_refresh = (
            plan_stale
            or latest_planned is None
            or latest_planned < desired_end
            or not today_present
            or self._plan_has_completed_closing_ready(plan, state, today=today)
        )
        if not need_refresh:
            return plan

        refreshed = self._build_plan_payload(
            start_date=today,
            horizon_days=_PLAN_HORIZON_DAYS,
        )
        self._save_plan_payload(refreshed)
        return refreshed

    def _build_plan_payload(
        self,
        *,
        start_date: dt.date,
        horizon_days: int,
    ) -> dict[str, Any]:
        kintai_config = self.build_kintai_config()
        fingerprint = json.loads(self._current_plan_fingerprint())
        state = self._load_state_payload()
        days: dict[str, dict[str, Any]] = {}
        rng = random.Random()
        for offset in range(max(0, horizon_days) + 1):
            run_date = start_date + dt.timedelta(days=offset)
            decision = resolve_kintai_preflight(
                kintai_config,
                run_date=run_date,
                require_schedule=True,
                auto_run=True,
            )
            run_key = run_date.isoformat()
            if decision.skipped or decision.target_date is None:
                days[run_key] = {
                    "decision": "skip",
                    "reason": decision.reason,
                    "scheduled_for": "",
                    "target_date": "",
                    "target_work_dates": list(decision.target_work_dates),
                }
                continue
            completed_closing_reason = self._completed_closing_reason(
                state,
                decision,
                run_date=run_date,
            )
            if completed_closing_reason:
                closing_decision = decision.closing_decision
                if closing_decision is None:
                    raise RuntimeError("completed closing decision missing closing_decision")
                post_closing_assignments = tuple(
                    assignment
                    for assignment in decision.daily_work_assignments
                    if assignment.work_date > closing_decision.period_end
                )
                if not post_closing_assignments:
                    days[run_key] = {
                        "decision": "skip",
                        "reason": completed_closing_reason,
                        "scheduled_for": "",
                        "target_date": closing_decision.period_end.isoformat(),
                        "target_work_dates": list(closing_decision.target_work_dates),
                    }
                    continue
                decision_target_date = post_closing_assignments[-1].work_date
                decision_target_work_dates = [
                    assignment.work_date.isoformat()
                    for assignment in post_closing_assignments
                ]
            else:
                decision_target_date = decision.target_date
                decision_target_work_dates = list(decision.target_work_dates)
            scheduled_dt = choose_random_run_datetime(
                run_date,
                timezone_name=self.config.timezone,
                window_start=self.config.window_start,
                window_end=self.config.window_end,
                rng=rng,
            )
            days[run_key] = {
                "decision": "ready",
                "reason": "",
                "scheduled_for": scheduled_dt.isoformat(),
                "target_date": decision_target_date.isoformat(),
                "target_work_dates": decision_target_work_dates,
            }
        payload = self._default_plan_payload()
        payload["fingerprint"] = fingerprint
        payload["days"] = days
        self._prune_plan_payload(payload, today=start_date)
        return payload

    def _plan_has_completed_closing_ready(
        self,
        plan: Mapping[str, Any],
        state: Mapping[str, Any],
        *,
        today: dt.date,
    ) -> bool:
        days = plan.get("days")
        if not isinstance(days, Mapping):
            return False
        today_key = today.isoformat()
        for run_key, item in days.items():
            if not isinstance(run_key, str) or run_key < today_key or not isinstance(item, Mapping):
                continue
            if str(item.get("decision", "") or "") != "ready":
                continue
            try:
                run_date = dt.date.fromisoformat(run_key)
            except ValueError:
                continue
            target_date = self._parse_date(str(item.get("target_date", "") or ""))
            if target_date is None:
                continue
            target_work_dates = tuple(
                str(value)
                for value in item.get("target_work_dates", [])
                if value
            )
            if self._state_has_completed_closing(
                state,
                period_end=target_date,
                target_work_dates=target_work_dates,
                before_date=run_date,
            ):
                return True
        return False

    def _completed_closing_reason(
        self,
        state: Mapping[str, Any],
        decision: Any,
        *,
        run_date: dt.date,
    ) -> str:
        closing_decision = getattr(decision, "closing_decision", None)
        if closing_decision is None:
            return ""
        completed = self._state_has_completed_closing(
            state,
            period_end=closing_decision.period_end,
            target_work_dates=closing_decision.target_work_dates,
            before_date=run_date,
        )
        if not completed:
            return ""
        return (
            "締め申請済みの期間のため、同じ締め承認申請を再実行しません。"
            f" period_end={closing_decision.period_end.isoformat()}"
        )

    def _state_has_completed_closing(
        self,
        state: Mapping[str, Any],
        *,
        period_end: dt.date,
        target_work_dates: tuple[str, ...],
        before_date: dt.date | None = None,
    ) -> bool:
        days = state.get("days")
        if not isinstance(days, Mapping):
            return False
        expected_work_dates = {str(value) for value in target_work_dates if value}
        for run_key, item in days.items():
            if not isinstance(run_key, str) or not isinstance(item, Mapping):
                continue
            if before_date is not None:
                try:
                    recorded_run_date = dt.date.fromisoformat(run_key)
                except ValueError:
                    continue
                if recorded_run_date >= before_date:
                    continue
            if not self._state_entry_completes_closing(item):
                continue
            entry_target_date = self._parse_date(str(item.get("target_date", "") or ""))
            if entry_target_date != period_end:
                continue
            entry_work_dates = {
                str(value)
                for value in item.get("target_work_dates", [])
                if value
            }
            if expected_work_dates and entry_work_dates and entry_work_dates != expected_work_dates:
                continue
            return True
        return False

    def _state_entry_completes_closing(self, item: Mapping[str, Any]) -> bool:
        status = str(item.get("status", "") or "")
        if status not in {"success", "skip"}:
            return False
        reason = str(item.get("reason", "") or "")
        return any(marker in reason for marker in _CLOSING_COMPLETE_MARKERS)

    def _parse_date(self, raw: str) -> dt.date | None:
        try:
            return dt.date.fromisoformat(str(raw or "").strip())
        except ValueError:
            return None

    def _latest_planned_date(self, payload: Mapping[str, Any]) -> dt.date | None:
        latest: dt.date | None = None
        days = payload.get("days")
        if not isinstance(days, Mapping):
            return None
        for key in days:
            if not isinstance(key, str):
                continue
            try:
                run_date = dt.date.fromisoformat(key)
            except ValueError:
                continue
            if latest is None or run_date > latest:
                latest = run_date
        return latest

    def _next_scheduled_for(self, payload: Mapping[str, Any], *, today_key: str) -> str:
        days = payload.get("days")
        if not isinstance(days, Mapping):
            return ""
        next_values: list[str] = []
        for run_key, item in days.items():
            if not isinstance(run_key, str) or run_key < today_key or not isinstance(item, Mapping):
                continue
            if str(item.get("decision", "") or "") != "ready":
                continue
            scheduled_for = str(item.get("scheduled_for", "") or "")
            if scheduled_for:
                next_values.append(scheduled_for)
        return min(next_values) if next_values else ""

    def _last_state_entry(self, payload: Mapping[str, Any]) -> tuple[str, dict[str, Any]] | None:
        days = payload.get("days")
        if not isinstance(days, Mapping):
            return None
        latest: tuple[str, dict[str, Any]] | None = None
        for key, value in days.items():
            if not isinstance(key, str) or not isinstance(value, Mapping):
                continue
            if latest is None or key > latest[0]:
                latest = (key, dict(value))
        return latest

    def _parse_zoned_datetime(self, raw: str) -> dt.datetime | None:
        text = str(raw or "").strip()
        if not text:
            return None
        try:
            parsed = dt.datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(ZoneInfo(self.config.timezone))

    def _missing_credentials_reason(self, config: KintaiAutomationConfig) -> str:
        if config.corp_id.strip() and config.user_id.strip() and config.password:
            return ""
        return "勤怠自動実行の認証情報が未設定です。`KINTAI_CORP_ID`/`KINTAI_USER_ID`/`KINTAI_PASSWORD` を確認してください。"

    def _result_status(self, *, ok: bool, skipped: bool) -> str:
        if not ok:
            return "failure"
        if skipped:
            return "skip"
        return "success"

    def _manual_claim_blocks_auto_run(self, manual_claim: object) -> bool:
        if not isinstance(manual_claim, Mapping):
            return False
        if "blocks_auto_run" in manual_claim:
            return bool(manual_claim.get("blocks_auto_run"))
        status = str(manual_claim.get("status", "") or "")
        return bool(manual_claim.get("request_send_mail")) and status == "success"

    def _record_auto_state(
        self,
        *,
        run_date: dt.date,
        status: str,
        source: str,
        reason: str,
        scheduled_for: str,
        target_date: str,
        target_work_dates: tuple[str, ...],
        send_mail: bool,
        sent_mail: bool,
        screenshot_path: str = "",
        record_audit: bool = True,
        retain_on_failure: bool = False,
    ) -> None:
        state = self._load_state_payload()
        days = dict(state["days"])
        run_key = run_date.isoformat()
        days[run_key] = {
            "status": status,
            "source": source,
            "reason": reason,
            "scheduled_for": scheduled_for,
            "target_date": target_date,
            "target_work_dates": list(target_work_dates),
            "send_mail": bool(send_mail),
            "sent_mail": bool(sent_mail),
            "screenshot_path": screenshot_path,
            "updated_at": self._utc_now().isoformat(),
        }
        state["days"] = days
        self._prune_state_payload(state, today=run_date)
        try:
            self._save_state_payload(state)
        except OSError:
            if retain_on_failure:
                self._pending_state_payload = state
            raise
        if not record_audit:
            return
        self._record_audit(
            result=status,
            detail=(
                f"run_date={run_key} source={source} target_date={target_date or '-'} "
                f"scheduled_for={scheduled_for or '-'} send_mail={send_mail} "
                f"reason={_compact_reason(reason, max_chars=140)}"
            ),
        )

    def _record_execution_result(
        self,
        *,
        run_date: dt.date,
        status: str,
        reason: str,
        scheduled_for: str,
        target_date: str,
        target_work_dates: tuple[str, ...],
        sent_mail: bool,
        screenshot_path: str = "",
    ) -> bool:
        try:
            self._record_auto_state(
                run_date=run_date,
                status=status,
                source="auto_run",
                reason=reason,
                scheduled_for=scheduled_for,
                target_date=target_date,
                target_work_dates=target_work_dates,
                send_mail=self.config.send_mail,
                sent_mail=sent_mail,
                screenshot_path=screenshot_path,
                retain_on_failure=True,
            )
        except OSError as exc:
            self._last_status_error = str(exc)
            self.logger.exception(
                "[kintai_auto_run] result state save failed; execution claim retained run_date=%s status=%s",
                run_date.isoformat(),
                status,
            )
            return False
        return True

    def _record_audit(self, *, result: str, detail: str) -> None:
        if self.audit_recorder is None:
            return
        self.audit_recorder(
            user_id=0,
            command="kintai_auto_run",
            result=result,
            detail=detail,
        )

    async def _notify_failure(
        self,
        *,
        run_date: str,
        status: str,
        reason: str,
        scheduled_for: str,
        target_date: str,
        target_work_dates: tuple[str, ...],
        screenshot_path: str,
    ) -> None:
        body_lines = [
            "[kintai_auto_run failure]",
            f"status={status}",
            f"run_date={run_date}",
            f"target_date={target_date or '-'}",
            f"target_work_dates={','.join(target_work_dates) if target_work_dates else '-'}",
            f"scheduled_for={scheduled_for or '-'}",
            f"send_mail={self.config.send_mail}",
            f"reason={_compact_reason(reason, max_chars=400)}",
            f"screenshot={describe_kintai_screenshot(screenshot_path)}",
        ]
        channel_notified = False
        email_notified = False

        if self.config.channel_id > 0:
            try:
                channel = self.discord_client.get_channel(self.config.channel_id)
                if channel is None:
                    channel = await self.discord_client.fetch_channel(self.config.channel_id)
                await channel.send("\n".join(body_lines))
                channel_notified = True
            except Exception:
                self.logger.exception(
                    "[kintai_auto_run] failure notification failed channel_id=%s run_date=%s",
                    self.config.channel_id,
                    run_date,
                )
        else:
            self.logger.warning(
                "[kintai_auto_run] discord failure notification skipped because channel is not configured"
            )

        if self.failure_email_sender is not None:
            try:
                email_notified = await self.failure_email_sender(
                    run_date=run_date,
                    status=status,
                    reason=reason,
                    scheduled_for=scheduled_for,
                    target_date=target_date,
                    target_work_dates=target_work_dates,
                    screenshot_path=screenshot_path,
                )
            except Exception:
                self.logger.exception(
                    "[kintai_auto_run] failure email notification failed run_date=%s",
                    run_date,
                )

        if not channel_notified and not email_notified:
            self.logger.warning(
                "[kintai_auto_run] no failure notification channel succeeded run_date=%s",
                run_date,
            )
