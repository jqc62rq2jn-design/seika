from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from http_response_limits import ResponseTooLargeError, read_limited_response
from safe_http import safe_urlopen
from json_state_backup import (
    JSON_STATE_MAX_BYTES,
    JsonStateFileTooLargeError,
    read_json_state_text,
)
from local_text_limits import (
    LOCAL_TEXT_MAX_BYTES,
    LocalTextFileTooLargeError,
    read_local_text,
)

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]


STEAM_WEB_API_BASE_URL = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
STEAM_WEB_API_ALLOWED_HOSTS = frozenset({"api.steampowered.com"})
DEFAULT_OUTPUT_DIR = Path("data/steam_friend_playtime")
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_TIMEZONE = "Asia/Tokyo"
DEFAULT_DAEMON_CONFIG_PATH = DEFAULT_OUTPUT_DIR / "daemon_config.json"
DEFAULT_RAW_RETENTION_DAYS = 90
DEFAULT_AGGREGATE_RETENTION_DAYS = 365
REPORT_INDEX_SCHEMA_VERSION = 1
MONTH_LENGTH_DAYS = 30.4375
_SPREADSHEET_FORMULA_PREFIXES = frozenset({"=", "+", "-", "@"})
_SPREADSHEET_CONTROL_PREFIXES = frozenset({"\t", "\r", "\n"})
_CSV_NUL_READ_SENTINEL = "\x01"


class SteamPlaytimeTrackerError(RuntimeError):
    pass


