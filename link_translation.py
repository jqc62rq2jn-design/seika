from __future__ import annotations

import asyncio
import json
import os
import re
import socket
from dataclasses import dataclass
from typing import Literal
from urllib import error, parse, request

import musiclink
from discord_output import send_discord_text
from http_response_limits import ResponseTooLargeError, read_limited_response
from safe_http import safe_urlopen

SONG_LINK_API_ENDPOINT = "https://api.song.link/v1-alpha.1/links"
SONG_LINK_API_ALLOWED_HOSTS = frozenset({"api.song.link"})
URL_RE = re.compile(r"https?://[^\s<>()]+", re.IGNORECASE)
TRAILING_PUNCTUATION = ".,!?;:)]}>'\"。、，．！？；：）］｝」』》〉"
DEFAULT_FALLBACK_USER_COUNTRY = "US"
NETWORK_TIMEOUT_RETRY_COUNT = 1
NETWORK_TIMEOUT_RETRY_DELAY_SECONDS = 0.35
MAX_SONG_LINK_RESPONSE_BYTES = 512 * 1024
PLATFORM_ALLOWED_HOSTS = {
    "spotify": frozenset({"open.spotify.com"}),
    "appleMusic": frozenset({"music.apple.com"}),
    "youtubeMusic": frozenset({"music.youtube.com"}),
}
REDIRECT_QUERY_KEYS = frozenset(
    {
        "continue",
        "dest",
        "destination",
        "next",
        "redirect",
        "redirect_uri",
        "redirect_url",
        "return",
        "return_to",
        "return_url",
        "target",
        "to",
        "url",
    }
)
ENCODED_CONTROL_RE = re.compile(r"%(?:0[0-9a-f]|1[0-9a-f]|7f)", re.IGNORECASE)
YOUTUBE_MUSIC_VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{6,64}")

LinkTranslationStatus = Literal[
    "no_supported_link",
    "multiple_supported_links",
    "unsupported_apple_link",
    "unsupported_spotify_link",
    "converted",
    "spotify_not_found",
    "apple_music_not_found",
    "rate_limited",
    "http_client_error",
    "http_server_error",
    "network_timeout",
    "network_dns_error",
    "network_connection_error",
    "network_error",
    "invalid_response",
]

NetworkErrorKind = Literal[
    "timeout",
    "dns_error",
    "connection_error",
    "unknown",
]

COUNTRY_FALLBACK_ELIGIBLE_STATUSES: set[LinkTranslationStatus] = {
    "spotify_not_found",
    "apple_music_not_found",
    "http_server_error",
    "network_timeout",
    "network_dns_error",
    "network_connection_error",
    "network_error",
    "invalid_response",
}


@dataclass(frozen=True)
class LinkTranslationResult:
    status: LinkTranslationStatus
    supported_url_count: int
    source_url: str | None
    spotify_url: str | None
    error_detail: str | None
    youtube_music_url: str | None = None
    apple_music_url: str | None = None
    provider: Literal["song.link", "musiclink"] = "song.link"

    @property
    def apple_url_count(self) -> int:
        return self.supported_url_count

    @property
    def apple_url(self) -> str | None:
        return self.source_url


class SongLinkNetworkError(RuntimeError):
    def __init__(self, kind: NetworkErrorKind, detail: str):
        super().__init__(detail)
        self.kind = kind


class SongLinkInvalidResponseError(RuntimeError):
    pass


async def send_translation_message(
    channel: object,
    result: LinkTranslationResult,
) -> bool:
    """変換成功時に、返信ではなく通常投稿で共有可能URLを送る。"""
    platform_name = ""
    share_url = ""
    for candidate_platform, candidate_url in (
        ("spotify", result.spotify_url),
        ("appleMusic", result.apple_music_url),
        ("youtubeMusic", result.youtube_music_url),
    ):
        if candidate_url:
            platform_name = candidate_platform
            share_url = candidate_url
            break
    if result.status != "converted" or not share_url:
        return False
    if _validate_platform_share_url(share_url, platform_name) is not None:
        return False

    send_method = getattr(channel, "send", None)
    if not callable(send_method):
        return False

    if result.provider == "musiclink":
        share_url = f"{share_url}\n{musiclink.CREDIT}"
    await send_discord_text(send_method, share_url)
    return True


