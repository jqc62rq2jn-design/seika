from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import quote
from uuid import uuid4

import discord
from discord import app_commands

from apple_newsroom_feed import MonitorConfig as AppleNewsroomMonitorConfig
from cover_feed import MonitorConfig as CoverMonitorConfig
from coveredge_feed import MonitorConfig as CoveredgeMonitorConfig
from feed_health import FEED_FEATURES, coerce_feed_health_snapshot
from features.common import summarize_bot_behavior_metrics
from openai_release_feed import MonitorConfig as OpenAIReleaseMonitorConfig
from pixiv_feed import MonitorConfig as PixivMonitorConfig, PIXIV_BASE_URL
from seika_doctor import generate_doctor_checks
from seika_runtime_policy import describe_quiet_hours
from seika_status import FeedStatusEntry, build_behavior_metric_lines, build_status_lines
from seika_restart_scheduler import schedule_service_restart
from sensitive_masking import mask_sensitive_ids
from white_house_feed import MonitorConfig as WhiteHouseMonitorConfig
from x_feed_config import MonitorConfig as XMonitorConfig
from youtube_feed import CHANNEL_ID_RE, MonitorConfig as YouTubeMonitorConfig
from zzz_redemption import MonitorConfig as ZZZRedemptionMonitorConfig

FeatureName = Literal[
    "join",
    "starter",
    "year_progress",
    "kintai_auto_run",
    "apple_music_presence",
    "x_feed",
    "pixiv_feed",
    "youtube_feed",
    "cover_feed",
    "coveredge_feed",
    "apple_newsroom_feed",
    "white_house_feed",
    "openai_release_feed",
    "zzz_redemption",
]

PolicyFeatureName = Literal[
    "join",
    "starter",
    "x_link_translation",
    "link_translation",
    "x_feed",
    "pixiv_feed",
    "youtube_feed",
    "cover_feed",
    "coveredge_feed",
    "apple_newsroom_feed",
    "white_house_feed",
    "openai_release_feed",
    "zzz_redemption",
    "codex_output_mode",
]

LinkFeedName = Literal[
    "x",
    "pixiv",
    "youtube",
    "cover",
    "coveredge",
    "apple_newsroom",
    "white_house",
    "openai_release",
    "zzz",
]


def _public_doctor_detail(name: str, detail: str) -> str:
    if name.startswith("env."):
        return "configured" if " is set" in detail else detail
    if name.endswith(".lock"):
        return detail.split(" ", 1)[0]
    if name.startswith("file."):
        return "writable" if detail.startswith("writable:") else "not writable"
    if name == "codex.binary":
        return "available" if detail.startswith("found at ") else "missing"
    if name == "codex.login":
        return "status checked"
    if name == "codex.sandbox":
        return detail
    return detail


def _public_audit_lines(entries: list[Any]) -> list[str]:
    result_counts = {"ok": 0, "error": 0, "other": 0}
    for entry in entries:
        result = str(getattr(entry, "result", "")).strip().lower()
        if result == "ok":
            result_counts["ok"] += 1
        elif result == "error":
            result_counts["error"] += 1
        else:
            result_counts["other"] += 1
    return [
        f"audit_summary: entries={len(entries)}",
        (
            "results: "
            f"ok={result_counts['ok']} "
            f"error={result_counts['error']} "
            f"other={result_counts['other']}"
        ),
    ]


@dataclass(frozen=True)
class SeikaCommandDeps:
    logger: Any
    tree: app_commands.CommandTree
    config: Any
    state: Any
    runtime_store: Any
    usage_tracker: Any
    codex_exec_locks: Any
    codex_handlers: Any
    year_progress_service: Any
    kintai_auto_run_service: Any
    apple_music_presence_service: Any
    x_feed_service: Any
    pixiv_feed_service: Any
    youtube_feed_service: Any
    cover_feed_service: Any
    coveredge_feed_service: Any
    apple_newsroom_feed_service: Any
    white_house_feed_service: Any
    openai_release_feed_service: Any
    zzz_redemption_service: Any
    x_feed_lock_path: Path
    pixiv_feed_lock_path: Path
    youtube_feed_lock_path: Path
    cover_feed_lock_path: Path
    coveredge_feed_lock_path: Path
    apple_newsroom_feed_lock_path: Path
    white_house_feed_lock_path: Path
    openai_release_feed_lock_path: Path
    zzz_redemption_lock_path: Path
    codex_worker_claim_failures: Any
    codex_worker_last_error: Any
    seika_restart_notifier: Any
    seika_service_name: str
    seika_restart_delay_seconds: int
    ensure_operator: Any
    ensure_leader: Any
    read_runtime_git_state: Any
    feature_state_text: Any
    feature_in_quiet_hours: Any
    resolve_codex_output_mode: Any
    record_audit: Any
    pause_feature: Any
    resume_feature: Any
    run_kintai_slash: Any
    split_discord_message: Any


