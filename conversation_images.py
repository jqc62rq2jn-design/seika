from __future__ import annotations

import logging
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import discord

from conversation_agent import ConversationImageInput
from features.common import resolve_referenced_message


_IMAGE_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
    ".heic",
    ".heif",
    ".avif",
)
_MAX_CONVERSATION_IMAGES = 4
_MAX_CONVERSATION_IMAGE_BYTES = 15 * 1024 * 1024


def _normalize_inline_text(value: str, *, max_chars: int) -> str:
    return " ".join((value or "").split())[:max_chars]


def _safe_filename(value: str, *, fallback: str, index: int) -> str:
    original = Path(value or "").name
    suffix = Path(original).suffix[:10]
    stem = Path(original).stem
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip(".-_")
    if not normalized:
        normalized = fallback
    return f"{index:02d}-{normalized[:48]}{suffix or '.img'}"


def _attachment_url(attachment: Any) -> str:
    for attr in ("url", "proxy_url"):
        value = str(getattr(attachment, attr, "") or "").strip()
        if value:
            return value
    return ""


def _attachment_mime_type(attachment: Any) -> str:
    return str(getattr(attachment, "content_type", "") or "").strip()


def _is_image_attachment(attachment: Any) -> bool:
    content_type = _attachment_mime_type(attachment).lower()
    if content_type.startswith("image/"):
        return True
    filename = str(getattr(attachment, "filename", "") or "").lower()
    return filename.endswith(_IMAGE_EXTENSIONS)


def _attachment_size(attachment: Any) -> int:
    try:
        return int(getattr(attachment, "size", 0) or 0)
    except (TypeError, ValueError):
        return 0


async def _read_attachment_bytes(attachment: Any) -> bytes:
    if _attachment_size(attachment) > _MAX_CONVERSATION_IMAGE_BYTES:
        raise RuntimeError("attachment payload is too large")

    reader = getattr(attachment, "read", None)
    if not callable(reader):
        raise RuntimeError("attachment.read is unavailable")
    try:
        payload = await reader(use_cached=True)
    except TypeError:
        payload = await reader()
    if not isinstance(payload, (bytes, bytearray)) or not payload:
        raise RuntimeError("attachment payload is empty")
    if len(payload) > _MAX_CONVERSATION_IMAGE_BYTES:
        raise RuntimeError("attachment payload is too large")
    return bytes(payload)


async def _resolve_referenced_image_message(message: discord.Message) -> tuple[Any | None, str]:
    reference = getattr(message, "reference", None)
    if reference is None:
        return None, ""
    try:
        referenced_message = await resolve_referenced_message(message)
    except Exception:
        return None, "返信先メッセージを開けなかったため、添付画像は確認できませんでした。"
    if referenced_message is None:
        return None, ""
    return referenced_message, ""


@dataclass
class PreparedConversationImages:
    image_inputs: tuple[ConversationImageInput, ...] = ()
    notes: tuple[str, ...] = ()
    _temp_dir: Any = field(default=None, repr=False, compare=False)

    def has_context(self) -> bool:
        return bool(self.image_inputs or self.notes)

    def cleanup(self) -> None:
        temp_dir = self._temp_dir
        self._temp_dir = None
        if temp_dir is not None:
            temp_dir.cleanup()


def _new_temp_dir() -> Any:
    try:
        return tempfile.TemporaryDirectory(
            prefix="seika-conversation-images-",
            ignore_cleanup_errors=True,
        )
    except TypeError:
        return tempfile.TemporaryDirectory(prefix="seika-conversation-images-")


async def prepare_conversation_images(
    message: discord.Message,
    *,
    logger: logging.Logger | None = None,
) -> PreparedConversationImages:
    active_logger = logger or logging.getLogger(__name__)
    candidates: list[tuple[str, Any]] = []
    notes: list[str] = []

    for attachment in getattr(message, "attachments", None) or ():
        if _is_image_attachment(attachment):
            candidates.append(("同じメッセージの添付画像", attachment))

    referenced_message, reference_note = await _resolve_referenced_image_message(message)
    if reference_note:
        notes.append(reference_note)
    if referenced_message is not None:
        for attachment in getattr(referenced_message, "attachments", None) or ():
            if _is_image_attachment(attachment):
                candidates.append(("返信先メッセージの添付画像", attachment))

    if not candidates:
        return PreparedConversationImages(notes=tuple(notes))

    if len(candidates) > _MAX_CONVERSATION_IMAGES:
        notes.append(f"画像は先頭{_MAX_CONVERSATION_IMAGES}枚だけ参照します。")
        candidates = candidates[:_MAX_CONVERSATION_IMAGES]

    temp_dir = _new_temp_dir()
    image_inputs: list[ConversationImageInput] = []
    temp_root = Path(temp_dir.name)

    for index, (source_label, attachment) in enumerate(candidates, start=1):
        filename = _normalize_inline_text(
            str(getattr(attachment, "filename", "") or f"image_{index}"),
            max_chars=80,
        ) or f"image_{index}"
        target_path = temp_root / _safe_filename(
            filename,
            fallback="image",
            index=index,
        )
        try:
            payload = await _read_attachment_bytes(attachment)
            target_path.write_bytes(payload)
            image_inputs.append(
                ConversationImageInput(
                    source_label=source_label,
                    filename=filename,
                    image_url=_attachment_url(attachment),
                    local_path=str(target_path),
                    mime_type=_attachment_mime_type(attachment),
                )
            )
        except Exception as exc:
            active_logger.info(
                "[conversation_images] image_read_failed source=%s filename=%s error=%s",
                source_label,
                filename,
                exc,
            )
            notes.append(f"{source_label}「{filename}」は読み取れませんでした。")

    if image_inputs:
        return PreparedConversationImages(
            image_inputs=tuple(image_inputs),
            notes=tuple(notes),
            _temp_dir=temp_dir,
        )

    temp_dir.cleanup()
    return PreparedConversationImages(notes=tuple(notes))
