from __future__ import annotations

import base64
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from conversation_images import _MAX_CONVERSATION_IMAGE_BYTES, prepare_conversation_images
from tests.test_support import MINIMAL_PNG_BYTES


_VALID_11_BY_10_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAsAAAAKCAIAAADtkjPUAAAAF0lEQVR4nGPkEpFjwAuY8EszjKpgQAMAXcAAUCfCdjUAAAAASUVORK5CYII="
)
_VALID_TWO_FRAME_GIF = base64.b64decode(
    "R0lGODlhAQABAIEAAP8AAAAAAAAAAAAAACH/C05FVFNDQVBFMi4wAwEAAAAh+QQACgAAACwAAAAAAQABAAAIBAABBAQAIfkEAQoAAQAsAAAAAAEAAQCBAAD/AAAAAAAAAAAACAQAAQQEADs="
)


def _build_attachment(
    *,
    filename: str = "photo.png",
    content_type: str = "image/png",
    payload: bytes = MINIMAL_PNG_BYTES,
    size: int | None = None,
    url: str = "https://cdn.example.com/photo.png",
):
    return SimpleNamespace(
        filename=filename,
        content_type=content_type,
        size=len(payload) if size is None else size,
        url=url,
        proxy_url=url,
        read=AsyncMock(return_value=payload),
    )


class ConversationImagesTests(unittest.IsolatedAsyncioTestCase):
    async def test_prepare_conversation_images_collects_current_and_reply_images(self) -> None:
        message = SimpleNamespace(
            attachments=[_build_attachment(filename="current.png")],
            reference=SimpleNamespace(
                resolved=SimpleNamespace(
                    attachments=[_build_attachment(filename="reply.png")],
                ),
                message_id=55,
            ),
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(len(prepared.image_inputs), 2)
            self.assertEqual(prepared.image_inputs[0].filename, "current.png")
            self.assertEqual(prepared.image_inputs[1].filename, "reply.png")
            self.assertTrue(prepared.image_inputs[0].local_path)
            self.assertEqual(prepared.image_inputs[0].mime_type, "image/png")
            self.assertEqual(prepared.notes, ())
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_ignores_non_image_attachments(self) -> None:
        message = SimpleNamespace(
            attachments=[_build_attachment(filename="note.txt", content_type="text/plain")],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertEqual(prepared.notes, ())
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_records_reply_fetch_failure_note(self) -> None:
        message = SimpleNamespace(
            attachments=[],
            reference=SimpleNamespace(resolved=None, message_id=55),
            channel=SimpleNamespace(fetch_message=AsyncMock(side_effect=RuntimeError("boom"))),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("返信先メッセージを開けなかった", prepared.notes[0])
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_records_attachment_read_failure_note(self) -> None:
        broken = _build_attachment()
        broken.read = AsyncMock(side_effect=RuntimeError("boom"))
        message = SimpleNamespace(
            attachments=[broken],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("読み取れませんでした", prepared.notes[0])
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_rejects_declared_oversized_attachment(self) -> None:
        oversized = _build_attachment(payload=b"small", size=_MAX_CONVERSATION_IMAGE_BYTES + 1)
        message = SimpleNamespace(
            attachments=[oversized],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("読み取れませんでした", prepared.notes[0])
            oversized.read.assert_not_awaited()
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_rejects_oversized_payload_after_read(self) -> None:
        oversized = _build_attachment(
            payload=b"x" * (_MAX_CONVERSATION_IMAGE_BYTES + 1),
            size=0,
        )
        message = SimpleNamespace(
            attachments=[oversized],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("読み取れませんでした", prepared.notes[0])
            oversized.read.assert_awaited_once()
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_rejects_spoofed_image_metadata(self) -> None:
        spoofed = _build_attachment(payload=b"not an image")
        message = SimpleNamespace(
            attachments=[spoofed],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("読み取れませんでした", prepared.notes[0])
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_rejects_corrupt_image_payload(self) -> None:
        corrupt = _build_attachment(payload=b"\x89PNG\r\n\x1a\ncorrupt")
        message = SimpleNamespace(
            attachments=[corrupt],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("読み取れませんでした", prepared.notes[0])
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_rejects_pixel_limit_excess(self) -> None:
        image = _build_attachment(payload=_VALID_11_BY_10_PNG)
        message = SimpleNamespace(
            attachments=[image],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        with patch("conversation_images._MAX_CONVERSATION_IMAGE_PIXELS", 100):
            prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("読み取れませんでした", prepared.notes[0])
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_rejects_dimension_limit_excess(self) -> None:
        image = _build_attachment(payload=_VALID_11_BY_10_PNG)
        message = SimpleNamespace(
            attachments=[image],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        with patch("conversation_images._MAX_CONVERSATION_IMAGE_DIMENSION", 10):
            prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("読み取れませんでした", prepared.notes[0])
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_rejects_frame_limit_excess(self) -> None:
        image = _build_attachment(
            filename="animated.gif",
            content_type="image/gif",
            payload=_VALID_TWO_FRAME_GIF,
        )
        message = SimpleNamespace(
            attachments=[image],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        with patch("conversation_images._MAX_CONVERSATION_IMAGE_FRAMES", 1):
            prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(prepared.image_inputs, ())
            self.assertIn("読み取れませんでした", prepared.notes[0])
        finally:
            prepared.cleanup()

    async def test_prepare_conversation_images_uses_decoded_format_metadata(self) -> None:
        disguised = _build_attachment(
            filename="actually-gif.png",
            content_type="image/png",
            payload=_VALID_TWO_FRAME_GIF,
        )
        message = SimpleNamespace(
            attachments=[disguised],
            reference=None,
            channel=SimpleNamespace(fetch_message=AsyncMock()),
        )

        prepared = await prepare_conversation_images(message)
        try:
            self.assertEqual(len(prepared.image_inputs), 1)
            image_input = prepared.image_inputs[0]
            self.assertEqual(image_input.mime_type, "image/gif")
            self.assertEqual(Path(image_input.local_path or "").suffix, ".gif")
        finally:
            prepared.cleanup()


if __name__ == "__main__":
    unittest.main()
