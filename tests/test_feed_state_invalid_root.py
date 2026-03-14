from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from apple_newsroom_feed import JsonStateStore as AppleNewsroomStateStore
from cover_feed import JsonStateStore as CoverStateStore
from coveredge_feed import JsonStateStore as CoveredgeStateStore
from openai_release_feed import JsonStateStore as OpenAIReleaseStateStore
from pixiv_feed import JsonStateStore as PixivStateStore
from white_house_feed import JsonStateStore as WhiteHouseStateStore
from x_feed_state import JsonStateStore as XFeedStateStore
from youtube_feed import JsonStateStore as YouTubeStateStore


class FeedStateInvalidRootTests(unittest.TestCase):
    def test_invalid_root_is_backed_up_for_all_feed_state_stores(self) -> None:
        cases = (
            ("x_feed_state.json", lambda path: XFeedStateStore(path, max_notified_ids=2)),
            ("pixiv_state.json", lambda path: PixivStateStore(path, max_notified_ids=2)),
            ("youtube_state.json", lambda path: YouTubeStateStore(path, max_notified_ids=2)),
            ("cover_feed_state.json", lambda path: CoverStateStore(path, max_notified_ids=2)),
            ("coveredge_feed_state.json", lambda path: CoveredgeStateStore(path, max_notified_ids=2)),
            ("apple_newsroom_state.json", lambda path: AppleNewsroomStateStore(path, max_notified_ids=2)),
            ("white_house_state.json", lambda path: WhiteHouseStateStore(path, max_notified_ids=2)),
            ("openai_release_state.json", lambda path: OpenAIReleaseStateStore(path, max_notified_ids=2)),
        )

        for filename, factory in cases:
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


if __name__ == "__main__":
    unittest.main()
