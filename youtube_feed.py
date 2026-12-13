from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request

from feed_target_status import TargetHealth, log_target_exception, summarize_degraded_targets
from feed_sync import split_startup_sync_items
from feed_delivery import (
    FeedDeliveryReceipt,
    checkpoint_feed_delivery,
    delivered_feed_receipt,
    has_pending_feed_delivery,
    prepare_feed_delivery,
    suppressed_feed_receipt,
)
from http_response_limits import read_limited_response
from json_state_backup import load_versioned_json_dict_with_backup
from safe_http import exact_host_allowlist, safe_urlopen
from safe_xml import ensure_remote_xml_parser_safe, parse_remote_xml
from state_schema import (
    FEED_STATE_SCHEMA_VERSION,
    migrate_target_feed_state,
    validate_target_feed_state,
)

try:
    import discord
except ModuleNotFoundError as exc:
    raise SystemExit(
        "discord.py が見つかりません。`pip install discord.py` を実行してください。"
    ) from exc

from discord_output import (
    DISCORD_MESSAGE_MAX_UNITS,
    FEED_AUTHOR_MAX_UNITS,
    FEED_TITLE_MAX_UNITS,
    FEED_URL_MAX_UNITS,
    clamp_external_component,
    send_discord_text,
    truncate_discord_text,
)

try:
    from dotenv import load_dotenv
except ModuleNotFoundError as exc:
    raise SystemExit(
        "python-dotenv が見つかりません。`pip install python-dotenv` を実行してください。"
    ) from exc


YOUTUBE_RSS_BASE_URL = "https://www.youtube.com/feeds/videos.xml?channel_id="
CHANNEL_ID_RE = re.compile(r"^UC[\w-]{22}$")
CANONICAL_CHANNEL_RE = re.compile(r"https?://www\.youtube\.com/channel/(UC[\w-]{22})")
HTML_CHANNEL_ID_RE = re.compile(
    r'"channelId":"(UC[\w-]{22})"|itemprop="channelId"\s+content="(UC[\w-]{22})"|'
    r'"externalId":"(UC[\w-]{22})"'
)
YOUTUBE_VIDEO_STAGE_UPCOMING = "upcoming"
YOUTUBE_VIDEO_STAGE_LIVE = "live"
YOUTUBE_VIDEO_STAGE_ARCHIVED = "archived"
YOUTUBE_VIDEO_STAGE_REGULAR = "regular"
YOUTUBE_VIDEO_STAGE_UNKNOWN = "unknown"
ARCHIVED_LIVE_TEXT_RE = re.compile(r"(ライブ配信|streamed live)", re.IGNORECASE)
ARCHIVED_LIVE_HTML_RE = re.compile(
    r'"(?:publishDate|dateText)"\s*:\s*\{\s*"simpleText"\s*:\s*"[^"]*(?:ライブ配信|Streamed live)[^"]*"',
    re.IGNORECASE,
)
FALLBACK_PUBLISHED_AT = datetime(1970, 1, 1, tzinfo=timezone.utc)


def clean_env(raw: str | None) -> str:
    if raw is None:
        return ""
    return raw.strip().strip("'").strip('"')


def first_env(*names: str, default: str = "") -> str:
    for name in names:
        value = clean_env(os.getenv(name))
        if value:
            return value
    return default


def env_int(name: str, default: int, *, minimum: int | None = None) -> int:
    raw = clean_env(os.getenv(name))
    if not raw:
        value = default
    else:
        try:
            value = int(raw)
        except ValueError:
            logging.warning("%s が整数でないため既定値 %d を使用します。", name, default)
            value = default
    if minimum is not None:
        return max(minimum, value)
    return value


def env_bool(name: str, default: bool) -> bool:
    raw = clean_env(os.getenv(name))
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def is_html_document(text: str) -> bool:
    normalized = (text or "").lstrip().lower()
    return normalized.startswith("<!doctype html") or normalized.startswith("<html")


