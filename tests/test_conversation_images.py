from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from conversation_images import prepare_conversation_images


def _build_attachment(
    *,
    filename: str = "photo.png",
    content_type: str = "image/png",
    payload: bytes = b"image-bytes",
    url: str = "https://cdn.example.com/photo.png",
):
    return SimpleNamespace(
        filename=filename,
        content_type=content_type,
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


if __name__ == "__main__":
    unittest.main()
