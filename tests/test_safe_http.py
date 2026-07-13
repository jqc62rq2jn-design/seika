from __future__ import annotations

import ast
import socket
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request

from safe_http import (
    UnsafeHTTPURL,
    exact_host_allowlist,
    safe_urlopen,
    validate_outbound_https_url,
)


def _resolver_for(addresses_by_host: dict[str, tuple[str, ...]]):
    def _resolve(host: str, port: int, *, type: int):
        del port, type
        return [
            (
                socket.AF_INET6 if ":" in address else socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (address, 443),
            )
            for address in addresses_by_host.get(host, ())
        ]

    return _resolve


_PUBLIC_RESOLVER = _resolver_for(
    {
        "feed.example": ("93.184.216.34",),
        "cdn.example": ("8.8.8.8",),
    }
)


class _FakeResponse:
    def __init__(self, url: str) -> None:
        self.url = url
        self.closed = False

    def geturl(self) -> str:
        return self.url

    def close(self) -> None:
        self.closed = True


def _redirect(source_url: str, location: str, *, status: int = 302) -> HTTPError:
    return HTTPError(
        source_url,
        status,
        "redirect",
        {"Location": location},
        None,
    )


class OutboundURLValidationTests(unittest.TestCase):
    def test_builds_an_exact_canonical_allowlist_for_configured_urls(self) -> None:
        self.assertEqual(
            exact_host_allowlist("https://Feed.Example/custom/path"),
            frozenset({"feed.example"}),
        )

    def test_accepts_exact_https_host_resolving_only_to_public_addresses(self) -> None:
        host = validate_outbound_https_url(
            "https://feed.example/path?q=1",
            allowed_hosts={"feed.example"},
            resolver=_PUBLIC_RESOLVER,
        )

        self.assertEqual(host, "feed.example")

    def test_rejects_scheme_userinfo_port_and_host_variants(self) -> None:
        cases = (
            "http://feed.example/path",
            "https://user@feed.example/path",
            "https://feed.example:8443/path",
            "https://feed.example./path",
            "https://other.example/path",
        )

        for url in cases:
            with self.subTest(url=url):
                with self.assertRaises(UnsafeHTTPURL):
                    validate_outbound_https_url(
                        url,
                        allowed_hosts={"feed.example"},
                        resolver=_PUBLIC_RESOLVER,
                    )

    def test_rejects_non_public_and_mixed_dns(self) -> None:
        addresses_by_host = {
            "private.example": ("10.0.0.1",),
            "loopback.example": ("127.0.0.1",),
            "linklocal.example": ("169.254.1.1",),
            "multicast.example": ("224.0.0.1",),
            "reserved.example": ("240.0.0.1",),
            "unspecified.example": ("0.0.0.0",),
            "ipv6-loopback.example": ("::1",),
            "ipv6-multicast.example": ("ff02::1",),
            "mixed.example": ("93.184.216.34", "10.0.0.2"),
        }
        resolver = _resolver_for(addresses_by_host)

        for host in addresses_by_host:
            with self.subTest(host=host):
                with self.assertRaisesRegex(UnsafeHTTPURL, "non-public"):
                    validate_outbound_https_url(
                        f"https://{host}/path",
                        allowed_hosts={host},
                        resolver=resolver,
                    )

    def test_rejects_private_ip_literal_even_when_allowlisted(self) -> None:
        with self.assertRaisesRegex(UnsafeHTTPURL, "non-public"):
            validate_outbound_https_url(
                "https://127.0.0.1/path",
                allowed_hosts={"127.0.0.1"},
                resolver=_PUBLIC_RESOLVER,
            )


