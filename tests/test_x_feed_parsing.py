from __future__ import annotations

import unittest

from x_feed_parsing import is_pinned_tweet
from x_feed_parsing import is_reply_tweet
from x_feed_parsing import parse_accounts
from x_feed_parsing import parse_status_href
from x_feed_parsing import x_to_fxtwitter
from x_feed_parsing import x_to_gfxtwitter
from x_feed_parsing import pick_display_name


class XFeedParsingTests(unittest.TestCase):
    def test_parse_accounts_dedup_and_normalize(self) -> None:
        raw = " @Foo,bar  foo\nBAZ "
        self.assertEqual(parse_accounts(raw), ["foo", "bar", "baz"])

    def test_parse_status_href_with_relative_path(self) -> None:
        parsed = parse_status_href("/SomeUser/status/12345")
        self.assertEqual(parsed, ("someuser", "12345", "https://x.com/someuser/status/12345"))

    def test_parse_status_href_with_twitter_domain(self) -> None:
        parsed = parse_status_href("https://twitter.com/UserA/status/999")
        self.assertEqual(parsed, ("usera", "999", "https://x.com/usera/status/999"))

    def test_parse_status_href_with_fxtwitter_domain(self) -> None:
        parsed = parse_status_href("https://fxtwitter.com/UserA/status/999")
        self.assertEqual(parsed, ("usera", "999", "https://x.com/usera/status/999"))

    def test_convert_to_fxtwitter(self) -> None:
        self.assertEqual(
            x_to_fxtwitter("https://x.com/user/status/1"),
            "https://fxtwitter.com/user/status/1",
        )
        self.assertEqual(
            x_to_fxtwitter("https://twitter.com/user/status/1"),
            "https://fxtwitter.com/user/status/1",
        )

    def test_convert_to_gfxtwitter(self) -> None:
        self.assertEqual(
            x_to_gfxtwitter("https://x.com/user/status/1"),
            "https://g.fxtwitter.com/user/status/1",
        )
        self.assertEqual(
            x_to_gfxtwitter("https://fxtwitter.com/user/status/1"),
            "https://g.fxtwitter.com/user/status/1",
        )

    def test_pick_display_name_prefers_visible_name_line(self) -> None:
        raw = "ZenlessWorld\n@ZenlessWorld\n·\n18分"
        self.assertEqual(pick_display_name(raw, "zenlessworld"), "ZenlessWorld")

    def test_pick_display_name_falls_back_to_handle(self) -> None:
        raw = "@ZenlessWorld\n·\n18分"
        self.assertEqual(pick_display_name(raw, "ZenlessWorld"), "zenlessworld")

    def test_reply_and_pinned_detection(self) -> None:
        self.assertTrue(is_reply_tweet("Replying to @foo"))
        self.assertTrue(is_reply_tweet("本文", "返信先 @foo"))
        self.assertFalse(is_reply_tweet("normal post"))

        self.assertTrue(is_pinned_tweet("normal", "Pinned"))
        self.assertTrue(is_pinned_tweet("固定されたポスト", ""))
        self.assertFalse(is_pinned_tweet("normal post", ""))
