from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import Request, urlopen

from json_state_backup import load_json_dict_with_backup
from x_feed_config import build_browser_args
from x_feed_scraper import XScraper
from x_feed_state import Tweet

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

_PLAYWRIGHT_INSTALL_MESSAGE = (
    "playwright が見つかりません。"
    "`pip install playwright && playwright install chromium` を実行してください。"
)

PLAYWRIGHT_AVAILABLE = True
_PLAYWRIGHT_IMPORT_ERROR: ModuleNotFoundError | None = None

try:
    from playwright.async_api import BrowserContext
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    from playwright.async_api import async_playwright
except ModuleNotFoundError as exc:
    PLAYWRIGHT_AVAILABLE = False
    _PLAYWRIGHT_IMPORT_ERROR = exc
    BrowserContext = Any

    class PlaywrightError(RuntimeError):
        pass

    class PlaywrightTimeoutError(PlaywrightError):
        pass

    class _MissingPlaywrightManager:
        async def __aenter__(self) -> Any:
            raise SystemExit(_PLAYWRIGHT_INSTALL_MESSAGE) from _PLAYWRIGHT_IMPORT_ERROR

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            return False

    def async_playwright() -> _MissingPlaywrightManager:
        return _MissingPlaywrightManager()


REDDIT_SOURCE_DEFAULT_URL = "https://www.reddit.com/r/Zenlesszonezeroleaks_/s/FgTCbGeaSC"
ZZZ_X_SEARCH_URL_DEFAULT = "https://x.com/search?q=ZZZ%20Redemption%20Code&src=typed_query&f=live"
REDDIT_OAUTH_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_OAUTH_API_BASE = "https://oauth.reddit.com"
REDDIT_SUBREDDIT_DEFAULT = "Zenlesszonezeroleaks_"
REDDIT_SEARCH_QUERY_DEFAULT = "code"
REDDIT_SEARCH_SORT_DEFAULT = "new"
REDDIT_SEARCH_LIMIT_DEFAULT = 8
REDDIT_COMMENT_LIMIT_DEFAULT = 30
REDDIT_USER_AGENT_DEFAULT = "seika-zzz-redemption/1.0"
ZZZ_SOURCE_KIND_DEFAULT = "reddit_api"
ZZZ_X_SEARCH_QUERY_DEFAULT = "ZZZ Redemption Code"
ZZZ_X_SEARCH_LIMIT_DEFAULT = 20
REDEMPTION_URL_TEMPLATE = "https://zenless.hoyoverse.com/redemption?code={code}"
DISCORD_MESSAGE_MAX_LENGTH = 2000
CODE_TOKEN_RE = re.compile(r"(?<![A-Z0-9])[A-Z0-9]{8,16}(?![A-Z0-9])")
TRIGGER_KEYWORDS = (
    "code",
    "redeem",
    "redemption",
    "exchange",
    "gift",
    "coupon",
    "bonus",
    "交換コード",
    "交換码",
    "兑换码",
    "コード",
)
SUCCESS_KEYWORDS = (
    "redeemed successfully",
    "redemption successful",
    "exchange successful",
    "交換成功",
    "交換に成功",
    "redemption code redeemed",
)
ALREADY_USED_KEYWORDS = (
    "already redeemed",
    "already used",
    "already claimed",
    "already in use",
    "すでに交換",
    "既に交換",
    "受取済み",
)
INVALID_CODE_KEYWORDS = (
    "invalid redemption code",
    "invalid code",
    "redemption code error",
    "exchange code error",
    "code expired",
    "無効な交換コード",
    "交換コードエラー",
    "使用期限",
)
UNKNOWN_RETRY_DELAYS_SECONDS = (10 * 60, 60 * 60, 6 * 60 * 60)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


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


