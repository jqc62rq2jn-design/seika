from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from apple_newsroom_feed_lock import (
    AppleNewsroomFeedLockError,
    AppleNewsroomFeedMonitorLock,
)


class AppleNewsroomFeedMonitorLockTests(unittest.TestCase):
    def test_lock_prevents_second_acquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".apple_newsroom_feed.lock"
            lock1 = AppleNewsroomFeedMonitorLock(lock_path)
            lock2 = AppleNewsroomFeedMonitorLock(lock_path)

            lock1.acquire()
            self.addCleanup(lock1.release)
            with self.assertRaises(AppleNewsroomFeedLockError):
                lock2.acquire()

    def test_release_allows_reacquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".apple_newsroom_feed.lock"
            lock1 = AppleNewsroomFeedMonitorLock(lock_path)
            lock2 = AppleNewsroomFeedMonitorLock(lock_path)

            lock1.acquire()
            lock1.release()
            lock2.acquire()
            lock2.release()
