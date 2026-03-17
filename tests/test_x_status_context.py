from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from x_status_context import extract_x_status_urls, prepare_x_status_context


def _status_payload(
    *,
    status_id: str,
    text: str,
    screen_name: str = "openai",
    author_name: str = "OpenAI",
    with_media: bool = False,
    with_quote: bool = False,
) -> dict:
    payload: dict = {
        "tweet": {
            "id": status_id,
            "url": f"https://x.com/{screen_name}/status/{status_id}",
            "text": text,
            "author": {
                "name": author_name,
                "screen_name": screen_name,
            },
        }
    }
    if with_media:
        payload["tweet"]["media"] = {
            "all": [
                {
                    "type": "photo",
                    "url": "https://cdn.example.com/main.jpg",
                }
            ]
        }
    if with_quote:
        payload["tweet"]["quote"] = {
            "id": f"{status_id}9",
            "url": f"https://x.com/quoted/status/{status_id}9",
            "text": "引用元本文",
            "author": {
                "name": "Quoted",
                "screen_name": "quoted",
            },
            "media": {
                "all": [
                    {
                        "type": "video",
                        "thumbnail_url": "https://cdn.example.com/quoted.jpg",
                    }
                ]
            },
        }
    return payload


class ExtractXStatusUrlsTests(unittest.TestCase):
    def test_extract_x_status_urls_supports_x_and_fx_hosts(self) -> None:
        text = (
            "https://x.com/openai/status/123 "
            "https://fxtwitter.com/openai/status/123 "
            "https://fixupx.com/other/status/456"
        )

        urls = extract_x_status_urls(text)

        self.assertEqual(
            urls,
            (
                "https://x.com/openai/status/123",
                "https://fxtwitter.com/openai/status/123",
                "https://fixupx.com/other/status/456",
            ),
        )


class PrepareXStatusContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_prepare_x_status_context_collects_current_reply_and_images(self) -> None:
        message = SimpleNamespace(
            content="https://x.com/openai/status/123",
            reference=SimpleNamespace(
                resolved=SimpleNamespace(
                    content="https://fixupx.com/other/status/456",
                    attachments=[],
                ),
                message_id=77,
            ),
            channel=SimpleNamespace(fetch_message=AsyncMock()),
            attachments=[],
        )

        payloads = {
            "123": _status_payload(
                status_id="123",
                text="本文",
                with_media=True,
                with_quote=True,
            ),
            "456": _status_payload(
                status_id="456",
                text="返信先本文",
                screen_name="other",
                author_name="Other",
            ),
        }

        prepared = await prepare_x_status_context(
            message,
            payload_fetcher=lambda status_id: payloads[status_id],
            binary_fetcher=lambda _url: (b"image-bytes", "image/jpeg"),
        )
        try:
            self.assertEqual(len(prepared.entries), 2)
            self.assertEqual(prepared.entries[0].status.text, "本文")
            self.assertEqual(prepared.entries[0].status.quote.text, "引用元本文")
            self.assertEqual(prepared.entries[1].source_label, "返信先メッセージのXリンク")
            self.assertEqual(len(prepared.image_inputs), 2)
            self.assertTrue(prepared.image_inputs[0].local_path)
            self.assertIn("Xポスト画像", prepared.image_inputs[0].source_label)
            self.assertIn("X引用ポスト画像", prepared.image_inputs[1].source_label)
            self.assertEqual(prepared.notes, ())
        finally:
            prepared.cleanup()


if __name__ == "__main__":
    unittest.main()
