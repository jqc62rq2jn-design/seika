from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Any
from urllib import parse, request

import discord

from features.common import resolve_referenced_message
from http_response_limits import read_limited_json_response
from safe_http import safe_urlopen


TMDB_API_BASE_URL = "https://api.themoviedb.org/3"
TMDB_API_ALLOWED_HOSTS = frozenset({"api.themoviedb.org"})
_NETFLIX_INTENT_RE = re.compile(r"(netflix|ネトフリ)", re.IGNORECASE)
_QUOTE_TITLE_RE = re.compile(r"[「『\"“](.+?)[」』\"”]")
_DISCORD_MENTION_RE = re.compile(r"<@!?\d+>")
_GENERIC_REFERENCE_RE = re.compile(r"^(これ|それ|あれ|これって|それって|あれって)$")
_TRAILING_QUERY_RE = re.compile(
    r"(って)?\s*(netflix|ネトフリ)\s*(に|で)?\s*"
    r"(ある|見れる|みれる|観れる|見放題|配信|入ってる|来てる|きてる|あるかな|あるっけ)?"
    r"\s*[?？!！。]*$",
    re.IGNORECASE,
)
_LEADING_QUERY_RE = re.compile(
    r"^(netflix|ネトフリ)\s*(に|で)?\s*(ある|見れる|みれる|観れる|配信)?\s*",
    re.IGNORECASE,
)
_NOISE_RE = re.compile(
    r"(教えて|知りたい|確認したい|見て|調べて|あるか|あるのか|あるかな|あるっけ|かな|っけ|ですか|ますか)"
)
_STRIP_EDGE_CHARS = " 　\t\r\n?？!！,，.．:：;；/／()（）[]［］{}｛｝"
_MAX_CANDIDATES = 3


@dataclass(frozen=True)
class TmdbAvailabilityCandidate:
    tmdb_id: int
    media_type: str
    title: str
    original_title: str
    release_year: str
    netflix_available: bool
    providers: tuple[str, ...]
    tmdb_url: str
    confidence: float


@dataclass
class PreparedTmdbAvailabilityContext:
    query_title: str = ""
    region: str = "JP"
    looked_up_at: str = ""
    candidates: tuple[TmdbAvailabilityCandidate, ...] = ()
    notes: tuple[str, ...] = ()

    def has_context(self) -> bool:
        return bool(self.query_title or self.candidates or self.notes)


class TmdbRateLimitError(RuntimeError):
    def __init__(self, *, scope: str, retry_after_seconds: float) -> None:
        self.scope = scope
        self.retry_after_seconds = max(0.0, retry_after_seconds)
        super().__init__(
            f"TMDb lookup rate limit exceeded scope={scope} "
            f"retry_after={self.retry_after_seconds:.1f}s"
        )


def _normalize_space(text: str) -> str:
    return " ".join((text or "").split())


def _normalize_match_key(text: str) -> str:
    return re.sub(r"[\W_]+", "", (text or "").casefold())


def _extract_title_from_text(text: str) -> str:
    normalized = _normalize_space(_DISCORD_MENTION_RE.sub("", text))
    if not normalized:
        return ""

    quote_match = _QUOTE_TITLE_RE.search(normalized)
    if quote_match is not None:
        return _normalize_space(quote_match.group(1)).strip(_STRIP_EDGE_CHARS)

    candidate = _TRAILING_QUERY_RE.sub("", normalized)
    candidate = _LEADING_QUERY_RE.sub("", candidate)
    candidate = _NOISE_RE.sub("", candidate)
    candidate = candidate.strip(_STRIP_EDGE_CHARS)
    return _normalize_space(candidate)


def _message_text_candidates(
    message_text: str,
    *,
    referenced_text: str = "",
    recent_context: tuple[str, ...] = (),
) -> tuple[str, ...]:
    values: list[str] = []
    primary = _extract_title_from_text(message_text)
    if primary and not _GENERIC_REFERENCE_RE.fullmatch(primary):
        values.append(primary)
    if values:
        return tuple(dict.fromkeys(values))

    for text in (referenced_text, *recent_context):
        candidate = _extract_title_from_text(text)
        if candidate and not _GENERIC_REFERENCE_RE.fullmatch(candidate):
            values.append(candidate)
        quote_match = _QUOTE_TITLE_RE.search(text or "")
        if quote_match is not None:
            quoted = _normalize_space(quote_match.group(1)).strip(_STRIP_EDGE_CHARS)
            if quoted:
                values.append(quoted)

    return tuple(dict.fromkeys(value for value in values if value))


def _result_title(payload: dict[str, Any]) -> str:
    return str(
        payload.get("title")
        or payload.get("name")
        or payload.get("original_title")
        or payload.get("original_name")
        or ""
    ).strip()


