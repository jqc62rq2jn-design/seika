from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pixiv_feed import JsonStateStore, extract_profile_all_ids, extract_works_latest


class PixivFeedParsingTests(unittest.TestCase):
    def test_extract_works_latest_sorts_by_create_date(self) -> None:
        data = {
            "body": {
                "illusts": {
                    "1": {
                        "id": "1",
                        "title": "older",
                        "userId": "10",
                        "userName": "user",
                        "createDate": "2023-10-29T22:50:08+09:00",
                    },
                    "2": {
                        "id": "2",
                        "title": "newer",
                        "userId": "10",
                        "userName": "user",
                        "createDate": "2023-10-30T00:00:00+09:00",
                    },
                }
            }
        }
        works = extract_works_latest(data, "10")
        self.assertEqual(works[0].illust_id, "2")
        self.assertEqual(works[1].illust_id, "1")

    def test_extract_works_latest_handles_null_entries(self) -> None:
        data = {"body": {"illusts": {"123": None}}}
        works = extract_works_latest(data, "99")
        self.assertEqual(len(works), 1)
        self.assertEqual(works[0].illust_id, "123")
        self.assertEqual(works[0].title, "")

    def test_extract_works_latest_treats_invalid_create_date_as_oldest(self) -> None:
        data = {
            "body": {
                "illusts": {
                    "1": {
                        "id": "1",
                        "title": "older",
                        "userId": "10",
                        "userName": "user",
                        "createDate": "invalid-date",
                    },
                    "2": {
                        "id": "2",
                        "title": "newer",
                        "userId": "10",
                        "userName": "user",
                        "createDate": "2023-10-30T00:00:00+09:00",
                    },
                }
            }
        }
        works = extract_works_latest(data, "10")
        self.assertEqual([work.illust_id for work in works], ["2", "1"])

    def test_extract_profile_all_ids_sorts_desc(self) -> None:
        data = {"body": {"illusts": {"2": None, "10": None, "1": None}}}
        self.assertEqual(extract_profile_all_ids(data), ["10", "2", "1"])


class PixivFeedStateTests(unittest.TestCase):
    def test_state_store_trims_notified_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "pixiv_state.json"
            store = JsonStateStore(state_path, max_notified_ids=2)
            store.add_notified("100", "1")
            store.add_notified("100", "2")
            store.add_notified("100", "3")
            user = store.ensure_user("100")
            self.assertEqual(user["notified_ids"], ["2", "3"])

    def test_state_store_moves_corrupt_json_to_timestamped_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "pixiv_state.json"
            state_path.write_text("{broken", encoding="utf-8")

            store = JsonStateStore(state_path, max_notified_ids=2)

            user = store.ensure_user("100")
            self.assertEqual(user["notified_ids"], [])
            backups = sorted(Path(tmp_dir).glob("pixiv_state.json.broken.*"))
            self.assertEqual(len(backups), 1)
