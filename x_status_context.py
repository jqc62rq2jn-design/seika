from __future__ import annotations

import asyncio
import inspect
import logging
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib import parse, request

import discord

from conversation_agent import ConversationImageInput
from features.common import resolve_referenced_message
from http_response_limits import read_limited_json_response, read_limited_response
from safe_http import safe_urlopen
from x_feed_parsing import parse_status_href


_URL_RE = re.compile(r"https?://[^\s<>()]+", re.IGNORECASE)
_TRAILING_PUNCTUATION = ".,!?;:)]}>'\"。、，．！？；：）］｝」』》〉"
_STATUS_HOSTS = {"x.com", "twitter.com", "fxtwitter.com", "fixupx.com"}
_MAX_X_STATUS_CONTEXTS = 2
_MAX_X_STATUS_IMAGES = 4
_MAX_STATUS_TEXT_CHARS = 1200
_MAX_X_STATUS_PAYLOAD_BYTES = 512 * 1024
_MAX_X_STATUS_MEDIA_BYTES = 15 * 1024 * 1024
_STATUS_API_HOSTS = frozenset({"api.fxtwitter.com"})
_MEDIA_HOSTS = {"pbs.twimg.com", "video.twimg.com"}


@dataclass(frozen=True)
class XStatusMedia:
    kind: str
    url: str = ""
    thumbnail_url: str = ""
    mime_type: str = ""


@dataclass(frozen=True)
class XStatus:
    status_id: str
    url: str
    text: str
    author_name: str
    author_screen_name: str
    media: tuple[XStatusMedia, ...] = ()
    quote: XStatus | None = None


@dataclass(frozen=True)
class XStatusContextEntry:
    source_label: str
    status: XStatus


@dataclass
class PreparedXStatusContext:
    entries: tuple[XStatusContextEntry, ...] = ()
    image_inputs: tuple[ConversationImageInput, ...] = ()
    notes: tuple[str, ...] = ()
    _temp_dir: Any = field(default=None, repr=False, compare=False)

    def has_context(self) -> bool:
        return bool(self.entries or self.image_inputs or self.notes)

    def cleanup(self) -> None:
        temp_dir = self._temp_dir
        self._temp_dir = None
        if temp_dir is not None:
            temp_dir.cleanup()


def _normalize_text(value: str, *, max_chars: int) -> str:
    return " ".join((value or "").split())[:max_chars]


def _strip_trailing_punctuation(url: str) -> str:
    stripped = url
    while stripped and stripped[-1] in _TRAILING_PUNCTUATION:
        stripped = stripped[:-1]
    return stripped


def _normalize_host(host: str) -> str:
    normalized = (host or "").lower()
    if normalized.startswith("www."):
        normalized = normalized[4:]
    if normalized.startswith("mobile."):
        normalized = normalized[7:]
    return normalized


def extract_x_status_urls(text: str) -> tuple[str, ...]:
    if not text:
        return ()

    urls: list[str] = []
    seen: set[str] = set()
    for match in _URL_RE.finditer(text):
        candidate = _strip_trailing_punctuation(match.group(0))
        if not candidate:
            continue
        parsed = parse.urlparse(candidate)
        if _normalize_host(parsed.netloc) not in _STATUS_HOSTS:
            continue
        if parse_status_href(candidate) is None or candidate in seen:
            continue
        seen.add(candidate)
        urls.append(candidate)
    return tuple(urls)


def _new_temp_dir() -> Any:
    try:
        return tempfile.TemporaryDirectory(
            prefix="seika-x-status-context-",
            ignore_cleanup_errors=True,
        )
    except TypeError:
        return tempfile.TemporaryDirectory(prefix="seika-x-status-context-")


