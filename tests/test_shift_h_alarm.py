from __future__ import annotations

import datetime as dt
import json
import signal
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shift_h_alarm import ShiftHAlarmConfig
from shift_h_alarm import ShiftHAlarmError
from shift_h_alarm import build_argument_parser
from shift_h_alarm import build_default_config
from shift_h_alarm import load_config
from shift_h_alarm import should_trigger_today
from shift_h_alarm import stop_alarm_process
from shift_h_alarm import write_config


class ShiftHAlarmTests(unittest.TestCase):
    def _write_temp_schedule(self, payload: dict[str, object]) -> str:
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        path = Path(tmp_dir.name) / "shift_schedule.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_build_default_config_uses_1750(self) -> None:
        config = build_default_config(Path("/repo"))
        self.assertEqual(config.daily_hour, 17)
        self.assertEqual(config.daily_minute, 50)
        self.assertEqual(config.shift_code, "H")

    def test_load_config_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_path = Path(tmp_dir) / "config.json"
            sound_path = Path(tmp_dir) / "Hero.aiff"
            sound_path.write_bytes(b"dummy")
            config = ShiftHAlarmConfig(
                schedule_path="/tmp/shift_schedule.json",
                shift_code="H",
                timezone="Asia/Tokyo",
                daily_hour=17,
                daily_minute=50,
                sound_path=str(sound_path),
                repeat_interval_seconds=6,
                max_runtime_seconds=1800,
                notification_title="title",
                notification_body="body",
                pid_path=str(Path(tmp_dir) / "alarm.pid"),
            )
            write_config(config_path, config)
            loaded = load_config(config_path)
            self.assertEqual(loaded, config)

    def test_should_trigger_today_uses_shift_schedule(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "months": [
                    {
                        "target_month": "2026-06",
                        "entries": [
                            {"date": "2026-06-12", "shift": "H"},
                            {"date": "2026-06-13", "shift": "A"},
                        ],
                    }
                ]
            }
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            sound_path = Path(tmp_dir) / "Hero.aiff"
            sound_path.write_bytes(b"dummy")
            config = ShiftHAlarmConfig(
                schedule_path=schedule_path,
                shift_code="H",
                timezone="Asia/Tokyo",
                daily_hour=17,
                daily_minute=50,
                sound_path=str(sound_path),
                repeat_interval_seconds=6,
                max_runtime_seconds=1800,
                notification_title="title",
                notification_body="body",
                pid_path=str(Path(tmp_dir) / "alarm.pid"),
            )
            self.assertTrue(should_trigger_today(config, target_date=dt.date(2026, 6, 12)))
            self.assertFalse(should_trigger_today(config, target_date=dt.date(2026, 6, 13)))

    def test_stop_alarm_process_returns_false_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            self.assertFalse(stop_alarm_process(pid_path))

    def test_stop_alarm_process_sends_sigterm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            pid_path.write_text("12345", encoding="utf-8")
            with patch("shift_h_alarm._pid_is_running", return_value=True), patch("os.kill") as kill_mock:
                stopped = stop_alarm_process(pid_path)
            self.assertTrue(stopped)
            kill_mock.assert_called_once_with(12345, signal.SIGTERM)

    def test_argument_parser_requires_command(self) -> None:
        parser = build_argument_parser()
        args = parser.parse_args(["run-once", "--dry-run"])
        self.assertEqual(args.command, "run-once")
        self.assertTrue(args.dry_run)

    def test_load_config_rejects_missing_sound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_path = Path(tmp_dir) / "config.json"
            config_path.write_text(
                json.dumps(
                    {
                        "schedule_path": "/tmp/shift_schedule.json",
                        "shift_code": "H",
                        "timezone": "Asia/Tokyo",
                        "daily_hour": 17,
                        "daily_minute": 50,
                        "sound_path": str(Path(tmp_dir) / "missing.aiff"),
                        "repeat_interval_seconds": 6,
                        "max_runtime_seconds": 1800,
                        "notification_title": "title",
                        "notification_body": "body",
                        "pid_path": str(Path(tmp_dir) / "alarm.pid"),
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ShiftHAlarmError, "sound_path"):
                load_config(config_path)
