from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import errno
import fcntl
import json
import logging
import os
import shlex
import shutil
import stat
import tempfile
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Awaitable, Callable

from sensitive_masking import mask_sensitive_ids, mask_sensitive_output
from json_state_backup import JSON_STATE_MAX_BYTES, prune_broken_backups_best_effort

VALID_SANDBOX_MODES = {"read-only", "workspace-write", "danger-full-access"}
PUBLIC_CONVERSATION_PERMISSION_PROFILE = "seika-public-talk"
PUBLIC_CONVERSATION_PERMISSION_CONFIG = (
    'permissions.seika-public-talk={filesystem={":minimal"="read",'
    '":workspace_roots"={"."="deny"}},network={enabled=false}}'
)
PUBLIC_CONVERSATION_DISABLED_FEATURES = (
    "apps",
    "goals",
    "hooks",
    "memories",
    "multi_agent",
    "remote_plugin",
    "shell_snapshot",
    "shell_tool",
)
PUBLIC_CONVERSATION_ENV_ALLOWLIST = frozenset(
    {
        "CODEX_HOME",
        "HOME",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "LOGNAME",
        "NODE_EXTRA_CA_CERTS",
        "NO_COLOR",
        "PATH",
        "SHELL",
        "SSL_CERT_DIR",
        "SSL_CERT_FILE",
        "TERM",
        "TMPDIR",
        "TZ",
        "USER",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
    }
)
# Keep the handoff path dormant until we need it again for shorter/unstable Codex runtimes.
TASK_HANDOFF_ENABLED = False
TASK_HANDOFF_RATIO = 2.0 / 3.0
TASK_HANDOFF_NOTICE = (
    "[handoff] 実行時間が上限の2/3に達したため、残タスク整理モードへ移行します。"
)
CODEX_PROMPT_REDACTION = "[codex prompt redacted]"


@dataclass(frozen=True)
class CodexExecConfig:
    workspace: str
    sandbox: str
    model: str
    timeout_seconds: int
    max_reply_chars: int
    thread_state_path: str
    public_conversation: bool = False


@dataclass(frozen=True)
class CodexExecResult:
    run_id: str
    ok: bool
    final_message: str
    progress_message_count: int
    progress_agent_message_count: int
    return_code: int
    timed_out: bool
    usage_tokens: int | None = None


@dataclass
class _CommandStreamState:
    thread_id: str = ""
    messages: list[str] | None = None
    agent_message_count: int = 0
    progress_message_count: int = 0
    usage_tokens: int | None = None

    def __post_init__(self) -> None:
        if self.messages is None:
            self.messages = []

    def build_result(
        self,
        *,
        return_code: int,
        timed_out: bool,
    ) -> tuple[int, bool, str, str, int, int, int | None]:
        return (
            return_code,
            timed_out,
            self.thread_id,
            "\n\n".join(self.messages or []),
            self.progress_message_count,
            self.agent_message_count,
            self.usage_tokens,
        )


def _normalize_reply(text: str) -> str:
    body = (text or "").strip()
    if not body:
        body = "Codexからの最終メッセージが空でした。"
    return body


def _read_tail(path: Path, max_chars: int = 1200) -> str:
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    max_bytes = max_chars * 4
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            payload = handle.read(max_bytes)
    except OSError:
        return ""
    text = payload.decode("utf-8", errors="replace")
    if len(text) <= max_chars:
        return text
    return text[-max_chars:]


def _mask_codex_diagnostic(text: str, prompt: str) -> str:
    """Mask a prompt if a failed CLI invocation repeats it in stderr."""
    safe_text = mask_sensitive_output(text)
    candidates = {prompt, prompt.strip()}
    escaped_prompt = json.dumps(prompt, ensure_ascii=False)[1:-1]
    if escaped_prompt:
        candidates.add(escaped_prompt)
    for candidate in sorted(candidates, key=len, reverse=True):
        if candidate:
            safe_text = safe_text.replace(candidate, CODEX_PROMPT_REDACTION)
    return safe_text


