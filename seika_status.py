from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from feed_health import FeedHealthSnapshot, summarize_degraded_targets
from features.common import BOT_REPLY_WINDOW_SECONDS
from features.common import BotBehaviorMetricsSummary
from local_text_limits import LocalTextFileTooLargeError, PID_TEXT_MAX_BYTES, read_local_text


@dataclass(frozen=True)
class RuntimeGitState:
    branch: str | None
    head: str | None
    tracked_dirty: bool | None
    untracked_count: int | None


@dataclass(frozen=True)
class FeedStatusEntry:
    state: str
    lock_path: Path
    health: FeedHealthSnapshot


def summarize_ids(ids: set[int], *, max_items: int = 5) -> str:
    values = sorted(ids)
    if not values:
        return "none"
    if len(values) <= max_items:
        return ",".join(str(v) for v in values)
    preview = ",".join(str(v) for v in values[:max_items])
    return f"{preview},...(+{len(values) - max_items})"


def _detect_lock_state(lock_path: Path) -> str:
    if not lock_path.exists():
        return "absent"
    try:
        raw = read_local_text(lock_path, max_bytes=PID_TEXT_MAX_BYTES).strip()
    except LocalTextFileTooLargeError:
        return "exists(too_large)"
    except OSError:
        return "exists(unreadable)"
    except UnicodeDecodeError:
        return "exists(unreadable)"
    if raw.startswith("pid="):
        pid_str = raw.removeprefix("pid=").strip()
        if pid_str.isdigit():
            try:
                os.kill(int(pid_str), 0)
                return f"held(pid={pid_str})"
            except ProcessLookupError:
                return f"stale(pid={pid_str})"
            except PermissionError:
                return f"held(pid={pid_str})"
            except OSError:
                return f"exists(pid={pid_str})"
    return "exists"


def detect_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def detect_x_feed_lock_state(lock_path: Path) -> str:
    return detect_feed_lock_state(lock_path)


def detect_pixiv_feed_lock_state(lock_path: Path) -> str:
    return detect_feed_lock_state(lock_path)


def detect_youtube_feed_lock_state(lock_path: Path) -> str:
    return detect_feed_lock_state(lock_path)


def detect_cover_feed_lock_state(lock_path: Path) -> str:
    return detect_feed_lock_state(lock_path)


def detect_coveredge_feed_lock_state(lock_path: Path) -> str:
    return detect_feed_lock_state(lock_path)


def detect_apple_newsroom_feed_lock_state(lock_path: Path) -> str:
    return detect_feed_lock_state(lock_path)


def detect_white_house_feed_lock_state(lock_path: Path) -> str:
    return detect_feed_lock_state(lock_path)


def detect_openai_release_feed_lock_state(lock_path: Path) -> str:
    return detect_feed_lock_state(lock_path)


def _format_ratio(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.0f}%"


def _format_error_text(text: str | None, *, max_chars: int = 96) -> str:
    normalized = " ".join((text or "").split())
    if not normalized:
        return "-"
    if len(normalized) <= max_chars:
        return normalized
    return normalized[: max_chars - 1] + "…"


def _display_optional_service_state(state: str, *, enabled: bool) -> str:
    return "disabled" if not enabled else state


def _format_datetime(value) -> str:
    if value is None:
        return "-"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def format_runtime_git_state(runtime_git_state: RuntimeGitState | None) -> str:
    if runtime_git_state is None:
        return "runtime_git: unavailable"
    tracked_dirty = (
        "unknown"
        if runtime_git_state.tracked_dirty is None
        else str(runtime_git_state.tracked_dirty)
    )
    untracked_count = (
        "unknown"
        if runtime_git_state.untracked_count is None
        else str(runtime_git_state.untracked_count)
    )
    return (
        "runtime_git: "
        f"branch={runtime_git_state.branch or 'unknown'} "
        f"head={runtime_git_state.head or 'unknown'} "
        f"tracked_dirty={tracked_dirty} "
        f"untracked_count={untracked_count}"
    )


