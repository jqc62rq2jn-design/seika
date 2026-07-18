from __future__ import annotations

import re
from urllib import parse

from discord_output import send_discord_text
from x_feed_parsing import x_to_fxtwitter


URL_RE = re.compile(r"https?://[^\s<>()]+", re.IGNORECASE)
TRAILING_PUNCTUATION = ".,!?;:)]}>'\"。、，．！？；：）］｝」』》〉"


def _strip_trailing_punctuation(url: str) -> str:
    stripped = url
    while stripped and stripped[-1] in TRAILING_PUNCTUATION:
        stripped = stripped[:-1]
    return stripped


def _is_x_host(host: str) -> bool:
    normalized_host = host.lower()
    if normalized_host.startswith("www."):
        normalized_host = normalized_host[4:]
    if normalized_host.startswith("mobile."):
        normalized_host = normalized_host[7:]
    return normalized_host in {"x.com", "twitter.com"}


def extract_x_urls(text: str) -> list[str]:
    if not text:
        return []

    urls: list[str] = []
    seen: set[str] = set()
    for match in URL_RE.finditer(text):
        candidate = _strip_trailing_punctuation(match.group(0))
        if not candidate:
            continue

        parsed = parse.urlparse(candidate)
        if not _is_x_host(parsed.netloc):
            continue

        if candidate in seen:
            continue
        seen.add(candidate)
        urls.append(candidate)
    return urls


def convert_x_urls_to_fxtwitter(text: str) -> list[str]:
    return [x_to_fxtwitter(url) for url in extract_x_urls(text)]


async def send_fxtwitter_message(channel: object, share_urls: list[str]) -> bool:
    normalized_urls = [url.strip() for url in share_urls if (url or "").strip()]
    if not normalized_urls:
        return False

    send_method = getattr(channel, "send", None)
    if not callable(send_method):
        return False

    await send_discord_text(send_method, "\n".join(normalized_urls))
    return True


__all__ = [
    "convert_x_urls_to_fxtwitter",
    "extract_x_urls",
    "send_fxtwitter_message",
]