def parse_target_channels(raw: str) -> list[str]:
    parts = [part.strip() for part in raw.replace("\n", ",").split(",")]
    seen: set[str] = set()
    result: list[str] = []
    for part in parts:
        normalized = normalize_target_channel_source(part)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def normalize_target_channel_source(raw: str) -> str:
    source = clean_env(raw)
    if not source:
        return ""

    if CHANNEL_ID_RE.match(source):
        return source

    if source.startswith("@"):
        return f"https://www.youtube.com/{source}"

    if source.startswith("http://") or source.startswith("https://"):
        parsed = urlparse(source)
        host = parsed.netloc.lower()
        if host.endswith("youtube.com") or host.endswith("youtu.be"):
            path = parsed.path or ""
            if path.endswith("/") and path != "/":
                path = path.rstrip("/")
            return f"https://{host}{path}"
        return source

    if source.startswith("youtube.com/"):
        return f"https://{source}"

    if source.startswith("www.youtube.com/"):
        return f"https://{source}"

    return f"https://www.youtube.com/@{source.lstrip('@')}"


def extract_channel_id_from_html(html: str) -> str | None:
    if not html:
        return None

    canonical = CANONICAL_CHANNEL_RE.search(html)
    if canonical:
        return canonical.group(1)

    matched = HTML_CHANNEL_ID_RE.search(html)
    if not matched:
        return None

    for group in matched.groups():
        if group and CHANNEL_ID_RE.match(group):
            return group
    return None


def is_stream_target_source(source: str) -> bool:
    normalized = clean_env(source)
    if not normalized:
        return False
    if not normalized.startswith("http://") and not normalized.startswith("https://"):
        normalized = normalize_target_channel_source(normalized)
    parsed = urlparse(normalized)
    path = (parsed.path or "").lower()
    return (
        path.endswith("/streams")
        or "/streams/" in path
        or path.endswith("/live")
        or "/live/" in path
    )


def _extract_json_object_after_marker(text: str, marker: str) -> str | None:
    marker_pos = text.find(marker)
    if marker_pos < 0:
        return None

    object_start = text.find("{", marker_pos + len(marker))
    if object_start < 0:
        return None

    depth = 0
    in_string = False
    escaped = False
    for index in range(object_start, len(text)):
        ch = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            depth += 1
            continue
        if ch == "}":
            depth -= 1
            if depth == 0:
                return text[object_start : index + 1]
    return None


def parse_video_stage_from_watch_html(html: str) -> str:
    if not html:
        return YOUTUBE_VIDEO_STAGE_UNKNOWN

    payload = _extract_json_object_after_marker(html, "ytInitialPlayerResponse =")
    if payload is None:
        payload = _extract_json_object_after_marker(html, "var ytInitialPlayerResponse =")
    if payload is None:
        return YOUTUBE_VIDEO_STAGE_UNKNOWN

    try:
        player_response = json.loads(payload)
    except json.JSONDecodeError:
        return YOUTUBE_VIDEO_STAGE_UNKNOWN
    if not isinstance(player_response, dict):
        return YOUTUBE_VIDEO_STAGE_UNKNOWN

    video_details = player_response.get("videoDetails")
    if not isinstance(video_details, dict):
        video_details = {}
    playability = player_response.get("playabilityStatus")
    if not isinstance(playability, dict):
        playability = {}
    playability_status = str(playability.get("status") or "").strip().upper()

    microformat = player_response.get("microformat")
    if not isinstance(microformat, dict):
        microformat = {}
    player_microformat = microformat.get("playerMicroformatRenderer")
    if not isinstance(player_microformat, dict):
        player_microformat = {}
    live_broadcast = player_microformat.get("liveBroadcastDetails")
    if not isinstance(live_broadcast, dict):
        live_broadcast = {}

    is_live_content = bool(video_details.get("isLiveContent"))
    is_upcoming = bool(video_details.get("isUpcoming"))
    is_live_now = bool(live_broadcast.get("isLiveNow"))
    start_timestamp = str(live_broadcast.get("startTimestamp") or "").strip()
    end_timestamp = str(live_broadcast.get("endTimestamp") or "").strip()
    archived_live_text = False

    for key in ("publishDate", "dateText"):
        value = player_microformat.get(key)
        if isinstance(value, dict):
            simple_text = str(value.get("simpleText") or "").strip()
            if simple_text and ARCHIVED_LIVE_TEXT_RE.search(simple_text):
                archived_live_text = True
                break
    if not archived_live_text and ARCHIVED_LIVE_HTML_RE.search(html):
        archived_live_text = True

    if not is_live_content:
        if archived_live_text:
            return YOUTUBE_VIDEO_STAGE_ARCHIVED
        return YOUTUBE_VIDEO_STAGE_REGULAR
    if is_upcoming:
        return YOUTUBE_VIDEO_STAGE_UPCOMING
    if is_live_now:
        return YOUTUBE_VIDEO_STAGE_LIVE
    if end_timestamp:
        return YOUTUBE_VIDEO_STAGE_ARCHIVED
    if playability_status == "OK":
        return YOUTUBE_VIDEO_STAGE_ARCHIVED
    if playability_status == "LIVE_STREAM_OFFLINE":
        if start_timestamp and not end_timestamp:
            return YOUTUBE_VIDEO_STAGE_UPCOMING
        return YOUTUBE_VIDEO_STAGE_LIVE
    return YOUTUBE_VIDEO_STAGE_UNKNOWN


