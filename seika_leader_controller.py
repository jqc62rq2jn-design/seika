from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from seika_leader_lock import SeikaLeaderLock


class SeikaLeaderController:
    def __init__(
        self,
        *,
        lock: SeikaLeaderLock,
        on_promoted: Callable[[], Awaitable[None]],
    ) -> None:
        self._lock = lock
        self._on_promoted = on_promoted
        self._is_leader = False
        self._guard = asyncio.Lock()

    @property
    def is_leader(self) -> bool:
        return self._is_leader

    def set_initial_state(self, is_leader: bool) -> None:
        self._is_leader = is_leader

    async def promote_if_possible(self) -> bool:
        if self._is_leader:
            return False
        async with self._guard:
            if self._is_leader:
                return False
            acquired = self._lock.acquire()
            if not acquired:
                return False
            self._is_leader = True
        await self._on_promoted()
        return True

    def release(self) -> None:
        if not self._is_leader:
            return
        self._lock.release()
        self._is_leader = False

