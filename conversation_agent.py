from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol


ConversationPurpose = Literal["join", "starter", "direct_mention"]
ConversationResponseMode = Literal["social", "answer"]


@dataclass(frozen=True)
class ConversationImageInput:
    source_label: str
    filename: str
    image_url: str = ""
    local_path: str = ""
    mime_type: str = ""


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
    direct_user_input_text: str = ""
    reply_target_context_text: str = ""
    working_memory_summary: str = ""
    retrieved_memories: tuple[str, ...] = ()
    image_inputs: tuple[ConversationImageInput, ...] = ()
    image_notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConversationAgentReply:
    text: str
    backend: str
    thread_id: str | None = None
    usage_note: str | None = None
    usage_tokens: int | None = None


class ConversationAgentPort(Protocol):
    async def generate_reply(
        self,
        request: ConversationAgentRequest,
    ) -> ConversationAgentReply:
        ...


_USAGE_TOKENS_RE = re.compile(r"(?:^|\s)tokens=(\d+)(?:\s|$)")


def usage_tokens_from_reply(reply: ConversationAgentReply) -> int:
    if (
        isinstance(reply.usage_tokens, int)
        and not isinstance(reply.usage_tokens, bool)
        and reply.usage_tokens >= 0
    ):
        return reply.usage_tokens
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


def render_direct_reply_sections(request: ConversationAgentRequest) -> str:
    parts: list[str] = []
    direct_user_input = str(request.direct_user_input_text or "").strip()
    if direct_user_input:
        parts.append("direct_request:\n" + direct_user_input)
    reply_target = str(request.reply_target_context_text or "").strip()
    if reply_target:
        parts.append("reply_target:\n" + reply_target)
    return "\n\n".join(parts)


def render_image_sections(request: ConversationAgentRequest) -> str:
    parts: list[str] = []
    image_inputs = tuple(
        item
        for item in request.image_inputs
        if str(item.source_label or "").strip() or str(item.filename or "").strip()
    )
    if image_inputs:
        lines = ["image_context:"]
        for index, item in enumerate(image_inputs, start=1):
            label = " ".join((item.source_label or "").split()) or "画像"
            filename = " ".join((item.filename or "").split()) or f"image_{index}"
            lines.append(f"- image_{index}: {label} / {filename}")
        parts.append("\n".join(lines))
    notes = tuple(note for note in request.image_notes if str(note).strip())
    if notes:
        parts.append("image_read_notes:\n" + "\n".join(f"- {note}" for note in notes))
    return "\n\n".join(parts)
