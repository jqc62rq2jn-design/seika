from __future__ import annotations

import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from dictionary_registration import (
    DictionaryRegistrationClient,
    PreparedDictionaryRegistration,
)


class DictionaryRegistrationTests(unittest.IsolatedAsyncioTestCase):
    def _build_message(self, *, content: str, referenced_text: str = "") -> SimpleNamespace:
        reference = None
        if referenced_text:
            reference = SimpleNamespace(
                resolved=SimpleNamespace(
                    content=referenced_text,
                    author=SimpleNamespace(id=1),
                ),
                message_id=55,
            )
        return SimpleNamespace(
            content=content,
            reference=reference,
            channel=SimpleNamespace(fetch_message=None),
        )

    async def test_prepare_request_extracts_surface_and_reading_from_quotes(self) -> None:
        client = DictionaryRegistrationClient()
        message = self._build_message(content="辞書登録して")

        prepared = await client.prepare_request_for_message(
            message,
            prompt_text="「テスト」を「てすと」で辞書登録して",
        )

        self.assertTrue(prepared.intent_detected)
        self.assertTrue(prepared.is_ready())
        self.assertEqual(prepared.surface, "テスト")
        self.assertEqual(prepared.reading, "てすと")

    async def test_prepare_request_extracts_compact_labeled_values(self) -> None:
        client = DictionaryRegistrationClient()
        message = self._build_message(content="辞書登録して")

        prepared = await client.prepare_request_for_message(
            message,
            prompt_text="語句テスト読みてすとで辞書登録して",
        )

        self.assertTrue(prepared.intent_detected)
        self.assertEqual(prepared.surface, "テスト")
        self.assertEqual(prepared.reading, "てすと")

    async def test_prepare_request_uses_referenced_message_as_surface(self) -> None:
        client = DictionaryRegistrationClient()
        message = self._build_message(
            content="これを「てすと」で辞書登録して",
            referenced_text="テスト",
        )

        prepared = await client.prepare_request_for_message(
            message,
            prompt_text="これを「てすと」で辞書登録して",
        )

        self.assertTrue(prepared.intent_detected)
        self.assertEqual(prepared.surface, "テスト")
        self.assertEqual(prepared.reading, "てすと")

    async def test_prepare_request_returns_no_intent_for_normal_talk(self) -> None:
        client = DictionaryRegistrationClient()
        message = self._build_message(content="こんにちは")

        prepared = await client.prepare_request_for_message(
            message,
            prompt_text="こんにちは",
        )

        self.assertFalse(prepared.intent_detected)

    async def test_register_prepared_request_returns_clarification_when_incomplete(self) -> None:
        client = DictionaryRegistrationClient()

        result = await client.register_prepared_request(
            PreparedDictionaryRegistration(intent_detected=True, reading="てすと"),
        )

        self.assertEqual(result.status, "needs_clarification")


class DictionaryRegistrationRunnerTests(unittest.TestCase):
    def test_register_entry_runs_text_replacements_scripts_on_macos(self) -> None:
        calls: list[str] = []

        def fake_runner(script: str) -> str:
            calls.append(script)
            if "exists sheet 1 of front window" in script:
                return "false"
            return ""

        client = DictionaryRegistrationClient(
            platform_system=lambda: "Darwin",
            osascript_runner=fake_runner,
        )

        result = client._register_entry_sync("てすと", "テスト")

        self.assertEqual(result.status, "success")
        self.assertEqual(len(calls), 4)
        self.assertIn('reveal anchor "TextReplacements"', calls[1])
        self.assertIn('set the clipboard to "てすと"', calls[2])
        self.assertIn('set the clipboard to "テスト"', calls[2])

    def test_submit_entry_restores_clipboard_on_success_and_error_paths(self) -> None:
        scripts: list[str] = []
        client = DictionaryRegistrationClient(osascript_runner=lambda script: scripts.append(script) or "")

        client._submit_entry(reading="てすと", surface="テスト")

        self.assertEqual(len(scripts), 1)
        script = scripts[0]
        self.assertIn("on error originalErrorMessage number originalErrorNumber", script)
        self.assertEqual(script.count("set the clipboard to originalClipboard"), 2)
        self.assertIn("SEIKA_CLIPBOARD_RESTORE_FAILED", script)

    def test_register_entry_classifies_failures_at_each_ui_step(self) -> None:
        for failed_call_index in range(4):
            with self.subTest(failed_call_index=failed_call_index):
                call_index = -1

                def fake_runner(script: str) -> str:
                    nonlocal call_index
                    call_index += 1
                    if call_index == failed_call_index:
                        raise RuntimeError(f"step {failed_call_index} failed")
                    if "exists sheet 1 of front window" in script:
                        return "false"
                    return ""

                client = DictionaryRegistrationClient(
                    platform_system=lambda: "Darwin",
                    osascript_runner=fake_runner,
                )

                with self.assertLogs("dictionary_registration", level="ERROR"):
                    result = client._register_entry_sync("てすと", "テスト")

                self.assertEqual(result.status, "failed")
                self.assertEqual(result.detail, "ui_operation_failed:RuntimeError")

    def test_register_entry_distinguishes_clipboard_restore_failure(self) -> None:
        def fake_runner(script: str) -> str:
            if "exists sheet 1 of front window" in script:
                return "true"
            if "SEIKA_CLIPBOARD_RESTORE_FAILED" in script:
                raise subprocess.CalledProcessError(
                    1,
                    ["osascript"],
                    stderr="SEIKA_CLIPBOARD_RESTORE_FAILED",
                )
            return ""

        client = DictionaryRegistrationClient(
            platform_system=lambda: "Darwin",
            osascript_runner=fake_runner,
        )

        with self.assertLogs("dictionary_registration", level="ERROR") as logs:
            result = client._register_entry_sync("てすと", "テスト")

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.detail, "clipboard_restore_failed")
        self.assertIn("clipboard restore failed", "\n".join(logs.output))

    def test_register_entry_returns_unsupported_off_macos(self) -> None:
        client = DictionaryRegistrationClient(platform_system=lambda: "Linux")

        result = client._register_entry_sync("てすと", "テスト")

        self.assertEqual(result.status, "unsupported")

    def test_run_osascript_uses_timeout(self) -> None:
        completed = subprocess.CompletedProcess(args=["osascript"], returncode=0, stdout="ok\n")
        with patch("dictionary_registration.subprocess.run", return_value=completed) as run:
            self.assertEqual(DictionaryRegistrationClient._run_osascript("return \"ok\""), "ok")

        self.assertEqual(run.call_args.kwargs["timeout"], 10.0)
