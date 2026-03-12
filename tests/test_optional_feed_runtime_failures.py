from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace

from apple_newsroom_feed_service import AppleNewsroomFeedService
from cover_feed_service import CoverFeedService
from coveredge_feed_service import CoveredgeFeedService
from openai_release_feed_service import OpenAIReleaseFeedService
from pixiv_feed_service import PixivFeedService
from white_house_feed_service import WhiteHouseFeedService
from youtube_feed_service import YouTubeFeedService


class OptionalFeedRuntimeFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_runtime_failure_marks_service_stopped_and_preserves_error(self) -> None:
        factories = (
            ("pixiv_feed", lambda: PixivFeedService(discord_client=SimpleNamespace(), enabled=True)),
            ("youtube_feed", lambda: YouTubeFeedService(discord_client=SimpleNamespace(), enabled=True)),
            ("cover_feed", lambda: CoverFeedService(discord_client=SimpleNamespace(), enabled=True)),
            (
                "coveredge_feed",
                lambda: CoveredgeFeedService(discord_client=SimpleNamespace(), enabled=True),
            ),
            (
                "apple_newsroom_feed",
                lambda: AppleNewsroomFeedService(discord_client=SimpleNamespace(), enabled=True),
            ),
            (
                "white_house_feed",
                lambda: WhiteHouseFeedService(discord_client=SimpleNamespace(), enabled=True),
            ),
            (
                "openai_release_feed",
                lambda: OpenAIReleaseFeedService(discord_client=SimpleNamespace(), enabled=True),
            ),
        )

        loop = asyncio.get_running_loop()
        for feed_name, factory in factories:
            with self.subTest(feed=feed_name):
                service = factory()
                service.started = True
                failed_task = loop.create_future()
                failed_task.set_exception(RuntimeError(f"{feed_name} boom"))

                service._handle_monitor_task_exit(failed_task)

                self.assertFalse(service.started)
                self.assertEqual(
                    service.last_status_error(),
                    f"RuntimeError: {feed_name} boom",
                )
