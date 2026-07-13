from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from feed_health import FeedHealthSnapshot
from seika_state import create_runtime_state
from seika_doctor import generate_doctor_checks
from safe_xml import RemoteXMLRuntimeStatus
from tests.test_support import make_config


class SeikaDoctorTests(unittest.TestCase):
    def _config(self, tmp_dir: str) -> SimpleNamespace:
        return SimpleNamespace(
            target_guild_id=456,
            target_channel_ids={123},
            allow_all_talk_channels=False,
            operator_user_ids={789},
            codex_exec_enabled=True,
            codex_exec_sandbox="read-only",
            codex_exec_model="gpt-5.4",
            x_feed_enabled=True,
            pixiv_feed_enabled=True,
            youtube_feed_enabled=True,
            cover_feed_enabled=True,
            coveredge_feed_enabled=True,
            apple_newsroom_feed_enabled=True,
            white_house_feed_enabled=True,
            openai_release_feed_enabled=True,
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
        self.assertIn("codex.model", by_name)

    def test_generate_doctor_checks_reports_remote_xml_runtime_versions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            checks = generate_doctor_checks(
                self._config(tmp_dir),
                x_feed_started=False,
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["xml.remote_parser"].level, "OK")
        self.assertIn("defusedxml.ElementTree", by_name["xml.remote_parser"].detail)
        self.assertIn("version=0.7.1", by_name["xml.remote_parser"].detail)
        self.assertIn("expat=", by_name["xml.remote_parser"].detail)

    def test_generate_doctor_checks_errors_when_remote_xml_self_test_fails(self) -> None:
        unsafe_status = RemoteXMLRuntimeStatus(
            safe=False,
            parser_name="defusedxml.ElementTree",
            parser_version="missing",
            expat_version="expat_2.2.8",
            detail="defusedxml is unavailable",
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch(
                "seika_doctor.get_remote_xml_runtime_status",
                return_value=unsafe_status,
            ):
                checks = generate_doctor_checks(
                    self._config(tmp_dir),
                    x_feed_started=False,
                    which=lambda _: "/usr/bin/codex",
                    run_command=lambda _cmd, _timeout: (0, "ok", ""),
                )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["xml.remote_parser"].level, "ERROR")
        self.assertIn("protection=failed", by_name["xml.remote_parser"].detail)

    def test_generate_doctor_checks_errors_when_talk_scope_and_operators_are_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)
            config.target_guild_id = 0
            config.target_channel_ids = set()
            config.operator_user_ids = set()

            checks = generate_doctor_checks(
                config,
                x_feed_started=False,
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["config.target_guild"].level, "ERROR")
        self.assertEqual(by_name["config.target_channels"].level, "ERROR")
        self.assertEqual(by_name["config.operators"].level, "ERROR")

    def test_generate_doctor_checks_warns_for_explicit_all_channels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)
            config.target_channel_ids = set()
            config.allow_all_talk_channels = True

            checks = generate_doctor_checks(
                config,
                x_feed_started=False,
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["config.target_guild"].level, "OK")
        self.assertEqual(by_name["config.target_channels"].level, "WARN")
        self.assertEqual(by_name["config.operators"].level, "OK")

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

    def test_generate_doctor_checks_warns_for_broken_backup_usage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)
            data_dir = Path(tmp_dir) / "data"
            data_dir.mkdir(parents=True)
            for index in range(4):
                backup = data_dir / (
                    f"threads.json.broken.2026030{index + 1}T000000.000000Z"
                )
                backup.write_text("broken", encoding="utf-8")

            checks = generate_doctor_checks(
                config,
                x_feed_started=False,
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["state.broken_backups"].level, "WARN")
        self.assertIn("count=4/100", by_name["state.broken_backups"].detail)
        self.assertIn("max_per_path=4/5", by_name["state.broken_backups"].detail)

    def test_generate_doctor_checks_includes_runtime_bot_metrics(self) -> None:
        config = make_config()
        state = create_runtime_state(config)
        state.bot_message_timestamps[456].append(dt.datetime.now(dt.timezone.utc))
        state.recent_channel_speakers_are_bot[456].extend([True, False, True, False, False, False])
        state.bot_reply_outcomes[456].extend([True, False, True])

        checks = generate_doctor_checks(
            config,
            x_feed_started=False,
            state=state,
            which=lambda _: "/usr/bin/codex",
            run_command=lambda _cmd, _timeout: (0, "ok", ""),
        )
        by_name = {check.name: check for check in checks}
        self.assertIn("metrics.bot_behavior", by_name)
        self.assertIn("natural_reply_rate", by_name["metrics.bot_behavior"].detail)

    def test_generate_doctor_checks_warns_when_danger_full_access_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)
            config.codex_exec_sandbox = "danger-full-access"

            checks = generate_doctor_checks(
                config,
                x_feed_started=False,
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["codex.sandbox"].level, "WARN")
        self.assertIn("danger-full-access", by_name["codex.sandbox"].detail)

    def test_generate_doctor_checks_warns_when_enabled_feed_is_not_started(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)

            checks = generate_doctor_checks(
                config,
                x_feed_started=False,
                pixiv_feed_started=False,
                youtube_feed_started=False,
                cover_feed_started=False,
                coveredge_feed_started=False,
                apple_newsroom_feed_started=False,
                white_house_feed_started=False,
                openai_release_feed_started=False,
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["pixiv_feed.runtime"].level, "WARN")
        self.assertEqual(by_name["youtube_feed.runtime"].level, "WARN")
        self.assertEqual(by_name["cover_feed.runtime"].level, "WARN")
        self.assertEqual(by_name["coveredge_feed.runtime"].level, "WARN")
        self.assertEqual(by_name["apple_newsroom_feed.runtime"].level, "WARN")
        self.assertEqual(by_name["white_house_feed.runtime"].level, "WARN")
        self.assertEqual(by_name["openai_release_feed.runtime"].level, "WARN")

    def test_generate_doctor_checks_warns_when_codex_worker_queue_is_degraded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)

            checks = generate_doctor_checks(
                config,
                x_feed_started=True,
                pixiv_feed_started=True,
                youtube_feed_started=True,
                cover_feed_started=True,
                coveredge_feed_started=True,
                apple_newsroom_feed_started=True,
                white_house_feed_started=True,
                openai_release_feed_started=True,
                codex_worker_claim_failures=3,
                codex_worker_last_error="OperationalError: database is locked",
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["codex.worker_queue"].level, "WARN")
        self.assertIn("claim_failures=3", by_name["codex.worker_queue"].detail)

    def test_generate_doctor_checks_uses_feed_health_snapshot_details(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = self._config(tmp_dir)

            checks = generate_doctor_checks(
                config,
                x_feed_started=True,
                feed_healths=[
                    FeedHealthSnapshot(
                        name="x_feed",
                        enabled=True,
                        started=True,
                        loop_alive=True,
                        last_success_at=dt.datetime(2026, 3, 11, 9, 0, tzinfo=dt.timezone.utc),
                        last_error=(
                            "degraded_targets=1 [bad(consecutive=1, last_error=RuntimeError: boom)]"
                        ),
                        last_error_at=dt.datetime(2026, 3, 11, 9, 1, tzinfo=dt.timezone.utc),
                        consecutive_failures=1,
                        degraded_targets=("bad",),
                    ),
                    FeedHealthSnapshot(
                        name="pixiv_feed",
                        enabled=True,
                        started=True,
                        loop_alive=True,
                        last_success_at=dt.datetime(2026, 3, 11, 9, 0, tzinfo=dt.timezone.utc),
                        last_error="RuntimeError: pixiv boom",
                        last_error_at=dt.datetime(2026, 3, 11, 9, 1, tzinfo=dt.timezone.utc),
                        consecutive_failures=2,
                        degraded_targets=("100", "200"),
                    ),
                    FeedHealthSnapshot(
                        name="youtube_feed",
                        enabled=True,
                        started=True,
                        loop_alive=True,
                        last_success_at=dt.datetime(2026, 3, 11, 9, 0, tzinfo=dt.timezone.utc),
                        last_error=(
                            "degraded_targets=1 "
                            "[https://www.youtube.com/@bad(consecutive=1, last_error=RuntimeError: boom)]"
                        ),
                        last_error_at=dt.datetime(2026, 3, 11, 9, 1, tzinfo=dt.timezone.utc),
                        consecutive_failures=1,
                        degraded_targets=("https://www.youtube.com/@bad",),
                    ),
                ],
                pixiv_feed_started=True,
                youtube_feed_started=True,
                cover_feed_started=True,
                coveredge_feed_started=True,
                apple_newsroom_feed_started=True,
                white_house_feed_started=True,
                openai_release_feed_started=True,
                which=lambda _: "/usr/bin/codex",
                run_command=lambda _cmd, _timeout: (0, "ok", ""),
            )

        by_name = {check.name: check for check in checks}
        self.assertEqual(by_name["pixiv_feed.runtime"].level, "WARN")
        self.assertIn("loop_alive=True", by_name["pixiv_feed.runtime"].detail)
        self.assertIn("consecutive_failures=2", by_name["pixiv_feed.runtime"].detail)
        self.assertIn("degraded_targets=100,200", by_name["pixiv_feed.runtime"].detail)
        self.assertEqual(by_name["x_feed.lock"].level, "WARN")
        self.assertIn("degraded_targets=1", by_name["x_feed.lock"].detail)
        self.assertEqual(by_name["youtube_feed.runtime"].level, "WARN")
        self.assertIn("degraded_targets=1", by_name["youtube_feed.runtime"].detail)
