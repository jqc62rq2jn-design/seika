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
