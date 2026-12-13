from __future__ import annotations

import datetime as dt
import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib import error, parse

from features.link_translation_feature import LinkTranslationFeature
from link_translation import translate_message_text
from message_pipeline import MessagePipeline
from seika_state import create_runtime_state
from tests.test_support import make_config

# Synthetic API response using public identifiers from the provider's example.
APPLE_ID = "1559885421"
SPOTIFY_ID = "4cOdK2wGLETKBW3PvgPWqT"
APPLE_URL = f"https://music.apple.com/song/{APPLE_ID}"
SPOTIFY_URL = f"https://open.spotify.com/track/{SPOTIFY_ID}"
APPLE_ALBUM = f"https://music.apple.com/jp/album/song/111?i={APPLE_ID}&at=tracking"


def response(payload, status=200):
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    body = io.BytesIO(data)
    body.status = status
    return body


def match(*, source="apple_music", item_id=APPLE_ID, dest="spotify", value=SPOTIFY_URL, kind="track"):
    return {"success": True, "data": {
        "type": kind,
        "from": {"platform": source, "id": item_id},
        "to": {"platform": dest, "value": value},
        "item": None,
    }}


class MusicLinkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        config = make_config()
        self.state = create_runtime_state(config)
        self.channel = SimpleNamespace(id=456, send=AsyncMock())
        self.join = AsyncMock()
        self.pipeline = MessagePipeline(
            config=config, state=self.state, join_feature=self.join, starter_feature=AsyncMock(),
            x_link_translation_feature=AsyncMock(), link_translation_feature=LinkTranslationFeature(state=self.state),
        )
        self.sentinel = "fixture-only-value"
        env = patch.dict(os.environ, {"SEIKA_MUSICLINK_API_KEY": self.sentinel})
        env.start()
        self.addCleanup(env.stop)

    async def post(self, text=APPLE_ALBUM):
        await self.pipeline.handle_message(SimpleNamespace(
            author=SimpleNamespace(bot=False, id=1, display_name="listener"),
            guild=SimpleNamespace(id=123), channel=self.channel,
            content=text, created_at=dt.datetime.now(dt.timezone.utc),
        ))

    async def test_converts_both_ways_via_pipeline_with_minimal_query(self) -> None:
        cases = [
            (APPLE_ALBUM, APPLE_URL, "spotify", match(value=SPOTIFY_URL+"?si=tracking"), SPOTIFY_URL),
            ("https://open.spotify.com/intl-ja/track/"+SPOTIFY_ID+"?si=tracking",
             SPOTIFY_URL, "apple_music",
             match(source="spotify", item_id=SPOTIFY_ID, dest="apple_music", value=APPLE_ALBUM), APPLE_URL),
        ]
        for original, canonical, target, answer, expected in cases:
            with self.subTest(target=target), patch("musiclink.safe_urlopen", return_value=response(answer)) as opened:
                self.channel.send.reset_mock()
                await self.post(f"聴いてみて <{original}>")
                opened.assert_called_once()
                req = opened.call_args.args[0]
                self.assertEqual(parse.parse_qs(parse.urlsplit(req.full_url).query),
                                 {"q": [canonical], "to": [target]})
                self.assertEqual(req.full_url.split("?")[0], "https://api.musiclink.one/v2/convert")
                self.assertEqual(req.get_header("Authorization"), "Bearer " + self.sentinel)
                self.assertEqual(opened.call_args.kwargs,
                                 {"max_redirects": 0, "timeout": 30.0, "allowed_hosts": {"api.musiclink.one"}})
                self.channel.send.assert_awaited_once()
                sent = self.channel.send.await_args
                self.assertEqual(sent.args[0], f"{expected}\nMusicLink API で変換 <https://musiclink.one>")
                self.assertFalse(sent.kwargs["allowed_mentions"].everyone)
                self.join.handle_message.assert_not_awaited()

    async def test_mismatches_and_protocol_errors_never_send_or_leak(self) -> None:
        cases = [
            response(match(source="spotify")), response(match(item_id="100")), response(match(kind="album")),
            response(match(dest="apple_music")), response(match(value=APPLE_URL)), response(match(value=None)),
            response(match(value=SPOTIFY_URL+"/extra")), response(match(value="https://example.org/track/"+SPOTIFY_ID)),
            response({"success": False, "error": self.sentinel}), response(None), response(b"not json"),
            response(b"x" * (512 * 1024 + 1)), response(match(), status=429), response(match(), status=404),
            error.HTTPError("https://api.musiclink.one", 429, self.sentinel, {}, None),
            TimeoutError(self.sentinel), RuntimeError(self.sentinel),
        ]
        with patch("link_translation._fetch_song_link_json") as fallback, self.assertLogs(
            "features.link_translation_feature", level="INFO"
        ) as logged:
            for result in cases:
                with patch("musiclink.safe_urlopen", side_effect=[result]) as opened:
                    await self.post()
                    opened.assert_called_once()
            fallback.assert_not_called()
        self.channel.send.assert_not_awaited()
        self.join.handle_message.assert_not_awaited()
        self.assertNotIn(456, self.state.last_bot_activity_at)
        logs = "\n".join(logged.output)
        self.assertIn("rate_limited", logs)
        self.assertIn("network_timeout", logs)
        self.assertNotIn(self.sentinel, logs)
        self.assertNotIn(APPLE_ALBUM, logs)

    async def test_skips_ambiguous_album_track_and_multiple_links(self) -> None:
        with patch("musiclink.safe_urlopen") as opened:
            for text in (APPLE_ALBUM + "&i=22", APPLE_URL + " " + SPOTIFY_URL,
                         APPLE_URL + "?i=33", "https://music.apple.com/jp/album/foo/123"):
                await self.post(text)
            opened.assert_not_called()
        self.channel.send.assert_not_awaited()

    async def test_no_key_keeps_legacy_route_but_respects_rate_limit(self) -> None:
        with patch.dict(os.environ, {"SEIKA_MUSICLINK_API_KEY": "", "MUSICLINK_API_KEY": "unrelated"}), patch(
            "link_translation._fetch_song_link_json", new=AsyncMock(return_value=(429, None))
        ) as old, patch("musiclink.safe_urlopen") as new:
            result = await translate_message_text(f"https://[ {APPLE_ALBUM}")
            self.assertEqual(result.status, "rate_limited")
            old.assert_awaited_once()
            new.assert_not_called()
