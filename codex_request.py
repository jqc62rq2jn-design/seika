from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from codex_exec import CodexExecConfig, CodexExecResult, run_codex_exec
from sensitive_masking import mask_sensitive_ids

SendFn = Callable[[str], Awaitable[None]]
SplitFn = Callable[[str, int], list[str]]
TryAcquireFn = Callable[[str], Awaitable[object | None]]
ReleaseFn = Callable[[str, object], Awaitable[None]]
ExecRunner = Callable[..., Awaitable[CodexExecResult]]
RequestLifecycleFn = Callable[[str], Awaitable[None]]


@asynccontextmanager
async def _noop_typing() -> Any:
    yield


def validate_codex_prompt(
    *,
    prompt_raw: str,
    max_prompt_chars: int,
    empty_message: str,
) -> tuple[str | None, str | None]:
    prompt = (prompt_raw or "").strip()
    if not prompt:
        return None, empty_message
    if len(prompt) > max_prompt_chars:
        return None, (
            "prompt が長すぎます。"
            f" {max_prompt_chars} 文字以内で指定してください。"
        )
    return prompt, None


async def run_codex_request(
    *,
    log_key: str,
    user_id: int,
    prompt: str,
    thread_key: str,
    lock_busy_message: str,
    send_text: SendFn,
    split_message: SplitFn,
    max_reply_chars: int,
    lock_try_acquire: TryAcquireFn,
    lock_release: ReleaseFn,
    exec_config: CodexExecConfig,
    logger: logging.Logger,
    typing_cm: Any | None = None,
    exec_runner: ExecRunner = run_codex_exec,
    request_id: str | None = None,
    on_started: RequestLifecycleFn | None = None,
    on_finished: RequestLifecycleFn | None = None,
) -> None:
    acquired_lock = await lock_try_acquire(thread_key)
    if acquired_lock is None:
        await send_text(lock_busy_message)
        return

    current_request_id = (request_id or uuid.uuid4().hex[:8]).strip()
    started = False

    async def on_progress(agent_message: str) -> None:
        masked = mask_sensitive_ids(agent_message)
        chunks = split_message(masked, max_reply_chars)
        for chunk in chunks:
            await send_text(chunk)

    active_typing_cm = typing_cm if typing_cm is not None else _noop_typing()

    try:
        if on_started is not None:
            try:
                await on_started(current_request_id)
            except Exception:
                logger.warning(
                    "[%s] failed to mark request start request_id=%s",
                    log_key,
                    current_request_id,
                    exc_info=True,
                )
            else:
                started = True

        await send_text(f"codexジョブを受け付けました。request_id={current_request_id}")

        async with active_typing_cm:
            try:
                result = await exec_runner(
                    prompt=prompt,
                    config=exec_config,
                    thread_key=thread_key,
                    logger=logger,
                    on_agent_message=on_progress,
                )
            except Exception:
                logger.exception("[%s] codex crashed user_id=%s", log_key, user_id)
                await send_text("codexジョブの実行に失敗しました。")
                return

            if result.ok:
                logger.info(
                    "[%s] codex completed run_id=%s user_id=%s chars=%s progress_msgs=%s",
                    log_key,
                    result.run_id,
                    user_id,
                    len(result.final_message),
                    result.progress_message_count,
                )
                if result.progress_agent_message_count == 0:
                    masked_reply = mask_sensitive_ids(result.final_message)
                    chunks = split_message(masked_reply, max_reply_chars)
                    for chunk in chunks:
                        await send_text(chunk)
                return

            logger.warning(
                "[%s] codex failed run_id=%s user_id=%s code=%s timeout=%s",
                log_key,
                result.run_id,
                user_id,
                result.return_code,
                result.timed_out,
            )
            if result.timed_out:
                await send_text(f"codexジョブがタイムアウトしました。run_id={result.run_id}")
                return

            await send_text(f"codexジョブが失敗しました。run_id={result.run_id}")
    finally:
        if started and on_finished is not None:
            try:
                await on_finished(current_request_id)
            except Exception:
                logger.warning(
                    "[%s] failed to mark request finish request_id=%s",
                    log_key,
                    current_request_id,
                    exc_info=True,
                )
        await lock_release(thread_key, acquired_lock)
