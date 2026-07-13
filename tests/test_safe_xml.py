from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from apple_newsroom_feed import AppleNewsroomFeedMonitor
from coveredge_feed import CoveredgeFeedMonitor
from openai_release_feed import OpenAIReleaseFeedMonitor
from safe_xml import (
    MAX_REMOTE_XML_TOKEN_CHARS,
    RemoteXMLSecurityError,
    UnsafeRemoteXMLRuntimeError,
    get_remote_xml_runtime_status,
    parse_remote_xml,
)
from white_house_feed import WhiteHouseFeedMonitor
from youtube_feed import YouTubeFeedMonitor


class SafeXMLTests(unittest.TestCase):
    def test_runtime_self_test_reports_parser_and_expat_versions(self) -> None:
        status = get_remote_xml_runtime_status()

        self.assertTrue(status.safe)
        self.assertEqual(status.parser_name, "defusedxml.ElementTree")
        self.assertEqual(status.parser_version, "0.7.1")
        self.assertTrue(status.expat_version.startswith("expat_"))

    def test_parses_normal_remote_xml(self) -> None:
        root = parse_remote_xml("<feed><entry>ok</entry></feed>")

        self.assertEqual(root.tag, "feed")
        self.assertEqual(root.findtext("entry"), "ok")

    def test_rejects_doctype(self) -> None:
        with self.assertRaises(RemoteXMLSecurityError):
            parse_remote_xml("<!DOCTYPE feed><feed/>")

    def test_rejects_internal_and_external_entities(self) -> None:
        payloads = (
            '<!DOCTYPE feed [<!ENTITY value "expanded">]><feed>&value;</feed>',
            (
                '<!DOCTYPE feed [<!ENTITY value SYSTEM "file:///etc/passwd">]>'
                "<feed>&value;</feed>"
            ),
        )

        for payload in payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(RemoteXMLSecurityError):
                    parse_remote_xml(payload)

    def test_rejects_oversized_lexical_token_before_parsing(self) -> None:
        payload = "<feed>" + ("x" * (MAX_REMOTE_XML_TOKEN_CHARS + 1)) + "</feed>"

        with self.assertRaisesRegex(RemoteXMLSecurityError, "oversized lexical token"):
            parse_remote_xml(payload)


class XMLFeedStartupGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_xml_feed_monitors_refuse_unsafe_parser_runtime(self) -> None:
        cases = (
            (
                "apple_newsroom_feed.ensure_remote_xml_parser_safe",
                AppleNewsroomFeedMonitor,
            ),
            ("coveredge_feed.ensure_remote_xml_parser_safe", CoveredgeFeedMonitor),
            (
                "openai_release_feed.ensure_remote_xml_parser_safe",
                OpenAIReleaseFeedMonitor,
            ),
            ("white_house_feed.ensure_remote_xml_parser_safe", WhiteHouseFeedMonitor),
            ("youtube_feed.ensure_remote_xml_parser_safe", YouTubeFeedMonitor),
        )

        for patch_target, monitor_type in cases:
            with self.subTest(monitor=monitor_type.__name__):
                monitor = monitor_type(
                    SimpleNamespace(),
                    SimpleNamespace(),
                    SimpleNamespace(),
                    SimpleNamespace(),
                )
                with patch(
                    patch_target,
                    side_effect=UnsafeRemoteXMLRuntimeError("unsafe parser"),
                ):
                    with self.assertRaisesRegex(
                        UnsafeRemoteXMLRuntimeError,
                        "unsafe parser",
                    ):
                        await monitor.start_once()

                self.assertFalse(monitor.started)
                self.assertIsNone(monitor.loop_task)


if __name__ == "__main__":
    unittest.main()
