import asyncio
import contextlib
import logging
import subprocess
from pathlib import Path
from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

import discord
from discord import app_commands
from openai import AsyncOpenAI

from codex_lock_manager import ThreadScopedLockManager
from codex_job_queue import CodexJob, CodexJobQueue
from codex_request import run_codex_request, validate_codex_prompt
from codex_mention import extract_mention_or_reply_codex_prompt
from codex_restart_notifier import CodexRestartNotifier
from seika_restart_notifier import SeikaRestartNotifier
from seika_restart_scheduler import schedule_service_restart
from codex_typing import maybe_typing
from kintai_automation import KintaiAutomationConfig, run_kintai_automation
from seika_doctor import generate_doctor_checks
from codex_exec import CodexExecConfig, reset_saved_thread_id, run_codex_exec
from seika_leader_controller import SeikaLeaderController
from seika_leader_lock import SeikaLeaderLock
from seika_leader_policy import normalize_instance_role, resolve_leader_eligibility
from seika_runtime_policy import (
    describe_quiet_hours,
    is_feature_in_quiet_hours,
    resolve_codex_output_mode,
    should_start_codex_worker,
)
from seika_runtime_store import SeikaRuntimeStore
from features.common import summarize_bot_behavior_metrics
from features.join_feature import JoinFeature
from features.link_translation_feature import LinkTranslationFeature
from features.starter_feature import StarterFeature
from message_pipeline import MessagePipeline
from interaction_response_utils import send_followup_with_channel_fallback
from seika_env import load_config
from seika_env import env_int
from seika_env import first_env
from seika_status import RuntimeGitState, build_behavior_metric_lines, build_status_lines
from seika_state import create_runtime_state
from sensitive_masking import mask_sensitive_ids
from usage_tracker import UsageTracker
from apple_newsroom_feed_service import AppleNewsroomFeedService
from white_house_feed_service import WhiteHouseFeedService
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

client_openai = AsyncOpenAI(
    api_key=config.openai_api_key,
    organization=config.openai_org_id or None,
)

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

join_feature = JoinFeature(
    config=config,
    state=state,
    usage_tracker=usage_tracker,
    openai_client=client_openai,
    discord_client=client,
)
starter_feature = StarterFeature(
    config=config,
    state=state,
    usage_tracker=usage_tracker,
    openai_client=client_openai,
    discord_client=client,
)
link_translation_feature = LinkTranslationFeature(state=state)
pipeline = MessagePipeline(
    config=config,
    state=state,
    join_feature=join_feature,
    starter_feature=starter_feature,
    link_translation_feature=link_translation_feature,
    feature_policy_resolver=lambda channel_id, feature: _channel_feature_enabled(
        channel_id, feature
    ),
)
x_feed_service = XFeedService(
    discord_client=client,
    enabled=config.x_feed_enabled,
    notify_allowed_resolver=lambda channel_id: _channel_feature_enabled(channel_id, "x_feed"),
)
pixiv_feed_service = PixivFeedService(discord_client=client, enabled=config.pixiv_feed_enabled)
youtube_feed_service = YouTubeFeedService(
    discord_client=client,
    enabled=config.youtube_feed_enabled,
)
apple_newsroom_feed_service = AppleNewsroomFeedService(
    discord_client=client,
    enabled=config.apple_newsroom_feed_enabled,
)
white_house_feed_service = WhiteHouseFeedService(
    discord_client=client,
    enabled=config.white_house_feed_enabled,
)
year_progress_service = YearProgressService(
    discord_client=client,
    enabled=config.year_progress_enabled,
    channel_ids=config.year_progress_channel_ids,
    timezone_name=config.year_progress_timezone,
    interval_seconds=config.year_progress_check_interval_seconds,
    state_path=config.year_progress_state_path,
)
codex_exec_config = CodexExecConfig(
    workspace=config.codex_exec_workspace,
    sandbox=config.codex_exec_sandbox,
    model=config.codex_exec_model,
    timeout_seconds=config.codex_exec_timeout_seconds,
    max_reply_chars=config.codex_exec_max_reply_chars,
    thread_state_path=config.codex_exec_thread_state_path,
)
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
codex_worker_task: asyncio.Task | None = None
codex_worker_id = f"{instance_role}-{uuid4().hex[:8]}"
codex_worker_draining = False
codex_worker_inflight_job_id: str | None = None
quiet_hours_task: asyncio.Task | None = None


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
    if feature == "x_feed":
        if x_feed_service.started and x_feed_service.consecutive_loop_failures() > 0:
            return "degraded"
        if not x_feed_service.started and x_feed_service.last_status_error():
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
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at <= 0:
            split_at = limit
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


async def _send_tagged_chunks_to_channel(channel: discord.abc.Messageable, tag: str, text: str) -> None:
    chunks = _split_discord_message(mask_sensitive_ids(text), config.codex_exec_max_reply_chars)
    for chunk in chunks:
        await channel.send(f"{tag} {chunk}")


async def _enqueue_codex_job(
    *,
    source: str,
    user_id: int,
    channel_id: int,
    prompt: str,
    thread_key: str,
    output_mode: str,
) -> str:
    return await asyncio.to_thread(
        codex_job_queue.enqueue,
        source=source,
        user_id=user_id,
        channel_id=channel_id,
        prompt=prompt,
        thread_key=thread_key,
        output_mode=output_mode,
    )


