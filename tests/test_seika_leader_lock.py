from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from seika_leader_lock import SeikaLeaderLock


class SeikaLeaderLockTests(unittest.TestCase):
    def test_acquire_returns_false_when_other_instance_holds_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".leader.lock"
            leader_a = SeikaLeaderLock(lock_path)
            leader_b = SeikaLeaderLock(lock_path)

            self.assertTrue(leader_a.acquire())
            self.assertFalse(leader_b.acquire())

            leader_a.release()
            self.assertTrue(leader_b.acquire())
            leader_b.release()

    def test_reacquire_same_instance_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            lock_path = Path(tmpdir) / ".leader.lock"
            leader = SeikaLeaderLock(lock_path)

            self.assertTrue(leader.acquire())
            self.assertTrue(leader.acquire())
            leader.release()
