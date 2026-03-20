from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from apple_music_presence_service import (
    APPLE_MUSIC_RETRY_SECONDS,
    AppleMusicLibraryClient,
    AppleMusicPresenceService,
    AppleMusicTrack,
    parse_apple_music_library_dump,
    build_track_presence_name,
    parse_apple_music_track,
)


class _FakeDiscordClient:
    def __init__(self) -> None:
        self.wait_until_ready = AsyncMock()
        self.change_presence = AsyncMock()


class AppleMusicPresenceServiceTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_apple_music_track_extracts_name_artist_and_duration(self) -> None:
        track = parse_apple_music_track("Blindfold Surgery\tCar Bomb\t171.240005493164")

        self.assertEqual(
            track,
            AppleMusicTrack(name="Blindfold Surgery", artist="Car Bomb", duration_seconds=171),
        )

    def test_parse_apple_music_track_returns_none_for_invalid_payload(self) -> None:
        self.assertIsNone(parse_apple_music_track(""))
        self.assertIsNone(parse_apple_music_track("title-only"))
        self.assertIsNone(parse_apple_music_track("Song\t0"))

    def test_parse_apple_music_library_dump_extracts_multiple_tracks(self) -> None:
        dump = "\x1f".join(("Blindfold Surgery", "Car Bomb", "171.24")) + "\x1e"
        dump += "\x1f".join(("The Sentinel", "Car Bomb", "198")) + "\x1e"

        tracks = parse_apple_music_library_dump(dump)

        self.assertEqual(
            tracks,
            (
                AppleMusicTrack(name="Blindfold Surgery", artist="Car Bomb", duration_seconds=171),
                AppleMusicTrack(name="The Sentinel", artist="Car Bomb", duration_seconds=198),
            ),
        )

    def test_build_track_presence_name_uses_artist_and_playing_suffix(self) -> None:
        track = AppleMusicTrack(name="Blindfold Surgery", artist="Car Bomb", duration_seconds=171)

        self.assertEqual(
            build_track_presence_name(track),
            "Blindfold Surgery by Car Bomb を再生中",
        )

    async def test_refresh_once_updates_presence_and_returns_track_duration(self) -> None:
        discord_client = _FakeDiscordClient()
        library_client = SimpleNamespace(
            choose_random_track=AsyncMock(
                return_value=AppleMusicTrack(
                    name="Blindfold Surgery",
                    artist="Car Bomb",
                    duration_seconds=171,
                )
            )
        )
        service = AppleMusicPresenceService(
            discord_client=discord_client,
            enabled=True,
            library_client=library_client,
        )

        delay_seconds = await service.refresh_once()

        self.assertEqual(delay_seconds, 171.0)
        discord_client.change_presence.assert_awaited_once()
        activity = discord_client.change_presence.await_args.kwargs["activity"]
        self.assertEqual(activity.name, "Blindfold Surgery by Car Bomb を再生中")
        self.assertEqual(service.current_track_name, "Blindfold Surgery")
        self.assertEqual(service.current_track_artist, "Car Bomb")
        self.assertEqual(service.current_track_duration_seconds, 171)
        self.assertEqual(service.last_status_error(), "")

    async def test_refresh_once_retries_when_no_track_is_available(self) -> None:
        discord_client = _FakeDiscordClient()
        library_client = SimpleNamespace(choose_random_track=AsyncMock(return_value=None))
        service = AppleMusicPresenceService(
            discord_client=discord_client,
            enabled=True,
            library_client=library_client,
        )

        delay_seconds = await service.refresh_once()

        self.assertEqual(delay_seconds, float(APPLE_MUSIC_RETRY_SECONDS))
        discord_client.change_presence.assert_not_awaited()

    async def test_library_client_reads_existing_cache_without_running_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            cache_path = Path(tmp_dir) / "apple_music_library_cache.json"
            cache_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "generated_at": "2026-03-21T00:00:00+00:00",
                        "track_count": 1,
                        "tracks": [
                            {
                                "name": "Blindfold Surgery",
                                "artist": "Car Bomb",
                                "duration_seconds": 171,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            script_runner = AsyncMock(return_value="")
            client = AppleMusicLibraryClient(
                script_runner=script_runner,
                cache_path=str(cache_path),
                random_choice=lambda tracks: tracks[0],
            )

            track = await client.choose_random_track()

        self.assertEqual(
            track,
            AppleMusicTrack(name="Blindfold Surgery", artist="Car Bomb", duration_seconds=171),
        )
        script_runner.assert_not_awaited()

    async def test_library_client_builds_cache_once_then_reuses_file_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            cache_path = Path(tmp_dir) / "apple_music_library_cache.json"
            script_runner = AsyncMock(
                return_value="\x1f".join(("Blindfold Surgery", "Car Bomb", "171.24"))
                + "\x1e"
                + "\x1f".join(("The Sentinel", "Car Bomb", "198"))
                + "\x1e"
            )
            client = AppleMusicLibraryClient(
                script_runner=script_runner,
                cache_path=str(cache_path),
                random_choice=lambda tracks: tracks[0],
            )

            first_track = await client.choose_random_track()
            second_track = await client.choose_random_track()
            saved = json.loads(cache_path.read_text(encoding="utf-8"))

        self.assertEqual(script_runner.await_count, 1)
        self.assertEqual(first_track, second_track)
        self.assertEqual(saved["track_count"], 2)
        self.assertEqual(saved["tracks"][0]["name"], "Blindfold Surgery")

    async def test_stop_clears_owned_presence(self) -> None:
        discord_client = _FakeDiscordClient()
        service = AppleMusicPresenceService(
            discord_client=discord_client,
            enabled=True,
            library_client=SimpleNamespace(
                choose_random_track=AsyncMock(
                    return_value=AppleMusicTrack(
                        name="Blindfold Surgery",
                        artist="Car Bomb",
                        duration_seconds=171,
                    )
                )
            ),
        )
        await service.refresh_once()

        await service.stop()

        self.assertEqual(discord_client.change_presence.await_count, 2)
        self.assertIsNone(discord_client.change_presence.await_args.kwargs["activity"])

    async def test_start_preloads_cache_on_darwin(self) -> None:
        discord_client = _FakeDiscordClient()
        library_client = SimpleNamespace(
            refresh_cache=AsyncMock(
                return_value=(
                    AppleMusicTrack(
                        name="Blindfold Surgery",
                        artist="Car Bomb",
                        duration_seconds=171,
                    ),
                )
            )
        )
        service = AppleMusicPresenceService(
            discord_client=discord_client,
            enabled=True,
            library_client=library_client,
        )
        created_task_names: list[str | None] = []

        def fake_create_task(coro, *, name=None):
            created_task_names.append(name)
            coro.close()
            return SimpleNamespace(cancel=lambda: None)

        with patch("apple_music_presence_service.platform.system", return_value="Darwin"):
            with patch("apple_music_presence_service.asyncio.create_task", side_effect=fake_create_task):
                await service.start()

        library_client.refresh_cache.assert_awaited_once()
        self.assertTrue(service.started)
        self.assertEqual(created_task_names, ["seika-apple-music-presence-loop"])

    async def test_start_is_noop_when_disabled(self) -> None:
        discord_client = _FakeDiscordClient()
        service = AppleMusicPresenceService(
            discord_client=discord_client,
            enabled=False,
        )

        await service.start()

        self.assertFalse(service.started)
        self.assertEqual(service.disabled_reason, "feature disabled")

    async def test_start_is_noop_on_unsupported_platform(self) -> None:
        discord_client = _FakeDiscordClient()
        service = AppleMusicPresenceService(
            discord_client=discord_client,
            enabled=True,
        )

        with patch("apple_music_presence_service.platform.system", return_value="Linux"):
            await service.start()

        self.assertFalse(service.started)
        self.assertEqual(service.disabled_reason, "unsupported platform: Linux")
