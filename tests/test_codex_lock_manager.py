from __future__ import annotations

import unittest

from codex_lock_manager import ThreadScopedLockManager


class ThreadScopedLockManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_try_acquire_allows_different_keys(self) -> None:
        manager = ThreadScopedLockManager()
        lock_a = await manager.try_acquire("channel:1")
        lock_b = await manager.try_acquire("channel:2")
        self.assertIsNotNone(lock_a)
        self.assertIsNotNone(lock_b)
        self.assertEqual(await manager.locked_key_count(), 2)
        await manager.release("channel:1", lock_a)
        await manager.release("channel:2", lock_b)

    async def test_try_acquire_blocks_same_key(self) -> None:
        manager = ThreadScopedLockManager()
        lock = await manager.try_acquire("channel:1")
        self.assertIsNotNone(lock)
        second = await manager.try_acquire("channel:1")
        self.assertIsNone(second)
        self.assertTrue(await manager.is_locked("channel:1"))
        await manager.release("channel:1", lock)
        self.assertFalse(await manager.is_locked("channel:1"))

    async def test_empty_key_is_treated_as_global(self) -> None:
        manager = ThreadScopedLockManager()
        lock = await manager.try_acquire("")
        self.assertIsNotNone(lock)
        second = await manager.try_acquire(" ")
        self.assertIsNone(second)
        await manager.release("", lock)
        self.assertFalse(await manager.is_locked(""))