async def _process_captured_codex_job(job: CodexJob) -> None:
    channel = client.get_channel(job.channel_id)
    if channel is None:
        channel = await client.fetch_channel(job.channel_id)

    pending_plain_progress: str | None = None

    async def flush_plain_progress_if_needed(*, final_text: str | None = None) -> None:
        nonlocal pending_plain_progress
        if not pending_plain_progress:
            return

        pending = pending_plain_progress.strip()
        pending_plain_progress = None
        if not pending:
            return
        if final_text is not None and pending == final_text.strip():
            return
        await _send_tagged_chunks_to_channel(channel, "[途中経過]", pending)

    async def on_progress(agent_message: str) -> None:
        nonlocal pending_plain_progress
        if job.output_mode != "stream":
            return
        masked = mask_sensitive_ids(agent_message)
        if masked.startswith("[command] "):
            await flush_plain_progress_if_needed()
            await _send_tagged_chunks_to_channel(channel, "[コード実行]", masked[len("[command] ") :].strip())
            return
        if masked.startswith("[handoff] "):
            await flush_plain_progress_if_needed()
            await _send_tagged_chunks_to_channel(channel, "[途中経過]", masked[len("[handoff] ") :].strip())
            return
        if pending_plain_progress:
            await flush_plain_progress_if_needed()
        pending_plain_progress = masked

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
                logger.info(
                    "[codex_worker] killed job_id=%s thread_key=%s",
                    job.job_id,
                    mask_sensitive_ids(job.thread_key),
                )
                final_marked = await asyncio.to_thread(
                    codex_job_queue.try_mark_final_report_sent,
                    job_id=job.job_id,
                )
                if not final_marked:
                    return
                await flush_plain_progress_if_needed()
                await channel.send("[最終報告] codexジョブを強制終了しました。")
                return
    finally:
        await _codex_inflight_clear(thread_key=job.thread_key, task=codex_task)
    final_marked = await asyncio.to_thread(
        codex_job_queue.try_mark_final_report_sent,
        job_id=job.job_id,
    )
    if not final_marked:
        logger.info(
            "[codex_worker] skip duplicate final report job_id=%s attempts=%s",
            job.job_id,
            job.attempts,
        )
        return
    if result.ok:
        await flush_plain_progress_if_needed(final_text=mask_sensitive_ids(result.final_message))
        await _send_tagged_chunks_to_channel(channel, "[最終報告]", result.final_message)
        return
    await flush_plain_progress_if_needed()
    if result.timed_out:
        await channel.send(f"[最終報告] codexジョブがタイムアウトしました。run_id={result.run_id}")
        return
    await channel.send(f"[最終報告] codexジョブが失敗しました。run_id={result.run_id}")


async def _codex_worker_loop() -> None:
    global codex_worker_inflight_job_id
    await client.wait_until_ready()
    while not client.is_closed():
        if not codex_worker_enabled:
            await asyncio.sleep(codex_worker_poll_seconds)
            continue
        if codex_worker_draining and codex_worker_inflight_job_id is None:
            logger.info("[codex_worker] drain completed; stop polling")
            return
        job = await asyncio.to_thread(
            codex_job_queue.claim_next,
            worker_id=codex_worker_id,
            stale_after_seconds=codex_worker_stale_seconds,
        )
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
            keepalive_task = asyncio.create_task(
                _codex_worker_keepalive(job.job_id),
                name=f"seika-codex-keepalive-{job.job_id}",
            )
            try:
                await _process_captured_codex_job(job)
            finally:
                keepalive_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await keepalive_task
            await asyncio.to_thread(
                codex_job_queue.complete,
                job_id=job.job_id,
                worker_id=codex_worker_id,
            )
        except Exception as exc:
            logger.exception("[codex_worker] failed job_id=%s", job.job_id)
            await asyncio.to_thread(
                codex_job_queue.requeue,
                job_id=job.job_id,
                worker_id=codex_worker_id,
                error_text=str(exc),
            )
            await asyncio.sleep(codex_worker_poll_seconds)
        finally:
            if codex_worker_inflight_job_id == job.job_id:
                codex_worker_inflight_job_id = None


async def _codex_worker_keepalive(job_id: str) -> None:
    while True:
        await asyncio.sleep(max(5, codex_worker_poll_seconds))
        await asyncio.to_thread(
            codex_job_queue.touch_running,
            job_id=job_id,
            worker_id=codex_worker_id,
        )


async def _handle_dm_codex_message(message: discord.Message) -> None:
    if not _is_operator(message.author.id):
        logger.warning("[dm_codex] denied user_id=%s", message.author.id)
        await message.channel.send("このDMでのcodex実行は運用者ユーザーのみ利用できます。")
        return

    if not config.codex_exec_enabled:
        await message.channel.send("codex実行は無効化されています。")
        return

    prompt, error = validate_codex_prompt(
        prompt_raw=message.content,
        max_prompt_chars=config.codex_exec_max_prompt_chars,
        empty_message="指示が空です。Codexへ渡す内容をテキストで送ってください。",
    )
    if error:
        await message.channel.send(error)
        return

    thread_key = f"user:{message.author.id}"
    if codex_worker_enabled:
        await _enqueue_codex_job(
            source="dm_codex",
            user_id=message.author.id,
            channel_id=message.channel.id,
            prompt=prompt or "",
            thread_key=thread_key,
            output_mode=_resolve_codex_output_mode(channel_id=None, override_mode=None),
        )
        return

    async def on_started(request_id: str) -> None:
        await codex_restart_notifier.mark_started(
            request_id=request_id,
            source="dm_codex",
            user_id=message.author.id,
            destination="dm",
        )

    async def on_finished(request_id: str) -> None:
        await codex_restart_notifier.mark_finished(request_id)

    codex_task = asyncio.create_task(
        run_codex_request(
            log_key="dm_codex",
            user_id=message.author.id,
            prompt=prompt or "",
            thread_key=thread_key,
            lock_busy_message="このDMでは現在codexジョブを実行中です。完了後に再実行してください。",
            send_text=message.channel.send,
            split_message=_split_discord_message,
            max_reply_chars=config.codex_exec_max_reply_chars,
            output_mode=_resolve_codex_output_mode(channel_id=None, override_mode=None),
            lock_try_acquire=codex_exec_locks.try_acquire,
            lock_release=codex_exec_locks.release,
            exec_config=codex_exec_config,
            logger=logger,
            typing_cm=message.channel.typing(),
            on_started=on_started,
            on_finished=on_finished,
        ),
        name=f"seika-codex-dm-{message.author.id}",
    )
    await _codex_inflight_set(thread_key=thread_key, task=codex_task, source="dm", job_id=None)
    try:
        await codex_task
    finally:
        await _codex_inflight_clear(thread_key=thread_key, task=codex_task)


