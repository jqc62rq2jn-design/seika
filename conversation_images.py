from __future__ import annotations

import io
import logging
import re
import tempfile
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import discord
from PIL import Image

from conversation_agent import ConversationImageInput
from features.common import resolve_referenced_message


_IMAGE_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
)
_ALLOWED_IMAGE_FORMATS = ("PNG", "JPEG", "GIF", "WEBP")
_IMAGE_FORMAT_METADATA = {
    "PNG": (".png", "image/png"),
    "JPEG": (".jpg", "image/jpeg"),
    "GIF": (".gif", "image/gif"),
    "WEBP": (".webp", "image/webp"),
}
_MAX_CONVERSATION_IMAGES = 4
_MAX_CONVERSATION_IMAGE_BYTES = 15 * 1024 * 1024
_MAX_CONVERSATION_IMAGE_DIMENSION = 10_000
_MAX_CONVERSATION_IMAGE_PIXELS = 25_000_000
_MAX_CONVERSATION_IMAGE_FRAMES = 100
_MAX_CONVERSATION_IMAGE_TOTAL_FRAME_PIXELS = 50_000_000


def _normalize_inline_text(value: str, *, max_chars: int) -> str:
    return " ".join((value or "").split())[:max_chars]


def _safe_filename(value: str, *, fallback: str, index: int, suffix: str) -> str:
    original = Path(value or "").name
    stem = Path(original).stem
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip(".-_")
    if not normalized:
        normalized = fallback
    return f"{index:02d}-{normalized[:48]}{suffix}"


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


@dataclass(frozen=True)
class _ValidatedImage:
    suffix: str
    mime_type: str


def _detect_image_format(payload: bytes) -> str:
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if payload.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if payload.startswith((b"GIF87a", b"GIF89a")):
        return "GIF"
    if len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        return "WEBP"
    raise RuntimeError("attachment payload has an unsupported image signature")


def _validated_frame_pixels(size: tuple[int, int]) -> int:
    width, height = size
    if width <= 0 or height <= 0:
        raise RuntimeError("image dimensions must be positive")
    if width > _MAX_CONVERSATION_IMAGE_DIMENSION or height > _MAX_CONVERSATION_IMAGE_DIMENSION:
        raise RuntimeError("image dimensions are too large")
    pixels = width * height
    if pixels > _MAX_CONVERSATION_IMAGE_PIXELS:
        raise RuntimeError("image pixel count is too large")
    return pixels


def _validate_image_payload(payload: bytes) -> _ValidatedImage:
    detected_format = _detect_image_format(payload)
    warning_type = Image.DecompressionBombWarning

    with warnings.catch_warnings():
        warnings.simplefilter("error", warning_type)
        with Image.open(io.BytesIO(payload), formats=list(_ALLOWED_IMAGE_FORMATS)) as image:
            if image.format != detected_format:
                raise RuntimeError("image signature and decoded format do not match")
            _validated_frame_pixels(image.size)
            image.verify()

        with Image.open(io.BytesIO(payload), formats=list(_ALLOWED_IMAGE_FORMATS)) as image:
            if image.format != detected_format:
                raise RuntimeError("image signature and decoded format do not match")
            frame_count = int(getattr(image, "n_frames", 1) or 1)
            if frame_count > _MAX_CONVERSATION_IMAGE_FRAMES:
                raise RuntimeError("image has too many frames")

            total_frame_pixels = 0
            for frame_index in range(frame_count):
                image.seek(frame_index)
                total_frame_pixels += _validated_frame_pixels(image.size)
                if total_frame_pixels > _MAX_CONVERSATION_IMAGE_TOTAL_FRAME_PIXELS:
                    raise RuntimeError("image total frame pixel count is too large")
                image.load()

    suffix, mime_type = _IMAGE_FORMAT_METADATA[detected_format]
    return _ValidatedImage(suffix=suffix, mime_type=mime_type)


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
        try:
            payload = await _read_attachment_bytes(attachment)
            validated = _validate_image_payload(payload)
            target_path = temp_root / _safe_filename(
                filename,
                fallback="image",
                index=index,
                suffix=validated.suffix,
            )
            target_path.write_bytes(payload)
            image_inputs.append(
                ConversationImageInput(
                    source_label=source_label,
                    filename=filename,
                    image_url=_attachment_url(attachment),
                    local_path=str(target_path),
                    mime_type=validated.mime_type,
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
