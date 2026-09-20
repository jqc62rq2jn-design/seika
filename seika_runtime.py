from __future__ import annotations

import asyncio
import contextlib
import errno
import logging
import signal
import subprocess
from pathlib import Path
from dataclasses import dataclass
from uuid import uuid4

import discord
from discord import app_commands
from codex_lock_manager import ThreadScopedLockManager
from codex_conversation_agent import CodexConversationAgent
from codex_job_queue import CodexJob, CodexJobEnqueueResult, CodexJobQueue
from codex_restart_notifier import CodexRestartNotifier
from codex_worker_lease import CodexJobLeaseLostError, monitor_codex_job_lease
from seika_restart_notifier import SeikaRestartNotifier
from codex_typing import maybe_typing
from email_notifier import FailureEmailNotifier
from kintai_automation import (
    KintaiAutomationConfig,
    KintaiRunResult,
    describe_kintai_screenshot,
    run_kintai_automation,
)
from kintai_auto_run_service import KintaiAutoRunConfig, KintaiAutoRunService
from codex_exec import CodexExecConfig, run_codex_exec
from codex_progress_reporter import CodexProgressReporter
from discord_output import discord_text_units, send_discord_text
from seika_leader_controller import SeikaLeaderController
from seika_leader_lock import SeikaLeaderLock
from seika_leader_policy import normalize_instance_role, resolve_leader_eligibility
from seika_runtime_policy import (
    is_feature_in_quiet_hours,
    resolve_codex_output_mode,
    should_start_codex_worker,
)
from seika_runtime_store import SeikaRuntimeStore
from features.common import in_target_scope
from features.join_feature import JoinFeature
from features.link_translation_feature import LinkTranslationFeature
from features.starter_feature import StarterFeature
from features.x_link_translation_feature import XLinkTranslationFeature
from message_pipeline import MessagePipeline
from interaction_response_utils import send_followup_with_channel_fallback
from seika_env import load_config
from seika_env import env_int
from seika_env import first_env
from seika_optional_service_startup import start_optional_service
from seika_status import RuntimeGitState
from seika_state import create_runtime_state
from sensitive_masking import mask_sensitive_ids, mask_sensitive_output
from talk_memory import TalkMemoryStore
from usage_tracker import UsageTracker
from seika_codex_handlers import SeikaCodexHandlerDeps, SeikaCodexHandlers
from seika_commands import SeikaCommandDeps, SeikaCommandHandlers
from coveredge_feed_service import CoveredgeFeedService
from cover_feed_service import CoverFeedService
from apple_music_presence_service import AppleMusicPresenceService
from apple_newsroom_feed_service import AppleNewsroomFeedService
from openai_release_feed_service import OpenAIReleaseFeedService
from white_house_feed_service import WhiteHouseFeedService
from zzz_redemption_service import ZZZRedemptionService
from x_feed_service import XFeedService
from pixiv_feed_service import PixivFeedService
from youtube_feed_service import YouTubeFeedService
from year_progress_service import YearProgressService

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s][seika] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)
repo_root = Path(__file__).resolve().parent

config = load_config()

intents = discord.Intents.default()
intents.guilds = True
intents.messages = True
intents.message_content = True
intents.members = True
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

state = create_runtime_state(config)
runtime_store = SeikaRuntimeStore(
    path=config.runtime_state_path,
    feature_names=tuple(state.feature_paused.keys()),
    corrupt_pause_mode=config.pause_state_corrupt_mode,
    audit_max_entries=config.audit_log_max_entries,
    logger=logger,
)
state.feature_paused = runtime_store.restore_feature_paused(state.feature_paused)
usage_tracker = UsageTracker(config.usage_file, retention_days=config.usage_retention_days)
codex_exec_config = CodexExecConfig(
    workspace=config.codex_exec_workspace,
    sandbox=config.codex_exec_sandbox,
    model=config.codex_exec_model,
    timeout_seconds=config.codex_exec_timeout_seconds,
    max_reply_chars=config.codex_exec_max_reply_chars,
    thread_state_path=config.codex_exec_thread_state_path,
)
conversation_agent = CodexConversationAgent(
    exec_config=codex_exec_config,
    logger=logger,
    enabled=config.codex_exec_enabled,
)
talk_memory = TalkMemoryStore(
    first_env(
        "TALK_MEMORY_STATE_PATH",
        "SEIKA_TALK_MEMORY_STATE_PATH",
        default="data/talk_memory_state.json",
    ),
    logger=logger,
)

join_feature = JoinFeature(
    config=config,
    state=state,
    usage_tracker=usage_tracker,
    conversation_agent=conversation_agent,
    discord_client=client,
    talk_memory=talk_memory,
    # Resolve at message time so dictionary registration shares the exact
    # command authorization policy defined below, including the env override.
    is_operator=lambda user_id: _is_operator(user_id),
)
starter_feature = StarterFeature(
    config=config,
    state=state,
    usage_tracker=usage_tracker,
    conversation_agent=conversation_agent,
    discord_client=client,
)
x_link_translation_feature = XLinkTranslationFeature(state=state)
link_translation_feature = LinkTranslationFeature(state=state)
pipeline = MessagePipeline(
    config=config,
    state=state,
    join_feature=join_feature,
    starter_feature=starter_feature,
    x_link_translation_feature=x_link_translation_feature,
    link_translation_feature=link_translation_feature,
    feature_policy_resolver=lambda channel_id, feature: _channel_feature_enabled(
        channel_id, feature
    ),
    talk_memory=talk_memory,
)
x_feed_service = XFeedService(
    discord_client=client,
    enabled=config.x_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(channel_id, "x_feed"),
)
pixiv_feed_service = PixivFeedService(
    discord_client=client,
    enabled=config.pixiv_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(channel_id, "pixiv_feed"),
)
youtube_feed_service = YouTubeFeedService(
    discord_client=client,
    enabled=config.youtube_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(channel_id, "youtube_feed"),
)
cover_feed_service = CoverFeedService(
    discord_client=client,
    enabled=config.cover_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(channel_id, "cover_feed"),
)
coveredge_feed_service = CoveredgeFeedService(
    discord_client=client,
    enabled=config.coveredge_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(channel_id, "coveredge_feed"),
)
apple_newsroom_feed_service = AppleNewsroomFeedService(
    discord_client=client,
    enabled=config.apple_newsroom_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(
        channel_id, "apple_newsroom_feed"
    ),
)
white_house_feed_service = WhiteHouseFeedService(
    discord_client=client,
    enabled=config.white_house_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(channel_id, "white_house_feed"),
)
openai_release_feed_service = OpenAIReleaseFeedService(
    discord_client=client,
    enabled=config.openai_release_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(
        channel_id, "openai_release_feed"
    ),
)
zzz_redemption_service = ZZZRedemptionService(
    discord_client=client,
    enabled=config.zzz_redemption_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(
        channel_id, "zzz_redemption"
    ),
)
apple_music_presence_service = AppleMusicPresenceService(
    discord_client=client,
    enabled=config.apple_music_presence_enabled,
)
year_progress_service = YearProgressService(
    discord_client=client,
    enabled=config.year_progress_enabled,
    channel_ids=config.year_progress_channel_ids,
    timezone_name=config.year_progress_timezone,
    interval_seconds=config.year_progress_check_interval_seconds,
    state_path=config.year_progress_state_path,
)
failure_email_notifier = FailureEmailNotifier(
    config=config.failure_email_config,
    logger=logger,
)
kintai_execution_lock = asyncio.Lock()
codex_exec_locks = ThreadScopedLockManager()
codex_restart_notifier = CodexRestartNotifier(getattr(config, "codex_restart_notice_path", first_env("SEIKA_CODEX_RESTART_NOTICE_PATH", default="data/codex_restart_notices.json")))
seika_service_name = first_env("SEIKA_SYSTEMD_SERVICE", default="seika")
seika_restart_delay_seconds = max(1, env_int("SEIKA_RESTART_DELAY_SECONDS", 3, minimum=1))
seika_restart_notifier = SeikaRestartNotifier(
    notice_path=first_env("SEIKA_RESTART_NOTICE_PATH", default="data/seika_restart_notices.json"),
    style_path=first_env("SEIKA_STYLE_RULES_PATH", default="AGENTS.md"),
    service_name=seika_service_name,
)
commands_synced = False
x_feed_lock_path = Path(first_env("X_FEED_LOCK_PATH", default=".x_feed.lock"))
pixiv_feed_lock_path = Path(first_env("PIXIV_FEED_LOCK_PATH", default="data/.pixiv_feed.lock"))
youtube_feed_lock_path = Path(
    first_env("YOUTUBE_FEED_LOCK_PATH", default="data/.youtube_feed.lock")
)
cover_feed_lock_path = Path(
    first_env(
        "COVER_FEED_LOCK_PATH",
        default="data/.cover_feed.lock",
    )
)
coveredge_feed_lock_path = Path(
    first_env(
        "COVEREDGE_FEED_LOCK_PATH",
        default="data/.coveredge_feed.lock",
    )
)
apple_newsroom_feed_lock_path = Path(
    first_env(
        "APPLE_NEWSROOM_FEED_LOCK_PATH",
        default="data/.apple_newsroom_feed.lock",
    )
)
white_house_feed_lock_path = Path(
    first_env(
        "WHITE_HOUSE_FEED_LOCK_PATH",
        default="data/.white_house_feed.lock",
    )
)
openai_release_feed_lock_path = Path(
    first_env(
        "OPENAI_RELEASE_FEED_LOCK_PATH",
        default="data/.openai_release_feed.lock",
    )
)
zzz_redemption_lock_path = Path(
    first_env(
        "ZZZ_REDEMPTION_LOCK_PATH",
        default="data/.zzz_redemption.lock",
    )
)
instance_role = normalize_instance_role(first_env("SEIKA_INSTANCE_ROLE", default="legacy"))


