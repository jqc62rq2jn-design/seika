from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from white_house_feed import (
    JsonStateStore,
    WhiteHouseClient,
    is_challenge_response,
    is_html_document,
    parse_feed_articles,
)


class WhiteHouseFeedParsingTests(unittest.TestCase):
    def test_parse_feed_articles_sorts_and_limits(self) -> None:
        xml_text = """
        <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
          <channel>
            <item>
              <title>Older item</title>
              <link>https://www.whitehouse.gov/articles/2026/03/older/</link>
              <guid isPermaLink="false">older-guid</guid>
              <pubDate>Mon, 02 Mar 2026 10:00:00 +0000</pubDate>
              <category>Articles</category>
              <dc:creator>The White House</dc:creator>
              <description><![CDATA[<p>Older summary</p>]]></description>
            </item>
            <item>
              <title>Newer item</title>
              <link>https://www.whitehouse.gov/presidential-actions/2026/03/newer/</link>
              <guid isPermaLink="false">newer-guid</guid>
              <pubDate>Mon, 02 Mar 2026 11:00:00 +0000</pubDate>
              <category>Presidential Actions</category>
              <dc:creator>The White House</dc:creator>
              <description><![CDATA[<p>Newer <strong>summary</strong></p>]]></description>
            </item>
          </channel>
        </rss>
        """

        articles = parse_feed_articles(xml_text, limit=1)
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].article_id, "newer-guid")
        self.assertEqual(articles[0].title, "Newer item")
        self.assertEqual(articles[0].category, "Presidential Actions")
        self.assertEqual(articles[0].summary, "Newer summary")

    def test_parse_feed_articles_treats_invalid_pubdate_as_oldest(self) -> None:
        xml_text = """
        <rss version="2.0">
          <channel>
            <item>
              <title>Older item</title>
              <link>https://www.whitehouse.gov/articles/2026/03/older/</link>
              <guid>older-guid</guid>
              <pubDate>invalid-date</pubDate>
            </item>
            <item>
              <title>Newer item</title>
              <link>https://www.whitehouse.gov/articles/2026/03/newer/</link>
              <guid>newer-guid</guid>
              <pubDate>Mon, 02 Mar 2026 11:00:00 +0000</pubDate>
            </item>
          </channel>
        </rss>
        """

        articles = parse_feed_articles(xml_text, limit=2)
        self.assertEqual([article.title for article in articles], ["Newer item", "Older item"])

    def test_is_challenge_response_detects_interstitial(self) -> None:
        self.assertTrue(is_challenge_response("<title>Checking your browser...</title>"))
        self.assertTrue(is_challenge_response("Confirm you are human"))
        self.assertFalse(is_challenge_response("<?xml version='1.0'?><rss></rss>"))

    def test_is_html_document_detects_doctype_and_html_root(self) -> None:
        self.assertTrue(is_html_document("<!DOCTYPE html><html></html>"))
        self.assertTrue(is_html_document(" <html><body></body></html>"))
        self.assertFalse(is_html_document("<?xml version='1.0'?><rss></rss>"))


class WhiteHouseClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_recent_articles_wraps_parse_error_as_runtime_error(self) -> None:
        client = WhiteHouseClient(timeout_seconds=10, challenge_cooldown_seconds=31)
        client._fetch_text = AsyncMock(return_value="<rss>")

        with self.assertRaisesRegex(RuntimeError, "feed parse error"):
            await client.fetch_recent_articles(
                feed_url="https://www.whitehouse.gov/news/feed/",
                limit=5,
            )

    async def test_fetch_recent_articles_rejects_challenge_html_payload(self) -> None:
        client = WhiteHouseClient(timeout_seconds=10, challenge_cooldown_seconds=31)
        client._fetch_text = AsyncMock(
            return_value="<!DOCTYPE html><html><title>Checking your browser...</title></html>"
        )

        with self.assertRaisesRegex(RuntimeError, "challenge response detected"):
            await client.fetch_recent_articles(
                feed_url="https://www.whitehouse.gov/news/feed/",
                limit=5,
            )


class WhiteHouseFeedStateTests(unittest.TestCase):
    def test_state_store_trims_notified_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "white_house_state.json"
            store = JsonStateStore(state_path, max_notified_ids=2)
            store.add_notified("a")
            store.add_notified("b")
            store.add_notified("c")
            self.assertEqual(store.state["notified_ids"], ["b", "c"])

    def test_state_store_moves_corrupt_json_to_timestamped_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "white_house_state.json"
            state_path.write_text("{broken", encoding="utf-8")

            store = JsonStateStore(state_path, max_notified_ids=2)

            self.assertEqual(store.state["notified_ids"], [])
            backups = sorted(Path(tmp_dir).glob("white_house_state.json.broken.*"))
            self.assertEqual(len(backups), 1)