class SafeUrlOpenTests(unittest.TestCase):
    def test_follows_bounded_same_host_redirect_after_revalidation(self) -> None:
        response = _FakeResponse("https://feed.example/final")
        opener = Mock(
            side_effect=(
                _redirect("https://feed.example/start", "/final"),
                response,
            )
        )

        with patch("safe_http._NO_REDIRECT_OPENER.open", opener):
            result = safe_urlopen(
                Request("https://feed.example/start", headers={"Accept": "text/xml"}),
                timeout=5,
                allowed_hosts={"feed.example"},
                resolver=_PUBLIC_RESOLVER,
            )

        self.assertIs(result, response)
        self.assertEqual(opener.call_count, 2)
        redirected_request = opener.call_args_list[1].args[0]
        self.assertEqual(redirected_request.full_url, "https://feed.example/final")
        self.assertEqual(redirected_request.get_header("Accept"), "text/xml")

    def test_blocks_scheme_downgrade_before_second_request(self) -> None:
        opener = Mock(
            side_effect=_redirect(
                "https://feed.example/start",
                "http://feed.example/final",
            )
        )

        with patch("safe_http._NO_REDIRECT_OPENER.open", opener):
            with self.assertRaisesRegex(UnsafeHTTPURL, "HTTPS"):
                safe_urlopen(
                    "https://feed.example/start",
                    timeout=5,
                    allowed_hosts={"feed.example"},
                    resolver=_PUBLIC_RESOLVER,
                )

        opener.assert_called_once()

    def test_blocks_private_redirect_before_second_request(self) -> None:
        opener = Mock(
            side_effect=_redirect(
                "https://feed.example/start",
                "https://127.0.0.1/admin",
            )
        )

        with patch("safe_http._NO_REDIRECT_OPENER.open", opener):
            with self.assertRaisesRegex(UnsafeHTTPURL, "non-public"):
                safe_urlopen(
                    "https://feed.example/start",
                    timeout=5,
                    allowed_hosts={"feed.example", "127.0.0.1"},
                    allow_cross_host_redirects=True,
                    resolver=_PUBLIC_RESOLVER,
                )

        opener.assert_called_once()

    def test_blocks_cross_host_redirect_even_when_target_is_allowlisted(self) -> None:
        opener = Mock(
            side_effect=_redirect(
                "https://feed.example/start",
                "https://cdn.example/final",
            )
        )

        with patch("safe_http._NO_REDIRECT_OPENER.open", opener):
            with self.assertRaisesRegex(UnsafeHTTPURL, "cross-host"):
                safe_urlopen(
                    "https://feed.example/start",
                    timeout=5,
                    allowed_hosts={"feed.example", "cdn.example"},
                    resolver=_PUBLIC_RESOLVER,
                )

        opener.assert_called_once()

    def test_allows_explicit_cross_host_policy_with_exact_allowlist(self) -> None:
        response = _FakeResponse("https://cdn.example/final")
        opener = Mock(
            side_effect=(
                _redirect(
                    "https://feed.example/start",
                    "https://cdn.example/final",
                ),
                response,
            )
        )

        with patch("safe_http._NO_REDIRECT_OPENER.open", opener):
            result = safe_urlopen(
                "https://feed.example/start",
                timeout=5,
                allowed_hosts={"feed.example", "cdn.example"},
                allow_cross_host_redirects=True,
                resolver=_PUBLIC_RESOLVER,
            )

        self.assertIs(result, response)

    def test_rejects_redirects_over_the_limit(self) -> None:
        opener = Mock(
            side_effect=(
                _redirect("https://feed.example/start", "/one"),
                _redirect("https://feed.example/one", "/two"),
            )
        )

        with patch("safe_http._NO_REDIRECT_OPENER.open", opener):
            with self.assertRaisesRegex(UnsafeHTTPURL, "limit"):
                safe_urlopen(
                    "https://feed.example/start",
                    timeout=5,
                    allowed_hosts={"feed.example"},
                    max_redirects=1,
                    resolver=_PUBLIC_RESOLVER,
                )

        self.assertEqual(opener.call_count, 2)

    def test_rejects_unsafe_final_url_and_closes_response(self) -> None:
        response = _FakeResponse("https://127.0.0.1/final")

        with patch("safe_http._NO_REDIRECT_OPENER.open", return_value=response) as opener:
            with self.assertRaisesRegex(UnsafeHTTPURL, "non-public"):
                safe_urlopen(
                    "https://feed.example/start",
                    timeout=5,
                    allowed_hosts={"feed.example", "127.0.0.1"},
                    allow_cross_host_redirects=True,
                    resolver=_PUBLIC_RESOLVER,
                )

        opener.assert_called_once()
        self.assertTrue(response.closed)

    def test_rejects_private_initial_dns_before_opening_socket(self) -> None:
        resolver = _resolver_for({"feed.example": ("10.0.0.1",)})

        with patch("safe_http._NO_REDIRECT_OPENER.open") as opener:
            with self.assertRaisesRegex(UnsafeHTTPURL, "non-public"):
                safe_urlopen(
                    "https://feed.example/start",
                    timeout=5,
                    allowed_hosts={"feed.example"},
                    resolver=resolver,
                )

        opener.assert_not_called()


class UnsafeClientRegressionTests(unittest.TestCase):
    def test_runtime_modules_do_not_bypass_the_safe_url_client(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        bypasses = []
        for path in repo_root.rglob("*.py"):
            if path.name == "safe_http.py" or "tests" in path.relative_to(repo_root).parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            imports_urlopen = any(
                isinstance(node, ast.ImportFrom)
                and node.module == "urllib.request"
                and any(alias.name == "urlopen" for alias in node.names)
                for node in ast.walk(tree)
            )
            calls_urlopen = any(
                isinstance(node, ast.Call)
                and (
                    isinstance(node.func, ast.Name)
                    and node.func.id == "urlopen"
                    or isinstance(node.func, ast.Attribute)
                    and node.func.attr == "urlopen"
                )
                for node in ast.walk(tree)
            )
            if imports_urlopen or calls_urlopen:
                bypasses.append(str(path.relative_to(repo_root)))

        self.assertEqual(bypasses, [])


if __name__ == "__main__":
    unittest.main()
