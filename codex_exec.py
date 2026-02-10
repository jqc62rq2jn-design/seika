from __future__ import annotations

import asyncio
import logging
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

VALID_SANDBOX_MODES = {"read-only", "workspace-write", "danger-full-access"}


@dataclass(frozen=True)
class CodexExecConfig:
    workspace: str
    sandbox: str
    model: str
    timeout_seconds: int
    max_reply_chars: int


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


def _build_command(prompt: str, output_path: Path, config: CodexExecConfig) -> list[str]:
    command = [
        "codex",
        "exec",
        "--cd",
        config.workspace,
        "--sandbox",
        config.sandbox,
        "--skip-git-repo-check",
        "--output-last-message",
        str(output_path),
    ]
    if config.model:
        command.extend(["--model", config.model])
    command.append(prompt)
    return command


async def run_codex_exec(
    *,
    prompt: str,
    config: CodexExecConfig,
    logger: logging.Logger | None = None,
) -> CodexExecResult:
    active_logger = logger or logging.getLogger(__name__)
    run_id = uuid.uuid4().hex[:8]
    sandbox = config.sandbox if config.sandbox in VALID_SANDBOX_MODES else "read-only"
    safe_timeout = max(1, config.timeout_seconds)
    safe_reply_chars = max(100, min(1900, config.max_reply_chars))

    normalized_config = CodexExecConfig(
        workspace=config.workspace,
        sandbox=sandbox,
        model=config.model,
        timeout_seconds=safe_timeout,
        max_reply_chars=safe_reply_chars,
    )

    with tempfile.TemporaryDirectory(prefix=f"seika-codex-{run_id}-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        last_message_path = tmp_path / "last_message.txt"
        stdout_path = tmp_path / "stdout.log"
        stderr_path = tmp_path / "stderr.log"
        command = _build_command(prompt, last_message_path, normalized_config)

        active_logger.info(
            "[codex] start run_id=%s workspace=%s sandbox=%s",
            run_id,
            normalized_config.workspace,
            normalized_config.sandbox,
        )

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
                    timeout=float(normalized_config.timeout_seconds),
                )
                return_code = process.returncode if process.returncode is not None else 1
            except asyncio.TimeoutError:
                timed_out = True
                process.kill()
                await process.wait()
                return_code = process.returncode if process.returncode is not None else 124

        final_message = _normalize_reply(
            _read_text(last_message_path),
            normalized_config.max_reply_chars,
        )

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
            if stderr_tail:
                active_logger.warning(
                    "[codex] failed run_id=%s code=%s stderr_tail=%s",
                    run_id,
                    return_code,
                    stderr_tail,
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

        active_logger.info("[codex] done run_id=%s reply_chars=%s", run_id, len(final_message))
        return CodexExecResult(
            run_id=run_id,
            ok=True,
            final_message=final_message,
            return_code=return_code,
            timed_out=False,
        )
