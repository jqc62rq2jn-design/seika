from __future__ import annotations

import asyncio
import importlib
from dataclasses import dataclass
from types import ModuleType
from typing import Any, Awaitable, Callable


AsyncNoArg = Callable[[], Awaitable[None]]


@dataclass(frozen=True)
class SeikaApplication:
    """Explicit handles for the composed Seika runtime."""

    run: AsyncNoArg
    on_ready: AsyncNoArg
    on_message: Callable[[Any], Awaitable[None]]
    shutdown: AsyncNoArg
    worker_loop: AsyncNoArg
    is_operator: Callable[[int], bool]


def _load_runtime() -> ModuleType:
    return importlib.import_module("seika_runtime")


def create_app(*, runtime_loader: Callable[[], ModuleType] = _load_runtime) -> SeikaApplication:
    """Compose the runtime lazily so importing this entrypoint has no side effects."""

    runtime = runtime_loader()
    return SeikaApplication(
        run=runtime.main,
        on_ready=runtime.on_ready,
        on_message=runtime.on_message,
        shutdown=runtime.shutdown,
        worker_loop=runtime._codex_worker_loop,
        is_operator=runtime._is_operator,
    )


async def main(app: SeikaApplication | None = None) -> None:
    await (app or create_app()).run()


if __name__ == "__main__":
    asyncio.run(main())
