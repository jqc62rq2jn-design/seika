from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pixiv_feed import JsonStateStore, extract_profile_all_ids, extract_works_latest


class PixivFeedParsingTests(unittest.TestCase):
    def test_extract_works_latest_sorts_by_create_date(self) -> None:
        data = {
            "body": {
                "illusts": {
                    "1": {
                        "id": "1",
                        "title": "older",
                        "userId": "10",
                        "userName": "user",
                        "createDate": "2023-10-29T22:50:08+09:00",
                    },
                    "2": {
                        "id": "2",
                        "title": "newer",
                        "userId": "10",
                        "userName": "user",
                        "createDate": "2023-10-30T00:00:00+09:00",
                    },
                }
            }
        }
        works = extract_works_latest(data, "10")
        self.assertEqual(works[0].illust_id, "2")
        self.assertEqual(works[1].illust_id, "1")

    def test_extract_works_latest_handles_null_entries(self) -> None:
        data = {"body": {"illusts": {"123": None}}}
        works = extract_works_latest(data, "99")
        self.assertEqual(len(works), 1)
        self.assertEqual(works[0].illust_id, "123")
        self.assertEqual(works[0].title, "")

    def test_extract_works_latest_treats_invalid_create_date_as_oldest(self) -> None:
        data = {
            "body": {
                "illusts": {
                    "1": {
                        "id": "1",
                        "title": "older",
                        "userId": "10",
                        "userName": "user",
                        "createDate": "invalid-date",
                    },
                    "2": {
                        "id": "2",
                        "title": "newer",
                        "userId": "10",
                        "userName": "user",
                        "createDate": "2023-10-30T00:00:00+09:00",
                    },
                }
            }
        }
        works = extract_works_latest(data, "10")
        self.assertEqual([work.illust_id for work in works], ["2", "1"])

    def test_extract_profile_all_ids_sorts_desc(self) -> None:
        data = {"body": {"illusts": {"2": None, "10": None, "1": None}}}
        self.assertEqual(extract_profile_all_ids(data), ["10", "2", "1"])


class PixivFeedStateTests(unittest.TestCase):
    def test_state_store_trims_notified_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "pixiv_state.json"
            store = JsonStateStore(state_path, max_notified_ids=2)
            store.add_notified("100", "1")
            store.add_notified("100", "2")
            store.add_notified("100", "3")
            user = store.ensure_user("100")
            self.assertEqual(user["notified_ids"], ["2", "3"])

    def test_state_store_moves_corrupt_json_to_timestamped_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "pixiv_state.json"
            state_path.write_text("{broken", encoding="utf-8")

            store = JsonStateStore(state_path, max_notified_ids=2)

            user = store.ensure_user("100")
            self.assertEqual(user["notified_ids"], [])
            backups = sorted(Path(tmp_dir).glob("pixiv_state.json.broken.*"))
            self.assertEqual(len(backups), 1)


class PixivProxyClientIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_keeps_safe_http_and_never_calls_proxy_transport(self) -> None:
        from unittest.mock import patch
        from pixiv_feed import PixivClient
        from safe_http import UnsafeHTTPURL

        client = PixivClient(timeout_seconds=15, include_manga=True, max_scan_ids=20)
        with patch("pixiv_feed.safe_urlopen", side_effect=UnsafeHTTPURL("DNS resolution failed")) as safe_open, \
             patch("pixiv_feed.fetch_pixiv_proxy_payload") as proxy_fetch:
            with self.assertRaisesRegex(RuntimeError, "DNS resolution failed"):
                await client.fetch_user_work_ids("78540695")
        safe_open.assert_called_once()
        proxy_fetch.assert_not_called()

    async def test_opt_in_uses_proxy_transport_with_configured_user_scope(self) -> None:
        from unittest.mock import patch
        from pixiv_feed import PixivClient
        from urllib.request import Request

        client = PixivClient(timeout_seconds=15, include_manga=True, max_scan_ids=20,
                             proxy_dns_enabled=True, allowed_user_ids=("78540695",))
        with patch("pixiv_feed.safe_urlopen") as safe_open, \
             patch("pixiv_feed.fetch_pixiv_proxy_payload",
                   return_value=b'{"body":{"illusts":{"12345":null}}}') as proxy_fetch:
            self.assertEqual(await client.fetch_user_work_ids("78540695"), ["12345"])
        safe_open.assert_not_called()
        self.assertEqual(proxy_fetch.call_args.kwargs["allowed_user_ids"], frozenset({"78540695"}))
        request = proxy_fetch.call_args.args[0]
        self.assertEqual(request.full_url, "https://www.pixiv.net/ajax/user/78540695/profile/all")
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(dict(request.header_items()), dict(Request(
            request.full_url, headers=client._headers("https://www.pixiv.net/users/78540695/illustrations")
        ).header_items()))

    async def test_proxy_error_remains_runtime_error_for_existing_bounded_retry(self) -> None:
        from unittest.mock import patch
        from urllib.error import URLError
        from pixiv_feed import PixivClient

        client = PixivClient(timeout_seconds=15, include_manga=True, max_scan_ids=20,
                             proxy_dns_enabled=True, allowed_user_ids=("78540695",))
        with patch("pixiv_feed.fetch_pixiv_proxy_payload", side_effect=URLError("fixture timeout")):
            with self.assertRaisesRegex(RuntimeError, "fixture timeout"):
                await client.fetch_user_work_ids("78540695")


    async def test_transport_failure_uses_existing_bounded_retry(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from urllib.error import URLError
        from pixiv_feed import PixivClient, PixivFeedMonitor

        client = PixivClient(timeout_seconds=15, include_manga=True, max_scan_ids=20,
                             proxy_dns_enabled=True, allowed_user_ids=("78540695",))
        monitor = object.__new__(PixivFeedMonitor)
        monitor.pixiv = client
        monitor.config = SimpleNamespace(retry_count=2)
        with patch("pixiv_feed.fetch_pixiv_proxy_payload", side_effect=[
            URLError("fixture timeout"), b'{"body":{"illusts":{}}}',
        ]) as proxy_fetch, patch("pixiv_feed.asyncio.sleep", new_callable=AsyncMock) as sleep:
            self.assertEqual(await monitor._fetch_with_retry("78540695"), [])
        self.assertEqual(proxy_fetch.call_count, 2)
        sleep.assert_awaited_once_with(2)


class PixivProxyConfigTests(unittest.TestCase):
    def test_mode_is_disabled_by_default_and_requires_explicit_opt_in(self) -> None:
        import os
        from unittest.mock import patch
        from pixiv_feed import MonitorConfig

        env = {"PIXIV_FEED_CHANNEL_ID": "123", "PIXIV_TARGET_USER_IDS": "78540695"}
        with patch("pixiv_feed.load_dotenv"), patch.dict(os.environ, env, clear=True):
            self.assertFalse(MonitorConfig.from_env().proxy_dns_enabled)
            os.environ["PIXIV_PROXY_DNS_ENABLED"] = "true"
            self.assertTrue(MonitorConfig.from_env().proxy_dns_enabled)


if __name__ == "__main__":
    unittest.main()
