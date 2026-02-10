from __future__ import annotations

import re

MASK_TOKEN = "[id_masked]"

_KEYED_ID_PATTERN = re.compile(
    r"(?i)\b((?:user|channel|guild|thread|message|role|member|operator)_id\s*[:=]\s*)(\d{15,20})\b"
)
_SCOPED_ID_PATTERN = re.compile(
    r"(?i)\b((?:user|channel|guild|thread|message|role|member|operator)\s*:\s*)(\d{15,20})\b"
)
_DISCORD_MENTION_PATTERN = re.compile(r"<([@#][!&]?)(\d{15,20})>")
_BARE_ID_PATTERN = re.compile(r"(?<!\d)(\d{15,20})(?!\d)")


def mask_sensitive_ids(text: str) -> str:
    if not text:
        return text

    masked = _KEYED_ID_PATTERN.sub(rf"\1{MASK_TOKEN}", text)
    masked = _SCOPED_ID_PATTERN.sub(rf"\1{MASK_TOKEN}", masked)
    masked = _DISCORD_MENTION_PATTERN.sub(rf"<\1{MASK_TOKEN}>", masked)
    masked = _BARE_ID_PATTERN.sub(MASK_TOKEN, masked)
    return masked
