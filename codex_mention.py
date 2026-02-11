from __future__ import annotations

def _normalize_codex_prompt(text: str) -> str:
    normalized = " ".join((text or "").split())
    if not normalized:
        return ""
    if normalized.lower() == "codex":
        return ""
    if normalized.lower().startswith("codex "):
        return normalized[6:].strip()
    return normalized


def extract_mention_codex_prompt(content: str, bot_id: int) -> str | None:
    mention_tokens = (f"<@{bot_id}>", f"<@!{bot_id}>")
    if not any(token in content for token in mention_tokens):
        return None

    normalized = content
    for token in mention_tokens:
        normalized = normalized.replace(token, " ")
    return _normalize_codex_prompt(normalized)


def extract_mention_or_reply_codex_prompt(
    content: str,
    bot_id: int,
    *,
    is_reply_to_bot: bool,
) -> str | None:
    prompt = extract_mention_codex_prompt(content, bot_id)
    if prompt is not None:
        return prompt
    if not is_reply_to_bot:
        return None
    return _normalize_codex_prompt(content)
