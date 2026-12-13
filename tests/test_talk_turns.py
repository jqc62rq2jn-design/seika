from __future__ import annotations

import datetime as dt
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from conversation_agent import ConversationAgentReply
from features.join_feature import JoinFeature
from features.starter_feature import StarterFeature
from message_pipeline import MessagePipeline
from seika_state import create_runtime_state
from tests.test_support import make_config


class TalkTurnTests(unittest.IsolatedAsyncioTestCase):
    """Real pipeline, scorer, generator requests, delivery and metrics; no live clients."""

    def setUp(self) -> None:
        self.now = dt.datetime.now(dt.timezone.utc)
        self.config = make_config(target_channel_ids={456, 457}, join_recent_bot_penalty_window_seconds=60)
        self.state = create_runtime_state(self.config)
        self.state.last_human_message_at[456] = self.now - dt.timedelta(minutes=10)
        self.channel = SimpleNamespace(id=456, name="general", send=AsyncMock())
        client = SimpleNamespace(user=SimpleNamespace(id=999), get_channel=lambda _: self.channel)
        self.agent = AsyncMock()
        self.usage = Mock()
        self.usage.tokens_used_today.return_value = 0
        deps = dict(config=self.config, state=self.state, discord_client=client,
                    usage_tracker=self.usage, conversation_agent=self.agent)
        self.join = JoinFeature(**deps)
        self.starter = StarterFeature(**deps)
        self.pipeline = MessagePipeline(
            config=self.config, state=self.state, join_feature=self.join, starter_feature=self.starter,
            x_link_translation_feature=AsyncMock(),
            link_translation_feature=SimpleNamespace(handle_message=AsyncMock(return_value=False)),
        )
        roll = patch("features.join_feature.random.random", return_value=0.0)
        roll.start()
        self.addCleanup(roll.stop)

    def message(self, content="最近この曲ばかり聴いてる", *, channel=None, bot=False, mid=10):
        return SimpleNamespace(
            id=mid, author=SimpleNamespace(bot=bot, id=mid, display_name="alice"),
            guild=SimpleNamespace(id=123), channel=channel or self.channel,
            created_at=self.now, content=content, mentions=[], attachments=[], reference=None,
        )

    def respond(self, text="イントロが気になるな。", *, incoming=None, pause=None):
        async def generate(request):
            if incoming:
                await self.pipeline.handle_message(incoming)
            if pause:
                self.state.feature_paused[pause] = True
            return ConversationAgentReply(text=text, backend="fake", usage_tokens=7)
        self.agent.generate_reply.side_effect = generate

    def test_score_signals_are_directional_not_hard_throttles(self) -> None:
        self.join.config = replace(self.config, join_probability=0.17)
        context = self.state.recent_messages[456]

        def decide(text="昨日見た映画の話"):
            return self.join.evaluate_join_decision(self.message(text), 456, jitter_roll=0.0)

        with patch("features.join_feature.utc_now", return_value=self.now):
            first = decide()
            self.assertTrue(first.should_try)  # 0.5635, just above 0.55
            self.assertEqual(first.breakdown["streak_penalty"], 0)
            self.state.join_talk_last_activity_at[456] = self.now
            self.state.messages_since_join[456] = 1
            self.assertFalse(decide().should_try)
            self.assertEqual(decide().breakdown["streak_penalty"], -0.08)
            self.state.messages_since_join[456] = 3
            self.assertTrue(decide().should_try)
            self.state.last_bot_activity_at[456] = self.now - dt.timedelta(seconds=30)
            self.assertAlmostEqual(decide().breakdown["recent_bot_penalty"], -0.14)
            self.assertFalse(decide().should_try)
            self.state.last_bot_activity_at[456] = self.now - dt.timedelta(seconds=60)
            self.assertTrue(decide().should_try)
            self.state.messages_since_join[456] = 0
            self.state.join_talk_last_activity_at[456] = self.now - dt.timedelta(hours=1)
            self.assertTrue(decide().should_try)
            context.extend(dict(author_id=i, text="話が弾んでる", created_at=self.now - dt.timedelta(seconds=3-i))
                           for i in range(3))
            fast = decide()
            self.assertGreater(fast.breakdown["conversation_velocity_bonus"], 0)
            self.assertEqual(fast.breakdown["quiet_humans_penalty"], -0.12)
            self.state.last_bot_activity_at[456] = self.state.join_talk_last_activity_at[456] = self.now
            self.assertFalse(decide().should_try)
            question = decide("どうしたらいい？")
            self.assertGreater(question.breakdown["question_bonus"], 0)
            for signal in ("recent_bot_penalty", "quiet_humans_penalty", "streak_penalty"):
                self.assertEqual(question.breakdown[signal], 0)
            self.assertTrue(question.should_try)
            direct = decide("<@999> おはよう")
            self.assertTrue(direct.should_try)
            self.assertGreater(direct.breakdown["mention_bonus"], 0)

    async def test_new_same_millisecond_turn_discards_unsolicited_join(self) -> None:
        self.respond(incoming=self.message("あ", mid=11))
        await self.pipeline.handle_message(self.message())
        self.channel.send.assert_not_awaited()
        self.usage.add_tokens.assert_called_once_with(7)
        self.assertFalse(self.state.bot_message_timestamps[456])
        self.assertFalse(self.state.generation_locks[456].locked())
        req = self.agent.generate_reply.await_args.args[0]
        self.assertEqual((req.thread_key, req.response_mode), ("conversation:456", "social"))

    async def test_new_turn_during_jitter_skips_call(self) -> None:
        self.join.config = replace(self.config, join_delay_min_seconds=2, join_delay_max_seconds=2)
        async def human(_):
            await self.pipeline.handle_message(self.message("あ", mid=11))

        with patch("features.join_feature.asyncio.sleep", side_effect=human) as wait:
            await self.pipeline.handle_message(self.message())
        wait.assert_awaited_once()
        self.agent.generate_reply.assert_not_awaited()
        self.channel.send.assert_not_awaited()

    async def test_explicit_mention_and_real_question_survive_other_people_typing(self) -> None:
        for i, content in enumerate(("<@999> おはよう", "どうしたらいい？", "おすすめを知りたい")):
            mid = 10 + 2 * i
            self.respond(incoming=self.message("あ", mid=mid + 1))
            await self.pipeline.handle_message(self.message(content, mid=mid))
            self.assertEqual(self.channel.send.await_count, i + 1)
        self.assertEqual(self.agent.generate_reply.await_args.args[0].response_mode, "answer")

    async def test_bot_and_other_channel_do_not_interrupt_starter(self) -> None:
        for incoming in (self.message(bot=True), self.message("あ", channel=SimpleNamespace(id=457))):
            self.respond(text="話題その一" if incoming.author.bot else "雨音が変わったな。", incoming=incoming)
            self.state.starter_last_activity_at.clear()
            await self.pipeline.handle_starter_tick(456)
            req = self.agent.generate_reply.await_args.args[0]
            self.assertEqual((req.thread_key, req.response_mode), ("starter:456", "social"))
        self.assertEqual(self.channel.send.await_count, 2)

    async def test_human_interrupts_starter_including_retries(self) -> None:
        self.respond(text="", incoming=self.message("あ"))
        await self.pipeline.handle_starter_tick(456)
        self.agent.generate_reply.assert_awaited_once()
        self.usage.add_tokens.assert_called_once_with(7)
        self.channel.send.assert_not_awaited()
        self.assertNotIn(456, self.state.starter_last_activity_at)

    async def test_pause_during_generation_suppresses_unsent_replies(self) -> None:
        self.respond(pause="starter")
        await self.pipeline.handle_starter_tick(456)
        self.respond(pause="join")
        await self.pipeline.handle_message(self.message("どうしたらいい？"))
        self.state.feature_paused["join"] = False
        self.assertTrue(await self.join.handle_direct_mention_reply(self.message(), prompt_text="どうしたらいい？"))
        self.assertEqual(self.usage.add_tokens.call_count, 3)
        self.channel.send.assert_not_awaited()
        self.assertFalse(self.state.bot_message_timestamps[456])

    async def test_only_delivered_part_is_counted_when_interrupted_between_sentences(self) -> None:
        self.respond(text="イントロがいい。特に二拍目。")
        async def human(_):
            await self.pipeline.handle_message(self.message("あ"))

        with patch("features.common.asyncio.sleep", side_effect=human):
            await self.pipeline.handle_starter_tick(456)
        self.channel.send.assert_awaited_once_with("イントロがいい。")
        self.assertEqual(list(self.state.starter_recent_topics[456]), ["イントロがいい。"])
        self.assertEqual(len(self.state.bot_message_timestamps[456]), 1)