def _result_original_title(payload: dict[str, Any]) -> str:
    return str(
        payload.get("original_title")
        or payload.get("original_name")
        or payload.get("title")
        or payload.get("name")
        or ""
    ).strip()


def _result_release_year(payload: dict[str, Any]) -> str:
    raw = str(payload.get("release_date") or payload.get("first_air_date") or "").strip()
    return raw[:4] if len(raw) >= 4 else ""


def _candidate_confidence(query_title: str, payload: dict[str, Any], *, index: int) -> float:
    query_key = _normalize_match_key(query_title)
    names = [
        _result_title(payload),
        _result_original_title(payload),
        str(payload.get("original_name") or "").strip(),
        str(payload.get("name") or "").strip(),
        str(payload.get("title") or "").strip(),
    ]
    name_keys = [_normalize_match_key(name) for name in names if name]
    score = max(0.15, 0.8 - (0.12 * index))
    if query_key and query_key in name_keys:
        score = max(score, 0.96 - (0.05 * index))
    elif query_key and any(query_key in name_key or name_key in query_key for name_key in name_keys):
        score = max(score, 0.74 - (0.05 * index))
    popularity = payload.get("popularity")
    if isinstance(popularity, (int, float)) and popularity >= 10:
        score = min(0.99, score + 0.03)
    return round(max(0.05, min(score, 0.99)), 2)