@contextmanager
def _temporary_directory(*, prefix: str):
    try:
        manager = tempfile.TemporaryDirectory(
            prefix=prefix,
            ignore_cleanup_errors=True,
        )
    except TypeError:
        manager = tempfile.TemporaryDirectory(prefix=prefix)
    with manager as tmp_dir:
        yield tmp_dir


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


def _public_conversation_workspace() -> Path:
    get_uid = getattr(os, "getuid", None)
    uid = get_uid() if callable(get_uid) else 0
    return Path(tempfile.gettempdir()) / f"seika-codex-public-{uid}"


def _public_conversation_thread_state_path(path: str) -> str:
    source = Path(path or "data/codex_exec_threads.json").expanduser()
    if source.suffix:
        return str(source.with_name(f"{source.stem}.public{source.suffix}"))
    return str(source.with_name(f"{source.name}.public"))


def isolate_public_conversation_config(config: CodexExecConfig) -> CodexExecConfig:
    """Derive a fail-closed config that cannot share operator filesystem state."""
    thread_state_path = (
        config.thread_state_path
        if config.public_conversation
        else _public_conversation_thread_state_path(config.thread_state_path)
    )
    return replace(
        config,
        workspace=str(_public_conversation_workspace()),
        sandbox="read-only",
        thread_state_path=thread_state_path,
        public_conversation=True,
    )


def _ensure_public_conversation_workspace(path: str) -> None:
    """Create and verify the empty, owner-only workspace used by public chat."""
    workspace = Path(path).expanduser()
    workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
    if workspace.is_symlink():
        raise RuntimeError("public Codex workspace must not be a symlink")

    flags = os.O_RDONLY
    flags |= getattr(os, "O_DIRECTORY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(workspace, flags)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISDIR(metadata.st_mode):
            raise RuntimeError("public Codex workspace must be a directory")
        get_euid = getattr(os, "geteuid", None)
        if callable(get_euid) and metadata.st_uid != get_euid():
            raise RuntimeError("public Codex workspace must be owned by the service user")
        if hasattr(os, "fchmod"):
            os.fchmod(descriptor, 0o700)
    finally:
        os.close(descriptor)

    if any(workspace.iterdir()):
        raise RuntimeError("public Codex workspace must remain empty")


def _public_conversation_process_environment() -> dict[str, str]:
    environment = {
        key: value
        for key, value in os.environ.items()
        if key in PUBLIC_CONVERSATION_ENV_ALLOWLIST and value
    }
    environment.setdefault("HOME", str(Path.home()))
    environment.setdefault("PATH", os.defpath)
    environment["CODEX_NON_INTERACTIVE"] = "1"
    return environment


def _codex_process_environment(config: CodexExecConfig) -> dict[str, str] | None:
    # Both public and operator runs execute model-directed commands. Authentication
    # is loaded from HOME/CODEX_HOME, so unrelated bot/runtime secrets must never be
    # inherited by the child process.
    return _public_conversation_process_environment()


def _extend_public_conversation_options(command: list[str]) -> None:
    command.extend(["--strict-config", "--ignore-user-config", "--ignore-rules"])
    for feature in PUBLIC_CONVERSATION_DISABLED_FEATURES:
        command.extend(["--disable", feature])
    command.extend(
        [
            "--config",
            f'default_permissions="{PUBLIC_CONVERSATION_PERMISSION_PROFILE}"',
            "--config",
            PUBLIC_CONVERSATION_PERMISSION_CONFIG,
            "--config",
            'web_search="disabled"',
            "--config",
            'approval_policy="never"',
            "--config",
            'shell_environment_policy.inherit="none"',
            "--config",
            "allow_login_shell=false",
            "--config",
            "mcp_servers={}",
            "--config",
            "plugins={}",
        ]
    )


def _build_exec_command(
    prompt: str,
    config: CodexExecConfig,
    *,
    image_paths: tuple[str, ...] = (),
) -> list[str]:
    command = [
        "codex",
        "exec",
        "--cd",
        config.workspace,
    ]
    if config.public_conversation:
        _extend_public_conversation_options(command)
    else:
        command.extend(["--sandbox", config.sandbox])
    command.extend(["--skip-git-repo-check", "--json"])
    if config.model:
        command.extend(["--model", config.model])
    for image_path in image_paths:
        if image_path:
            command.extend(["--image", image_path])
    # Keep the prompt out of process argv. Codex treats ``-`` as an explicit
    # request to read the prompt from stdin.
    command.append("-")
    return command


def _build_resume_command(
    prompt: str,
    thread_id: str,
    config: CodexExecConfig,
    *,
    image_paths: tuple[str, ...] = (),
) -> list[str]:
    command = [
        "codex",
        "exec",
        "--cd",
        config.workspace,
    ]
    if not config.public_conversation:
        command.extend(["--sandbox", config.sandbox])
    command.append("resume")
    if config.public_conversation:
        _extend_public_conversation_options(command)
    command.extend(["--json", "--skip-git-repo-check"])
    if config.model:
        command.extend(["--model", config.model])
    for image_path in image_paths:
        if image_path:
            command.extend(["--image", image_path])
    command.append(thread_id)
    # Keep the prompt out of process argv. Codex resume supports stdin when
    # the prompt argument is ``-``.
    command.append("-")
    return command


def _build_task_handoff_prompt() -> str:
    return (
        "実行時間上限に近づいたため、この時点で作業を整理して終了してください。"
        "次の形式で日本語で簡潔に出力してください。\n"
        "完了事項:\n- ...\n"
        "残タスク(優先順):\n1. ...\n2. ...\n"
        "再開時の最初の一手:\n- ..."
    )


def _parse_thread_state_text(raw: str) -> tuple[dict[str, str], bool]:
    raw = (raw or "").strip()
    if not raw:
        return {}, False
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}, True
    if not isinstance(payload, dict):
        return {}, True
    state: dict[str, str] = {}
    for key, value in payload.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        key = key.strip()
        value = value.strip()
        if not key or not value:
            continue
        state[key] = value
    return state, False


