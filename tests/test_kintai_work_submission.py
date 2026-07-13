from __future__ import annotations

import asyncio
import datetime as dt
import unittest
from unittest.mock import AsyncMock, patch

from kintai_automation import (
    KintaiWorkAssignment,
    _KintaiExecutionState,
    _submit_kintai_work_assignment,
)


class _FakeLocator:
    def __init__(
        self,
        *,
        count: int = 1,
        checked: bool = False,
        click_error: Exception | None = None,
    ) -> None:
        self.count_value = count
        self.checked = checked
        self.click_error = click_error
        self.click_count = 0
        self.filled_value = ""

    @property
    def first(self) -> _FakeLocator:
        return self

    async def count(self) -> int:
        return self.count_value

    async def is_checked(self) -> bool:
        return self.checked

    async def check(self, **_kwargs) -> None:
        self.checked = True

    async def uncheck(self, **_kwargs) -> None:
        self.checked = False

    async def fill(self, value: str) -> None:
        self.filled_value = value

    async def click(self, **_kwargs) -> None:
        self.click_count += 1
        if self.click_error is not None:
            raise self.click_error


class _FakePage:
    def __init__(self) -> None:
        self.url = "https://e-timecard.ne.jp/s/EPSINP04/send/"
        self.locators: dict[str, _FakeLocator] = {}
        self.load_state_count = 0

    def locator(self, selector: str) -> _FakeLocator:
        return self.locators.setdefault(selector, _FakeLocator())

    async def wait_for_url(self, _pattern) -> None:
        return None

    async def wait_for_selector(self, _selector: str, **_kwargs) -> None:
        return None

    async def wait_for_load_state(self, _state: str) -> None:
        self.load_state_count += 1


def _task_ok(task: asyncio.Task[object]) -> bool:
    return task.done() and not task.cancelled() and task.exception() is None


def _assignment(workplace: str) -> KintaiWorkAssignment:
    return KintaiWorkAssignment(
        work_date=dt.date(2026, 7, 13),
        apply_run_date=dt.date(2026, 7, 14),
        start_time="2000",
        end_time="3210",
        break_minutes="0",
        night_break_minutes="120",
        workplace=workplace,  # type: ignore[arg-type]
    )


class KintaiWorkSubmissionTests(unittest.IsolatedAsyncioTestCase):
    async def _submit(
        self,
        *,
        workplace: str,
        should_send_mail: bool,
        page: _FakePage | None = None,
        state: _KintaiExecutionState | None = None,
        assert_allowed_url: AsyncMock | None = None,
    ) -> tuple[_FakePage, _KintaiExecutionState, AsyncMock]:
        active_page = page or _FakePage()
        active_state = state or _KintaiExecutionState()
        allowed_url = assert_allowed_url or AsyncMock()
        row_apply = _FakeLocator()
        with patch("kintai_automation.asyncio.sleep", new=AsyncMock()):
            await _submit_kintai_work_assignment(
                page=active_page,
                assignment=_assignment(workplace),
                row_index=3,
                row_apply=row_apply,
                should_send_mail=should_send_mail,
                execution_state=active_state,
                task_ok=_task_ok,
                assert_allowed_url=allowed_url,
                assert_mail_signature=AsyncMock(),
                dialog_messages=[],
                unexpected_dialog_messages=[],
            )
        return active_page, active_state, allowed_url

    async def test_office_assignment_without_mail_keeps_result_unsent(self) -> None:
        page = _FakePage()
        page.locators["#workPlaceKbnOffice3"] = _FakeLocator(checked=False)
        page.locators["#workPlaceKbnHome3"] = _FakeLocator(checked=True)

        page, state, allowed_url = await self._submit(
            workplace="office",
            should_send_mail=False,
            page=page,
        )

        self.assertTrue(page.locator("#workPlaceKbnOffice3").checked)
        self.assertFalse(page.locator("#workPlaceKbnHome3").checked)
        self.assertFalse(state.sent_mail)
        self.assertEqual(
            page.locator('input[name="send"][value="メール送信"]').click_count,
            0,
        )
        allowed_url.assert_awaited_once_with()

    async def test_home_assignment_with_successful_mail_updates_result_state(self) -> None:
        page = _FakePage()
        page.locators["#workPlaceKbnHome3"] = _FakeLocator(checked=False)
        page.locators["#workPlaceKbnOffice3"] = _FakeLocator(checked=True)

        page, state, allowed_url = await self._submit(
            workplace="home",
            should_send_mail=True,
            page=page,
        )

        self.assertTrue(page.locator("#workPlaceKbnHome3").checked)
        self.assertFalse(page.locator("#workPlaceKbnOffice3").checked)
        self.assertTrue(state.sent_mail)
        self.assertEqual(
            page.locator('input[name="send"][value="メール送信"]').click_count,
            1,
        )
        self.assertEqual(allowed_url.await_count, 2)

    async def test_mail_click_failure_keeps_result_unsent(self) -> None:
        page = _FakePage()
        page.locators['input[name="send"][value="メール送信"]'] = _FakeLocator(
            click_error=RuntimeError("click failed")
        )
        state = _KintaiExecutionState()

        with self.assertRaisesRegex(RuntimeError, "click failed"):
            await self._submit(
                workplace="office",
                should_send_mail=True,
                page=page,
                state=state,
            )

        self.assertFalse(state.sent_mail)

    async def test_post_click_failure_preserves_sent_result(self) -> None:
        state = _KintaiExecutionState()
        allowed_url = AsyncMock(side_effect=[None, RuntimeError("post-send failure")])

        with self.assertRaisesRegex(RuntimeError, "post-send failure"):
            await self._submit(
                workplace="home",
                should_send_mail=True,
                state=state,
                assert_allowed_url=allowed_url,
            )

        self.assertTrue(state.sent_mail)


if __name__ == "__main__":
    unittest.main()