@dataclass
class MonitorConfig:
    notify_channel_id: int
    target_channels: list[str]
    state_path: Path
    interval_seconds: int
    max_videos_per_channel: int
    max_notified_ids: int
    retry_count: int
    request_timeout_seconds: int
    bootstrap_silent: bool
    sync_on_start_only: bool
    lock_path: Path

    @classmethod
    def from_env(cls) -> "MonitorConfig":
        load_dotenv()

        notify_channel_raw = first_env(
            "YOUTUBE_FEED_CHANNEL_ID",
            "JOIN_TARGET_CHANNEL_ID",
        )
        if not notify_channel_raw:
            raise ValueError("YOUTUBE_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID を設定してください。")
        try:
            notify_channel_id = int(notify_channel_raw)
        except ValueError as exc:
            raise ValueError(
                "通知先チャンネルIDが不正です。YOUTUBE_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID に整数を設定してください。"
            ) from exc

        target_channels = parse_target_channels(
            first_env("YOUTUBE_TARGET_CHANNELS", "YOUTUBE_TARGET_CHANNEL_URLS")
        )
        if not target_channels:
            raise ValueError("YOUTUBE_TARGET_CHANNELS が空です。")

        return cls(
            notify_channel_id=notify_channel_id,
            target_channels=target_channels,
            state_path=Path(
                first_env("YOUTUBE_STATE_PATH", default="data/youtube_feed_state.json")
            ),
            interval_seconds=env_int("YOUTUBE_CHECK_INTERVAL_SECONDS", 300, minimum=60),
            max_videos_per_channel=env_int("YOUTUBE_MAX_VIDEOS_PER_CHANNEL", 20, minimum=5),
            max_notified_ids=env_int("YOUTUBE_MAX_NOTIFIED_IDS", 500, minimum=100),
            retry_count=env_int("YOUTUBE_RETRY_COUNT", 2, minimum=1),
            request_timeout_seconds=env_int(
                "YOUTUBE_REQUEST_TIMEOUT_SECONDS",
                15,
                minimum=5,
            ),
            bootstrap_silent=env_bool("YOUTUBE_BOOTSTRAP_SILENT", True),
            sync_on_start_only=env_bool("YOUTUBE_SYNC_ON_START_ONLY", True),
            lock_path=Path(
                first_env(
                    "YOUTUBE_FEED_LOCK_PATH",
                    default="data/.youtube_feed.lock",
                )
            ),
        )


@dataclass
class YouTubeVideo:
    channel_id: str
    channel_title: str
    video_id: str
    title: str
    url: str
    published_at: datetime


