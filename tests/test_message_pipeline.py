from __future__ import annotations

import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from message_pipeline import MessagePipeline
from seika_state import create_runtime_state
from tests.test_support import make_config


class MessagePipelineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.config = make_config(target_guild_id=123, target_channel_ids={456})
        self.state = create_runtime_state(self.config)
        self.join_feature = SimpleNamespace(
            handle_message=AsyncMock(),
            handle_reference_task_mention=AsyncMock(return_value=True),
            extract_direct_address_prompt=Mock(return_value="依頼"),
            has_explicit_mention=Mock(return_value=False),
            is_reference_task_target=Mock(return_value=False),
            is_direct_address=Mock(return_value=False),
        )
        self.starter_feature = SimpleNamespace(maybe_start=AsyncMock())
        self.x_link_feature = SimpleNamespace(handle_message=AsyncMock())
        self.link_feature = SimpleNamespace(handle_message=AsyncMock())
        self.dm_codex_handler = AsyncMock()
        self.mention_codex_handler = AsyncMock(return_value=False)
        self.talk_memory = SimpleNamespace(record_user_message=Mock())
        self.pipeline = MessagePipeline(
            config=self.config,
            state=self.state,
            join_feature=self.join_feature,  # type: ignore[arg-type]
            starter_feature=self.starter_feature,  # type: ignore[arg-type]
            x_link_translation_feature=self.x_link_feature,  # type: ignore[arg-type]
            link_translation_feature=self.link_feature,  # type: ignore[arg-type]
            dm_codex_handler=self.dm_codex_handler,
            mention_codex_handler=self.mention_codex_handler,
            talk_memory=self.talk_memory,  # type: ignore[arg-type]
        )

    def _build_message(self, *, content: str = "hello world", bot: bool = False) -> SimpleNamespace:
        return SimpleNamespace(
            author=SimpleNamespace(bot=bot, id=10, display_name="alice"),
            guild=SimpleNamespace(id=123),
            channel=SimpleNamespace(id=456),
            created_at=dt.datetime.now(dt.timezone.utc),
            content=content,
            attachments=[],
            mentions=[],
            reference=None,
        )

    def _build_dm_message(self, *, content: str = "deploy先を見て") -> SimpleNamespace:
        return SimpleNamespace(
            author=SimpleNamespace(bot=False, id=10, display_name="alice"),
            guild=None,
            channel=SimpleNamespace(id=999),
            created_at=dt.datetime.now(dt.timezone.utc),
            content=content,
            attachments=[],
        )

    async def test_pipeline_routes_dm_to_codex_handler(self) -> None:
        message = self._build_dm_message(content="デプロイ先の設定を確認して")
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.dm_codex_handler.assert_awaited_once_with(message)
        self.mention_codex_handler.assert_not_called()
        self.join_feature.handle_message.assert_not_called()

    async def test_pipeline_ignores_bot_message_before_join(self) -> None:
        message = self._build_message(content="ふるいけやかわずとびこむみずのおと", bot=True)

        await self.pipeline.handle_message(message)

        self.mention_codex_handler.assert_not_called()
        self.x_link_feature.handle_message.assert_not_called()
        self.link_feature.handle_message.assert_not_called()
        self.join_feature.handle_message.assert_not_called()

    async def test_pipeline_skips_starter_when_target_guild_is_missing(self) -> None:
        self.pipeline.config = make_config(target_guild_id=0, target_channel_ids={456})

        await self.pipeline.handle_starter_tick(456)

        self.starter_feature.maybe_start.assert_not_awaited()

    async def test_pipeline_stops_when_mention_codex_handler_handles_message(self) -> None:
        message = self._build_message(content="<@999> 状態を確認")
        self.mention_codex_handler = AsyncMock(return_value=True)
        self.pipeline.mention_codex_handler = self.mention_codex_handler
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.mention_codex_handler.assert_awaited_once_with(message)
        self.link_feature.handle_message.assert_not_called()
        self.join_feature.handle_message.assert_not_called()

    async def test_pipeline_routes_reply_mention_to_reference_task_before_mention_handler(self) -> None:
        message = self._build_message(content="<@999> これスペイン語に訳して")
        message.reference = SimpleNamespace(
            resolved=SimpleNamespace(
                author=SimpleNamespace(id=20, display_name="bob"),
                content="hello world",
            ),
            message_id=321,
        )
        message.mentions = [SimpleNamespace(id=999)]
        self.join_feature.has_explicit_mention.return_value = True
        self.join_feature.is_reference_task_target.return_value = True
        self.join_feature.extract_direct_address_prompt.return_value = "これスペイン語に訳して"
        self.mention_codex_handler = AsyncMock(return_value=True)
        self.pipeline.mention_codex_handler = self.mention_codex_handler
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.join_feature.handle_reference_task_mention.assert_awaited_once_with(
            message,
            prompt_text="これスペイン語に訳して",
        )
        self.mention_codex_handler.assert_not_called()
        self.join_feature.handle_message.assert_not_called()
        self.link_feature.handle_message.assert_not_called()

    async def test_pipeline_keeps_plain_talk_for_reply_mention_to_bot(self) -> None:
        message = self._build_message(content="<@999> それってどういう意味？")
        message.reference = SimpleNamespace(
            resolved=SimpleNamespace(
                author=SimpleNamespace(id=999, display_name="seika"),
                content="前の聖華の発言",
            ),
            message_id=777,
        )
        message.mentions = [SimpleNamespace(id=999)]
        self.join_feature.has_explicit_mention.return_value = True
        self.join_feature.is_reference_task_target.return_value = False
        self.mention_codex_handler = AsyncMock(return_value=False)
        self.pipeline.mention_codex_handler = self.mention_codex_handler
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.join_feature.handle_reference_task_mention.assert_not_called()
        self.mention_codex_handler.assert_awaited_once_with(message)
        self.join_feature.handle_message.assert_awaited_once_with(message, 456)

    async def test_pipeline_continues_when_mention_codex_handler_does_not_handle(self) -> None:
        message = self._build_message(content="今日はいい天気ですね")
        self.mention_codex_handler = AsyncMock(return_value=False)
        self.pipeline.mention_codex_handler = self.mention_codex_handler
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.mention_codex_handler.assert_awaited_once_with(message)
        self.join_feature.handle_message.assert_awaited_once_with(message, 456)

    async def test_pipeline_routes_message_to_join_when_mention_handler_is_disabled(self) -> None:
        message = self._build_message(content="<@999> 今日はいい天気ですね")
        self.pipeline.mention_codex_handler = None
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.join_feature.handle_message.assert_awaited_once_with(message, 456)

    async def test_pipeline_ignores_out_of_scope_message_after_mention_handler_declines(self) -> None:
        message = self._build_message(content="<@999> 今日はいい天気ですね")
        message.channel.id = 999
        self.mention_codex_handler = AsyncMock(return_value=False)
        self.pipeline.mention_codex_handler = self.mention_codex_handler
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.mention_codex_handler.assert_awaited_once_with(message)
        self.x_link_feature.handle_message.assert_not_called()
        self.link_feature.handle_message.assert_not_called()
        self.join_feature.handle_message.assert_not_called()
        self.assertEqual(self.state.messages_since_join[456], 0)

    async def test_pipeline_continues_to_join_when_x_link_feature_handles_message(self) -> None:
        message = self._build_message(content="https://x.com/openai/status/1")
        self.x_link_feature.handle_message = AsyncMock(return_value=True)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.x_link_feature.handle_message.assert_awaited_once_with(message, 456)
        self.link_feature.handle_message.assert_awaited_once_with(message, 456)
        self.join_feature.handle_message.assert_awaited_once_with(message, 456)

    async def test_pipeline_runs_link_feature_even_when_x_link_feature_handles_message(self) -> None:
        message = self._build_message(content="https://x.com/openai/status/1 https://music.apple.com/us/song/test/123")
        self.x_link_feature.handle_message = AsyncMock(return_value=True)
        self.link_feature.handle_message = AsyncMock(return_value=True)

        await self.pipeline.handle_message(message)

        self.x_link_feature.handle_message.assert_awaited_once_with(message, 456)
        self.link_feature.handle_message.assert_awaited_once_with(message, 456)
        self.join_feature.handle_message.assert_not_called()

    async def test_pipeline_ignores_low_signal_message(self) -> None:
        message = self._build_message(content="/cmd")
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.join_feature.handle_message.assert_not_called()
        self.assertEqual(self.state.messages_since_join[456], 0)

    async def test_pipeline_routes_low_signal_direct_mention_to_join_feature(self) -> None:
        message = self._build_message(content="？")
        message.mentions = [SimpleNamespace(id=999)]
        self.join_feature.is_direct_address.return_value = True
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.join_feature.handle_message.assert_awaited_once_with(message, 456)
        self.assertEqual(self.state.messages_since_join[456], 1)
        self.assertEqual(len(self.state.recent_messages[456]), 1)
        self.talk_memory.record_user_message.assert_called_once()

    async def test_pipeline_routes_low_signal_reply_to_bot_to_join_feature(self) -> None:
        message = self._build_message(content="うん")
        message.reference = SimpleNamespace(
            resolved=SimpleNamespace(author=SimpleNamespace(id=999))
        )
        self.join_feature.is_direct_address.return_value = True
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.join_feature.handle_message.assert_awaited_once_with(message, 456)
        self.assertEqual(self.state.messages_since_join[456], 1)
        self.assertEqual(len(self.state.recent_messages[456]), 1)
        self.talk_memory.record_user_message.assert_called_once()

    async def test_pipeline_routes_normal_message_to_join_feature(self) -> None:
        message = self._build_message(content="今日はいい天気ですね")
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)

        await self.pipeline.handle_message(message)

        self.join_feature.handle_message.assert_awaited_once_with(message, 456)
        self.assertEqual(self.state.messages_since_join[456], 1)
        self.assertEqual(len(self.state.recent_messages[456]), 1)
        self.talk_memory.record_user_message.assert_called_once()
        kwargs = self.talk_memory.record_user_message.call_args.kwargs
        self.assertEqual(kwargs["guild_id"], 123)
        self.assertEqual(
            kwargs["scope_key"],
            "talk:conversation:guild:123:channel:456",
        )

    async def test_pipeline_skips_join_when_join_feature_paused(self) -> None:
        message = self._build_message(content="普通のメッセージです")
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)
        self.state.feature_paused["join"] = True

        await self.pipeline.handle_message(message)

        self.join_feature.handle_message.assert_not_called()
        self.assertEqual(self.state.messages_since_join[456], 1)

    async def test_handle_starter_tick_skips_when_paused(self) -> None:
        self.state.feature_paused["starter"] = True

        await self.pipeline.handle_starter_tick(456)

        self.starter_feature.maybe_start.assert_not_called()

    async def test_pipeline_skips_join_when_channel_policy_disables_it(self) -> None:
        message = self._build_message(content="普通のメッセージです")
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=False)
        self.pipeline.feature_policy_resolver = lambda channel_id, feature: feature != "join"

        await self.pipeline.handle_message(message)

        self.join_feature.handle_message.assert_not_called()
        self.assertEqual(self.state.messages_since_join[456], 1)

    async def test_pipeline_skips_x_link_translation_when_channel_policy_disables_it(self) -> None:
        message = self._build_message(content="https://x.com/openai/status/1")
        self.x_link_feature.handle_message = AsyncMock(return_value=True)
        self.link_feature.handle_message = AsyncMock(return_value=False)
        self.pipeline.feature_policy_resolver = (
            lambda channel_id, feature: feature != "x_link_translation"
        )

        await self.pipeline.handle_message(message)

        self.x_link_feature.handle_message.assert_not_called()
        self.link_feature.handle_message.assert_awaited_once_with(message, 456)
        self.join_feature.handle_message.assert_awaited_once_with(message, 456)

    async def test_pipeline_skips_link_translation_when_channel_policy_disables_it(self) -> None:
        message = self._build_message(content="https://music.apple.com/us/song/test/123")
        self.x_link_feature.handle_message = AsyncMock(return_value=False)
        self.link_feature.handle_message = AsyncMock(return_value=True)
        self.pipeline.feature_policy_resolver = (
            lambda channel_id, feature: feature != "link_translation"
        )

        await self.pipeline.handle_message(message)

        self.x_link_feature.handle_message.assert_awaited_once_with(message, 456)
        self.link_feature.handle_message.assert_not_called()
        self.join_feature.handle_message.assert_awaited_once_with(message, 456)
