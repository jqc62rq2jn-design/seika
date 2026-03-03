from __future__ import annotations

import asyncio
import re
import signal
from uuid import uuid4


_VALID_SERVICE_NAME = re.compile(r"^[A-Za-z0-9_.@-]+$")
_PENDING_RESTART_TASKS: set[asyncio.Task[None]] = set()


def normalize_service_name(raw_service_name: str) -> str:
    service_name = (raw_service_name or "").strip()
    if not service_name:
        return "seika"
    if not _VALID_SERVICE_NAME.fullmatch(service_name):
        raise ValueError(f"invalid service name: {raw_service_name!r}")
    return service_name


async def schedule_service_restart(
    *,
    service_name: str,
    delay_seconds: int,
) -> tuple[bool, str]:
    normalize_service_name(service_name)
    safe_delay = max(1, int(delay_seconds))
    token = f"seika-self-restart-{uuid4().hex[:8]}"

    async def _restart_later() -> None:
        await asyncio.sleep(safe_delay)
        # systemd の Restart=always で復帰させる前提で、自身へ SIGTERM を送る。
        signal.raise_signal(signal.SIGTERM)

    restart_coro = _restart_later()
    try:
        task = asyncio.create_task(restart_coro, name=token)
    except Exception as exc:
        restart_coro.close()
        return False, str(exc) or f"restart scheduling failed: {type(exc).__name__}"

    _PENDING_RESTART_TASKS.add(task)
    task.add_done_callback(_PENDING_RESTART_TASKS.discard)
    return True, token
