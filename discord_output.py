from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

import discord


DISCORD_MESSAGE_MAX_UNITS = 2000
FEED_TITLE_MAX_UNITS = 500
FEED_SUMMARY_MAX_UNITS = 700
FEED_AUTHOR_MAX_UNITS = 160
FEED_CATEGORY_MAX_UNITS = 160
FEED_URL_MAX_UNITS = 500

_ZERO_WIDTH_SPACE = "\u200b"
_DISCORD_MENTION_RE = re.compile(
    r"@(?:everyone|here)\b|<(?P<kind>@!|@&|@|#)(?P<id>\d{1,20})>",
    re.IGNORECASE,
)


def discord_text_units(value: str) -> int:
    return len((value or "").encode("utf-16-le")) // 2


def truncate_discord_text(value: str, max_units: int) -> str:
    text = str(value or "")
    if max_units <= 0:
        return ""
    if discord_text_units(text) <= max_units:
        return text

    ellipsis = "…"
    content_limit = max_units - discord_text_units(ellipsis)
    if content_limit <= 0:
        return ellipsis if max_units >= 1 else ""

    used_units = 0
    characters: list[str] = []
    for character in text:
        character_units = discord_text_units(character)
        if used_units + character_units > content_limit:
            break
        characters.append(character)
        used_units += character_units
    return "".join(characters).rstrip() + ellipsis


def clamp_external_component(value: str, max_units: int) -> str:
    normalized = " ".join(str(value or "").replace("\r", "\n").split())
    return truncate_discord_text(normalized, max_units)


def escape_discord_mentions(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        kind = match.group("kind")
        mention_id = match.group("id")
        if kind is not None and mention_id is not None:
            return f"<{kind}{_ZERO_WIDTH_SPACE}{mention_id}>"
        return f"@{_ZERO_WIDTH_SPACE}{token[1:]}"

    return _DISCORD_MENTION_RE.sub(replace, str(value or ""))


def prepare_discord_content(value: str, *, max_units: int = DISCORD_MESSAGE_MAX_UNITS) -> str:
    escaped = escape_discord_mentions(value)
    return truncate_discord_text(escaped, max_units)


async def send_discord_text(
    send_method: Callable[..., Awaitable[Any]],
    content: str,
    **kwargs: Any,
) -> Any:
    safe_kwargs = dict(kwargs)
    safe_kwargs["allowed_mentions"] = discord.AllowedMentions.none()
    return await send_method(prepare_discord_content(content), **safe_kwargs)
