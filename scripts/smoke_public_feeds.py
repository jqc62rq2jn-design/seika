from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apple_newsroom_feed import APPLE_NEWSROOM_DEFAULT_FEED_URL, AppleNewsroomClient
from cover_feed import COVER_DEFAULT_FEED_URL, CoverClient
from coveredge_feed import COVEREDGE_DEFAULT_FEED_URL, CoveredgeClient
from openai_release_feed import OPENAI_RELEASE_DEFAULT_FEED_URL, OpenAIReleaseClient
from white_house_feed import WHITE_HOUSE_DEFAULT_FEED_URL, WhiteHouseClient
from youtube_feed import YouTubeClient


YOUTUBE_HANDLE = "https://www.youtube.com/@OpenAI"


@dataclass(frozen=True)
class SmokeResult:
    name: str
    count: int
    first_id: str


async def main() -> None:
    results = await asyncio.gather(
        _smoke_cover(),
        _smoke_coveredge(),
        _smoke_apple_newsroom(),
        _smoke_white_house(),
        _smoke_openai_release(),
        _smoke_youtube(),
    )
    for result in results:
        print(f"{result.name}: count={result.count} first={result.first_id}")


async def _smoke_cover() -> SmokeResult:
    client = CoverClient(timeout_seconds=15)
    articles = await client.fetch_recent_articles(feed_url=COVER_DEFAULT_FEED_URL, limit=3)
    return SmokeResult("cover_feed", len(articles), articles[0].article_id)


async def _smoke_coveredge() -> SmokeResult:
    client = CoveredgeClient(timeout_seconds=15)
    articles = await client.fetch_recent_articles(feed_url=COVEREDGE_DEFAULT_FEED_URL, limit=3)
    return SmokeResult("coveredge_feed", len(articles), articles[0].article_id)


async def _smoke_apple_newsroom() -> SmokeResult:
    client = AppleNewsroomClient(timeout_seconds=15)
    articles = await client.fetch_recent_articles(feed_url=APPLE_NEWSROOM_DEFAULT_FEED_URL, limit=3)
    return SmokeResult("apple_newsroom_feed", len(articles), articles[0].article_id)


async def _smoke_white_house() -> SmokeResult:
    client = WhiteHouseClient(timeout_seconds=15, challenge_cooldown_seconds=31)
    articles = await client.fetch_recent_articles(feed_url=WHITE_HOUSE_DEFAULT_FEED_URL, limit=3)
    return SmokeResult("white_house_feed", len(articles), articles[0].article_id)


async def _smoke_openai_release() -> SmokeResult:
    client = OpenAIReleaseClient(timeout_seconds=15, challenge_cooldown_seconds=31)
    entries = await client.fetch_recent_entries(feed_url=OPENAI_RELEASE_DEFAULT_FEED_URL, limit=3)
    return SmokeResult("openai_release_feed", len(entries), entries[0].entry_id)


async def _smoke_youtube() -> SmokeResult:
    client = YouTubeClient(timeout_seconds=15)
    channel_id = await client.resolve_channel_id(YOUTUBE_HANDLE)
    videos = await client.fetch_recent_videos(channel_id=channel_id, limit=3)
    return SmokeResult("youtube_feed", len(videos), videos[0].video_id)


if __name__ == "__main__":
    asyncio.run(main())
