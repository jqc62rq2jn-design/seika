from __future__ import annotations

import unittest
from types import SimpleNamespace

from seika_leader_controller import SeikaLeaderController


class SeikaLeaderControllerTests(unittest.IsolatedAsyncioTestCase):
    async def test_promote_if_possible_promotes_once(self) -> None:
        calls: list[str] = []
        lock = SimpleNamespace(
            acquire=lambda: True,
            release=lambda: calls.append("release"),
        )

        async def on_promoted() -> None:
            calls.append("promoted")

        controller = SeikaLeaderController(lock=lock, on_promoted=on_promoted)
        promoted = await controller.promote_if_possible()
        self.assertTrue(promoted)
        self.assertTrue(controller.is_leader)
        self.assertEqual(calls, ["promoted"])

        promoted_again = await controller.promote_if_possible()
        self.assertFalse(promoted_again)
        self.assertEqual(calls, ["promoted"])

        controller.release()
        self.assertEqual(calls, ["promoted", "release"])
        self.assertFalse(controller.is_leader)

    async def test_promote_if_possible_returns_false_when_lock_busy(self) -> None:
        lock = SimpleNamespace(acquire=lambda: False, release=lambda: None)

        async def on_promoted() -> None:
            raise AssertionError("must not be called")

        controller = SeikaLeaderController(lock=lock, on_promoted=on_promoted)
        promoted = await controller.promote_if_possible()
        self.assertFalse(promoted)
        self.assertFalse(controller.is_leader)

