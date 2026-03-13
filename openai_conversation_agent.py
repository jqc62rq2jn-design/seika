from __future__ import annotations

import logging
from typing import Any

from conversation_agent import (
    ConversationAgentPort,
    ConversationAgentReply,
    ConversationAgentRequest,
    render_memory_sections,
)
from openai_retry import create_chat_completion_with_retry
from seika_env import SeikaConfig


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
        response = await create_chat_completion_with_retry(
            openai_client=self.openai_client,
            model=self.config.openai_model,
            messages=[
                {"role": "system", "content": request.system_guidance},
                {"role": "user", "content": transcript},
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
