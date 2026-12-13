from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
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
from safe_http import safe_urlopen
from pixiv_proxy_transport import fetch_pixiv_proxy_payload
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


PIXIV_BASE_URL = "https://www.pixiv.net"
PIXIV_ALLOWED_HOSTS = frozenset({"www.pixiv.net"})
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


def parse_user_ids(raw: str) -> list[str]:
    parts = [part.strip() for part in raw.replace("\n", ",").split(",")]
    seen: set[str] = set()
    result: list[str] = []
    for part in parts:
        if not part:
            continue
        if not part.isdigit():
            continue
        if part in seen:
            continue
        seen.add(part)
        result.append(part)
    return result


def extract_profile_all_ids(data: dict[str, Any], *, include_manga: bool = False) -> list[str]:
    body = data.get("body") or {}
    illusts = body.get("illusts") or {}
    manga = body.get("manga") or {}
    ids: list[str] = []
    if isinstance(illusts, dict):
        ids.extend(str(key) for key in illusts.keys())
    if include_manga and isinstance(manga, dict):
        ids.extend(str(key) for key in manga.keys())
    normalized = {value for value in ids if value.isdigit()}
    return sorted(normalized, key=lambda v: int(v), reverse=True)


def extract_works_latest(data: dict[str, Any], user_id: str) -> list["PixivWork"]:
    body = data.get("body") or {}
    works = body.get("illusts") or {}
    results: list[PixivWork] = []
    if not isinstance(works, dict):
        return results
    for illust_id, payload in works.items():
        if not str(illust_id).isdigit():
            continue
        if not isinstance(payload, dict):
            payload = {}
        created_at = PixivClient._parse_datetime_static(str(payload.get("createDate") or ""))
        results.append(
            PixivWork(
                user_id=str(payload.get("userId") or user_id),
                illust_id=str(illust_id),
                url=f"{PIXIV_BASE_URL}/artworks/{illust_id}",
                title=str(payload.get("title") or ""),
                user_name=str(payload.get("userName") or ""),
                created_at=created_at,
            )
        )
    results.sort(key=lambda w: w.created_at, reverse=True)
    return results


@dataclass
class MonitorConfig:
    notify_channel_id: int
    target_user_ids: list[str]
    state_path: Path
    interval_seconds: int
    max_posts_per_user: int
    max_notified_ids: int
    retry_count: int
    request_timeout_seconds: int
    bootstrap_silent: bool
    sync_on_start_only: bool
    include_manga: bool
    max_scan_ids: int
    lock_path: Path
    proxy_dns_enabled: bool = False

    @classmethod
    def from_env(cls) -> "MonitorConfig":
        load_dotenv()

        notify_channel_raw = first_env(
            "PIXIV_FEED_CHANNEL_ID",
            "JOIN_TARGET_CHANNEL_ID",
        )
        if not notify_channel_raw:
            raise ValueError("PIXIV_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID を設定してください。")
        try:
            notify_channel_id = int(notify_channel_raw)
        except ValueError as exc:
            raise ValueError(
                "通知先チャンネルIDが不正です。PIXIV_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID に整数を設定してください。"
            ) from exc

        raw_user_ids = first_env("PIXIV_TARGET_USER_IDS")
        target_user_ids = parse_user_ids(raw_user_ids)
        if not target_user_ids:
            raise ValueError("PIXIV_TARGET_USER_IDS が空です。")

        return cls(
            notify_channel_id=notify_channel_id,
            target_user_ids=target_user_ids,
            state_path=Path(first_env("PIXIV_STATE_PATH", default="data/pixiv_feed_state.json")),
            interval_seconds=env_int("PIXIV_CHECK_INTERVAL_SECONDS", 60, minimum=60),
            max_posts_per_user=env_int("PIXIV_MAX_POSTS_PER_USER", 20, minimum=5),
            max_notified_ids=env_int("PIXIV_MAX_NOTIFIED_IDS", 500, minimum=100),
            retry_count=env_int("PIXIV_RETRY_COUNT", 2, minimum=1),
            request_timeout_seconds=env_int("PIXIV_REQUEST_TIMEOUT_SECONDS", 15, minimum=5),
            bootstrap_silent=env_bool("PIXIV_BOOTSTRAP_SILENT", True),
            sync_on_start_only=env_bool("PIXIV_SYNC_ON_START_ONLY", True),
            include_manga=env_bool("PIXIV_INCLUDE_MANGA", True),
            max_scan_ids=env_int("PIXIV_MAX_SCAN_IDS", 120, minimum=20),
            lock_path=Path(first_env("PIXIV_FEED_LOCK_PATH", default="data/.pixiv_feed.lock")),
            proxy_dns_enabled=env_bool("PIXIV_PROXY_DNS_ENABLED", False),
        )


