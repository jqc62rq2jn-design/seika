from __future__ import annotations

import unittest

from codex_mention import extract_mention_codex_prompt, extract_mention_or_reply_codex_prompt


class CodexMentionTests(unittest.TestCase):
    def test_extract_returns_prompt(self) -> None:
        prompt = extract_mention_codex_prompt("<@123> 状態を確認", 123)
        self.assertEqual(prompt, "状態を確認")

    def test_extract_accepts_exclamation_mention_without_codex_keyword(self) -> None:
        prompt = extract_mention_codex_prompt("<@!123> fix this", 123)
        self.assertEqual(prompt, "fix this")

    def test_extract_accepts_empty_prompt(self) -> None:
        prompt = extract_mention_codex_prompt("<@123>", 123)
        self.assertEqual(prompt, "")

    def test_extract_keeps_backward_compat_with_codex_keyword(self) -> None:
        prompt = extract_mention_codex_prompt("<@123> codex 状態を確認", 123)
        self.assertEqual(prompt, "状態を確認")

    def test_extract_ignores_non_mention_message(self) -> None:
        prompt = extract_mention_codex_prompt("codex 状態を確認", 123)
        self.assertIsNone(prompt)

    def test_extract_from_reply_to_bot(self) -> None:
        prompt = extract_mention_or_reply_codex_prompt(
            "状態を確認",
            123,
            is_reply_to_bot=True,
        )
        self.assertEqual(prompt, "状態を確認")

    def test_extract_from_reply_to_bot_with_codex_prefix(self) -> None:
        prompt = extract_mention_or_reply_codex_prompt(
            "codex 状態を確認",
            123,
            is_reply_to_bot=True,
        )
        self.assertEqual(prompt, "状態を確認")

    def test_extract_ignores_non_reply_non_mention(self) -> None:
        prompt = extract_mention_or_reply_codex_prompt(
            "状態を確認",
            123,
            is_reply_to_bot=False,
        )
        self.assertIsNone(prompt)
