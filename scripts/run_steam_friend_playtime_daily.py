from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from steam_playtime_tracker import (
    DEFAULT_AGGREGATE_RETENTION_DAYS,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_RAW_RETENTION_DAYS,
    DEFAULT_TIMEZONE,
    DEFAULT_TIMEOUT_SECONDS,
    SteamPlaytimeTrackerError,
    parse_steam_ids,
    run_collection,
)


def main() -> int:
    api_key = (os.getenv("STEAM_WEB_API_KEY") or "").strip()
    steam_ids_raw = (os.getenv("STEAM_PLAYTIME_TRACKER_STEAM_IDS") or "").strip()
    if not api_key:
        raise SteamPlaytimeTrackerError("STEAM_WEB_API_KEY が未設定です。")
    if not steam_ids_raw:
        raise SteamPlaytimeTrackerError(
            "STEAM_PLAYTIME_TRACKER_STEAM_IDS が未設定です。"
        )

    results = run_collection(
        api_key=api_key,
        steam_ids=parse_steam_ids(steam_ids_raw),
        output_dir=Path(
            os.getenv("STEAM_PLAYTIME_TRACKER_OUTPUT_DIR", DEFAULT_OUTPUT_DIR)
        ),
        include_played_free_games=(
            os.getenv("STEAM_PLAYTIME_TRACKER_INCLUDE_PLAYED_FREE_GAMES", "").lower()
            == "true"
        ),
        timeout_seconds=float(
            os.getenv(
                "STEAM_PLAYTIME_TRACKER_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)
            )
        ),
        timezone_name=os.getenv("STEAM_PLAYTIME_TRACKER_TIMEZONE", DEFAULT_TIMEZONE),
        raw_retention_days=int(
            os.getenv(
                "STEAM_PLAYTIME_TRACKER_RAW_RETENTION_DAYS",
                str(DEFAULT_RAW_RETENTION_DAYS),
            )
        ),
        aggregate_retention_days=int(
            os.getenv(
                "STEAM_PLAYTIME_TRACKER_AGGREGATE_RETENTION_DAYS",
                str(DEFAULT_AGGREGATE_RETENTION_DAYS),
            )
        ),
    )
    for result in results:
        summary = result["summary"] or {}
        print(
            f"{result['steam_id']} updated snapshot={result['written']['snapshot']} "
            f"cumulative_hours={summary.get('cumulative_hours', 0)} "
            f"avg_daily_hours={summary.get('average_daily_hours', 0)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
