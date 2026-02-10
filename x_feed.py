import argparse
import asyncio
import json
import logging
import os
import re
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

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

try:
    from playwright.async_api import BrowserContext
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    from playwright.async_api import async_playwright
except ModuleNotFoundError as exc:
    raise SystemExit(
        "playwright が見つかりません。`pip install playwright && playwright install chromium` を実行してください。"
    ) from exc

from x_feed_lock import XFeedLockError, XFeedMonitorLock


STATUS_URL_RE = re.compile(r"https?://(?:www\.)?x\.com/([^/]+)/status/(\d+)")
REPLY_HINT_RE = re.compile(r"(Replying to|返信先)", re.IGNORECASE)
PINNED_HINTS = ("Pinned", "固定")
DISCORD_MESSAGE_MAX_LENGTH = 2000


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


def normalize_handle(handle: str) -> str:
    return handle.strip().lstrip("@").lower()


def parse_accounts(raw: str) -> list[str]:
    candidates = [normalize_handle(v) for v in re.split(r"[\s,]+", raw) if v.strip()]
    seen = set()
    result = []
    for handle in candidates:
        if handle and handle not in seen:
            seen.add(handle)
            result.append(handle)
    return result


def x_to_fxtwitter(url: str) -> str:
    return re.sub(r"^https?://(?:www\.)?x\.com", "https://fxtwitter.com", url)


@dataclass
class MonitorConfig:
    discord_token: str
    notify_channel_id: int
    target_accounts: list[str]
    state_path: Path
    user_data_dir: Path
    headless: bool
    interval_seconds: int
    parallelism: int
    max_posts_per_account: int
    max_notified_ids: int
    retry_count: int
    navigation_timeout_ms: int
    bootstrap_silent: bool
    sync_on_start_only: bool
    include_replies: bool
    include_pinned: bool
    use_fxtwitter: bool
    lock_path: Path

    @classmethod
    def from_env(cls) -> "MonitorConfig":
        load_dotenv(override=True)

        discord_token = first_env("JOIN_TOKEN", "TOKEN")
        if not discord_token:
            raise ValueError("JOIN_TOKEN または TOKEN が未設定です。")

        notify_channel_raw = first_env(
            "TWITTER_FEED_CHANNEL_ID",
            "X_FEED_CHANNEL_ID",
            "JOIN_TARGET_CHANNEL_ID",
        )
        if not notify_channel_raw:
            raise ValueError(
                "TWITTER_FEED_CHANNEL_ID / X_FEED_CHANNEL_ID / JOIN_TARGET_CHANNEL_ID のいずれかを設定してください。"
            )
        try:
            notify_channel_id = int(notify_channel_raw)
        except ValueError as exc:
            raise ValueError(
                "通知先チャンネルIDが不正です。TWITTER_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID に整数を設定してください。"
            ) from exc

        account_raw = first_env("X_TARGET_USERS", "TWITTER_TARGET_USERS", default="elonmusk")
        target_accounts = parse_accounts(account_raw)
        if not target_accounts:
            raise ValueError("X_TARGET_USERS が空です。")

        account_file = first_env("X_TARGET_USERS_FILE", "TWITTER_TARGET_USERS_FILE")
        if account_file:
            account_path = Path(account_file)
            if account_path.exists():
                file_accounts = parse_accounts(account_path.read_text(encoding="utf-8"))
                if file_accounts:
                    target_accounts = file_accounts

        return cls(
            discord_token=discord_token,
            notify_channel_id=notify_channel_id,
            target_accounts=target_accounts,
            state_path=Path(first_env("X_STATE_PATH", default="x_feed_state.json")),
            user_data_dir=Path(first_env("X_USER_DATA_DIR", default=".playwright/x-feed-user-data")),
            headless=env_bool("X_HEADLESS", True),
            interval_seconds=env_int("X_CHECK_INTERVAL_SECONDS", 60, minimum=10),
            parallelism=env_int("X_PARALLELISM", 4, minimum=1),
            max_posts_per_account=env_int("X_MAX_POSTS_PER_ACCOUNT", 20, minimum=5),
            max_notified_ids=env_int("X_MAX_NOTIFIED_IDS", 500, minimum=100),
            retry_count=env_int("X_RETRY_COUNT", 2, minimum=1),
            navigation_timeout_ms=env_int("X_NAVIGATION_TIMEOUT_MS", 20000, minimum=5000),
            bootstrap_silent=env_bool("X_BOOTSTRAP_SILENT", True),
            sync_on_start_only=env_bool("X_SYNC_ON_START_ONLY", True),
            include_replies=env_bool("X_INCLUDE_REPLIES", False),
            include_pinned=env_bool("X_INCLUDE_PINNED", False),
            use_fxtwitter=env_bool("X_USE_FXTWITTER", True),
            lock_path=Path(first_env("X_FEED_LOCK_PATH", default=".x_feed.lock")),
        )


