from __future__ import annotations

import importlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import seika


class SeikaCompositionTests(unittest.IsolatedAsyncioTestCase):
    def test_importing_entrypoint_does_not_load_runtime(self) -> None:
        sys.modules.pop("seika_runtime", None)

        importlib.reload(seika)

        self.assertNotIn("seika_runtime", sys.modules)

    async def test_create_app_wires_explicit_runtime_handles(self) -> None:
        runtime = SimpleNamespace(
            main=AsyncMock(),
            on_ready=AsyncMock(),
            on_message=AsyncMock(),
            shutdown=AsyncMock(),
            _codex_worker_loop=AsyncMock(),
            _is_operator=Mock(return_value=True),
        )

        app = seika.create_app(runtime_loader=lambda: runtime)

        await app.run()
        await app.on_ready()
        await app.on_message(SimpleNamespace())
        await app.shutdown()
        await app.worker_loop()
        self.assertTrue(app.is_operator(123))
        runtime.main.assert_awaited_once_with()
        runtime.on_ready.assert_awaited_once_with()
        runtime.on_message.assert_awaited_once()
        runtime.shutdown.assert_awaited_once_with()
        runtime._codex_worker_loop.assert_awaited_once_with()
        runtime._is_operator.assert_called_once_with(123)

    async def test_main_uses_injected_application_without_loading_runtime(self) -> None:
        run = AsyncMock()
        app = seika.SeikaApplication(
            run=run,
            on_ready=AsyncMock(),
            on_message=AsyncMock(),
            shutdown=AsyncMock(),
            worker_loop=AsyncMock(),
            is_operator=Mock(return_value=False),
        )

        await seika.main(app)

        run.assert_awaited_once_with()


if __name__ == "__main__":
    unittest.main()