def _read_json_file(path: Path, *, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(read_json_state_text(path, max_bytes=JSON_STATE_MAX_BYTES))
    except FileNotFoundError as exc:
        raise SteamPlaytimeTrackerError(f"{label} が見つかりません: {path}") from exc
    except JsonStateFileTooLargeError as exc:
        raise SteamPlaytimeTrackerError(f"{label} が大きすぎます: {path}") from exc
    except UnicodeDecodeError as exc:
        raise SteamPlaytimeTrackerError(
            f"{label} をUTF-8として読めません: {path}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise SteamPlaytimeTrackerError(
            f"{label} のJSON形式が不正です: {path}: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise SteamPlaytimeTrackerError(f"{label} が辞書ではありません: {path}")
    return payload


@dataclass(frozen=True)
class OwnedGamePlaytime:
    appid: int
    name: str
    playtime_forever: int
    playtime_windows_forever: int
    playtime_mac_forever: int
    playtime_linux_forever: int
    img_icon_url: str = ""
    has_community_visible_stats: bool | None = None

    @classmethod
    def from_api_dict(cls, payload: dict[str, Any]) -> "OwnedGamePlaytime":
        return cls(
            appid=int(payload["appid"]),
            name=str(payload.get("name", "")),
            playtime_forever=int(payload.get("playtime_forever", 0)),
            playtime_windows_forever=int(payload.get("playtime_windows_forever", 0)),
            playtime_mac_forever=int(payload.get("playtime_mac_forever", 0)),
            playtime_linux_forever=int(payload.get("playtime_linux_forever", 0)),
            img_icon_url=str(payload.get("img_icon_url", "")),
            has_community_visible_stats=_coerce_optional_bool(
                payload.get("has_community_visible_stats")
            ),
        )


@dataclass(frozen=True)
class PlaytimeSnapshot:
    steam_id: str
    captured_at: str
    game_count: int
    include_played_free_games: bool
    games: list[OwnedGamePlaytime]

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "steam_id": self.steam_id,
            "captured_at": self.captured_at,
            "game_count": self.game_count,
            "include_played_free_games": self.include_played_free_games,
            "games": [asdict(game) for game in self.games],
        }

    @classmethod
    def from_json_dict(cls, payload: dict[str, Any]) -> "PlaytimeSnapshot":
        games_payload = payload.get("games")
        if not isinstance(games_payload, list):
            raise SteamPlaytimeTrackerError("snapshot の games が不正です。")
        games = [
            OwnedGamePlaytime(
                appid=int(game["appid"]),
                name=str(game.get("name", "")),
                playtime_forever=int(game.get("playtime_forever", 0)),
                playtime_windows_forever=int(game.get("playtime_windows_forever", 0)),
                playtime_mac_forever=int(game.get("playtime_mac_forever", 0)),
                playtime_linux_forever=int(game.get("playtime_linux_forever", 0)),
                img_icon_url=str(game.get("img_icon_url", "")),
                has_community_visible_stats=_coerce_optional_bool(
                    game.get("has_community_visible_stats")
                ),
            )
            for game in games_payload
        ]
        return cls(
            steam_id=str(payload["steam_id"]),
            captured_at=str(payload["captured_at"]),
            game_count=int(payload.get("game_count", len(games))),
            include_played_free_games=bool(
                payload.get("include_played_free_games", False)
            ),
            games=games,
        )


@dataclass(frozen=True)
class GamePlaytimeDelta:
    appid: int
    name: str
    previous_minutes: int
    current_minutes: int
    delta_minutes: int


@dataclass(frozen=True)
class DailyPlaytimeTotal:
    date: str
    delta_minutes: int
    delta_hours: float


@dataclass(frozen=True)
class TrackingSummary:
    steam_id: str
    timezone: str
    first_captured_at: str
    latest_captured_at: str
    elapsed_days: int
    elapsed_months: float
    cumulative_minutes: int
    cumulative_hours: float
    average_daily_minutes: float
    average_daily_hours: float
    average_monthly_minutes: float
    average_monthly_hours: float
    baseline_total_minutes: int
    baseline_total_hours: float
    latest_total_minutes: int
    latest_total_hours: float

    def to_json_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DerivedReports:
    latest_delta: list[GamePlaytimeDelta]
    daily_totals: list[DailyPlaytimeTotal]
    summary: TrackingSummary | None


@dataclass(frozen=True)
class PlaytimeReportIndex:
    schema_version: int
    steam_id: str
    timezone: str
    first_captured_at: str
    baseline_total_minutes: int
    latest_snapshot_filename: str
    latest_snapshot: PlaytimeSnapshot
    cumulative_minutes: int
    daily_minutes: dict[str, int]
    latest_delta: list[GamePlaytimeDelta]

    def to_json_dict(self) -> dict[str, Any]:
        latest_snapshot_payload = {
            "steam_id": self.latest_snapshot.steam_id,
            "captured_at": self.latest_snapshot.captured_at,
            "game_count": self.latest_snapshot.game_count,
            "include_played_free_games": self.latest_snapshot.include_played_free_games,
            "games": [
                {
                    "appid": game.appid,
                    "name": game.name,
                    "playtime_forever": game.playtime_forever,
                }
                for game in self.latest_snapshot.games
            ],
        }
        return {
            "schema_version": self.schema_version,
            "steam_id": self.steam_id,
            "timezone": self.timezone,
            "first_captured_at": self.first_captured_at,
            "baseline_total_minutes": self.baseline_total_minutes,
            "latest_snapshot_filename": self.latest_snapshot_filename,
            "latest_snapshot": latest_snapshot_payload,
            "cumulative_minutes": self.cumulative_minutes,
            "daily_minutes": dict(sorted(self.daily_minutes.items())),
            "latest_previous_minutes": {
                str(item.appid): item.previous_minutes for item in self.latest_delta
            },
        }

    @classmethod
    def from_json_dict(cls, payload: dict[str, Any]) -> "PlaytimeReportIndex":
        schema_version = int(payload.get("schema_version", 0))
        if schema_version != REPORT_INDEX_SCHEMA_VERSION:
            raise SteamPlaytimeTrackerError(
                f"report_index の schema_version が未対応です: {schema_version}"
            )

        latest_snapshot_payload = payload.get("latest_snapshot")
        if not isinstance(latest_snapshot_payload, dict):
            raise SteamPlaytimeTrackerError(
                "report_index の latest_snapshot が不正です。"
            )
        daily_minutes_payload = payload.get("daily_minutes")
        if not isinstance(daily_minutes_payload, dict):
            raise SteamPlaytimeTrackerError(
                "report_index の daily_minutes が不正です。"
            )
        latest_previous_minutes_payload = payload.get("latest_previous_minutes")
        if not isinstance(latest_previous_minutes_payload, dict):
            raise SteamPlaytimeTrackerError(
                "report_index の latest_previous_minutes が不正です。"
            )

        daily_minutes: dict[str, int] = {}
        for date, minutes in daily_minutes_payload.items():
            normalized_date = str(date)
            try:
                dt.date.fromisoformat(normalized_date)
                normalized_minutes = int(minutes)
            except (TypeError, ValueError) as exc:
                raise SteamPlaytimeTrackerError(
                    "report_index の daily_minutes が不正です。"
                ) from exc
            if normalized_minutes < 0:
                raise SteamPlaytimeTrackerError(
                    "report_index の daily_minutes が負数です。"
                )
            daily_minutes[normalized_date] = normalized_minutes

        latest_snapshot = PlaytimeSnapshot.from_json_dict(latest_snapshot_payload)
        latest_delta: list[GamePlaytimeDelta] = []
        try:
            for game in latest_snapshot.games:
                previous_value = latest_previous_minutes_payload.get(str(game.appid))
                if previous_value is None:
                    continue
                previous_minutes = int(previous_value)
                latest_delta.append(
                    GamePlaytimeDelta(
                        appid=game.appid,
                        name=game.name,
                        previous_minutes=previous_minutes,
                        current_minutes=game.playtime_forever,
                        delta_minutes=game.playtime_forever - previous_minutes,
                    )
                )
        except (TypeError, ValueError) as exc:
            raise SteamPlaytimeTrackerError(
                "report_index の latest_previous_minutes が不正です。"
            ) from exc
        latest_delta.sort(
            key=lambda item: (-item.delta_minutes, item.name.casefold(), item.appid)
        )

        steam_id = normalize_steam_id(str(payload.get("steam_id", "")))
        if latest_snapshot.steam_id != steam_id:
            raise SteamPlaytimeTrackerError("report_index の steam_id が一致しません。")
        first_captured_at = str(payload.get("first_captured_at", ""))
        parse_snapshot_timestamp(first_captured_at)
        parse_snapshot_timestamp(latest_snapshot.captured_at)
        baseline_total_minutes = int(payload.get("baseline_total_minutes", -1))
        cumulative_minutes = int(payload.get("cumulative_minutes", -1))
        if baseline_total_minutes < 0 or cumulative_minutes < 0:
            raise SteamPlaytimeTrackerError("report_index の累積値が不正です。")
        latest_snapshot_filename = str(payload.get("latest_snapshot_filename", ""))
        if not latest_snapshot_filename:
            raise SteamPlaytimeTrackerError(
                "report_index の latest_snapshot_filename が空です。"
            )

        return cls(
            schema_version=schema_version,
            steam_id=steam_id,
            timezone=str(payload.get("timezone", "")),
            first_captured_at=first_captured_at,
            baseline_total_minutes=baseline_total_minutes,
            latest_snapshot_filename=latest_snapshot_filename,
            latest_snapshot=latest_snapshot,
            cumulative_minutes=cumulative_minutes,
            daily_minutes=daily_minutes,
            latest_delta=latest_delta,
        )


@dataclass(frozen=True)
class SteamPlaytimeDaemonConfig:
    steam_ids: list[str]
    output_dir: str
    timezone: str
    daily_hour: int
    daily_minute: int
    include_played_free_games: bool = False
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    raw_retention_days: int = DEFAULT_RAW_RETENTION_DAYS
    aggregate_retention_days: int = DEFAULT_AGGREGATE_RETENTION_DAYS

    def to_json_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json_dict(cls, payload: dict[str, Any]) -> "SteamPlaytimeDaemonConfig":
        steam_ids_payload = payload.get("steam_ids")
        if not isinstance(steam_ids_payload, list):
            raise SteamPlaytimeTrackerError("daemon_config の steam_ids が不正です。")
        steam_ids = [normalize_steam_id(str(item)) for item in steam_ids_payload]
        daily_hour = int(payload.get("daily_hour", 3))
        daily_minute = int(payload.get("daily_minute", 0))
        if not (0 <= daily_hour <= 23):
            raise SteamPlaytimeTrackerError(
                "daemon_config の daily_hour は 0-23 の範囲で指定してください。"
            )
        if not (0 <= daily_minute <= 59):
            raise SteamPlaytimeTrackerError(
                "daemon_config の daily_minute は 0-59 の範囲で指定してください。"
            )
        raw_retention_days = _validate_retention_days(
            payload.get("raw_retention_days", DEFAULT_RAW_RETENTION_DAYS),
            label="daemon_config の raw_retention_days",
        )
        aggregate_retention_days = _validate_retention_days(
            payload.get("aggregate_retention_days", DEFAULT_AGGREGATE_RETENTION_DAYS),
            label="daemon_config の aggregate_retention_days",
        )
        return cls(
            steam_ids=steam_ids,
            output_dir=str(payload.get("output_dir", DEFAULT_OUTPUT_DIR)),
            timezone=str(payload.get("timezone", DEFAULT_TIMEZONE)),
            daily_hour=daily_hour,
            daily_minute=daily_minute,
            include_played_free_games=bool(
                payload.get("include_played_free_games", False)
            ),
            timeout_seconds=float(
                payload.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
            ),
            raw_retention_days=raw_retention_days,
            aggregate_retention_days=aggregate_retention_days,
        )


def _coerce_optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def normalize_steam_id(steam_id: str) -> str:
    normalized = steam_id.strip()
    if not normalized or not normalized.isdigit():
        raise SteamPlaytimeTrackerError(
            "steam_id は 64bit の数値文字列で指定してください。"
        )
    return normalized


def _validate_retention_days(value: Any, *, label: str) -> int:
    if isinstance(value, bool):
        raise SteamPlaytimeTrackerError(f"{label} は1以上の整数で指定してください。")
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise SteamPlaytimeTrackerError(
            f"{label} は1以上の整数で指定してください。"
        ) from exc
    if normalized < 1:
        raise SteamPlaytimeTrackerError(f"{label} は1以上の整数で指定してください。")
    return normalized


def resolve_repo_root() -> Path:
    return Path(__file__).resolve().parent


def default_daemon_config_path(repo_root: Path | None = None) -> Path:
    base = repo_root if repo_root is not None else resolve_repo_root()
    return base / DEFAULT_DAEMON_CONFIG_PATH


def get_timezone(timezone_name: str) -> dt.tzinfo:
    if ZoneInfo is None:
        raise SteamPlaytimeTrackerError("zoneinfo が利用できません。")
    try:
        return ZoneInfo(timezone_name)
    except Exception as exc:  # pragma: no cover - zoneinfo backend detail
        raise SteamPlaytimeTrackerError(
            f"不正な timezone です: {timezone_name}"
        ) from exc


def build_get_owned_games_url(
    *,
    api_key: str,
    steam_id: str,
    include_played_free_games: bool,
) -> str:
    params = {
        "key": api_key,
        "steamid": normalize_steam_id(steam_id),
        "include_appinfo": "true",
        "include_played_free_games": "true" if include_played_free_games else "false",
        "format": "json",
    }
    return f"{STEAM_WEB_API_BASE_URL}?{urlencode(params)}"


def load_dotenv_value(dotenv_path: Path, key: str) -> str:
    if not dotenv_path.exists():
        return ""
    try:
        dotenv_text = read_local_text(dotenv_path, max_bytes=LOCAL_TEXT_MAX_BYTES)
    except (OSError, UnicodeDecodeError, LocalTextFileTooLargeError):
        return ""
    for raw_line in dotenv_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        current_key, value = line.split("=", 1)
        if current_key.strip() != key:
            continue
        return value.strip().strip("'").strip('"')
    return ""


def next_scheduled_run_after(
    *,
    now: dt.datetime,
    timezone_name: str,
    hour: int,
    minute: int,
) -> dt.datetime:
    tz = get_timezone(timezone_name)
    localized_now = now.astimezone(tz)
    candidate = localized_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= localized_now:
        candidate += dt.timedelta(days=1)
    return candidate


class SteamOwnedGamesClient:
    def __init__(self, *, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self.timeout_seconds = timeout_seconds

    def fetch_snapshot(
        self,
        *,
        api_key: str,
        steam_id: str,
        include_played_free_games: bool = False,
    ) -> PlaytimeSnapshot:
        normalized_id = normalize_steam_id(steam_id)
        url = build_get_owned_games_url(
            api_key=api_key,
            steam_id=normalized_id,
            include_played_free_games=include_played_free_games,
        )
        payload = self._fetch_json(url)
        response = payload.get("response")
        if not isinstance(response, dict):
            raise SteamPlaytimeTrackerError("Steam API の response が不正です。")

        raw_games = response.get("games") or []
        if not isinstance(raw_games, list):
            raise SteamPlaytimeTrackerError("Steam API の games が不正です。")

        games = [OwnedGamePlaytime.from_api_dict(item) for item in raw_games]
        games.sort(key=lambda game: (game.name.casefold(), game.appid))
        game_count = int(response.get("game_count", len(games)))
        captured_at = (
            dt.datetime.now(dt.timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )
        return PlaytimeSnapshot(
            steam_id=normalized_id,
            captured_at=captured_at,
            game_count=game_count,
            include_played_free_games=include_played_free_games,
            games=games,
        )

    def _fetch_json(self, url: str) -> dict[str, Any]:
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "steam-playtime-tracker/1.0",
            },
        )
        try:
            with safe_urlopen(
                request,
                timeout=self.timeout_seconds,
                allowed_hosts=STEAM_WEB_API_ALLOWED_HOSTS,
            ) as response:
                body = read_limited_response(response, label="steam api response")
        except HTTPError as exc:
            raise SteamPlaytimeTrackerError(
                f"Steam API が HTTP {exc.code} を返しました。"
            ) from exc
        except URLError as exc:
            raise SteamPlaytimeTrackerError(
                f"Steam API への接続に失敗しました: {exc.reason}"
            ) from exc
        except ResponseTooLargeError as exc:
            raise SteamPlaytimeTrackerError("Steam API 応答が大きすぎます。") from exc

        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SteamPlaytimeTrackerError(
                "Steam API 応答の JSON 解析に失敗しました。"
            ) from exc
        if not isinstance(payload, dict):
            raise SteamPlaytimeTrackerError("Steam API 応答が辞書ではありません。")
        return payload


def record_snapshot(
    *,
    snapshot: PlaytimeSnapshot,
    output_dir: Path,
) -> dict[str, Path]:
    profile_dir = output_dir / snapshot.steam_id
    snapshots_dir = profile_dir / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)

    timestamp_slug = snapshot.captured_at.replace(":", "").replace("-", "")
    snapshot_path = snapshots_dir / f"{timestamp_slug}.json"
    latest_path = profile_dir / "latest.json"
    latest_csv_path = profile_dir / "latest.csv"
    history_csv_path = profile_dir / "history.csv"

    snapshot_payload = snapshot.to_json_dict()
    _write_json(snapshot_path, snapshot_payload)
    _write_json(latest_path, snapshot_payload)
    _write_latest_csv(latest_csv_path, snapshot)
    _append_history_csv(history_csv_path, snapshot)

    return {
        "snapshot": snapshot_path,
        "latest": latest_path,
        "latest_csv": latest_csv_path,
        "history_csv": history_csv_path,
    }


