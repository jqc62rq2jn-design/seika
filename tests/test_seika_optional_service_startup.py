from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from seika_optional_service_startup import start_optional_service


class SeikaOptionalServiceStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_optional_service_skips_when_paused(self) -> None:
        logger = SimpleNamespace(info=Mock(), exception=Mock())
        service = SimpleNamespace(started=False, start=AsyncMock())

        await start_optional_service(
            feature_name="pixiv_feed",
            paused=True,
            pause_reason="paused",
            service=service,
            logger=logger,
        )

        service.start.assert_not_awaited()
        logger.info.assert_called_once()
        logger.exception.assert_not_called()

    async def test_start_optional_service_continues_when_start_fails(self) -> None:
        logger = SimpleNamespace(info=Mock(), exception=Mock())
        service = SimpleNamespace(
            started=False,
            start=AsyncMock(side_effect=RuntimeError("boom")),
        )

        await start_optional_service(
            feature_name="openai_release_feed",
            paused=False,
            pause_reason="paused",
            service=service,
            logger=logger,
        )

        service.start.assert_awaited_once()
        logger.exception.assert_called_once()

    async def test_start_optional_service_is_noop_when_already_started(self) -> None:
        logger = SimpleNamespace(info=Mock(), exception=Mock())
        service = SimpleNamespace(started=True, start=AsyncMock())

        await start_optional_service(
            feature_name="youtube_feed",
            paused=False,
            pause_reason="paused",
            service=service,
            logger=logger,
        )

        service.start.assert_not_awaited()
        logger.info.assert_not_called()
        logger.exception.assert_not_called()
