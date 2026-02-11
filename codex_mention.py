from __future__ import annotations

def extract_mention_codex_prompt(content: str, bot_id: int) -> str | None:
    mention_tokens = (f"<@{bot_id}>", f"<@!{bot_id}>")
    if not any(token in content for token in mention_tokens):
        return None

    normalized = content
    for token in mention_tokens:
        normalized = normalized.replace(token, " ")
    normalized = " ".join(normalized.split())

    if not normalized:
        return ""

    if normalized.lower() == "codex":
        return ""
    if normalized.lower().startswith("codex "):
        return normalized[6:].strip()
    return normalized