def build_derived_reports(
    *,
    snapshots: list[PlaytimeSnapshot],
    timezone_name: str = DEFAULT_TIMEZONE,
) -> DerivedReports:
    if not snapshots:
        return DerivedReports(latest_delta=[], daily_totals=[], summary=None)

    snapshots = sorted(snapshots, key=lambda item: item.captured_at)
    tz = get_timezone(timezone_name)
    latest_delta: list[GamePlaytimeDelta] = []
    daily_minutes: dict[str, int] = defaultdict(int)

    previous_snapshot: PlaytimeSnapshot | None = None
    for current_snapshot in snapshots:
        if previous_snapshot is None:
            previous_snapshot = current_snapshot
            continue
        deltas = compute_game_deltas(previous_snapshot, current_snapshot)
        current_local_date = (
            parse_snapshot_timestamp(current_snapshot.captured_at)
            .astimezone(tz)
            .date()
            .isoformat()
        )
        positive_delta_minutes = 0
        for delta in deltas:
            if delta.delta_minutes > 0:
                positive_delta_minutes += delta.delta_minutes
        daily_minutes[current_local_date] += positive_delta_minutes
        latest_delta = deltas
        previous_snapshot = current_snapshot

    daily_totals = [
        DailyPlaytimeTotal(
            date=date,
            delta_minutes=minutes,
            delta_hours=round(minutes / 60.0, 2),
        )
        for date, minutes in sorted(daily_minutes.items())
    ]
    summary = build_tracking_summary(
        snapshots=snapshots,
        daily_totals=daily_totals,
        timezone_name=timezone_name,
    )
    return DerivedReports(
        latest_delta=latest_delta, daily_totals=daily_totals, summary=summary
    )


