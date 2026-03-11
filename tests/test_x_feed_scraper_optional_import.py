from __future__ import annotations

import builtins
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch


class XFeedScraperOptionalImportTests(unittest.IsolatedAsyncioTestCase):
    async def test_import_without_playwright_defers_failure_until_runtime(self) -> None:
        module_path = Path(__file__).resolve().parent.parent / "x_feed_scraper.py"
        spec = importlib.util.spec_from_file_location(
            "_x_feed_scraper_optional_import_test",
            module_path,
        )
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        original_import = builtins.__import__

        def blocking_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "playwright.async_api":
                raise ModuleNotFoundError("blocked for test")
            return original_import(name, globals, locals, fromlist, level)

        with patch("builtins.__import__", side_effect=blocking_import):
            spec.loader.exec_module(module)

        self.assertFalse(module.PLAYWRIGHT_AVAILABLE)
        manager = module.async_playwright()
        with self.assertRaisesRegex(SystemExit, "playwright が見つかりません"):
            await manager.__aenter__()


if __name__ == "__main__":
    unittest.main()