def parse_feed_videos(xml_text: str, *, channel_id: str, limit: int) -> list[YouTubeVideo]:
    if not xml_text.strip():
        return []

    root = parse_remote_xml(xml_text)
    ns = {
        "atom": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
    }

    videos: list[YouTubeVideo] = []
    entries = root.findall("atom:entry", ns)
    for entry in entries:
        video_id = (entry.findtext("yt:videoId", default="", namespaces=ns) or "").strip()
        if not video_id:
            continue
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()

        link_url = ""
        for link in entry.findall("atom:link", ns):
            href = (link.get("href") or "").strip()
            if not href:
                continue
            rel = (link.get("rel") or "").strip()
            if rel == "alternate" or not link_url:
                link_url = href
        if not link_url:
            link_url = f"https://www.youtube.com/watch?v={video_id}"

        published_raw = (entry.findtext("atom:published", default="", namespaces=ns) or "").strip()
        published_at = parse_datetime(published_raw)

        channel_title = (
            entry.findtext("atom:author/atom:name", default="", namespaces=ns) or ""
        ).strip()

        videos.append(
            YouTubeVideo(
                channel_id=channel_id,
                channel_title=channel_title,
                video_id=video_id,
                title=title,
                url=link_url,
                published_at=published_at,
            )
        )

    videos.sort(key=lambda item: item.published_at, reverse=True)
    return videos[:limit]


def parse_datetime(raw: str) -> datetime:
    value = (raw or "").strip()
    if not value:
        return FALLBACK_PUBLISHED_AT
    normalized = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return FALLBACK_PUBLISHED_AT


class JsonStateStore:
    def __init__(self, path: Path, max_notified_ids: int) -> None:
        self.path = path
        self.max_notified_ids = max_notified_ids
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state = self._load()
        self.dirty = False

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": FEED_STATE_SCHEMA_VERSION,
            "channels": {},
            "delivery_outbox": {},
            "delivery_receipts": {},
        }

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default_state()
        return load_versioned_json_dict_with_backup(
            self.path,
            default_factory=self._default_state,
            current_version=FEED_STATE_SCHEMA_VERSION,
            migrator=lambda state, version: migrate_target_feed_state(
                state,
                version,
                collection_key="channels",
            ),
            validator=lambda state: validate_target_feed_state(
                state,
                collection_key="channels",
            ),
            file_label="YouTube feed state",
        )

    def ensure_channel(self, channel_id: str) -> dict[str, Any]:
        channels = self.state.setdefault("channels", {})
        channel = channels.setdefault(
            channel_id,
            {"bootstrapped": False, "latest_seen_id": None, "notified_ids": []},
        )
        channel.setdefault("bootstrapped", False)
        channel.setdefault("latest_seen_id", None)
        channel.setdefault("notified_ids", [])
        return channel

    def is_bootstrapped(self, channel_id: str) -> bool:
        return bool(self.ensure_channel(channel_id)["bootstrapped"])

    def set_bootstrapped(self, channel_id: str, value: bool) -> None:
        self.ensure_channel(channel_id)["bootstrapped"] = value
        self.dirty = True

    def has_notified(self, channel_id: str, video_id: str) -> bool:
        return video_id in self.ensure_channel(channel_id)["notified_ids"]

    def add_notified(self, channel_id: str, video_id: str) -> None:
        channel = self.ensure_channel(channel_id)
        notified_ids = channel["notified_ids"]
        if video_id in notified_ids:
            return
        notified_ids.append(video_id)
        if len(notified_ids) > self.max_notified_ids:
            channel["notified_ids"] = notified_ids[-self.max_notified_ids :]
        self.dirty = True

    def set_latest_seen(self, channel_id: str, video_id: str | None) -> None:
        channel = self.ensure_channel(channel_id)
        if channel.get("latest_seen_id") != video_id:
            channel["latest_seen_id"] = video_id
            self.dirty = True

    def latest_seen_id(self, channel_id: str) -> str | None:
        latest_seen_id = self.ensure_channel(channel_id).get("latest_seen_id")
        return str(latest_seen_id) if latest_seen_id else None

    def save(self, force: bool = False) -> None:
        if not self.dirty and not force:
            return
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        self.dirty = False


