from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import apple_newsroom_feed
import cover_feed
import coveredge_feed
import openai_release_feed
import pixiv_feed
import white_house_feed
import x_feed
import youtube_feed
from feed_delivery import build_feed_delivery_nonce
from x_feed_state import JsonStateStore as XState


def item(item_id):
    return SimpleNamespace(
        article_id=item_id, entry_id=item_id, video_id=item_id, illust_id=item_id, tweet_id=item_id,
        url=f"https://example.invalid/{item_id}", account="user", is_reply=False, is_pinned=False,
    )


class RestartCursorTests(unittest.IsolatedAsyncioTestCase):
    async def test_restart_never_silently_swallows_the_unsent_tail(self):
        cases = [
            (apple_newsroom_feed, apple_newsroom_feed.AppleNewsroomFeedMonitor, "check_feed"),
            (cover_feed, cover_feed.CoverFeedMonitor, "check_feed"),
            (coveredge_feed, coveredge_feed.CoveredgeFeedMonitor, "check_feed"),
            (openai_release_feed, openai_release_feed.OpenAIReleaseFeedMonitor, "check_feed"),
            (white_house_feed, white_house_feed.WhiteHouseFeedMonitor, "check_feed"),
            (pixiv_feed, pixiv_feed.PixivFeedMonitor, "_check_user"),
            (youtube_feed, youtube_feed.YouTubeFeedMonitor, "_check_channel"),
        ]
        if x_feed.PLAYWRIGHT_AVAILABLE:
            cases.append((x_feed, x_feed.XFeedMonitor, "_check_account"))
        for module, monitor_cls, method in cases:
            with self.subTest(feed=module.__name__), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "state.json"
                target = () if method == "check_feed" else ("user",)
                store_cls = XState if module is x_feed else module.JsonStateStore
                store = store_cls(path, max_notified_ids=50)
                store.set_bootstrapped(*target, True)
                store.add_notified(*target, "old")
                store.set_latest_seen(*target, "old")
                store.save()
                sent = SimpleNamespace(id=123)
                channel = SimpleNamespace(send=AsyncMock(side_effect=[sent, RuntimeError("offline"), sent, sent]))
                config = SimpleNamespace(
                    notify_channel_id=456, max_notified_ids=50, parallelism=1,
                    bootstrap_silent=True, sync_on_start_only=True,
                    feed_url="https://example.invalid/feed", use_fxtwitter=False,
                    include_replies=False, include_pinned=False,
                )

                async def check(current_store):
                    client = SimpleNamespace(get_channel=lambda _: channel)
                    monitor = monitor_cls(client, config, SimpleNamespace(), current_store)
                    monitor._fetch_with_retry = AsyncMock(return_value=[
                        item("third"), item("second"), item("first"), item("old")
                    ])
                    monitor._resolve_channel_id_with_retry = AsyncMock(return_value="user")
                    monitor._build_notify_message = lambda entry: entry.url
                    monitor._build_notify_embed = lambda tweet: None
                    await getattr(monitor, method)(*target)

                with self.assertRaisesRegex(RuntimeError, "offline"):
                    await check(store)
                # Even if the outer loop or another channel saves, the watermark must not skip third.
                store.save(force=True)
                restored = store_cls(path, max_notified_ids=50)
                await check(restored)
                nonces = [call.kwargs["nonce"] for call in channel.send.await_args_list]
                self.assertEqual(nonces, [build_feed_delivery_nonce(module.__name__, key)
                                         for key in ("first", "second", "second", "third")])
                self.assertEqual(restored.latest_seen_id(*target), "third")
                self.assertFalse(restored.state["delivery_outbox"])
                self.assertTrue(restored.has_notified(*target, "third"))
