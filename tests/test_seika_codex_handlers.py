from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from codex_job_queue import CodexJobEnqueueResult
from seika_codex_handlers import SeikaCodexHandlerDeps, SeikaCodexHandlers
from tests.test_support import MINIMAL_PNG_BYTES


MENTION_TOKENS = (
    "@everyone",
    "@here",
    "<@123456789012345678>",
    "<@!123456789012345678>",
    "<@&123456789012345678>",
    "<#123456789012345678>",
)


class _TypingContext:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _FakeChannel:
    def __init__(self, channel_id: int) -> None:
        self.id = channel_id
        self.send = AsyncMock()
        self.fetch_message = AsyncMock()

    def typing(self) -> _TypingContext:
        return _TypingContext()


class _FakeMessage:
    def __init__(self, *, author_id: int, channel_id: int, content: str) -> None:
        self.author = SimpleNamespace(id=author_id)
        self.channel = _FakeChannel(channel_id)
        self.content = content
        self.mentions = []
        self.attachments = []
        self.reference = None
        self.attachments = []
        self.reference = None
        self.id = None


class _FakeInteractionResponse:
    def __init__(self) -> None:
        self.send_message = AsyncMock()
        self.defer = AsyncMock()


class _FakeInteraction:
    def __init__(self, *, user_id: int, channel_id: int | None) -> None:
        self.user = SimpleNamespace(id=user_id)
        self.channel_id = channel_id
        self.response = _FakeInteractionResponse()
        self.followup = SimpleNamespace(send=AsyncMock())


