from __future__ import annotations

import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from senryu_commands import SenryuCommandDeps, SenryuCommandHandlers
from senryu_store import SenryuStore, StoredSenryu


class _FakeTree:
    def __init__(self) -> None:
        self.commands: list[str] = []

    def command(self, *, name: str, description: str):
        def decorator(func):
            self.commands.append(name)
            return func

        return decorator


class SenryuCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.store = SenryuStore(f"{self.tmp_dir.name}/senryu.json")
        self.tree = _FakeTree()
        self.handlers = SenryuCommandHandlers(
            SenryuCommandDeps(
                tree=self.tree,
                store=self.store,
                is_operator=lambda user_id: user_id == 999,
            )
        )
        self.handlers.register()

    async def asyncTearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _interaction(self, *, user_id: int = 100, manage_channels: bool = False, manage_guild: bool = False):
        response = SimpleNamespace(send_message=AsyncMock())
        return SimpleNamespace(
            guild=SimpleNamespace(id=1),
            channel=SimpleNamespace(id=2),
            user=SimpleNamespace(id=user_id),
            permissions=SimpleNamespace(manage_channels=manage_channels, manage_guild=manage_guild),
            response=response,
        )

    async def test_registers_top_level_commands(self) -> None:
        self.assertEqual(sorted(self.tree.commands), ["delete", "detect", "mute", "rank", "unmute"])

    async def test_rank_uses_top_level_command_behavior(self) -> None:
        self.store.add_entry(
            StoredSenryu(
                guild_id=1,
                channel_id=2,
                message_id=10,
                user_id=100,
                user_name="alice",
                content="ふるいけや...",
                lines=("ふるいけや", "かわずとびこむ", "みずのおと"),
                created_at="2026-03-21T00:00:00+00:00",
            )
        )
        interaction = self._interaction()

        await self.handlers.rank(interaction)

        interaction.response.send_message.assert_awaited_once()
        sent = interaction.response.send_message.await_args.args[0]
        self.assertIn("川柳ランキング", sent)
        self.assertIn("alice", sent)

    async def test_delete_blocks_other_user_without_permission(self) -> None:
        interaction = self._interaction(user_id=100)
        target_user = SimpleNamespace(id=200, display_name="bob", name="bob")

        await self.handlers.delete(interaction, user=target_user)

        interaction.response.send_message.assert_awaited_once()
        self.assertIn("サーバー管理権限", interaction.response.send_message.await_args.args[0])

    async def test_delete_removes_latest_entry_for_self(self) -> None:
        self.store.add_entry(
            StoredSenryu(
                guild_id=1,
                channel_id=2,
                message_id=10,
                user_id=100,
                user_name="alice",
                content="ふるいけや...",
                lines=("ふるいけや", "かわずとびこむ", "みずのおと"),
                created_at="2026-03-21T00:00:00+00:00",
            )
        )
        interaction = self._interaction(user_id=100)

        await self.handlers.delete(interaction, user=None)

        interaction.response.send_message.assert_awaited_once()
        self.assertEqual(self.store.rank_by_user(1), [])
