from __future__ import annotations

import datetime as dt
import json
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from unittest.mock import patch

from shift_h_alarm import _consume_stop_dialog_result
from shift_h_alarm import _display_notification
from shift_h_alarm import ShiftHAlarmConfig
from shift_h_alarm import ShiftHAlarmError
from shift_h_alarm import VolumeSettings
from shift_h_alarm import apply_alarm_volume
from shift_h_alarm import get_volume_settings
from shift_h_alarm import set_output_muted
from shift_h_alarm import set_output_volume
from shift_h_alarm import _terminate_process
from shift_h_alarm import build_argument_parser
from shift_h_alarm import build_default_config
from shift_h_alarm import load_config
from shift_h_alarm import parse_volume_settings
from shift_h_alarm import resolve_shift_status_for_alarm
from shift_h_alarm import restore_output_volume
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
        self.assertTrue(config.boost_output_volume)
        self.assertEqual(config.alarm_output_volume, 100)
        self.assertEqual(config.max_runtime_seconds, 0)
        self.assertTrue(config.sound_path.endswith("assets/shift_h_alarm/codex_alarm_sample_v2_wake_fixed.aiff"))

    def test_build_default_config_uses_generic_shift_notification(self) -> None:
        config = build_default_config(Path("/repo"))
        self.assertEqual(config.notification_title, "シフトアラーム")
        self.assertEqual(config.notification_body, "今日はシフトがあります。")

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
                max_runtime_seconds=0,
                boost_output_volume=True,
                alarm_output_volume=100,
                notification_title="title",
                notification_body="body",
                pid_path=str(Path(tmp_dir) / "alarm.pid"),
            )
            write_config(config_path, config)
            loaded = load_config(config_path)
            self.assertEqual(loaded, config)

    def test_load_config_rejects_oversized_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_path = Path(tmp_dir) / "config.json"
            config_path.write_text('{"schedule_path": "/tmp/shift_schedule.json"}', encoding="utf-8")

            with patch("shift_h_alarm.JSON_STATE_MAX_BYTES", 8):
                with self.assertRaisesRegex(ShiftHAlarmError, "config が大きすぎます"):
                    load_config(config_path)

    def test_should_trigger_today_rings_for_any_shift(self) -> None:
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
                max_runtime_seconds=0,
                boost_output_volume=True,
                alarm_output_volume=100,
                notification_title="title",
                notification_body="body",
                pid_path=str(Path(tmp_dir) / "alarm.pid"),
            )
            self.assertTrue(should_trigger_today(config, target_date=dt.date(2026, 6, 12)))
            self.assertTrue(should_trigger_today(config, target_date=dt.date(2026, 6, 13)))
            self.assertFalse(should_trigger_today(config, target_date=dt.date(2026, 6, 14)))

    def test_should_trigger_today_fails_open_when_month_is_missing(self) -> None:
        schedule_path = self._write_temp_schedule({"months": []})
        with tempfile.TemporaryDirectory() as tmp_dir:
            sound_path = Path(tmp_dir) / "sound.aiff"
            sound_path.write_bytes(b"dummy")
            config = ShiftHAlarmConfig(
                schedule_path=schedule_path,
                shift_code="H",
                timezone="Asia/Tokyo",
                daily_hour=17,
                daily_minute=50,
                sound_path=str(sound_path),
                repeat_interval_seconds=6,
                max_runtime_seconds=0,
                boost_output_volume=True,
                alarm_output_volume=100,
                notification_title="title",
                notification_body="body",
                pid_path=str(Path(tmp_dir) / "alarm.pid"),
            )
            self.assertTrue(should_trigger_today(config, target_date=dt.date(2026, 6, 12)))
            self.assertIsNone(resolve_shift_status_for_alarm(config, target_date=dt.date(2026, 6, 12)))

    def test_stop_alarm_process_returns_false_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            self.assertFalse(stop_alarm_process(pid_path))

    def test_stop_alarm_process_sends_sigterm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            pid_path.write_text("12345", encoding="utf-8")
            with patch("shift_h_alarm._is_alarm_process", return_value=True), patch("os.kill") as kill_mock:
                stopped = stop_alarm_process(pid_path)
            self.assertTrue(stopped)
            kill_mock.assert_called_once_with(12345, signal.SIGTERM)

    def test_stop_alarm_process_cleans_up_stale_unrelated_pid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            pid_path.write_text("12345", encoding="utf-8")
            with patch("shift_h_alarm._is_alarm_process", return_value=False), patch("os.kill") as kill_mock:
                stopped = stop_alarm_process(pid_path)
            self.assertFalse(stopped)
            kill_mock.assert_not_called()
            self.assertFalse(pid_path.exists())

    def test_stop_alarm_process_cleans_up_oversized_pid_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            pid_path.write_text("1" * 65, encoding="utf-8")

            with patch("os.kill") as kill_mock:
                stopped = stop_alarm_process(pid_path)

            self.assertFalse(stopped)
            kill_mock.assert_not_called()
            self.assertFalse(pid_path.exists())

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
                        "max_runtime_seconds": 0,
                        "boost_output_volume": True,
                        "alarm_output_volume": 100,
                        "notification_title": "title",
                        "notification_body": "body",
                        "pid_path": str(Path(tmp_dir) / "alarm.pid"),
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ShiftHAlarmError, "sound_path"):
                load_config(config_path)

    def test_parse_volume_settings(self) -> None:
        settings = parse_volume_settings("output volume:68, input volume:50, alert volume:100, output muted:false")
        self.assertEqual(settings, VolumeSettings(output_volume=68, output_muted=False))

    def test_get_volume_settings_returns_none_on_timeout(self) -> None:
        with patch(
            "shift_h_alarm.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=["osascript"], timeout=10),
        ):
            self.assertIsNone(get_volume_settings())

    def test_set_volume_helpers_ignore_timeout(self) -> None:
        with patch(
            "shift_h_alarm.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=["osascript"], timeout=10),
        ) as run:
            set_output_volume(42)
            set_output_muted(False)
            _display_notification("title", "body")

        self.assertEqual(run.call_count, 3)

    def test_apply_alarm_volume_sets_max_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            sound_path = Path(tmp_dir) / "sound.aiff"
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
                boost_output_volume=True,
                alarm_output_volume=100,
                notification_title="title",
                notification_body="body",
                pid_path=str(Path(tmp_dir) / "alarm.pid"),
            )
            previous = VolumeSettings(output_volume=42, output_muted=True)
            with (
                patch("shift_h_alarm.get_volume_settings", return_value=previous),
                patch("shift_h_alarm.set_output_muted") as muted_mock,
                patch("shift_h_alarm.set_output_volume") as volume_mock,
            ):
                restored = apply_alarm_volume(config)
            self.assertEqual(restored, previous)
            muted_mock.assert_called_once_with(False)
            volume_mock.assert_called_once_with(100)

    def test_restore_output_volume_restores_previous_state(self) -> None:
        previous = VolumeSettings(output_volume=33, output_muted=True)
        with (
            patch("shift_h_alarm.set_output_volume") as volume_mock,
            patch("shift_h_alarm.set_output_muted") as muted_mock,
        ):
            restore_output_volume(previous)
        volume_mock.assert_called_once_with(33)
        muted_mock.assert_called_once_with(True)

    def test_terminate_process_ignores_finished_process(self) -> None:
        process = unittest.mock.Mock()
        process.poll.return_value = 0
        _terminate_process(process)
        process.terminate.assert_not_called()

    def test_terminate_process_kills_when_wait_times_out(self) -> None:
        process = unittest.mock.Mock()
        process.poll.return_value = None
        process.wait.side_effect = subprocess.TimeoutExpired(cmd="osascript", timeout=2)
        _terminate_process(process)
        process.terminate.assert_called_once()
        process.kill.assert_called_once()

    def test_consume_stop_dialog_result_requests_stop_only_on_success(self) -> None:
        ok_process = Mock()
        ok_process.poll.return_value = 0
        should_stop, updated = _consume_stop_dialog_result(ok_process)
        self.assertTrue(should_stop)
        self.assertIsNone(updated)

        failed_process = Mock()
        failed_process.poll.return_value = 1
        should_stop, updated = _consume_stop_dialog_result(failed_process)
        self.assertFalse(should_stop)
        self.assertIsNone(updated)

        running_process = Mock()
        running_process.poll.return_value = None
        should_stop, updated = _consume_stop_dialog_result(running_process)
        self.assertFalse(should_stop)
        self.assertIs(updated, running_process)
