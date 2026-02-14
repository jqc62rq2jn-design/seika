from __future__ import annotations

import unittest

from codex_typing import maybe_typing


class _TypingContext:
    def __init__(self) -> None:
        self.entered = False
        self.exited = False

    async def __aenter__(self) -> "_TypingContext":
        self.entered = True
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self.exited = True


class _MessageableWithTyping:
    def __init__(self) -> None:
        self.context = _TypingContext()

    def typing(self) -> _TypingContext:
        return self.context


class _MessageableWithBrokenTyping:
    def typing(self) -> _TypingContext:
        raise RuntimeError("typing unavailable")


class CodexTypingTests(unittest.IsolatedAsyncioTestCase):
    async def test_maybe_typing_uses_typing_context(self) -> None:
        messageable = _MessageableWithTyping()
        executed = False

        async with maybe_typing(messageable):
            executed = True
            self.assertTrue(messageable.context.entered)

        self.assertTrue(executed)
        self.assertTrue(messageable.context.exited)

    async def test_maybe_typing_falls_back_when_typing_missing(self) -> None:
        messageable = object()
        executed = False

        async with maybe_typing(messageable):
            executed = True

        self.assertTrue(executed)

    async def test_maybe_typing_falls_back_when_typing_raises(self) -> None:
        messageable = _MessageableWithBrokenTyping()
        executed = False

        async with maybe_typing(messageable):
            executed = True

        self.assertTrue(executed)