def _isoformat(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_datetime(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        normalized = raw.strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def infer_reddit_subreddit(source_url: str) -> str:
    parsed = urlparse((source_url or "").strip())
    path_parts = [part for part in parsed.path.split("/") if part]
    for index, part in enumerate(path_parts):
        if part.lower() == "r" and index + 1 < len(path_parts):
            return path_parts[index + 1]
    return REDDIT_SUBREDDIT_DEFAULT


def normalize_reddit_permalink(permalink: str) -> str:
    raw = (permalink or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    path = parsed.path if parsed.scheme or parsed.netloc else raw
    if not path.startswith("/"):
        path = "/" + path
    return path


def parse_list_env(raw: str) -> list[str]:
    items: list[str] = []
    for chunk in re.split(r"[\n,]+", raw):
        value = clean_env(chunk)
        if value:
            items.append(value)
    return items


@dataclass
class MonitorConfig:
    notify_channel_id: int
    source_url: str
    state_path: Path
    user_data_dir: Path
    headless: bool
    interval_seconds: int
    navigation_timeout_ms: int
    bootstrap_silent: bool
    login_email: str
    login_password: str
    lock_path: Path
    disable_browser_sandbox: bool
    max_unknown_retries: int
    reddit_client_id: str
    reddit_client_secret: str
    reddit_user_agent: str
    reddit_subreddit: str
    reddit_search_query: str
    reddit_search_sort: str
    reddit_search_limit: int
    reddit_comment_limit: int
    source_kind: str
    x_search_queries: list[str]
    x_search_limit: int
    x_login_username: str
    x_login_password: str
    x_login_email: str

    @classmethod
    def from_env(cls) -> "MonitorConfig":
        load_dotenv()

        notify_channel_raw = first_env(
            "ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID",
            "JOIN_TARGET_CHANNEL_ID",
        )
        if not notify_channel_raw:
            raise ValueError(
                "ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID を設定してください。"
            )
        try:
            notify_channel_id = int(notify_channel_raw)
        except ValueError as exc:
            raise ValueError(
                "通知先チャンネルIDが不正です。ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID に整数を設定してください。"
            ) from exc

        source_url = first_env(
            "ZZZ_REDEMPTION_SOURCE_URL",
            default=REDDIT_SOURCE_DEFAULT_URL,
        )
        inferred_subreddit = infer_reddit_subreddit(source_url)
        x_search_queries = parse_list_env(
            first_env(
                "ZZZ_REDEMPTION_X_SEARCH_QUERIES",
                default=ZZZ_X_SEARCH_QUERY_DEFAULT,
            )
        )
        if not x_search_queries:
            x_search_queries = [ZZZ_X_SEARCH_QUERY_DEFAULT]
        return cls(
            notify_channel_id=notify_channel_id,
            source_url=source_url,
            state_path=Path(
                first_env(
                    "ZZZ_REDEMPTION_STATE_PATH",
                    default="data/zzz_redemption_state.json",
                )
            ),
            user_data_dir=Path(
                first_env(
                    "ZZZ_REDEMPTION_USER_DATA_DIR",
                    default=".playwright/zzz-redemption-user-data",
                )
            ),
            headless=env_bool("ZZZ_REDEMPTION_HEADLESS", True),
            interval_seconds=env_int(
                "ZZZ_REDEMPTION_CHECK_INTERVAL_SECONDS",
                60,
                minimum=60,
            ),
            navigation_timeout_ms=env_int(
                "ZZZ_REDEMPTION_NAVIGATION_TIMEOUT_MS",
                30000,
                minimum=5000,
            ),
            bootstrap_silent=env_bool("ZZZ_REDEMPTION_BOOTSTRAP_SILENT", True),
            login_email=first_env(
                "ZZZ_REDEMPTION_LOGIN_EMAIL",
                "HOYOVERSE_LOGIN_EMAIL",
            ),
            login_password=first_env(
                "ZZZ_REDEMPTION_LOGIN_PASSWORD",
                "HOYOVERSE_LOGIN_PASSWORD",
            ),
            lock_path=Path(
                first_env(
                    "ZZZ_REDEMPTION_LOCK_PATH",
                    default="data/.zzz_redemption.lock",
                )
            ),
            disable_browser_sandbox=env_bool("ZZZ_REDEMPTION_DISABLE_BROWSER_SANDBOX", False),
            max_unknown_retries=env_int("ZZZ_REDEMPTION_MAX_UNKNOWN_RETRIES", 3, minimum=1),
            reddit_client_id=first_env(
                "ZZZ_REDEMPTION_REDDIT_CLIENT_ID",
                "REDDIT_CLIENT_ID",
            ),
            reddit_client_secret=first_env(
                "ZZZ_REDEMPTION_REDDIT_CLIENT_SECRET",
                "REDDIT_CLIENT_SECRET",
            ),
            reddit_user_agent=first_env(
                "ZZZ_REDEMPTION_REDDIT_USER_AGENT",
                "REDDIT_USER_AGENT",
                default=REDDIT_USER_AGENT_DEFAULT,
            ),
            reddit_subreddit=first_env(
                "ZZZ_REDEMPTION_REDDIT_SUBREDDIT",
                default=inferred_subreddit or REDDIT_SUBREDDIT_DEFAULT,
            ),
            reddit_search_query=first_env(
                "ZZZ_REDEMPTION_REDDIT_SEARCH_QUERY",
                default=REDDIT_SEARCH_QUERY_DEFAULT,
            ),
            reddit_search_sort=first_env(
                "ZZZ_REDEMPTION_REDDIT_SEARCH_SORT",
                default=REDDIT_SEARCH_SORT_DEFAULT,
            ),
            reddit_search_limit=env_int(
                "ZZZ_REDEMPTION_REDDIT_SEARCH_LIMIT",
                REDDIT_SEARCH_LIMIT_DEFAULT,
                minimum=1,
            ),
            reddit_comment_limit=env_int(
                "ZZZ_REDEMPTION_REDDIT_COMMENT_LIMIT",
                REDDIT_COMMENT_LIMIT_DEFAULT,
                minimum=0,
            ),
            source_kind=first_env(
                "ZZZ_REDEMPTION_SOURCE_KIND",
                default=ZZZ_SOURCE_KIND_DEFAULT,
            ).lower(),
            x_search_queries=x_search_queries,
            x_search_limit=env_int(
                "ZZZ_REDEMPTION_X_SEARCH_LIMIT",
                ZZZ_X_SEARCH_LIMIT_DEFAULT,
                minimum=1,
            ),
            x_login_username=first_env(
                "ZZZ_REDEMPTION_X_LOGIN_USERNAME",
                "X_LOGIN_USERNAME",
                "X_LOGIN_USER",
            ),
            x_login_password=first_env(
                "ZZZ_REDEMPTION_X_LOGIN_PASSWORD",
                "X_LOGIN_PASSWORD",
                "X_PASSWORD",
            ),
            x_login_email=first_env(
                "ZZZ_REDEMPTION_X_LOGIN_EMAIL",
                "X_LOGIN_EMAIL",
            ),
        )


@dataclass(frozen=True)
class RedemptionResult:
    code: str
    success: bool
    status: str
    detail: str


class JsonStateStore:
    def __init__(
        self,
        path: Path,
        *,
        max_known_codes: int = 500,
        max_retry_codes: int = 200,
    ) -> None:
        self.path = path
        self.max_known_codes = max_known_codes
        self.max_retry_codes = max_retry_codes
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state = self._load()
        self.dirty = False

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "bootstrapped": False,
            "known_codes": [],
            "retry_codes": {},
        }

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default_state()
        loaded = load_json_dict_with_backup(self.path, default_factory=self._default_state)
        loaded.setdefault("bootstrapped", False)
        loaded.setdefault("known_codes", [])
        loaded.setdefault("retry_codes", {})
        return loaded

    def is_bootstrapped(self) -> bool:
        return bool(self.state.get("bootstrapped"))

    def set_bootstrapped(self, value: bool) -> None:
        self.state["bootstrapped"] = bool(value)
        self.dirty = True

    def is_known(self, code: str) -> bool:
        return code in self.state.get("known_codes", [])

    def mark_known(self, code: str) -> None:
        known_codes = list(self.state.setdefault("known_codes", []))
        if code in known_codes:
            removed = self.state.setdefault("retry_codes", {}).pop(code, None)
            if removed is not None:
                self.dirty = True
            return
        known_codes.append(code)
        if len(known_codes) > self.max_known_codes:
            known_codes = known_codes[-self.max_known_codes :]
        self.state["known_codes"] = known_codes
        self.state.setdefault("retry_codes", {}).pop(code, None)
        self.dirty = True

    def mark_known_many(self, codes: list[str]) -> None:
        for code in codes:
            self.mark_known(code)

    def can_attempt(self, code: str, *, now: datetime | None = None) -> bool:
        if self.is_known(code):
            return False
        retry_codes = self.state.setdefault("retry_codes", {})
        entry = retry_codes.get(code)
        if not isinstance(entry, dict):
            return True
        next_retry_at = _parse_datetime(entry.get("next_retry_at"))
        if next_retry_at is None:
            return True
        current = now or utc_now()
        return current >= next_retry_at

    def schedule_retry(
        self,
        code: str,
        *,
        now: datetime | None = None,
        retry_delays_seconds: tuple[int, ...] = UNKNOWN_RETRY_DELAYS_SECONDS,
        retry_limit: int = 3,
        reason: str = "",
    ) -> str:
        current = now or utc_now()
        retry_codes = dict(self.state.setdefault("retry_codes", {}))
        raw_entry = retry_codes.get(code)
        attempts = 0
        if isinstance(raw_entry, dict):
            try:
                attempts = int(raw_entry.get("attempts", 0) or 0)
            except (TypeError, ValueError):
                attempts = 0
        attempts += 1
        if attempts > retry_limit:
            retry_codes.pop(code, None)
            self.state["retry_codes"] = retry_codes
            self.mark_known(code)
            return "exhausted"
        delay_seconds = retry_delays_seconds[min(attempts - 1, len(retry_delays_seconds) - 1)]
        retry_codes[code] = {
            "attempts": attempts,
            "next_retry_at": _isoformat(current + timedelta(seconds=delay_seconds)),
            "reason": reason,
        }
        if len(retry_codes) > self.max_retry_codes:
            oldest_code = next(iter(retry_codes))
            retry_codes.pop(oldest_code, None)
        self.state["retry_codes"] = retry_codes
        self.dirty = True
        return "scheduled"

    def save(self, force: bool = False) -> None:
        if not self.dirty and not force:
            return
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        self.dirty = False


def extract_candidate_codes(text: str) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line_upper = line.upper()
        line_lower = line.lower()
        line_has_trigger = any(keyword in line_lower for keyword in TRIGGER_KEYWORDS)
        for match in CODE_TOKEN_RE.finditer(line_upper):
            code = match.group(0)
            digit_count = sum(char.isdigit() for char in code)
            alpha_count = sum(char.isalpha() for char in code)
            if digit_count < 2 or alpha_count < 2:
                continue
            if not line_has_trigger and not code.startswith("ZZZ"):
                continue
            if code in seen:
                continue
            seen.add(code)
            candidates.append(code)
    return candidates


class RedditApiClient:
    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        user_agent: str,
        timeout_ms: int,
    ) -> None:
        self.client_id = clean_env(client_id)
        self.client_secret = clean_env(client_secret)
        self.user_agent = clean_env(user_agent) or REDDIT_USER_AGENT_DEFAULT
        self.timeout_seconds = max(5.0, timeout_ms / 1000)
        self._access_token = ""
        self._access_token_expires_at = datetime.fromtimestamp(0, tz=timezone.utc)

    async def search_posts(
        self,
        *,
        subreddit: str,
        query: str,
        sort: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        token = await self._ensure_access_token()
        params = urlencode(
            {
                "q": query,
                "restrict_sr": "on",
                "sort": sort,
                "t": "all",
                "type": "link",
                "limit": str(limit),
                "raw_json": "1",
            }
        )
        payload = await self._request_json(
            f"{REDDIT_OAUTH_API_BASE}/r/{quote(subreddit)}/search?{params}",
            bearer_token=token,
        )
        children = payload.get("data", {}).get("children", [])
        results: list[dict[str, Any]] = []
        for child in children:
            if not isinstance(child, dict):
                continue
            data = child.get("data")
            if isinstance(data, dict):
                results.append(data)
        return results

    async def fetch_comment_bodies(self, permalink: str, *, limit: int) -> list[str]:
        if limit <= 0:
            return []
        normalized_permalink = normalize_reddit_permalink(permalink)
        if not normalized_permalink:
            return []
        token = await self._ensure_access_token()
        params = urlencode(
            {
                "raw_json": "1",
                "sort": "new",
                "limit": str(limit),
                "depth": "4",
            }
        )
        payload = await self._request_json(
            f"{REDDIT_OAUTH_API_BASE}{normalized_permalink.rstrip('/')}.json?{params}",
            bearer_token=token,
        )
        if not isinstance(payload, list) or len(payload) < 2:
            return []
        return self._extract_comment_bodies(payload[1], limit=limit)

    async def _ensure_access_token(self) -> str:
        now = utc_now()
        if self._access_token and now + timedelta(seconds=60) < self._access_token_expires_at:
            return self._access_token
        if not self.client_id:
            raise RuntimeError(
                "Reddit API の利用には ZZZ_REDEMPTION_REDDIT_CLIENT_ID または REDDIT_CLIENT_ID が必要です。"
            )
        token_payload = await self._request_json(
            REDDIT_OAUTH_TOKEN_URL,
            method="POST",
            form_data={"grant_type": "client_credentials"},
            basic_auth_user=self.client_id,
            basic_auth_password=self.client_secret,
        )
        access_token = str(token_payload.get("access_token") or "").strip()
        expires_in_raw = token_payload.get("expires_in")
        try:
            expires_in = int(expires_in_raw or 3600)
        except (TypeError, ValueError):
            expires_in = 3600
        if not access_token:
            raise RuntimeError("Reddit API のアクセストークン取得に失敗しました。")
        self._access_token = access_token
        self._access_token_expires_at = now + timedelta(seconds=max(300, expires_in))
        return self._access_token

    async def _request_json(
        self,
        url: str,
        *,
        method: str = "GET",
        form_data: dict[str, str] | None = None,
        bearer_token: str = "",
        basic_auth_user: str = "",
        basic_auth_password: str = "",
    ) -> Any:
        return await asyncio.to_thread(
            self._request_json_sync,
            url,
            method,
            form_data or {},
            bearer_token,
            basic_auth_user,
            basic_auth_password,
        )

    def _request_json_sync(
        self,
        url: str,
        method: str,
        form_data: dict[str, str],
        bearer_token: str,
        basic_auth_user: str,
        basic_auth_password: str,
    ) -> Any:
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
        }
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        if basic_auth_user:
            token = base64.b64encode(
                f"{basic_auth_user}:{basic_auth_password}".encode("utf-8")
            ).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        body: bytes | None = None
        request_method = method.upper()
        if form_data:
            body = urlencode(form_data).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            request_method = "POST"
        request = Request(url, data=body, headers=headers, method=request_method)
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                raw = response.read().decode(charset)
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:240]
            raise RuntimeError(f"Reddit API request failed status={exc.code} url={url}: {detail}") from exc
        except URLError as exc:
            raise RuntimeError(f"Reddit API request failed url={url}: {exc}") from exc
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Reddit API response was not JSON url={url}") from exc

    def _extract_comment_bodies(self, payload: Any, *, limit: int) -> list[str]:
        bodies: list[str] = []

        def walk(node: Any) -> None:
            if len(bodies) >= limit:
                return
            if not isinstance(node, dict):
                return
            kind = node.get("kind")
            data = node.get("data")
            if not isinstance(data, dict):
                return
            if kind == "Listing":
                for child in data.get("children", []):
                    walk(child)
                return
            if kind != "t1":
                return
            body = str(data.get("body") or "").strip()
            if body:
                bodies.append(body)
            replies = data.get("replies")
            if isinstance(replies, dict):
                walk(replies)

        walk(payload)
        return bodies[:limit]