def build_behavior_metric_lines(
    summary: BotBehaviorMetricsSummary,
    *,
    reply_window_seconds: int = BOT_REPLY_WINDOW_SECONDS,
    verbose: bool = False,
) -> list[str]:
    lines = [
        (
            "bot_metrics: "
            f"msgs_last_hour={summary.total_bot_messages_last_hour} "
            f"recent_bot_ratio={_format_ratio(summary.recent_bot_ratio)} "
            f"natural_reply_rate({reply_window_seconds}s)={_format_ratio(summary.reply_rate)} "
            f"samples={summary.reply_samples} "
            f"pending_reply_channels={summary.pending_reply_channels}"
        )
    ]
    if not verbose:
        return lines

    for item in summary.channels:
        lines.append(
            (
                "bot_metrics_channel: "
                f"channel={item.channel_id} "
                f"msgs_last_hour={item.bot_messages_last_hour} "
                f"recent_ratio={_format_ratio(item.recent_bot_ratio)} "
                f"reply_rate={_format_ratio(item.reply_rate)} "
                f"reply_samples={item.reply_samples} "
                f"pending_reply={item.pending_reply}"
                + (
                    f"(age={item.pending_reply_age_seconds}s)"
                    if item.pending_reply and item.pending_reply_age_seconds is not None
                    else ""
                )
            )
        )
    return lines


