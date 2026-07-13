from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace

from tmdb_availability import TmdbAvailabilityClient, TmdbRateLimitError


class TmdbAvailabilityTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    async def _empty_search_fetcher(_url: str):
        return {"results": []}

    async def test_lookup_title_returns_candidates_with_netflix_flag(self) -> None:
        client = TmdbAvailabilityClient(api_key="tmdb-key", cache_ttl_seconds=0)

        def json_fetcher(url: str):
            if "/search/multi" in url:
                return {
                    "results": [
                        {
                            "id": 101,
                            "media_type": "movie",
                            "title": "ブルーピリオド",
                            "original_title": "Blue Period",
                            "release_date": "2024-08-01",
                            "popularity": 20,
                        }
                    ]
                }
            if "/movie/101/watch/providers" in url:
                return {
                    "results": {
                        "JP": {
                            "flatrate": [
                                {"provider_name": "Netflix"},
                                {"provider_name": "U-NEXT"},
                            ]
                        }
                    }
                }
            raise AssertionError(url)

        result = await client.lookup_title("ブルーピリオド", json_fetcher=json_fetcher)

        self.assertEqual(result.query_title, "ブルーピリオド")
        self.assertEqual(result.region, "JP")
        self.assertEqual(len(result.candidates), 1)
        self.assertTrue(result.candidates[0].netflix_available)
        self.assertEqual(result.candidates[0].providers, ("Netflix", "U-NEXT"))

    async def test_prepare_context_for_message_returns_note_when_title_is_ambiguous(self) -> None:
        client = TmdbAvailabilityClient(api_key="tmdb-key")
        message = SimpleNamespace(
            content="これNetflixにある？",
            reference=None,
            channel=SimpleNamespace(fetch_message=None),
        )

        result = await client.prepare_context_for_message(message)

        self.assertTrue(result.has_context())
        self.assertIn("作品名の特定に自信がない", result.notes[0])

    async def test_prepare_context_for_message_uses_recent_context_when_message_is_generic(self) -> None:
        client = TmdbAvailabilityClient(api_key="tmdb-key", cache_ttl_seconds=0)
        message = SimpleNamespace(
            content="これNetflixにある？",
            reference=None,
            channel=SimpleNamespace(fetch_message=None),
        )

        def json_fetcher(url: str):
            if "/search/multi" in url:
                self.assertIn("query=%E3%83%96%E3%83%AB%E3%83%BC%E3%83%94%E3%83%AA%E3%82%AA%E3%83%89", url)
                return {"results": []}
            raise AssertionError(url)

        result = await client.prepare_context_for_message(
            message,
            recent_context=("「ブルーピリオド」観た？",),
            json_fetcher=json_fetcher,
        )

        self.assertEqual(result.query_title, "ブルーピリオド")
        self.assertIn("作品候補が見つからなかった", result.notes[0])

    async def test_cache_evicts_lru_entries_and_removes_expired_entries(self) -> None:
        calls: list[str] = []

        async def json_fetcher(url: str):
            calls.append(url)
            return {"results": []}

        client = TmdbAvailabilityClient(
            api_key="tmdb-key",
            cache_ttl_seconds=60,
            cache_max_entries=2,
            user_rate_limit=20,
            channel_rate_limit=20,
            global_rate_limit=20,
        )
        now = [0.0]
        client._monotonic_clock = lambda: now[0]
        await client.lookup_title("A", json_fetcher=json_fetcher)
        now[0] = 1.0
        await client.lookup_title("B", json_fetcher=json_fetcher)
        now[0] = 2.0
        await client.lookup_title("A", json_fetcher=json_fetcher)
        await client.lookup_title("C", json_fetcher=json_fetcher)

        self.assertEqual(list(client._cache), [("a", "JP"), ("c", "JP")])
        self.assertEqual(len(calls), 3)

        now[0] = 63.0
        await client.lookup_title("A", json_fetcher=json_fetcher)

        self.assertEqual(list(client._cache), [("a", "JP")])
        self.assertEqual(len(calls), 4)

    async def test_same_key_requests_are_coalesced(self) -> None:
        search_started = asyncio.Event()
        release_search = asyncio.Event()
        search_calls = 0

        async def json_fetcher(_url: str):
            nonlocal search_calls
            search_calls += 1
            search_started.set()
            await release_search.wait()
            return {"results": []}

        client = TmdbAvailabilityClient(
            api_key="tmdb-key",
            cache_ttl_seconds=0,
            global_rate_limit=10,
        )
        first = asyncio.create_task(
            client.lookup_title("same title", json_fetcher=json_fetcher, user_id=1, channel_id=10)
        )
        await search_started.wait()
        second = asyncio.create_task(
            client.lookup_title("same title", json_fetcher=json_fetcher, user_id=2, channel_id=20)
        )
        await asyncio.sleep(0)
        release_search.set()

        first_result, second_result = await asyncio.gather(first, second)

        self.assertIs(first_result, second_result)
        self.assertEqual(search_calls, 1)
        self.assertEqual(len(client._global_request_times), 1)

    async def test_distinct_key_lookups_respect_concurrency_limit(self) -> None:
        release_search = asyncio.Event()
        two_started = asyncio.Event()
        active = 0
        peak_active = 0

        async def json_fetcher(_url: str):
            nonlocal active, peak_active
            active += 1
            peak_active = max(peak_active, active)
            if active == 2:
                two_started.set()
            try:
                await release_search.wait()
                return {"results": []}
            finally:
                active -= 1

        client = TmdbAvailabilityClient(
            api_key="tmdb-key",
            cache_ttl_seconds=0,
            max_concurrency=2,
            user_rate_limit=10,
            channel_rate_limit=10,
            global_rate_limit=10,
        )
        running_tasks = [
            asyncio.create_task(
                client.lookup_title(
                    f"title-{index}",
                    json_fetcher=json_fetcher,
                    user_id=index,
                    channel_id=index,
                )
            )
            for index in range(2)
        ]
        await asyncio.wait_for(two_started.wait(), timeout=1)

        self.assertEqual(peak_active, 2)
        self.assertEqual(active, 2)
        for index in range(2, 5):
            with self.assertRaises(TmdbRateLimitError) as error:
                await client.lookup_title(
                    f"title-{index}",
                    json_fetcher=json_fetcher,
                    user_id=index,
                    channel_id=index,
                )
            self.assertEqual(error.exception.scope, "concurrency")
        self.assertEqual(len(client._inflight), 2)

        release_search.set()
        await asyncio.gather(*running_tasks)
        self.assertEqual(peak_active, 2)

    async def test_user_channel_and_global_rate_limits_are_independent(self) -> None:
        user_client = TmdbAvailabilityClient(
            api_key="tmdb-key",
            cache_ttl_seconds=0,
            user_rate_limit=1,
            channel_rate_limit=10,
            global_rate_limit=10,
        )
        user_now = [0.0]
        user_client._monotonic_clock = lambda: user_now[0]
        await user_client.lookup_title(
            "user-a",
            json_fetcher=self._empty_search_fetcher,
            user_id=1,
            channel_id=10,
        )
        with self.assertRaises(TmdbRateLimitError) as user_error:
            await user_client.lookup_title(
                "user-b",
                json_fetcher=self._empty_search_fetcher,
                user_id=1,
                channel_id=20,
            )
        self.assertEqual(user_error.exception.scope, "user")
        user_now[0] = 61.0
        await user_client.lookup_title(
            "user-c",
            json_fetcher=self._empty_search_fetcher,
            user_id=1,
            channel_id=20,
        )

        channel_client = TmdbAvailabilityClient(
            api_key="tmdb-key",
            cache_ttl_seconds=0,
            user_rate_limit=10,
            channel_rate_limit=1,
            global_rate_limit=10,
        )
        await channel_client.lookup_title(
            "channel-a",
            json_fetcher=self._empty_search_fetcher,
            user_id=1,
            channel_id=10,
        )
        with self.assertRaises(TmdbRateLimitError) as channel_error:
            await channel_client.lookup_title(
                "channel-b",
                json_fetcher=self._empty_search_fetcher,
                user_id=2,
                channel_id=10,
            )
        self.assertEqual(channel_error.exception.scope, "channel")

        global_client = TmdbAvailabilityClient(
            api_key="tmdb-key",
            cache_ttl_seconds=0,
            user_rate_limit=10,
            channel_rate_limit=10,
            global_rate_limit=1,
        )
        await global_client.lookup_title(
            "global-a",
            json_fetcher=self._empty_search_fetcher,
            user_id=1,
            channel_id=10,
        )
        with self.assertRaises(TmdbRateLimitError) as global_error:
            await global_client.lookup_title(
                "global-b",
                json_fetcher=self._empty_search_fetcher,
                user_id=2,
                channel_id=20,
            )
        self.assertEqual(global_error.exception.scope, "global")

    async def test_abuse_load_is_bounded_by_global_limit_and_cache_capacity(self) -> None:
        fetch_calls = 0

        async def json_fetcher(_url: str):
            nonlocal fetch_calls
            fetch_calls += 1
            return {"results": []}

        client = TmdbAvailabilityClient(
            api_key="tmdb-key",
            cache_ttl_seconds=60,
            cache_max_entries=3,
            user_rate_limit=20,
            channel_rate_limit=20,
            global_rate_limit=5,
        )
        limited = 0
        for index in range(50):
            try:
                await client.lookup_title(
                    f"unique-title-{index}",
                    json_fetcher=json_fetcher,
                    user_id=index,
                    channel_id=index,
                )
            except TmdbRateLimitError:
                limited += 1

        self.assertEqual(fetch_calls, 5)
        self.assertEqual(limited, 45)
        self.assertEqual(len(client._cache), 3)
        self.assertLessEqual(len(client._user_request_times), 5)
        self.assertLessEqual(len(client._channel_request_times), 5)

    async def test_prepare_context_returns_safe_note_when_rate_limited(self) -> None:
        client = TmdbAvailabilityClient(
            api_key="tmdb-key",
            cache_ttl_seconds=0,
            user_rate_limit=1,
            channel_rate_limit=10,
            global_rate_limit=10,
        )

        def message(content: str):
            return SimpleNamespace(
                content=content,
                author=SimpleNamespace(id=1),
                reference=None,
                channel=SimpleNamespace(id=10, fetch_message=None),
            )

        await client.prepare_context_for_message(
            message("作品AってNetflixにある？"),
            json_fetcher=self._empty_search_fetcher,
        )
        result = await client.prepare_context_for_message(
            message("作品BってNetflixにある？"),
            json_fetcher=self._empty_search_fetcher,
        )

        self.assertEqual(result.query_title, "作品B")
        self.assertIn("照会上限", result.notes[0])
