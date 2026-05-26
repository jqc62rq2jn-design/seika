from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from shift_alarm_targets import ShiftAlarmTargetError
from shift_alarm_targets import check_any_shift_on_date
from shift_alarm_targets import build_argument_parser
from shift_alarm_targets import check_shift_on_date
from shift_alarm_targets import list_shift_dates_for_month
from shift_alarm_targets import main


class ShiftAlarmTargetsTests(unittest.TestCase):
    def _write_temp_schedule(self, payload: dict[str, object]) -> str:
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        path = Path(tmp_dir.name) / "shift_schedule.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_list_shift_dates_for_month_returns_matching_dates_only(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "months": [
                    {
                        "target_month": "2026-06",
                        "entries": [
                            {"date": "2026-06-01", "shift": "H"},
                            {"date": "2026-06-02", "shift": "A"},
                            {"date": "2026-06-05", "shift": "H"},
                        ],
                    }
                ]
            }
        )
        dates = list_shift_dates_for_month(schedule_path, target_month="2026-06", shift_code="H")
        self.assertEqual(dates, (dt.date(2026, 6, 1), dt.date(2026, 6, 5)))

    def test_check_shift_on_date_reports_match(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "months": [
                    {
                        "target_month": "2026-06",
                        "entries": [
                            {"date": "2026-06-12", "shift": "H"},
                        ],
                    }
                ]
            }
        )
        matched = check_shift_on_date(
            schedule_path,
            target_date=dt.date(2026, 6, 12),
            shift_code="H",
        )
        self.assertTrue(matched.matches)
        self.assertEqual(matched.target_month, "2026-06")

        not_matched = check_shift_on_date(
            schedule_path,
            target_date=dt.date(2026, 6, 13),
            shift_code="H",
        )
        self.assertFalse(not_matched.matches)

    def test_check_any_shift_on_date_returns_matched_shift(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "months": [
                    {
                        "target_month": "2026-06",
                        "entries": [
                            {"date": "2026-06-12", "shift": "A"},
                        ],
                    }
                ]
            }
        )
        matched = check_any_shift_on_date(
            schedule_path,
            target_date=dt.date(2026, 6, 12),
        )
        self.assertTrue(matched.has_shift)
        self.assertEqual(matched.matched_shift, "A")

    def test_check_any_shift_on_date_reports_no_shift_when_month_exists(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "months": [
                    {
                        "target_month": "2026-06",
                        "entries": [
                            {"date": "2026-06-12", "shift": "H"},
                        ],
                    }
                ]
            }
        )
        result = check_any_shift_on_date(
            schedule_path,
            target_date=dt.date(2026, 6, 13),
        )
        self.assertFalse(result.has_shift)
        self.assertIsNone(result.matched_shift)

    def test_main_prints_month_listing_json(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "months": [
                    {
                        "target_month": "2026-06",
                        "entries": [
                            {"date": "2026-06-01", "shift": "H"},
                            {"date": "2026-06-05", "shift": "H"},
                        ],
                    }
                ]
            }
        )

        with tempfile.TemporaryFile(mode="w+") as _:
            pass

        from io import StringIO
        from contextlib import redirect_stdout

        stdout = StringIO()
        with redirect_stdout(stdout):
            exit_code = main(
                [
                    "--schedule",
                    schedule_path,
                    "--month",
                    "2026-06",
                ]
            )
        self.assertEqual(exit_code, 0)
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["shift"], "H")
        self.assertEqual(payload["dates"], ["2026-06-01", "2026-06-05"])

    def test_main_rejects_invalid_date(self) -> None:
        schedule_path = self._write_temp_schedule({"target_month": "2026-06", "entries": []})
        with self.assertRaisesRegex(ShiftAlarmTargetError, "YYYY-MM-DD"):
            main(["--schedule", schedule_path, "--date", "2026/06/01"])

    def test_cli_defaults_to_h_shift(self) -> None:
        parser = build_argument_parser()
        args = parser.parse_args(["--month", "2026-06"])
        self.assertEqual(args.schedule, "ops/kintai/shift_schedule.json")
        self.assertEqual(args.shift, "H")


if __name__ == "__main__":
    unittest.main()
