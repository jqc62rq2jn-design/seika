from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from json_state_backup import backup_corrupt_json_file, load_json_dict_with_backup


class _FrozenDateTime(dt.datetime):
    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        fixed = cls(2026, 3, 6, 12, 0, 0, 123456, tzinfo=dt.timezone.utc)
        if tz is None:
            return fixed.replace(tzinfo=None)
        return fixed.astimezone(tz)


class JsonStateBackupTests(unittest.TestCase):
    def test_backup_corrupt_json_file_creates_unique_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            with patch("json_state_backup.dt.datetime", _FrozenDateTime):
                path.write_text("{broken", encoding="utf-8")
                backup1 = backup_corrupt_json_file(path)
                path.write_text("{broken-again", encoding="utf-8")
                backup2 = backup_corrupt_json_file(path)

        self.assertIsNotNone(backup1)
        self.assertIsNotNone(backup2)
        assert backup1 is not None
        assert backup2 is not None
        self.assertNotEqual(backup1.name, backup2.name)
        self.assertTrue(backup1.name.startswith("state.json.broken.20260306T120000.123456Z"))
        self.assertTrue(backup2.name.startswith("state.json.broken.20260306T120000.123456Z"))

    def test_load_json_dict_with_backup_moves_corrupted_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            path.write_text("{broken", encoding="utf-8")

            with self.assertLogs(level="WARNING") as logs:
                loaded = load_json_dict_with_backup(
                    path,
                    default_factory=lambda: {"fallback": True},
                )

            self.assertEqual(loaded, {"fallback": True})
            self.assertFalse(path.exists())
            backups = list(Path(tmp_dir).glob("state.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken")
            self.assertIn("state ファイルが壊れていたため", "\n".join(logs.output))

    def test_load_json_dict_with_backup_moves_invalid_root_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            path.write_text("[]", encoding="utf-8")

            with self.assertLogs(level="WARNING") as logs:
                loaded = load_json_dict_with_backup(
                    path,
                    default_factory=lambda: {"fallback": True},
                )

            self.assertEqual(loaded, {"fallback": True})
            self.assertFalse(path.exists())
            backups = list(Path(tmp_dir).glob("state.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "[]")
            self.assertIn("state ファイルのJSONルートが不正なため", "\n".join(logs.output))