async def _extract_mention_codex_prompt(message: discord.Message) -> str | None:
    if client.user is None:
        return None

    is_reply_to_bot = False
    reference = getattr(message, "reference", None)
    resolved = getattr(reference, "resolved", None)
    if resolved is not None:
        author = getattr(resolved, "author", None)
        resolved_author_id = getattr(author, "id", None)
        is_reply_to_bot = resolved_author_id == client.user.id
    elif reference is not None:
        referenced_message_id = getattr(reference, "message_id", None)
        if referenced_message_id and hasattr(message.channel, "fetch_message"):
            try:
                referenced_message = await message.channel.fetch_message(referenced_message_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                referenced_message = None
            if referenced_message is not None and referenced_message.author is not None:
                is_reply_to_bot = referenced_message.author.id == client.user.id

    return extract_mention_or_reply_codex_prompt(
        message.content or "",
        client.user.id,
        is_reply_to_bot=is_reply_to_bot,
    )


async def _handle_mention_codex_message(message: discord.Message) -> bool:
    prompt = await _extract_mention_codex_prompt(message)
    if prompt is None:
        return False

    if not _is_operator(message.author.id):
        logger.info("[mention] non_operator_natural_reply user_id=%s", message.author.id)
        handled = await join_feature.handle_direct_mention_reply(
            message,
            prompt_text=prompt or "",
        )
        if not handled:
            await message.channel.send("ごめん、今ちょっと反応できないかも。また少ししてから話しかけて。")
        return True

    if not config.codex_exec_enabled:
        await message.channel.send("codex実行は無効化されています。")
        return True

    validated_prompt, error = validate_codex_prompt(
        prompt_raw=prompt,
        max_prompt_chars=config.codex_exec_max_prompt_chars,
        empty_message="prompt が空です。",
    )
    if error:
        await message.channel.send(error)
        return True

    thread_key = _resolve_codex_thread_key(
        channel_id=getattr(message.channel, "id", None),
        user_id=getattr(message.author, "id", None),
    )

    if codex_worker_enabled:
        await _enqueue_codex_job(
            source="mention",
            user_id=message.author.id,
            channel_id=message.channel.id,
            prompt=validated_prompt or "",
            thread_key=thread_key,
            output_mode=_resolve_codex_output_mode(
                channel_id=getattr(message.channel, "id", None),
                override_mode=None,
            ),
        )
        return True

    async def on_started(request_id: str) -> None:
        await codex_restart_notifier.mark_started(
            request_id=request_id,
            source="mention",
            user_id=message.author.id,
            destination="channel",
            channel_id=getattr(message.channel, "id", None),
        )

    async def on_finished(request_id: str) -> None:
        await codex_restart_notifier.mark_finished(request_id)

    codex_task = asyncio.create_task(
        run_codex_request(
            log_key="mention",
            user_id=message.author.id,
            prompt=validated_prompt or "",
            thread_key=thread_key,
            lock_busy_message="このチャンネルでは現在codexジョブを実行中です。完了後に再実行してください。",
            send_text=message.channel.send,
            split_message=_split_discord_message,
            max_reply_chars=config.codex_exec_max_reply_chars,
            output_mode=_resolve_codex_output_mode(
                channel_id=getattr(message.channel, "id", None),
                override_mode=None,
            ),
            lock_try_acquire=codex_exec_locks.try_acquire,
            lock_release=codex_exec_locks.release,
            exec_config=codex_exec_config,
            logger=logger,
            typing_cm=message.channel.typing(),
            on_started=on_started,
            on_finished=on_finished,
        ),
        name=f"seika-codex-mention-{thread_key or 'unknown'}",
    )
    if thread_key:
        await _codex_inflight_set(thread_key=thread_key, task=codex_task, source="mention", job_id=None)
    try:
        await codex_task
    finally:
        if thread_key:
            await _codex_inflight_clear(thread_key=thread_key, task=codex_task)
    return True


async def _pause_feature(feature: str) -> None:
    state.feature_paused[feature] = True
    runtime_store.set_feature_paused(feature, True)
    if feature == "year_progress":
        await year_progress_service.stop()
    if feature == "x_feed":
        await x_feed_service.stop()
    if feature == "pixiv_feed":
        await pixiv_feed_service.stop()
    if feature == "youtube_feed":
        await youtube_feed_service.stop()
    if feature == "apple_newsroom_feed":
        await apple_newsroom_feed_service.stop()
    if feature == "white_house_feed":
        await white_house_feed_service.stop()


async def _resume_feature(feature: str) -> None:
    state.feature_paused[feature] = False
    runtime_store.set_feature_paused(feature, False)
    if _feature_in_quiet_hours(feature):
        return
    if feature == "year_progress":
        await year_progress_service.start()
    if feature == "x_feed":
        await x_feed_service.start()
    if feature == "pixiv_feed":
        await pixiv_feed_service.start()
    if feature == "youtube_feed":
        await youtube_feed_service.start()
    if feature == "apple_newsroom_feed":
        await apple_newsroom_feed_service.start()
    if feature == "white_house_feed":
        await white_house_feed_service.start()


seika_group = app_commands.Group(name="seika", description="seika operational commands")


@seika_group.command(name="status", description="seikaの稼働状態を表示")
@app_commands.describe(verbose="詳細表示を有効にする")
async def seika_status(interaction: discord.Interaction, verbose: bool = False) -> None:
    if not await _ensure_operator(interaction):
        return

    runtime_git_state = _read_runtime_git_state()
    active_quiet_hours_features = tuple(
        feature
        for feature in ("join", "starter", "x_feed")
        if _feature_in_quiet_hours(feature)
    )
    status_lines = build_status_lines(
        join_state=_feature_state_text("join"),
        starter_state=_feature_state_text("starter"),
        year_progress_state=_feature_state_text("year_progress"),
        year_progress_started=year_progress_service.started,
        year_progress_enabled=config.year_progress_enabled,
        year_progress_timezone=config.year_progress_timezone,
        year_progress_check_interval_seconds=config.year_progress_check_interval_seconds,
        pause_state_restored=runtime_store.pause_state_restored,
        pause_state_warning=runtime_store.warning,
        quiet_hours_timezone=config.quiet_hours_timezone,
        quiet_hours_description=describe_quiet_hours(config.quiet_hours_rules),
        active_quiet_hours_features=active_quiet_hours_features,
        x_feed_state=_feature_state_text("x_feed"),
        x_feed_started=x_feed_service.started,
        x_feed_enabled=config.x_feed_enabled,
        x_feed_failure_count=x_feed_service.loop_failure_count(),
        x_feed_consecutive_failures=x_feed_service.consecutive_loop_failures(),
        x_feed_last_error=x_feed_service.last_status_error(),
        pixiv_feed_state=_feature_state_text("pixiv_feed"),
        pixiv_feed_started=pixiv_feed_service.started,
        pixiv_feed_enabled=config.pixiv_feed_enabled,
        youtube_feed_state=_feature_state_text("youtube_feed"),
        youtube_feed_started=youtube_feed_service.started,
        youtube_feed_enabled=config.youtube_feed_enabled,
        apple_newsroom_feed_state=_feature_state_text("apple_newsroom_feed"),
        apple_newsroom_feed_started=apple_newsroom_feed_service.started,
        apple_newsroom_feed_enabled=config.apple_newsroom_feed_enabled,
        white_house_feed_state=_feature_state_text("white_house_feed"),
        white_house_feed_started=white_house_feed_service.started,
        white_house_feed_enabled=config.white_house_feed_enabled,
        tokens_today=usage_tracker.tokens_used_today(),
        token_budget=config.join_daily_token_budget,
        operator_user_ids=config.operator_user_ids,
        target_channel_ids=config.target_channel_ids,
        codex_enabled=config.codex_exec_enabled,
        codex_public=config.codex_exec_public,
        codex_sandbox=config.codex_exec_sandbox,
        codex_timeout_seconds=config.codex_exec_timeout_seconds,
        codex_output_mode=config.codex_exec_output_mode,
        codex_locked_keys=await codex_exec_locks.locked_key_count(),
        policy_channel_count=runtime_store.policy_channel_count(),
        runtime_git_state=runtime_git_state,
        starter_check_interval_seconds=config.starter_check_interval_seconds,
        x_feed_lock_path=x_feed_lock_path,
        pixiv_feed_lock_path=pixiv_feed_lock_path,
        youtube_feed_lock_path=youtube_feed_lock_path,
        apple_newsroom_feed_lock_path=apple_newsroom_feed_lock_path,
        white_house_feed_lock_path=white_house_feed_lock_path,
        verbose=verbose,
    )
    behavior_metrics = summarize_bot_behavior_metrics(
        state=state,
        channel_ids=config.target_channel_ids,
    )
    status_lines.extend(build_behavior_metric_lines(behavior_metrics, verbose=verbose))
    await interaction.response.send_message("\n".join(status_lines), ephemeral=False)


@seika_group.command(name="usage", description="token使用量の推移を表示")
async def seika_usage(interaction: discord.Interaction) -> None:
    if not await _ensure_operator(interaction):
        return

    summary_7d = usage_tracker.summarize_window(7)
    summary_30d = usage_tracker.summarize_window(30)
    budget = max(1, config.join_daily_token_budget)
    avg7_ratio = summary_7d.average_tokens_per_day / budget
    avg30_ratio = summary_30d.average_tokens_per_day / budget

    if avg7_ratio >= 1.0:
        forecast = "直近7日平均では日次予算を超過しています。"
    elif avg7_ratio >= 0.8:
        forecast = "直近7日平均では日次予算の80%以上で推移しています。"
    elif avg30_ratio >= 0.8:
        forecast = "30日平均では高めです。直近の増加傾向に注意してください。"
    else:
        forecast = "現状ペースでは日次予算に余裕があります。"

    lines = [
        (
            "usage_7d: "
            f"total_tokens={summary_7d.total_tokens} total_calls={summary_7d.total_calls} "
            f"avg_tokens_per_day={summary_7d.average_tokens_per_day:.1f} "
            f"active_days={summary_7d.active_days}/{summary_7d.days}"
        ),
        (
            "usage_30d: "
            f"total_tokens={summary_30d.total_tokens} total_calls={summary_30d.total_calls} "
            f"avg_tokens_per_day={summary_30d.average_tokens_per_day:.1f} "
            f"active_days={summary_30d.active_days}/{summary_30d.days}"
        ),
        (
            "usage_budget: "
            f"daily_budget={budget} avg7_ratio={avg7_ratio * 100:.0f}% "
            f"avg30_ratio={avg30_ratio * 100:.0f}% forecast={forecast}"
        ),
    ]
    _record_audit(
        user_id=interaction.user.id,
        command="/seika usage",
        result="ok",
        detail=f"avg7={summary_7d.average_tokens_per_day:.1f} avg30={summary_30d.average_tokens_per_day:.1f}",
    )
    await interaction.response.send_message("\n".join(lines), ephemeral=False)


@seika_group.command(name="audit", description="運用コマンドの監査ログを表示")
@app_commands.describe(limit="表示件数（1-20）")
async def seika_audit(interaction: discord.Interaction, limit: int = 10) -> None:
    if not await _ensure_operator(interaction):
        return

    safe_limit = max(1, min(20, limit))
    entries = runtime_store.recent_audit_entries(safe_limit)
    if not entries:
        await interaction.response.send_message("audit log はまだありません。", ephemeral=False)
        return
    lines = [
        (
            f"audit: ts={entry.timestamp} user={entry.user_id} "
            f"command={entry.command} result={entry.result} detail={entry.detail or '-'}"
        )
        for entry in entries
    ]
    _record_audit(
        user_id=interaction.user.id,
        command="/seika audit",
        result="ok",
        detail=f"limit={safe_limit}",
    )
    await interaction.response.send_message("\n".join(lines), ephemeral=False)


FeatureName = Literal[
    "join",
    "starter",
    "year_progress",
    "x_feed",
    "pixiv_feed",
    "youtube_feed",
    "apple_newsroom_feed",
    "white_house_feed",
]

PolicyFeatureName = Literal[
    "join",
    "starter",
    "link_translation",
    "x_feed",
    "codex_output_mode",
]

policy_group = app_commands.Group(name="policy", description="チャンネル単位の機能ポリシー")


def _resolve_policy_channel_id(interaction: discord.Interaction, channel_id: int | None) -> int | None:
    if channel_id is not None:
        return channel_id
    if interaction.channel_id is not None:
        return interaction.channel_id
    return None


def _build_policy_lines(channel_id: int) -> list[str]:
    policy = runtime_store.get_channel_policy(channel_id)
    lines = [f"policy: channel={channel_id}"]
    for feature in ("join", "starter", "link_translation", "x_feed"):
        value = policy.get(feature)
        text = "inherit" if not isinstance(value, bool) else ("enabled" if value else "disabled")
        lines.append(f"policy_feature: {feature}={text}")
    mode = runtime_store.codex_output_mode(channel_id) or "inherit"
    effective_mode = _resolve_codex_output_mode(channel_id=channel_id, override_mode=None)
    lines.append(f"policy_codex_output_mode: stored={mode} effective={effective_mode}")
    return lines


@policy_group.command(name="show", description="チャンネルポリシーを表示")
@app_commands.describe(channel_id="対象チャンネルID（省略時は現在のチャンネル）")
async def seika_policy_show(interaction: discord.Interaction, channel_id: int | None = None) -> None:
    if not await _ensure_operator(interaction):
        return
    resolved_channel_id = _resolve_policy_channel_id(interaction, channel_id)
    if resolved_channel_id is None:
        await interaction.response.send_message("channel_id を特定できませんでした。", ephemeral=False)
        return
    _record_audit(
        user_id=interaction.user.id,
        command="/seika policy show",
        result="ok",
        detail=f"channel={resolved_channel_id}",
    )
    await interaction.response.send_message(
        "\n".join(_build_policy_lines(resolved_channel_id)),
        ephemeral=False,
    )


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
    enabled: bool | None = None,
    mode: Literal["stream", "final-only"] | None = None,
    channel_id: int | None = None,
) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return
    resolved_channel_id = _resolve_policy_channel_id(interaction, channel_id)
    if resolved_channel_id is None:
        await interaction.response.send_message("channel_id を特定できませんでした。", ephemeral=False)
        return
    if feature == "codex_output_mode":
        if mode is None:
            await interaction.response.send_message("mode を指定してください。", ephemeral=False)
            return
        runtime_store.set_channel_policy(
            channel_id=resolved_channel_id,
            feature=feature,
            codex_output_mode=mode,
        )
        detail = f"channel={resolved_channel_id} feature={feature} mode={mode}"
    else:
        if enabled is None:
            await interaction.response.send_message("enabled を指定してください。", ephemeral=False)
            return
        runtime_store.set_channel_policy(
            channel_id=resolved_channel_id,
            feature=feature,
            enabled=enabled,
        )
        detail = f"channel={resolved_channel_id} feature={feature} enabled={enabled}"
    _record_audit(
        user_id=interaction.user.id,
        command="/seika policy set",
        result="ok",
        detail=detail,
    )
    await interaction.response.send_message(
        "\n".join(_build_policy_lines(resolved_channel_id)),
        ephemeral=False,
    )


