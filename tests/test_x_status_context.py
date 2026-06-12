from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from x_status_context import (
    _MAX_X_STATUS_MEDIA_BYTES,
    _MAX_X_STATUS_PAYLOAD_BYTES,
    _sync_fetch_status_payload,
    extract_x_status_urls,
    prepare_x_status_context,
)


def _status_payload(
    *,
    status_id: str,
    text: str,
    screen_name: str = "openai",
    author_name: str = "OpenAI",
    with_media: bool = False,
    with_quote: bool = False,
    media_url: str = "https://pbs.twimg.com/media/main.jpg",
    quote_media_url: str = "https://pbs.twimg.com/media/quoted.jpg",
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
                    "url": media_url,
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
                        "thumbnail_url": quote_media_url,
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


class _FakeStatusPayloadResponse:
    def __init__(self, *, body: bytes, content_length: int | None = None) -> None:
        self._body = body
        self._content_length = content_length
        self.headers = self
        self.read_called = False
        self.read_size: int | None = None

    def __enter__(self) -> "_FakeStatusPayloadResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def get(self, name: str, default: object = None) -> object:
        if name.lower() == "content-length" and self._content_length is not None:
            return str(self._content_length)
        return default

    def read(self, size: int = -1) -> bytes:
        self.read_called = True
        self.read_size = size
        return self._body


class SyncFetchStatusPayloadTests(unittest.TestCase):
    def test_declared_oversized_status_payload_is_rejected_before_read(self) -> None:
        response = _FakeStatusPayloadResponse(
            body=b'{"tweet": {}}',
            content_length=_MAX_X_STATUS_PAYLOAD_BYTES + 1,
        )

        with patch("x_status_context.request.urlopen", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "too large"):
                _sync_fetch_status_payload("123")

        self.assertFalse(response.read_called)

    def test_status_payload_uses_bounded_read(self) -> None:
        response = _FakeStatusPayloadResponse(
            body=json.dumps(_status_payload(status_id="123", text="本文")).encode("utf-8"),
        )

        with patch("x_status_context.request.urlopen", return_value=response):
            payload = _sync_fetch_status_payload("123")

        self.assertEqual(payload["tweet"]["id"], "123")
        self.assertEqual(response.read_size, _MAX_X_STATUS_PAYLOAD_BYTES + 1)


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

    async def test_prepare_x_status_context_rejects_untrusted_media_url_without_downloading(self) -> None:
        message = SimpleNamespace(
            content="https://x.com/openai/status/123",
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
            attachments=[],
        )
        payload = _status_payload(
            status_id="123",
            text="本文",
            with_media=True,
            media_url="http://169.254.169.254/latest/meta-data",
        )
        binary_fetcher = Mock(return_value=(b"image-bytes", "image/jpeg"))

        prepared = await prepare_x_status_context(
            message,
            payload_fetcher=lambda _status_id: payload,
            binary_fetcher=binary_fetcher,
        )
        try:
            self.assertEqual(len(prepared.entries), 1)
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("画像は読み取れませんでした", prepared.notes[0])
            binary_fetcher.assert_not_called()
        finally:
            prepared.cleanup()

    async def test_prepare_x_status_context_rejects_oversized_media_payload(self) -> None:
        message = SimpleNamespace(
            content="https://x.com/openai/status/123",
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
            attachments=[],
        )
        payload = _status_payload(status_id="123", text="本文", with_media=True)
        binary_fetcher = Mock(return_value=(b"x" * (_MAX_X_STATUS_MEDIA_BYTES + 1), "image/jpeg"))

        prepared = await prepare_x_status_context(
            message,
            payload_fetcher=lambda _status_id: payload,
            binary_fetcher=binary_fetcher,
        )
        try:
            self.assertEqual(len(prepared.entries), 1)
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("画像は読み取れませんでした", prepared.notes[0])
            binary_fetcher.assert_called_once_with("https://pbs.twimg.com/media/main.jpg")
        finally:
            prepared.cleanup()


if __name__ == "__main__":
    unittest.main()
