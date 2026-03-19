from __future__ import annotations

import unittest
from types import SimpleNamespace

from tmdb_availability import TmdbAvailabilityClient


class TmdbAvailabilityTests(unittest.IsolatedAsyncioTestCase):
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
