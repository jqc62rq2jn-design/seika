from __future__ import annotations

import unittest

from codex_exec import CodexExecConfig, CodexExecResult
from conversation_agent import (
    CodexConversationAgent,
    ConversationAgentRequest,
    build_conversation_thread_key,
)


class CodexConversationAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_uses_exec_runner_and_thread_key(self) -> None:
        captured: dict[str, object] = {}

        async def fake_exec_runner(**kwargs) -> CodexExecResult:
            captured.update(kwargs)
            return CodexExecResult(
                run_id="run12345",
                ok=True,
                final_message="generated reply",
                progress_message_count=0,
                progress_agent_message_count=0,
                return_code=0,
                timed_out=False,
            )

        agent = CodexConversationAgent(
            config=CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="gpt-5.4",
                timeout_seconds=300,
                max_reply_chars=1800,
                thread_state_path="/tmp/threads.json",
            ),
            exec_runner=fake_exec_runner,
        )

        response = await agent.generate(
            ConversationAgentRequest(
                messages=[
                    {"role": "system", "content": "system prompt"},
                    {"role": "user", "content": "hello"},
                ],
                channel_id=456,
                feature_name="join",
                thread_variant="direct_reply",
            )
        )

        self.assertEqual(response.text, "generated reply")
        self.assertEqual(response.used_tokens, 0)
        self.assertEqual(response.thread_key, "conversation:join:direct-reply:456")
        self.assertEqual(captured["thread_key"], "conversation:join:direct-reply:456")
        self.assertIn("[system]", str(captured["prompt"]))
        self.assertIn("[user]", str(captured["prompt"]))

    async def test_generate_raises_when_exec_fails(self) -> None:
        async def fake_exec_runner(**kwargs) -> CodexExecResult:
            return CodexExecResult(
                run_id="run12345",
                ok=False,
                final_message="timed out",
                progress_message_count=0,
                progress_agent_message_count=0,
                return_code=1,
                timed_out=True,
            )

        agent = CodexConversationAgent(
            config=CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="gpt-5.4",
                timeout_seconds=300,
                max_reply_chars=1800,
                thread_state_path="/tmp/threads.json",
            ),
            exec_runner=fake_exec_runner,
        )

        with self.assertRaisesRegex(RuntimeError, "timed out"):
            await agent.generate(
                ConversationAgentRequest(
                    messages=[{"role": "user", "content": "hello"}],
                    channel_id=456,
                    feature_name="starter",
                )
            )


class ConversationThreadKeyTests(unittest.TestCase):
    def test_build_conversation_thread_key_normalizes_parts(self) -> None:
        self.assertEqual(
            build_conversation_thread_key(
                feature_name="Join Feature",
                channel_id=456,
                thread_variant="Direct Reply",
            ),
            "conversation:join-feature:direct-reply:456",
        )