def _backup_corrupt_thread_state(path: Path, raw: str) -> Path:
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup_path = path.with_suffix(f"{path.suffix}.broken.{timestamp}")
    counter = 1
    while backup_path.exists():
        backup_path = path.with_suffix(f"{path.suffix}.broken.{timestamp}.{counter}")
        counter += 1
    backup_path.write_text(raw, encoding="utf-8")
    logging.warning(
        "[codex] corrupted thread state moved path=%s backup=%s",
        path,
        backup_path,
    )
    prune_broken_backups_best_effort(path.parent, protected_path=backup_path)
    return backup_path


def _backup_thread_state_file(path: Path) -> Path:
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup_path = path.with_suffix(f"{path.suffix}.broken.{timestamp}")
    counter = 1
    while backup_path.exists():
        backup_path = path.with_suffix(f"{path.suffix}.broken.{timestamp}.{counter}")
        counter += 1
    try:
        with path.open("rb") as source, backup_path.open("wb") as destination:
            shutil.copyfileobj(source, destination, length=1024 * 1024)
    except OSError:
        backup_path.write_text("", encoding="utf-8")
    logging.warning(
        "[codex] oversized thread state moved path=%s backup=%s",
        path,
        backup_path,
    )
    prune_broken_backups_best_effort(path.parent, protected_path=backup_path)
    return backup_path


