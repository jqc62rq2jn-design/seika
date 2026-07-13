from __future__ import annotations

import datetime as dt
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from kintai_automation import (
    KintaiAutomationConfig,
    KintaiPreflightDecision,
    KintaiRunResult,
    KintaiWorkAssignment,
    run_kintai_automation,
)


_LOGIN_URL = "https://e-timecard.ne.jp/s/EPPLGN01/staff/"
_CLOSETERM_URL = "https://e-timecard.ne.jp/s/EPSINP03/closetermApply/0/"
_MAIL_URL = "https://e-timecard.ne.jp/s/EPSINP04/send/"
_TARGET_DATE = dt.date(2026, 7, 13)
_ROW_INDEX = 3


class _FakePlaywrightTimeoutError(Exception):
    pass


class _FakeLocator:
    def __init__(
        self,
        page: _FakePage,
        selector: str,
        *,
        scope: str = "page",
    ) -> None:
        self.page = page
        self.selector = selector
        self.scope = scope

    @property
    def first(self) -> _FakeLocator:
        return self

    def nth(self, _index: int) -> _FakeLocator:
        return self

    def locator(self, selector: str) -> _FakeLocator:
        if selector == "xpath=ancestor::tr[1]":
            return _FakeLocator(self.page, selector, scope="row")
        if self.scope == "row" and selector == 'input[name="regist"][value="申請"]':
            return _FakeLocator(self.page, selector, scope="row_apply")
        if self.scope == "row" and selector == 'input[name="regist"][value="申請取消"]':
            return _FakeLocator(self.page, selector, scope="row_cancel")
        return _FakeLocator(self.page, selector, scope=self.scope)

    async def count(self) -> int:
        if self.scope in {"row", "row_apply"}:
            return 1
        if self.scope == "row_cancel":
            return 0

        if self.page.screen == "login":
            if self.selector in {"#compId", "#userId", 'input[name="pwd"]', "body"}:
                return 1
            if 'img[alt="ログイン"]' in self.selector:
                return 1
            return 0

        if self.page.screen == "closeterm":
            if self.selector in {"body", "text=タイムカード"}:
                return 1
            if self.selector in {
                'input[id^="startTimeInput"]',
                'input[id^="endTimeInput"]',
                f"#remark{_ROW_INDEX}",
                f"#startTimeInput{_ROW_INDEX}",
                f"#endTimeInput{_ROW_INDEX}",
                f"#rstTimeInput{_ROW_INDEX}",
                f"#nightRstTimeInput{_ROW_INDEX}",
                f"#workPlaceKbnOffice{_ROW_INDEX}",
                f"#workPlaceKbnHome{_ROW_INDEX}",
                'input[name="dailyChk"]',
            }:
                return 1
            return 0

        if self.page.screen == "mail":
            if self.selector in {
                "body",
                'input[name="approverList[0].approverchk"]',
                'input[name="send"][value="メール送信"]',
            }:
                return 1
            return 0

        return 1 if self.selector == "body" else 0

    async def fill(self, value: str) -> None:
        if self.page.fail_fill_selector == self.selector:
            raise RuntimeError(f"fill failed: {self.selector}")
        self.page.filled[self.selector] = value

    async def press(self, key: str) -> None:
        self.page.pressed.append((self.selector, key))
        if self.selector == 'input[name="pwd"]' and key == "Enter":
            self.page.complete_login()

    async def click(self, **_kwargs) -> None:
        self.page.clicked.append(self.selector)
        if self.scope == "row_apply":
            self.page.row_apply_clicks += 1
            self.page.screen = "mail"
            self.page.url = _MAIL_URL
            return
        if 'img[alt="ログイン"]' in self.selector:
            self.page.complete_login()
            return
        if self.selector == 'input[name="send"][value="メール送信"]':
            self.page.mail_clicks += 1
            self.page.screen = "sent"
            self.page.url = _CLOSETERM_URL

    async def is_checked(self) -> bool:
        return self.page.checked.get(self.selector, False)

    async def check(self, **_kwargs) -> None:
        self.page.checked[self.selector] = True

    async def uncheck(self, **_kwargs) -> None:
        self.page.checked[self.selector] = False

    async def inner_text(self) -> str:
        if self.scope == "row":
            return "13日"
        if self.selector != "body":
            return ""
        if self.page.screen == "login":
            return "e-TimeCard ログイン"
        if self.page.screen == "closeterm":
            return "2026年7月\nタイムカード\n13日"
        if self.page.screen == "mail":
            return "申請メールを送信します\nメール送信ボタン"
        return "送信完了"


