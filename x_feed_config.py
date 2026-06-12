from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from external_command_limits import KEYCHAIN_READ_TIMEOUT_SECONDS
from local_text_limits import LocalTextFileTooLargeError, read_local_text
from x_feed_parsing import parse_accounts

DISCORD_MESSAGE_MAX_LENGTH = 2000
X_LOGIN_KEYCHAIN_SERVICE = "seika-x-login"
X_LOGIN_KEYCHAIN_USERNAME_ACCOUNT = "login_username"
X_LOGIN_KEYCHAIN_PASSWORD_ACCOUNT = "login_password"
X_LOGIN_KEYCHAIN_EMAIL_ACCOUNT = "login_email"


def clean_env(raw: str | None) -> str:
    if raw is None:
        return ""
    return raw.strip().strip("'").strip('"')


def first_env(*names: str, default: str = "") -> str:
    for name in names:
        value = clean_env(os.getenv(name))
        if value:
            return value
    return default


def env_int(name: str, default: int, *, minimum: int | None = None) -> int:
    raw = clean_env(os.getenv(name))
    if not raw:
        value = default
    else:
        try:
            value = int(raw)
        except ValueError:
            logging.warning("%s が整数でないため既定値 %d を使用します。", name, default)
            value = default
    if minimum is not None:
        return max(minimum, value)
    return value


def env_bool(name: str, default: bool) -> bool:
    raw = clean_env(os.getenv(name))
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def read_keychain_generic_password(*, service: str, account: str) -> str:
    if not shutil.which("security"):
        return ""
    try:
        completed = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-s",
                service,
                "-a",
                account,
                "-w",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=KEYCHAIN_READ_TIMEOUT_SECONDS,
        )
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
        return ""
    return clean_env(completed.stdout)


def load_x_keychain_credentials(service: str = X_LOGIN_KEYCHAIN_SERVICE) -> tuple[str, str, str]:
    return (
        read_keychain_generic_password(
            service=service,
            account=X_LOGIN_KEYCHAIN_USERNAME_ACCOUNT,
        ),
        read_keychain_generic_password(
            service=service,
            account=X_LOGIN_KEYCHAIN_PASSWORD_ACCOUNT,
        ),
        read_keychain_generic_password(
            service=service,
            account=X_LOGIN_KEYCHAIN_EMAIL_ACCOUNT,
        ),
    )


@dataclass
class MonitorConfig:
    discord_token: str
    notify_channel_id: int
    target_accounts: list[str]
    state_path: Path
    user_data_dir: Path
    headless: bool
    interval_seconds: int
    parallelism: int
    max_posts_per_account: int
    max_notified_ids: int
    retry_count: int
    navigation_timeout_ms: int
    bootstrap_silent: bool
    sync_on_start_only: bool
    include_replies: bool
    include_pinned: bool
    use_fxtwitter: bool
    login_username: str
    login_password: str
    login_email: str
    lock_path: Path
    disable_browser_sandbox: bool

    @classmethod
    def from_env(cls) -> "MonitorConfig":
        load_dotenv()
        x_login_username, x_login_password, x_login_email = load_x_keychain_credentials(
            first_env("X_LOGIN_KEYCHAIN_SERVICE", default=X_LOGIN_KEYCHAIN_SERVICE)
        )

        discord_token = first_env("JOIN_TOKEN", "TOKEN")
        if not discord_token:
            raise ValueError("JOIN_TOKEN または TOKEN が未設定です。")

        notify_channel_raw = first_env(
            "TWITTER_FEED_CHANNEL_ID",
            "X_FEED_CHANNEL_ID",
            "JOIN_TARGET_CHANNEL_ID",
        )
        if not notify_channel_raw:
            raise ValueError(
                "TWITTER_FEED_CHANNEL_ID / X_FEED_CHANNEL_ID / JOIN_TARGET_CHANNEL_ID のいずれかを設定してください。"
            )
        try:
            notify_channel_id = int(notify_channel_raw)
        except ValueError as exc:
            raise ValueError(
                "通知先チャンネルIDが不正です。TWITTER_FEED_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID に整数を設定してください。"
            ) from exc

        account_raw = first_env("X_TARGET_USERS", "TWITTER_TARGET_USERS", default="elonmusk")
        target_accounts = parse_accounts(account_raw)
        if not target_accounts:
            raise ValueError("X_TARGET_USERS が空です。")

        account_file = first_env("X_TARGET_USERS_FILE", "TWITTER_TARGET_USERS_FILE")
        if account_file:
            account_path = Path(account_file)
            if account_path.exists():
                try:
                    account_file_text = read_local_text(account_path)
                except (OSError, UnicodeDecodeError, LocalTextFileTooLargeError):
                    logging.warning("X_TARGET_USERS_FILE を読めないため環境変数の対象アカウントを使用します。")
                    account_file_text = ""
                file_accounts = parse_accounts(account_file_text)
                if file_accounts:
                    target_accounts = file_accounts

        return cls(
            discord_token=discord_token,
            notify_channel_id=notify_channel_id,
            target_accounts=target_accounts,
            state_path=Path(first_env("X_STATE_PATH", default="x_feed_state.json")),
            user_data_dir=Path(first_env("X_USER_DATA_DIR", default=".playwright/x-feed-user-data")),
            headless=env_bool("X_HEADLESS", True),
            interval_seconds=env_int("X_CHECK_INTERVAL_SECONDS", 60, minimum=10),
            parallelism=env_int("X_PARALLELISM", 4, minimum=1),
            max_posts_per_account=env_int("X_MAX_POSTS_PER_ACCOUNT", 20, minimum=5),
            max_notified_ids=env_int("X_MAX_NOTIFIED_IDS", 500, minimum=100),
            retry_count=env_int("X_RETRY_COUNT", 2, minimum=1),
            navigation_timeout_ms=env_int("X_NAVIGATION_TIMEOUT_MS", 20000, minimum=5000),
            bootstrap_silent=env_bool("X_BOOTSTRAP_SILENT", True),
            sync_on_start_only=env_bool("X_SYNC_ON_START_ONLY", True),
            include_replies=env_bool("X_INCLUDE_REPLIES", False),
            include_pinned=env_bool("X_INCLUDE_PINNED", False),
            use_fxtwitter=env_bool("X_USE_FXTWITTER", True),
            login_username=first_env("X_LOGIN_USERNAME", "X_LOGIN_USER", default=x_login_username),
            login_password=first_env("X_LOGIN_PASSWORD", "X_PASSWORD", default=x_login_password),
            login_email=first_env("X_LOGIN_EMAIL", default=x_login_email),
            lock_path=Path(first_env("X_FEED_LOCK_PATH", default=".x_feed.lock")),
            disable_browser_sandbox=env_bool("X_DISABLE_BROWSER_SANDBOX", False),
        )


def build_browser_args(*, disable_browser_sandbox: bool | None = None) -> list[str]:
    args = [
        "--disable-dev-shm-usage",
        "--disable-blink-features=AutomationControlled",
    ]
    if disable_browser_sandbox is None:
        disable_browser_sandbox = env_bool("X_DISABLE_BROWSER_SANDBOX", False)
    if disable_browser_sandbox:
        args.extend(["--no-sandbox", "--disable-setuid-sandbox"])
    return args