class RedditApiCodeSource:
    def __init__(self, client: RedditApiClient, config: MonitorConfig) -> None:
        self.client = client
        self.config = config

    async def fetch_source_text(self, _source_url: str) -> str:
        posts = await self.client.search_posts(
            subreddit=self.config.reddit_subreddit,
            query=self.config.reddit_search_query,
            sort=self.config.reddit_search_sort,
            limit=self.config.reddit_search_limit,
        )
        chunks: list[str] = []
        seen_chunks: set[str] = set()
        for post in posts:
            title = str(post.get("title") or "").strip()
            selftext = str(post.get("selftext") or "").strip()
            permalink = str(post.get("permalink") or "").strip()
            for candidate in (title, selftext):
                if candidate and candidate not in seen_chunks:
                    seen_chunks.add(candidate)
                    chunks.append(candidate)
            if permalink:
                comment_bodies = await self.client.fetch_comment_bodies(
                    permalink,
                    limit=self.config.reddit_comment_limit,
                )
                for body in comment_bodies:
                    normalized = body.strip()
                    if normalized and normalized not in seen_chunks:
                        seen_chunks.add(normalized)
                        chunks.append(normalized)
        return "\n".join(chunks)


class XSearchCodeSource:
    def __init__(self, scraper: XScraper, config: MonitorConfig) -> None:
        self.scraper = scraper
        self.config = config

    async def fetch_source_text(self, _source_url: str) -> str:
        chunks: list[str] = []
        seen_tweets: set[str] = set()
        for query in self.config.x_search_queries:
            tweets = await self.scraper.fetch_search_tweets(query, self.config.x_search_limit)
            for tweet in tweets:
                tweet_key = tweet.tweet_id or tweet.url or tweet.text
                if tweet_key in seen_tweets:
                    continue
                seen_tweets.add(tweet_key)
                normalized_text = (tweet.text or "").strip()
                if normalized_text:
                    chunks.append(normalized_text)
        return "\n".join(chunks)