def _read_runtime_git_state() -> RuntimeGitState | None:
    def _git_text(*args: str) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            check=True,
            capture_output=True,
            text=True,
            timeout=3,
        )
        return result.stdout.strip()

    try:
        tracked_dirty_output = _git_text("status", "--short", "--untracked-files=no")
        untracked_output = _git_text("ls-files", "--others", "--exclude-standard")
        return RuntimeGitState(
            branch=_git_text("branch", "--show-current") or "detached",
            head=_git_text("rev-parse", "--short=12", "HEAD"),
            tracked_dirty=bool(tracked_dirty_output),
            untracked_count=len([line for line in untracked_output.splitlines() if line.strip()]),
        )
    except (OSError, subprocess.SubprocessError):
        logger.exception("[status] failed to read runtime git state")
        return None
leader_eligible = resolve_leader_eligibility(
    instance_role=instance_role,
    env_override=first_env("SEIKA_LEADER_ELIGIBLE", default=""),
)
leader_lock_path = Path(first_env("SEIKA_LEADER_LOCK_PATH", default="data/.seika_leader.lock"))
leader_lock = SeikaLeaderLock(leader_lock_path)
is_leader_instance = False
leader_retry_seconds = max(3, env_int("SEIKA_LEADER_RETRY_SECONDS", 10, minimum=1))
leader_probe_task: asyncio.Task | None = None
codex_worker_enabled = config.codex_exec_enabled and first_env(
    "SEIKA_CODEX_WORKER_ENABLED",
    default="1",
).lower() in {"1", "true", "yes", "on"}
codex_job_queue = CodexJobQueue(
    first_env("SEIKA_CODEX_JOB_QUEUE_PATH", default="data/codex_jobs.sqlite3")
)
codex_worker_stale_seconds = max(
    30, env_int("SEIKA_CODEX_WORKER_STALE_SECONDS", 120, minimum=30)
)
codex_worker_poll_seconds = max(1, env_int("SEIKA_CODEX_WORKER_POLL_SECONDS", 2, minimum=1))
codex_worker_drain_timeout_seconds = max(
    10, env_int("SEIKA_CODEX_WORKER_DRAIN_TIMEOUT_SECONDS", 900, minimum=10)
)
codex_worker_max_attempts = max(
    1, env_int("SEIKA_CODEX_WORKER_MAX_ATTEMPTS", 3, minimum=1)
)
codex_worker_task: asyncio.Task | None = None
codex_worker_id = f"{instance_role}-{uuid4().hex[:8]}"
codex_worker_draining = False
codex_worker_inflight_job_id: str | None = None
codex_worker_claim_failure_count = 0
codex_worker_last_claim_error = ""
quiet_hours_task: asyncio.Task | None = None
shutdown_signal_task: asyncio.Task | None = None


@dataclass(frozen=True)
class _CodexInflight:
    task: asyncio.Task
    source: str
    job_id: str | None = None


codex_inflight_lock = asyncio.Lock()
codex_inflight_by_thread: dict[str, _CodexInflight] = {}


async def _codex_inflight_set(*, thread_key: str, task: asyncio.Task, source: str, job_id: str | None = None) -> None:
    async with codex_inflight_lock:
        existing = codex_inflight_by_thread.get(thread_key)
        if existing is not None and not existing.task.done() and existing.task is not task:
            logger.warning(
                "[codex_inflight] overwrite thread_key=%s existing=%s new=%s",
                mask_sensitive_ids(thread_key),
                existing.task.get_name(),
                task.get_name(),
            )
        codex_inflight_by_thread[thread_key] = _CodexInflight(task=task, source=source, job_id=job_id)


async def _codex_inflight_clear(*, thread_key: str, task: asyncio.Task) -> None:
    async with codex_inflight_lock:
        existing = codex_inflight_by_thread.get(thread_key)
        if existing is None:
            return
        if existing.task is task:
            codex_inflight_by_thread.pop(thread_key, None)


def _is_fd_exhaustion_error(exc: BaseException) -> bool:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, OSError) and current.errno == errno.EMFILE:
            return True
        if "Too many open files" in str(current):
            return True
        current = current.__cause__ or current.__context__
    return False


async def _safe_codex_queue_call(label: str, fn, /, **kwargs) -> bool:
    try:
        result = await asyncio.to_thread(fn, **kwargs)
        if result is False:
            logger.warning("[codex_worker] %s rejected by lease fence", label)
            return False
        return True
    except Exception:
        logger.exception("[codex_worker] %s failed", label)
        return False


