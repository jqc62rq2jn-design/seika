from __future__ import annotations

import unittest
from unittest.mock import ANY, AsyncMock, patch

import link_translation


APPLE_SONG_URL = "https://music.apple.com/us/album/sample-track/123456789?i=987654321"
APPLE_JP_SONG_URL = "https://music.apple.com/jp/album/sample-track/123456789?i=987654321"
APPLE_SONG_PATH_URL = "https://music.apple.com/us/song/sample-track/987654321"
APPLE_ALBUM_URL = "https://music.apple.com/us/album/sample-track/123456789"
SPOTIFY_TRACK_URL = "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
SPOTIFY_INTL_TRACK_URL = "https://open.spotify.com/intl-jp/track/4uLU6hMCjMI75M1A2tKUQC"
SPOTIFY_ALBUM_URL = "https://open.spotify.com/album/2WT1pbYjLJciAR26yMebkH"


class ExtractAppleMusicUrlsTests(unittest.TestCase):
    def test_extract_urls_with_trailing_punctuation_and_dedup(self) -> None:
        text = (
            f"listen {APPLE_SONG_URL}。 and again {APPLE_SONG_URL} "
            "plus https://example.com/a?b=1 and "
            f"{APPLE_SONG_PATH_URL}!"
        )

        urls = link_translation.extract_apple_music_urls(text)

        self.assertEqual(urls, [APPLE_SONG_URL, APPLE_SONG_PATH_URL])


class ExtractSpotifyUrlsTests(unittest.TestCase):
    def test_extract_urls_with_trailing_punctuation_and_dedup(self) -> None:
        text = (
            f"listen {SPOTIFY_TRACK_URL}! and again {SPOTIFY_TRACK_URL} "
            "plus https://example.com/a?b=1 and "
            f"{SPOTIFY_INTL_TRACK_URL}。"
        )

        urls = link_translation.extract_spotify_urls(text)

        self.assertEqual(urls, [SPOTIFY_TRACK_URL, SPOTIFY_INTL_TRACK_URL])


class TranslateMessageTextTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_supported_link(self) -> None:
        result = await link_translation.translate_message_text("hello world")

        self.assertEqual(result.status, "no_supported_link")
        self.assertEqual(result.apple_url_count, 0)
        self.assertIsNone(result.apple_url)
        self.assertIsNone(result.spotify_url)

    async def test_multiple_apple_links_returns_no_reaction_status(self) -> None:
        text = f"{APPLE_SONG_URL} and {APPLE_SONG_PATH_URL}"
        with patch(
            "link_translation.translate_apple_url",
            new=AsyncMock(),
        ) as mock_translate_apple_url:
            result = await link_translation.translate_message_text(text)

        mock_translate_apple_url.assert_not_called()
        self.assertEqual(result.status, "multiple_supported_links")
        self.assertEqual(result.apple_url_count, 2)
        self.assertIsNone(result.spotify_url)

    async def test_spotify_link_calls_translate_spotify_url(self) -> None:
        translated = link_translation.LinkTranslationResult(
            status="converted",
            supported_url_count=1,
            source_url=SPOTIFY_TRACK_URL,
            spotify_url=None,
            apple_music_url=APPLE_SONG_URL,
            error_detail=None,
        )
        with patch(
            "link_translation.translate_spotify_url",
            new=AsyncMock(return_value=translated),
        ) as mock_translate_spotify_url:
            result = await link_translation.translate_message_text(SPOTIFY_TRACK_URL)

        mock_translate_spotify_url.assert_awaited_once_with(
            SPOTIFY_TRACK_URL,
            timeout_seconds=6.0,
        )
        self.assertEqual(result.status, "converted")
        self.assertEqual(result.apple_music_url, APPLE_SONG_URL)

    async def test_mixed_links_returns_multiple_status(self) -> None:
        text = f"{APPLE_SONG_URL} and {SPOTIFY_TRACK_URL}"
        with patch("link_translation.translate_apple_url", new=AsyncMock()) as mock_apple:
            with patch("link_translation.translate_spotify_url", new=AsyncMock()) as mock_spotify:
                result = await link_translation.translate_message_text(text)

        mock_apple.assert_not_called()
        mock_spotify.assert_not_called()
        self.assertEqual(result.status, "multiple_supported_links")
        self.assertEqual(result.apple_url_count, 2)

    async def test_unsupported_single_link(self) -> None:
        result = await link_translation.translate_message_text(APPLE_ALBUM_URL)

        self.assertEqual(result.status, "unsupported_apple_link")
        self.assertEqual(result.apple_url_count, 1)
        self.assertEqual(result.apple_url, APPLE_ALBUM_URL)
        self.assertIsNone(result.spotify_url)