@dataclass
class PixivWork:
    user_id: str
    illust_id: str
    url: str
    title: str
    user_name: str
    created_at: datetime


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
            "users": {},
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
                collection_key="users",
            ),
            validator=lambda state: validate_target_feed_state(
                state,
                collection_key="users",
            ),
            file_label="Pixiv feed state",
        )

    def ensure_user(self, user_id: str) -> dict[str, Any]:
        users = self.state.setdefault("users", {})
        user = users.setdefault(
            user_id,
            {"bootstrapped": False, "latest_seen_id": None, "notified_ids": []},
        )
        user.setdefault("bootstrapped", False)
        user.setdefault("latest_seen_id", None)
        user.setdefault("notified_ids", [])
        return user

    def is_bootstrapped(self, user_id: str) -> bool:
        return bool(self.ensure_user(user_id)["bootstrapped"])

    def set_bootstrapped(self, user_id: str, value: bool) -> None:
        self.ensure_user(user_id)["bootstrapped"] = value
        self.dirty = True

    def has_notified(self, user_id: str, illust_id: str) -> bool:
        return illust_id in self.ensure_user(user_id)["notified_ids"]

    def add_notified(self, user_id: str, illust_id: str) -> None:
        user = self.ensure_user(user_id)
        notified_ids = user["notified_ids"]
        if illust_id in notified_ids:
            return
        notified_ids.append(illust_id)
        if len(notified_ids) > self.max_notified_ids:
            user["notified_ids"] = notified_ids[-self.max_notified_ids :]
        self.dirty = True

    def set_latest_seen(self, user_id: str, illust_id: str | None) -> None:
        user = self.ensure_user(user_id)
        if user.get("latest_seen_id") != illust_id:
            user["latest_seen_id"] = illust_id
            self.dirty = True

    def latest_seen_id(self, user_id: str) -> str | None:
        latest_seen_id = self.ensure_user(user_id).get("latest_seen_id")
        return str(latest_seen_id) if latest_seen_id else None

    def save(self, force: bool = False) -> None:
        if not self.dirty and not force:
            return
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        self.dirty = False


class PixivClient:
    def __init__(
        self,
        *,
        timeout_seconds: int,
        include_manga: bool,
        max_scan_ids: int,
        proxy_dns_enabled: bool = False,
        allowed_user_ids: tuple[str, ...] = (),
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.include_manga = include_manga
        self.max_scan_ids = max_scan_ids
        self.proxy_dns_enabled = proxy_dns_enabled
        self.allowed_user_ids = frozenset(allowed_user_ids)

    def _headers(self, referer: str) -> dict[str, str]:
        return {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Accept-Language": "ja,en-US;q=0.7,en;q=0.3",
            "Referer": referer,
        }

    async def fetch_user_work_ids(self, user_id: str) -> list[str]:
        url = f"{PIXIV_BASE_URL}/ajax/user/{user_id}/profile/all"
        referer = f"{PIXIV_BASE_URL}/users/{user_id}/illustrations"
        data = await self._fetch_json(url, headers=self._headers(referer))
        ids = extract_profile_all_ids(data, include_manga=self.include_manga)
        return ids[: self.max_scan_ids]

    async def fetch_illust_detail(self, illust_id: str) -> PixivWork | None:
        url = f"{PIXIV_BASE_URL}/ajax/illust/{illust_id}"
        referer = f"{PIXIV_BASE_URL}/artworks/{illust_id}"
        data = await self._fetch_json(url, headers=self._headers(referer))
        body = data.get("body")
        if not isinstance(body, dict):
            return None
        user_id = str(body.get("userId") or "")
        user_name = str(body.get("userName") or "")
        title = str(body.get("title") or "")
        create_date = str(body.get("createDate") or "")
        created_at = self._parse_datetime(create_date)
        return PixivWork(
            user_id=user_id,
            illust_id=str(illust_id),
            url=f"{PIXIV_BASE_URL}/artworks/{illust_id}",
            title=title,
            user_name=user_name,
            created_at=created_at,
        )

    async def _fetch_json(self, url: str, headers: dict[str, str]) -> dict[str, Any]:
        def _do_request() -> dict[str, Any]:
            req = Request(url, headers=headers)
            try:
                if self.proxy_dns_enabled:
                    payload = fetch_pixiv_proxy_payload(
                        req,
                        timeout=self.timeout_seconds,
                        allowed_user_ids=self.allowed_user_ids,
                    )
                else:
                    with safe_urlopen(
                        req,
                        timeout=self.timeout_seconds,
                        allowed_hosts=PIXIV_ALLOWED_HOSTS,
                    ) as resp:
                        payload = read_limited_response(resp, label="pixiv api response")
            except HTTPError as exc:
                raise RuntimeError(f"HTTP {exc.code} {exc.reason}: {url}") from exc
            except URLError as exc:
                raise RuntimeError(f"URL error: {exc.reason}: {url}") from exc

            try:
                data = json.loads(payload.decode("utf-8"))
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"JSON decode failed: {url}") from exc
            if isinstance(data, dict) and data.get("error"):
                message = data.get("message") or "unknown error"
                raise RuntimeError(f"Pixiv API error: {message}")
            if not isinstance(data, dict):
                raise RuntimeError("Pixiv API response is not a dict")
            return data

        return await asyncio.to_thread(_do_request)

    def _parse_datetime(self, raw: str) -> datetime:
        return self._parse_datetime_static(raw)

    @staticmethod
    def _parse_datetime_static(raw: str) -> datetime:
        if not raw:
            return FALLBACK_PUBLISHED_AT
        try:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            return FALLBACK_PUBLISHED_AT


