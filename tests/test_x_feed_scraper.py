from __future__ import annotations

import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from x_feed import PLAYWRIGHT_AVAILABLE, XScraper
from x_feed import PlaywrightTimeoutError


class _FakePage:
    def __init__(self, urls: list[str]) -> None:
        self._urls = list(urls)
        self.url = ""
        self.goto_calls: list[str] = []
        self.wait_for_selector = AsyncMock()
        self.query_selector_all = AsyncMock(return_value=[])
        self.query_selector = AsyncMock(return_value=None)
        self.evaluate = AsyncMock(return_value="")
        self.close = AsyncMock()
        self.wait_for_timeout = AsyncMock()
        self.wait_for_load_state = AsyncMock()
        self.keyboard = SimpleNamespace(press=AsyncMock())

    async def goto(self, url: str, **_: object) -> None:
        self.goto_calls.append(url)
        if self._urls:
            self.url = self._urls.pop(0)
        else:
            self.url = url


class _FakeTarget:
    def __init__(self, *, visible: bool, click_error: Exception | None = None) -> None:
        self.visible = visible
        self.clicked = False
        self.click_attempts = 0
        self.click_error = click_error
        self.filled: str | None = None

    async def is_visible(self) -> bool:
        return self.visible

    async def click(self) -> None:
        self.click_attempts += 1
        if self.click_error is not None:
            raise self.click_error
        self.clicked = True

    async def fill(self, value: str) -> None:
        self.filled = value


class _FakeLocator:
    def __init__(self, targets: list[_FakeTarget]) -> None:
        self._targets = targets

    async def count(self) -> int:
        return len(self._targets)

    def nth(self, index: int) -> _FakeTarget:
        return self._targets[index]


class _DelayedLocator(_FakeLocator):
    def __init__(self, targets: list[_FakeTarget], *, empty_counts: int) -> None:
        super().__init__(targets)
        self._empty_counts = empty_counts

    async def count(self) -> int:
        if self._empty_counts > 0:
            self._empty_counts -= 1
            return 0
        return await super().count()


class _FakeLocatorPage:
    def __init__(self, mapping: dict[str, _FakeLocator]) -> None:
        self._mapping = mapping
        self.wait_for_timeout = AsyncMock()

    def locator(self, selector: str) -> _FakeLocator:
        return self._mapping.get(selector, _FakeLocator([]))


class _FakeArticle:
    def __init__(self, selector_hits: dict[str, object | None]) -> None:
        self._selector_hits = selector_hits

    async def query_selector(self, selector: str):
        return self._selector_hits.get(selector)


class _FakeNode:
    def __init__(self, *, text: str = "", href: str = "") -> None:
        self._text = text
        self._href = href

    async def inner_text(self) -> str:
        return self._text

    async def get_attribute(self, name: str) -> str:
        if name == "href":
            return self._href
        return ""

    async def evaluate(self, _script: str) -> str:
        return self._href


class _ParsedFakeArticle:
    def __init__(self, *, tweet_id: str, text: str) -> None:
        self._tweet_id = tweet_id
        self._text = text

    async def query_selector(self, selector: str):
        if selector == "[data-testid='tweetText']":
            return _FakeNode(text=self._text)
        if selector == "[data-testid='User-Name']":
            return _FakeNode(text="Zenless Zone Zero\n@ZenlessWorld")
        return None

    async def query_selector_all(self, selector: str):
        if selector == "a[href*='/status/'] time":
            return []
        if selector == "a[href*='/status/']":
            return [_FakeNode(href=f"/ZenlessWorld/status/{self._tweet_id}")]
        return []

    async def inner_text(self) -> str:
        return self._text


class _TimeoutOncePage(_FakePage):
    def __init__(self, urls: list[str]) -> None:
        super().__init__(urls)
        self._should_timeout = True

    async def goto(self, url: str, **_: object) -> None:
        await super().goto(url, **_)
        if self._should_timeout:
            self._should_timeout = False
            raise PlaywrightTimeoutError("Page.goto: Timeout 30000ms exceeded.")


