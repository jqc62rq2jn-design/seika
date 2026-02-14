from __future__ import annotations

import unittest
from unittest.mock import patch

from seika_restart_scheduler import normalize_service_name, schedule_service_restart


class _FakeProcess:
    def __init__(self, *, returncode: int, stdout: bytes = b"", stderr: bytes = b"") -> None:
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout, self._stderr


class SeikaRestartSchedulerTests(unittest.IsolatedAsyncioTestCase):
    def test_normalize_service_name_defaults_to_seika(self) -> None:
        self.assertEqual(normalize_service_name(""), "seika")

    def test_normalize_service_name_rejects_invalid_name(self) -> None:
        with self.assertRaises(ValueError):
            normalize_service_name("seika; reboot")

    async def test_schedule_service_restart_success(self) -> None:
        async def _fake_create_subprocess_exec(*_args, **_kwargs):
            return _FakeProcess(returncode=0, stdout=b"ok")

        with patch(
            "seika_restart_scheduler.asyncio.create_subprocess_exec",
            side_effect=_fake_create_subprocess_exec,
        ):
            ok, detail = await schedule_service_restart(
                service_name="seika",
                delay_seconds=3,
            )

        self.assertTrue(ok)
        self.assertTrue(detail.startswith("seika-self-restart-"))

    async def test_schedule_service_restart_failure_returns_detail(self) -> None:
        async def _fake_create_subprocess_exec(*_args, **_kwargs):
            return _FakeProcess(returncode=1, stderr=b"permission denied")

        with patch(
            "seika_restart_scheduler.asyncio.create_subprocess_exec",
            side_effect=_fake_create_subprocess_exec,
        ):
            ok, detail = await schedule_service_restart(
                service_name="seika",
                delay_seconds=3,
            )

        self.assertFalse(ok)
        self.assertIn("permission denied", detail)


if __name__ == "__main__":
    unittest.main()