@policy_group.command(name="clear", description="チャンネルポリシーを解除")
@app_commands.describe(
    feature="解除対象（省略時はチャンネル全体）",
    channel_id="対象チャンネルID（省略時は現在のチャンネル）",
)
async def seika_policy_clear(
    interaction: discord.Interaction,
    feature: PolicyFeatureName | None = None,
    channel_id: int | None = None,
) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return
    resolved_channel_id = _resolve_policy_channel_id(interaction, channel_id)
    if resolved_channel_id is None:
        await interaction.response.send_message("channel_id を特定できませんでした。", ephemeral=False)
        return
    runtime_store.clear_channel_policy(channel_id=resolved_channel_id, feature=feature)
    _record_audit(
        user_id=interaction.user.id,
        command="/seika policy clear",
        result="ok",
        detail=f"channel={resolved_channel_id} feature={feature or 'all'}",
    )
    await interaction.response.send_message(
        "\n".join(_build_policy_lines(resolved_channel_id)),
        ephemeral=False,
    )


@seika_group.command(name="pause", description="機能を一時停止")
@app_commands.describe(feature="停止する機能")
async def seika_pause(interaction: discord.Interaction, feature: FeatureName) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return

    await interaction.response.defer(ephemeral=False, thinking=True)
    if state.feature_paused.get(feature, False):
        await interaction.followup.send(f"{feature} は既に停止中です。", ephemeral=False)
        return

    await _pause_feature(feature)
    logger.info("[command] paused feature=%s user_id=%s", feature, interaction.user.id)
    _record_audit(
        user_id=interaction.user.id,
        command="/seika pause",
        result="ok",
        detail=f"feature={feature}",
    )
    await interaction.followup.send(f"{feature} を停止しました。", ephemeral=False)


