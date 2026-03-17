from __future__ import annotations

import base64
import logging
import mimetypes
from pathlib import Path
from typing import Any

from conversation_agent import (
    ConversationAgentPort,
    ConversationAgentReply,
    ConversationAgentRequest,
    render_image_sections,
    render_memory_sections,
)
from openai_retry import create_chat_completion_with_retry
from seika_env import SeikaConfig


def _build_image_part(image_input: Any) -> dict[str, Any] | None:
    local_path = str(getattr(image_input, "local_path", "") or "").strip()
    if local_path:
        payload = Path(local_path).read_bytes()
        mime_type = str(getattr(image_input, "mime_type", "") or "").strip()
        if not mime_type:
            mime_type = mimetypes.guess_type(local_path)[0] or "application/octet-stream"
        encoded = base64.b64encode(payload).decode("ascii")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
        }

    image_url = str(getattr(image_input, "image_url", "") or "").strip()
    if image_url:
        return {
            "type": "image_url",
            "image_url": {"url": image_url},
        }
    return None


class OpenAIConversationAgent(ConversationAgentPort):
    def __init__(
        self,
        *,
        openai_client: Any,
        config: SeikaConfig,
        logger: logging.Logger,
    ) -> None:
        self.openai_client = openai_client
        self.config = config
        self.logger = logger

    async def generate_reply(
        self,
        request: ConversationAgentRequest,
    ) -> ConversationAgentReply:
        feature_name = "mention_reply" if request.purpose == "direct_mention" else request.purpose
        transcript = request.conversation_transcript
        memory_sections = render_memory_sections(request)
        if memory_sections:
            transcript = f"{transcript}\n\nmemory:\n{memory_sections}"
        image_sections = render_image_sections(request)
        if image_sections:
            transcript = f"{transcript}\n\n{image_sections}"
        user_content: str | list[dict[str, Any]] = transcript
        image_parts = [
            part
            for part in (_build_image_part(item) for item in request.image_inputs)
            if part is not None
        ]
        if image_parts:
            user_content = [{"type": "text", "text": transcript}, *image_parts]
        response = await create_chat_completion_with_retry(
            openai_client=self.openai_client,
            model=self.config.openai_model,
            messages=[
                {"role": "system", "content": request.system_guidance},
                {"role": "user", "content": user_content},
            ],
            temperature=0.9,
            max_completion_tokens=self.config.join_max_completion_tokens,
            timeout_seconds=self.config.openai_timeout_seconds,
            retry_count=self.config.openai_retry_count,
            backoff_base_seconds=self.config.openai_retry_backoff_base_seconds,
            backoff_max_seconds=self.config.openai_retry_max_backoff_seconds,
            rate_limit_wait_seconds=self.config.openai_rate_limit_wait_seconds,
            feature_name=feature_name,
            channel_id=request.channel_id,
            logger=self.logger,
        )
        text = (response.choices[0].message.content or "").strip()
        used_tokens = int(getattr(response.usage, "total_tokens", 0) or 0)
        usage_note = f"tokens={used_tokens}" if used_tokens > 0 else None
        return ConversationAgentReply(
            text=text,
            backend="openai",
            thread_id=None,
            usage_note=usage_note,
        )
