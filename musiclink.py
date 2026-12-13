"""Server-side MusicLink v2 single-track converter. Never forward chat text or tracking parameters."""
from __future__ import annotations

import re
from typing import Literal
from urllib import error, parse, request

from http_response_limits import read_limited_json_response
from safe_http import safe_urlopen

Platform = Literal["spotify", "apple_music"]
ENDPOINT = "https://api.musiclink.one/v2/convert"
CREDIT = "MusicLink API で変換 <https://musiclink.one>"
_MAX_RESPONSE_BYTES = 512 * 1024
_SPOTIFY = re.compile(r"/(?:intl-[a-zA-Z]{2}/)?track/([A-Za-z0-9]{22})/?")
_APPLE = re.compile(r"/(?:[a-zA-Z]{2}/)?(album|song)/(?:[^/]+/)?([0-9]{1,20})/?")


def _track_id(url: str, platform: Platform) -> str | None:
    try:
        parts = parse.urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or any(ord(ch) < 32 or ch.isspace() for ch in url):
        return None
    if platform == "spotify":
        match = _SPOTIFY.fullmatch(parts.path)
        return match[1] if parts.netloc.lower() == "open.spotify.com" and match else None
    match = _APPLE.fullmatch(parts.path)
    if parts.netloc.lower() != "music.apple.com" or not match:
        return None
    ids = parse.parse_qs(parts.query, keep_blank_values=True).get("i", [])
    if match[1] == "album":
        # The path names the album, not its selected track.
        return ids[0] if len(ids) == 1 and re.fullmatch(r"[0-9]{1,20}", ids[0]) else None
    return match[2] if not ids or ids == [match[2]] else None


def _canonical_url(platform: Platform, item_id: str) -> str:
    if platform == "spotify":
        return f"https://open.spotify.com/track/{item_id}"
    return f"https://music.apple.com/song/{item_id}"


def convert_track(
    url: str, *, source: Platform, api_key: str, timeout: float
) -> tuple[int, str | None]:
    """Return only the HTTP status and a reconstructed URL. Never echo API errors."""
    source_id = _track_id(url, source)
    if not source_id or not api_key.isascii() or not api_key.isprintable():
        return 400, None
    target: Platform = "apple_music" if source == "spotify" else "spotify"
    params = parse.urlencode({"q": _canonical_url(source, source_id), "to": target})
    req = request.Request(
        f"{ENDPOINT}?{params}",
        headers={"Accept": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    try:
        with safe_urlopen(
            req, allowed_hosts={"api.musiclink.one"}, max_redirects=0, timeout=max(30.0, timeout)
        ) as response:
            status = response.status
            if status != 200:
                return status, None
            payload = read_limited_json_response(
                response, max_bytes=_MAX_RESPONSE_BYTES, label="MusicLink response"
            )
    except error.HTTPError as exc:
        exc.close()
        return exc.code, None

    if not isinstance(payload, dict) or payload.get("success") is not True:
        return status, None
    data = payload.get("data")
    if not isinstance(data, dict) or data.get("type") != "track":
        return status, None
    origin, dest = data.get("from"), data.get("to")
    if not isinstance(origin, dict) or not isinstance(dest, dict):
        return status, None
    if origin.get("platform") != source or str(origin.get("id")) != source_id:
        return status, None
    value = dest.get("value")
    if dest.get("platform") != target or not isinstance(value, str):
        return status, None
    target_id = _track_id(value, target)
    return status, _canonical_url(target, target_id) if target_id else None
