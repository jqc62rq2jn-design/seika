from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import unicodedata
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote
from urllib.parse import unquote

from external_command_limits import KEYCHAIN_READ_TIMEOUT_SECONDS
from hoyoverse_identity import (
    extract_hoyoverse_account_identity,
    hoyoverse_identity_matches,
    validate_expected_hoyoverse_identity,
)
from json_state_backup import JsonStateSchemaError, load_versioned_json_dict_with_backup
from state_schema import (
    require_bool,
    require_dict,
    require_non_negative_int,
    require_string,
    require_string_list,
)
from x_feed_config import build_browser_args
from x_feed_config import load_x_keychain_credentials
from x_feed_config import X_LOGIN_KEYCHAIN_SERVICE
from x_feed_scraper import XScraper

try:
    import discord
except ModuleNotFoundError as exc:
    raise SystemExit(
        "discord.py が見つかりません。`pip install discord.py` を実行してください。"
    ) from exc

try:
    from dotenv import load_dotenv
except ModuleNotFoundError as exc:
    raise SystemExit(
        "python-dotenv が見つかりません。`pip install python-dotenv` を実行してください。"
    ) from exc

_PLAYWRIGHT_INSTALL_MESSAGE = (
    "playwright が見つかりません。"
    "`pip install playwright && playwright install chromium` を実行してください。"
)

PLAYWRIGHT_AVAILABLE = True
_PLAYWRIGHT_IMPORT_ERROR: ModuleNotFoundError | None = None

try:
    from playwright.async_api import BrowserContext
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    from playwright.async_api import async_playwright
except ModuleNotFoundError as exc:
    PLAYWRIGHT_AVAILABLE = False
    _PLAYWRIGHT_IMPORT_ERROR = exc
    BrowserContext = Any

    class PlaywrightError(RuntimeError):
        pass

    class PlaywrightTimeoutError(PlaywrightError):
        pass

    class _MissingPlaywrightManager:
        async def __aenter__(self) -> Any:
            raise SystemExit(_PLAYWRIGHT_INSTALL_MESSAGE) from _PLAYWRIGHT_IMPORT_ERROR

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            return False

    def async_playwright() -> _MissingPlaywrightManager:
        return _MissingPlaywrightManager()


ZZZ_X_SEARCH_QUERIES_DEFAULT = ("from:ZenlessWorld",)
ZZZ_X_SEARCH_QUERY_DEFAULT = ZZZ_X_SEARCH_QUERIES_DEFAULT[0]
ZZZ_X_EXPECTED_AUTHOR = "ZenlessWorld"
ZZZ_X_SEARCH_LIMIT_DEFAULT = 10
ZZZ_SOURCE_POST_EXTRACTOR_VERSION = 2
ZZZ_MAX_KNOWN_CODES_DEFAULT = 500
ZZZ_LEGACY_RECHECK_LIMIT_DEFAULT = 5
REDEMPTION_URL_TEMPLATE = "https://zenless.hoyoverse.com/redemption?code={code}"
DISCORD_MESSAGE_MAX_LENGTH = 2000
HOYOVERSE_REDEMPTION_SERVER = "Asia"
HOYOVERSE_KEYCHAIN_SERVICE = "seika-hoyoverse"
HOYOVERSE_KEYCHAIN_EMAIL_ACCOUNT = "login_email"
HOYOVERSE_KEYCHAIN_PASSWORD_ACCOUNT = "login_password"
HOYOVERSE_KEYCHAIN_EXPECTED_UID_ACCOUNT = "expected_uid"
HOYOVERSE_KEYCHAIN_EXPECTED_NICKNAME_ACCOUNT = "expected_nickname"
REDEMPTION_CODE_SELECTOR = (
    "#web_cdkey_code, input[name='code'], input[placeholder*='Code'], "
    "input[placeholder*='コード']"
)
REDEMPTION_FORM_ANCESTOR_SELECTOR = (
    "xpath=ancestor::*[self::form or "
    "contains(concat(' ', normalize-space(@class), ' '), ' web-cdkey-form ')][1]"
)
REDEMPTION_SUBMIT_SELECTOR = (
    "button:has-text('Redeem'), button:has-text('Exchange'), button:has-text('Confirm'), "
    "button:has-text('交換'), button:has-text('確定'), div[role='button']:has-text('Redeem'), "
    "div[role='button']:has-text('Exchange'), div[role='button']:has-text('交換')"
)
REDEMPTION_SUBMIT_LABELS = frozenset({"redeem", "exchange", "confirm", "交換", "確定"})
CODE_TOKEN_RE = re.compile(r"(?<![A-Z0-9])[A-Z0-9]{5,24}(?![A-Z0-9])")
CODE_LABEL_RE = re.compile(r"\bcodes?\s*[:：]\s*([^\r\n]+)", re.IGNORECASE)
REDEMPTION_URL_CODE_RE = re.compile(
    r"zenless\.hoyoverse\.com/[^\s?#]*/?redemption\?[^\s#]*?\bcode=([A-Za-z0-9%]{5,48})",
    re.IGNORECASE,
)
INVISIBLE_CODE_CHARS_RE = re.compile(r"[\u200b-\u200f\ufeff]")
CODE_CONFUSABLE_TRANSLATION = str.maketrans(
    {
        "Α": "A",
        "Β": "B",
        "Ε": "E",
        "Ζ": "Z",
        "Η": "H",
        "Ι": "I",
        "Κ": "K",
        "Μ": "M",
        "Ν": "N",
        "Ο": "O",
        "Ρ": "P",
        "Τ": "T",
        "Υ": "Y",
        "Χ": "X",
        "α": "a",
        "β": "b",
        "ε": "e",
        "ζ": "z",
        "η": "h",
        "ι": "i",
        "κ": "k",
        "μ": "m",
        "ν": "n",
        "ο": "o",
        "ρ": "p",
        "τ": "t",
        "υ": "y",
        "χ": "x",
        "А": "A",
        "В": "B",
        "Е": "E",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "У": "Y",
        "Х": "X",
        "а": "a",
        "в": "b",
        "е": "e",
        "к": "k",
        "м": "m",
        "н": "h",
        "о": "o",
        "р": "p",
        "с": "c",
        "т": "t",
        "у": "y",
        "х": "x",
    }
)
TRIGGER_KEYWORDS = (
    "code",
    "redeem",
    "redemption",
    "exchange",
    "gift",
    "coupon",
    "bonus",
    "交換コード",
    "交換码",
    "兑换码",
    "コード",
)
SUCCESS_KEYWORDS = (
    "redeemed successfully",
    "redemption successful",
    "exchange successful",
    "交換成功",
    "交換に成功",
    "redemption code redeemed",
)
ALREADY_USED_KEYWORDS = (
    "already redeemed",
    "already used",
    "already claimed",
    "already in use",
    "すでに交換",
    "既に交換",
    "すでに使用",
    "既に使用",
    "受取済み",
)
INVALID_CODE_KEYWORDS = (
    "invalid redemption code",
    "invalid code",
    "redemption code error",
    "exchange code error",
    "code expired",
    "product code unavailable",
    "無効な交換コード",
    "引換コードは無効",
    "コードは無効",
    "入力した引換コードは無効",
    "交換コードエラー",
    "引換コード期限切れ",
    "コード期限切れ",
    "プロダクトコード使用不可",
    "該当交換コードは本プラットフォームで利用できません",
    "本プラットフォームで利用できません",
    "使用不可",
    "使用期限",
)
DISALLOWED_CODE_TOKENS = {
    "ACCOUNT",
    "ANDROID",
    "ANOTHER",
    "AVAILABLE",
    "ALTHOUGH",
    "ANYONE",
    "BANGBOO",
    "BECAUSE",
    "BELOW",
    "COMMENT",
    "CONFIRM",
    "CODES",
    "COUPON",
    "DECEASED",
    "DENNIES",
    "DENNY",
    "DIRECT",
    "DOWNLOAD",
    "ENERGY",
    "ENGINE",
    "EXCHANGE",
    "EXPIRE",
    "EXPIRED",
    "EXPIRES",
    "FIREFOX",
    "GLOBAL",
    "HTTPS",
    "HTTP",
    "HOYOVERSE",
    "INCLUDES",
    "INVALID",
    "INVESTIGATOR",
    "LIMITED",
    "LOGIN",
    "LIVESTREAM",
    "MODULE",
    "MODULES",
    "MATERIALS",
    "OFFICIAL",
    "ORDER",
    "OTHER",
    "POLYCHROME",
    "POLYCHROMES",
    "PROGRAM",
    "PROBABLY",
    "QUICKLY",
    "REFERENCE",
    "REDEEM",
    "REDEEMED",
    "REDEMPTION",
    "REMEMBER",
    "REWARD",
    "REWARDS",
    "SENIOR",
    "SERVER",
    "SPECIAL",
    "SUBMIT",
    "TODAY",
    "TOSHIYUKI",
    "UNDERCOVERRNB",
    "UNKNOWN",
    "UNTIL",
    "VALID",
    "VERSION",
    "ZENLESS",
    "ZENLESSWORLD",
    "ZENLESSZONEZERO",
    "ZZZERO",
}
STANDALONE_CODE_CONTEXT_KEYWORDS = (
    "code",
    "redeem code",
    "redemption code",
    "exchange code",
    "gift code",
    "coupon",
    "交換コード",
    "引換コード",
    "コード",
    "兑换码",
    "交換码",
)
STANDALONE_CODE_CONTEXT_QUALIFIERS = (
    "new",
    "gift",
    "bonus",
    "livestream",
    "live stream",
    "special program",
    "version",
    "available",
    "below",
    "of ",
)
REWARD_CONTEXT_KEYWORDS = (
    "polychrome",
    "denny",
    "dennies",
    "investigator",
    "w-engine",
    "module",
    "reward",
    "rewards",
    "valid until",
    "expired",
    "expires",
    "quick redeem",
)
UNKNOWN_RETRY_DELAYS_SECONDS = (10 * 60, 60 * 60, 6 * 60 * 60)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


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


