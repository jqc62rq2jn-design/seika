from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from zzz_redemption import (
    HOYOVERSE_KEYCHAIN_EMAIL_ACCOUNT,
    HOYOVERSE_KEYCHAIN_PASSWORD_ACCOUNT,
    HOYOVERSE_KEYCHAIN_SERVICE,
    HoyoverseRedeemer,
    JsonStateStore,
    MonitorConfig,
    XSearchCodeSource,
    ZZZRedemptionMonitor,
    extract_candidate_codes,
    load_hoyoverse_keychain_credentials,
    read_keychain_generic_password,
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


class ZZZKeychainTests(unittest.TestCase):
    def test_read_keychain_generic_password_returns_empty_when_security_missing(self) -> None:
        with patch("zzz_redemption.shutil.which", return_value=None):
            self.assertEqual(
                read_keychain_generic_password(
                    service=HOYOVERSE_KEYCHAIN_SERVICE,
                    account=HOYOVERSE_KEYCHAIN_EMAIL_ACCOUNT,
                ),
                "",
            )

    def test_load_hoyoverse_keychain_credentials_reads_email_and_password(self) -> None:
        def fake_run(args, capture_output, text, check):
            account = args[args.index("-a") + 1]
            value = {
                HOYOVERSE_KEYCHAIN_EMAIL_ACCOUNT: "mail@example.com\n",
                HOYOVERSE_KEYCHAIN_PASSWORD_ACCOUNT: "secret\n",
            }[account]
            return SimpleNamespace(returncode=0, stdout=value)

        with patch("zzz_redemption.shutil.which", return_value="/usr/bin/security"):
            with patch("zzz_redemption.subprocess.run", side_effect=fake_run):
                self.assertEqual(
                    load_hoyoverse_keychain_credentials(),
                    ("mail@example.com", "secret"),
                )

    def test_monitor_config_uses_keychain_only_for_hoyoverse_credentials(self) -> None:
        env = {
            "ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID": "123456789",
            "HOYOVERSE_LOGIN_EMAIL": "env-mail@example.com",
            "HOYOVERSE_LOGIN_PASSWORD": "env-secret",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch("zzz_redemption.load_dotenv"):
                with patch(
                    "zzz_redemption.load_hoyoverse_keychain_credentials",
                    return_value=("keychain-mail@example.com", "keychain-secret"),
                ):
                    config = MonitorConfig.from_env()
        self.assertEqual(config.login_email, "keychain-mail@example.com")
        self.assertEqual(config.login_password, "keychain-secret")

    def test_monitor_config_does_not_fallback_to_env_for_hoyoverse_credentials(self) -> None:
        env = {
            "ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID": "123456789",
            "HOYOVERSE_LOGIN_EMAIL": "env-mail@example.com",
            "HOYOVERSE_LOGIN_PASSWORD": "env-secret",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch("zzz_redemption.load_dotenv"):
                with patch(
                    "zzz_redemption.load_hoyoverse_keychain_credentials",
                    return_value=("", ""),
                ):
                    config = MonitorConfig.from_env()
        self.assertEqual(config.login_email, "")
        self.assertEqual(config.login_password, "")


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

        text = await source.fetch_source_text()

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

    async def test_fetch_source_text_falls_back_to_page_text_when_structured_search_fails(self) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_tweets=AsyncMock(side_effect=RuntimeError("tweet timeout")),
            fetch_search_page_text=AsyncMock(return_value="ZZZ Redemption Code: ZZZFREE100"),
        )
        config = SimpleNamespace(
            x_search_queries=["ZZZ Redemption Code"],
            x_search_limit=20,
        )
        source = XSearchCodeSource(fake_scraper, config)

        text = await source.fetch_source_text()

        self.assertEqual(text, "ZZZ Redemption Code: ZZZFREE100")
        fake_scraper.fetch_search_tweets.assert_awaited_once_with("ZZZ Redemption Code", 20)
        fake_scraper.fetch_search_page_text.assert_awaited_once_with("ZZZ Redemption Code")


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
            discord_channel.send.assert_awaited_once_with(
                "交換コードを入力しました。交換コード：ZZZFREE100"
            )
            self.assertTrue(state_store.is_known("ZZZFREE100"))

    async def test_submitted_status_is_marked_known_without_notification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(fetch_source_text=AsyncMock(return_value="code: ZZZFREE100"))
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(
                    return_value=SimpleNamespace(success=False, status="submitted")
                )
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()
            await monitor.check_feed()

            redeemer.redeem_code.assert_awaited_once_with("ZZZFREE100")
            discord_channel.send.assert_not_awaited()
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
            discord_channel.send.assert_awaited_once_with(
                "交換コードを入力しました。交換コード：ZZZFREE100"
            )
            self.assertTrue(state_store.is_known("ZZZFREE100"))
            self.assertTrue(state_store.is_known("AB12CD34"))

    async def test_start_once_survives_initial_fetch_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(fetch_source_text=AsyncMock(side_effect=RuntimeError("boom")))
            redeemer = SimpleNamespace(redeem_code=AsyncMock())
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.start_once()

            self.assertIsNotNone(monitor.loop_task)
            self.assertIn("RuntimeError: boom", monitor.last_loop_error)
            self.assertIn("RuntimeError: boom", monitor.last_error)
            await monitor.stop()


class ZZZRedeemerTests(unittest.IsolatedAsyncioTestCase):
    async def test_ensure_code_filled_uses_explicit_code_field_selector(self) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
        )
        target = SimpleNamespace(
            input_value=AsyncMock(return_value=""),
            click=AsyncMock(),
            fill=AsyncMock(),
        )

        async def fake_find_visible_target(page, selector: str, *, timeout_ms: int):
            self.assertIn("#web_cdkey_code", selector)
            self.assertNotIn("input[type='text']", selector)
            self.assertEqual(timeout_ms, 3000)
            return target

        redeemer._find_visible_target = AsyncMock(side_effect=fake_find_visible_target)

        await redeemer._ensure_code_filled(SimpleNamespace(), "ZZZ27CHAMPION")

        target.click.assert_awaited_once()
        target.fill.assert_awaited_once_with("ZZZ27CHAMPION")

    async def test_detect_result_prefers_visible_dialog_text(self) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
        )
        redeemer._read_first_visible_text = AsyncMock(
            return_value="キャンペーンコードは既に使用されました"
        )

        status, detail = await redeemer._detect_result(SimpleNamespace())

        self.assertEqual(status, "already_redeemed")
        self.assertEqual(detail, "already_redeemed")


if __name__ == "__main__":
    unittest.main()