class TmdbAvailabilityClient:
    def __init__(
        self,
        *,
        api_key: str,
        region: str = "JP",
        language: str = "ja-JP",
        timeout_seconds: int = 20,
        cache_ttl_seconds: int = 6 * 60 * 60,
        cache_max_entries: int = 256,
        max_concurrency: int = 2,
        rate_limit_window_seconds: int = 60,
        user_rate_limit: int = 4,
        channel_rate_limit: int = 12,
        global_rate_limit: int = 30,
        logger: logging.Logger | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.region = (region or "JP").strip().upper() or "JP"
        self.language = (language or "ja-JP").strip() or "ja-JP"
        self.timeout_seconds = max(1, int(timeout_seconds))
        self.cache_ttl_seconds = max(0, int(cache_ttl_seconds))
        self.cache_max_entries = max(1, int(cache_max_entries))
        self.max_concurrency = max(1, int(max_concurrency))
        self.rate_limit_window_seconds = max(1, int(rate_limit_window_seconds))
        self.user_rate_limit = max(1, int(user_rate_limit))
        self.channel_rate_limit = max(1, int(channel_rate_limit))
        self.global_rate_limit = max(1, int(global_rate_limit))
        self.logger = logger or logging.getLogger(__name__)
        self._monotonic_clock = time.monotonic
        self._cache: OrderedDict[
            tuple[str, str],
            tuple[float, PreparedTmdbAvailabilityContext],
        ] = OrderedDict()
        self._inflight: dict[
            tuple[str, str],
            asyncio.Task[PreparedTmdbAvailabilityContext],
        ] = {}
        self._state_lock = asyncio.Lock()
        self._lookup_semaphore = asyncio.Semaphore(self.max_concurrency)
        self._user_request_times: dict[int, deque[float]] = {}
        self._channel_request_times: dict[int, deque[float]] = {}
        self._global_request_times: deque[float] = deque()

    def enabled(self) -> bool:
        return bool(self.api_key)

    async def prepare_context_for_message(
        self,
        message: discord.Message,
        *,
        recent_context: tuple[str, ...] = (),
        json_fetcher: Any = None,
    ) -> PreparedTmdbAvailabilityContext:
        message_text = str(getattr(message, "content", "") or "").strip()
        if not _NETFLIX_INTENT_RE.search(message_text):
            return PreparedTmdbAvailabilityContext()
        if not self.enabled():
            return PreparedTmdbAvailabilityContext(
                region=self.region,
                notes=(
                    "TMDb の配信確認は今回使えなかったので、Netflix配信有無は断定しないこと。",
                ),
            )

        referenced_text = ""
        referenced_message = await resolve_referenced_message(message)
        if referenced_message is not None:
            referenced_text = str(getattr(referenced_message, "content", "") or "")

        queries = _message_text_candidates(
            message_text,
            referenced_text=referenced_text,
            recent_context=recent_context,
        )
        if not queries:
            return PreparedTmdbAvailabilityContext(
                region=self.region,
                notes=(
                    "Netflix配信確認の意図はあるが、作品名の特定に自信がない。必要ならタイトル確認を優先すること。",
                ),
            )

        last_error: Exception | None = None
        user_id = getattr(getattr(message, "author", None), "id", None)
        channel_id = getattr(getattr(message, "channel", None), "id", None)
        for query_title in queries:
            try:
                return await self.lookup_title(
                    query_title,
                    json_fetcher=json_fetcher,
                    user_id=user_id if isinstance(user_id, int) else None,
                    channel_id=channel_id if isinstance(channel_id, int) else None,
                )
            except TmdbRateLimitError as exc:
                self.logger.warning(
                    "[tmdb] lookup rate limited scope=%s retry_after=%.1fs",
                    exc.scope,
                    exc.retry_after_seconds,
                )
                return PreparedTmdbAvailabilityContext(
                    query_title=query_title,
                    region=self.region,
                    notes=(
                        "TMDb の照会上限に達したため、今回はNetflix配信有無を断定しないこと。",
                    ),
                )
            except Exception as exc:
                last_error = exc
                self.logger.exception("[tmdb] lookup failed query=%s", query_title)

        note = "TMDb 配信確認に失敗したため、Netflix配信有無は断定しないこと。"
        if last_error is not None:
            note = f"{note} 理由メモ: {type(last_error).__name__}"
        return PreparedTmdbAvailabilityContext(region=self.region, notes=(note,))

    async def lookup_title(
        self,
        query_title: str,
        *,
        json_fetcher: Any = None,
        user_id: int | None = None,
        channel_id: int | None = None,
    ) -> PreparedTmdbAvailabilityContext:
        normalized_query = _normalize_space(query_title).strip(_STRIP_EDGE_CHARS)
        if not normalized_query:
            return PreparedTmdbAvailabilityContext(region=self.region)
        cache_key = (normalized_query.casefold(), self.region)
        now = self._monotonic_clock()
        async with self._state_lock:
            self._prune_cache_locked(now)
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                return cached[1]

            task = self._inflight.get(cache_key)
            if task is None:
                if len(self._inflight) >= self.max_concurrency:
                    raise TmdbRateLimitError(
                        scope="concurrency",
                        retry_after_seconds=1.0,
                    )
                self._consume_request_budget_locked(
                    user_id=user_id,
                    channel_id=channel_id,
                    now=now,
                )
                task = asyncio.create_task(
                    self._lookup_and_cache(
                        cache_key,
                        normalized_query,
                        json_fetcher=json_fetcher,
                    )
                )
                self._inflight[cache_key] = task

        return await asyncio.shield(task)

    async def _lookup_and_cache(
        self,
        cache_key: tuple[str, str],
        normalized_query: str,
        *,
        json_fetcher: Any,
    ) -> PreparedTmdbAvailabilityContext:
        current_task = asyncio.current_task()
        try:
            async with self._lookup_semaphore:
                context = await self._lookup_uncached(
                    normalized_query,
                    json_fetcher=json_fetcher,
                )
            if self.cache_ttl_seconds > 0:
                async with self._state_lock:
                    now = self._monotonic_clock()
                    self._prune_cache_locked(now)
                    self._cache[cache_key] = (now, context)
                    self._cache.move_to_end(cache_key)
                    while len(self._cache) > self.cache_max_entries:
                        self._cache.popitem(last=False)
            return context
        finally:
            async with self._state_lock:
                if self._inflight.get(cache_key) is current_task:
                    self._inflight.pop(cache_key, None)

    async def _lookup_uncached(
        self,
        normalized_query: str,
        *,
        json_fetcher: Any,
    ) -> PreparedTmdbAvailabilityContext:
        now = time.time()

        search_payload = await self._fetch_json(
            "/search/multi",
            {
                "query": normalized_query,
                "language": self.language,
                "include_adult": "false",
            },
            json_fetcher=json_fetcher,
        )
        results = search_payload.get("results")
        if not isinstance(results, list):
            raise RuntimeError("TMDb search payload is missing results")

        candidate_payloads = [
            item
            for item in results
            if isinstance(item, dict) and str(item.get("media_type") or "") in {"movie", "tv"}
        ][: _MAX_CANDIDATES + 2]

        if not candidate_payloads:
            context = PreparedTmdbAvailabilityContext(
                query_title=normalized_query,
                region=self.region,
                looked_up_at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now)),
                notes=(
                    "TMDb では作品候補が見つからなかった。Netflix配信なしと断定せず、タイトル揺れの可能性も考慮すること。",
                ),
            )
            return context

        candidates: list[TmdbAvailabilityCandidate] = []
        for index, item in enumerate(candidate_payloads):
            media_type = str(item.get("media_type") or "")
            tmdb_id = int(item.get("id") or 0)
            if tmdb_id <= 0 or media_type not in {"movie", "tv"}:
                continue
            providers_payload = await self._fetch_json(
                f"/{media_type}/{tmdb_id}/watch/providers",
                {},
                json_fetcher=json_fetcher,
            )
            providers = self._extract_region_providers(providers_payload)
            title = _result_title(item)
            original_title = _result_original_title(item)
            release_year = _result_release_year(item)
            candidates.append(
                TmdbAvailabilityCandidate(
                    tmdb_id=tmdb_id,
                    media_type=media_type,
                    title=title or f"TMDb:{tmdb_id}",
                    original_title=original_title or title or f"TMDb:{tmdb_id}",
                    release_year=release_year,
                    netflix_available=any(provider.casefold() == "netflix" for provider in providers),
                    providers=tuple(providers),
                    tmdb_url=self._tmdb_url(media_type, tmdb_id),
                    confidence=_candidate_confidence(normalized_query, item, index=index),
                )
            )
            if len(candidates) >= _MAX_CANDIDATES:
                break

        context = PreparedTmdbAvailabilityContext(
            query_title=normalized_query,
            region=self.region,
            looked_up_at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(now)),
            candidates=tuple(candidates),
            notes=(
                "watch providers は TMDb の JP 情報。地域差や更新タイムラグがあるため、断定しすぎないこと。",
            ),
        )
        return context

    def _prune_cache_locked(self, now: float) -> None:
        if self.cache_ttl_seconds <= 0:
            self._cache.clear()
            return
        expired_keys = [
            key
            for key, (cached_at, _context) in self._cache.items()
            if now - cached_at > self.cache_ttl_seconds
        ]
        for key in expired_keys:
            self._cache.pop(key, None)

    def _consume_request_budget_locked(
        self,
        *,
        user_id: int | None,
        channel_id: int | None,
        now: float,
    ) -> None:
        self._prune_rate_history_locked(now)
        checks: list[tuple[str, deque[float] | tuple[float, ...], int]] = []
        if user_id is not None:
            checks.append(
                ("user", self._user_request_times.get(user_id, ()), self.user_rate_limit)
            )
        if channel_id is not None:
            checks.append(
                (
                    "channel",
                    self._channel_request_times.get(channel_id, ()),
                    self.channel_rate_limit,
                )
            )
        checks.append(("global", self._global_request_times, self.global_rate_limit))

        for scope, request_times, limit in checks:
            if len(request_times) >= limit:
                retry_after = (
                    request_times[0] + self.rate_limit_window_seconds - now
                )
                raise TmdbRateLimitError(
                    scope=scope,
                    retry_after_seconds=retry_after,
                )

        if user_id is not None:
            self._user_request_times.setdefault(user_id, deque()).append(now)
        if channel_id is not None:
            self._channel_request_times.setdefault(channel_id, deque()).append(now)
        self._global_request_times.append(now)

    def _prune_rate_history_locked(self, now: float) -> None:
        cutoff = now - self.rate_limit_window_seconds
        self._prune_request_times(self._global_request_times, cutoff)
        for buckets in (self._user_request_times, self._channel_request_times):
            for identity, request_times in list(buckets.items()):
                self._prune_request_times(request_times, cutoff)
                if not request_times:
                    buckets.pop(identity, None)

    @staticmethod
    def _prune_request_times(request_times: deque[float], cutoff: float) -> None:
        while request_times and request_times[0] <= cutoff:
            request_times.popleft()

    def _tmdb_url(self, media_type: str, tmdb_id: int) -> str:
        return f"https://www.themoviedb.org/{media_type}/{tmdb_id}"

    def _extract_region_providers(self, payload: dict[str, Any]) -> list[str]:
        results = payload.get("results")
        if not isinstance(results, dict):
            return []
        region_payload = results.get(self.region)
        if not isinstance(region_payload, dict):
            return []
        names: list[str] = []
        for bucket_name in ("flatrate", "ads", "free", "rent", "buy"):
            bucket = region_payload.get(bucket_name)
            if not isinstance(bucket, list):
                continue
            for item in bucket:
                if not isinstance(item, dict):
                    continue
                provider_name = str(item.get("provider_name") or "").strip()
                if provider_name and provider_name not in names:
                    names.append(provider_name)
        return names

    async def _fetch_json(
        self,
        path: str,
        params: dict[str, str],
        *,
        json_fetcher: Any = None,
    ) -> dict[str, Any]:
        query = {"api_key": self.api_key, **params}
        url = f"{TMDB_API_BASE_URL}{path}?{parse.urlencode(query)}"
        if json_fetcher is None:
            return await asyncio.to_thread(self._sync_fetch_json, url)
        result = json_fetcher(url)
        if inspect.isawaitable(result):
            result = await result
        if not isinstance(result, dict):
            raise RuntimeError("json_fetcher returned invalid payload")
        return result

    def _sync_fetch_json(self, url: str) -> dict[str, Any]:
        req = request.Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "seika-tmdb-availability/1.0",
            },
        )
        with safe_urlopen(
            req,
            timeout=self.timeout_seconds,
            allowed_hosts=TMDB_API_ALLOWED_HOSTS,
        ) as response:
            payload = read_limited_json_response(response, label="TMDb api response")
        if not isinstance(payload, dict):
            raise RuntimeError("TMDb payload is not an object")
        return payload
