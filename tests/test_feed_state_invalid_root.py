from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from apple_newsroom_feed import JsonStateStore as AppleNewsroomStateStore
from cover_feed import JsonStateStore as CoverStateStore
from coveredge_feed import JsonStateStore as CoveredgeStateStore
from json_state_backup import JsonStateFutureVersionError
from openai_release_feed import JsonStateStore as OpenAIReleaseStateStore
from pixiv_feed import JsonStateStore as PixivStateStore
from white_house_feed import JsonStateStore as WhiteHouseStateStore
from x_feed_state import JsonStateStore as XFeedStateStore
from youtube_feed import JsonStateStore as YouTubeStateStore


class FeedStateInvalidRootTests(unittest.TestCase):
    @staticmethod
    def _cases():
        return (
            (
                "x_feed_state.json",
                lambda path: XFeedStateStore(path, max_notified_ids=2),
                "accounts",
            ),
            (
                "pixiv_state.json",
                lambda path: PixivStateStore(path, max_notified_ids=2),
                "users",
            ),
            (
                "youtube_state.json",
                lambda path: YouTubeStateStore(path, max_notified_ids=2),
                "channels",
            ),
            (
                "cover_feed_state.json",
                lambda path: CoverStateStore(path, max_notified_ids=2),
                None,
            ),
            (
                "coveredge_feed_state.json",
                lambda path: CoveredgeStateStore(path, max_notified_ids=2),
                None,
            ),
            (
                "apple_newsroom_state.json",
                lambda path: AppleNewsroomStateStore(path, max_notified_ids=2),
                None,
            ),
            (
                "white_house_state.json",
                lambda path: WhiteHouseStateStore(path, max_notified_ids=2),
                None,
            ),
            (
                "openai_release_state.json",
                lambda path: OpenAIReleaseStateStore(path, max_notified_ids=2),
                None,
            ),
        )

    def test_invalid_root_is_backed_up_for_all_feed_state_stores(self) -> None:
        for filename, factory, _collection_key in self._cases():
            with self.subTest(filename=filename):
                with tempfile.TemporaryDirectory() as tmp_dir:
                    path = Path(tmp_dir) / filename
                    path.write_text("[]", encoding="utf-8")

                    with self.assertLogs(level="WARNING"):
                        store = factory(path)

                    self.assertEqual(store.state, store._default_state())
                    self.assertFalse(path.exists())
                    backups = list(Path(tmp_dir).glob(f"{filename}.broken.*"))
                    self.assertEqual(len(backups), 1)
                    self.assertEqual(backups[0].read_text(encoding="utf-8"), "[]")

                    store.save(force=True)
                    self.assertEqual(
                        json.loads(path.read_text(encoding="utf-8")),
                        store._default_state(),
                    )

    def test_nested_container_and_scalar_corruption_is_backed_up_for_all_feeds(
        self,
    ) -> None:
        variants = (
            "primary_container",
            "nested_entry",
            "bootstrapped_scalar",
            "notified_item_scalar",
            "delivery_outbox_container",
            "delivery_receipt_entry",
        )
        for filename, factory, collection_key in self._cases():
            for variant in variants:
                with self.subTest(filename=filename, variant=variant):
                    with tempfile.TemporaryDirectory() as tmp_dir:
                        path = Path(tmp_dir) / filename
                        default_state = factory(path)._default_state()
                        payload = copy.deepcopy(default_state)
                        if collection_key is not None:
                            payload[collection_key]["target"] = {
                                "bootstrapped": False,
                                "latest_seen_id": None,
                                "notified_ids": [],
                            }
                            entry = payload[collection_key]["target"]
                        else:
                            entry = payload

                        if variant == "primary_container":
                            if collection_key is not None:
                                payload[collection_key] = []
                            else:
                                payload["notified_ids"] = {}
                        elif variant == "nested_entry":
                            if collection_key is not None:
                                payload[collection_key]["target"] = []
                            else:
                                payload["latest_seen_id"] = []
                        elif variant == "bootstrapped_scalar":
                            entry["bootstrapped"] = "false"
                        elif variant == "notified_item_scalar":
                            entry["notified_ids"] = [123]
                        elif variant == "delivery_outbox_container":
                            payload["delivery_outbox"] = []
                        elif variant == "delivery_receipt_entry":
                            payload["delivery_receipts"] = {"item": []}

                        path.write_text(json.dumps(payload), encoding="utf-8")
                        with self.assertLogs(level="WARNING"):
                            store = factory(path)

                        self.assertEqual(store.state, default_state)
                        self.assertFalse(path.exists())
                        backups = list(Path(tmp_dir).glob(f"{filename}.broken.*"))
                        self.assertEqual(len(backups), 1)
                        self.assertEqual(
                            json.loads(backups[0].read_text(encoding="utf-8")), payload
                        )

    def test_schema_v1_feed_state_migrates_without_backup(self) -> None:
        for filename, factory, collection_key in self._cases():
            with self.subTest(filename=filename):
                with tempfile.TemporaryDirectory() as tmp_dir:
                    path = Path(tmp_dir) / filename
                    current = factory(path)._default_state()
                    legacy = copy.deepcopy(current)
                    legacy["schema_version"] = 1
                    legacy.pop("delivery_outbox")
                    legacy.pop("delivery_receipts")
                    if collection_key is not None:
                        legacy[collection_key]["target"] = {
                            "bootstrapped": True,
                            "latest_seen_id": "old",
                            "notified_ids": ["old"],
                        }
                    else:
                        legacy.update(
                            {
                                "bootstrapped": True,
                                "latest_seen_id": "old",
                                "notified_ids": ["old"],
                            }
                        )
                    path.write_text(json.dumps(legacy), encoding="utf-8")

                    store = factory(path)

                    self.assertEqual(store.state["schema_version"], 2)
                    self.assertEqual(store.state["delivery_outbox"], {})
                    self.assertEqual(store.state["delivery_receipts"], {})
                    self.assertEqual(
                        list(Path(tmp_dir).glob(f"{filename}.broken.*")), []
                    )

    def test_future_schema_version_stops_all_feed_state_stores_without_backup(
        self,
    ) -> None:
        for filename, factory, _collection_key in self._cases():
            with self.subTest(filename=filename):
                with tempfile.TemporaryDirectory() as tmp_dir:
                    path = Path(tmp_dir) / filename
                    payload = factory(path)._default_state()
                    payload["schema_version"] = 3
                    original = json.dumps(payload)
                    path.write_text(original, encoding="utf-8")

                    with self.assertRaises(JsonStateFutureVersionError):
                        factory(path)

                    self.assertEqual(path.read_text(encoding="utf-8"), original)
                    self.assertEqual(
                        list(Path(tmp_dir).glob(f"{filename}.broken.*")), []
                    )


if __name__ == "__main__":
    unittest.main()
