from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from features.common import BOT_REPLY_WINDOW_SECONDS
from features.common import BotBehaviorMetricsSummary


@dataclass(frozen=True)
class RuntimeGitState:
    branch: str | None
    head: str | None
    tracked_dirty: bool | None
    untracked_count: int | None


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
        raw = lock_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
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


def detect_x_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def detect_pixiv_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def detect_youtube_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def detect_cover_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def detect_apple_newsroom_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def detect_white_house_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def detect_openai_release_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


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
    token_budget: int,
    operator_user_ids: set[int],
    target_channel_ids: set[int],
    codex_enabled: bool,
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
    public_view: bool = False,
    verbose: bool = False,
) -> list[str]:
    channels_summary = "hidden" if public_view else summarize_ids(target_channel_ids, max_items=5)
    operators_summary = "hidden" if public_view else summarize_ids(operator_user_ids, max_items=8)
    x_feed_lock_state = (
        "disabled" if not x_feed_enabled else detect_x_feed_lock_state(x_feed_lock_path)
    )
    pixiv_feed_lock_state = (
        "disabled" if not pixiv_feed_enabled else detect_pixiv_feed_lock_state(pixiv_feed_lock_path)
    )
    youtube_feed_lock_state = (
        "disabled"
        if not youtube_feed_enabled
        else detect_youtube_feed_lock_state(youtube_feed_lock_path)
    )
    cover_feed_lock_state = (
        "disabled" if not cover_feed_enabled else detect_cover_feed_lock_state(cover_feed_lock_path)
    )
    apple_newsroom_feed_lock_state = (
        "disabled"
        if not apple_newsroom_feed_enabled
        else detect_apple_newsroom_feed_lock_state(apple_newsroom_feed_lock_path)
    )
    white_house_feed_lock_state = (
        "disabled"
        if not white_house_feed_enabled
        else detect_white_house_feed_lock_state(white_house_feed_lock_path)
    )
    openai_release_feed_lock_state = (
        "disabled"
        if not openai_release_feed_enabled
        else detect_openai_release_feed_lock_state(openai_release_feed_lock_path)
    )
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
    x_feed_display_state = _display_optional_service_state(x_feed_state, enabled=x_feed_enabled)
    pixiv_feed_display_state = _display_optional_service_state(
        pixiv_feed_state,
        enabled=pixiv_feed_enabled,
    )
    youtube_feed_display_state = _display_optional_service_state(
        youtube_feed_state,
        enabled=youtube_feed_enabled,
    )
    cover_feed_display_state = _display_optional_service_state(
        cover_feed_state,
        enabled=cover_feed_enabled,
    )
    apple_newsroom_feed_display_state = _display_optional_service_state(
        apple_newsroom_feed_state,
        enabled=apple_newsroom_feed_enabled,
    )
    white_house_feed_display_state = _display_optional_service_state(
        white_house_feed_state,
        enabled=white_house_feed_enabled,
    )
    openai_release_feed_display_state = _display_optional_service_state(
        openai_release_feed_state,
        enabled=openai_release_feed_enabled,
    )

    lines = [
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
        (
            "x_feed: "
            f"{x_feed_display_state} (started={x_feed_started}, enabled={x_feed_enabled}, "
            f"failures={x_feed_failure_count}, consecutive_failures={x_feed_consecutive_failures}, "
            f"last_error={_format_error_text(x_feed_last_error)})"
        ),
        (
            "pixiv_feed: "
            f"{pixiv_feed_display_state} (started={pixiv_feed_started}, enabled={pixiv_feed_enabled}, "
            f"last_error={_format_error_text(pixiv_feed_last_error)})"
        ),
        (
            "youtube_feed: "
            f"{youtube_feed_display_state} (started={youtube_feed_started}, enabled={youtube_feed_enabled}, "
            f"last_error={_format_error_text(youtube_feed_last_error)})"
        ),
        (
            "cover_feed: "
            f"{cover_feed_display_state} (started={cover_feed_started}, enabled={cover_feed_enabled}, "
            f"last_error={_format_error_text(cover_feed_last_error)})"
        ),
        (
            "apple_newsroom_feed: "
            f"{apple_newsroom_feed_display_state} (started={apple_newsroom_feed_started}, "
            f"enabled={apple_newsroom_feed_enabled}, "
            f"last_error={_format_error_text(apple_newsroom_feed_last_error)})"
        ),
        (
            "white_house_feed: "
            f"{white_house_feed_display_state} (started={white_house_feed_started}, "
            f"enabled={white_house_feed_enabled}, "
            f"last_error={_format_error_text(white_house_feed_last_error)})"
        ),
        (
            "openai_release_feed: "
            f"{openai_release_feed_display_state} (started={openai_release_feed_started}, "
            f"enabled={openai_release_feed_enabled}, "
            f"last_error={_format_error_text(openai_release_feed_last_error)})"
        ),
        f"tokens_today: {tokens_today}/{token_budget}",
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
        f"x_feed_lock: {x_feed_lock_state}",
        f"pixiv_feed_lock: {pixiv_feed_lock_state}",
        f"youtube_feed_lock: {youtube_feed_lock_state}",
        f"cover_feed_lock: {cover_feed_lock_state}",
        f"apple_newsroom_feed_lock: {apple_newsroom_feed_lock_state}",
        f"white_house_feed_lock: {white_house_feed_lock_state}",
        f"openai_release_feed_lock: {openai_release_feed_lock_state}",
        f"operators: {operators_summary}",
    ]
    if verbose and not public_view:
        lines.append(
            "channels_verbose: "
            + (",".join(str(v) for v in sorted(target_channel_ids)) if target_channel_ids else "none")
        )
        lines.append(f"x_feed_lock_path: {x_feed_lock_path}")
        lines.append(f"pixiv_feed_lock_path: {pixiv_feed_lock_path}")
        lines.append(f"youtube_feed_lock_path: {youtube_feed_lock_path}")
        lines.append(f"cover_feed_lock_path: {cover_feed_lock_path}")
        lines.append(f"apple_newsroom_feed_lock_path: {apple_newsroom_feed_lock_path}")
        lines.append(f"white_house_feed_lock_path: {white_house_feed_lock_path}")
        lines.append(f"openai_release_feed_lock_path: {openai_release_feed_lock_path}")
        lines.append(
            "operators_verbose: "
            + (",".join(str(v) for v in sorted(operator_user_ids)) if operator_user_ids else "none")
        )
    return lines
