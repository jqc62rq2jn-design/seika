"""Exercise the stopped profile with no real credentials or host state."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]
KIT = Path("ops/discord-transfer")


class DiscordTransferTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.env = {"HOME": folder.name, "PATH": os.defpath, "PYTHONPATH": str(ROOT)}
        shutil.copytree(ROOT / KIT, self.root / KIT)
        shutil.copyfile(ROOT / "seika.py", self.root / "seika.py")

    def prepare(self, *args: str, succeeds: bool = True) -> str:
        result = subprocess.run(
            [sys.executable, str(KIT / "prepare.py"), *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(
            result.returncode == 0, succeeds, result.stdout + result.stderr
        )
        return result.stdout + result.stderr

    def test_existing_secrets_and_data_are_left_alone(self) -> None:
        env = self.root / ".env"
        env.write_text("TOKEN=private-sentinel")
        self.assertNotIn("private-sentinel", self.prepare(succeeds=False))
        self.assertEqual(env.read_text(), "TOKEN=private-sentinel")
        self.assertFalse((self.root / "data").exists())
        env.unlink()
        (self.root / "data").mkdir()
        self.prepare(succeeds=False)
        self.assertFalse(env.exists())
        self.assertFalse(list((self.root / "data").iterdir()))

    def test_refuses_dangling_link_and_changed_staging(self) -> None:
        env = self.root / ".env"
        env.symlink_to("missing")
        self.prepare(succeeds=False)
        self.assertFalse((self.root / "missing").exists())
        env.unlink()
        self.prepare()
        self.prepare("--check")
        env.chmod(0o644)
        self.prepare("--check", succeeds=False)
        env.chmod(0o600)
        state = self.root / "data/seika_runtime_state.json"
        state.write_text("{}")
        self.prepare("--check", succeeds=False)
        self.prepare(succeeds=False)
        self.assertEqual(state.read_text(), "{}")

    def test_real_composition_with_offline_profile(self) -> None:
        self.prepare()
        profile = dotenv_values(self.root / ".env", interpolate=False)
        self.assertEqual(profile["JOIN_TARGET_GUILD_ID"], "0")
        for key in ("JOIN_TOKEN", "JOIN_TARGET_CHANNEL_ID"):
            self.assertEqual(profile[key], "")
        self.assertNotIn("TOKEN", profile)
        script = textwrap.dedent("""
            import asyncio
            import json
            from datetime import datetime
            from pathlib import Path
            from types import SimpleNamespace
            from unittest.mock import AsyncMock, patch
            from zoneinfo import ZoneInfo
            from dotenv import load_dotenv
            import seika

            async def verify():
                load_dotenv(".env")
                with patch("seika_env.load_dotenv"), patch("socket.socket.connect", side_effect=AssertionError):
                    app = seika.create_app()
                    import seika_runtime as runtime
                    c = runtime.config
                    assert not runtime.client.is_ready()
                    assert c.target_guild_id == 0 and c.target_channel_ids == {22}
                    assert not c.allow_all_talk_channels and not app.is_operator(11)
                    assert runtime.runtime_store.pause_state_restored
                    for name in ("join", "starter"):
                        assert not runtime._channel_feature_enabled(22, name)
                    message = SimpleNamespace(
                        author=SimpleNamespace(bot=False), guild=SimpleNamespace(id=11),
                        channel=SimpleNamespace(id=22), content="https://x.com/example/status/123",
                    )
                    with (
                        patch.object(runtime.x_link_translation_feature, "handle_message") as x_link,
                        patch.object(runtime.link_translation_feature, "handle_message") as music,
                    ):
                        await runtime.pipeline.handle_message(message)
                        x_link.assert_not_awaited()
                        music.assert_not_awaited()
                    assert c.year_progress_enabled and c.year_progress_channel_ids == {22}
                    assert not runtime.state.feature_paused["year_progress"]
                    assert c.year_progress_timezone == "Asia/Tokyo"
                    assert not runtime.codex_worker_enabled and not c.direct_mention_enabled
                    assert not c.codex_exec_enabled and not c.failure_email_config.enabled
                    assert not c.kintai_enabled and not c.kintai_auto_run_enabled
                    assert not c.kintai_auto_run_send_mail and not c.zzz_redemption_enabled
                    assert not c.apple_music_presence_enabled
                    assert not any(value for key, value in vars(c).items() if key.endswith("_feed_enabled"))
                    service = runtime.year_progress_service
                    assert not service.started
                    assert service.state_path == Path("data/year_progress_state.json")
                    service.state_path.write_text(json.dumps({
                        "year": 2025, "milestone_percent": 5, "sent_channel_ids": [22],
                    }))
                    tz = ZoneInfo("Asia/Tokyo")
                    channel = SimpleNamespace(send=AsyncMock())
                    with patch.object(runtime.client, "get_channel", return_value=channel) as get:
                        assert not await service.check_and_notify(now=datetime(2025, 1, 25, tzinfo=tz))
                        get.assert_not_called()
                        assert await service.check_and_notify(now=datetime(2025, 2, 10, tzinfo=tz))
                        get.assert_called_once_with(22)
                        channel.send.assert_awaited_once()
                        assert json.loads(service.state_path.read_text())["milestone_percent"] == 10

            asyncio.run(verify())
        """)
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=self.root,
            env={
                **self.env,
                "JOIN_TOKEN": "fixture",
                "JOIN_TARGET_CHANNEL_ID": "22",
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
