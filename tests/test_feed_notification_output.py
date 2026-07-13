from __future__ import annotations

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from apple_newsroom_feed import AppleNewsroomArticle, AppleNewsroomFeedMonitor
from cover_feed import CoverArticle, CoverFeedMonitor
from coveredge_feed import CoveredgeArticle, CoveredgeFeedMonitor
from discord_output import DISCORD_MESSAGE_MAX_UNITS, discord_text_units
from openai_release_feed import OpenAIReleaseEntry, OpenAIReleaseFeedMonitor
from pixiv_feed import PixivFeedMonitor, PixivWork
from white_house_feed import WhiteHouseArticle, WhiteHouseFeedMonitor
from youtube_feed import YouTubeFeedMonitor, YouTubeVideo


MENTION_TOKENS = (
    "@everyone",
    "@here",
    "<@123456789012345678>",
    "<@!123456789012345678>",
    "<@&123456789012345678>",
    "<#123456789012345678>",
)


class FeedNotificationOutputTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_feed_notifications_bound_external_text_and_disable_mentions(self) -> None:
        malicious = " ".join(MENTION_TOKENS) + " " + ("😀" * 3_000)
        published_at = datetime.now(timezone.utc)
        cases = (
            (
                "apple_newsroom",
                AppleNewsroomFeedMonitor,
                "_notify_article",
                AppleNewsroomArticle(
                    article_id="apple-1",
                    title=malicious,
                    url="https://example.com/" + malicious,
                    published_at=published_at,
                    category=malicious,
                    summary=malicious,
                    image_url="",
                ),
            ),
            (
                "cover",
                CoverFeedMonitor,
                "_notify_article",
                CoverArticle(
                    article_id="cover-1",
                    title=malicious,
                    url="https://example.com/" + malicious,
                    published_at=published_at,
                    category=malicious,
                    summary=malicious,
                    image_url="",
                ),
            ),
            (
                "coveredge",
                CoveredgeFeedMonitor,
                "_notify_article",
                CoveredgeArticle(
                    article_id="coveredge-1",
                    title=malicious,
                    url="https://example.com/" + malicious,
                    published_at=published_at,
                    category=malicious,
                    summary=malicious,
                    author=malicious,
                ),
            ),
            (
                "openai_release",
                OpenAIReleaseFeedMonitor,
                "_notify_entry",
                OpenAIReleaseEntry(
                    entry_id="release-1",
                    url="https://example.com/" + malicious,
                    lastmod=published_at,
                ),
            ),
            (
                "pixiv",
                PixivFeedMonitor,
                "_notify_work",
                PixivWork(
                    user_id="user-1",
                    illust_id="illust-1",
                    url="https://example.com/" + malicious,
                    title=malicious,
                    user_name=malicious,
                    created_at=published_at,
                ),
            ),
            (
                "white_house",
                WhiteHouseFeedMonitor,
                "_notify_article",
                WhiteHouseArticle(
                    article_id="white-house-1",
                    title=malicious,
                    url="https://example.com/" + malicious,
                    published_at=published_at,
                    category=malicious,
                    summary=malicious,
                    author=malicious,
                ),
            ),
            (
                "youtube",
                YouTubeFeedMonitor,
                "_notify_video",
                YouTubeVideo(
                    channel_id="channel-1",
                    channel_title=malicious,
                    video_id="video-1",
                    title=malicious,
                    url="https://example.com/" + malicious,
                    published_at=published_at,
                ),
            ),
        )

        for name, monitor_type, notify_method_name, item in cases:
            with self.subTest(feed=name):
                sent_message = SimpleNamespace(id=1)
                channel = SimpleNamespace(send=AsyncMock(return_value=sent_message))
                client = SimpleNamespace(
                    get_channel=Mock(return_value=channel),
                    fetch_channel=AsyncMock(),
                )
                state_store = SimpleNamespace(state={}, dirty=False, save=Mock())
                monitor = monitor_type(
                    client,
                    SimpleNamespace(notify_channel_id=123),
                    SimpleNamespace(),
                    state_store,
                )

                await getattr(monitor, notify_method_name)(item)

                channel.send.assert_awaited_once()
                content = channel.send.await_args.args[0]
                kwargs = channel.send.await_args.kwargs
                self.assertLessEqual(
                    discord_text_units(content),
                    DISCORD_MESSAGE_MAX_UNITS,
                )
                for token in MENTION_TOKENS:
                    self.assertNotIn(token, content)
                self.assertIn("\u200b", content)
                self.assertIsInstance(kwargs["nonce"], int)
                allowed_mentions = kwargs["allowed_mentions"]
                self.assertFalse(allowed_mentions.everyone)
                self.assertFalse(allowed_mentions.users)
                self.assertFalse(allowed_mentions.roles)
                self.assertFalse(allowed_mentions.replied_user)
                state_store.save.assert_called_once_with(force=True)


if __name__ == "__main__":
    unittest.main()
