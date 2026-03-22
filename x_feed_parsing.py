from __future__ import annotations

import re
from urllib.parse import urljoin


STATUS_URL_RE = re.compile(
    r"https?://(?:www\.|mobile\.)?(?:x|twitter|fxtwitter|fixupx)\.com/([^/]+)/status/(\d+)"
)
REPLY_HINT_RE = re.compile(r"(replying to|in reply to|返信先)", re.IGNORECASE)
PINNED_HINTS = ("pinned", "固定", "固定された")
TIMESTAMP_LINE_RE = re.compile(r"^\d+\s*(?:秒|分|時間|日|週|月|年|s|m|h|d|w)$", re.IGNORECASE)


def normalize_handle(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def parse_accounts(raw: str) -> list[str]:
    candidates = [normalize_handle(v) for v in re.split(r"[\s,]+", raw) if v.strip()]
    seen: set[str] = set()
    result: list[str] = []
    for handle in candidates:
        if not handle or handle in seen:
            continue
        seen.add(handle)
        result.append(handle)
    return result


def x_to_fxtwitter(url: str) -> str:
    return re.sub(
        r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com",
        "https://fxtwitter.com",
        url,
    )


def x_to_gfxtwitter(url: str) -> str:
    return re.sub(
        r"^https?://(?:www\.|mobile\.|g\.)?(?:x|twitter|fxtwitter|fixupx)\.com",
        "https://g.fxtwitter.com",
        url,
    )


def pick_display_name(raw: str, handle: str) -> str:
    normalized_handle = normalize_handle(handle)
    lines = [
        line.strip()
        for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ]
    for line in lines:
        if (
            not line
            or line.startswith("@")
            or line == "·"
            or TIMESTAMP_LINE_RE.fullmatch(line)
        ):
            continue
        return line
    return normalized_handle


def parse_status_href(href: str | None) -> tuple[str, str, str] | None:
    if not href:
        return None
    full = urljoin("https://x.com", href)
    match = STATUS_URL_RE.search(full)
    if not match:
        return None

    account = normalize_handle(match.group(1))
    tweet_id = match.group(2)
    canonical = f"https://x.com/{account}/status/{tweet_id}"
    return account, tweet_id, canonical


def is_reply_tweet(article_text: str, social_text: str = "") -> bool:
    combined = f"{social_text} {article_text}".strip()
    if not combined:
        return False
    return bool(REPLY_HINT_RE.search(combined))


def is_pinned_tweet(article_text: str, social_text: str = "") -> bool:
    combined = f"{social_text} {article_text}".lower()
    return any(hint in combined for hint in PINNED_HINTS)