def _strip_trailing_punctuation(url: str) -> str:
    stripped = url
    while stripped and stripped[-1] in TRAILING_PUNCTUATION:
        stripped = stripped[:-1]
    return stripped


def _is_apple_music_host(host: str) -> bool:
    normalized_host = host.lower()
    if normalized_host.startswith("www."):
        normalized_host = normalized_host[4:]
    return normalized_host == "music.apple.com"


def _is_spotify_host(host: str) -> bool:
    normalized_host = host.lower()
    if normalized_host.startswith("www."):
        normalized_host = normalized_host[4:]
    return normalized_host == "open.spotify.com"


def extract_apple_music_urls(text: str) -> list[str]:
    if not text:
        return []

    urls: list[str] = []
    seen: set[str] = set()
    for match in URL_RE.finditer(text):
        candidate = _strip_trailing_punctuation(match.group(0))
        if not candidate:
            continue

        try:
            parsed = parse.urlparse(candidate)
        except ValueError:
            continue
        if not _is_apple_music_host(parsed.netloc):
            continue

        if candidate in seen:
            continue
        seen.add(candidate)
        urls.append(candidate)
    return urls


def extract_spotify_urls(text: str) -> list[str]:
    if not text:
        return []

    urls: list[str] = []
    seen: set[str] = set()
    for match in URL_RE.finditer(text):
        candidate = _strip_trailing_punctuation(match.group(0))
        if not candidate:
            continue

        try:
            parsed = parse.urlparse(candidate)
        except ValueError:
            continue
        if not _is_spotify_host(parsed.netloc):
            continue

        if candidate in seen:
            continue
        seen.add(candidate)
        urls.append(candidate)
    return urls


def is_supported_apple_song_url(url: str) -> bool:
    parsed = parse.urlparse(url)
    if not _is_apple_music_host(parsed.netloc):
        return False

    query = parse.parse_qs(parsed.query)
    track_ids = query.get("i", [])
    if any(track_id.isdigit() for track_id in track_ids):
        return True

    return "/song/" in parsed.path.lower()


def is_supported_spotify_track_url(url: str) -> bool:
    parsed = parse.urlparse(url)
    if not _is_spotify_host(parsed.netloc):
        return False

    path_parts = [part for part in parsed.path.split("/") if part]
    if len(path_parts) >= 2 and path_parts[0].lower().startswith("intl-"):
        path_parts = path_parts[1:]
    if len(path_parts) < 2:
        return False
    if path_parts[0].lower() != "track":
        return False

    track_id = path_parts[1]
    return bool(re.fullmatch(r"[A-Za-z0-9]+", track_id))


def _extract_apple_country_code(url: str) -> str | None:
    parsed = parse.urlparse(url)
    path_parts = [part for part in parsed.path.split("/") if part]
    if not path_parts:
        return None

    country_code = path_parts[0].upper()
    if len(country_code) != 2 or not country_code.isalpha():
        return None
    return country_code


def _extract_spotify_country_code(url: str) -> str | None:
    parsed = parse.urlparse(url)
    path_parts = [part for part in parsed.path.split("/") if part]
    if not path_parts:
        return None
    first = path_parts[0].lower()
    if not first.startswith("intl-"):
        return None

    country_code = first[len("intl-") :].upper()
    if len(country_code) != 2 or not country_code.isalpha():
        return None
    return country_code


def _build_country_attempt_order(url: str) -> list[str | None]:
    return _build_country_attempt_order_from_extractor(url, _extract_apple_country_code)


def _build_spotify_country_attempt_order(url: str) -> list[str | None]:
    return _build_country_attempt_order_from_extractor(url, _extract_spotify_country_code)


