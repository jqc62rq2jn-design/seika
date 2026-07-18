from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, Optional
from uuid import uuid4

from codex_exec import CodexExecConfig, CodexExecResult, run_codex_exec
from codex_progress_reporter import CodexProgressReporter
from sensitive_masking import mask_sensitive_ids, mask_sensitive_output

SendFn = Callable[[str], Awaitable[None]]
SplitFn = Callable[[str, int], list[str]]
TryAcquireFn = Callable[[str], Awaitable[Optional[object]]]
ReleaseFn = Callable[[str, object], Awaitable[None]]
ExecRunner = Callable[..., Awaitable[CodexExecResult]]
LifecycleHook = Callable[[str], Awaitable[None]]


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
    output_mode: str,
    lock_try_acquire: TryAcquireFn,
    lock_release: ReleaseFn,
    exec_config: CodexExecConfig,
    logger: logging.Logger,
    typing_cm: Any | None = None,
    exec_runner: ExecRunner = run_codex_exec,
    on_started: LifecycleHook | None = None,
    on_finished: LifecycleHook | None = None,
    image_paths: tuple[str, ...] = (),
) -> None:
    def with_tag(tag: str, text: str) -> str:
        return f"{tag} {text}"

    async def send_tagged(tag: str, text: str) -> None:
        await send_text(with_tag(tag, text))

    async def send_tagged_chunks(tag: str, text: str) -> None:
        chunks = split_message(text, max_reply_chars)
        for chunk in chunks:
            await send_text(with_tag(tag, chunk))

    progress_reporter = CodexProgressReporter(
        send_progress=lambda text: send_tagged_chunks("[途中経過]", text),
        send_command=lambda text: send_tagged_chunks("[コード実行]", text),
    )

    acquired_lock = await lock_try_acquire(thread_key)
    if acquired_lock is None:
        await send_tagged("[受付]", lock_busy_message)
        return
    request_id = uuid4().hex[:12]
    lifecycle_started = False
    final_report_delivered = False

    if on_started is not None:
        try:
            await on_started(request_id)
            lifecycle_started = True
        except Exception:
            logger.exception("[%s] codex lifecycle start failed user_id=%s", log_key, user_id)

    async def on_progress(agent_message: str) -> None:
        await progress_reporter.handle_agent_message(
            agent_message,
            output_mode=output_mode,
        )

    active_typing_cm = typing_cm if typing_cm is not None else _noop_typing()

    try:
        async with active_typing_cm:
            try:
                result = await exec_runner(
                    prompt=prompt,
                    config=exec_config,
                    thread_key=thread_key,
                    image_paths=image_paths,
                    logger=logger,
                    on_agent_message=on_progress,
                )
            except asyncio.CancelledError:
                logger.info("[%s] codex cancelled user_id=%s thread_key=%s", log_key, user_id, mask_sensitive_ids(thread_key))
                await progress_reporter.flush_pending_progress()
                await send_tagged("[最終報告]", "codexジョブを中断しました。")
                final_report_delivered = True
                return
            except Exception:
                logger.exception("[%s] codex crashed user_id=%s", log_key, user_id)
                await progress_reporter.flush_pending_progress()
                await send_tagged("[最終報告]", "codexジョブの実行に失敗しました。")
                final_report_delivered = True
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
                masked_reply = mask_sensitive_output(result.final_message)
                await progress_reporter.flush_pending_progress(final_text=masked_reply)
                await send_tagged_chunks("[最終報告]", masked_reply)
                final_report_delivered = True
                return

            logger.warning(
                "[%s] codex failed run_id=%s user_id=%s code=%s timeout=%s",
                log_key,
                result.run_id,
                user_id,
                result.return_code,
                result.timed_out,
            )
            await progress_reporter.flush_pending_progress()
            if result.timed_out:
                await send_tagged("[最終報告]", f"codexジョブがタイムアウトしました。run_id={result.run_id}")
                final_report_delivered = True
                return

            await send_tagged("[最終報告]", f"codexジョブが失敗しました。run_id={result.run_id}")
            final_report_delivered = True
    finally:
        if lifecycle_started and final_report_delivered and on_finished is not None:
            try:
                await on_finished(request_id)
            except Exception:
                logger.exception(
                    "[%s] codex lifecycle finish failed user_id=%s request_id=%s",
                    log_key,
                    user_id,
                    request_id,
                )
        await lock_release(thread_key, acquired_lock)
