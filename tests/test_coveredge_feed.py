from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from coveredge_feed import (
    CoveredgeClient,
    JsonStateStore,
    extract_rss_feed_url,
    is_html_document,
    parse_feed_articles,
)


class CoveredgeFeedParsingTests(unittest.TestCase):
    def test_parse_feed_articles_sorts_and_limits(self) -> None:
        xml_text = """
        <rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:dc="http://purl.org/dc/elements/1.1/">
          <channel>
            <item>
              <title>Older article</title>
              <link>https://coveredge.cover-corp.com/list/4000</link>
              <guid isPermaLink="false">older-guid</guid>
              <pubDate>Tue, 10 Mar 2026 01:00:00 +0000</pubDate>
              <category>技術ブログ</category>
              <category>インフラ</category>
              <dc:creator>cover corp</dc:creator>
              <description><![CDATA[<p>Older summary</p>]]></description>
            </item>
            <item>
              <title>Newer article</title>
              <link>https://coveredge.cover-corp.com/list/4169</link>
              <guid isPermaLink="false">newer-guid</guid>
              <pubDate>Tue, 11 Mar 2026 01:00:00 +0000</pubDate>
              <category>技術ブログ</category>
              <category>ホロプラス</category>
              <dc:creator>cover corp</dc:creator>
              <description><![CDATA[<p>Newer <strong>summary</strong></p>]]></description>
            </item>
          </channel>
        </rss>
        """

        articles = parse_feed_articles(xml_text, limit=1)
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].article_id, "newer-guid")
        self.assertEqual(articles[0].title, "Newer article")
        self.assertEqual(articles[0].category, "技術ブログ / ホロプラス")
        self.assertEqual(articles[0].summary, "Newer summary")
        self.assertEqual(articles[0].author, "cover corp")

    def test_parse_feed_articles_treats_invalid_pubdate_as_oldest(self) -> None:
        xml_text = """
        <rss version="2.0">
          <channel>
            <item>
              <title>Older article</title>
              <link>https://coveredge.cover-corp.com/list/4000</link>
              <guid>older-guid</guid>
              <pubDate>invalid-date</pubDate>
            </item>
            <item>
              <title>Newer article</title>
              <link>https://coveredge.cover-corp.com/list/4169</link>
              <guid>newer-guid</guid>
              <pubDate>Tue, 11 Mar 2026 01:00:00 +0000</pubDate>
            </item>
          </channel>
        </rss>
        """

        articles = parse_feed_articles(xml_text, limit=2)
        self.assertEqual([article.title for article in articles], ["Newer article", "Older article"])

    def test_extract_rss_feed_url_resolves_relative_href(self) -> None:
        html_text = """
        <html>
          <head>
            <link rel="alternate" type="application/rss+xml" href="/list/tag/%E6%8A%80%E8%A1%93%E3%83%96%E3%83%AD%E3%82%B0/feed" />
          </head>
        </html>
        """

        feed_url = extract_rss_feed_url(
            html_text,
            base_url="https://coveredge.cover-corp.com/list/tag/%E6%8A%80%E8%A1%93%E3%83%96%E3%83%AD%E3%82%B0",
        )

        self.assertEqual(
            feed_url,
            "https://coveredge.cover-corp.com/list/tag/%E6%8A%80%E8%A1%93%E3%83%96%E3%83%AD%E3%82%B0/feed",
        )

    def test_is_html_document_detects_doctype_and_html_root(self) -> None:
        self.assertTrue(is_html_document("<!DOCTYPE html><html></html>"))
        self.assertTrue(is_html_document(" <html><body></body></html>"))
        self.assertFalse(is_html_document("<?xml version='1.0'?><rss></rss>"))


class CoveredgeClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_recent_articles_wraps_parse_error_as_runtime_error(self) -> None:
        client = CoveredgeClient(timeout_seconds=10)
        client._fetch_text = AsyncMock(return_value="<rss>")

        with self.assertRaisesRegex(RuntimeError, "coveredge feed parse error"):
            await client.fetch_recent_articles(
                feed_url="https://coveredge.cover-corp.com/list/tag/%E6%8A%80%E8%A1%93%E3%83%96%E3%83%AD%E3%82%B0/feed",
                limit=5,
            )

    async def test_fetch_recent_articles_rejects_html_without_rss_link(self) -> None:
        client = CoveredgeClient(timeout_seconds=10)
        client._fetch_text = AsyncMock(return_value="<html><body>no rss</body></html>")

        with self.assertRaisesRegex(RuntimeError, "rss feed link not found"):
            await client.fetch_recent_articles(
                feed_url="https://coveredge.cover-corp.com/list/tag/%E6%8A%80%E8%A1%93%E3%83%96%E3%83%AD%E3%82%B0",
                limit=5,
            )


class CoveredgeFeedStateTests(unittest.TestCase):
    def test_state_store_trims_notified_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "coveredge_feed_state.json"
            store = JsonStateStore(state_path, max_notified_ids=2)
            store.add_notified("a")
            store.add_notified("b")
            store.add_notified("c")
            self.assertEqual(store.state["notified_ids"], ["b", "c"])

    def test_state_store_moves_corrupt_json_to_timestamped_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "coveredge_feed_state.json"
            state_path.write_text("{broken", encoding="utf-8")

            store = JsonStateStore(state_path, max_notified_ids=2)

            self.assertEqual(store.state["notified_ids"], [])
            backups = sorted(Path(tmp_dir).glob("coveredge_feed_state.json.broken.*"))
            self.assertEqual(len(backups), 1)


if __name__ == "__main__":
    unittest.main()