class SeikaCodexHandlersTests(unittest.IsolatedAsyncioTestCase):
    def _assert_safe_generated_send(self, send: AsyncMock) -> None:
        send.assert_awaited_once()
        content = send.await_args.args[0]
        for token in MENTION_TOKENS:
            self.assertNotIn(token, content)
        allowed_mentions = send.await_args.kwargs["allowed_mentions"]
        self.assertFalse(allowed_mentions.everyone)
        self.assertFalse(allowed_mentions.users)
        self.assertFalse(allowed_mentions.roles)
        self.assertFalse(allowed_mentions.replied_user)

    def _build_handler(
        self,
        *,
        enqueue_result: CodexJobEnqueueResult,
        is_operator=lambda _user_id: True,
        allow_talk_direct_mention=None,
        codex_worker_enabled: bool = True,
    ) -> tuple[SeikaCodexHandlers, SeikaCodexHandlerDeps]:
        deps = SeikaCodexHandlerDeps(
            client=SimpleNamespace(user=SimpleNamespace(id=9999)),
            config=SimpleNamespace(
                codex_exec_enabled=True,
                direct_mention_enabled=True,
                codex_exec_max_prompt_chars=1200,
                codex_exec_max_reply_chars=1800,
            ),
            logger=SimpleNamespace(info=Mock(), warning=Mock(), exception=Mock()),
            join_feature=SimpleNamespace(
                handle_direct_mention_reply=AsyncMock(return_value=True),
                handle_reference_task_mention=AsyncMock(return_value=True),
                is_reference_task_target=Mock(return_value=True),
            ),
            codex_exec_config=SimpleNamespace(thread_state_path="data/test.json"),
            codex_exec_locks=SimpleNamespace(try_acquire=AsyncMock(), release=AsyncMock()),
            codex_restart_notifier=SimpleNamespace(
                mark_started=AsyncMock(),
                mark_finished=AsyncMock(),
            ),
            codex_job_queue=SimpleNamespace(
                count_queued_by_thread_key=Mock(return_value=0),
                purge_queued_job_ids_by_thread_key=Mock(return_value=[]),
            ),
            codex_worker_enabled=codex_worker_enabled,
            is_operator=is_operator,
            resolve_codex_output_mode=lambda *, channel_id, override_mode: override_mode or "stream",
            resolve_codex_thread_key=lambda *, channel_id, user_id: (
                f"channel:{channel_id}" if channel_id else f"user:{user_id}"
            ),
            split_discord_message=lambda text, _max_chars: [text],
            record_audit=Mock(),
            enqueue_codex_job=AsyncMock(return_value=enqueue_result),
            codex_inflight_set=AsyncMock(),
            codex_inflight_clear=AsyncMock(),
            codex_inflight_get=AsyncMock(return_value=None),
            allow_talk_direct_mention=allow_talk_direct_mention,
        )
        handler = SeikaCodexHandlers(deps)
        return handler, deps

    async def test_handle_dm_message_worker_accepts_and_marks_restart_lifecycle(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job123",
                status="queued",
            )
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="調べて")

        await handler.handle_dm_message(message)  # type: ignore[arg-type]

        deps.enqueue_codex_job.assert_awaited_once()
        deps.codex_restart_notifier.mark_started.assert_awaited_once_with(
            request_id="job123",
            source="dm_codex",
            user_id=10,
            destination="dm",
            channel_id=None,
        )
        message.channel.send.assert_awaited_once_with(
            "[受付] codexジョブを受け付けました。完了までお待ちください。"
        )

    async def test_handle_dm_message_worker_returns_busy_when_same_thread_is_running(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=False,
                job_id="job123",
                status="running",
            )
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="調べて")

        await handler.handle_dm_message(message)  # type: ignore[arg-type]

        deps.codex_restart_notifier.mark_started.assert_not_awaited()
        message.channel.send.assert_awaited_once_with(
            "[受付] このDMでは 現在codexジョブを実行中です。完了後に再実行してください。"
        )

    async def test_handle_dm_message_direct_output_disables_mentions(self) -> None:
        handler, _deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="unused",
                status="queued",
            ),
            codex_worker_enabled=False,
        )
        handler._run_direct_request = AsyncMock()  # type: ignore[method-assign]
        message = _FakeMessage(author_id=10, channel_id=20, content="調べて")

        await handler.handle_dm_message(message)  # type: ignore[arg-type]
        send_text = handler._run_direct_request.await_args.kwargs["send_text"]  # type: ignore[attr-defined]
        await send_text("[最終報告] " + " ".join(MENTION_TOKENS))

        self._assert_safe_generated_send(message.channel.send)

    async def test_handle_slash_command_uses_worker_queue_when_enabled(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job456",
                status="queued",
            )
        )
        interaction = _FakeInteraction(user_id=30, channel_id=40)
        handler._run_direct_request = AsyncMock()  # type: ignore[method-assign]

        await handler.handle_slash_command(  # type: ignore[arg-type]
            interaction,
            prompt="確認して",
            mode="final-only",
        )

        interaction.response.defer.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once_with(
            "[受付] codexジョブを受け付けました。完了までお待ちください。",
            ephemeral=False,
        )
        handler._run_direct_request.assert_not_awaited()  # type: ignore[attr-defined]
        deps.record_audit.assert_called_once_with(
            user_id=30,
            command="/seika codex",
            result="accepted",
            detail="thread_key=channel:40 output_mode=final-only queue_status=queued job_id=job456",
        )

    async def test_handle_slash_command_direct_output_disables_mentions(self) -> None:
        handler, _deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="unused",
                status="queued",
            ),
            codex_worker_enabled=False,
        )
        handler._run_direct_request = AsyncMock()  # type: ignore[method-assign]
        interaction = _FakeInteraction(user_id=30, channel_id=40)

        await handler.handle_slash_command(  # type: ignore[arg-type]
            interaction,
            prompt="確認して",
        )
        send_text = handler._run_direct_request.await_args.kwargs["send_text"]  # type: ignore[attr-defined]
        await send_text("[途中経過] " + " ".join(MENTION_TOKENS))

        self._assert_safe_generated_send(interaction.followup.send)
        self.assertFalse(interaction.followup.send.await_args.kwargs["ephemeral"])

    async def test_handle_mention_message_returns_false_when_direct_mention_disabled(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job789",
                status="queued",
            )
        )
        deps.config.direct_mention_enabled = False
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> こんにちは")

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertFalse(handled)
        deps.join_feature.handle_direct_mention_reply.assert_not_awaited()
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()
        deps.enqueue_codex_job.assert_not_awaited()

    async def test_handle_mention_message_skips_natural_reply_when_guard_disallows_it(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job790",
                status="queued",
            ),
            is_operator=lambda _user_id: False,
            allow_talk_direct_mention=lambda _message: False,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> こんにちは")

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertFalse(handled)
        deps.join_feature.handle_direct_mention_reply.assert_not_awaited()
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()
        deps.enqueue_codex_job.assert_not_awaited()
        message.channel.send.assert_not_awaited()

    async def test_handle_mention_message_routes_natural_reply_when_guard_allows_it(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job791",
                status="queued",
            ),
            is_operator=lambda _user_id: False,
            allow_talk_direct_mention=lambda _message: True,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> こんにちは")

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.join_feature.handle_direct_mention_reply.assert_awaited_once_with(
            message,
            prompt_text="こんにちは",
        )
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()
        deps.enqueue_codex_job.assert_not_awaited()

    async def test_handle_mention_message_operator_path_ignores_natural_reply_guard(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job792",
                status="queued",
            ),
            is_operator=lambda _user_id: True,
            allow_talk_direct_mention=lambda _message: False,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> 状態を確認して")

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.join_feature.handle_direct_mention_reply.assert_not_awaited()
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()
        deps.enqueue_codex_job.assert_awaited_once()

    async def test_handle_mention_message_direct_output_disables_mentions(self) -> None:
        handler, _deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="unused",
                status="queued",
            ),
            is_operator=lambda _user_id: True,
            codex_worker_enabled=False,
        )
        handler._run_direct_request = AsyncMock()  # type: ignore[method-assign]
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> 状態を確認して")

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]
        send_text = handler._run_direct_request.await_args.kwargs["send_text"]  # type: ignore[attr-defined]
        await send_text("[コード実行] " + " ".join(MENTION_TOKENS))

        self.assertTrue(handled)
        self._assert_safe_generated_send(message.channel.send)

    async def test_handle_mention_message_reply_reference_routes_to_reference_task_before_operator_path(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job792a",
                status="queued",
            ),
            is_operator=lambda _user_id: True,
            allow_talk_direct_mention=lambda _message: False,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> これを見て")
        message.reference = SimpleNamespace(
            resolved=SimpleNamespace(
                id=55,
                author=SimpleNamespace(id=222),
                content="元メッセージ",
            ),
            message_id=55,
        )

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.join_feature.handle_reference_task_mention.assert_awaited_once_with(
            message,
            prompt_text="これを見て",
        )
        deps.join_feature.handle_direct_mention_reply.assert_not_awaited()
        deps.enqueue_codex_job.assert_not_awaited()

    async def test_handle_mention_message_reply_reference_routes_to_reference_task_even_without_guard(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job792b",
                status="queued",
            ),
            is_operator=lambda _user_id: False,
            allow_talk_direct_mention=lambda _message: False,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> ファクトチェックして")
        message.reference = SimpleNamespace(
            resolved=SimpleNamespace(
                id=77,
                author=SimpleNamespace(id=333),
                content="これは本当らしい",
            ),
            message_id=77,
        )

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.join_feature.handle_reference_task_mention.assert_awaited_once_with(
            message,
            prompt_text="ファクトチェックして",
        )
        deps.join_feature.handle_direct_mention_reply.assert_not_awaited()
        deps.enqueue_codex_job.assert_not_awaited()

    async def test_handle_mention_message_routes_unresolved_reply_to_reference_task(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job793",
                status="queued",
            ),
            is_operator=lambda _user_id: False,
            allow_talk_direct_mention=lambda _message: True,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="これどうしたらいい？")
        message.reference = SimpleNamespace(resolved=None, message_id=55)
        message.channel.fetch_message = AsyncMock(
            return_value=SimpleNamespace(author=SimpleNamespace(id=9999))
        )

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.join_feature.handle_reference_task_mention.assert_awaited_once_with(
            message,
            prompt_text="これどうしたらいい？",
        )
        deps.join_feature.handle_direct_mention_reply.assert_not_awaited()

    async def test_handle_mention_message_reply_to_bot_uses_normal_direct_reply(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job793b",
                status="queued",
            ),
            is_operator=lambda _user_id: False,
            allow_talk_direct_mention=lambda _message: True,
        )
        deps.join_feature.is_reference_task_target.return_value = False
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> それってどういう意味？")
        message.reference = SimpleNamespace(
            resolved=SimpleNamespace(
                id=88,
                author=SimpleNamespace(id=9999),
                content="聖華の前の発言",
            ),
            message_id=88,
        )

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()
        deps.join_feature.handle_direct_mention_reply.assert_awaited_once_with(
            message,
            prompt_text="それってどういう意味？",
        )

    async def test_handle_mention_message_routes_image_only_empty_mention_to_natural_reply(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job794",
                status="queued",
            ),
            is_operator=lambda _user_id: False,
            allow_talk_direct_mention=lambda _message: True,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="")
        message.mentions = [SimpleNamespace(id=9999)]
        message.attachments = [SimpleNamespace(filename="photo.png")]

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.join_feature.handle_direct_mention_reply.assert_awaited_once_with(
            message,
            prompt_text="",
        )
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()
        deps.enqueue_codex_job.assert_not_awaited()

    async def test_handle_mention_message_ignores_non_image_only_attachment(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job795",
                status="queued",
            ),
            is_operator=lambda _user_id: False,
            allow_talk_direct_mention=lambda _message: True,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="")
        message.mentions = [SimpleNamespace(id=9999)]
        message.attachments = [SimpleNamespace(filename="note.txt", content_type="text/plain")]

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertFalse(handled)
        deps.join_feature.handle_direct_mention_reply.assert_not_awaited()
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()

    async def test_handle_mention_message_routes_image_only_explicit_mention_to_natural_reply(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job794",
                status="queued",
            ),
            is_operator=lambda _user_id: False,
            allow_talk_direct_mention=lambda _message: True,
        )
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999>")
        message.attachments = [
            SimpleNamespace(
                filename="photo.png",
                content_type="image/png",
                read=AsyncMock(return_value=MINIMAL_PNG_BYTES),
                url="https://cdn.example.com/photo.png",
                proxy_url="https://cdn.example.com/photo.png",
            )
        ]

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.join_feature.handle_direct_mention_reply.assert_awaited_once_with(
            message,
            prompt_text="",
        )
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()

    async def test_handle_mention_message_operator_image_mention_bypasses_worker_queue(self) -> None:
        handler, deps = self._build_handler(
            enqueue_result=CodexJobEnqueueResult(
                accepted=True,
                job_id="job796",
                status="queued",
            ),
            is_operator=lambda _user_id: True,
        )
        handler._run_direct_request = AsyncMock()  # type: ignore[method-assign]
        message = _FakeMessage(author_id=10, channel_id=20, content="<@9999> 画像を見て")
        message.attachments = [
            SimpleNamespace(
                filename="photo.png",
                content_type="image/png",
                read=AsyncMock(return_value=MINIMAL_PNG_BYTES),
                url="https://cdn.example.com/photo.png",
                proxy_url="https://cdn.example.com/photo.png",
            )
        ]

        handled = await handler.handle_mention_message(message)  # type: ignore[arg-type]

        self.assertTrue(handled)
        deps.enqueue_codex_job.assert_not_awaited()
        handler._run_direct_request.assert_awaited_once()  # type: ignore[attr-defined]
        deps.join_feature.handle_reference_task_mention.assert_not_awaited()
        kwargs = handler._run_direct_request.await_args.kwargs  # type: ignore[attr-defined]
        self.assertEqual(kwargs["image_paths"], tuple(str(path) for path in kwargs["image_paths"]))
        self.assertEqual(len(kwargs["image_paths"]), 1)


if __name__ == "__main__":
    unittest.main()
