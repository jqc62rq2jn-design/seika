from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import tempfile
import unicodedata
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

import steam_playtime_tracker
from steam_playtime_tracker import (
    DEFAULT_AGGREGATE_RETENTION_DAYS,
    DEFAULT_DAEMON_CONFIG_PATH,
    DEFAULT_RAW_RETENTION_DAYS,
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


def make_snapshot(*, captured_at: str, playtime_minutes: int) -> PlaytimeSnapshot:
    return PlaytimeSnapshot(
        steam_id="76561198000000000",
        captured_at=captured_at,
        game_count=1,
        include_played_free_games=False,
        games=[
            OwnedGamePlaytime(
                appid=10,
                name="Counter-Strike",
                playtime_forever=playtime_minutes,
                playtime_windows_forever=playtime_minutes,
                playtime_mac_forever=0,
                playtime_linux_forever=0,
            )
        ],
    )


class SteamPlaytimeTrackerTests(unittest.TestCase):
    def test_build_get_owned_games_url_includes_expected_params(self) -> None:
        url = build_get_owned_games_url(
            api_key="secret",
            steam_id="76561198000000000",
            include_played_free_games=True,
        )

        self.assertIn(
            "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/", url
        )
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
                    {
                        "appid": 20,
                        "name": "Team Fortress Classic",
                        "playtime_forever": 10,
                    },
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

    def test_spreadsheet_safe_text_blocks_formula_and_leading_control_bypasses(self) -> None:
        dangerous_values = (
            "=1+1",
            "+1+1",
            "-1+1",
            "@SUM(A1:A2)",
            " =HYPERLINK(\"https://example.com\")",
            "\t=1+1",
            "\r+1+1",
            "\n-1+1",
            "\x00@SUM(A1:A2)",
            "\ufeff=1+1",
            "\u200b=1+1",
        )

        for value in dangerous_values:
            with self.subTest(value=repr(value)):
                safe_value = steam_playtime_tracker._spreadsheet_safe_text(value)
                self.assertTrue(safe_value.startswith("'"))
                self.assertEqual(
                    safe_value[1:],
                    "".join(
                        "\ufffd"
                        if unicodedata.category(character) == "Cc"
                        else character
                        for character in value
                    ),
                )

        for value in ("", "Counter-Strike", "  normal title", "'=already text"):
            with self.subTest(safe_value=repr(value)):
                self.assertEqual(
                    steam_playtime_tracker._spreadsheet_safe_text(value),
                    value,
                )

    def test_csv_outputs_neutralize_external_text_but_json_preserves_original(self) -> None:
        dangerous_name = " \t\ufeff=HYPERLINK(\"https://example.com\")"
        dangerous_icon = "\x00@SUM(A1:A2)"
        safe_name = steam_playtime_tracker._spreadsheet_safe_text(dangerous_name)
        safe_icon = steam_playtime_tracker._spreadsheet_safe_text(dangerous_icon)
        snapshots = [
            PlaytimeSnapshot(
                steam_id="76561198000000000",
                captured_at=captured_at,
                game_count=1,
                include_played_free_games=False,
                games=[
                    OwnedGamePlaytime(
                        appid=10,
                        name=dangerous_name,
                        playtime_forever=playtime,
                        playtime_windows_forever=playtime,
                        playtime_mac_forever=0,
                        playtime_linux_forever=0,
                        img_icon_url=dangerous_icon,
                    )
                ],
            )
            for captured_at, playtime in (
                ("2026-04-07T00:00:00Z", 120),
                ("2026-04-08T00:00:00Z", 180),
            )
        ]

        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            for snapshot in snapshots:
                written = record_snapshot(snapshot=snapshot, output_dir=base)

            latest_json = json.loads(written["latest"].read_text(encoding="utf-8"))
            with written["latest_csv"].open(encoding="utf-8", newline="") as handle:
                latest_rows = list(csv.DictReader(handle))

            history_path = written["history_csv"]
            with history_path.open(encoding="utf-8", newline="") as handle:
                history_rows = list(csv.DictReader(handle))
            for row in history_rows:
                row["name"] = dangerous_name
                row["img_icon_url"] = dangerous_icon.replace(
                    "\x00", steam_playtime_tracker._CSV_NUL_READ_SENTINEL
                )
            with history_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=steam_playtime_tracker._csv_fieldnames(),
                )
                writer.writeheader()
                writer.writerows(history_rows)
            history_path.write_bytes(
                history_path.read_bytes().replace(
                    steam_playtime_tracker._CSV_NUL_READ_SENTINEL.encode(), b"\x00"
                )
            )

            report_paths = update_reports_for_steam_id(
                steam_id="76561198000000000",
                output_dir=base,
            )
            with history_path.open(encoding="utf-8", newline="") as handle:
                migrated_history_rows = list(csv.DictReader(handle))
            with report_paths["latest_delta_csv"].open(
                encoding="utf-8",
                newline="",
            ) as handle:
                delta_rows = list(csv.DictReader(handle))

        self.assertEqual(latest_json["games"][0]["name"], dangerous_name)
        self.assertEqual(latest_json["games"][0]["img_icon_url"], dangerous_icon)
        self.assertEqual(latest_rows[0]["name"], safe_name)
        self.assertEqual(latest_rows[0]["img_icon_url"], safe_icon)
        self.assertTrue(
            all(row["name"] == safe_name for row in migrated_history_rows)
        )
        self.assertTrue(
            all(row["img_icon_url"] == safe_icon for row in migrated_history_rows)
        )
        self.assertEqual(delta_rows[0]["name"], safe_name)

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

        self.assertEqual(
            [item.date for item in reports.daily_totals], ["2026-04-08", "2026-04-09"]
        )
        self.assertEqual(
            [item.delta_minutes for item in reports.daily_totals], [60, 75]
        )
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

    def test_update_reports_reads_only_new_snapshots_after_index_creation(self) -> None:
        snapshots = [
            make_snapshot(captured_at="2026-04-07T00:00:00Z", playtime_minutes=120),
            make_snapshot(captured_at="2026-04-08T00:00:00Z", playtime_minutes=180),
            make_snapshot(captured_at="2026-04-09T00:00:00Z", playtime_minutes=240),
        ]
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            for snapshot in snapshots[:2]:
                record_snapshot(snapshot=snapshot, output_dir=base)
            update_reports_for_steam_id(
                steam_id="76561198000000000",
                output_dir=base,
            )
            third_path = record_snapshot(snapshot=snapshots[2], output_dir=base)[
                "snapshot"
            ]

            with patch(
                "steam_playtime_tracker._read_json_file",
                wraps=steam_playtime_tracker._read_json_file,
            ) as read_json:
                paths = update_reports_for_steam_id(
                    steam_id="76561198000000000",
                    output_dir=base,
                )

            snapshot_reads = [
                call.args[0]
                for call in read_json.call_args_list
                if call.kwargs.get("label") == "snapshot"
            ]
            self.assertEqual(snapshot_reads, [third_path])
            self.assertTrue(paths["report_index_json"].exists())
            summary = json.loads(paths["summary_json"].read_text(encoding="utf-8"))
            self.assertEqual(summary["cumulative_minutes"], 120)

    def test_retention_prunes_raw_and_daily_detail_without_changing_lifetime_summary(
        self,
    ) -> None:
        snapshots = [
            make_snapshot(
                captured_at=f"2026-04-{day:02d}T00:00:00Z", playtime_minutes=minutes
            )
            for day, minutes in ((7, 120), (8, 180), (9, 240), (10, 300))
        ]
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            for snapshot in snapshots:
                record_snapshot(snapshot=snapshot, output_dir=base)

            before_paths = update_reports_for_steam_id(
                steam_id="76561198000000000",
                output_dir=base,
                raw_retention_days=10,
                aggregate_retention_days=10,
            )
            summary_before = json.loads(
                before_paths["summary_json"].read_text(encoding="utf-8")
            )

            after_paths = update_reports_for_steam_id(
                steam_id="76561198000000000",
                output_dir=base,
                raw_retention_days=2,
                aggregate_retention_days=2,
            )
            summary_after = json.loads(
                after_paths["summary_json"].read_text(encoding="utf-8")
            )

            self.assertEqual(summary_after, summary_before)
            snapshot_names = sorted(
                path.name
                for path in (base / "76561198000000000" / "snapshots").glob("*.json")
            )
            self.assertEqual(
                snapshot_names,
                ["20260409T000000Z.json", "20260410T000000Z.json"],
            )
            with (base / "76561198000000000" / "history.csv").open(
                encoding="utf-8", newline=""
            ) as handle:
                history_rows = list(csv.DictReader(handle))
            self.assertEqual(
                [row["captured_at"] for row in history_rows],
                ["2026-04-09T00:00:00Z", "2026-04-10T00:00:00Z"],
            )
            with after_paths["daily_totals_csv"].open(
                encoding="utf-8", newline=""
            ) as handle:
                daily_rows = list(csv.DictReader(handle))
            self.assertEqual(
                [row["date"] for row in daily_rows], ["2026-04-09", "2026-04-10"]
            )
            with after_paths["latest_delta_csv"].open(
                encoding="utf-8", newline=""
            ) as handle:
                latest_delta_rows = list(csv.DictReader(handle))
            self.assertEqual(latest_delta_rows[0]["previous_minutes"], "240")
            self.assertEqual(latest_delta_rows[0]["current_minutes"], "300")

            final_snapshot = make_snapshot(
                captured_at="2026-04-11T00:00:00Z",
                playtime_minutes=360,
            )
            record_snapshot(snapshot=final_snapshot, output_dir=base)
            final_paths = update_reports_for_steam_id(
                steam_id="76561198000000000",
                output_dir=base,
                raw_retention_days=2,
                aggregate_retention_days=2,
            )
            final_summary = json.loads(
                final_paths["summary_json"].read_text(encoding="utf-8")
            )
            expected = build_derived_reports(
                snapshots=[*snapshots, final_snapshot],
                timezone_name="Asia/Tokyo",
            )
            assert expected.summary is not None
            self.assertEqual(final_summary, expected.summary.to_json_dict())

    def test_update_reports_rejects_timezone_change_after_index_creation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir)
            record_snapshot(
                snapshot=make_snapshot(
                    captured_at="2026-04-07T00:00:00Z",
                    playtime_minutes=120,
                ),
                output_dir=base,
            )
            update_reports_for_steam_id(
                steam_id="76561198000000000",
                output_dir=base,
                timezone_name="Asia/Tokyo",
            )

            with self.assertRaisesRegex(
                SteamPlaytimeTrackerError, "timezone を変更できません"
            ):
                update_reports_for_steam_id(
                    steam_id="76561198000000000",
                    output_dir=base,
                    timezone_name="UTC",
                )

    def test_update_reports_rejects_non_positive_retention(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            with self.assertRaisesRegex(
                SteamPlaytimeTrackerError, "raw_retention_days"
            ):
                update_reports_for_steam_id(
                    steam_id="76561198000000000",
                    output_dir=Path(tmp_dir),
                    raw_retention_days=0,
                )

    def test_main_uses_env_api_key(self) -> None:
        snapshot = PlaytimeSnapshot(
            steam_id="76561198000000000",
            captured_at="2026-04-07T00:00:00Z",
            game_count=0,
            include_played_free_games=False,
            games=[],
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {"STEAM_WEB_API_KEY": "secret"}):
                with patch(
                    "steam_playtime_tracker.SteamOwnedGamesClient.fetch_snapshot",
                    return_value=snapshot,
                ) as fetch:
                    exit_code = main(
                        [
                            "76561198000000000",
                            "--output-dir",
                            tmp_dir,
                        ]
                    )

        self.assertEqual(exit_code, 0)
        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.kwargs["api_key"], "secret")

    def test_cli_parser_does_not_store_env_secret_in_namespace_or_help(self) -> None:
        with patch.dict(os.environ, {"STEAM_WEB_API_KEY": "namespace-secret"}):
            parser = steam_playtime_tracker.build_argument_parser()
            args = parser.parse_args(["76561198000000000"])

        self.assertNotIn("api_key", vars(args))
        self.assertNotIn("namespace-secret", repr(args))
        self.assertNotIn("--api-key", parser.format_help())

    def test_removed_cli_api_key_is_rejected_without_echoing_secret(self) -> None:
        for argv in (
            ["76561198000000000", "--api-key", "argv-secret"],
            ["76561198000000000", "--api-key=argv-secret"],
        ):
            with self.subTest(argv=argv):
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    with self.assertRaises(SystemExit):
                        main(argv)

                error_output = stderr.getvalue()
                self.assertNotIn("argv-secret", error_output)
                self.assertIn("STEAM_WEB_API_KEY", error_output)

    def test_main_missing_api_key_error_only_points_to_safe_input(self) -> None:
        stderr = io.StringIO()
        with patch.dict(os.environ, {"STEAM_WEB_API_KEY": ""}):
            with redirect_stderr(stderr):
                with self.assertRaises(SystemExit):
                    main(["76561198000000000"])

        error_output = stderr.getvalue()
        self.assertIn("STEAM_WEB_API_KEY", error_output)
        self.assertNotIn("--api-key", error_output)

    def test_parse_steam_ids(self) -> None:
        steam_ids = parse_steam_ids(
            "76561198000000000, 76561198000000001\n76561198000000000"
        )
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
            dotenv_path.write_text(
                "FOO=bar\nSTEAM_WEB_API_KEY=secret-key\n", encoding="utf-8"
            )
            self.assertEqual(
                load_dotenv_value(dotenv_path, "STEAM_WEB_API_KEY"), "secret-key"
            )
            self.assertEqual(load_dotenv_value(dotenv_path, "MISSING"), "")

    def test_load_dotenv_value_returns_empty_for_oversized_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            dotenv_path = Path(tmp_dir) / ".env"
            dotenv_path.write_text("STEAM_WEB_API_KEY=secret-key\n", encoding="utf-8")

            with patch("steam_playtime_tracker.LOCAL_TEXT_MAX_BYTES", 8):
                self.assertEqual(
                    load_dotenv_value(dotenv_path, "STEAM_WEB_API_KEY"), ""
                )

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
        self.assertEqual(loaded.raw_retention_days, DEFAULT_RAW_RETENTION_DAYS)
        self.assertEqual(
            loaded.aggregate_retention_days, DEFAULT_AGGREGATE_RETENTION_DAYS
        )

    def test_load_daemon_config_defaults_retention_for_legacy_config(self) -> None:
        payload = {
            "steam_ids": ["76561198000000000"],
            "output_dir": "data/steam_friend_playtime",
            "timezone": "Asia/Tokyo",
            "daily_hour": 3,
            "daily_minute": 0,
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_path = Path(tmp_dir) / "daemon_config.json"
            config_path.write_text(json.dumps(payload), encoding="utf-8")
            loaded = load_daemon_config(config_path)

        self.assertEqual(loaded.raw_retention_days, DEFAULT_RAW_RETENTION_DAYS)
        self.assertEqual(
            loaded.aggregate_retention_days, DEFAULT_AGGREGATE_RETENTION_DAYS
        )

    def test_load_daemon_config_rejects_oversized_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            config_path = Path(tmp_dir) / "daemon_config.json"
            config_path.write_text('{"steam_ids": []}', encoding="utf-8")

            with patch("steam_playtime_tracker.JSON_STATE_MAX_BYTES", 8):
                with self.assertRaisesRegex(
                    SteamPlaytimeTrackerError, "daemon_config が大きすぎます"
                ):
                    load_daemon_config(config_path)

    def test_load_snapshots_rejects_oversized_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            snapshots_dir = Path(tmp_dir)
            snapshot_path = snapshots_dir / "snapshot.json"
            snapshot_path.write_text(
                '{"steam_id": "76561198000000000"}', encoding="utf-8"
            )

            with patch("steam_playtime_tracker.JSON_STATE_MAX_BYTES", 8):
                with self.assertRaisesRegex(
                    SteamPlaytimeTrackerError, "snapshot が大きすぎます"
                ):
                    load_snapshots(snapshots_dir)

    def test_default_daemon_config_path(self) -> None:
        repo_root = Path("/tmp/example")
        expected = repo_root / DEFAULT_DAEMON_CONFIG_PATH
        self.assertEqual(default_daemon_config_path(repo_root), expected)


if __name__ == "__main__":
    unittest.main()
