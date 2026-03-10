from __future__ import annotations

import importlib
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from features.common import BOT_REPLY_WINDOW_SECONDS
from features.common import summarize_bot_behavior_metrics
from seika_env import first_env
from seika_status import detect_cover_feed_lock_state
from seika_status import detect_apple_newsroom_feed_lock_state
from seika_status import detect_openai_release_feed_lock_state
from seika_status import detect_pixiv_feed_lock_state
from seika_status import detect_white_house_feed_lock_state
from seika_status import detect_x_feed_lock_state
from seika_status import detect_youtube_feed_lock_state


DoctorLevel = str


@dataclass(frozen=True)
class DoctorCheck:
    level: DoctorLevel
    name: str
    detail: str


def _run_command(command: list[str], timeout_seconds: int = 15) -> tuple[int, str, str]:
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    return completed.returncode, completed.stdout, completed.stderr


def _ensure_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".seika_write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def generate_doctor_checks(
    config,
    *,
    x_feed_started: bool,
    x_feed_last_error: str = "",
    pixiv_feed_started: bool = False,
    pixiv_feed_last_error: str = "",
    youtube_feed_started: bool = False,
    youtube_feed_last_error: str = "",
    cover_feed_started: bool = False,
    apple_newsroom_feed_started: bool = False,
    white_house_feed_started: bool = False,
    openai_release_feed_started: bool = False,
    codex_worker_claim_failures: int = 0,
    codex_worker_last_error: str = "",
    state=None,
    which: Callable[[str], str | None] = shutil.which,
    run_command: Callable[[list[str], int], tuple[int, str, str]] = _run_command,
) -> list[DoctorCheck]:
    checks: list[DoctorCheck] = []

    bot_token = first_env("JOIN_TOKEN", "TOKEN")
    openai_key = first_env("OPENAI_API_KEY")
    checks.append(
        DoctorCheck(
            "OK" if bot_token else "ERROR",
            "env.bot_token",
            "JOIN_TOKEN/TOKEN is set" if bot_token else "JOIN_TOKEN or TOKEN is missing",
        )
    )
    checks.append(
        DoctorCheck(
            "OK" if openai_key else "ERROR",
            "env.openai_api_key",
            "OPENAI_API_KEY is set" if openai_key else "OPENAI_API_KEY is missing",
        )
    )

    if config.target_channel_ids:
        checks.append(DoctorCheck("OK", "config.target_channels", "target channel ids configured"))
    else:
        checks.append(
            DoctorCheck(
                "WARN",
                "config.target_channels",
                "JOIN_TARGET_CHANNEL_ID(S) is empty",
            )
        )

    bot_hourly_limit = int(getattr(config, "bot_max_messages_per_hour_per_channel", 0) or 0)
    bot_ratio_limit = float(getattr(config, "bot_max_recent_message_ratio", 1.0) or 0.0)
    suppression_level = "OK"
    if bot_hourly_limit == 0:
        suppression_level = "WARN"
    if not (0.0 <= bot_ratio_limit <= 1.0):
        suppression_level = "WARN"
    checks.append(
        DoctorCheck(
            suppression_level,
            "config.bot_suppression",
            f"hourly_limit={bot_hourly_limit} recent_ratio_limit={bot_ratio_limit:.2f}",
        )
    )

    if config.codex_exec_enabled:
        sandbox_level = "OK"
        sandbox_detail = f"sandbox={config.codex_exec_sandbox}"
        if config.codex_exec_sandbox == "danger-full-access":
            sandbox_level = "WARN"
            sandbox_detail += " (danger-full-access is explicitly enabled)"
        checks.append(DoctorCheck(sandbox_level, "codex.sandbox", sandbox_detail))
        checks.append(
            DoctorCheck("OK", "codex.model", f"model={getattr(config, 'codex_exec_model', '')}")
        )
        codex_bin = which("codex")
        if not codex_bin:
            checks.append(DoctorCheck("ERROR", "codex.binary", "`codex` command not found"))
        else:
            checks.append(DoctorCheck("OK", "codex.binary", f"found at {codex_bin}"))
            try:
                code, stdout, stderr = run_command(["codex", "login", "status"], 20)
                if code == 0:
                    checks.append(DoctorCheck("OK", "codex.login", "codex login status is OK"))
                else:
                    detail = (stderr or stdout or "").strip() or "codex login status failed"
                    checks.append(DoctorCheck("WARN", "codex.login", detail))
            except Exception as exc:
                checks.append(DoctorCheck("WARN", "codex.login", f"failed to run status: {exc}"))
        if codex_worker_claim_failures > 0:
            checks.append(
                DoctorCheck(
                    "WARN",
                    "codex.worker_queue",
                    (
                        f"claim_failures={codex_worker_claim_failures} "
                        f"last_error={codex_worker_last_error or '-'}"
                    ),
                )
            )
        else:
            checks.append(DoctorCheck("OK", "codex.worker_queue", "claim_failures=0"))
    else:
        checks.append(DoctorCheck("OK", "codex.enabled", "codex execution is disabled"))

    if config.x_feed_enabled:
        try:
            importlib.import_module("playwright.async_api")
            checks.append(DoctorCheck("OK", "x_feed.playwright", "playwright import succeeded"))
        except Exception:
            checks.append(
                DoctorCheck(
                    "ERROR",
                    "x_feed.playwright",
                    "playwright import failed; run `pip install playwright && playwright install chromium`",
                )
            )

        lock_path = Path(first_env("X_FEED_LOCK_PATH", default=".x_feed.lock"))
        lock_state = detect_x_feed_lock_state(lock_path)
        level = "OK"
        if lock_state.startswith("held(") and not x_feed_started:
            level = "WARN"
        detail = f"{lock_state} path={lock_path}"
        if x_feed_last_error:
            level = "WARN"
            detail += f" last_error={x_feed_last_error}"
        checks.append(DoctorCheck(level, "x_feed.lock", detail))
    else:
        checks.append(DoctorCheck("OK", "x_feed.enabled", "x_feed is disabled"))

    feed_runtime_specs = (
        (
            "pixiv_feed",
            bool(getattr(config, "pixiv_feed_enabled", False)),
            pixiv_feed_started,
            "PIXIV_FEED_LOCK_PATH",
            "data/.pixiv_feed.lock",
            detect_pixiv_feed_lock_state,
            pixiv_feed_last_error,
        ),
        (
            "youtube_feed",
            bool(getattr(config, "youtube_feed_enabled", False)),
            youtube_feed_started,
            "YOUTUBE_FEED_LOCK_PATH",
            "data/.youtube_feed.lock",
            detect_youtube_feed_lock_state,
            youtube_feed_last_error,
        ),
        (
            "cover_feed",
            bool(getattr(config, "cover_feed_enabled", False)),
            cover_feed_started,
            "COVER_FEED_LOCK_PATH",
            "data/.cover_feed.lock",
            detect_cover_feed_lock_state,
            "",
        ),
        (
            "apple_newsroom_feed",
            bool(getattr(config, "apple_newsroom_feed_enabled", False)),
            apple_newsroom_feed_started,
            "APPLE_NEWSROOM_FEED_LOCK_PATH",
            "data/.apple_newsroom_feed.lock",
            detect_apple_newsroom_feed_lock_state,
            "",
        ),
        (
            "white_house_feed",
            bool(getattr(config, "white_house_feed_enabled", False)),
            white_house_feed_started,
            "WHITE_HOUSE_FEED_LOCK_PATH",
            "data/.white_house_feed.lock",
            detect_white_house_feed_lock_state,
            "",
        ),
        (
            "openai_release_feed",
            bool(getattr(config, "openai_release_feed_enabled", False)),
            openai_release_feed_started,
            "OPENAI_RELEASE_FEED_LOCK_PATH",
            "data/.openai_release_feed.lock",
            detect_openai_release_feed_lock_state,
            "",
        ),
    )
    for name, enabled, started, env_name, default_path, detector, last_error in feed_runtime_specs:
        if not enabled:
            checks.append(DoctorCheck("OK", f"{name}.enabled", f"{name} is disabled"))
            continue
        lock_path = Path(first_env(env_name, default=default_path))
        lock_state = detector(lock_path)
        level = "OK"
        if not started or lock_state.startswith("stale(") or last_error:
            level = "WARN"
        detail = f"started={started} lock={lock_state} path={lock_path}"
        if last_error:
            detail += f" last_error={last_error}"
        checks.append(
            DoctorCheck(
                level,
                f"{name}.runtime",
                detail,
            )
        )

    thread_state_dir = Path(config.codex_exec_thread_state_path).expanduser().parent
    if _ensure_dir_writable(thread_state_dir):
        checks.append(DoctorCheck("OK", "file.thread_state_dir", f"writable: {thread_state_dir}"))
    else:
        checks.append(DoctorCheck("ERROR", "file.thread_state_dir", f"not writable: {thread_state_dir}"))

    usage_file_dir = Path(config.usage_file).expanduser().parent
    if _ensure_dir_writable(usage_file_dir):
        checks.append(DoctorCheck("OK", "file.usage_dir", f"writable: {usage_file_dir}"))
    else:
        checks.append(DoctorCheck("ERROR", "file.usage_dir", f"not writable: {usage_file_dir}"))

    if state is not None:
        summary = summarize_bot_behavior_metrics(
            state=state,
            channel_ids=set(getattr(config, "target_channel_ids", set()) or set()),
        )
        metrics_level = "OK"
        if (
            summary.reply_samples >= 6
            and summary.reply_rate is not None
            and summary.reply_rate < 0.20
        ):
            metrics_level = "WARN"
        recent_ratio_text = (
            f"{(summary.recent_bot_ratio * 100):.0f}%"
            if summary.recent_bot_ratio is not None
            else "n/a"
        )
        reply_rate_text = (
            f"{(summary.reply_rate * 100):.0f}%"
            if summary.reply_rate is not None
            else "n/a"
        )
        checks.append(
            DoctorCheck(
                metrics_level,
                "metrics.bot_behavior",
                (
                    f"msgs_last_hour={summary.total_bot_messages_last_hour} "
                    f"recent_bot_ratio={recent_ratio_text} "
                    f"natural_reply_rate({BOT_REPLY_WINDOW_SECONDS}s)={reply_rate_text} "
                    f"samples={summary.reply_samples} "
                    f"pending_channels={summary.pending_reply_channels}"
                ),
            )
        )

    return checks