def _build_country_attempt_order_from_extractor(
    url: str,
    extractor,
) -> list[str | None]:
    candidates: list[str | None] = [None]
    detected_country = extractor(url)
    if detected_country:
        candidates.append(detected_country)
    candidates.append(DEFAULT_FALLBACK_USER_COUNTRY)

    seen: set[str] = set()
    ordered: list[str | None] = []
    for candidate in candidates:
        key = "" if candidate is None else candidate
        if key in seen:
            continue
        seen.add(key)
        ordered.append(candidate)
    return ordered


def _should_try_country_fallback(status: LinkTranslationStatus) -> bool:
    return status in COUNTRY_FALLBACK_ELIGIBLE_STATUSES


def _build_result(
    *,
    status: LinkTranslationStatus,
    supported_url_count: int | None = None,
    source_url: str | None = None,
    apple_url_count: int | None = None,
    apple_url: str | None = None,
    spotify_url: str | None = None,
    apple_music_url: str | None = None,
    error_detail: str | None = None,
    youtube_music_url: str | None = None,
) -> LinkTranslationResult:
    canonical_count = supported_url_count
    if canonical_count is None:
        canonical_count = apple_url_count if apple_url_count is not None else 0
    canonical_source_url = source_url if source_url is not None else apple_url
    return LinkTranslationResult(
        status=status,
        supported_url_count=canonical_count,
        source_url=canonical_source_url,
        spotify_url=spotify_url,
        apple_music_url=apple_music_url,
        error_detail=error_detail,
        youtube_music_url=youtube_music_url,
    )


def _extract_platform_url(
    links_by_platform: dict[str, object],
    platform_name: str,
) -> tuple[str | None, str | None]:
    platform = links_by_platform.get(platform_name)
    if platform is None:
        return None, None
    if not isinstance(platform, dict):
        return None, f"song.link {platform_name} object is invalid"

    platform_url = platform.get("url")
    if platform_url is None:
        return None, None
    if not isinstance(platform_url, str):
        return None, f"song.link {platform_name} url is invalid"

    platform_url = platform_url.strip()
    if not platform_url:
        return None, None
    validation_error = _validate_platform_share_url(platform_url, platform_name)
    if validation_error is not None:
        return None, f"song.link {platform_name} url is invalid: {validation_error}"
    return platform_url, None


def _validate_platform_share_url(url: str, platform_name: str) -> str | None:
    allowed_hosts = PLATFORM_ALLOWED_HOSTS.get(platform_name)
    if allowed_hosts is None:
        return "unsupported platform"

    candidate = str(url or "")
    if not candidate or candidate != candidate.strip():
        return "surrounding whitespace is not allowed"
    if any(ord(character) < 32 or ord(character) == 127 for character in candidate):
        return "control characters are not allowed"
    if "\\" in candidate or ENCODED_CONTROL_RE.search(candidate):
        return "ambiguous URL encoding is not allowed"

    try:
        parsed = parse.urlsplit(candidate)
    except ValueError:
        return "URL parsing failed"
    if parsed.scheme.lower() != "https":
        return "HTTPS is required"
    if not parsed.netloc:
        return "host is required"
    if parsed.username is not None or parsed.password is not None:
        return "userinfo is not allowed"
    if "%" in parsed.netloc:
        return "encoded authority is not allowed"
    try:
        port = parsed.port
    except ValueError:
        return "port is invalid"
    if port is not None:
        return "explicit port is not allowed"

    host = parsed.hostname or ""
    if not host or not host.isascii():
        return "ASCII host is required"
    normalized_host = host.lower()
    if normalized_host.endswith("."):
        return "trailing-dot host is not allowed"
    if any(label.startswith("xn--") for label in normalized_host.split(".")):
        return "punycode host is not allowed"
    if normalized_host not in allowed_hosts:
        return "host is not allowed for platform"

    decoded_path = parse.unquote(parsed.path)
    if decoded_path.startswith(("//", "\\")):
        return "network-path representation is not allowed"
    try:
        query_items = parse.parse_qsl(parsed.query, keep_blank_values=True)
    except ValueError:
        return "query parsing failed"
    for key, value in query_items:
        if key.strip().lower() in REDIRECT_QUERY_KEYS:
            return "redirect query is not allowed"
        decoded_value = parse.unquote(value).lstrip().lower()
        if decoded_value.startswith(("http://", "https://", "//", "\\")):
            return "redirect-like query value is not allowed"

    if platform_name == "spotify" and not is_supported_spotify_track_url(candidate):
        return "Spotify track path is required"
    if platform_name == "appleMusic" and not is_supported_apple_song_url(candidate):
        return "Apple Music song path is required"
    if platform_name == "youtubeMusic":
        video_ids = parse.parse_qs(parsed.query).get("v", [])
        if parsed.path.rstrip("/") != "/watch" or not any(
            YOUTUBE_MUSIC_VIDEO_ID_RE.fullmatch(video_id) for video_id in video_ids
        ):
            return "YouTube Music watch URL is required"
    return None


