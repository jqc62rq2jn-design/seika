from __future__ import annotations

import logging
import time
from contextlib import suppress
from typing import Any
from urllib.parse import urlencode
from urllib.parse import urlparse

_PLAYWRIGHT_INSTALL_MESSAGE = (
    "playwright が見つかりません。"
    "`pip install playwright && playwright install chromium` を実行してください。"
)

_AUTO_LOGIN_FAILURE_COOLDOWN_SECONDS = 120
_AUTO_LOGIN_TEMP_LIMIT_COOLDOWN_SECONDS = 1800
_AUTO_LOGIN_TEMP_LIMIT_MARKERS = (
    "temporarily limited your login",
    "please try again later",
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

from x_feed_config import clean_env
from x_feed_parsing import (
    is_pinned_tweet,
    is_reply_tweet,
    parse_status_href,
    pick_display_name,
)
from x_feed_state import Tweet


class XScraper:
    def __init__(
        self,
        context: BrowserContext,
        timeout_ms: int,
        *,
        login_username: str = "",
        login_password: str = "",
        login_email: str = "",
    ) -> None:
        self.context = context
        self.timeout_ms = timeout_ms
        self.login_username = clean_env(login_username)
        self.login_password = clean_env(login_password)
        self.login_email = clean_env(login_email)
        self._auto_login_retry_after_monotonic = 0.0

    async def fetch_recent_tweets(self, handle: str, limit: int) -> list[Tweet]:
        url = f"https://x.com/{handle}"
        return await self._fetch_tweets_from_url(url, limit)

    async def fetch_search_tweets(self, query: str, limit: int) -> list[Tweet]:
        url = self._build_live_search_url(query)
        return await self._fetch_tweets_from_url(url, limit)

    async def fetch_search_page_text(self, query: str) -> str:
        url = self._build_live_search_url(query)
        return await self._fetch_page_text_from_url(url)

    async def _fetch_tweets_from_url(self, url: str, limit: int) -> list[Tweet]:
        page = await self._open_ready_page(url)
        try:
            await self._ensure_authenticated_x_page(page, url)
            try:
                await page.wait_for_selector(
                    "article[data-testid='tweet']",
                    timeout=self.timeout_ms,
                    state="attached",
                )
            except PlaywrightTimeoutError:
                articles = await page.query_selector_all("article[data-testid='tweet']")
                if not articles:
                    raise
            articles = await self._collect_tweet_articles(page, limit)

            tweets: list[Tweet] = []
            for article in articles[:limit]:
                parsed = await self._parse_article(article)
                if parsed:
                    tweets.append(parsed)
            return tweets
        finally:
            await page.close()

    async def _collect_tweet_articles(self, page, limit: int) -> list[Any]:
        selector = "article[data-testid='tweet']"
        safe_limit = max(1, int(limit))
        max_attempts = max(2, min(10, safe_limit + 1))
        last_count = -1
        stalled_attempts = 0
        articles: list[Any] = []
        for attempt in range(max_attempts):
            articles = await page.query_selector_all(selector)
            if len(articles) >= safe_limit:
                return articles[:safe_limit]
            if len(articles) == last_count:
                stalled_attempts += 1
            else:
                stalled_attempts = 0
                last_count = len(articles)
            if stalled_attempts >= 2 or attempt == max_attempts - 1:
                break
            with suppress(PlaywrightTimeoutError, PlaywrightError):
                await page.evaluate("() => window.scrollBy(0, Math.max(window.innerHeight * 2, 1200))")
            with suppress(PlaywrightTimeoutError, PlaywrightError):
                await page.wait_for_timeout(700)
        return articles[:safe_limit]

    async def _fetch_page_text_from_url(self, url: str) -> str:
        page = await self._open_ready_page(url)
        try:
            await self._ensure_authenticated_x_page(page, url)
            with suppress(PlaywrightTimeoutError, PlaywrightError):
                await page.wait_for_selector("main", timeout=min(self.timeout_ms, 8000), state="attached")
            max_attempts = max(6, min(self.timeout_ms, 12000) // 500)
            best_text = ""
            for _ in range(max_attempts):
                text = await self._get_body_inner_text(page)
                page_state = self._classify_x_page_text(text)
                if page_state == "logged_out":
                    recovered = await self._recover_logged_out_page(page, url)
                    if recovered:
                        best_text = ""
                        continue
                    raise self._login_required_error()
                if page_state == "error":
                    raise RuntimeError("X 検索ページがエラー画面または未ログイン画面を返しました。")
                if len(text) >= 1000:
                    return text
                if len(text) > len(best_text):
                    best_text = text
                await page.wait_for_timeout(500)
            if best_text and self._classify_x_page_text(best_text) == "usable":
                return best_text
            raise RuntimeError("X 検索ページ本文を取得できませんでした。")
        finally:
            await page.close()

    async def _get_body_inner_text(self, page) -> str:
        text = ""
        with suppress(PlaywrightTimeoutError, PlaywrightError):
            evaluated = await page.evaluate("() => document.body ? document.body.innerText : ''")
            if isinstance(evaluated, str):
                text = evaluated.strip()
        if text:
            return text
        body = await page.query_selector("body")
        if body is not None:
            with suppress(PlaywrightTimeoutError, PlaywrightError):
                text = (await body.inner_text()).strip()
        return text

    def _build_live_search_url(self, query: str) -> str:
        params = urlencode(
            {
                "q": query,
                "f": "live",
            }
        )
        return f"https://x.com/search?{params}"

    @staticmethod
    def _classify_x_page_text(text: str) -> str:
        normalized = " ".join((text or "").split()).lower()
        if not normalized:
            return "usable"
        logged_out_markers = (
            "join today.",
            "create account",
            "already have an account? sign in",
            "sign up with apple",
            "continue with phone",
            "continue with apple",
            "email or username",
            "google で続ける",
            "google で登録",
            "sign up",
        )
        generic_error_markers = (
            "something went wrong. try reloading.",
        )
        required_context = (
            "terms of service",
            "privacy policy",
            "x corp.",
        )
        has_required_context = any(context in normalized for context in required_context)
        if has_required_context and any(marker in normalized for marker in logged_out_markers):
            return "logged_out"
        if has_required_context and any(marker in normalized for marker in generic_error_markers):
            return "error"
        return "usable"

    def _login_required_error(self) -> RuntimeError:
        return RuntimeError(
            "X のログインセッションがありません。"
            "X_LOGIN_USERNAME / X_LOGIN_PASSWORD を設定するか、"
            "macOS Keychain `seika-x-login` に `login_username` / `login_password` を保存するか、"
            "`python3 x_feed.py --prepare-login` を実行してください。"
        )

    async def _open_ready_page(self, url: str):
        page = await self.context.new_page()
        try:
            await self._goto_with_fallback(page, url)
            if self._is_login_flow_url(page.url):
                logged_in = await self._try_auto_login(page)
                if logged_in:
                    await self._goto_with_fallback(page, url)
            if self._is_login_flow_url(page.url):
                raise self._login_required_error()
            return page
        except Exception:
            await page.close()
            raise

    async def _ensure_authenticated_x_page(self, page, url: str) -> None:
        text = await self._get_body_inner_text(page)
        page_state = self._classify_x_page_text(text)
        if page_state != "logged_out":
            return
        recovered = await self._recover_logged_out_page(page, url)
        if recovered:
            return
        raise self._login_required_error()

    async def _recover_logged_out_page(self, page, url: str) -> bool:
        logging.warning("X 未ログイン画面を検知したため、再ログインを試行します。")
        logged_in = await self._try_auto_login(page)
        if not logged_in:
            return False
        await self._goto_with_fallback(page, url)
        if self._is_login_flow_url(page.url):
            return False
        text = await self._get_body_inner_text(page)
        return self._classify_x_page_text(text) == "usable"

    async def _goto_with_fallback(self, page, url: str) -> None:
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            return
        except PlaywrightTimeoutError as exc:
            if await self._navigation_reached_target(page, url):
                logging.warning(
                    "X navigation timed out waiting for domcontentloaded, but target page is already reachable; continuing. url=%s current=%s",
                    url,
                    page.url,
                )
                return
            logging.warning(
                "X navigation timed out waiting for domcontentloaded; retrying with commit fallback. url=%s current=%s",
                url,
                page.url,
            )
            await page.goto(url, wait_until="commit", timeout=min(self.timeout_ms, 10000))
            await page.wait_for_timeout(1000)
            if await self._navigation_reached_target(page, url):
                return
            raise exc

    async def _navigation_reached_target(self, page, target_url: str) -> bool:
        current_url = page.url or ""
        if self._is_login_flow_url(current_url):
            return True
        if not self._url_matches_target(current_url, target_url):
            return False
        ready_state = ""
        with suppress(PlaywrightTimeoutError, PlaywrightError):
            evaluated = await page.evaluate("() => document.readyState || ''")
            if isinstance(evaluated, str):
                ready_state = evaluated.strip().lower()
        if ready_state and ready_state != "loading":
            return True
        body = await page.query_selector("body")
        return body is not None

    @staticmethod
    def _url_matches_target(current_url: str, target_url: str) -> bool:
        current = urlparse(current_url)
        target = urlparse(target_url)
        if not current.scheme or not current.netloc:
            return False
        if current.netloc != target.netloc:
            return False
        current_path = current.path.rstrip("/") or "/"
        target_path = target.path.rstrip("/") or "/"
        if current_path != target_path:
            return False
        if target_path == "/search":
            return True
        return True

    @staticmethod
    def _is_login_flow_url(url: str) -> bool:
        normalized = (url or "").lower()
        return (
            "/i/flow/login" in normalized
            or ("/i/jf/onboarding/web" in normalized and "mode=login" in normalized)
            or normalized.rstrip("/").endswith("/login")
        )

    async def _try_auto_login(self, page) -> bool:
        remaining_cooldown = self._auto_login_retry_after_monotonic - time.monotonic()
        if remaining_cooldown > 0:
            logging.warning(
                "X 自動ログインは直近の失敗により一時停止中です。残り約%d秒。",
                int(remaining_cooldown),
            )
            return False
        if not self.login_username or not self.login_password:
            logging.warning(
                "X ログイン画面を検知しましたが、X_LOGIN_USERNAME / X_LOGIN_PASSWORD が未設定のため自動ログインできません。"
            )
            return False

        logging.warning("X ログイン画面を検知したため、自動ログインを試行します。")
        try:
            if not self._is_login_flow_url(page.url):
                await page.goto(
                    "https://x.com/i/flow/login",
                    wait_until="domcontentloaded",
                    timeout=self.timeout_ms,
                )

            if not await self._fill_first_visible(
                page,
                "input[name='text'], input[autocomplete='username'], input[autocomplete='email'], "
                "input[name='username_or_email'], input[data-testid='ocfEnterTextTextInput'], "
                "input[inputmode='text'], input[type='text']",
                self.login_username,
            ):
                logging.warning("X 自動ログイン: ユーザー名入力欄を検出できませんでした。")
                self._cool_down_auto_login(_AUTO_LOGIN_FAILURE_COOLDOWN_SECONDS)
                return False

            password_selector = (
                "input[name='password'], input[type='password'], "
                "input[autocomplete='current-password']"
            )
            if not await self._has_visible(
                page,
                password_selector,
                timeout_ms=min(self.timeout_ms, 6000),
            ):
                if not await self._click_first_visible(
                    page,
                    "button[data-testid='LoginForm_Login_Button'], button:text-is('次へ'), button:text-is('Next'), "
                    "div[role='button']:text-is('次へ'), div[role='button']:text-is('Next'), "
                    "button:text-is('Continue'), div[role='button']:text-is('Continue'), "
                    "button:text-is('Sign in'), div[role='button']:text-is('Sign in')",
                ):
                    logging.warning("X 自動ログイン: 次へボタンを検出できませんでした。")
                    self._cool_down_auto_login(_AUTO_LOGIN_FAILURE_COOLDOWN_SECONDS)
                    return False
                await page.wait_for_timeout(800)

            if not await self._has_visible(
                page,
                password_selector,
                timeout_ms=min(self.timeout_ms, 6000),
            ):
                challenge_value = self.login_email or self.login_username
                if await self._fill_first_visible(
                    page,
                    "input[name='text'], input[autocomplete='username'], input[autocomplete='email'], "
                    "input[name='username_or_email'], input[data-testid='ocfEnterTextTextInput'], "
                    "input[inputmode='text'], input[type='text']",
                    challenge_value,
                ):
                    await self._click_first_visible(
                        page,
                        "button:text-is('次へ'), button:text-is('Next'), "
                        "div[role='button']:text-is('次へ'), div[role='button']:text-is('Next'), "
                        "button:text-is('Continue'), div[role='button']:text-is('Continue')",
                    )
                    await page.wait_for_timeout(800)

            if not await self._fill_first_visible(
                page,
                password_selector,
                self.login_password,
            ):
                logging.warning("X 自動ログイン: パスワード入力欄を検出できませんでした。")
                self._cool_down_auto_login(_AUTO_LOGIN_FAILURE_COOLDOWN_SECONDS)
                return False

            clicked = await self._click_first_visible(
                page,
                "button[data-testid='LoginForm_Login_Button'], button:text-is('ログイン'), button:text-is('Log in'), "
                "div[role='button']:text-is('ログイン'), div[role='button']:text-is('Log in'), "
                "button:text-is('Continue'), div[role='button']:text-is('Continue')",
            )
            if not clicked:
                await page.keyboard.press("Enter")

            await page.wait_for_timeout(1200)
            with suppress(PlaywrightTimeoutError):
                await page.wait_for_load_state("domcontentloaded", timeout=self.timeout_ms)
        except (PlaywrightTimeoutError, PlaywrightError) as exc:
            logging.warning("X 自動ログインに失敗しました: %s", exc)
            self._cool_down_auto_login(_AUTO_LOGIN_FAILURE_COOLDOWN_SECONDS)
            return False

        if self._is_login_flow_url(page.url):
            text = await self._get_body_inner_text(page)
            if self._is_temporarily_limited_login_text(text):
                logging.warning(
                    "X 自動ログインに失敗しました: X側でログイン試行が一時制限されています。"
                )
                self._cool_down_auto_login(_AUTO_LOGIN_TEMP_LIMIT_COOLDOWN_SECONDS)
                return False
            logging.warning("X 自動ログインに失敗しました: ログイン画面から遷移できませんでした。")
            self._cool_down_auto_login(_AUTO_LOGIN_TEMP_LIMIT_COOLDOWN_SECONDS)
            return False

        self._auto_login_retry_after_monotonic = 0.0
        logging.info("X 自動ログインに成功しました。")
        return True

    def _cool_down_auto_login(self, seconds: int) -> None:
        self._auto_login_retry_after_monotonic = max(
            self._auto_login_retry_after_monotonic,
            time.monotonic() + max(1, seconds),
        )

    @staticmethod
    def _is_temporarily_limited_login_text(text: str) -> bool:
        normalized = " ".join((text or "").split()).lower()
        return all(marker in normalized for marker in _AUTO_LOGIN_TEMP_LIMIT_MARKERS)

    async def _find_visible_target(self, page, selector: str, *, timeout_ms: int):
        locator = page.locator(selector)
        timeout = max(200, timeout_ms)
        deadline = time.monotonic() + (timeout / 1000.0)
        while time.monotonic() < deadline:
            try:
                count = await locator.count()
            except PlaywrightError:
                count = 0
            max_candidates = min(count, 12)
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
        target = await self._find_visible_target(page, selector, timeout_ms=timeout_ms)
        return target is not None

    async def _fill_first_visible(self, page, selector: str, value: str) -> bool:
        if not value:
            return False
        target = await self._find_visible_target(
            page,
            selector,
            timeout_ms=min(self.timeout_ms, 6000),
        )
        if target is None:
            return False
        with suppress(PlaywrightTimeoutError, PlaywrightError):
            await target.click()
        try:
            await target.fill(value)
            return True
        except (PlaywrightTimeoutError, PlaywrightError):
            return False

    async def _click_first_visible(self, page, selector: str) -> bool:
        target = await self._find_visible_target(
            page,
            selector,
            timeout_ms=min(self.timeout_ms, 6000),
        )
        if target is None:
            return False
        try:
            await target.click()
            return True
        except (PlaywrightTimeoutError, PlaywrightError):
            return False

    async def _parse_article(self, article) -> Tweet | None:
        status = await self._extract_status(article)
        if not status:
            return None

        account, tweet_id, url = status
        display_name = await self._extract_display_name(article, account)
        media_kind = await self._extract_media_kind(article)

        text_node = await article.query_selector("[data-testid='tweetText']")
        text = (await text_node.inner_text()).strip() if text_node else ""

        social_node = await article.query_selector("[data-testid='socialContext']")
        social_text = (await social_node.inner_text()).strip() if social_node else ""

        article_text = (await article.inner_text()).strip()
        is_reply = is_reply_tweet(article_text, social_text)
        is_pinned = is_pinned_tweet(article_text, social_text)

        return Tweet(
            account=account,
            tweet_id=tweet_id,
            url=url,
            text=text,
            is_reply=is_reply,
            is_pinned=is_pinned,
            display_name=display_name,
            media_kind=media_kind,
        )

    async def _extract_display_name(self, article, account: str) -> str:
        user_name_node = await article.query_selector("[data-testid='User-Name']")
        if user_name_node is None:
            return account
        raw = (await user_name_node.inner_text()).strip()
        return pick_display_name(raw, account)

    async def _extract_media_kind(self, article) -> str:
        if await article.query_selector(
            "video, img[src*='ext_tw_video_thumb/'], img[src*='amplify_video_thumb/']"
        ):
            return "video"
        if await article.query_selector(
            "[data-testid='tweetPhoto'], a[href*='/photo/'], img[src*='pbs.twimg.com/media/']"
        ):
            return "image"
        return "none"

    async def _extract_status(self, article) -> tuple[str, str, str] | None:
        time_nodes = await article.query_selector_all("a[href*='/status/'] time")
        for node in time_nodes:
            href = await node.evaluate("el => el.closest('a')?.getAttribute('href')")
            parsed = parse_status_href(href)
            if parsed:
                return parsed

        anchors = await article.query_selector_all("a[href*='/status/']")
        for anchor in anchors:
            href = await anchor.get_attribute("href")
            parsed = parse_status_href(href)
            if parsed:
                return parsed
        return None
