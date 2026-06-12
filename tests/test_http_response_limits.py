from __future__ import annotations

import unittest

from http_response_limits import (
    ResponseTooLargeError,
    read_limited_json_response,
    read_limited_response,
)


class _FakeResponse:
    def __init__(self, *, body: bytes, content_length: int | None = None) -> None:
        self._body = body
        self._content_length = content_length
        self.headers = self
        self.read_called = False
        self.read_size: int | None = None

    def get(self, name: str, default: object = None) -> object:
        if name.lower() == "content-length" and self._content_length is not None:
            return str(self._content_length)
        return default

    def read(self, size: int = -1) -> bytes:
        self.read_called = True
        self.read_size = size
        return self._body


class HttpResponseLimitsTests(unittest.TestCase):
    def test_declared_oversized_response_is_rejected_before_read(self) -> None:
        response = _FakeResponse(body=b"ok", content_length=11)

        with self.assertRaises(ResponseTooLargeError):
            read_limited_response(response, max_bytes=10, label="test")

        self.assertFalse(response.read_called)

    def test_oversized_response_without_content_length_is_rejected_after_bounded_read(self) -> None:
        response = _FakeResponse(body=b"x" * 11)

        with self.assertRaises(ResponseTooLargeError):
            read_limited_response(response, max_bytes=10, label="test")

        self.assertTrue(response.read_called)
        self.assertEqual(response.read_size, 11)

    def test_json_response_uses_limited_body_reader(self) -> None:
        response = _FakeResponse(body=b'{"ok": true}')

        payload = read_limited_json_response(response, max_bytes=128, label="json")

        self.assertEqual(payload, {"ok": True})
        self.assertEqual(response.read_size, 129)


if __name__ == "__main__":
    unittest.main()
