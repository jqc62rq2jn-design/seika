from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from x_feed import XScraper


class _FakePage:
    def __init__(self, urls: list[str]) -> None:
        self._urls = list(urls)
        self.url = ""
        self.goto_calls: list[str] = []
        self.wait_for_selector = AsyncMock()
        self.query_selector_all = AsyncMock(return_value=[])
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


class XFeedScraperTests(unittest.IsolatedAsyncioTestCase):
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