@seika_group.command(name="resume", description="機能を再開")
@app_commands.describe(feature="再開する機能")
async def seika_resume(interaction: discord.Interaction, feature: FeatureName) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return

    await interaction.response.defer(ephemeral=False, thinking=True)
    retry_failed_x_feed = (
        feature == "x_feed"
        and not state.feature_paused.get(feature, False)
        and not x_feed_service.started
        and bool(x_feed_service.last_status_error())
    )
    if not state.feature_paused.get(feature, False) and not retry_failed_x_feed:
        await interaction.followup.send(f"{feature} は既に稼働中です。", ephemeral=False)
        return

    try:
        await _resume_feature(feature)
    except Exception:
        state.feature_paused[feature] = True
        logger.exception("[command] resume failed feature=%s user_id=%s", feature, interaction.user.id)
        await interaction.followup.send(
            f"{feature} の再開に失敗しました。ログを確認してください。",
            ephemeral=False,
        )
        return

    logger.info("[command] resumed feature=%s user_id=%s", feature, interaction.user.id)
    _record_audit(
        user_id=interaction.user.id,
        command="/seika resume",
        result="ok",
        detail=f"feature={feature} state={_feature_state_text(feature)}",
    )
    if _feature_in_quiet_hours(feature):
        await interaction.followup.send(
            f"{feature} の手動pauseは解除しました。quiet hours 中のため、時間帯が明けるまで自動再開を待ちます。",
            ephemeral=False,
        )
        return
    if retry_failed_x_feed:
        await interaction.followup.send(f"{feature} の起動を再試行しました。", ephemeral=False)
        return
    await interaction.followup.send(f"{feature} を再開しました。", ephemeral=False)


