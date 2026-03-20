from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import logging
import platform
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Sequence

import discord


APPLE_MUSIC_RETRY_SECONDS = 60
APPLE_MUSIC_LIBRARY_CACHE_VERSION = 1
APPLE_MUSIC_LIBRARY_CACHE_PATH = "data/apple_music_library_cache.json"
APPLE_MUSIC_FIELD_SEPARATOR = chr(31)
APPLE_MUSIC_RECORD_SEPARATOR = chr(30)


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


def parse_apple_music_library_dump(stdout: str) -> tuple[AppleMusicTrack, ...]:
    payload = (stdout or "").strip()
    if not payload:
        return ()

    tracks: list[AppleMusicTrack] = []
    for record in payload.split(APPLE_MUSIC_RECORD_SEPARATOR):
        record = record.strip()
        if not record:
            continue
        parts = record.split(APPLE_MUSIC_FIELD_SEPARATOR)
        if len(parts) < 3:
            continue
        track = parse_apple_music_track("\t".join(parts))
        if track is not None:
            tracks.append(track)
    return tuple(tracks)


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


def _build_library_dump_script() -> list[str]:
    return [
        'tell application "Music"',
        "if not (exists library playlist 1) then return \"\"",
        "set fieldSeparator to ASCII character 31",
        "set recordSeparator to ASCII character 30",
        'set outputText to ""',
        "repeat with selectedTrack in tracks of library playlist 1",
        'set trackName to ""',
        'set artistName to ""',
        'set trackDuration to ""',
        'try',
        'set trackName to (name of selectedTrack as text)',
        'end try',
        'try',
        'set artistName to (artist of selectedTrack as text)',
        'end try',
        'try',
        'set trackDuration to (duration of selectedTrack as text)',
        'end try',
        'set outputText to outputText & trackName & fieldSeparator & artistName & fieldSeparator & trackDuration & recordSeparator',
        "end repeat",
        "return outputText",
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

    stdout, stderr = await process.communicate()
    stdout_text = stdout.decode("utf-8", errors="replace").strip()
    stderr_text = stderr.decode("utf-8", errors="replace").strip()
    if process.returncode != 0:
        detail = stderr_text or stdout_text or f"exit={process.returncode}"
        raise RuntimeError(detail)
    return stdout_text


class AppleMusicLibraryClient:
    def __init__(
        self,
        *,
        script_runner: Callable[[list[str]], Awaitable[str]] | None = None,
        cache_path: str = APPLE_MUSIC_LIBRARY_CACHE_PATH,
        random_choice: Callable[[Sequence[AppleMusicTrack]], AppleMusicTrack] | None = None,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self._script_runner = script_runner or run_osascript
        self._cache_path = Path(cache_path)
        self._random_choice = random_choice or random.choice
        self._cached_tracks: tuple[AppleMusicTrack, ...] | None = None

    async def choose_random_track(self) -> AppleMusicTrack | None:
        tracks = await self.ensure_cache_loaded()
        if not tracks:
            return None
        return self._random_choice(tracks)

    async def ensure_cache_loaded(self) -> tuple[AppleMusicTrack, ...]:
        if self._cached_tracks is not None:
            return self._cached_tracks

        cached_tracks = self._load_cache_file()
        if cached_tracks is not None:
            self._cached_tracks = cached_tracks
            self.logger.info(
                "[apple_music_presence] loaded library cache path=%s tracks=%s",
                self._cache_path,
                len(cached_tracks),
            )
            return cached_tracks

        return await self.refresh_cache()

    async def refresh_cache(self) -> tuple[AppleMusicTrack, ...]:
        stdout = await self._script_runner(_build_library_dump_script())
        tracks = parse_apple_music_library_dump(stdout)
        self._save_cache_file(tracks)
        self._cached_tracks = tracks
        self.logger.info(
            "[apple_music_presence] refreshed library cache path=%s tracks=%s",
            self._cache_path,
            len(tracks),
        )
        return tracks

    def _load_cache_file(self) -> tuple[AppleMusicTrack, ...] | None:
        try:
            raw_text = self._cache_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise RuntimeError(f"failed to read Apple Music cache: {exc}") from exc

        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError:
            return None
        if not isinstance(payload, dict):
            return None
        if payload.get("version") != APPLE_MUSIC_LIBRARY_CACHE_VERSION:
            return None
        raw_tracks = payload.get("tracks")
        if not isinstance(raw_tracks, list):
            return None

        tracks: list[AppleMusicTrack] = []
        for raw_track in raw_tracks:
            if not isinstance(raw_track, dict):
                continue
            track = AppleMusicTrack(
                name=_normalize_track_name(str(raw_track.get("name", ""))),
                artist=_normalize_artist_name(str(raw_track.get("artist", ""))),
                duration_seconds=_normalize_duration_seconds(raw_track.get("duration_seconds", 0)),
            )
            if track.name and track.duration_seconds > 0:
                tracks.append(track)
        return tuple(tracks)

    def _save_cache_file(self, tracks: Sequence[AppleMusicTrack]) -> None:
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": APPLE_MUSIC_LIBRARY_CACHE_VERSION,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "track_count": len(tracks),
            "tracks": [
                {
                    "name": track.name,
                    "artist": track.artist,
                    "duration_seconds": track.duration_seconds,
                }
                for track in tracks
            ],
        }
        self._cache_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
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
        try:
            tracks = await self.library_client.refresh_cache()
            self.logger.info(
                "[apple_music_presence] startup cache preload completed tracks=%s",
                len(tracks),
            )
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_error_at = dt.datetime.now(dt.timezone.utc)
            self.logger.exception("[apple_music_presence] startup cache preload failed")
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