def _safe_filename(value: str, *, fallback: str, index: int, suffix: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-_")
    if not stem:
        stem = fallback
    safe_suffix = suffix if suffix.startswith(".") else f".{suffix}"
    return f"{index:02d}-{stem[:48]}{safe_suffix[:10]}"


def _preferred_media_url(media: XStatusMedia) -> str:
    if media.kind in {"video", "animated_gif", "gif"} and media.thumbnail_url:
        return media.thumbnail_url
    return media.url or media.thumbnail_url


def _guess_suffix(*, url: str, mime_type: str) -> str:
    path_suffix = Path(parse.urlparse(url).path).suffix[:10]
    if path_suffix:
        return path_suffix
    normalized_mime = (mime_type or "").split(";", 1)[0].strip().lower()
    if normalized_mime == "image/png":
        return ".png"
    if normalized_mime == "image/webp":
        return ".webp"
    if normalized_mime == "image/gif":
        return ".gif"
    return ".jpg"


def _is_allowed_media_url(url: str) -> bool:
    parsed = parse.urlparse(url)
    if parsed.scheme != "https":
        return False
    host = _normalize_host(parsed.hostname or "")
    return host in _MEDIA_HOSTS


def _validate_media_payload(payload: Any, mime_type: str) -> tuple[bytes, str]:
    if not isinstance(payload, (bytes, bytearray)) or not payload:
        raise RuntimeError("downloaded payload is empty")
    if len(payload) > _MAX_X_STATUS_MEDIA_BYTES:
        raise RuntimeError("downloaded payload is too large")
    normalized_mime = (mime_type or "").split(";", 1)[0].strip().lower()
    if normalized_mime and not normalized_mime.startswith("image/"):
        raise RuntimeError("downloaded payload is not an image")
    return bytes(payload), str(mime_type or "")


def _sync_fetch_status_payload(status_id: str) -> dict[str, Any]:
    req = request.Request(
        f"https://api.fxtwitter.com/status/{status_id}",
        headers={"User-Agent": "seika-x-status-context/1.0"},
    )
    with safe_urlopen(req, timeout=20, allowed_hosts=_STATUS_API_HOSTS) as response:
        payload = read_limited_json_response(
            response,
            max_bytes=_MAX_X_STATUS_PAYLOAD_BYTES,
            label="X status payload",
        )
    if not isinstance(payload, dict) or not isinstance(payload.get("tweet"), dict):
        raise RuntimeError("status payload is missing tweet")
    return payload


def _sync_download_binary(url: str) -> tuple[bytes, str]:
    if not _is_allowed_media_url(url):
        raise RuntimeError("media url is not allowed")

    req = request.Request(
        url,
        headers={"User-Agent": "seika-x-status-context/1.0"},
    )
    with safe_urlopen(
        req,
        timeout=20,
        allowed_hosts=_MEDIA_HOSTS,
        allow_cross_host_redirects=True,
    ) as response:
        headers = getattr(response, "headers", None)
        payload = read_limited_response(
            response,
            max_bytes=_MAX_X_STATUS_MEDIA_BYTES,
            label="X status media",
        )
        if hasattr(headers, "get_content_type"):
            mime_type = str(headers.get_content_type() or "")
        else:
            mime_type = str(getattr(headers, "get", lambda *_args, **_kwargs: "")("Content-Type") or "")
    return _validate_media_payload(payload, mime_type)


async def _call_payload_fetcher(
    status_id: str,
    *,
    payload_fetcher: Any = None,
) -> dict[str, Any]:
    if payload_fetcher is None:
        return await asyncio.to_thread(_sync_fetch_status_payload, status_id)
    result = payload_fetcher(status_id)
    if inspect.isawaitable(result):
        result = await result
    if not isinstance(result, dict):
        raise RuntimeError("payload_fetcher returned invalid payload")
    return result


async def _call_binary_fetcher(
    url: str,
    *,
    binary_fetcher: Any = None,
) -> tuple[bytes, str]:
    if not _is_allowed_media_url(url):
        raise RuntimeError("media url is not allowed")

    if binary_fetcher is None:
        return await asyncio.to_thread(_sync_download_binary, url)
    result = binary_fetcher(url)
    if inspect.isawaitable(result):
        result = await result
    if not isinstance(result, tuple) or len(result) != 2:
        raise RuntimeError("binary_fetcher returned invalid payload")
    payload, mime_type = result
    return _validate_media_payload(payload, str(mime_type or ""))


def _coerce_media_items(raw_media: Any) -> list[dict[str, Any]]:
    if isinstance(raw_media, list):
        return [item for item in raw_media if isinstance(item, dict)]
    if not isinstance(raw_media, dict):
        return []

    if isinstance(raw_media.get("all"), list):
        return [item for item in raw_media.get("all", []) if isinstance(item, dict)]

    items: list[dict[str, Any]] = []
    for value in raw_media.values():
        if isinstance(value, dict):
            items.append(value)
        elif isinstance(value, list):
            items.extend(item for item in value if isinstance(item, dict))
    return items


def _parse_status_media(raw_media: Any) -> tuple[XStatusMedia, ...]:
    media_items: list[XStatusMedia] = []
    for item in _coerce_media_items(raw_media):
        media = XStatusMedia(
            kind=_normalize_text(str(item.get("type") or item.get("format") or "media"), max_chars=32).lower(),
            url=str(item.get("url") or ""),
            thumbnail_url=str(item.get("thumbnail_url") or item.get("thumbnailUrl") or ""),
            mime_type=str(item.get("content_type") or item.get("mime_type") or ""),
        )
        if media.url or media.thumbnail_url:
            media_items.append(media)
    return tuple(media_items)


def _parse_status_object(
    raw_status: dict[str, Any],
    *,
    fallback_status_id: str,
    fallback_url: str,
    depth: int = 0,
) -> XStatus:
    author = raw_status.get("author")
    if not isinstance(author, dict):
        author = {}
    status_id = str(raw_status.get("id") or fallback_status_id or "")
    author_screen_name = _normalize_text(
        str(author.get("screen_name") or raw_status.get("screen_name") or ""),
        max_chars=80,
    ).lstrip("@")
    author_name = _normalize_text(
        str(author.get("name") or author_screen_name or "unknown"),
        max_chars=80,
    )
    status_url = str(raw_status.get("url") or fallback_url or "")
    if not status_url and author_screen_name and status_id:
        status_url = f"https://x.com/{author_screen_name}/status/{status_id}"

    quote: XStatus | None = None
    if depth < 1 and isinstance(raw_status.get("quote"), dict):
        quote = _parse_status_object(
            raw_status.get("quote") or {},
            fallback_status_id=str((raw_status.get("quote") or {}).get("id") or ""),
            fallback_url=str((raw_status.get("quote") or {}).get("url") or ""),
            depth=depth + 1,
        )

    return XStatus(
        status_id=status_id,
        url=status_url,
        text=_normalize_text(str(raw_status.get("text") or ""), max_chars=_MAX_STATUS_TEXT_CHARS),
        author_name=author_name,
        author_screen_name=author_screen_name,
        media=_parse_status_media(raw_status.get("media")),
        quote=quote,
    )


def parse_x_status_payload(payload: dict[str, Any], *, status_id: str, canonical_url: str) -> XStatus:
    tweet = payload.get("tweet")
    if not isinstance(tweet, dict):
        raise RuntimeError("status payload is missing tweet")
    return _parse_status_object(
        tweet,
        fallback_status_id=status_id,
        fallback_url=canonical_url,
    )


async def _resolve_referenced_status_message(message: discord.Message) -> tuple[Any | None, str]:
    reference = getattr(message, "reference", None)
    if reference is None:
        return None, ""
    try:
        referenced_message = await resolve_referenced_message(message)
    except Exception:
        return None, "返信先メッセージのXリンクは開けませんでした。"
    if referenced_message is None:
        return None, ""
    return referenced_message, ""


async def prepare_x_status_context(
    message: discord.Message,
    *,
    logger: logging.Logger | None = None,
    payload_fetcher: Any = None,
    binary_fetcher: Any = None,
) -> PreparedXStatusContext:
    active_logger = logger or logging.getLogger(__name__)
    notes: list[str] = []
    candidates: list[tuple[str, str, str]] = []
    seen_status_ids: set[str] = set()

    def _collect(source_label: str, text: str) -> None:
        for url in extract_x_status_urls(text):
            parsed_status = parse_status_href(url)
            if parsed_status is None:
                continue
            _account, status_id, canonical = parsed_status
            if status_id in seen_status_ids:
                continue
            seen_status_ids.add(status_id)
            candidates.append((source_label, status_id, canonical))

    _collect("同じメッセージのXリンク", str(getattr(message, "content", "") or ""))

    referenced_message, reference_note = await _resolve_referenced_status_message(message)
    if reference_note:
        notes.append(reference_note)
    if referenced_message is not None:
        _collect(
            "返信先メッセージのXリンク",
            str(getattr(referenced_message, "content", "") or ""),
        )

    if not candidates:
        return PreparedXStatusContext(notes=tuple(notes))

    if len(candidates) > _MAX_X_STATUS_CONTEXTS:
        notes.append(f"Xリンクは先頭{_MAX_X_STATUS_CONTEXTS}件だけ参照します。")
        candidates = candidates[:_MAX_X_STATUS_CONTEXTS]

    entries: list[XStatusContextEntry] = []
    media_targets: list[tuple[str, str, str, str, XStatusMedia]] = []
    for source_label, status_id, canonical in candidates:
        try:
            payload = await _call_payload_fetcher(status_id, payload_fetcher=payload_fetcher)
            status = parse_x_status_payload(payload, status_id=status_id, canonical_url=canonical)
            entries.append(
                XStatusContextEntry(
                    source_label=source_label,
                    status=status,
                )
            )
            for media in status.media:
                media_targets.append((source_label, "Xポスト画像", status.status_id, status.author_screen_name, media))
            if status.quote is not None:
                for media in status.quote.media:
                    media_targets.append(
                        (
                            source_label,
                            "X引用ポスト画像",
                            status.quote.status_id,
                            status.quote.author_screen_name,
                            media,
                        )
                    )
        except Exception as exc:
            active_logger.info(
                "[x_status_context] fetch_failed source=%s status_id=%s error=%s",
                source_label,
                status_id,
                exc,
            )
            notes.append(f"{source_label}は読み取れませんでした。")

    if not media_targets:
        return PreparedXStatusContext(entries=tuple(entries), notes=tuple(notes))

    selected_targets: list[tuple[str, str, str, str, XStatusMedia]] = []
    for target in media_targets:
        media_url = _preferred_media_url(target[4])
        if media_url:
            selected_targets.append(target)
    if len(selected_targets) > _MAX_X_STATUS_IMAGES:
        notes.append(f"Xポスト画像は先頭{_MAX_X_STATUS_IMAGES}枚だけ参照します。")
        selected_targets = selected_targets[:_MAX_X_STATUS_IMAGES]

    if not selected_targets:
        return PreparedXStatusContext(entries=tuple(entries), notes=tuple(notes))

    temp_dir = _new_temp_dir()
    temp_root = Path(temp_dir.name)
    image_inputs: list[ConversationImageInput] = []
    try:
        for index, (source_label, media_label, status_id, author_screen_name, media) in enumerate(
            selected_targets,
            start=1,
        ):
            media_url = _preferred_media_url(media)
            if not media_url:
                continue
            try:
                payload, mime_type = await _call_binary_fetcher(
                    media_url,
                    binary_fetcher=binary_fetcher,
                )
            except Exception as exc:
                active_logger.info(
                    "[x_status_context] media_download_failed source=%s status_id=%s url=%s error=%s",
                    source_label,
                    status_id,
                    media_url,
                    exc,
                )
                notes.append(f"{source_label}の画像は読み取れませんでした。")
                continue
            suffix = _guess_suffix(url=media_url, mime_type=mime_type or media.mime_type)
            filename = _safe_filename(
                f"{author_screen_name or 'status'}-{status_id or 'x'}",
                fallback="x-status-image",
                index=index,
                suffix=suffix,
            )
            target_path = temp_root / filename
            target_path.write_bytes(payload)
            image_inputs.append(
                ConversationImageInput(
                    source_label=f"{source_label}の{media_label}",
                    filename=filename,
                    image_url=media_url,
                    local_path=str(target_path),
                    mime_type=mime_type or media.mime_type,
                )
            )
    except Exception:
        temp_dir.cleanup()
        raise

    return PreparedXStatusContext(
        entries=tuple(entries),
        image_inputs=tuple(image_inputs),
        notes=tuple(notes),
        _temp_dir=temp_dir,
    )