def compute_game_deltas(
    previous: PlaytimeSnapshot, current: PlaytimeSnapshot
) -> list[GamePlaytimeDelta]:
    previous_by_appid = {game.appid: game for game in previous.games}
    deltas: list[GamePlaytimeDelta] = []
    for game in current.games:
        previous_game = previous_by_appid.get(game.appid)
        previous_minutes = (
            previous_game.playtime_forever if previous_game is not None else 0
        )
        delta_minutes = game.playtime_forever - previous_minutes
        deltas.append(
            GamePlaytimeDelta(
                appid=game.appid,
                name=game.name,
                previous_minutes=previous_minutes,
                current_minutes=game.playtime_forever,
                delta_minutes=delta_minutes,
            )
        )
    deltas.sort(
        key=lambda item: (-item.delta_minutes, item.name.casefold(), item.appid)
    )
    return deltas


def build_tracking_summary(
    *,
    snapshots: list[PlaytimeSnapshot],
    daily_totals: list[DailyPlaytimeTotal],
    timezone_name: str,
) -> TrackingSummary:
    first_snapshot = snapshots[0]
    latest_snapshot = snapshots[-1]
    first_at = parse_snapshot_timestamp(first_snapshot.captured_at)
    latest_at = parse_snapshot_timestamp(latest_snapshot.captured_at)
    elapsed_days = max(1, (latest_at.date() - first_at.date()).days + 1)
    elapsed_months = max(elapsed_days / MONTH_LENGTH_DAYS, 1.0 / MONTH_LENGTH_DAYS)
    cumulative_minutes = sum(max(item.delta_minutes, 0) for item in daily_totals)
    baseline_total_minutes = sum(game.playtime_forever for game in first_snapshot.games)
    latest_total_minutes = sum(game.playtime_forever for game in latest_snapshot.games)
    average_daily_minutes = cumulative_minutes / elapsed_days
    average_monthly_minutes = cumulative_minutes / elapsed_months
    return TrackingSummary(
        steam_id=latest_snapshot.steam_id,
        timezone=timezone_name,
        first_captured_at=first_snapshot.captured_at,
        latest_captured_at=latest_snapshot.captured_at,
        elapsed_days=elapsed_days,
        elapsed_months=round(elapsed_months, 2),
        cumulative_minutes=cumulative_minutes,
        cumulative_hours=round(cumulative_minutes / 60.0, 2),
        average_daily_minutes=round(average_daily_minutes, 2),
        average_daily_hours=round(average_daily_minutes / 60.0, 2),
        average_monthly_minutes=round(average_monthly_minutes, 2),
        average_monthly_hours=round(average_monthly_minutes / 60.0, 2),
        baseline_total_minutes=baseline_total_minutes,
        baseline_total_hours=round(baseline_total_minutes / 60.0, 2),
        latest_total_minutes=latest_total_minutes,
        latest_total_hours=round(latest_total_minutes / 60.0, 2),
    )


