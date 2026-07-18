from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from features.x_link_translation_feature import XLinkTranslationFeature
from seika_state import create_runtime_state
from tests.test_support import make_config


class XLinkTranslationFeatureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config()
        self.state = create_runtime_state(self.config)
        self.feature = XLinkTranslationFeature(state=self.state)

    async def test_handle_message_returns_false_when_x_link_is_missing(self) -> None:
        message = SimpleNamespace(
            content="今日はいい天気ですね",
            channel=SimpleNamespace(send=AsyncMock()),
        )

        handled = await self.feature.handle_message(message, channel_id=456)

        self.assertFalse(handled)
        message.channel.send.assert_not_called()

    async def test_handle_message_sends_fxtwitter_when_x_link_is_posted(self) -> None:
        message = SimpleNamespace(
            content="https://x.com/openai/status/1234567890",
            channel=SimpleNamespace(send=AsyncMock()),
        )

        handled = await self.feature.handle_message(message, channel_id=456)

        self.assertTrue(handled)
        message.channel.send.assert_awaited_once()
        self.assertEqual(
            message.channel.send.await_args.args[0],
            "https://fxtwitter.com/openai/status/1234567890",
        )
        self.assertIn("allowed_mentions", message.channel.send.await_args.kwargs)

    async def test_handle_message_sends_all_fxtwitter_urls_for_multiple_x_links(self) -> None:
        message = SimpleNamespace(
            content=(
                "https://x.com/openai/status/1234567890 "
                "https://twitter.com/OpenAI/status/987654321"
            ),
            channel=SimpleNamespace(send=AsyncMock()),
        )

        handled = await self.feature.handle_message(message, channel_id=456)

        self.assertTrue(handled)
        message.channel.send.assert_awaited_once()
        self.assertEqual(
            message.channel.send.await_args.args[0],
            "https://fxtwitter.com/openai/status/1234567890\n"
            "https://fxtwitter.com/OpenAI/status/987654321",
        )
        self.assertIn("allowed_mentions", message.channel.send.await_args.kwargs)
