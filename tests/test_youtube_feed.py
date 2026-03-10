from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from youtube_feed import (
    JsonStateStore,
    YouTubeClient,
    extract_channel_id_from_html,
    is_html_document,
    is_stream_target_source,
    parse_feed_videos,
    parse_video_stage_from_watch_html,
    parse_target_channels,
)


class YouTubeFeedParsingTests(unittest.TestCase):
    def test_parse_target_channels_normalizes_inputs(self) -> None:
        raw = " @TodorokiHajime , UC1234567890123456789012 , https://www.youtube.com/@TodorokiHajime/streams "
        channels = parse_target_channels(raw)
        self.assertEqual(
            channels,
            [
                "https://www.youtube.com/@TodorokiHajime",
                "UC1234567890123456789012",
                "https://www.youtube.com/@TodorokiHajime/streams",
            ],
        )

    def test_extract_channel_id_from_html_prefers_canonical(self) -> None:
        html = """
        <html>
          <head>
            <link rel="canonical" href="https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv">
            <meta itemprop="channelId" content="UCzzzzzzzzzzzzzzzzzzzzzz">
          </head>
        </html>
        """
        channel_id = extract_channel_id_from_html(html)
        self.assertEqual(channel_id, "UCabcdefghijklmnopqrstuv")

    def test_parse_feed_videos_sorts_and_limits(self) -> None:
        xml_text = """
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">
          <entry>
            <yt:videoId>old123</yt:videoId>
            <title>older</title>
            <link rel="alternate" href="https://www.youtube.com/watch?v=old123" />
            <published>2025-01-01T00:00:00+00:00</published>
            <author><name>channel-a</name></author>
          </entry>
          <entry>
            <yt:videoId>new456</yt:videoId>
            <title>newer</title>
            <link rel="alternate" href="https://www.youtube.com/watch?v=new456" />
            <published>2025-01-02T00:00:00+00:00</published>
            <author><name>channel-a</name></author>
          </entry>
        </feed>
        """
        videos = parse_feed_videos(
            xml_text,
            channel_id="UCabcdefghijklmnopqrstuv",
            limit=1,
        )
        self.assertEqual(len(videos), 1)
        self.assertEqual(videos[0].video_id, "new456")
        self.assertEqual(videos[0].url, "https://www.youtube.com/watch?v=new456")

    def test_parse_feed_videos_treats_invalid_published_as_oldest(self) -> None:
        xml_text = """
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">
          <entry>
            <yt:videoId>old123</yt:videoId>
            <title>older</title>
            <published>invalid-date</published>
          </entry>
          <entry>
            <yt:videoId>new456</yt:videoId>
            <title>newer</title>
            <published>2025-01-02T00:00:00+00:00</published>
          </entry>
        </feed>
        """
        videos = parse_feed_videos(xml_text, channel_id="UCabcdefghijklmnopqrstuv", limit=2)
        self.assertEqual([video.video_id for video in videos], ["new456", "old123"])

    def test_is_stream_target_source_detects_streams_path(self) -> None:
        self.assertTrue(is_stream_target_source("https://www.youtube.com/@TodorokiHajime/streams"))
        self.assertTrue(is_stream_target_source("https://www.youtube.com/channel/UCx/live"))
        self.assertFalse(is_stream_target_source("https://www.youtube.com/@TodorokiHajime"))

    def test_parse_video_stage_from_watch_html(self) -> None:
        def render_player_response(payload: str) -> str:
            return f"<html><script>var ytInitialPlayerResponse = {payload};</script></html>"

        upcoming_html = render_player_response(
            """
            {
              "videoDetails": {"isLiveContent": true, "isUpcoming": true},
              "microformat": {
                "playerMicroformatRenderer": {
                  "liveBroadcastDetails": {"isLiveNow": false, "startTimestamp": "2026-02-28T10:00:00+00:00"}
                }
              },
              "playabilityStatus": {"status": "LIVE_STREAM_OFFLINE"}
            }
            """
        )
        archived_html = render_player_response(
            """
            {
              "videoDetails": {"isLiveContent": true},
              "microformat": {
                "playerMicroformatRenderer": {
                  "liveBroadcastDetails": {
                    "isLiveNow": false,
                    "startTimestamp": "2026-02-28T10:00:00+00:00",
                    "endTimestamp": "2026-02-28T12:00:00+00:00"
                  }
                }
              },
              "playabilityStatus": {"status": "OK"}
            }
            """
        )
        live_html = render_player_response(
            """
            {
              "videoDetails": {"isLiveContent": true},
              "microformat": {
                "playerMicroformatRenderer": {
                  "liveBroadcastDetails": {"isLiveNow": true}
                }
              },
              "playabilityStatus": {"status": "OK"}
            }
            """
        )
        regular_html = render_player_response(
            """
            {
              "videoDetails": {"isLiveContent": false},
              "playabilityStatus": {"status": "OK"}
            }
            """
        )
        archived_without_live_flag_html = render_player_response(
            """
            {
              "videoDetails": {"isLiveContent": false},
              "microformat": {
                "playerMicroformatRenderer": {
                  "publishDate": {"simpleText": "4 時間前にライブ配信"}
                }
              },
              "playabilityStatus": {"status": "OK"}
            }
            """
        )

        self.assertEqual(parse_video_stage_from_watch_html(upcoming_html), "upcoming")
        self.assertEqual(parse_video_stage_from_watch_html(archived_html), "archived")
        self.assertEqual(parse_video_stage_from_watch_html(live_html), "live")
        self.assertEqual(parse_video_stage_from_watch_html(regular_html), "regular")
        self.assertEqual(
            parse_video_stage_from_watch_html(archived_without_live_flag_html),
            "archived",
        )

    def test_parse_video_stage_from_watch_html_detects_archived_from_html_fallback(self) -> None:
        html = """
        <html>
          <script>
            var ytInitialPlayerResponse = {
              "videoDetails": {"isLiveContent": false},
              "playabilityStatus": {"status": "OK"}
            };
          </script>
          <script>
            var ytInitialData = {
              "dateText": {"simpleText": "4 時間前にライブ配信"}
            };
          </script>
        </html>
        """
        self.assertEqual(parse_video_stage_from_watch_html(html), "archived")

    def test_is_html_document_detects_doctype_and_html_root(self) -> None:
        self.assertTrue(is_html_document("<!DOCTYPE html><html></html>"))
        self.assertTrue(is_html_document("  <html lang='en'></html>"))
        self.assertFalse(is_html_document("<?xml version='1.0'?><feed></feed>"))


class YouTubeClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_recent_videos_wraps_parse_error_as_runtime_error(self) -> None:
        client = YouTubeClient(timeout_seconds=10)
        client._fetch_text = AsyncMock(return_value="<feed>")

        with self.assertRaisesRegex(RuntimeError, "feed parse error"):
            await client.fetch_recent_videos(
                channel_id="UCabcdefghijklmnopqrstuv",
                limit=5,
            )

    async def test_fetch_recent_videos_rejects_html_payload(self) -> None:
        client = YouTubeClient(timeout_seconds=10)
        client._fetch_text = AsyncMock(
            return_value="<!DOCTYPE html><html><body>temporary upstream error</body></html>"
        )

        with self.assertRaisesRegex(RuntimeError, "unexpected HTML payload"):
            await client.fetch_recent_videos(
                channel_id="UCabcdefghijklmnopqrstuv",
                limit=5,
            )


class YouTubeFeedStateTests(unittest.TestCase):
    def test_state_store_trims_notified_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            store = JsonStateStore(state_path, max_notified_ids=2)
            store.add_notified("UCabcdefghijklmnopqrstuv", "a")
            store.add_notified("UCabcdefghijklmnopqrstuv", "b")
            store.add_notified("UCabcdefghijklmnopqrstuv", "c")
            channel = store.ensure_channel("UCabcdefghijklmnopqrstuv")
            self.assertEqual(channel["notified_ids"], ["b", "c"])

    def test_state_store_moves_corrupt_json_to_timestamped_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            state_path.write_text("{broken", encoding="utf-8")

            store = JsonStateStore(state_path, max_notified_ids=2)

            channel = store.ensure_channel("UCabcdefghijklmnopqrstuv")
            self.assertEqual(channel["notified_ids"], [])
            backups = sorted(Path(tmp_dir).glob("youtube_state.json.broken.*"))
            self.assertEqual(len(backups), 1)
