from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shlex
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from sensitive_masking import mask_sensitive_ids

VALID_SANDBOX_MODES = {"read-only", "workspace-write", "danger-full-access"}
TASK_HANDOFF_RATIO = 2.0 / 3.0
TASK_HANDOFF_NOTICE = (
    "[handoff] 実行時間が上限の2/3に達したため、残タスク整理モードへ移行します。"
)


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
    progress_message_count: int
    progress_agent_message_count: int
    return_code: int
    timed_out: bool


def _normalize_reply(text: str) -> str:
    body = (text or "").strip()
    if not body:
        body = "Codexからの最終メッセージが空でした。"
    return body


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


def _build_task_handoff_prompt() -> str:
    return (
        "実行時間上限に近づいたため、この時点で作業を整理して終了してください。"
        "次の形式で日本語で簡潔に出力してください。\n"
        "完了事項:\n- ...\n"
        "残タスク(優先順):\n1. ...\n2. ...\n"
        "再開時の最初の一手:\n- ..."
    )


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


def _delete_thread_id(path: Path, thread_key: str) -> str:
    normalized_key = (thread_key or "").strip()
    if not normalized_key:
        return ""
    state = _load_thread_state(path)
    removed = state.pop(normalized_key, "")
    if not removed:
        return ""
    if state:
        _save_thread_state(path, state)
    else:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
    return removed


def read_saved_thread_id(*, thread_state_path: str, thread_key: str) -> str:
    return _read_thread_id(Path(thread_state_path).expanduser(), thread_key)


def reset_saved_thread_id(*, thread_state_path: str, thread_key: str) -> str:
    return _delete_thread_id(Path(thread_state_path).expanduser(), thread_key)


def _command_preview(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            else:
                parts.append(str(item))
        return shlex.join(parts).strip()
    return ""


def _find_command_candidate(payload: object) -> str:
    if isinstance(payload, dict):
        for key in ("command", "cmd", "argv", "args"):
            value = payload.get(key)
            preview = _command_preview(value)
            if preview:
                return preview
        for key in (
            "input",
            "arguments",
            "params",
            "call",
            "tool_input",
            "metadata",
            "payload",
            "data",
        ):
            preview = _find_command_candidate(payload.get(key))
            if preview:
                return preview
    if isinstance(payload, list):
        for item in payload:
            preview = _find_command_candidate(item)
            if preview:
                return preview
    return ""


def _is_event_type(event_type: object, exact: str) -> bool:
    if not isinstance(event_type, str):
        return False
    normalized = event_type.strip()
    return normalized == exact or normalized.endswith(f".{exact}")


def _has_command_marker(payload: object) -> bool:
    markers = ("exec_command", "shell", "bash", "terminal", "command")
    if isinstance(payload, dict):
        for key in ("type", "name", "tool", "tool_name", "function", "function_name"):
            value = payload.get(key)
            if isinstance(value, str):
                lowered = value.strip().lower()
                if lowered and any(marker in lowered for marker in markers):
                    return True
        for value in payload.values():
            if _has_command_marker(value):
                return True
    if isinstance(payload, list):
        for item in payload:
            if _has_command_marker(item):
                return True
    return False


def _is_command_item(item: dict[str, object]) -> bool:
    if _find_command_candidate(item):
        return True
    return _has_command_marker(item)


def _parse_json_event_line(line: str) -> tuple[str, str, list[str], int]:
    stripped = line.strip()
    if not stripped:
        return "", "", [], 0
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return "", "", [], 0
    if not isinstance(payload, dict):
        return "", "", [], 0

    event_type = payload.get("type")

    if _is_event_type(event_type, "thread.started"):
        raw_thread_id = payload.get("thread_id")
        if isinstance(raw_thread_id, str) and raw_thread_id.strip():
            return raw_thread_id.strip(), "", [], 0
        return "", "", [], 0

    if not (_is_event_type(event_type, "item.started") or _is_event_type(event_type, "item.completed")):
        return "", "", [], 0

    item = payload.get("item")
    if not isinstance(item, dict):
        return "", "", [], 0

    progress_messages: list[str] = []
    item_type = item.get("type")

    if _is_event_type(event_type, "item.started") and _is_command_item(item):
        command_preview = _find_command_candidate(item)
        if command_preview:
            progress_messages.append(f"[command] {command_preview}")

    if _is_event_type(event_type, "item.completed") and item_type == "agent_message":
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            body = text.strip()
            progress_messages.append(body)
            return "", body, progress_messages, 1

    return "", "", progress_messages, 0


async def _run_command(
    command: list[str],
    *,
    stderr_path: Path,
    timeout_seconds: int,
    on_process_started: Callable[[int], None] | None = None,
    on_agent_message: Callable[[str], Awaitable[None]] | None = None,
    logger: logging.Logger | None = None,
) -> tuple[int, bool, str, str, int, int]:
    timed_out = False
    return_code = 1
    thread_id = ""
    messages: list[str] = []
    agent_message_count = 0
    progress_message_count = 0
    active_logger = logger or logging.getLogger(__name__)
    start = asyncio.get_running_loop().time()

    with stderr_path.open("wb") as stderr_file:
        process: asyncio.subprocess.Process | None = None
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=stderr_file,
            )
            assert process.stdout is not None
            if on_process_started is not None and process.pid is not None:
                try:
                    on_process_started(int(process.pid))
                except Exception:
                    active_logger.debug("[codex] on_process_started failed", exc_info=True)

            while True:
                remaining = float(timeout_seconds) - (asyncio.get_running_loop().time() - start)
                if remaining <= 0:
                    timed_out = True
                    process.kill()
                    await process.wait()
                    return_code = process.returncode if process.returncode is not None else 124
                    break
                try:
                    raw_line = await asyncio.wait_for(process.stdout.readline(), timeout=remaining)
                except asyncio.TimeoutError:
                    timed_out = True
                    process.kill()
                    await process.wait()
                    return_code = process.returncode if process.returncode is not None else 124
                    break

                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace")
                parsed_thread_id, parsed_message, progress_updates, agent_count = _parse_json_event_line(
                    line
                )
                if parsed_thread_id:
                    thread_id = parsed_thread_id
                if progress_updates:
                    progress_message_count += len(progress_updates)
                    if on_agent_message is not None:
                        for progress_update in progress_updates:
                            try:
                                await on_agent_message(progress_update)
                            except Exception:
                                active_logger.warning("[codex] progress callback failed", exc_info=True)
                if parsed_message:
                    messages.append(parsed_message)
                    agent_message_count += agent_count

            if not timed_out:
                remaining = float(timeout_seconds) - (asyncio.get_running_loop().time() - start)
                if remaining <= 0:
                    timed_out = True
                    process.kill()
                    await process.wait()
                    return_code = process.returncode if process.returncode is not None else 124
                else:
                    try:
                        await asyncio.wait_for(process.wait(), timeout=remaining)
                        return_code = process.returncode if process.returncode is not None else 1
                    except asyncio.TimeoutError:
                        timed_out = True
                        process.kill()
                        await process.wait()
                        return_code = process.returncode if process.returncode is not None else 124
        except asyncio.CancelledError:
            # Ensure we never leave a Codex subprocess behind when a run is cancelled.
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                with contextlib.suppress(Exception):
                    await process.wait()
            raise
    return (
        return_code,
        timed_out,
        thread_id,
        "\n\n".join(messages),
        progress_message_count,
        agent_message_count,
    )


