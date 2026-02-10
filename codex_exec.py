from __future__ import annotations

import asyncio
import json
import logging
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from sensitive_masking import mask_sensitive_ids

VALID_SANDBOX_MODES = {"read-only", "workspace-write", "danger-full-access"}


@dataclass(frozen=True)
class CodexExecConfig:
    workspace: str
    sandbox: str
    model: str
    timeout_seconds: int
    max_reply_chars: int
    thread_state_path: str


@dataclass(frozen=True)
class CodexExecResult:
    run_id: str
    ok: bool
    final_message: str
    return_code: int
    timed_out: bool


def _normalize_reply(text: str, max_chars: int) -> str:
    body = (text or "").strip()
    if not body:
        body = "Codexからの最終メッセージが空でした。"

    if max_chars <= 0 or len(body) <= max_chars:
        return body

    suffix = "\n...(truncated)"
    limit = max(0, max_chars - len(suffix))
    return body[:limit].rstrip() + suffix


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _read_tail(path: Path, max_chars: int = 1200) -> str:
    text = _read_text(path)
    if len(text) <= max_chars:
        return text
    return text[-max_chars:]


def _build_exec_command(prompt: str, config: CodexExecConfig) -> list[str]:
    command = [
        "codex",
        "exec",
        "--cd",
        config.workspace,
        "--sandbox",
        config.sandbox,
        "--skip-git-repo-check",
        "--json",
    ]
    if config.model:
        command.extend(["--model", config.model])
    command.append(prompt)
    return command


def _build_resume_command(prompt: str, thread_id: str, config: CodexExecConfig) -> list[str]:
    command = [
        "codex",
        "exec",
        "--cd",
        config.workspace,
        "--sandbox",
        config.sandbox,
        "resume",
        "--json",
        "--skip-git-repo-check",
    ]
    if config.model:
        command.extend(["--model", config.model])
    command.append(thread_id)
    command.append(prompt)
    return command


def _load_thread_state(path: Path) -> dict[str, str]:
    raw = _read_text(path).strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(payload, dict):
        return {}
    state: dict[str, str] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        key = key.strip()
        value = value.strip()
        if not key or not value:
            continue
        state[key] = value
    return state


def _save_thread_state(path: Path, state: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp")
    tmp_path.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )
    tmp_path.replace(path)


def _read_thread_id(path: Path, thread_key: str) -> str:
    if not thread_key:
        return ""
    return _load_thread_state(path).get(thread_key, "")


def _write_thread_id(path: Path, thread_key: str, thread_id: str) -> None:
    if not thread_key or not thread_id:
        return
    state = _load_thread_state(path)
    state[thread_key] = thread_id
    _save_thread_state(path, state)


def _parse_json_events(stdout_path: Path) -> tuple[str, str]:
    thread_id = ""
    final_message = ""
    for line in _read_text(stdout_path).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue

        if payload.get("type") == "thread.started":
            raw_thread_id = payload.get("thread_id")
            if isinstance(raw_thread_id, str) and raw_thread_id.strip():
                thread_id = raw_thread_id.strip()
            continue

        if payload.get("type") != "item.completed":
            continue
        item = payload.get("item")
        if not isinstance(item, dict):
            continue
        if item.get("type") != "agent_message":
            continue
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            final_message = text.strip()
    return thread_id, final_message


async def _run_command(
    command: list[str],
    *,
    stdout_path: Path,
    stderr_path: Path,
    timeout_seconds: int,
) -> tuple[int, bool]:
    timed_out = False
    return_code = 1
    with stdout_path.open("wb") as stdout_file, stderr_path.open("wb") as stderr_file:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=stdout_file,
            stderr=stderr_file,
        )
        try:
            await asyncio.wait_for(
                process.wait(),
                timeout=float(timeout_seconds),
            )
            return_code = process.returncode if process.returncode is not None else 1
        except asyncio.TimeoutError:
            timed_out = True
            process.kill()
            await process.wait()
            return_code = process.returncode if process.returncode is not None else 124
    return return_code, timed_out


