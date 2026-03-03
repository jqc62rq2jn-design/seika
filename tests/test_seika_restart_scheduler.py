from __future__ import annotations

import asyncio
import signal
import unittest
from unittest.mock import patch

from seika_restart_scheduler import normalize_service_name, schedule_service_restart


class SeikaRestartSchedulerTests(unittest.IsolatedAsyncioTestCase):
    def test_normalize_service_name_defaults_to_seika(self) -> None:
        self.assertEqual(normalize_service_name(""), "seika")

    def test_normalize_service_name_rejects_invalid_name(self) -> None:
        with self.assertRaises(ValueError):
            normalize_service_name("seika; reboot")

    async def test_schedule_service_restart_success(self) -> None:
        real_sleep = asyncio.sleep

        async def _immediate_sleep(_seconds: int) -> None:
            return

        with (
            patch("seika_restart_scheduler.asyncio.sleep", new=_immediate_sleep),
            patch("seika_restart_scheduler.signal.raise_signal") as raise_signal,
        ):
            ok, detail = await schedule_service_restart(
                service_name="seika",
                delay_seconds=3,
            )
            await real_sleep(0)

        self.assertTrue(ok)
        self.assertTrue(detail.startswith("seika-self-restart-"))
        raise_signal.assert_called_once_with(signal.SIGTERM)

    async def test_schedule_service_restart_failure_returns_detail(self) -> None:
        with patch(
            "seika_restart_scheduler.asyncio.create_task",
            side_effect=RuntimeError("cannot schedule restart"),
        ):
            ok, detail = await schedule_service_restart(
                service_name="seika",
                delay_seconds=3,
            )

        self.assertFalse(ok)
        self.assertIn("cannot schedule restart", detail)


if __name__ == "__main__":
    unittest.main()
