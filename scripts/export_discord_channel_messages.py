#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from discord_channel_exporter import (  # noqa: E402
    DEFAULT_OUTPUT_DIR,
    DEFAULT_TIMEZONE,
    DiscordReadOnlyClient,
    DiscordReadOnlyExportError,
    export_channel_messages,
    parse_datetime,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Discord channel historyをGETだけでローカルJSONLへ保存します。"
        )
    )
    parser.add_argument("channel_id", help="取得対象のDiscord channel ID")
    parser.add_argument(
        "--start",
        required=True,
        help="取得開始（inclusive、ISO 8601。offset省略時は--timezone）",
    )
    parser.add_argument(
        "--end",
        help="取得終了（exclusive、ISO 8601。省略時は実行開始時点）",
    )
    parser.add_argument("--timezone", default=DEFAULT_TIMEZONE)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"保存先の親directory（default: {DEFAULT_OUTPUT_DIR}）",
    )
    parser.add_argument(
        "--dotenv",
        type=Path,
        default=ROOT / ".env",
        help="tokenを読む.env（既存環境変数は上書きしません）",
    )
    parser.add_argument(
        "--progress-pages",
        type=int,
        default=10,
        help="進捗を表示するpage間隔。0で無効（本文は表示しません）",
    )
    return parser


def _token_from_environment() -> str:
    for key in ("DISCORD_READONLY_TOKEN", "JOIN_TOKEN", "TOKEN"):
        value = str(os.environ.get(key, "")).strip()
        if value:
            return value
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.progress_pages < 0:
        parser.error("--progress-pages は0以上にしてください。")

    load_dotenv(dotenv_path=args.dotenv, override=False)
    token = _token_from_environment()
    if not token:
        parser.error(
            "DISCORD_READONLY_TOKEN、JOIN_TOKEN、TOKENのいずれかが必要です。"
        )

    try:
        start = parse_datetime(args.start, default_timezone=args.timezone)
        captured_end = dt.datetime.now(dt.timezone.utc)
        end = (
            parse_datetime(args.end, default_timezone=args.timezone)
            if args.end
            else captured_end
        )
        client = DiscordReadOnlyClient(token)

        def report_progress(page_count: int, message_count: int) -> None:
            interval = args.progress_pages
            if interval and page_count % interval == 0:
                print(
                    f"取得中: pages={page_count} messages={message_count}",
                    file=sys.stderr,
                    flush=True,
                )

        previous_umask = os.umask(0o077)
        try:
            result = export_channel_messages(
                client,
                channel_id=args.channel_id,
                start=start,
                end=end,
                timezone_name=args.timezone,
                output_root=args.output_dir,
                progress=report_progress,
            )
        finally:
            os.umask(previous_umask)
    except DiscordReadOnlyExportError as exc:
        print(f"取得失敗: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("取得を中断しました。", file=sys.stderr)
        return 130

    print(json.dumps(result.to_json_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