@contextmanager
def _locked_thread_state_file(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as state_file:
        fcntl.flock(state_file.fileno(), fcntl.LOCK_EX)
        try:
            state_file.seek(0)
            yield state_file
        finally:
            state_file.flush()
            fcntl.flock(state_file.fileno(), fcntl.LOCK_UN)


def _load_thread_state(path: Path) -> dict[str, str]:
    with _locked_thread_state_file(path) as state_file:
        return _load_thread_state_from_file(path, state_file)


def _save_thread_state(state_file, state: dict[str, str]) -> None:
    state_file.seek(0)
    state_file.truncate()
    state_file.write(json.dumps(state, ensure_ascii=False, sort_keys=True))
    state_file.flush()


def _load_thread_state_from_file(path: Path, state_file) -> dict[str, str]:
    state_file.seek(0, 2)
    if state_file.tell() > JSON_STATE_MAX_BYTES:
        _backup_thread_state_file(path)
        _save_thread_state(state_file, {})
        return {}
    state_file.seek(0)
    raw = state_file.read()
    state, corrupted = _parse_thread_state_text(raw)
    if not corrupted:
        return state
    _backup_corrupt_thread_state(path, raw)
    _save_thread_state(state_file, {})
    return {}


def _read_thread_id(path: Path, thread_key: str) -> str:
    if not thread_key:
        return ""
    with _locked_thread_state_file(path) as state_file:
        return _load_thread_state_from_file(path, state_file).get(thread_key, "")


def _write_thread_id(path: Path, thread_key: str, thread_id: str) -> None:
    if not thread_key or not thread_id:
        return
    with _locked_thread_state_file(path) as state_file:
        state = _load_thread_state_from_file(path, state_file)
        state[thread_key] = thread_id
        _save_thread_state(state_file, state)


def _delete_thread_id(path: Path, thread_key: str) -> str:
    normalized_key = (thread_key or "").strip()
    if not normalized_key:
        return ""
    with _locked_thread_state_file(path) as state_file:
        state = _load_thread_state_from_file(path, state_file)
        removed = state.pop(normalized_key, "")
        if not removed:
            return ""
        _save_thread_state(state_file, state)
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


def _nonnegative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _usage_tokens_from_event(payload: dict[str, object]) -> int | None:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None

    total_tokens = _nonnegative_int(usage.get("total_tokens"))
    if total_tokens is not None:
        return total_tokens

    input_tokens = _nonnegative_int(usage.get("input_tokens"))
    output_tokens = _nonnegative_int(usage.get("output_tokens"))
    if input_tokens is None and output_tokens is None:
        return None
    return (input_tokens or 0) + (output_tokens or 0)


def _sum_usage_tokens(*values: int | None) -> int | None:
    known_values = [value for value in values if value is not None]
    if not known_values:
        return None
    return sum(known_values)


def _parse_json_event_line(line: str) -> tuple[str, str, list[str], int, int | None]:
    stripped = line.strip()
    if not stripped:
        return "", "", [], 0, None
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return "", "", [], 0, None
    if not isinstance(payload, dict):
        return "", "", [], 0, None

    event_type = payload.get("type")

    if _is_event_type(event_type, "turn.completed"):
        return "", "", [], 0, _usage_tokens_from_event(payload)

    if _is_event_type(event_type, "thread.started"):
        raw_thread_id = payload.get("thread_id")
        if isinstance(raw_thread_id, str) and raw_thread_id.strip():
            return raw_thread_id.strip(), "", [], 0, None
        return "", "", [], 0, None

    if not (_is_event_type(event_type, "item.started") or _is_event_type(event_type, "item.completed")):
        return "", "", [], 0, None

    item = payload.get("item")
    if not isinstance(item, dict):
        return "", "", [], 0, None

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
            return "", body, progress_messages, 1, None

    return "", "", progress_messages, 0, None


def _normalize_exec_config(config: CodexExecConfig) -> tuple[CodexExecConfig, int, int]:
    sandbox = (
        "read-only"
        if config.public_conversation
        else config.sandbox if config.sandbox in VALID_SANDBOX_MODES else "read-only"
    )
    safe_timeout = max(1, config.timeout_seconds)
    if TASK_HANDOFF_ENABLED:
        first_phase_timeout = max(1, int(safe_timeout * TASK_HANDOFF_RATIO))
        second_phase_timeout = max(0, safe_timeout - first_phase_timeout)
    else:
        first_phase_timeout = safe_timeout
        second_phase_timeout = 0
    thread_state_path = Path(config.thread_state_path).expanduser()
    normalized_config = CodexExecConfig(
        workspace=config.workspace,
        sandbox=sandbox,
        model=config.model,
        timeout_seconds=safe_timeout,
        max_reply_chars=max(100, min(1900, config.max_reply_chars)),
        thread_state_path=str(thread_state_path),
        public_conversation=config.public_conversation,
    )
    return normalized_config, first_phase_timeout, second_phase_timeout


def _select_initial_command(
    *,
    prompt: str,
    config: CodexExecConfig,
    thread_state_path: Path,
    thread_key: str,
    image_paths: tuple[str, ...],
) -> tuple[list[str], str]:
    known_thread_id = _read_thread_id(thread_state_path, thread_key)
    if known_thread_id:
        if image_paths:
            return (
                _build_resume_command(prompt, known_thread_id, config, image_paths=image_paths),
                known_thread_id,
            )
        return _build_resume_command(prompt, known_thread_id, config), known_thread_id
    if image_paths:
        return _build_exec_command(prompt, config, image_paths=image_paths), ""
    return _build_exec_command(prompt, config), ""


async def _run_codex_phase(
    *,
    command: list[str],
    prompt: str,
    config: CodexExecConfig,
    stderr_path: Path,
    timeout_seconds: int,
    on_agent_message: Callable[[str], Awaitable[None]] | None,
    logger: logging.Logger,
) -> tuple[int, bool, str, str, int, int, int | None]:
    return await _run_command(
        command,
        stdin_text=prompt,
        process_env=_codex_process_environment(config),
        stderr_path=stderr_path,
        timeout_seconds=timeout_seconds,
        on_agent_message=on_agent_message,
        logger=logger,
    )


async def _retry_resume_as_exec_if_needed(
    *,
    prompt: str,
    config: CodexExecConfig,
    stderr_path: Path,
    first_phase_timeout: int,
    is_resume: bool,
    known_thread_id: str,
    result: tuple[int, bool, str, str, int, int, int | None],
    on_agent_message: Callable[[str], Awaitable[None]] | None,
    logger: logging.Logger,
    run_id: str,
    image_paths: tuple[str, ...],
) -> tuple[int, bool, str, str, int, int, int | None]:
    return_code, timed_out, _, _, _, _, first_usage_tokens = result
    if not is_resume or timed_out or return_code == 0:
        return result

    stderr_tail = _read_tail(stderr_path)
    safe_stderr_tail = _mask_codex_diagnostic(stderr_tail, prompt)
    if stderr_tail:
        logger.warning(
            "[codex] resume failed run_id=%s thread_id=%s code=%s stderr_tail=%s",
            run_id,
            known_thread_id,
            return_code,
            safe_stderr_tail,
        )
    else:
        logger.warning(
            "[codex] resume failed run_id=%s thread_id=%s code=%s",
            run_id,
            known_thread_id,
            return_code,
        )
    retry_result = await _run_codex_phase(
        command=(
            _build_exec_command(prompt, config, image_paths=image_paths)
            if image_paths
            else _build_exec_command(prompt, config)
        ),
        prompt=prompt,
        config=config,
        stderr_path=stderr_path,
        timeout_seconds=first_phase_timeout,
        on_agent_message=on_agent_message,
        logger=logger,
    )
    return (*retry_result[:-1], _sum_usage_tokens(first_usage_tokens, retry_result[-1]))


async def _run_task_handoff_if_needed(
    *,
    known_thread_id: str,
    thread_id: str,
    parsed_message: str,
    message_count: int,
    agent_message_count: int,
    stderr_path: Path,
    second_phase_timeout: int,
    timed_out: bool,
    return_code: int,
    usage_tokens: int | None,
    config: CodexExecConfig,
    on_agent_message: Callable[[str], Awaitable[None]] | None,
    logger: logging.Logger,
    image_paths: tuple[str, ...],
) -> tuple[int, bool, str, str, int, int, int | None]:
    if not timed_out or second_phase_timeout <= 0:
        return (
            return_code,
            timed_out,
            thread_id,
            parsed_message,
            message_count,
            agent_message_count,
            usage_tokens,
        )

    handoff_thread_id = thread_id or known_thread_id
    if not handoff_thread_id:
        return (
            return_code,
            timed_out,
            thread_id,
            parsed_message,
            message_count,
            agent_message_count,
            usage_tokens,
        )

    if on_agent_message is not None:
        try:
            await on_agent_message(TASK_HANDOFF_NOTICE)
        except Exception:
            logger.warning("[codex] handoff callback failed", exc_info=True)

    handoff_prompt = _build_task_handoff_prompt()
    (
        handoff_return_code,
        handoff_timed_out,
        handoff_thread_id_from_result,
        handoff_parsed_message,
        handoff_message_count,
        handoff_agent_message_count,
        handoff_usage_tokens,
    ) = await _run_codex_phase(
        command=(
            _build_resume_command(
                handoff_prompt,
                handoff_thread_id,
                config,
                image_paths=image_paths,
            )
            if image_paths
            else _build_resume_command(
                handoff_prompt,
                handoff_thread_id,
                config,
            )
        ),
        prompt=handoff_prompt,
        config=config,
        stderr_path=stderr_path,
        timeout_seconds=second_phase_timeout,
        on_agent_message=on_agent_message,
        logger=logger,
    )
    message_count += handoff_message_count
    agent_message_count += handoff_agent_message_count
    usage_tokens = _sum_usage_tokens(usage_tokens, handoff_usage_tokens)
    thread_id = handoff_thread_id_from_result or handoff_thread_id
    if handoff_parsed_message.strip():
        parsed_message = handoff_parsed_message
    if not handoff_timed_out and handoff_return_code == 0:
        return 0, False, thread_id, parsed_message, message_count, agent_message_count, usage_tokens
    return (
        handoff_return_code,
        handoff_timed_out or timed_out,
        thread_id,
        parsed_message,
        message_count,
        agent_message_count,
        usage_tokens,
    )


async def _run_command(
    command: list[str],
    *,
    stdin_text: str,
    process_env: dict[str, str] | None = None,
    stderr_path: Path,
    timeout_seconds: int,
    on_process_started: Callable[[int], None] | None = None,
    on_agent_message: Callable[[str], Awaitable[None]] | None = None,
    logger: logging.Logger | None = None,
) -> tuple[int, bool, str, str, int, int, int | None]:
    active_logger = logger or logging.getLogger(__name__)
    state = _CommandStreamState()
    started_at = asyncio.get_running_loop().time()

    with stderr_path.open("wb") as stderr_file:
        process: asyncio.subprocess.Process | None = None
        try:
            process = await _start_codex_process(
                command=command,
                process_env=process_env,
                stderr_file=stderr_file,
                on_process_started=on_process_started,
                logger=active_logger,
            )
            await _write_process_stdin(process, stdin_text)
            timed_out = await _read_process_stream(
                process=process,
                started_at=started_at,
                timeout_seconds=timeout_seconds,
                state=state,
                on_agent_message=on_agent_message,
                logger=active_logger,
            )
            return_code = await _finalize_process_exit(
                process=process,
                started_at=started_at,
                timeout_seconds=timeout_seconds,
                timed_out=timed_out,
            )
        except asyncio.CancelledError:
            # Ensure we never leave a Codex subprocess behind when a run is cancelled.
            if process is not None and process.returncode is None:
                await _kill_process(process)
            raise
        finally:
            # Explicitly close stdout pipe transport to avoid FD buildup when
            # subprocess lifecycle is abnormal under high load.
            if process is not None and process.stdout is not None:
                transport = getattr(process.stdout, "_transport", None)
                if transport is not None:
                    with contextlib.suppress(Exception):
                        transport.close()
    return state.build_result(return_code=return_code, timed_out=timed_out)


async def _start_codex_process(
    *,
    command: list[str],
    process_env: dict[str, str] | None,
    stderr_file,
    on_process_started: Callable[[int], None] | None,
    logger: logging.Logger,
) -> asyncio.subprocess.Process:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=stderr_file,
        env=process_env,
    )
    if on_process_started is not None and process.pid is not None:
        try:
            on_process_started(int(process.pid))
        except Exception:
            logger.debug("[codex] on_process_started failed", exc_info=True)
    return process


