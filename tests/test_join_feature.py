from __future__ import annotations

import datetime as dt
import unittest
from collections import deque
from dataclasses import replace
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
            content="",
            created_at=dt.datetime.now(dt.timezone.utc),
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

    def test_evaluate_join_decision_mention_bonus_increases_score(self) -> None:
        channel_id = 456
        self.state.messages_since_join[channel_id] = 4
        now = dt.datetime.now(dt.timezone.utc)
        self.state.recent_messages[channel_id] = deque(
            [
                {"author_id": 1, "author_name": "a", "text": "相談いい？", "created_at": now - dt.timedelta(seconds=12)},
                {"author_id": 2, "author_name": "b", "text": "いいよ", "created_at": now - dt.timedelta(seconds=8)},
                {"author_id": 1, "author_name": "a", "text": "これどう思う？", "created_at": now - dt.timedelta(seconds=3)},
            ],
            maxlen=self.config.join_context_messages,
        )
        plain = self._build_message(channel_id=channel_id)
        mentioned = self._build_message(channel_id=channel_id)
        mentioned.mentions = [SimpleNamespace(id=999)]
        mentioned.content = "seikaどう思う？"

        with patch("features.join_feature.random.random", return_value=0.0):
            plain_decision = self.feature.evaluate_join_decision(plain, channel_id)
        with patch("features.join_feature.random.random", return_value=0.0):
            mention_decision = self.feature.evaluate_join_decision(mentioned, channel_id)

        self.assertGreater(mention_decision.score, plain_decision.score)
        self.assertTrue(mention_decision.mention)

    async def test_handle_message_cancels_after_delay_recheck(self) -> None:
        channel_id = 456
        self.config = replace(
            self.config,
            join_delay_min_seconds=0.01,
            join_delay_max_seconds=0.01,
        )
        self.feature.config = self.config
        self.state.messages_since_join[channel_id] = 4
        now = dt.datetime.now(dt.timezone.utc)
        self.state.recent_messages[channel_id].extend(
            [
                {"author_id": 1, "author_name": "a", "text": "hello", "created_at": now - dt.timedelta(seconds=20)},
                {"author_id": 2, "author_name": "b", "text": "world", "created_at": now - dt.timedelta(seconds=10)},
            ]
        )
        message = self._build_message(channel_id=channel_id)

        async def fake_sleep(_: float) -> None:
            self.state.last_bot_activity_at[channel_id] = dt.datetime.now(dt.timezone.utc)

        with patch("features.join_feature.random.random", return_value=0.0):
            with patch("features.join_feature.asyncio.sleep", new=AsyncMock(side_effect=fake_sleep)):
                with patch.object(
                    self.feature,
                    "generate_join",
                    new=AsyncMock(return_value=("joined", 42)),
                ) as generate_join:
                    sent = await self.feature.handle_message(message, channel_id)

        self.assertFalse(sent)
        generate_join.assert_not_called()
        message.channel.send.assert_not_awaited()

    def test_build_prompt_includes_intent_guidance(self) -> None:
        self.config = replace(
            self.config,
            persona_style_notes="語尾はやわらかめ",
            persona_max_sentences=1,
        )
        self.feature.config = self.config
        context = deque(
            [
                {"author_id": 1, "author_name": "a", "text": "これどう思う？"},
                {"author_id": 2, "author_name": "b", "text": "たしかに"},
            ],
            maxlen=self.config.join_context_messages,
        )
        prompt = self.feature.build_prompt("general", context, intent="clarify_question")
        text = "\n".join(item["content"] for item in prompt)
        self.assertIn("目的: 確認質問", text)
        self.assertIn("人格プリセット:", text)
        self.assertIn("口調メモ: 語尾はやわらかめ", text)
        self.assertIn("返答は日本語で1文", text)

    def test_evaluate_join_decision_suppressed_by_bot_hourly_limit(self) -> None:
        channel_id = 456
        self.config = replace(
            self.config,
            join_cooldown_seconds=0,
            bot_max_messages_per_hour_per_channel=1,
        )
        self.feature.config = self.config
        self.state.messages_since_join[channel_id] = 4
        now = dt.datetime.now(dt.timezone.utc)
        self.state.recent_messages[channel_id].extend(
            [
                {"author_id": 1, "author_name": "a", "text": "hello", "created_at": now - dt.timedelta(seconds=20)},
                {"author_id": 2, "author_name": "b", "text": "world", "created_at": now - dt.timedelta(seconds=10)},
            ]
        )
        self.state.bot_message_timestamps[channel_id].append(now - dt.timedelta(minutes=10))
        self.state.recent_channel_speakers_are_bot[channel_id].extend(
            [False, True, False, False, True, False]
        )

        decision = self.feature.evaluate_join_decision(self._build_message(channel_id=channel_id), channel_id)

        self.assertFalse(decision.should_try)
        self.assertEqual(decision.reason, "bot_hourly_limit")