class _FakeSongLinkResponse:
    def __init__(self, *, body: bytes, content_length: int | None = None) -> None:
        self.status = 200
        self._body = body
        self.read_called = False
        self.read_size: int | None = None
        self.headers = self
        self._content_length = content_length

    def __enter__(self) -> "_FakeSongLinkResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def get(self, name: str, default: object = None) -> object:
        if name.lower() == "content-length" and self._content_length is not None:
            return str(self._content_length)
        return default

    def read(self, size: int = -1) -> bytes:
        self.read_called = True
        self.read_size = size
        return self._body


class FetchSongLinkJsonSyncTests(unittest.TestCase):
    def test_declared_oversized_response_is_rejected_before_read(self) -> None:
        response = _FakeSongLinkResponse(
            body=b'{"linksByPlatform": {}}',
            content_length=link_translation.MAX_SONG_LINK_RESPONSE_BYTES + 1,
        )

        with patch("link_translation.request.urlopen", return_value=response):
            with self.assertRaises(link_translation.SongLinkInvalidResponseError):
                link_translation._fetch_song_link_json_sync(
                    APPLE_SONG_URL,
                    timeout_seconds=1.0,
                    user_country=None,
                )

        self.assertFalse(response.read_called)

    def test_oversized_response_without_content_length_is_rejected_after_bounded_read(self) -> None:
        response = _FakeSongLinkResponse(
            body=b"x" * (link_translation.MAX_SONG_LINK_RESPONSE_BYTES + 1),
        )

        with patch("link_translation.request.urlopen", return_value=response):
            with self.assertRaises(link_translation.SongLinkInvalidResponseError):
                link_translation._fetch_song_link_json_sync(
                    APPLE_SONG_URL,
                    timeout_seconds=1.0,
                    user_country=None,
                )

        self.assertTrue(response.read_called)
        self.assertEqual(response.read_size, link_translation.MAX_SONG_LINK_RESPONSE_BYTES + 1)


class ExtractPlatformUrlTests(unittest.TestCase):
    def test_accepts_only_canonical_platform_urls(self) -> None:
        cases = (
            ("spotify", "https://open.spotify.com/track/abc123"),
            ("spotify", SPOTIFY_INTL_TRACK_URL),
            ("appleMusic", APPLE_SONG_URL),
            ("appleMusic", APPLE_SONG_PATH_URL),
            ("youtubeMusic", "https://music.youtube.com/watch?v=abc123"),
        )

        for platform_name, url in cases:
            with self.subTest(platform=platform_name, url=url):
                extracted, error = link_translation._extract_platform_url(
                    {platform_name: {"url": url}},
                    platform_name,
                )

                self.assertEqual(extracted, url)
                self.assertIsNone(error)

    def test_rejects_ambiguous_or_untrusted_platform_urls(self) -> None:
        cases = (
            ("spotify", "http://open.spotify.com/track/abc123"),
            ("spotify", "https://attacker.example/track/abc123"),
            ("spotify", "https://open.spotify.com.attacker.example/track/abc123"),
            ("spotify", "https://attacker.example@open.spotify.com/track/abc123"),
            ("spotify", "https://open.spotify.com@attacker.example/track/abc123"),
            ("spotify", "https://open.spotify.com./track/abc123"),
            ("spotify", "https://open.spotify.com:443/track/abc123"),
            ("spotify", "https://xn--spotify-9za.example/track/abc123"),
            ("spotify", "https://open.spotify.com/%2F%2Fattacker.example"),
            ("spotify", "https://open.spotify.com/redirect?url=https://attacker.example"),
            ("spotify", "https://open.spotify.com\\@attacker.example/track/abc123"),
            ("spotify", APPLE_SONG_URL),
            ("appleMusic", "https://music.apple.com.evil.example/us/song/x/123"),
            ("appleMusic", "https://music.apple.com/us/album/not-a-song/123"),
            (
                "youtubeMusic",
                "https://music.youtube.com/watch?v=abc123&continue=https://attacker.example",
            ),
            ("youtubeMusic", "https://music.youtube.com/redirect?v=abc123"),
        )

        for platform_name, url in cases:
            with self.subTest(platform=platform_name, url=url):
                extracted, error = link_translation._extract_platform_url(
                    {platform_name: {"url": url}},
                    platform_name,
                )

                self.assertIsNone(extracted)
                self.assertIsNotNone(error)


