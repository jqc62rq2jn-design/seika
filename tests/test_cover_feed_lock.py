from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cover_feed_lock import CoverFeedLockError, CoverFeedMonitorLock


class CoverFeedMonitorLockTests(unittest.TestCase):
    def test_lock_prevents_second_acquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".cover_feed.lock"
            lock1 = CoverFeedMonitorLock(lock_path)
            lock2 = CoverFeedMonitorLock(lock_path)

            lock1.acquire()
            self.addCleanup(lock1.release)
            with self.assertRaises(CoverFeedLockError):
                lock2.acquire()

    def test_release_allows_reacquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".cover_feed.lock"
            lock1 = CoverFeedMonitorLock(lock_path)
            lock2 = CoverFeedMonitorLock(lock_path)

            lock1.acquire()
            lock1.release()
            lock2.acquire()
            lock2.release()