@dataclass
class Tweet:
    account: str
    tweet_id: str
    url: str
    text: str
    is_reply: bool
    is_pinned: bool


class JsonStateStore:
    def __init__(self, path: Path, max_notified_ids: int) -> None:
        self.path = path
        self.max_notified_ids = max_notified_ids
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state = self._load()
        self.dirty = False

    def _default_state(self) -> dict[str, Any]:
        return {"schema_version": 1, "accounts": {}}

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default_state()

        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                return self._default_state()
            loaded.setdefault("accounts", {})
            return loaded
        except json.JSONDecodeError:
            backup = self.path.with_suffix(self.path.suffix + ".broken")
            self.path.replace(backup)
            logging.warning("state ファイルが壊れていたため %s に退避しました。", backup)
            return self._default_state()

    def ensure_account(self, handle: str) -> dict[str, Any]:
        accounts = self.state.setdefault("accounts", {})
        account = accounts.setdefault(
            handle,
            {"bootstrapped": False, "latest_seen_id": None, "notified_ids": []},
        )
        account.setdefault("bootstrapped", False)
        account.setdefault("latest_seen_id", None)
        account.setdefault("notified_ids", [])
        return account

    def is_bootstrapped(self, handle: str) -> bool:
        return bool(self.ensure_account(handle)["bootstrapped"])

    def set_bootstrapped(self, handle: str, value: bool) -> None:
        self.ensure_account(handle)["bootstrapped"] = value
        self.dirty = True

    def has_notified(self, handle: str, tweet_id: str) -> bool:
        return tweet_id in self.ensure_account(handle)["notified_ids"]

    def add_notified(self, handle: str, tweet_id: str) -> None:
        account = self.ensure_account(handle)
        notified_ids = account["notified_ids"]
        if tweet_id in notified_ids:
            return
        notified_ids.append(tweet_id)
        if len(notified_ids) > self.max_notified_ids:
            account["notified_ids"] = notified_ids[-self.max_notified_ids :]
        self.dirty = True

    def set_latest_seen(self, handle: str, tweet_id: str | None) -> None:
        account = self.ensure_account(handle)
        if account.get("latest_seen_id") != tweet_id:
            account["latest_seen_id"] = tweet_id
            self.dirty = True

    def save(self, force: bool = False) -> None:
        if not self.dirty and not force:
            return
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self.state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)
        self.dirty = False


class XScraper:
    def __init__(self, context: BrowserContext, timeout_ms: int) -> None:
        self.context = context
        self.timeout_ms = timeout_ms

    async def fetch_recent_tweets(self, handle: str, limit: int) -> list[Tweet]:
        page = await self.context.new_page()
        url = f"https://x.com/{handle}"
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            if "/i/flow/login" in page.url:
                raise RuntimeError("X のログインセッションがありません。")

            await page.wait_for_selector("article[data-testid='tweet']", timeout=self.timeout_ms)
            articles = await page.query_selector_all("article[data-testid='tweet']")

            tweets: list[Tweet] = []
            for article in articles[:limit]:
                parsed = await self._parse_article(article)
                if parsed:
                    tweets.append(parsed)
            return tweets
        finally:
            await page.close()

    async def _parse_article(self, article) -> Tweet | None:
        status = await self._extract_status(article)
        if not status:
            return None

        account, tweet_id, url = status

        text_node = await article.query_selector("[data-testid='tweetText']")
        text = (await text_node.inner_text()).strip() if text_node else ""

        social_node = await article.query_selector("[data-testid='socialContext']")
        social_text = (await social_node.inner_text()).strip() if social_node else ""

        article_text = (await article.inner_text()).strip()
        is_reply = bool(REPLY_HINT_RE.search(article_text))
        is_pinned = any(hint.lower() in (social_text + " " + article_text).lower() for hint in PINNED_HINTS)

        return Tweet(
            account=account,
            tweet_id=tweet_id,
            url=url,
            text=text,
            is_reply=is_reply,
            is_pinned=is_pinned,
        )

    async def _extract_status(self, article) -> tuple[str, str, str] | None:
        time_nodes = await article.query_selector_all("a[href*='/status/'] time")
        for node in time_nodes:
            href = await node.evaluate("el => el.closest('a')?.getAttribute('href')")
            parsed = self._parse_status_href(href)
            if parsed:
                return parsed

        anchors = await article.query_selector_all("a[href*='/status/']")
        for anchor in anchors:
            href = await anchor.get_attribute("href")
            parsed = self._parse_status_href(href)
            if parsed:
                return parsed
        return None

    def _parse_status_href(self, href: str | None) -> tuple[str, str, str] | None:
        if not href:
            return None
        full = urljoin("https://x.com", href)
        match = STATUS_URL_RE.search(full)
        if not match:
            return None
        account = normalize_handle(match.group(1))
        tweet_id = match.group(2)
        canonical = f"https://x.com/{account}/status/{tweet_id}"
        return account, tweet_id, canonical