async def run_codex_exec(
    *,
    prompt: str,
    config: CodexExecConfig,
    thread_key: str = "",
    logger: logging.Logger | None = None,
) -> CodexExecResult:
    active_logger = logger or logging.getLogger(__name__)
    run_id = uuid.uuid4().hex[:8]
    sandbox = config.sandbox if config.sandbox in VALID_SANDBOX_MODES else "read-only"
    safe_timeout = max(1, config.timeout_seconds)
    safe_reply_chars = max(100, min(1900, config.max_reply_chars))
    thread_state_path = Path(config.thread_state_path).expanduser()

    normalized_config = CodexExecConfig(
        workspace=config.workspace,
        sandbox=sandbox,
        model=config.model,
        timeout_seconds=safe_timeout,
        max_reply_chars=safe_reply_chars,
        thread_state_path=str(thread_state_path),
    )

    with tempfile.TemporaryDirectory(prefix=f"seika-codex-{run_id}-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        stdout_path = tmp_path / "stdout.log"
        stderr_path = tmp_path / "stderr.log"
        known_thread_id = _read_thread_id(thread_state_path, thread_key)
        is_resume = bool(known_thread_id)
        if is_resume:
            command = _build_resume_command(prompt, known_thread_id, normalized_config)
        else:
            command = _build_exec_command(prompt, normalized_config)
        safe_thread_key = mask_sensitive_ids(thread_key) if thread_key else "-"

        active_logger.info(
            "[codex] start run_id=%s workspace=%s sandbox=%s mode=%s thread_key=%s",
            run_id,
            normalized_config.workspace,
            normalized_config.sandbox,
            "resume" if is_resume else "exec",
            safe_thread_key,
        )

        return_code, timed_out = await _run_command(
            command,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            timeout_seconds=normalized_config.timeout_seconds,
        )
        thread_id, parsed_message = _parse_json_events(stdout_path)

        if is_resume and not timed_out and return_code != 0:
            stderr_tail = _read_tail(stderr_path)
            safe_stderr_tail = mask_sensitive_ids(stderr_tail)
            if stderr_tail:
                active_logger.warning(
                    "[codex] resume failed run_id=%s thread_id=%s code=%s stderr_tail=%s",
                    run_id,
                    known_thread_id,
                    return_code,
                    safe_stderr_tail,
                )
            else:
                active_logger.warning(
                    "[codex] resume failed run_id=%s thread_id=%s code=%s",
                    run_id,
                    known_thread_id,
                    return_code,
                )
            command = _build_exec_command(prompt, normalized_config)
            return_code, timed_out = await _run_command(
                command,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
                timeout_seconds=normalized_config.timeout_seconds,
            )
            thread_id, parsed_message = _parse_json_events(stdout_path)

        if not thread_id and known_thread_id:
            thread_id = known_thread_id

        final_message = _normalize_reply(parsed_message, normalized_config.max_reply_chars)

        if timed_out:
            active_logger.warning("[codex] timeout run_id=%s timeout=%ss", run_id, safe_timeout)
            return CodexExecResult(
                run_id=run_id,
                ok=False,
                final_message=final_message,
                return_code=return_code,
                timed_out=True,
            )

        if return_code != 0:
            stderr_tail = _read_tail(stderr_path)
            safe_stderr_tail = mask_sensitive_ids(stderr_tail)
            if stderr_tail:
                active_logger.warning(
                    "[codex] failed run_id=%s code=%s stderr_tail=%s",
                    run_id,
                    return_code,
                    safe_stderr_tail,
                )
            else:
                active_logger.warning("[codex] failed run_id=%s code=%s", run_id, return_code)
            return CodexExecResult(
                run_id=run_id,
                ok=False,
                final_message=final_message,
                return_code=return_code,
                timed_out=False,
            )

        if thread_key and thread_id:
            try:
                _write_thread_id(thread_state_path, thread_key, thread_id)
                active_logger.info(
                    "[codex] thread saved run_id=%s thread_key=%s thread_id=%s",
                    run_id,
                    safe_thread_key,
                    thread_id,
                )
            except OSError:
                active_logger.warning(
                    "[codex] failed to persist thread run_id=%s path=%s",
                    run_id,
                    thread_state_path,
                )

        active_logger.info("[codex] done run_id=%s reply_chars=%s", run_id, len(final_message))
        return CodexExecResult(
            run_id=run_id,
            ok=True,
            final_message=final_message,
            return_code=return_code,
            timed_out=False,
        )
