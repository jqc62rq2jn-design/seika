from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from seika_commands import SeikaCommandDeps, SeikaCommandHandlers
from seika_doctor import DoctorCheck
from seika_state import create_runtime_state
from sensitive_masking import SECRET_MASK_TOKEN
from tests.test_support import make_config


class _FakeResponse:
    def __init__(self) -> None:
        self.send_message = AsyncMock()
        self.defer = AsyncMock()


class _FakeFollowup:
    def __init__(self) -> None:
        self.send = AsyncMock()


class _FakeInteraction:
    def __init__(self, *, user_id: int, channel_id: int) -> None:
        self.user = SimpleNamespace(id=user_id)
        self.channel_id = channel_id
        self.response = _FakeResponse()
        self.followup = _FakeFollowup()


class SeikaCommandsTests(unittest.IsolatedAsyncioTestCase):
    def _build_handler(self) -> tuple[SeikaCommandHandlers, SeikaCommandDeps]:
        config = make_config()
        state = create_runtime_state(config)
        deps = SeikaCommandDeps(
            logger=SimpleNamespace(info=Mock(), warning=Mock(), exception=Mock()),
            tree=SimpleNamespace(add_command=Mock()),
            config=config,
            state=state,
            runtime_store=SimpleNamespace(
                pause_state_restored=True,
                warning="",
                policy_channel_count=lambda: 0,
                recent_audit_entries=lambda _limit: [],
                set_feature_paused=Mock(),
                get_channel_policy=lambda _channel_id: {},
                codex_output_mode=lambda _channel_id: None,
                set_channel_policy=Mock(),
                clear_channel_policy=Mock(),
            ),
            usage_tracker=SimpleNamespace(
                tokens_used_today=lambda: 0,
                summarize_window=lambda days: SimpleNamespace(
                    total_tokens=days * 10,
                    total_calls=days,
                    average_tokens_per_day=10.0,
                    active_days=min(days, 3),
                    days=days,
                ),
            ),
            codex_exec_locks=SimpleNamespace(locked_key_count=AsyncMock(return_value=0)),
            codex_handlers=SimpleNamespace(),
            year_progress_service=SimpleNamespace(started=True),
            kintai_auto_run_service=SimpleNamespace(
                started=False,
                last_status_error=lambda: "",
                status_line=lambda feature_state=None: (
                    "kintai_auto_run: "
                    f"{feature_state or 'running'} "
                    "(started=False, enabled=False, today=disabled, today_scheduled_for=-, "
                    "next_scheduled_for=-, last_result=-, last_reason=-)"
                ),
            ),
            apple_music_presence_service=SimpleNamespace(
                started=False,
                last_status_error=lambda: "",
                status_line=lambda feature_state=None: (
                    "apple_music_presence: "
                    f"{feature_state or 'running'} "
                    "(started=False, enabled=False, last_track=-, artist=-, duration=-s, "
                    "last_success_at=-, last_error=-, disabled_reason=-)"
                ),
            ),
            x_feed_service=SimpleNamespace(
                started=False,
                loop_failure_count=lambda: 0,
                consecutive_loop_failures=lambda: 0,
                last_status_error=lambda: "",
            ),
            pixiv_feed_service=SimpleNamespace(started=False, last_status_error=lambda: ""),
            youtube_feed_service=SimpleNamespace(started=False, last_status_error=lambda: ""),
            cover_feed_service=SimpleNamespace(started=False, last_status_error=lambda: ""),
            coveredge_feed_service=SimpleNamespace(started=False, last_status_error=lambda: ""),
            apple_newsroom_feed_service=SimpleNamespace(started=False, last_status_error=lambda: ""),
            white_house_feed_service=SimpleNamespace(started=False, last_status_error=lambda: ""),
            openai_release_feed_service=SimpleNamespace(started=False, last_status_error=lambda: ""),
            zzz_redemption_service=SimpleNamespace(started=False, last_status_error=lambda: ""),
            x_feed_lock_path=Path(".x_feed.lock"),
            pixiv_feed_lock_path=Path("data/.pixiv_feed.lock"),
            youtube_feed_lock_path=Path("data/.youtube_feed.lock"),
            cover_feed_lock_path=Path("data/.cover_feed.lock"),
            coveredge_feed_lock_path=Path("data/.coveredge_feed.lock"),
            apple_newsroom_feed_lock_path=Path("data/.apple_newsroom_feed.lock"),
            white_house_feed_lock_path=Path("data/.white_house_feed.lock"),
            openai_release_feed_lock_path=Path("data/.openai_release_feed.lock"),
            zzz_redemption_lock_path=Path("data/.zzz_redemption.lock"),
            codex_worker_claim_failures=lambda: 0,
            codex_worker_last_error=lambda: "",
            seika_restart_notifier=SimpleNamespace(),
            seika_service_name="seika",
            seika_restart_delay_seconds=3,
            ensure_operator=AsyncMock(return_value=True),
            ensure_leader=AsyncMock(return_value=True),
            read_runtime_git_state=lambda: None,
            feature_state_text=lambda _feature: "running",
            feature_in_quiet_hours=lambda _feature: False,
            resolve_codex_output_mode=lambda **_kwargs: "stream",
            record_audit=Mock(),
            pause_feature=AsyncMock(),
            resume_feature=AsyncMock(),
            run_kintai_slash=AsyncMock(),
            split_discord_message=lambda text, _max_chars: [text],
        )
        return SeikaCommandHandlers(deps), deps

    async def test_status_defaults_to_ephemeral(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        await handler.status(interaction)

        interaction.response.send_message.assert_awaited_once()
        sent_text = interaction.response.send_message.await_args.args[0]
        self.assertIn(
            "apple_music_presence: running (started=False, enabled=False, last_track=-, artist=-, duration=-s, "
            "last_success_at=-, last_error=-, disabled_reason=-)",
            sent_text,
        )
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika status",
            result="ok",
            detail="verbose=False public=False",
        )

    async def test_status_masks_prefixed_secret_values(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)
        deps.kintai_auto_run_service.status_line = lambda feature_state=None: (
            f"kintai_auto_run: {feature_state or 'running'} OPENAI_API_KEY=dummy-value"
        )

        await handler.status(interaction)

        sent_text = interaction.response.send_message.await_args.args[0]
        self.assertNotIn("dummy-value", sent_text)
        self.assertIn(f"OPENAI_API_KEY={SECRET_MASK_TOKEN}", sent_text)

    async def test_doctor_public_mode_uses_non_ephemeral_followups(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        with patch(
            "seika_commands.generate_doctor_checks",
            return_value=[DoctorCheck("OK", "codex.sandbox", "sandbox=workspace-write")],
        ):
            await handler.doctor(interaction, public=True)

        interaction.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
        interaction.followup.send.assert_awaited_once()
        self.assertFalse(interaction.followup.send.await_args.kwargs["ephemeral"])
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika doctor",
            result="ok",
            detail="ok=1 warn=0 error=0 public=True",
        )

    async def test_audit_defaults_to_ephemeral_and_keeps_operator_detail(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)
        deps.runtime_store.recent_audit_entries = lambda _limit: [
            SimpleNamespace(
                timestamp="2026-07-14T00:00:00+00:00",
                user_id=123456789012345678,
                command="/seika restart",
                result="ok",
                detail="delay=3s",
            )
        ]

        await handler.audit(interaction)

        sent_text = interaction.response.send_message.await_args.args[0]
        self.assertIn("user=123456789012345678", sent_text)
        self.assertIn("command=/seika restart", sent_text)
        self.assertIn("detail=delay=3s", sent_text)
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika audit",
            result="ok",
            detail="limit=10 entries=1 public=False",
        )

    async def test_audit_public_mode_returns_only_aggregate_summary(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)
        deps.runtime_store.recent_audit_entries = lambda _limit: [
            SimpleNamespace(
                timestamp="2026-07-14T00:00:00+00:00",
                user_id=123456789012345678,
                command="/seika restart",
                result="ok",
                detail="path=/private/operator/path",
            ),
            SimpleNamespace(
                timestamp="2026-07-14T00:01:00+00:00",
                user_id=987654321098765432,
                command="/seika doctor",
                result="error",
                detail="internal failure",
            ),
        ]

        await handler.audit(interaction, public=True)

        sent_text = interaction.response.send_message.await_args.args[0]
        self.assertEqual(sent_text, "audit_summary: entries=2\nresults: ok=1 error=1 other=0")
        self.assertNotIn("123456789012345678", sent_text)
        self.assertNotIn("/seika restart", sent_text)
        self.assertNotIn("/private/operator/path", sent_text)
        self.assertFalse(interaction.response.send_message.await_args.kwargs["ephemeral"])
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika audit",
            result="ok",
            detail="limit=10 entries=2 public=True",
        )

    async def test_empty_audit_still_records_private_mode(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        await handler.audit(interaction, limit=100)

        interaction.response.send_message.assert_awaited_once_with(
            "audit log はまだありません。",
            ephemeral=True,
        )
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika audit",
            result="ok",
            detail="limit=20 entries=0 public=False",
        )

    async def test_restart_schedules_and_records_token(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)
        object.__setattr__(
            deps,
            "seika_restart_notifier",
            SimpleNamespace(
                mark_scheduled=AsyncMock(),
                mark_finished=AsyncMock(),
                build_scheduled_message=Mock(return_value="scheduled"),
            ),
        )

        with patch(
            "seika_commands.schedule_service_restart",
            new=AsyncMock(return_value=(True, "seika-self-restart-abcd1234")),
        ):
            await handler.restart(interaction)

        interaction.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
        interaction.followup.send.assert_awaited_once_with("scheduled", ephemeral=False)
        deps.seika_restart_notifier.mark_scheduled.assert_awaited_once()
        deps.seika_restart_notifier.mark_finished.assert_not_awaited()
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika restart",
            result="ok",
            detail="delay=3s token=seika-self-restart-abcd1234",
        )

    async def test_restart_skips_schedule_when_notice_persistence_fails(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)
        object.__setattr__(
            deps,
            "seika_restart_notifier",
            SimpleNamespace(
                mark_scheduled=AsyncMock(side_effect=OSError("disk full")),
                mark_finished=AsyncMock(),
                build_scheduled_message=Mock(return_value="scheduled"),
            ),
        )

        with patch(
            "seika_commands.schedule_service_restart",
            new=AsyncMock(),
        ) as schedule_service_restart:
            await handler.restart(interaction)

        schedule_service_restart.assert_not_awaited()
        interaction.followup.send.assert_awaited_once_with(
            "再起動状態を保存できなかったため、再起動は予約していません。運用ログを確認してください。",
            ephemeral=False,
        )
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika restart",
            result="error",
            detail="restart notice persistence failed; schedule skipped",
        )

    async def test_link_returns_pixiv_monitored_urls(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        with patch(
            "seika_commands.PixivMonitorConfig.from_env",
            return_value=SimpleNamespace(target_user_ids=["11", "22"]),
        ):
            await handler.link(interaction, feed="pixiv")

        interaction.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
        interaction.followup.send.assert_awaited_once_with(
            "pixiv_feed_urls:\nhttps://www.pixiv.net/users/11/artworks\nhttps://www.pixiv.net/users/22/artworks",
            ephemeral=False,
        )
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika link",
            result="ok",
            detail="feed=pixiv count=2",
        )

    async def test_link_returns_x_monitored_urls(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        with patch(
            "seika_commands.XMonitorConfig.from_env",
            return_value=SimpleNamespace(target_accounts=["OpenAI", "gkmas_official"]),
        ):
            await handler.link(interaction, feed="x")

        interaction.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
        interaction.followup.send.assert_awaited_once_with(
            "x_feed_urls:\nhttps://x.com/OpenAI\nhttps://x.com/gkmas_official",
            ephemeral=False,
        )
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika link",
            result="ok",
            detail="feed=x count=2",
        )

    async def test_link_returns_zzz_search_urls(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        with patch(
            "seika_commands.ZZZRedemptionMonitorConfig.from_env",
            return_value=SimpleNamespace(x_search_queries=["from:ZenlessWorld code", "ZZZ Redemption Code"]),
        ):
            await handler.link(interaction, feed="zzz")

        interaction.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
        interaction.followup.send.assert_awaited_once_with(
            "zzz_redemption_urls:\nhttps://x.com/search?q=from%3AZenlessWorld%20code&src=typed_query&f=live\nhttps://x.com/search?q=ZZZ%20Redemption%20Code&src=typed_query&f=live",
            ephemeral=False,
        )
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika link",
            result="ok",
            detail="feed=zzz count=2",
        )

    async def test_link_reports_config_error(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        with patch(
            "seika_commands.PixivMonitorConfig.from_env",
            side_effect=ValueError("PIXIV_TARGET_USER_IDS が空です。 OPENAI_API_KEY=dummy-value"),
        ):
            await handler.link(interaction, feed="pixiv")

        interaction.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
        interaction.followup.send.assert_awaited_once_with(
            f"pixiv_feed の監視リンクを読み取れませんでした。詳細: "
            f"PIXIV_TARGET_USER_IDS が空です。 OPENAI_API_KEY={SECRET_MASK_TOKEN}",
            ephemeral=False,
        )
        deps.logger.warning.assert_called_once_with(
            "[command] link config load failed feed=%s: %s",
            "pixiv",
            f"PIXIV_TARGET_USER_IDS が空です。 OPENAI_API_KEY={SECRET_MASK_TOKEN}",
        )
        deps.record_audit.assert_not_called()

    async def test_link_requires_operator_permission(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=999, channel_id=10)
        object.__setattr__(deps, "ensure_operator", AsyncMock(return_value=False))

        with patch(
            "seika_commands.PixivMonitorConfig.from_env",
            return_value=SimpleNamespace(target_user_ids=["11"]),
        ) as from_env:
            await handler.link(interaction, feed="pixiv")

        deps.ensure_operator.assert_awaited_once_with(interaction)
        from_env.assert_not_called()
        interaction.response.defer.assert_not_awaited()
        interaction.followup.send.assert_not_awaited()

    async def test_resume_retries_failed_optional_feed_even_when_not_paused(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)
        object.__setattr__(
            deps,
            "openai_release_feed_service",
            SimpleNamespace(started=False, last_status_error=lambda: "RuntimeError: boom"),
        )

        await handler.resume(interaction, feature="openai_release_feed")

        deps.resume_feature.assert_awaited_once_with("openai_release_feed")
        interaction.followup.send.assert_awaited_once_with(
            "openai_release_feed の起動を再試行しました。",
            ephemeral=False,
        )

    async def test_resume_retries_failed_optional_apple_music_presence_even_when_not_paused(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)
        object.__setattr__(
            deps,
            "apple_music_presence_service",
            SimpleNamespace(started=False, last_status_error=lambda: "RuntimeError: boom"),
        )

        await handler.resume(interaction, feature="apple_music_presence")

        deps.resume_feature.assert_awaited_once_with("apple_music_presence")
        interaction.followup.send.assert_awaited_once_with(
            "apple_music_presence の起動を再試行しました。",
            ephemeral=False,
        )

    async def test_resume_restores_persisted_pause_when_restart_fails(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)
        deps.state.feature_paused["openai_release_feed"] = True
        object.__setattr__(deps, "resume_feature", AsyncMock(side_effect=RuntimeError("boom")))

        await handler.resume(interaction, feature="openai_release_feed")

        self.assertTrue(deps.state.feature_paused["openai_release_feed"])
        deps.runtime_store.set_feature_paused.assert_called_once_with("openai_release_feed", True)
        interaction.followup.send.assert_awaited_once_with(
            "openai_release_feed の再開に失敗しました。ログを確認してください。",
            ephemeral=False,
        )

    def test_build_policy_lines_lists_new_feed_features(self) -> None:
        handler, _deps = self._build_handler()

        lines = handler._build_policy_lines(10)
        text = "\n".join(lines)

        self.assertIn("policy_feature: pixiv_feed=inherit", text)
        self.assertIn("policy_feature: youtube_feed=inherit", text)
        self.assertIn("policy_feature: cover_feed=inherit", text)
        self.assertIn("policy_feature: coveredge_feed=inherit", text)
        self.assertIn("policy_feature: apple_newsroom_feed=inherit", text)
        self.assertIn("policy_feature: white_house_feed=inherit", text)
        self.assertIn("policy_feature: openai_release_feed=inherit", text)
        self.assertIn("policy_feature: zzz_redemption=inherit", text)

    async def test_policy_set_accepts_new_feed_feature(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        await handler.policy_set(
            interaction,
            feature="zzz_redemption",
            enabled=False,
            channel_id=10,
        )

        deps.runtime_store.set_channel_policy.assert_called_once_with(
            channel_id=10,
            feature="zzz_redemption",
            enabled=False,
        )
        interaction.response.send_message.assert_awaited_once()

    async def test_usage_reports_talk_scope_without_budget_forecast(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        await handler.usage(interaction)

        interaction.response.send_message.assert_awaited_once()
        sent_text = interaction.response.send_message.await_args.args[0]
        self.assertIn("talk_usage_7d:", sent_text)
        self.assertIn("talk_usage_30d:", sent_text)
        self.assertIn("generated reply paths", sent_text)
        self.assertNotIn("usage_budget:", sent_text)
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika usage",
            result="ok",
            detail="avg7=10.0 avg30=10.0 public=False",
        )

    async def test_usage_public_mode_is_explicit_and_audited(self) -> None:
        handler, deps = self._build_handler()
        interaction = _FakeInteraction(user_id=1, channel_id=10)

        await handler.usage(interaction, public=True)

        self.assertFalse(interaction.response.send_message.await_args.kwargs["ephemeral"])
        deps.record_audit.assert_called_once_with(
            user_id=1,
            command="/seika usage",
            result="ok",
            detail="avg7=10.0 avg30=10.0 public=True",
        )


if __name__ == "__main__":
    unittest.main()