def parse_snapshot_timestamp(value: str) -> dt.datetime:
    normalized = value.replace("Z", "+00:00")
    return dt.datetime.fromisoformat(normalized)


def _new_report_index(
    *,
    snapshot: PlaytimeSnapshot,
    snapshot_filename: str,
    timezone_name: str,
) -> PlaytimeReportIndex:
    return PlaytimeReportIndex(
        schema_version=REPORT_INDEX_SCHEMA_VERSION,
        steam_id=snapshot.steam_id,
        timezone=timezone_name,
        first_captured_at=snapshot.captured_at,
        baseline_total_minutes=sum(game.playtime_forever for game in snapshot.games),
        latest_snapshot_filename=snapshot_filename,
        latest_snapshot=snapshot,
        cumulative_minutes=0,
        daily_minutes={},
        latest_delta=[],
    )


def _advance_report_index(
    *,
    index: PlaytimeReportIndex,
    snapshot: PlaytimeSnapshot,
    snapshot_filename: str,
) -> PlaytimeReportIndex:
    if snapshot.steam_id != index.steam_id:
        raise SteamPlaytimeTrackerError(
            f"snapshot の steam_id が report_index と一致しません: {snapshot.steam_id}"
        )
    if parse_snapshot_timestamp(snapshot.captured_at) <= parse_snapshot_timestamp(
        index.latest_snapshot.captured_at
    ):
        raise SteamPlaytimeTrackerError(
            "未処理snapshotの captured_at が report_index の最新時刻より新しくありません。"
        )

    deltas = compute_game_deltas(index.latest_snapshot, snapshot)
    positive_delta_minutes = sum(max(item.delta_minutes, 0) for item in deltas)
    tz = get_timezone(index.timezone)
    local_date = (
        parse_snapshot_timestamp(snapshot.captured_at).astimezone(tz).date().isoformat()
    )
    daily_minutes = dict(index.daily_minutes)
    daily_minutes[local_date] = (
        daily_minutes.get(local_date, 0) + positive_delta_minutes
    )
    return PlaytimeReportIndex(
        schema_version=index.schema_version,
        steam_id=index.steam_id,
        timezone=index.timezone,
        first_captured_at=index.first_captured_at,
        baseline_total_minutes=index.baseline_total_minutes,
        latest_snapshot_filename=snapshot_filename,
        latest_snapshot=snapshot,
        cumulative_minutes=index.cumulative_minutes + positive_delta_minutes,
        daily_minutes=daily_minutes,
        latest_delta=deltas,
    )


def _trim_report_index(
    *,
    index: PlaytimeReportIndex,
    aggregate_retention_days: int,
) -> PlaytimeReportIndex:
    cutoff = _retention_cutoff_date(
        captured_at=index.latest_snapshot.captured_at,
        timezone_name=index.timezone,
        retention_days=aggregate_retention_days,
    )
    retained_daily_minutes = {
        date: minutes
        for date, minutes in index.daily_minutes.items()
        if dt.date.fromisoformat(date) >= cutoff
    }
    return PlaytimeReportIndex(
        schema_version=index.schema_version,
        steam_id=index.steam_id,
        timezone=index.timezone,
        first_captured_at=index.first_captured_at,
        baseline_total_minutes=index.baseline_total_minutes,
        latest_snapshot_filename=index.latest_snapshot_filename,
        latest_snapshot=index.latest_snapshot,
        cumulative_minutes=index.cumulative_minutes,
        daily_minutes=retained_daily_minutes,
        latest_delta=index.latest_delta,
    )


def _reports_from_index(index: PlaytimeReportIndex) -> DerivedReports:
    daily_totals = [
        DailyPlaytimeTotal(
            date=date,
            delta_minutes=minutes,
            delta_hours=round(minutes / 60.0, 2),
        )
        for date, minutes in sorted(index.daily_minutes.items())
    ]
    first_at = parse_snapshot_timestamp(index.first_captured_at)
    latest_at = parse_snapshot_timestamp(index.latest_snapshot.captured_at)
    elapsed_days = max(1, (latest_at.date() - first_at.date()).days + 1)
    elapsed_months = max(elapsed_days / MONTH_LENGTH_DAYS, 1.0 / MONTH_LENGTH_DAYS)
    average_daily_minutes = index.cumulative_minutes / elapsed_days
    average_monthly_minutes = index.cumulative_minutes / elapsed_months
    latest_total_minutes = sum(
        game.playtime_forever for game in index.latest_snapshot.games
    )
    summary = TrackingSummary(
        steam_id=index.steam_id,
        timezone=index.timezone,
        first_captured_at=index.first_captured_at,
        latest_captured_at=index.latest_snapshot.captured_at,
        elapsed_days=elapsed_days,
        elapsed_months=round(elapsed_months, 2),
        cumulative_minutes=index.cumulative_minutes,
        cumulative_hours=round(index.cumulative_minutes / 60.0, 2),
        average_daily_minutes=round(average_daily_minutes, 2),
        average_daily_hours=round(average_daily_minutes / 60.0, 2),
        average_monthly_minutes=round(average_monthly_minutes, 2),
        average_monthly_hours=round(average_monthly_minutes / 60.0, 2),
        baseline_total_minutes=index.baseline_total_minutes,
        baseline_total_hours=round(index.baseline_total_minutes / 60.0, 2),
        latest_total_minutes=latest_total_minutes,
        latest_total_hours=round(latest_total_minutes / 60.0, 2),
    )
    return DerivedReports(
        latest_delta=index.latest_delta,
        daily_totals=daily_totals,
        summary=summary,
    )


