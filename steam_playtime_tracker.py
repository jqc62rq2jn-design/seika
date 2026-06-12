from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from http_response_limits import ResponseTooLargeError, read_limited_response
from json_state_backup import JSON_STATE_MAX_BYTES, JsonStateFileTooLargeError, read_json_state_text
from local_text_limits import LOCAL_TEXT_MAX_BYTES, LocalTextFileTooLargeError, read_local_text

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]


STEAM_WEB_API_BASE_URL = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
DEFAULT_OUTPUT_DIR = Path("data/steam_friend_playtime")
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_TIMEZONE = "Asia/Tokyo"
DEFAULT_DAEMON_CONFIG_PATH = DEFAULT_OUTPUT_DIR / "daemon_config.json"
MONTH_LENGTH_DAYS = 30.4375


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
        raise SteamPlaytimeTrackerError(f"{label} をUTF-8として読めません: {path}") from exc
    except json.JSONDecodeError as exc:
        raise SteamPlaytimeTrackerError(f"{label} のJSON形式が不正です: {path}: {exc}") from exc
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
            has_community_visible_stats=_coerce_optional_bool(payload.get("has_community_visible_stats")),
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
                has_community_visible_stats=_coerce_optional_bool(game.get("has_community_visible_stats")),
            )
            for game in games_payload
        ]
        return cls(
            steam_id=str(payload["steam_id"]),
            captured_at=str(payload["captured_at"]),
            game_count=int(payload.get("game_count", len(games))),
            include_played_free_games=bool(payload.get("include_played_free_games", False)),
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
class SteamPlaytimeDaemonConfig:
    steam_ids: list[str]
    output_dir: str
    timezone: str
    daily_hour: int
    daily_minute: int
    include_played_free_games: bool = False
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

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
            raise SteamPlaytimeTrackerError("daemon_config の daily_hour は 0-23 の範囲で指定してください。")
        if not (0 <= daily_minute <= 59):
            raise SteamPlaytimeTrackerError("daemon_config の daily_minute は 0-59 の範囲で指定してください。")
        return cls(
            steam_ids=steam_ids,
            output_dir=str(payload.get("output_dir", DEFAULT_OUTPUT_DIR)),
            timezone=str(payload.get("timezone", DEFAULT_TIMEZONE)),
            daily_hour=daily_hour,
            daily_minute=daily_minute,
            include_played_free_games=bool(payload.get("include_played_free_games", False)),
            timeout_seconds=float(payload.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)),
        )


def _coerce_optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def normalize_steam_id(steam_id: str) -> str:
    normalized = steam_id.strip()
    if not normalized or not normalized.isdigit():
        raise SteamPlaytimeTrackerError("steam_id は 64bit の数値文字列で指定してください。")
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
        raise SteamPlaytimeTrackerError(f"不正な timezone です: {timezone_name}") from exc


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
        captured_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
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
            with urlopen(request, timeout=self.timeout_seconds) as response:
                body = read_limited_response(response, label="steam api response")
        except HTTPError as exc:
            raise SteamPlaytimeTrackerError(f"Steam API が HTTP {exc.code} を返しました。") from exc
        except URLError as exc:
            raise SteamPlaytimeTrackerError(f"Steam API への接続に失敗しました: {exc.reason}") from exc
        except ResponseTooLargeError as exc:
            raise SteamPlaytimeTrackerError("Steam API 応答が大きすぎます。") from exc

        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SteamPlaytimeTrackerError("Steam API 応答の JSON 解析に失敗しました。") from exc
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
        current_local_date = parse_snapshot_timestamp(current_snapshot.captured_at).astimezone(tz).date().isoformat()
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
    return DerivedReports(latest_delta=latest_delta, daily_totals=daily_totals, summary=summary)


