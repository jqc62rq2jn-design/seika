#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys

from dotenv import load_dotenv

# When run as a script (ops/kintai/run_local_kintai.py), Python doesn't include the repo root on sys.path.
# Add it so that `import kintai_automation` etc work without extra env vars.
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from kintai_automation import KintaiAutomationConfig, run_kintai_automation
from seika_env import first_env


def _parse_bool(raw: str, default: bool) -> bool:
    if raw is None:
        return default
    value = raw.strip().strip('"').strip("'")
    if not value:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _env_bool(primary: str, secondary: str, default: bool) -> bool:
    raw = first_env(primary, secondary, default="")
    return _parse_bool(raw, default)


def _env_int(primary: str, secondary: str, default: int, minimum: int) -> int:
    raw = first_env(primary, secondary, default="").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run kintai automation locally. Defaults are tuned for headful debugging. "
            "Credentials are read from .env (KINTAI_* or SEIKA_KINTAI_*)."
        )
    )

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--headful",
        action="store_true",
        help="Show the browser window (default).",
    )
    mode.add_argument(
        "--headless",
        action="store_true",
        help="Run headless (no visible window).",
    )

    parser.add_argument(
        "--slow-mo-ms",
        type=int,
        default=250,
        help="Playwright slow motion in ms (default: 250).",
    )
    parser.add_argument(
        "--hold-seconds",
        type=int,
        default=600,
        help="Keep the browser open for N seconds after finishing (default: 600).",
    )
    parser.add_argument(
        "--send-mail",
        action="store_true",
        help=(
            "Actually click the final mail send button. "
            "Requires KINTAI_FINAL_MAIL_SEND_ENABLED=true (or legacy SEIKA_KINTAI_FINAL_MAIL_SEND_ENABLED)."
        ),
    )
    parser.add_argument(
        "--source",
        default="local-cli",
        help="Execution source label for logs/result (default: local-cli).",
    )
    parser.add_argument(
        "--workplace",
        choices=("office", "home"),
        default=None,
        help="Workplace override. If omitted, schedule/config is used and ultimately defaults to office.",
    )

    return parser


async def _main_async(argv: list[str]) -> int:
    load_dotenv()

    parser = build_parser()
    args = parser.parse_args(argv)

    corp_id = first_env("KINTAI_CORP_ID", "SEIKA_KINTAI_CORP_ID", default="").strip()
    user_id = first_env("KINTAI_USER_ID", "SEIKA_KINTAI_USER_ID", default="").strip()
    password = first_env("KINTAI_PASSWORD", "SEIKA_KINTAI_PASSWORD", default="")
    if not corp_id or not user_id or not password:
        print(
            "Missing credentials in .env: set KINTAI_CORP_ID/KINTAI_USER_ID/KINTAI_PASSWORD "
            "(or legacy SEIKA_KINTAI_*).",
            file=sys.stderr,
        )
        return 2

    # Default: headful (for local debugging). If caller explicitly sets flags, respect them.
    if args.headless:
        headless = True
    elif args.headful:
        headless = False
    else:
        headless = False

    # Allow env override when flags are not explicitly given.
    if not args.headless and not args.headful:
        headless = _env_bool("KINTAI_HEADLESS", "SEIKA_KINTAI_HEADLESS", default=False)

    final_mail_send_enabled = _env_bool(
        "KINTAI_FINAL_MAIL_SEND_ENABLED",
        "SEIKA_KINTAI_FINAL_MAIL_SEND_ENABLED",
        default=False,
    )

    cfg = KintaiAutomationConfig(
        login_url=first_env(
            "KINTAI_LOGIN_URL",
            "SEIKA_KINTAI_LOGIN_URL",
            default="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
        ),
        corp_id=corp_id,
        user_id=user_id,
        password=password,
        timezone=first_env("KINTAI_TIMEZONE", "SEIKA_KINTAI_TIMEZONE", default="Asia/Tokyo"),
        headless=headless,
        slow_mo_ms=max(0, int(args.slow_mo_ms)),
        navigation_timeout_seconds=max(
            5,
            _env_int(
                "KINTAI_NAV_TIMEOUT_SECONDS",
                "SEIKA_KINTAI_NAVIGATION_TIMEOUT_SECONDS",
                30,
                1,
            ),
        ),
        artifacts_dir=first_env(
            "KINTAI_ARTIFACTS_DIR",
            "SEIKA_KINTAI_ARTIFACTS_DIR",
            default="data/kintai",
        ),
        start_time=first_env("KINTAI_START_TIME", "SEIKA_KINTAI_START_TIME", default="2000"),
        end_time=first_env("KINTAI_END_TIME", "SEIKA_KINTAI_END_TIME", default="3210"),
        break_minutes=first_env(
            "KINTAI_BREAK_MINUTES",
            "SEIKA_KINTAI_BREAK_MINUTES",
            default="0",
        ),
        night_break_minutes=first_env(
            "KINTAI_NIGHT_BREAK_MINUTES",
            "SEIKA_KINTAI_NIGHT_BREAK_MINUTES",
            default="120",
        ),
        workplace=first_env(
            "KINTAI_WORKPLACE",
            "SEIKA_KINTAI_WORKPLACE",
            default="office",
        ),
        shift_schedule_path=first_env(
            "KINTAI_SHIFT_SCHEDULE_PATH",
            "SEIKA_KINTAI_SHIFT_SCHEDULE_PATH",
            default="",
        ),
        final_mail_send_enabled=final_mail_send_enabled,
        debug_hold_seconds=max(0, int(args.hold_seconds)),
    )

    result = await run_kintai_automation(
        cfg,
        source=args.source,
        request_send_mail=bool(args.send_mail),
        workplace=args.workplace,
    )

    print("\\n".join(
        [
            f"ok={result.ok} skipped={result.skipped}",
            f"sent_mail={result.sent_mail}",
            f"reason={result.reason}",
            f"final_url={result.final_url}",
            f"screenshot_path={result.screenshot_path}",
        ]
    ))
    return 0 if result.ok else 1


def main() -> int:
    return asyncio.run(_main_async(sys.argv[1:]))


if __name__ == "__main__":
    raise SystemExit(main())
