from __future__ import annotations

import json
from typing import Any


DEFAULT_RESPONSE_LIMIT_BYTES = 8 * 1024 * 1024


class ResponseTooLargeError(RuntimeError):
    pass


def response_content_length(headers: object) -> int:
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return 0
    try:
        return int(getter("Content-Length") or 0)
    except (TypeError, ValueError):
        return 0


def read_limited_response(
    response: object,
    *,
    max_bytes: int = DEFAULT_RESPONSE_LIMIT_BYTES,
    label: str = "response",
) -> bytes:
    if max_bytes < 1:
        raise ValueError("max_bytes must be positive")

    headers = getattr(response, "headers", None)
    if response_content_length(headers) > max_bytes:
        raise ResponseTooLargeError(f"{label} body is too large")

    reader = getattr(response, "read", None)
    if not callable(reader):
        raise RuntimeError(f"{label} body reader is unavailable")
    try:
        payload = reader(max_bytes + 1)
    except TypeError:
        payload = reader()
    if not isinstance(payload, (bytes, bytearray)):
        raise RuntimeError(f"{label} body is not bytes")
    if len(payload) > max_bytes:
        raise ResponseTooLargeError(f"{label} body is too large")
    return bytes(payload)


def read_limited_json_response(
    response: object,
    *,
    max_bytes: int = DEFAULT_RESPONSE_LIMIT_BYTES,
    label: str = "response",
) -> Any:
    body = read_limited_response(response, max_bytes=max_bytes, label=label)
    return json.loads(body.decode("utf-8"))
