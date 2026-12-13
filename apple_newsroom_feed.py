from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request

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
    migrate_single_feed_state,
    validate_single_feed_state,
)

try:
    import discord
except ModuleNotFoundError as exc:
    raise SystemExit(
        "discord.py が見つかりません。`pip install discord.py` を実行してください。"
    ) from exc

from discord_output import (
    DISCORD_MESSAGE_MAX_UNITS,
    FEED_CATEGORY_MAX_UNITS,
    FEED_SUMMARY_MAX_UNITS,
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


APPLE_NEWSROOM_DEFAULT_FEED_URL = "https://www.apple.com/jp/newsroom/rss-feed.rss"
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


def clean_text(value: str) -> str:
    return " ".join((value or "").replace("\r", "\n").split())


@dataclass
class MonitorConfig:
    notify_channel_id: int
    feed_url: str
    state_path: Path
    interval_seconds: int
    max_articles: int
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
            "APPLE_NEWSROOM_FEED_CHANNEL_ID",
            "JOIN_TARGET_CHANNEL_ID",
        )
        if not notify_channel_raw:
            raise ValueError(
                "APPLE_NEWSROOM_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID を設定してください。"
            )
        try:
            notify_channel_id = int(notify_channel_raw)
        except ValueError as exc:
            raise ValueError(
                "通知先チャンネルIDが不正です。APPLE_NEWSROOM_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID に整数を設定してください。"
            ) from exc

        feed_url = first_env(
            "APPLE_NEWSROOM_FEED_URL",
            default=APPLE_NEWSROOM_DEFAULT_FEED_URL,
        )
        if not feed_url:
            raise ValueError("APPLE_NEWSROOM_FEED_URL が空です。")

        return cls(
            notify_channel_id=notify_channel_id,
            feed_url=feed_url,
            state_path=Path(
                first_env(
                    "APPLE_NEWSROOM_STATE_PATH",
                    default="data/apple_newsroom_feed_state.json",
                )
            ),
            interval_seconds=env_int(
                "APPLE_NEWSROOM_CHECK_INTERVAL_SECONDS",
                900,
                minimum=60,
            ),
            max_articles=env_int("APPLE_NEWSROOM_MAX_ARTICLES", 20, minimum=5),
            max_notified_ids=env_int("APPLE_NEWSROOM_MAX_NOTIFIED_IDS", 500, minimum=100),
            retry_count=env_int("APPLE_NEWSROOM_RETRY_COUNT", 2, minimum=1),
            request_timeout_seconds=env_int(
                "APPLE_NEWSROOM_REQUEST_TIMEOUT_SECONDS",
                15,
                minimum=5,
            ),
            bootstrap_silent=env_bool("APPLE_NEWSROOM_BOOTSTRAP_SILENT", True),
            sync_on_start_only=env_bool("APPLE_NEWSROOM_SYNC_ON_START_ONLY", True),
            lock_path=Path(
                first_env(
                    "APPLE_NEWSROOM_FEED_LOCK_PATH",
                    default="data/.apple_newsroom_feed.lock",
                )
            ),
        )


@dataclass
class AppleNewsroomArticle:
    article_id: str
    title: str
    url: str
    published_at: datetime
    category: str
    summary: str
    image_url: str


def parse_feed_articles(xml_text: str, *, limit: int) -> list[AppleNewsroomArticle]:
    if not xml_text.strip():
        return []

    root = parse_remote_xml(xml_text)
    ns = {"atom": "http://www.w3.org/2005/Atom"}

    articles: list[AppleNewsroomArticle] = []
    for entry in root.findall("atom:entry", ns):
        article_id = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        updated_raw = (entry.findtext("atom:updated", default="", namespaces=ns) or "").strip()
        content = (entry.findtext("atom:content", default="", namespaces=ns) or "").strip()
        summary = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip()

        category = ""
        for category_node in entry.findall("atom:category", ns):
            category = (category_node.get("term") or "").strip()
            if category:
                break

        article_url = ""
        image_url = ""
        for link in entry.findall("atom:link", ns):
            href = (link.get("href") or "").strip()
            if not href:
                continue
            rel = (link.get("rel") or "").strip()
            if rel == "enclosure" and not image_url:
                image_url = href
                continue
            if rel == "alternate" or (not rel and not article_url):
                article_url = href

        article_key = article_id or article_url
        if not article_key:
            continue
        if not article_url:
            article_url = article_key

        articles.append(
            AppleNewsroomArticle(
                article_id=article_key,
                title=title,
                url=article_url,
                published_at=parse_datetime(updated_raw),
                category=category,
                summary=content or summary,
                image_url=image_url,
            )
        )

    articles.sort(key=lambda item: item.published_at, reverse=True)
    return articles[:limit]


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
            "bootstrapped": False,
            "latest_seen_id": None,
            "notified_ids": [],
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
            migrator=migrate_single_feed_state,
            validator=validate_single_feed_state,
            file_label="Apple Newsroom feed state",
        )

    def is_bootstrapped(self) -> bool:
        return bool(self.state.get("bootstrapped"))

    def set_bootstrapped(self, value: bool) -> None:
        self.state["bootstrapped"] = value
        self.dirty = True

    def has_notified(self, article_id: str) -> bool:
        return article_id in self.state.get("notified_ids", [])

    def add_notified(self, article_id: str) -> None:
        notified_ids = self.state.setdefault("notified_ids", [])
        if article_id in notified_ids:
            return
        notified_ids.append(article_id)
        if len(notified_ids) > self.max_notified_ids:
            self.state["notified_ids"] = notified_ids[-self.max_notified_ids :]
        self.dirty = True

    def set_latest_seen(self, article_id: str | None) -> None:
        if self.state.get("latest_seen_id") != article_id:
            self.state["latest_seen_id"] = article_id
            self.dirty = True

    def latest_seen_id(self) -> str | None:
        latest_seen_id = self.state.get("latest_seen_id")
        return str(latest_seen_id) if latest_seen_id else None

    def save(self, force: bool = False) -> None:
        if not self.dirty and not force:
            return
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        self.dirty = False


