from __future__ import annotations

import re


def extract_mention_codex_prompt(content: str, bot_id: int) -> str | None:
    mention_tokens = (f"<@{bot_id}>", f"<@!{bot_id}>")
    if not any(token in content for token in mention_tokens):
        return None

    normalized = content
    for token in mention_tokens:
        normalized = normalized.replace(token, " ")
    normalized = " ".join(normalized.split())

    match = re.match(r"(?i)^codex(?:\s+(.*))?$", normalized)
    if not match:
        return None
    return (match.group(1) or "").strip()
