from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from http_response_limits import ResponseTooLargeError, read_limited_response
from safe_http import UnsafeHTTPURL, safe_urlopen

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]


DISCORD_API_BASE_URL = "https://discord.com/api/v10"
DISCORD_API_ALLOWED_HOSTS = frozenset({"discord.com"})
DISCORD_EPOCH = dt.datetime(2015, 1, 1, tzinfo=dt.timezone.utc)
DEFAULT_OUTPUT_DIR = Path("data/discord_channel_exports")
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_TIMEZONE = "Asia/Tokyo"
DEFAULT_PAGE_SIZE = 100
DEFAULT_RESPONSE_LIMIT_BYTES = 16 * 1024 * 1024
MAX_RATE_LIMIT_RETRIES = 20
MAX_RATE_LIMIT_SLEEP_SECONDS = 300.0


class DiscordReadOnlyExportError(RuntimeError):
    pass


@dataclass(frozen=True)
class DiscordExportResult:
    channel_id: str
    start_inclusive: str
    end_exclusive: str
    timezone: str
    message_count: int
    page_count: int
    author_count: int
    empty_content_count: int
    earliest_message_at: str | None
    latest_message_at: str | None
    messages_path: str
    manifest_path: str
    messages_sha256: str

    def to_json_dict(self) -> dict[str, Any]:
        return asdict(self)


def validate_snowflake(value: str | int, *, label: str) -> str:
    candidate = str(value).strip()
    if not candidate.isascii() or not candidate.isdecimal():
        raise DiscordReadOnlyExportError(f"{label} は10進数のIDで指定してください。")
    number = int(candidate)
    if number <= 0 or number >= 2**64:
        raise DiscordReadOnlyExportError(f"{label} がDiscord IDの範囲外です。")
    return candidate


def timezone_for_name(name: str) -> dt.tzinfo:
    candidate = str(name or "").strip()
    if not candidate:
        raise DiscordReadOnlyExportError("timezone を指定してください。")
    if ZoneInfo is None:  # pragma: no cover
        raise DiscordReadOnlyExportError("このPythonではIANA timezoneを利用できません。")
    try:
        return ZoneInfo(candidate)
    except Exception as exc:
        raise DiscordReadOnlyExportError(
            f"timezone が不正です: {candidate}"
        ) from exc


def parse_datetime(value: str, *, default_timezone: str) -> dt.datetime:
    candidate = str(value or "").strip()
    if not candidate:
        raise DiscordReadOnlyExportError("日時を指定してください。")
    if candidate.endswith(("Z", "z")):
        candidate = f"{candidate[:-1]}+00:00"
    try:
        parsed = dt.datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise DiscordReadOnlyExportError(
            f"ISO 8601形式の日時として解釈できません: {value}"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone_for_name(default_timezone))
    if parsed.utcoffset() is None:
        raise DiscordReadOnlyExportError("UTC offsetを確定できない日時です。")
    return parsed


def _utc(value: dt.datetime, *, label: str) -> dt.datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DiscordReadOnlyExportError(f"{label} はtimezone付きで指定してください。")
    return value.astimezone(dt.timezone.utc)


def snowflake_before_datetime(value: dt.datetime) -> str:
    """Return an exclusive `before` cursor that contains all messages before value."""
    utc_value = _utc(value, label="end")
    elapsed = utc_value - DISCORD_EPOCH
    elapsed_microseconds = (
        elapsed.days * 86_400_000_000
        + elapsed.seconds * 1_000_000
        + elapsed.microseconds
    )
    if elapsed_microseconds <= 0:
        raise DiscordReadOnlyExportError("end はDiscord epochより後にしてください。")
    elapsed_milliseconds = (elapsed_microseconds + 999) // 1000
    snowflake = elapsed_milliseconds << 22
    if snowflake >= 2**64:
        raise DiscordReadOnlyExportError("end がDiscord snowflakeの範囲外です。")
    return str(snowflake)


def _parse_discord_timestamp(value: object, *, label: str) -> dt.datetime:
    if not isinstance(value, str) or not value.strip():
        raise DiscordReadOnlyExportError(f"Discord messageの{label}が不正です。")
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DiscordReadOnlyExportError(
            f"Discord messageの{label}を解釈できません。"
        ) from exc
    return _utc(parsed, label=label)


def _header_float(headers: object, name: str) -> float | None:
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return None
    try:
        value = float(getter(name))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _close_response(response: object) -> None:
    closer = getattr(response, "close", None)
    if callable(closer):
        closer()


