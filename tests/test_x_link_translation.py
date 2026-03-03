from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

import x_link_translation


X_STATUS_URL = "https://x.com/openai/status/1234567890"
TWITTER_STATUS_URL = "https://twitter.com/OpenAI/status/987654321"


class ExtractXUrlsTests(unittest.TestCase):
    def test_extract_urls_with_trailing_punctuation_and_dedup(self) -> None:
        text = (
            f"check {X_STATUS_URL}。 and again {X_STATUS_URL} "
            "plus https://example.com/a?b=1 and "
            f"{TWITTER_STATUS_URL}!"
        )

        urls = x_link_translation.extract_x_urls(text)

        self.assertEqual(urls, [X_STATUS_URL, TWITTER_STATUS_URL])

    def test_convert_x_urls_to_fxtwitter(self) -> None:
        converted = x_link_translation.convert_x_urls_to_fxtwitter(
            f"{X_STATUS_URL} and {TWITTER_STATUS_URL}"
        )

        self.assertEqual(
            converted,
            [
                "https://fxtwitter.com/openai/status/1234567890",
                "https://fxtwitter.com/OpenAI/status/987654321",
            ],
        )


class SendFxtwitterMessageTests(unittest.IsolatedAsyncioTestCase):
    async def test_send_fxtwitter_message_posts_joined_urls(self) -> None:
        channel = AsyncMock()

        sent = await x_link_translation.send_fxtwitter_message(
            channel,
            [
                "https://fxtwitter.com/openai/status/1",
                "https://fxtwitter.com/openai/status/2",
            ],
        )

        self.assertTrue(sent)
        channel.send.assert_awaited_once_with(
            "https://fxtwitter.com/openai/status/1\nhttps://fxtwitter.com/openai/status/2"
        )
        channel.reply.assert_not_called()
