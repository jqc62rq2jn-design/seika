from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    import discord
except ModuleNotFoundError as exc:
    raise SystemExit(
        "discord.py が見つかりません。`pip install discord.py` を実行してください。"
    ) from exc

try:
    from dotenv import load_dotenv
except ModuleNotFoundError as exc:
    raise SystemExit(
        "python-dotenv が見つかりません。`pip install python-dotenv` を実行してください。"
    ) from exc

from pixiv_feed_lock import PixivFeedLockError, PixivFeedMonitorLock


DISCORD_MESSAGE_MAX_LENGTH = 2000
PIXIV_BASE_URL = "https://www.pixiv.net"
USER_ID_RE = re.compile(r"\d+")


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
    candidates = [v.strip() for v in re.split(r"[\s,]+", raw) if v.strip()]
    seen: set[str] = set()
    result: list[str] = []
    for token in candidates:
        if not USER_ID_RE.fullmatch(token):
            logging.warning("PIXIV_TARGET_USER_IDS に不正な値が含まれています: %s", token)
            continue
        if token in seen:
            continue
        seen.add(token)
        result.append(token)
    return result


@dataclass
class MonitorConfig:
    discord_token: str
    notify_channel_id: int
    target_user_ids: list[str]
    state_path: Path
    interval_seconds: int
    parallelism: int
    max_posts_per_user: int
    max_notified_ids: int
    retry_count: int
    request_timeout_seconds: int
    bootstrap_silent: bool
    lock_path: Path
    user_agent: str
    session_cookie: str

    @classmethod
    def from_env(cls) -> "MonitorConfig":
        load_dotenv(override=True)

        discord_token = first_env("JOIN_TOKEN", "TOKEN")
        if not discord_token:
            raise ValueError("JOIN_TOKEN または TOKEN が未設定です。")

        notify_channel_raw = first_env(
            "PIXIV_FEED_CHANNEL_ID",
            "JOIN_TARGET_CHANNEL_ID",
        )
        if not notify_channel_raw:
            raise ValueError(
                "PIXIV_FEED_CHANNEL_ID / JOIN_TARGET_CHANNEL_ID のいずれかを設定してください。"
            )
        try:
            notify_channel_id = int(notify_channel_raw)
        except ValueError as exc:
            raise ValueError(
                "通知先チャンネルIDが不正です。PIXIV_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID に整数を設定してください。"
            ) from exc

        user_raw = first_env("PIXIV_TARGET_USER_IDS")
        target_user_ids = parse_user_ids(user_raw)
        if not target_user_ids:
            raise ValueError("PIXIV_TARGET_USER_IDS が空です。")

        user_file = first_env("PIXIV_TARGET_USER_IDS_FILE")
        if user_file:
            user_path = Path(user_file)
            if user_path.exists():
                file_users = parse_user_ids(user_path.read_text(encoding="utf-8"))
                if file_users:
                    target_user_ids = file_users

        return cls(
            discord_token=discord_token,
            notify_channel_id=notify_channel_id,
            target_user_ids=target_user_ids,
            state_path=Path(first_env("PIXIV_STATE_PATH", default="data/pixiv_feed_state.json")),
            interval_seconds=env_int("PIXIV_CHECK_INTERVAL_SECONDS", 60, minimum=60),
            parallelism=env_int("PIXIV_PARALLELISM", 4, minimum=1),
            max_posts_per_user=env_int("PIXIV_MAX_POSTS_PER_USER", 20, minimum=5),
            max_notified_ids=env_int("PIXIV_MAX_NOTIFIED_IDS", 500, minimum=100),
            retry_count=env_int("PIXIV_RETRY_COUNT", 2, minimum=1),
            request_timeout_seconds=env_int("PIXIV_REQUEST_TIMEOUT_SECONDS", 15, minimum=5),
            bootstrap_silent=env_bool("PIXIV_BOOTSTRAP_SILENT", True),
            lock_path=Path(first_env("PIXIV_FEED_LOCK_PATH", default="data/.pixiv_feed.lock")),
            user_agent=first_env(
                "PIXIV_USER_AGENT",
                default="Mozilla/5.0 (compatible; seika/1.0; +https://github.com/jqc62rq2jn-design/seika)",
            ),
            session_cookie=first_env("PIXIV_SESSION_COOKIE"),
        )


