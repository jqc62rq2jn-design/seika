from __future__ import annotations

import copy
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from json_state_backup import JsonStateFutureVersionError
from zzz_redemption import (
    HOYOVERSE_KEYCHAIN_EMAIL_ACCOUNT,
    HOYOVERSE_KEYCHAIN_EXPECTED_NICKNAME_ACCOUNT,
    HOYOVERSE_KEYCHAIN_EXPECTED_UID_ACCOUNT,
    HOYOVERSE_KEYCHAIN_PASSWORD_ACCOUNT,
    HOYOVERSE_KEYCHAIN_SERVICE,
    HoyoverseRedeemer,
    JsonStateStore,
    MonitorConfig,
    SourcePost,
    XSearchCodeSource,
    ZZZRedemptionMonitor,
    ZZZ_SOURCE_POST_EXTRACTOR_VERSION,
    ZZZ_X_SEARCH_QUERIES_DEFAULT,
    ZZZ_X_SEARCH_QUERY_DEFAULT,
    extract_candidate_codes,
    load_hoyoverse_keychain_account_identity,
    load_hoyoverse_keychain_credentials,
    normalize_code_text,
    read_keychain_generic_password,
)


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
                "NEW REDEEM CODE #ZZZ 2.7 livestream (14/3/2026)",
                "MISSHISS",
                "New Materials Code",
                "ZZZANIMATE",
                "ACCOUNT",
                "12345678",
            ]
        )

        self.assertEqual(
            extract_candidate_codes(text),
            ["ZZZFREE100", "AB12CD34", "MISSHISS", "ZZZANIMATE"],
        )

    def test_extract_candidate_codes_accepts_seven_char_code_with_context(self) -> None:
        text = "\n".join(
            [
                "NEW CODE OF 300 POLYCHROMES",
                "PROMEIA",
            ]
        )

        self.assertEqual(extract_candidate_codes(text), ["PROMEIA"])

    def test_extract_candidate_codes_ignores_single_word_x_chrome_without_code_context(self) -> None:
        text = "\n".join(
            [
                "Search",
                "Zenless Zone Zero Official",
                "ZenlessWorld",
                "Toshiyuki",
                "Undercover RNB",
                "Latest posts",
            ]
        )

        self.assertEqual(extract_candidate_codes(text), [])

    def test_extract_candidate_codes_accepts_current_all_letter_and_reward_lines(self) -> None:
        text = "\n".join(
            [
                "BEYONDTHECLOUDS - 300 Polychrome, Senior Investigator Logs",
                "ZZZ30BANGBOO - 60 Polychrome and 6,666 Dennies",
                "ZENLESSGIFT - 50 Polychrome",
            ]
        )

        self.assertEqual(
            extract_candidate_codes(text),
            ["BEYONDTHECLOUDS", "ZZZ30BANGBOO", "ZENLESSGIFT"],
        )

    def test_extract_candidate_codes_accepts_longer_livestream_code(self) -> None:
        text = "New redeem code: MEETTHEVOIDHUNTER"
        self.assertEqual(extract_candidate_codes(text), ["MEETTHEVOIDHUNTER"])

    def test_extract_candidate_codes_reads_code_label_until_newline(self) -> None:
        text = "\n".join(
            [
                "Zenless Zone Zero new redemption post",
                "Code: E0T2FPJGC",
                "Rewards: 300 Polychrome",
            ]
        )

        self.assertEqual(
            extract_candidate_codes(text, code_label_only=True),
            ["E0T2FPJGC"],
        )

    def test_extract_candidate_codes_reads_plural_code_label_with_multiple_codes(self) -> None:
        text = "Codes: PROMEIA / ZZZ30BANGBOO / MEETTHEVOIDHUNTER"

        self.assertEqual(
            extract_candidate_codes(text),
            ["PROMEIA", "ZZZ30BANGBOO", "MEETTHEVOIDHUNTER"],
        )

    def test_extract_candidate_codes_reads_unlabeled_multiple_codes_from_source_post(self) -> None:
        text = "\n".join(
            [
                "Version 2.0 Special Program redemption codes",
                "PROMEIA",
                "ZZZ30BANGBOO",
                "MEETTHEVOIDHUNTER",
                "Rewards: 300 Polychrome",
            ]
        )

        self.assertEqual(
            extract_candidate_codes(text, assume_code_context=True),
            ["PROMEIA", "ZZZ30BANGBOO", "MEETTHEVOIDHUNTER"],
        )

    def test_extract_candidate_codes_reads_inline_codes_without_colon(self) -> None:
        text = "New redemption codes PROMEIA / ZZZ30BANGBOO / MEETTHEVOIDHUNTER"

        self.assertEqual(
            extract_candidate_codes(text),
            ["PROMEIA", "ZZZ30BANGBOO", "MEETTHEVOIDHUNTER"],
        )

    def test_extract_candidate_codes_code_label_only_ignores_unlabeled_words(self) -> None:
        text = "\n".join(
            [
                "New code list",
                "MEETTHEVOIDHUNTER",
                "Reward: ZZZERO",
                "Code: GUS9MDKX2K",
            ]
        )

        self.assertEqual(
            extract_candidate_codes(text, assume_code_context=True, code_label_only=True),
            ["GUS9MDKX2K"],
        )

    def test_extract_candidate_codes_reads_redemption_url_code(self) -> None:
        text = "https://zenless.hoyoverse.com/redemption?code=beyondtheclouds"
        self.assertEqual(extract_candidate_codes(text), ["BEYONDTHECLOUDS"])

    def test_extract_candidate_codes_ignores_short_common_word_even_with_context(self) -> None:
        text = "Special code is available below.\nACCOUNT"
        self.assertEqual(extract_candidate_codes(text), [])

    def test_extract_candidate_codes_ignores_reward_words_with_context(self) -> None:
        text = "NEW CODE OF 300 POLYCHROMES"
        self.assertEqual(extract_candidate_codes(text), [])

    def test_extract_candidate_codes_does_not_collect_general_words_near_code_context(self) -> None:
        text = "\n".join(
            [
                "Zenless Zone Zero redemption codes",
                "Another code list, although limited rewards may expire quickly.",
                "Remember to use the original direct link because anyone can download it.",
                "Reward: ZZZERO",
                "Program includes other download order details.",
                "ZenlessWorld",
                "Toshiyuki",
                "Undercover RNB",
                "Code: MEETTHEVOIDHUNTER",
                "NEW CODE OF 300 POLYCHROMES",
                "PROMEIA",
                "ZZZ30BANGBOO - 60 Polychrome and 6,666 Dennies",
            ]
        )

        self.assertEqual(
            extract_candidate_codes(text),
            ["MEETTHEVOIDHUNTER", "PROMEIA", "ZZZ30BANGBOO"],
        )

    def test_extract_candidate_codes_normalizes_homoglyph_letters(self) -> None:
        text = "NEW CODE OF 300 POLYCHROMES\nPROMEIΑ\n#ZenlessZoneZero"
        self.assertEqual(extract_candidate_codes(text), ["PROMEIA"])

    def test_extract_candidate_codes_can_assume_structured_post_is_code_context(self) -> None:
        self.assertEqual(
            extract_candidate_codes("PROMEIA", assume_code_context=True),
            ["PROMEIA"],
        )

    def test_normalize_code_text_maps_homoglyphs_to_ascii(self) -> None:
        self.assertEqual(normalize_code_text("PROMEIΑ"), "PROMEIA")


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
        def fake_run(args, capture_output, text, check, timeout):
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

    def test_load_hoyoverse_keychain_credentials_returns_empty_on_timeout(self) -> None:
        with patch("zzz_redemption.shutil.which", return_value="/usr/bin/security"):
            with patch(
                "zzz_redemption.subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd=["security"], timeout=3),
            ):
                self.assertEqual(load_hoyoverse_keychain_credentials(), ("", ""))

    def test_load_hoyoverse_keychain_account_identity_reads_uid_and_nickname(self) -> None:
        def fake_run(args, capture_output, text, check, timeout):
            account = args[args.index("-a") + 1]
            value = {
                HOYOVERSE_KEYCHAIN_EXPECTED_UID_ACCOUNT: "1300542742\n",
                HOYOVERSE_KEYCHAIN_EXPECTED_NICKNAME_ACCOUNT: "test-user\n",
            }[account]
            return SimpleNamespace(returncode=0, stdout=value)

        with patch("zzz_redemption.shutil.which", return_value="/usr/bin/security"):
            with patch("zzz_redemption.subprocess.run", side_effect=fake_run):
                self.assertEqual(
                    load_hoyoverse_keychain_account_identity(),
                    ("1300542742", "test-user"),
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
                    with patch(
                        "zzz_redemption.load_hoyoverse_keychain_account_identity",
                        return_value=("1300542742", "test-user"),
                    ):
                        config = MonitorConfig.from_env()
        self.assertEqual(config.login_email, "keychain-mail@example.com")
        self.assertEqual(config.login_password, "keychain-secret")
        self.assertEqual(config.expected_uid, "1300542742")
        self.assertEqual(config.expected_nickname, "test-user")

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
                    with patch(
                        "zzz_redemption.load_hoyoverse_keychain_account_identity",
                        return_value=("1300542742", ""),
                    ):
                        config = MonitorConfig.from_env()
        self.assertEqual(config.login_email, "")
        self.assertEqual(config.login_password, "")

    def test_monitor_config_uses_new_x_search_default_query(self) -> None:
        env = {
            "ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID": "123456789",
        }
        with patch.dict(os.environ, env, clear=True):
            with patch("zzz_redemption.load_dotenv"):
                with patch(
                    "zzz_redemption.load_hoyoverse_keychain_credentials",
                    return_value=("keychain-mail@example.com", "keychain-secret"),
                ):
                    with patch(
                        "zzz_redemption.load_hoyoverse_keychain_account_identity",
                        return_value=("1300542742", ""),
                    ):
                        config = MonitorConfig.from_env()
        self.assertEqual(config.x_search_queries, list(ZZZ_X_SEARCH_QUERIES_DEFAULT))
        self.assertEqual(config.x_search_queries, ["from:ZenlessWorld"])
        self.assertEqual(config.x_search_queries[0], ZZZ_X_SEARCH_QUERY_DEFAULT)
        self.assertEqual(config.x_search_limit, 10)
        self.assertFalse(config.bootstrap_silent)

    def test_monitor_config_falls_back_to_x_keychain_credentials(self) -> None:
        env = {
            "ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID": "123456789",
        }
        with patch.dict(os.environ, env, clear=True):
            with patch("zzz_redemption.load_dotenv"):
                with patch(
                    "zzz_redemption.load_hoyoverse_keychain_credentials",
                    return_value=("keychain-mail@example.com", "keychain-secret"),
                ):
                    with patch(
                        "zzz_redemption.load_hoyoverse_keychain_account_identity",
                        return_value=("1300542742", ""),
                    ):
                        with patch(
                            "zzz_redemption.load_x_keychain_credentials",
                            return_value=("x-user", "x-pass", "x@example.com"),
                        ):
                            config = MonitorConfig.from_env()
        self.assertEqual(config.x_login_username, "x-user")
        self.assertEqual(config.x_login_password, "x-pass")
        self.assertEqual(config.x_login_email, "x@example.com")

    def test_monitor_config_requires_expected_uid_from_keychain(self) -> None:
        env = {"ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID": "123456789"}
        with patch.dict(os.environ, env, clear=True):
            with patch("zzz_redemption.load_dotenv"):
                with patch(
                    "zzz_redemption.load_hoyoverse_keychain_credentials",
                    return_value=("mail@example.com", "secret"),
                ):
                    with patch(
                        "zzz_redemption.load_hoyoverse_keychain_account_identity",
                        return_value=("", ""),
                    ):
                        with self.assertRaisesRegex(ValueError, "expected_uid"):
                            MonitorConfig.from_env()


class ZZZXSearchSourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_source_posts_preserves_structured_tweet_ids(self) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_tweets=AsyncMock(
                side_effect=[
                    [
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="100",
                            text="PROMEIA",
                            url="https://x.com/ZenlessWorld/status/100",
                        )
                    ],
                    [
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="100",
                            text="PROMEIA",
                            url="https://x.com/ZenlessWorld/status/100",
                        ),
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="101",
                            text="New code: ZZZ30BANGBOO",
                            url="https://x.com/ZenlessWorld/status/101",
                        ),
                    ],
                ]
            ),
            fetch_search_page_text=AsyncMock(return_value="noisy page"),
        )
        config = SimpleNamespace(
            x_search_queries=["from:ZenlessWorld code", "from:ZenlessWorld gift"],
            x_search_limit=20,
        )
        source = XSearchCodeSource(fake_scraper, config)

        posts = await source.fetch_source_posts()

        self.assertEqual([post.post_id for post in posts], ["101", "100"])
        self.assertEqual([post.text for post in posts], ["New code: ZZZ30BANGBOO", "PROMEIA"])
        fake_scraper.fetch_search_page_text.assert_not_awaited()

    async def test_fetch_source_posts_limits_unique_posts_by_newest_id(self) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_tweets=AsyncMock(
                side_effect=[
                    [
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="100",
                            text="Code: CODE00100",
                        ),
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="102",
                            text="Code: CODE00102",
                        ),
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="101",
                            text="Code: CODE00101",
                        ),
                    ],
                    [
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="102",
                            text="Code: CODE00102",
                        ),
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="104",
                            text="Code: CODE00104",
                        ),
                        SimpleNamespace(
                            account="ZenlessWorld",
                            tweet_id="103",
                            text="Code: CODE00103",
                        ),
                    ],
                ]
            ),
            fetch_search_page_text=AsyncMock(return_value="noisy page"),
        )
        config = SimpleNamespace(
            x_search_queries=["from:ZenlessWorld code", "from:ZenlessWorld gift"],
            x_search_limit=3,
        )
        source = XSearchCodeSource(fake_scraper, config)

        posts = await source.fetch_source_posts()

        self.assertEqual([post.post_id for post in posts], ["104", "103", "102"])
        fake_scraper.fetch_search_tweets.assert_any_await("from:ZenlessWorld code", 3)
        fake_scraper.fetch_search_tweets.assert_any_await("from:ZenlessWorld gift", 3)

    async def test_fetch_source_text_prefers_structured_tweet_texts(self) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_tweets=AsyncMock(
                return_value=[
                    SimpleNamespace(
                        account="ZenlessWorld", text="New code: ZZZ30BANGBOO"
                    ),
                    SimpleNamespace(
                        account="ZenlessWorld", text="BEYONDTHECLOUDS - 300 Polychrome"
                    ),
                ]
            ),
            fetch_search_page_text=AsyncMock(return_value="noisy page"),
        )
        config = SimpleNamespace(
            x_search_queries=["ZZZ Redemption Code"],
            x_search_limit=20,
        )
        source = XSearchCodeSource(fake_scraper, config)

        text = await source.fetch_source_text()

        self.assertEqual(
            text.splitlines(),
            ["New code: ZZZ30BANGBOO", "BEYONDTHECLOUDS - 300 Polychrome"],
        )
        fake_scraper.fetch_search_tweets.assert_awaited_once_with("ZZZ Redemption Code", 20)
        fake_scraper.fetch_search_page_text.assert_not_awaited()

    async def test_fetch_source_text_does_not_use_page_text_without_author_provenance(
        self,
    ) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_tweets=AsyncMock(return_value=[]),
            fetch_search_page_text=AsyncMock(return_value="ZZZ Redemption Code: ZZZFREE100"),
        )
        config = SimpleNamespace(
            x_search_queries=["ZZZ Redemption Code"],
            x_search_limit=20,
        )
        source = XSearchCodeSource(fake_scraper, config)

        text = await source.fetch_source_text()

        self.assertEqual(text, "")
        fake_scraper.fetch_search_tweets.assert_awaited_once_with(
            "ZZZ Redemption Code", 20
        )
        fake_scraper.fetch_search_page_text.assert_not_awaited()

    async def test_fetch_source_posts_rejects_mixed_or_missing_authors(self) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_tweets=AsyncMock(
                return_value=[
                    SimpleNamespace(
                        account="NotZenlessWorld",
                        tweet_id="100",
                        text="Code: MALICIOUS1",
                    ),
                    SimpleNamespace(
                        account="",
                        tweet_id="101",
                        text="Code: MALICIOUS2",
                    ),
                    SimpleNamespace(
                        account="@zEnLeSsWoRlD",
                        tweet_id="102",
                        text="Code: ZZZFREE100",
                    ),
                ]
            ),
            fetch_search_page_text=AsyncMock(return_value="Code: PAGEFALLBACK1"),
        )
        config = SimpleNamespace(
            x_search_queries=["from:ZenlessWorld"],
            x_search_limit=20,
        )
        source = XSearchCodeSource(fake_scraper, config)

        posts = await source.fetch_source_posts()

        self.assertEqual([post.post_id for post in posts], ["102"])
        self.assertEqual([post.author for post in posts], ["@zEnLeSsWoRlD"])
        fake_scraper.fetch_search_page_text.assert_not_awaited()

    async def test_fetch_source_text_requires_structured_author_provenance(
        self,
    ) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_page_text=AsyncMock(return_value="ZZZ Redemption Code: ZZZFREE100"),
        )
        config = SimpleNamespace(
            x_search_queries=["ZZZ Redemption Code"],
            x_search_limit=20,
        )
        source = XSearchCodeSource(fake_scraper, config)

        with self.assertRaisesRegex(RuntimeError, "author provenance"):
            await source.fetch_source_text()

        fake_scraper.fetch_search_page_text.assert_not_awaited()

    async def test_fetch_source_text_reports_structured_failure(self) -> None:
        fake_scraper = SimpleNamespace(
            fetch_search_tweets=AsyncMock(
                side_effect=RuntimeError("structured timeout")
            ),
            fetch_search_page_text=AsyncMock(side_effect=RuntimeError("page timeout")),
        )
        config = SimpleNamespace(
            x_search_queries=["ZZZ Redemption Code"],
            x_search_limit=20,
        )
        source = XSearchCodeSource(fake_scraper, config)

        with self.assertRaisesRegex(RuntimeError, "structured timeout"):
            await source.fetch_source_text()

        fake_scraper.fetch_search_page_text.assert_not_awaited()


