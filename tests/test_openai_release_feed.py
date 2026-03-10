from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from openai_release_feed import (
    JsonStateStore,
    OpenAIReleaseClient,
    is_challenge_response,
    is_html_document,
    is_release_article_url,
    is_release_index_url,
    parse_sitemap_entries,
)


class OpenAIReleaseFeedParsingTests(unittest.TestCase):
    def test_parse_sitemap_entries_sorts_filters_and_limits(self) -> None:
        xml_text = """
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url>
            <loc>https://openai.com/index/older-release/</loc>
            <lastmod>2026-03-01T12:00:00.000Z</lastmod>
          </url>
          <url>
            <loc>https://openai.com/research/index/release/</loc>
            <lastmod>2026-03-05T00:00:00.000Z</lastmod>
          </url>
          <url>
            <loc>https://openai.com/index/newer-release/</loc>
            <lastmod>2026-03-02T12:00:00.000Z</lastmod>
          </url>
        </urlset>
        """

        entries = parse_sitemap_entries(xml_text, limit=2)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].url, "https://openai.com/index/newer-release/")
        self.assertEqual(entries[1].url, "https://openai.com/index/older-release/")

    def test_parse_sitemap_entries_treats_invalid_lastmod_as_oldest(self) -> None:
        xml_text = """
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url>
            <loc>https://openai.com/index/older-release/</loc>
            <lastmod>not-a-date</lastmod>
          </url>
          <url>
            <loc>https://openai.com/index/newer-release/</loc>
            <lastmod>2026-03-02T12:00:00.000Z</lastmod>
          </url>
        </urlset>
        """

        entries = parse_sitemap_entries(xml_text, limit=2)
        self.assertEqual(entries[0].url, "https://openai.com/index/newer-release/")
        self.assertEqual(entries[1].url, "https://openai.com/index/older-release/")

    def test_is_release_article_url_excludes_non_article_paths(self) -> None:
        self.assertTrue(is_release_article_url("https://openai.com/index/introducing-gpt-5-2/"))
        self.assertTrue(
            is_release_article_url("https://openai.com/ja-JP/index/introducing-gpt-5-2/")
        )
        self.assertFalse(is_release_article_url("https://openai.com/research/index/release/"))
        self.assertFalse(is_release_article_url("https://openai.com/news/research/"))
        self.assertFalse(is_release_article_url("https://openai.com/research/"))

    def test_is_release_index_url_detects_localized_and_default_paths(self) -> None:
        self.assertTrue(is_release_index_url("https://openai.com/research/index/release/"))
        self.assertTrue(is_release_index_url("https://openai.com/ja-JP/research/index/release/"))
        self.assertFalse(is_release_index_url("https://openai.com/index/introducing-gpt-5-2/"))

    def test_is_challenge_response_detects_interstitial(self) -> None:
        self.assertTrue(is_challenge_response("<title>Checking your browser...</title>"))
        self.assertTrue(is_challenge_response("<title>Just a moment...</title>"))
        self.assertFalse(is_challenge_response("<?xml version='1.0'?><urlset></urlset>"))

    def test_is_html_document_detects_doctype_and_html_root(self) -> None:
        self.assertTrue(is_html_document("<!DOCTYPE html><html></html>"))
        self.assertTrue(is_html_document(" <html><body></body></html>"))
        self.assertFalse(is_html_document("<?xml version='1.0'?><urlset></urlset>"))


class OpenAIReleaseClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_recent_entries_wraps_parse_error_as_runtime_error(self) -> None:
        client = OpenAIReleaseClient(timeout_seconds=10, challenge_cooldown_seconds=31)
        client._fetch_text = AsyncMock(return_value="<urlset>")

        with self.assertRaisesRegex(RuntimeError, "feed parse error"):
            await client.fetch_recent_entries(
                feed_url="https://openai.com/sitemap.xml/release/",
                limit=5,
            )

    async def test_fetch_recent_entries_rejects_challenge_html_payload(self) -> None:
        client = OpenAIReleaseClient(timeout_seconds=10, challenge_cooldown_seconds=31)
        client._fetch_text = AsyncMock(
            return_value="<!DOCTYPE html><html><title>Just a moment...</title></html>"
        )

        with self.assertRaisesRegex(RuntimeError, "challenge response detected"):
            await client.fetch_recent_entries(
                feed_url="https://openai.com/sitemap.xml/release/",
                limit=5,
            )


class OpenAIReleaseFeedStateTests(unittest.TestCase):
    def test_state_store_trims_notified_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "openai_release_state.json"
            store = JsonStateStore(state_path, max_notified_ids=2)
            store.add_notified("a")
            store.add_notified("b")
            store.add_notified("c")
            self.assertEqual(store.state["notified_ids"], ["b", "c"])

    def test_state_store_moves_corrupt_json_to_timestamped_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "openai_release_state.json"
            state_path.write_text("{broken", encoding="utf-8")

            store = JsonStateStore(state_path, max_notified_ids=2)

            self.assertEqual(store.state["notified_ids"], [])
            backups = sorted(Path(tmp_dir).glob("openai_release_state.json.broken.*"))
            self.assertEqual(len(backups), 1)
