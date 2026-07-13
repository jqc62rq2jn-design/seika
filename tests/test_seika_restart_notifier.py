from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from seika_restart_notifier import (
    SeikaRestartNotifier,
    build_restart_final_report,
    build_restart_scheduled_message,
    load_restart_style,
)


class _FakeChannel:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[str] = []

    async def send(self, text: str) -> None:
        if self.fail:
            raise RuntimeError("send failed")
        self.sent.append(text)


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
    def info(self, *_args, **_kwargs) -> None:
        return

    def warning(self, *_args, **_kwargs) -> None:
        return


class SeikaRestartNotifierTests(unittest.IsolatedAsyncioTestCase):
    async def test_mark_scheduled_propagates_write_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notifier = SeikaRestartNotifier(
                notice_path=str(Path(tmpdir) / "restart_notices.json"),
                style_path=str(Path(tmpdir) / "AGENTS.md"),
                service_name="seika",
            )

            with patch.object(Path, "write_text", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    await notifier.mark_scheduled(
                        request_id="req-write",
                        destination="channel",
                        user_id=1,
                        channel_id=10,
                    )

    async def test_mark_finished_preserves_record_on_replace_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "restart_notices.json"
            notifier = SeikaRestartNotifier(
                notice_path=str(notice_path),
                style_path=str(Path(tmpdir) / "AGENTS.md"),
                service_name="seika",
            )
            await notifier.mark_scheduled(
                request_id="req-replace",
                destination="channel",
                user_id=1,
                channel_id=10,
            )

            with patch.object(Path, "replace", side_effect=OSError("replace failed")):
                with self.assertRaisesRegex(OSError, "replace failed"):
                    await notifier.mark_finished("req-replace")

            saved = json.loads(notice_path.read_text(encoding="utf-8"))
            self.assertIn("req-replace", saved)
            self.assertFalse((Path(tmpdir) / ".restart_notices.json.tmp").exists())

    def test_load_restart_style_reads_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            style_path = Path(tmpdir) / "AGENTS.md"
            style_path.write_text("文末は原則「にゃん」で統一する。", encoding="utf-8")
            style = load_restart_style(style_path)
            self.assertEqual(style.sentence_suffix, "にゃん")

    def test_load_restart_style_ignores_oversized_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            style_path = Path(tmpdir) / "AGENTS.md"
            style_path.write_text(("x" * 70000) + "文末は原則「にゃん」で統一する。", encoding="utf-8")
            style = load_restart_style(style_path)
            self.assertEqual(style.sentence_suffix, "")

    def test_build_restart_final_report_uses_suffix(self) -> None:
        class _Style:
            sentence_suffix = "にゃん"

        text = build_restart_final_report(service_name="seika", style=_Style())
        self.assertIn("[最終報告] 結論", text)
        self.assertIn("再起動が完了したにゃん。", text)
        self.assertIn("次アクション", text)

    def test_build_restart_scheduled_message_uses_suffix(self) -> None:
        class _Style:
            sentence_suffix = "にゃん"

        text = build_restart_scheduled_message(
            service_name="seika",
            delay_seconds=3,
            style=_Style(),
        )
        self.assertIn("再起動を予約したにゃん。", text)
        self.assertIn("通知するにゃん。", text)

    async def test_notify_pending_sends_channel_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "restart_notices.json"
            style_path = Path(tmpdir) / "AGENTS.md"
            style_path.write_text("文末は原則「にゃん」で統一する。", encoding="utf-8")
            notifier = SeikaRestartNotifier(
                notice_path=str(notice_path),
                style_path=str(style_path),
                service_name="seika",
            )
            client = _FakeClient()
            channel = _FakeChannel()
            client.channels[10] = channel

            await notifier.mark_scheduled(
                request_id="req-1",
                destination="channel",
                user_id=1,
                channel_id=10,
            )
            await notifier.notify_pending(client=client, logger=_FakeLogger())

            self.assertEqual(len(channel.sent), 1)
            self.assertIn("[最終報告] 結論", channel.sent[0])
            self.assertIn("にゃん。", channel.sent[0])
            saved = json.loads(notice_path.read_text(encoding="utf-8"))
            self.assertEqual(saved, {})

    async def test_notify_pending_keeps_unsent_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "restart_notices.json"
            style_path = Path(tmpdir) / "AGENTS.md"
            style_path.write_text("", encoding="utf-8")
            notifier = SeikaRestartNotifier(
                notice_path=str(notice_path),
                style_path=str(style_path),
                service_name="seika",
            )
            client = _FakeClient()
            client.channels[10] = _FakeChannel(fail=True)

            await notifier.mark_scheduled(
                request_id="req-keep",
                destination="channel",
                user_id=1,
                channel_id=10,
            )
            await notifier.notify_pending(client=client, logger=_FakeLogger())

            saved = json.loads(notice_path.read_text(encoding="utf-8"))
            self.assertIn("req-keep", saved)

    async def test_notify_pending_backs_up_corrupted_notice_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "restart_notices.json"
            notice_path.write_text("{broken", encoding="utf-8")
            style_path = Path(tmpdir) / "AGENTS.md"
            style_path.write_text("", encoding="utf-8")
            notifier = SeikaRestartNotifier(
                notice_path=str(notice_path),
                style_path=str(style_path),
                service_name="seika",
            )

            with self.assertLogs("seika_restart_notifier", level="WARNING") as logs:
                await notifier.notify_pending(client=_FakeClient(), logger=_FakeLogger())

            self.assertEqual(json.loads(notice_path.read_text(encoding="utf-8")), {})
            backups = list(Path(tmpdir).glob("restart_notices.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken")
            self.assertIn("corrupted notice moved", "\n".join(logs.output))

    async def test_notify_pending_backs_up_invalid_root_notice_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            notice_path = Path(tmpdir) / "restart_notices.json"
            notice_path.write_text("[]", encoding="utf-8")
            style_path = Path(tmpdir) / "AGENTS.md"
            style_path.write_text("", encoding="utf-8")
            notifier = SeikaRestartNotifier(
                notice_path=str(notice_path),
                style_path=str(style_path),
                service_name="seika",
            )

            with self.assertLogs("seika_restart_notifier", level="WARNING") as logs:
                await notifier.notify_pending(client=_FakeClient(), logger=_FakeLogger())

            self.assertEqual(json.loads(notice_path.read_text(encoding="utf-8")), {})
            backups = list(Path(tmpdir).glob("restart_notices.json.broken.*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "[]")
            self.assertIn("invalid notice root moved", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
