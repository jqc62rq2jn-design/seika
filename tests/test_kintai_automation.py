from __future__ import annotations

import unittest

from kintai_automation import contains_kintai_trigger, is_allowed_kintai_url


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