class YouTubeClient:
    def __init__(self, *, timeout_seconds: int) -> None:
        self.timeout_seconds = timeout_seconds

    async def resolve_channel_id(self, source: str) -> str:
        if CHANNEL_ID_RE.match(source):
            return source

        parsed = urlparse(source)
        path = parsed.path or ""
        if path.startswith("/channel/"):
            candidate = path.split("/channel/", 1)[1].split("/", 1)[0]
            if CHANNEL_ID_RE.match(candidate):
                return candidate

        html = await self._fetch_text(
            source,
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        )
        channel_id = extract_channel_id_from_html(html)
        if channel_id and CHANNEL_ID_RE.match(channel_id):
            return channel_id
        raise RuntimeError(f"channel_id を解決できませんでした: source={source}")

    async def fetch_recent_videos(self, *, channel_id: str, limit: int) -> list[YouTubeVideo]:
        feed_url = f"{YOUTUBE_RSS_BASE_URL}{channel_id}"
        xml_text = await self._fetch_text(
            feed_url,
            accept="application/atom+xml,application/xml,text/xml,*/*",
        )
        if is_html_document(xml_text):
            raise RuntimeError(f"unexpected HTML payload: {feed_url}")
        try:
            return parse_feed_videos(xml_text, channel_id=channel_id, limit=limit)
        except ET.ParseError as exc:
            raise RuntimeError(f"feed parse error: {feed_url}") from exc

    async def fetch_video_stage(self, *, video_id: str) -> str:
        watch_url = f"https://www.youtube.com/watch?v={video_id}"
        html = await self._fetch_text(
            watch_url,
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        )
        return parse_video_stage_from_watch_html(html)

    async def _fetch_text(self, url: str, *, accept: str) -> str:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": accept,
            "Accept-Language": "ja,en-US;q=0.7,en;q=0.3",
        }

        def _do_request() -> str:
            req = Request(url, headers=headers)
            try:
                with safe_urlopen(
                    req,
                    timeout=self.timeout_seconds,
                    allowed_hosts=exact_host_allowlist(url),
                ) as resp:
                    payload = read_limited_response(resp, label="youtube feed response")
            except HTTPError as exc:
                raise RuntimeError(f"HTTP {exc.code} {exc.reason}: {url}") from exc
            except URLError as exc:
                raise RuntimeError(f"URL error: {exc.reason}: {url}") from exc
            return payload.decode("utf-8", errors="replace")

        return await asyncio.to_thread(_do_request)


