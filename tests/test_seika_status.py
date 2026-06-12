from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from features.common import BotBehaviorChannelMetrics, BotBehaviorMetricsSummary
from seika_status import (
    RuntimeGitState,
    build_behavior_metric_lines,
    detect_cover_feed_lock_state,
    detect_coveredge_feed_lock_state,
    detect_apple_newsroom_feed_lock_state,
    build_status_lines,
    detect_openai_release_feed_lock_state,
    detect_pixiv_feed_lock_state,
    detect_white_house_feed_lock_state,
    detect_x_feed_lock_state,
    detect_youtube_feed_lock_state,
    format_runtime_git_state,
    summarize_ids,
)


class SeikaStatusTests(unittest.TestCase):
    def test_summarize_ids_compacts_long_lists(self) -> None:
        summary = summarize_ids({1, 2, 3, 4, 5, 6}, max_items=3)
        self.assertEqual(summary, "1,2,3,...(+3)")

    def test_detect_x_feed_lock_state_reports_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".x_feed.lock"
            self.assertEqual(detect_x_feed_lock_state(lock_path), "absent")

    def test_detect_x_feed_lock_state_reports_stale_pid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".x_feed.lock"
            lock_path.write_text("pid=999999\n", encoding="utf-8")
            self.assertEqual(detect_x_feed_lock_state(lock_path), "stale(pid=999999)")

    def test_detect_x_feed_lock_state_reports_held_current_pid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".x_feed.lock"
            lock_path.write_text(f"pid={os.getpid()}\n", encoding="utf-8")
            self.assertEqual(detect_x_feed_lock_state(lock_path), f"held(pid={os.getpid()})")

    def test_detect_x_feed_lock_state_bounds_lock_file_reads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".x_feed.lock"
            lock_path.write_text("x" * 1024, encoding="utf-8")
            self.assertEqual(detect_x_feed_lock_state(lock_path), "exists(too_large)")

    def test_detect_pixiv_feed_lock_state_reports_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".pixiv_feed.lock"
            self.assertEqual(detect_pixiv_feed_lock_state(lock_path), "absent")

    def test_format_runtime_git_state_reports_details(self) -> None:
        text = format_runtime_git_state(
            RuntimeGitState(
                branch="master",
                head="a456f5ce3a71",
                tracked_dirty=False,
                untracked_count=2,
            )
        )
        self.assertEqual(
            text,
            "runtime_git: branch=master head=a456f5ce3a71 tracked_dirty=False untracked_count=2",
        )

    def test_build_status_lines_includes_verbose_details(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".x_feed.lock"
            pixiv_lock_path = Path(tmp_dir) / ".pixiv_feed.lock"
            youtube_lock_path = Path(tmp_dir) / ".youtube_feed.lock"
            cover_lock_path = Path(tmp_dir) / ".cover_feed.lock"
            coveredge_lock_path = Path(tmp_dir) / ".coveredge_feed.lock"
            apple_newsroom_lock_path = Path(tmp_dir) / ".apple_newsroom_feed.lock"
            white_house_lock_path = Path(tmp_dir) / ".white_house_feed.lock"
            openai_release_lock_path = Path(tmp_dir) / ".openai_release_feed.lock"
            lines = build_status_lines(
                join_state="running",
                starter_state="paused",
                year_progress_state="running",
                year_progress_started=True,
                year_progress_enabled=True,
                year_progress_timezone="Asia/Tokyo",
                year_progress_check_interval_seconds=3600,
                pause_state_restored=True,
                pause_state_warning="",
                quiet_hours_timezone="Asia/Tokyo",
                quiet_hours_description="starter=00:00-08:00",
                active_quiet_hours_features=("starter",),
                x_feed_state="running",
                x_feed_started=True,
                x_feed_enabled=True,
                x_feed_failure_count=2,
                x_feed_consecutive_failures=1,
                x_feed_last_error="RuntimeError: boom",
                pixiv_feed_state="running",
                pixiv_feed_started=False,
                pixiv_feed_enabled=True,
                pixiv_feed_last_error="RuntimeError: pixiv",
                youtube_feed_state="running",
                youtube_feed_started=False,
                youtube_feed_enabled=True,
                youtube_feed_last_error="RuntimeError: youtube",
                cover_feed_state="running",
                cover_feed_started=False,
                cover_feed_enabled=True,
                cover_feed_last_error="RuntimeError: cover",
                coveredge_feed_state="running",
                coveredge_feed_started=False,
                coveredge_feed_enabled=True,
                coveredge_feed_last_error="RuntimeError: coveredge",
                apple_newsroom_feed_state="running",
                apple_newsroom_feed_started=False,
                apple_newsroom_feed_enabled=True,
                apple_newsroom_feed_last_error="RuntimeError: apple",
                white_house_feed_state="running",
                white_house_feed_started=False,
                white_house_feed_enabled=True,
                white_house_feed_last_error="RuntimeError: whitehouse",
                openai_release_feed_state="running",
                openai_release_feed_started=False,
                openai_release_feed_enabled=True,
                openai_release_feed_last_error="RuntimeError: openai",
                tokens_today=100,
                operator_user_ids={3, 1},
                target_channel_ids={20, 10},
                codex_enabled=True,
                codex_public=False,
                codex_model="gpt-5.4",
                codex_sandbox="workspace-write",
                codex_timeout_seconds=120,
                codex_output_mode="final-only",
                codex_locked_keys=2,
                codex_worker_claim_failures=3,
                codex_worker_last_error="OperationalError: locked",
                policy_channel_count=1,
                runtime_git_state=RuntimeGitState(
                    branch="master",
                    head="a456f5ce3a71",
                    tracked_dirty=False,
                    untracked_count=2,
                ),
                starter_check_interval_seconds=60,
                x_feed_lock_path=lock_path,
                pixiv_feed_lock_path=pixiv_lock_path,
                youtube_feed_lock_path=youtube_lock_path,
                cover_feed_lock_path=cover_lock_path,
                coveredge_feed_lock_path=coveredge_lock_path,
                apple_newsroom_feed_lock_path=apple_newsroom_lock_path,
                white_house_feed_lock_path=white_house_lock_path,
                openai_release_feed_lock_path=openai_release_lock_path,
                public_view=False,
                verbose=True,
            )
        text = "\n".join(lines)
        self.assertIn(
            "talk: join=running starter=paused direct_mention=disabled response_modes=social/answer",
            text,
        )
        self.assertIn("channels: 2 [10,20]", text)
        self.assertIn(
            "year_progress: running (started=True, enabled=True, tz=Asia/Tokyo, check=3600s)",
            text,
        )
        self.assertIn(
            "talk_backends: join=codex_conversation starter=codex_conversation direct_mention=disabled",
            text,
        )
        self.assertIn("talk_usage_today: 100 tokens (talk.join/starter generated reply paths)", text)
        self.assertIn(
            "runtime_git: branch=master head=a456f5ce3a71 tracked_dirty=False untracked_count=2",
            text,
        )
        self.assertIn(
            "x_feed: running (started=True, enabled=True, loop_alive=True, last_success_at=-, failures=2, consecutive_failures=1, degraded_targets=none, last_error=RuntimeError: boom)",
            text,
        )
        self.assertIn(
            "pixiv_feed: running (started=False, enabled=True, loop_alive=False, last_success_at=-, failures=0, consecutive_failures=1, degraded_targets=none, last_error=RuntimeError: pixiv)",
            text,
        )
        self.assertIn(
            "cover_feed: running (started=False, enabled=True, loop_alive=False, last_success_at=-, failures=0, consecutive_failures=1, degraded_targets=none, last_error=RuntimeError: cover)",
            text,
        )
        self.assertIn(
            "coveredge_feed: running (started=False, enabled=True, loop_alive=False, last_success_at=-, failures=0, consecutive_failures=1, degraded_targets=none, last_error=RuntimeError: coveredge)",
            text,
        )
        self.assertIn("pause_state: restored=True warning=-", text)
        self.assertIn(
            "quiet_hours: tz=Asia/Tokyo active=starter rules=starter=00:00-08:00",
            text,
        )
        self.assertIn(
            "codex: enabled=True public=False model=gpt-5.4 sandbox=workspace-write timeout=120s output_mode=final-only active_keys=2 worker_claim_failures=3 worker_last_error=OperationalError: locked",
            text,
        )
        self.assertIn("channel_policies: 1", text)
        self.assertIn("starter_check_interval: 60s", text)
        self.assertIn("x_feed_lock_path:", text)
        self.assertIn("pixiv_feed_lock_path:", text)
        self.assertIn("youtube_feed_lock_path:", text)
        self.assertIn("cover_feed_lock_path:", text)
        self.assertIn("coveredge_feed_lock_path:", text)
        self.assertIn("apple_newsroom_feed_lock_path:", text)
        self.assertIn("white_house_feed_lock_path:", text)
        self.assertIn("openai_release_feed_lock_path:", text)
        self.assertIn("operators_verbose: 1,3", text)

    def test_build_status_lines_marks_pixiv_lock_disabled_when_feature_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".x_feed.lock"
            pixiv_lock_path = Path(tmp_dir) / ".pixiv_feed.lock"
            youtube_lock_path = Path(tmp_dir) / ".youtube_feed.lock"
            cover_lock_path = Path(tmp_dir) / ".cover_feed.lock"
            coveredge_lock_path = Path(tmp_dir) / ".coveredge_feed.lock"
            apple_newsroom_lock_path = Path(tmp_dir) / ".apple_newsroom_feed.lock"
            white_house_lock_path = Path(tmp_dir) / ".white_house_feed.lock"
            openai_release_lock_path = Path(tmp_dir) / ".openai_release_feed.lock"
            lines = build_status_lines(
                join_state="running",
                starter_state="running",
                year_progress_state="paused",
                year_progress_started=False,
                year_progress_enabled=True,
                year_progress_timezone="Asia/Tokyo",
                year_progress_check_interval_seconds=3600,
                pause_state_restored=False,
                pause_state_warning="warning text",
                quiet_hours_timezone="Asia/Tokyo",
                quiet_hours_description="none",
                active_quiet_hours_features=(),
                x_feed_state="running",
                x_feed_started=True,
                x_feed_enabled=True,
                x_feed_failure_count=0,
                x_feed_consecutive_failures=0,
                x_feed_last_error="",
                pixiv_feed_state="running",
                pixiv_feed_started=False,
                pixiv_feed_enabled=False,
                pixiv_feed_last_error="",
                youtube_feed_state="running",
                youtube_feed_started=False,
                youtube_feed_enabled=False,
                youtube_feed_last_error="",
                cover_feed_state="running",
                cover_feed_started=False,
                cover_feed_enabled=False,
                cover_feed_last_error="",
                coveredge_feed_state="running",
                coveredge_feed_started=False,
                coveredge_feed_enabled=False,
                coveredge_feed_last_error="",
                apple_newsroom_feed_state="running",
                apple_newsroom_feed_started=False,
                apple_newsroom_feed_enabled=False,
                apple_newsroom_feed_last_error="",
                white_house_feed_state="running",
                white_house_feed_started=False,
                white_house_feed_enabled=False,
                white_house_feed_last_error="",
                openai_release_feed_state="running",
                openai_release_feed_started=False,
                openai_release_feed_enabled=False,
                openai_release_feed_last_error="",
                tokens_today=0,
                operator_user_ids={1},
                target_channel_ids={10},
                codex_enabled=True,
                codex_public=True,
                codex_model="gpt-5.4",
                codex_sandbox="danger-full-access",
                codex_timeout_seconds=300,
                codex_output_mode="stream",
                codex_locked_keys=0,
                codex_worker_claim_failures=0,
                codex_worker_last_error="",
                policy_channel_count=0,
                runtime_git_state=RuntimeGitState(
                    branch="master",
                    head="a456f5ce3a71",
                    tracked_dirty=True,
                    untracked_count=0,
                ),
                starter_check_interval_seconds=60,
                x_feed_lock_path=lock_path,
                pixiv_feed_lock_path=pixiv_lock_path,
                youtube_feed_lock_path=youtube_lock_path,
                cover_feed_lock_path=cover_lock_path,
                coveredge_feed_lock_path=coveredge_lock_path,
                apple_newsroom_feed_lock_path=apple_newsroom_lock_path,
                white_house_feed_lock_path=white_house_lock_path,
                openai_release_feed_lock_path=openai_release_lock_path,
                public_view=False,
                verbose=False,
            )
        text = "\n".join(lines)
        self.assertIn("pixiv_feed_lock: disabled", text)
        self.assertIn("youtube_feed_lock: disabled", text)
        self.assertIn("cover_feed_lock: disabled", text)
        self.assertIn("coveredge_feed_lock: disabled", text)
        self.assertIn("apple_newsroom_feed_lock: disabled", text)
        self.assertIn("white_house_feed_lock: disabled", text)
        self.assertIn("openai_release_feed_lock: disabled", text)
        self.assertIn("sandbox=danger-full-access(WARN)", text)

    def test_build_status_lines_marks_disabled_optional_services_as_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".x_feed.lock"
            pixiv_lock_path = Path(tmp_dir) / ".pixiv_feed.lock"
            youtube_lock_path = Path(tmp_dir) / ".youtube_feed.lock"
            cover_lock_path = Path(tmp_dir) / ".cover_feed.lock"
            coveredge_lock_path = Path(tmp_dir) / ".coveredge_feed.lock"
            apple_newsroom_lock_path = Path(tmp_dir) / ".apple_newsroom_feed.lock"
            white_house_lock_path = Path(tmp_dir) / ".white_house_feed.lock"
            openai_release_lock_path = Path(tmp_dir) / ".openai_release_feed.lock"
            lines = build_status_lines(
                join_state="running",
                starter_state="running",
                year_progress_state="running",
                year_progress_started=False,
                year_progress_enabled=False,
                year_progress_timezone="Asia/Tokyo",
                year_progress_check_interval_seconds=3600,
                pause_state_restored=True,
                pause_state_warning="",
                quiet_hours_timezone="Asia/Tokyo",
                quiet_hours_description="none",
                active_quiet_hours_features=(),
                x_feed_state="running",
                x_feed_started=False,
                x_feed_enabled=False,
                x_feed_failure_count=0,
                x_feed_consecutive_failures=0,
                x_feed_last_error="",
                pixiv_feed_state="running",
                pixiv_feed_started=False,
                pixiv_feed_enabled=False,
                pixiv_feed_last_error="",
                youtube_feed_state="running",
                youtube_feed_started=False,
                youtube_feed_enabled=False,
                youtube_feed_last_error="",
                cover_feed_state="running",
                cover_feed_started=False,
                cover_feed_enabled=False,
                cover_feed_last_error="",
                coveredge_feed_state="running",
                coveredge_feed_started=False,
                coveredge_feed_enabled=False,
                coveredge_feed_last_error="",
                apple_newsroom_feed_state="running",
                apple_newsroom_feed_started=False,
                apple_newsroom_feed_enabled=False,
                apple_newsroom_feed_last_error="",
                white_house_feed_state="running",
                white_house_feed_started=False,
                white_house_feed_enabled=False,
                white_house_feed_last_error="",
                openai_release_feed_state="running",
                openai_release_feed_started=False,
                openai_release_feed_enabled=False,
                openai_release_feed_last_error="",
                tokens_today=0,
                operator_user_ids={1},
                target_channel_ids={10},
                codex_enabled=True,
                codex_public=False,
                codex_model="gpt-5.4",
                codex_sandbox="workspace-write",
                codex_timeout_seconds=120,
                codex_output_mode="final-only",
                codex_locked_keys=0,
                codex_worker_claim_failures=0,
                codex_worker_last_error="",
                policy_channel_count=0,
                runtime_git_state=None,
                starter_check_interval_seconds=60,
                x_feed_lock_path=lock_path,
                pixiv_feed_lock_path=pixiv_lock_path,
                youtube_feed_lock_path=youtube_lock_path,
                cover_feed_lock_path=cover_lock_path,
                coveredge_feed_lock_path=coveredge_lock_path,
                apple_newsroom_feed_lock_path=apple_newsroom_lock_path,
                white_house_feed_lock_path=white_house_lock_path,
                openai_release_feed_lock_path=openai_release_lock_path,
                public_view=False,
                verbose=False,
            )
        text = "\n".join(lines)
        self.assertIn("year_progress: disabled (started=False, enabled=False,", text)
        self.assertIn("x_feed: disabled (started=False, enabled=False,", text)
        self.assertIn("pixiv_feed: disabled (started=False, enabled=False,", text)
        self.assertIn("youtube_feed: disabled (started=False, enabled=False,", text)
        self.assertIn("cover_feed: disabled (started=False, enabled=False,", text)
        self.assertIn("coveredge_feed: disabled (started=False, enabled=False,", text)
        self.assertIn("apple_newsroom_feed: disabled (started=False, enabled=False,", text)
        self.assertIn("white_house_feed: disabled (started=False, enabled=False,", text)
        self.assertIn("openai_release_feed: disabled (started=False, enabled=False,", text)

    def test_build_status_lines_redacts_sensitive_fields_in_public_view(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".x_feed.lock"
            pixiv_lock_path = Path(tmp_dir) / ".pixiv_feed.lock"
            youtube_lock_path = Path(tmp_dir) / ".youtube_feed.lock"
            cover_lock_path = Path(tmp_dir) / ".cover_feed.lock"
            apple_newsroom_lock_path = Path(tmp_dir) / ".apple_newsroom_feed.lock"
            white_house_lock_path = Path(tmp_dir) / ".white_house_feed.lock"
            openai_release_lock_path = Path(tmp_dir) / ".openai_release_feed.lock"
            lines = build_status_lines(
                join_state="running",
                starter_state="running",
                year_progress_state="running",
                year_progress_started=True,
                year_progress_enabled=True,
                year_progress_timezone="Asia/Tokyo",
                year_progress_check_interval_seconds=3600,
                pause_state_restored=True,
                pause_state_warning="",
                quiet_hours_timezone="Asia/Tokyo",
                quiet_hours_description="none",
                active_quiet_hours_features=(),
                x_feed_state="running",
                x_feed_started=True,
                x_feed_enabled=True,
                x_feed_failure_count=0,
                x_feed_consecutive_failures=0,
                x_feed_last_error="",
                pixiv_feed_state="running",
                pixiv_feed_started=True,
                pixiv_feed_enabled=True,
                pixiv_feed_last_error="",
                youtube_feed_state="running",
                youtube_feed_started=False,
                youtube_feed_enabled=False,
                youtube_feed_last_error="",
                cover_feed_state="running",
                cover_feed_started=False,
                cover_feed_enabled=False,
                cover_feed_last_error="",
                apple_newsroom_feed_state="running",
                apple_newsroom_feed_started=False,
                apple_newsroom_feed_enabled=False,
                apple_newsroom_feed_last_error="",
                white_house_feed_state="running",
                white_house_feed_started=False,
                white_house_feed_enabled=False,
                white_house_feed_last_error="",
                openai_release_feed_state="running",
                openai_release_feed_started=False,
                openai_release_feed_enabled=False,
                openai_release_feed_last_error="",
                tokens_today=0,
                operator_user_ids={1, 2},
                target_channel_ids={10, 20},
                codex_enabled=True,
                codex_public=False,
                codex_model="gpt-5.4",
                codex_sandbox="workspace-write",
                codex_timeout_seconds=300,
                codex_output_mode="stream",
                codex_locked_keys=2,
                codex_worker_claim_failures=0,
                codex_worker_last_error="",
                policy_channel_count=1,
                runtime_git_state=RuntimeGitState(
                    branch="master",
                    head="a456f5ce3a71",
                    tracked_dirty=False,
                    untracked_count=2,
                ),
                starter_check_interval_seconds=60,
                x_feed_lock_path=lock_path,
                pixiv_feed_lock_path=pixiv_lock_path,
                youtube_feed_lock_path=youtube_lock_path,
                cover_feed_lock_path=cover_lock_path,
                apple_newsroom_feed_lock_path=apple_newsroom_lock_path,
                white_house_feed_lock_path=white_house_lock_path,
                openai_release_feed_lock_path=openai_release_lock_path,
                public_view=True,
                verbose=True,
            )
        text = "\n".join(lines)
        self.assertIn("channels: 2 [hidden]", text)
        self.assertIn("runtime_git: hidden", text)
        self.assertIn("sandbox=redacted", text)
        self.assertIn("operators: hidden", text)
        self.assertNotIn("channels_verbose:", text)
        self.assertNotIn("x_feed_lock_path:", text)

    def test_detect_youtube_feed_lock_state_reports_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".youtube_feed.lock"
            self.assertEqual(detect_youtube_feed_lock_state(lock_path), "absent")

    def test_detect_apple_newsroom_feed_lock_state_reports_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".apple_newsroom_feed.lock"
            self.assertEqual(detect_apple_newsroom_feed_lock_state(lock_path), "absent")

    def test_detect_cover_feed_lock_state_reports_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".cover_feed.lock"
            self.assertEqual(detect_cover_feed_lock_state(lock_path), "absent")

    def test_detect_coveredge_feed_lock_state_reports_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".coveredge_feed.lock"
            self.assertEqual(detect_coveredge_feed_lock_state(lock_path), "absent")

    def test_detect_white_house_feed_lock_state_reports_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".white_house_feed.lock"
            self.assertEqual(detect_white_house_feed_lock_state(lock_path), "absent")

    def test_detect_openai_release_feed_lock_state_reports_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            lock_path = Path(tmp_dir) / ".openai_release_feed.lock"
            self.assertEqual(detect_openai_release_feed_lock_state(lock_path), "absent")

    def test_build_behavior_metric_lines_formats_summary_and_verbose(self) -> None:
        summary = BotBehaviorMetricsSummary(
            total_bot_messages_last_hour=5,
            recent_bot_ratio=0.4,
            reply_rate=0.5,
            reply_samples=6,
            pending_reply_channels=1,
            channels=[
                BotBehaviorChannelMetrics(
                    channel_id=10,
                    bot_messages_last_hour=3,
                    recent_message_count=8,
                    recent_bot_ratio=0.375,
                    reply_rate=0.5,
                    reply_samples=4,
                    pending_reply=True,
                    pending_reply_age_seconds=12,
                )
            ],
        )
        lines = build_behavior_metric_lines(summary, verbose=True)
        text = "\n".join(lines)
        self.assertIn("bot_metrics: msgs_last_hour=5", text)
        self.assertIn("recent_bot_ratio=40%", text)
        self.assertIn("natural_reply_rate(300s)=50%", text)
        self.assertIn("bot_metrics_channel: channel=10", text)
        self.assertIn("pending_reply=True(age=12s)", text)