class TranslateAppleUrlTests(unittest.IsolatedAsyncioTestCase):
    async def test_country_fallback_when_primary_spotify_missing(self) -> None:
        first_payload = {
            "linksByPlatform": {
                "appleMusic": {"url": APPLE_JP_SONG_URL},
            }
        }
        second_payload = {
            "linksByPlatform": {
                "spotify": {"url": "https://open.spotify.com/track/fallback123"},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(side_effect=[(200, first_payload), (200, second_payload)]),
        ) as mock_fetch:
            result = await link_translation.translate_apple_url(APPLE_JP_SONG_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(result.spotify_url, "https://open.spotify.com/track/fallback123")
        self.assertEqual(mock_fetch.await_count, 2)
        self.assertIsNone(mock_fetch.await_args_list[0].kwargs.get("user_country"))
        self.assertEqual(mock_fetch.await_args_list[1].kwargs.get("user_country"), "JP")

    async def test_converted_success(self) -> None:
        payload = {
            "linksByPlatform": {
                "spotify": {"url": "https://open.spotify.com/track/abc123"},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(200, payload)),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(result.spotify_url, "https://open.spotify.com/track/abc123")
        self.assertEqual(result.apple_url, APPLE_SONG_URL)

    async def test_untrusted_platform_url_is_an_invalid_response(self) -> None:
        payload = {
            "linksByPlatform": {
                "spotify": {"url": "https://attacker.example/phishing"},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(200, payload)),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "invalid_response")
        self.assertIsNone(result.spotify_url)

    async def test_converted_with_youtube_music_when_spotify_missing_after_all_country_attempts(self) -> None:
        payload = {
            "linksByPlatform": {
                "youtubeMusic": {"url": "https://music.youtube.com/watch?v=abc123"},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(200, payload)),
        ) as mock_fetch:
            result = await link_translation.translate_apple_url(APPLE_JP_SONG_URL)

        self.assertEqual(result.status, "converted")
        self.assertIsNone(result.spotify_url)
        self.assertEqual(
            result.youtube_music_url,
            "https://music.youtube.com/watch?v=abc123",
        )
        self.assertEqual(mock_fetch.await_count, 3)
        self.assertEqual(
            [call.kwargs.get("user_country") for call in mock_fetch.await_args_list],
            [None, "JP", "US"],
        )

    async def test_prefers_spotify_across_country_fallback_before_youtube_music(self) -> None:
        youtube_music_only = {
            "linksByPlatform": {
                "youtubeMusic": {"url": "https://music.youtube.com/watch?v=abc123"},
            }
        }
        spotify_payload = {
            "linksByPlatform": {
                "spotify": {"url": "https://open.spotify.com/track/fromjp123"},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(side_effect=[(200, youtube_music_only), (200, spotify_payload)]),
        ) as mock_fetch:
            result = await link_translation.translate_apple_url(APPLE_JP_SONG_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(result.spotify_url, "https://open.spotify.com/track/fromjp123")
        self.assertIsNone(result.youtube_music_url)
        self.assertEqual(mock_fetch.await_count, 2)
        self.assertEqual(
            [call.kwargs.get("user_country") for call in mock_fetch.await_args_list],
            [None, "JP"],
        )

    async def test_converted_prefers_spotify_when_both_platforms_exist(self) -> None:
        payload = {
            "linksByPlatform": {
                "spotify": {"url": "https://open.spotify.com/track/abc123"},
                "youtubeMusic": {"url": "https://music.youtube.com/watch?v=abc123"},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(200, payload)),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(result.spotify_url, "https://open.spotify.com/track/abc123")
        self.assertIsNone(result.youtube_music_url)

    async def test_network_timeout_retries_once_and_recovers(self) -> None:
        payload = {
            "linksByPlatform": {
                "spotify": {"url": "https://open.spotify.com/track/recovered123"},
            }
        }
        with patch("link_translation.asyncio.sleep", new=AsyncMock()) as mock_sleep:
            with patch(
                "link_translation._fetch_song_link_json",
                new=AsyncMock(
                    side_effect=[
                        link_translation.SongLinkNetworkError(
                            "timeout",
                            "song.link request failed: timed out",
                        ),
                        (200, payload),
                    ]
                ),
            ) as mock_fetch:
                result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(result.spotify_url, "https://open.spotify.com/track/recovered123")
        self.assertEqual(mock_fetch.await_count, 2)
        self.assertIsNone(mock_fetch.await_args_list[0].kwargs.get("user_country"))
        self.assertIsNone(mock_fetch.await_args_list[1].kwargs.get("user_country"))
        mock_sleep.assert_awaited_once()

    async def test_spotify_not_found_when_spotify_entry_missing(self) -> None:
        payload = {
            "linksByPlatform": {
                "appleMusic": {"url": APPLE_SONG_URL},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(200, payload)),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "spotify_not_found")
        self.assertIsNone(result.spotify_url)

    async def test_rate_limited_on_http_429(self) -> None:
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(429, None)),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "rate_limited")
        self.assertIsNone(result.spotify_url)

    async def test_network_timeout_keeps_country_fallback_order_when_all_attempts_timeout(self) -> None:
        timeout_error = link_translation.SongLinkNetworkError(
            "timeout",
            "song.link request failed: timed out",
        )
        with patch("link_translation.asyncio.sleep", new=AsyncMock()) as mock_sleep:
            with patch(
                "link_translation._fetch_song_link_json",
                new=AsyncMock(side_effect=timeout_error),
            ) as mock_fetch:
                result = await link_translation.translate_apple_url(APPLE_JP_SONG_URL)

        self.assertEqual(result.status, "network_timeout")
        self.assertEqual(mock_fetch.await_count, 6)
        self.assertEqual(
            [call.kwargs.get("user_country") for call in mock_fetch.await_args_list],
            [None, None, "JP", "JP", "US", "US"],
        )
        self.assertEqual(mock_sleep.await_count, 3)

    async def test_http_server_error_on_http_503(self) -> None:
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(503, None)),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "http_server_error")
        self.assertIn("503", result.error_detail or "")

    async def test_http_client_error_on_http_404(self) -> None:
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(404, None)),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "http_client_error")
        self.assertIn("404", result.error_detail or "")

    async def test_non_timeout_status_does_not_retry_same_country(self) -> None:
        payload = {
            "linksByPlatform": {
                "spotify": {"url": "https://open.spotify.com/track/fallbackcountryorder"},
            }
        }
        with patch("link_translation.asyncio.sleep", new=AsyncMock()) as mock_sleep:
            with patch(
                "link_translation._fetch_song_link_json",
                new=AsyncMock(
                    side_effect=[
                        (503, None),
                        (503, None),
                        (200, payload),
                    ]
                ),
            ) as mock_fetch:
                result = await link_translation.translate_apple_url(APPLE_JP_SONG_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(
            [call.kwargs.get("user_country") for call in mock_fetch.await_args_list],
            [None, "JP", "US"],
        )
        mock_sleep.assert_not_awaited()

    async def test_non_retryable_status_does_not_try_country_fallback(self) -> None:
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(404, None)),
        ) as mock_fetch:
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "http_client_error")
        self.assertEqual(mock_fetch.await_count, 1)

    async def test_network_timeout_on_request_failure(self) -> None:
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(
                side_effect=link_translation.SongLinkNetworkError(
                    "timeout",
                    "song.link request failed: timed out",
                ),
            ),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "network_timeout")
        self.assertIsNotNone(result.error_detail)

    async def test_network_dns_error_on_dns_failure(self) -> None:
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(
                side_effect=link_translation.SongLinkNetworkError(
                    "dns_error",
                    "song.link request failed: [Errno 8] nodename nor servname provided",
                ),
            ),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "network_dns_error")
        self.assertIsNotNone(result.error_detail)

    async def test_invalid_response_on_missing_required_key(self) -> None:
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(200, {"entityUniqueId": "x"})),
        ):
            result = await link_translation.translate_apple_url(APPLE_SONG_URL)

        self.assertEqual(result.status, "invalid_response")
        self.assertIsNotNone(result.error_detail)


