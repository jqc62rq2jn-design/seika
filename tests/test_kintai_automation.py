from __future__ import annotations

import unittest

from kintai_automation import (
    contains_kintai_trigger,
    format_unexpected_kintai_error,
    is_allowed_kintai_url,
    is_execution_context_destroyed_error,
)


class KintaiAutomationHelpersTests(unittest.TestCase):
    def test_contains_kintai_trigger_matches_phrase(self) -> None:
        self.assertTrue(contains_kintai_trigger("今日も勤怠つけといてお願いします", ("勤怠つけといて",)))
        self.assertFalse(contains_kintai_trigger("今日はよろしく", ("勤怠つけといて",)))

    def test_is_allowed_kintai_url_accepts_known_paths(self) -> None:
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPPLGN01/staff/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP02/apply/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP03/cloApply/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP01/dailyApply/0/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP01/closetermApply/0/"))
        self.assertTrue(is_allowed_kintai_url("https://e-timecard.ne.jp/s/EPSINP04/send/"))
        self.assertFalse(is_allowed_kintai_url("https://e-timecard.ne.jp/s/OTHER/path"))
        self.assertFalse(is_allowed_kintai_url("https://example.com/s/EPPLGN01/staff/"))

    def test_execution_context_destroyed_error_detection(self) -> None:
        err = RuntimeError("Page.evaluate: Execution context was destroyed, most likely because of a navigation")
        self.assertTrue(is_execution_context_destroyed_error(err))
        self.assertFalse(is_execution_context_destroyed_error(RuntimeError("network timeout")))

    def test_format_unexpected_kintai_error_for_context_destroyed(self) -> None:
        err = RuntimeError("Page.evaluate: Execution context was destroyed, most likely because of a navigation")
        reason = format_unexpected_kintai_error(err)
        self.assertIn("画面遷移中に操作が重なりました", reason)
        self.assertIn("Execution context was destroyed", reason)
