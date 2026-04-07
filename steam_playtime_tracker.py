from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


STEAM_WEB_API_BASE_URL = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
DEFAULT_OUTPUT_DIR = Path("data/steam_friend_playtime")
DEFAULT_TIMEOUT_SECONDS = 30.0


class SteamPlaytimeTrackerError(RuntimeError):
    pass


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


def _coerce_optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def normalize_steam_id(steam_id: str) -> str:
    normalized = steam_id.strip()
    if not normalized or not normalized.isdigit():
        raise SteamPlaytimeTrackerError("steam_id は 64bit の数値文字列で指定してください。")
    return normalized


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
                body = response.read()
        except HTTPError as exc:
            raise SteamPlaytimeTrackerError(f"Steam API が HTTP {exc.code} を返しました。") from exc
        except URLError as exc:
            raise SteamPlaytimeTrackerError(f"Steam API への接続に失敗しました: {exc.reason}") from exc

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
        default=DEFAULT_OUTPUT_DIR,
        help=f"保存先ディレクトリ（default: {DEFAULT_OUTPUT_DIR}）",
    )
    parser.add_argument(
        "--include-played-free-games",
        action="store_true",
        help="プレイした無料ゲームも含めて記録します。",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"HTTP timeout 秒数（default: {DEFAULT_TIMEOUT_SECONDS}）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    api_key = args.api_key.strip()
    if not api_key:
        parser.error("--api-key または STEAM_WEB_API_KEY が必要です。")

    client = SteamOwnedGamesClient(timeout_seconds=args.timeout_seconds)
    for steam_id in args.steam_ids:
        snapshot = client.fetch_snapshot(
            api_key=api_key,
            steam_id=steam_id,
            include_played_free_games=args.include_played_free_games,
        )
        written = record_snapshot(snapshot=snapshot, output_dir=args.output_dir)
        print(
            f"{snapshot.steam_id}: {snapshot.game_count} games -> "
            f"{written['snapshot']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
