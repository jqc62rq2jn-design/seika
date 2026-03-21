from __future__ import annotations

import random
import tempfile
import unittest

from senryu_store import SenryuStore, StoredSenryu


class SenryuStoreTests(unittest.TestCase):
    def test_store_tracks_rank_last_entry_generation_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = SenryuStore(f"{tmp_dir}/senryu.json")
            first = StoredSenryu(
                guild_id=1,
                channel_id=2,
                message_id=10,
                user_id=100,
                user_name="alice",
                content="ふるいけや...",
                lines=("ふるいけや", "かわずとびこむ", "みずのおと"),
                created_at="2026-03-21T00:00:00+00:00",
            )
            second = StoredSenryu(
                guild_id=1,
                channel_id=2,
                message_id=11,
                user_id=100,
                user_name="alice",
                content="あさやけや...",
                lines=("あさやけや", "すずしいかぜが", "まどをぬけ"),
                created_at="2026-03-21T00:01:00+00:00",
            )
            store.add_entry(first)
            store.add_entry(second)

            self.assertEqual(store.rank_by_user(1), [("alice", 2)])
            self.assertEqual(store.last_entry(1).lines, second.lines)
            self.assertEqual(
                store.generate_poem(1, rng=random.Random(0)),
                ("あさやけや", "すずしいかぜが", "みずのおと"),
            )

            deleted = store.delete_latest_entry(1, 100)

            self.assertIsNotNone(deleted)
            assert deleted is not None
            self.assertEqual(deleted.lines, second.lines)
            self.assertEqual(store.rank_by_user(1), [("alice", 1)])
            self.assertEqual(store.last_entry(1).lines, first.lines)

    def test_store_tracks_mute_including_parent_and_detection_preferences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = SenryuStore(f"{tmp_dir}/senryu.json")
            self.assertTrue(store.user_detection_enabled(1, 100))
            store.set_user_detection_enabled(1, 100, False)
            self.assertFalse(store.user_detection_enabled(1, 100))
            self.assertFalse(store.is_channel_muted(1, 2))
            store.set_channel_muted(1, 99, True)
            self.assertTrue(store.is_channel_muted(1, 99))
            self.assertTrue(store.is_channel_muted(1, 2, parent_channel_id=99))

    def test_rank_tracks_users_by_id_even_when_display_names_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = SenryuStore(f"{tmp_dir}/senryu.json")
            store.add_entry(
                StoredSenryu(
                    guild_id=1,
                    channel_id=2,
                    message_id=10,
                    user_id=100,
                    user_name="alice",
                    content="ふるいけや...",
                    lines=("ふるいけや", "かわずとびこむ", "みずのおと"),
                    created_at="2026-03-21T00:00:00+00:00",
                )
            )
            store.add_entry(
                StoredSenryu(
                    guild_id=1,
                    channel_id=2,
                    message_id=11,
                    user_id=200,
                    user_name="alice",
                    content="あさやけや...",
                    lines=("あさやけや", "すずしいかぜが", "まどをぬけ"),
                    created_at="2026-03-21T00:01:00+00:00",
                )
            )

            self.assertEqual(store.rank_by_user(1), [("alice", 1), ("alice", 1)])
