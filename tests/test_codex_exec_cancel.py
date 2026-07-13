from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from codex_exec import _run_command
import asyncio


class CodexExecCancelTests(unittest.IsolatedAsyncioTestCase):
    async def test_run_command_kills_subprocess_on_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            stderr_path = Path(tmpdir) / "stderr.txt"
            pid_box: dict[str, int] = {}

            def on_started(pid: int) -> None:
                pid_box["pid"] = pid

            task = asyncio.create_task(
                _run_command(
                    ["bash", "-lc", "sleep 60"],
                    stdin_text="",
                    stderr_path=stderr_path,
                    timeout_seconds=120,
                    on_process_started=on_started,
                )
            )

            # Wait until the subprocess is started.
            for _ in range(200):
                if "pid" in pid_box:
                    break
                await asyncio.sleep(0.01)
            self.assertIn("pid", pid_box)

            pid = pid_box["pid"]
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

            # Process must be gone.
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
