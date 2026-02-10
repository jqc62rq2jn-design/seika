from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from openai_retry import create_chat_completion_with_retry


class DummyClient:
    def __init__(self, responses: list[object]) -> None:
        self._responses = responses
        self.calls = 0
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create),
        )

    async def _create(self, **_: object) -> object:
        self.calls += 1
        response = self._responses[self.calls - 1]
        if isinstance(response, Exception):
            raise response
        return response


class RateLimitDummyError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.status_code = 429


class OpenAIRetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_timeout_then_succeeds(self) -> None:
        client = DummyClient([asyncio.TimeoutError(), {"ok": True}])

        result = await create_chat_completion_with_retry(
            openai_client=client,
            model="gpt-4.1-mini",
            messages=[{"role": "user", "content": "hello"}],
            temperature=0.0,
            max_completion_tokens=10,
            timeout_seconds=5.0,
            retry_count=2,
            backoff_base_seconds=0.0,
            backoff_max_seconds=0.0,
            rate_limit_wait_seconds=0.0,
            feature_name="join",
            channel_id=123,
        )

        self.assertEqual(result, {"ok": True})
        self.assertEqual(client.calls, 2)

    async def test_rate_limit_wait_is_used(self) -> None:
        client = DummyClient([RateLimitDummyError("too many requests"), {"ok": True}])
        sleep_mock = AsyncMock()
        with patch("openai_retry.asyncio.sleep", sleep_mock):
            result = await create_chat_completion_with_retry(
                openai_client=client,
                model="gpt-4.1-mini",
                messages=[{"role": "user", "content": "hello"}],
                temperature=0.0,
                max_completion_tokens=10,
                timeout_seconds=5.0,
                retry_count=2,
                backoff_base_seconds=0.0,
                backoff_max_seconds=0.0,
                rate_limit_wait_seconds=7.5,
                feature_name="starter",
                channel_id=456,
            )

        self.assertEqual(result, {"ok": True})
        sleep_mock.assert_awaited_once_with(7.5)

    async def test_raises_after_retry_exhausted(self) -> None:
        client = DummyClient([RuntimeError("boom"), RuntimeError("boom")])

        with self.assertRaises(RuntimeError):
            await create_chat_completion_with_retry(
                openai_client=client,
                model="gpt-4.1-mini",
                messages=[{"role": "user", "content": "hello"}],
                temperature=0.0,
                max_completion_tokens=10,
                timeout_seconds=5.0,
                retry_count=2,
                backoff_base_seconds=0.0,
                backoff_max_seconds=0.0,
                rate_limit_wait_seconds=0.0,
                feature_name="join",
                channel_id=999,
            )

        self.assertEqual(client.calls, 2)