class XFeedMonitor:
    def __init__(
        self,
        client: discord.Client,
        config: MonitorConfig,
        scraper: XScraper,
        state_store: JsonStateStore,
    ) -> None:
        self.client = client
        self.config = config
        self.scraper = scraper
        self.state_store = state_store
        self.semaphore = asyncio.Semaphore(config.parallelism)
        self.loop_task: asyncio.Task | None = None
        self.started = False
        self.startup_synced_accounts: set[str] = set()

    async def start_once(self) -> None:
        if self.started:
            return
        self.started = True
        self.loop_task = asyncio.create_task(self._run_loop(), name="x-feed-monitor")

    async def stop(self) -> None:
        if self.loop_task:
            self.loop_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.loop_task

    async def _run_loop(self) -> None:
        while True:
            await self.check_all_accounts()
            self.state_store.save()
            await self._sleep_until_next_tick()

    async def check_all_accounts(self) -> None:
        tasks = [asyncio.create_task(self._check_account_guarded(account)) for account in self.config.target_accounts]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for account, result in zip(self.config.target_accounts, results):
            if isinstance(result, Exception):
                logging.exception("account=%s のチェック中に例外が発生しました: %s", account, result)

    async def _check_account_guarded(self, handle: str) -> None:
        async with self.semaphore:
            await self._check_account(handle)

    async def _check_account(self, handle: str) -> None:
        startup_sync_pending = handle not in self.startup_synced_accounts
        was_bootstrapped = self.state_store.is_bootstrapped(handle)
        tweets = await self._fetch_with_retry(handle)
        candidates = [
            t
            for t in tweets
            if t.account == handle
            and (self.config.include_replies or not t.is_reply)
            and (self.config.include_pinned or not t.is_pinned)
        ]

        if candidates:
            self.state_store.set_latest_seen(handle, candidates[0].tweet_id)

        if not self.state_store.is_bootstrapped(handle):
            if self.config.bootstrap_silent:
                for tweet in candidates:
                    self.state_store.add_notified(handle, tweet.tweet_id)
                self.state_store.set_bootstrapped(handle, True)
                self.startup_synced_accounts.add(handle)
                logging.info("account=%s を初期同期しました。件数=%d", handle, len(candidates))
                return
            self.state_store.set_bootstrapped(handle, True)

        # 再起動時の一斉通知防止: 起動後の最初のチェックだけ既通知化する
        if was_bootstrapped and self.config.sync_on_start_only and startup_sync_pending:
            for tweet in candidates:
                self.state_store.add_notified(handle, tweet.tweet_id)
            self.startup_synced_accounts.add(handle)
            logging.info("account=%s を起動時同期しました。件数=%d", handle, len(candidates))
            return

        new_tweets = [tweet for tweet in reversed(candidates) if not self.state_store.has_notified(handle, tweet.tweet_id)]
        self.startup_synced_accounts.add(handle)
        if not new_tweets:
            logging.info("account=%s 新着なし", handle)
            return

        for tweet in new_tweets:
            await self._notify_tweet(tweet)
            self.state_store.add_notified(handle, tweet.tweet_id)

        logging.info("account=%s 新着 %d 件を通知", handle, len(new_tweets))

    async def _fetch_with_retry(self, handle: str) -> list[Tweet]:
        for attempt in range(1, self.config.retry_count + 1):
            try:
                return await self.scraper.fetch_recent_tweets(handle, self.config.max_posts_per_account)
            except (PlaywrightTimeoutError, PlaywrightError, RuntimeError) as exc:
                if attempt >= self.config.retry_count:
                    raise RuntimeError(f"fetch 失敗: account={handle}, retry={attempt}") from exc
                backoff = min(2 * attempt, 8)
                logging.warning(
                    "account=%s 取得失敗 (%d/%d): %s。%d 秒後に再試行します。",
                    handle,
                    attempt,
                    self.config.retry_count,
                    exc,
                    backoff,
                )
                await asyncio.sleep(backoff)
        return []

    async def _notify_tweet(self, tweet: Tweet) -> None:
        channel = self.client.get_channel(self.config.notify_channel_id)
        if channel is None:
            channel = await self.client.fetch_channel(self.config.notify_channel_id)

        share_url = x_to_fxtwitter(tweet.url) if self.config.use_fxtwitter else tweet.url
        message = self._build_notify_message(tweet, share_url)
        await channel.send(message)

    def _build_notify_message(self, tweet: Tweet, share_url: str) -> str:
        prefix = f"@{tweet.account} の新しいポスト\n"
        body = tweet.text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not body:
            return f"{prefix}{share_url}"

        suffix = f"\n{share_url}"
        allowed_body = DISCORD_MESSAGE_MAX_LENGTH - len(prefix) - len(suffix)
        if allowed_body <= 0:
            return f"{prefix}{share_url}"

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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="X feed monitor for Discord (Playwright)")
    parser.add_argument(
        "--prepare-login",
        action="store_true",
        help="監視前にブラウザを開いて X のログインセッションを保存する",
    )
    return parser


