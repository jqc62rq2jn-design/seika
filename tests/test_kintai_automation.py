from __future__ import annotations

import datetime as dt
import unittest

from kintai_automation import (
    add_minutes_to_hhmm,
    contains_kintai_trigger,
    derive_effective_apply_offset_days,
    format_unexpected_kintai_error,
    is_allowed_kintai_url,
    is_execution_context_destroyed_error,
    is_shift_schedule_current_for_run_date,
    select_shift_schedule_for_run_date,
)


class KintaiAutomationHelpersTests(unittest.TestCase):
    def test_contains_kintai_trigger_matches_phrase(self) -> None:
        self.assertTrue(contains_kintai_trigger("今日も勤怠つけといてお願いします", ("勤怠つけといて",)))
        self.assertFalse(contains_kintai_trigger("今日はよろしく", ("勤怠つけといて",)))

    def test_is_allowed_kintai_url_accepts_known_paths(self) -> None:
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPPLGN01/staff/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP02/apply/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP03/cloApply/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP01/dailyApply/0/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP01/closetermApply/0/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP04/send/"))
        self.assertFalse(is_allowed_kintai_url("https://e-timecard.ne.jp/s/OTHER/path"))
        self.assertFalse(is_allowed_kintai_url("https://example.com/s/EPPLGN01/staff/"))

    def test_execution_context_destroyed_error_detection(self) -> None:
        err = RuntimeError("Page.evaluate: Execution context was destroyed, most likely because of a navigation")
        self.assertTrue(is_execution_context_destroyed_error(err))
        self.assertFalse(is_execution_context_destroyed_error(RuntimeError("network timeout")))

    def test_format_unexpected_kintai_error_for_context_destroyed(self) -> None:
        err = RuntimeError("Page.evaluate: Execution context was destroyed, most likely because of a navigation")
        reason = format_unexpected_kintai_error(err)
        self.assertIn("画面遷移中に操作が重なりました", reason)
        self.assertIn("Execution context was destroyed", reason)

    def test_add_minutes_to_hhmm_handles_24plus_time(self) -> None:
        self.assertEqual(add_minutes_to_hhmm("3200", 10), "3210")
        self.assertEqual(add_minutes_to_hhmm("0815", 45), "0900")

    def test_derive_effective_apply_offset_days_prefers_explicit(self) -> None:
        template = {"start_time": "0900", "end_time": "1700", "apply_offset_days": "2"}
        self.assertEqual(derive_effective_apply_offset_days(template), 2)

    def test_derive_effective_apply_offset_days_detects_overnight(self) -> None:
        by_label = {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"}
        self.assertEqual(derive_effective_apply_offset_days(by_label), 1)
        by_hhmm_24plus = {"start_time": "2000", "end_time": "3200"}
        self.assertEqual(derive_effective_apply_offset_days(by_hhmm_24plus), 1)
        daytime = {"start_time": "0900", "end_time": "1800"}
        self.assertEqual(derive_effective_apply_offset_days(daytime), 0)

    def test_is_shift_schedule_current_for_run_date(self) -> None:
        schedule = {
            "version": 1,
            "target_month": "2026-02",
            "shift_templates": {
                "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"}
            },
            "entries": [{"work_date": "2026-02-01", "shift": "H"}],
        }
        ok, reason = is_shift_schedule_current_for_run_date(
            schedule,
            run_date=dt.date(2026, 2, 2),
        )
        self.assertTrue(ok, reason)

        stale_schedule = dict(schedule)
        stale_schedule["target_month"] = "2026-01"
        stale_ok, stale_reason = is_shift_schedule_current_for_run_date(
            stale_schedule,
            run_date=dt.date(2026, 2, 2),
        )
        self.assertFalse(stale_ok)
        self.assertIn("最新シフト未反映", stale_reason)

    def test_select_shift_schedule_for_run_date_resolves_times(self) -> None:
        schedule = {
            "version": 1,
            "target_month": "2026-02",
            "shift_templates": {
                "H": {
                    "label": "20:00-08:00",
                    "start_time": "2000",
                    "end_time": "3200",
                    "break_minutes": "0",
                    "night_break_minutes": "120",
                    "overtime_plus_minutes": 10,
                }
            },
            "entries": [{"work_date": "2026-02-01", "shift": "H"}],
        }
        selected = select_shift_schedule_for_run_date(
            schedule,
            run_date=dt.date(2026, 2, 2),
            default_start_time="2000",
            default_end_time="3210",
            default_break_minutes="0",
            default_night_break_minutes="120",
        )
        self.assertFalse(selected.skipped)
        self.assertEqual(selected.target_date, dt.date(2026, 2, 1))
        self.assertEqual(selected.start_time, "2000")
        self.assertEqual(selected.end_time, "3210")
        self.assertEqual(selected.target_work_dates, ("2026-02-01",))

    def test_select_shift_schedule_for_run_date_skips_without_match(self) -> None:
        schedule = {
            "version": 1,
            "target_month": "2026-02",
            "shift_templates": {"H": {"start_time": "2000", "end_time": "3200"}},
            "entries": [{"work_date": "2026-02-01", "shift": "H"}],
        }
        selected = select_shift_schedule_for_run_date(
            schedule,
            run_date=dt.date(2026, 2, 4),
            default_start_time="2000",
            default_end_time="3210",
            default_break_minutes="0",
            default_night_break_minutes="120",
        )
        self.assertTrue(selected.skipped)
        self.assertIn("run_date に一致する勤務日がシフトJSONにありません", selected.skip_reason)
