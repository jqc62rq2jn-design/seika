from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from seika_doctor import generate_doctor_checks


class SeikaDoctorTests(unittest.TestCase):
    def _config(self, tmp_dir: str) -> SimpleNamespace:
        return SimpleNamespace(
            target_channel_ids={123},
            codex_exec_enabled=True,
            x_feed_enabled=True,
            codex_exec_thread_state_path=str(Path(tmp_dir) / "data" / "threads.json"),
            usage_file=str(Path(tmp_dir) / "data" / "reply_usage.json"),
        )

    def test_generate_doctor_checks_reports_codex_binary_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)

            def fake_which(_: str) -> str | None:
                return None

            checks = generate_doctor_checks(
                config,
                x_feed_started=False,
                which=fake_which,
            )
        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["codex.binary"].level, "ERROR")

    def test_generate_doctor_checks_reports_codex_login_warn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)

            def fake_which(_: str) -> str | None:
                return "/usr/bin/codex"

            def fake_run(_: list[str], __: int) -> tuple[int, str, str]:
                return 1, "", "not logged in"

            checks = generate_doctor_checks(
                config,
                x_feed_started=False,
                which=fake_which,
                run_command=fake_run,
            )
        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["codex.login"].level, "WARN")

    def test_generate_doctor_checks_reports_writable_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)

            checks = generate_doctor_checks(
                config,
                x_feed_started=False,
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )
        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["file.thread_state_dir"].level, "OK")
        self.assertEqual(by_name["file.usage_dir"].level, "OK")

