from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cover_feed import JsonStateStore, parse_feed_articles


class CoverFeedParsingTests(unittest.TestCase):
    def test_parse_feed_articles_sorts_and_limits(self) -> None:
        html_text = """
        <html><body>
          <script id="__NEXT_DATA__" type="application/json">
            {
              "props": {
                "pageProps": {
                  "fallback": {
                    "@\\"news\\",\\"index\\",1,": {
                      "contents": [
                        {
                          "id": "c2026030101",
                          "title": "Older article",
                          "releasedAt": "2026-03-01T10:00:00.000Z",
                          "category": [{"categoryname": "お知らせ"}],
                          "thumbnail": {"url": "https://example.com/older.webp"},
                          "mainContents": [{"fieldId": "mainText", "maintext": "<p>Older summary</p>"}]
                        },
                        {
                          "id": "c2026030201",
                          "title": "Newer article",
                          "releasedAt": "2026-03-02T10:00:00.000Z",
                          "category": [{"categoryname": "コーポレート"}, {"categoryname": "プレスリリース"}],
                          "thumbnail": {"url": "https://example.com/newer.webp"},
                          "mainContents": [{"fieldId": "mainText", "maintext": "<p>Newer <strong>summary</strong></p>"}]
                        }
                      ]
                    }
                  }
                }
              }
            }
          </script>
        </body></html>
        """

        articles = parse_feed_articles(html_text, limit=1)
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].article_id, "c2026030201")
        self.assertEqual(articles[0].title, "Newer article")
        self.assertEqual(articles[0].category, "コーポレート / プレスリリース")
        self.assertEqual(articles[0].summary, "Newer summary")
        self.assertEqual(
            articles[0].url,
            "https://cover-corp.com/news/detail/c2026030201",
        )
        self.assertEqual(articles[0].image_url, "https://example.com/newer.webp")

    def test_parse_feed_articles_treats_invalid_released_at_as_oldest(self) -> None:
        html_text = """
        <html><body>
          <script id="__NEXT_DATA__" type="application/json">
            {
              "props": {
                "pageProps": {
                  "fallback": {
                    "@\\"news\\",\\"index\\",1,": {
                      "contents": [
                        {
                          "id": "older",
                          "title": "Older article",
                          "releasedAt": "invalid-date",
                          "mainContents": [{"fieldId": "mainText", "maintext": "<p>Older summary</p>"}]
                        },
                        {
                          "id": "newer",
                          "title": "Newer article",
                          "releasedAt": "2026-03-02T10:00:00.000Z",
                          "mainContents": [{"fieldId": "mainText", "maintext": "<p>Newer summary</p>"}]
                        }
                      ]
                    }
                  }
                }
              }
            }
          </script>
        </body></html>
        """

        articles = parse_feed_articles(html_text, limit=2)
        self.assertEqual([article.title for article in articles], ["Newer article", "Older article"])


class CoverFeedStateTests(unittest.TestCase):
    def test_state_store_trims_notified_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "cover_feed_state.json"
            store = JsonStateStore(state_path, max_notified_ids=2)
            store.add_notified("a")
            store.add_notified("b")
            store.add_notified("c")
            self.assertEqual(store.state["notified_ids"], ["b", "c"])

    def test_state_store_moves_corrupt_json_to_timestamped_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "cover_feed_state.json"
            state_path.write_text("{broken", encoding="utf-8")

            store = JsonStateStore(state_path, max_notified_ids=2)

            self.assertEqual(store.state["notified_ids"], [])
            backups = sorted(Path(tmp_dir).glob("cover_feed_state.json.broken.*"))
            self.assertEqual(len(backups), 1)
