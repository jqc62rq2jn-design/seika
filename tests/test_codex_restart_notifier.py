import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from codex_restart_notifier import CodexRestartNotifier


class _FakeChannel:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[str] = []
        self.sent_kwargs: list[dict[str, object]] = []

    async def send(self, text: str, **kwargs: object) -> None:
        if self.fail:
            raise RuntimeError("send failed")
        self.sent.append(text)
        self.sent_kwargs.append(kwargs)


class _FakeUser(_FakeChannel):
    pass


class _FakeClient:
    def __init__(self) -> None:
        self.channels: dict[int, _FakeChannel] = {}
        self.users: dict[int, _FakeUser] = {}

    def get_channel(self, channel_id: int):
        return self.channels.get(channel_id)

    async def fetch_channel(self, channel_id: int):
        return self.channels[channel_id]

    def get_user(self, user_id: int):
        return self.users.get(user_id)

    async def fetch_user(self, user_id: int):
        return self.users[user_id]


class _FakeLogger:
    def warning(self, *_args, **_kwargs) -> None:
        return


class CodexRestartNotifierTests(unittest.IsolatedAsyncioTestCase):
    async def test_mark_started_propagates_permission_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notifier = CodexRestartNotifier(str(Path(tmpdir) / "notices.json"))

            with patch.object(Path, "mkdir", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    await notifier.mark_started(
                        request_id="req-permission",
                        source="command",
                        user_id=1,
                        destination="dm",
                    )

    async def test_mark_started_propagates_disk_full(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notifier = CodexRestartNotifier(str(Path(tmpdir) / "notices.json"))

            with patch.object(Path, "write_text", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    await notifier.mark_started(
                        request_id="req-disk",
                        source="command",
                        user_id=1,
                        destination="dm",
                    )

    async def test_mark_finished_preserves_record_and_cleans_temp_on_replace_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "notices.json"
            notifier = CodexRestartNotifier(str(notice_path))
            await notifier.mark_started(
                request_id="req-replace",
                source="command",
                user_id=1,
                destination="dm",
            )

            with patch.object(Path, "replace", side_effect=OSError("replace failed")):
                with self.assertRaisesRegex(OSError, "replace failed"):
                    await notifier.mark_finished("req-replace")

            saved = json.loads(notice_path.read_text(encoding="utf-8"))
            self.assertIn("req-replace", saved)
            self.assertFalse((Path(tmpdir) / ".notices.json.tmp").exists())

    async def test_notify_pending_restarts_sends_channel_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "notices.json"
            notifier = CodexRestartNotifier(str(notice_path))
            client = _FakeClient()
            channel = _FakeChannel()
            client.channels[10] = channel

            await notifier.mark_started(
                request_id="req1",
                source="command",
                user_id=1,
                destination="channel",
                channel_id=10,
            )
            await notifier.notify_pending_restarts(
                client=client,
                logger=_FakeLogger(),
                instance_role="standby",
                is_leader=True,
            )

            self.assertEqual(len(channel.sent), 1)
            self.assertIn("request_id=req1", channel.sent[0])
            self.assertIn("現在の稼働ロール: standby (leader=yes)", channel.sent[0])
            allowed_mentions = channel.sent_kwargs[0]["allowed_mentions"]
            self.assertFalse(allowed_mentions.everyone)
            self.assertFalse(allowed_mentions.users)
            self.assertFalse(allowed_mentions.roles)
            self.assertFalse(allowed_mentions.replied_user)
            saved = json.loads(notice_path.read_text(encoding="utf-8"))
            self.assertEqual(saved, {})

    async def test_notify_pending_restarts_sends_dm_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "notices.json"
            notifier = CodexRestartNotifier(str(notice_path))
            client = _FakeClient()
            user = _FakeUser()
            client.users[99] = user

            await notifier.mark_started(
                request_id="req2",
                source="dm_codex",
                user_id=99,
                destination="dm",
            )
            await notifier.notify_pending_restarts(
                client=client,
                logger=_FakeLogger(),
                instance_role="active",
                is_leader=True,
            )

            self.assertEqual(len(user.sent), 1)
            self.assertIn("request_id=req2", user.sent[0])
            allowed_mentions = user.sent_kwargs[0]["allowed_mentions"]
            self.assertFalse(allowed_mentions.everyone)
            self.assertFalse(allowed_mentions.users)
            self.assertFalse(allowed_mentions.roles)
            self.assertFalse(allowed_mentions.replied_user)
            saved = json.loads(notice_path.read_text(encoding="utf-8"))
            self.assertEqual(saved, {})

    async def test_notify_pending_restarts_keeps_unsent_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "notices.json"
            notifier = CodexRestartNotifier(str(notice_path))
            client = _FakeClient()
            client.channels[77] = _FakeChannel(fail=True)

            await notifier.mark_started(
                request_id="req3",
                source="command",
                user_id=1,
                destination="channel",
                channel_id=77,
            )
            await notifier.notify_pending_restarts(
                client=client,
                logger=_FakeLogger(),
                instance_role="active",
                is_leader=True,
            )

            saved = json.loads(notice_path.read_text(encoding="utf-8"))
            self.assertIn("req3", saved)

    async def test_notify_pending_restarts_backs_up_corrupted_notice_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "notices.json"
            notice_path.write_text("{broken", encoding="utf-8")
            notifier = CodexRestartNotifier(str(notice_path))

            with self.assertLogs("codex_restart_notifier", level="WARNING") as logs:
                await notifier.notify_pending_restarts(
                    client=_FakeClient(),
                    logger=_FakeLogger(),
                    instance_role="active",
                    is_leader=True,
                )

            self.assertEqual(json.loads(notice_path.read_text(encoding="utf-8")), {})
            backups = list(Path(tmpdir).glob("notices.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken")
            self.assertIn("corrupted notice moved", "\n".join(logs.output))

    async def test_notify_pending_restarts_backs_up_invalid_root_notice_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "notices.json"
            notice_path.write_text("[]", encoding="utf-8")
            notifier = CodexRestartNotifier(str(notice_path))

            with self.assertLogs("codex_restart_notifier", level="WARNING") as logs:
                await notifier.notify_pending_restarts(
                    client=_FakeClient(),
                    logger=_FakeLogger(),
                    instance_role="active",
                    is_leader=True,
                )

            self.assertEqual(json.loads(notice_path.read_text(encoding="utf-8")), {})
            backups = list(Path(tmpdir).glob("notices.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "[]")
            self.assertIn("invalid notice root moved", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