async def _write_process_stdin(process: asyncio.subprocess.Process, text: str) -> None:
    """Send a Codex prompt through a private pipe and close it to signal EOF."""
    assert process.stdin is not None
    try:
        process.stdin.write(text.encode("utf-8"))
        await process.stdin.drain()
    except (BrokenPipeError, ConnectionResetError):
        # The child can exit before consuming stdin (for example, on an
        # unsupported option). Its return code and stderr remain authoritative.
        pass
    finally:
        process.stdin.close()
        with contextlib.suppress(Exception):
            await process.stdin.wait_closed()


def _remaining_timeout(started_at: float, timeout_seconds: int) -> float:
    return float(timeout_seconds) - (asyncio.get_running_loop().time() - started_at)


async def _kill_process(process: asyncio.subprocess.Process) -> int:
    try:
        process.kill()
    except ProcessLookupError:
        pass
    with contextlib.suppress(Exception):
        await process.wait()
    return process.returncode if process.returncode is not None else 124


async def _dispatch_progress_updates(
    progress_updates: list[str],
    *,
    on_agent_message: Callable[[str], Awaitable[None]] | None,
    logger: logging.Logger,
) -> None:
    if on_agent_message is None:
        return
    for progress_update in progress_updates:
        try:
            await on_agent_message(progress_update)
        except Exception:
            logger.warning("[codex] progress callback failed", exc_info=True)


