from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from x_feed_lock import XFeedLockError, XFeedMonitorLock


class XFeedMonitorLockTests(unittest.TestCase):
    def test_lock_prevents_second_acquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".x_feed.lock"
            lock1 = XFeedMonitorLock(lock_path)
            lock2 = XFeedMonitorLock(lock_path)

            lock1.acquire()
            self.addCleanup(lock1.release)
            with self.assertRaises(XFeedLockError):
                lock2.acquire()

    def test_lock_error_omits_non_pid_holder_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".x_feed.lock"
            lock1 = XFeedMonitorLock(lock_path)
            lock2 = XFeedMonitorLock(lock_path)

            lock1.acquire()
            self.addCleanup(lock1.release)
            lock_path.write_text("secret-token-value\n" + ("x" * 1000), encoding="utf-8")
            with self.assertRaises(XFeedLockError) as raised:
                lock2.acquire()

        message = str(raised.exception)
        self.assertIn("holder omitted", message)
        self.assertNotIn("secret-token-value", message)

    def test_release_allows_reacquire(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".x_feed.lock"
            lock1 = XFeedMonitorLock(lock_path)
            lock2 = XFeedMonitorLock(lock_path)

            lock1.acquire()
            lock1.release()
            lock2.acquire()
            lock2.release()
