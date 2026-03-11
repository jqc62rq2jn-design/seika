from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from seika_runtime_store import SeikaRuntimeStore


class SeikaRuntimeStoreTests(unittest.TestCase):
    def _store(self, tmp_dir: str) -> SeikaRuntimeStore:
        return SeikaRuntimeStore(
            path=str(Path(tmp_dir) / "runtime.json"),
            feature_names=["join", "starter", "x_feed"],
            corrupt_pause_mode="all-paused",
            audit_max_entries=3,
        )

    def test_restore_feature_paused_uses_saved_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "runtime.json"
            path.write_text(
                json.dumps({"manual_paused_features": {"join": True, "starter": False}}),
                encoding="utf-8",
            )

            store = self._store(tmp_dir)
            restored = store.restore_feature_paused({"join": False, "starter": True, "x_feed": False})

        self.assertEqual(restored["join"], True)
        self.assertEqual(restored["starter"], False)
        self.assertEqual(restored["x_feed"], False)
        self.assertTrue(store.pause_state_restored)

    def test_restore_feature_paused_uses_safe_defaults_when_corrupted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "runtime.json"
            path.write_text("{not json", encoding="utf-8")

            store = self._store(tmp_dir)
            restored = store.restore_feature_paused({"join": False, "starter": False, "x_feed": False})

        self.assertEqual(restored["join"], True)
        self.assertEqual(restored["starter"], True)
        self.assertEqual(restored["x_feed"], True)
        self.assertTrue(store.warning)

    def test_channel_policy_and_codex_output_mode_persist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = self._store(tmp_dir)
            store.set_channel_policy(channel_id=123, feature="join", enabled=False)
            store.set_channel_policy(channel_id=123, feature="x_link_translation", enabled=True)
            store.set_channel_policy(channel_id=123, feature="pixiv_feed", enabled=False)
            store.set_channel_policy(channel_id=123, feature="openai_release_feed", enabled=True)
            store.set_channel_policy(
                channel_id=123,
                feature="codex_output_mode",
                codex_output_mode="final-only",
            )

            reloaded = self._store(tmp_dir)

        self.assertEqual(reloaded.channel_feature_enabled(123, "join"), False)
        self.assertEqual(reloaded.channel_feature_enabled(123, "x_link_translation"), True)
        self.assertEqual(reloaded.channel_feature_enabled(123, "pixiv_feed"), False)
        self.assertEqual(reloaded.channel_feature_enabled(123, "openai_release_feed"), True)
        self.assertEqual(reloaded.codex_output_mode(123), "final-only")

    def test_append_audit_entry_keeps_recent_entries_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = self._store(tmp_dir)
            store.append_audit_entry(user_id=1, command="one", result="ok")
            store.append_audit_entry(user_id=2, command="two", result="ok")
            store.append_audit_entry(user_id=3, command="three", result="ok")
            store.append_audit_entry(user_id=4, command="four", result="ok")

            entries = store.recent_audit_entries(10)

        self.assertEqual([entry.command for entry in entries], ["four", "three", "two"])