@seika_group.command(name="codex", description="Codexを実行（チャンネル文脈を継続）")
@app_commands.describe(prompt="Codexへ渡す指示", mode="出力モード（省略時は既定値）")
async def seika_codex(
    interaction: discord.Interaction,
    prompt: str,
    mode: Literal["stream", "final-only"] | None = None,
) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return

    # Make command output visible to others in the channel.
    ephemeral = False

    if not config.codex_exec_enabled:
        await interaction.response.send_message(
            "codex実行は無効化されています。",
            ephemeral=ephemeral,
        )
        return

    validated_prompt, error = validate_codex_prompt(
        prompt_raw=prompt,
        max_prompt_chars=config.codex_exec_max_prompt_chars,
        empty_message="prompt が空です。",
    )
    if error:
        await interaction.response.send_message(
            error,
            ephemeral=ephemeral,
        )
        return

    thread_key = _resolve_codex_thread_key(
        channel_id=interaction.channel_id,
        user_id=getattr(interaction.user, "id", None),
    )

    destination = "channel"
    channel_id = interaction.channel_id
    if ephemeral or not channel_id:
        destination = "dm"
        channel_id = None
    output_mode = _resolve_codex_output_mode(
        channel_id=interaction.channel_id,
        override_mode=mode,
    )

    async def on_started(request_id: str) -> None:
        await codex_restart_notifier.mark_started(
            request_id=request_id,
            source="command",
            user_id=interaction.user.id,
            destination=destination,
            channel_id=channel_id,
        )

    async def on_finished(request_id: str) -> None:
        await codex_restart_notifier.mark_finished(request_id)

    await interaction.response.defer(ephemeral=ephemeral, thinking=True)
    _record_audit(
        user_id=interaction.user.id,
        command="/seika codex",
        result="accepted",
        detail=f"thread_key={thread_key} output_mode={output_mode}",
    )
    codex_task = asyncio.create_task(
        run_codex_request(
            log_key="command",
            user_id=interaction.user.id,
            prompt=validated_prompt or "",
            thread_key=thread_key,
            lock_busy_message="このチャンネルでは現在codexジョブを実行中です。完了後に再実行してください。",
            send_text=lambda text: interaction.followup.send(text, ephemeral=ephemeral),
            split_message=_split_discord_message,
            max_reply_chars=config.codex_exec_max_reply_chars,
            output_mode=output_mode,
            lock_try_acquire=codex_exec_locks.try_acquire,
            lock_release=codex_exec_locks.release,
            exec_config=codex_exec_config,
            logger=logger,
            on_started=on_started,
            on_finished=on_finished,
        ),
        name=f"seika-codex-command-{thread_key or 'unknown'}",
    )
    if thread_key:
        await _codex_inflight_set(thread_key=thread_key, task=codex_task, source="command", job_id=None)
    try:
        await codex_task
    finally:
        if thread_key:
            await _codex_inflight_clear(thread_key=thread_key, task=codex_task)


@seika_group.command(name="codex_reset", description="このチャンネルのCodex文脈を初期化")
async def seika_codex_reset(interaction: discord.Interaction) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return

    ephemeral = False
    thread_key = _resolve_codex_thread_key(
        channel_id=interaction.channel_id,
        user_id=getattr(interaction.user, "id", None),
    )
    channel_id = interaction.channel_id

    if not thread_key:
        await interaction.response.send_message(
            "thread_key を特定できませんでした。",
            ephemeral=ephemeral,
        )
        return

    logger.info(
        "[command] codex_reset requested user_id=%s channel_id=%s thread_key=%s",
        interaction.user.id,
        channel_id,
        mask_sensitive_ids(thread_key),
    )
    await interaction.response.send_message(
        "このチャンネルのCodex文脈を初期化します。実行状況を確認しています。",
        ephemeral=ephemeral,
    )

    inflight = await _codex_inflight_get(thread_key=thread_key)
    if inflight is not None and not inflight.task.done():
        logger.info(
            "[command] codex_reset blocked_inflight user_id=%s channel_id=%s thread_key=%s source=%s job_id=%s",
            interaction.user.id,
            channel_id,
            mask_sensitive_ids(thread_key),
            inflight.source,
            inflight.job_id,
        )
        await interaction.followup.send(
            "このチャンネルでは現在codexジョブを実行中です。完了を待つか `/seika codex_kill` を使ってください。",
            ephemeral=ephemeral,
        )
        return

    queued_count = await asyncio.to_thread(
        codex_job_queue.count_queued_by_thread_key,
        thread_key=thread_key,
    )
    if queued_count > 0:
        logger.info(
            "[command] codex_reset blocked_queued user_id=%s channel_id=%s thread_key=%s queued=%s",
            interaction.user.id,
            channel_id,
            mask_sensitive_ids(thread_key),
            queued_count,
        )
        await interaction.followup.send(
            "このチャンネルには未実行のcodexジョブが残っています。先に処理するか `/seika codex_kill` で整理してください。",
            ephemeral=ephemeral,
        )
        return

    removed_thread_id = await asyncio.to_thread(
        reset_saved_thread_id,
        thread_state_path=codex_exec_config.thread_state_path,
        thread_key=thread_key,
    )
    logger.info(
        "[command] codex_reset completed user_id=%s channel_id=%s thread_key=%s had_thread=%s",
        interaction.user.id,
        channel_id,
        mask_sensitive_ids(thread_key),
        bool(removed_thread_id),
    )
    _record_audit(
        user_id=interaction.user.id,
        command="/seika codex_reset",
        result="ok",
        detail=f"thread_key={thread_key} removed={bool(removed_thread_id)}",
    )
    if removed_thread_id:
        await interaction.followup.send(
            "このチャンネルのCodex文脈を初期化しました。次回の `/seika codex` と `@seika` は新規threadで開始されます。",
            ephemeral=ephemeral,
        )
        return

    await interaction.followup.send(
        "このチャンネルに保存済みのCodex文脈はありませんでした。次回の `/seika codex` と `@seika` は現在の保存状態に従って実行されます。",
        ephemeral=ephemeral,
    )


@seika_group.command(name="codex_kill", description="このチャンネルのcodexジョブを強制終了")
async def seika_codex_kill(interaction: discord.Interaction) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return

    ephemeral = False
    thread_key = _resolve_codex_thread_key(
        channel_id=interaction.channel_id,
        user_id=getattr(interaction.user, "id", None),
    )

    await interaction.response.defer(ephemeral=ephemeral, thinking=True)
    if not thread_key:
        await interaction.followup.send("thread_key を特定できませんでした。", ephemeral=ephemeral)
        return

    inflight = await _codex_inflight_get(thread_key=thread_key)
    cancelled = False
    inflight_source = ""
    inflight_job_id: str | None = None
    if inflight is not None and not inflight.task.done():
        inflight.task.cancel()
        cancelled = True
        inflight_source = inflight.source
        inflight_job_id = inflight.job_id
        with contextlib.suppress(asyncio.CancelledError, asyncio.TimeoutError, Exception):
            await asyncio.wait_for(inflight.task, timeout=5.0)

    purged = await asyncio.to_thread(
        codex_job_queue.purge_queued_by_thread_key,
        thread_key=thread_key,
    )

    details = []
    if cancelled:
        details.append(f"inflight=cancelled(source={inflight_source}{', job_id=' + inflight_job_id if inflight_job_id else ''})")
    else:
        details.append("inflight=none")
    details.append(f"queued_purged={purged}")
    await interaction.followup.send(
        "codexジョブの強制終了を要求しました。\n" + "\n".join(details),
        ephemeral=ephemeral,
    )
    _record_audit(
        user_id=interaction.user.id,
        command="/seika codex_kill",
        result="ok",
        detail=f"thread_key={thread_key} cancelled={cancelled} purged={purged}",
    )