class CodeSource(Protocol):
    async def fetch_source_text(self, source_url: str) -> str: ...


class HoyoverseRedeemer:
    def __init__(
        self,
        context: BrowserContext,
        timeout_ms: int,
        *,
        login_email: str,
        login_password: str,
    ) -> None:
        self.context = context
        self.timeout_ms = timeout_ms
        self.login_email = clean_env(login_email)
        self.login_password = clean_env(login_password)

    async def redeem_code(self, code: str) -> RedemptionResult:
        page = await self.context.new_page()
        url = REDEMPTION_URL_TEMPLATE.format(code=quote(code))
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            with suppress(PlaywrightTimeoutError):
                await page.wait_for_load_state("networkidle", timeout=min(self.timeout_ms, 10000))
            await self._ensure_logged_in(page)
            await self._ensure_code_filled(page, code)
            await self._submit(page)
            status, detail = await self._detect_result(page)
            return RedemptionResult(
                code=code,
                success=status == "success",
                status=status,
                detail=detail,
            )
        finally:
            await page.close()

    async def _ensure_logged_in(self, page) -> None:
        if not await self._needs_login(page):
            return
        if not self.login_email or not self.login_password:
            raise RuntimeError(
                "HoYoverse ログインが必要ですが、ZZZ_REDEMPTION_LOGIN_EMAIL / ZZZ_REDEMPTION_LOGIN_PASSWORD が未設定です。"
            )

        await self._click_first_visible(
            page,
            "button:has-text('Log In'), button:has-text('Login'), button:has-text('ログイン'), "
            "a:has-text('Log In'), a:has-text('Login'), a:has-text('ログイン')",
        )
        await page.wait_for_timeout(1000)

        filled_email = await self._fill_first_visible(
            page,
            "input[type='email'], input[name='email'], input[autocomplete='email'], input[placeholder*='Email'], input[placeholder*='メール']",
            self.login_email,
        )
        if not filled_email:
            raise RuntimeError("HoYoverse ログイン画面のメール入力欄を検出できませんでした。")

        if not await self._fill_first_visible(
            page,
            "input[type='password'], input[name='password'], input[autocomplete='current-password']",
            self.login_password,
        ):
            raise RuntimeError("HoYoverse ログイン画面のパスワード入力欄を検出できませんでした。")

        clicked = await self._click_first_visible(
            page,
            "button:has-text('Log In'), button:has-text('Login'), button:has-text('ログイン'), "
            "button:has-text('Sign In'), div[role='button']:has-text('Log In'), div[role='button']:has-text('ログイン')",
        )
        if not clicked:
            await page.keyboard.press("Enter")
        await page.wait_for_timeout(1800)
        with suppress(PlaywrightTimeoutError):
            await page.wait_for_load_state("networkidle", timeout=min(self.timeout_ms, 10000))
        if await self._needs_login(page):
            raise RuntimeError("HoYoverse ログイン後もログイン画面から遷移できませんでした。")

    async def _ensure_code_filled(self, page, code: str) -> None:
        target = await self._find_visible_target(
            page,
            "input[name='code'], input[placeholder*='Code'], input[placeholder*='コード'], input[type='text']",
            timeout_ms=3000,
        )
        if target is None:
            return
        try:
            current = (await target.input_value()).strip().upper()
        except (PlaywrightTimeoutError, PlaywrightError):
            current = ""
        if current == code:
            return
        try:
            await target.click()
            await target.fill(code)
        except (PlaywrightTimeoutError, PlaywrightError) as exc:
            raise RuntimeError(f"交換コード入力に失敗しました: {exc}") from exc

    async def _submit(self, page) -> None:
        clicked = await self._click_first_visible(
            page,
            "button:has-text('Redeem'), button:has-text('Exchange'), button:has-text('Confirm'), "
            "button:has-text('交換'), button:has-text('確定'), div[role='button']:has-text('Redeem'), "
            "div[role='button']:has-text('交換')",
        )
        if clicked:
            await page.wait_for_timeout(1500)
            return
        with suppress(PlaywrightError):
            await page.keyboard.press("Enter")
            await page.wait_for_timeout(1500)

    async def _detect_result(self, page) -> tuple[str, str]:
        deadline = asyncio.get_running_loop().time() + max(5, self.timeout_ms / 1000)
        last_text = ""
        while asyncio.get_running_loop().time() < deadline:
            text = (await page.locator("body").inner_text()).strip()
            normalized = " ".join(text.split()).lower()
            last_text = normalized
            if any(keyword in normalized for keyword in SUCCESS_KEYWORDS):
                return "success", "success"
            if any(keyword in normalized for keyword in ALREADY_USED_KEYWORDS):
                return "already_redeemed", "already_redeemed"
            if any(keyword in normalized for keyword in INVALID_CODE_KEYWORDS):
                return "invalid", "invalid"
            await page.wait_for_timeout(500)
        return "unknown", last_text[:240]

    async def _needs_login(self, page) -> bool:
        url = (page.url or "").lower()
        if "login" in url or "account.hoyoverse.com" in url:
            return True
        return await self._has_visible(
            page,
            "input[type='password'], input[name='password'], button:has-text('Log In'), button:has-text('Login'), button:has-text('ログイン')",
            timeout_ms=1200,
        )

    async def _find_visible_target(self, page, selector: str, *, timeout_ms: int):
        locator = page.locator(selector)
        count = await locator.count()
        if count <= 0:
            return None
        max_candidates = min(count, 12)
        deadline = asyncio.get_running_loop().time() + max(0.2, timeout_ms / 1000)
        while asyncio.get_running_loop().time() < deadline:
            for index in range(max_candidates):
                target = locator.nth(index)
                try:
                    if await target.is_visible():
                        return target
                except PlaywrightError:
                    continue
            await page.wait_for_timeout(120)
        return None

    async def _has_visible(self, page, selector: str, *, timeout_ms: int = 1200) -> bool:
        return await self._find_visible_target(page, selector, timeout_ms=timeout_ms) is not None

    async def _fill_first_visible(self, page, selector: str, value: str) -> bool:
        if not value:
            return False
        target = await self._find_visible_target(page, selector, timeout_ms=min(self.timeout_ms, 6000))
        if target is None:
            return False
        try:
            await target.click()
            await target.fill(value)
            return True
        except (PlaywrightTimeoutError, PlaywrightError):
            return False

    async def _click_first_visible(self, page, selector: str) -> bool:
        target = await self._find_visible_target(page, selector, timeout_ms=min(self.timeout_ms, 6000))
        if target is None:
            return False
        try:
            await target.click()
            return True
        except (PlaywrightTimeoutError, PlaywrightError):
            return False


