from __future__ import annotations

import argparse
import os
import plistlib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shift_h_alarm import DEFAULT_HOUR
from shift_h_alarm import DEFAULT_LABEL
from shift_h_alarm import DEFAULT_MINUTE
from shift_h_alarm import build_default_config
from shift_h_alarm import default_config_path
from shift_h_alarm import write_config


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="H シフト日のみ鳴るバックグラウンドアラーム用 launchd agent をインストールします。",
    )
    parser.add_argument("--label", default=DEFAULT_LABEL, help=f"launchd label（default: {DEFAULT_LABEL}）")
    parser.add_argument("--hour", type=int, default=DEFAULT_HOUR, help=f"実行時刻 hour（default: {DEFAULT_HOUR}）")
    parser.add_argument(
        "--minute",
        type=int,
        default=DEFAULT_MINUTE,
        help=f"実行時刻 minute（default: {DEFAULT_MINUTE}）",
    )
    parser.add_argument(
        "--repeat-interval-seconds",
        type=int,
        default=6,
        help="アラーム音の再生間隔（秒）",
    )
    parser.add_argument(
        "--max-runtime-seconds",
        type=int,
        default=1800,
        help="最大鳴動時間（秒）",
    )
    parser.add_argument(
        "--sound-path",
        default="/System/Library/Sounds/Hero.aiff",
        help="鳴らすサウンドファイルのパス",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    if not (0 <= args.hour <= 23):
        parser.error("--hour は 0-23 の範囲で指定してください。")
    if not (0 <= args.minute <= 59):
        parser.error("--minute は 0-59 の範囲で指定してください。")
    if args.repeat_interval_seconds < 0:
        parser.error("--repeat-interval-seconds は 0 以上で指定してください。")
    if args.max_runtime_seconds <= 0:
        parser.error("--max-runtime-seconds は 1 以上で指定してください。")

    repo_root = Path(__file__).resolve().parents[1]
    home = Path.home()
    launch_agents_dir = home / "Library" / "LaunchAgents"
    launch_agents_dir.mkdir(parents=True, exist_ok=True)
    plist_path = launch_agents_dir / f"{args.label}.plist"

    config = build_default_config(repo_root)
    config = config.__class__(
        schedule_path=config.schedule_path,
        shift_code=config.shift_code,
        timezone=config.timezone,
        daily_hour=args.hour,
        daily_minute=args.minute,
        sound_path=args.sound_path,
        repeat_interval_seconds=args.repeat_interval_seconds,
        max_runtime_seconds=args.max_runtime_seconds,
        notification_title=config.notification_title,
        notification_body=config.notification_body,
        pid_path=config.pid_path,
    )
    config_path = default_config_path(repo_root)
    write_config(config_path, config)

    log_dir = repo_root / "output"
    log_dir.mkdir(parents=True, exist_ok=True)
    stdout_path = log_dir / "shift_h_alarm.launchd.log"
    stderr_path = log_dir / "shift_h_alarm.launchd.err.log"

    plist_payload = {
        "Label": args.label,
        "ProgramArguments": [
            sys.executable,
            str(repo_root / "shift_h_alarm.py"),
            "--config",
            str(config_path),
            "run-once",
        ],
        "WorkingDirectory": str(repo_root),
        "RunAtLoad": False,
        "StartCalendarInterval": {
            "Hour": args.hour,
            "Minute": args.minute,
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
    print(plist_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
