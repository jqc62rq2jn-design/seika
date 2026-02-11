from __future__ import annotations

import asyncio


class ThreadScopedLockManager:
    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._guard = asyncio.Lock()

    async def try_acquire(self, key: str) -> asyncio.Lock | None:
        normalized = (key or "").strip()
        if not normalized:
            normalized = "global"
        async with self._guard:
            lock = self._locks.get(normalized)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[normalized] = lock
            if lock.locked():
                return None
            await lock.acquire()
            return lock

    async def release(self, key: str, lock: asyncio.Lock) -> None:
        if lock.locked():
            lock.release()
        normalized = (key or "").strip()
        if not normalized:
            normalized = "global"
        async with self._guard:
            current = self._locks.get(normalized)
            if current is lock and not current.locked():
                self._locks.pop(normalized, None)

    async def is_locked(self, key: str) -> bool:
        normalized = (key or "").strip()
        if not normalized:
            normalized = "global"
        async with self._guard:
            lock = self._locks.get(normalized)
            return bool(lock and lock.locked())

    async def locked_key_count(self) -> int:
        async with self._guard:
            return sum(1 for lock in self._locks.values() if lock.locked())