class ZZZRedemptionStateTests(unittest.TestCase):
    def test_mark_known_keeps_latest_codes_up_to_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(
                Path(tmp_dir) / "zzz_redemption_state.json",
                max_known_codes=3,
            )
            for code in ("CODE0001", "CODE0002", "CODE0003", "CODE0004"):
                store.mark_known(code)
            self.assertEqual(
                store.state["known_codes"],
                ["CODE0002", "CODE0003", "CODE0004"],
            )

    def test_mark_known_normalizes_homoglyph_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(Path(tmp_dir) / "zzz_redemption_state.json")
            store.mark_known("PROMEIΑ", status="already_redeemed")
            self.assertTrue(store.is_known("PROMEIA"))
            self.assertEqual(store.state["known_codes"], ["PROMEIA"])
            self.assertEqual(store.state["code_results"]["PROMEIA"]["status"], "already_redeemed")

    def test_success_notification_state_transitions_after_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(Path(tmp_dir) / "zzz_redemption_state.json")

            self.assertTrue(store.queue_success_notification("PROMEIΑ"))
            self.assertFalse(store.queue_success_notification("PROMEIA"))
            self.assertEqual(store.pending_success_notification_codes(), ["PROMEIA"])

            store.mark_success_notification_failed("PROMEIA", error="HTTPException")
            pending = store.state["success_notifications"]["PROMEIA"]
            self.assertEqual(pending["status"], "pending")
            self.assertEqual(pending["attempts"], 1)
            self.assertEqual(pending["last_error"], "HTTPException")

            store.mark_success_notification_sent("PROMEIA")
            self.assertEqual(store.pending_success_notification_codes(), [])
            self.assertEqual(
                store.state["success_notifications"]["PROMEIA"]["status"],
                "sent",
            )
            self.assertFalse(store.queue_success_notification("PROMEIA"))

    def test_legacy_success_result_is_migrated_as_already_notified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "zzz_redemption_state.json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 3,
                        "known_codes": ["PROMEIA"],
                        "code_results": {
                            "PROMEIA": {
                                "status": "success",
                                "updated_at": "2026-03-21T12:00:00+00:00",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )

            store = JsonStateStore(path)

            self.assertEqual(store.state["schema_version"], 6)
            self.assertEqual(store.pending_success_notification_codes(), [])
            self.assertEqual(
                store.state["success_notifications"]["PROMEIA"]["status"],
                "sent",
            )

    def test_malformed_nested_state_is_backed_up_to_safe_default(self) -> None:
        variants = (
            "schema_version_scalar",
            "bootstrapped_scalar",
            "known_codes_container",
            "known_code_scalar",
            "retry_codes_container",
            "retry_entry_scalar",
            "retry_attempts_scalar",
            "pending_redemptions_container",
            "pending_redemption_entry_scalar",
            "pending_redemption_status_invalid",
            "code_results_container",
            "code_result_scalar",
            "code_result_status_scalar",
            "processed_posts_container",
            "processed_post_scalar",
            "processed_codes_container",
            "processed_extractor_scalar",
            "notifications_container",
            "notification_entry_scalar",
            "notification_status_invalid",
            "notification_attempts_scalar",
            "notification_sent_at_scalar",
        )
        for variant in variants:
            with self.subTest(variant=variant):
                with tempfile.TemporaryDirectory() as tmp_dir:
                    path = Path(tmp_dir) / "zzz_redemption_state.json"
                    default = JsonStateStore(path)._default_state()
                    payload = copy.deepcopy(default)
                    if variant == "schema_version_scalar":
                        payload["schema_version"] = "6"
                    elif variant == "bootstrapped_scalar":
                        payload["bootstrapped"] = 1
                    elif variant == "known_codes_container":
                        payload["known_codes"] = {}
                    elif variant == "known_code_scalar":
                        payload["known_codes"] = [123]
                    elif variant == "retry_codes_container":
                        payload["retry_codes"] = []
                    elif variant == "retry_entry_scalar":
                        payload["retry_codes"] = {"CODE": []}
                    elif variant == "retry_attempts_scalar":
                        payload["retry_codes"] = {
                            "CODE": {
                                "attempts": "1",
                                "next_retry_at": "",
                                "reason": "",
                            }
                        }
                    elif variant == "pending_redemptions_container":
                        payload["pending_redemptions"] = []
                    elif variant == "pending_redemption_entry_scalar":
                        payload["pending_redemptions"] = {"CODE": []}
                    elif variant == "pending_redemption_status_invalid":
                        payload["pending_redemptions"] = {
                            "CODE": {
                                "status": "retry",
                                "created_at": "now",
                                "updated_at": "now",
                                "reason": "",
                            }
                        }
                    elif variant == "code_results_container":
                        payload["code_results"] = []
                    elif variant == "code_result_scalar":
                        payload["code_results"] = {"CODE": "success"}
                    elif variant == "code_result_status_scalar":
                        payload["code_results"] = {"CODE": {"status": 1}}
                    elif variant == "processed_posts_container":
                        payload["processed_posts"] = []
                    elif variant == "processed_post_scalar":
                        payload["processed_posts"] = {"1": []}
                    elif variant == "processed_codes_container":
                        payload["processed_posts"] = {
                            "1": {
                                "status": "processed",
                                "codes": {},
                                "url": "",
                                "extractor_version": 1,
                                "updated_at": "",
                            }
                        }
                    elif variant == "processed_extractor_scalar":
                        payload["processed_posts"] = {
                            "1": {
                                "status": "processed",
                                "codes": [],
                                "url": "",
                                "extractor_version": "1",
                                "updated_at": "",
                            }
                        }
                    elif variant == "notifications_container":
                        payload["success_notifications"] = []
                    elif variant == "notification_entry_scalar":
                        payload["success_notifications"] = {"CODE": []}
                    elif variant == "notification_status_invalid":
                        payload["success_notifications"] = {
                            "CODE": {"status": "unknown"}
                        }
                    elif variant == "notification_attempts_scalar":
                        payload["success_notifications"] = {
                            "CODE": {
                                "status": "pending",
                                "queued_at": "now",
                                "attempts": "1",
                                "last_error": "",
                            }
                        }
                    elif variant == "notification_sent_at_scalar":
                        payload["success_notifications"] = {
                            "CODE": {"status": "sent", "sent_at": 1}
                        }
                    path.write_text(json.dumps(payload), encoding="utf-8")

                    with self.assertLogs(level="WARNING"):
                        store = JsonStateStore(path)

                    self.assertEqual(store.state, default)
                    self.assertFalse(path.exists())
                    backups = list(
                        Path(tmp_dir).glob("zzz_redemption_state.json.broken.*")
                    )
                    self.assertEqual(len(backups), 1)
                    self.assertEqual(
                        json.loads(backups[0].read_text(encoding="utf-8")),
                        payload,
                    )

    def test_future_schema_version_stops_without_moving_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "zzz_redemption_state.json"
            payload = JsonStateStore(path)._default_state()
            payload["schema_version"] = 7
            original = json.dumps(payload)
            path.write_text(original, encoding="utf-8")

            with self.assertRaises(JsonStateFutureVersionError):
                JsonStateStore(path)

            self.assertEqual(path.read_text(encoding="utf-8"), original)
            self.assertEqual(
                list(Path(tmp_dir).glob("zzz_redemption_state.json.broken.*")), []
            )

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

    def test_pending_redemption_blocks_retry_across_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "zzz_redemption_state.json"
            store = JsonStateStore(path)
            store.mark_redemption_pending("ZZZFREE100")
            store.save(force=True)

            restarted = JsonStateStore(path)

            self.assertTrue(restarted.has_pending_redemption("ZZZFREE100"))
            self.assertFalse(restarted.can_attempt("ZZZFREE100"))
            self.assertEqual(
                restarted.schedule_retry("ZZZFREE100", reason="must not retry"),
                "pending_reconciliation",
            )
            self.assertNotIn("ZZZFREE100", restarted.state["retry_codes"])

    def test_pending_redemption_requires_explicit_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(Path(tmp_dir) / "zzz_redemption_state.json")
            store.mark_redemption_pending("ZZZFREE100")
            store.mark_redemption_unknown("ZZZFREE100", reason="result timeout")

            store.reconcile_pending_redemption("ZZZFREE100", outcome="success")

            self.assertFalse(store.has_pending_redemption("ZZZFREE100"))
            self.assertTrue(store.is_known("ZZZFREE100"))
            self.assertEqual(
                store.state["success_notifications"]["ZZZFREE100"]["status"],
                "pending",
            )

            store.mark_redemption_pending("AB12CD34")
            store.reconcile_pending_redemption("AB12CD34", outcome="not_submitted")
            self.assertFalse(store.has_pending_redemption("AB12CD34"))
            self.assertTrue(store.can_attempt("AB12CD34"))

    def test_schedule_retry_marks_exhausted_after_limit_without_marking_known(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(Path(tmp_dir) / "zzz_redemption_state.json")
            with patch("zzz_redemption.utc_now") as mock_now:
                now = datetime(2026, 3, 21, 12, 0, tzinfo=timezone.utc)
                mock_now.return_value = now
                self.assertEqual(store.schedule_retry("ZZZFREE100", now=now, retry_limit=1), "scheduled")
                self.assertEqual(store.schedule_retry("ZZZFREE100", now=now, retry_limit=1), "exhausted")
            self.assertFalse(store.is_known("ZZZFREE100"))
            self.assertNotIn("ZZZFREE100", store.state["retry_codes"])
            self.assertEqual(store.state["code_results"]["ZZZFREE100"]["status"], "retry_exhausted")
            self.assertFalse(store.can_attempt("ZZZFREE100", now=now + timedelta(days=1)))

    def test_mark_post_processed_records_metadata_and_prunes_old_posts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(
                Path(tmp_dir) / "zzz_redemption_state.json",
                max_processed_posts=2,
            )
            store.mark_post_processed("100", status="processed", codes=["PROMEIΑ"], url="url-100")
            store.mark_post_processed("101", status="no_code")
            store.mark_post_processed("102", status="processed", codes=["ZZZFREE100"])

            self.assertFalse(store.is_post_processed("100"))
            self.assertTrue(store.is_post_processed("101"))
            self.assertTrue(store.is_post_processed("102"))
            self.assertEqual(
                store.state["processed_posts"]["102"]["codes"],
                ["ZZZFREE100"],
            )
            self.assertEqual(
                store.state["processed_posts"]["101"]["extractor_version"],
                ZZZ_SOURCE_POST_EXTRACTOR_VERSION,
            )

    def test_legacy_no_code_post_is_reprocessed_after_extractor_upgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = JsonStateStore(Path(tmp_dir) / "zzz_redemption_state.json")
            store.state["processed_posts"]["100"] = {
                "status": "no_code",
                "codes": [],
                "url": "https://x.com/ZenlessWorld/status/100",
            }
            store.state["processed_posts"]["101"] = {
                "status": "no_code",
                "codes": [],
                "url": "https://x.com/ZenlessWorld/status/101",
                "extractor_version": ZZZ_SOURCE_POST_EXTRACTOR_VERSION,
            }

            self.assertFalse(store.is_post_processed("100"))
            self.assertTrue(store.is_post_processed("101"))


UNKNOWN_DELAY_SECONDS = 10 * 60


class ZZZRedemptionMonitorTests(unittest.IsolatedAsyncioTestCase):
    def assert_redeemed_once(self, redeemer, code: str) -> None:
        redeemer.redeem_code.assert_awaited_once()
        self.assertEqual(redeemer.redeem_code.await_args.args, (code,))
        self.assertIn("before_submit", redeemer.redeem_code.await_args.kwargs)

    def _build_config(
        self, *, state_path: Path, bootstrap_silent: bool = True
    ) -> MonitorConfig:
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
            expected_uid="1300542742",
            expected_nickname="test-user",
            lock_path=state_path.with_suffix(".lock"),
            disable_browser_sandbox=False,
            max_unknown_retries=3,
            x_search_queries=["ZZZ Redemption Code"],
            x_search_limit=20,
            x_login_username="user@example.com",
            x_login_password="password",
            x_login_email="user@example.com",
            legacy_recheck_limit=5,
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

    async def test_processed_source_post_is_skipped_after_terminal_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(
                fetch_source_posts=AsyncMock(
                    return_value=[
                        SourcePost(
                            post_id="100",
                            text="Code: PROMEIA",
                            url="https://x.com/ZenlessWorld/status/100",
                        )
                    ]
                )
            )
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(
                    return_value=SimpleNamespace(success=False, status="already_redeemed")
                )
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()
            await monitor.check_feed()

            self.assert_redeemed_once(redeemer, "PROMEIA")
            self.assertTrue(state_store.is_post_processed("100"))
            self.assertEqual(
                state_store.state["processed_posts"]["100"]["codes"],
                ["PROMEIA"],
            )

    async def test_source_post_without_code_label_redeems_multiple_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(
                fetch_source_posts=AsyncMock(
                    return_value=[
                        SourcePost(
                            post_id="100",
                            text="\n".join(
                                [
                                    "Version 2.0 Special Program redemption codes",
                                    "PROMEIA",
                                    "ZZZ30BANGBOO",
                                    "MEETTHEVOIDHUNTER",
                                    "Rewards: 300 Polychrome",
                                ]
                            ),
                            url="https://x.com/ZenlessWorld/status/100",
                        )
                    ]
                )
            )
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(
                    return_value=SimpleNamespace(success=False, status="already_redeemed")
                )
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()
            await monitor.check_feed()

            self.assertEqual(
                [await_args.args[0] for await_args in redeemer.redeem_code.await_args_list],
                ["PROMEIA", "ZZZ30BANGBOO", "MEETTHEVOIDHUNTER"],
            )
            self.assertTrue(state_store.is_post_processed("100"))
            self.assertEqual(
                state_store.state["processed_posts"]["100"]["codes"],
                ["PROMEIA", "ZZZ30BANGBOO", "MEETTHEVOIDHUNTER"],
            )

    async def test_legacy_no_code_source_post_is_reprocessed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            state_store.state["processed_posts"]["100"] = {
                "status": "no_code",
                "codes": [],
                "url": "https://x.com/ZenlessWorld/status/100",
            }
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(
                fetch_source_posts=AsyncMock(
                    return_value=[
                        SourcePost(
                            post_id="100",
                            text="Version 2.0 Special Program redemption codes\nPROMEIA",
                            url="https://x.com/ZenlessWorld/status/100",
                        )
                    ]
                )
            )
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(
                    return_value=SimpleNamespace(success=False, status="already_redeemed")
                )
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()

            self.assert_redeemed_once(redeemer, "PROMEIA")
            self.assertEqual(
                state_store.state["processed_posts"]["100"]["extractor_version"],
                ZZZ_SOURCE_POST_EXTRACTOR_VERSION,
            )

    async def test_source_post_without_code_is_marked_no_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(
                fetch_source_posts=AsyncMock(
                    return_value=[
                        SourcePost(
                            post_id="100",
                            text="ZenlessWorld",
                            url="https://x.com/ZenlessWorld/status/100",
                        )
                    ]
                )
            )
            redeemer = SimpleNamespace(redeem_code=AsyncMock())
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            with self.assertLogs("zzz_redemption", level="WARNING") as logs:
                await monitor.check_feed()
                await monitor.check_feed()

            redeemer.redeem_code.assert_not_awaited()
            self.assertTrue(state_store.is_post_processed("100"))
            self.assertEqual(state_store.state["processed_posts"]["100"]["status"], "no_code")
            self.assertEqual(
                logs.output.count(
                    "WARNING:zzz_redemption:[zzz_redemption] source post id=100 "
                    "matched search but no code was extracted "
                    "url=https://x.com/ZenlessWorld/status/100"
                ),
                1,
            )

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

            self.assert_redeemed_once(redeemer, "ZZZFREE100")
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

            self.assert_redeemed_once(redeemer, "ZZZFREE100")
            discord_channel.send.assert_awaited_once_with(
                "交換コードを入力しました。交換コード：ZZZFREE100"
            )
            self.assertTrue(state_store.is_known("ZZZFREE100"))
            self.assertEqual(
                state_store.state["success_notifications"]["ZZZFREE100"]["status"],
                "sent",
            )

    async def test_success_notification_retries_after_send_failure_and_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            failed_channel = SimpleNamespace(
                send=AsyncMock(side_effect=RuntimeError("discord unavailable"))
            )
            source = SimpleNamespace(
                fetch_source_text=AsyncMock(return_value="code: ZZZFREE100")
            )
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(
                    return_value=SimpleNamespace(success=True, status="success")
                )
            )
            monitor = ZZZRedemptionMonitor(
                _DummyDiscordClient(failed_channel),
                config,
                source,
                redeemer,
                state_store,
            )

            await monitor.check_feed()

            self.assert_redeemed_once(redeemer, "ZZZFREE100")
            self.assertTrue(state_store.is_known("ZZZFREE100"))
            self.assertEqual(
                state_store.state["success_notifications"]["ZZZFREE100"]["status"],
                "pending",
            )

            restarted_store = JsonStateStore(state_path)
            sent_channel = SimpleNamespace(send=AsyncMock())
            restarted_redeemer = SimpleNamespace(redeem_code=AsyncMock())
            restarted_monitor = ZZZRedemptionMonitor(
                _DummyDiscordClient(sent_channel),
                config,
                SimpleNamespace(fetch_source_text=AsyncMock(return_value="")),
                restarted_redeemer,
                restarted_store,
            )

            await restarted_monitor.check_feed()
            await restarted_monitor.check_feed()

            restarted_redeemer.redeem_code.assert_not_awaited()
            sent_channel.send.assert_awaited_once_with(
                "交換コードを入力しました。交換コード：ZZZFREE100"
            )
            self.assertEqual(
                restarted_store.state["success_notifications"]["ZZZFREE100"]["status"],
                "sent",
            )
            reloaded_store = JsonStateStore(state_path)
            self.assertEqual(
                reloaded_store.state["success_notifications"]["ZZZFREE100"]["status"],
                "sent",
            )

    async def test_success_notification_stays_pending_while_channel_is_paused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.queue_success_notification("ZZZFREE100")
            state_store.save(force=True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            enabled = False
            monitor = ZZZRedemptionMonitor(
                _DummyDiscordClient(discord_channel),
                config,
                SimpleNamespace(fetch_source_text=AsyncMock(return_value="")),
                SimpleNamespace(redeem_code=AsyncMock()),
                state_store,
                notify_allowed_resolver=lambda _: enabled,
            )

            await monitor.check_feed()

            discord_channel.send.assert_not_awaited()
            self.assertEqual(
                state_store.state["success_notifications"]["ZZZFREE100"]["status"],
                "pending",
            )

            enabled = True
            await monitor.check_feed()

            discord_channel.send.assert_awaited_once()
            self.assertEqual(
                state_store.state["success_notifications"]["ZZZFREE100"]["status"],
                "sent",
            )

    async def test_submitted_status_requires_reconciliation_without_retry(self) -> None:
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

            self.assert_redeemed_once(redeemer, "ZZZFREE100")
            discord_channel.send.assert_not_awaited()
            self.assertFalse(state_store.is_known("ZZZFREE100"))
            self.assertNotIn("ZZZFREE100", state_store.state["retry_codes"])
            self.assertEqual(
                state_store.state["pending_redemptions"]["ZZZFREE100"]["status"],
                "unknown_after_submit",
            )

            restarted_store = JsonStateStore(state_path)
            restarted_redeemer = SimpleNamespace(redeem_code=AsyncMock())
            restarted_monitor = ZZZRedemptionMonitor(
                client,
                config,
                source,
                restarted_redeemer,
                restarted_store,
            )
            await restarted_monitor.check_feed()
            restarted_redeemer.redeem_code.assert_not_awaited()

    async def test_post_submit_exception_persists_unknown_and_never_retries(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            client = _DummyDiscordClient(SimpleNamespace(send=AsyncMock()))
            source = SimpleNamespace(
                fetch_source_text=AsyncMock(return_value="code: ZZZFREE100")
            )

            async def fail_after_submit(_code: str, *, before_submit) -> None:
                await before_submit()
                raise RuntimeError("result timeout")

            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(side_effect=fail_after_submit)
            )
            monitor = ZZZRedemptionMonitor(
                client, config, source, redeemer, state_store
            )

            await monitor.check_feed()
            await monitor.check_feed()

            self.assertEqual(redeemer.redeem_code.await_count, 1)
            self.assertEqual(
                state_store.state["pending_redemptions"]["ZZZFREE100"]["status"],
                "unknown_after_submit",
            )
            self.assertNotIn("ZZZFREE100", state_store.state["retry_codes"])

            restarted_store = JsonStateStore(state_path)
            restarted_redeemer = SimpleNamespace(redeem_code=AsyncMock())
            restarted_monitor = ZZZRedemptionMonitor(
                client,
                config,
                source,
                restarted_redeemer,
                restarted_store,
            )
            await restarted_monitor.check_feed()
            restarted_redeemer.redeem_code.assert_not_awaited()

    async def test_attempt_exception_stops_retrying_after_limit_without_marking_known(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(fetch_source_text=AsyncMock(return_value="code: ZZZFREE100"))
            redeemer = SimpleNamespace(redeem_code=AsyncMock(side_effect=RuntimeError("page broke")))
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()
            state_store.state["retry_codes"]["ZZZFREE100"]["next_retry_at"] = "2026-03-21T00:00:00+00:00"
            await monitor.check_feed()
            state_store.state["retry_codes"]["ZZZFREE100"]["next_retry_at"] = "2026-03-21T00:00:00+00:00"
            await monitor.check_feed()
            state_store.state["retry_codes"]["ZZZFREE100"]["next_retry_at"] = "2026-03-21T00:00:00+00:00"
            await monitor.check_feed()

            self.assertFalse(state_store.is_known("ZZZFREE100"))
            self.assertNotIn("ZZZFREE100", state_store.state["retry_codes"])
            self.assertEqual(state_store.state["code_results"]["ZZZFREE100"]["status"], "retry_exhausted")
            self.assertEqual(redeemer.redeem_code.await_count, 4)
            await monitor.check_feed()
            self.assertEqual(redeemer.redeem_code.await_count, 4)

    async def test_legacy_known_code_without_terminal_result_is_rechecked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "zzz_redemption_state.json"
            state_store = JsonStateStore(state_path)
            state_store.set_bootstrapped(True)
            state_store.state["known_codes"] = ["ZZZ30BANGBOO"]
            state_store.state["code_results"] = {}
            config = self._build_config(state_path=state_path, bootstrap_silent=False)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            source = SimpleNamespace(fetch_source_text=AsyncMock(return_value="ZZZ30BANGBOO - 60 Polychrome"))
            redeemer = SimpleNamespace(
                redeem_code=AsyncMock(return_value=SimpleNamespace(success=True, status="success"))
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            await monitor.check_feed()

            self.assert_redeemed_once(redeemer, "ZZZ30BANGBOO")
            discord_channel.send.assert_awaited_once_with(
                "交換コードを入力しました。交換コード：ZZZ30BANGBOO"
            )
            self.assertEqual(state_store.state["code_results"]["ZZZ30BANGBOO"]["status"], "success")

    async def test_logs_code_attempt_and_result(self) -> None:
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
                    return_value=SimpleNamespace(
                        success=False,
                        status="already_redeemed",
                        detail="already_redeemed",
                    )
                )
            )
            monitor = ZZZRedemptionMonitor(client, config, source, redeemer, state_store)

            with self.assertLogs("zzz_redemption", level="INFO") as logs:
                await monitor.check_feed()

            joined = "\n".join(logs.output)
            self.assertIn("candidate codes count=1 codes=ZZZFREE100", joined)
            self.assertIn("attempting code=ZZZFREE100", joined)
            self.assertIn("result code=ZZZFREE100 status=already_redeemed", joined)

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
                [call.args[0] for call in redeemer.redeem_code.await_args_list],
                ["ZZZFREE100", "AB12CD34"],
            )
            self.assertTrue(
                all(
                    "before_submit" in call.kwargs
                    for call in redeemer.redeem_code.await_args_list
                )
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
    async def test_expected_account_match_mismatch_and_unavailable(self) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
            expected_nickname="test-user",
        )
        body_locator = SimpleNamespace(inner_text=AsyncMock(return_value="account page"))
        page = SimpleNamespace(locator=lambda _selector: body_locator)

        redeemer._read_first_visible_text = AsyncMock(
            return_value="ニックネーム：test-user\nUID: 1300542742"
        )
        await redeemer._assert_expected_account(page)

        redeemer._read_first_visible_text = AsyncMock(
            return_value="ニックネーム：other-user\nUID: 1300542999"
        )
        with self.assertRaisesRegex(RuntimeError, "一致しない"):
            await redeemer._assert_expected_account(page)

        redeemer._read_first_visible_text = AsyncMock(return_value="")
        with self.assertRaisesRegex(RuntimeError, "取得できない"):
            await redeemer._assert_expected_account(page)

    async def test_redeem_code_rechecks_account_immediately_before_submit(self) -> None:
        page = SimpleNamespace(
            goto=AsyncMock(),
            wait_for_load_state=AsyncMock(),
            close=AsyncMock(),
        )
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        redeemer = HoyoverseRedeemer(
            context,
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )
        redeemer._ensure_server_selected = AsyncMock()
        redeemer._ensure_logged_in = AsyncMock()
        redeemer._ensure_code_filled = AsyncMock(return_value=SimpleNamespace())
        redeemer._assert_expected_account = AsyncMock(
            side_effect=[None, RuntimeError("identity changed")]
        )
        redeemer._bind_redemption_action = AsyncMock()
        redeemer._submit = AsyncMock()

        with self.assertRaisesRegex(RuntimeError, "identity changed"):
            await redeemer.redeem_code(
                "ZZZ27CHAMPION",
                before_submit=AsyncMock(),
            )

        self.assertEqual(redeemer._assert_expected_account.await_count, 2)
        redeemer._submit.assert_not_awaited()
        page.close.assert_awaited_once()

    async def test_ensure_logged_in_uses_hoyoverse_page_login_triggers_before_filling_fields(self) -> None:
        frame = SimpleNamespace(wait_for_timeout=AsyncMock())
        page = SimpleNamespace(wait_for_timeout=AsyncMock(), wait_for_load_state=AsyncMock())
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="mail@example.com",
            login_password="secret",
            expected_uid="1300542742",
        )
        frame_states = [None, frame, None]

        def fake_find_login_frame(_page):
            return frame_states.pop(0)

        redeemer._find_login_frame = fake_find_login_frame
        redeemer._needs_login = AsyncMock(side_effect=[True, False])
        redeemer._click_first_visible = AsyncMock(return_value=True)
        redeemer._type_first_visible = AsyncMock(side_effect=[True, True])

        await redeemer._ensure_logged_in(page)

        first_click_selector = redeemer._click_first_visible.await_args_list[0].args[1]
        self.assertIn(".mihoyo-account-role__content", first_click_selector)
        self.assertIn(".web-cdkey-user__logout", first_click_selector)
        redeemer._type_first_visible.assert_any_await(
            frame,
            "input[name='username'], input[type='email'], input[name='email'], "
            "input[autocomplete='email'], input[placeholder*='Email'], input[placeholder*='メール']",
            "mail@example.com",
        )
        redeemer._type_first_visible.assert_any_await(
            frame,
            "input[type='password'], input[name='password'], input[autocomplete='current-password']",
            "secret",
        )

    async def test_ensure_code_filled_uses_explicit_code_field_selector(self) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )
        target = SimpleNamespace(
            input_value=AsyncMock(side_effect=["", "ZZZ27CHAMPION"]),
            click=AsyncMock(),
            fill=AsyncMock(),
        )

        async def fake_find_visible_target(page, selector: str, *, timeout_ms: int):
            self.assertIn("#web_cdkey_code", selector)
            self.assertNotIn("input[type='text']", selector)
            self.assertEqual(timeout_ms, 3000)
            return target

        redeemer._find_unique_visible_target = AsyncMock(
            side_effect=fake_find_visible_target
        )

        result = await redeemer._ensure_code_filled(SimpleNamespace(), "ZZZ27CHAMPION")

        self.assertIs(result, target)
        target.click.assert_awaited_once()
        target.fill.assert_awaited_once_with("ZZZ27CHAMPION")

    async def test_ensure_code_filled_fails_closed_on_missing_or_wrong_readback(
        self,
    ) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )
        redeemer._find_unique_visible_target = AsyncMock(
            side_effect=RuntimeError("必要な交換controlが見つかりませんでした。")
        )
        with self.assertRaisesRegex(RuntimeError, "見つかりません"):
            await redeemer._ensure_code_filled(SimpleNamespace(), "ZZZ27CHAMPION")

        target = SimpleNamespace(
            input_value=AsyncMock(side_effect=["", "OTHER123"]),
            click=AsyncMock(),
            fill=AsyncMock(),
        )
        redeemer._find_unique_visible_target = AsyncMock(return_value=target)
        with self.assertRaisesRegex(RuntimeError, "値が一致しません"):
            await redeemer._ensure_code_filled(SimpleNamespace(), "ZZZ27CHAMPION")

    async def test_bind_redemption_action_requires_unique_submit_in_verified_form(
        self,
    ) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )
        form = SimpleNamespace(count=AsyncMock(return_value=1))
        code_input = SimpleNamespace(
            input_value=AsyncMock(return_value="ZZZ27CHAMPION"),
            locator=lambda _selector: form,
        )
        redeemer._current_server_name = AsyncMock(return_value="Asia")
        redeemer._find_unique_visible_target = AsyncMock(
            side_effect=RuntimeError("交換controlが複数表示")
        )

        with self.assertRaisesRegex(RuntimeError, "複数表示"):
            await redeemer._bind_redemption_action(
                SimpleNamespace(),
                code_input=code_input,
                code="ZZZ27CHAMPION",
                server_name="Asia",
            )

    async def test_bind_redemption_action_rejects_server_mismatch(self) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )
        redeemer._current_server_name = AsyncMock(return_value="Europe")
        code_input = SimpleNamespace(
            input_value=AsyncMock(return_value="ZZZ27CHAMPION")
        )

        with self.assertRaisesRegex(RuntimeError, "サーバーが一致しません"):
            await redeemer._bind_redemption_action(
                SimpleNamespace(),
                code_input=code_input,
                code="ZZZ27CHAMPION",
                server_name="Asia",
            )

    async def test_submit_persists_checkpoint_then_clicks_same_bound_control(
        self,
    ) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )
        events: list[str] = []
        submit_button = SimpleNamespace(
            click=AsyncMock(side_effect=lambda: events.append("click"))
        )
        action = SimpleNamespace(submit_button=submit_button)
        redeemer._validate_bound_redemption_action = AsyncMock(
            side_effect=lambda *_args: events.append("validate")
        )
        page = SimpleNamespace(
            wait_for_timeout=AsyncMock(side_effect=lambda *_args: events.append("wait"))
        )

        async def before_submit() -> None:
            events.append("checkpoint")

        await redeemer._submit(
            page,
            action=action,
            before_submit=before_submit,
        )

        self.assertEqual(
            events, ["validate", "checkpoint", "validate", "click", "wait"]
        )
        submit_button.click.assert_awaited_once()

    async def test_redeem_code_requires_durable_checkpoint_callback(self) -> None:
        context = SimpleNamespace(new_page=AsyncMock())
        redeemer = HoyoverseRedeemer(
            context,
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )

        with self.assertRaisesRegex(RuntimeError, "checkpoint callback"):
            await redeemer.redeem_code("ZZZ27CHAMPION")

        context.new_page.assert_not_awaited()

    async def test_detect_result_prefers_visible_dialog_text(self) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )
        redeemer._read_first_visible_text = AsyncMock(
            return_value="キャンペーンコードは既に使用されました"
        )

        status, detail = await redeemer._detect_result(SimpleNamespace())

        self.assertEqual(status, "already_redeemed")
        self.assertEqual(detail, "already_redeemed")

    async def test_detect_result_recognizes_japanese_invalid_and_expired_messages(self) -> None:
        redeemer = HoyoverseRedeemer(
            SimpleNamespace(),
            30000,
            login_email="",
            login_password="",
            expected_uid="1300542742",
        )
        for message in (
            "入力した引換コードは無効です",
            "引換コード期限切れ",
            "プロダクトコード使用不可",
            "該当交換コードは本プラットフォームで利用できません",
        ):
            redeemer._read_first_visible_text = AsyncMock(return_value=message)

            status, detail = await redeemer._detect_result(SimpleNamespace())

            self.assertEqual(status, "invalid")
            self.assertEqual(detail, "invalid")


if __name__ == "__main__":
    unittest.main()
