from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from senryu_feature import SenryuFeature
from senryu_store import SenryuStore


class SenryuFeatureTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.store = SenryuStore(f"{self.tmp_dir.name}/senryu.json")
        self.feature = SenryuFeature(store=self.store)

    async def asyncTearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _message(self, content: str, *, parent_id: int | None = None) -> SimpleNamespace:
        parent = SimpleNamespace(id=parent_id) if parent_id is not None else None
        return SimpleNamespace(
            id=10,
            content=content,
            created_at=dt.datetime.now(dt.timezone.utc),
            author=SimpleNamespace(id=100, display_name="alice", bot=False),
            guild=SimpleNamespace(id=1),
            channel=SimpleNamespace(id=2, parent=parent, parent_id=parent_id, send=AsyncMock()),
            reply=AsyncMock(),
        )

    async def test_detected_senryu_is_saved_and_replied(self) -> None:
        message = self._message("ふるいけやかわずとびこむみずのおと")

        handled = await self.feature.handle_message(message, 2)

        self.assertTrue(handled)
        message.reply.assert_awaited_once()
        self.assertEqual(
            message.reply.await_args.args[0],
            "川柳を検知。\nふるいけや\nかわずとびこむ\nみずのおと",
        )
        self.assertEqual(self.store.rank_by_user(1), [("alice", 1)])

    async def test_yome_generates_from_saved_entries(self) -> None:
        await self.feature.handle_message(self._message("ふるいけやかわずとびこむみずのおと"), 2)
        await self.feature.handle_message(self._message("あさやけやすずしいかぜがまどをぬけ"), 2)
        message = self._message("詠め")

        handled = await self.feature.handle_message(message, 2)

        self.assertTrue(handled)
        message.reply.assert_awaited_once()

    async def test_parent_channel_mute_skips_thread_detection(self) -> None:
        self.store.set_channel_muted(1, 99, True)
        message = self._message("ふるいけやかわずとびこむみずのおと", parent_id=99)

        handled = await self.feature.handle_message(message, 2)

        self.assertFalse(handled)
        message.reply.assert_not_called()

    async def test_excluded_user_is_not_auto_detected(self) -> None:
        feature = SenryuFeature(store=self.store, excluded_user_ids={100})
        message = self._message("ふるいけやかわずとびこむみずのおと")

        handled = await feature.handle_message(message, 2)

        self.assertFalse(handled)
        message.reply.assert_not_called()
        self.assertEqual(self.store.rank_by_user(1), [])