class _FakePage:
    def __init__(
        self,
        *,
        expected_workplace: str,
        fail_fill_selector: str | None = None,
        unsafe_url_after_goto: bool = False,
    ) -> None:
        self.expected_workplace = expected_workplace
        self.fail_fill_selector = fail_fill_selector
        self.unsafe_url_after_goto = unsafe_url_after_goto
        self.url = ""
        self.screen = "login"
        self.filled: dict[str, str] = {}
        self.checked: dict[str, bool] = {
            f"#workPlaceKbnOffice{_ROW_INDEX}": expected_workplace != "office",
            f"#workPlaceKbnHome{_ROW_INDEX}": expected_workplace != "home",
        }
        self.clicked: list[str] = []
        self.pressed: list[tuple[str, str]] = []
        self.screenshot_paths: list[str] = []
        self.load_states: list[str] = []
        self.row_apply_clicks = 0
        self.mail_clicks = 0
        self.default_timeout_ms = 0
        self.dialog_handler = None

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, selector)

    async def goto(self, url: str, **_kwargs) -> None:
        self.screen = "login"
        self.url = "https://malicious.example.invalid/login" if self.unsafe_url_after_goto else url

    async def title(self) -> str:
        return "e-TimeCard"

    async def evaluate(self, script: str, _arg=None):
        if "Jobコード" in script and "未申請" in script:
            return False
        if "hasDailyElements" in script:
            return [
                {
                    "idx": _ROW_INDEX,
                    "day": _TARGET_DATE.day,
                    "dayText": f"{_TARGET_DATE.day}日",
                    "hasApply": True,
                    "hasCancel": False,
                }
            ]
        raise AssertionError("unexpected page.evaluate call in fake browser workflow")

    async def wait_for_url(self, pattern: re.Pattern[str]) -> None:
        if pattern.search(self.url) is None:
            raise _FakePlaywrightTimeoutError(f"URL did not match: {self.url}")

    async def wait_for_selector(self, selector: str, **_kwargs) -> None:
        if await self.locator(selector).count() == 0:
            raise _FakePlaywrightTimeoutError(f"selector not found: {selector}")

    async def wait_for_load_state(self, state: str) -> None:
        self.load_states.append(state)

    async def screenshot(self, *, path: str, **_kwargs) -> None:
        self.screenshot_paths.append(path)

    def set_default_timeout(self, timeout_ms: int) -> None:
        self.default_timeout_ms = timeout_ms

    def on(self, event: str, handler) -> None:
        if event == "dialog":
            self.dialog_handler = handler

    def complete_login(self) -> None:
        self.screen = "closeterm"
        self.url = _CLOSETERM_URL


class _FakeBrowserContext:
    def __init__(self, page: _FakePage) -> None:
        self.page = page
        self.new_page_calls = 0

    async def new_page(self) -> _FakePage:
        self.new_page_calls += 1
        return self.page


class _FakeBrowser:
    def __init__(self, context: _FakeBrowserContext) -> None:
        self.context = context
        self.context_kwargs: dict[str, object] = {}

    async def new_context(self, **kwargs) -> _FakeBrowserContext:
        self.context_kwargs = kwargs
        return self.context


class _FakeChromium:
    def __init__(self, browser: _FakeBrowser) -> None:
        self.browser = browser
        self.launch_kwargs: dict[str, object] = {}

    async def launch(self, **kwargs) -> _FakeBrowser:
        self.launch_kwargs = kwargs
        return self.browser


class _FakePlaywright:
    def __init__(self, chromium: _FakeChromium) -> None:
        self.chromium = chromium


class _FakePlaywrightManager:
    def __init__(self, page: _FakePage) -> None:
        self.context = _FakeBrowserContext(page)
        self.browser = _FakeBrowser(self.context)
        self.chromium = _FakeChromium(self.browser)
        self.playwright = _FakePlaywright(self.chromium)
        self.entered = False
        self.exited = False

    async def __aenter__(self) -> _FakePlaywright:
        self.entered = True
        return self.playwright

    async def __aexit__(self, _exc_type, _exc, _tb) -> bool:
        self.exited = True
        return False


def _fake_playwright_modules(manager: _FakePlaywrightManager) -> dict[str, types.ModuleType]:
    package = types.ModuleType("playwright")
    package.__path__ = []  # type: ignore[attr-defined]
    async_api = types.ModuleType("playwright.async_api")
    async_api.TimeoutError = _FakePlaywrightTimeoutError  # type: ignore[attr-defined]
    async_api.async_playwright = lambda: manager  # type: ignore[attr-defined]
    package.async_api = async_api  # type: ignore[attr-defined]
    return {"playwright": package, "playwright.async_api": async_api}


def _preflight() -> KintaiPreflightDecision:
    assignment = KintaiWorkAssignment(
        work_date=_TARGET_DATE,
        apply_run_date=dt.date(2026, 7, 14),
        start_time="2000",
        end_time="3210",
        break_minutes="0",
        night_break_minutes="120",
        workplace="office",
    )
    return KintaiPreflightDecision(
        skipped=False,
        reason="ready",
        run_date=dt.date(2026, 7, 14),
        target_date=_TARGET_DATE,
        start_time=assignment.start_time,
        end_time=assignment.end_time,
        break_minutes=assignment.break_minutes,
        night_break_minutes=assignment.night_break_minutes,
        target_work_dates=(_TARGET_DATE.isoformat(),),
        daily_target_date=_TARGET_DATE,
        daily_work_assignments=(assignment,),
    )


class KintaiBrowserWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def _run(
        self,
        *,
        request_send_mail: bool,
        workplace_override: str | None = None,
        fail_fill_selector: str | None = None,
        unsafe_url_after_goto: bool = False,
    ) -> tuple[KintaiRunResult, _FakePage, _FakePlaywrightManager]:
        expected_workplace = workplace_override or "office"
        page = _FakePage(
            expected_workplace=expected_workplace,
            fail_fill_selector=fail_fill_selector,
            unsafe_url_after_goto=unsafe_url_after_goto,
        )
        manager = _FakePlaywrightManager(page)
        modules = _fake_playwright_modules(manager)

        with tempfile.TemporaryDirectory() as tmp_dir:
            config = KintaiAutomationConfig(
                login_url=_LOGIN_URL,
                corp_id="corp-id",
                user_id="user-id",
                password="secret-password",
                artifacts_dir=str(Path(tmp_dir) / "artifacts"),
                final_mail_send_enabled=True,
            )
            with (
                patch.dict(sys.modules, modules),
                patch("kintai_automation.resolve_kintai_preflight", return_value=_preflight()),
                patch("kintai_automation.asyncio.sleep", new=AsyncMock()),
            ):
                result = await run_kintai_automation(
                    config,
                    source="test-browser-workflow",
                    request_send_mail=request_send_mail,
                    workplace=workplace_override,
                )

        return result, page, manager

    async def test_office_workflow_without_mail_returns_applied_result(self) -> None:
        result, page, manager = await self._run(request_send_mail=False)

        self.assertTrue(result.ok, result.reason)
        self.assertFalse(result.skipped)
        self.assertFalse(result.sent_mail)
        self.assertIn("勤怠処理が完了しました", result.reason)
        self.assertIn(f"target_work_dates=[{_TARGET_DATE.isoformat()}]", result.reason)
        self.assertEqual(result.final_url, _MAIL_URL)
        self.assertEqual(result.dialogs, ())
        self.assertEqual(result.source, "test-browser-workflow")
        self.assertEqual(page.filled["#compId"], "corp-id")
        self.assertEqual(page.filled["#userId"], "user-id")
        self.assertEqual(page.filled['input[name="pwd"]'], "secret-password")
        self.assertEqual(page.filled[f"#startTimeInput{_ROW_INDEX}"], "2000")
        self.assertEqual(page.filled[f"#endTimeInput{_ROW_INDEX}"], "3210")
        self.assertTrue(page.checked[f"#workPlaceKbnOffice{_ROW_INDEX}"])
        self.assertFalse(page.checked[f"#workPlaceKbnHome{_ROW_INDEX}"])
        self.assertEqual(page.row_apply_clicks, 1)
        self.assertEqual(page.mail_clicks, 0)
        self.assertEqual(len(page.screenshot_paths), 1)
        self.assertTrue(manager.entered)
        self.assertTrue(manager.exited)

    async def test_home_workflow_with_mail_returns_sent_result(self) -> None:
        result, page, manager = await self._run(
            request_send_mail=True,
            workplace_override="home",
        )

        self.assertTrue(result.ok, result.reason)
        self.assertFalse(result.skipped)
        self.assertTrue(result.sent_mail)
        self.assertEqual(result.final_url, _CLOSETERM_URL)
        self.assertTrue(page.checked[f"#workPlaceKbnHome{_ROW_INDEX}"])
        self.assertFalse(page.checked[f"#workPlaceKbnOffice{_ROW_INDEX}"])
        self.assertEqual(page.mail_clicks, 1)
        self.assertEqual(len(page.screenshot_paths), 1)
        self.assertTrue(manager.exited)

    async def test_mid_workflow_failure_returns_error_and_cleans_up(self) -> None:
        result, page, manager = await self._run(
            request_send_mail=True,
            fail_fill_selector=f"#endTimeInput{_ROW_INDEX}",
        )

        self.assertFalse(result.ok)
        self.assertFalse(result.skipped)
        self.assertFalse(result.sent_mail)
        self.assertIn(f"fill failed: #endTimeInput{_ROW_INDEX}", result.reason)
        self.assertEqual(result.final_url, _CLOSETERM_URL)
        self.assertEqual(result.dialogs, ())
        self.assertEqual(len(page.screenshot_paths), 1)
        self.assertTrue(manager.exited)

    async def test_disallowed_url_stops_before_credentials_and_cleans_up(self) -> None:
        result, page, manager = await self._run(
            request_send_mail=True,
            unsafe_url_after_goto=True,
        )

        self.assertFalse(result.ok)
        self.assertFalse(result.skipped)
        self.assertFalse(result.sent_mail)
        self.assertIn("許可されていないURLへ遷移しました", result.reason)
        self.assertEqual(result.final_url, "https://malicious.example.invalid/login")
        self.assertEqual(page.filled, {})
        self.assertEqual(len(page.screenshot_paths), 1)
        self.assertTrue(manager.exited)


if __name__ == "__main__":
    unittest.main()