async def _require_codex_job_lease(job: CodexJob) -> None:
    try:
        owned = await asyncio.to_thread(
            codex_job_queue.is_lease_owner,
            job_id=job.job_id,
            worker_id=codex_worker_id,
            lease_token=job.lease_token,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        raise CodexJobLeaseLostError(
            f"failed to verify codex job lease: job_id={job.job_id}"
        ) from exc
    if not owned:
        raise CodexJobLeaseLostError(f"codex job lease lost: job_id={job.job_id}")


async def _mark_codex_final_report_sent(job: CodexJob) -> None:
    try:
        marked = await asyncio.to_thread(
            codex_job_queue.try_mark_final_report_sent,
            job_id=job.job_id,
            worker_id=codex_worker_id,
            lease_token=job.lease_token,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        raise CodexJobLeaseLostError(
            f"failed to fence codex final report: job_id={job.job_id}"
        ) from exc
    if not marked:
        raise CodexJobLeaseLostError(
            f"codex final report rejected by lease fence: job_id={job.job_id}"
        )


async def _codex_inflight_get(*, thread_key: str) -> _CodexInflight | None:
    async with codex_inflight_lock:
        return codex_inflight_by_thread.get(thread_key)


async def _noop_on_promoted() -> None:
    return


leader_controller = SeikaLeaderController(lock=leader_lock, on_promoted=_noop_on_promoted)


def _is_operator(user_id: int) -> bool:
    # Slash commands are visible to everyone, but execution must be restricted to
    # an explicit user-id allowlist (admins must not bypass this).
    raw = first_env("SEIKA_COMMAND_ALLOWED_USER_IDS", default="").strip()
    if raw:
        allowed: set[int] = set()
        for token in raw.replace("\n", ",").split(","):
            candidate = token.strip()
            if not candidate:
                continue
            try:
                allowed.add(int(candidate))
            except ValueError:
                continue
        return user_id in allowed
    return user_id in config.operator_user_ids


async def _ensure_operator(interaction: discord.Interaction) -> bool:
    if _is_operator(interaction.user.id):
        return True

    logger.warning(
        "[command] denied command=%s user_id=%s",
        interaction.command.qualified_name if interaction.command else "unknown",
        interaction.user.id,
    )
    if interaction.response.is_done():
        await interaction.followup.send(
            "このコマンドは許可されたユーザーのみ実行できます。",
            ephemeral=True,
        )
    else:
        await interaction.response.send_message(
            "このコマンドは許可されたユーザーのみ実行できます。",
            ephemeral=True,
        )
    return False


async def _ensure_leader(interaction: discord.Interaction) -> bool:
    if leader_controller.is_leader:
        return True

    message = "このインスタンスはstandbyです。activeインスタンスで再実行してください。"
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)
    return False


def _feature_state_text(feature: str) -> str:
    if state.feature_paused.get(feature, False):
        return "paused"
    if _feature_in_quiet_hours(feature):
        return "quiet_hours"
    if feature == "kintai_auto_run":
        if kintai_auto_run_service.started and kintai_auto_run_service.last_status_error():
            return "degraded"
        if not kintai_auto_run_service.started and kintai_auto_run_service.last_status_error():
            return "error"
        return "running"
    if feature == "apple_music_presence":
        if apple_music_presence_service.started and apple_music_presence_service.last_status_error():
            return "degraded"
        if not apple_music_presence_service.started and apple_music_presence_service.last_status_error():
            return "error"
    if feature == "x_feed":
        if x_feed_service.started and x_feed_service.consecutive_loop_failures() > 0:
            return "degraded"
        if not x_feed_service.started and x_feed_service.last_status_error():
            return "error"
    if feature == "pixiv_feed" and not pixiv_feed_service.started and pixiv_feed_service.last_status_error():
        return "error"
    if (
        feature == "youtube_feed"
        and not youtube_feed_service.started
        and youtube_feed_service.last_status_error()
    ):
        return "error"
    if (
        feature == "cover_feed"
        and not cover_feed_service.started
        and cover_feed_service.last_status_error()
    ):
        return "error"
    if (
        feature == "coveredge_feed"
        and not coveredge_feed_service.started
        and coveredge_feed_service.last_status_error()
    ):
        return "error"
    if (
        feature == "apple_newsroom_feed"
        and not apple_newsroom_feed_service.started
        and apple_newsroom_feed_service.last_status_error()
    ):
        return "error"
    if (
        feature == "white_house_feed"
        and not white_house_feed_service.started
        and white_house_feed_service.last_status_error()
    ):
        return "error"
    if (
        feature == "openai_release_feed"
        and not openai_release_feed_service.started
        and openai_release_feed_service.last_status_error()
    ):
        return "error"
    if feature == "zzz_redemption":
        if zzz_redemption_service.started and zzz_redemption_service.last_status_error():
            return "degraded"
        if not zzz_redemption_service.started and zzz_redemption_service.last_status_error():
            return "error"
    return "running"


def _feature_in_quiet_hours(feature: str) -> bool:
    return is_feature_in_quiet_hours(
        feature=feature,
        quiet_hours_rules=config.quiet_hours_rules,
        timezone_name=config.quiet_hours_timezone,
    )


def _feature_effectively_paused(feature: str) -> bool:
    return state.feature_paused.get(feature, False) or _feature_in_quiet_hours(feature)


def _channel_feature_enabled(channel_id: int, feature: str) -> bool:
    policy_value = runtime_store.channel_feature_enabled(channel_id, feature)
    if policy_value is False:
        return False
    if feature in {"join", "starter"} and _feature_effectively_paused(feature):
        return False
    return True


def _resolve_codex_output_mode(*, channel_id: int | None, override_mode: str | None) -> str:
    channel_policy_mode = runtime_store.codex_output_mode(channel_id) if channel_id else None
    return resolve_codex_output_mode(
        default_mode=config.codex_exec_output_mode,
        channel_policy_mode=channel_policy_mode,
        override_mode=override_mode,
    )


def _record_audit(*, user_id: int, command: str, result: str, detail: str = "") -> None:
    runtime_store.append_audit_entry(
        user_id=user_id,
        command=command,
        result=result,
        detail=detail,
    )


def _build_kintai_config() -> KintaiAutomationConfig:
    def _env_int_fallback(primary: str, secondary: str, default: int, minimum: int) -> int:
        raw = first_env(primary, secondary, default="")
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            return default
        return max(minimum, value)

    headless = (
        first_env("KINTAI_HEADLESS", "SEIKA_KINTAI_HEADLESS", default="1").lower()
        in {"1", "true", "yes", "on"}
    )
    nav_timeout = max(
        5,
        _env_int_fallback(
            "KINTAI_NAV_TIMEOUT_SECONDS",
            "SEIKA_KINTAI_NAVIGATION_TIMEOUT_SECONDS",
            30,
            1,
        ),
    )
    slow_mo_ms = _env_int_fallback("KINTAI_SLOW_MO_MS", "SEIKA_KINTAI_SLOW_MO_MS", 0, 0)
    debug_hold_seconds = _env_int_fallback(
        "KINTAI_DEBUG_HOLD_SECONDS",
        "SEIKA_KINTAI_DEBUG_HOLD_SECONDS",
        0,
        0,
    )
    return KintaiAutomationConfig(
        login_url=first_env(
            "KINTAI_LOGIN_URL",
            "SEIKA_KINTAI_LOGIN_URL",
            default="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
        ),
        corp_id=first_env("KINTAI_CORP_ID", "SEIKA_KINTAI_CORP_ID", default="").strip(),
        user_id=first_env("KINTAI_USER_ID", "SEIKA_KINTAI_USER_ID", default="").strip(),
        password=first_env("KINTAI_PASSWORD", "SEIKA_KINTAI_PASSWORD", default=""),
        headless=headless,
        slow_mo_ms=slow_mo_ms,
        navigation_timeout_seconds=nav_timeout,
        artifacts_dir=first_env(
            "KINTAI_ARTIFACTS_DIR",
            "SEIKA_KINTAI_ARTIFACTS_DIR",
            default="data/kintai",
        ),
        start_time=first_env("KINTAI_START_TIME", "SEIKA_KINTAI_START_TIME", default="2000"),
        end_time=first_env("KINTAI_END_TIME", "SEIKA_KINTAI_END_TIME", default="3210"),
        break_minutes=first_env("KINTAI_BREAK_MINUTES", "SEIKA_KINTAI_BREAK_MINUTES", default="0"),
        night_break_minutes=first_env(
            "KINTAI_NIGHT_BREAK_MINUTES",
            "SEIKA_KINTAI_NIGHT_BREAK_MINUTES",
            default="120",
        ),
        workplace=first_env(
            "KINTAI_WORKPLACE",
            "SEIKA_KINTAI_WORKPLACE",
            default="office",
        ),
        shift_schedule_path=first_env(
            "KINTAI_SHIFT_SCHEDULE_PATH",
            "SEIKA_KINTAI_SHIFT_SCHEDULE_PATH",
            default="",
        ),
        final_mail_send_enabled=True,
        debug_hold_seconds=debug_hold_seconds,
    )


async def _execute_kintai_run(
    kintai_config: KintaiAutomationConfig,
    request_send_mail: bool,
    source: str,
    workplace: str | None = None,
) -> KintaiRunResult:
    return await run_kintai_automation(
        kintai_config,
        source=source,
        request_send_mail=request_send_mail,
        workplace=workplace,
        logger=logger,
    )


kintai_auto_run_service = KintaiAutoRunService(
    discord_client=client,
    config=KintaiAutoRunConfig(
        enabled=(config.kintai_enabled and config.kintai_auto_run_enabled),
        window_start=config.kintai_auto_run_window_start,
        window_end=config.kintai_auto_run_window_end,
        timezone=config.kintai_auto_run_timezone,
        weekdays=config.kintai_auto_run_weekdays,
        send_mail=config.kintai_auto_run_send_mail,
        channel_id=config.kintai_auto_run_channel_id,
        state_path=config.kintai_auto_run_state_path,
        plan_path=config.kintai_auto_run_plan_path,
        history_retention_days=config.kintai_auto_run_history_retention_days,
        poll_seconds=config.kintai_auto_run_poll_seconds,
    ),
    build_kintai_config=_build_kintai_config,
    execute_run=_execute_kintai_run,
    execution_lock=kintai_execution_lock,
    audit_recorder=_record_audit,
    failure_email_sender=failure_email_notifier.send_kintai_failure,
    logger=logger,
)


def _resolve_codex_thread_key(*, channel_id: int | None, user_id: int | None) -> str:
    if channel_id:
        return f"channel:{channel_id}"
    if user_id:
        return f"user:{user_id}"
    return ""


def _split_discord_message(text: str, max_chars: int) -> list[str]:
    body = (text or "").strip()
    if not body:
        return ["Codexからの最終メッセージが空でした。"]

    limit = max(100, min(1900, max_chars))
    chunks: list[str] = []
    remaining = body
    while remaining:
        used_units = 0
        hard_split_at = 0
        newline_split_at = 0
        for index, character in enumerate(remaining):
            next_units = used_units + discord_text_units(character)
            if next_units > limit:
                break
            used_units = next_units
            hard_split_at = index + 1
            if character == "\n":
                newline_split_at = index + 1

        if hard_split_at == len(remaining):
            chunks.append(remaining)
            break

        split_at = newline_split_at or hard_split_at
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    return chunks


async def _send_tagged_chunks_to_channel(channel: discord.abc.Messageable, tag: str, text: str) -> None:
    chunks = _split_discord_message(mask_sensitive_output(text), config.codex_exec_max_reply_chars)
    for chunk in chunks:
        await _send_codex_channel_text(channel, f"{tag} {chunk}")


async def _send_codex_channel_text(channel: discord.abc.Messageable, text: str) -> None:
    await send_discord_text(channel.send, mask_sensitive_output(text))


async def _resolve_codex_job_channel(channel_id: int) -> discord.abc.Messageable:
    channel = client.get_channel(channel_id)
    if channel is None:
        channel = await client.fetch_channel(channel_id)
    return channel


async def _mark_codex_worker_finished(job_id: str) -> None:
    try:
        await codex_restart_notifier.mark_finished(job_id)
    except Exception:
        logger.exception("[codex_worker] lifecycle finish failed job_id=%s", job_id)


async def _enqueue_codex_job(
    *,
    source: str,
    user_id: int,
    channel_id: int,
    prompt: str,
    thread_key: str,
    output_mode: str,
) -> CodexJobEnqueueResult:
    return await asyncio.to_thread(
        codex_job_queue.enqueue_or_get_active,
        source=source,
        user_id=user_id,
        channel_id=channel_id,
        prompt=prompt,
        thread_key=thread_key,
        output_mode=output_mode,
    )


async def _fail_captured_codex_job(job: CodexJob, *, error_text: str) -> bool:
    logger.error(
        "[codex_worker] giving up job_id=%s attempts=%s thread_key=%s error=%s",
        job.job_id,
        job.attempts,
        mask_sensitive_ids(job.thread_key),
        mask_sensitive_ids(error_text),
    )
    try:
        await _require_codex_job_lease(job)
        if not await asyncio.to_thread(codex_job_queue.has_final_report_sent, job_id=job.job_id):
            channel = await _resolve_codex_job_channel(job.channel_id)
            await _require_codex_job_lease(job)
            await _send_codex_channel_text(
                channel,
                "[最終報告] codexジョブの実行に複数回失敗したため、自動再試行を停止しました。"
            )
            await _mark_codex_final_report_sent(job)
    except CodexJobLeaseLostError:
        logger.warning(
            "[codex_worker] skip terminal failure after lease loss job_id=%s",
            job.job_id,
        )
        return False
    except Exception:
        logger.exception("[codex_worker] failed to send terminal failure job_id=%s", job.job_id)
    await _mark_codex_worker_finished(job.job_id)
    return True


codex_handlers = SeikaCodexHandlers(
    SeikaCodexHandlerDeps(
        client=client,
        config=config,
        logger=logger,
        join_feature=join_feature,
        codex_exec_config=codex_exec_config,
        codex_exec_locks=codex_exec_locks,
        codex_restart_notifier=codex_restart_notifier,
        codex_job_queue=codex_job_queue,
        codex_worker_enabled=codex_worker_enabled,
        is_operator=_is_operator,
        resolve_codex_output_mode=_resolve_codex_output_mode,
        resolve_codex_thread_key=_resolve_codex_thread_key,
        split_discord_message=_split_discord_message,
        record_audit=_record_audit,
        enqueue_codex_job=_enqueue_codex_job,
        codex_inflight_set=_codex_inflight_set,
        codex_inflight_clear=_codex_inflight_clear,
        codex_inflight_get=_codex_inflight_get,
        allow_talk_direct_mention=lambda message: (
            in_target_scope(config, message)
            and _channel_feature_enabled(message.channel.id, "join")
        ),
    )
)


async def _process_captured_codex_job(job: CodexJob, *, lease_lost: asyncio.Event) -> None:
    await _require_codex_job_lease(job)
    channel = await _resolve_codex_job_channel(job.channel_id)

    async def send_progress(text: str) -> None:
        await _require_codex_job_lease(job)
        await _send_tagged_chunks_to_channel(channel, "[途中経過]", text)

    async def send_command(text: str) -> None:
        await _require_codex_job_lease(job)
        await _send_tagged_chunks_to_channel(channel, "[コード実行]", text)

    progress_reporter = CodexProgressReporter(
        send_progress=send_progress,
        send_command=send_command,
    )

    async def on_progress(agent_message: str) -> None:
        await progress_reporter.handle_agent_message(
            agent_message,
            output_mode=job.output_mode,
        )

    codex_task = asyncio.create_task(
        run_codex_exec(
            prompt=job.prompt,
            config=codex_exec_config,
            thread_key=job.thread_key,
            logger=logger,
            on_agent_message=on_progress,
        ),
        name=f"seika-codex-worker-{job.job_id}",
    )
    await _codex_inflight_set(thread_key=job.thread_key, task=codex_task, source="worker", job_id=job.job_id)
    try:
        async with maybe_typing(channel):
            try:
                result = await codex_task
            except asyncio.CancelledError:
                if lease_lost.is_set():
                    logger.warning(
                        "[codex_worker] execution cancelled after lease loss job_id=%s thread_key=%s",
                        job.job_id,
                        mask_sensitive_ids(job.thread_key),
                    )
                    raise
                logger.info(
                    "[codex_worker] killed job_id=%s thread_key=%s",
                    job.job_id,
                    mask_sensitive_ids(job.thread_key),
                )
                await _require_codex_job_lease(job)
                if await asyncio.to_thread(codex_job_queue.has_final_report_sent, job_id=job.job_id):
                    await _mark_codex_worker_finished(job.job_id)
                    return
                await progress_reporter.flush_pending_progress()
                await _require_codex_job_lease(job)
                await _send_codex_channel_text(
                    channel,
                    "[最終報告] codexジョブを強制終了しました。",
                )
                await _mark_codex_final_report_sent(job)
                await _mark_codex_worker_finished(job.job_id)
                return
    finally:
        await _codex_inflight_clear(thread_key=job.thread_key, task=codex_task)
    await _require_codex_job_lease(job)
    if await asyncio.to_thread(codex_job_queue.has_final_report_sent, job_id=job.job_id):
        logger.info(
            "[codex_worker] skip duplicate final report job_id=%s attempts=%s",
            job.job_id,
            job.attempts,
        )
        await _mark_codex_worker_finished(job.job_id)
        return
    if result.ok:
        await progress_reporter.flush_pending_progress(
            final_text=mask_sensitive_output(result.final_message)
        )
        await _require_codex_job_lease(job)
        await _send_tagged_chunks_to_channel(channel, "[最終報告]", result.final_message)
        await _mark_codex_final_report_sent(job)
        await _mark_codex_worker_finished(job.job_id)
        return
    await progress_reporter.flush_pending_progress()
    if result.timed_out:
        await _require_codex_job_lease(job)
        await _send_codex_channel_text(
            channel,
            f"[最終報告] codexジョブがタイムアウトしました。run_id={result.run_id}",
        )
        await _mark_codex_final_report_sent(job)
        await _mark_codex_worker_finished(job.job_id)
        return
    await _require_codex_job_lease(job)
    await _send_codex_channel_text(
        channel,
        f"[最終報告] codexジョブが失敗しました。run_id={result.run_id}",
    )
    await _mark_codex_final_report_sent(job)
    await _mark_codex_worker_finished(job.job_id)


async def _codex_worker_loop() -> None:
    global codex_worker_claim_failure_count, codex_worker_inflight_job_id
    global codex_worker_last_claim_error
    await client.wait_until_ready()
    while not client.is_closed():
        if not codex_worker_enabled:
            await asyncio.sleep(codex_worker_poll_seconds)
            continue
        if codex_worker_draining and codex_worker_inflight_job_id is None:
            logger.info("[codex_worker] drain completed; stop polling")
            return
        try:
            job = await asyncio.to_thread(
                codex_job_queue.claim_next,
                worker_id=codex_worker_id,
                stale_after_seconds=codex_worker_stale_seconds,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            previous_error = codex_worker_last_claim_error
            error_text = str(exc) or type(exc).__name__
            codex_worker_last_claim_error = f"{type(exc).__name__}: {error_text}"
            codex_worker_claim_failure_count += 1
            retry_seconds = min(
                60,
                codex_worker_poll_seconds * (2 ** min(codex_worker_claim_failure_count - 1, 5)),
            )
            should_log_stack = (
                codex_worker_last_claim_error != previous_error
                or codex_worker_claim_failure_count in {1, 2, 4, 8, 16}
            )
            if should_log_stack:
                logger.exception(
                    "[codex_worker] claim_next failed count=%s retry_in=%ss",
                    codex_worker_claim_failure_count,
                    retry_seconds,
                )
            else:
                logger.warning(
                    "[codex_worker] claim_next still failing count=%s retry_in=%ss error=%s",
                    codex_worker_claim_failure_count,
                    retry_seconds,
                    mask_sensitive_ids(codex_worker_last_claim_error),
                )
            await asyncio.sleep(retry_seconds)
            continue
        codex_worker_claim_failure_count = 0
        codex_worker_last_claim_error = ""
        if job is None:
            if codex_worker_draining:
                logger.info("[codex_worker] no job during drain; exiting")
                return
            await asyncio.sleep(codex_worker_poll_seconds)
            continue
        try:
            codex_worker_inflight_job_id = job.job_id
            logger.info(
                "[codex_worker] claimed job_id=%s source=%s attempts=%s thread_key=%s",
                job.job_id,
                job.source,
                job.attempts,
                mask_sensitive_ids(job.thread_key),
            )
            lease_lost = asyncio.Event()
            process_task = asyncio.create_task(
                _process_captured_codex_job(job, lease_lost=lease_lost),
                name=f"seika-codex-process-{job.job_id}",
            )
            heartbeat_interval = max(
                1.0,
                min(
                    float(max(5, codex_worker_poll_seconds)),
                    codex_worker_stale_seconds / 3,
                ),
            )
            keepalive_task = asyncio.create_task(
                monitor_codex_job_lease(
                    queue=codex_job_queue,
                    job=job,
                    worker_id=codex_worker_id,
                    protected_task=process_task,
                    lease_lost=lease_lost,
                    interval_seconds=heartbeat_interval,
                    logger=logger,
                ),
                name=f"seika-codex-keepalive-{job.job_id}",
            )
            try:
                try:
                    await process_task
                except asyncio.CancelledError:
                    if lease_lost.is_set():
                        raise CodexJobLeaseLostError(
                            f"codex job lease lost: job_id={job.job_id}"
                        )
                    raise
            finally:
                keepalive_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await keepalive_task
            if lease_lost.is_set():
                raise CodexJobLeaseLostError(f"codex job lease lost: job_id={job.job_id}")
            completed = await _safe_codex_queue_call(
                "complete",
                codex_job_queue.complete,
                job_id=job.job_id,
                worker_id=codex_worker_id,
                lease_token=job.lease_token,
            )
            if not completed:
                raise CodexJobLeaseLostError(
                    f"codex job completion rejected: job_id={job.job_id}"
                )
        except CodexJobLeaseLostError:
            logger.warning(
                "[codex_worker] abandoned stale job without finalizing job_id=%s",
                job.job_id,
            )
            await asyncio.sleep(codex_worker_poll_seconds)
        except Exception as exc:
            logger.exception("[codex_worker] failed job_id=%s", job.job_id)
            error_text = str(exc) or type(exc).__name__
            if _is_fd_exhaustion_error(exc):
                still_owned = await _fail_captured_codex_job(
                    job,
                    error_text="Too many open files",
                )
                if still_owned:
                    await _safe_codex_queue_call(
                        "complete_after_fd_exhaustion",
                        codex_job_queue.complete,
                        job_id=job.job_id,
                        worker_id=codex_worker_id,
                        lease_token=job.lease_token,
                    )
            elif job.attempts >= codex_worker_max_attempts:
                still_owned = await _fail_captured_codex_job(job, error_text=error_text)
                if still_owned:
                    await _safe_codex_queue_call(
                        "complete_after_failure",
                        codex_job_queue.complete,
                        job_id=job.job_id,
                        worker_id=codex_worker_id,
                        lease_token=job.lease_token,
                    )
            else:
                await _safe_codex_queue_call(
                    "requeue",
                    codex_job_queue.requeue,
                    job_id=job.job_id,
                    worker_id=codex_worker_id,
                    lease_token=job.lease_token,
                    error_text=error_text,
                )
            await asyncio.sleep(codex_worker_poll_seconds)
        finally:
            if codex_worker_inflight_job_id == job.job_id:
                codex_worker_inflight_job_id = None


async def _pause_feature(feature: str) -> None:
    state.feature_paused[feature] = True
    runtime_store.set_feature_paused(feature, True)
    if feature == "year_progress":
        await year_progress_service.stop()
    if feature == "kintai_auto_run":
        await kintai_auto_run_service.stop()
    if feature == "apple_music_presence":
        await apple_music_presence_service.stop()
    if feature == "x_feed":
        await x_feed_service.stop()
    if feature == "pixiv_feed":
        await pixiv_feed_service.stop()
    if feature == "youtube_feed":
        await youtube_feed_service.stop()
    if feature == "cover_feed":
        await cover_feed_service.stop()
    if feature == "coveredge_feed":
        await coveredge_feed_service.stop()
    if feature == "apple_newsroom_feed":
        await apple_newsroom_feed_service.stop()
    if feature == "white_house_feed":
        await white_house_feed_service.stop()
    if feature == "openai_release_feed":
        await openai_release_feed_service.stop()
    if feature == "zzz_redemption":
        await zzz_redemption_service.stop()


async def _resume_feature(feature: str) -> None:
    state.feature_paused[feature] = False
    runtime_store.set_feature_paused(feature, False)
    try:
        if _feature_in_quiet_hours(feature):
            return
        if feature == "year_progress":
            await year_progress_service.start()
        if feature == "kintai_auto_run":
            await kintai_auto_run_service.start()
        if feature == "apple_music_presence":
            await apple_music_presence_service.start()
        if feature == "x_feed":
            await x_feed_service.start()
        if feature == "pixiv_feed":
            await pixiv_feed_service.start()
        if feature == "youtube_feed":
            await youtube_feed_service.start()
        if feature == "cover_feed":
            await cover_feed_service.start()
        if feature == "coveredge_feed":
            await coveredge_feed_service.start()
        if feature == "apple_newsroom_feed":
            await apple_newsroom_feed_service.start()
        if feature == "white_house_feed":
            await white_house_feed_service.start()
        if feature == "openai_release_feed":
            await openai_release_feed_service.start()
        if feature == "zzz_redemption":
            await zzz_redemption_service.start()
    except Exception:
        state.feature_paused[feature] = True
        runtime_store.set_feature_paused(feature, True)
        raise


async def _run_kintai_slash(
    interaction: discord.Interaction,
    *,
    request_send_mail: bool,
    source: str,
    result_tag: str,
    workplace: str | None = None,
) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return
    # Master kintai switch: reject before credential read / browser launch.
    if not config.kintai_enabled:
        await interaction.response.send_message(
            "勤怠機能は無効です（`SEIKA_KINTAI_ENABLED` / `KINTAI_ENABLED`）。",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=False, thinking=True)
    kintai_config = _build_kintai_config()
    if not kintai_config.corp_id or not kintai_config.user_id or not kintai_config.password:
        await interaction.followup.send(
            "勤怠コマンドは未設定です。`KINTAI_CORP_ID`/`KINTAI_USER_ID`/`KINTAI_PASSWORD` を設定してください。",
            ephemeral=False,
        )
        return
    async with kintai_execution_lock:
        result = await _execute_kintai_run(
            kintai_config,
            request_send_mail,
            source,
            workplace,
        )
        kintai_auto_run_service.record_manual_claim(
            source=source,
            request_send_mail=request_send_mail,
            ok=result.ok,
            skipped=result.skipped,
            reason=result.reason,
        )
    mode_line = "モード: テスト（メール送信直前で停止）" if not request_send_mail else None
    lines = [
        f"結果: ok={result.ok} skipped={result.skipped}",
        f"勤務場所指定: {'自宅' if workplace == 'home' else 'オフィス' if workplace == 'office' else '自動（未指定時はオフィス）'}",
        f"メール送信: {'実行' if result.sent_mail else '未実行'}",
        f"理由: {mask_sensitive_ids(result.reason)}",
        f"スクリーンショット: {describe_kintai_screenshot(result.screenshot_path)}",
    ]
    if mode_line is not None:
        lines.insert(0, mode_line)
    await send_followup_with_channel_fallback(
        interaction=interaction,
        content="\n".join(lines),
        logger=logger,
        send_to_channel=_send_tagged_chunks_to_channel,
        tag=result_tag,
        ephemeral=False,
        fetch_channel=client.fetch_channel,
    )

command_handlers = SeikaCommandHandlers(
    SeikaCommandDeps(
        logger=logger,
        tree=tree,
        config=config,
        state=state,
        runtime_store=runtime_store,
        usage_tracker=usage_tracker,
        codex_exec_locks=codex_exec_locks,
        codex_handlers=codex_handlers,
        year_progress_service=year_progress_service,
        kintai_auto_run_service=kintai_auto_run_service,
        apple_music_presence_service=apple_music_presence_service,
        x_feed_service=x_feed_service,
        pixiv_feed_service=pixiv_feed_service,
        youtube_feed_service=youtube_feed_service,
        cover_feed_service=cover_feed_service,
        coveredge_feed_service=coveredge_feed_service,
        apple_newsroom_feed_service=apple_newsroom_feed_service,
        white_house_feed_service=white_house_feed_service,
        openai_release_feed_service=openai_release_feed_service,
        zzz_redemption_service=zzz_redemption_service,
        x_feed_lock_path=x_feed_lock_path,
        pixiv_feed_lock_path=pixiv_feed_lock_path,
        youtube_feed_lock_path=youtube_feed_lock_path,
        cover_feed_lock_path=cover_feed_lock_path,
        coveredge_feed_lock_path=coveredge_feed_lock_path,
        apple_newsroom_feed_lock_path=apple_newsroom_feed_lock_path,
        white_house_feed_lock_path=white_house_feed_lock_path,
        openai_release_feed_lock_path=openai_release_feed_lock_path,
        zzz_redemption_lock_path=zzz_redemption_lock_path,
        codex_worker_claim_failures=lambda: codex_worker_claim_failure_count,
        codex_worker_last_error=lambda: codex_worker_last_claim_error,
        seika_restart_notifier=seika_restart_notifier,
        seika_service_name=seika_service_name,
        seika_restart_delay_seconds=seika_restart_delay_seconds,
        ensure_operator=_ensure_operator,
        ensure_leader=_ensure_leader,
        read_runtime_git_state=_read_runtime_git_state,
        feature_state_text=_feature_state_text,
        feature_in_quiet_hours=_feature_in_quiet_hours,
        resolve_codex_output_mode=_resolve_codex_output_mode,
        record_audit=_record_audit,
        pause_feature=_pause_feature,
        resume_feature=_resume_feature,
        run_kintai_slash=_run_kintai_slash,
        split_discord_message=_split_discord_message,
    )
)
command_handlers.register()
pipeline.dm_codex_handler = codex_handlers.handle_dm_message
pipeline.mention_codex_handler = (
    codex_handlers.handle_mention_message if config.direct_mention_enabled else None
)


async def starter_loop() -> None:
    await client.wait_until_ready()
    while not client.is_closed():
        try:
            for channel_id in sorted(config.target_channel_ids):
                await pipeline.handle_starter_tick(channel_id)
        except Exception:
            logger.exception("[starter] loop error")
        await asyncio.sleep(max(10, config.starter_check_interval_seconds))


async def _reconcile_quiet_hours_services() -> None:
    if not state.feature_paused.get("x_feed", False):
        if _feature_in_quiet_hours("x_feed"):
            if x_feed_service.started:
                await x_feed_service.stop()
        elif config.x_feed_enabled and not x_feed_service.started:
            try:
                await x_feed_service.start()
            except Exception:
                logger.exception("[quiet_hours] failed to resume x_feed after quiet hours")

    if not state.feature_paused.get("zzz_redemption", False):
        if _feature_in_quiet_hours("zzz_redemption"):
            if zzz_redemption_service.started:
                await zzz_redemption_service.stop()
        elif config.zzz_redemption_enabled and not zzz_redemption_service.started:
            try:
                await zzz_redemption_service.start()
            except Exception:
                logger.exception("[quiet_hours] failed to resume zzz_redemption after quiet hours")


async def quiet_hours_loop() -> None:
    await client.wait_until_ready()
    while not client.is_closed():
        try:
            await _reconcile_quiet_hours_services()
        except Exception:
            logger.exception("[quiet_hours] loop error")
        await asyncio.sleep(30)


async def _start_leader_runtime() -> None:
    global codex_worker_task
    if should_start_codex_worker(
        leader=leader_controller.is_leader,
        worker_enabled=codex_worker_enabled,
    ) and (codex_worker_task is None or codex_worker_task.done()):
        codex_worker_task = asyncio.create_task(
            _codex_worker_loop(),
            name="seika-codex-worker",
        )

    await starter_feature.seed_last_human_activity()
    if state.starter_loop_task is None or state.starter_loop_task.done():
        state.starter_loop_task = asyncio.create_task(starter_loop(), name="seika-starter-loop")
    global quiet_hours_task
    if quiet_hours_task is None or quiet_hours_task.done():
        quiet_hours_task = asyncio.create_task(quiet_hours_loop(), name="seika-quiet-hours-loop")

    if state.feature_paused.get("year_progress", False):
        logger.info("[year_progress] startup skipped because paused")
    elif not year_progress_service.started:
        try:
            await year_progress_service.start()
        except Exception:
            logger.exception("[boot] year_progress startup failed; shutting down")
            await client.close()
            return

    await start_optional_service(
        feature_name="kintai_auto_run",
        paused=state.feature_paused.get("kintai_auto_run", False),
        pause_reason="paused",
        service=kintai_auto_run_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="apple_music_presence",
        paused=state.feature_paused.get("apple_music_presence", False),
        pause_reason="paused",
        service=apple_music_presence_service,
        logger=logger,
    )

    await start_optional_service(
        feature_name="x_feed",
        paused=_feature_effectively_paused("x_feed"),
        pause_reason="paused_or_quiet_hours",
        service=x_feed_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="pixiv_feed",
        paused=state.feature_paused.get("pixiv_feed", False),
        pause_reason="paused",
        service=pixiv_feed_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="youtube_feed",
        paused=state.feature_paused.get("youtube_feed", False),
        pause_reason="paused",
        service=youtube_feed_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="cover_feed",
        paused=state.feature_paused.get("cover_feed", False),
        pause_reason="paused",
        service=cover_feed_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="coveredge_feed",
        paused=state.feature_paused.get("coveredge_feed", False),
        pause_reason="paused",
        service=coveredge_feed_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="apple_newsroom_feed",
        paused=state.feature_paused.get("apple_newsroom_feed", False),
        pause_reason="paused",
        service=apple_newsroom_feed_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="white_house_feed",
        paused=state.feature_paused.get("white_house_feed", False),
        pause_reason="paused",
        service=white_house_feed_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="openai_release_feed",
        paused=state.feature_paused.get("openai_release_feed", False),
        pause_reason="paused",
        service=openai_release_feed_service,
        logger=logger,
    )
    await start_optional_service(
        feature_name="zzz_redemption",
        paused=_feature_effectively_paused("zzz_redemption"),
        pause_reason="paused_or_quiet_hours",
        service=zzz_redemption_service,
        logger=logger,
    )


async def _leader_probe_loop() -> None:
    await client.wait_until_ready()
    while not client.is_closed():
        if not leader_eligible:
            return
        if leader_controller.is_leader:
            await asyncio.sleep(leader_retry_seconds)
            continue
        promoted = False
        try:
            promoted = await leader_controller.promote_if_possible()
        except Exception:
            logger.exception("[leader] promotion probe failed")
        if promoted:
            global is_leader_instance
            is_leader_instance = True
            logger.info(
                "[leader] promotion succeeded path=%s role=%s",
                leader_lock_path,
                instance_role,
            )
            try:
                await codex_restart_notifier.notify_pending_restarts(
                    client=client,
                    logger=logger,
                    instance_role=instance_role,
                    is_leader=leader_controller.is_leader,
                )
            except Exception:
                logger.exception("[codex_restart] notify pending failed after promotion")
            try:
                await seika_restart_notifier.notify_pending(
                    client=client,
                    logger=logger,
                )
            except Exception:
                logger.exception("[restart] notify pending failed after promotion")
            await _start_leader_runtime()
            return
        await asyncio.sleep(leader_retry_seconds)


def _log_boot_configuration() -> None:
    logger.info(
        "[leader] role=%s eligible=%s leader_lock=%s leader_path=%s",
        instance_role,
        leader_eligible,
        is_leader_instance,
        leader_lock_path,
    )
    logger.info("[boot] logged in user=%s user_id=%s", client.user, client.user.id)
    logger.info(
        "[join] config guild=%s channels=%s automatic_limits=disabled",
        config.target_guild_id or "DISABLED",
        (
            sorted(config.target_channel_ids)
            if config.target_channel_ids
            else ("ALL_EXPLICIT" if config.allow_all_talk_channels else "DISABLED")
        ),
    )
    logger.info(
        (
            "[starter] config human_activity_suppression=disabled idle_start=%ss idle_max=%ss p_min=%s p_max=%s "
            "similarity=%s attempts=%s check=%ss"
        ),
        config.starter_idle_start_seconds,
        config.starter_idle_max_seconds,
        config.starter_probability_min,
        config.starter_probability_max,
        config.starter_similarity_threshold,
        config.starter_generation_attempts,
        config.starter_check_interval_seconds,
    )
    logger.info(
        "[year_progress] config enabled=%s channels=%s timezone=%s check=%ss state_path=%s",
        config.year_progress_enabled,
        sorted(config.year_progress_channel_ids) if config.year_progress_channel_ids else "ALL",
        config.year_progress_timezone,
        config.year_progress_check_interval_seconds,
        config.year_progress_state_path,
    )
    logger.info(
        "[kintai_auto_run] config enabled=%s tz=%s days=all window=%s-%s send_mail=%s state_path=%s plan_path=%s",
        config.kintai_auto_run_enabled,
        config.kintai_auto_run_timezone,
        config.kintai_auto_run_window_start,
        config.kintai_auto_run_window_end,
        config.kintai_auto_run_send_mail,
        config.kintai_auto_run_state_path,
        config.kintai_auto_run_plan_path,
    )
    logger.info("[command] operator_count=%s", len(config.operator_user_ids))
    logger.info(
        "[command] codex enabled=%s workspace=%s sandbox=%s timeout=%ss thread_state_path=%s",
        config.codex_exec_enabled,
        config.codex_exec_workspace,
        config.codex_exec_sandbox,
        config.codex_exec_timeout_seconds,
        config.codex_exec_thread_state_path,
    )


async def _notify_pending_restarts() -> None:
    if leader_controller.is_leader:
        try:
            await codex_restart_notifier.notify_pending_restarts(
                client=client,
                logger=logger,
                instance_role=instance_role,
                is_leader=leader_controller.is_leader,
            )
        except Exception:
            logger.exception("[codex_restart] notify pending failed")
        try:
            await seika_restart_notifier.notify_pending(
                client=client,
                logger=logger,
            )
        except Exception:
            logger.exception("[restart] notify pending failed")
        return
    logger.info("[codex_restart] skipped because standby instance")


async def _sync_commands_once() -> None:
    global commands_synced
    if commands_synced:
        return
    if config.target_guild_id:
        guild = discord.Object(id=config.target_guild_id)
        tree.copy_global_to(guild=guild)
        synced = await tree.sync(guild=guild)
        logger.info(
            "[command] synced guild_commands guild_id=%s count=%s",
            config.target_guild_id,
            len(synced),
        )
    else:
        synced = await tree.sync()
        logger.info("[command] synced global_commands count=%s", len(synced))
    commands_synced = True


async def _handle_standby_ready() -> None:
    global leader_probe_task
    if codex_worker_enabled:
        logger.info("[codex_worker] standby instance: worker startup skipped")
    logger.info(
        "[leader] standby instance: starter/year_progress/kintai_auto_run/apple_music_presence/x_feed/pixiv_feed/youtube_feed/cover_feed/coveredge_feed/apple_newsroom_feed/white_house_feed/openai_release_feed/zzz_redemption startup skipped"
    )
    if not leader_eligible:
        logger.info("[leader] promotion disabled for role=%s", instance_role)
        return
    if leader_probe_task is None or leader_probe_task.done():
        leader_probe_task = asyncio.create_task(
            _leader_probe_loop(),
            name="seika-leader-probe",
        )


@client.event
async def on_ready() -> None:
    _log_boot_configuration()
    await _notify_pending_restarts()
    await _sync_commands_once()
    if not leader_controller.is_leader:
        await _handle_standby_ready()
        return
    await _start_leader_runtime()


@client.event
async def on_message(message: discord.Message) -> None:
    if not leader_controller.is_leader:
        return
    await pipeline.handle_message(message)


async def _request_graceful_shutdown(signal_name: str) -> None:
    logger.warning("[shutdown] received %s; closing client for graceful drain", signal_name)
    if client.is_closed():
        return
    await client.close()


def _install_shutdown_signal_handlers() -> list[signal.Signals]:
    loop = asyncio.get_running_loop()
    installed: list[signal.Signals] = []

    def _schedule(signal_obj: signal.Signals) -> None:
        global shutdown_signal_task
        if shutdown_signal_task is not None and not shutdown_signal_task.done():
            return
        shutdown_signal_task = asyncio.create_task(
            _request_graceful_shutdown(signal_obj.name),
            name=f"seika-shutdown-{signal_obj.name.lower()}",
        )

    for signal_obj in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(signal_obj, _schedule, signal_obj)
        except (NotImplementedError, RuntimeError):
            continue
        installed.append(signal_obj)
    return installed


async def shutdown() -> None:
    global leader_probe_task, codex_worker_task, codex_worker_draining, quiet_hours_task, shutdown_signal_task
    task = state.starter_loop_task
    state.starter_loop_task = None
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    await year_progress_service.stop()
    await kintai_auto_run_service.stop()
    await apple_music_presence_service.stop()
    await x_feed_service.stop()
    await pixiv_feed_service.stop()
    await youtube_feed_service.stop()
    await cover_feed_service.stop()
    await coveredge_feed_service.stop()
    await apple_newsroom_feed_service.stop()
    await white_house_feed_service.stop()
    await openai_release_feed_service.stop()
    await zzz_redemption_service.stop()
    active_quiet_hours_task = quiet_hours_task
    quiet_hours_task = None
    if active_quiet_hours_task is not None:
        active_quiet_hours_task.cancel()
        try:
            await active_quiet_hours_task
        except asyncio.CancelledError:
            pass
    probe_task = leader_probe_task
    leader_probe_task = None
    if probe_task is not None:
        probe_task.cancel()
        try:
            await probe_task
        except asyncio.CancelledError:
            pass
    worker_task = codex_worker_task
    codex_worker_task = None
    if worker_task is not None:
        try:
            codex_worker_draining = True
            await asyncio.wait_for(worker_task, timeout=codex_worker_drain_timeout_seconds)
        except TimeoutError:
            logger.warning(
                "[codex_worker] drain timeout reached (%ss); cancelling task",
                codex_worker_drain_timeout_seconds,
            )
            worker_task.cancel()
            try:
                await worker_task
            except asyncio.CancelledError:
                pass
        except Exception:
            logger.exception("[codex_worker] drain failed; cancelling task")
            worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker_task
        finally:
            codex_worker_draining = False
    if leader_controller.is_leader:
        leader_controller.release()
    signal_task = shutdown_signal_task
    shutdown_signal_task = None
    if signal_task is not None:
        with contextlib.suppress(asyncio.CancelledError):
            await signal_task


async def main() -> None:
    global is_leader_instance
    installed_signal_handlers = _install_shutdown_signal_handlers()
    initial_leader = leader_eligible and leader_lock.acquire()
    leader_controller.set_initial_state(initial_leader)
    is_leader_instance = leader_controller.is_leader
    if leader_controller.is_leader:
        logger.info("[leader] acquired lock path=%s role=%s", leader_lock_path, instance_role)
    elif not leader_eligible:
        logger.warning(
            "[leader] disabled path=%s role=%s; running as standby",
            leader_lock_path,
            instance_role,
        )
    else:
        logger.warning(
            "[leader] lock unavailable path=%s role=%s; running as standby",
            leader_lock_path,
            instance_role,
        )
    try:
        await client.start(config.bot_token)
    finally:
        loop = asyncio.get_running_loop()
        for signal_obj in installed_signal_handlers:
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.remove_signal_handler(signal_obj)
        await shutdown()
        if not client.is_closed():
            await client.close()


if __name__ == "__main__":
    asyncio.run(main())
