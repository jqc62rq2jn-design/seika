from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from steam_playtime_tracker import (
    PlaytimeSnapshot,
    OwnedGamePlaytime,
    SteamOwnedGamesClient,
    SteamPlaytimeTrackerError,
    build_get_owned_games_url,
    main,
    record_snapshot,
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


if __name__ == "__main__":
    unittest.main()
