from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import platform
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import discord

from external_command_limits import OSASCRIPT_TIMEOUT_SECONDS


APPLE_MUSIC_RETRY_SECONDS = 60


@dataclass(frozen=True)
class AppleMusicTrack:
    name: str
    artist: str
    duration_seconds: int


def _normalize_track_name(value: str) -> str:
    return " ".join((value or "").split()).strip()[:128]


def _normalize_artist_name(value: str) -> str:
    return " ".join((value or "").split()).strip()[:128]


def _normalize_duration_seconds(value: str) -> int:
    try:
        raw_seconds = float(str(value or "").strip())
    except (TypeError, ValueError):
        return 0
    if raw_seconds <= 0:
        return 0
    return max(1, int(round(raw_seconds)))


def parse_apple_music_track(stdout: str) -> AppleMusicTrack | None:
    payload = (stdout or "").strip()
    if not payload:
        return None
    if "\t" not in payload:
        return None
    parts = payload.split("\t")
    if len(parts) == 2:
        name_text, duration_text = parts
        artist_text = ""
    else:
        name_text = parts[0]
        artist_text = "\t".join(parts[1:-1])
        duration_text = parts[-1]
    name = _normalize_track_name(name_text)
    artist = _normalize_artist_name(artist_text)
    duration_seconds = _normalize_duration_seconds(duration_text)
    if not name or duration_seconds <= 0:
        return None
    return AppleMusicTrack(name=name, artist=artist, duration_seconds=duration_seconds)


def build_track_presence_name(track: AppleMusicTrack) -> str:
    suffix = " を再生中"
    core = track.name
    if track.artist:
        core = f"{track.name} by {track.artist}"
    available = max(1, 128 - len(suffix))
    compact_core = " ".join(core.split()).strip()
    if len(compact_core) > available:
        compact_core = compact_core[:available].rstrip()
    return f"{compact_core}{suffix}"


def _build_random_track_script() -> list[str]:
    return [
        'tell application "Music"',
        "if not (exists library playlist 1) then return \"\"",
        "if (count of tracks of library playlist 1) is 0 then return \"\"",
        "set selectedTrack to some track of library playlist 1",
        'set artistName to ""',
        'try',
        'set artistName to (artist of selectedTrack as text)',
        'end try',
        'return (name of selectedTrack as text) & tab & artistName & tab & (duration of selectedTrack as text)',
        "end tell",
    ]