def _build_report_index_from_snapshots(
    *,
    snapshot_paths: list[Path],
    timezone_name: str,
) -> PlaytimeReportIndex | None:
    loaded: list[tuple[Path, PlaytimeSnapshot]] = []
    for path in snapshot_paths:
        payload = _read_json_file(path, label="snapshot")
        loaded.append((path, PlaytimeSnapshot.from_json_dict(payload)))
    if not loaded:
        return None
    loaded.sort(key=lambda item: parse_snapshot_timestamp(item[1].captured_at))
    first_path, first_snapshot = loaded[0]
    index = _new_report_index(
        snapshot=first_snapshot,
        snapshot_filename=first_path.name,
        timezone_name=timezone_name,
    )
    for path, snapshot in loaded[1:]:
        index = _advance_report_index(
            index=index,
            snapshot=snapshot,
            snapshot_filename=path.name,
        )
    return index


def _load_report_index(path: Path) -> PlaytimeReportIndex:
    return PlaytimeReportIndex.from_json_dict(
        _read_json_file(path, label="report_index")
    )


def _retention_cutoff_date(
    *,
    captured_at: str,
    timezone_name: str,
    retention_days: int,
) -> dt.date:
    latest_date = (
        parse_snapshot_timestamp(captured_at)
        .astimezone(get_timezone(timezone_name))
        .date()
    )
    return latest_date - dt.timedelta(days=retention_days - 1)


def _snapshot_timestamp_from_filename(path: Path) -> dt.datetime | None:
    for timestamp_format in (
        "%Y%m%dT%H%M%SZ",
        "%Y%m%dT%H%M%S.%fZ",
        "%Y%m%dT%H%M%S%z",
        "%Y%m%dT%H%M%S.%f%z",
    ):
        try:
            parsed = dt.datetime.strptime(path.stem, timestamp_format)
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed
    return None


def _prune_snapshot_files(
    *,
    snapshots_dir: Path,
    latest_snapshot_filename: str,
    cutoff: dt.date,
    timezone_name: str,
) -> None:
    tz = get_timezone(timezone_name)
    for path in snapshots_dir.glob("*.json"):
        if path.name == latest_snapshot_filename:
            continue
        captured_at = _snapshot_timestamp_from_filename(path)
        if captured_at is None:
            continue
        if captured_at.astimezone(tz).date() < cutoff:
            path.unlink()


def _prune_history_csv(
    *,
    path: Path,
    cutoff: dt.date,
    timezone_name: str,
) -> None:
    if not path.exists():
        return
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tz = get_timezone(timezone_name)
    try:
        with (
            path.open(encoding="utf-8", newline="") as source,
            temp_path.open("w", encoding="utf-8", newline="") as destination,
        ):
            # Python 3.9's csv reader rejects NUL before a legacy row can be
            # neutralized. Preserve its position as another control character;
            # _spreadsheet_safe_text replaces it before the row is rewritten.
            reader = csv.DictReader(
                line.replace("\x00", _CSV_NUL_READ_SENTINEL) for line in source
            )
            if reader.fieldnames != _csv_fieldnames():
                raise SteamPlaytimeTrackerError(
                    f"history.csv のheaderが不正です: {path}"
                )
            writer = csv.DictWriter(destination, fieldnames=reader.fieldnames)
            writer.writeheader()
            for row in reader:
                try:
                    captured_date = (
                        parse_snapshot_timestamp(row["captured_at"])
                        .astimezone(tz)
                        .date()
                    )
                except (KeyError, TypeError, ValueError):
                    # 自動生成外の行は、誤削除を避けるため保持する。
                    writer.writerow(_sanitize_game_csv_row(row))
                    continue
                if captured_date >= cutoff:
                    writer.writerow(_sanitize_game_csv_row(row))
        temp_path.replace(path)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def update_reports_for_steam_id(
    *,
    steam_id: str,
    output_dir: Path,
    timezone_name: str = DEFAULT_TIMEZONE,
    raw_retention_days: int = DEFAULT_RAW_RETENTION_DAYS,
    aggregate_retention_days: int = DEFAULT_AGGREGATE_RETENTION_DAYS,
) -> dict[str, Path]:
    normalized_steam_id = normalize_steam_id(steam_id)
    raw_retention_days = _validate_retention_days(
        raw_retention_days,
        label="raw_retention_days",
    )
    aggregate_retention_days = _validate_retention_days(
        aggregate_retention_days,
        label="aggregate_retention_days",
    )
    profile_dir = output_dir / normalized_steam_id
    snapshots_dir = profile_dir / "snapshots"
    snapshot_paths = (
        sorted(snapshots_dir.glob("*.json")) if snapshots_dir.exists() else []
    )
    report_index_path = profile_dir / "report_index.json"

    if report_index_path.exists():
        index = _load_report_index(report_index_path)
        if index.steam_id != normalized_steam_id:
            raise SteamPlaytimeTrackerError(
                "report_index の steam_id が対象profileと一致しません。"
            )
        if index.timezone != timezone_name:
            raise SteamPlaytimeTrackerError(
                "report_index 作成後は timezone を変更できません。"
                "保持済みの全snapshotからindexを再構築してください。"
            )
        new_snapshot_paths = [
            path
            for path in snapshot_paths
            if path.name > index.latest_snapshot_filename
        ]
        for path in new_snapshot_paths:
            snapshot = PlaytimeSnapshot.from_json_dict(
                _read_json_file(path, label="snapshot")
            )
            index = _advance_report_index(
                index=index,
                snapshot=snapshot,
                snapshot_filename=path.name,
            )
    else:
        index = _build_report_index_from_snapshots(
            snapshot_paths=snapshot_paths,
            timezone_name=timezone_name,
        )

    latest_delta_path = profile_dir / "latest_delta.csv"
    daily_totals_path = profile_dir / "daily_totals.csv"
    summary_path = profile_dir / "summary.json"

    if index is None:
        reports = DerivedReports(latest_delta=[], daily_totals=[], summary=None)
    else:
        index = _trim_report_index(
            index=index,
            aggregate_retention_days=aggregate_retention_days,
        )
        reports = _reports_from_index(index)
        _write_json(report_index_path, index.to_json_dict())

    profile_dir.mkdir(parents=True, exist_ok=True)
    _write_latest_delta_csv(latest_delta_path, reports.latest_delta)
    _write_daily_totals_csv(daily_totals_path, reports.daily_totals)
    if reports.summary is not None:
        _write_json(summary_path, reports.summary.to_json_dict())

    if index is not None:
        raw_cutoff = _retention_cutoff_date(
            captured_at=index.latest_snapshot.captured_at,
            timezone_name=timezone_name,
            retention_days=raw_retention_days,
        )
        _prune_snapshot_files(
            snapshots_dir=snapshots_dir,
            latest_snapshot_filename=index.latest_snapshot_filename,
            cutoff=raw_cutoff,
            timezone_name=timezone_name,
        )
        _prune_history_csv(
            path=profile_dir / "history.csv",
            cutoff=raw_cutoff,
            timezone_name=timezone_name,
        )

    return {
        "report_index_json": report_index_path,
        "latest_delta_csv": latest_delta_path,
        "daily_totals_csv": daily_totals_path,
        "summary_json": summary_path,
    }


