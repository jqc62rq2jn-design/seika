from __future__ import annotations

import unittest
from pathlib import Path

from apple_newsroom_feed import parse_feed_articles as parse_apple_newsroom_articles
from cover_feed import parse_feed_articles as parse_cover_articles
from openai_release_feed import parse_sitemap_entries
from white_house_feed import parse_feed_articles as parse_white_house_articles
from youtube_feed import parse_feed_videos


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "public_feeds"


def _read_fixture(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


class PublicFeedFixtureTests(unittest.TestCase):
    def test_cover_fixture_matches_live_contract(self) -> None:
        articles = parse_cover_articles(_read_fixture("cover_news_20260311.html"), limit=2)

        self.assertEqual(
            [article.article_id for article in articles],
            ["c2026030901", "20260307-01"],
        )
        self.assertEqual(articles[0].category, "コーポレート")
        self.assertIn("『hololive OFFICIAL CARD GAME』公式配信", articles[0].summary)

    def test_apple_newsroom_fixture_matches_live_contract(self) -> None:
        articles = parse_apple_newsroom_articles(
            _read_fixture("apple_newsroom_20260311.xml"),
            limit=2,
        )

        self.assertEqual(
            [article.article_id for article in articles],
            [
                "https://www.apple.com/jp/newsroom/2026/03/say-hello-to-macbook-neo/",
                "https://www.apple.com/jp/newsroom/2026/03/apple-introduces-the-new-macbook-air-with-m5/",
            ],
        )
        self.assertEqual(articles[0].category, "プレスリリース")
        self.assertIn("MacBook Neo", articles[0].title)

    def test_white_house_fixture_matches_live_contract(self) -> None:
        articles = parse_white_house_articles(
            _read_fixture("white_house_news_20260311.xml"),
            limit=2,
        )

        self.assertEqual(
            [article.article_id for article in articles],
            [
                "https://www.whitehouse.gov/?p=37951",
                "https://www.whitehouse.gov/?p=37938",
            ],
        )
        self.assertEqual(articles[0].category, "Briefings & Statements")
        self.assertIn("Harriet Tubman", articles[0].summary)

    def test_openai_release_fixture_matches_live_contract(self) -> None:
        entries = parse_sitemap_entries(_read_fixture("openai_release_20260311.xml"), limit=3)

        self.assertEqual(
            [entry.url for entry in entries],
            [
                "https://openai.com/index/introducing-o3-and-o4-mini/",
                "https://openai.com/index/sharing-the-latest-model-spec/",
                "https://openai.com/index/deliberative-alignment/",
            ],
        )

    def test_youtube_fixture_matches_live_contract(self) -> None:
        videos = parse_feed_videos(
            _read_fixture("youtube_openai_20260311.xml"),
            channel_id="UCXZCJLdBC09xxGZ6gcdrc6A",
            limit=3,
        )

        self.assertEqual(
            [video.video_id for video in videos],
            ["rhsSqr0jdFw", "8hNcRChDrNk", "qSHMlduU6Lw"],
        )
        self.assertEqual(videos[0].channel_title, "OpenAI")


if __name__ == "__main__":
    unittest.main()