def build_browser_args() -> list[str]:
    return [
        "--disable-dev-shm-usage",
        "--disable-blink-features=AutomationControlled",
        "--no-sandbox",
    ]


async def prepare_login(config: MonitorConfig) -> None:
    config.user_data_dir.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(config.user_data_dir),
            headless=False,
            viewport={"width": 1280, "height": 960},
            args=build_browser_args(),
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("https://x.com/login", wait_until="domcontentloaded")
        print("ブラウザで X にログインし、完了したらこのターミナルで Enter を押してください。")
        await asyncio.to_thread(input)
        await context.close()
    print("ログインセッションを保存しました。")


async def run_bot(config: MonitorConfig) -> None:
    monitor_lock = XFeedMonitorLock(config.lock_path)
    try:
        monitor_lock.acquire()
    except XFeedLockError as exc:
        raise RuntimeError(str(exc)) from exc

    intents = discord.Intents.default()
    intents.typing = False
    intents.messages = True
    intents.members = True
    client = discord.Client(intents=intents)

    config.user_data_dir.mkdir(parents=True, exist_ok=True)
    state_store = JsonStateStore(config.state_path, config.max_notified_ids)

    try:
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(config.user_data_dir),
                headless=config.headless,
                viewport={"width": 1280, "height": 960},
                args=build_browser_args(),
            )
            scraper = XScraper(context, config.navigation_timeout_ms)
            monitor = XFeedMonitor(client, config, scraper, state_store)

            @client.event
            async def on_ready() -> None:
                logging.info("Discord login: %s", client.user)
                await monitor.start_once()

            try:
                await client.start(config.discord_token)
            finally:
                await monitor.stop()
                state_store.save(force=True)
                await context.close()
    finally:
        monitor_lock.release()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s][x_feed] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    args = build_parser().parse_args()
    config = MonitorConfig.from_env()
    logging.info("監視対象アカウント: %s", ", ".join(config.target_accounts))
    logging.info(
        "起動時同期モード: sync_on_start_only=%s bootstrap_silent=%s",
        config.sync_on_start_only,
        config.bootstrap_silent,
    )

    if args.prepare_login:
        asyncio.run(prepare_login(config))
        return

    asyncio.run(run_bot(config))


if __name__ == "__main__":
    main()
