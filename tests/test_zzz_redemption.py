from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from zzz_redemption import (
    JsonStateStore,
    MonitorConfig,
    RedditApiCodeSource,
    XSearchCodeSource,
    ZZZRedemptionMonitor,
    extract_candidate_codes,
    infer_reddit_subreddit,
)
from x_feed_state import Tweet


class _DummyDiscordClient:
    def __init__(self, channel: object) -> None:
        self._channel = channel

    def get_channel(self, _channel_id: int) -> object:
        return self._channel

    async def fetch_channel(self, _channel_id: int) -> object:
        return self._channel


class ZZZRedemptionParsingTests(unittest.TestCase):
    def test_extract_candidate_codes_requires_digits_and_context(self) -> None:
        text = "\n".join(
            [
                "comment invalid redeem login android firefox account hoyoverse",
                "new code: zzzfree100",
                "gift code AB12CD34 available now",
                "ACCOUNT",
                "12345678",
            ]
        )

        self.assertEqual(extract_candidate_codes(text), ["ZZZFREE100", "AB12CD34"])

    def test_infer_reddit_subreddit_from_source_url(self) -> None:
        self.assertEqual(
            infer_reddit_subreddit("https://www.reddit.com/r/Zenlesszonezeroleaks_/s/FgTCbGeaSC"),
            "Zenlesszonezeroleaks_",
        )


class ZZZRedditApiSourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_source_text_combines_titles_selftext_and_comments(self) -> None:
        fake_client = SimpleNamespace(
            search_posts=AsyncMock(
                return_value=[
                    {
                        "title": "new code: ZZZFREE100",
                        "selftext": "gift code AB12CD34 available now",
                        "permalink": "/r/Zenlesszonezeroleaks_/comments/example/post/",
                    }
                ]
            ),
            fetch_comment_bodies=AsyncMock(return_value=["redeem code ZZZHELLO99", "gift code AB12CD34 available now"]),
        )
        config = SimpleNamespace(
            reddit_subreddit="Zenlesszonezeroleaks_",
            reddit_search_query="code",
            reddit_search_sort="new",
            reddit_search_limit=8,
            reddit_comment_limit=30,
        )
        source = RedditApiCodeSource(fake_client, config)

        text = await source.fetch_source_text("https://www.reddit.com/r/Zenlesszonezeroleaks_/")

        fake_client.search_posts.assert_awaited_once_with(
            subreddit="Zenlesszonezeroleaks_",
            query="code",
            sort="new",
            limit=8,
        )
        fake_client.fetch_comment_bodies.assert_awaited_once_with(
            "/r/Zenlesszonezeroleaks_/comments/example/post/",
            limit=30,
        )
        self.assertEqual(
            text.splitlines(),
            [
                "new code: ZZZFREE100",
                "gift code AB12CD34 available now",
                "redeem code ZZZHELLO99",
            ],
        )


class ZZZXSearchSourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_source_text_combines_unique_tweet_texts_from_queries(self) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_tweets=AsyncMock(
                side_effect=[
                    [
                        Tweet(
                            account="a",
                            tweet_id="1",
                            url="https://x.com/a/status/1",
                            text="ZZZ Redemption Code: ZZZFREE100",
                            is_reply=False,
                            is_pinned=False,
                        ),
                        Tweet(
                            account="b",
                            tweet_id="2",
                            url="https://x.com/b/status/2",
                            text="gift code AB12CD34 available now",
                            is_reply=False,
                            is_pinned=False,
                        ),
                    ],
                    [
                        Tweet(
                            account="c",
                            tweet_id="2",
                            url="https://x.com/b/status/2",
                            text="gift code AB12CD34 available now",
                            is_reply=False,
                            is_pinned=False,
                        ),
                        Tweet(
                            account="d",
                            tweet_id="3",
                            url="https://x.com/d/status/3",
                            text="Another code ZZZHELLO99",
                            is_reply=False,
                            is_pinned=False,
                        ),
                    ],
                ]
            )
        )
        config = SimpleNamespace(
            x_search_queries=["ZZZ Redemption Code", "Zenless Redemption Code"],
            x_search_limit=20,
        )
        source = XSearchCodeSource(fake_scraper, config)

        text = await source.fetch_source_text("")

        fake_scraper.fetch_search_tweets.assert_any_await("ZZZ Redemption Code", 20)
        fake_scraper.fetch_search_tweets.assert_any_await("Zenless Redemption Code", 20)
        self.assertEqual(
            text.splitlines(),
            [
                "ZZZ Redemption Code: ZZZFREE100",
                "gift code AB12CD34 available now",
                "Another code ZZZHELLO99",
            ],
        )