class YouTubeFeedMonitor:
    def __init__(
        self,
        client: discord.Client,
        config: MonitorConfig,
        youtube: YouTubeClient,
        state_store: JsonStateStore,
        notify_allowed_resolver: Callable[[int], bool] | None = None,
    ) -> None:
        self.client = client
        self.config = config
        self.youtube = youtube
        self.state_store = state_store
        self.semaphore = asyncio.Semaphore(4)
        self.delivery_lock = asyncio.Lock()
        self.loop_task: asyncio.Task | None = None
        self.started = False
        self.channel_id_by_source: dict[str, str] = {}
        self.startup_synced_channels: set[str] = set()
        self.notify_allowed_resolver = notify_allowed_resolver
        self.last_success_at: datetime | None = None
        self.last_error = ""
        self.last_error_at: datetime | None = None
        self.consecutive_failures = 0
        self.degraded_targets: tuple[str, ...] = ()
        self.failure_count = 0
        self.target_health: dict[str, TargetHealth] = {}

    async def start_once(self) -> None:
        if self.started:
            return
        ensure_remote_xml_parser_safe()
        self.started = True
        self.loop_task = asyncio.create_task(self._run_loop(), name="youtube-feed-monitor")

    async def stop(self) -> None:
        if self.loop_task:
            self.loop_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.loop_task

    async def _run_loop(self) -> None:
        while True:
            try:
                await self.check_all_channels()
                self.state_store.save()
                await self._sleep_until_next_tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.failure_count += 1
                self.consecutive_failures += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                self.last_error_at = datetime.now(timezone.utc)
                self.degraded_targets = tuple(self.config.target_channels)
                raise

    async def check_all_channels(self) -> None:
        tasks = [
            asyncio.create_task(self._check_channel_guarded(source))
            for source in self.config.target_channels
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        failed_sources: list[str] = []
        for source, result in zip(self.config.target_channels, results):
            if isinstance(result, Exception):
                failed_sources.append(source)
                self._record_target_failure(source, result)
                log_target_exception("source", source, result)
                continue
            self._record_target_success(source)
        if failed_sources:
            first_error = next(result for result in results if isinstance(result, Exception))
            self.failure_count += 1
            self.consecutive_failures += 1
            self.last_error = f"{type(first_error).__name__}: {first_error}"
            self.last_error_at = datetime.now(timezone.utc)
            self.degraded_targets = tuple(failed_sources)
            return
        self.consecutive_failures = 0
        self.degraded_targets = ()
        self.last_success_at = datetime.now(timezone.utc)

    def degraded_targets_summary(self) -> str:
        return summarize_degraded_targets(self.target_health)

    def _record_target_success(self, target: str) -> None:
        health = self.target_health.setdefault(target, TargetHealth())
        health.mark_success(now=datetime.now(timezone.utc))

    def _record_target_failure(self, target: str, exc: Exception) -> None:
        health = self.target_health.setdefault(target, TargetHealth())
        health.mark_failure(
            f"{type(exc).__name__}: {exc}",
            now=datetime.now(timezone.utc),
        )

    async def _check_channel_guarded(self, source: str) -> None:
        async with self.semaphore:
            await self._check_channel(source)

    async def _sync_existing_videos_without_notification(
        self,
        source: str,
        channel_id: str,
        videos: list[YouTubeVideo],
        *,
        stream_source: bool,
    ) -> tuple[int, int]:
        if not stream_source:
            synced = 0
            preserved = 0
            for video in videos:
                if has_pending_feed_delivery(
                    self.state_store,
                    feed_name="youtube_feed",
                    item_key=video.video_id,
                ):
                    preserved += 1
                    continue
                self.state_store.add_notified(channel_id, video.video_id)
                synced += 1
            return synced, preserved

        synced = 0
        preserved = 0
        for video in videos:
            stage = await self._fetch_video_stage_with_retry(source, video.video_id)
            if stage in {YOUTUBE_VIDEO_STAGE_ARCHIVED, YOUTUBE_VIDEO_STAGE_REGULAR}:
                if has_pending_feed_delivery(
                    self.state_store,
                    feed_name="youtube_feed",
                    item_key=video.video_id,
                ):
                    preserved += 1
                    continue
                self.state_store.add_notified(channel_id, video.video_id)
                synced += 1
                continue
            preserved += 1
        return synced, preserved

    async def _check_channel(self, source: str) -> None:
        channel_id = await self._resolve_channel_id_with_retry(source)
        videos = await self._fetch_with_retry(source, channel_id)
        await self._process_batch(source, channel_id, videos)
        # Another channel's checkpoint may persist our state while we are sending.
        if videos:
            self.state_store.set_latest_seen(channel_id, videos[0].video_id)

    async def _process_batch(self, source: str, channel_id: str, videos: list[YouTubeVideo]) -> None:
        stream_source = is_stream_target_source(source)
        startup_sync_pending = channel_id not in self.startup_synced_channels
        was_bootstrapped = self.state_store.is_bootstrapped(channel_id)
        previous_latest_seen_id = self.state_store.latest_seen_id(channel_id)

        if not self.state_store.is_bootstrapped(channel_id):
            if self.config.bootstrap_silent:
                synced, preserved = await self._sync_existing_videos_without_notification(
                    source,
                    channel_id,
                    videos,
                    stream_source=stream_source,
                )
                self.state_store.set_bootstrapped(channel_id, True)
                self.startup_synced_channels.add(channel_id)
                if stream_source:
                    logging.info(
                        "youtube channel=%s を初期同期しました。件数=%d 既読化=%d 保留=%d",
                        channel_id,
                        len(videos),
                        synced,
                        preserved,
                    )
                else:
                    logging.info("youtube channel=%s を初期同期しました。件数=%d", channel_id, len(videos))
                return
            self.state_store.set_bootstrapped(channel_id, True)

        if was_bootstrapped and self.config.sync_on_start_only and startup_sync_pending:
            known_videos, pending_videos = split_startup_sync_items(
                videos,
                latest_seen_id=previous_latest_seen_id,
                id_getter=lambda video: video.video_id,
            )
            synced, preserved = await self._sync_existing_videos_without_notification(
                source,
                channel_id,
                known_videos,
                stream_source=stream_source,
            )
            self.startup_synced_channels.add(channel_id)
            if stream_source:
                logging.info(
                    "youtube channel=%s を起動時同期しました。件数=%d 既知=%d 通知候補=%d 既読化=%d 保留=%d",
                    channel_id,
                    len(videos),
                    len(known_videos),
                    len(pending_videos),
                    synced,
                    preserved,
                )
            else:
                logging.info(
                    "youtube channel=%s を起動時同期しました。件数=%d 既知=%d 通知候補=%d",
                    channel_id,
                    len(videos),
                    len(known_videos),
                    len(pending_videos),
                )

        new_videos = [
            video
            for video in reversed(videos)
            if not self.state_store.has_notified(channel_id, video.video_id)
        ]
        self.startup_synced_channels.add(channel_id)
        if not new_videos:
            logging.info("youtube channel=%s 新着なし", channel_id)
            return

        videos_to_notify = new_videos
        if stream_source:
            videos_to_notify = []
            ignored_ids: list[str] = []
            waiting_upcoming = 0
            waiting_live = 0
            unresolved = 0
            for video in new_videos:
                stage = await self._fetch_video_stage_with_retry(source, video.video_id)
                if stage == YOUTUBE_VIDEO_STAGE_ARCHIVED:
                    videos_to_notify.append(video)
                    continue
                if stage == YOUTUBE_VIDEO_STAGE_UPCOMING:
                    waiting_upcoming += 1
                    continue
                if stage == YOUTUBE_VIDEO_STAGE_REGULAR:
                    ignored_ids.append(video.video_id)
                    continue
                if stage == YOUTUBE_VIDEO_STAGE_LIVE:
                    waiting_live += 1
                    continue
                unresolved += 1

            for video_id in ignored_ids:
                if has_pending_feed_delivery(
                    self.state_store,
                    feed_name="youtube_feed",
                    item_key=video_id,
                ):
                    continue
                self.state_store.add_notified(channel_id, video_id)

            if ignored_ids or waiting_upcoming or waiting_live or unresolved:
                logging.info(
                    "youtube channel=%s streams判定: 通知対象=%d, 公開待ち=%d, ライブ継続=%d, 非配信=%d, 判定失敗=%d",
                    channel_id,
                    len(videos_to_notify),
                    waiting_upcoming,
                    waiting_live,
                    len(ignored_ids),
                    unresolved,
                )

        if not videos_to_notify:
            logging.info("youtube channel=%s 新着なし", channel_id)
            return

        for video in videos_to_notify:
            async with self.delivery_lock:
                receipt = await self._notify_video(video)
                checkpoint_feed_delivery(
                    self.state_store,
                    feed_name="youtube_feed",
                    item_key=video.video_id,
                    mark_notified=lambda video_id=video.video_id: self.state_store.add_notified(
                        channel_id,
                        video_id,
                    ),
                    receipt=receipt,
                    max_receipts=self.config.max_notified_ids,
                )

        logging.info("youtube channel=%s 新着 %d 件を通知", channel_id, len(videos_to_notify))

    async def _resolve_channel_id_with_retry(self, source: str) -> str:
        cached = self.channel_id_by_source.get(source)
        if cached and CHANNEL_ID_RE.match(cached):
            return cached

        for attempt in range(1, self.config.retry_count + 1):
            try:
                channel_id = await self.youtube.resolve_channel_id(source)
                self.channel_id_by_source[source] = channel_id
                return channel_id
            except RuntimeError as exc:
                if attempt >= self.config.retry_count:
                    raise RuntimeError(
                        f"channel_id 解決失敗: source={source}, retry={attempt}"
                    ) from exc
                backoff = min(2 * attempt, 8)
                logging.warning(
                    "source=%s channel_id解決失敗 (%d/%d): %s。%d 秒後に再試行します。",
                    source,
                    attempt,
                    self.config.retry_count,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
        raise RuntimeError(f"channel_id 解決失敗: source={source}")

    async def _fetch_with_retry(self, source: str, channel_id: str) -> list[YouTubeVideo]:
        for attempt in range(1, self.config.retry_count + 1):
            try:
                return await self.youtube.fetch_recent_videos(
                    channel_id=channel_id,
                    limit=self.config.max_videos_per_channel,
                )
            except RuntimeError as exc:
                if attempt >= self.config.retry_count:
                    raise RuntimeError(
                        f"fetch 失敗: source={source}, channel_id={channel_id}, retry={attempt}"
                    ) from exc
                backoff = min(2 * attempt, 8)
                logging.warning(
                    "source=%s channel_id=%s 取得失敗 (%d/%d): %s。%d 秒後に再試行します。",
                    source,
                    channel_id,
                    attempt,
                    self.config.retry_count,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
        return []

    async def _fetch_video_stage_with_retry(self, source: str, video_id: str) -> str:
        for attempt in range(1, self.config.retry_count + 1):
            try:
                return await self.youtube.fetch_video_stage(video_id=video_id)
            except RuntimeError as exc:
                if attempt >= self.config.retry_count:
                    logging.warning(
                        "source=%s video_id=%s 状態取得失敗 (%d/%d): %s。次回周期で再試行します。",
                        source,
                        video_id,
                        attempt,
                        self.config.retry_count,
                        exc,
                    )
                    return YOUTUBE_VIDEO_STAGE_UNKNOWN
                backoff = min(2 * attempt, 8)
                logging.warning(
                    "source=%s video_id=%s 状態取得失敗 (%d/%d): %s。%d 秒後に再試行します。",
                    source,
                    video_id,
                    attempt,
                    self.config.retry_count,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
        return YOUTUBE_VIDEO_STAGE_UNKNOWN

    async def _notify_video(self, video: YouTubeVideo) -> FeedDeliveryReceipt:
        if self.notify_allowed_resolver is not None and not self.notify_allowed_resolver(
            self.config.notify_channel_id
        ):
            logging.info(
                "[youtube_feed] notification skipped by channel policy channel=%s channel_id=%s",
                self.config.notify_channel_id,
                video.channel_id,
            )
            return suppressed_feed_receipt(
                feed_name="youtube_feed",
                item_key=video.video_id,
            )
        channel = self.client.get_channel(self.config.notify_channel_id)
        if channel is None:
            channel = await self.client.fetch_channel(self.config.notify_channel_id)

        message = self._build_notify_message(video)
        nonce = prepare_feed_delivery(
            self.state_store,
            feed_name="youtube_feed",
            item_key=video.video_id,
        )
        sent_message = await send_discord_text(channel.send, message, nonce=nonce)
        return delivered_feed_receipt(nonce=nonce, message=sent_message)

    def _build_notify_message(self, video: YouTubeVideo) -> str:
        channel_name = clamp_external_component(
            video.channel_title or video.channel_id or "YouTube",
            FEED_AUTHOR_MAX_UNITS,
        )
        prefix = f"YouTube: {channel_name} 新しい動画\n"
        title = clamp_external_component(video.title, FEED_TITLE_MAX_UNITS)
        url = clamp_external_component(video.url, FEED_URL_MAX_UNITS)
        lines = [prefix.rstrip()]
        if title:
            lines.append(title)
        lines.append(url)
        return truncate_discord_text("\n".join(lines), DISCORD_MESSAGE_MAX_UNITS)

    async def _sleep_until_next_tick(self) -> None:
        interval = self.config.interval_seconds
        now = time.time()
        sleep_for = interval - (now % interval)
        if sleep_for < 0.5:
            sleep_for += interval
        await asyncio.sleep(sleep_for)
