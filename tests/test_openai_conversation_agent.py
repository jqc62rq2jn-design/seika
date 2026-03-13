from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from conversation_agent import ConversationAgentRequest
from openai_conversation_agent import OpenAIConversationAgent
from tests.test_support import make_config


class OpenAIConversationAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_reply_uses_request_fields_and_returns_usage_note(self) -> None:
        agent = OpenAIConversationAgent(
            openai_client=SimpleNamespace(),
            config=make_config(),
            logger=SimpleNamespace(),
        )
        request = ConversationAgentRequest(
            channel_id=456,
            thread_key="conversation:456",
            purpose="join",
            response_mode="social",
            persona_name="seika",
            system_guidance="system",
            conversation_transcript="transcript",
            max_reply_chars=300,
        )
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=" joined "))],
            usage=SimpleNamespace(total_tokens=12),
        )

        with patch(
            "openai_conversation_agent.create_chat_completion_with_retry",
            new=AsyncMock(return_value=response),
        ) as create_chat_completion:
            reply = await agent.generate_reply(request)

        create_chat_completion.assert_awaited_once()
        kwargs = create_chat_completion.await_args.kwargs
        self.assertEqual(kwargs["messages"][0]["content"], "system")
        self.assertEqual(kwargs["messages"][1]["content"], "transcript")
        self.assertEqual(kwargs["feature_name"], "join")
        self.assertEqual(reply.text, "joined")
        self.assertEqual(reply.backend, "openai")
        self.assertEqual(reply.usage_note, "tokens=12")


if __name__ == "__main__":
    unittest.main()
