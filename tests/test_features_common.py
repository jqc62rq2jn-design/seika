from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from features.common import send_chat_response, split_chat_response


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
        )

        self.assertEqual(delivered.messages, ("一文。",))
        self.assertFalse(delivered.replied)
        channel.send.assert_awaited_once_with("一文。")


if __name__ == "__main__":
    unittest.main()
