from __future__ import annotations

import argparse
import os
import plistlib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from steam_playtime_tracker import (
    DEFAULT_AGGREGATE_RETENTION_DAYS,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_RAW_RETENTION_DAYS,
    DEFAULT_TIMEZONE,
    SteamPlaytimeDaemonConfig,
    default_daemon_config_path,
    parse_steam_ids,
    write_daemon_config,
)


DEFAULT_LABEL = "com.tamakuwa.steam-playtime-tracker"
DEFAULT_DAILY_HOUR = 3
DEFAULT_DAILY_MINUTE = 0


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Steam playtime tracker の launchd agent をインストールします。",
    )
    parser.add_argument(
        "--label",
        default=DEFAULT_LABEL,
        help=f"launchd label（default: {DEFAULT_LABEL}）",
    )
    parser.add_argument(
        "--steam-ids",
        default=os.getenv("STEAM_PLAYTIME_TRACKER_STEAM_IDS", ""),
        help="カンマ区切りの SteamID64 一覧。未指定時は STEAM_PLAYTIME_TRACKER_STEAM_IDS を使います。",
    )
    parser.add_argument(
        "--daily-hour",
        type=int,
        default=int(
            os.getenv("STEAM_PLAYTIME_TRACKER_DAILY_HOUR", str(DEFAULT_DAILY_HOUR))
        ),
        help=f"毎日実行する時刻の hour（default: {DEFAULT_DAILY_HOUR}）",
    )
    parser.add_argument(
        "--daily-minute",
        type=int,
        default=int(
            os.getenv("STEAM_PLAYTIME_TRACKER_DAILY_MINUTE", str(DEFAULT_DAILY_MINUTE))
        ),
        help=f"毎日実行する時刻の minute（default: {DEFAULT_DAILY_MINUTE}）",
    )
    parser.add_argument(
        "--output-dir",
        default=os.getenv("STEAM_PLAYTIME_TRACKER_OUTPUT_DIR", str(DEFAULT_OUTPUT_DIR)),
        help="保存先ディレクトリ",
    )
    parser.add_argument(
        "--timezone",
        default=os.getenv("STEAM_PLAYTIME_TRACKER_TIMEZONE", DEFAULT_TIMEZONE),
        help="集計に使う timezone",
    )
    parser.add_argument(
        "--include-played-free-games",
        action="store_true",
        default=os.getenv(
            "STEAM_PLAYTIME_TRACKER_INCLUDE_PLAYED_FREE_GAMES", ""
        ).lower()
        == "true",
        help="無料ゲームも含める",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=float(os.getenv("STEAM_PLAYTIME_TRACKER_TIMEOUT_SECONDS", "30")),
        help="Steam API timeout 秒数",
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
        help="snapshot JSON と history.csv の保持日数",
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
        help="daily_totals の保持日数",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    if not args.steam_ids.strip():
        parser.error("--steam-ids または STEAM_PLAYTIME_TRACKER_STEAM_IDS が必要です。")
    if not (0 <= args.daily_hour <= 23):
        parser.error("--daily-hour は 0-23 の範囲で指定してください。")
    if not (0 <= args.daily_minute <= 59):
        parser.error("--daily-minute は 0-59 の範囲で指定してください。")
    if args.raw_retention_days < 1:
        parser.error("--raw-retention-days は1以上で指定してください。")
    if args.aggregate_retention_days < 1:
        parser.error("--aggregate-retention-days は1以上で指定してください。")

    home = Path.home()
    launch_agents_dir = home / "Library" / "LaunchAgents"
    launch_agents_dir.mkdir(parents=True, exist_ok=True)
    plist_path = launch_agents_dir / f"{args.label}.plist"

    repo_root = Path(__file__).resolve().parents[1]
    config_path = default_daemon_config_path(repo_root)
    log_dir = repo_root / "output"
    log_dir.mkdir(parents=True, exist_ok=True)
    stdout_path = log_dir / "steam_playtime_tracker.launchd.log"
    stderr_path = log_dir / "steam_playtime_tracker.launchd.err.log"

    daemon_config = SteamPlaytimeDaemonConfig(
        steam_ids=parse_steam_ids(args.steam_ids),
        output_dir=str(Path(args.output_dir)),
        timezone=args.timezone,
        daily_hour=args.daily_hour,
        daily_minute=args.daily_minute,
        include_played_free_games=args.include_played_free_games,
        timeout_seconds=args.timeout_seconds,
        raw_retention_days=args.raw_retention_days,
        aggregate_retention_days=args.aggregate_retention_days,
    )
    write_daemon_config(path=config_path, config=daemon_config)

    plist_payload = {
        "Label": args.label,
        "ProgramArguments": [
            sys.executable,
            str(repo_root / "scripts" / "run_steam_playtime_tracker_daemon.py"),
        ],
        "WorkingDirectory": str(repo_root),
        "RunAtLoad": True,
        "KeepAlive": True,
        "EnvironmentVariables": {
            "STEAM_PLAYTIME_TRACKER_CONFIG_PATH": str(config_path),
            "STEAM_PLAYTIME_TRACKER_DOTENV_PATH": str(repo_root / ".env"),
        },
        "StandardOutPath": str(stdout_path),
        "StandardErrorPath": str(stderr_path),
    }

    plist_path.write_bytes(plistlib.dumps(plist_payload, sort_keys=True))

    domain = f"gui/{os.getuid()}"
    label_ref = f"{domain}/{args.label}"

    subprocess.run(["launchctl", "bootout", label_ref], check=False)
    subprocess.run(["launchctl", "enable", label_ref], check=False)
    subprocess.run(["launchctl", "bootstrap", domain, str(plist_path)], check=True)
    subprocess.run(["launchctl", "kickstart", "-k", label_ref], check=True)

    print(plist_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
