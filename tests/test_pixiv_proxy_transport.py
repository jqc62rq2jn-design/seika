from __future__ import annotations

import io
import socket
import ssl
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

from http_response_limits import DEFAULT_RESPONSE_LIMIT_BYTES, ResponseTooLargeError
from pixiv_proxy_transport import fetch_pixiv_proxy_payload
from safe_http import UnsafeHTTPURL


PROFILE = "https://www.pixiv.net/ajax/user/78540695/profile/all"
ARTWORK = "https://www.pixiv.net/ajax/illust/12345"
PROXY = "http://proxy.example:8080"


class _Response(io.BytesIO):
    def __init__(self, payload=b'{"error":false,"body":{}}', *, status=200, headers=None):
        super().__init__(payload)
        self.status = status
        self.reason = "fixture"
        self.headers = headers or {}


class PixivProxyTransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = Mock()
        self.response = _Response()
        self.connection.getresponse.return_value = self.response
        self.constructor_patch = patch(
            "pixiv_proxy_transport.http.client.HTTPSConnection", return_value=self.connection
        )
        self.constructor = self.constructor_patch.start()
        self.addCleanup(self.constructor_patch.stop)
        self.proxy_patch = patch("pixiv_proxy_transport.getproxies", return_value={"https": PROXY})
        self.proxies = self.proxy_patch.start()
        self.addCleanup(self.proxy_patch.stop)

    def fetch(self, request=None, **kwargs):
        return fetch_pixiv_proxy_payload(
            request if request is not None else Request(PROFILE),
            timeout=kwargs.get("timeout", 15),
            allowed_user_ids=kwargs.get("allowed_user_ids", {"78540695"}),
        )

    def test_exact_configured_profile_uses_existing_proxy_with_validated_tls(self):
        request = Request(PROFILE, headers={
            "User-Agent": "unchanged-client", "Accept": "application/json",
            "Accept-Language": "ja,en-US;q=0.7,en;q=0.3",
            "Referer": "https://www.pixiv.net/users/78540695/illustrations",
        })
        with patch("socket.getaddrinfo", side_effect=AssertionError("no local DNS preflight")):
            self.assertEqual(self.fetch(request), b'{"error":false,"body":{}}')
        args, kwargs = self.constructor.call_args
        self.assertEqual(args, ("proxy.example",))
        self.assertEqual(kwargs["port"], 8080)
        self.assertEqual(kwargs["timeout"], 15)
        self.assertTrue(kwargs["context"].check_hostname)
        self.assertEqual(kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
        self.connection.set_tunnel.assert_called_once_with("www.pixiv.net", port=443)
        self.connection.request.assert_called_once_with(
            "GET", "/ajax/user/78540695/profile/all", headers=dict(request.header_items())
        )
        self.assertTrue(self.response.closed)
        self.connection.close.assert_called_once()

    def test_exact_artwork_with_explicit_default_port(self):
        self.fetch(Request(ARTWORK.replace(".net/", ".net:443/")))
        self.connection.request.assert_called_once_with("GET", "/ajax/illust/12345", headers={})

    def test_no_proxy_cannot_cause_direct_fallback(self):
        self.proxies.return_value = {"https": PROXY, "no": "*"}
        self.fetch()
        self.connection.set_tunnel.assert_called_once_with("www.pixiv.net", port=443)
        self.assertEqual(self.constructor.call_args.args, ("proxy.example",))

    def test_rejects_noncanonical_or_out_of_scope_urls_before_connecting(self):
        urls = [
            "http://www.pixiv.net/ajax/illust/1", "https://pixiv.net/ajax/illust/1",
            "https://www.pixiv.net.evil.example/ajax/illust/1",
            "https://www.pixiv.net./ajax/illust/1", "https://www.pixiv.net:444/ajax/illust/1",
            "https://user@www.pixiv.net/ajax/illust/1", "https://www.pixiv.net@evil.example/ajax/illust/1",
            "https://127.0.0.1/ajax/illust/1", "https://10.0.0.1/ajax/illust/1",
            "https://[::1]/ajax/illust/1", "https://www.pixiv.net/admin",
            ARTWORK + "?x=1", ARTWORK + "?", ARTWORK + "#x",
            ARTWORK + "/", ARTWORK + "/../1", ARTWORK.replace("12345", "%31"),
            ARTWORK.replace("12345", "１２３"), ARTWORK.replace("12345", "0"),
            ARTWORK.replace("12345", "-1"), "https://www.pixiv.net/ajax/user/1/profile/all",
        ]
        for url in urls:
            with self.subTest(url=url), self.assertRaises(UnsafeHTTPURL):
                self.fetch(Request(url))
        self.constructor.assert_not_called()

    def test_rejects_methods_and_request_body(self):
        for method in ("POST", "HEAD", "PUT", "DELETE", "CONNECT"):
            with self.subTest(method=method), self.assertRaises(UnsafeHTTPURL):
                self.fetch(Request(PROFILE, method=method))
        with self.assertRaises(UnsafeHTTPURL):
            self.fetch(Request(PROFILE, data=b"body", method="GET"))
        self.constructor.assert_not_called()

    def test_rejects_credentials_cookie_host_and_extra_headers(self):
        for header in ("Authorization", "Proxy-Authorization", "Cookie", "Host", "X-Secret"):
            for unredirected in (False, True):
                req = Request(PROFILE)
                (req.add_unredirected_header if unredirected else req.add_header)(header, "fixture")
                with self.subTest(header=header, unredirected=unredirected), self.assertRaises(UnsafeHTTPURL):
                    self.fetch(req)
        self.constructor.assert_not_called()

    def test_rejects_header_injection_and_wrong_referer(self):
        for headers in ({"User-Agent": "client\r\nCookie: fixture"},
                        {"Referer": "https://evil.example/"},
                        {"Referer": "https://www.pixiv.net/users/1/illustrations"}):
            with self.subTest(headers=headers), self.assertRaises(UnsafeHTTPURL):
                self.fetch(Request(PROFILE, headers=headers))
        self.constructor.assert_not_called()

    def test_requires_existing_supported_credential_free_proxy(self):
        proxies = ({}, {"http": PROXY}, {"https": "socks5h://proxy.example:8080"},
                   {"https": "https://proxy.example:8080"}, {"https": "http://user:secret@proxy.example"},
                   {"https": "http://proxy.example/path"}, {"https": "http://proxy.example?query"},
                   {"https": "http://proxy.example#fragment"}, {"https": "http://proxy.example:bad"},
                   {"https": "http://proxy.example:0"}, {"https": "http://proxy.example\n"})
        for proxy in proxies:
            self.proxies.return_value = proxy
            with self.subTest(proxy=proxy), self.assertRaises(UnsafeHTTPURL):
                self.fetch()
        self.constructor.assert_not_called()

    def test_rejects_invalid_timeout_before_connection(self):
        for timeout in (0, -1, float("nan"), float("inf")):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.fetch(timeout=timeout)
        self.constructor.assert_not_called()

    def test_all_redirects_stop_without_second_request(self):
        for status in (300, 301, 302, 303, 304, 307, 308):
            response = _Response(status=status, headers={"Location": "https://127.0.0.1/private"})
            self.connection.getresponse.return_value = response
            self.connection.reset_mock()
            with self.subTest(status=status), self.assertRaisesRegex(UnsafeHTTPURL, "redirects"):
                self.fetch()
            self.connection.request.assert_called_once()
            self.connection.close.assert_called_once()
            self.assertTrue(response.closed)

    def test_upstream_denial_is_reported_without_retry_or_fallback(self):
        self.connection.getresponse.return_value = _Response(status=403)
        with self.assertRaises(HTTPError) as caught:
            self.fetch()
        self.assertEqual(caught.exception.code, 403)
        self.connection.request.assert_called_once()
        self.connection.close.assert_called_once()

    def test_response_size_limit_still_applies_and_closes(self):
        for response in (_Response(headers={"Content-Length": str(DEFAULT_RESPONSE_LIMIT_BYTES + 1)}),
                         _Response(b"x" * (DEFAULT_RESPONSE_LIMIT_BYTES + 1))):
            self.connection.getresponse.return_value = response
            with self.assertRaises(ResponseTooLargeError):
                self.fetch()
            self.assertTrue(response.closed)

    def test_network_error_always_closes_connection_without_fallback(self):
        self.connection.request.side_effect = socket.timeout("fixture timeout")
        with self.assertRaisesRegex(URLError, "TimeoutError"):
            self.fetch()
        self.connection.close.assert_called_once()
        self.connection.getresponse.assert_not_called()


if __name__ == "__main__":
    unittest.main()
