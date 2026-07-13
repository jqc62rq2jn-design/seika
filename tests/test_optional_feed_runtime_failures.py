from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from apple_newsroom_feed_service import AppleNewsroomFeedService
from cover_feed_service import CoverFeedService
from coveredge_feed_service import CoveredgeFeedService
from openai_release_feed_service import OpenAIReleaseFeedService
from pixiv_feed_service import PixivFeedService
from white_house_feed_service import WhiteHouseFeedService
from youtube_feed_service import YouTubeFeedService


class OptionalFeedRuntimeFailureTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _factories():
        return (
            ("pixiv_feed", lambda: PixivFeedService(discord_client=SimpleNamespace(), enabled=True)),
            (
                "youtube_feed",
                lambda: YouTubeFeedService(discord_client=SimpleNamespace(), enabled=True),
            ),
            ("cover_feed", lambda: CoverFeedService(discord_client=SimpleNamespace(), enabled=True)),
            (
                "coveredge_feed",
                lambda: CoveredgeFeedService(discord_client=SimpleNamespace(), enabled=True),
            ),
            (
                "apple_newsroom_feed",
                lambda: AppleNewsroomFeedService(
                    discord_client=SimpleNamespace(),
                    enabled=True,
                ),
            ),
            (
                "white_house_feed",
                lambda: WhiteHouseFeedService(discord_client=SimpleNamespace(), enabled=True),
            ),
            (
                "openai_release_feed",
                lambda: OpenAIReleaseFeedService(
                    discord_client=SimpleNamespace(),
                    enabled=True,
                ),
            ),
        )

    async def test_runtime_failure_restarts_each_monitor_after_backoff(self) -> None:
        loop = asyncio.get_running_loop()
        for feed_name, factory in self._factories():
            with self.subTest(feed=feed_name):
                service = factory()
                service._begin_monitor_supervision()
                service._monitor_restart_delays = (0,)
                service._monitor_stability_reset_seconds = 3600
                service.started = True
                failed_task = loop.create_future()
                failed_task.set_exception(RuntimeError(f"{feed_name} boom"))
                replacement_task = loop.create_future()

                async def start_once() -> None:
                    service.monitor.loop_task = replacement_task

                service.monitor = SimpleNamespace(
                    started=True,
                    loop_task=failed_task,
                    start_once=AsyncMock(side_effect=start_once),
                )

                service._handle_monitor_task_exit(failed_task)
                for _ in range(4):
                    await asyncio.sleep(0)

                self.assertTrue(service.started)
                service.monitor.start_once.assert_awaited_once()
                self.assertIs(service._supervised_monitor_task, replacement_task)
                self.assertFalse(replacement_task.done())

                await service._stop_monitor_supervision()
                replacement_task.cancel()
                await asyncio.sleep(0)

    async def test_operator_stop_prevents_monitor_regeneration(self) -> None:
        loop = asyncio.get_running_loop()
        service = CoverFeedService(discord_client=SimpleNamespace(), enabled=True)
        service._begin_monitor_supervision()
        service.started = True
        start_once = AsyncMock()
        service.monitor = SimpleNamespace(started=True, loop_task=None, start_once=start_once)
        await service._stop_monitor_supervision()
        failed_task = loop.create_future()
        failed_task.set_exception(RuntimeError("stopped"))

        service._handle_monitor_task_exit(failed_task)
        await asyncio.sleep(0)

        start_once.assert_not_awaited()
        self.assertIsNone(service._monitor_restart_task)

    async def test_immediate_restart_failure_is_retried_until_monitor_recovers(self) -> None:
        loop = asyncio.get_running_loop()
        service = CoverFeedService(discord_client=SimpleNamespace(), enabled=True)
        service._begin_monitor_supervision()
        service._monitor_restart_delays = (0, 0)
        service._monitor_stability_reset_seconds = 3600
        service.started = True
        first_dead_task = loop.create_future()
        first_dead_task.set_exception(RuntimeError("upstream still unavailable"))
        recovered_task = loop.create_future()
        restart_count = 0

        async def start_once() -> None:
            nonlocal restart_count
            restart_count += 1
            service.monitor.loop_task = (
                first_dead_task if restart_count == 1 else recovered_task
            )

        service.monitor = SimpleNamespace(
            started=True,
            loop_task=None,
            start_once=AsyncMock(side_effect=start_once),
        )
        initial_failure = loop.create_future()
        initial_failure.set_exception(RuntimeError("retry exhausted"))

        service._handle_monitor_task_exit(initial_failure)
        for _ in range(10):
            await asyncio.sleep(0)

        self.assertEqual(service.monitor.start_once.await_count, 2)
        self.assertIs(service._supervised_monitor_task, recovered_task)
        self.assertFalse(recovered_task.done())

        await service._stop_monitor_supervision()
        recovered_task.cancel()
        await asyncio.sleep(0)
