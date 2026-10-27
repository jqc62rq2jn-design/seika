from __future__ import annotations

import asyncio
import datetime as dt
import errno
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from kintai_automation import KintaiAutomationConfig, KintaiRunResult
from kintai_auto_run_service import (
    KintaiAutoRunConfig,
    KintaiAutoRunService,
    choose_random_run_datetime,
)


class _FakeChannel:
    def __init__(self) -> None:
        self.messages: list[str] = []

    async def send(self, text: str) -> None:
        self.messages.append(text)


class _FakeDiscordClient:
    def __init__(self, channels: dict[int, _FakeChannel]) -> None:
        self.channels = channels

    def get_channel(self, channel_id: int) -> _FakeChannel | None:
        return self.channels.get(channel_id)

    async def fetch_channel(self, channel_id: int) -> _FakeChannel:
        return self.channels[channel_id]


def _write_schedule(path: Path, *, include_target: bool, target_work_date: str) -> None:
    schedule = {
        "months": [
            {
                "version": 1,
                "updated_at": "2026-03-01T00:00:00+09:00",
                "target_month": "2026-03",
                "shift_templates": {
                    "N": {"start_time": "2000", "end_time": "3200"}
                },
                "entries": (
                    [{"work_date": target_work_date, "shift": "N"}]
                    if include_target
                    else [{"work_date": "2026-03-10", "shift": "N"}]
                ),
            },
            {
                "version": 1,
                "updated_at": "2026-03-20T00:00:00+09:00",
                "target_month": "2026-04",
                "shift_templates": {
                    "N": {"start_time": "2000", "end_time": "3200"}
                },
                "entries": [{"work_date": "2026-04-01", "shift": "N"}],
            },
        ]
    }
    path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")


