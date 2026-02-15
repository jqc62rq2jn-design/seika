from __future__ import annotations

import unittest

from url_redaction import redact_url_host


class UrlRedactionTests(unittest.TestCase):
    def test_redact_url_host_redacts_https_host(self) -> None:
        self.assertEqual(
            redact_url_host("https://e-timecard.ne.jp/s/EPPLGN01/staff/"),
            "https://[redacted]/s/EPPLGN01/staff/",
        )

    def test_redact_url_host_keeps_non_url(self) -> None:
        self.assertEqual(redact_url_host("not a url"), "not a url")

    def test_redact_url_host_keeps_relative_path(self) -> None:
        self.assertEqual(redact_url_host("/s/EPPLGN01/staff/"), "/s/EPPLGN01/staff/")

