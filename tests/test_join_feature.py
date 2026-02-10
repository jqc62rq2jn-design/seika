from __future__ import annotations

import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from features.join_feature import JoinFeature
from seika_state import create_runtime_state
from tests.test_support import make_config


class DummyUsageTracker:
    def __init__(self) -> None:
        self.total = 0

    def tokens_used_today(self) -> int:
        return self.total

    def add_tokens(self, used: int) -> None:
        self.total += max(0, used)


class JoinFeatureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config(join_min_messages=2)
        self.state = create_runtime_state(self.config)
        self.usage = DummyUsageTracker()
        self.discord_client = SimpleNamespace(user=SimpleNamespace(id=999))
        self.openai_client = SimpleNamespace()
        self.feature = JoinFeature(
            config=self.config,
            state=self.state,
            usage_tracker=self.usage,
            openai_client=self.openai_client,  # type: ignore[arg-type]
            discord_client=self.discord_client,  # type: ignore[arg-type]
        )

    def _build_message(self, channel_id: int = 456) -> SimpleNamespace:
        channel = SimpleNamespace(
            id=channel_id,
            name="general",
            send=AsyncMock(),
        )
        return SimpleNamespace(
            channel=channel,
            mentions=[],
        )

    def test_should_try_join_false_when_not_enough_messages(self) -> None:
        channel_id = 456
        self.state.messages_since_join[channel_id] = 1
        self.state.recent_messages[channel_id] = deque(
            [
                {"author_id": 1, "author_name": "a", "text": "hello"},
                {"author_id": 2, "author_name": "b", "text": "world"},
            ],
            maxlen=self.config.join_context_messages,
        )

        message = self._build_message(channel_id=channel_id)
        with patch("features.join_feature.random.random", return_value=0.0):
            should = self.feature.should_try_join(message, channel_id)

        self.assertFalse(should)

    async def test_handle_message_sends_join_and_updates_state(self) -> None:
        channel_id = 456
        self.state.messages_since_join[channel_id] = 2
        self.state.recent_messages[channel_id].extend(
            [
                {"author_id": 1, "author_name": "a", "text": "hello"},
                {"author_id": 2, "author_name": "b", "text": "world"},
            ]
        )
        message = self._build_message(channel_id=channel_id)

        with patch("features.join_feature.random.random", return_value=0.0):
            with patch.object(
                self.feature,
                "generate_join",
                new=AsyncMock(return_value=("joined", 42)),
            ):
                sent = await self.feature.handle_message(message, channel_id)

        self.assertTrue(sent)
        message.channel.send.assert_awaited_once_with("joined")
        self.assertEqual(self.usage.tokens_used_today(), 42)
        self.assertEqual(self.state.messages_since_join[channel_id], 0)