class DiscordReadOnlyClient:
    """A Discord REST client whose only network operation is channel-message GET."""

    def __init__(
        self,
        token: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        response_limit_bytes: int = DEFAULT_RESPONSE_LIMIT_BYTES,
        max_rate_limit_retries: int = MAX_RATE_LIMIT_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
        urlopen: Callable[..., object] = safe_urlopen,
    ) -> None:
        secret = str(token or "").strip()
        if not secret:
            raise DiscordReadOnlyExportError("Discord bot token が未設定です。")
        if timeout <= 0:
            raise DiscordReadOnlyExportError("timeout は正の値にしてください。")
        if response_limit_bytes < 1:
            raise DiscordReadOnlyExportError("response limit は正の値にしてください。")
        if max_rate_limit_retries < 0:
            raise DiscordReadOnlyExportError(
                "rate limit retry count は0以上にしてください。"
            )
        self._token = secret
        self._timeout = float(timeout)
        self._response_limit_bytes = int(response_limit_bytes)
        self._max_rate_limit_retries = int(max_rate_limit_retries)
        self._sleep = sleep
        self._urlopen = urlopen

    def fetch_message_page(
        self,
        channel_id: str | int,
        *,
        before: str | int,
        limit: int = DEFAULT_PAGE_SIZE,
    ) -> list[dict[str, Any]]:
        channel = validate_snowflake(channel_id, label="channel_id")
        cursor = validate_snowflake(before, label="before")
        if limit < 1 or limit > 100:
            raise DiscordReadOnlyExportError("limit は1から100の範囲にしてください。")

        query = urlencode({"before": cursor, "limit": int(limit)})
        url = f"{DISCORD_API_BASE_URL}/channels/{channel}/messages?{query}"
        payload = self._get_json(url)
        if not isinstance(payload, list):
            raise DiscordReadOnlyExportError(
                "Discord message list response が配列ではありません。"
            )
        messages: list[dict[str, Any]] = []
        for item in payload:
            if not isinstance(item, dict):
                raise DiscordReadOnlyExportError(
                    "Discord message list に不正な要素があります。"
                )
            messages.append(item)
        return messages

    def _get_json(self, url: str) -> Any:
        request = Request(
            url,
            data=None,
            headers={
                "Authorization": f"Bot {self._token}",
                "Accept": "application/json",
                "User-Agent": "seika-discord-readonly-export/1.0",
            },
            method="GET",
        )

        for retry_count in range(self._max_rate_limit_retries + 1):
            response: object | None = None
            try:
                response = self._urlopen(
                    request,
                    timeout=self._timeout,
                    allowed_hosts=DISCORD_API_ALLOWED_HOSTS,
                    max_redirects=0,
                )
                body = read_limited_response(
                    response,
                    max_bytes=self._response_limit_bytes,
                    label="Discord API response",
                )
                headers = getattr(response, "headers", None)
                try:
                    payload = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise DiscordReadOnlyExportError(
                        "Discord API response のJSONが不正です。"
                    ) from exc
            except HTTPError as exc:
                response = exc
                if exc.code != 429:
                    if exc.code == 401:
                        detail = "bot token が無効です。"
                    elif exc.code == 403:
                        detail = (
                            "チャンネル閲覧またはメッセージ履歴閲覧の権限がありません。"
                        )
                    elif exc.code == 404:
                        detail = "チャンネルが見つからないか、botから見えません。"
                    else:
                        detail = f"HTTP {exc.code}"
                    raise DiscordReadOnlyExportError(
                        f"Discord API GET に失敗しました: {detail}"
                    ) from exc
                if retry_count >= self._max_rate_limit_retries:
                    raise DiscordReadOnlyExportError(
                        "Discord APIのrate limit再試行上限に達しました。"
                    ) from exc
                retry_after = self._retry_after_seconds(exc)
                self._sleep(retry_after)
                continue
            except (ResponseTooLargeError, UnsafeHTTPURL, URLError) as exc:
                raise DiscordReadOnlyExportError(
                    "Discord API GET を安全に完了できませんでした。"
                ) from exc
            finally:
                if response is not None:
                    _close_response(response)

            remaining = _header_float(headers, "X-RateLimit-Remaining")
            reset_after = _header_float(headers, "X-RateLimit-Reset-After")
            if remaining == 0 and reset_after:
                self._sleep(self._bounded_rate_limit_delay(reset_after))
            return payload

        raise AssertionError("rate limit loop must return or raise")

    def _retry_after_seconds(self, response: HTTPError) -> float:
        header_delay = _header_float(response.headers, "Retry-After")
        body_delay: float | None = None
        try:
            body = read_limited_response(
                response,
                max_bytes=64 * 1024,
                label="Discord rate limit response",
            )
            payload = json.loads(body.decode("utf-8"))
            if isinstance(payload, dict):
                raw_delay = payload.get("retry_after")
                candidate = float(raw_delay)
                if math.isfinite(candidate) and candidate >= 0:
                    body_delay = candidate
        except (TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
            pass
        delay = body_delay if body_delay is not None else header_delay
        if delay is None:
            delay = 1.0
        return self._bounded_rate_limit_delay(delay)

    @staticmethod
    def _bounded_rate_limit_delay(delay: float) -> float:
        if delay > MAX_RATE_LIMIT_SLEEP_SECONDS:
            raise DiscordReadOnlyExportError(
                "Discord APIが長すぎるrate limit待機時間を返しました。"
            )
        return max(0.05, float(delay))


def _message_record(
    payload: dict[str, Any],
    *,
    channel_id: str,
    local_timezone: dt.tzinfo,
) -> tuple[dict[str, Any], dt.datetime, str]:
    message_id = validate_snowflake(payload.get("id", ""), label="message_id")
    timestamp = _parse_discord_timestamp(payload.get("timestamp"), label="timestamp")
    author_payload = payload.get("author")
    if not isinstance(author_payload, dict):
        author_payload = {}
    author_id_raw = author_payload.get("id")
    author_id = ""
    if author_id_raw not in (None, ""):
        author_id = validate_snowflake(author_id_raw, label="author_id")
    username = str(author_payload.get("username") or "")
    global_name_raw = author_payload.get("global_name")
    global_name = None if global_name_raw is None else str(global_name_raw)
    discriminator_raw = author_payload.get("discriminator")
    discriminator = (
        None if discriminator_raw is None else str(discriminator_raw)
    )
    content_raw = payload.get("content")
    content = content_raw if isinstance(content_raw, str) else ""
    edited_raw = payload.get("edited_timestamp")
    edited_timestamp_utc: str | None = None
    if edited_raw:
        edited_timestamp_utc = _parse_discord_timestamp(
            edited_raw, label="edited_timestamp"
        ).isoformat().replace("+00:00", "Z")

    record = {
        "id": message_id,
        "channel_id": channel_id,
        "author": {
            "id": author_id,
            "username": username,
            "global_name": global_name,
            "display_name": global_name or username,
            "discriminator": discriminator,
            "bot": bool(author_payload.get("bot", False)),
            "system": bool(author_payload.get("system", False)),
        },
        "timestamp_utc": timestamp.isoformat().replace("+00:00", "Z"),
        "timestamp_local": timestamp.astimezone(local_timezone).isoformat(),
        "edited_timestamp_utc": edited_timestamp_utc,
        "content": content,
        "message_type": payload.get("type"),
    }
    return record, timestamp, author_id


def _secure_directory(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)


def _publish_without_overwrite(temporary: Path, destination: Path) -> None:
    try:
        os.link(temporary, destination)
    except FileExistsError as exc:
        raise DiscordReadOnlyExportError(
            f"既存のexport fileは上書きしません: {destination}"
        ) from exc
    temporary.unlink()


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor: int | None = None
    try:
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            descriptor = None
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        _publish_without_overwrite(temporary, path)
        path.chmod(0o600)
    finally:
        if descriptor is not None:
            os.close(descriptor)
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def export_channel_messages(
    client: DiscordReadOnlyClient,
    *,
    channel_id: str | int,
    start: dt.datetime,
    end: dt.datetime,
    timezone_name: str = DEFAULT_TIMEZONE,
    output_root: Path = DEFAULT_OUTPUT_DIR,
    page_size: int = DEFAULT_PAGE_SIZE,
    progress: Callable[[int, int], None] | None = None,
) -> DiscordExportResult:
    channel = validate_snowflake(channel_id, label="channel_id")
    start_utc = _utc(start, label="start")
    end_utc = _utc(end, label="end")
    if start_utc >= end_utc:
        raise DiscordReadOnlyExportError("start は end より前にしてください。")
    if page_size < 1 or page_size > 100:
        raise DiscordReadOnlyExportError("page_size は1から100の範囲にしてください。")
    local_timezone = timezone_for_name(timezone_name)

    start_local = start_utc.astimezone(local_timezone)
    end_local = end_utc.astimezone(local_timezone)
    range_name = (
        f"{start_local.strftime('%Y%m%dT%H%M%S%z')}--"
        f"{end_local.strftime('%Y%m%dT%H%M%S.%f%z')}"
    )
    export_directory = Path(output_root) / channel / range_name
    _secure_directory(export_directory)
    messages_path = export_directory / "messages.jsonl"
    manifest_path = export_directory / "manifest.json"
    temporary_messages = messages_path.with_name(
        f".{messages_path.name}.{os.getpid()}.tmp"
    )

    descriptor: int | None = None
    page_count = 0
    message_count = 0
    empty_content_count = 0
    author_ids: set[str] = set()
    seen_message_ids: set[str] = set()
    earliest: dt.datetime | None = None
    latest: dt.datetime | None = None
    messages_hash = hashlib.sha256()
    cursor = snowflake_before_datetime(end_utc)
    completed = False

    try:
        descriptor = os.open(
            temporary_messages,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = None
            while True:
                page = client.fetch_message_page(
                    channel,
                    before=cursor,
                    limit=page_size,
                )
                page_count += 1
                if not page:
                    if progress is not None:
                        progress(page_count, message_count)
                    break

                oldest_timestamp: dt.datetime | None = None
                oldest_message_id: str | None = None
                page_message_ids: set[str] = set()
                for payload in page:
                    record, timestamp, author_id = _message_record(
                        payload,
                        channel_id=channel,
                        local_timezone=local_timezone,
                    )
                    message_id = record["id"]
                    if message_id in page_message_ids:
                        raise DiscordReadOnlyExportError(
                            "Discord APIが同じページで重複IDを返しました。"
                        )
                    page_message_ids.add(message_id)
                    if oldest_message_id is None or int(message_id) < int(
                        oldest_message_id
                    ):
                        oldest_message_id = message_id
                    if oldest_timestamp is None or timestamp < oldest_timestamp:
                        oldest_timestamp = timestamp

                    if timestamp >= end_utc or timestamp < start_utc:
                        continue
                    if message_id in seen_message_ids:
                        raise DiscordReadOnlyExportError(
                            "Discord API paginationで重複IDを検出しました。"
                        )
                    seen_message_ids.add(message_id)
                    if author_id:
                        author_ids.add(author_id)
                    if not record["content"]:
                        empty_content_count += 1
                    earliest = timestamp if earliest is None else min(earliest, timestamp)
                    latest = timestamp if latest is None else max(latest, timestamp)
                    encoded = (
                        json.dumps(record, ensure_ascii=False, separators=(",", ":"))
                        + "\n"
                    ).encode("utf-8")
                    handle.write(encoded)
                    messages_hash.update(encoded)
                    message_count += 1

                if progress is not None:
                    progress(page_count, message_count)
                if oldest_timestamp is not None and oldest_timestamp < start_utc:
                    break
                if len(page) < page_size:
                    break
                if oldest_message_id is None or int(oldest_message_id) >= int(cursor):
                    raise DiscordReadOnlyExportError(
                        "Discord API pagination cursor が進みませんでした。"
                    )
                cursor = oldest_message_id

            handle.flush()
            os.fsync(handle.fileno())
        _publish_without_overwrite(temporary_messages, messages_path)
        messages_path.chmod(0o600)
        completed = True
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if not completed:
            try:
                temporary_messages.unlink()
            except FileNotFoundError:
                pass

    result = DiscordExportResult(
        channel_id=channel,
        start_inclusive=start_utc.isoformat().replace("+00:00", "Z"),
        end_exclusive=end_utc.isoformat().replace("+00:00", "Z"),
        timezone=timezone_name,
        message_count=message_count,
        page_count=page_count,
        author_count=len(author_ids),
        empty_content_count=empty_content_count,
        earliest_message_at=(
            earliest.isoformat().replace("+00:00", "Z") if earliest else None
        ),
        latest_message_at=(
            latest.isoformat().replace("+00:00", "Z") if latest else None
        ),
        messages_path=str(messages_path.resolve()),
        manifest_path=str(manifest_path.resolve()),
        messages_sha256=messages_hash.hexdigest(),
    )
    manifest = {
        "schema_version": 1,
        "export": result.to_json_dict(),
        "ordering": "newest_to_oldest",
        "range_semantics": "start_inclusive_end_exclusive",
        "discord_access": {
            "http_methods": ["GET"],
            "endpoint": "/api/v10/channels/{channel_id}/messages",
            "writes_enabled": False,
        },
    }
    _atomic_json(manifest_path, manifest)
    return result


__all__ = [
    "DEFAULT_OUTPUT_DIR",
    "DEFAULT_TIMEZONE",
    "DiscordExportResult",
    "DiscordReadOnlyClient",
    "DiscordReadOnlyExportError",
    "export_channel_messages",
    "parse_datetime",
    "snowflake_before_datetime",
    "timezone_for_name",
    "validate_snowflake",
]
