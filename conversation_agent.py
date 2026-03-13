from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol


ConversationPurpose = Literal["join", "starter", "direct_mention"]
ConversationResponseMode = Literal["social", "answer"]


@dataclass(frozen=True)
class ConversationAgentRequest:
    channel_id: int
    thread_key: str
    purpose: ConversationPurpose
    response_mode: ConversationResponseMode
    persona_name: str
    system_guidance: str
    conversation_transcript: str
    max_reply_chars: int
    working_memory_summary: str = ""
    retrieved_memories: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConversationAgentReply:
    text: str
    backend: str
    thread_id: str | None = None
    usage_note: str | None = None


class ConversationAgentPort(Protocol):
    async def generate_reply(
        self,
        request: ConversationAgentRequest,
    ) -> ConversationAgentReply:
        ...


_USAGE_TOKENS_RE = re.compile(r"(?:^|\s)tokens=(\d+)(?:\s|$)")


def usage_tokens_from_reply(reply: ConversationAgentReply) -> int:
    usage_note = str(reply.usage_note or "").strip()
    if not usage_note:
        return 0
    match = _USAGE_TOKENS_RE.search(usage_note)
    if match is None:
        return 0
    return max(0, int(match.group(1)))


def render_memory_sections(request: ConversationAgentRequest) -> str:
    parts: list[str] = []
    retrieved = tuple(item for item in request.retrieved_memories if str(item).strip())
    if retrieved:
        parts.append("retrieved_memory:\n" + "\n".join(f"- {item}" for item in retrieved))
    working_summary = str(request.working_memory_summary or "").strip()
    if working_summary:
        parts.append("working_memory:\n" + working_summary)
    return "\n\n".join(parts)