@dataclass
class PixivWork:
    user_id: str
    illust_id: str
    title: str
    user_name: str
    url: str
    create_date: datetime | None = None


class JsonStateStore:
    def __init__(self, path: Path, max_notified_ids: int) -> None:
        self.path = path
        self.max_notified_ids = max_notified_ids
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state = self._load()
        self.dirty = False

    def _default_state(self) -> dict[str, Any]:
        return {"schema_version": 1, "users": {}}

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default_state()

        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                return self._default_state()
            loaded.setdefault("users", {})
            return loaded
        except json.JSONDecodeError:
            backup = self.path.with_suffix(self.path.suffix + ".broken")
            self.path.replace(backup)
            logging.warning("state ファイルが壊れていたため %s に退避しました。", backup)
            return self._default_state()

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

    def save(self, force: bool = False) -> None:
        if not self.dirty and not force:
            return
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self.state, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        tmp.replace(self.path)
        self.dirty = False


class PixivApiClient:
    def __init__(self, *, timeout_seconds: int, user_agent: str, session_cookie: str) -> None:
        self.timeout_seconds = timeout_seconds
        self.user_agent = user_agent
        self.session_cookie = session_cookie
        self._detail_cache: dict[str, dict[str, Any]] = {}

    async def fetch_latest_works(self, user_id: str, limit: int) -> list[PixivWork]:
        works_latest_url = f"{PIXIV_BASE_URL}/ajax/user/{user_id}/works/latest"
        try:
            data = await self._request_json(works_latest_url)
            works = extract_works_latest(data, user_id)
        except Exception as exc:
            logging.warning("user=%s works/latest 取得失敗: %s", user_id, exc)
            works = []

        if works:
            return works[:limit]

        profile_all_url = f"{PIXIV_BASE_URL}/ajax/user/{user_id}/profile/all"
        data = await self._request_json(profile_all_url)
        ids = extract_profile_all_ids(data)
        works = [
            PixivWork(
                user_id=user_id,
                illust_id=illust_id,
                title="",
                user_name="",
                url=build_illust_url(illust_id),
                create_date=None,
            )
            for illust_id in ids
        ]
        return works[:limit]

    async def fetch_illust_detail(self, illust_id: str) -> dict[str, Any]:
        cached = self._detail_cache.get(illust_id)
        if cached is not None:
            return cached
        detail_url = f"{PIXIV_BASE_URL}/ajax/illust/{illust_id}"
        data = await self._request_json(detail_url)
        body = data.get("body") if isinstance(data, dict) else None
        if not isinstance(body, dict):
            body = {}
        self._detail_cache[illust_id] = body
        return body

    async def _request_json(self, url: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._request_json_sync, url)

    def _request_json_sync(self, url: str) -> dict[str, Any]:
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
            "Referer": PIXIV_BASE_URL + "/",
        }
        if self.session_cookie:
            headers["Cookie"] = self.session_cookie
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code}: {exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"network error: {exc.reason}") from exc

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("JSON decode failed") from exc

        if isinstance(payload, dict) and payload.get("error") is True:
            message = payload.get("message") or "pixiv api error"
            raise RuntimeError(message)
        return payload


