from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from codex_restart_notifier import CodexRestartNotifier


class CodexRestartNotifierTests(unittest.IsolatedAsyncioTestCase):
    async def test_mark_started_and_finished(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "inflight.json"
            notifier = CodexRestartNotifier(str(path))

            await notifier.mark_started(
                request_id="req-1",
                source="command",
                user_id=10,
                destination="channel",
                channel_id=123,
            )

            reloaded = CodexRestartNotifier(str(path))
            self.assertEqual(len(reloaded._items), 1)
            self.assertIn("req-1", reloaded._items)

            await reloaded.mark_finished("req-1")
            reloaded2 = CodexRestartNotifier(str(path))
            self.assertEqual(len(reloaded2._items), 0)

    async def test_notify_pending_restarts_sends_channel_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "inflight.json"
            notifier = CodexRestartNotifier(str(path))
            await notifier.mark_started(
                request_id="req-2",
                source="mention",
                user_id=20,
                destination="channel",
                channel_id=456,
            )

            channel = SimpleNamespace(send=AsyncMock())
            client = SimpleNamespace(
                get_channel=lambda channel_id: channel if channel_id == 456 else None,
                fetch_channel=AsyncMock(),
                get_user=lambda _: None,
                fetch_user=AsyncMock(),
            )
            logger = logging.getLogger("test_codex_restart_notifier")

            await notifier.notify_pending_restarts(client=client, logger=logger)

            channel.send.assert_awaited_once()
            self.assertEqual(len(notifier._items), 0)

    async def test_notify_pending_restarts_keeps_entry_on_send_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "inflight.json"
            notifier = CodexRestartNotifier(str(path))
            await notifier.mark_started(
                request_id="req-3",
                source="dm_codex",
                user_id=30,
                destination="dm",
            )

            user = SimpleNamespace(send=AsyncMock(side_effect=RuntimeError("boom")))
            client = SimpleNamespace(
                get_channel=lambda _: None,
                fetch_channel=AsyncMock(),
                get_user=lambda user_id: user if user_id == 30 else None,
                fetch_user=AsyncMock(),
            )
            logger = logging.getLogger("test_codex_restart_notifier")

            await notifier.notify_pending_restarts(client=client, logger=logger)

            self.assertIn("req-3", notifier._items)


if __name__ == "__main__":
    unittest.main()
