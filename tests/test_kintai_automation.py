from __future__ import annotations

import asyncio
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kintai_automation import (
    _ALLOWED_DIALOG_MESSAGES,
    add_minutes_to_hhmm,
    apply_kintai_workplace_override,
    basic_info_period_contains_date,
    contains_kintai_trigger,
    detect_stale_basic_info_period,
    describe_kintai_screenshot,
    derive_effective_apply_offset_days,
    format_unexpected_kintai_error,
    is_allowed_kintai_url,
    is_execution_context_destroyed_error,
    is_shift_schedule_current_for_run_date,
    kintai_workplace_selectors,
    KintaiWorkAssignment,
    KintaiPreflightDecision,
    KintaiClosingDecision,
    load_shift_schedule,
    normalize_kintai_workplace,
    normalize_shift_schedule,
    KintaiAutomationConfig,
    parse_basic_info_period_date_range,
    parse_basic_info_period_end_date,
    resolve_kintai_preflight,
    run_kintai_automation,
    select_shift_schedule_for_run_date,
    select_basic_info_selection_row,
    should_consider_closing_for_source,
    should_skip_daily_assignment_for_catchup_closing,
    upsert_shift_schedule_month,
)


class KintaiAutomationHelpersTests(unittest.TestCase):
    def test_allowed_dialog_messages_include_mail_send_notice(self) -> None:
        self.assertIn("メール送信処理を行いました。", _ALLOWED_DIALOG_MESSAGES)

    def test_describe_kintai_screenshot_reports_saved_without_exposing_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            screenshot_path = Path(tmp_dir) / "private" / "kintai-20260311.png"
            screenshot_path.parent.mkdir(parents=True, exist_ok=True)
            screenshot_path.write_text("ok", encoding="utf-8")

            self.assertEqual(describe_kintai_screenshot(str(screenshot_path)), "取得済み")

    def test_describe_kintai_screenshot_reports_not_saved_for_missing_file(self) -> None:
        self.assertEqual(
            describe_kintai_screenshot("/Users/example/private/kintai-20260311.png"),
            "未保存",
        )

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

    def test_normalize_kintai_workplace_accepts_supported_labels(self) -> None:
        self.assertEqual(normalize_kintai_workplace(None, default="office"), "office")
        self.assertEqual(normalize_kintai_workplace("Office"), "office")
        self.assertEqual(normalize_kintai_workplace("オフィス"), "office")
        self.assertEqual(normalize_kintai_workplace("Home"), "home")
        self.assertEqual(normalize_kintai_workplace("自宅"), "home")
        self.assertEqual(normalize_kintai_workplace("在宅"), "home")
        with self.assertRaises(ValueError):
            normalize_kintai_workplace("remote")

    def test_kintai_workplace_selectors_map_to_verified_ids(self) -> None:
        self.assertEqual(
            kintai_workplace_selectors("office", row_index=3),
            ("#workPlaceKbnOffice3", "#workPlaceKbnHome3"),
        )
        self.assertEqual(
            kintai_workplace_selectors("home", row_index=3),
            ("#workPlaceKbnHome3", "#workPlaceKbnOffice3"),
        )

    def test_apply_kintai_workplace_override_replaces_all_assignments(self) -> None:
        assignment = KintaiWorkAssignment(
            work_date=dt.date(2026, 7, 11),
            apply_run_date=dt.date(2026, 7, 12),
            start_time="2000",
            end_time="3210",
            break_minutes="0",
            night_break_minutes="120",
            workplace="office",
        )
        overridden = apply_kintai_workplace_override((assignment,), "自宅")
        self.assertEqual(overridden[0].workplace, "home")
        self.assertEqual(apply_kintai_workplace_override((assignment,), None), (assignment,))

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

    def test_should_consider_closing_for_source(self) -> None:
        self.assertTrue(should_consider_closing_for_source("auto_run"))
        self.assertTrue(should_consider_closing_for_source("slash"))
        self.assertTrue(should_consider_closing_for_source("slash_test"))
        self.assertFalse(should_consider_closing_for_source("manual"))

    def test_should_skip_daily_assignment_for_catchup_closing(self) -> None:
        first_half = KintaiClosingDecision(
            phase="first_half",
            period_start=dt.date(2026, 5, 1),
            period_end=dt.date(2026, 5, 15),
            work_assignments=(),
            target_work_dates=(),
        )
        second_half = KintaiClosingDecision(
            phase="second_half",
            period_start=dt.date(2026, 4, 16),
            period_end=dt.date(2026, 4, 30),
            work_assignments=(),
            target_work_dates=(),
        )
        self.assertFalse(
            should_skip_daily_assignment_for_catchup_closing(
                source="auto_run",
                run_date=dt.date(2026, 5, 18),
                daily_target_date=dt.date(2026, 5, 15),
                closing_decision=first_half,
            )
        )
        self.assertFalse(
            should_skip_daily_assignment_for_catchup_closing(
                source="slash",
                run_date=dt.date(2026, 5, 16),
                daily_target_date=dt.date(2026, 5, 15),
                closing_decision=first_half,
            )
        )
        self.assertTrue(
            should_skip_daily_assignment_for_catchup_closing(
                source="slash",
                run_date=dt.date(2026, 5, 18),
                daily_target_date=dt.date(2026, 5, 17),
                closing_decision=first_half,
            )
        )
        self.assertFalse(
            should_skip_daily_assignment_for_catchup_closing(
                source="slash_test",
                run_date=dt.date(2026, 5, 1),
                daily_target_date=dt.date(2026, 4, 30),
                closing_decision=second_half,
            )
        )
        self.assertTrue(
            should_skip_daily_assignment_for_catchup_closing(
                source="slash_test",
                run_date=dt.date(2026, 5, 2),
                daily_target_date=dt.date(2026, 5, 1),
                closing_decision=second_half,
            )
        )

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
        self.assertIn("target_month=2026-01", stale_reason)

    def test_is_shift_schedule_current_for_run_date_accepts_multi_month_schedule(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-02-25T00:00:00+09:00",
                    "target_month": "2026-02",
                    "shift_templates": {
                        "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"}
                    },
                    "entries": [{"work_date": "2026-02-28", "shift": "H"}],
                },
                {
                    "version": 1,
                    "updated_at": "2026-03-01T00:00:00+09:00",
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"}
                    },
                    "entries": [{"work_date": "2026-03-02", "shift": "D"}],
                },
                {
                    "version": 1,
                    "updated_at": "2026-03-20T00:00:00+09:00",
                    "target_month": "2026-04",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"}
                    },
                    "entries": [{"work_date": "2026-04-01", "shift": "D"}],
                },
            ]
        }
        ok, reason = is_shift_schedule_current_for_run_date(schedule, run_date=dt.date(2026, 3, 1))
        self.assertTrue(ok, reason)

    def test_parse_basic_info_period_end_date_accepts_full_year_range(self) -> None:
        end_date = parse_basic_info_period_end_date(
            "2026/05/16 ～ 2026/05/31",
            run_date=dt.date(2026, 5, 20),
        )
        self.assertEqual(end_date, dt.date(2026, 5, 31))

    def test_parse_basic_info_period_end_date_accepts_month_day_range(self) -> None:
        end_date = parse_basic_info_period_end_date(
            "5月16日 ～ 5月31日",
            run_date=dt.date(2026, 5, 20),
        )
        self.assertEqual(end_date, dt.date(2026, 5, 31))

    def test_parse_basic_info_period_date_range_accepts_full_year_range(self) -> None:
        period_range = parse_basic_info_period_date_range(
            "2026/05/16 ～ 2026/05/31",
            run_date=dt.date(2026, 5, 20),
        )
        self.assertEqual(period_range, (dt.date(2026, 5, 16), dt.date(2026, 5, 31)))

    def test_basic_info_period_contains_date(self) -> None:
        self.assertTrue(
            basic_info_period_contains_date(
                "2026/02/01 - 2026/04/30",
                target_date=dt.date(2026, 4, 17),
                run_date=dt.date(2026, 5, 20),
            )
        )
        self.assertFalse(
            basic_info_period_contains_date(
                "2026/05/01 - 2026/07/31",
                target_date=dt.date(2026, 4, 17),
                run_date=dt.date(2026, 5, 20),
            )
        )

    def test_select_basic_info_selection_row_picks_target_period_even_when_unsubmitted_none(self) -> None:
        rows = (
            {
                "jobCode": "A",
                "period": "2026/05/01 - 2026/07/31",
                "unsubmittedText": "あり",
                "rowOrder": 0,
                "hasDaily": True,
                "hasClose": True,
            },
            {
                "jobCode": "B",
                "period": "2026/02/01 - 2026/04/30",
                "unsubmittedText": "なし",
                "rowOrder": 1,
                "hasDaily": True,
                "hasClose": True,
            },
        )
        row, reason = select_basic_info_selection_row(
            rows,
            run_date=dt.date(2026, 5, 20),
            button_kind="close",
            target_date=dt.date(2026, 4, 17),
            require_unsubmitted=False,
        )
        self.assertEqual(reason, "")
        assert row is not None
        self.assertEqual(row["rowOrder"], 1)

    def test_select_basic_info_selection_row_prefers_unsubmitted_candidate_when_period_matches_multiple(self) -> None:
        rows = (
            {
                "jobCode": "A",
                "period": "2026/05/01 - 2026/07/31",
                "unsubmittedText": "あり",
                "rowOrder": 0,
                "hasDaily": True,
                "hasClose": True,
            },
            {
                "jobCode": "B",
                "period": "2026/05/01 - 2026/07/31",
                "unsubmittedText": "なし",
                "rowOrder": 1,
                "hasDaily": True,
                "hasClose": True,
            },
        )
        row, reason = select_basic_info_selection_row(
            rows,
            run_date=dt.date(2026, 5, 20),
            button_kind="close",
            target_date=dt.date(2026, 5, 17),
            require_unsubmitted=False,
        )
        self.assertEqual(reason, "")
        assert row is not None
        self.assertEqual(row["rowOrder"], 0)

    def test_detect_stale_basic_info_period_flags_single_old_row(self) -> None:
        reason = detect_stale_basic_info_period(
            (
                {
                    "jobCode": "001",
                    "period": "2026/05/01 ～ 2026/05/15",
                    "hasDaily": True,
                    "hasClose": True,
                },
            ),
            run_date=dt.date(2026, 5, 20),
        )
        self.assertIn("勤怠表の更新が必要です", reason)
        self.assertIn("only_period_end=2026-05-15", reason)

    def test_detect_stale_basic_info_period_ignores_multiple_rows_even_if_old_exists(self) -> None:
        reason = detect_stale_basic_info_period(
            (
                {
                    "jobCode": "001",
                    "period": "2026/02/01 ～ 2026/04/30",
                    "hasDaily": True,
                    "hasClose": True,
                },
                {
                    "jobCode": "002",
                    "period": "2026/05/01 ～ 2026/07/31",
                    "hasDaily": True,
                    "hasClose": True,
                },
            ),
            run_date=dt.date(2026, 5, 20),
        )
        self.assertEqual(reason, "")

    def test_detect_stale_basic_info_period_ignores_single_current_row(self) -> None:
        reason = detect_stale_basic_info_period(
            (
                {
                    "jobCode": "001",
                    "period": "2026/05/01 ～ 2026/07/31",
                    "hasDaily": True,
                    "hasClose": True,
                },
            ),
            run_date=dt.date(2026, 5, 20),
        )
        self.assertEqual(reason, "")

    def test_is_shift_schedule_current_for_run_date_does_not_require_next_month(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "target_month": "2026-02",
                    "shift_templates": {
                        "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"}
                    },
                    "entries": [{"work_date": "2026-02-28", "shift": "H"}],
                },
                {
                    "version": 1,
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"}
                    },
                    "entries": [{"work_date": "2026-03-02", "shift": "D"}],
                },
            ]
        }
        ok, reason = is_shift_schedule_current_for_run_date(schedule, run_date=dt.date(2026, 3, 1))
        self.assertTrue(ok, reason)

    def test_load_shift_schedule_rejects_oversized_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text('{"months": []}', encoding="utf-8")

            with patch("kintai_automation.JSON_STATE_MAX_BYTES", 8):
                loaded, reason = load_shift_schedule(str(schedule_path))

        self.assertIsNone(loaded)
        self.assertIn("シフトJSONが大きすぎます", reason)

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
        self.assertEqual(selected.work_assignments[0].workplace, "office")

    def test_select_shift_schedule_for_run_date_resolves_workplace_precedence(self) -> None:
        schedule = {
            "version": 1,
            "target_month": "2026-02",
            "defaults": {"work_place": "home"},
            "shift_templates": {
                "H": {
                    "start_time": "2000",
                    "end_time": "3200",
                    "workplace": "office",
                }
            },
            "entries": [
                {"work_date": "2026-02-01", "shift": "H", "workplace": "自宅"}
            ],
        }
        selected = select_shift_schedule_for_run_date(
            schedule,
            run_date=dt.date(2026, 2, 2),
            default_start_time="2000",
            default_end_time="3210",
            default_break_minutes="0",
            default_night_break_minutes="120",
            default_workplace="office",
        )
        self.assertFalse(selected.skipped)
        self.assertEqual(selected.work_assignments[0].workplace, "home")

        del schedule["entries"][0]["workplace"]
        selected = select_shift_schedule_for_run_date(
            schedule,
            run_date=dt.date(2026, 2, 2),
            default_start_time="2000",
            default_end_time="3210",
            default_break_minutes="0",
            default_night_break_minutes="120",
            default_workplace="home",
        )
        self.assertEqual(selected.work_assignments[0].workplace, "office")

        del schedule["shift_templates"]["H"]["workplace"]
        selected = select_shift_schedule_for_run_date(
            schedule,
            run_date=dt.date(2026, 2, 2),
            default_start_time="2000",
            default_end_time="3210",
            default_break_minutes="0",
            default_night_break_minutes="120",
            default_workplace="office",
        )
        self.assertEqual(selected.work_assignments[0].workplace, "home")

        schedule["defaults"] = {}
        selected = select_shift_schedule_for_run_date(
            schedule,
            run_date=dt.date(2026, 2, 2),
            default_start_time="2000",
            default_end_time="3210",
            default_break_minutes="0",
            default_night_break_minutes="120",
            default_workplace="home",
        )
        self.assertEqual(selected.work_assignments[0].workplace, "home")

    def test_select_shift_schedule_for_run_date_reads_months_array(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "target_month": "2026-02",
                    "defaults": {"overtime_plus_minutes": 10},
                    "shift_templates": {
                        "H": {
                            "label": "20:00-08:00",
                            "start_time": "2000",
                            "end_time": "3200",
                        }
                    },
                    "entries": [{"work_date": "2026-02-28", "shift": "H"}],
                },
                {
                    "version": 1,
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"}
                    },
                    "entries": [{"work_date": "2026-03-02", "shift": "D"}],
                },
            ]
        }
        selected = select_shift_schedule_for_run_date(
            schedule,
            run_date=dt.date(2026, 3, 1),
            default_start_time="2000",
            default_end_time="3210",
            default_break_minutes="0",
            default_night_break_minutes="120",
        )
        self.assertFalse(selected.skipped)
        self.assertEqual(selected.target_date, dt.date(2026, 2, 28))
        self.assertEqual(selected.end_time, "3210")
        self.assertEqual(selected.target_work_dates, ("2026-02-28",))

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

    def test_normalize_shift_schedule_promotes_months_latest_month_to_root(self) -> None:
        schedule = {
            "target_month": "2026-03",
            "shift_templates": {"D": {"start_time": "0900", "end_time": "1800"}},
            "entries": [{"work_date": "2026-03-02", "shift": "D"}],
            "months": [
                {
                    "version": 1,
                    "target_month": "2026-02",
                    "shift_templates": {"H": {"start_time": "2000", "end_time": "3200"}},
                    "entries": [{"work_date": "2026-02-28", "shift": "H"}],
                },
                {
                    "version": 2,
                    "target_month": "2026-03",
                    "shift_templates": {"D": {"start_time": "0900", "end_time": "1800"}},
                    "entries": [{"work_date": "2026-03-02", "shift": "D"}],
                },
            ],
        }
        normalized = normalize_shift_schedule(schedule)
        self.assertEqual(normalized["target_month"], "2026-03")
        self.assertEqual(len(normalized["months"]), 2)
        self.assertEqual(normalized["months"][0]["target_month"], "2026-02")
        self.assertEqual(normalized["months"][1]["target_month"], "2026-03")

    def test_upsert_shift_schedule_month_replaces_same_month(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "target_month": "2026-02",
                    "shift_templates": {"H": {"start_time": "2000", "end_time": "3200"}},
                    "entries": [{"work_date": "2026-02-28", "shift": "H"}],
                },
                {
                    "version": 1,
                    "target_month": "2026-03",
                    "shift_templates": {"D": {"start_time": "0900", "end_time": "1800"}},
                    "entries": [{"work_date": "2026-03-02", "shift": "D"}],
                },
            ]
        }
        updated = upsert_shift_schedule_month(
            schedule,
            {
                "version": 2,
                "target_month": "2026-03",
                "shift_templates": {"N": {"start_time": "1000", "end_time": "1900"}},
                "entries": [{"work_date": "2026-03-03", "shift": "N"}],
            },
        )
        self.assertEqual([month["target_month"] for month in updated["months"]], ["2026-02", "2026-03"])
        self.assertEqual(updated["months"][1]["version"], 2)
        self.assertEqual(updated["months"][1]["entries"], [{"work_date": "2026-03-03", "shift": "N"}])

    def test_upsert_shift_schedule_month_drops_oldest_when_adding_fourth_month(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "target_month": "2026-01",
                    "shift_templates": {"D": {"start_time": "0900", "end_time": "1800"}},
                    "entries": [{"work_date": "2026-01-05", "shift": "D"}],
                },
                {
                    "version": 1,
                    "target_month": "2026-02",
                    "shift_templates": {"D": {"start_time": "0900", "end_time": "1800"}},
                    "entries": [{"work_date": "2026-02-05", "shift": "D"}],
                },
                {
                    "version": 1,
                    "target_month": "2026-03",
                    "shift_templates": {"D": {"start_time": "0900", "end_time": "1800"}},
                    "entries": [{"work_date": "2026-03-05", "shift": "D"}],
                },
            ]
        }
        updated = upsert_shift_schedule_month(
            schedule,
            {
                "version": 1,
                "target_month": "2026-04",
                "shift_templates": {"D": {"start_time": "0900", "end_time": "1800"}},
                "entries": [{"work_date": "2026-04-05", "shift": "D"}],
            },
        )
        self.assertEqual(
            [month["target_month"] for month in updated["months"]],
            ["2026-02", "2026-03", "2026-04"],
        )

    def test_resolve_kintai_preflight_falls_back_without_schedule_when_not_required(self) -> None:
        decision = resolve_kintai_preflight(
            KintaiAutomationConfig(
                login_url="https://example.com",
                corp_id="corp",
                user_id="user",
                password="pw",
                shift_schedule_path="",
            ),
            run_date=dt.date(2026, 3, 3),
            require_schedule=False,
        )

        self.assertFalse(decision.skipped)
        self.assertEqual(decision.target_date, dt.date(2026, 3, 2))
        self.assertEqual(decision.target_work_dates, ("2026-03-02",))

    def test_resolve_kintai_preflight_requires_schedule_for_auto_run(self) -> None:
        decision = resolve_kintai_preflight(
            KintaiAutomationConfig(
                login_url="https://example.com",
                corp_id="corp",
                user_id="user",
                password="pw",
                shift_schedule_path="",
            ),
            run_date=dt.date(2026, 3, 3),
            require_schedule=True,
        )

        self.assertTrue(decision.skipped)
        self.assertIn("シフトJSONが未設定", decision.reason)

    def test_resolve_kintai_preflight_allows_single_month_schedule_when_run_date_matches(self) -> None:
        schedule = {
            "version": 1,
            "timezone": "Asia/Tokyo",
            "owner": "Shoto",
            "target_month": "2026-03",
            "shift_templates": {
                "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"}
            },
            "entries": [{"work_date": "2026-03-13", "shift": "H"}],
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 3, 14),
                require_schedule=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertEqual(decision.target_date, dt.date(2026, 3, 13))
        self.assertEqual(decision.target_work_dates, ("2026-03-13",))

    def test_resolve_kintai_preflight_auto_run_triggers_first_half_closing_on_16th(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-03-01T00:00:00+09:00",
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"},
                        "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
                    },
                    "entries": [
                        {"work_date": "2026-03-02", "shift": "D"},
                        {"work_date": "2026-03-15", "shift": "H"},
                    ],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 3, 16),
                require_schedule=True,
                auto_run=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertEqual(decision.daily_target_date, dt.date(2026, 3, 15))
        self.assertIsNotNone(decision.closing_decision)
        assert decision.closing_decision is not None
        self.assertEqual(decision.closing_decision.phase, "first_half")
        self.assertEqual(decision.closing_decision.period_end, dt.date(2026, 3, 15))
        self.assertEqual(decision.target_work_dates, ("2026-03-02", "2026-03-15"))

    def test_resolve_kintai_preflight_auto_run_triggers_second_half_closing_on_month_start(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-03-01T00:00:00+09:00",
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"},
                    },
                    "entries": [
                        {"work_date": "2026-03-20", "shift": "D"},
                        {"work_date": "2026-03-30", "shift": "D"},
                    ],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 4, 1),
                require_schedule=True,
                auto_run=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertIsNone(decision.daily_target_date)
        self.assertEqual(decision.target_date, dt.date(2026, 3, 31))
        self.assertIsNotNone(decision.closing_decision)
        assert decision.closing_decision is not None
        self.assertEqual(decision.closing_decision.phase, "second_half")
        self.assertEqual(decision.closing_decision.period_start, dt.date(2026, 3, 16))
        self.assertEqual(decision.target_work_dates, ("2026-03-20", "2026-03-30"))

    def test_resolve_kintai_preflight_auto_run_triggers_first_half_closing_after_16th(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-03-01T00:00:00+09:00",
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"},
                    },
                    "entries": [
                        {"work_date": "2026-03-02", "shift": "D"},
                        {"work_date": "2026-03-10", "shift": "D"},
                    ],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 3, 18),
                require_schedule=True,
                auto_run=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertIsNone(decision.daily_target_date)
        self.assertIsNotNone(decision.closing_decision)
        assert decision.closing_decision is not None
        self.assertEqual(decision.closing_decision.phase, "first_half")
        self.assertEqual(decision.closing_decision.period_end, dt.date(2026, 3, 15))
        self.assertEqual(decision.target_work_dates, ("2026-03-02", "2026-03-10"))
        self.assertIsNone(decision.daily_target_date)
        self.assertEqual(decision.target_date, dt.date(2026, 3, 15))

    def test_resolve_kintai_preflight_auto_run_triggers_second_half_closing_after_month_start(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-03-01T00:00:00+09:00",
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"},
                    },
                    "entries": [
                        {"work_date": "2026-03-20", "shift": "D"},
                        {"work_date": "2026-03-30", "shift": "D"},
                    ],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 4, 5),
                require_schedule=True,
                auto_run=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertIsNotNone(decision.closing_decision)
        assert decision.closing_decision is not None
        self.assertEqual(decision.closing_decision.phase, "second_half")
        self.assertEqual(decision.closing_decision.period_start, dt.date(2026, 3, 16))
        self.assertEqual(decision.target_work_dates, ("2026-03-20", "2026-03-30"))

    def test_resolve_kintai_preflight_auto_run_triggers_first_half_closing_early_when_no_future_shift(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-03-01T00:00:00+09:00",
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"},
                    },
                    "entries": [
                        {"work_date": "2026-03-02", "shift": "D"},
                        {"work_date": "2026-03-12", "shift": "D"},
                    ],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 3, 12),
                require_schedule=True,
                auto_run=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertIsNotNone(decision.closing_decision)
        assert decision.closing_decision is not None
        self.assertEqual(decision.closing_decision.phase, "first_half")
        self.assertEqual(decision.closing_decision.period_end, dt.date(2026, 3, 15))
        self.assertEqual(decision.target_work_dates, ("2026-03-02", "2026-03-12"))
        self.assertEqual(decision.daily_target_date, dt.date(2026, 3, 12))

    def test_resolve_kintai_preflight_auto_run_skips_later_daily_assignment_while_first_half_closing_pending(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-03-01T00:00:00+09:00",
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"},
                    },
                    "entries": [
                        {"work_date": "2026-03-02", "shift": "D"},
                        {"work_date": "2026-03-10", "shift": "D"},
                        {"work_date": "2026-03-17", "shift": "D"},
                    ],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 3, 18),
                require_schedule=True,
                auto_run=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertIsNotNone(decision.closing_decision)
        assert decision.closing_decision is not None
        self.assertEqual(decision.closing_decision.phase, "first_half")
        self.assertIsNone(decision.daily_target_date)
        self.assertEqual(decision.target_date, dt.date(2026, 3, 15))
        self.assertEqual(decision.target_work_dates, ("2026-03-02", "2026-03-10"))
        self.assertEqual(
            tuple(assignment.work_date.isoformat() for assignment in decision.daily_work_assignments),
            ("2026-03-02", "2026-03-10", "2026-03-17"),
        )

    def test_resolve_kintai_preflight_first_half_closing_excludes_previous_period_backlog(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-05-01T00:00:00+09:00",
                    "target_month": "2026-05",
                    "shift_templates": {
                        "N": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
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
                        "N": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
                    },
                    "entries": [
                        {"work_date": "2026-06-01", "shift": "N"},
                        {"work_date": "2026-06-14", "shift": "N"},
                    ],
                },
            ]
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 6, 16),
                require_schedule=True,
                auto_run=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertIsNotNone(decision.closing_decision)
        assert decision.closing_decision is not None
        self.assertEqual(decision.closing_decision.phase, "first_half")
        self.assertEqual(decision.closing_decision.period_start, dt.date(2026, 6, 1))
        self.assertEqual(decision.closing_decision.period_end, dt.date(2026, 6, 15))
        self.assertEqual(decision.target_work_dates, ("2026-06-01", "2026-06-14"))
        self.assertEqual(
            tuple(assignment.work_date.isoformat() for assignment in decision.daily_work_assignments),
            ("2026-06-01", "2026-06-14"),
        )

    def test_resolve_kintai_preflight_collects_due_backlog_without_exact_run_date_match(self) -> None:
        schedule = {
            "months": [
                {
                    "version": 1,
                    "updated_at": "2026-03-01T00:00:00+09:00",
                    "target_month": "2026-03",
                    "shift_templates": {
                        "D": {"label": "09:00-18:00", "start_time": "0900", "end_time": "1800"},
                    },
                    "entries": [
                        {"work_date": "2026-03-02", "shift": "D"},
                        {"work_date": "2026-03-10", "shift": "D"},
                    ],
                }
            ]
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            schedule_path = Path(tmp_dir) / "shift_schedule.json"
            schedule_path.write_text(json.dumps(schedule), encoding="utf-8")
            decision = resolve_kintai_preflight(
                KintaiAutomationConfig(
                    login_url="https://example.com",
                    corp_id="corp",
                    user_id="user",
                    password="pw",
                    shift_schedule_path=str(schedule_path),
                ),
                run_date=dt.date(2026, 3, 14),
                require_schedule=True,
                auto_run=True,
            )

        self.assertFalse(decision.skipped, decision.reason)
        self.assertEqual(decision.target_date, dt.date(2026, 3, 10))
        self.assertEqual(decision.daily_target_date, dt.date(2026, 3, 10))
        self.assertEqual(decision.target_work_dates, ("2026-03-02", "2026-03-10"))
        self.assertEqual(
            tuple(assignment.work_date.isoformat() for assignment in decision.daily_work_assignments),
            ("2026-03-02", "2026-03-10"),
        )

    def test_run_kintai_automation_enables_closing_for_slash_source(self) -> None:
        preflight = KintaiPreflightDecision(
            skipped=True,
            reason="skip",
            run_date=dt.date(2026, 3, 18),
            target_date=None,
            start_time="2000",
            end_time="3210",
            break_minutes="0",
            night_break_minutes="120",
            target_work_dates=(),
        )
        captured: list[bool] = []

        def fake_resolve(config, *, run_date, require_schedule, auto_run=False):
            captured.append(bool(auto_run))
            return preflight

        with patch("kintai_automation.resolve_kintai_preflight", side_effect=fake_resolve):
            result = asyncio.run(
                run_kintai_automation(
                    KintaiAutomationConfig(
                        login_url="https://example.com",
                        corp_id="corp",
                        user_id="user",
                        password="pw",
                    ),
                    source="slash",
                    request_send_mail=True,
                )
            )

        self.assertTrue(result.skipped)
        self.assertEqual(captured, [True])

    def test_run_kintai_automation_enables_closing_for_slash_test_source(self) -> None:
        preflight = KintaiPreflightDecision(
            skipped=True,
            reason="skip",
            run_date=dt.date(2026, 3, 18),
            target_date=None,
            start_time="2000",
            end_time="3210",
            break_minutes="0",
            night_break_minutes="120",
            target_work_dates=(),
        )
        captured: list[bool] = []

        def fake_resolve(config, *, run_date, require_schedule, auto_run=False):
            captured.append(bool(auto_run))
            return preflight

        with patch("kintai_automation.resolve_kintai_preflight", side_effect=fake_resolve):
            result = asyncio.run(
                run_kintai_automation(
                    KintaiAutomationConfig(
                        login_url="https://example.com",
                        corp_id="corp",
                        user_id="user",
                        password="pw",
                    ),
                    source="slash_test",
                    request_send_mail=False,
                )
            )

        self.assertTrue(result.skipped)
        self.assertEqual(captured, [True])
