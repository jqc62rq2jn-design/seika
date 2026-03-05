from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, TextIO

import fcntl


class OpenAIReleaseFeedLockError(RuntimeError):
    pass


class OpenAIReleaseFeedMonitorLock:
    def __init__(self, lock_path: Path) -> None:
        self.lock_path = lock_path
        self._fh: Optional[TextIO] = None

    def acquire(self) -> None:
        if self._fh is not None:
            return

        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = self.lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            fh.seek(0)
            holder = fh.read().strip()
            fh.close()
            holder_text = f" ({holder})" if holder else ""
            raise OpenAIReleaseFeedLockError(
                f"openai_release_feed is already running; lock={self.lock_path}{holder_text}"
            ) from exc

        fh.seek(0)
        fh.truncate()
        fh.write(f"pid={os.getpid()}\n")
        fh.flush()
        self._fh = fh

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None