class ZZZRedemptionMonitor:
    def __init__(
        self,
        discord_client: discord.Client,
        config: MonitorConfig,
        source: CodeSource,
        redeemer: HoyoverseRedeemer,
        state_store: JsonStateStore,
        *,
        notify_allowed_resolver: Callable[[int], bool] | None = None,
    ) -> None:
        self.discord_client = discord_client
        self.config = config
        self.source = source
        self.redeemer = redeemer
        self.state_store = state_store
        self.notify_allowed_resolver = notify_allowed_resolver
        self.logger = logging.getLogger(__name__)
        self.loop_task: asyncio.Task | None = None
        self.stop_event = asyncio.Event()
        self.last_loop_error = ""
        self.last_success_at: datetime | None = None
        self.last_error = ""
        self.last_error_at: datetime | None = None
        self.failure_count = 0
        self.consecutive_failures = 0

    async def start_once(self) -> None:
        self.stop_event = asyncio.Event()
        await self.check_feed()
        if self.loop_task is None or self.loop_task.done():
            self.loop_task = asyncio.create_task(self._run_loop(), name="zzz-redemption-monitor")

    async def stop(self) -> None:
        self.stop_event.set()
        task = self.loop_task
        self.loop_task = None
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    async def _run_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=self.config.interval_seconds)
                return
            except asyncio.TimeoutError:
                pass
            try:
                await self.check_feed()
                self.last_loop_error = ""
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_loop_error = f"{type(exc).__name__}: {exc}"
                self.logger.exception("[zzz_redemption] monitor loop failed")

    async def check_feed(self) -> None:
        try:
            text = await self.source.fetch_source_text(self.config.source_url)
        except Exception as exc:
            self._note_failure(exc)
            raise

        codes = extract_candidate_codes(text)
        if not self.state_store.is_bootstrapped():
            self.state_store.set_bootstrapped(True)
            if self.config.bootstrap_silent:
                self.state_store.mark_known_many(codes)
                self.state_store.save(force=True)
                self._note_success()
                return

        soft_errors: list[str] = []
        now = utc_now()
        for code in codes:
            if not self.state_store.can_attempt(code, now=now):
                continue
            try:
                result = await self.redeemer.redeem_code(code)
            except Exception as exc:
                retry_result = self.state_store.schedule_retry(
                    code,
                    now=now,
                    retry_limit=self.config.max_unknown_retries,
                    reason=f"{type(exc).__name__}: {exc}",
                )
                if retry_result == "exhausted":
                    soft_errors.append(f"{code}:retry_exhausted")
                else:
                    soft_errors.append(f"{code}:{type(exc).__name__}")
                continue

            if result.status in {"success", "already_redeemed", "invalid"}:
                self.state_store.mark_known(code)
                if result.success:
                    try:
                        await self._notify_success(code)
                    except Exception as exc:
                        self.logger.exception("[zzz_redemption] failed to notify success code=%s", code)
                        soft_errors.append(f"{code}:notify_failed:{type(exc).__name__}")
                continue

            retry_result = self.state_store.schedule_retry(
                code,
                now=now,
                retry_limit=self.config.max_unknown_retries,
                reason=result.status,
            )
            if retry_result == "exhausted":
                soft_errors.append(f"{code}:unknown_exhausted")

        self.state_store.save(force=True)
        self._note_success(soft_errors=soft_errors)

    def _note_success(self, *, soft_errors: list[str] | None = None) -> None:
        self.last_success_at = utc_now()
        self.consecutive_failures = 0
        if soft_errors:
            self.last_error = " | ".join(soft_errors[:3])
            self.last_error_at = self.last_success_at
        else:
            self.last_error = ""
            self.last_error_at = None

    def _note_failure(self, exc: Exception) -> None:
        self.failure_count += 1
        self.consecutive_failures += 1
        self.last_error = f"{type(exc).__name__}: {exc}"
        self.last_error_at = utc_now()

    async def _notify_success(self, code: str) -> None:
        if self.notify_allowed_resolver is not None and not self.notify_allowed_resolver(
            self.config.notify_channel_id
        ):
            return
        channel = self.discord_client.get_channel(self.config.notify_channel_id)
        if channel is None:
            channel = await self.discord_client.fetch_channel(self.config.notify_channel_id)
        await channel.send(f"ZZZ交換コードを自動入力しました: {code}"[:DISCORD_MESSAGE_MAX_LENGTH])


def create_browser_context(playwright, config: MonitorConfig):
    return playwright.chromium.launch_persistent_context(
        user_data_dir=str(config.user_data_dir),
        headless=config.headless,
        viewport={"width": 1280, "height": 960},
        args=build_browser_args(disable_browser_sandbox=config.disable_browser_sandbox),
    )