def compute_game_deltas(previous: PlaytimeSnapshot, current: PlaytimeSnapshot) -> list[GamePlaytimeDelta]:
    previous_by_appid = {game.appid: game for game in previous.games}
    deltas: list[GamePlaytimeDelta] = []
    for game in current.games:
        previous_game = previous_by_appid.get(game.appid)
        previous_minutes = previous_game.playtime_forever if previous_game is not None else 0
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
    deltas.sort(key=lambda item: (-item.delta_minutes, item.name.casefold(), item.appid))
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
        baseline_total_hours=round(baseline_total_minutes / 60.0, 2),
        latest_total_minutes=latest_total_minutes,
        latest_total_hours=round(latest_total_minutes / 60.0, 2),
    )


def parse_snapshot_timestamp(value: str) -> dt.datetime:
    normalized = value.replace("Z", "+00:00")
    return dt.datetime.fromisoformat(normalized)


def update_reports_for_steam_id(
    *,
    steam_id: str,
    output_dir: Path,
    timezone_name: str = DEFAULT_TIMEZONE,
) -> dict[str, Path]:
    profile_dir = output_dir / normalize_steam_id(steam_id)
    snapshots = load_snapshots(profile_dir / "snapshots")
    reports = build_derived_reports(snapshots=snapshots, timezone_name=timezone_name)

    latest_delta_path = profile_dir / "latest_delta.csv"
    daily_totals_path = profile_dir / "daily_totals.csv"
    summary_path = profile_dir / "summary.json"

    _write_latest_delta_csv(latest_delta_path, reports.latest_delta)
    _write_daily_totals_csv(daily_totals_path, reports.daily_totals)
    if reports.summary is not None:
        _write_json(summary_path, reports.summary.to_json_dict())

    return {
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
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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
            fieldnames=["appid", "name", "previous_minutes", "current_minutes", "delta_minutes", "delta_hours"],
        )
        writer.writeheader()
        for delta in deltas:
            writer.writerow(
                {
                    "appid": delta.appid,
                    "name": delta.name,
                    "previous_minutes": delta.previous_minutes,
                    "current_minutes": delta.current_minutes,
                    "delta_minutes": delta.delta_minutes,
                    "delta_hours": round(delta.delta_minutes / 60.0, 2),
                }
            )


def _write_daily_totals_csv(path: Path, daily_totals: list[DailyPlaytimeTotal]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["date", "delta_minutes", "delta_hours"])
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


def _game_row(snapshot: PlaytimeSnapshot, game: OwnedGamePlaytime) -> dict[str, Any]:
    return {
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


def parse_steam_ids(raw: str) -> list[str]:
    values = [normalize_steam_id(part) for part in raw.replace("\n", ",").split(",") if part.strip()]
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
) -> list[dict[str, Any]]:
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
        "--api-key",
        default=os.getenv("STEAM_WEB_API_KEY", ""),
        help="Steam Web API key。未指定時は STEAM_WEB_API_KEY を使います。",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(os.getenv("STEAM_PLAYTIME_TRACKER_OUTPUT_DIR", DEFAULT_OUTPUT_DIR)),
        help=f"保存先ディレクトリ（default: {DEFAULT_OUTPUT_DIR}）",
    )
    parser.add_argument(
        "--include-played-free-games",
        action="store_true",
        default=os.getenv("STEAM_PLAYTIME_TRACKER_INCLUDE_PLAYED_FREE_GAMES", "").lower() == "true",
        help="プレイした無料ゲームも含めて記録します。",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=float(os.getenv("STEAM_PLAYTIME_TRACKER_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))),
        help=f"HTTP timeout 秒数（default: {DEFAULT_TIMEOUT_SECONDS}）",
    )
    parser.add_argument(
        "--timezone",
        default=os.getenv("STEAM_PLAYTIME_TRACKER_TIMEZONE", DEFAULT_TIMEZONE),
        help=f"日次集計に使う timezone（default: {DEFAULT_TIMEZONE}）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    api_key = args.api_key.strip()
    if not api_key:
        parser.error("--api-key または STEAM_WEB_API_KEY が必要です。")

    results = run_collection(
        api_key=api_key,
        steam_ids=[normalize_steam_id(steam_id) for steam_id in args.steam_ids],
        output_dir=args.output_dir,
        include_played_free_games=args.include_played_free_games,
        timeout_seconds=args.timeout_seconds,
        timezone_name=args.timezone,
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
