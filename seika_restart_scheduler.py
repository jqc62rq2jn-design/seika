from __future__ import annotations

import asyncio
import re
from uuid import uuid4


_VALID_SERVICE_NAME = re.compile(r"^[A-Za-z0-9_.@-]+$")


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
    normalized_service = normalize_service_name(service_name)
    safe_delay = max(1, int(delay_seconds))
    unit_name = f"seika-self-restart-{uuid4().hex[:8]}"
    command = [
        "sudo",
        "systemd-run",
        "--unit",
        unit_name,
        "--on-active",
        f"{safe_delay}s",
        "--property",
        "Type=oneshot",
        "/bin/systemctl",
        "restart",
        normalized_service,
    ]
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    if process.returncode == 0:
        return True, unit_name

    detail = (stderr or stdout).decode("utf-8", errors="replace").strip()
    if not detail:
        detail = f"systemd-run failed with code={process.returncode}"
    return False, detail
