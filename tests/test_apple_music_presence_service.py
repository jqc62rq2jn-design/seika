from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from apple_music_presence_service import (
    APPLE_MUSIC_RETRY_SECONDS,
    AppleMusicLibraryClient,
    AppleMusicPresenceService,
    AppleMusicTrack,
    build_track_presence_name,
    parse_apple_music_track,
    run_osascript,
)


class _FakeDiscordClient:
    def __init__(self) -> None:
        self.wait_until_ready = AsyncMock()
        self.change_presence = AsyncMock()


class _HangingProcess:
    def __init__(self) -> None:
        self.returncode: int | None = None
        self.killed = False
        self.waited = False

    async def communicate(self) -> tuple[bytes, bytes]:
        await asyncio.sleep(1)
        return b"", b""

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9

    async def wait(self) -> int:
        self.waited = True
        return self.returncode or -9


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

    async def test_library_client_closes_music_only_when_query_launched_it(self) -> None:
        client = AppleMusicLibraryClient(
            script_runner=AsyncMock(return_value="Blindfold Surgery\tCar Bomb\t171.24"),
            music_app_running_checker=AsyncMock(side_effect=[False, True]),
            quit_app_func=AsyncMock(),
        )

        track = await client.choose_random_track()

        self.assertEqual(
            track,
            AppleMusicTrack(name="Blindfold Surgery", artist="Car Bomb", duration_seconds=171),
        )
        client._quit_app_func.assert_awaited_once()

    async def test_library_client_keeps_music_open_when_it_was_already_running(self) -> None:
        client = AppleMusicLibraryClient(
            script_runner=AsyncMock(return_value="Blindfold Surgery\tCar Bomb\t171.24"),
            music_app_running_checker=AsyncMock(return_value=True),
            quit_app_func=AsyncMock(),
        )

        track = await client.choose_random_track()

        self.assertEqual(
            track,
            AppleMusicTrack(name="Blindfold Surgery", artist="Car Bomb", duration_seconds=171),
        )
        client._quit_app_func.assert_not_awaited()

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

    async def test_run_osascript_kills_process_on_timeout(self) -> None:
        process = _HangingProcess()
        with (
            patch("apple_music_presence_service.OSASCRIPT_TIMEOUT_SECONDS", 0.01),
            patch("apple_music_presence_service.asyncio.create_subprocess_exec", return_value=process),
        ):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                await run_osascript(["return 1"])

        self.assertTrue(process.killed)
        self.assertTrue(process.waited)
