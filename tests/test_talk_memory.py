from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from talk_memory import TalkMemoryStore


class TalkMemoryStoreTests(unittest.TestCase):
    def test_recording_messages_builds_raw_working_and_retrieved_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = TalkMemoryStore(Path(tmp_dir) / "talk_memory.json")
            base = dt.datetime(2026, 3, 14, 9, 0, tzinfo=dt.timezone.utc)
            scope_key = TalkMemoryStore.talk_scope_key(channel_id=456, guild_id=111)
            store.record_user_message(
                user_id=123,
                user_name="alice",
                channel_id=456,
                guild_id=111,
                scope_key=scope_key,
                text="この前の旅行の続きだけど、福岡も気になってる",
                created_at=base,
                message_id=1,
            )
            store.record_bot_reply(
                user_id=123,
                user_name="alice",
                channel_id=456,
                guild_id=111,
                scope_key=scope_key,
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
                guild_id=111,
                scope_key=scope_key,
                text="旅行より先にカメラも買い替えたいんだよね",
                created_at=base + dt.timedelta(minutes=2),
                message_id=2,
            )

            context = store.build_context(
                user_id=123,
                channel_id=456,
                guild_id=111,
                scope_key=scope_key,
                latest_text="旅行の続きどうしよう",
            )

            payload = store._load_payload()
            user_bucket = payload["users"]["123"]
            self.assertEqual(len(user_bucket["raw_memory"]), 3)
            self.assertNotIn("working_memory", user_bucket)
            self.assertIn("旅行", context.working_memory.summary)
            self.assertTrue(context.retrieved_memories)
            self.assertLessEqual(len(context.retrieved_memories), store.max_retrieved_entries)
            self.assertIn("旅行", " ".join(context.retrieved_prompt_lines()))

    def test_build_context_returns_empty_when_user_is_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = TalkMemoryStore(Path(tmp_dir) / "talk_memory.json")

            context = store.build_context(
                user_id=999,
                channel_id=456,
                guild_id=111,
                scope_key=TalkMemoryStore.talk_scope_key(channel_id=456, guild_id=111),
                latest_text="こんにちは",
            )

            self.assertEqual(context.working_memory.summary, "")
            self.assertEqual(context.retrieved_memories, ())

    def test_build_context_does_not_reuse_other_channel_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = TalkMemoryStore(Path(tmp_dir) / "talk_memory.json")
            base = dt.datetime(2026, 3, 14, 9, 0, tzinfo=dt.timezone.utc)
            first_scope = TalkMemoryStore.talk_scope_key(channel_id=456, guild_id=111)
            second_scope = TalkMemoryStore.talk_scope_key(channel_id=789, guild_id=111)
            store.record_user_message(
                user_id=123,
                user_name="alice",
                channel_id=456,
                guild_id=111,
                scope_key=first_scope,
                text="旅行の話なら北海道で雪を見たい",
                created_at=base,
            )
            store.record_user_message(
                user_id=123,
                user_name="alice",
                channel_id=789,
                guild_id=111,
                scope_key=second_scope,
                text="旅行の続きは福岡の屋台が気になってる",
                created_at=base + dt.timedelta(minutes=1),
            )

            context = store.build_context(
                user_id=123,
                channel_id=789,
                guild_id=111,
                scope_key=second_scope,
                latest_text="旅行の続きどうしよう",
            )

            prompt_lines = " ".join(context.retrieved_prompt_lines())
            self.assertIn("福岡", prompt_lines)
            self.assertNotIn("北海道", prompt_lines)

    def test_build_context_reads_legacy_v1_same_channel_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "talk_memory.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "updated_at": "",
                        "users": {
                            "123": {
                                "display_name": "alice",
                                "raw_memory": [
                                    {
                                        "speaker": "user",
                                        "speaker_name": "alice",
                                        "text": "旅行なら福岡の屋台を回りたい",
                                        "channel_id": 456,
                                        "created_at": "2026-03-14T09:00:00+00:00",
                                    }
                                ],
                                "working_memory": {
                                    "summary": "legacy",
                                    "recurring_topics": ["旅行"],
                                    "last_user_message_at": "2026-03-14T09:00:00+00:00",
                                    "last_bot_reply_at": "",
                                },
                            }
                        },
                    },
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            store = TalkMemoryStore(path)
            scope_key = TalkMemoryStore.talk_scope_key(channel_id=456, guild_id=111)

            context = store.build_context(
                user_id=123,
                channel_id=456,
                guild_id=111,
                scope_key=scope_key,
                latest_text="旅行の続きどうする",
            )

            self.assertIn("福岡", context.working_memory.summary)
            self.assertTrue(context.retrieved_memories)
            self.assertIn("福岡", " ".join(context.retrieved_prompt_lines()))
            self.assertNotIn("北海道", context.working_memory.summary)

    def test_build_context_does_not_reuse_other_guild_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = TalkMemoryStore(Path(tmp_dir) / "talk_memory.json")
            base = dt.datetime(2026, 3, 14, 9, 0, tzinfo=dt.timezone.utc)
            guild_one_scope = TalkMemoryStore.talk_scope_key(channel_id=456, guild_id=111)
            guild_two_scope = TalkMemoryStore.talk_scope_key(channel_id=456, guild_id=222)
            store.record_user_message(
                user_id=123,
                user_name="alice",
                channel_id=456,
                guild_id=111,
                scope_key=guild_one_scope,
                text="旅行なら北海道の雪景色を見たい",
                created_at=base,
            )
            store.record_user_message(
                user_id=123,
                user_name="alice",
                channel_id=456,
                guild_id=222,
                scope_key=guild_two_scope,
                text="旅行なら福岡の屋台を回りたい",
                created_at=base + dt.timedelta(minutes=1),
            )

            context = store.build_context(
                user_id=123,
                channel_id=456,
                guild_id=222,
                scope_key=guild_two_scope,
                latest_text="旅行の続きどうする",
            )

            prompt_lines = " ".join(context.retrieved_prompt_lines())
            self.assertIn("福岡", prompt_lines)
            self.assertNotIn("北海道", prompt_lines)


if __name__ == "__main__":
    unittest.main()
