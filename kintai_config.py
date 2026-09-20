"""Attendance configuration shared by the Discord bot and standalone worker."""
from kintai_automation import KintaiAutomationConfig
from seika_env import first_env


def build_kintai_config() -> KintaiAutomationConfig:
    def _env_int_fallback(primary: str, secondary: str, default: int, minimum: int) -> int:
        raw = first_env(primary, secondary, default="")
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            return default
        return max(minimum, value)

    headless = (
        first_env("KINTAI_HEADLESS", "SEIKA_KINTAI_HEADLESS", default="1").lower()
        in {"1", "true", "yes", "on"}
    )
    nav_timeout = max(
        5,
        _env_int_fallback(
            "KINTAI_NAV_TIMEOUT_SECONDS",
            "SEIKA_KINTAI_NAVIGATION_TIMEOUT_SECONDS",
            30,
            1,
        ),
    )
    slow_mo_ms = _env_int_fallback("KINTAI_SLOW_MO_MS", "SEIKA_KINTAI_SLOW_MO_MS", 0, 0)
    debug_hold_seconds = _env_int_fallback(
        "KINTAI_DEBUG_HOLD_SECONDS",
        "SEIKA_KINTAI_DEBUG_HOLD_SECONDS",
        0,
        0,
    )
    return KintaiAutomationConfig(
        login_url=first_env(
            "KINTAI_LOGIN_URL",
            "SEIKA_KINTAI_LOGIN_URL",
            default="https://e-timecard.ne.jp/s/EPPLGN01/staff/",
        ),
        corp_id=first_env("KINTAI_CORP_ID", "SEIKA_KINTAI_CORP_ID", default="").strip(),
        user_id=first_env("KINTAI_USER_ID", "SEIKA_KINTAI_USER_ID", default="").strip(),
        password=first_env("KINTAI_PASSWORD", "SEIKA_KINTAI_PASSWORD", default=""),
        headless=headless,
        slow_mo_ms=slow_mo_ms,
        navigation_timeout_seconds=nav_timeout,
        artifacts_dir=first_env(
            "KINTAI_ARTIFACTS_DIR",
            "SEIKA_KINTAI_ARTIFACTS_DIR",
            default="data/kintai",
        ),
        start_time=first_env("KINTAI_START_TIME", "SEIKA_KINTAI_START_TIME", default="2000"),
        end_time=first_env("KINTAI_END_TIME", "SEIKA_KINTAI_END_TIME", default="3210"),
        break_minutes=first_env("KINTAI_BREAK_MINUTES", "SEIKA_KINTAI_BREAK_MINUTES", default="0"),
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
        final_mail_send_enabled=True,
        debug_hold_seconds=debug_hold_seconds,
    )