async def _consume_event_line(
    line: str,
    *,
    state: _CommandStreamState,
    on_agent_message: Callable[[str], Awaitable[None]] | None,
    logger: logging.Logger,
) -> None:
    parsed_thread_id, parsed_message, progress_updates, agent_count, usage_tokens = (
        _parse_json_event_line(line)
    )
    if parsed_thread_id:
        state.thread_id = parsed_thread_id
    if progress_updates:
        state.progress_message_count += len(progress_updates)
        await _dispatch_progress_updates(
            progress_updates,
            on_agent_message=on_agent_message,
            logger=logger,
        )
    if parsed_message:
        state.messages = state.messages or []
        state.messages.append(parsed_message)
        state.agent_message_count += agent_count
    if usage_tokens is not None:
        state.usage_tokens = _sum_usage_tokens(state.usage_tokens, usage_tokens)


async def _read_process_stream(
    *,
    process: asyncio.subprocess.Process,
    started_at: float,
    timeout_seconds: int,
    state: _CommandStreamState,
    on_agent_message: Callable[[str], Awaitable[None]] | None,
    logger: logging.Logger,
) -> bool:
    assert process.stdout is not None

    while True:
        remaining = _remaining_timeout(started_at, timeout_seconds)
        if remaining <= 0:
            await _kill_process(process)
            return True
        try:
            raw_line = await asyncio.wait_for(process.stdout.readline(), timeout=remaining)
        except asyncio.TimeoutError:
            await _kill_process(process)
            return True

        if not raw_line:
            return False

        await _consume_event_line(
            raw_line.decode("utf-8", errors="replace"),
            state=state,
            on_agent_message=on_agent_message,
            logger=logger,
        )