def _isoformat(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse_datetime(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        normalized = raw.strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_list_env(raw: str) -> list[str]:
    items: list[str] = []
    for chunk in re.split(r"[\n,]+", raw):
        value = clean_env(chunk)
        if value:
            items.append(value)
    return items


def read_keychain_generic_password(*, service: str, account: str) -> str:
    security_path = shutil.which("security")
    if not security_path:
        return ""
    try:
        result = subprocess.run(
            [
                security_path,
                "find-generic-password",
                "-s",
                service,
                "-a",
                account,
                "-w",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=KEYCHAIN_READ_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 0:
        return ""
    return clean_env(result.stdout)


def load_hoyoverse_keychain_credentials() -> tuple[str, str]:
    return (
        read_keychain_generic_password(
            service=HOYOVERSE_KEYCHAIN_SERVICE,
            account=HOYOVERSE_KEYCHAIN_EMAIL_ACCOUNT,
        ),
        read_keychain_generic_password(
            service=HOYOVERSE_KEYCHAIN_SERVICE,
            account=HOYOVERSE_KEYCHAIN_PASSWORD_ACCOUNT,
        ),
    )


def load_hoyoverse_keychain_account_identity() -> tuple[str, str]:
    return (
        read_keychain_generic_password(
            service=HOYOVERSE_KEYCHAIN_SERVICE,
            account=HOYOVERSE_KEYCHAIN_EXPECTED_UID_ACCOUNT,
        ),
        read_keychain_generic_password(
            service=HOYOVERSE_KEYCHAIN_SERVICE,
            account=HOYOVERSE_KEYCHAIN_EXPECTED_NICKNAME_ACCOUNT,
        ),
    )


def normalize_code_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "").translate(CODE_CONFUSABLE_TRANSLATION)
    return INVISIBLE_CODE_CHARS_RE.sub("", normalized)


def normalize_code_token(code: str) -> str:
    return normalize_code_text(code).upper().strip()


def normalize_x_author(author: str) -> str:
    return unicodedata.normalize("NFKC", clean_env(author)).lstrip("@").casefold()


@dataclass
class MonitorConfig:
    notify_channel_id: int
    state_path: Path
    user_data_dir: Path
    headless: bool
    interval_seconds: int
    navigation_timeout_ms: int
    bootstrap_silent: bool
    login_email: str
    login_password: str
    expected_uid: str
    expected_nickname: str
    lock_path: Path
    disable_browser_sandbox: bool
    max_unknown_retries: int
    x_search_queries: list[str]
    x_search_limit: int
    x_login_username: str
    x_login_password: str
    x_login_email: str
    legacy_recheck_limit: int

    @classmethod
    def from_env(cls) -> "MonitorConfig":
        load_dotenv()
        login_email, login_password = load_hoyoverse_keychain_credentials()
        expected_uid, expected_nickname = load_hoyoverse_keychain_account_identity()
        expected_identity = validate_expected_hoyoverse_identity(
            expected_uid=expected_uid,
            expected_nickname=expected_nickname,
        )
        x_login_username, x_login_password, x_login_email = load_x_keychain_credentials(
            first_env(
                "ZZZ_REDEMPTION_X_LOGIN_KEYCHAIN_SERVICE",
                "X_LOGIN_KEYCHAIN_SERVICE",
                default=X_LOGIN_KEYCHAIN_SERVICE,
            )
        )

        notify_channel_raw = first_env(
            "ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID",
            "JOIN_TARGET_CHANNEL_ID",
        )
        if not notify_channel_raw:
            raise ValueError(
                "ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID を設定してください。"
            )
        try:
            notify_channel_id = int(notify_channel_raw)
        except ValueError as exc:
            raise ValueError(
                "通知先チャンネルIDが不正です。ZZZ_REDEMPTION_NOTIFY_CHANNEL_ID または JOIN_TARGET_CHANNEL_ID に整数を設定してください。"
            ) from exc

        x_search_queries = parse_list_env(
            first_env(
                "ZZZ_REDEMPTION_X_SEARCH_QUERIES",
                default="\n".join(ZZZ_X_SEARCH_QUERIES_DEFAULT),
            )
        )
        if not x_search_queries:
            x_search_queries = list(ZZZ_X_SEARCH_QUERIES_DEFAULT)
        return cls(
            notify_channel_id=notify_channel_id,
            state_path=Path(
                first_env(
                    "ZZZ_REDEMPTION_STATE_PATH",
                    default="data/zzz_redemption_state.json",
                )
            ),
            user_data_dir=Path(
                first_env(
                    "ZZZ_REDEMPTION_USER_DATA_DIR",
                    default=".playwright/zzz-redemption-user-data",
                )
            ),
            headless=env_bool("ZZZ_REDEMPTION_HEADLESS", True),
            interval_seconds=env_int(
                "ZZZ_REDEMPTION_CHECK_INTERVAL_SECONDS",
                60,
                minimum=60,
            ),
            navigation_timeout_ms=env_int(
                "ZZZ_REDEMPTION_NAVIGATION_TIMEOUT_MS",
                30000,
                minimum=5000,
            ),
            bootstrap_silent=env_bool("ZZZ_REDEMPTION_BOOTSTRAP_SILENT", False),
            login_email=login_email,
            login_password=login_password,
            expected_uid=expected_identity.uid,
            expected_nickname=expected_identity.nickname,
            lock_path=Path(
                first_env(
                    "ZZZ_REDEMPTION_LOCK_PATH",
                    default="data/.zzz_redemption.lock",
                )
            ),
            disable_browser_sandbox=env_bool("ZZZ_REDEMPTION_DISABLE_BROWSER_SANDBOX", False),
            max_unknown_retries=env_int("ZZZ_REDEMPTION_MAX_UNKNOWN_RETRIES", 3, minimum=1),
            x_search_queries=x_search_queries,
            x_search_limit=env_int(
                "ZZZ_REDEMPTION_X_SEARCH_LIMIT",
                ZZZ_X_SEARCH_LIMIT_DEFAULT,
                minimum=1,
            ),
            x_login_username=first_env(
                "ZZZ_REDEMPTION_X_LOGIN_USERNAME",
                "X_LOGIN_USERNAME",
                "X_LOGIN_USER",
                default=x_login_username,
            ),
            x_login_password=first_env(
                "ZZZ_REDEMPTION_X_LOGIN_PASSWORD",
                "X_LOGIN_PASSWORD",
                "X_PASSWORD",
                default=x_login_password,
            ),
            x_login_email=first_env(
                "ZZZ_REDEMPTION_X_LOGIN_EMAIL",
                "X_LOGIN_EMAIL",
                default=x_login_email,
            ),
            legacy_recheck_limit=env_int(
                "ZZZ_REDEMPTION_LEGACY_RECHECK_LIMIT",
                ZZZ_LEGACY_RECHECK_LIMIT_DEFAULT,
                minimum=0,
            ),
        )


@dataclass(frozen=True)
class RedemptionResult:
    code: str
    success: bool
    status: str
    detail: str


@dataclass(frozen=True)
class BoundRedemptionAction:
    code: str
    server_name: str
    code_input: Any
    submit_button: Any
    submit_label: str


@dataclass(frozen=True)
class SourcePost:
    post_id: str
    text: str
    url: str = ""
    query: str = ""
    author: str = ""


class JsonStateStore:
    def __init__(
        self,
        path: Path,
        *,
        max_known_codes: int = ZZZ_MAX_KNOWN_CODES_DEFAULT,
        max_retry_codes: int = 200,
        max_processed_posts: int = 500,
    ) -> None:
        self.path = path
        self.max_known_codes = max_known_codes
        self.max_retry_codes = max_retry_codes
        self.max_processed_posts = max_processed_posts
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state = self._load()
        self.dirty = False

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": 6,
            "bootstrapped": False,
            "known_codes": [],
            "retry_codes": {},
            "pending_redemptions": {},
            "code_results": {},
            "processed_posts": {},
            "success_notifications": {},
        }

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default_state()
        return load_versioned_json_dict_with_backup(
            self.path,
            default_factory=self._default_state,
            current_version=6,
            migrator=self._migrate_state,
            validator=self._validate_state,
            file_label="ZZZ redemption state",
        )

    @staticmethod
    def _migrate_state(state: dict[str, Any], from_version: int) -> dict[str, Any]:
        state.setdefault("bootstrapped", False)
        state.setdefault("known_codes", [])
        state.setdefault("retry_codes", {})
        state.setdefault("pending_redemptions", {})
        state.setdefault("code_results", {})
        state.setdefault("processed_posts", {})
        state.setdefault("success_notifications", {})

        retry_codes = state.get("retry_codes")
        if isinstance(retry_codes, dict):
            for entry in retry_codes.values():
                if not isinstance(entry, dict):
                    continue
                entry.setdefault("attempts", 0)
                entry.setdefault("next_retry_at", "")
                entry.setdefault("reason", "")

        processed_posts = state.get("processed_posts")
        if isinstance(processed_posts, dict):
            for entry in processed_posts.values():
                if not isinstance(entry, dict):
                    continue
                entry.setdefault("status", "processed")
                entry.setdefault("codes", [])
                entry.setdefault("url", "")
                entry.setdefault("extractor_version", 0)
                entry.setdefault("updated_at", "")

        notifications = state.get("success_notifications")
        code_results = state.get("code_results")
        if from_version < 4 and isinstance(notifications, dict) and isinstance(code_results, dict):
            for raw_code, raw_result in code_results.items():
                if not isinstance(raw_result, dict) or raw_result.get("status") != "success":
                    continue
                code = normalize_code_token(str(raw_code))
                if not code or code in notifications:
                    continue
                notifications[code] = {
                    "status": "sent",
                    "migrated_from_legacy": True,
                    "sent_at": clean_env(str(raw_result.get("updated_at", "") or "")),
                }
        return state

    @staticmethod
    def _validate_state(state: dict[str, Any]) -> None:
        require_bool(state.get("bootstrapped"), "bootstrapped")
        require_string_list(state.get("known_codes"), "known_codes")

        retry_codes = require_dict(state.get("retry_codes"), "retry_codes")
        for code, entry_value in retry_codes.items():
            require_string(code, "retry_codes key", allow_empty=False)
            entry = require_dict(entry_value, f"retry_codes.{code}")
            require_non_negative_int(entry.get("attempts"), f"retry_codes.{code}.attempts")
            require_string(entry.get("next_retry_at"), f"retry_codes.{code}.next_retry_at")
            require_string(entry.get("reason"), f"retry_codes.{code}.reason")

        pending_redemptions = require_dict(
            state.get("pending_redemptions"),
            "pending_redemptions",
        )
        for code, entry_value in pending_redemptions.items():
            require_string(code, "pending_redemptions key", allow_empty=False)
            entry = require_dict(entry_value, f"pending_redemptions.{code}")
            status = require_string(
                entry.get("status"),
                f"pending_redemptions.{code}.status",
                allow_empty=False,
            )
            if status not in {"pending", "unknown_after_submit"}:
                raise JsonStateSchemaError(
                    f"pending_redemptions.{code}.status must be 'pending' or "
                    "'unknown_after_submit'"
                )
            require_string(
                entry.get("created_at"),
                f"pending_redemptions.{code}.created_at",
                allow_empty=False,
            )
            require_string(
                entry.get("updated_at"),
                f"pending_redemptions.{code}.updated_at",
                allow_empty=False,
            )
            require_string(entry.get("reason"), f"pending_redemptions.{code}.reason")

        code_results = require_dict(state.get("code_results"), "code_results")
        for code, entry_value in code_results.items():
            require_string(code, "code_results key", allow_empty=False)
            entry = require_dict(entry_value, f"code_results.{code}")
            require_string(
                entry.get("status"),
                f"code_results.{code}.status",
                allow_empty=False,
            )
            if "attempts" in entry:
                require_non_negative_int(entry["attempts"], f"code_results.{code}.attempts")
            for field in ("reason", "updated_at"):
                if field in entry:
                    require_string(entry[field], f"code_results.{code}.{field}")

        processed_posts = require_dict(state.get("processed_posts"), "processed_posts")
        for post_id, entry_value in processed_posts.items():
            require_string(post_id, "processed_posts key", allow_empty=False)
            entry = require_dict(entry_value, f"processed_posts.{post_id}")
            require_string(
                entry.get("status"),
                f"processed_posts.{post_id}.status",
                allow_empty=False,
            )
            require_string_list(entry.get("codes"), f"processed_posts.{post_id}.codes")
            require_string(entry.get("url"), f"processed_posts.{post_id}.url")
            require_non_negative_int(
                entry.get("extractor_version"),
                f"processed_posts.{post_id}.extractor_version",
            )
            require_string(entry.get("updated_at"), f"processed_posts.{post_id}.updated_at")

        notifications = require_dict(
            state.get("success_notifications"),
            "success_notifications",
        )
        for code, entry_value in notifications.items():
            require_string(code, "success_notifications key", allow_empty=False)
            entry = require_dict(entry_value, f"success_notifications.{code}")
            status = require_string(
                entry.get("status"),
                f"success_notifications.{code}.status",
                allow_empty=False,
            )
            if status not in {"pending", "sent"}:
                raise JsonStateSchemaError(
                    f"success_notifications.{code}.status must be 'pending' or 'sent'"
                )
            if status == "pending":
                require_string(
                    entry.get("queued_at"),
                    f"success_notifications.{code}.queued_at",
                    allow_empty=False,
                )
                require_non_negative_int(
                    entry.get("attempts"),
                    f"success_notifications.{code}.attempts",
                )
                require_string(
                    entry.get("last_error"),
                    f"success_notifications.{code}.last_error",
                )
            if status == "sent":
                require_string(
                    entry.get("sent_at"),
                    f"success_notifications.{code}.sent_at",
                )
            if "last_attempt_at" in entry:
                require_string(
                    entry["last_attempt_at"],
                    f"success_notifications.{code}.last_attempt_at",
                )
            if "migrated_from_legacy" in entry:
                require_bool(
                    entry["migrated_from_legacy"],
                    f"success_notifications.{code}.migrated_from_legacy",
                )

    def is_bootstrapped(self) -> bool:
        return bool(self.state.get("bootstrapped"))

    def set_bootstrapped(self, value: bool) -> None:
        self.state["bootstrapped"] = bool(value)
        self.dirty = True

    def is_known(self, code: str) -> bool:
        code = normalize_code_token(code)
        return code in self.state.get("known_codes", [])

    def mark_known(self, code: str, *, status: str = "known") -> None:
        code = normalize_code_token(code)
        known_codes = list(self.state.setdefault("known_codes", []))
        self.state.setdefault("code_results", {})[code] = {
            "status": status or "known",
            "updated_at": _isoformat(utc_now()),
        }
        if code in known_codes:
            self.state.setdefault("retry_codes", {}).pop(code, None)
            self.state.setdefault("pending_redemptions", {}).pop(code, None)
            self.dirty = True
            return
        known_codes.append(code)
        if len(known_codes) > self.max_known_codes:
            known_codes = known_codes[-self.max_known_codes :]
        self.state["known_codes"] = known_codes
        self.state.setdefault("retry_codes", {}).pop(code, None)
        self.state.setdefault("pending_redemptions", {}).pop(code, None)
        self.dirty = True

    def mark_known_many(self, codes: list[str], *, status: str = "known") -> None:
        for code in codes:
            self.mark_known(code, status=status)

    def queue_success_notification(self, code: str) -> bool:
        code = normalize_code_token(code)
        if not code:
            return False
        notifications = dict(self.state.setdefault("success_notifications", {}))
        existing = notifications.get(code)
        if isinstance(existing, dict) and existing.get("status") in {"pending", "sent"}:
            return False
        notifications[code] = {
            "status": "pending",
            "queued_at": _isoformat(utc_now()),
            "attempts": 0,
            "last_error": "",
        }
        self.state["success_notifications"] = notifications
        self.dirty = True
        return True

    def pending_success_notification_codes(self) -> list[str]:
        notifications = self.state.setdefault("success_notifications", {})
        return [
            normalize_code_token(str(code))
            for code, entry in notifications.items()
            if isinstance(entry, dict)
            and entry.get("status") == "pending"
            and normalize_code_token(str(code))
        ]

    def mark_success_notification_failed(self, code: str, *, error: str) -> None:
        code = normalize_code_token(code)
        notifications = dict(self.state.setdefault("success_notifications", {}))
        entry = notifications.get(code)
        if not isinstance(entry, dict) or entry.get("status") != "pending":
            return
        updated = dict(entry)
        try:
            attempts = int(updated.get("attempts", 0) or 0)
        except (TypeError, ValueError):
            attempts = 0
        updated.update(
            {
                "attempts": attempts + 1,
                "last_attempt_at": _isoformat(utc_now()),
                "last_error": clean_env(error)[:200],
            }
        )
        notifications[code] = updated
        self.state["success_notifications"] = notifications
        self.dirty = True

    def mark_success_notification_sent(self, code: str) -> None:
        code = normalize_code_token(code)
        notifications = dict(self.state.setdefault("success_notifications", {}))
        entry = notifications.get(code)
        if not isinstance(entry, dict) or entry.get("status") != "pending":
            return
        updated = dict(entry)
        updated.update(
            {
                "status": "sent",
                "sent_at": _isoformat(utc_now()),
                "last_error": "",
            }
        )
        notifications[code] = updated
        while len(notifications) > self.max_known_codes:
            removable_code = next(
                (
                    candidate_code
                    for candidate_code, candidate in notifications.items()
                    if isinstance(candidate, dict) and candidate.get("status") == "sent"
                ),
                None,
            )
            if removable_code is None:
                break
            notifications.pop(removable_code, None)
        self.state["success_notifications"] = notifications
        self.dirty = True

    def has_terminal_result(self, code: str) -> bool:
        code = normalize_code_token(code)
        result = self.state.setdefault("code_results", {}).get(code)
        return isinstance(result, dict) and bool(result.get("status"))

    def _code_result_status(self, code: str) -> str:
        code = normalize_code_token(code)
        result = self.state.setdefault("code_results", {}).get(code)
        if not isinstance(result, dict):
            return ""
        return clean_env(str(result.get("status", "") or ""))

    def should_recheck_legacy_known(self, code: str) -> bool:
        code = normalize_code_token(code)
        return self.is_known(code) and not self.has_terminal_result(code)

    def can_attempt(
        self,
        code: str,
        *,
        now: datetime | None = None,
        include_known: bool = False,
    ) -> bool:
        code = normalize_code_token(code)
        if self._code_result_status(code) == "retry_exhausted":
            return False
        if self.has_pending_redemption(code):
            return False
        if self.is_known(code) and not include_known:
            return False
        retry_codes = self.state.setdefault("retry_codes", {})
        entry = retry_codes.get(code)
        if not isinstance(entry, dict):
            return True
        next_retry_at = _parse_datetime(entry.get("next_retry_at"))
        if next_retry_at is None:
            return True
        current = now or utc_now()
        return current >= next_retry_at

    def has_pending_redemption(self, code: str) -> bool:
        code = normalize_code_token(code)
        entry = self.state.setdefault("pending_redemptions", {}).get(code)
        return isinstance(entry, dict) and entry.get("status") in {
            "pending",
            "unknown_after_submit",
        }

    def mark_redemption_pending(
        self,
        code: str,
        *,
        now: datetime | None = None,
    ) -> None:
        code = normalize_code_token(code)
        if not code:
            raise ValueError("redemption code is required")
        current = now or utc_now()
        timestamp = _isoformat(current)
        pending = dict(self.state.setdefault("pending_redemptions", {}))
        existing = pending.get(code)
        if isinstance(existing, dict) and existing.get("status") in {
            "pending",
            "unknown_after_submit",
        }:
            raise RuntimeError(f"redemption requires reconciliation: {code}")
        pending[code] = {
            "status": "pending",
            "created_at": timestamp,
            "updated_at": timestamp,
            "reason": "",
        }
        self.state["pending_redemptions"] = pending
        self.state.setdefault("retry_codes", {}).pop(code, None)
        self.dirty = True

    def mark_redemption_unknown(
        self,
        code: str,
        *,
        reason: str,
        now: datetime | None = None,
    ) -> None:
        code = normalize_code_token(code)
        if not code:
            raise ValueError("redemption code is required")
        current = now or utc_now()
        timestamp = _isoformat(current)
        pending = dict(self.state.setdefault("pending_redemptions", {}))
        existing = pending.get(code)
        created_at = timestamp
        if isinstance(existing, dict):
            created_at = (
                clean_env(str(existing.get("created_at", "") or "")) or timestamp
            )
        pending[code] = {
            "status": "unknown_after_submit",
            "created_at": created_at,
            "updated_at": timestamp,
            "reason": clean_env(reason)[:240],
        }
        self.state["pending_redemptions"] = pending
        self.state.setdefault("retry_codes", {}).pop(code, None)
        self.dirty = True

    def reconcile_pending_redemption(self, code: str, *, outcome: str) -> None:
        code = normalize_code_token(code)
        normalized_outcome = clean_env(outcome).lower()
        if not self.has_pending_redemption(code):
            raise RuntimeError(f"pending redemption not found: {code}")
        if normalized_outcome == "not_submitted":
            self.state.setdefault("pending_redemptions", {}).pop(code, None)
            self.state.setdefault("retry_codes", {}).pop(code, None)
            self.state.setdefault("code_results", {}).pop(code, None)
            self.dirty = True
            return
        if normalized_outcome not in {"success", "already_redeemed", "invalid"}:
            raise ValueError(
                "outcome must be one of: success, already_redeemed, invalid, not_submitted"
            )
        self.mark_known(code, status=normalized_outcome)
        if normalized_outcome == "success":
            self.queue_success_notification(code)

    def schedule_retry(
        self,
        code: str,
        *,
        now: datetime | None = None,
        retry_delays_seconds: tuple[int, ...] = UNKNOWN_RETRY_DELAYS_SECONDS,
        retry_limit: int = 3,
        reason: str = "",
    ) -> str:
        code = normalize_code_token(code)
        if self.has_pending_redemption(code):
            return "pending_reconciliation"
        current = now or utc_now()
        retry_codes = dict(self.state.setdefault("retry_codes", {}))
        raw_entry = retry_codes.get(code)
        attempts = 0
        if isinstance(raw_entry, dict):
            try:
                attempts = int(raw_entry.get("attempts", 0) or 0)
            except (TypeError, ValueError):
                attempts = 0
        attempts += 1
        result = "scheduled"
        if attempts > retry_limit:
            retry_codes.pop(code, None)
            self.state["retry_codes"] = retry_codes
            self.state.setdefault("code_results", {})[code] = {
                "status": "retry_exhausted",
                "attempts": attempts,
                "reason": reason,
                "updated_at": _isoformat(current),
            }
            self.dirty = True
            return "exhausted"
        delay_seconds = retry_delays_seconds[min(attempts - 1, len(retry_delays_seconds) - 1)]
        retry_codes[code] = {
            "attempts": attempts,
            "next_retry_at": _isoformat(current + timedelta(seconds=delay_seconds)),
            "reason": reason,
        }
        if len(retry_codes) > self.max_retry_codes:
            oldest_code = next(iter(retry_codes))
            retry_codes.pop(oldest_code, None)
        self.state["retry_codes"] = retry_codes
        self.dirty = True
        return result

    def is_post_processed(
        self,
        post_id: str,
        *,
        extractor_version: int = ZZZ_SOURCE_POST_EXTRACTOR_VERSION,
    ) -> bool:
        post_id = clean_env(post_id)
        if not post_id:
            return False
        processed_posts = self.state.setdefault("processed_posts", {})
        entry = processed_posts.get(post_id)
        if entry is None:
            return False
        if isinstance(entry, dict) and clean_env(str(entry.get("status", ""))) == "no_code":
            try:
                stored_version = int(entry.get("extractor_version", 0) or 0)
            except (TypeError, ValueError):
                stored_version = 0
            return stored_version >= extractor_version
        return True

    def mark_post_processed(
        self,
        post_id: str,
        *,
        status: str,
        codes: list[str] | None = None,
        url: str = "",
        extractor_version: int = ZZZ_SOURCE_POST_EXTRACTOR_VERSION,
    ) -> None:
        post_id = clean_env(post_id)
        if not post_id:
            return
        processed_posts = dict(self.state.setdefault("processed_posts", {}))
        normalized_codes = []
        for code in codes or []:
            normalized_code = normalize_code_token(code)
            if normalized_code:
                normalized_codes.append(normalized_code)
        processed_posts[post_id] = {
            "status": status or "processed",
            "codes": normalized_codes,
            "url": clean_env(url),
            "extractor_version": extractor_version,
            "updated_at": _isoformat(utc_now()),
        }
        while len(processed_posts) > self.max_processed_posts:
            oldest_post_id = next(iter(processed_posts))
            processed_posts.pop(oldest_post_id, None)
        self.state["processed_posts"] = processed_posts
        self.dirty = True

    def save(self, force: bool = False) -> None:
        if not self.dirty and not force:
            return
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        self.dirty = False


def _line_focuses_code(line_upper: str, code: str) -> bool:
    normalized = " ".join(line_upper.split())
    if normalized == code:
        return True
    wrappers = (
        f"[{code}]",
        f"({code})",
        f"「{code}」",
        f'"{code}"',
        f"CODE={code}",
        f"CODE: {code}",
        f"CODE {code}",
        f"REDEEM CODE {code}",
    )
    return any(wrapper in normalized for wrapper in wrappers)


def _line_starts_with_code(line_upper: str, code: str) -> bool:
    stripped = line_upper.strip()
    if stripped == code:
        return True
    if not stripped.startswith(code):
        return False
    suffix = stripped[len(code) :]
    return not suffix or suffix[0] in {" ", "\t", "-", ":", "|", "/", ")", "]", "」", '"'}


def _line_starts_with_code_listing(line_upper: str, code: str) -> bool:
    stripped = line_upper.strip()
    if not stripped.startswith(code):
        return False
    suffix = stripped[len(code) :].lstrip()
    return suffix.startswith(("-", ":", "|", "/", ")", "]", "」", '"'))


def _line_has_code_trigger_before_token(line_upper: str, code: str) -> bool:
    index = line_upper.find(code)
    if index <= 0:
        return False
    prefix = line_upper[:index]
    for marker in ("CODES", "CODE", "交換コード", "引換コード", "兑换码", "コード"):
        marker_index = prefix.rfind(marker)
        if marker_index < 0:
            continue
        tail = prefix[marker_index + len(marker) :]
        if not re.sub(r"[\s:：=\-/,|#]+", "", tail):
            return True
        tail_tokens = [
            token
            for token in re.findall(r"[A-Z0-9]+", tail.upper())
            if token not in {"AND", "OR"}
        ]
        if tail_tokens and all(
            CODE_TOKEN_RE.fullmatch(token)
            and token not in DISALLOWED_CODE_TOKENS
            and sum(char.isalpha() for char in token) >= 4
            for token in tail_tokens
        ):
            return True
    return False


def _has_reward_context(line_lower: str) -> bool:
    return any(keyword in line_lower for keyword in REWARD_CONTEXT_KEYWORDS)


def _has_standalone_code_context(line_lower: str) -> bool:
    if not any(keyword in line_lower for keyword in STANDALONE_CODE_CONTEXT_KEYWORDS):
        return False
    return _has_reward_context(line_lower) or any(
        keyword in line_lower for keyword in STANDALONE_CODE_CONTEXT_QUALIFIERS
    )


def _add_candidate(candidates: list[str], seen: set[str], code: str) -> None:
    normalized = normalize_code_token(code)
    if normalized and normalized not in seen:
        seen.add(normalized)
        candidates.append(normalized)


def _extract_redemption_url_codes(line: str) -> list[str]:
    codes: list[str] = []
    for match in REDEMPTION_URL_CODE_RE.finditer(line):
        raw = unquote(match.group(1).split("&", 1)[0])
        code = normalize_code_token(raw)
        if CODE_TOKEN_RE.fullmatch(code):
            codes.append(code)
    return codes


def _extract_code_label_codes(line: str) -> list[str]:
    codes: list[str] = []
    normalized_line = normalize_code_text(line)
    for match in CODE_LABEL_RE.finditer(normalized_line):
        raw_value = match.group(1).strip()
        if not raw_value:
            continue
        normalized_value = normalize_code_token(raw_value)
        if CODE_TOKEN_RE.fullmatch(normalized_value):
            codes.append(normalized_value)
            continue
        value_upper = normalize_code_text(raw_value).upper()
        for token_match in CODE_TOKEN_RE.finditer(value_upper):
            codes.append(normalize_code_token(token_match.group(0)))
    return codes


def extract_candidate_codes(
    text: str,
    *,
    assume_code_context: bool = False,
    code_label_only: bool = False,
) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()
    trigger_window = 0
    standalone_code_window = 0
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        normalized_line = normalize_code_text(line)
        for code in _extract_code_label_codes(normalized_line):
            if code not in DISALLOWED_CODE_TOKENS:
                _add_candidate(candidates, seen, code)
        redemption_url_codes = set(_extract_redemption_url_codes(normalized_line))
        for code in redemption_url_codes:
            _add_candidate(candidates, seen, code)
        if code_label_only:
            continue
        line_upper = normalized_line.upper()
        line_lower = normalized_line.lower()
        line_has_trigger = any(keyword in line_lower for keyword in TRIGGER_KEYWORDS)
        contextual_trigger = assume_code_context or line_has_trigger or trigger_window > 0
        standalone_code_context = assume_code_context or _has_standalone_code_context(line_lower)
        contextual_standalone_code = standalone_code_context or standalone_code_window > 0
        reward_context = _has_reward_context(line_lower)
        for match in CODE_TOKEN_RE.finditer(line_upper):
            code = match.group(0)
            digit_count = sum(char.isdigit() for char in code)
            alpha_count = sum(char.isalpha() for char in code)
            if alpha_count < 4:
                continue
            if code in DISALLOWED_CODE_TOKENS:
                continue
            line_focuses_code = _line_focuses_code(line_upper, code)
            line_starts_with_code = _line_starts_with_code(line_upper, code)
            line_starts_listing = _line_starts_with_code_listing(line_upper, code)
            line_trigger_precedes_code = _line_has_code_trigger_before_token(line_upper, code)
            from_redemption_url = code in redemption_url_codes
            line_is_single_token = " ".join(line_upper.split()) == code
            explicit_code_label = line_focuses_code and not line_is_single_token and line_has_trigger
            if digit_count >= 2:
                if not (
                    contextual_trigger
                    or code.startswith("ZZZ")
                    or from_redemption_url
                    or (line_starts_with_code and reward_context)
                ):
                    continue
            else:
                if len(code) < 5:
                    continue
                if not (
                    from_redemption_url
                    or explicit_code_label
                    or (line_has_trigger and line_trigger_precedes_code)
                    or (line_is_single_token and contextual_standalone_code)
                    or (line_starts_listing and reward_context)
                    or (code.startswith("ZZZ") and len(code) >= 5 and contextual_standalone_code)
                ):
                    continue
            if code in seen:
                continue
            _add_candidate(candidates, seen, code)
        trigger_window = 1 if line_has_trigger else max(trigger_window - 1, 0)
        standalone_code_window = 1 if standalone_code_context else max(standalone_code_window - 1, 0)
    return candidates


class XSearchCodeSource:
    def __init__(self, scraper: XScraper, config: MonitorConfig) -> None:
        self.scraper = scraper
        self.config = config
        self.logger = logging.getLogger(__name__)

    async def fetch_source_text(self) -> str:
        posts = await self.fetch_source_posts()
        return "\n".join(post.text for post in posts if post.text.strip())

    async def fetch_source_posts(self) -> list[SourcePost]:
        posts: list[SourcePost] = []
        seen_post_ids: set[str] = set()
        seen_texts: set[str] = set()
        errors: list[str] = []
        for query in self.config.x_search_queries:
            try:
                query_posts = await self._fetch_query_posts(query, limit=self.config.x_search_limit)
            except Exception as exc:
                errors.append(f"{query}:{type(exc).__name__}:{exc}")
                continue
            for post in query_posts:
                post_id = clean_env(post.post_id)
                text = post.text.strip()
                if not text:
                    continue
                if post_id:
                    if post_id in seen_post_ids:
                        continue
                    seen_post_ids.add(post_id)
                elif text in seen_texts:
                    continue
                seen_texts.add(text)
                posts.append(post)
        if posts:
            return self._limit_source_posts(posts)
        if errors:
            raise RuntimeError(" / ".join(errors[:3]))
        return posts

    async def _fetch_query_text(self, query: str) -> str:
        posts = await self._fetch_query_posts(query, limit=self.config.x_search_limit)
        return "\n".join(post.text for post in posts if post.text.strip())

    async def _fetch_query_posts(self, query: str, *, limit: int) -> list[SourcePost]:
        fetch_tweets = getattr(self.scraper, "fetch_search_tweets", None)
        if not callable(fetch_tweets):
            raise RuntimeError(
                "X structured results with author provenance are required for redemption"
            )

        tweets = await fetch_tweets(query, limit)
        tweet_posts: list[SourcePost] = []
        expected_author = normalize_x_author(ZZZ_X_EXPECTED_AUTHOR)
        for tweet in tweets:
            author = clean_env(str(getattr(tweet, "account", "") or ""))
            if normalize_x_author(author) != expected_author:
                self.logger.warning(
                    "[zzz_redemption] ignored X result with untrusted author query=%s author=%s",
                    query,
                    author or "<missing>",
                )
                continue
            text = str(getattr(tweet, "text", "") or "").strip()
            if not text:
                continue
            tweet_posts.append(
                SourcePost(
                    post_id=clean_env(str(getattr(tweet, "tweet_id", "") or "")),
                    text=text,
                    url=clean_env(str(getattr(tweet, "url", "") or "")),
                    query=query,
                    author=author,
                )
            )
        return tweet_posts

    def _limit_source_posts(self, posts: list[SourcePost]) -> list[SourcePost]:
        limit = max(1, int(getattr(self.config, "x_search_limit", ZZZ_X_SEARCH_LIMIT_DEFAULT)))
        structured_posts = [post for post in posts if clean_env(post.post_id)]
        fallback_posts = [post for post in posts if not clean_env(post.post_id)]
        if structured_posts:
            structured_posts.sort(key=self._post_sort_key, reverse=True)
            return structured_posts[:limit]
        return fallback_posts[:limit]

    @staticmethod
    def _post_sort_key(post: SourcePost) -> tuple[int, str]:
        post_id = clean_env(post.post_id)
        try:
            return (int(post_id), post_id)
        except ValueError:
            return (0, post_id)


class CodeSource(Protocol):
    async def fetch_source_text(self) -> str: ...


class HoyoverseRedeemer:
    def __init__(
        self,
        context: BrowserContext,
        timeout_ms: int,
        *,
        login_email: str,
        login_password: str,
        expected_uid: str,
        expected_nickname: str = "",
    ) -> None:
        self.context = context
        self.timeout_ms = timeout_ms
        self.login_email = clean_env(login_email)
        self.login_password = clean_env(login_password)
        self.expected_identity = validate_expected_hoyoverse_identity(
            expected_uid=expected_uid,
            expected_nickname=expected_nickname,
        )

    async def redeem_code(
        self,
        code: str,
        *,
        before_submit: Callable[[], Awaitable[None]] | None = None,
    ) -> RedemptionResult:
        if before_submit is None:
            raise RuntimeError("durable redemption checkpoint callback is required")
        page = await self.context.new_page()
        url = REDEMPTION_URL_TEMPLATE.format(code=quote(code))
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            with suppress(PlaywrightTimeoutError):
                await page.wait_for_load_state("networkidle", timeout=min(self.timeout_ms, 10000))
            await self._ensure_server_selected(page, HOYOVERSE_REDEMPTION_SERVER)
            await self._ensure_logged_in(page)
            await self._ensure_server_selected(page, HOYOVERSE_REDEMPTION_SERVER)
            await self._assert_expected_account(page)
            code_input = await self._ensure_code_filled(page, code)
            # コード入力後にセッションやroleが変わっても、submit直前で必ず停止できるよう再照合する。
            await self._assert_expected_account(page)
            action = await self._bind_redemption_action(
                page,
                code_input=code_input,
                code=code,
                server_name=HOYOVERSE_REDEMPTION_SERVER,
            )
            await self._submit(page, action=action, before_submit=before_submit)
            status, detail = await self._detect_result(page)
            return RedemptionResult(
                code=code,
                success=status == "success",
                status=status,
                detail=detail,
            )
        finally:
            await page.close()

    async def _ensure_logged_in(self, page) -> None:
        login_frame = self._find_login_frame(page)
        if login_frame is None and not await self._needs_login(page):
            return
        if not self.login_email or not self.login_password:
            raise RuntimeError(
                "HoYoverse ログインが必要ですが、macOS Keychain `seika-hoyoverse` の "
                "`login_email` / `login_password` が見つかりません。"
            )

        if login_frame is None:
            await self._click_first_visible(
                page,
                "button:has-text('Log In'), button:has-text('Login'), button:has-text('ログイン'), "
                "a:has-text('Log In'), a:has-text('Login'), a:has-text('ログイン'), "
                ".mihoyo-account-role__content, .web-cdkey-user__logout, "
                "div[role='button']:has-text('Log In'), div[role='button']:has-text('Login'), div[role='button']:has-text('ログイン')",
            )
            await page.wait_for_timeout(1200)
            login_frame = self._find_login_frame(page)

        login_root = login_frame or page

        filled_email = await self._type_first_visible(
            login_root,
            "input[name='username'], input[type='email'], input[name='email'], "
            "input[autocomplete='email'], input[placeholder*='Email'], input[placeholder*='メール']",
            self.login_email,
        )
        if not filled_email:
            raise RuntimeError("HoYoverse ログイン画面のメール入力欄を検出できませんでした。")

        if not await self._type_first_visible(
            login_root,
            "input[type='password'], input[name='password'], input[autocomplete='current-password']",
            self.login_password,
        ):
            raise RuntimeError("HoYoverse ログイン画面のパスワード入力欄を検出できませんでした。")

        await login_root.wait_for_timeout(300)
        clicked = await self._click_first_visible(
            login_root,
            "button:has-text('Log In'), button:has-text('Login'), button:has-text('ログイン'), "
            "button:has-text('Sign In'), div[role='button']:has-text('Log In'), div[role='button']:has-text('ログイン')",
        )
        if not clicked:
            password_target = await self._find_visible_target(
                login_root,
                "input[type='password'], input[name='password'], input[autocomplete='current-password']",
                timeout_ms=min(self.timeout_ms, 3000),
            )
            if password_target is not None:
                with suppress(PlaywrightTimeoutError, PlaywrightError):
                    await password_target.press("Enter")
        await page.wait_for_timeout(2500)
        with suppress(PlaywrightTimeoutError):
            await page.wait_for_load_state("networkidle", timeout=min(self.timeout_ms, 10000))
        if self._find_login_frame(page) is not None or await self._needs_login(page):
            raise RuntimeError("HoYoverse ログイン後もログイン画面から遷移できませんでした。")

    async def _assert_expected_account(self, page) -> None:
        identity_text = await self._read_first_visible_text(
            page,
            (
                ".mihoyo-account-role__content",
                ".web-cdkey-user__name",
                ".web-cdkey-user",
                ".web-cdkey-form__select--role",
            ),
            timeout_ms=min(self.timeout_ms, 4000),
        )
        identity = extract_hoyoverse_account_identity(
            identity_text,
            allow_unlabeled_uid=True,
        )
        if identity is None:
            try:
                body_text = (await page.locator("body").inner_text()).strip()
            except (PlaywrightTimeoutError, PlaywrightError):
                body_text = ""
            identity = extract_hoyoverse_account_identity(body_text)
        if identity is None:
            raise RuntimeError(
                "HoYoVerse 交換画面からアカウントUIDを一意に取得できないため交換を停止します。"
            )
        if not hoyoverse_identity_matches(identity, self.expected_identity):
            raise RuntimeError(
                "HoYoVerse 交換画面のアカウントがKeychainの期待identityと一致しないため交換を停止します。"
            )

    async def _ensure_server_selected(self, page, server_name: str) -> None:
        current = await self._current_server_name(page)
        if current == server_name:
            return
        toggle = await self._find_visible_target(
            page,
            ".web-cdkey-form__select--toggle",
            timeout_ms=min(self.timeout_ms, 6000),
        )
        if toggle is None:
            if current:
                return
            raise RuntimeError("HoYoVerse サーバープルダウンを検出できませんでした。")
        try:
            await toggle.click()
        except (PlaywrightTimeoutError, PlaywrightError) as exc:
            raise RuntimeError(f"HoYoVerse サーバープルダウンを開けませんでした: {exc}") from exc
        await page.wait_for_timeout(500)
        option_selected = await page.evaluate(
            """
() => {
  const target = Array.from(document.querySelectorAll('.web-cdkey-form__select--option')).find(
    (el) => (el.innerText || '').trim() === %s
  );
  if (!target) {
    return false;
  }
  target.click();
  target.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
  target.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
  target.dispatchEvent(new MouseEvent('click', { bubbles: true }));
  return true;
}
"""
            % json.dumps(server_name)
        )
        if not option_selected:
            raise RuntimeError(f"HoYoVerse サーバー `{server_name}` を選択できませんでした。")
        await page.wait_for_timeout(1200)
        current = await self._current_server_name(page)
        if current != server_name:
            raise RuntimeError(
                f"HoYoVerse サーバー選択後の表示が想定外です。expected={server_name} actual={current or '<empty>'}"
            )

    async def _ensure_code_filled(self, page, code: str):
        expected_code = normalize_code_token(code)
        target = await self._find_unique_visible_target(
            page,
            REDEMPTION_CODE_SELECTOR,
            timeout_ms=3000,
        )
        try:
            current = normalize_code_token(await target.input_value())
            if current != expected_code:
                await target.click()
                await target.fill(expected_code)
            readback = normalize_code_token(await target.input_value())
        except (PlaywrightTimeoutError, PlaywrightError) as exc:
            raise RuntimeError(f"交換コード入力に失敗しました: {exc}") from exc
        if readback != expected_code:
            raise RuntimeError(
                "交換コード入力後の値が一致しません。"
                f" expected={expected_code} actual={readback or '<empty>'}"
            )
        return target

    async def _bind_redemption_action(
        self,
        page,
        *,
        code_input,
        code: str,
        server_name: str,
    ) -> BoundRedemptionAction:
        current_server = await self._current_server_name(page)
        if current_server != server_name:
            raise RuntimeError(
                "交換submit直前のサーバーが一致しません。"
                f" expected={server_name} actual={current_server or '<empty>'}"
            )
        readback = normalize_code_token(await code_input.input_value())
        expected_code = normalize_code_token(code)
        if readback != expected_code:
            raise RuntimeError(
                "交換submit直前のコードが一致しません。"
                f" expected={expected_code} actual={readback or '<empty>'}"
            )

        form = code_input.locator(REDEMPTION_FORM_ANCESTOR_SELECTOR)
        if await form.count() != 1:
            raise RuntimeError(
                "交換コード入力欄を一意な交換formへ結び付けられませんでした。"
            )
        submit_locator = await self._find_unique_visible_target(
            form,
            REDEMPTION_SUBMIT_SELECTOR,
            timeout_ms=min(self.timeout_ms, 6000),
        )
        submit_label = " ".join((await submit_locator.inner_text()).split()).casefold()
        if submit_label not in REDEMPTION_SUBMIT_LABELS:
            raise RuntimeError(
                f"交換formのsubmit labelが想定外です: {submit_label or '<empty>'}"
            )
        code_handle = await code_input.element_handle()
        submit_handle = await submit_locator.element_handle()
        if code_handle is None or submit_handle is None:
            raise RuntimeError("交換formのDOM actionを固定できませんでした。")
        return BoundRedemptionAction(
            code=expected_code,
            server_name=server_name,
            code_input=code_handle,
            submit_button=submit_handle,
            submit_label=submit_label,
        )

    async def _validate_bound_redemption_action(
        self,
        page,
        action: BoundRedemptionAction,
    ) -> None:
        current_server = await self._current_server_name(page)
        if current_server != action.server_name:
            raise RuntimeError("永続checkpoint前後で交換サーバーが変化しました。")
        readback = normalize_code_token(await action.code_input.input_value())
        if readback != action.code:
            raise RuntimeError("永続checkpoint前後で交換コードが変化しました。")
        if not await action.code_input.is_visible():
            raise RuntimeError("検証済みの交換コード入力欄が表示されていません。")
        if (
            not await action.submit_button.is_visible()
            or not await action.submit_button.is_enabled()
        ):
            raise RuntimeError("検証済みの交換submit controlが操作可能ではありません。")
        submit_label = " ".join(
            (await action.submit_button.inner_text()).split()
        ).casefold()
        if submit_label != action.submit_label:
            raise RuntimeError("永続checkpoint前後で交換submit controlが変化しました。")
        same_form = await action.submit_button.evaluate(
            """(button, input) => {
                const form = input.closest('form, .web-cdkey-form');
                return Boolean(
                    input.isConnected && button.isConnected && form && form.contains(button)
                );
            }""",
            action.code_input,
        )
        if not same_form:
            raise RuntimeError(
                "交換コードとsubmit controlが同じ接続済みformにありません。"
            )

    async def _submit(
        self,
        page,
        *,
        action: BoundRedemptionAction,
        before_submit: Callable[[], Awaitable[None]],
    ) -> None:
        await self._validate_bound_redemption_action(page, action)
        await before_submit()
        # checkpoint保存中のDOM差し替えも検出して、同じElementHandleだけをclickする。
        await self._validate_bound_redemption_action(page, action)
        await action.submit_button.click()
        await page.wait_for_timeout(1500)

    async def _detect_result(self, page) -> tuple[str, str]:
        deadline = asyncio.get_running_loop().time() + max(5, self.timeout_ms / 1000)
        last_text = ""
        while asyncio.get_running_loop().time() < deadline:
            dialog_text = await self._read_first_visible_text(
                page,
                (
                    ".exchange-res-dialog .state-msg",
                    ".exchange-res-dialog",
                    ".dialog-content",
                    ".custom-mihoyo-common-container",
                ),
                timeout_ms=400,
            )
            if dialog_text:
                normalized_dialog = " ".join(dialog_text.split()).lower()
                if any(keyword in normalized_dialog for keyword in SUCCESS_KEYWORDS):
                    return "success", "success"
                if any(keyword in normalized_dialog for keyword in ALREADY_USED_KEYWORDS):
                    return "already_redeemed", "already_redeemed"
                if any(keyword in normalized_dialog for keyword in INVALID_CODE_KEYWORDS):
                    return "invalid", "invalid"
                return "submitted", normalized_dialog[:240]
            text = (await page.locator("body").inner_text()).strip()
            normalized = " ".join(text.split()).lower()
            last_text = normalized
            if any(keyword in normalized for keyword in SUCCESS_KEYWORDS):
                return "success", "success"
            if any(keyword in normalized for keyword in ALREADY_USED_KEYWORDS):
                return "already_redeemed", "already_redeemed"
            if any(keyword in normalized for keyword in INVALID_CODE_KEYWORDS):
                return "invalid", "invalid"
            await page.wait_for_timeout(500)
        return "submitted", last_text[:240]

    async def _needs_login(self, page) -> bool:
        url = (page.url or "").lower()
        if "login" in url or "account.hoyoverse.com" in url:
            return True
        if self._find_login_frame(page) is not None:
            return True
        return await self._has_visible(
            page,
            "input[type='password'], input[name='password'], button:has-text('Log In'), button:has-text('Login'), button:has-text('ログイン')",
            timeout_ms=1200,
        )

    def _find_login_frame(self, page):
        for frame in page.frames:
            if "account.hoyoverse.com" in (frame.url or "").lower():
                return frame
        return None

    async def _current_server_name(self, page) -> str:
        try:
            text = await page.locator(".web-cdkey-form__select--toggle").inner_text(timeout=3000)
        except (PlaywrightTimeoutError, PlaywrightError):
            return ""
        normalized = " ".join(text.split())
        if not normalized or normalized.lower() == "select a server":
            return ""
        return normalized

    async def _find_visible_target(self, page, selector: str, *, timeout_ms: int):
        locator = page.locator(selector)
        count = await locator.count()
        if count <= 0:
            return None
        max_candidates = min(count, 12)
        deadline = asyncio.get_running_loop().time() + max(0.2, timeout_ms / 1000)
        while asyncio.get_running_loop().time() < deadline:
            for index in range(max_candidates):
                target = locator.nth(index)
                try:
                    if await target.is_visible():
                        return target
                except PlaywrightError:
                    continue
            await page.wait_for_timeout(120)
        return None

    async def _find_unique_visible_target(
        self, page, selector: str, *, timeout_ms: int
    ):
        locator = page.locator(selector)
        count = await locator.count()
        if count <= 0:
            raise RuntimeError("必要な交換controlが見つかりませんでした。")
        if count > 12:
            raise RuntimeError("交換control候補が多すぎるため一意性を検証できません。")
        max_candidates = count
        deadline = asyncio.get_running_loop().time() + max(0.2, timeout_ms / 1000)
        while asyncio.get_running_loop().time() < deadline:
            visible_targets = []
            for index in range(max_candidates):
                target = locator.nth(index)
                try:
                    if await target.is_visible():
                        visible_targets.append(target)
                except PlaywrightError:
                    continue
            if len(visible_targets) > 1:
                raise RuntimeError(
                    "交換controlが複数表示されているため操作を停止します。"
                )
            if len(visible_targets) == 1:
                return visible_targets[0]
            await page.wait_for_timeout(120)
        raise RuntimeError("必要な交換controlが表示されませんでした。")

    async def _has_visible(
        self, page, selector: str, *, timeout_ms: int = 1200
    ) -> bool:
        return (
            await self._find_visible_target(page, selector, timeout_ms=timeout_ms)
            is not None
        )

    async def _read_first_visible_text(
        self,
        page,
        selectors: tuple[str, ...],
        *,
        timeout_ms: int,
    ) -> str:
        for selector in selectors:
            target = await self._find_visible_target(page, selector, timeout_ms=timeout_ms)
            if target is None:
                continue
            try:
                text = (await target.inner_text()).strip()
            except (PlaywrightTimeoutError, PlaywrightError):
                continue
            if text:
                return text
        return ""

    async def _fill_first_visible(self, page, selector: str, value: str) -> bool:
        if not value:
            return False
        target = await self._find_visible_target(page, selector, timeout_ms=min(self.timeout_ms, 6000))
        if target is None:
            return False
        try:
            await target.click()
            await target.fill(value)
            return True
        except (PlaywrightTimeoutError, PlaywrightError):
            return False

    async def _type_first_visible(self, page, selector: str, value: str) -> bool:
        if not value:
            return False
        target = await self._find_visible_target(page, selector, timeout_ms=min(self.timeout_ms, 6000))
        if target is None:
            return False
        try:
            await target.click()
            with suppress(PlaywrightTimeoutError, PlaywrightError):
                await target.fill("")
            await target.type(value, delay=30)
            return True
        except (PlaywrightTimeoutError, PlaywrightError):
            return False

    async def _click_first_visible(self, page, selector: str) -> bool:
        target = await self._find_visible_target(page, selector, timeout_ms=min(self.timeout_ms, 6000))
        if target is None:
            return False
        try:
            await target.click()
            return True
        except (PlaywrightTimeoutError, PlaywrightError):
            return False


class ZZZRedemptionMonitor:
    def __init__(
        self,
        discord_client: discord.Client,
        config: MonitorConfig,
        source: CodeSource,
        redeemer: HoyoverseRedeemer,
        state_store: JsonStateStore,
        *,
        notify_allowed_resolver: Callable[[int], bool] | None = None,
    ) -> None:
        self.discord_client = discord_client
        self.config = config
        self.source = source
        self.redeemer = redeemer
        self.state_store = state_store
        self.notify_allowed_resolver = notify_allowed_resolver
        self.logger = logging.getLogger(__name__)
        self.loop_task: asyncio.Task | None = None
        self.stop_event = asyncio.Event()
        self.last_loop_error = ""
        self.last_success_at: datetime | None = None
        self.last_error = ""
        self.last_error_at: datetime | None = None
        self.failure_count = 0
        self.consecutive_failures = 0

    async def start_once(self) -> None:
        self.stop_event = asyncio.Event()
        try:
            await self.check_feed()
            self.last_loop_error = ""
        except Exception as exc:
            self.last_loop_error = f"{type(exc).__name__}: {exc}"
            self.logger.exception("[zzz_redemption] initial check failed; continuing loop")
            self._note_failure(exc)
        if self.loop_task is None or self.loop_task.done():
            self.loop_task = asyncio.create_task(self._run_loop(), name="zzz-redemption-monitor")

    async def stop(self) -> None:
        self.stop_event.set()
        task = self.loop_task
        self.loop_task = None
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    async def _run_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=self.config.interval_seconds)
                return
            except asyncio.TimeoutError:
                pass
            try:
                await self.check_feed()
                self.last_loop_error = ""
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_loop_error = f"{type(exc).__name__}: {exc}"
                self.logger.exception("[zzz_redemption] monitor loop failed")

    async def check_feed(self) -> None:
        soft_errors = await self._deliver_pending_success_notifications()
        try:
            posts = await self._fetch_source_posts()
        except Exception as exc:
            self._note_failure(exc)
            raise

        post_candidates: list[tuple[SourcePost, list[str]]] = []
        codes: list[str] = []
        seen_codes: set[str] = set()
        for post in posts:
            post_id = clean_env(post.post_id)
            if post_id and self.state_store.is_post_processed(post_id):
                continue
            post_codes = extract_candidate_codes(
                post.text,
                assume_code_context=bool(post_id),
            )
            if post_id:
                self.logger.info(
                    "[zzz_redemption] source post id=%s codes=%d url=%s",
                    post_id,
                    len(post_codes),
                    post.url,
                )
            if not post_codes:
                if post_id:
                    self.logger.warning(
                        "[zzz_redemption] source post id=%s matched search but no code was extracted url=%s",
                        post_id,
                        post.url,
                    )
                    self.state_store.mark_post_processed(
                        post_id,
                        status="no_code",
                        codes=[],
                        url=post.url,
                    )
                continue
            post_candidates.append((post, post_codes))
            for code in post_codes:
                normalized_code = normalize_code_token(code)
                if normalized_code and normalized_code not in seen_codes:
                    seen_codes.add(normalized_code)
                    codes.append(normalized_code)
        if codes:
            self.logger.info(
                "[zzz_redemption] candidate codes count=%d codes=%s",
                len(codes),
                ",".join(codes[:10]),
            )
        if not self.state_store.is_bootstrapped():
            self.state_store.set_bootstrapped(True)
            if self.config.bootstrap_silent:
                self.state_store.mark_known_many(codes, status="bootstrap_silent")
                for post, post_codes in post_candidates:
                    self.state_store.mark_post_processed(
                        post.post_id,
                        status="bootstrap_silent",
                        codes=post_codes,
                        url=post.url,
                    )
                self.state_store.save(force=True)
                if codes:
                    self.logger.info(
                        "[zzz_redemption] bootstrap marked known codes count=%d codes=%s",
                        len(codes),
                        ",".join(codes[:10]),
                    )
                self._note_success(soft_errors=soft_errors)
                return

        now = utc_now()
        for index, code in enumerate(codes):
            legacy_recheck = (
                index < self.config.legacy_recheck_limit
                and self.state_store.should_recheck_legacy_known(code)
            )
            if not self.state_store.can_attempt(code, now=now, include_known=legacy_recheck):
                continue
            if legacy_recheck:
                self.logger.info("[zzz_redemption] rechecking legacy known code=%s", code)
            self.logger.info("[zzz_redemption] attempting code=%s", code)

            async def persist_pending_redemption() -> None:
                self.state_store.mark_redemption_pending(code, now=utc_now())
                # The authenticated submit is forbidden unless this durable write succeeds.
                self.state_store.save(force=True)

            try:
                result = await self.redeemer.redeem_code(
                    code,
                    before_submit=persist_pending_redemption,
                )
            except Exception as exc:
                if self.state_store.has_pending_redemption(code):
                    self.state_store.mark_redemption_unknown(
                        code,
                        now=utc_now(),
                        reason=f"{type(exc).__name__}: {exc}",
                    )
                    self.state_store.save(force=True)
                    self.logger.warning(
                        "[zzz_redemption] post-submit outcome unknown code=%s reason=%s",
                        code,
                        type(exc).__name__,
                    )
                    soft_errors.append(f"{code}:pending_reconciliation")
                    continue
                retry_result = self.state_store.schedule_retry(
                    code,
                    now=now,
                    retry_limit=self.config.max_unknown_retries,
                    reason=f"{type(exc).__name__}: {exc}",
                )
                self.logger.warning(
                    "[zzz_redemption] attempt failed code=%s retry=%s reason=%s",
                    code,
                    retry_result,
                    type(exc).__name__,
                )
                if retry_result == "exhausted":
                    soft_errors.append(f"{code}:retry_exhausted")
                else:
                    soft_errors.append(f"{code}:{type(exc).__name__}")
                continue

            result_detail = getattr(result, "detail", result.status)
            self.logger.info(
                "[zzz_redemption] result code=%s status=%s detail=%s",
                code,
                result.status,
                result_detail,
            )
            if result.success:
                self.state_store.mark_known(code, status=result.status)
                self.state_store.queue_success_notification(code)
                # Persist the redemption result and outbox record before the
                # external send so a restart cannot lose the notification.
                self.state_store.save(force=True)
                soft_errors.extend(
                    await self._deliver_pending_success_notifications(codes=[code])
                )
            elif result.status in {"already_redeemed", "invalid"}:
                self.state_store.mark_known(code, status=result.status)
            elif result.status == "submitted":
                self.state_store.mark_redemption_unknown(
                    code,
                    now=utc_now(),
                    reason=f"submitted:{result_detail}",
                )
                self.state_store.save(force=True)
                soft_errors.append(f"{code}:submitted:pending_reconciliation")
            else:
                if self.state_store.has_pending_redemption(code):
                    self.state_store.mark_redemption_unknown(
                        code,
                        now=utc_now(),
                        reason=f"{result.status}:{result_detail}",
                    )
                    self.state_store.save(force=True)
                    soft_errors.append(f"{code}:{result.status}:pending_reconciliation")
                else:
                    retry_result = self.state_store.schedule_retry(
                        code,
                        now=now,
                        retry_limit=self.config.max_unknown_retries,
                        reason=f"{result.status}:{result_detail}",
                    )
                    soft_errors.append(f"{code}:{result.status}:{retry_result}")

        for post, post_codes in post_candidates:
            if post.post_id and all(self.state_store.has_terminal_result(code) for code in post_codes):
                self.state_store.mark_post_processed(
                    post.post_id,
                    status="processed",
                    codes=post_codes,
                    url=post.url,
                )

        self.state_store.save(force=True)
        self._note_success(soft_errors=soft_errors)

    async def _fetch_source_posts(self) -> list[SourcePost]:
        fetch_posts = getattr(self.source, "fetch_source_posts", None)
        if callable(fetch_posts):
            raw_posts = await fetch_posts()
            return [
                post
                if isinstance(post, SourcePost)
                else SourcePost(
                    post_id=clean_env(str(getattr(post, "post_id", "") or "")),
                    text=str(getattr(post, "text", "") or ""),
                    url=clean_env(str(getattr(post, "url", "") or "")),
                    query=clean_env(str(getattr(post, "query", "") or "")),
                    author=clean_env(str(getattr(post, "author", "") or "")),
                )
                for post in raw_posts
                if str(getattr(post, "text", "") or "").strip()
            ]
        text = await self.source.fetch_source_text()
        if not text.strip():
            return []
        return [SourcePost(post_id="", text=text)]

    def _note_success(self, *, soft_errors: list[str] | None = None) -> None:
        self.last_success_at = utc_now()
        self.consecutive_failures = 0
        if soft_errors:
            self.last_error = " | ".join(soft_errors[:3])
            self.last_error_at = self.last_success_at
        else:
            self.last_error = ""
            self.last_error_at = None

    def _note_failure(self, exc: Exception) -> None:
        self.failure_count += 1
        self.consecutive_failures += 1
        self.last_error = f"{type(exc).__name__}: {exc}"
        self.last_error_at = utc_now()

    async def _deliver_pending_success_notifications(
        self,
        *,
        codes: list[str] | None = None,
    ) -> list[str]:
        pending = self.state_store.pending_success_notification_codes()
        if codes is not None:
            requested = {normalize_code_token(code) for code in codes}
            pending = [code for code in pending if code in requested]
        soft_errors: list[str] = []
        for code in pending:
            try:
                sent = await self._notify_success(code)
            except Exception as exc:
                self.logger.exception(
                    "[zzz_redemption] failed to notify success code=%s",
                    code,
                )
                self.state_store.mark_success_notification_failed(
                    code,
                    error=type(exc).__name__,
                )
                self.state_store.save(force=True)
                soft_errors.append(f"{code}:notify_failed:{type(exc).__name__}")
                continue
            if not sent:
                soft_errors.append(f"{code}:notify_deferred")
                continue
            self.state_store.mark_success_notification_sent(code)
            self.state_store.save(force=True)
        return soft_errors

    async def _notify_success(self, code: str) -> bool:
        if self.notify_allowed_resolver is not None and not self.notify_allowed_resolver(
            self.config.notify_channel_id
        ):
            return False
        channel = self.discord_client.get_channel(self.config.notify_channel_id)
        if channel is None:
            channel = await self.discord_client.fetch_channel(self.config.notify_channel_id)
        await channel.send(
            f"交換コードを入力しました。交換コード：{code}"[:DISCORD_MESSAGE_MAX_LENGTH]
        )
        return True


def create_browser_context(playwright, config: MonitorConfig):
    return playwright.chromium.launch_persistent_context(
        user_data_dir=str(config.user_data_dir),
        headless=config.headless,
        viewport={"width": 1280, "height": 960},
        args=build_browser_args(disable_browser_sandbox=config.disable_browser_sandbox),
    )
