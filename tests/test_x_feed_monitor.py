from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from x_feed import PLAYWRIGHT_AVAILABLE, Tweet, XFeedMonitor
from x_feed_state import JsonStateStore


@unittest.skipUnless(PLAYWRIGHT_AVAILABLE, "playwright is not installed")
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

        with patch("x_feed_monitor.asyncio.sleep", new=AsyncMock()) as sleep_mock:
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

    async def test_check_all_accounts_tracks_target_health_for_partial_failures(self) -> None:
        state_store = SimpleNamespace(save=Mock())
        monitor = XFeedMonitor(
            client=SimpleNamespace(),
            config=SimpleNamespace(
                parallelism=2,
                target_accounts=["good", "bad"],
                interval_seconds=60,
            ),
            scraper=SimpleNamespace(),
            state_store=state_store,
        )

        async def fake_check(account: str) -> None:
            if account == "bad":
                raise RuntimeError("boom")

        monitor._check_account_guarded = AsyncMock(side_effect=fake_check)

        with patch("feed_target_status.logging.error") as error_mock:
            await monitor.check_all_accounts()

        self.assertEqual(monitor.target_health["good"].consecutive_failures, 0)
        self.assertIsNotNone(monitor.target_health["good"].last_success_at)
        self.assertEqual(monitor.target_health["bad"].consecutive_failures, 1)
        self.assertEqual(monitor.target_health["bad"].failure_count, 1)
        self.assertEqual(monitor.target_health["bad"].last_error, "RuntimeError: boom")
        self.assertIn("degraded_targets=1", monitor.degraded_targets_summary())
        self.assertIn("bad(", monitor.degraded_targets_summary())
        self.assertIn("RuntimeError: boom", monitor.degraded_targets_summary())
        error_mock.assert_called_once()
        self.assertIsInstance(error_mock.call_args.kwargs["exc_info"], tuple)

    async def test_notify_tweet_skips_when_channel_policy_disables_notifications(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())
        monitor = XFeedMonitor(
            client=SimpleNamespace(
                get_channel=lambda _: channel,
                fetch_channel=AsyncMock(return_value=channel),
            ),
            config=SimpleNamespace(
                parallelism=1,
                target_accounts=["openai"],
                interval_seconds=60,
                notify_channel_id=123,
                use_fxtwitter=False,
            ),
            scraper=SimpleNamespace(),
            state_store=SimpleNamespace(save=Mock()),
            notify_allowed_resolver=lambda _: False,
        )

        await monitor._notify_tweet(
            Tweet(
                account="openai",
                tweet_id="1",
                url="https://x.com/openai/status/1",
                text="hello",
                is_reply=False,
                is_pinned=False,
            )
        )

        channel.send.assert_not_awaited()

    async def test_notify_tweet_sends_single_message_with_native_embed_and_gfxtwitter_card(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())
        monitor = XFeedMonitor(
            client=SimpleNamespace(
                get_channel=lambda _: channel,
                fetch_channel=AsyncMock(return_value=channel),
            ),
            config=SimpleNamespace(
                parallelism=1,
                target_accounts=["zenlessworld"],
                interval_seconds=60,
                notify_channel_id=123,
                use_fxtwitter=True,
            ),
            scraper=SimpleNamespace(),
            state_store=SimpleNamespace(save=Mock()),
        )

        await monitor._notify_tweet(
            Tweet(
                account="zenlessworld",
                tweet_id="1",
                url="https://x.com/zenlessworld/status/1",
                text="AoD Bangboos Low cortisol",
                is_reply=False,
                is_pinned=False,
                display_name="ZenlessWorld",
                media_kind="video",
            )
        )

        channel.send.assert_awaited_once()
        self.assertEqual(
            channel.send.await_args.kwargs["content"],
            "https://g.fxtwitter.com/zenlessworld/status/1",
        )
        embed = channel.send.await_args.kwargs["embed"]
        self.assertEqual(embed.url, "https://x.com/zenlessworld/status/1")
        self.assertEqual(embed.author.name, "ZenlessWorld (@zenlessworld)")
        self.assertEqual(embed.author.url, "https://x.com/zenlessworld/status/1")
        self.assertEqual(embed.description, "AoD Bangboos Low cortisol")
        self.assertEqual(embed.footer.text, "ZenlessWorld (@zenlessworld)")

    async def test_notify_tweet_skips_gfxtwitter_card_for_text_only_posts(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())
        monitor = XFeedMonitor(
            client=SimpleNamespace(
                get_channel=lambda _: channel,
                fetch_channel=AsyncMock(return_value=channel),
            ),
            config=SimpleNamespace(
                parallelism=1,
                target_accounts=["openai"],
                interval_seconds=60,
                notify_channel_id=123,
                use_fxtwitter=True,
            ),
            scraper=SimpleNamespace(),
            state_store=SimpleNamespace(save=Mock()),
        )

        await monitor._notify_tweet(
            Tweet(
                account="openai",
                tweet_id="1",
                url="https://x.com/openai/status/1",
                text="text only post",
                is_reply=False,
                is_pinned=False,
                display_name="OpenAI",
                media_kind="none",
            )
        )

        channel.send.assert_awaited_once()
        self.assertIsNone(channel.send.await_args.kwargs["content"])

    async def test_startup_sync_keeps_downtime_tweets_notified_after_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_store = JsonStateStore(Path(tmp_dir) / "x_feed_state.json", max_notified_ids=20)
            state_store.set_bootstrapped("openai", True)
            state_store.set_latest_seen("openai", "old")
            state_store.add_notified("openai", "old")
            channel = SimpleNamespace(send=AsyncMock())
            monitor = XFeedMonitor(
                client=SimpleNamespace(
                    get_channel=lambda _: channel,
                    fetch_channel=AsyncMock(return_value=channel),
                ),
                config=SimpleNamespace(
                    parallelism=1,
                    target_accounts=["openai"],
                    interval_seconds=60,
                    notify_channel_id=123,
                    use_fxtwitter=False,
                    include_replies=True,
                    include_pinned=True,
                    sync_on_start_only=True,
                    bootstrap_silent=False,
                    retry_count=1,
                    max_posts_per_account=10,
                ),
                scraper=SimpleNamespace(
                    fetch_recent_tweets=AsyncMock(
                        return_value=[
                            Tweet(
                                account="openai",
                                tweet_id="new",
                                url="https://x.com/openai/status/new",
                                text="new",
                                is_reply=False,
                                is_pinned=False,
                            ),
                            Tweet(
                                account="openai",
                                tweet_id="old",
                                url="https://x.com/openai/status/old",
                                text="old",
                                is_reply=False,
                                is_pinned=False,
                            ),
                        ]
                    )
                ),
                state_store=state_store,
            )

            await monitor._check_account("openai")

            channel.send.assert_awaited_once()
            self.assertTrue(state_store.has_notified("openai", "new"))
