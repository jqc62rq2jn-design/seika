from __future__ import annotations

import unittest
from types import SimpleNamespace

from pixiv_feed_service import PixivFeedService


class PixivFeedServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_last_status_error_includes_degraded_targets_summary(self) -> None:
        service = PixivFeedService(discord_client=SimpleNamespace(), enabled=True)
        service.monitor = SimpleNamespace(
            degraded_targets_summary=lambda: (
                "degraded_targets=1 [200(consecutive=1, last_error=RuntimeError: boom)]"
            )
        )

        self.assertEqual(
            service.last_status_error(),
            "degraded_targets=1 [200(consecutive=1, last_error=RuntimeError: boom)]",
        )


if __name__ == "__main__":
    unittest.main()