async def run_codex_exec(
    *,
    prompt: str,
    config: CodexExecConfig,
    thread_key: str = "",
    logger: logging.Logger | None = None,
    on_agent_message: Callable[[str], Awaitable[None]] | None = None,
) -> CodexExecResult:
    active_logger = logger or logging.getLogger(__name__)
    run_id = uuid.uuid4().hex[:8]
    sandbox = config.sandbox if config.sandbox in VALID_SANDBOX_MODES else "read-only"
    safe_timeout = max(1, config.timeout_seconds)
    first_phase_timeout = max(1, int(safe_timeout * TASK_HANDOFF_RATIO))
    second_phase_timeout = max(0, safe_timeout - first_phase_timeout)
    thread_state_path = Path(config.thread_state_path).expanduser()

    normalized_config = CodexExecConfig(
        workspace=config.workspace,
        sandbox=sandbox,
        model=config.model,
        timeout_seconds=safe_timeout,
        max_reply_chars=max(100, min(1900, config.max_reply_chars)),
        thread_state_path=str(thread_state_path),
    )

    with tempfile.TemporaryDirectory(prefix=f"seika-codex-{run_id}-") as tmp_dir:
        tmp_path = Path(tmp_dir)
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

        (
            return_code,
            timed_out,
            thread_id,
            parsed_message,
            message_count,
            agent_message_count,
        ) = await _run_command(
            command,
            stderr_path=stderr_path,
            timeout_seconds=first_phase_timeout,
            on_agent_message=on_agent_message,
            logger=active_logger,
        )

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
            (
                return_code,
                timed_out,
                thread_id,
                parsed_message,
                message_count,
                agent_message_count,
            ) = await _run_command(
                command,
                stderr_path=stderr_path,
                timeout_seconds=first_phase_timeout,
                on_agent_message=on_agent_message,
                logger=active_logger,
            )

        if timed_out and second_phase_timeout > 0:
            handoff_thread_id = thread_id or known_thread_id
            if handoff_thread_id:
                if on_agent_message is not None:
                    try:
                        await on_agent_message(TASK_HANDOFF_NOTICE)
                    except Exception:
                        active_logger.warning("[codex] handoff callback failed", exc_info=True)
                handoff_command = _build_resume_command(
                    _build_task_handoff_prompt(),
                    handoff_thread_id,
                    normalized_config,
                )
                (
                    handoff_return_code,
                    handoff_timed_out,
                    handoff_thread_id_from_result,
                    handoff_parsed_message,
                    handoff_message_count,
                    handoff_agent_message_count,
                ) = await _run_command(
                    handoff_command,
                    stderr_path=stderr_path,
                    timeout_seconds=second_phase_timeout,
                    on_agent_message=on_agent_message,
                    logger=active_logger,
                )
                message_count += handoff_message_count
                agent_message_count += handoff_agent_message_count
                if handoff_thread_id_from_result:
                    thread_id = handoff_thread_id_from_result
                else:
                    thread_id = handoff_thread_id

                if handoff_parsed_message.strip():
                    parsed_message = handoff_parsed_message
                if not handoff_timed_out and handoff_return_code == 0:
                    timed_out = False
                    return_code = 0
                else:
                    timed_out = handoff_timed_out or timed_out
                    return_code = handoff_return_code

        if not thread_id and known_thread_id:
            thread_id = known_thread_id

        final_message = _normalize_reply(parsed_message)

        if timed_out:
            active_logger.warning("[codex] timeout run_id=%s timeout=%ss", run_id, safe_timeout)
            return CodexExecResult(
                run_id=run_id,
                ok=False,
                final_message=final_message,
                progress_message_count=message_count,
                progress_agent_message_count=agent_message_count,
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
                progress_message_count=message_count,
                progress_agent_message_count=agent_message_count,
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
            progress_message_count=message_count,
            progress_agent_message_count=agent_message_count,
            return_code=return_code,
            timed_out=False,
        )