@seika_group.command(name="doctor", description="設定・依存関係を自己診断")
async def seika_doctor(interaction: discord.Interaction) -> None:
    if not await _ensure_operator(interaction):
        return

    await interaction.response.defer(ephemeral=False, thinking=True)
    checks = await asyncio.to_thread(
        generate_doctor_checks,
        config,
        x_feed_started=x_feed_service.started,
        state=state,
    )
    error_count = sum(1 for check in checks if check.level == "ERROR")
    warn_count = sum(1 for check in checks if check.level == "WARN")
    ok_count = sum(1 for check in checks if check.level == "OK")

    lines = [
        f"[{check.level}] {check.name}: {mask_sensitive_ids(check.detail)}"
        for check in checks
    ]
    lines.append(f"summary: OK={ok_count} WARN={warn_count} ERROR={error_count}")

    message = "\n".join(lines)
    chunks = _split_discord_message(message, 1800)
    _record_audit(
        user_id=interaction.user.id,
        command="/seika doctor",
        result="ok",
        detail=f"ok={ok_count} warn={warn_count} error={error_count}",
    )
    for chunk in chunks:
        await interaction.followup.send(chunk, ephemeral=False)


@seika_group.command(name="restart", description="seikaを安全に再起動")
async def seika_restart(interaction: discord.Interaction) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return

    await interaction.response.defer(ephemeral=False, thinking=True)
    request_id = uuid4().hex[:12]
    destination = "channel" if interaction.channel_id else "dm"
    channel_id = interaction.channel_id if destination == "channel" else None

    await seika_restart_notifier.mark_scheduled(
        request_id=request_id,
        destination=destination,
        user_id=interaction.user.id,
        channel_id=channel_id,
    )
    try:
        ok, detail = await schedule_service_restart(
            service_name=seika_service_name,
            delay_seconds=seika_restart_delay_seconds,
        )
    except Exception as exc:
        await seika_restart_notifier.mark_finished(request_id)
        logger.exception(
            "[restart] schedule raised request_id=%s service=%s",
            request_id,
            seika_service_name,
        )
        await interaction.followup.send(
            f"再起動予約に失敗しました。詳細: {mask_sensitive_ids(str(exc))}",
            ephemeral=False,
        )
        return
    if not ok:
        await seika_restart_notifier.mark_finished(request_id)
        logger.error(
            "[restart] schedule failed request_id=%s service=%s detail=%s",
            request_id,
            seika_service_name,
            mask_sensitive_ids(detail),
        )
        await interaction.followup.send(
            "再起動予約に失敗しました。運用ログを確認してください。",
            ephemeral=False,
        )
        return

    logger.info(
        "[restart] scheduled request_id=%s service=%s delay=%ss unit=%s user_id=%s",
        request_id,
        seika_service_name,
        seika_restart_delay_seconds,
        detail,
        interaction.user.id,
    )
    _record_audit(
        user_id=interaction.user.id,
        command="/seika restart",
        result="ok",
        detail=f"delay={seika_restart_delay_seconds}s unit={detail}",
    )
    await interaction.followup.send(
        seika_restart_notifier.build_scheduled_message(
            delay_seconds=seika_restart_delay_seconds
        ),
        ephemeral=False,
    )