class AppleNewsroomClient:
    def __init__(self, *, timeout_seconds: int) -> None:
        self.timeout_seconds = timeout_seconds

    async def fetch_recent_articles(
        self,
        *,
        feed_url: str,
        limit: int,
    ) -> list[AppleNewsroomArticle]:
        xml_text = await self._fetch_text(
            feed_url,
            accept="application/atom+xml,application/xml,text/xml,*/*",
        )
        if is_html_document(xml_text):
            raise RuntimeError(f"unexpected HTML payload: {feed_url}")
        try:
            return parse_feed_articles(xml_text, limit=limit)
        except ET.ParseError as exc:
            raise RuntimeError(f"feed parse error: {feed_url}") from exc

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
                    payload = read_limited_response(resp, label="apple newsroom feed response")
            except HTTPError as exc:
                raise RuntimeError(f"HTTP {exc.code} {exc.reason}: {url}") from exc
            except URLError as exc:
                raise RuntimeError(f"URL error: {exc.reason}: {url}") from exc
            return payload.decode("utf-8", errors="replace")

        return await asyncio.to_thread(_do_request)


class AppleNewsroomFeedMonitor:
    def __init__(
        self,
        client: discord.Client,
        config: MonitorConfig,
        apple_newsroom: AppleNewsroomClient,
        state_store: JsonStateStore,
        notify_allowed_resolver: Callable[[int], bool] | None = None,
    ) -> None:
        self.client = client
        self.config = config
        self.apple_newsroom = apple_newsroom
        self.state_store = state_store
        self.loop_task: asyncio.Task | None = None
        self.started = False
        self.startup_synced = False
        self.notify_allowed_resolver = notify_allowed_resolver
        self.last_success_at: datetime | None = None
        self.last_error = ""
        self.last_error_at: datetime | None = None
        self.consecutive_failures = 0
        self.degraded_targets: tuple[str, ...] = ()
        self.failure_count = 0

    async def start_once(self) -> None:
        if self.started:
            return
        ensure_remote_xml_parser_safe()
        self.started = True
        self.loop_task = asyncio.create_task(
            self._run_loop(),
            name="apple-newsroom-feed-monitor",
        )

    async def stop(self) -> None:
        if self.loop_task:
            self.loop_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.loop_task

    async def _run_loop(self) -> None:
        while True:
            try:
                await self.check_feed()
                self.state_store.save()
                self.consecutive_failures = 0
                self.degraded_targets = ()
                self.last_success_at = datetime.now(timezone.utc)
                await self._sleep_until_next_tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.failure_count += 1
                self.consecutive_failures += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                self.last_error_at = datetime.now(timezone.utc)
                self.degraded_targets = (self.config.feed_url,)
                raise

    async def check_feed(self) -> None:
        articles = await self._fetch_with_retry()
        await self._process_batch(articles)
        # Only a fully processed batch may advance the restart cursor.
        if articles:
            self.state_store.set_latest_seen(articles[0].article_id)

    async def _process_batch(self, articles: list[AppleNewsroomArticle]) -> None:
        was_bootstrapped = self.state_store.is_bootstrapped()
        previous_latest_seen_id = self.state_store.latest_seen_id()

        if not self.state_store.is_bootstrapped():
            if self.config.bootstrap_silent:
                for article in articles:
                    if has_pending_feed_delivery(
                        self.state_store,
                        feed_name="apple_newsroom_feed",
                        item_key=article.article_id,
                    ):
                        continue
                    self.state_store.add_notified(article.article_id)
                self.state_store.set_bootstrapped(True)
                self.startup_synced = True
                logging.info(
                    "apple_newsroom_feed 初期同期しました。件数=%d feed=%s",
                    len(articles),
                    self.config.feed_url,
                )
                return
            self.state_store.set_bootstrapped(True)

        if was_bootstrapped and self.config.sync_on_start_only and not self.startup_synced:
            known_articles, pending_articles = split_startup_sync_items(
                articles,
                latest_seen_id=previous_latest_seen_id,
                id_getter=lambda article: article.article_id,
            )
            for article in known_articles:
                if has_pending_feed_delivery(
                    self.state_store,
                    feed_name="apple_newsroom_feed",
                    item_key=article.article_id,
                ):
                    continue
                self.state_store.add_notified(article.article_id)
            self.startup_synced = True
            logging.info(
                "apple_newsroom_feed 起動時同期しました。件数=%d 既知=%d 通知候補=%d feed=%s",
                len(articles),
                len(known_articles),
                len(pending_articles),
                self.config.feed_url,
            )

        new_articles = [
            article
            for article in reversed(articles)
            if not self.state_store.has_notified(article.article_id)
        ]
        self.startup_synced = True
        if not new_articles:
            logging.info("apple_newsroom_feed 新着なし feed=%s", self.config.feed_url)
            return

        for article in new_articles:
            receipt = await self._notify_article(article)
            checkpoint_feed_delivery(
                self.state_store,
                feed_name="apple_newsroom_feed",
                item_key=article.article_id,
                mark_notified=lambda article_id=article.article_id: self.state_store.add_notified(
                    article_id
                ),
                receipt=receipt,
                max_receipts=self.config.max_notified_ids,
            )

        logging.info(
            "apple_newsroom_feed 新着 %d 件を通知 feed=%s",
            len(new_articles),
            self.config.feed_url,
        )

    async def _fetch_with_retry(self) -> list[AppleNewsroomArticle]:
        for attempt in range(1, self.config.retry_count + 1):
            try:
                return await self.apple_newsroom.fetch_recent_articles(
                    feed_url=self.config.feed_url,
                    limit=self.config.max_articles,
                )
            except RuntimeError as exc:
                if attempt >= self.config.retry_count:
                    raise RuntimeError(
                        f"feed fetch 失敗: feed={self.config.feed_url}, retry={attempt}"
                    ) from exc
                backoff = min(2 * attempt, 8)
                logging.warning(
                    "feed=%s 取得失敗 (%d/%d): %s。%d 秒後に再試行します。",
                    self.config.feed_url,
                    attempt,
                    self.config.retry_count,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
        return []

    async def _notify_article(self, article: AppleNewsroomArticle) -> FeedDeliveryReceipt:
        if self.notify_allowed_resolver is not None and not self.notify_allowed_resolver(
            self.config.notify_channel_id
        ):
            logging.info(
                "[apple_newsroom_feed] notification skipped by channel policy channel=%s article_id=%s",
                self.config.notify_channel_id,
                article.article_id,
            )
            return suppressed_feed_receipt(
                feed_name="apple_newsroom_feed",
                item_key=article.article_id,
            )
        channel = self.client.get_channel(self.config.notify_channel_id)
        if channel is None:
            channel = await self.client.fetch_channel(self.config.notify_channel_id)

        message = self._build_notify_message(article)
        nonce = prepare_feed_delivery(
            self.state_store,
            feed_name="apple_newsroom_feed",
            item_key=article.article_id,
        )
        sent_message = await send_discord_text(channel.send, message, nonce=nonce)
        return delivered_feed_receipt(nonce=nonce, message=sent_message)

    def _build_notify_message(self, article: AppleNewsroomArticle) -> str:
        header = "Apple Newsroom"
        category = clamp_external_component(article.category, FEED_CATEGORY_MAX_UNITS)
        if category:
            header = f"{header}: {category}"

        url = clamp_external_component(article.url, FEED_URL_MAX_UNITS)
        title = clamp_external_component(article.title, FEED_TITLE_MAX_UNITS)
        summary = clamp_external_component(article.summary, FEED_SUMMARY_MAX_UNITS)
        lines = [header]
        if title:
            lines.append(title)
        if title and summary:
            lines.append(summary)
        lines.append(url)
        return truncate_discord_text("\n".join(lines), DISCORD_MESSAGE_MAX_UNITS)

    async def _sleep_until_next_tick(self) -> None:
        interval = self.config.interval_seconds
        now = time.time()
        sleep_for = interval - (now % interval)
        if sleep_for < 0.5:
            sleep_for += interval
        await asyncio.sleep(sleep_for)
