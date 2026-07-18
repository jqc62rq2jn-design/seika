from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from codex_exec import CodexExecConfig, CodexExecResult
from codex_request import run_codex_request, validate_codex_prompt
from codex_restart_notifier import CodexRestartNotifier


class CodexRequestTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="",
            timeout_seconds=30,
            max_reply_chars=1800,
            thread_state_path="/tmp/threads.json",
        )
        self.logger = logging.getLogger("test_codex_request")

    def test_validate_codex_prompt_rejects_empty(self) -> None:
        prompt, error = validate_codex_prompt(
            prompt_raw="   ",
            max_prompt_chars=100,
            empty_message="empty",
        )
        self.assertIsNone(prompt)
        self.assertEqual(error, "empty")

    def test_validate_codex_prompt_rejects_too_long(self) -> None:
        prompt, error = validate_codex_prompt(
            prompt_raw="x" * 6,
            max_prompt_chars=5,
            empty_message="empty",
        )
        self.assertIsNone(prompt)
        self.assertIn("prompt が長すぎます。", error or "")

    async def test_run_codex_request_sends_busy_message_when_locked(self) -> None:
        sent: list[str] = []
        released: list[tuple[str, object]] = []

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return None

        async def release(key: str, lock: object) -> None:
            released.append((key, lock))

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
        )

        self.assertEqual(sent, ["[受付] busy"])
        self.assertEqual(released, [])

    async def test_run_codex_request_emits_progress_and_final_report(self) -> None:
        sent: list[str] = []
        released: list[tuple[str, object]] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(key: str, acquired_lock: object) -> None:
            released.append((key, acquired_lock))

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("progress")
            return CodexExecResult(
                run_id="run-1",
                ok=True,
                final_message="final",
                progress_message_count=1,
                progress_agent_message_count=1,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(
            sent,
            [
                "[途中経過] progress",
                "[最終報告] final",
            ],
        )
        self.assertEqual(released, [("channel:1", lock)])

    async def test_run_codex_request_masks_runtime_secret_in_progress_and_final(self) -> None:
        sent: list[str] = []
        lock = object()
        secret = "direct-runtime-secret-sentinel"

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_key: str, _lock: object) -> None:
            return None

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            await kwargs["on_agent_message"](f"progress {secret}")
            return CodexExecResult(
                run_id="run-secret",
                ok=True,
                final_message=f"final {secret}",
                progress_message_count=1,
                progress_agent_message_count=1,
                return_code=0,
                timed_out=False,
            )

        with patch.dict(os.environ, {"JOIN_TOKEN": secret}, clear=False):
            await run_codex_request(
                log_key="test",
                user_id=1,
                prompt="hello",
                thread_key="channel:1",
                lock_busy_message="busy",
                send_text=send_text,
                split_message=lambda text, _: [text],
                max_reply_chars=1800,
                output_mode="stream",
                lock_try_acquire=try_acquire,
                lock_release=release,
                exec_config=self.config,
                logger=self.logger,
                exec_runner=exec_runner,
            )

        self.assertEqual(
            sent,
            [
                "[途中経過] progress [secret_masked]",
                "[最終報告] final [secret_masked]",
            ],
        )

    async def test_run_codex_request_passes_image_paths_to_exec_runner(self) -> None:
        sent: list[str] = []
        released: list[tuple[str, object]] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(key: str, acquired_lock: object) -> None:
            released.append((key, acquired_lock))

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            self.assertEqual(kwargs["image_paths"], ("/tmp/photo.png",))
            return CodexExecResult(
                run_id="run-image",
                ok=True,
                final_message="final",
                progress_message_count=0,
                progress_agent_message_count=0,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
            image_paths=("/tmp/photo.png",),
        )

        self.assertEqual(sent, ["[最終報告] final"])
        self.assertEqual(released, [("channel:1", lock)])

    async def test_run_codex_request_final_only_suppresses_progress(self) -> None:
        sent: list[str] = []
        released: list[tuple[str, object]] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(key: str, acquired_lock: object) -> None:
            released.append((key, acquired_lock))

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("progress")
            await on_agent_message("[command] ls")
            return CodexExecResult(
                run_id="run-final-only",
                ok=True,
                final_message="final",
                progress_message_count=2,
                progress_agent_message_count=1,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="final-only",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(sent, ["[最終報告] final"])
        self.assertEqual(released, [("channel:1", lock)])

    async def test_run_codex_request_skips_duplicate_plain_progress_matching_final(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("same")
            return CodexExecResult(
                run_id="run-dup",
                ok=True,
                final_message="same",
                progress_message_count=1,
                progress_agent_message_count=1,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(
            sent,
            [
                "[最終報告] same",
            ],
        )

    async def test_run_codex_request_suppresses_repeated_plain_progress_matching_final(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("same")
            await on_agent_message("same")
            return CodexExecResult(
                run_id="run-dup-repeat",
                ok=True,
                final_message="same",
                progress_message_count=2,
                progress_agent_message_count=2,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(sent, ["[最終報告] same"])

    async def test_run_codex_request_suppresses_handoff_matching_final(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("[handoff] same")
            return CodexExecResult(
                run_id="run-handoff-dup",
                ok=True,
                final_message="same",
                progress_message_count=1,
                progress_agent_message_count=0,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(sent, ["[最終報告] same"])

    async def test_run_codex_request_keeps_pending_progress_buffered_across_command(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("same")
            await on_agent_message("[command] echo hello")
            return CodexExecResult(
                run_id="run-buffered-command",
                ok=True,
                final_message="same",
                progress_message_count=2,
                progress_agent_message_count=1,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(
            sent,
            [
                "[コード実行] echo hello",
                "[最終報告] same",
            ],
        )

    async def test_run_codex_request_keeps_intermediate_plain_progress(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("draft")
            await on_agent_message("final")
            return CodexExecResult(
                run_id="run-keep",
                ok=True,
                final_message="final",
                progress_message_count=2,
                progress_agent_message_count=2,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(
            sent,
            [
                "[途中経過] draft",
                "[最終報告] final",
            ],
        )

    async def test_run_codex_request_sends_final_when_no_progress(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**_: object) -> CodexExecResult:
            return CodexExecResult(
                run_id="run-2",
                ok=True,
                final_message="final only",
                progress_message_count=0,
                progress_agent_message_count=0,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(
            sent,
            [
                "[最終報告] final only",
            ],
        )

    async def test_run_codex_request_sends_timeout_message(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**_: object) -> CodexExecResult:
            return CodexExecResult(
                run_id="run-timeout",
                ok=False,
                final_message="",
                progress_message_count=0,
                progress_agent_message_count=0,
                return_code=124,
                timed_out=True,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(
            sent,
            [
                "[最終報告] codexジョブがタイムアウトしました。run_id=run-timeout",
            ],
        )

    async def test_run_codex_request_sends_cancel_message_and_releases_lock(self) -> None:
        sent: list[str] = []
        released: list[tuple[str, object]] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(key: str, acquired_lock: object) -> None:
            released.append((key, acquired_lock))

        async def exec_runner(**_: object) -> CodexExecResult:
            raise asyncio.CancelledError()

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(sent, ["[最終報告] codexジョブを中断しました。"])
        self.assertEqual(released, [("channel:1", lock)])

    async def test_run_codex_request_tags_command_progress(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("[command] echo hello")
            return CodexExecResult(
                run_id="run-cmd",
                ok=True,
                final_message="done",
                progress_message_count=1,
                progress_agent_message_count=0,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(
            sent,
            [
                "[コード実行] echo hello",
                "[最終報告] done",
            ],
        )

    async def test_run_codex_request_tags_handoff_progress(self) -> None:
        sent: list[str] = []
        lock = object()

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**kwargs: object) -> CodexExecResult:
            on_agent_message = kwargs["on_agent_message"]
            await on_agent_message("[handoff] 残タスク整理モードへ移行します。")
            return CodexExecResult(
                run_id="run-handoff",
                ok=True,
                final_message="完了事項...",
                progress_message_count=1,
                progress_agent_message_count=0,
                return_code=0,
                timed_out=False,
            )

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
        )

        self.assertEqual(
            sent,
            [
                "[途中経過] 残タスク整理モードへ移行します。",
                "[最終報告] 完了事項...",
            ],
        )

    async def test_run_codex_request_calls_lifecycle_hooks(self) -> None:
        sent: list[str] = []
        lock = object()
        started_ids: list[str] = []
        finished_ids: list[str] = []

        async def send_text(text: str) -> None:
            sent.append(text)

        async def try_acquire(_: str) -> object | None:
            return lock

        async def release(_: str, __: object) -> None:
            return

        async def exec_runner(**_: object) -> CodexExecResult:
            return CodexExecResult(
                run_id="run-hooks",
                ok=True,
                final_message="done",
                progress_message_count=0,
                progress_agent_message_count=0,
                return_code=0,
                timed_out=False,
            )

        async def on_started(request_id: str) -> None:
            started_ids.append(request_id)

        async def on_finished(request_id: str) -> None:
            finished_ids.append(request_id)

        await run_codex_request(
            log_key="test",
            user_id=1,
            prompt="hello",
            thread_key="channel:1",
            lock_busy_message="busy",
            send_text=send_text,
            split_message=lambda text, _: [text],
            max_reply_chars=1800,
            output_mode="stream",
            lock_try_acquire=try_acquire,
            lock_release=release,
            exec_config=self.config,
            logger=self.logger,
            exec_runner=exec_runner,
            on_started=on_started,
            on_finished=on_finished,
        )

        self.assertEqual(sent, ["[最終報告] done"])
        self.assertEqual(len(started_ids), 1)
        self.assertEqual(finished_ids, started_ids)
        self.assertTrue(started_ids[0])

    async def test_run_codex_request_keeps_restart_notice_when_final_send_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "codex_notices.json"
            notifier = CodexRestartNotifier(str(notice_path))
            lock = object()
            released: list[tuple[str, object]] = []
            finished_ids: list[str] = []

            async def send_text(_text: str) -> None:
                raise RuntimeError("send boom")

            async def try_acquire(_thread_key: str) -> object:
                return lock

            async def release(thread_key: str, acquired: object) -> None:
                released.append((thread_key, acquired))

            async def exec_runner(**_kwargs: object) -> CodexExecResult:
                return CodexExecResult(
                    run_id="run-send-failure",
                    ok=True,
                    final_message="done",
                    progress_message_count=0,
                    progress_agent_message_count=0,
                    return_code=0,
                    timed_out=False,
                )

            async def on_started(request_id: str) -> None:
                await notifier.mark_started(
                    request_id=request_id,
                    source="dm_codex",
                    user_id=1,
                    destination="dm",
                )

            async def on_finished(request_id: str) -> None:
                finished_ids.append(request_id)
                await notifier.mark_finished(request_id)

            with self.assertRaisesRegex(RuntimeError, "send boom"):
                await run_codex_request(
                    log_key="test",
                    user_id=1,
                    prompt="hello",
                    thread_key="user:1",
                    lock_busy_message="busy",
                    send_text=send_text,
                    split_message=lambda text, _: [text],
                    max_reply_chars=1800,
                    output_mode="stream",
                    lock_try_acquire=try_acquire,
                    lock_release=release,
                    exec_config=self.config,
                    logger=self.logger,
                    exec_runner=exec_runner,
                    on_started=on_started,
                    on_finished=on_finished,
                )

            saved = json.loads(notice_path.read_text(encoding="utf-8"))
            self.assertEqual(len(saved), 1)
            self.assertEqual(next(iter(saved.values()))["source"], "dm_codex")
            self.assertEqual(finished_ids, [])
            self.assertEqual(released, [("user:1", lock)])