class SeikaCommandHandlers:
    def __init__(self, deps: SeikaCommandDeps) -> None:
        self.deps = deps

    def _retryable_failed_feature(self, feature: FeatureName) -> bool:
        if self.deps.state.feature_paused.get(feature, False):
            return False
        service_by_feature = {
            "kintai_auto_run": self.deps.kintai_auto_run_service,
            "apple_music_presence": self.deps.apple_music_presence_service,
            "x_feed": self.deps.x_feed_service,
            "pixiv_feed": self.deps.pixiv_feed_service,
            "youtube_feed": self.deps.youtube_feed_service,
            "cover_feed": self.deps.cover_feed_service,
            "coveredge_feed": self.deps.coveredge_feed_service,
            "apple_newsroom_feed": self.deps.apple_newsroom_feed_service,
            "white_house_feed": self.deps.white_house_feed_service,
            "openai_release_feed": self.deps.openai_release_feed_service,
            "zzz_redemption": self.deps.zzz_redemption_service,
        }
        service = service_by_feature.get(feature)
        if service is None or getattr(service, "started", False):
            return False
        last_status_error = getattr(service, "last_status_error", None)
        return bool(callable(last_status_error) and last_status_error())

    def _feed_status_entries(self) -> list[FeedStatusEntry]:
        entries: list[FeedStatusEntry] = []
        for feature in FEED_FEATURES:
            service = getattr(self.deps, f"{feature}_service")
            entries.append(
                FeedStatusEntry(
                    state=self.deps.feature_state_text(feature),
                    lock_path=getattr(self.deps, f"{feature}_lock_path"),
                    health=coerce_feed_health_snapshot(
                        feature,
                        service,
                        enabled=bool(getattr(self.deps.config, f"{feature}_enabled", False)),
                    ),
                )
            )
        return entries

    def _feed_health_snapshots(self):
        return [entry.health for entry in self._feed_status_entries()]

    def register(self) -> None:
        seika_group = app_commands.Group(name="seika", description="seika operational commands")
        policy_group = app_commands.Group(
            name="policy",
            description="チャンネル単位の機能ポリシー",
        )

        @seika_group.command(name="status", description="seikaの稼働状態を表示")
        @app_commands.describe(verbose="詳細表示を有効にする", public="チャンネル公開で表示する")
        async def seika_status(
            interaction: discord.Interaction,
            verbose: bool = False,
            public: bool = False,
        ) -> None:
            await self.status(interaction, verbose=verbose, public=public)

        @seika_group.command(name="usage", description="token使用量の推移を表示")
        @app_commands.describe(public="チャンネル公開で表示する")
        async def seika_usage(
            interaction: discord.Interaction,
            public: bool = False,
        ) -> None:
            await self.usage(interaction, public=public)

        @seika_group.command(name="audit", description="運用コマンドの監査ログを表示")
        @app_commands.describe(limit="表示件数（1-20）", public="チャンネル公開で要約表示する")
        async def seika_audit(
            interaction: discord.Interaction,
            limit: int = 10,
            public: bool = False,
        ) -> None:
            await self.audit(interaction, limit=limit, public=public)

        @policy_group.command(name="show", description="チャンネルポリシーを表示")
        @app_commands.describe(channel_id="対象チャンネルID（省略時は現在のチャンネル）")
        async def seika_policy_show(
            interaction: discord.Interaction,
            channel_id: Optional[int] = None,
        ) -> None:
            await self.policy_show(interaction, channel_id=channel_id)

        @policy_group.command(name="set", description="チャンネルポリシーを設定")
        @app_commands.describe(
            feature="設定対象",
            enabled="機能の有効/無効（codex_output_mode 以外で使用）",
            mode="codex 出力モード（feature=codex_output_mode の時に使用）",
            channel_id="対象チャンネルID（省略時は現在のチャンネル）",
        )
        async def seika_policy_set(
            interaction: discord.Interaction,
            feature: PolicyFeatureName,
            enabled: Optional[bool] = None,
            mode: Optional[Literal["stream", "final-only"]] = None,
            channel_id: Optional[int] = None,
        ) -> None:
            await self.policy_set(
                interaction,
                feature=feature,
                enabled=enabled,
                mode=mode,
                channel_id=channel_id,
            )

        @policy_group.command(name="clear", description="チャンネルポリシーを解除")
        @app_commands.describe(
            feature="解除対象（省略時はチャンネル全体）",
            channel_id="対象チャンネルID（省略時は現在のチャンネル）",
        )
        async def seika_policy_clear(
            interaction: discord.Interaction,
            feature: Optional[PolicyFeatureName] = None,
            channel_id: Optional[int] = None,
        ) -> None:
            await self.policy_clear(interaction, feature=feature, channel_id=channel_id)

        @seika_group.command(name="pause", description="機能を一時停止")
        @app_commands.describe(feature="停止する機能")
        async def seika_pause(interaction: discord.Interaction, feature: FeatureName) -> None:
            await self.pause(interaction, feature=feature)

        @seika_group.command(name="resume", description="機能を再開")
        @app_commands.describe(feature="再開する機能")
        async def seika_resume(interaction: discord.Interaction, feature: FeatureName) -> None:
            await self.resume(interaction, feature=feature)

        @seika_group.command(name="codex", description="Codexを実行（チャンネル文脈を継続）")
        @app_commands.describe(prompt="Codexへ渡す指示", mode="出力モード（省略時は既定値）")
        async def seika_codex(
            interaction: discord.Interaction,
            prompt: str,
            mode: Optional[Literal["stream", "final-only"]] = None,
        ) -> None:
            await self.codex(interaction, prompt=prompt, mode=mode)

        @seika_group.command(name="codex_reset", description="このチャンネルのCodex文脈を初期化")
        async def seika_codex_reset(interaction: discord.Interaction) -> None:
            await self.codex_reset(interaction)

        @seika_group.command(name="codex_kill", description="このチャンネルのcodexジョブを強制終了")
        async def seika_codex_kill(interaction: discord.Interaction) -> None:
            await self.codex_kill(interaction)

        @seika_group.command(name="doctor", description="設定・依存関係を自己診断")
        @app_commands.describe(public="チャンネル公開で表示する")
        async def seika_doctor(
            interaction: discord.Interaction,
            public: bool = False,
        ) -> None:
            await self.doctor(interaction, public=public)

        @seika_group.command(name="restart", description="seikaを安全に再起動")
        async def seika_restart(interaction: discord.Interaction) -> None:
            await self.restart(interaction)

        @seika_group.command(name="link", description="feedの監視リンクを表示")
        @app_commands.describe(feed="表示するfeed")
        async def seika_link(
            interaction: discord.Interaction,
            feed: LinkFeedName,
        ) -> None:
            await self.link(interaction, feed=feed)

        @self.deps.tree.command(name="kintai", description="勤怠を申請（メール送信まで実行）")
        @app_commands.describe(workplace="勤務場所（未指定時はオフィス）")
        @app_commands.choices(
            workplace=[
                app_commands.Choice(name="オフィス", value="office"),
                app_commands.Choice(name="自宅", value="home"),
            ]
        )
        async def kintai(
            interaction: discord.Interaction,
            workplace: Optional[app_commands.Choice[str]] = None,
        ) -> None:
            await self.deps.run_kintai_slash(
                interaction,
                request_send_mail=True,
                source="slash",
                result_tag="[kintai結果]",
                workplace=workplace.value if workplace is not None else None,
            )

        @self.deps.tree.command(name="kintai_test", description="勤怠をテスト実行（メール送信直前で停止）")
        @app_commands.describe(workplace="勤務場所（未指定時はオフィス）")
        @app_commands.choices(
            workplace=[
                app_commands.Choice(name="オフィス", value="office"),
                app_commands.Choice(name="自宅", value="home"),
            ]
        )
        async def kintai_test(
            interaction: discord.Interaction,
            workplace: Optional[app_commands.Choice[str]] = None,
        ) -> None:
            await self.deps.run_kintai_slash(
                interaction,
                request_send_mail=False,
                source="slash_test",
                result_tag="[kintaiテスト結果]",
                workplace=workplace.value if workplace is not None else None,
            )

        seika_group.add_command(policy_group)
        self.deps.tree.add_command(seika_group)

    async def status(
        self,
        interaction: discord.Interaction,
        *,
        verbose: bool = False,
        public: bool = False,
    ) -> None:
        if not await self.deps.ensure_operator(interaction):
            return

        runtime_git_state = self.deps.read_runtime_git_state()
        feed_status_entries = self._feed_status_entries()
        active_quiet_hours_features = tuple(
            feature
            for feature in ("join", "starter", "x_feed", "zzz_redemption")
            if self.deps.feature_in_quiet_hours(feature)
        )
        status_lines = build_status_lines(
            join_state=self.deps.feature_state_text("join"),
            starter_state=self.deps.feature_state_text("starter"),
            year_progress_state=self.deps.feature_state_text("year_progress"),
            year_progress_started=self.deps.year_progress_service.started,
            year_progress_enabled=self.deps.config.year_progress_enabled,
            year_progress_timezone=self.deps.config.year_progress_timezone,
            year_progress_check_interval_seconds=self.deps.config.year_progress_check_interval_seconds,
            pause_state_restored=self.deps.runtime_store.pause_state_restored,
            pause_state_warning=self.deps.runtime_store.warning,
            quiet_hours_timezone=self.deps.config.quiet_hours_timezone,
            quiet_hours_description=describe_quiet_hours(self.deps.config.quiet_hours_rules),
            active_quiet_hours_features=active_quiet_hours_features,
            x_feed_state=self.deps.feature_state_text("x_feed"),
            x_feed_started=self.deps.x_feed_service.started,
            x_feed_enabled=self.deps.config.x_feed_enabled,
            x_feed_failure_count=self.deps.x_feed_service.loop_failure_count(),
            x_feed_consecutive_failures=self.deps.x_feed_service.consecutive_loop_failures(),
            x_feed_last_error=self.deps.x_feed_service.last_status_error(),
            pixiv_feed_state=self.deps.feature_state_text("pixiv_feed"),
            pixiv_feed_started=self.deps.pixiv_feed_service.started,
            pixiv_feed_enabled=self.deps.config.pixiv_feed_enabled,
            pixiv_feed_last_error=self.deps.pixiv_feed_service.last_status_error(),
            youtube_feed_state=self.deps.feature_state_text("youtube_feed"),
            youtube_feed_started=self.deps.youtube_feed_service.started,
            youtube_feed_enabled=self.deps.config.youtube_feed_enabled,
            youtube_feed_last_error=self.deps.youtube_feed_service.last_status_error(),
            cover_feed_state=self.deps.feature_state_text("cover_feed"),
            cover_feed_started=self.deps.cover_feed_service.started,
            cover_feed_enabled=self.deps.config.cover_feed_enabled,
            cover_feed_last_error=self.deps.cover_feed_service.last_status_error(),
            coveredge_feed_state=self.deps.feature_state_text("coveredge_feed"),
            coveredge_feed_started=self.deps.coveredge_feed_service.started,
            coveredge_feed_enabled=self.deps.config.coveredge_feed_enabled,
            coveredge_feed_last_error=self.deps.coveredge_feed_service.last_status_error(),
            apple_newsroom_feed_state=self.deps.feature_state_text("apple_newsroom_feed"),
            apple_newsroom_feed_started=self.deps.apple_newsroom_feed_service.started,
            apple_newsroom_feed_enabled=self.deps.config.apple_newsroom_feed_enabled,
            apple_newsroom_feed_last_error=self.deps.apple_newsroom_feed_service.last_status_error(),
            white_house_feed_state=self.deps.feature_state_text("white_house_feed"),
            white_house_feed_started=self.deps.white_house_feed_service.started,
            white_house_feed_enabled=self.deps.config.white_house_feed_enabled,
            white_house_feed_last_error=self.deps.white_house_feed_service.last_status_error(),
            openai_release_feed_state=self.deps.feature_state_text("openai_release_feed"),
            openai_release_feed_started=self.deps.openai_release_feed_service.started,
            openai_release_feed_enabled=self.deps.config.openai_release_feed_enabled,
            openai_release_feed_last_error=self.deps.openai_release_feed_service.last_status_error(),
            tokens_today=self.deps.usage_tracker.tokens_used_today(),
            operator_user_ids=self.deps.config.operator_user_ids,
            target_channel_ids=self.deps.config.target_channel_ids,
            codex_enabled=self.deps.config.codex_exec_enabled,
            direct_mention_enabled=self.deps.config.direct_mention_enabled,
            codex_public=self.deps.config.codex_exec_public,
            codex_model=self.deps.config.codex_exec_model,
            codex_sandbox=self.deps.config.codex_exec_sandbox,
            codex_timeout_seconds=self.deps.config.codex_exec_timeout_seconds,
            codex_output_mode=self.deps.config.codex_exec_output_mode,
            codex_locked_keys=await self.deps.codex_exec_locks.locked_key_count(),
            codex_worker_claim_failures=int(self.deps.codex_worker_claim_failures()),
            codex_worker_last_error=str(self.deps.codex_worker_last_error() or ""),
            policy_channel_count=self.deps.runtime_store.policy_channel_count(),
            runtime_git_state=runtime_git_state,
            starter_check_interval_seconds=self.deps.config.starter_check_interval_seconds,
            feed_statuses=feed_status_entries,
            x_feed_lock_path=self.deps.x_feed_lock_path,
            pixiv_feed_lock_path=self.deps.pixiv_feed_lock_path,
            youtube_feed_lock_path=self.deps.youtube_feed_lock_path,
            cover_feed_lock_path=self.deps.cover_feed_lock_path,
            coveredge_feed_lock_path=self.deps.coveredge_feed_lock_path,
            apple_newsroom_feed_lock_path=self.deps.apple_newsroom_feed_lock_path,
            white_house_feed_lock_path=self.deps.white_house_feed_lock_path,
            openai_release_feed_lock_path=self.deps.openai_release_feed_lock_path,
            public_view=public,
            verbose=verbose and not public,
        )
        behavior_metrics = summarize_bot_behavior_metrics(
            state=self.deps.state,
            channel_ids=self.deps.config.target_channel_ids,
        )
        status_lines.extend(build_behavior_metric_lines(behavior_metrics, verbose=verbose and not public))
        status_lines.append(
            self.deps.kintai_auto_run_service.status_line(
                feature_state=self.deps.feature_state_text("kintai_auto_run")
            )
        )
        status_lines.append(
            self.deps.apple_music_presence_service.status_line(
                feature_state=self.deps.feature_state_text("apple_music_presence")
            )
        )
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika status",
            result="ok",
            detail=f"verbose={verbose} public={public}",
        )
        await interaction.response.send_message(
            mask_sensitive_ids("\n".join(status_lines)),
            ephemeral=not public,
        )

    async def usage(self, interaction: discord.Interaction, *, public: bool = False) -> None:
        if not await self.deps.ensure_operator(interaction):
            return

        summary_7d = self.deps.usage_tracker.summarize_window(7)
        summary_30d = self.deps.usage_tracker.summarize_window(30)

        lines = [
            (
                "talk_usage_7d: "
                f"total_tokens={summary_7d.total_tokens} total_calls={summary_7d.total_calls} "
                f"avg_tokens_per_day={summary_7d.average_tokens_per_day:.1f} "
                f"active_days={summary_7d.active_days}/{summary_7d.days}"
            ),
            (
                "talk_usage_30d: "
                f"total_tokens={summary_30d.total_tokens} total_calls={summary_30d.total_calls} "
                f"avg_tokens_per_day={summary_30d.average_tokens_per_day:.1f} "
                f"active_days={summary_30d.active_days}/{summary_30d.days}"
            ),
            "talk_usage_scope: generated reply paths (talk.join/direct_mention/starter)",
        ]
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika usage",
            result="ok",
            detail=(
                f"avg7={summary_7d.average_tokens_per_day:.1f} "
                f"avg30={summary_30d.average_tokens_per_day:.1f} public={public}"
            ),
        )
        await interaction.response.send_message("\n".join(lines), ephemeral=not public)

    async def audit(
        self,
        interaction: discord.Interaction,
        *,
        limit: int = 10,
        public: bool = False,
    ) -> None:
        if not await self.deps.ensure_operator(interaction):
            return

        safe_limit = max(1, min(20, limit))
        entries = self.deps.runtime_store.recent_audit_entries(safe_limit)
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika audit",
            result="ok",
            detail=f"limit={safe_limit} entries={len(entries)} public={public}",
        )
        if not entries:
            await interaction.response.send_message(
                "audit log はまだありません。",
                ephemeral=not public,
            )
            return
        if public:
            lines = _public_audit_lines(entries)
        else:
            lines = [
                (
                    f"audit: ts={entry.timestamp} user={entry.user_id} "
                    f"command={mask_sensitive_ids(entry.command)} "
                    f"result={mask_sensitive_ids(entry.result)} "
                    f"detail={mask_sensitive_ids(entry.detail) or '-'}"
                )
                for entry in entries
            ]
        await interaction.response.send_message("\n".join(lines), ephemeral=not public)

    async def policy_show(
        self,
        interaction: discord.Interaction,
        *,
        channel_id: int | None = None,
    ) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        resolved_channel_id = self._resolve_policy_channel_id(interaction, channel_id)
        if resolved_channel_id is None:
            await interaction.response.send_message("channel_id を特定できませんでした。", ephemeral=False)
            return
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika policy show",
            result="ok",
            detail=f"channel={resolved_channel_id}",
        )
        await interaction.response.send_message(
            "\n".join(self._build_policy_lines(resolved_channel_id)),
            ephemeral=False,
        )

    async def policy_set(
        self,
        interaction: discord.Interaction,
        *,
        feature: PolicyFeatureName,
        enabled: bool | None = None,
        mode: Literal["stream", "final-only"] | None = None,
        channel_id: int | None = None,
    ) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        if not await self.deps.ensure_leader(interaction):
            return
        resolved_channel_id = self._resolve_policy_channel_id(interaction, channel_id)
        if resolved_channel_id is None:
            await interaction.response.send_message("channel_id を特定できませんでした。", ephemeral=False)
            return
        if feature == "codex_output_mode":
            if mode is None:
                await interaction.response.send_message("mode を指定してください。", ephemeral=False)
                return
            self.deps.runtime_store.set_channel_policy(
                channel_id=resolved_channel_id,
                feature=feature,
                codex_output_mode=mode,
            )
            detail = f"channel={resolved_channel_id} feature={feature} mode={mode}"
        else:
            if enabled is None:
                await interaction.response.send_message("enabled を指定してください。", ephemeral=False)
                return
            self.deps.runtime_store.set_channel_policy(
                channel_id=resolved_channel_id,
                feature=feature,
                enabled=enabled,
            )
            detail = f"channel={resolved_channel_id} feature={feature} enabled={enabled}"
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika policy set",
            result="ok",
            detail=detail,
        )
        await interaction.response.send_message(
            "\n".join(self._build_policy_lines(resolved_channel_id)),
            ephemeral=False,
        )

    async def policy_clear(
        self,
        interaction: discord.Interaction,
        *,
        feature: PolicyFeatureName | None = None,
        channel_id: int | None = None,
    ) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        if not await self.deps.ensure_leader(interaction):
            return
        resolved_channel_id = self._resolve_policy_channel_id(interaction, channel_id)
        if resolved_channel_id is None:
            await interaction.response.send_message("channel_id を特定できませんでした。", ephemeral=False)
            return
        self.deps.runtime_store.clear_channel_policy(
            channel_id=resolved_channel_id,
            feature=feature,
        )
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika policy clear",
            result="ok",
            detail=f"channel={resolved_channel_id} feature={feature or 'all'}",
        )
        await interaction.response.send_message(
            "\n".join(self._build_policy_lines(resolved_channel_id)),
            ephemeral=False,
        )

    async def pause(self, interaction: discord.Interaction, *, feature: FeatureName) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        if not await self.deps.ensure_leader(interaction):
            return

        await interaction.response.defer(ephemeral=False, thinking=True)
        if self.deps.state.feature_paused.get(feature, False):
            await interaction.followup.send(f"{feature} は既に停止中です。", ephemeral=False)
            return

        await self.deps.pause_feature(feature)
        self.deps.logger.info("[command] paused feature=%s user_id=%s", feature, interaction.user.id)
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika pause",
            result="ok",
            detail=f"feature={feature}",
        )
        await interaction.followup.send(f"{feature} を停止しました。", ephemeral=False)

    async def resume(self, interaction: discord.Interaction, *, feature: FeatureName) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        if not await self.deps.ensure_leader(interaction):
            return

        await interaction.response.defer(ephemeral=False, thinking=True)
        retry_failed_feature = self._retryable_failed_feature(feature)
        if not self.deps.state.feature_paused.get(feature, False) and not retry_failed_feature:
            await interaction.followup.send(f"{feature} は既に稼働中です。", ephemeral=False)
            return

        try:
            await self.deps.resume_feature(feature)
        except Exception:
            self.deps.state.feature_paused[feature] = True
            set_feature_paused = getattr(self.deps.runtime_store, "set_feature_paused", None)
            if callable(set_feature_paused):
                set_feature_paused(feature, True)
            self.deps.logger.exception(
                "[command] resume failed feature=%s user_id=%s",
                feature,
                interaction.user.id,
            )
            await interaction.followup.send(
                f"{feature} の再開に失敗しました。ログを確認してください。",
                ephemeral=False,
            )
            return

        self.deps.logger.info("[command] resumed feature=%s user_id=%s", feature, interaction.user.id)
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika resume",
            result="ok",
            detail=f"feature={feature} state={self.deps.feature_state_text(feature)}",
        )
        if self.deps.feature_in_quiet_hours(feature):
            await interaction.followup.send(
                f"{feature} の手動pauseは解除しました。quiet hours 中のため、時間帯が明けるまで自動再開を待ちます。",
                ephemeral=False,
            )
            return
        if retry_failed_feature:
            await interaction.followup.send(f"{feature} の起動を再試行しました。", ephemeral=False)
            return
        await interaction.followup.send(f"{feature} を再開しました。", ephemeral=False)

    async def codex(
        self,
        interaction: discord.Interaction,
        *,
        prompt: str,
        mode: Literal["stream", "final-only"] | None = None,
    ) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        if not await self.deps.ensure_leader(interaction):
            return
        await self.deps.codex_handlers.handle_slash_command(
            interaction,
            prompt=prompt,
            mode=mode,
        )

    async def codex_reset(self, interaction: discord.Interaction) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        if not await self.deps.ensure_leader(interaction):
            return
        await self.deps.codex_handlers.handle_reset(interaction)

    async def codex_kill(self, interaction: discord.Interaction) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        if not await self.deps.ensure_leader(interaction):
            return
        await self.deps.codex_handlers.handle_kill(interaction)

    async def doctor(self, interaction: discord.Interaction, *, public: bool = False) -> None:
        if not await self.deps.ensure_operator(interaction):
            return

        await interaction.response.defer(ephemeral=not public, thinking=True)
        feed_healths = self._feed_health_snapshots()
        checks = await asyncio.to_thread(
            generate_doctor_checks,
            self.deps.config,
            x_feed_started=self.deps.x_feed_service.started,
            x_feed_last_error=self.deps.x_feed_service.last_status_error(),
            pixiv_feed_started=self.deps.pixiv_feed_service.started,
            pixiv_feed_last_error=self.deps.pixiv_feed_service.last_status_error(),
            youtube_feed_started=self.deps.youtube_feed_service.started,
            youtube_feed_last_error=self.deps.youtube_feed_service.last_status_error(),
            cover_feed_started=self.deps.cover_feed_service.started,
            coveredge_feed_started=self.deps.coveredge_feed_service.started,
            apple_newsroom_feed_started=self.deps.apple_newsroom_feed_service.started,
            white_house_feed_started=self.deps.white_house_feed_service.started,
            openai_release_feed_started=self.deps.openai_release_feed_service.started,
            codex_worker_claim_failures=int(self.deps.codex_worker_claim_failures()),
            codex_worker_last_error=str(self.deps.codex_worker_last_error() or ""),
            feed_healths=feed_healths,
            state=self.deps.state,
        )
        error_count = sum(1 for check in checks if check.level == "ERROR")
        warn_count = sum(1 for check in checks if check.level == "WARN")
        ok_count = sum(1 for check in checks if check.level == "OK")

        if public:
            lines = [
                f"[{check.level}] {check.name}: {_public_doctor_detail(check.name, mask_sensitive_ids(check.detail))}"
                for check in checks
            ]
        else:
            lines = [
                f"[{check.level}] {check.name}: {mask_sensitive_ids(check.detail)}"
                for check in checks
            ]
        lines.append(f"summary: OK={ok_count} WARN={warn_count} ERROR={error_count}")

        message = "\n".join(lines)
        chunks = self.deps.split_discord_message(message, 1800)
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika doctor",
            result="ok",
            detail=f"ok={ok_count} warn={warn_count} error={error_count} public={public}",
        )
        for chunk in chunks:
            await interaction.followup.send(chunk, ephemeral=not public)

    async def restart(self, interaction: discord.Interaction) -> None:
        if not await self.deps.ensure_operator(interaction):
            return
        if not await self.deps.ensure_leader(interaction):
            return

        await interaction.response.defer(ephemeral=False, thinking=True)
        request_id = uuid4().hex[:12]
        destination = "channel" if interaction.channel_id else "dm"
        channel_id = interaction.channel_id if destination == "channel" else None

        try:
            await self.deps.seika_restart_notifier.mark_scheduled(
                request_id=request_id,
                destination=destination,
                user_id=interaction.user.id,
                channel_id=channel_id,
            )
        except Exception:
            self.deps.logger.exception(
                "[restart] failed to persist schedule request_id=%s service=%s",
                request_id,
                self.deps.seika_service_name,
            )
            self.deps.record_audit(
                user_id=interaction.user.id,
                command="/seika restart",
                result="error",
                detail="restart notice persistence failed; schedule skipped",
            )
            await interaction.followup.send(
                "再起動状態を保存できなかったため、再起動は予約していません。運用ログを確認してください。",
                ephemeral=False,
            )
            return

        async def clear_scheduled_notice() -> None:
            try:
                await self.deps.seika_restart_notifier.mark_finished(request_id)
            except Exception:
                self.deps.logger.exception(
                    "[restart] failed to clear schedule request_id=%s service=%s",
                    request_id,
                    self.deps.seika_service_name,
                )

        try:
            ok, detail = await schedule_service_restart(
                service_name=self.deps.seika_service_name,
                delay_seconds=self.deps.seika_restart_delay_seconds,
            )
        except Exception as exc:
            await clear_scheduled_notice()
            self.deps.logger.exception(
                "[restart] schedule raised request_id=%s service=%s",
                request_id,
                self.deps.seika_service_name,
            )
            await interaction.followup.send(
                f"再起動予約に失敗しました。詳細: {mask_sensitive_ids(str(exc))}",
                ephemeral=False,
            )
            return
        if not ok:
            await clear_scheduled_notice()
            self.deps.logger.error(
                "[restart] schedule failed request_id=%s service=%s detail=%s",
                request_id,
                self.deps.seika_service_name,
                mask_sensitive_ids(detail),
            )
            await interaction.followup.send(
                "再起動予約に失敗しました。運用ログを確認してください。",
                ephemeral=False,
            )
            return

        self.deps.logger.info(
            "[restart] scheduled request_id=%s service=%s delay=%ss token=%s user_id=%s",
            request_id,
            self.deps.seika_service_name,
            self.deps.seika_restart_delay_seconds,
            detail,
            interaction.user.id,
        )
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika restart",
            result="ok",
            detail=f"delay={self.deps.seika_restart_delay_seconds}s token={detail}",
        )
        await interaction.followup.send(
            self.deps.seika_restart_notifier.build_scheduled_message(
                delay_seconds=self.deps.seika_restart_delay_seconds
            ),
            ephemeral=False,
        )

    async def link(self, interaction: discord.Interaction, *, feed: LinkFeedName) -> None:
        if not await self.deps.ensure_operator(interaction):
            return

        await interaction.response.defer(ephemeral=False, thinking=True)
        try:
            feature_name, urls = self._build_feed_links(feed)
        except Exception as exc:
            safe_error = mask_sensitive_ids(str(exc))
            self.deps.logger.warning("[command] link config load failed feed=%s: %s", feed, safe_error)
            await interaction.followup.send(
                f"{self._link_feed_feature_name(feed)} の監視リンクを読み取れませんでした。詳細: {safe_error}",
                ephemeral=False,
            )
            return

        if not urls:
            await interaction.followup.send(
                f"{feature_name} の監視リンクはありません。",
                ephemeral=False,
            )
            return

        lines = [f"{feature_name}_urls:"] + urls
        self.deps.record_audit(
            user_id=interaction.user.id,
            command="/seika link",
            result="ok",
            detail=f"feed={feed} count={len(urls)}",
        )
        for chunk in self.deps.split_discord_message("\n".join(lines), 1800):
            await interaction.followup.send(chunk, ephemeral=False)

    def _build_feed_links(self, feed: LinkFeedName) -> tuple[str, list[str]]:
        if feed == "x":
            config = XMonitorConfig.from_env()
            return "x_feed", [f"https://x.com/{account}" for account in config.target_accounts]
        if feed == "pixiv":
            config = PixivMonitorConfig.from_env()
            return "pixiv_feed", [
                f"{PIXIV_BASE_URL}/users/{user_id}/artworks"
                for user_id in config.target_user_ids
            ]
        if feed == "youtube":
            config = YouTubeMonitorConfig.from_env()
            return "youtube_feed", [
                self._build_youtube_channel_url(source)
                for source in config.target_channels
            ]
        if feed == "cover":
            return "cover_feed", [CoverMonitorConfig.from_env().feed_url]
        if feed == "coveredge":
            return "coveredge_feed", [CoveredgeMonitorConfig.from_env().feed_url]
        if feed == "apple_newsroom":
            return "apple_newsroom_feed", [AppleNewsroomMonitorConfig.from_env().feed_url]
        if feed == "white_house":
            return "white_house_feed", [WhiteHouseMonitorConfig.from_env().feed_url]
        if feed == "openai_release":
            return "openai_release_feed", [OpenAIReleaseMonitorConfig.from_env().feed_url]
        if feed == "zzz":
            config = ZZZRedemptionMonitorConfig.from_env()
            return "zzz_redemption", [
                f"https://x.com/search?q={quote(query, safe='')}&src=typed_query&f=live"
                for query in config.x_search_queries
            ]
        raise ValueError(f"unsupported feed: {feed}")

    def _build_youtube_channel_url(self, source: str) -> str:
        normalized = source.strip()
        if CHANNEL_ID_RE.match(normalized):
            return f"https://www.youtube.com/channel/{normalized}"
        return normalized

    def _link_feed_feature_name(self, feed: LinkFeedName) -> str:
        return {
            "x": "x_feed",
            "pixiv": "pixiv_feed",
            "youtube": "youtube_feed",
            "cover": "cover_feed",
            "coveredge": "coveredge_feed",
            "apple_newsroom": "apple_newsroom_feed",
            "white_house": "white_house_feed",
            "openai_release": "openai_release_feed",
            "zzz": "zzz_redemption",
        }[feed]

    def _resolve_policy_channel_id(
        self,
        interaction: discord.Interaction,
        channel_id: int | None,
    ) -> int | None:
        if channel_id is not None:
            return channel_id
        if interaction.channel_id is not None:
            return interaction.channel_id
        return None

    def _build_policy_lines(self, channel_id: int) -> list[str]:
        policy = self.deps.runtime_store.get_channel_policy(channel_id)
        lines = [f"policy: channel={channel_id}"]
        for feature in (
            "join",
            "starter",
            "x_link_translation",
            "link_translation",
            "x_feed",
            "pixiv_feed",
            "youtube_feed",
            "cover_feed",
            "coveredge_feed",
            "apple_newsroom_feed",
            "white_house_feed",
            "openai_release_feed",
            "zzz_redemption",
        ):
            value = policy.get(feature)
            text = "inherit" if not isinstance(value, bool) else ("enabled" if value else "disabled")
            lines.append(f"policy_feature: {feature}={text}")
        mode = self.deps.runtime_store.codex_output_mode(channel_id) or "inherit"
        effective_mode = self.deps.resolve_codex_output_mode(
            channel_id=channel_id,
            override_mode=None,
        )
        lines.append(f"policy_codex_output_mode: stored={mode} effective={effective_mode}")
        return lines
