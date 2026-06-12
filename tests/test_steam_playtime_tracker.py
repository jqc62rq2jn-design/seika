from __future__ import annotations

import csv
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from steam_playtime_tracker import (
    DEFAULT_DAEMON_CONFIG_PATH,
    OwnedGamePlaytime,
    PlaytimeSnapshot,
    SteamPlaytimeDaemonConfig,
    SteamOwnedGamesClient,
    SteamPlaytimeTrackerError,
    build_derived_reports,
    build_get_owned_games_url,
    default_daemon_config_path,
    load_daemon_config,
    load_snapshots,
    load_dotenv_value,
    main,
    next_scheduled_run_after,
    parse_steam_ids,
    record_snapshot,
    update_reports_for_steam_id,
    write_daemon_config,
)


class SteamPlaytimeTrackerTests(unittest.TestCase):
    def test_build_get_owned_games_url_includes_expected_params(self) -> None:
        url = build_get_owned_games_url(
            api_key="secret",
            steam_id="76561198000000000",
            include_played_free_games=True,
        )

        self.assertIn("https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/", url)
        self.assertIn("key=secret", url)
        self.assertIn("steamid=76561198000000000", url)
        self.assertIn("include_appinfo=true", url)
        self.assertIn("include_played_free_games=true", url)
        self.assertIn("format=json", url)

    def test_fetch_snapshot_parses_games(self) -> None:
        payload = {
            "response": {
                "game_count": 2,
                "games": [
                    {"appid": 20, "name": "Team Fortress Classic", "playtime_forever": 10},
                    {
                        "appid": 10,
                        "name": "Counter-Strike",
                        "playtime_forever": 20,
                        "playtime_windows_forever": 15,
                        "playtime_mac_forever": 5,
                        "playtime_linux_forever": 0,
                    },
                ],
            }
        }

        client = SteamOwnedGamesClient()
        with patch.object(client, "_fetch_json", return_value=payload):
            snapshot = client.fetch_snapshot(
                api_key="secret",
                steam_id="76561198000000000",
                include_played_free_games=False,
            )

        self.assertEqual(snapshot.steam_id, "76561198000000000")
        self.assertEqual(snapshot.game_count, 2)
        self.assertEqual([game.appid for game in snapshot.games], [10, 20])
        self.assertEqual(snapshot.games[0].playtime_windows_forever, 15)

    def test_fetch_snapshot_rejects_invalid_steam_id(self) -> None:
        client = SteamOwnedGamesClient()
        with self.assertRaises(SteamPlaytimeTrackerError):
            client.fetch_snapshot(api_key="secret", steam_id="not-a-number")

    def test_record_snapshot_writes_json_and_csv_outputs(self) -> None:
        snapshot = PlaytimeSnapshot(
            steam_id="76561198000000000",
            captured_at="2026-04-07T00:00:00Z",
            game_count=1,
            include_played_free_games=False,
            games=[
                OwnedGamePlaytime(
                    appid=10,
                    name="Counter-Strike",
                    playtime_forever=20,
                    playtime_windows_forever=15,
                    playtime_mac_forever=5,
                    playtime_linux_forever=0,
                )
            ],
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            written = record_snapshot(snapshot=snapshot, output_dir=Path(tmp_dir))
            latest_json = json.loads(written["latest"].read_text(encoding="utf-8"))
            self.assertEqual(latest_json["steam_id"], "76561198000000000")
            self.assertEqual(latest_json["games"][0]["appid"], 10)

            with written["latest_csv"].open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["name"], "Counter-Strike")

            with written["history_csv"].open(encoding="utf-8", newline="") as handle:
                history_rows = list(csv.DictReader(handle))
            self.assertEqual(len(history_rows), 1)
            self.assertEqual(history_rows[0]["captured_at"], "2026-04-07T00:00:00Z")

    def test_build_derived_reports_computes_daily_and_summary(self) -> None:
        snapshots = [
            PlaytimeSnapshot(
                steam_id="76561198000000000",
                captured_at="2026-04-07T00:00:00Z",
                game_count=1,
                include_played_free_games=False,
                games=[
                    OwnedGamePlaytime(
                        appid=10,
                        name="Counter-Strike",
                        playtime_forever=120,
                        playtime_windows_forever=120,
                        playtime_mac_forever=0,
                        playtime_linux_forever=0,
                    )
                ],
            ),
            PlaytimeSnapshot(
                steam_id="76561198000000000",
                captured_at="2026-04-08T00:00:00Z",
                game_count=1,
                include_played_free_games=False,
                games=[
                    OwnedGamePlaytime(
                        appid=10,
                        name="Counter-Strike",
                        playtime_forever=180,
                        playtime_windows_forever=180,
                        playtime_mac_forever=0,
                        playtime_linux_forever=0,
                    )
                ],
            ),
            PlaytimeSnapshot(
                steam_id="76561198000000000",
                captured_at="2026-04-09T00:00:00Z",
                game_count=2,
                include_played_free_games=False,
                games=[
                    OwnedGamePlaytime(
                        appid=10,
                        name="Counter-Strike",
                        playtime_forever=210,
                        playtime_windows_forever=210,
                        playtime_mac_forever=0,
                        playtime_linux_forever=0,
                    ),
                    OwnedGamePlaytime(
                        appid=20,
                        name="Team Fortress Classic",
                        playtime_forever=45,
                        playtime_windows_forever=45,
                        playtime_mac_forever=0,
                        playtime_linux_forever=0,
                    ),
                ],
            ),
        ]

        reports = build_derived_reports(snapshots=snapshots, timezone_name="Asia/Tokyo")

        self.assertEqual([item.date for item in reports.daily_totals], ["2026-04-08", "2026-04-09"])
        self.assertEqual([item.delta_minutes for item in reports.daily_totals], [60, 75])
        self.assertIsNotNone(reports.summary)
        assert reports.summary is not None
        self.assertEqual(reports.summary.cumulative_minutes, 135)
        self.assertEqual(reports.summary.elapsed_days, 3)
        self.assertAlmostEqual(reports.summary.average_daily_minutes, 45.0)
        self.assertEqual(reports.summary.baseline_total_hours, 2.0)
        self.assertEqual(reports.latest_delta[0].appid, 20)
        self.assertEqual(reports.latest_delta[0].delta_minutes, 45)

    def test_update_reports_for_steam_id_writes_summary_outputs(self) -> None:
        snapshots = [
            PlaytimeSnapshot(
                steam_id="76561198000000000",
                captured_at="2026-04-07T00:00:00Z",
                game_count=1,
                include_played_free_games=False,
                games=[
                    OwnedGamePlaytime(
                        appid=10,
                        name="Counter-Strike",
                        playtime_forever=120,
                        playtime_windows_forever=120,
                        playtime_mac_forever=0,
                        playtime_linux_forever=0,
                    )
                ],
            ),
            PlaytimeSnapshot(
                steam_id="76561198000000000",
                captured_at="2026-04-08T00:00:00Z",
                game_count=1,
                include_played_free_games=False,
                games=[
                    OwnedGamePlaytime(
                        appid=10,
                        name="Counter-Strike",
                        playtime_forever=180,
                        playtime_windows_forever=180,
                        playtime_mac_forever=0,
                        playtime_linux_forever=0,
                    )
                ],
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            for snapshot in snapshots:
                record_snapshot(snapshot=snapshot, output_dir=base)

            paths = update_reports_for_steam_id(
                steam_id="76561198000000000",
                output_dir=base,
                timezone_name="Asia/Tokyo",
            )

            summary = json.loads(paths["summary_json"].read_text(encoding="utf-8"))
            self.assertEqual(summary["cumulative_minutes"], 60)
            self.assertEqual(summary["average_daily_minutes"], 30.0)
            self.assertEqual(summary["baseline_total_hours"], 2.0)

            with paths["daily_totals_csv"].open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["delta_minutes"], "60")

            with paths["latest_delta_csv"].open(encoding="utf-8", newline="") as handle:
                delta_rows = list(csv.DictReader(handle))
            self.assertEqual(delta_rows[0]["delta_minutes"], "60")

    def test_main_uses_env_api_key(self) -> None:
        snapshot = PlaytimeSnapshot(
            steam_id="76561198000000000",
            captured_at="2026-04-07T00:00:00Z",
            game_count=0,
            include_played_free_games=False,
            games=[],
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch("steam_playtime_tracker.SteamOwnedGamesClient.fetch_snapshot", return_value=snapshot) as fetch:
                exit_code = main(
                    [
                        "76561198000000000",
                        "--output-dir",
                        tmp_dir,
                        "--api-key",
                        "secret",
                    ]
                )

        self.assertEqual(exit_code, 0)
        fetch.assert_called_once()

    def test_parse_steam_ids(self) -> None:
        steam_ids = parse_steam_ids("76561198000000000, 76561198000000001\n76561198000000000")
        self.assertEqual(steam_ids, ["76561198000000000", "76561198000000001"])

    def test_next_scheduled_run_after(self) -> None:
        now = dt.datetime(2026, 4, 7, 12, 0, tzinfo=dt.timezone.utc)
        next_run = next_scheduled_run_after(
            now=now,
            timezone_name="Asia/Tokyo",
            hour=3,
            minute=0,
        )
        self.assertEqual(next_run.isoformat(), "2026-04-08T03:00:00+09:00")

    def test_load_dotenv_value(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            dotenv_path = Path(tmp_dir) / ".env"
            dotenv_path.write_text("FOO=bar\nSTEAM_WEB_API_KEY=secret-key\n", encoding="utf-8")
            self.assertEqual(load_dotenv_value(dotenv_path, "STEAM_WEB_API_KEY"), "secret-key")
            self.assertEqual(load_dotenv_value(dotenv_path, "MISSING"), "")

    def test_load_dotenv_value_returns_empty_for_oversized_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            dotenv_path = Path(tmp_dir) / ".env"
            dotenv_path.write_text("STEAM_WEB_API_KEY=secret-key\n", encoding="utf-8")

            with patch("steam_playtime_tracker.LOCAL_TEXT_MAX_BYTES", 8):
                self.assertEqual(load_dotenv_value(dotenv_path, "STEAM_WEB_API_KEY"), "")

    def test_write_and_load_daemon_config(self) -> None:
        config = SteamPlaytimeDaemonConfig(
            steam_ids=["76561198000000000"],
            output_dir="data/steam_friend_playtime",
            timezone="Asia/Tokyo",
            daily_hour=3,
            daily_minute=0,
            include_played_free_games=True,
            timeout_seconds=45.0,
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_path = Path(tmp_dir) / "daemon_config.json"
            write_daemon_config(path=config_path, config=config)
            loaded = load_daemon_config(config_path)
        self.assertEqual(loaded, config)

    def test_load_daemon_config_rejects_oversized_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_path = Path(tmp_dir) / "daemon_config.json"
            config_path.write_text('{"steam_ids": []}', encoding="utf-8")

            with patch("steam_playtime_tracker.JSON_STATE_MAX_BYTES", 8):
                with self.assertRaisesRegex(SteamPlaytimeTrackerError, "daemon_config が大きすぎます"):
                    load_daemon_config(config_path)

    def test_load_snapshots_rejects_oversized_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            snapshots_dir = Path(tmp_dir)
            snapshot_path = snapshots_dir / "snapshot.json"
            snapshot_path.write_text('{"steam_id": "76561198000000000"}', encoding="utf-8")

            with patch("steam_playtime_tracker.JSON_STATE_MAX_BYTES", 8):
                with self.assertRaisesRegex(SteamPlaytimeTrackerError, "snapshot が大きすぎます"):
                    load_snapshots(snapshots_dir)

    def test_default_daemon_config_path(self) -> None:
        repo_root = Path("/tmp/example")
        expected = repo_root / DEFAULT_DAEMON_CONFIG_PATH
        self.assertEqual(default_daemon_config_path(repo_root), expected)


if __name__ == "__main__":
    unittest.main()
