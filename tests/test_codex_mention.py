from __future__ import annotations

import unittest

from codex_mention import extract_mention_codex_prompt


class CodexMentionTests(unittest.TestCase):
    def test_extract_returns_prompt(self) -> None:
        prompt = extract_mention_codex_prompt("<@123> codex 状態を確認", 123)
        self.assertEqual(prompt, "状態を確認")

    def test_extract_accepts_exclamation_mention(self) -> None:
        prompt = extract_mention_codex_prompt("<@!123> codex fix this", 123)
        self.assertEqual(prompt, "fix this")

    def test_extract_accepts_empty_prompt(self) -> None:
        prompt = extract_mention_codex_prompt("<@123> codex", 123)
        self.assertEqual(prompt, "")

    def test_extract_ignores_non_codex_mention(self) -> None:
        prompt = extract_mention_codex_prompt("<@123> おはよう", 123)
        self.assertIsNone(prompt)

    def test_extract_ignores_non_mention_message(self) -> None:
        prompt = extract_mention_codex_prompt("codex 状態を確認", 123)
        self.assertIsNone(prompt)
