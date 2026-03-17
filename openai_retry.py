from __future__ import annotations

import asyncio
import logging
from typing import Any


def classify_openai_error(exc: Exception) -> str:
    if isinstance(exc, asyncio.TimeoutError):
        return "timeout"

    status_code = getattr(exc, "status_code", None)
    if status_code == 429:
        return "rate_limited"

    class_name = exc.__class__.__name__.lower()
    message = str(exc).lower()

    if "ratelimit" in class_name or "rate_limit" in class_name:
        return "rate_limited"
    if "rate limit" in message or "too many requests" in message:
        return "rate_limited"

    if "timeout" in class_name:
        return "timeout"
    if "timed out" in message or "timeout" in message:
        return "timeout"

    return "other"


def _retry_delay_seconds(
    *,
    category: str,
    attempt: int,
    base_backoff_seconds: float,
    max_backoff_seconds: float,
    rate_limit_wait_seconds: float,
) -> float:
    if category == "rate_limited":
        return max(0.0, rate_limit_wait_seconds)

    exp_delay = base_backoff_seconds * (2 ** max(0, attempt - 1))
    return max(0.0, min(max_backoff_seconds, exp_delay))


async def create_chat_completion_with_retry(
    *,
    openai_client: Any,
    model: str,
    messages: list[dict[str, Any]],
    temperature: float,
    max_completion_tokens: int,
    timeout_seconds: float,
    retry_count: int,
    backoff_base_seconds: float,
    backoff_max_seconds: float,
    rate_limit_wait_seconds: float,
    feature_name: str,
    channel_id: int,
    logger: logging.Logger | None = None,
) -> Any:
    active_logger = logger or logging.getLogger(__name__)
    attempts = max(1, retry_count)

    for attempt in range(1, attempts + 1):
        try:
            request_coro = openai_client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_completion_tokens=max_completion_tokens,
            )
            if timeout_seconds > 0:
                return await asyncio.wait_for(request_coro, timeout=timeout_seconds)
            return await request_coro
        except Exception as exc:
            category = classify_openai_error(exc)
            active_logger.warning(
                "[%s] openai call failed channel=%s attempt=%s/%s category=%s error=%s",
                feature_name,
                channel_id,
                attempt,
                attempts,
                category,
                exc,
            )
            if attempt >= attempts:
                raise

            wait_seconds = _retry_delay_seconds(
                category=category,
                attempt=attempt,
                base_backoff_seconds=backoff_base_seconds,
                max_backoff_seconds=backoff_max_seconds,
                rate_limit_wait_seconds=rate_limit_wait_seconds,
            )
            if wait_seconds > 0:
                await asyncio.sleep(wait_seconds)
