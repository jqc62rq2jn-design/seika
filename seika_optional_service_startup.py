from __future__ import annotations

from typing import Any


async def start_optional_service(
    *,
    feature_name: str,
    paused: bool,
    pause_reason: str,
    service: Any,
    logger: Any,
) -> None:
    if paused:
        logger.info("[%s] startup skipped because %s", feature_name, pause_reason)
        return
    if getattr(service, "started", False):
        return
    try:
        await service.start()
    except (Exception, SystemExit):
        logger.exception(
            "[boot] %s startup failed; continuing without %s",
            feature_name,
            feature_name,
        )
