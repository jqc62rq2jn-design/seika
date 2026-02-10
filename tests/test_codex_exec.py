from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from codex_exec import CodexExecConfig, _build_command, _normalize_reply, run_codex_exec


class CodexExecTests(unittest.IsolatedAsyncioTestCase):
    def test_normalize_reply_truncates_long_text(self) -> None:
        text = _normalize_reply("a" * 40, max_chars=20)
        self.assertIn("...(truncated)", text)
        self.assertLessEqual(len(text), 20)

    def test_build_command_includes_model(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="gpt-5.3-codex",
            timeout_seconds=30,
            max_reply_chars=1800,
        )
        command = _build_command("hello", output_path=Path("/tmp/out.txt"), config=config)
        self.assertIn("--skip-git-repo-check", command)
        self.assertIn("--model", command)
        self.assertIn("gpt-5.3-codex", command)
        self.assertEqual(command[-1], "hello")

    async def test_run_codex_exec_success_reads_last_message(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="",
            timeout_seconds=30,
            max_reply_chars=1800,
        )

        def fake_build_command(prompt: str, output_path, cfg: CodexExecConfig) -> list[str]:
            code = (
                "from pathlib import Path; "
                f"Path({str(output_path)!r}).write_text('done', encoding='utf-8')"
            )
            return ["python3", "-c", code]

        with patch("codex_exec._build_command", side_effect=fake_build_command):
            result = await run_codex_exec(prompt="anything", config=config)

        self.assertTrue(result.ok)
        self.assertFalse(result.timed_out)
        self.assertEqual(result.return_code, 0)
        self.assertEqual(result.final_message, "done")

    async def test_run_codex_exec_timeout_returns_short_failure(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="",
            timeout_seconds=1,
            max_reply_chars=1800,
        )

        with patch(
            "codex_exec._build_command",
            return_value=["python3", "-c", "import time; time.sleep(2)"],
        ):
            result = await run_codex_exec(prompt="anything", config=config)

        self.assertFalse(result.ok)
        self.assertTrue(result.timed_out)
