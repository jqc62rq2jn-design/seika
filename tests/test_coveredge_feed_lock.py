from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from coveredge_feed_lock import CoveredgeFeedLockError, CoveredgeFeedMonitorLock


class CoveredgeFeedMonitorLockTests(unittest.TestCase):
    def test_lock_prevents_second_acquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".coveredge_feed.lock"
            lock1 = CoveredgeFeedMonitorLock(lock_path)
            lock2 = CoveredgeFeedMonitorLock(lock_path)

            lock1.acquire()
            self.addCleanup(lock1.release)
            with self.assertRaises(CoveredgeFeedLockError):
                lock2.acquire()

    def test_release_allows_reacquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".coveredge_feed.lock"
            lock1 = CoveredgeFeedMonitorLock(lock_path)
            lock2 = CoveredgeFeedMonitorLock(lock_path)

            lock1.acquire()
            lock1.release()
            lock2.acquire()
            lock2.release()


if __name__ == "__main__":
    unittest.main()
