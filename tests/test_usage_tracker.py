from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from json_state_backup import JsonStateFutureVersionError
from usage_tracker import UsageTracker


class _FrozenDateTime(dt.datetime):
    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        fixed = cls(2026, 3, 11, 9, 35, 0, 123456, tzinfo=dt.timezone.utc)
        if tz is None:
            return fixed.replace(tzinfo=None)
        return fixed.astimezone(tz)


class UsageTrackerTests(unittest.TestCase):
    def test_add_tokens_writes_usage_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            fixed_now = dt.datetime(2026, 2, 10, tzinfo=dt.timezone.utc)
            with patch("usage_tracker.utc_now", return_value=fixed_now):
                tracker = UsageTracker(str(usage_path), retention_days=90)
                saved_successfully = tracker.add_tokens(12)

            self.assertTrue(saved_successfully)
            saved = json.loads(usage_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], 1)
            self.assertEqual(saved["days"]["2026-02-10"]["tokens"], 12)
            self.assertEqual(saved["days"]["2026-02-10"]["calls"], 1)

    def test_add_tokens_rolls_back_memory_and_cleans_temp_file_when_replace_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            fixed_now = dt.datetime(2026, 2, 10, tzinfo=dt.timezone.utc)
            with patch("usage_tracker.utc_now", return_value=fixed_now):
                tracker = UsageTracker(str(usage_path), retention_days=90)
                self.assertTrue(tracker.add_tokens(12))
                with patch.object(Path, "replace", side_effect=OSError("disk full")):
                    saved_successfully = tracker.add_tokens(8)

            self.assertFalse(saved_successfully)
            self.assertEqual(tracker.data["2026-02-10"]["tokens"], 12)
            saved = json.loads(usage_path.read_text(encoding="utf-8"))
            self.assertEqual(
                saved["days"]["2026-02-10"],
                {"tokens": 12, "calls": 1},
            )
            self.assertFalse(usage_path.with_suffix(".json.tmp").exists())

    def test_prunes_old_entries_on_load(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            usage_path.write_text(
                json.dumps(
                    {
                        "2026-02-05": {"tokens": 100, "calls": 2},
                        "2026-02-09": {"tokens": 30, "calls": 1},
                    }
                ),
                encoding="utf-8",
            )

            fixed_now = dt.datetime(2026, 2, 10, tzinfo=dt.timezone.utc)
            with patch("usage_tracker.utc_now", return_value=fixed_now):
                UsageTracker(str(usage_path), retention_days=2)

            saved = json.loads(usage_path.read_text(encoding="utf-8"))
            self.assertNotIn("2026-02-05", saved["days"])
            self.assertIn("2026-02-09", saved["days"])

    def test_moves_corrupted_file_to_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            usage_path.write_text("{not json", encoding="utf-8")

            UsageTracker(str(usage_path), retention_days=90)

            backups = sorted(Path(tmpdir).glob("reply_usage.json.broken.*"))
            self.assertTrue(backups)
            self.assertFalse(usage_path.exists())

    def test_moves_non_dict_root_to_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            usage_path.write_text("[]", encoding="utf-8")

            tracker = UsageTracker(str(usage_path), retention_days=90)

            self.assertEqual(tracker.data, {})
            backups = sorted(Path(tmpdir).glob("reply_usage.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "[]")
            self.assertFalse(usage_path.exists())

    def test_malformed_nested_state_is_backed_up_to_safe_default(self) -> None:
        variants = (
            {"schema_version": 1, "days": []},
            {"schema_version": 1, "days": {"2026-02-10": []}},
            {
                "schema_version": 1,
                "days": {"2026-02-10": {"tokens": "1", "calls": 1}},
            },
            {
                "schema_version": 1,
                "days": {"2026-02-10": {"tokens": 1, "calls": -1}},
            },
            {
                "schema_version": 1,
                "days": {"2026-2-10": {"tokens": 1, "calls": 1}},
            },
        )
        for payload in variants:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as tmpdir:
                    usage_path = Path(tmpdir) / "reply_usage.json"
                    original = json.dumps(payload)
                    usage_path.write_text(original, encoding="utf-8")

                    tracker = UsageTracker(str(usage_path), retention_days=90)

                    self.assertEqual(tracker.data, {})
                    backups = sorted(Path(tmpdir).glob("reply_usage.json.broken.*"))
                    self.assertEqual(len(backups), 1)
                    self.assertEqual(backups[0].read_text(encoding="utf-8"), original)
                    self.assertFalse(usage_path.exists())

    def test_legacy_state_is_migrated_when_next_saved(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            usage_path.write_text(
                json.dumps({"2026-02-10": {"tokens": 12, "calls": 1}}),
                encoding="utf-8",
            )
            fixed_now = dt.datetime(2026, 2, 10, tzinfo=dt.timezone.utc)

            with patch("usage_tracker.utc_now", return_value=fixed_now):
                tracker = UsageTracker(str(usage_path), retention_days=90)
                self.assertTrue(tracker.add_tokens(8))

            saved = json.loads(usage_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], 1)
            self.assertEqual(saved["days"]["2026-02-10"], {"tokens": 20, "calls": 2})

    def test_future_schema_version_stops_without_moving_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            payload = {"schema_version": 2, "days": {}}
            original = json.dumps(payload)
            usage_path.write_text(original, encoding="utf-8")

            with self.assertRaises(JsonStateFutureVersionError):
                UsageTracker(str(usage_path), retention_days=90)

            self.assertEqual(usage_path.read_text(encoding="utf-8"), original)
            self.assertEqual(list(Path(tmpdir).glob("reply_usage.json.broken.*")), [])

    def test_backup_names_remain_unique_when_same_timestamp_repeats(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            with patch("json_state_backup.dt.datetime", _FrozenDateTime):
                usage_path.write_text("{broken", encoding="utf-8")
                UsageTracker(str(usage_path), retention_days=90)
                usage_path.write_text("[]", encoding="utf-8")
                UsageTracker(str(usage_path), retention_days=90)

            backups = sorted(Path(tmpdir).glob("reply_usage.json.broken.*"))
            self.assertEqual(len(backups), 2)
            self.assertNotEqual(backups[0].name, backups[1].name)

    def test_summarize_window_includes_zero_days(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            usage_path = Path(tmpdir) / "reply_usage.json"
            usage_path.write_text(
                json.dumps(
                    {
                        "2026-02-08": {"tokens": 20, "calls": 2},
                        "2026-02-10": {"tokens": 10, "calls": 1},
                    }
                ),
                encoding="utf-8",
            )

            fixed_now = dt.datetime(2026, 2, 10, tzinfo=dt.timezone.utc)
            with patch("usage_tracker.utc_now", return_value=fixed_now):
                tracker = UsageTracker(str(usage_path), retention_days=90)
                summary = tracker.summarize_window(3)

        self.assertEqual(summary.days, 3)
        self.assertEqual(summary.total_tokens, 30)
        self.assertEqual(summary.total_calls, 3)
        self.assertEqual(summary.active_days, 2)
        self.assertAlmostEqual(summary.average_tokens_per_day, 10.0)