async def _finalize_process_exit(
    *,
    process: asyncio.subprocess.Process,
    started_at: float,
    timeout_seconds: int,
    timed_out: bool,
) -> int:
    if timed_out:
        return process.returncode if process.returncode is not None else 124

    remaining = _remaining_timeout(started_at, timeout_seconds)
    if remaining <= 0:
        return await _kill_process(process)
    try:
        await asyncio.wait_for(process.wait(), timeout=remaining)
        return process.returncode if process.returncode is not None else 1
    except asyncio.TimeoutError:
        return await _kill_process(process)


async def run_codex_exec(
    *,
    prompt: str,
    config: CodexExecConfig,
    thread_key: str = "",
    image_paths: tuple[str, ...] = (),
    logger: logging.Logger | None = None,
    on_agent_message: Callable[[str], Awaitable[None]] | None = None,
) -> CodexExecResult:
    active_logger = logger or logging.getLogger(__name__)
    run_id = uuid.uuid4().hex[:8]
    normalized_config, first_phase_timeout, second_phase_timeout = _normalize_exec_config(config)
    safe_timeout = normalized_config.timeout_seconds
    thread_state_path = Path(normalized_config.thread_state_path).expanduser()
    if normalized_config.public_conversation:
        _ensure_public_conversation_workspace(normalized_config.workspace)

    with _temporary_directory(prefix=f"seika-codex-{run_id}-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        stderr_path = tmp_path / "stderr.log"
        command, known_thread_id = _select_initial_command(
            prompt=prompt,
            config=normalized_config,
            thread_state_path=thread_state_path,
            thread_key=thread_key,
            image_paths=tuple(path for path in image_paths if path),
        )
        is_resume = bool(known_thread_id)
        safe_thread_key = mask_sensitive_ids(thread_key) if thread_key else "-"

        active_logger.info(
            "[codex] start run_id=%s workspace=%s sandbox=%s mode=%s thread_key=%s",
            run_id,
            (
                "[isolated-public-workspace]"
                if normalized_config.public_conversation
                else normalized_config.workspace
            ),
            (
                f"permission-profile:{PUBLIC_CONVERSATION_PERMISSION_PROFILE}"
                if normalized_config.public_conversation
                else normalized_config.sandbox
            ),
            "resume" if is_resume else "exec",
            safe_thread_key,
        )

        try:
            (
                return_code,
                timed_out,
                thread_id,
                parsed_message,
                message_count,
                agent_message_count,
                usage_tokens,
            ) = await _run_codex_phase(
                command=command,
                prompt=prompt,
                config=normalized_config,
                stderr_path=stderr_path,
                timeout_seconds=first_phase_timeout,
                on_agent_message=on_agent_message,
                logger=active_logger,
            )
        except Exception as exc:
            if _is_fd_exhaustion_error(exc):
                active_logger.exception(
                    "[codex] FD exhaustion detected run_id=%s; returning controlled failure",
                    run_id,
                )
                return CodexExecResult(
                    run_id=run_id,
                    ok=False,
                    final_message=_normalize_reply("Codex実行に失敗しました: Too many open files"),
                    progress_message_count=0,
                    progress_agent_message_count=0,
                    return_code=1,
                    timed_out=False,
                )
            raise

        (
            return_code,
            timed_out,
            thread_id,
            parsed_message,
            message_count,
            agent_message_count,
            usage_tokens,
        ) = await _retry_resume_as_exec_if_needed(
            prompt=prompt,
            config=normalized_config,
            stderr_path=stderr_path,
            first_phase_timeout=first_phase_timeout,
            is_resume=is_resume,
            known_thread_id=known_thread_id,
            result=(
                return_code,
                timed_out,
                thread_id,
                parsed_message,
                message_count,
                agent_message_count,
                usage_tokens,
            ),
            on_agent_message=on_agent_message,
            logger=active_logger,
            run_id=run_id,
            image_paths=tuple(path for path in image_paths if path),
        )

        (
            return_code,
            timed_out,
            thread_id,
            parsed_message,
            message_count,
            agent_message_count,
            usage_tokens,
        ) = await _run_task_handoff_if_needed(
            known_thread_id=known_thread_id,
            thread_id=thread_id,
            parsed_message=parsed_message,
            message_count=message_count,
            agent_message_count=agent_message_count,
            stderr_path=stderr_path,
            second_phase_timeout=second_phase_timeout,
            timed_out=timed_out,
            return_code=return_code,
            usage_tokens=usage_tokens,
            config=normalized_config,
            on_agent_message=on_agent_message,
            logger=active_logger,
            image_paths=tuple(path for path in image_paths if path),
        )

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
                usage_tokens=usage_tokens,
            )

        if return_code != 0:
            stderr_tail = _read_tail(stderr_path)
            safe_stderr_tail = _mask_codex_diagnostic(stderr_tail, prompt)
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
                usage_tokens=usage_tokens,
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
            usage_tokens=usage_tokens,
        )
