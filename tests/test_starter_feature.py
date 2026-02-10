from __future__ import annotations

import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from features.starter_feature import StarterFeature
from seika_state import create_runtime_state
from tests.test_support import make_config


class DummyUsageTracker:
    def __init__(self) -> None:
        self.total = 0

    def tokens_used_today(self) -> int:
        return self.total

    def add_tokens(self, used: int) -> None:
        self.total += max(0, used)


class StarterFeatureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config(
            starter_idle_start_seconds=60,
            starter_idle_max_seconds=120,
            starter_generation_attempts=2,
        )
        self.state = create_runtime_state(self.config)
        self.usage = DummyUsageTracker()
        self.channel = SimpleNamespace(
            id=456,
            name="general",
            send=AsyncMock(),
        )
        self.discord_client = SimpleNamespace(
            get_channel=lambda channel_id: self.channel if channel_id == 456 else None,
            fetch_channel=AsyncMock(return_value=self.channel),
        )
        self.openai_client = SimpleNamespace()
        self.feature = StarterFeature(
            config=self.config,
            state=self.state,
            usage_tracker=self.usage,
            openai_client=self.openai_client,  # type: ignore[arg-type]
            discord_client=self.discord_client,
        )

    def test_starter_probability_ramp(self) -> None:
        self.assertEqual(self.feature.starter_probability(10), 0.0)
        self.assertAlmostEqual(self.feature.starter_probability(90), 0.5, places=3)
        self.assertAlmostEqual(self.feature.starter_probability(130), 1.0, places=3)

    async def test_maybe_start_sends_message_when_conditions_met(self) -> None:
        channel_id = 456
        now = dt.datetime.now(dt.timezone.utc)
        self.state.last_human_message_at[channel_id] = now - dt.timedelta(seconds=200)
        self.state.recent_messages[channel_id].append(
            {"author_id": 1, "author_name": "alice", "text": "hello"}
        )

        with patch("features.starter_feature.random.random", side_effect=[0.0, 0.0]):
            with patch.object(
                self.feature,
                "generate_starter",
                new=AsyncMock(return_value=("starter text", 11)),
            ):
                sent = await self.feature.maybe_start(channel_id)

        self.assertTrue(sent)
        self.channel.send.assert_awaited_once_with("starter text")
        self.assertEqual(self.usage.tokens_used_today(), 11)
        self.assertEqual(self.state.messages_since_join[channel_id], 0)