@unittest.skipUnless(PLAYWRIGHT_AVAILABLE, "playwright is not installed")
class XFeedScraperTests(unittest.IsolatedAsyncioTestCase):
    def test_build_live_search_url_matches_zenless_source_url(self) -> None:
        scraper = XScraper(SimpleNamespace(), 1000)

        self.assertEqual(
            scraper._build_live_search_url("from:ZenlessWorld"),
            "https://x.com/search?q=from%3AZenlessWorld&f=live",
        )

    async def test_fetch_search_tweets_scrolls_until_limit(self) -> None:
        articles = [
            _ParsedFakeArticle(tweet_id="100", text="first"),
            _ParsedFakeArticle(tweet_id="101", text="second"),
            _ParsedFakeArticle(tweet_id="102", text="third"),
        ]
        page = _FakePage(["https://x.com/search?q=from%3AZenlessWorld&f=live"])
        page.query_selector_all.side_effect = [
            [articles[0]],
            articles,
        ]
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(context, 1000)

        result = await scraper.fetch_search_tweets("from:ZenlessWorld", limit=3)

        self.assertEqual([tweet.tweet_id for tweet in result], ["100", "101", "102"])
        self.assertEqual([tweet.text for tweet in result], ["first", "second", "third"])
        self.assertEqual(
            page.goto_calls,
            ["https://x.com/search?q=from%3AZenlessWorld&f=live"],
        )
        self.assertIn(
            call("() => window.scrollBy(0, Math.max(window.innerHeight * 2, 1200))"),
            page.evaluate.await_args_list,
        )
        page.close.assert_awaited_once()

    async def test_fetch_recent_tweets_retries_with_auto_login(self) -> None:
        page = _FakePage(
            [
                "https://x.com/i/flow/login",
                "https://x.com/gkmas_official",
            ]
        )
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(
            context,
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_try_auto_login", AsyncMock(return_value=True)) as mocked_login:
            result = await scraper.fetch_recent_tweets("gkmas_official", limit=5)

        self.assertEqual(result, [])
        mocked_login.assert_awaited_once_with(page)
        self.assertEqual(
            page.goto_calls,
            [
                "https://x.com/gkmas_official",
                "https://x.com/gkmas_official",
            ],
        )
        page.close.assert_awaited_once()

    async def test_fetch_recent_tweets_raises_when_not_logged_in_and_no_credentials(self) -> None:
        page = _FakePage(["https://x.com/i/flow/login"])
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(context, 1000)

        with self.assertRaisesRegex(RuntimeError, "X_LOGIN_USERNAME / X_LOGIN_PASSWORD"):
            await scraper.fetch_recent_tweets("gkmas_official", limit=5)
        page.close.assert_awaited_once()

    async def test_fetch_recent_tweets_raises_when_auto_login_fails(self) -> None:
        page = _FakePage(["https://x.com/i/flow/login"])
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(
            context,
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_try_auto_login", AsyncMock(return_value=False)) as mocked_login:
            with self.assertRaisesRegex(RuntimeError, "X_LOGIN_USERNAME / X_LOGIN_PASSWORD"):
                await scraper.fetch_recent_tweets("gkmas_official", limit=5)

        mocked_login.assert_awaited_once_with(page)
        page.close.assert_awaited_once()

    async def test_fetch_search_tweets_uses_live_search_url(self) -> None:
        page = _FakePage(
            [
                "https://x.com/i/flow/login",
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ]
        )
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(
            context,
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_try_auto_login", AsyncMock(return_value=True)) as mocked_login:
            result = await scraper.fetch_search_tweets("ZZZ Redemption Code", limit=5)

        self.assertEqual(result, [])
        mocked_login.assert_awaited_once_with(page)
        self.assertEqual(
            page.goto_calls,
            [
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ],
        )
        page.close.assert_awaited_once()

    async def test_fetch_search_page_text_uses_live_search_url(self) -> None:
        page = _FakePage(
            [
                "https://x.com/i/flow/login",
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ]
        )
        page.evaluate.return_value = "ZZZ Redemption Code: ZZZFREE100"
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(
            context,
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_try_auto_login", AsyncMock(return_value=True)) as mocked_login:
            result = await scraper.fetch_search_page_text("ZZZ Redemption Code")

        self.assertEqual(result, "ZZZ Redemption Code: ZZZFREE100")
        mocked_login.assert_awaited_once_with(page)
        self.assertEqual(
            page.goto_calls,
            [
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ],
        )
        page.close.assert_awaited_once()

    async def test_fetch_search_page_text_continues_when_domcontentloaded_times_out_but_target_loaded(self) -> None:
        page = _TimeoutOncePage(
            [
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ]
        )
        async def _evaluate(script: str):
            if "document.readyState" in script:
                return "interactive"
            return "ZZZ Redemption Code: ZZZFREE100"

        page.evaluate.side_effect = _evaluate
        page.query_selector.return_value = object()
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(context, 1000)

        result = await scraper.fetch_search_page_text("ZZZ Redemption Code")

        self.assertEqual(result, "ZZZ Redemption Code: ZZZFREE100")
        self.assertEqual(
            page.goto_calls,
            [
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ],
        )
        page.close.assert_awaited_once()

    async def test_fetch_search_page_text_raises_for_generic_error_page(self) -> None:
        page = _FakePage(
            [
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ]
        )
        page.evaluate.return_value = (
            "Something went wrong. Try reloading. Terms of Service Privacy Policy © 2026 X Corp."
        )
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(context, 1000)

        with self.assertRaisesRegex(RuntimeError, "エラー画面または未ログイン画面"):
            await scraper.fetch_search_page_text("ZZZ Redemption Code")

        page.close.assert_awaited_once()

    async def test_fetch_search_page_text_recovers_from_logged_out_search_page_with_auto_login(self) -> None:
        page = _FakePage(
            [
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ]
        )
        logged_out_text = (
            "Join today. Create account. Already have an account? Sign in. "
            "Terms of Service Privacy Policy © 2026 X Corp."
        )
        ready_text = "ZZZ Redemption Code: ZZZFREE100"
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(
            context,
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        calls = {"count": 0}

        async def _fake_body_text(_page):
            calls["count"] += 1
            if calls["count"] == 1:
                return logged_out_text
            return ready_text

        with patch.object(scraper, "_try_auto_login", AsyncMock(return_value=True)) as mocked_login:
            with patch.object(
                scraper,
                "_get_body_inner_text",
                AsyncMock(side_effect=_fake_body_text),
            ):
                result = await scraper.fetch_search_page_text("ZZZ Redemption Code")

        self.assertEqual(result, ready_text)
        mocked_login.assert_awaited_once_with(page)
        self.assertEqual(
            page.goto_calls,
            [
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ],
        )
        page.close.assert_awaited_once()

    async def test_fetch_search_page_text_recovers_from_modern_logged_out_search_page_with_auto_login(self) -> None:
        page = _FakePage(
            [
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
                "https://x.com/search?q=ZZZ+Redemption+Code&f=live",
            ]
        )
        logged_out_text = (
            "See what's happening Select an option below: Continue with phone "
            "Google で続ける Continue with Apple or Email or username Continue "
            "By continuing, you agree to our Terms of Service, Privacy Policy and Cookie Use."
        )
        ready_text = "ZZZ Redemption Code: ZZZFREE100"
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(
            context,
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        calls = {"count": 0}

        async def _fake_body_text(_page):
            calls["count"] += 1
            if calls["count"] == 1:
                return logged_out_text
            return ready_text

        with patch.object(scraper, "_try_auto_login", AsyncMock(return_value=True)) as mocked_login:
            with patch.object(
                scraper,
                "_get_body_inner_text",
                AsyncMock(side_effect=_fake_body_text),
            ):
                result = await scraper.fetch_search_page_text("ZZZ Redemption Code")

        self.assertEqual(result, ready_text)
        mocked_login.assert_awaited_once_with(page)
        page.close.assert_awaited_once()

    async def test_fetch_recent_tweets_raises_login_required_when_search_page_is_logged_out_and_no_credentials(self) -> None:
        page = _FakePage(["https://x.com/gkmas_official"])
        page.evaluate.return_value = (
            "Join today. Create account. Already have an account? Sign in. "
            "Terms of Service Privacy Policy © 2026 X Corp."
        )
        context = SimpleNamespace(new_page=AsyncMock(return_value=page))
        scraper = XScraper(context, 1000)

        with self.assertRaisesRegex(RuntimeError, "X_LOGIN_USERNAME / X_LOGIN_PASSWORD"):
            await scraper.fetch_recent_tweets("gkmas_official", limit=5)

        page.close.assert_awaited_once()

    async def test_fill_first_visible_uses_second_candidate_when_first_hidden(self) -> None:
        selector = "input[name='text']"
        first = _FakeTarget(visible=False)
        second = _FakeTarget(visible=True)
        page = _FakeLocatorPage({selector: _FakeLocator([first, second])})
        scraper = XScraper(SimpleNamespace(), 1000)

        ok = await scraper._fill_first_visible(page, selector, "hello")
        self.assertTrue(ok)
        self.assertFalse(first.clicked)
        self.assertTrue(second.clicked)
        self.assertEqual(second.filled, "hello")

    async def test_fill_first_visible_waits_for_delayed_candidates(self) -> None:
        selector = "input[name='text']"
        target = _FakeTarget(visible=True)
        page = _FakeLocatorPage({selector: _DelayedLocator([target], empty_counts=2)})
        scraper = XScraper(SimpleNamespace(), 1000)

        ok = await scraper._fill_first_visible(page, selector, "hello")

        self.assertTrue(ok)
        self.assertTrue(target.clicked)
        self.assertEqual(target.filled, "hello")
        self.assertGreaterEqual(page.wait_for_timeout.await_count, 2)

    async def test_fill_first_visible_fills_when_click_times_out(self) -> None:
        selector = "input[name='username_or_email']"
        target = _FakeTarget(
            visible=True,
            click_error=PlaywrightTimeoutError("click intercepted"),
        )
        page = _FakeLocatorPage({selector: _FakeLocator([target])})
        scraper = XScraper(SimpleNamespace(), 1000)

        ok = await scraper._fill_first_visible(page, selector, "hello")

        self.assertTrue(ok)
        self.assertEqual(target.click_attempts, 1)
        self.assertEqual(target.filled, "hello")

    async def test_try_auto_login_does_not_goto_when_already_in_login_flow(self) -> None:
        page = SimpleNamespace(
            url="https://x.com/i/flow/login",
            goto=AsyncMock(),
            wait_for_timeout=AsyncMock(),
            wait_for_load_state=AsyncMock(),
            keyboard=SimpleNamespace(press=AsyncMock()),
        )

        async def _wait_for_timeout(ms: int) -> None:
            if ms >= 1200:
                page.url = "https://x.com/home"

        page.wait_for_timeout.side_effect = _wait_for_timeout

        scraper = XScraper(
            SimpleNamespace(),
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_fill_first_visible", AsyncMock(side_effect=[True, True])):
            with patch.object(scraper, "_click_first_visible", AsyncMock(return_value=True)):
                with patch.object(scraper, "_has_visible", AsyncMock(return_value=True)):
                    ok = await scraper._try_auto_login(page)

        self.assertTrue(ok)
        page.goto.assert_not_awaited()

    async def test_try_auto_login_supports_onboarding_login_with_password_visible(self) -> None:
        page = SimpleNamespace(
            url="https://x.com/i/jf/onboarding/web?mode=login",
            goto=AsyncMock(),
            wait_for_timeout=AsyncMock(),
            wait_for_load_state=AsyncMock(),
            keyboard=SimpleNamespace(press=AsyncMock()),
        )

        async def _wait_for_timeout(ms: int) -> None:
            if ms >= 1200:
                page.url = "https://x.com/home"

        page.wait_for_timeout.side_effect = _wait_for_timeout

        scraper = XScraper(
            SimpleNamespace(),
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_fill_first_visible", AsyncMock(side_effect=[True, True])) as fill:
            with patch.object(scraper, "_click_first_visible", AsyncMock(return_value=True)) as click:
                with patch.object(scraper, "_has_visible", AsyncMock(return_value=True)) as has_visible:
                    ok = await scraper._try_auto_login(page)

        self.assertTrue(ok)
        page.goto.assert_not_awaited()
        self.assertEqual(fill.await_count, 2)
        self.assertEqual(has_visible.await_count, 2)
        click.assert_awaited_once()

    async def test_try_auto_login_uses_exact_continue_selector(self) -> None:
        page = SimpleNamespace(
            url="https://x.com/i/jf/onboarding/web?mode=login",
            goto=AsyncMock(),
            wait_for_timeout=AsyncMock(),
            wait_for_load_state=AsyncMock(),
            keyboard=SimpleNamespace(press=AsyncMock()),
        )

        async def _wait_for_timeout(ms: int) -> None:
            if ms >= 1200:
                page.url = "https://x.com/home"

        page.wait_for_timeout.side_effect = _wait_for_timeout

        scraper = XScraper(
            SimpleNamespace(),
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_fill_first_visible", AsyncMock(side_effect=[True, True])) as fill:
            with patch.object(scraper, "_click_first_visible", AsyncMock(return_value=True)) as click:
                with patch.object(scraper, "_has_visible", AsyncMock(side_effect=[False, True])):
                    ok = await scraper._try_auto_login(page)

        self.assertTrue(ok)
        self.assertEqual(fill.await_count, 2)
        self.assertEqual(click.await_count, 2)
        next_selector = click.await_args_list[0].args[1]
        self.assertIn("button:text-is('Continue')", next_selector)
        self.assertNotIn("button:has-text('Continue')", next_selector)

    async def test_try_auto_login_cools_down_when_x_temporarily_limits_login(self) -> None:
        page = SimpleNamespace(
            url="https://x.com/i/jf/onboarding/web?mode=login",
            goto=AsyncMock(),
            wait_for_timeout=AsyncMock(),
            wait_for_load_state=AsyncMock(),
            keyboard=SimpleNamespace(press=AsyncMock()),
            evaluate=AsyncMock(
                return_value=(
                    "We’ve temporarily limited your login. Please try again later."
                )
            ),
            query_selector=AsyncMock(return_value=None),
        )

        scraper = XScraper(
            SimpleNamespace(),
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_fill_first_visible", AsyncMock(side_effect=[True, True])):
            with patch.object(scraper, "_click_first_visible", AsyncMock(return_value=True)):
                with patch.object(scraper, "_has_visible", AsyncMock(return_value=True)):
                    ok = await scraper._try_auto_login(page)

        self.assertFalse(ok)
        self.assertGreater(
            scraper._auto_login_retry_after_monotonic,
            time.monotonic() + 1500,
        )

    async def test_try_auto_login_cools_down_long_when_login_screen_remains(self) -> None:
        page = SimpleNamespace(
            url="https://x.com/i/jf/onboarding/web?mode=login",
            goto=AsyncMock(),
            wait_for_timeout=AsyncMock(),
            wait_for_load_state=AsyncMock(),
            keyboard=SimpleNamespace(press=AsyncMock()),
            evaluate=AsyncMock(return_value="Still on login"),
            query_selector=AsyncMock(return_value=None),
        )

        scraper = XScraper(
            SimpleNamespace(),
            1000,
            login_username="user@example.com",
            login_password="password",
        )

        with patch.object(scraper, "_fill_first_visible", AsyncMock(side_effect=[True, True])):
            with patch.object(scraper, "_click_first_visible", AsyncMock(return_value=True)):
                with patch.object(scraper, "_has_visible", AsyncMock(return_value=True)):
                    ok = await scraper._try_auto_login(page)

        self.assertFalse(ok)
        self.assertGreater(
            scraper._auto_login_retry_after_monotonic,
            time.monotonic() + 1500,
        )

    async def test_try_auto_login_skips_while_cooling_down(self) -> None:
        page = SimpleNamespace(
            url="https://x.com/i/jf/onboarding/web?mode=login",
            goto=AsyncMock(),
        )
        scraper = XScraper(
            SimpleNamespace(),
            1000,
            login_username="user@example.com",
            login_password="password",
        )
        scraper._auto_login_retry_after_monotonic = time.monotonic() + 60

        with patch.object(scraper, "_fill_first_visible", AsyncMock(return_value=True)) as fill:
            ok = await scraper._try_auto_login(page)

        self.assertFalse(ok)
        fill.assert_not_awaited()

    def test_is_login_flow_url_detects_onboarding_login(self) -> None:
        self.assertTrue(
            XScraper._is_login_flow_url("https://x.com/i/jf/onboarding/web?mode=login")
        )

    async def test_extract_media_kind_detects_video_thumbnail(self) -> None:
        article = _FakeArticle(
            {"video, img[src*='ext_tw_video_thumb/'], img[src*='amplify_video_thumb/']": object()}
        )
        scraper = XScraper(SimpleNamespace(), 1000)

        media_kind = await scraper._extract_media_kind(article)

        self.assertEqual(media_kind, "video")

    async def test_extract_media_kind_detects_image_when_no_video(self) -> None:
        article = _FakeArticle(
            {
                "video, img[src*='ext_tw_video_thumb/'], img[src*='amplify_video_thumb/']": None,
                "[data-testid='tweetPhoto'], a[href*='/photo/'], img[src*='pbs.twimg.com/media/']": object(),
            }
        )
        scraper = XScraper(SimpleNamespace(), 1000)

        media_kind = await scraper._extract_media_kind(article)

        self.assertEqual(media_kind, "image")

    async def test_extract_media_kind_returns_none_for_text_only(self) -> None:
        article = _FakeArticle(
            {
                "video, img[src*='ext_tw_video_thumb/'], img[src*='amplify_video_thumb/']": None,
                "[data-testid='tweetPhoto'], a[href*='/photo/'], img[src*='pbs.twimg.com/media/']": None,
            }
        )
        scraper = XScraper(SimpleNamespace(), 1000)

        media_kind = await scraper._extract_media_kind(article)

        self.assertEqual(media_kind, "none")
