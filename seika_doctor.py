from __future__ import annotations

import importlib
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from feed_health import FEED_FEATURES, FeedHealthSnapshot
from features.common import BOT_REPLY_WINDOW_SECONDS
from features.common import summarize_bot_behavior_metrics
from json_state_backup import (
    BROKEN_BACKUP_MAX_AGE_DAYS,
    BROKEN_BACKUP_MAX_BYTES_PER_PATH,
    BROKEN_BACKUP_MAX_PER_PATH,
    BROKEN_BACKUP_MAX_TOTAL_BYTES,
    BROKEN_BACKUP_MAX_TOTAL_COUNT,
    collect_broken_backup_usage,
)
from safe_xml import get_remote_xml_runtime_status
from seika_env import first_env
from seika_status import detect_feed_lock_state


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


def _format_datetime(value) -> str:
    if value is None:
        return "-"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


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
    coveredge_feed_started: bool = False,
    apple_newsroom_feed_started: bool = False,
    white_house_feed_started: bool = False,
    openai_release_feed_started: bool = False,
    codex_worker_claim_failures: int = 0,
    codex_worker_last_error: str = "",
    feed_healths: tuple[FeedHealthSnapshot, ...] | list[FeedHealthSnapshot] | None = None,
    state=None,
    which: Callable[[str], str | None] = shutil.which,
    run_command: Callable[[list[str], int], tuple[int, str, str]] = _run_command,
) -> list[DoctorCheck]:
    checks: list[DoctorCheck] = []

    xml_status = get_remote_xml_runtime_status()
    checks.append(
        DoctorCheck(
            "OK" if xml_status.safe else "ERROR",
            "xml.remote_parser",
            (
                f"parser={xml_status.parser_name} version={xml_status.parser_version} "
                f"expat={xml_status.expat_version} protection={'active' if xml_status.safe else 'failed'} "
                f"detail={xml_status.detail}"
            ),
        )
    )

    backup_roots = {
        Path(str(getattr(config, attribute))).parent
        for attribute in (
            "codex_exec_thread_state_path",
            "usage_file",
            "runtime_state_path",
            "year_progress_state_path",
            "kintai_auto_run_state_path",
        )
        if getattr(config, attribute, "")
    }
    broken_backup_usage = collect_broken_backup_usage(backup_roots)
    checks.append(
        DoctorCheck(
            "WARN" if broken_backup_usage.warning else "OK",
            "state.broken_backups",
            (
                f"count={broken_backup_usage.count}/{BROKEN_BACKUP_MAX_TOTAL_COUNT} "
                f"bytes={broken_backup_usage.total_bytes}/{BROKEN_BACKUP_MAX_TOTAL_BYTES} "
                f"oldest_age_days={broken_backup_usage.oldest_age_days}/{BROKEN_BACKUP_MAX_AGE_DAYS} "
                f"max_per_path={broken_backup_usage.max_per_source_count}/{BROKEN_BACKUP_MAX_PER_PATH} "
                f"max_bytes_per_path={broken_backup_usage.max_per_source_bytes}/"
                f"{BROKEN_BACKUP_MAX_BYTES_PER_PATH}"
            ),
        )
    )

    bot_token = first_env("JOIN_TOKEN", "TOKEN")
    checks.append(
        DoctorCheck(
            "OK" if bot_token else "ERROR",
            "env.bot_token",
            "JOIN_TOKEN/TOKEN is set" if bot_token else "JOIN_TOKEN or TOKEN is missing",
        )
    )

    target_guild_id = int(getattr(config, "target_guild_id", 0) or 0)
    target_channel_ids = {
        int(value)
        for value in (getattr(config, "target_channel_ids", None) or ())
        if int(value) > 0
    }
    allow_all_talk_channels = bool(getattr(config, "allow_all_talk_channels", False))
    if target_guild_id > 0:
        checks.append(DoctorCheck("OK", "config.target_guild", "target guild id configured"))
    else:
        checks.append(
            DoctorCheck(
                "ERROR",
                "config.target_guild",
                "JOIN_TARGET_GUILD_ID is missing or invalid; guild talk is disabled",
            )
        )

    if target_channel_ids:
        checks.append(DoctorCheck("OK", "config.target_channels", "target channel ids configured"))
    elif allow_all_talk_channels and target_guild_id > 0:
        checks.append(
            DoctorCheck(
                "WARN",
                "config.target_channels",
                "all channels in the target guild are explicitly enabled",
            )
        )
    else:
        checks.append(
            DoctorCheck(
                "ERROR",
                "config.target_channels",
                "JOIN_TARGET_CHANNEL_ID(S) is empty or invalid; guild talk is disabled",
            )
        )

    if getattr(config, "operator_user_ids", None):
        checks.append(DoctorCheck("OK", "config.operators", "operator ids configured"))
    else:
        checks.append(
            DoctorCheck(
                "ERROR",
                "config.operators",
                "SEIKA_OPERATOR_USER_IDS is empty or invalid; operator-only features are disabled",
            )
        )

    checks.append(
        DoctorCheck(
            "OK",
            "config.bot_suppression",
            "talk automatic suppression is disabled",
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
        x_feed_lock_path = Path(first_env("X_FEED_LOCK_PATH", default=".x_feed.lock"))
        x_feed_lock_state = detect_feed_lock_state(x_feed_lock_path)
        x_feed_level = "OK"
        x_feed_last_error_text = x_feed_last_error
        if feed_healths is None:
            x_feed_snapshot = FeedHealthSnapshot(
                name="x_feed",
                enabled=bool(getattr(config, "x_feed_enabled", False)),
                started=x_feed_started,
                loop_alive=x_feed_started,
                last_success_at=None,
                last_error=x_feed_last_error,
                last_error_at=None,
                consecutive_failures=1 if x_feed_last_error else 0,
            )
        else:
            x_feed_snapshot = next(
                (snapshot for snapshot in feed_healths if snapshot.name == "x_feed"),
                FeedHealthSnapshot(
                    name="x_feed",
                    enabled=bool(getattr(config, "x_feed_enabled", False)),
                    started=x_feed_started,
                    loop_alive=x_feed_started,
                    last_success_at=None,
                    last_error=x_feed_last_error,
                    last_error_at=None,
                    consecutive_failures=1 if x_feed_last_error else 0,
                ),
            )
            if not x_feed_last_error_text:
                x_feed_last_error_text = x_feed_snapshot.last_error
        if (
            x_feed_lock_state.startswith("held(") and not x_feed_started
        ) or x_feed_lock_state.startswith("stale("):
            x_feed_level = "WARN"
        if (
            not x_feed_snapshot.started
            or not x_feed_snapshot.loop_alive
            or x_feed_snapshot.consecutive_failures > 0
            or x_feed_snapshot.degraded_targets
            or x_feed_last_error_text
        ):
            x_feed_level = "WARN"
        x_feed_detail = (
            f"started={x_feed_snapshot.started} "
            f"loop_alive={x_feed_snapshot.loop_alive} "
            f"last_success_at={_format_datetime(x_feed_snapshot.last_success_at)} "
            f"consecutive_failures={x_feed_snapshot.consecutive_failures} "
            f"degraded_targets={','.join(x_feed_snapshot.degraded_targets) or 'none'} "
            f"lock={x_feed_lock_state} path={x_feed_lock_path}"
        )
        if x_feed_last_error_text:
            x_feed_detail += f" last_error={x_feed_last_error_text}"
        checks.append(DoctorCheck(x_feed_level, "x_feed.lock", x_feed_detail))
    else:
        checks.append(DoctorCheck("OK", "x_feed.enabled", "x_feed is disabled"))

    if feed_healths is None:
        feed_healths = [
            FeedHealthSnapshot(
                name="x_feed",
                enabled=bool(getattr(config, "x_feed_enabled", False)),
                started=x_feed_started,
                loop_alive=x_feed_started,
                last_success_at=None,
                last_error=x_feed_last_error,
                last_error_at=None,
                consecutive_failures=1 if x_feed_last_error else 0,
            ),
            FeedHealthSnapshot(
                name="pixiv_feed",
                enabled=bool(getattr(config, "pixiv_feed_enabled", False)),
                started=pixiv_feed_started,
                loop_alive=pixiv_feed_started,
                last_success_at=None,
                last_error=pixiv_feed_last_error,
                last_error_at=None,
                consecutive_failures=1 if pixiv_feed_last_error else 0,
            ),
            FeedHealthSnapshot(
                name="youtube_feed",
                enabled=bool(getattr(config, "youtube_feed_enabled", False)),
                started=youtube_feed_started,
                loop_alive=youtube_feed_started,
                last_success_at=None,
                last_error=youtube_feed_last_error,
                last_error_at=None,
                consecutive_failures=1 if youtube_feed_last_error else 0,
            ),
            FeedHealthSnapshot(
                name="cover_feed",
                enabled=bool(getattr(config, "cover_feed_enabled", False)),
                started=cover_feed_started,
                loop_alive=cover_feed_started,
                last_success_at=None,
                last_error="",
                last_error_at=None,
                consecutive_failures=0,
            ),
            FeedHealthSnapshot(
                name="coveredge_feed",
                enabled=bool(getattr(config, "coveredge_feed_enabled", False)),
                started=coveredge_feed_started,
                loop_alive=coveredge_feed_started,
                last_success_at=None,
                last_error="",
                last_error_at=None,
                consecutive_failures=0,
            ),
            FeedHealthSnapshot(
                name="apple_newsroom_feed",
                enabled=bool(getattr(config, "apple_newsroom_feed_enabled", False)),
                started=apple_newsroom_feed_started,
                loop_alive=apple_newsroom_feed_started,
                last_success_at=None,
                last_error="",
                last_error_at=None,
                consecutive_failures=0,
            ),
            FeedHealthSnapshot(
                name="white_house_feed",
                enabled=bool(getattr(config, "white_house_feed_enabled", False)),
                started=white_house_feed_started,
                loop_alive=white_house_feed_started,
                last_success_at=None,
                last_error="",
                last_error_at=None,
                consecutive_failures=0,
            ),
            FeedHealthSnapshot(
                name="openai_release_feed",
                enabled=bool(getattr(config, "openai_release_feed_enabled", False)),
                started=openai_release_feed_started,
                loop_alive=openai_release_feed_started,
                last_success_at=None,
                last_error="",
                last_error_at=None,
                consecutive_failures=0,
            ),
        ]
    feed_health_by_name = {snapshot.name: snapshot for snapshot in feed_healths}
    for name in tuple(feature for feature in FEED_FEATURES if feature != "x_feed"):
        enabled = bool(getattr(config, f"{name}_enabled", False))
        if not enabled:
            checks.append(DoctorCheck("OK", f"{name}.enabled", f"{name} is disabled"))
            continue
        env_name = f"{name.upper()}_LOCK_PATH"
        lock_path = Path(first_env(env_name, default=f"data/.{name}.lock"))
        lock_state = detect_feed_lock_state(lock_path)
        snapshot = feed_health_by_name.get(
            name,
            FeedHealthSnapshot(
                name=name,
                enabled=enabled,
                started=False,
                loop_alive=False,
                last_success_at=None,
                last_error="",
                last_error_at=None,
                consecutive_failures=0,
            ),
        )
        level = "OK"
        if (
            not snapshot.started
            or not snapshot.loop_alive
            or lock_state.startswith("stale(")
            or snapshot.consecutive_failures > 0
            or snapshot.degraded_targets
        ):
            level = "WARN"
        checks.append(
            DoctorCheck(
                level,
                f"{name}.runtime",
                (
                    f"started={snapshot.started} loop_alive={snapshot.loop_alive} "
                    f"last_success_at={_format_datetime(snapshot.last_success_at)} "
                    f"consecutive_failures={snapshot.consecutive_failures} "
                    f"degraded_targets={','.join(snapshot.degraded_targets) or 'none'} "
                    f"last_error={snapshot.last_error or '-'} "
                    f"lock={lock_state} path={lock_path}"
                ),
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