def build_status_lines(
    *,
    join_state: str,
    starter_state: str,
    year_progress_state: str,
    year_progress_started: bool,
    year_progress_enabled: bool,
    year_progress_timezone: str,
    year_progress_check_interval_seconds: int,
    pause_state_restored: bool,
    pause_state_warning: str | None,
    quiet_hours_timezone: str,
    quiet_hours_description: str,
    active_quiet_hours_features: tuple[str, ...] | list[str],
    x_feed_state: str,
    x_feed_started: bool,
    x_feed_enabled: bool,
    x_feed_failure_count: int,
    x_feed_consecutive_failures: int,
    x_feed_last_error: str | None,
    pixiv_feed_state: str,
    pixiv_feed_started: bool,
    pixiv_feed_enabled: bool,
    pixiv_feed_last_error: str | None,
    youtube_feed_state: str,
    youtube_feed_started: bool,
    youtube_feed_enabled: bool,
    youtube_feed_last_error: str | None,
    cover_feed_state: str,
    cover_feed_started: bool,
    cover_feed_enabled: bool,
    cover_feed_last_error: str | None,
    apple_newsroom_feed_state: str,
    apple_newsroom_feed_started: bool,
    apple_newsroom_feed_enabled: bool,
    apple_newsroom_feed_last_error: str | None,
    white_house_feed_state: str,
    white_house_feed_started: bool,
    white_house_feed_enabled: bool,
    white_house_feed_last_error: str | None,
    openai_release_feed_state: str,
    openai_release_feed_started: bool,
    openai_release_feed_enabled: bool,
    openai_release_feed_last_error: str | None,
    tokens_today: int,
    operator_user_ids: set[int],
    target_channel_ids: set[int],
    codex_enabled: bool,
    direct_mention_enabled: bool = False,
    codex_public: bool,
    codex_model: str,
    codex_sandbox: str,
    codex_timeout_seconds: int,
    codex_output_mode: str,
    codex_locked_keys: int,
    codex_worker_claim_failures: int,
    codex_worker_last_error: str | None,
    policy_channel_count: int,
    runtime_git_state: RuntimeGitState | None,
    starter_check_interval_seconds: int,
    x_feed_lock_path: Path,
    pixiv_feed_lock_path: Path,
    youtube_feed_lock_path: Path,
    cover_feed_lock_path: Path,
    apple_newsroom_feed_lock_path: Path,
    white_house_feed_lock_path: Path,
    openai_release_feed_lock_path: Path,
    coveredge_feed_state: str = "running",
    coveredge_feed_started: bool = False,
    coveredge_feed_enabled: bool = False,
    coveredge_feed_last_error: str | None = None,
    coveredge_feed_lock_path: Path = Path("data/.coveredge_feed.lock"),
    feed_statuses: tuple[FeedStatusEntry, ...] | list[FeedStatusEntry] | None = None,
    public_view: bool = False,
    verbose: bool = False,
) -> list[str]:
    channels_summary = "hidden" if public_view else summarize_ids(target_channel_ids, max_items=5)
    operators_summary = "hidden" if public_view else summarize_ids(operator_user_ids, max_items=8)
    if feed_statuses is None:
        feed_statuses = [
            FeedStatusEntry(
                state=x_feed_state,
                lock_path=x_feed_lock_path,
                health=FeedHealthSnapshot(
                    name="x_feed",
                    enabled=x_feed_enabled,
                    started=x_feed_started,
                    loop_alive=x_feed_started,
                    last_success_at=None,
                    last_error=str(x_feed_last_error or ""),
                    last_error_at=None,
                    consecutive_failures=x_feed_consecutive_failures,
                    failure_count=x_feed_failure_count,
                ),
            ),
            FeedStatusEntry(
                state=pixiv_feed_state,
                lock_path=pixiv_feed_lock_path,
                health=FeedHealthSnapshot(
                    name="pixiv_feed",
                    enabled=pixiv_feed_enabled,
                    started=pixiv_feed_started,
                    loop_alive=pixiv_feed_started,
                    last_success_at=None,
                    last_error=str(pixiv_feed_last_error or ""),
                    last_error_at=None,
                    consecutive_failures=1 if pixiv_feed_last_error else 0,
                ),
            ),
            FeedStatusEntry(
                state=youtube_feed_state,
                lock_path=youtube_feed_lock_path,
                health=FeedHealthSnapshot(
                    name="youtube_feed",
                    enabled=youtube_feed_enabled,
                    started=youtube_feed_started,
                    loop_alive=youtube_feed_started,
                    last_success_at=None,
                    last_error=str(youtube_feed_last_error or ""),
                    last_error_at=None,
                    consecutive_failures=1 if youtube_feed_last_error else 0,
                ),
            ),
            FeedStatusEntry(
                state=cover_feed_state,
                lock_path=cover_feed_lock_path,
                health=FeedHealthSnapshot(
                    name="cover_feed",
                    enabled=cover_feed_enabled,
                    started=cover_feed_started,
                    loop_alive=cover_feed_started,
                    last_success_at=None,
                    last_error=str(cover_feed_last_error or ""),
                    last_error_at=None,
                    consecutive_failures=1 if cover_feed_last_error else 0,
                ),
            ),
            FeedStatusEntry(
                state=coveredge_feed_state,
                lock_path=coveredge_feed_lock_path,
                health=FeedHealthSnapshot(
                    name="coveredge_feed",
                    enabled=coveredge_feed_enabled,
                    started=coveredge_feed_started,
                    loop_alive=coveredge_feed_started,
                    last_success_at=None,
                    last_error=str(coveredge_feed_last_error or ""),
                    last_error_at=None,
                    consecutive_failures=1 if coveredge_feed_last_error else 0,
                ),
            ),
            FeedStatusEntry(
                state=apple_newsroom_feed_state,
                lock_path=apple_newsroom_feed_lock_path,
                health=FeedHealthSnapshot(
                    name="apple_newsroom_feed",
                    enabled=apple_newsroom_feed_enabled,
                    started=apple_newsroom_feed_started,
                    loop_alive=apple_newsroom_feed_started,
                    last_success_at=None,
                    last_error=str(apple_newsroom_feed_last_error or ""),
                    last_error_at=None,
                    consecutive_failures=1 if apple_newsroom_feed_last_error else 0,
                ),
            ),
            FeedStatusEntry(
                state=white_house_feed_state,
                lock_path=white_house_feed_lock_path,
                health=FeedHealthSnapshot(
                    name="white_house_feed",
                    enabled=white_house_feed_enabled,
                    started=white_house_feed_started,
                    loop_alive=white_house_feed_started,
                    last_success_at=None,
                    last_error=str(white_house_feed_last_error or ""),
                    last_error_at=None,
                    consecutive_failures=1 if white_house_feed_last_error else 0,
                ),
            ),
            FeedStatusEntry(
                state=openai_release_feed_state,
                lock_path=openai_release_feed_lock_path,
                health=FeedHealthSnapshot(
                    name="openai_release_feed",
                    enabled=openai_release_feed_enabled,
                    started=openai_release_feed_started,
                    loop_alive=openai_release_feed_started,
                    last_success_at=None,
                    last_error=str(openai_release_feed_last_error or ""),
                    last_error_at=None,
                    consecutive_failures=1 if openai_release_feed_last_error else 0,
                ),
            ),
        ]
    feed_lock_states = {
        entry.health.name: (
            "disabled"
            if not entry.health.enabled
            else detect_feed_lock_state(entry.lock_path)
        )
        for entry in feed_statuses
    }
    active_quiet_hours_text = ",".join(active_quiet_hours_features) if active_quiet_hours_features else "none"
    sandbox_text = codex_sandbox
    if codex_sandbox == "danger-full-access":
        sandbox_text += "(WARN)"
    if public_view:
        sandbox_text = "redacted"
    runtime_git_text = format_runtime_git_state(runtime_git_state) if not public_view else "runtime_git: hidden"
    codex_active_keys_text = "hidden" if public_view else str(codex_locked_keys)
    year_progress_display_state = _display_optional_service_state(
        year_progress_state,
        enabled=year_progress_enabled,
    )
    conversation_backend = "codex_conversation" if codex_enabled else "disabled"
    direct_mention_backend = conversation_backend if direct_mention_enabled else "disabled"
    direct_mention_state = "enabled" if direct_mention_enabled else "disabled"
    usage_scope_text = (
        "talk.join/direct_mention/starter generated reply paths"
        if direct_mention_enabled
        else "talk.join/starter generated reply paths"
    )

    lines = [
        (
            "talk: "
            f"join={join_state} starter={starter_state} direct_mention={direct_mention_state} "
            "response_modes=social/answer"
        ),
        f"join: {join_state}",
        f"starter: {starter_state}",
        (
            "pause_state: "
            f"restored={pause_state_restored} warning={_format_error_text(pause_state_warning)}"
        ),
        (
            "quiet_hours: "
            f"tz={quiet_hours_timezone} active={active_quiet_hours_text} rules={quiet_hours_description}"
        ),
        (
            "year_progress: "
            f"{year_progress_display_state} (started={year_progress_started}, enabled={year_progress_enabled}, "
            f"tz={year_progress_timezone}, check={year_progress_check_interval_seconds}s)"
        ),
        f"talk_backends: join={conversation_backend} starter={conversation_backend} direct_mention={direct_mention_backend}",
        f"talk_usage_today: {tokens_today} tokens ({usage_scope_text})",
        f"channels: {len(target_channel_ids)} [{channels_summary}]",
        runtime_git_text,
        (
            "codex: "
            f"enabled={codex_enabled} public={codex_public} model={codex_model} sandbox={sandbox_text} "
            f"timeout={codex_timeout_seconds}s output_mode={codex_output_mode} "
            f"active_keys={codex_active_keys_text} "
            f"worker_claim_failures={codex_worker_claim_failures} "
            f"worker_last_error={_format_error_text(codex_worker_last_error)}"
        ),
        f"channel_policies: {policy_channel_count}",
        f"starter_check_interval: {starter_check_interval_seconds}s",
        f"operators: {operators_summary}",
    ]
    feed_lines: list[str] = []
    for entry in feed_statuses:
        display_state = _display_optional_service_state(entry.state, enabled=entry.health.enabled)
        feed_lines.append(
            (
                f"{entry.health.name}: "
                f"{display_state} (started={entry.health.started}, enabled={entry.health.enabled}, "
                f"loop_alive={entry.health.loop_alive}, last_success_at={_format_datetime(entry.health.last_success_at)}, "
                f"failures={entry.health.failure_count}, consecutive_failures={entry.health.consecutive_failures}, "
                f"degraded_targets={summarize_degraded_targets(entry.health.degraded_targets)}, "
                f"last_error={_format_error_text(entry.health.last_error)})"
            ),
        )
    lines[5:5] = feed_lines
    insert_at = len(lines) - 1
    for entry in feed_statuses:
        lines.insert(insert_at, f"{entry.health.name}_lock: {feed_lock_states[entry.health.name]}")
        insert_at += 1
    if verbose and not public_view:
        lines.append(
            "channels_verbose: "
            + (",".join(str(v) for v in sorted(target_channel_ids)) if target_channel_ids else "none")
        )
        for entry in feed_statuses:
            lines.append(f"{entry.health.name}_lock_path: {entry.lock_path}")
        lines.append(
            "operators_verbose: "
            + (",".join(str(v) for v in sorted(operator_user_ids)) if operator_user_ids else "none")
        )
    return lines