def write_daemon_config(
    *,
    path: Path,
    config: SteamPlaytimeDaemonConfig,
) -> None:
    _write_json(path, config.to_json_dict())


def load_daemon_config(path: Path) -> SteamPlaytimeDaemonConfig:
    payload = _read_json_file(path, label="daemon_config")
    return SteamPlaytimeDaemonConfig.from_json_dict(payload)


def load_snapshots(snapshots_dir: Path) -> list[PlaytimeSnapshot]:
    if not snapshots_dir.exists():
        return []
    snapshots: list[PlaytimeSnapshot] = []
    for path in sorted(snapshots_dir.glob("*.json")):
        payload = _read_json_file(path, label="snapshot")
        snapshots.append(PlaytimeSnapshot.from_json_dict(payload))
    return snapshots


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(path)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def _write_latest_csv(path: Path, snapshot: PlaytimeSnapshot) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_csv_fieldnames())
        writer.writeheader()
        for game in snapshot.games:
            writer.writerow(_game_row(snapshot, game))


def _append_history_csv(path: Path, snapshot: PlaytimeSnapshot) -> None:
    write_header = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_csv_fieldnames())
        if write_header:
            writer.writeheader()
        for game in snapshot.games:
            writer.writerow(_game_row(snapshot, game))


def _write_latest_delta_csv(path: Path, deltas: list[GamePlaytimeDelta]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "appid",
                "name",
                "previous_minutes",
                "current_minutes",
                "delta_minutes",
                "delta_hours",
            ],
        )
        writer.writeheader()
        for delta in deltas:
            writer.writerow(
                {
                    "appid": delta.appid,
                    "name": _spreadsheet_safe_text(delta.name),
                    "previous_minutes": delta.previous_minutes,
                    "current_minutes": delta.current_minutes,
                    "delta_minutes": delta.delta_minutes,
                    "delta_hours": round(delta.delta_minutes / 60.0, 2),
                }
            )


def _write_daily_totals_csv(path: Path, daily_totals: list[DailyPlaytimeTotal]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["date", "delta_minutes", "delta_hours"]
        )
        writer.writeheader()
        for item in daily_totals:
            writer.writerow(
                {
                    "date": item.date,
                    "delta_minutes": item.delta_minutes,
                    "delta_hours": item.delta_hours,
                }
            )


def _csv_fieldnames() -> list[str]:
    return [
        "captured_at",
        "steam_id",
        "appid",
        "name",
        "playtime_forever",
        "playtime_windows_forever",
        "playtime_mac_forever",
        "playtime_linux_forever",
        "img_icon_url",
        "has_community_visible_stats",
    ]


def _spreadsheet_safe_text(value: str) -> str:
    text = str(value or "")
    if not text:
        return text

    first_effective_index = 0
    while first_effective_index < len(text):
        character = text[first_effective_index]
        if not character.isspace() and not unicodedata.category(character).startswith("C"):
            break
        first_effective_index += 1

    first_effective = (
        text[first_effective_index] if first_effective_index < len(text) else ""
    )
    display_text = "".join(
        "\ufffd" if unicodedata.category(character) == "Cc" else character
        for character in text
    )
    if (
        text[0] in _SPREADSHEET_FORMULA_PREFIXES
        or text[0] in _SPREADSHEET_CONTROL_PREFIXES
        or first_effective in _SPREADSHEET_FORMULA_PREFIXES
    ):
        return f"'{display_text}"
    return display_text


def _sanitize_game_csv_row(row: dict[str, Any]) -> dict[str, Any]:
    sanitized = dict(row)
    for field_name in ("name", "img_icon_url"):
        if field_name in sanitized:
            sanitized[field_name] = _spreadsheet_safe_text(
                str(sanitized[field_name] or "")
            )
    return sanitized


def _game_row(snapshot: PlaytimeSnapshot, game: OwnedGamePlaytime) -> dict[str, Any]:
    return _sanitize_game_csv_row(
        {
            "captured_at": snapshot.captured_at,
            "steam_id": snapshot.steam_id,
            "appid": game.appid,
            "name": game.name,
            "playtime_forever": game.playtime_forever,
            "playtime_windows_forever": game.playtime_windows_forever,
            "playtime_mac_forever": game.playtime_mac_forever,
            "playtime_linux_forever": game.playtime_linux_forever,
            "img_icon_url": game.img_icon_url,
            "has_community_visible_stats": game.has_community_visible_stats,
        }
    )


