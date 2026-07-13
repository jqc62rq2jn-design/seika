from __future__ import annotations

import datetime as dt
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from steam_playtime_tracker import (
    DEFAULT_TIMEZONE,
    SteamPlaytimeTrackerError,
    default_daemon_config_path,
    load_daemon_config,
    load_dotenv_value,
    next_scheduled_run_after,
    run_collection,
)


RETRY_SECONDS = 300


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    config_path = Path(
        os.getenv(
            "STEAM_PLAYTIME_TRACKER_CONFIG_PATH", default_daemon_config_path(repo_root)
        )
    )
    dotenv_path = Path(
        os.getenv("STEAM_PLAYTIME_TRACKER_DOTENV_PATH", repo_root / ".env")
    )

    next_run_at: dt.datetime | None = None
    while True:
        config = load_daemon_config(config_path)
        now_utc = dt.datetime.now(dt.timezone.utc)
        if next_run_at is None:
            next_run_at = next_scheduled_run_after(
                now=now_utc,
                timezone_name=config.timezone or DEFAULT_TIMEZONE,
                hour=config.daily_hour,
                minute=config.daily_minute,
            )
            print(
                f"[steam-playtime-daemon] next_run_at={next_run_at.isoformat()}",
                flush=True,
            )

        wait_seconds = (
            next_run_at - now_utc.astimezone(next_run_at.tzinfo)
        ).total_seconds()
        if wait_seconds > 0:
            time.sleep(min(wait_seconds, RETRY_SECONDS))
            continue

        api_key = (
            os.getenv("STEAM_WEB_API_KEY")
            or load_dotenv_value(dotenv_path, "STEAM_WEB_API_KEY")
        ).strip()
        if not api_key:
            print(
                "[steam-playtime-daemon] STEAM_WEB_API_KEY が未設定のため待機します。",
                flush=True,
            )
            time.sleep(RETRY_SECONDS)
            continue

        try:
            results = run_collection(
                api_key=api_key,
                steam_ids=config.steam_ids,
                output_dir=Path(config.output_dir),
                include_played_free_games=config.include_played_free_games,
                timeout_seconds=config.timeout_seconds,
                timezone_name=config.timezone,
                raw_retention_days=config.raw_retention_days,
                aggregate_retention_days=config.aggregate_retention_days,
            )
        except Exception as exc:
            print(
                f"[steam-playtime-daemon] collect failed: {type(exc).__name__}: {exc}",
                flush=True,
            )
            time.sleep(RETRY_SECONDS)
            continue

        for result in results:
            summary = result["summary"] or {}
            print(
                f"[steam-playtime-daemon] {result['steam_id']} updated "
                f"snapshot={result['written']['snapshot']} "
                f"cumulative_hours={summary.get('cumulative_hours', 0)} "
                f"avg_daily_hours={summary.get('average_daily_hours', 0)}",
                flush=True,
            )

        next_run_at = next_scheduled_run_after(
            now=dt.datetime.now(dt.timezone.utc),
            timezone_name=config.timezone or DEFAULT_TIMEZONE,
            hour=config.daily_hour,
            minute=config.daily_minute,
        )
        print(
            f"[steam-playtime-daemon] next_run_at={next_run_at.isoformat()}", flush=True
        )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SteamPlaytimeTrackerError as exc:
        print(
            f"[steam-playtime-daemon] configuration error: {exc}",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(1)
