from __future__ import annotations

import importlib
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from seika_env import first_env
from seika_status import detect_x_feed_lock_state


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

    if config.codex_exec_enabled:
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
        checks.append(DoctorCheck(level, "x_feed.lock", f"{lock_state} path={lock_path}"))
    else:
        checks.append(DoctorCheck("OK", "x_feed.enabled", "x_feed is disabled"))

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

    return checks

