from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from x_feed import XFeedMonitor


class XFeedMonitorTests(unittest.IsolatedAsyncioTestCase):
    def _build_monitor(self) -> tuple[XFeedMonitor, SimpleNamespace]:
        state_store = SimpleNamespace(save=Mock())
        monitor = XFeedMonitor(
            client=SimpleNamespace(),
            config=SimpleNamespace(
                parallelism=1,
                target_accounts=["openai"],
                interval_seconds=60,
            ),
            scraper=SimpleNamespace(),
            state_store=state_store,
        )
        return monitor, state_store

    async def test_run_loop_tracks_failure_and_retries(self) -> None:
        monitor, state_store = self._build_monitor()
        monitor.check_all_accounts = AsyncMock(
            side_effect=[RuntimeError("boom"), asyncio.CancelledError()]
        )

        with patch("x_feed.asyncio.sleep", new=AsyncMock()) as sleep_mock:
            with self.assertRaises(asyncio.CancelledError):
                await monitor._run_loop()

        self.assertEqual(monitor.loop_failure_count, 1)
        self.assertEqual(monitor.consecutive_loop_failures, 1)
        self.assertIn("RuntimeError: boom", monitor.last_loop_error)
        self.assertIsNotNone(monitor.last_loop_error_at)
        sleep_mock.assert_awaited_once_with(10)
        state_store.save.assert_not_called()

    async def test_run_loop_resets_consecutive_failures_after_success(self) -> None:
        monitor, state_store = self._build_monitor()
        monitor.loop_failure_count = 2
        monitor.consecutive_loop_failures = 2
        monitor.check_all_accounts = AsyncMock(return_value=None)
        monitor._sleep_until_next_tick = AsyncMock(side_effect=asyncio.CancelledError())

        with self.assertRaises(asyncio.CancelledError):
            await monitor._run_loop()

        self.assertEqual(monitor.loop_failure_count, 2)
        self.assertEqual(monitor.consecutive_loop_failures, 0)
        self.assertIsNotNone(monitor.last_success_at)
        state_store.save.assert_called_once_with()
