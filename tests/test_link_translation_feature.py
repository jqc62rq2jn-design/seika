from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from features.link_translation_feature import LinkTranslationFeature
from link_translation import LinkTranslationResult
from seika_state import create_runtime_state
from tests.test_support import make_config


class LinkTranslationFeatureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config()
        self.state = create_runtime_state(self.config)
        self.feature = LinkTranslationFeature(state=self.state)
        self.message = SimpleNamespace(
            content="https://music.apple.com/us/song/test/123",
            channel=SimpleNamespace(send=AsyncMock()),
        )

    async def test_handle_message_returns_false_on_no_supported_link(self) -> None:
        with patch(
            "features.link_translation_feature.translate_message_text",
            new=AsyncMock(
                return_value=LinkTranslationResult(
                    status="no_supported_link",
                    supported_url_count=0,
                    source_url=None,
                    spotify_url=None,
                    error_detail=None,
                )
            ),
        ):
            handled = await self.feature.handle_message(self.message, channel_id=456)

        self.assertFalse(handled)

    async def test_handle_message_sends_on_converted(self) -> None:
        self.state.messages_since_join[456] = 10
        result = LinkTranslationResult(
            status="converted",
            supported_url_count=1,
            source_url="https://music.apple.com/us/song/test/123",
            spotify_url="https://open.spotify.com/track/abc",
            error_detail=None,
        )
        with patch(
            "features.link_translation_feature.translate_message_text",
            new=AsyncMock(return_value=result),
        ):
            with patch(
                "features.link_translation_feature.send_translation_message",
                new=AsyncMock(return_value=True),
            ) as mock_send:
                handled = await self.feature.handle_message(self.message, channel_id=456)

        self.assertTrue(handled)
        mock_send.assert_awaited_once()
        self.assertEqual(self.state.messages_since_join[456], 10)

    async def test_handle_message_returns_true_for_skipped_status(self) -> None:
        with patch(
            "features.link_translation_feature.translate_message_text",
            new=AsyncMock(
                return_value=LinkTranslationResult(
                    status="spotify_not_found",
                    supported_url_count=1,
                    source_url="https://music.apple.com/us/song/test/123",
                    spotify_url=None,
                    error_detail=None,
                )
            ),
        ):
            handled = await self.feature.handle_message(self.message, channel_id=456)

        self.assertTrue(handled)

    async def test_handle_message_sends_fxtwitter_when_x_link_is_posted(self) -> None:
        message = SimpleNamespace(
            content="https://x.com/openai/status/1234567890",
            channel=SimpleNamespace(send=AsyncMock()),
        )
        with patch(
            "features.link_translation_feature.translate_message_text",
            new=AsyncMock(
                return_value=LinkTranslationResult(
                    status="no_supported_link",
                    supported_url_count=0,
                    source_url=None,
                    spotify_url=None,
                    error_detail=None,
                )
            ),
        ):
            handled = await self.feature.handle_message(message, channel_id=456)

        self.assertTrue(handled)
        message.channel.send.assert_awaited_once_with(
            "https://fxtwitter.com/openai/status/1234567890"
        )

    async def test_handle_message_sends_all_fxtwitter_urls_for_multiple_x_links(self) -> None:
        message = SimpleNamespace(
            content=(
                "https://x.com/openai/status/1234567890 "
                "https://twitter.com/OpenAI/status/987654321"
            ),
            channel=SimpleNamespace(send=AsyncMock()),
        )
        with patch(
            "features.link_translation_feature.translate_message_text",
            new=AsyncMock(
                return_value=LinkTranslationResult(
                    status="no_supported_link",
                    supported_url_count=0,
                    source_url=None,
                    spotify_url=None,
                    error_detail=None,
                )
            ),
        ):
            handled = await self.feature.handle_message(message, channel_id=456)

        self.assertTrue(handled)
        message.channel.send.assert_awaited_once_with(
            "https://fxtwitter.com/openai/status/1234567890\n"
            "https://fxtwitter.com/OpenAI/status/987654321"
        )
