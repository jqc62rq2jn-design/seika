from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from apple_newsroom_feed import AppleNewsroomClient, JsonStateStore, is_html_document, parse_feed_articles


class AppleNewsroomFeedParsingTests(unittest.TestCase):
    def test_parse_feed_articles_sorts_and_limits(self) -> None:
        xml_text = """
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <updated>2026-03-01T10:00:00Z</updated>
            <category term="新着情報" />
            <title><![CDATA[Older article]]></title>
            <link href="https://www.apple.com/jp/newsroom/2026/03/older/" />
            <id><![CDATA[https://www.apple.com/jp/newsroom/2026/03/older/]]></id>
            <content><![CDATA[older summary]]></content>
          </entry>
          <entry>
            <updated>2026-03-02T10:00:00Z</updated>
            <category term="プレスリリース" />
            <title><![CDATA[Newer article]]></title>
            <link href="https://www.apple.com/jp/newsroom/2026/03/newer/" />
            <link
              href="https://www.apple.com/newsroom/images/2026/03/newer.jpg"
              rel="enclosure"
              type="image/jpeg"
            />
            <id><![CDATA[https://www.apple.com/jp/newsroom/2026/03/newer/]]></id>
            <content><![CDATA[newer summary]]></content>
          </entry>
        </feed>
        """

        articles = parse_feed_articles(xml_text, limit=1)
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].title, "Newer article")
        self.assertEqual(articles[0].category, "プレスリリース")
        self.assertEqual(
            articles[0].url,
            "https://www.apple.com/jp/newsroom/2026/03/newer/",
        )
        self.assertEqual(
            articles[0].image_url,
            "https://www.apple.com/newsroom/images/2026/03/newer.jpg",
        )

    def test_parse_feed_articles_treats_invalid_updated_as_oldest(self) -> None:
        xml_text = """
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <updated>invalid-date</updated>
            <title>Older article</title>
            <link href="https://www.apple.com/jp/newsroom/2026/03/older/" />
            <id>older</id>
          </entry>
          <entry>
            <updated>2026-03-02T10:00:00Z</updated>
            <title>Newer article</title>
            <link href="https://www.apple.com/jp/newsroom/2026/03/newer/" />
            <id>newer</id>
          </entry>
        </feed>
        """

        articles = parse_feed_articles(xml_text, limit=2)
        self.assertEqual([article.title for article in articles], ["Newer article", "Older article"])

    def test_is_html_document_detects_doctype_and_html_root(self) -> None:
        self.assertTrue(is_html_document("<!DOCTYPE html><html></html>"))
        self.assertTrue(is_html_document(" <html><body></body></html>"))
        self.assertFalse(is_html_document("<?xml version='1.0'?><feed></feed>"))


class AppleNewsroomClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_recent_articles_wraps_parse_error_as_runtime_error(self) -> None:
        client = AppleNewsroomClient(timeout_seconds=10)
        client._fetch_text = AsyncMock(return_value="<feed>")

        with self.assertRaisesRegex(RuntimeError, "feed parse error"):
            await client.fetch_recent_articles(
                feed_url="https://www.apple.com/jp/newsroom/rss-feed.rss",
                limit=5,
            )

    async def test_fetch_recent_articles_rejects_html_payload(self) -> None:
        client = AppleNewsroomClient(timeout_seconds=10)
        client._fetch_text = AsyncMock(
            return_value="<!DOCTYPE html><html><body>temporary upstream error</body></html>"
        )

        with self.assertRaisesRegex(RuntimeError, "unexpected HTML payload"):
            await client.fetch_recent_articles(
                feed_url="https://www.apple.com/jp/newsroom/rss-feed.rss",
                limit=5,
            )


class AppleNewsroomFeedStateTests(unittest.TestCase):
    def test_state_store_trims_notified_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "apple_newsroom_state.json"
            store = JsonStateStore(state_path, max_notified_ids=2)
            store.add_notified("a")
            store.add_notified("b")
            store.add_notified("c")
            self.assertEqual(store.state["notified_ids"], ["b", "c"])

    def test_state_store_moves_corrupt_json_to_timestamped_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "apple_newsroom_state.json"
            state_path.write_text("{broken", encoding="utf-8")

            store = JsonStateStore(state_path, max_notified_ids=2)

            self.assertEqual(store.state["notified_ids"], [])
            backups = sorted(Path(tmp_dir).glob("apple_newsroom_state.json.broken.*"))
            self.assertEqual(len(backups), 1)
