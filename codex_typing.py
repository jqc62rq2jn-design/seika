from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator


@asynccontextmanager
async def maybe_typing(messageable: Any) -> AsyncIterator[None]:
    typing_factory = getattr(messageable, "typing", None)
    if not callable(typing_factory):
        yield
        return

    try:
        typing_context = typing_factory()
    except Exception:
        yield
        return

    enter = getattr(typing_context, "__aenter__", None)
    exit_ = getattr(typing_context, "__aexit__", None)
    if not callable(enter) or not callable(exit_):
        yield
        return

    entered = False
    try:
        await enter()
        entered = True
    except Exception:
        yield
        return

    try:
        yield
    finally:
        if entered:
            try:
                await exit_(None, None, None)
            except Exception:
                pass
