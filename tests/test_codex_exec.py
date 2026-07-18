from __future__ import annotations

import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from codex_exec import (
    PUBLIC_CONVERSATION_DISABLED_FEATURES,
    PUBLIC_CONVERSATION_PERMISSION_CONFIG,
    CodexExecConfig,
    _build_exec_command,
    _build_resume_command,
    _normalize_reply,
    _read_tail,
    isolate_public_conversation_config,
    read_saved_thread_id,
    reset_saved_thread_id,
    run_codex_exec,
)
from json_state_backup import BROKEN_BACKUP_MAX_PER_PATH


class CodexExecTests(unittest.IsolatedAsyncioTestCase):
    def test_normalize_reply_returns_fallback_for_empty_text(self) -> None:
        text = _normalize_reply("  ")
        self.assertEqual(text, "Codexからの最終メッセージが空でした。")

    def test_read_tail_returns_only_bounded_file_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "stderr.log"
            path.write_text(("x" * 10000) + "END", encoding="utf-8")

            self.assertEqual(_read_tail(path, max_chars=6), "xxxEND")

    def test_build_exec_command_includes_model(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="gpt-5.3-codex",
            timeout_seconds=30,
            max_reply_chars=1800,
            thread_state_path="/tmp/threads.json",
        )
        command = _build_exec_command("hello", config=config)
        self.assertIn("--skip-git-repo-check", command)
        self.assertIn("--json", command)
        self.assertIn("--model", command)
        self.assertIn("gpt-5.3-codex", command)
        self.assertEqual(command[-1], "-")
        self.assertNotIn("hello", command)

    def test_build_resume_command_includes_thread_id(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="gpt-5.3-codex",
            timeout_seconds=30,
            max_reply_chars=1800,
            thread_state_path="/tmp/threads.json",
        )
        command = _build_resume_command("hello", "thread-123", config=config)
        self.assertEqual(command[:2], ["codex", "exec"])
        self.assertIn("--cd", command)
        self.assertIn("/tmp/workspace", command)
        self.assertIn("--sandbox", command)
        self.assertIn("read-only", command)
        self.assertIn("resume", command)
        self.assertIn("--json", command)
        self.assertIn("thread-123", command)
        self.assertEqual(command[-1], "-")
        self.assertNotIn("hello", command)

    def test_public_conversation_commands_use_deny_profile_and_disable_tools(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/public-conversation",
            sandbox="danger-full-access",
            model="gpt-5.4",
            timeout_seconds=30,
            max_reply_chars=1800,
            thread_state_path="/tmp/public-threads.json",
            public_conversation=True,
        )

        commands = (
            _build_exec_command("private prompt", config=config),
            _build_resume_command("private prompt", "thread-123", config=config),
        )

        for command in commands:
            with self.subTest(command=command):
                self.assertNotIn("--sandbox", command)
                self.assertIn("--strict-config", command)
                self.assertIn("--ignore-user-config", command)
                self.assertIn("--ignore-rules", command)
                self.assertIn(PUBLIC_CONVERSATION_PERMISSION_CONFIG, command)
                self.assertIn('web_search="disabled"', command)
                self.assertIn('approval_policy="never"', command)
                self.assertIn('shell_environment_policy.inherit="none"', command)
                self.assertIn("mcp_servers={}", command)
                self.assertIn("plugins={}", command)
                self.assertNotIn("private prompt", command)
                for feature in PUBLIC_CONVERSATION_DISABLED_FEATURES:
                    self.assertIn(feature, command)

    def test_public_conversation_config_isolation_is_idempotent(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/operator-workspace",
            sandbox="danger-full-access",
            model=None,
            timeout_seconds=30,
            max_reply_chars=1800,
            thread_state_path="/tmp/operator-threads.json",
        )

        isolated = isolate_public_conversation_config(config)
        isolated_again = isolate_public_conversation_config(isolated)

        self.assertEqual(isolated_again, isolated)
        self.assertNotEqual(isolated.workspace, config.workspace)
        self.assertNotEqual(isolated.thread_state_path, config.thread_state_path)

    def test_build_exec_command_includes_images_when_present(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="gpt-5.3-codex",
            timeout_seconds=30,
            max_reply_chars=1800,
            thread_state_path="/tmp/threads.json",
        )

        command = _build_exec_command(
            "hello",
            config=config,
            image_paths=("/tmp/one.png", "/tmp/two.jpg"),
        )

        self.assertIn("--image", command)
        self.assertIn("/tmp/one.png", command)
        self.assertIn("/tmp/two.jpg", command)

    def test_build_resume_command_includes_images_when_present(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="gpt-5.3-codex",
            timeout_seconds=30,
            max_reply_chars=1800,
            thread_state_path="/tmp/threads.json",
        )

        command = _build_resume_command(
            "hello",
            "thread-123",
            config=config,
            image_paths=("/tmp/one.png",),
        )

        self.assertIn("--image", command)
        self.assertIn("/tmp/one.png", command)

    def test_reset_saved_thread_id_deletes_only_target_channel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            thread_state_path.write_text(
                json.dumps(
                    {
                        "channel:123": "thread-123",
                        "channel:999": "thread-999",
                    }
                ),
                encoding="utf-8",
            )

            removed = reset_saved_thread_id(
                thread_state_path=str(thread_state_path),
                thread_key="channel:123",
            )

            self.assertEqual(removed, "thread-123")
            self.assertEqual(
                read_saved_thread_id(
                    thread_state_path=str(thread_state_path),
                    thread_key="channel:123",
                ),
                "",
            )
            self.assertEqual(
                read_saved_thread_id(
                    thread_state_path=str(thread_state_path),
                    thread_key="channel:999",
                ),
                "thread-999",
            )

    def test_reset_saved_thread_id_returns_empty_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            thread_state_path.write_text(
                json.dumps({"channel:999": "thread-999"}),
                encoding="utf-8",
            )

            removed = reset_saved_thread_id(
                thread_state_path=str(thread_state_path),
                thread_key="channel:123",
            )

            self.assertEqual(removed, "")
            self.assertEqual(
                read_saved_thread_id(
                    thread_state_path=str(thread_state_path),
                    thread_key="channel:999",
                ),
                "thread-999",
            )

    def test_thread_state_operations_use_file_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"

            with patch("codex_exec.fcntl.flock") as flock_mock:
                removed = reset_saved_thread_id(
                    thread_state_path=str(thread_state_path),
                    thread_key="channel:123",
                )
                saved = read_saved_thread_id(
                    thread_state_path=str(thread_state_path),
                    thread_key="channel:123",
                )

            self.assertEqual(removed, "")
            self.assertEqual(saved, "")
            self.assertGreaterEqual(flock_mock.call_count, 4)

    def test_read_saved_thread_id_moves_corrupt_thread_state_to_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            thread_state_path.write_text("{broken", encoding="utf-8")

            saved = read_saved_thread_id(
                thread_state_path=str(thread_state_path),
                thread_key="channel:123",
            )

            self.assertEqual(saved, "")
            backups = sorted(Path(tmp_dir).glob("threads.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken")
            self.assertEqual(json.loads(thread_state_path.read_text(encoding="utf-8")), {})

    def test_corrupt_thread_state_backups_are_retained_with_shared_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            for index in range(BROKEN_BACKUP_MAX_PER_PATH + 2):
                thread_state_path.write_text(f"{{broken-{index}", encoding="utf-8")
                self.assertEqual(
                    read_saved_thread_id(
                        thread_state_path=str(thread_state_path),
                        thread_key="channel:123",
                    ),
                    "",
                )

            backups = list(Path(tmp_dir).glob("threads.json.broken.*"))
            self.assertEqual(len(backups), BROKEN_BACKUP_MAX_PER_PATH)
            self.assertIn(
                "{broken-6",
                {backup.read_text(encoding="utf-8") for backup in backups},
            )

    def test_read_saved_thread_id_backs_up_oversized_thread_state_without_full_parse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            thread_state_path.write_text("x" * 16, encoding="utf-8")

            with patch("codex_exec.JSON_STATE_MAX_BYTES", 8):
                saved = read_saved_thread_id(
                    thread_state_path=str(thread_state_path),
                    thread_key="channel:123",
                )

            self.assertEqual(saved, "")
            backups = sorted(Path(tmp_dir).glob("threads.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "x" * 16)
            self.assertEqual(json.loads(thread_state_path.read_text(encoding="utf-8")), {})

    async def test_run_codex_exec_preserves_corrupt_thread_state_in_backup_before_rewrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            thread_state_path.write_text("{broken", encoding="utf-8")
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            def fake_build_exec_command(prompt: str, cfg: CodexExecConfig) -> list[str]:
                code = (
                    "import json; "
                    "print(json.dumps({'type':'thread.started','thread_id':'thread-1'})); "
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'done'}}))"
                )
                return ["python3", "-c", code]

            with patch("codex_exec._build_exec_command", side_effect=fake_build_exec_command):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                    on_agent_message=AsyncMock(),
                )

            self.assertTrue(result.ok)
            backups = sorted(Path(tmp_dir).glob("threads.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken")
            self.assertEqual(
                json.loads(thread_state_path.read_text(encoding="utf-8")),
                {"channel:123": "thread-1"},
            )

    async def test_run_codex_exec_falls_back_when_ignore_cleanup_errors_is_unsupported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            def fake_build_exec_command(prompt: str, cfg: CodexExecConfig) -> list[str]:
                code = (
                    "import json; "
                    "print(json.dumps({'type':'thread.started','thread_id':'thread-1'})); "
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'done'}}))"
                )
                return ["python3", "-c", code]

            original_temporary_directory = tempfile.TemporaryDirectory

            def compat_temporary_directory(*args, **kwargs):
                if "ignore_cleanup_errors" in kwargs:
                    raise TypeError("unexpected keyword argument 'ignore_cleanup_errors'")
                return original_temporary_directory(*args, **kwargs)

            with patch(
                "codex_exec.tempfile.TemporaryDirectory",
                side_effect=compat_temporary_directory,
            ):
                with patch("codex_exec._build_exec_command", side_effect=fake_build_exec_command):
                    result = await run_codex_exec(
                        prompt="anything",
                        config=config,
                        thread_key="channel:123",
                        on_agent_message=AsyncMock(),
                    )

            self.assertTrue(result.ok)
            self.assertEqual(
                json.loads(thread_state_path.read_text(encoding="utf-8")),
                {"channel:123": "thread-1"},
            )

    async def test_run_codex_exec_success_reads_all_agent_messages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            def fake_build_exec_command(prompt: str, cfg: CodexExecConfig) -> list[str]:
                code = (
                    "import json; "
                    "print(json.dumps({'type':'thread.started','thread_id':'thread-1'})); "
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'step 1'}})); "
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'done'}}))"
                )
                return ["python3", "-c", code]

            progress_messages: list[str] = []

            async def on_progress(text: str) -> None:
                progress_messages.append(text)

            with patch("codex_exec._build_exec_command", side_effect=fake_build_exec_command):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                    on_agent_message=on_progress,
                )

            self.assertTrue(result.ok)
            self.assertFalse(result.timed_out)
            self.assertEqual(result.return_code, 0)
            self.assertEqual(result.final_message, "step 1\n\ndone")
            self.assertEqual(result.progress_message_count, 2)
            self.assertEqual(result.progress_agent_message_count, 2)
            self.assertEqual(progress_messages, ["step 1", "done"])
            state = json.loads(thread_state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["channel:123"], "thread-1")

    async def test_run_codex_exec_captures_turn_usage_without_double_counting_cached_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(Path(tmp_dir) / "threads.json"),
            )
            command = [
                "python3",
                "-c",
                (
                    "import json; "
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'done'}})); "
                    "print(json.dumps({'type':'turn.completed','usage':"
                    "{'input_tokens':120,'cached_input_tokens':100,'output_tokens':30}}))"
                ),
            ]

            with patch("codex_exec._build_exec_command", return_value=command):
                result = await run_codex_exec(prompt="anything", config=config)

        self.assertTrue(result.ok)
        self.assertEqual(result.usage_tokens, 150)

    async def test_run_codex_exec_sends_prompt_via_stdin_not_process_argv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(Path(tmp_dir) / "threads.json"),
            )
            secret_prompt = "private conversation sentinel 8f4d2c"
            code = """
import json
import os
import subprocess
import sys

prompt = sys.stdin.read()
process_command = subprocess.check_output(
    ["ps", "-o", "command=", "-p", str(os.getpid())],
    text=True,
).strip()
payload = json.dumps(
    {"argv": sys.argv, "process_command": process_command, "stdin": prompt}
)
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": payload}}))
"""
            logger = logging.getLogger("tests.codex_exec.prompt_privacy")

            with (
                self.assertLogs(logger, level="INFO") as captured_logs,
                patch(
                    "codex_exec._build_exec_command",
                    return_value=["python3", "-c", code, "-"],
                ),
            ):
                result = await run_codex_exec(
                    prompt=secret_prompt,
                    config=config,
                    logger=logger,
                )

        self.assertTrue(result.ok)
        observed = json.loads(result.final_message)
        self.assertEqual(observed["stdin"], secret_prompt)
        self.assertNotIn(secret_prompt, observed["argv"])
        self.assertNotIn(secret_prompt, observed["process_command"])
        self.assertNotIn(secret_prompt, "\n".join(captured_logs.output))

    async def test_run_codex_exec_masks_prompt_repeated_in_failure_stderr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(Path(tmp_dir) / "threads.json"),
            )
            secret_prompt = "private failure sentinel 412ab9"
            code = """
import sys

sys.stderr.write(sys.stdin.read())
sys.exit(2)
"""
            logger = logging.getLogger("tests.codex_exec.prompt_failure_privacy")

            with (
                self.assertLogs(logger, level="WARNING") as captured_logs,
                patch(
                    "codex_exec._build_exec_command",
                    return_value=["python3", "-c", code, "-"],
                ),
            ):
                result = await run_codex_exec(
                    prompt=secret_prompt,
                    config=config,
                    logger=logger,
                )

        self.assertFalse(result.ok)
        combined_logs = "\n".join(captured_logs.output)
        self.assertNotIn(secret_prompt, combined_logs)
        self.assertIn("[codex prompt redacted]", combined_logs)

    async def test_public_conversation_process_does_not_inherit_service_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            workspace = Path(tmp_dir) / "public-workspace"
            config = CodexExecConfig(
                workspace=str(workspace),
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(Path(tmp_dir) / "threads.json"),
                public_conversation=True,
            )
            code = """
import json
import os

value = os.environ.get("JOIN_TOKEN", "missing")
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": value}}))
"""

            with (
                patch.dict(os.environ, {"JOIN_TOKEN": "discord-secret-sentinel"}, clear=False),
                patch(
                    "codex_exec._build_exec_command",
                    return_value=["python3", "-c", code, "-"],
                ),
            ):
                result = await run_codex_exec(prompt="hello", config=config)

        self.assertTrue(result.ok)
        self.assertEqual(result.final_message, "missing")

    async def test_operator_process_does_not_inherit_service_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config = CodexExecConfig(
                workspace=tmp_dir,
                sandbox="workspace-write",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(Path(tmp_dir) / "threads.json"),
            )
            code = """
import json
import os

value = os.environ.get("JOIN_TOKEN", "missing")
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": value}}))
"""

            with (
                patch.dict(os.environ, {"JOIN_TOKEN": "operator-secret-sentinel"}, clear=False),
                patch(
                    "codex_exec._build_exec_command",
                    return_value=["python3", "-c", code, "-"],
                ),
            ):
                result = await run_codex_exec(prompt="hello", config=config)

        self.assertTrue(result.ok)
        self.assertEqual(result.final_message, "missing")

    async def test_public_conversation_rejects_nonempty_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            workspace = Path(tmp_dir) / "public-workspace"
            workspace.mkdir()
            (workspace / "AGENTS.md").write_text("untrusted instructions", encoding="utf-8")
            config = CodexExecConfig(
                workspace=str(workspace),
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(Path(tmp_dir) / "threads.json"),
                public_conversation=True,
            )

            with self.assertRaisesRegex(RuntimeError, "must remain empty"):
                await run_codex_exec(prompt="hello", config=config)

    async def test_run_codex_exec_progress_includes_started_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            def fake_build_exec_command(prompt: str, cfg: CodexExecConfig) -> list[str]:
                code = (
                    "import json; "
                    "print(json.dumps({'type':'thread.started','thread_id':'thread-1'})); "
                    "print(json.dumps({'type':'item.started','item':{'type':'exec_command','command':['echo','hello']}})); "
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'done'}}))"
                )
                return ["python3", "-c", code]

            progress_messages: list[str] = []

            async def on_progress(text: str) -> None:
                progress_messages.append(text)

            with patch("codex_exec._build_exec_command", side_effect=fake_build_exec_command):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                    on_agent_message=on_progress,
                )

            self.assertTrue(result.ok)
            self.assertEqual(result.final_message, "done")
            self.assertEqual(result.progress_message_count, 2)
            self.assertEqual(result.progress_agent_message_count, 1)
            self.assertEqual(progress_messages, ["[command] echo hello", "done"])

    async def test_run_codex_exec_progress_supports_response_item_event_shape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            def fake_build_exec_command(prompt: str, cfg: CodexExecConfig) -> list[str]:
                code = (
                    "import json; "
                    "print(json.dumps({'type':'response.thread.started','thread_id':'thread-1'})); "
                    "print(json.dumps({'type':'response.item.started','item':{'type':'tool_call','call':{'tool_name':'exec_command'},'arguments':{'cmd':'ls -la'}}})); "
                    "print(json.dumps({'type':'response.item.completed','item':{'type':'agent_message','text':'done'}}))"
                )
                return ["python3", "-c", code]

            progress_messages: list[str] = []

            async def on_progress(text: str) -> None:
                progress_messages.append(text)

            with patch("codex_exec._build_exec_command", side_effect=fake_build_exec_command):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                    on_agent_message=on_progress,
                )

            self.assertTrue(result.ok)
            self.assertEqual(result.final_message, "done")
            self.assertEqual(result.progress_message_count, 2)
            self.assertEqual(result.progress_agent_message_count, 1)
            self.assertEqual(progress_messages, ["[command] ls -la", "done"])

    async def test_run_codex_exec_resume_uses_saved_thread_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            thread_state_path.write_text(
                json.dumps({"channel:123": "thread-1"}),
                encoding="utf-8",
            )
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            def fake_build_resume_command(
                prompt: str,
                thread_id: str,
                cfg: CodexExecConfig,
            ) -> list[str]:
                self.assertEqual(thread_id, "thread-1")
                code = (
                    "import json; "
                    "print(json.dumps({'type':'thread.started','thread_id':'thread-1'})); "
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'resumed'}}))"
                )
                return ["python3", "-c", code]

            with (
                patch("codex_exec._build_resume_command", side_effect=fake_build_resume_command),
                patch("codex_exec._build_exec_command") as exec_mock,
            ):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                )

            exec_mock.assert_not_called()
            self.assertTrue(result.ok)
            self.assertEqual(result.final_message, "resumed")
            self.assertEqual(result.progress_message_count, 1)
            self.assertEqual(result.progress_agent_message_count, 1)

    async def test_run_codex_exec_resume_failure_falls_back_to_exec(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            thread_state_path.write_text(
                json.dumps({"channel:123": "thread-old"}),
                encoding="utf-8",
            )
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            with (
                patch(
                    "codex_exec._build_resume_command",
                    return_value=[
                        "python3",
                        "-c",
                        (
                            "import json,sys; "
                            "print(json.dumps({'type':'turn.completed','usage':"
                            "{'input_tokens':10,'output_tokens':2}})); "
                            "sys.exit(2)"
                        ),
                    ],
                ) as resume_mock,
                patch(
                    "codex_exec._build_exec_command",
                    return_value=[
                        "python3",
                        "-c",
                        (
                            "import json; "
                            "print(json.dumps({'type':'thread.started','thread_id':'thread-new'})); "
                            "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'fresh'}})); "
                            "print(json.dumps({'type':'turn.completed','usage':{'total_tokens':20}}))"
                        ),
                    ],
                ) as exec_mock,
            ):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                )

            resume_mock.assert_called_once()
            exec_mock.assert_called_once()
            self.assertTrue(result.ok)
            self.assertEqual(result.final_message, "fresh")
            self.assertEqual(result.progress_message_count, 1)
            self.assertEqual(result.progress_agent_message_count, 1)
            self.assertEqual(result.usage_tokens, 32)
            state = json.loads(thread_state_path.read_text(encoding="utf-8"))
            self.assertEqual(state["channel:123"], "thread-new")

    async def test_run_codex_exec_after_reset_starts_new_thread(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            thread_state_path.write_text(
                json.dumps({"channel:123": "thread-old"}),
                encoding="utf-8",
            )
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )
            removed = reset_saved_thread_id(
                thread_state_path=str(thread_state_path),
                thread_key="channel:123",
            )
            self.assertEqual(removed, "thread-old")

            with (
                patch("codex_exec._build_resume_command") as resume_mock,
                patch(
                    "codex_exec._build_exec_command",
                    return_value=[
                        "python3",
                        "-c",
                        (
                            "import json; "
                            "print(json.dumps({'type':'thread.started','thread_id':'thread-new'})); "
                            "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'fresh'}}))"
                        ),
                    ],
                ) as exec_mock,
            ):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                )

            resume_mock.assert_not_called()
            exec_mock.assert_called_once()
            self.assertTrue(result.ok)
            self.assertEqual(result.final_message, "fresh")
            self.assertEqual(
                read_saved_thread_id(
                    thread_state_path=str(thread_state_path),
                    thread_key="channel:123",
                ),
                "thread-new",
            )

    async def test_run_codex_exec_timeout_returns_short_failure(self) -> None:
        config = CodexExecConfig(
            workspace="/tmp/workspace",
            sandbox="read-only",
            model="",
            timeout_seconds=1,
            max_reply_chars=1800,
            thread_state_path="/tmp/threads.json",
        )

        with patch(
            "codex_exec._build_exec_command",
            return_value=["python3", "-c", "import time; time.sleep(2)"],
        ):
            result = await run_codex_exec(prompt="anything", config=config)

        self.assertFalse(result.ok)
        self.assertTrue(result.timed_out)
        self.assertEqual(result.progress_message_count, 0)
        self.assertEqual(result.progress_agent_message_count, 0)

    async def test_run_codex_exec_timeout_does_not_switch_to_handoff_summary_when_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=6,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            def fake_build_exec_command(prompt: str, cfg: CodexExecConfig) -> list[str]:
                code = (
                    "import json,time; "
                    "print(json.dumps({'type':'thread.started','thread_id':'thread-1'}), flush=True); "
                    "time.sleep(10)"
                )
                return ["python3", "-c", code]

            def fake_build_resume_command(
                prompt: str,
                thread_id: str,
                cfg: CodexExecConfig,
            ) -> list[str]:
                raise AssertionError("handoff should stay disabled")

            progress_messages: list[str] = []

            async def on_progress(text: str) -> None:
                progress_messages.append(text)

            with (
                patch("codex_exec._build_exec_command", side_effect=fake_build_exec_command),
                patch("codex_exec._build_resume_command", side_effect=fake_build_resume_command),
            ):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                    on_agent_message=on_progress,
                )

            self.assertFalse(result.ok)
            self.assertTrue(result.timed_out)
            self.assertNotEqual(result.return_code, 0)
            self.assertEqual(result.progress_message_count, 0)
            self.assertEqual(result.progress_agent_message_count, 0)
            self.assertNotIn(
                "[handoff] 実行時間が上限の2/3に達したため、残タスク整理モードへ移行します。",
                progress_messages,
            )

    async def test_run_codex_exec_fd_exhaustion_returns_controlled_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            thread_state_path = Path(tmp_dir) / "threads.json"
            config = CodexExecConfig(
                workspace="/tmp/workspace",
                sandbox="read-only",
                model="",
                timeout_seconds=30,
                max_reply_chars=1800,
                thread_state_path=str(thread_state_path),
            )

            with patch("codex_exec._run_codex_phase", side_effect=OSError(24, "Too many open files")):
                result = await run_codex_exec(
                    prompt="anything",
                    config=config,
                    thread_key="channel:123",
                )

            self.assertFalse(result.ok)
            self.assertFalse(result.timed_out)
            self.assertEqual(result.return_code, 1)
            self.assertIn("Too many open files", result.final_message)