def parse_steam_ids(raw: str) -> list[str]:
    values = [
        normalize_steam_id(part)
        for part in raw.replace("\n", ",").split(",")
        if part.strip()
    ]
    if not values:
        raise SteamPlaytimeTrackerError("steam_id が 1 件も指定されていません。")
    return list(dict.fromkeys(values))


def run_collection(
    *,
    api_key: str,
    steam_ids: list[str],
    output_dir: Path,
    include_played_free_games: bool = False,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    timezone_name: str = DEFAULT_TIMEZONE,
    raw_retention_days: int = DEFAULT_RAW_RETENTION_DAYS,
    aggregate_retention_days: int = DEFAULT_AGGREGATE_RETENTION_DAYS,
) -> list[dict[str, Any]]:
    raw_retention_days = _validate_retention_days(
        raw_retention_days,
        label="raw_retention_days",
    )
    aggregate_retention_days = _validate_retention_days(
        aggregate_retention_days,
        label="aggregate_retention_days",
    )
    client = SteamOwnedGamesClient(timeout_seconds=timeout_seconds)
    results: list[dict[str, Any]] = []
    for steam_id in steam_ids:
        snapshot = client.fetch_snapshot(
            api_key=api_key,
            steam_id=steam_id,
            include_played_free_games=include_played_free_games,
        )
        written = record_snapshot(snapshot=snapshot, output_dir=output_dir)
        reports = update_reports_for_steam_id(
            steam_id=snapshot.steam_id,
            output_dir=output_dir,
            timezone_name=timezone_name,
            raw_retention_days=raw_retention_days,
            aggregate_retention_days=aggregate_retention_days,
        )
        summary_payload: dict[str, Any] | None = None
        summary_path = reports["summary_json"]
        if summary_path.exists():
            summary_payload = _read_json_file(summary_path, label="summary")
        results.append(
            {
                "steam_id": snapshot.steam_id,
                "snapshot": snapshot,
                "written": written,
                "reports": reports,
                "summary": summary_payload,
            }
        )
    return results


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Steam フレンドの所持ゲームプレイ時間をスナップショット保存します。",
    )
    parser.add_argument("steam_ids", nargs="+", help="記録対象の SteamID64")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(
            os.getenv("STEAM_PLAYTIME_TRACKER_OUTPUT_DIR", DEFAULT_OUTPUT_DIR)
        ),
        help=f"保存先ディレクトリ（default: {DEFAULT_OUTPUT_DIR}）",
    )
    parser.add_argument(
        "--include-played-free-games",
        action="store_true",
        default=os.getenv(
            "STEAM_PLAYTIME_TRACKER_INCLUDE_PLAYED_FREE_GAMES", ""
        ).lower()
        == "true",
        help="プレイした無料ゲームも含めて記録します。",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=float(
            os.getenv(
                "STEAM_PLAYTIME_TRACKER_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)
            )
        ),
        help=f"HTTP timeout 秒数（default: {DEFAULT_TIMEOUT_SECONDS}）",
    )
    parser.add_argument(
        "--timezone",
        default=os.getenv("STEAM_PLAYTIME_TRACKER_TIMEZONE", DEFAULT_TIMEZONE),
        help=f"日次集計に使う timezone（default: {DEFAULT_TIMEZONE}）",
    )
    parser.add_argument(
        "--raw-retention-days",
        type=int,
        default=int(
            os.getenv(
                "STEAM_PLAYTIME_TRACKER_RAW_RETENTION_DAYS",
                str(DEFAULT_RAW_RETENTION_DAYS),
            )
        ),
        help=f"snapshot JSON と history.csv の保持日数（default: {DEFAULT_RAW_RETENTION_DAYS}）",
    )
    parser.add_argument(
        "--aggregate-retention-days",
        type=int,
        default=int(
            os.getenv(
                "STEAM_PLAYTIME_TRACKER_AGGREGATE_RETENTION_DAYS",
                str(DEFAULT_AGGREGATE_RETENTION_DAYS),
            )
        ),
        help=f"daily_totals の保持日数（default: {DEFAULT_AGGREGATE_RETENTION_DAYS}）",
    )
    return parser


def _reject_cli_secret_arguments(
    parser: argparse.ArgumentParser,
    argv: list[str],
) -> None:
    if any(
        argument == "--api-key" or argument.startswith("--api-key=")
        for argument in argv
    ):
        parser.error(
            "--api-key は秘密情報をprocess argvへ露出するため廃止しました。"
            "STEAM_WEB_API_KEY を使用してください。"
        )


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    effective_argv = list(sys.argv[1:] if argv is None else argv)
    _reject_cli_secret_arguments(parser, effective_argv)
    args = parser.parse_args(effective_argv)

    api_key = (os.getenv("STEAM_WEB_API_KEY") or "").strip()
    if not api_key:
        parser.error("STEAM_WEB_API_KEY が必要です。")
    if args.raw_retention_days < 1:
        parser.error("--raw-retention-days は1以上で指定してください。")
    if args.aggregate_retention_days < 1:
        parser.error("--aggregate-retention-days は1以上で指定してください。")

    results = run_collection(
        api_key=api_key,
        steam_ids=[normalize_steam_id(steam_id) for steam_id in args.steam_ids],
        output_dir=args.output_dir,
        include_played_free_games=args.include_played_free_games,
        timeout_seconds=args.timeout_seconds,
        timezone_name=args.timezone,
        raw_retention_days=args.raw_retention_days,
        aggregate_retention_days=args.aggregate_retention_days,
    )
    for result in results:
        summary = result["summary"] or {}
        print(
            f"{result['steam_id']}: {result['snapshot'].game_count} games -> "
            f"{result['written']['snapshot']} "
            f"(tracked_total_hours={summary.get('cumulative_hours', 0)} "
            f"avg_daily_hours={summary.get('average_daily_hours', 0)})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
