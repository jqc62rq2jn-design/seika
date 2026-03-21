from __future__ import annotations

import unittest

from senryu_detector import detect_senryu


class SenryuDetectorTests(unittest.TestCase):
    def test_detects_three_line_kana_senryu(self) -> None:
        detected = detect_senryu("あさやけや\nすずしいかぜが\nまどをぬけ")

        self.assertIsNotNone(detected)
        assert detected is not None
        self.assertEqual(detected.display_lines, ("あさやけや", "すずしいかぜが", "まどをぬけ"))
        self.assertEqual(detected.mora_counts, (5, 7, 5))

    def test_detects_single_line_kana_senryu(self) -> None:
        detected = detect_senryu("ふるいけやかわずとびこむみずのおと")

        self.assertIsNotNone(detected)
        assert detected is not None
        self.assertEqual(detected.display_lines, ("ふるいけや", "かわずとびこむ", "みずのおと"))

    def test_rejects_non_senryu_text(self) -> None:
        self.assertIsNone(detect_senryu("これは普通の文章です"))