class ZZZRedemptionStateTests(unittest.TestCase):
    def test_schedule_retry_respects_due_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(Path(tmp_dir) / "zzz_redemption_state.json")
            with patch("zzz_redemption.utc_now") as mock_now:
                base = datetime(2026, 3, 21, 12, 0, tzinfo=timezone.utc)
                mock_now.return_value = base
                store.schedule_retry("ZZZFREE100", now=base, retry_limit=3)
                self.assertFalse(store.can_attempt("ZZZFREE100", now=base))
                self.assertTrue(
                    store.can_attempt("ZZZFREE100", now=base + timedelta(seconds=UNKNOWN_DELAY_SECONDS))
                )

    def test_schedule_retry_exhausts_to_known_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(Path(tmp_dir) / "zzz_redemption_state.json")
            with patch("zzz_redemption.utc_now") as mock_now:
                now = datetime(2026, 3, 21, 12, 0, tzinfo=timezone.utc)
                mock_now.return_value = now
                self.assertEqual(store.schedule_retry("ZZZFREE100", now=now, retry_limit=1), "scheduled")
                self.assertEqual(store.schedule_retry("ZZZFREE100", now=now, retry_limit=1), "exhausted")
            self.assertTrue(store.is_known("ZZZFREE100"))


UNKNOWN_DELAY_SECONDS = 10 * 60


class ZZZRedemptionMonitorTests(unittest.IsolatedAsyncioTestCase):
    def _build_config(self, *, state_path: Path, bootstrap_silent: bool = True) -> MonitorConfig:
        return MonitorConfig(
            notify_channel_id=123456789,
            source_url="https://www.reddit.com/r/Zenlesszonezeroleaks_/s/FgTCbGeaSC",
            state_path=state_path,
            user_data_dir=state_path.parent / "user-data",
            headless=True,
            interval_seconds=60,
            navigation_timeout_ms=30000,
            bootstrap_silent=bootstrap_silent,
            login_email="mail@example.com",
            login_password="secret",
            lock_path=state_path.with_suffix(".lock"),
            disable_browser_sandbox=False,
            max_unknown_retries=3,
            reddit_client_id="client-id",
            reddit_client_secret="client-secret",
            reddit_user_agent="seika-test-agent",
            reddit_subreddit="Zenlesszonezeroleaks_",
            reddit_search_query="code",
            reddit_search_sort="new",
            reddit_search_limit=8,
            reddit_comment_limit=30,
            source_kind="reddit_api",
            x_search_queries=["ZZZ Redemption Code"],
            x_search_limit=20,
            x_login_username="user@example.com",
            x_login_password="password",
            x_login_email="user@example.com",
        )

    async def test_bootstrap_silent_marks_existing_codes_known(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            config = self._build_config(state_path=state_path, bootstrap_silent=True)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(fetch_source_text=AsyncMock(return_value="new code: ZZZFREE100"))
            redeemer = SimpleNamespace(redeem_code=AsyncMock())
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()
            await monitor.check_feed()

            redeemer.redeem_code.assert_not_awaited()
            self.assertTrue(state_store.is_known("ZZZFREE100"))

    async def test_invalid_code_is_marked_known_without_notification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(fetch_source_text=AsyncMock(return_value="code: ZZZFREE100"))
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(return_value=SimpleNamespace(success=False, status="invalid"))
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()
            await monitor.check_feed()

            redeemer.redeem_code.assert_awaited_once_with("ZZZFREE100")
            discord_channel.send.assert_not_awaited()
            self.assertTrue(state_store.is_known("ZZZFREE100"))

    async def test_success_notifies_once_and_marks_known(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(fetch_source_text=AsyncMock(return_value="code: ZZZFREE100"))
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(return_value=SimpleNamespace(success=True, status="success"))
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()
            await monitor.check_feed()

            redeemer.redeem_code.assert_awaited_once_with("ZZZFREE100")
            discord_channel.send.assert_awaited_once_with("ZZZ交換コードを自動入力しました: ZZZFREE100")
            self.assertTrue(state_store.is_known("ZZZFREE100"))

    async def test_multiple_new_codes_are_redeemed_in_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(
                fetch_source_text=AsyncMock(
                    return_value="\n".join(
                        [
                            "ZZZ Redemption Code: ZZZFREE100",
                            "gift code AB12CD34 available now",
                        ]
                    )
                )
            )
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(
                    side_effect=[
                        SimpleNamespace(success=True, status="success"),
                        SimpleNamespace(success=False, status="already_redeemed"),
                    ]
                )
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()

            self.assertEqual(
                redeemer.redeem_code.await_args_list,
                [
                    unittest.mock.call("ZZZFREE100"),
                    unittest.mock.call("AB12CD34"),
                ],
            )
            discord_channel.send.assert_awaited_once_with("ZZZ交換コードを自動入力しました: ZZZFREE100")
            self.assertTrue(state_store.is_known("ZZZFREE100"))
            self.assertTrue(state_store.is_known("AB12CD34"))


if __name__ == "__main__":
    unittest.main()