class PixivFeedMonitor:
    def __init__(
        self,
        client: discord.Client,
        config: MonitorConfig,
        pixiv: PixivClient,
        state_store: JsonStateStore,
        notify_allowed_resolver: Callable[[int], bool] | None = None,
    ) -> None:
        self.client = client
        self.config = config
        self.pixiv = pixiv
        self.state_store = state_store
        self.semaphore = asyncio.Semaphore(4)
        self.delivery_lock = asyncio.Lock()
        self.loop_task: asyncio.Task | None = None
        self.started = False
        self.startup_synced_users: set[str] = set()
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
        self.started = True
        self.loop_task = asyncio.create_task(self._run_loop(), name="pixiv-feed-monitor")

    async def stop(self) -> None:
        if self.loop_task:
            self.loop_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.loop_task

    async def _run_loop(self) -> None:
        while True:
            try:
                await self.check_all_users()
                self.state_store.save()
                await self._sleep_until_next_tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.failure_count += 1
                self.consecutive_failures += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                self.last_error_at = datetime.now(timezone.utc)
                self.degraded_targets = tuple(self.config.target_user_ids)
                raise

    async def check_all_users(self) -> None:
        tasks = [asyncio.create_task(self._check_user_guarded(user_id)) for user_id in self.config.target_user_ids]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        failed_users: list[str] = []
        for user_id, result in zip(self.config.target_user_ids, results):
            if isinstance(result, Exception):
                failed_users.append(user_id)
                self._record_target_failure(user_id, result)
                log_target_exception("user_id", user_id, result)
                continue
            self._record_target_success(user_id)
        if failed_users:
            first_error = next(result for result in results if isinstance(result, Exception))
            self.failure_count += 1
            self.consecutive_failures += 1
            self.last_error = f"{type(first_error).__name__}: {first_error}"
            self.last_error_at = datetime.now(timezone.utc)
            self.degraded_targets = tuple(failed_users)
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

    async def _check_user_guarded(self, user_id: str) -> None:
        async with self.semaphore:
            await self._check_user(user_id)

    async def _check_user(self, user_id: str) -> None:
        works = await self._fetch_with_retry(user_id)
        await self._process_batch(user_id, works)
        # Another user's checkpoint may persist our state while we are sending.
        if works:
            self.state_store.set_latest_seen(user_id, works[0].illust_id)

    async def _process_batch(self, user_id: str, works: list[PixivWork]) -> None:
        startup_sync_pending = user_id not in self.startup_synced_users
        was_bootstrapped = self.state_store.is_bootstrapped(user_id)
        previous_latest_seen_id = self.state_store.latest_seen_id(user_id)

        if not self.state_store.is_bootstrapped(user_id):
            if self.config.bootstrap_silent:
                for work in works:
                    if has_pending_feed_delivery(
                        self.state_store,
                        feed_name="pixiv_feed",
                        item_key=work.illust_id,
                    ):
                        continue
                    self.state_store.add_notified(user_id, work.illust_id)
                self.state_store.set_bootstrapped(user_id, True)
                self.startup_synced_users.add(user_id)
                logging.info("user_id=%s を初期同期しました。件数=%d", user_id, len(works))
                return
            self.state_store.set_bootstrapped(user_id, True)

        if was_bootstrapped and self.config.sync_on_start_only and startup_sync_pending:
            known_works, pending_works = split_startup_sync_items(
                works,
                latest_seen_id=previous_latest_seen_id,
                id_getter=lambda work: work.illust_id,
            )
            for work in known_works:
                if has_pending_feed_delivery(
                    self.state_store,
                    feed_name="pixiv_feed",
                    item_key=work.illust_id,
                ):
                    continue
                self.state_store.add_notified(user_id, work.illust_id)
            self.startup_synced_users.add(user_id)
            logging.info(
                "user_id=%s を起動時同期しました。件数=%d 既知=%d 通知候補=%d",
                user_id,
                len(works),
                len(known_works),
                len(pending_works),
            )

        new_works = [work for work in reversed(works) if not self.state_store.has_notified(user_id, work.illust_id)]
        self.startup_synced_users.add(user_id)
        if not new_works:
            logging.info("user_id=%s 新着なし", user_id)
            return

        for work in new_works:
            async with self.delivery_lock:
                receipt = await self._notify_work(work)
                checkpoint_feed_delivery(
                    self.state_store,
                    feed_name="pixiv_feed",
                    item_key=work.illust_id,
                    mark_notified=lambda illust_id=work.illust_id: self.state_store.add_notified(
                        user_id,
                        illust_id,
                    ),
                    receipt=receipt,
                    max_receipts=self.config.max_notified_ids,
                )

        logging.info("user_id=%s 新着 %d 件を通知", user_id, len(new_works))

    async def _fetch_with_retry(self, user_id: str) -> list[PixivWork]:
        for attempt in range(1, self.config.retry_count + 1):
            try:
                return await self._fetch_recent_works(user_id)
            except RuntimeError as exc:
                if attempt >= self.config.retry_count:
                    raise RuntimeError(f"fetch 失敗: user_id={user_id}, retry={attempt}") from exc
                backoff = min(2 * attempt, 8)
                logging.warning(
                    "user_id=%s 取得失敗 (%d/%d): %s。%d 秒後に再試行します。",
                    user_id,
                    attempt,
                    self.config.retry_count,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
        return []

    async def _fetch_recent_works(self, user_id: str) -> list[PixivWork]:
        ids = await self.pixiv.fetch_user_work_ids(user_id)
        if not ids:
            return []
        work_details: list[PixivWork] = []
        for illust_id in ids:
            detail = await self.pixiv.fetch_illust_detail(illust_id)
            if detail is None:
                continue
            if detail.user_id and detail.user_id != user_id:
                continue
            work_details.append(detail)
        if not work_details:
            return []
        work_details.sort(key=lambda w: w.created_at, reverse=True)
        return work_details[: self.config.max_posts_per_user]

    async def _notify_work(self, work: PixivWork) -> FeedDeliveryReceipt:
        if self.notify_allowed_resolver is not None and not self.notify_allowed_resolver(
            self.config.notify_channel_id
        ):
            logging.info(
                "[pixiv_feed] notification skipped by channel policy channel=%s user_id=%s",
                self.config.notify_channel_id,
                work.user_id,
            )
            return suppressed_feed_receipt(
                feed_name="pixiv_feed",
                item_key=work.illust_id,
            )
        channel = self.client.get_channel(self.config.notify_channel_id)
        if channel is None:
            channel = await self.client.fetch_channel(self.config.notify_channel_id)

        message = self._build_notify_message(work)
        nonce = prepare_feed_delivery(
            self.state_store,
            feed_name="pixiv_feed",
            item_key=work.illust_id,
        )
        sent_message = await send_discord_text(channel.send, message, nonce=nonce)
        return delivered_feed_receipt(nonce=nonce, message=sent_message)

    def _build_notify_message(self, work: PixivWork) -> str:
        name = clamp_external_component(
            work.user_name or work.user_id or "Pixiv",
            FEED_AUTHOR_MAX_UNITS,
        )
        prefix = f"Pixiv: {name} 新規投稿\n"
        title = clamp_external_component(work.title, FEED_TITLE_MAX_UNITS)
        url = clamp_external_component(work.url, FEED_URL_MAX_UNITS)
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
