from __future__ import annotations

import asyncio
import importlib
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, Mock, patch

from codex_job_queue import CodexJob
from discord_output import discord_text_units


class _AliveTask:
    def done(self) -> bool:
        return False


class _OrderedService:
    def __init__(self, name: str, calls: list[str]) -> None:
        self.name = name
        self.calls = calls

    async def stop(self) -> None:
        self.calls.append(self.name)


class SeikaRuntimeCompositionTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tempdir = tempfile.TemporaryDirectory()
        root = Path(cls._tempdir.name)
        cls._env_patch = patch.dict(
            os.environ,
            {
                "JOIN_TOKEN": "test-token",
                "JOIN_USAGE_FILE": str(root / "usage.json"),
                "TALK_MEMORY_STATE_PATH": str(root / "talk-memory.json"),
                "SEIKA_RUNTIME_STATE_PATH": str(root / "runtime.json"),
                "SEIKA_CODEX_EXEC_THREAD_STATE_PATH": str(root / "threads.json"),
                "SEIKA_CODEX_JOB_QUEUE_PATH": str(root / "jobs.sqlite3"),
                "SEIKA_CODEX_RESTART_NOTICE_PATH": str(root / "codex-restarts.json"),
                "SEIKA_RESTART_NOTICE_PATH": str(root / "seika-restarts.json"),
                "SEIKA_YEAR_PROGRESS_STATE_PATH": str(root / "year-progress.json"),
                "SEIKA_OPERATOR_USER_IDS": "101",
                "SEIKA_CODEX_EXEC_ENABLED": "false",
            },
        )
        cls._env_patch.start()
        cls._dotenv_patch = patch("seika_env.load_dotenv")
        cls._dotenv_patch.start()
        cls._import_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(cls._import_loop)
        try:
            cls.runtime = importlib.import_module("seika_runtime")
        finally:
            asyncio.set_event_loop(None)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._dotenv_patch.stop()
        cls._env_patch.stop()
        cls._import_loop.close()
        cls._tempdir.cleanup()

    async def test_codex_channel_output_escapes_and_disables_mentions(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())
        mention_tokens = (
            "@everyone",
            "@here",
            "<@123456789012345678>",
            "<@!123456789012345678>",
            "<@&123456789012345678>",
            "<#123456789012345678>",
        )

        await self.runtime._send_codex_channel_text(
            channel,
            "[最終報告] " + " ".join(mention_tokens),
        )

        channel.send.assert_awaited_once()
        content = channel.send.await_args.args[0]
        for token in mention_tokens:
            self.assertNotIn(token, content)
        allowed_mentions = channel.send.await_args.kwargs["allowed_mentions"]
        self.assertFalse(allowed_mentions.everyone)
        self.assertFalse(allowed_mentions.users)
        self.assertFalse(allowed_mentions.roles)
        self.assertFalse(allowed_mentions.replied_user)

    async def test_queued_codex_output_masks_runtime_secret(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())
        secret = "queued-runtime-secret-sentinel"

        with patch.dict(os.environ, {"JOIN_TOKEN": secret}, clear=False):
            await self.runtime._send_tagged_chunks_to_channel(
                channel,
                "[最終報告]",
                f"result={secret}",
            )

        channel.send.assert_awaited_once()
        content = channel.send.await_args.args[0]
        self.assertNotIn(secret, content)
        self.assertIn("[secret_masked]", content)

    def test_split_discord_message_preserves_astral_unicode(self) -> None:
        message = "😀" * 120

        chunks = self.runtime._split_discord_message(message, 100)

        self.assertEqual("".join(chunks), message)
        self.assertTrue(all(discord_text_units(chunk) <= 100 for chunk in chunks))

    async def test_on_ready_runs_startup_wiring_in_order(self) -> None:
        calls: list[str] = []
        leader = SimpleNamespace(is_leader=True)
        with (
            patch.object(self.runtime, "leader_controller", leader),
            patch.object(
                self.runtime,
                "_log_boot_configuration",
                Mock(side_effect=lambda: calls.append("log")),
            ),
            patch.object(
                self.runtime,
                "_notify_pending_restarts",
                AsyncMock(side_effect=lambda: calls.append("notify")),
            ),
            patch.object(
                self.runtime,
                "_sync_commands_once",
                AsyncMock(side_effect=lambda: calls.append("sync")),
            ),
            patch.object(
                self.runtime,
                "_start_leader_runtime",
                AsyncMock(side_effect=lambda: calls.append("start")),
            ),
        ):
            await self.runtime.on_ready()

        self.assertEqual(calls, ["log", "notify", "sync", "start"])

    async def test_required_service_start_failure_closes_client(self) -> None:
        state = SimpleNamespace(
            feature_paused={"year_progress": False},
            starter_loop_task=_AliveTask(),
        )
        starter_feature = SimpleNamespace(seed_last_human_activity=AsyncMock())
        year_progress_service = SimpleNamespace(
            started=False,
            start=AsyncMock(side_effect=RuntimeError("startup failed")),
        )
        client = SimpleNamespace(close=AsyncMock())
        leader = SimpleNamespace(is_leader=True)
        with (
            patch.object(self.runtime, "state", state),
            patch.object(self.runtime, "starter_feature", starter_feature),
            patch.object(self.runtime, "year_progress_service", year_progress_service),
            patch.object(self.runtime, "client", client),
            patch.object(self.runtime, "leader_controller", leader),
            patch.object(self.runtime, "codex_worker_task", _AliveTask()),
            patch.object(self.runtime, "quiet_hours_task", _AliveTask()),
            patch.object(self.runtime, "codex_worker_enabled", False),
        ):
            await self.runtime._start_leader_runtime()

        starter_feature.seed_last_human_activity.assert_awaited_once_with()
        year_progress_service.start.assert_awaited_once_with()
        client.close.assert_awaited_once_with()

    async def test_worker_claim_completes_with_claimed_lease_token(self) -> None:
        job = CodexJob(
            job_id="job-1",
            source="mention",
            user_id=1,
            channel_id=2,
            prompt="test",
            thread_key="channel:2",
            output_mode="stream",
            attempts=1,
            lease_token="lease-1",
        )
        queue = SimpleNamespace(
            claim_next=Mock(return_value=job),
            complete=Mock(return_value=True),
        )
        client = SimpleNamespace(
            wait_until_ready=AsyncMock(),
            is_closed=Mock(side_effect=[False, True]),
        )
        process_job = AsyncMock()

        async def keepalive(**_kwargs) -> None:
            await asyncio.Event().wait()

        with (
            patch.object(self.runtime, "client", client),
            patch.object(self.runtime, "codex_job_queue", queue),
            patch.object(self.runtime, "_process_captured_codex_job", process_job),
            patch.object(self.runtime, "monitor_codex_job_lease", keepalive),
            patch.object(self.runtime, "codex_worker_enabled", True),
            patch.object(self.runtime, "codex_worker_draining", False),
            patch.object(self.runtime, "codex_worker_id", "worker-1"),
            patch.object(self.runtime, "codex_worker_inflight_job_id", None),
        ):
            await self.runtime._codex_worker_loop()

        queue.claim_next.assert_called_once_with(
            worker_id="worker-1",
            stale_after_seconds=self.runtime.codex_worker_stale_seconds,
        )
        process_job.assert_awaited_once_with(job, lease_lost=ANY)
        queue.complete.assert_called_once_with(
            job_id="job-1",
            worker_id="worker-1",
            lease_token="lease-1",
        )

    async def test_shutdown_stops_services_in_declared_order_before_releasing_leader(self) -> None:
        calls: list[str] = []
        service_names = [
            "year_progress",
            "kintai_auto_run",
            "apple_music_presence",
            "x_feed",
            "pixiv_feed",
            "youtube_feed",
            "cover_feed",
            "coveredge_feed",
            "apple_newsroom_feed",
            "white_house_feed",
            "openai_release_feed",
            "zzz_redemption",
        ]
        services = {
            f"{name}_service": _OrderedService(name, calls)
            for name in service_names
        }
        leader = SimpleNamespace(
            is_leader=True,
            release=lambda: calls.append("leader.release"),
        )
        with (
            patch.multiple(self.runtime, **services),
            patch.object(
                self.runtime,
                "state",
                SimpleNamespace(starter_loop_task=None),
            ),
            patch.object(self.runtime, "quiet_hours_task", None),
            patch.object(self.runtime, "leader_probe_task", None),
            patch.object(self.runtime, "codex_worker_task", None),
            patch.object(self.runtime, "shutdown_signal_task", None),
            patch.object(self.runtime, "leader_controller", leader),
        ):
            await self.runtime.shutdown()

        self.assertEqual(calls, [*service_names, "leader.release"])

    async def test_command_authorization_uses_single_explicit_allowlist(self) -> None:
        config = SimpleNamespace(operator_user_ids={101})
        response = SimpleNamespace(
            is_done=Mock(return_value=False),
            send_message=AsyncMock(),
        )
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=202),
            command=SimpleNamespace(qualified_name="seika"),
            response=response,
            followup=SimpleNamespace(send=AsyncMock()),
        )
        with (
            patch.object(self.runtime, "config", config),
            patch.dict(os.environ, {"SEIKA_COMMAND_ALLOWED_USER_IDS": ""}),
        ):
            self.assertTrue(self.runtime._is_operator(101))
            self.assertFalse(self.runtime._is_operator(202))
            self.assertFalse(await self.runtime._ensure_operator(interaction))

        response.send_message.assert_awaited_once_with(
            "このコマンドは許可されたユーザーのみ実行できます。",
            ephemeral=True,
        )
        with (
            patch.object(self.runtime, "config", config),
            patch.dict(
                os.environ,
                {"SEIKA_COMMAND_ALLOWED_USER_IDS": "202,invalid"},
            ),
        ):
            self.assertFalse(self.runtime._is_operator(101))
            self.assertTrue(self.runtime._is_operator(202))

    def test_command_authorization_fails_closed_without_operator_ids(self) -> None:
        with (
            patch.object(self.runtime, "config", SimpleNamespace(operator_user_ids=set())),
            patch.dict(os.environ, {"SEIKA_COMMAND_ALLOWED_USER_IDS": ""}),
        ):
            self.assertFalse(self.runtime._is_operator(101))


if __name__ == "__main__":
    unittest.main()