class TranslateSpotifyUrlTests(unittest.IsolatedAsyncioTestCase):
    async def test_unsupported_spotify_link(self) -> None:
        result = await link_translation.translate_spotify_url(SPOTIFY_ALBUM_URL)

        self.assertEqual(result.status, "unsupported_spotify_link")
        self.assertEqual(result.apple_url, SPOTIFY_ALBUM_URL)
        self.assertIsNone(result.apple_music_url)

    async def test_converted_success(self) -> None:
        payload = {
            "linksByPlatform": {
                "appleMusic": {"url": APPLE_SONG_URL},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(200, payload)),
        ):
            result = await link_translation.translate_spotify_url(SPOTIFY_TRACK_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(result.apple_music_url, APPLE_SONG_URL)
        self.assertEqual(result.apple_url, SPOTIFY_TRACK_URL)

    async def test_country_fallback_when_primary_apple_music_missing(self) -> None:
        first_payload = {
            "linksByPlatform": {
                "spotify": {"url": SPOTIFY_INTL_TRACK_URL},
            }
        }
        second_payload = {
            "linksByPlatform": {
                "appleMusic": {"url": APPLE_JP_SONG_URL},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(side_effect=[(200, first_payload), (200, second_payload)]),
        ) as mock_fetch:
            result = await link_translation.translate_spotify_url(SPOTIFY_INTL_TRACK_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(result.apple_music_url, APPLE_JP_SONG_URL)
        self.assertEqual(mock_fetch.await_count, 2)
        self.assertIsNone(mock_fetch.await_args_list[0].kwargs.get("user_country"))
        self.assertEqual(mock_fetch.await_args_list[1].kwargs.get("user_country"), "JP")

    async def test_apple_music_not_found(self) -> None:
        payload = {
            "linksByPlatform": {
                "spotify": {"url": SPOTIFY_TRACK_URL},
            }
        }
        with patch(
            "link_translation._fetch_song_link_json",
            new=AsyncMock(return_value=(200, payload)),
        ):
            result = await link_translation.translate_spotify_url(SPOTIFY_TRACK_URL)

        self.assertEqual(result.status, "apple_music_not_found")
        self.assertIsNone(result.apple_music_url)

    async def test_network_timeout_retries_once_and_recovers(self) -> None:
        payload = {
            "linksByPlatform": {
                "appleMusic": {"url": APPLE_SONG_URL},
            }
        }
        with patch("link_translation.asyncio.sleep", new=AsyncMock()) as mock_sleep:
            with patch(
                "link_translation._fetch_song_link_json",
                new=AsyncMock(
                    side_effect=[
                        link_translation.SongLinkNetworkError(
                            "timeout",
                            "song.link request failed: timed out",
                        ),
                        (200, payload),
                    ]
                ),
            ) as mock_fetch:
                result = await link_translation.translate_spotify_url(SPOTIFY_TRACK_URL)

        self.assertEqual(result.status, "converted")
        self.assertEqual(result.apple_music_url, APPLE_SONG_URL)
        self.assertEqual(mock_fetch.await_count, 2)
        self.assertIsNone(mock_fetch.await_args_list[0].kwargs.get("user_country"))
        self.assertIsNone(mock_fetch.await_args_list[1].kwargs.get("user_country"))
        mock_sleep.assert_awaited_once()


class SendTranslationMessageTests(unittest.IsolatedAsyncioTestCase):
    async def test_send_translation_message_posts_to_channel_send(self) -> None:
        channel = AsyncMock()
        result = link_translation.LinkTranslationResult(
            status="converted",
            supported_url_count=1,
            source_url=APPLE_SONG_URL,
            spotify_url="https://open.spotify.com/track/abc123",
            error_detail=None,
        )

        sent = await link_translation.send_translation_message(channel, result)

        self.assertTrue(sent)
        channel.send.assert_awaited_once_with(
            "https://open.spotify.com/track/abc123",
            allowed_mentions=ANY,
        )
        allowed_mentions = channel.send.await_args.kwargs["allowed_mentions"]
        self.assertFalse(allowed_mentions.everyone)
        self.assertFalse(allowed_mentions.users)
        self.assertFalse(allowed_mentions.roles)
        self.assertFalse(allowed_mentions.replied_user)
        channel.reply.assert_not_called()

    async def test_send_translation_message_does_not_send_for_non_converted(self) -> None:
        channel = AsyncMock()
        result = link_translation.LinkTranslationResult(
            status="multiple_supported_links",
            supported_url_count=2,
            source_url=None,
            spotify_url=None,
            error_detail=None,
        )

        sent = await link_translation.send_translation_message(channel, result)

        self.assertFalse(sent)
        channel.send.assert_not_called()
        channel.reply.assert_not_called()

    async def test_send_translation_message_uses_youtube_music_when_spotify_missing(self) -> None:
        channel = AsyncMock()
        result = link_translation.LinkTranslationResult(
            status="converted",
            supported_url_count=1,
            source_url=APPLE_SONG_URL,
            spotify_url=None,
            error_detail=None,
            youtube_music_url="https://music.youtube.com/watch?v=abc123",
        )

        sent = await link_translation.send_translation_message(channel, result)

        self.assertTrue(sent)
        channel.send.assert_awaited_once_with(
            "https://music.youtube.com/watch?v=abc123",
            allowed_mentions=ANY,
        )
        channel.reply.assert_not_called()

    async def test_send_translation_message_uses_apple_music_when_spotify_missing(self) -> None:
        channel = AsyncMock()
        result = link_translation.LinkTranslationResult(
            status="converted",
            supported_url_count=1,
            source_url=SPOTIFY_TRACK_URL,
            spotify_url=None,
            apple_music_url=APPLE_SONG_URL,
            error_detail=None,
            youtube_music_url=None,
        )

        sent = await link_translation.send_translation_message(channel, result)

        self.assertTrue(sent)
        channel.send.assert_awaited_once_with(APPLE_SONG_URL, allowed_mentions=ANY)
        channel.reply.assert_not_called()

    async def test_send_translation_message_rejects_untrusted_urls_defensively(self) -> None:
        cases = (
            {"spotify_url": "http://open.spotify.com/track/abc123"},
            {"apple_music_url": "https://attacker.example/song/123"},
            {
                "youtube_music_url": (
                    "https://music.youtube.com/watch?v=abc123&redirect=https://attacker.example"
                )
            },
        )

        for urls in cases:
            with self.subTest(urls=urls):
                channel = AsyncMock()
                result = link_translation.LinkTranslationResult(
                    status="converted",
                    supported_url_count=1,
                    source_url=APPLE_SONG_URL,
                    spotify_url=urls.get("spotify_url"),
                    apple_music_url=urls.get("apple_music_url"),
                    youtube_music_url=urls.get("youtube_music_url"),
                    error_detail=None,
                )

                sent = await link_translation.send_translation_message(channel, result)

                self.assertFalse(sent)
                channel.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
