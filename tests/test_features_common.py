from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from features.common import send_chat_response, split_chat_response


class _TypingContext:
    def __init__(self) -> None:
        self.enter_count = 0
        self.exit_count = 0

    async def __aenter__(self) -> "_TypingContext":
        self.enter_count += 1
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self.exit_count += 1


class SplitChatResponseTests(unittest.TestCase):
    def test_split_chat_response_breaks_sentences(self) -> None:
        self.assertEqual(
            split_chat_response("一文。 二文。 三文。"),
            ("一文。", "二文。", "三文。"),
        )

    def test_split_chat_response_merges_overflow_into_last_message(self) -> None:
        self.assertEqual(
            split_chat_response("一文。二文。三文。四文。", max_messages=3),
            ("一文。", "二文。", "三文。 四文。"),
        )


class SendChatResponseTests(unittest.IsolatedAsyncioTestCase):
    async def test_send_chat_response_splits_messages_and_replies_on_first_chunk(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())
        reply_target = SimpleNamespace(id=55)

        delivered = await send_chat_response(
            channel,
            "一文。二文。三文。",
            max_chars=300,
            reply_target=reply_target,
            reply_probability=1.0,
            random_func=lambda: 0.0,
            inter_message_delay_seconds=0.0,
        )

        self.assertEqual(delivered.messages, ("一文。", "二文。", "三文。"))
        self.assertTrue(delivered.replied)
        first_call = channel.send.await_args_list[0]
        self.assertEqual(first_call.args, ("一文。",))
        self.assertIs(first_call.kwargs["reference"], reply_target)
        self.assertFalse(first_call.kwargs["mention_author"])
        self.assertEqual(channel.send.await_args_list[1].args, ("二文。",))
        self.assertEqual(channel.send.await_args_list[1].kwargs, {})
        self.assertEqual(channel.send.await_args_list[2].args, ("三文。",))
        self.assertEqual(channel.send.await_args_list[2].kwargs, {})

    async def test_send_chat_response_skips_reply_when_target_has_no_message_id(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())

        delivered = await send_chat_response(
            channel,
            "一文。",
            max_chars=300,
            reply_target=SimpleNamespace(),
            reply_probability=1.0,
            random_func=lambda: 0.0,
            inter_message_delay_seconds=0.0,
        )

        self.assertEqual(delivered.messages, ("一文。",))
        self.assertFalse(delivered.replied)
        channel.send.assert_awaited_once_with("一文。")

    async def test_send_chat_response_retypes_between_messages(self) -> None:
        typing_context = _TypingContext()
        channel = SimpleNamespace(
            send=AsyncMock(),
            typing=lambda: typing_context,
        )

        with patch("features.common.asyncio.sleep", new=AsyncMock()) as sleep_mock:
            delivered = await send_chat_response(
                channel,
                "一文。二文。三文。",
                max_chars=300,
                inter_message_delay_seconds=5.0,
                typing_between_messages=True,
            )

        self.assertEqual(delivered.messages, ("一文。", "二文。", "三文。"))
        self.assertEqual(channel.send.await_args_list[0].args, ("一文。",))
        self.assertEqual(channel.send.await_args_list[1].args, ("二文。",))
        self.assertEqual(channel.send.await_args_list[2].args, ("三文。",))
        self.assertEqual(typing_context.enter_count, 2)
        self.assertEqual(typing_context.exit_count, 2)
        self.assertEqual(sleep_mock.await_count, 2)
        sleep_mock.assert_any_await(5.0)


if __name__ == "__main__":
    unittest.main()
