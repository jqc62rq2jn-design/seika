"""Opt-in Pixiv-only remote DNS compatibility, NOT the general safe HTTP client.

This deliberately omits the local public-IP preflight. The configured proxy may
resolve a hostname to a private address; TLS does not replace that IP check.
Operators must explicitly accept this tradeoff before enabling the feature.
"""
from __future__ import annotations

import http.client
import math
import re
import ssl
from collections.abc import Collection
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, getproxies

from http_response_limits import read_limited_response
from safe_http import UnsafeHTTPURL


_API_URL = re.compile(
    r"https://www\.pixiv\.net(?::443)?/ajax/"
    r"(?:user/([1-9][0-9]*)/profile/all|illust/([1-9][0-9]*))"
)
_HEADER_NAMES = frozenset({"user-agent", "accept", "accept-language", "referer"})


def fetch_pixiv_proxy_payload(
    request: Request,
    *,
    timeout: float,
    allowed_user_ids: Collection[str],
) -> bytes:
    """Fetch one fixed public Pixiv API route through the existing HTTP proxy.

    No direct fallback, redirects, credentials, cookies, custom Host, or generic
    URLs. Explicit CONNECT avoids urllib's ambient NO_PROXY direct fallback.
    TLS authenticates www.pixiv.net using the system's default trusted CAs.
    """
    match = _API_URL.fullmatch(request.full_url)
    if match is None or request.get_method() != "GET" or request.data is not None:
        raise UnsafeHTTPURL("Pixiv proxy mode requires an exact HTTPS GET API URL")
    user_id, artwork_id = match.groups()
    if user_id is not None and user_id not in allowed_user_ids:
        raise UnsafeHTTPURL("Pixiv proxy mode user is not configured")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Pixiv proxy timeout must be finite and positive")

    headers = dict(request.header_items())
    expected_referer = (
        f"https://www.pixiv.net/users/{user_id}/illustrations"
        if user_id is not None
        else f"https://www.pixiv.net/artworks/{artwork_id}"
    )
    for name, value in headers.items():
        if name.lower() not in _HEADER_NAMES or any(
            ord(char) < 32 or ord(char) == 127 for char in value
        ):
            raise UnsafeHTTPURL("Pixiv proxy mode rejects extra or unsafe headers")
        if name.lower() == "referer" and value != expected_referer:
            raise UnsafeHTTPURL("Pixiv proxy mode requires the matching Pixiv referer")

    # Read only the already configured HTTPS proxy; never choose another route.
    proxy_url = getproxies().get("https", "")
    try:
        if any(ord(char) < 33 or ord(char) == 127 for char in proxy_url):
            raise ValueError("non-canonical proxy")
        proxy = urlsplit(proxy_url)
        port = proxy.port
        if (
            proxy.scheme != "http"
            or not proxy.hostname
            or proxy.username is not None
            or proxy.password is not None
            or proxy.path not in ("", "/")
            or proxy.query
            or proxy.fragment
            or port == 0
        ):
            raise ValueError("unsupported proxy")
    except ValueError:
        # Never echo proxy values; credentials must not leak into logs.
        raise UnsafeHTTPURL(
            "Pixiv proxy mode requires an existing credential-free HTTP HTTPS_PROXY"
        ) from None

    connection = http.client.HTTPSConnection(
        proxy.hostname,
        port=port or 80,
        timeout=timeout,
        context=ssl.create_default_context(),
    )
    try:
        connection.set_tunnel("www.pixiv.net", port=443)
        connection.request("GET", urlsplit(request.full_url).path, headers=headers)
        with connection.getresponse() as response:
            if 300 <= response.status < 400:
                raise UnsafeHTTPURL("Pixiv proxy mode does not follow redirects")
            if not 200 <= response.status < 300:
                raise HTTPError(
                    request.full_url, response.status, response.reason, response.headers, None
                )
            return read_limited_response(response, label="pixiv api response")
    except (HTTPError, UnsafeHTTPURL):
        raise
    except (OSError, http.client.HTTPException) as exc:
        # Match urllib's error contract so the existing bounded retry applies.
        # Do not include proxy endpoints or arbitrary upstream error text.
        raise URLError(f"Pixiv proxy transport failed ({type(exc).__name__})") from None
    finally:
        connection.close()
