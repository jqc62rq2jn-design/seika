from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from talk_memory import TalkMemoryStore


class TalkMemoryStoreTests(unittest.TestCase):
    def test_recording_messages_builds_raw_working_and_retrieved_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = TalkMemoryStore(Path(tmp_dir) / "talk_memory.json")
            base = dt.datetime(2026, 3, 14, 9, 0, tzinfo=dt.timezone.utc)
            store.record_user_message(
                user_id=123,
                user_name="alice",
                channel_id=456,
                text="この前の旅行の続きだけど、福岡も気になってる",
                created_at=base,
                message_id=1,
            )
            store.record_bot_reply(
                user_id=123,
                user_name="alice",
                channel_id=456,
                text="福岡いいね、前に温泉の話もしてたよね",
                created_at=base + dt.timedelta(minutes=1),
                purpose="join",
                response_mode="social",
                reply_to_message_id=1,
            )
            store.record_user_message(
                user_id=123,
                user_name="alice",
                channel_id=456,
                text="旅行より先にカメラも買い替えたいんだよね",
                created_at=base + dt.timedelta(minutes=2),
                message_id=2,
            )

            context = store.build_context(
                user_id=123,
                channel_id=456,
                latest_text="旅行の続きどうしよう",
            )

            payload = store._load_payload()
            user_bucket = payload["users"]["123"]
            self.assertEqual(len(user_bucket["raw_memory"]), 3)
            self.assertIn("旅行", user_bucket["working_memory"]["summary"])
            self.assertTrue(context.retrieved_memories)
            self.assertLessEqual(len(context.retrieved_memories), store.max_retrieved_entries)
            self.assertIn("旅行", " ".join(context.retrieved_prompt_lines()))

    def test_build_context_returns_empty_when_user_is_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = TalkMemoryStore(Path(tmp_dir) / "talk_memory.json")

            context = store.build_context(
                user_id=999,
                channel_id=456,
                latest_text="こんにちは",
            )

            self.assertEqual(context.working_memory.summary, "")
            self.assertEqual(context.retrieved_memories, ())


if __name__ == "__main__":
    unittest.main()
