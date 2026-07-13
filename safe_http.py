from __future__ import annotations

import ipaddress
import socket
from contextlib import suppress
from typing import Callable, Collection, Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_MAX_REDIRECTS = 3
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})


class UnsafeHTTPURL(URLError):
    """Raised before a GET can reach a URL outside its outbound policy."""


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> None:
        return None


_NO_REDIRECT_OPENER = build_opener(_NoRedirectHandler())


def _normalize_host(host: str) -> str:
    candidate = str(host or "").strip().lower()
    if not candidate or candidate.endswith("."):
        raise UnsafeHTTPURL("outbound URL host is missing or non-canonical")
    try:
        return candidate.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UnsafeHTTPURL("outbound URL host is invalid") from exc


def _normalized_allowlist(allowed_hosts: Collection[str]) -> frozenset[str]:
    normalized = frozenset(_normalize_host(host) for host in allowed_hosts)
    if not normalized:
        raise UnsafeHTTPURL("outbound URL host allowlist is empty")
    return normalized


def exact_host_allowlist(url: str) -> frozenset[str]:
    try:
        parsed = urlsplit(str(url or ""))
    except ValueError as exc:
        raise UnsafeHTTPURL("outbound URL is malformed") from exc
    return frozenset({_normalize_host(parsed.hostname or "")})


def _resolved_ip_addresses(
    host: str,
    *,
    resolver: Callable[..., Iterable[tuple[object, ...]]],
) -> tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, ...]:
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        try:
            answers = resolver(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise UnsafeHTTPURL(f"outbound host DNS resolution failed: {host}") from exc

        addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
        for answer in answers:
            try:
                socket_address = answer[4]
                addresses.append(ipaddress.ip_address(str(socket_address[0])))
            except (IndexError, TypeError, ValueError):
                continue
        if not addresses:
            raise UnsafeHTTPURL(f"outbound host has no usable IP address: {host}")
        return tuple(addresses)
    return (literal,)


def _is_public_unicast(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        address.is_global
        and not address.is_link_local
        and not address.is_loopback
        and not address.is_multicast
        and not address.is_private
        and not address.is_reserved
        and not address.is_unspecified
    )


def validate_outbound_https_url(
    url: str,
    *,
    allowed_hosts: Collection[str],
    resolver: Callable[..., Iterable[tuple[object, ...]]] = socket.getaddrinfo,
) -> str:
    value = str(url or "")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise UnsafeHTTPURL("outbound URL contains a control character")

    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeHTTPURL("outbound URL is malformed") from exc

    if parsed.scheme.lower() != "https":
        raise UnsafeHTTPURL("outbound URL must use HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeHTTPURL("outbound URL must not contain userinfo")
    if port not in (None, 443):
        raise UnsafeHTTPURL("outbound URL must use the default HTTPS port")

    host = _normalize_host(parsed.hostname or "")
    if host not in _normalized_allowlist(allowed_hosts):
        raise UnsafeHTTPURL(f"outbound URL host is not allowed: {host}")

    addresses = _resolved_ip_addresses(host, resolver=resolver)
    if any(not _is_public_unicast(address) for address in addresses):
        raise UnsafeHTTPURL(f"outbound URL host resolves to a non-public address: {host}")
    return host


def _request_for_url(template: Request, url: str) -> Request:
    method = template.get_method().upper()
    if method not in {"GET", "HEAD"}:
        raise UnsafeHTTPURL("safe outbound client only supports GET and HEAD")
    return Request(
        url,
        headers=dict(template.header_items()),
        method=method,
    )


def safe_urlopen(
    request_or_url: Request | str,
    *,
    timeout: float,
    allowed_hosts: Collection[str],
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    allow_cross_host_redirects: bool = False,
    resolver: Callable[..., Iterable[tuple[object, ...]]] = socket.getaddrinfo,
):
    if max_redirects < 0:
        raise ValueError("max_redirects must not be negative")

    template = request_or_url if isinstance(request_or_url, Request) else Request(request_or_url)
    current_url = template.full_url
    initial_host = validate_outbound_https_url(
        current_url,
        allowed_hosts=allowed_hosts,
        resolver=resolver,
    )

    for redirect_count in range(max_redirects + 1):
        current_request = _request_for_url(template, current_url)
        try:
            response = _NO_REDIRECT_OPENER.open(current_request, timeout=timeout)
        except HTTPError as exc:
            if exc.code not in _REDIRECT_STATUS_CODES:
                raise
            location = str(exc.headers.get("Location") or "").strip()
            with suppress(Exception):
                exc.close()
            if not location:
                raise UnsafeHTTPURL("redirect response is missing Location") from exc
            if redirect_count >= max_redirects:
                raise UnsafeHTTPURL("outbound redirect limit exceeded") from exc

            next_url = urljoin(current_url, location)
            next_host = validate_outbound_https_url(
                next_url,
                allowed_hosts=allowed_hosts,
                resolver=resolver,
            )
            if not allow_cross_host_redirects and next_host != initial_host:
                raise UnsafeHTTPURL("cross-host outbound redirect is not allowed") from exc
            current_url = next_url
            continue

        final_url = str(getattr(response, "geturl", lambda: current_url)() or current_url)
        try:
            final_host = validate_outbound_https_url(
                final_url,
                allowed_hosts=allowed_hosts,
                resolver=resolver,
            )
            if not allow_cross_host_redirects and final_host != initial_host:
                raise UnsafeHTTPURL("cross-host final response URL is not allowed")
        except Exception:
            with suppress(Exception):
                response.close()
            raise
        return response

    raise AssertionError("redirect loop must return or raise")


__all__ = [
    "DEFAULT_MAX_REDIRECTS",
    "UnsafeHTTPURL",
    "exact_host_allowlist",
    "safe_urlopen",
    "validate_outbound_https_url",
]