async def run_osascript(lines: list[str]) -> str:
    args: list[str] = []
    for line in lines:
        args.extend(["-e", line])
    try:
        process = await asyncio.create_subprocess_exec(
            "/usr/bin/osascript",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("osascript is not available") from exc

    stdout, stderr = await _communicate_or_kill(process)
    stdout_text = stdout.decode("utf-8", errors="replace").strip()
    stderr_text = stderr.decode("utf-8", errors="replace").strip()
    if process.returncode != 0:
        detail = stderr_text or stdout_text or f"exit={process.returncode}"
        raise RuntimeError(detail)
    return stdout_text


async def is_music_app_running() -> bool:
    try:
        process = await asyncio.create_subprocess_exec(
            "/usr/bin/pgrep",
            "-x",
            "Music",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("pgrep is not available") from exc
    try:
        await _communicate_or_kill(process)
    except RuntimeError:
        return False
    return process.returncode == 0


async def _communicate_or_kill(
    process: asyncio.subprocess.Process,
    *,
    timeout_seconds: float | None = None,
) -> tuple[bytes, bytes]:
    timeout = OSASCRIPT_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
    try:
        return await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError as exc:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        with contextlib.suppress(Exception):
            await process.wait()
        raise RuntimeError("external command timed out") from exc


async def quit_music_app() -> None:
    await run_osascript(['tell application "Music" to quit'])


class AppleMusicLibraryClient:
    def __init__(
        self,
        *,
        script_runner: Callable[[list[str]], Awaitable[str]] | None = None,
        music_app_running_checker: Callable[[], Awaitable[bool]] | None = None,
        quit_app_func: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self._script_runner = script_runner or run_osascript
        self._music_app_running_checker = music_app_running_checker or is_music_app_running
        self._quit_app_func = quit_app_func or quit_music_app

    async def choose_random_track(self) -> AppleMusicTrack | None:
        was_running = False
        try:
            was_running = await self._music_app_running_checker()
        except Exception:
            self.logger.exception("[apple_music_presence] failed to detect Music.app state before query")

        try:
            stdout = await self._script_runner(_build_random_track_script())
            return parse_apple_music_track(stdout)
        finally:
            if not was_running:
                try:
                    is_running_now = await self._music_app_running_checker()
                except Exception:
                    self.logger.exception(
                        "[apple_music_presence] failed to detect Music.app state after query"
                    )
                    is_running_now = False
                if is_running_now:
                    try:
                        await self._quit_app_func()
                    except Exception:
                        self.logger.exception(
                            "[apple_music_presence] failed to close Music.app after query"
                        )


class AppleMusicPresenceService:
    def __init__(
        self,
        *,
        discord_client: Any,
        enabled: bool,
        library_client: AppleMusicLibraryClient | None = None,
        sleep_func: Callable[[float], Awaitable[Any]] | None = None,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self.discord_client = discord_client
        self.enabled = enabled
        self.library_client = library_client or AppleMusicLibraryClient()
        self._sleep = sleep_func or asyncio.sleep
        self.task: asyncio.Task | None = None
        self.started = False
        self.last_error = ""
        self.last_error_at: dt.datetime | None = None
        self.last_success_at: dt.datetime | None = None
        self.current_track_name = ""
        self.current_track_artist = ""
        self.current_track_duration_seconds = 0
        self._presence_owned = False
        self.disabled_reason = ""

    async def start(self) -> None:
        if not self.enabled:
            self.disabled_reason = "feature disabled"
            self.logger.info("[apple_music_presence] disabled by APPLE_MUSIC_PRESENCE_ENABLED=0")
            return
        if platform.system() != "Darwin":
            self.disabled_reason = f"unsupported platform: {platform.system()}"
            self.logger.info("[apple_music_presence] disabled because platform=%s", platform.system())
            return
        if self.started:
            return

        self.disabled_reason = ""
        self.task = asyncio.create_task(
            self._run_loop(),
            name="seika-apple-music-presence-loop",
        )
        self.started = True
        self.logger.info("[apple_music_presence] started")

    async def stop(self) -> None:
        task = self.task
        self.task = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if self._presence_owned:
            try:
                await self.discord_client.change_presence(activity=None)
            except Exception:
                self.logger.exception("[apple_music_presence] failed to clear presence")
        self._presence_owned = False
        self.started = False

    def last_status_error(self) -> str:
        return self.last_error

    def status_line(self, *, feature_state: str | None = None) -> str:
        display_state = feature_state or "running"
        if self.disabled_reason and display_state == "running":
            display_state = "disabled"
        return (
            "apple_music_presence: "
            f"{display_state} "
            f"(started={self.started}, enabled={self.enabled}, "
            f"last_track={self.current_track_name or '-'}, "
            f"artist={self.current_track_artist or '-'}, "
            f"duration={self.current_track_duration_seconds or '-'}s, "
            f"last_success_at={self._format_dt(self.last_success_at)}, "
            f"last_error={self.last_error or '-'}, "
            f"disabled_reason={self.disabled_reason or '-'})"
        )

    async def _run_loop(self) -> None:
        await self.discord_client.wait_until_ready()
        while True:
            try:
                delay_seconds = await self.refresh_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                self.last_error_at = dt.datetime.now(dt.timezone.utc)
                self.logger.exception("[apple_music_presence] refresh failed")
                delay_seconds = APPLE_MUSIC_RETRY_SECONDS
            await self._sleep(max(1.0, delay_seconds))

    async def refresh_once(self) -> float:
        track = await self.library_client.choose_random_track()
        if track is None:
            self.logger.info("[apple_music_presence] no track available; retrying")
            return float(APPLE_MUSIC_RETRY_SECONDS)

        presence_name = build_track_presence_name(track)
        await self.discord_client.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.listening,
                name=presence_name,
            )
        )
        now = dt.datetime.now(dt.timezone.utc)
        self.current_track_name = track.name
        self.current_track_artist = track.artist
        self.current_track_duration_seconds = track.duration_seconds
        self.last_success_at = now
        self.last_error = ""
        self.last_error_at = None
        self._presence_owned = True
        self.logger.info(
            "[apple_music_presence] updated track=%s artist=%s duration=%ss",
            track.name,
            track.artist or "-",
            track.duration_seconds,
        )
        return float(track.duration_seconds)

    @staticmethod
    def _format_dt(value: dt.datetime | None) -> str:
        if value is None:
            return "-"
        return value.isoformat()
