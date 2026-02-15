from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def redact_url_host(url: str, *, placeholder: str = "[redacted]") -> str:
    """Redact the host part of a URL for public-facing output."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except Exception:
        return raw
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return raw
    return urlunsplit((parts.scheme, placeholder, parts.path, parts.query, parts.fragment))