def _network_status_from_kind(kind: NetworkErrorKind) -> LinkTranslationStatus:
    if kind == "timeout":
        return "network_timeout"
    if kind == "dns_error":
        return "network_dns_error"
    if kind == "connection_error":
        return "network_connection_error"
    return "network_error"


def _classify_network_issue(issue: object) -> NetworkErrorKind:
    if isinstance(issue, str):
        lowered = issue.lower()
        if "timed out" in lowered or "timeout" in lowered:
            return "timeout"
        if (
            "name or service not known" in lowered
            or "temporary failure in name resolution" in lowered
            or "nodename nor servname provided" in lowered
            or "getaddrinfo failed" in lowered
        ):
            return "dns_error"
        if (
            "connection refused" in lowered
            or "connection reset" in lowered
            or "connection aborted" in lowered
            or "network is unreachable" in lowered
            or "host is down" in lowered
        ):
            return "connection_error"
        return "unknown"

    if isinstance(issue, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(issue, socket.gaierror):
        return "dns_error"
    if isinstance(
        issue,
        (
            ConnectionAbortedError,
            ConnectionRefusedError,
            ConnectionResetError,
            BrokenPipeError,
        ),
    ):
        return "connection_error"
    if isinstance(issue, OSError):
        # OSErrorの詳細は環境依存なので、メッセージ側も併用して粗く分類する。
        return _classify_network_issue(str(issue))
    return "unknown"


async def _translate_musiclink(
    url: str, *, source: musiclink.Platform, api_key: str, timeout_seconds: float
) -> LinkTranslationResult:
    # No cross-provider or country retry. A rejection must not cost a second lookup.
    status: LinkTranslationStatus = "invalid_response"
    share = None
    try:
        code, share = await asyncio.to_thread(
            musiclink.convert_track, url, source=source, api_key=api_key, timeout=timeout_seconds,
        )
        if code == 429:
            status = "rate_limited"
        elif code == 404:
            status = "spotify_not_found" if source == "apple_music" else "apple_music_not_found"
        elif code >= 500:
            status = "http_server_error"
        elif code >= 400:
            status = "http_client_error"
        elif code == 200 and share:
            status = "converted"
    except (ValueError, RecursionError, ResponseTooLargeError):
        status = "invalid_response"
    except OSError as exc:
        status = _network_status_from_kind(_classify_network_issue(getattr(exc, "reason", exc)))
    return LinkTranslationResult(
        status=status, supported_url_count=1, source_url=url,
        spotify_url=share if source == "apple_music" else None,
        apple_music_url=share if source == "spotify" else None,
        provider="musiclink", error_detail=None,
    )


async def translate_message_text(
    text: str,
    timeout_seconds: float = 6.0,
) -> LinkTranslationResult:
    apple_urls = extract_apple_music_urls(text)
    spotify_urls = extract_spotify_urls(text)
    supported_url_count = len(apple_urls) + len(spotify_urls)

    if supported_url_count == 0:
        return _build_result(status="no_supported_link", supported_url_count=0)
    if supported_url_count > 1:
        return _build_result(
            status="multiple_supported_links",
            supported_url_count=supported_url_count,
        )

    if apple_urls:
        return await translate_apple_url(apple_urls[0], timeout_seconds=timeout_seconds)

    return await translate_spotify_url(spotify_urls[0], timeout_seconds=timeout_seconds)


async def translate_apple_url(
    url: str,
    timeout_seconds: float = 6.0,
) -> LinkTranslationResult:
    if not is_supported_apple_song_url(url):
        return _build_result(
            status="unsupported_apple_link",
            apple_url_count=1,
            apple_url=url,
        )

    key = os.getenv("SEIKA_MUSICLINK_API_KEY", "").strip()
    if key:
        return await _translate_musiclink(
            url, source="apple_music", api_key=key, timeout_seconds=timeout_seconds
        )

    last_result: LinkTranslationResult | None = None
    youtube_fallback_result: LinkTranslationResult | None = None
    for user_country in _build_country_attempt_order(url):
        last_result = await _translate_apple_url_with_timeout_retry(
            url,
            timeout_seconds=timeout_seconds,
            user_country=user_country,
        )
        if last_result.status == "converted":
            if last_result.spotify_url:
                return last_result
            # Spotify優先のため、YouTube Music候補は保持して他countryも探索する。
            if last_result.youtube_music_url and youtube_fallback_result is None:
                youtube_fallback_result = last_result
            continue
        if not _should_try_country_fallback(last_result.status):
            return youtube_fallback_result or last_result

    if youtube_fallback_result is not None:
        return youtube_fallback_result

    if last_result is None:
        return _build_result(
            status="network_error",
            apple_url_count=1,
            apple_url=url,
            error_detail="song.link translation did not execute",
        )
    return last_result


async def translate_spotify_url(
    url: str,
    timeout_seconds: float = 6.0,
) -> LinkTranslationResult:
    if not is_supported_spotify_track_url(url):
        return _build_result(
            status="unsupported_spotify_link",
            apple_url_count=1,
            apple_url=url,
        )

    key = os.getenv("SEIKA_MUSICLINK_API_KEY", "").strip()
    if key:
        return await _translate_musiclink(
            url, source="spotify", api_key=key, timeout_seconds=timeout_seconds
        )

    last_result: LinkTranslationResult | None = None
    for user_country in _build_spotify_country_attempt_order(url):
        last_result = await _translate_spotify_url_with_timeout_retry(
            url,
            timeout_seconds=timeout_seconds,
            user_country=user_country,
        )
        if last_result.status == "converted":
            return last_result
        if not _should_try_country_fallback(last_result.status):
            return last_result

    if last_result is None:
        return _build_result(
            status="network_error",
            apple_url_count=1,
            apple_url=url,
            error_detail="song.link translation did not execute",
        )
    return last_result


async def _translate_apple_url_with_timeout_retry(
    url: str,
    *,
    timeout_seconds: float,
    user_country: str | None,
) -> LinkTranslationResult:
    return await _translate_with_timeout_retry(
        url,
        timeout_seconds=timeout_seconds,
        user_country=user_country,
        translate_once=_translate_apple_url_once,
    )


async def _translate_spotify_url_with_timeout_retry(
    url: str,
    *,
    timeout_seconds: float,
    user_country: str | None,
) -> LinkTranslationResult:
    return await _translate_with_timeout_retry(
        url,
        timeout_seconds=timeout_seconds,
        user_country=user_country,
        translate_once=_translate_spotify_url_once,
    )


async def _translate_with_timeout_retry(
    url: str,
    *,
    timeout_seconds: float,
    user_country: str | None,
    translate_once,
) -> LinkTranslationResult:
    result = await translate_once(
        url,
        timeout_seconds=timeout_seconds,
        user_country=user_country,
    )
    if result.status != "network_timeout":
        return result

    for _ in range(NETWORK_TIMEOUT_RETRY_COUNT):
        await asyncio.sleep(NETWORK_TIMEOUT_RETRY_DELAY_SECONDS)
        retried = await translate_once(
            url,
            timeout_seconds=timeout_seconds,
            user_country=user_country,
        )
        if retried.status != "network_timeout":
            return retried
        result = retried
    return result


def _build_song_link_fetch_error_result(
    *,
    url: str,
    exc: Exception,
) -> LinkTranslationResult:
    if isinstance(exc, SongLinkNetworkError):
        return _build_result(
            status=_network_status_from_kind(exc.kind),
            apple_url_count=1,
            apple_url=url,
            error_detail=str(exc),
        )
    return _build_result(
        status="invalid_response",
        apple_url_count=1,
        apple_url=url,
        error_detail=str(exc),
    )


def _validate_song_link_payload(
    *,
    url: str,
    status_code: int,
    payload: object,
) -> tuple[dict[str, object] | None, LinkTranslationResult | None]:
    # まず HTTP / payload の土台だけを共通化し、platform 差分は後段で分ける。
    if status_code == 429:
        return None, _build_result(
            status="rate_limited",
            apple_url_count=1,
            apple_url=url,
            error_detail="song.link rate limited",
        )
    if 500 <= status_code <= 599:
        return None, _build_result(
            status="http_server_error",
            apple_url_count=1,
            apple_url=url,
            error_detail=f"song.link HTTP {status_code}",
        )
    if 400 <= status_code <= 499:
        return None, _build_result(
            status="http_client_error",
            apple_url_count=1,
            apple_url=url,
            error_detail=f"song.link HTTP {status_code}",
        )
    if status_code >= 400:
        return None, _build_result(
            status="network_error",
            apple_url_count=1,
            apple_url=url,
            error_detail=f"song.link HTTP {status_code}",
        )
    if not isinstance(payload, dict):
        return None, _build_result(
            status="invalid_response",
            apple_url_count=1,
            apple_url=url,
            error_detail="song.link response is not an object",
        )
    links_by_platform = payload.get("linksByPlatform")
    if links_by_platform is None:
        return None, _build_result(
            status="invalid_response",
            apple_url_count=1,
            apple_url=url,
            error_detail="song.link response missing linksByPlatform",
        )
    if not isinstance(links_by_platform, dict):
        return None, _build_result(
            status="invalid_response",
            apple_url_count=1,
            apple_url=url,
            error_detail="song.link linksByPlatform is not an object",
        )
    return links_by_platform, None


async def _translate_apple_url_once(
    url: str,
    *,
    timeout_seconds: float,
    user_country: str | None,
) -> LinkTranslationResult:
    try:
        status_code, payload = await _fetch_song_link_json(
            url,
            timeout_seconds=timeout_seconds,
            user_country=user_country,
        )
    except (SongLinkNetworkError, SongLinkInvalidResponseError) as exc:
        return _build_song_link_fetch_error_result(url=url, exc=exc)

    links_by_platform, invalid_result = _validate_song_link_payload(
        url=url,
        status_code=status_code,
        payload=payload,
    )
    if invalid_result is not None or links_by_platform is None:
        return invalid_result or _build_result(status="invalid_response", apple_url_count=1, apple_url=url)

    spotify_url, spotify_error = _extract_platform_url(links_by_platform, "spotify")
    if spotify_error:
        return _build_result(
            status="invalid_response",
            apple_url_count=1,
            apple_url=url,
            error_detail=spotify_error,
        )
    if not spotify_url:
        youtube_music_url, youtube_music_error = _extract_platform_url(
            links_by_platform,
            "youtubeMusic",
        )
        if youtube_music_error:
            return _build_result(
                status="invalid_response",
                apple_url_count=1,
                apple_url=url,
                error_detail=youtube_music_error,
            )
        if youtube_music_url:
            return _build_result(
                status="converted",
                apple_url_count=1,
                apple_url=url,
                youtube_music_url=youtube_music_url,
            )
        return _build_result(
            status="spotify_not_found",
            apple_url_count=1,
            apple_url=url,
        )

    return _build_result(
        status="converted",
        apple_url_count=1,
        apple_url=url,
        spotify_url=spotify_url,
    )


async def _translate_spotify_url_once(
    url: str,
    *,
    timeout_seconds: float,
    user_country: str | None,
) -> LinkTranslationResult:
    try:
        status_code, payload = await _fetch_song_link_json(
            url,
            timeout_seconds=timeout_seconds,
            user_country=user_country,
        )
    except (SongLinkNetworkError, SongLinkInvalidResponseError) as exc:
        return _build_song_link_fetch_error_result(url=url, exc=exc)

    links_by_platform, invalid_result = _validate_song_link_payload(
        url=url,
        status_code=status_code,
        payload=payload,
    )
    if invalid_result is not None or links_by_platform is None:
        return invalid_result or _build_result(status="invalid_response", apple_url_count=1, apple_url=url)

    apple_music_url, apple_music_error = _extract_platform_url(links_by_platform, "appleMusic")
    if apple_music_error:
        return _build_result(
            status="invalid_response",
            apple_url_count=1,
            apple_url=url,
            error_detail=apple_music_error,
        )
    if not apple_music_url:
        return _build_result(
            status="apple_music_not_found",
            apple_url_count=1,
            apple_url=url,
        )

    return _build_result(
        status="converted",
        apple_url_count=1,
        apple_url=url,
        apple_music_url=apple_music_url,
    )


def _fetch_song_link_json_sync(
    url: str,
    timeout_seconds: float,
    user_country: str | None,
) -> tuple[int, object]:
    query_params: dict[str, str] = {"url": url}
    if user_country:
        query_params["userCountry"] = user_country
    api_url = f"{SONG_LINK_API_ENDPOINT}?{parse.urlencode(query_params)}"

    req = request.Request(
        api_url,
        headers={
            "Accept": "application/json",
            "User-Agent": "seika-link-translation/1.0",
        },
        method="GET",
    )
    try:
        with safe_urlopen(
            req,
            timeout=timeout_seconds,
            allowed_hosts=SONG_LINK_API_ALLOWED_HOSTS,
        ) as resp:
            status_code = int(getattr(resp, "status", 200))
            body = read_limited_response(
                resp,
                max_bytes=MAX_SONG_LINK_RESPONSE_BYTES,
                label="song.link response",
            )
    except error.HTTPError as exc:
        status_code = int(exc.code)
        if status_code == 429:
            return status_code, None
        return status_code, None
    except ResponseTooLargeError as exc:
        raise SongLinkInvalidResponseError("song.link response body is too large") from exc
    except error.URLError as exc:
        kind = _classify_network_issue(exc.reason)
        raise SongLinkNetworkError(
            kind,
            f"song.link request failed: {exc.reason}",
        ) from exc
    except (TimeoutError, socket.timeout, OSError) as exc:
        kind = _classify_network_issue(exc)
        raise SongLinkNetworkError(
            kind,
            f"song.link request failed: {exc}",
        ) from exc

    if not body:
        raise SongLinkInvalidResponseError("song.link response body is empty")
    if len(body) > MAX_SONG_LINK_RESPONSE_BYTES:
        raise SongLinkInvalidResponseError("song.link response body is too large")

    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SongLinkInvalidResponseError("song.link response is not valid JSON") from exc
    return status_code, payload


async def _fetch_song_link_json(
    url: str,
    *,
    timeout_seconds: float,
    user_country: str | None,
) -> tuple[int, object]:
    return await asyncio.to_thread(
        _fetch_song_link_json_sync,
        url,
        timeout_seconds,
        user_country,
    )


__all__ = [
    "LinkTranslationResult",
    "extract_apple_music_urls",
    "extract_spotify_urls",
    "is_supported_apple_song_url",
    "is_supported_spotify_track_url",
    "send_translation_message",
    "translate_apple_url",
    "translate_spotify_url",
    "translate_message_text",
]
