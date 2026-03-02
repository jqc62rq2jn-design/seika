from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from white_house_feed_lock import WhiteHouseFeedLockError, WhiteHouseFeedMonitorLock


class WhiteHouseFeedMonitorLockTests(unittest.TestCase):
    def test_lock_prevents_second_acquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".white_house_feed.lock"
            lock1 = WhiteHouseFeedMonitorLock(lock_path)
            lock2 = WhiteHouseFeedMonitorLock(lock_path)

            lock1.acquire()
            self.addCleanup(lock1.release)
            with self.assertRaises(WhiteHouseFeedLockError):
                lock2.acquire()

    def test_release_allows_reacquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".white_house_feed.lock"
            lock1 = WhiteHouseFeedMonitorLock(lock_path)
            lock2 = WhiteHouseFeedMonitorLock(lock_path)

            lock1.acquire()
            lock1.release()
            lock2.acquire()
            lock2.release()