class KintaiAutoRunServiceTests(unittest.IsolatedAsyncioTestCase):
    def _build_service(
        self,
        *,
        tmp_dir: str,
        include_target: bool = True,
        target_work_date: str | None = None,
        send_mail: bool = True,
        execute_result: KintaiRunResult | None = None,
        failure_email_sender: AsyncMock | None = None,
    ) -> tuple[KintaiAutoRunService, AsyncMock, _FakeChannel, AsyncMock]:
        schedule_path = Path(tmp_dir) / "shift_schedule.json"
        _write_schedule(
            schedule_path,
            include_target=include_target,
            target_work_date=target_work_date or "2026-03-02",
        )
        channel = _FakeChannel()
        execute_run = AsyncMock(
            return_value=execute_result
            or KintaiRunResult(
                ok=True,
                skipped=False,
                sent_mail=send_mail,
                reason="ok",
                final_url="",
                screenshot_path="data/kintai/test.png",
                dialogs=(),
                source="auto_run",
            )
        )
        email_sender = failure_email_sender or AsyncMock(return_value=True)
        service = KintaiAutoRunService(
            discord_client=_FakeDiscordClient({456: channel}),
            config=KintaiAutoRunConfig(
                enabled=True,
                window_start="08:30",
                window_end="09:00",
                timezone="Asia/Tokyo",
                weekdays=(0, 1, 2, 3, 4),
                send_mail=send_mail,
                channel_id=456,
                state_path=str(Path(tmp_dir) / "kintai_auto_run_state.json"),
                plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                history_retention_days=90,
                poll_seconds=15,
            ),
            build_kintai_config=lambda: KintaiAutomationConfig(
                login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                corp_id="corp",
                user_id="user",
                password="pw",
                shift_schedule_path=str(schedule_path),
                final_mail_send_enabled=True,
            ),
            execute_run=execute_run,
            execution_lock=asyncio.Lock(),
            audit_recorder=lambda **_kwargs: None,
            failure_email_sender=email_sender,
        )
        return service, execute_run, channel, email_sender

    def _pin_today_schedule(self, service: KintaiAutoRunService, *, now: dt.datetime) -> None:
        refresh_at = now.replace(hour=8, minute=0, second=0, microsecond=0)
        service._refresh_plan_if_needed(refresh_at)
        plan = service._load_plan_payload()
        plan["days"][now.date().isoformat()]["scheduled_for"] = now.replace(
            hour=8,
            minute=30,
            second=0,
            microsecond=0,
        ).isoformat()
        service._save_plan_payload(plan)

    def _patch_state_io_failure(
        self,
        service: KintaiAutoRunService,
        *,
        method_name: str,
        failure_from: int,
        error_factory,
    ):
        original = getattr(Path, method_name)
        state_tmp_path = service.state_path.with_suffix(f"{service.state_path.suffix}.tmp")
        attempts = 0

        def fail_state_io(path: Path, *args, **kwargs):
            nonlocal attempts
            if Path(path) == state_tmp_path:
                attempts += 1
                if attempts >= failure_from:
                    raise error_factory()
            return original(path, *args, **kwargs)

        return patch.object(Path, method_name, new=fail_state_io)

    def test_choose_random_run_datetime_stays_within_window(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        run_date = dt.date(2026, 3, 3)
        scheduled = choose_random_run_datetime(
            run_date,
            timezone_name="Asia/Tokyo",
            window_start="08:30",
            window_end="09:00",
        )

        self.assertGreaterEqual(scheduled, dt.datetime(2026, 3, 3, 8, 30, tzinfo=tz))
        self.assertLessEqual(scheduled, dt.datetime(2026, 3, 3, 9, 0, tzinfo=tz))

    async def test_maybe_tick_executes_on_weekend_when_shift_exists(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, _channel, _email_sender = self._build_service(
                tmp_dir=tmp_dir,
                target_work_date="2026-03-13",
            )
            now = dt.datetime(2026, 3, 14, 8, 40, tzinfo=tz)
            self._pin_today_schedule(service, now=now)

            await service.maybe_tick(now=now)

            execute_run.assert_awaited_once()
            snapshot = service.status_snapshot(now=dt.datetime(2026, 3, 14, 8, 41, tzinfo=tz))
            self.assertEqual(snapshot.today_status, "success")

    async def test_execution_claim_io_failures_do_not_start_auto_run(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        failures = (
            (
                "permission_denied",
                "write_text",
                lambda: PermissionError(errno.EACCES, "denied"),
            ),
            ("disk_full", "write_text", lambda: OSError(errno.ENOSPC, "disk full")),
            (
                "replace_failure",
                "replace",
                lambda: OSError(errno.EIO, "replace failed"),
            ),
        )

        for name, method_name, error_factory in failures:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp_dir:
                service, execute_run, _channel, _email_sender = self._build_service(tmp_dir=tmp_dir)
                now = dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz)
                self._pin_today_schedule(service, now=now)

                with (
                    self._patch_state_io_failure(
                        service,
                        method_name=method_name,
                        failure_from=1,
                        error_factory=error_factory,
                    ),
                    self.assertLogs("kintai_auto_run_service", level="ERROR"),
                ):
                    first = await service.maybe_tick(now=now)
                    second = await service.maybe_tick(now=now)

                self.assertFalse(first)
                self.assertFalse(second)
                execute_run.assert_not_awaited()
                self.assertFalse(service.state_path.exists())
                self.assertFalse(service.state_path.with_suffix(f"{service.state_path.suffix}.tmp").exists())

                third = await service.maybe_tick(now=now)
                fourth = await service.maybe_tick(now=now)

                self.assertTrue(third)
                self.assertFalse(fourth)
                execute_run.assert_awaited_once()
                saved = json.loads(service.state_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["days"]["2026-03-03"]["status"], "success")

    async def test_result_state_io_failures_do_not_repeat_auto_run(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        failures = (
            (
                "permission_denied",
                "write_text",
                lambda: PermissionError(errno.EACCES, "denied"),
            ),
            ("disk_full", "write_text", lambda: OSError(errno.ENOSPC, "disk full")),
            (
                "replace_failure",
                "replace",
                lambda: OSError(errno.EIO, "replace failed"),
            ),
        )

        for name, method_name, error_factory in failures:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp_dir:
                service, execute_run, _channel, _email_sender = self._build_service(tmp_dir=tmp_dir)
                now = dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz)
                self._pin_today_schedule(service, now=now)

                with (
                    self._patch_state_io_failure(
                        service,
                        method_name=method_name,
                        failure_from=2,
                        error_factory=error_factory,
                    ),
                    self.assertLogs("kintai_auto_run_service", level="ERROR"),
                ):
                    first = await service.maybe_tick(now=now)
                    second = await service.maybe_tick(now=now)
                    (
                        restarted,
                        restarted_execute,
                        _restarted_channel,
                        _restarted_email,
                    ) = self._build_service(tmp_dir=tmp_dir)
                    after_restart = await restarted.maybe_tick(now=now)

                self.assertTrue(first)
                self.assertFalse(second)
                self.assertFalse(after_restart)
                execute_run.assert_awaited_once()
                restarted_execute.assert_not_awaited()
                self.assertEqual(service.status_snapshot(now=now).today_status, "success")
                on_disk = json.loads(service.state_path.read_text(encoding="utf-8"))
                self.assertEqual(on_disk["days"]["2026-03-03"]["status"], "started")
                self.assertFalse(service.state_path.with_suffix(f"{service.state_path.suffix}.tmp").exists())

                after_recovery = await service.maybe_tick(now=now)

                self.assertFalse(after_recovery)
                execute_run.assert_awaited_once()
                saved = json.loads(service.state_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["days"]["2026-03-03"]["status"], "success")

    async def test_result_state_failure_does_not_repeat_failure_notifications(
        self,
    ) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, channel, email_sender = self._build_service(
                tmp_dir=tmp_dir,
                execute_result=KintaiRunResult(
                    ok=False,
                    skipped=False,
                    sent_mail=False,
                    reason="login failed",
                    final_url="",
                    screenshot_path="",
                    dialogs=(),
                    source="auto_run",
                ),
            )
            now = dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz)
            self._pin_today_schedule(service, now=now)

            with (
                self._patch_state_io_failure(
                    service,
                    method_name="write_text",
                    failure_from=2,
                    error_factory=lambda: OSError(errno.ENOSPC, "disk full"),
                ),
                self.assertLogs("kintai_auto_run_service", level="ERROR"),
            ):
                first = await service.maybe_tick(now=now)
                second = await service.maybe_tick(now=now)

            self.assertTrue(first)
            self.assertFalse(second)
            execute_run.assert_awaited_once()
            self.assertEqual(len(channel.messages), 1)
            email_sender.assert_awaited_once()

            after_recovery = await service.maybe_tick(now=now)

            self.assertFalse(after_recovery)
            execute_run.assert_awaited_once()
            self.assertEqual(len(channel.messages), 1)
            email_sender.assert_awaited_once()
            saved = json.loads(service.state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["days"]["2026-03-03"]["status"], "failure")

    async def test_maybe_tick_records_skip_without_running_when_plan_is_skip(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, _channel, _email_sender = self._build_service(
                tmp_dir=tmp_dir,
                include_target=False,
            )

            await service.maybe_tick(now=dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz))

            execute_run.assert_not_awaited()
            snapshot = service.status_snapshot(now=dt.datetime(2026, 3, 3, 8, 41, tzinfo=tz))
            self.assertEqual(snapshot.today_status, "skip")

    async def test_dry_run_manual_claim_does_not_prevent_auto_run(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, _channel, _email_sender = self._build_service(tmp_dir=tmp_dir)
            now = dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz)
            self._pin_today_schedule(service, now=now)
            service.record_manual_claim(
                source="slash_test",
                request_send_mail=False,
                ok=True,
                skipped=False,
                reason="manual dry run",
                now=dt.datetime(2026, 3, 3, 7, 0, tzinfo=tz),
            )

            await service.maybe_tick(now=now)

            execute_run.assert_awaited_once()
            snapshot = service.status_snapshot(now=dt.datetime(2026, 3, 3, 8, 41, tzinfo=tz))
            self.assertEqual(snapshot.today_status, "success")

    async def test_successful_manual_claim_prevents_auto_run(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, _channel, _email_sender = self._build_service(tmp_dir=tmp_dir)
            now = dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz)
            self._pin_today_schedule(service, now=now)
            service.record_manual_claim(
                source="slash",
                request_send_mail=True,
                ok=True,
                skipped=False,
                reason="manual ok",
                now=dt.datetime(2026, 3, 3, 7, 0, tzinfo=tz),
            )

            await service.maybe_tick(now=now)

            execute_run.assert_not_awaited()
            snapshot = service.status_snapshot(now=dt.datetime(2026, 3, 3, 8, 41, tzinfo=tz))
            self.assertEqual(snapshot.today_status, "skip")

    async def test_manual_recovery_clears_failure_without_resubmitting(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        for send_mail, ok, covered in ((True, True, True), (False, True, True),
                                       (True, False, True), (True, True, False)):
            with self.subTest(send_mail=send_mail, ok=ok, covered=covered):
                with tempfile.TemporaryDirectory() as tmp_dir:
                    service, execute_run, _, _ = self._build_service(tmp_dir=tmp_dir)
                    now = dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz)
                    self._pin_today_schedule(service, now=now)
                    service.record_manual_claim(source="preview", request_send_mail=False,
                                                ok=True, skipped=False, reason="preview", now=now)
                    state = service._load_state_payload()
                    targets = state["manual_claims"]["2026-03-03"]["target_work_dates"]
                    previous = {"status": "failure", "reason": "network disconnected",
                                "target_work_dates": targets if covered else ["2026-01-01"]}
                    state["days"]["2026-03-03"] = previous
                    service._save_state_payload(state)
                    service.record_manual_claim(source="recovery", request_send_mail=send_mail,
                                                ok=ok, skipped=False, reason="recovered", now=now)
                    snapshot = service.status_snapshot(now=now)
                    self.assertEqual(snapshot.today_status,
                                     "success" if send_mail and ok and covered else "failure")
                    if send_mail and ok and covered:
                        self.assertEqual(service._load_state_payload()["days"]["2026-03-03"]
                                         ["previous_attempt"], previous)
                    await service.maybe_tick(now=now)
                    execute_run.assert_not_awaited()

    async def test_failed_manual_claim_does_not_prevent_auto_run(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, _channel, _email_sender = self._build_service(tmp_dir=tmp_dir)
            now = dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz)
            self._pin_today_schedule(service, now=now)
            service.record_manual_claim(
                source="slash",
                request_send_mail=True,
                ok=False,
                skipped=False,
                reason="manual failed",
                now=dt.datetime(2026, 3, 3, 7, 0, tzinfo=tz),
            )

            await service.maybe_tick(now=now)

            execute_run.assert_awaited_once()
            snapshot = service.status_snapshot(now=dt.datetime(2026, 3, 3, 8, 41, tzinfo=tz))
            self.assertEqual(snapshot.today_status, "success")

    async def test_maybe_tick_does_not_catch_up_after_window(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, _channel, _email_sender = self._build_service(tmp_dir=tmp_dir)

            await service.maybe_tick(now=dt.datetime(2026, 3, 3, 9, 5, tzinfo=tz))

            execute_run.assert_not_awaited()
            snapshot = service.status_snapshot(now=dt.datetime(2026, 3, 3, 9, 6, tzinfo=tz))
            self.assertEqual(snapshot.today_status, "skip")

    async def test_maybe_tick_executes_and_notifies_on_failure(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            screenshot_path = Path(tmp_dir) / "private" / "failure.png"
            screenshot_path.parent.mkdir(parents=True, exist_ok=True)
            screenshot_path.write_text("png", encoding="utf-8")
            service, execute_run, channel, email_sender = self._build_service(
                tmp_dir=tmp_dir,
                execute_result=KintaiRunResult(
                    ok=False,
                    skipped=False,
                    sent_mail=False,
                    reason="login failed",
                    final_url="",
                    screenshot_path=str(screenshot_path),
                    dialogs=(),
                    source="auto_run",
                ),
            )
            service._refresh_plan_if_needed(dt.datetime(2026, 3, 3, 8, 0, tzinfo=tz))
            plan = service._load_plan_payload()
            plan["days"]["2026-03-03"]["scheduled_for"] = dt.datetime(
                2026,
                3,
                3,
                8,
                30,
                tzinfo=tz,
            ).isoformat()
            service._save_plan_payload(plan)

            await service.maybe_tick(now=dt.datetime(2026, 3, 3, 8, 45, tzinfo=tz))

            execute_run.assert_awaited_once()
            self.assertEqual(len(channel.messages), 1)
            self.assertIn("[kintai_auto_run failure]", channel.messages[0])
            self.assertIn("screenshot=取得済み", channel.messages[0])
            self.assertNotIn(str(screenshot_path), channel.messages[0])
            email_sender.assert_awaited_once()
            snapshot = service.status_snapshot(now=dt.datetime(2026, 3, 3, 8, 46, tzinfo=tz))
            self.assertEqual(snapshot.today_status, "failure")

    async def test_failure_email_is_sent_even_when_discord_channel_is_not_configured(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, channel, email_sender = self._build_service(
                tmp_dir=tmp_dir,
                execute_result=KintaiRunResult(
                    ok=False,
                    skipped=False,
                    sent_mail=False,
                    reason="login failed",
                    final_url="",
                    screenshot_path="",
                    dialogs=(),
                    source="auto_run",
                ),
            )
            service.config = KintaiAutoRunConfig(
                **{
                    **service.config.__dict__,
                    "channel_id": 0,
                }
            )
            self._pin_today_schedule(
                service,
                now=dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz),
            )

            await service.maybe_tick(now=dt.datetime(2026, 3, 3, 8, 45, tzinfo=tz))

            execute_run.assert_awaited_once()
            self.assertEqual(channel.messages, [])
            email_sender.assert_awaited_once()

    async def test_maybe_tick_builds_today_plan_after_window_start_when_plan_is_missing(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service, execute_run, _channel, _email_sender = self._build_service(tmp_dir=tmp_dir, send_mail=True)
            scheduled = dt.datetime(2026, 3, 3, 8, 30, tzinfo=tz)

            with patch(
                "kintai_auto_run_service.choose_random_run_datetime",
                return_value=scheduled,
            ):
                ran = await service.maybe_tick(now=dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz))

            self.assertTrue(ran)
            execute_run.assert_awaited_once()
            plan = service._load_plan_payload()
            self.assertIn("2026-03-03", plan["days"])
            self.assertEqual(plan["days"]["2026-03-03"]["decision"], "ready")

    async def test_refresh_preserves_today_when_fingerprint_changes_after_window_start(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            service1, _execute_run1, _channel1, _email_sender1 = self._build_service(tmp_dir=tmp_dir, send_mail=True)
            scheduled = dt.datetime(2026, 3, 3, 8, 30, tzinfo=tz)
            with patch(
                "kintai_auto_run_service.choose_random_run_datetime",
                return_value=scheduled,
            ):
                service1._refresh_plan_if_needed(dt.datetime(2026, 3, 3, 8, 0, tzinfo=tz))

            service2, execute_run2, _channel2, _email_sender2 = self._build_service(tmp_dir=tmp_dir, send_mail=False)
            with patch(
                "kintai_auto_run_service.choose_random_run_datetime",
                return_value=scheduled,
            ):
                ran = await service2.maybe_tick(now=dt.datetime(2026, 3, 3, 8, 40, tzinfo=tz))

            self.assertTrue(ran)
            execute_run2.assert_awaited_once()
            plan = service2._load_plan_payload()
            self.assertIn("2026-03-03", plan["days"])
            snapshot = service2.status_snapshot(now=dt.datetime(2026, 3, 3, 8, 41, tzinfo=tz))
            self.assertIn(snapshot.today_status, {"success", "done"})

    def test_refresh_plan_marks_first_half_close_day_ready_without_daily_target(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-03-01T00:00:00+09:00",
                        "target_month": "2026-03",
                        "shift_templates": {
                            "D": {"start_time": "0900", "end_time": "1800"},
                        },
                        "entries": [
                            {"work_date": "2026-03-02", "shift": "D"},
                            {"work_date": "2026-03-10", "shift": "D"},
                        ],
                    }
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(Path(tmp_dir) / "kintai_auto_run_state.json"),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 3, 16, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-03-16"]["decision"], "ready")
            self.assertEqual(plan["days"]["2026-03-16"]["target_date"], "2026-03-15")
            self.assertEqual(plan["days"]["2026-03-16"]["target_work_dates"], ["2026-03-02", "2026-03-10"])

    def test_refresh_plan_keeps_first_half_close_ready_after_16th(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-03-01T00:00:00+09:00",
                        "target_month": "2026-03",
                        "shift_templates": {
                            "D": {"start_time": "0900", "end_time": "1800"},
                        },
                        "entries": [
                            {"work_date": "2026-03-02", "shift": "D"},
                            {"work_date": "2026-03-10", "shift": "D"},
                        ],
                    }
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(Path(tmp_dir) / "kintai_auto_run_state.json"),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 3, 18, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-03-18"]["decision"], "ready")
            self.assertEqual(plan["days"]["2026-03-18"]["target_date"], "2026-03-15")
            self.assertEqual(plan["days"]["2026-03-18"]["target_work_dates"], ["2026-03-02", "2026-03-10"])

    def test_refresh_plan_marks_first_half_close_ready_before_16th_when_no_future_shift(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-03-01T00:00:00+09:00",
                        "target_month": "2026-03",
                        "shift_templates": {
                            "D": {"start_time": "0900", "end_time": "1800"},
                        },
                        "entries": [
                            {"work_date": "2026-03-02", "shift": "D"},
                            {"work_date": "2026-03-12", "shift": "D"},
                        ],
                    }
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(Path(tmp_dir) / "kintai_auto_run_state.json"),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 3, 12, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-03-12"]["decision"], "ready")
            self.assertEqual(plan["days"]["2026-03-12"]["target_date"], "2026-03-12")
            self.assertEqual(plan["days"]["2026-03-12"]["target_work_dates"], ["2026-03-02", "2026-03-12"])

    def test_refresh_plan_prioritizes_first_half_close_over_later_daily_assignment(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-03-01T00:00:00+09:00",
                        "target_month": "2026-03",
                        "shift_templates": {
                            "D": {"start_time": "0900", "end_time": "1800"},
                        },
                        "entries": [
                            {"work_date": "2026-03-02", "shift": "D"},
                            {"work_date": "2026-03-10", "shift": "D"},
                            {"work_date": "2026-03-17", "shift": "D"},
                        ],
                    }
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(Path(tmp_dir) / "kintai_auto_run_state.json"),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 3, 18, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-03-18"]["decision"], "ready")
            self.assertEqual(plan["days"]["2026-03-18"]["target_date"], "2026-03-15")
            self.assertEqual(plan["days"]["2026-03-18"]["target_work_dates"], ["2026-03-02", "2026-03-10"])

    def test_refresh_plan_marks_second_half_close_day_ready_without_daily_target(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-03-01T00:00:00+09:00",
                        "target_month": "2026-03",
                        "shift_templates": {
                            "D": {"start_time": "0900", "end_time": "1800"},
                        },
                        "entries": [
                            {"work_date": "2026-03-20", "shift": "D"},
                            {"work_date": "2026-03-30", "shift": "D"},
                        ],
                    }
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(Path(tmp_dir) / "kintai_auto_run_state.json"),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 4, 1, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-04-01"]["decision"], "ready")
            self.assertEqual(plan["days"]["2026-04-01"]["target_date"], "2026-03-31")
            self.assertEqual(plan["days"]["2026-04-01"]["target_work_dates"], ["2026-03-20", "2026-03-30"])

    def test_refresh_plan_keeps_second_half_close_ready_after_month_start(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-03-01T00:00:00+09:00",
                        "target_month": "2026-03",
                        "shift_templates": {
                            "D": {"start_time": "0900", "end_time": "1800"},
                        },
                        "entries": [
                            {"work_date": "2026-03-20", "shift": "D"},
                            {"work_date": "2026-03-30", "shift": "D"},
                        ],
                    }
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(Path(tmp_dir) / "kintai_auto_run_state.json"),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 4, 5, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-04-05"]["decision"], "ready")
            self.assertEqual(plan["days"]["2026-04-05"]["target_date"], "2026-03-31")
            self.assertEqual(plan["days"]["2026-04-05"]["target_work_dates"], ["2026-03-20", "2026-03-30"])

    def test_refresh_plan_skips_completed_second_half_close(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-03-01T00:00:00+09:00",
                        "target_month": "2026-03",
                        "shift_templates": {
                            "D": {"start_time": "0900", "end_time": "1800"},
                        },
                        "entries": [
                            {"work_date": "2026-03-20", "shift": "D"},
                            {"work_date": "2026-03-30", "shift": "D"},
                        ],
                    }
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            state_path = Path(tmp_dir) / "kintai_auto_run_state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "updated_at": "2026-04-01T00:00:00+00:00",
                        "days": {
                            "2026-04-01": {
                                "status": "success",
                                "source": "auto_run",
                                "reason": "必要な勤怠は申請済みで、締め承認申請が完了しました。",
                                "scheduled_for": "2026-04-01T08:30:00+09:00",
                                "target_date": "2026-03-31",
                                "target_work_dates": ["2026-03-20", "2026-03-30"],
                                "send_mail": True,
                                "sent_mail": True,
                                "screenshot_path": "",
                            }
                        },
                        "manual_claims": {},
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(state_path),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 4, 5, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-04-05"]["decision"], "skip")
            self.assertEqual(plan["days"]["2026-04-05"]["target_date"], "2026-03-31")
            self.assertEqual(plan["days"]["2026-04-05"]["target_work_dates"], ["2026-03-20", "2026-03-30"])
            self.assertIn("同じ締め承認申請を再実行しません", plan["days"]["2026-04-05"]["reason"])

    def test_refresh_plan_skips_completed_first_half_close(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-03-01T00:00:00+09:00",
                        "target_month": "2026-03",
                        "shift_templates": {
                            "D": {"start_time": "0900", "end_time": "1800"},
                        },
                        "entries": [
                            {"work_date": "2026-03-02", "shift": "D"},
                            {"work_date": "2026-03-10", "shift": "D"},
                        ],
                    }
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            state_path = Path(tmp_dir) / "kintai_auto_run_state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "updated_at": "2026-03-16T00:00:00+00:00",
                        "days": {
                            "2026-03-16": {
                                "status": "success",
                                "source": "auto_run",
                                "reason": "必要な勤怠は申請済みで、締め承認申請が完了しました。",
                                "scheduled_for": "2026-03-16T08:30:00+09:00",
                                "target_date": "2026-03-15",
                                "target_work_dates": ["2026-03-02", "2026-03-10"],
                                "send_mail": True,
                                "sent_mail": True,
                                "screenshot_path": "",
                            }
                        },
                        "manual_claims": {},
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(state_path),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 3, 18, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-03-18"]["decision"], "skip")
            self.assertEqual(plan["days"]["2026-03-18"]["target_date"], "2026-03-15")
            self.assertEqual(plan["days"]["2026-03-18"]["target_work_dates"], ["2026-03-02", "2026-03-10"])
            self.assertIn("同じ締め承認申請を再実行しません", plan["days"]["2026-03-18"]["reason"])

    def test_refresh_plan_keeps_post_closing_daily_ready_after_completed_close(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule = {
                "months": [
                    {
                        "version": 1,
                        "updated_at": "2026-05-01T00:00:00+09:00",
                        "target_month": "2026-05",
                        "shift_templates": {
                            "N": {"start_time": "2000", "end_time": "3200"},
                        },
                        "entries": [
                            {"work_date": "2026-05-16", "shift": "N"},
                            {"work_date": "2026-05-31", "shift": "N"},
                        ],
                    },
                    {
                        "version": 1,
                        "updated_at": "2026-06-01T00:00:00+09:00",
                        "target_month": "2026-06",
                        "shift_templates": {
                            "N": {"start_time": "2000", "end_time": "3200"},
                        },
                        "entries": [
                            {"work_date": "2026-06-01", "shift": "N"},
                            {"work_date": "2026-06-08", "shift": "N"},
                        ],
                    },
                ]
            }
            schedule_path.write_text(json.dumps(schedule, ensure_ascii=False, indent=2), encoding="utf-8")
            state_path = Path(tmp_dir) / "kintai_auto_run_state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "updated_at": "2026-06-01T00:00:00+00:00",
                        "days": {
                            "2026-06-01": {
                                "status": "success",
                                "source": "auto_run",
                                "reason": "不足分の勤怠処理と締め承認申請が完了しました。",
                                "scheduled_for": "2026-06-01T08:30:00+09:00",
                                "target_date": "2026-05-31",
                                "target_work_dates": ["2026-05-16", "2026-05-31"],
                                "send_mail": True,
                                "sent_mail": True,
                                "screenshot_path": "",
                            }
                        },
                        "manual_claims": {},
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            channel = _FakeChannel()
            service = KintaiAutoRunService(
                discord_client=_FakeDiscordClient({456: channel}),
                config=KintaiAutoRunConfig(
                    enabled=True,
                    window_start="08:30",
                    window_end="09:00",
                    timezone="Asia/Tokyo",
                    weekdays=(0, 1, 2, 3, 4),
                    send_mail=True,
                    channel_id=456,
                    state_path=str(state_path),
                    plan_path=str(Path(tmp_dir) / "kintai_auto_run_plan.json"),
                    history_retention_days=90,
                    poll_seconds=15,
                ),
                build_kintai_config=lambda: KintaiAutomationConfig(
                    login_url="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                    final_mail_send_enabled=True,
                ),
                execute_run=AsyncMock(),
                execution_lock=asyncio.Lock(),
                audit_recorder=lambda **_kwargs: None,
            )

            service._refresh_plan_if_needed(dt.datetime(2026, 6, 10, 8, 0, tzinfo=tz))

            plan = service._load_plan_payload()
            self.assertEqual(plan["days"]["2026-06-10"]["decision"], "ready")
            self.assertEqual(plan["days"]["2026-06-10"]["target_date"], "2026-06-08")
            self.assertEqual(plan["days"]["2026-06-10"]["target_work_dates"], ["2026-06-01", "2026-06-08"])


if __name__ == "__main__":
    unittest.main()
