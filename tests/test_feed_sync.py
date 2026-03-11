from __future__ import annotations

import unittest

from feed_sync import split_startup_sync_items


class FeedSyncTests(unittest.TestCase):
    def test_split_startup_sync_items_keeps_newer_items_pending(self) -> None:
        known_items, pending_items = split_startup_sync_items(
            ["new", "current", "old"],
            latest_seen_id="current",
            id_getter=lambda item: item,
        )

        self.assertEqual(known_items, ["current", "old"])
        self.assertEqual(pending_items, ["new"])

    def test_split_startup_sync_items_returns_all_pending_when_latest_seen_missing(self) -> None:
        known_items, pending_items = split_startup_sync_items(
            ["new", "old"],
            latest_seen_id="not-found",
            id_getter=lambda item: item,
        )

        self.assertEqual(known_items, [])
        self.assertEqual(pending_items, ["new", "old"])