async def _run_kintai_slash(
    interaction: discord.Interaction,
    *,
    request_send_mail: bool,
    source: str,
    result_tag: str,
) -> None:
    if not await _ensure_operator(interaction):
        return
    if not await _ensure_leader(interaction):
        return

    await interaction.response.defer(ephemeral=False, thinking=True)
    corp_id = first_env("KINTAI_CORP_ID", "SEIKA_KINTAI_CORP_ID", default="").strip()
    user_id = first_env("KINTAI_USER_ID", "SEIKA_KINTAI_USER_ID", default="").strip()
    password = first_env("KINTAI_PASSWORD", "SEIKA_KINTAI_PASSWORD", default="")
    if not corp_id or not user_id or not password:
        await interaction.followup.send(
            "勤怠コマンドは未設定です。`KINTAI_CORP_ID`/`KINTAI_USER_ID`/`KINTAI_PASSWORD` を設定してください。",
            ephemeral=False,
        )
        return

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
    final_mail_send_enabled = True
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
    cfg = KintaiAutomationConfig(
        login_url=first_env(
            "KINTAI_LOGIN_URL",
            "SEIKA_KINTAI_LOGIN_URL",
            default="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
        ),
        corp_id=corp_id,
        user_id=user_id,
        password=password,
        headless=headless,
        slow_mo_ms=slow_mo_ms,
        navigation_timeout_seconds=nav_timeout,
        artifacts_dir=first_env("KINTAI_ARTIFACTS_DIR", "SEIKA_KINTAI_ARTIFACTS_DIR", default="data/kintai"),
        start_time=first_env("KINTAI_START_TIME", "SEIKA_KINTAI_START_TIME", default="2000"),
        end_time=first_env("KINTAI_END_TIME", "SEIKA_KINTAI_END_TIME", default="3210"),
        break_minutes=first_env("KINTAI_BREAK_MINUTES", "SEIKA_KINTAI_BREAK_MINUTES", default="0"),
        night_break_minutes=first_env(
            "KINTAI_NIGHT_BREAK_MINUTES",
            "SEIKA_KINTAI_NIGHT_BREAK_MINUTES",
            default="120",
        ),
        shift_schedule_path=first_env(
            "KINTAI_SHIFT_SCHEDULE_PATH",
            "SEIKA_KINTAI_SHIFT_SCHEDULE_PATH",
            default="",
        ),
        final_mail_send_enabled=final_mail_send_enabled,
        debug_hold_seconds=debug_hold_seconds,
    )
    result = await run_kintai_automation(
        cfg,
        source=source,
        request_send_mail=request_send_mail,
        logger=logger,
    )
    mode_line = "モード: テスト（メール送信直前で停止）" if not request_send_mail else None
    lines = [
        f"結果: ok={result.ok} skipped={result.skipped}",
        f"メール送信: {'実行' if result.sent_mail else '未実行'}",
        f"理由: {mask_sensitive_ids(result.reason)}",
        f"スクリーンショット: `{result.screenshot_path}`",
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


@tree.command(name="kintai", description="勤怠を申請（メール送信まで実行）")
async def kintai(interaction: discord.Interaction) -> None:
    await _run_kintai_slash(
        interaction,
        request_send_mail=True,
        source="slash",
        result_tag="[kintai結果]",
    )


@tree.command(name="kintai_test", description="勤怠をテスト実行（メール送信直前で停止）")
async def kintai_test(interaction: discord.Interaction) -> None:
    await _run_kintai_slash(
        interaction,
        request_send_mail=False,
        source="slash_test",
        result_tag="[kintaiテスト結果]",
    )


seika_group.add_command(policy_group)
tree.add_command(seika_group)
pipeline.dm_codex_handler = _handle_dm_codex_message
pipeline.mention_codex_handler = _handle_mention_codex_message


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
    if state.feature_paused.get("x_feed", False):
        return
    if _feature_in_quiet_hours("x_feed"):
        if x_feed_service.started:
            await x_feed_service.stop()
        return
    if config.x_feed_enabled and not x_feed_service.started:
        try:
            await x_feed_service.start()
        except Exception:
            logger.exception("[quiet_hours] failed to resume x_feed after quiet hours")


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

    if _feature_effectively_paused("x_feed"):
        logger.info("[x_feed] startup skipped because paused_or_quiet_hours")
    elif not x_feed_service.started:
        try:
            await x_feed_service.start()
        except Exception:
            logger.exception("[boot] x_feed startup failed; continuing without x_feed")

    if state.feature_paused.get("pixiv_feed", False):
        logger.info("[pixiv_feed] startup skipped because paused")
    elif not pixiv_feed_service.started:
        try:
            await pixiv_feed_service.start()
        except Exception:
            logger.exception("[boot] pixiv_feed startup failed; shutting down")
            await client.close()
            return

    if state.feature_paused.get("youtube_feed", False):
        logger.info("[youtube_feed] startup skipped because paused")
    elif not youtube_feed_service.started:
        try:
            await youtube_feed_service.start()
        except Exception:
            logger.exception("[boot] youtube_feed startup failed; shutting down")
            await client.close()
            return

    if state.feature_paused.get("apple_newsroom_feed", False):
        logger.info("[apple_newsroom_feed] startup skipped because paused")
    elif not apple_newsroom_feed_service.started:
        try:
            await apple_newsroom_feed_service.start()
        except Exception:
            logger.exception("[boot] apple_newsroom_feed startup failed; shutting down")
            await client.close()
            return

    if state.feature_paused.get("white_house_feed", False):
        logger.info("[white_house_feed] startup skipped because paused")
    elif not white_house_feed_service.started:
        try:
            await white_house_feed_service.start()
        except Exception:
            logger.exception("[boot] white_house_feed startup failed; shutting down")
            await client.close()
            return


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


@client.event
async def on_ready() -> None:
    global commands_synced, leader_probe_task

    logger.info(
        "[leader] role=%s eligible=%s leader_lock=%s leader_path=%s",
        instance_role,
        leader_eligible,
        is_leader_instance,
        leader_lock_path,
    )
    logger.info("[boot] logged in user=%s user_id=%s", client.user, client.user.id)
    logger.info(
        "[join] config guild=%s channels=%s cooldown=%ss min_msgs=%s daily_budget=%s",
        config.target_guild_id or "ALL",
        sorted(config.target_channel_ids) if config.target_channel_ids else "ALL",
        config.join_cooldown_seconds,
        config.join_min_messages,
        config.join_daily_token_budget,
    )
    logger.info(
        (
            "[starter] config idle_start=%ss idle_max=%ss p_min=%s p_max=%s "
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
    logger.info("[command] operators=%s", sorted(config.operator_user_ids))
    logger.info(
        "[command] codex enabled=%s workspace=%s sandbox=%s timeout=%ss thread_state_path=%s",
        config.codex_exec_enabled,
        config.codex_exec_workspace,
        config.codex_exec_sandbox,
        config.codex_exec_timeout_seconds,
        config.codex_exec_thread_state_path,
    )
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
    else:
        logger.info("[codex_restart] skipped because standby instance")

    if not commands_synced:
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

    if not leader_controller.is_leader:
        if codex_worker_enabled:
            logger.info("[codex_worker] standby instance: worker startup skipped")
        logger.info(
            "[leader] standby instance: starter/year_progress/x_feed/pixiv_feed/youtube_feed/apple_newsroom_feed/white_house_feed startup skipped"
        )
        if not leader_eligible:
            logger.info("[leader] promotion disabled for role=%s", instance_role)
            return
        if leader_probe_task is None or leader_probe_task.done():
            leader_probe_task = asyncio.create_task(
                _leader_probe_loop(),
                name="seika-leader-probe",
            )
        return

    await _start_leader_runtime()


@client.event
async def on_message(message: discord.Message) -> None:
    if not leader_controller.is_leader:
        return
    await pipeline.handle_message(message)


async def shutdown() -> None:
    global leader_probe_task, codex_worker_task, codex_worker_draining, quiet_hours_task
    task = state.starter_loop_task
    state.starter_loop_task = None
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    await year_progress_service.stop()
    await x_feed_service.stop()
    await pixiv_feed_service.stop()
    await youtube_feed_service.stop()
    await apple_newsroom_feed_service.stop()
    await white_house_feed_service.stop()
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
        finally:
            codex_worker_draining = False
    if leader_controller.is_leader:
        leader_controller.release()


async def main() -> None:
    global is_leader_instance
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
        await shutdown()
        if not client.is_closed():
            await client.close()


if __name__ == "__main__":
    asyncio.run(main())