class PixivFeedMonitor:
    def __init__(
        self,
        client: discord.Client,
        config: MonitorConfig,
        api: PixivApiClient,
        state_store: JsonStateStore,
    ) -> None:
        self.client = client
        self.config = config
        self.api = api
        self.state_store = state_store
        self.semaphore = asyncio.Semaphore(config.parallelism)
        self.loop_task: asyncio.Task | None = None
        self.started = False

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
            await self.check_all_users()
            self.state_store.save()
            await self._sleep_until_next_tick()

    async def check_all_users(self) -> None:
        tasks = [asyncio.create_task(self._check_user_guarded(user_id)) for user_id in self.config.target_user_ids]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for user_id, result in zip(self.config.target_user_ids, results):
            if isinstance(result, Exception):
                logging.exception("user=%s のチェック中に例外が発生しました: %s", user_id, result)

    async def _check_user_guarded(self, user_id: str) -> None:
        async with self.semaphore:
            await self._check_user(user_id)

    async def _check_user(self, user_id: str) -> None:
        was_bootstrapped = self.state_store.is_bootstrapped(user_id)
        works = await self._fetch_with_retry(user_id)
        if works:
            self.state_store.set_latest_seen(user_id, works[0].illust_id)

        if not self.state_store.is_bootstrapped(user_id):
            if self.config.bootstrap_silent:
                for work in works:
                    self.state_store.add_notified(user_id, work.illust_id)
                self.state_store.set_bootstrapped(user_id, True)
                logging.info("user=%s を初期同期しました。件数=%d", user_id, len(works))
                return
            self.state_store.set_bootstrapped(user_id, True)

        new_works = [work for work in reversed(works) if not self.state_store.has_notified(user_id, work.illust_id)]
        if not new_works:
            if not was_bootstrapped:
                logging.info("user=%s 初回同期後の新着なし", user_id)
            else:
                logging.info("user=%s 新着なし", user_id)
            return

        for work in new_works:
            await self._notify_work(work)
            self.state_store.add_notified(user_id, work.illust_id)

        logging.info("user=%s 新着 %d 件を通知", user_id, len(new_works))

    async def _fetch_with_retry(self, user_id: str) -> list[PixivWork]:
        for attempt in range(1, self.config.retry_count + 1):
            try:
                return await self.api.fetch_latest_works(user_id, self.config.max_posts_per_user)
            except RuntimeError as exc:
                if attempt >= self.config.retry_count:
                    raise RuntimeError(f"fetch 失敗: user={user_id}, retry={attempt}") from exc
                backoff = min(2 * attempt, 8)
                logging.warning(
                    "user=%s 取得失敗 (%d/%d): %s。%d 秒後に再試行します。",
                    user_id,
                    attempt,
                    self.config.retry_count,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
        return []

    async def _notify_work(self, work: PixivWork) -> None:
        if not work.title or not work.user_name:
            detail = await self.api.fetch_illust_detail(work.illust_id)
            work.title = work.title or (detail.get("title") or "")
            work.user_name = work.user_name or (detail.get("userName") or "")
            work.user_id = work.user_id or str(detail.get("userId") or work.user_id)
            work.url = work.url or build_illust_url(work.illust_id)

        channel = self.client.get_channel(self.config.notify_channel_id)
        if channel is None:
            channel = await self.client.fetch_channel(self.config.notify_channel_id)

        message = self._build_notify_message(work)
        await channel.send(message)

    def _build_notify_message(self, work: PixivWork) -> str:
        author = work.user_name or f"user_id={work.user_id}"
        prefix = f"Pixiv: {author} 新規投稿\n"
        body = (work.title or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        url = work.url or build_illust_url(work.illust_id)
        if not body:
            return f"{prefix}{url}"

        suffix = f"\n{url}"
        allowed_body = DISCORD_MESSAGE_MAX_LENGTH - len(prefix) - len(suffix)
        if allowed_body <= 0:
            return f"{prefix}{url}"

        if len(body) > allowed_body:
            if allowed_body == 1:
                body = "…"
            else:
                body = body[: allowed_body - 1].rstrip() + "…"

        return f"{prefix}{body}{suffix}"

    async def _sleep_until_next_tick(self) -> None:
        interval = self.config.interval_seconds
        now = time.time()
        sleep_for = interval - (now % interval)
        if sleep_for < 0.5:
            sleep_for += interval
        await asyncio.sleep(sleep_for)


def build_illust_url(illust_id: str) -> str:
    return f"{PIXIV_BASE_URL}/artworks/{illust_id}"


def _parse_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def extract_works_latest(data: dict[str, Any], fallback_user_id: str) -> list[PixivWork]:
    if not isinstance(data, dict):
        return []
    if data.get("error") is True:
        return []

    body = data.get("body")
    if not isinstance(body, dict):
        return []

    works = body.get("illusts") or body.get("works")
    if works is None:
        return []

    items: list[tuple[PixivWork, datetime | None, int]] = []

    if isinstance(works, dict):
        iterable = works.items()
    elif isinstance(works, list):
        iterable = [(str(idx), value) for idx, value in enumerate(works)]
    else:
        return []

    for key, value in iterable:
        illust_id = str(key)
        if isinstance(value, dict):
            if value.get("id"):
                illust_id = str(value.get("id"))
            elif value.get("illustId"):
                illust_id = str(value.get("illustId"))
            user_id = str(value.get("userId") or fallback_user_id)
            title = str(value.get("title") or "")
            user_name = str(value.get("userName") or value.get("user_name") or "")
            create_date = _parse_datetime(value.get("createDate"))
        else:
            user_id = fallback_user_id
            title = ""
            user_name = ""
            create_date = None

        try:
            illust_numeric = int(illust_id)
        except ValueError:
            illust_numeric = 0
        work = PixivWork(
            user_id=user_id,
            illust_id=illust_id,
            title=title,
            user_name=user_name,
            url=build_illust_url(illust_id),
            create_date=create_date,
        )
        items.append((work, create_date, illust_numeric))

    items.sort(key=lambda item: (item[1] is not None, item[1], item[2]), reverse=True)
    return [work for work, _, _ in items]


def extract_profile_all_ids(data: dict[str, Any]) -> list[str]:
    if not isinstance(data, dict):
        return []
    if data.get("error") is True:
        return []
    body = data.get("body")
    if not isinstance(body, dict):
        return []
    illusts = body.get("illusts")
    if not isinstance(illusts, dict):
        return []
    ids: list[str] = []
    for key in illusts.keys():
        key_str = str(key)
        if not USER_ID_RE.fullmatch(key_str):
            continue
        ids.append(key_str)

    def sort_key(value: str) -> int:
        try:
            return int(value)
        except ValueError:
            return 0

    ids.sort(key=sort_key, reverse=True)
    return ids


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Pixiv feed monitor for Discord (HTTP)")
    return parser


def run_bot(config: MonitorConfig) -> None:
    monitor_lock = PixivFeedMonitorLock(config.lock_path)
    try:
        monitor_lock.acquire()
    except PixivFeedLockError as exc:
        raise RuntimeError(str(exc)) from exc

    intents = discord.Intents.default()
    intents.typing = False
    intents.messages = True
    intents.members = True
    client = discord.Client(intents=intents)
    api = PixivApiClient(
        timeout_seconds=config.request_timeout_seconds,
        user_agent=config.user_agent,
        session_cookie=config.session_cookie,
    )
    state_store = JsonStateStore(config.state_path, config.max_notified_ids)
    monitor = PixivFeedMonitor(client, config, api, state_store)

    @client.event
    async def on_ready() -> None:
        await monitor.start_once()

    async def runner() -> None:
        try:
            await client.start(config.discord_token)
        finally:
            await monitor.stop()
            state_store.save(force=True)
            monitor_lock.release()

    asyncio.run(runner())


if __name__ == "__main__":
    parser = build_parser()
    parser.parse_args()
    run_bot(MonitorConfig.from_env())
