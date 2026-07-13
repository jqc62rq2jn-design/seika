from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from json_state_backup import (
    BROKEN_BACKUP_MAX_PER_PATH,
    JsonStateFileTooLargeError,
    JsonStateFutureVersionError,
    JsonStateSchemaError,
    backup_corrupt_json_file,
    collect_broken_backup_usage,
    load_json_dict_with_backup,
    load_versioned_json_dict_with_backup,
    prune_broken_backups,
    read_json_state_text,
)


class _FrozenDateTime(dt.datetime):
    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        fixed = cls(2026, 3, 6, 12, 0, 0, 123456, tzinfo=dt.timezone.utc)
        if tz is None:
            return fixed.replace(tzinfo=None)
        return fixed.astimezone(tz)


class JsonStateBackupTests(unittest.TestCase):
    @staticmethod
    def _write_backup(
        root: Path,
        *,
        source_name: str,
        timestamp: str,
        size: int = 1,
        counter: int | None = None,
    ) -> Path:
        suffix = f".{counter}" if counter is not None else ""
        path = root / f"{source_name}.broken.{timestamp}{suffix}"
        path.write_bytes(b"x" * size)
        return path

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

    def test_backup_corrupt_json_file_enforces_per_path_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            path = root / "state.json"
            with patch("json_state_backup.dt.datetime", _FrozenDateTime):
                for index in range(BROKEN_BACKUP_MAX_PER_PATH + 2):
                    path.write_text(f"broken-{index}", encoding="utf-8")
                    backup_corrupt_json_file(path)

            backups = sorted(root.glob("state.json.broken.*"))
            self.assertEqual(len(backups), BROKEN_BACKUP_MAX_PER_PATH)
            self.assertIn(
                "broken-6",
                {backup.read_text(encoding="utf-8") for backup in backups},
            )

    def test_backup_corrupt_json_file_survives_retention_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            path.write_text("broken", encoding="utf-8")

            with (
                patch(
                    "json_state_backup.prune_broken_backups",
                    side_effect=RuntimeError("scan failed"),
                ),
                self.assertLogs(level="ERROR") as logs,
            ):
                backup = backup_corrupt_json_file(path)

            self.assertIsNotNone(backup)
            assert backup is not None
            self.assertTrue(backup.exists())
            self.assertFalse(path.exists())
            self.assertIn("retention failed", "\n".join(logs.output))

    def test_prune_broken_backups_applies_age_count_and_total_bytes_limits(self) -> None:
        now = dt.datetime(2026, 3, 31, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            old = self._write_backup(
                root,
                source_name="old.json",
                timestamp="20260101T000000.000000Z",
                size=4,
            )
            protected_old = self._write_backup(
                root,
                source_name="protected.json",
                timestamp="20260102T000000.000000Z",
                size=4,
            )
            for index, day in enumerate((20, 21, 22, 23), start=1):
                self._write_backup(
                    root,
                    source_name=f"state-{index}.json",
                    timestamp=f"202603{day:02d}T000000.000000Z",
                    size=4,
                )

            with self.assertLogs(level="INFO") as logs:
                result = prune_broken_backups(
                    root,
                    protected_path=protected_old,
                    now=now,
                    max_per_path=5,
                    max_total_count=3,
                    max_age_days=30,
                    max_total_bytes=8,
                )

            self.assertFalse(old.exists())
            self.assertTrue(protected_old.exists())
            self.assertEqual(result.remaining.count, 2)
            self.assertEqual(result.remaining.total_bytes, 8)
            self.assertEqual(result.failed_count, 0)
            log_text = "\n".join(logs.output)
            self.assertIn("deleted_bytes=", log_text)
            self.assertIn("reasons=", log_text)

    def test_prune_broken_backups_enforces_per_path_bytes(self) -> None:
        now = dt.datetime(2026, 3, 31, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            backups = [
                self._write_backup(
                    root,
                    source_name="state.json",
                    timestamp=f"2026032{day}T000000.000000Z",
                    size=4,
                )
                for day in (0, 1, 2)
            ]

            result = prune_broken_backups(
                root,
                protected_path=backups[-1],
                now=now,
                max_per_path=5,
                max_bytes_per_path=8,
                max_total_count=100,
                max_age_days=30,
                max_total_bytes=100,
            )
            protected_exists = backups[-1].exists()

        self.assertEqual(result.remaining.count, 2)
        self.assertEqual(result.remaining.max_per_source_bytes, 8)
        self.assertTrue(protected_exists)

    def test_collect_broken_backup_usage_warns_near_per_path_limit(self) -> None:
        now = dt.datetime(2026, 3, 6, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            for index in range(4):
                self._write_backup(
                    root,
                    source_name="state.json",
                    timestamp=f"2026030{index + 1}T000000.000000Z",
                )

            usage = collect_broken_backup_usage(root, now=now)

        self.assertEqual(usage.count, 4)
        self.assertEqual(usage.max_per_source_count, 4)
        self.assertTrue(usage.warning)

    def test_prune_broken_backups_reports_unlink_failure_without_losing_files(self) -> None:
        now = dt.datetime(2026, 3, 6, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            for day in (1, 2):
                self._write_backup(
                    root,
                    source_name="state.json",
                    timestamp=f"2026030{day}T000000.000000Z",
                )

            with (
                patch.object(Path, "unlink", side_effect=PermissionError("denied")),
                self.assertLogs(level="WARNING") as logs,
            ):
                result = prune_broken_backups(
                    root,
                    now=now,
                    max_per_path=1,
                    max_total_count=100,
                    max_age_days=30,
                    max_total_bytes=100,
                )

            self.assertEqual(result.deleted_count, 0)
            self.assertEqual(result.failed_count, 1)
            self.assertEqual(result.remaining.count, 2)
            self.assertIn("failed=1", "\n".join(logs.output))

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

    def test_read_json_state_text_rejects_oversized_file_without_loading_all(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            path.write_text("12345", encoding="utf-8")

            with self.assertRaises(JsonStateFileTooLargeError):
                read_json_state_text(path, max_bytes=4)

    def test_load_json_dict_with_backup_moves_oversized_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            path.write_text('{"ok": true}', encoding="utf-8")

            with self.assertLogs(level="WARNING") as logs:
                loaded = load_json_dict_with_backup(
                    path,
                    default_factory=lambda: {"fallback": True},
                    max_bytes=4,
                )

            self.assertEqual(loaded, {"fallback": True})
            self.assertFalse(path.exists())
            backups = list(Path(tmp_dir).glob("state.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), '{"ok": true}')
            self.assertIn("state ファイルが大きすぎるため", "\n".join(logs.output))

    def test_load_json_dict_with_backup_moves_non_utf8_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            path.write_bytes(b"\xff\xfe")

            with self.assertLogs(level="WARNING") as logs:
                loaded = load_json_dict_with_backup(
                    path,
                    default_factory=lambda: {"fallback": True},
                )

            self.assertEqual(loaded, {"fallback": True})
            self.assertFalse(path.exists())
            backups = list(Path(tmp_dir).glob("state.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), b"\xff\xfe")
            self.assertIn("state ファイルをUTF-8として読めないため", "\n".join(logs.output))

    def test_versioned_loader_migrates_and_validates_nested_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            path.write_text(
                json.dumps({"schema_version": 1, "items": ["a"]}),
                encoding="utf-8",
            )

            def migrate(state: dict, _version: int) -> dict:
                state["items"].append("b")
                return state

            def validate(state: dict) -> None:
                if not isinstance(state.get("items"), list):
                    raise JsonStateSchemaError("items must be an array")

            loaded = load_versioned_json_dict_with_backup(
                path,
                default_factory=lambda: {"schema_version": 2, "items": []},
                current_version=2,
                migrator=migrate,
                validator=validate,
            )

            self.assertEqual(loaded, {"schema_version": 2, "items": ["a", "b"]})
            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8")),
                {"schema_version": 1, "items": ["a"]},
            )

    def test_versioned_loader_backs_up_invalid_nested_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            path.write_text(
                json.dumps({"schema_version": 1, "items": {}}),
                encoding="utf-8",
            )

            def validate(state: dict) -> None:
                if not isinstance(state.get("items"), list):
                    raise JsonStateSchemaError("items must be an array")

            with self.assertLogs(level="WARNING"):
                loaded = load_versioned_json_dict_with_backup(
                    path,
                    default_factory=lambda: {"schema_version": 1, "items": []},
                    current_version=1,
                    validator=validate,
                )

            self.assertEqual(loaded, {"schema_version": 1, "items": []})
            self.assertFalse(path.exists())
            backups = list(Path(tmp_dir).glob("state.json.broken.*"))
            self.assertEqual(len(backups), 1)

    def test_versioned_loader_rejects_future_version_without_moving_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "state.json"
            payload = {"schema_version": 3, "items": []}
            path.write_text(json.dumps(payload), encoding="utf-8")

            with self.assertRaises(JsonStateFutureVersionError):
                load_versioned_json_dict_with_backup(
                    path,
                    default_factory=lambda: {"schema_version": 2, "items": []},
                    current_version=2,
                    validator=lambda _state: None,
                )

            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), payload)
            self.assertEqual(list(Path(tmp_dir).glob("state.json.broken.*")), [])
