from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import stat
import time
import unicodedata
import uuid
from dataclasses import asdict
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone
from pathlib import Path
from typing import Any

from hoyoverse_identity import (
    HOYOVERSE_NICKNAME_MASK,
    HOYOVERSE_ORDER_REFERENCE_MASK,
    HOYOVERSE_UID_MASK,
    HoyoverseAccountIdentity,
    hoyoverse_identity_matches,
    validate_expected_hoyoverse_identity,
)
from x_feed_config import build_browser_args

_PLAYWRIGHT_INSTALL_MESSAGE = (
    "playwright が見つかりません。"
    "`pip install playwright && playwright install chromium` を実行してください。"
)

PLAYWRIGHT_AVAILABLE = True
_PLAYWRIGHT_IMPORT_ERROR: ModuleNotFoundError | None = None

try:
    from playwright.async_api import BrowserContext
    from playwright.async_api import Page
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    from playwright.async_api import async_playwright
except ModuleNotFoundError as exc:
    PLAYWRIGHT_AVAILABLE = False
    _PLAYWRIGHT_IMPORT_ERROR = exc
    BrowserContext = Any
    Page = Any

    class PlaywrightTimeoutError(RuntimeError):
        pass

    class _MissingPlaywrightManager:
        async def __aenter__(self) -> Any:
            raise SystemExit(_PLAYWRIGHT_INSTALL_MESSAGE) from _PLAYWRIGHT_IMPORT_ERROR

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            return False

    def async_playwright() -> _MissingPlaywrightManager:
        return _MissingPlaywrightManager()


TOPUP_URL = "https://sdk.hoyoverse.com/payment/zenless/index.html#/"
DEFAULT_LOCALE = "ja-JP"
DEFAULT_TIMEOUT_MS = 30_000
DEFAULT_PRICE_CAP_YEN = 3_000
DEFAULT_PAYMENT_METHOD = "クレジットカード/デビットカード"
DEFAULT_USER_DATA_DIR = Path(".playwright/hoyo-store-ja-products-debug")
OUTPUT_DIR = Path(".playwright/hoyo-artifacts")
ARTIFACT_RETENTION_SECONDS = 7 * 24 * 60 * 60
ARTIFACT_MAX_FILES = 40
ARTIFACT_FILE_PREFIX = "hoyo_store_"
SENSITIVE_SCREENSHOT_SELECTORS = (
    "input[type='password'], input[name*='card' i], input[autocomplete^='cc-' i], "
    ".mihoyo-account-role__content, .web-cdkey-user, .account-detail, "
    ".platform__item, .payment-method, [class*='payment' i], [class*='checkout' i], "
    "[class*='account' i][class*='detail' i]"
)

MONTHLY_PASS_ALIAS = "マンスリーパス"
MONTHLY_PASS_NAME = "インターノット会員権"
ERIDU_FUND_ALIAS = "エリーファンド"
ERIDU_FUND_PREMIUM_NAME = "エリーファンド• プレミアムプラン"
ERIDU_FUND_GROWTH_NAME = "エリーファンド• 成長プラン"

DIRECT_ALLOWED_PRODUCTS = {
    MONTHLY_PASS_NAME,
    ERIDU_FUND_PREMIUM_NAME,
    "モノクローム ×60",
    "モノクローム ×300",
    "モノクローム ×980",
    "モノクローム ×1980",
    "モノクローム ×3280",
    "モノクローム ×6480",
}
MONOCHROME_PRODUCTS = {name for name in DIRECT_ALLOWED_PRODUCTS if name.startswith("モノクローム")}
JPY_PATTERN = re.compile(r"JP¥\s*([0-9][0-9,]*)")
CARD_MASK_PATTERN = re.compile(r"\*{4}\s*\d{4}")
PAYMENT_QUANTITY_PATTERN = re.compile(
    r"(?:購入)?数量\s*[:：]?\s*(?:[xX×]\s*)?([0-9]+)"
)
FINAL_PRICE_PATTERN = re.compile(
    r"(?:合計|お支払い金額|支払い額|支払額|請求額)"
    r".{0,30}?JP¥\s*([0-9][0-9,]*)",
    re.IGNORECASE | re.DOTALL,
)
ORDER_REFERENCE_PATTERN = re.compile(
    r"(?:注文番号|注文ID|オーダーID|取引ID|決済ID)\s*[:：]?\s*([A-Za-z0-9_-]{6,64})",
    re.IGNORECASE,
)
PENDING_PURCHASE_FILENAME = ".seika-hoyo-purchase-pending.json"
PENDING_PURCHASE_MAX_BYTES = 64 * 1024


class HoyoStorePurchaseError(RuntimeError):
    pass


class HoyoStorePurchaseOutcomeUnknown(HoyoStorePurchaseError):
    """決済submit後の成否を安全に確定できない状態。"""


@dataclass(frozen=True)
class PurchaseTarget:
    requested_name: str
    canonical_name: str
    requires_explicit_direct_match: bool


@dataclass(frozen=True)
class AccountSummary:
    email_masked: str
    uid: str
    nickname: str


@dataclass(frozen=True)
class PaymentConfirmation:
    canonical_name: str
    price_yen: int
    quantity: int
    saved_card_present: bool


@dataclass(frozen=True)
class BoundPaymentAction:
    button: Any
    label: str
    panel_text: str


@dataclass(frozen=True)
class PurchaseResult:
    requested_name: str
    canonical_name: str
    detail_button_label: str
    price_yen: int
    payment_method: str
    account_uid: str
    account_nickname: str
    dry_run: bool
    saved_card_present: bool
    outcome: str
    order_reference: str
    artifacts: dict[str, str]


def normalize_product_name(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw or "").strip()
    text = text.replace("・", "•")
    text = text.replace("　", " ")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s*•\s*", "• ", text)
    text = re.sub(r"モノクローム\s*[xX×]\s*(\d+)", r"モノクローム ×\1", text)
    return text


def resolve_purchase_target(requested_name: str) -> PurchaseTarget:
    normalized = normalize_product_name(requested_name)
    if not normalized:
        raise HoyoStorePurchaseError("購入するアイテム名が空です。")

    if normalized == MONTHLY_PASS_ALIAS:
        return PurchaseTarget(
            requested_name=requested_name,
            canonical_name=MONTHLY_PASS_NAME,
            requires_explicit_direct_match=False,
        )
    if normalized == MONTHLY_PASS_NAME:
        return PurchaseTarget(
            requested_name=requested_name,
            canonical_name=MONTHLY_PASS_NAME,
            requires_explicit_direct_match=False,
        )
    if normalized == ERIDU_FUND_ALIAS:
        return PurchaseTarget(
            requested_name=requested_name,
            canonical_name=ERIDU_FUND_PREMIUM_NAME,
            requires_explicit_direct_match=False,
        )
    if normalized == ERIDU_FUND_PREMIUM_NAME:
        return PurchaseTarget(
            requested_name=requested_name,
            canonical_name=ERIDU_FUND_PREMIUM_NAME,
            requires_explicit_direct_match=False,
        )
    if "成長プラン" in normalized or normalized == ERIDU_FUND_GROWTH_NAME:
        raise HoyoStorePurchaseError(
            "エリーファンド• 成長プランは購入禁止です。存在しないものとして扱います。"
        )
    if normalized in MONOCHROME_PRODUCTS:
        return PurchaseTarget(
            requested_name=requested_name,
            canonical_name=normalized,
            requires_explicit_direct_match=True,
        )
    if "モノクローム" in normalized:
        raise HoyoStorePurchaseError(
            "モノクロームは `モノクローム ×300` のように商品名を直接指定した時だけ購入できます。"
        )
    if normalized in DIRECT_ALLOWED_PRODUCTS:
        return PurchaseTarget(
            requested_name=requested_name,
            canonical_name=normalized,
            requires_explicit_direct_match=False,
        )
    raise HoyoStorePurchaseError(
        f"許可商品に一致しませんでした: {normalize_product_name(requested_name)}"
    )


def parse_price_yen(text: str) -> int:
    matches = JPY_PATTERN.findall(text or "")
    if matches:
        return int(matches[-1].replace(",", ""))

    digit_lines = []
    for line in (text or "").splitlines():
        stripped = line.strip().replace(",", "")
        if stripped.isdigit():
            digit_lines.append(int(stripped))
    if digit_lines:
        return digit_lines[-1]
    raise HoyoStorePurchaseError("価格を抽出できませんでした。")


def parse_single_final_price_yen(text: str) -> int:
    labeled_matches = FINAL_PRICE_PATTERN.findall(text or "")
    if len(labeled_matches) > 1:
        raise HoyoStorePurchaseError("お支払い情報に最終金額が複数表示されています。")
    if len(labeled_matches) == 1:
        return int(labeled_matches[0].replace(",", ""))

    all_matches = JPY_PATTERN.findall(text or "")
    if len(all_matches) != 1:
        if not all_matches:
            raise HoyoStorePurchaseError("お支払い情報から最終金額を取得できませんでした。")
        raise HoyoStorePurchaseError(
            "お支払い情報に複数金額があり、最終金額を一意に特定できません。"
        )
    return int(all_matches[0].replace(",", ""))


def parse_payment_quantity(text: str) -> int:
    matches = PAYMENT_QUANTITY_PATTERN.findall(text or "")
    if len(matches) != 1:
        raise HoyoStorePurchaseError("お支払い情報から数量を一意に取得できませんでした。")
    return int(matches[0])


def validate_payment_confirmation(
    *,
    panel_text: str,
    canonical_name: str,
    detail_price_yen: int,
    max_price_yen: int,
) -> PaymentConfirmation:
    normalized_lines = {
        normalize_product_name(line)
        for line in (panel_text or "").splitlines()
        if normalize_product_name(line)
    }
    if canonical_name not in normalized_lines:
        raise HoyoStorePurchaseError(
            f"お支払い情報パネルで対象商品 `{canonical_name}` を一意に確認できませんでした。"
        )

    payment_price_yen = parse_single_final_price_yen(panel_text)
    if detail_price_yen <= 0 or payment_price_yen <= 0:
        raise HoyoStorePurchaseError("商品価格は1円以上でなければなりません。")
    if payment_price_yen != detail_price_yen:
        raise HoyoStorePurchaseError(
            "商品詳細とお支払い情報の金額が一致しません: "
            f"detail=JP¥{detail_price_yen:,} payment=JP¥{payment_price_yen:,}"
        )
    enforce_price_cap(
        canonical_name=canonical_name,
        price_yen=payment_price_yen,
        max_price_yen=max_price_yen,
    )

    quantity = parse_payment_quantity(panel_text)
    if quantity != 1:
        raise HoyoStorePurchaseError(f"購入数量が1ではありません: {quantity}")
    saved_card_present = bool(CARD_MASK_PATTERN.search(panel_text))
    if not saved_card_present:
        raise HoyoStorePurchaseError("保存済みカードを確認できませんでした。")
    return PaymentConfirmation(
        canonical_name=canonical_name,
        price_yen=payment_price_yen,
        quantity=quantity,
        saved_card_present=saved_card_present,
    )


def extract_order_reference(text: str) -> str:
    matches = ORDER_REFERENCE_PATTERN.findall(text or "")
    references = list(dict.fromkeys(matches))
    if len(references) != 1:
        raise HoyoStorePurchaseError("購入完了画面から注文参照を一意に取得できませんでした。")
    return references[0]


def pending_purchase_path(user_data_dir: Path) -> Path:
    return user_data_dir / PENDING_PURCHASE_FILENAME


def load_pending_purchase(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        if path.stat().st_size > PENDING_PURCHASE_MAX_BYTES:
            raise HoyoStorePurchaseOutcomeUnknown(
                f"保留中の決済記録が大きすぎるため自動購入を停止します: {path}"
            )
        payload = json.loads(path.read_text(encoding="utf-8"))
    except HoyoStorePurchaseOutcomeUnknown:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HoyoStorePurchaseOutcomeUnknown(
            f"保留中の決済記録を安全に読めないため自動購入を停止します: {path}"
        ) from exc
    if not isinstance(payload, dict):
        raise HoyoStorePurchaseOutcomeUnknown(
            f"保留中の決済記録が不正なため自動購入を停止します: {path}"
        )
    return payload


def assert_no_pending_purchase(path: Path) -> None:
    pending = load_pending_purchase(path)
    if pending is None:
        return
    status = str(pending.get("status", "unknown"))
    canonical_name = str(pending.get("canonical_name", "unknown"))
    order_reference = str(pending.get("order_reference", ""))
    reference_note = f" order_reference={order_reference}" if order_reference else ""
    raise HoyoStorePurchaseOutcomeUnknown(
        "前回決済の照合が完了していないため再購入を禁止します: "
        f"status={status} item={canonical_name}{reference_note} path={path}"
    )


def write_pending_purchase(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.chmod(temp_path, 0o600)
        temp_path.replace(path)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def enforce_price_cap(*, canonical_name: str, price_yen: int, max_price_yen: int) -> None:
    if price_yen > max_price_yen:
        raise HoyoStorePurchaseError(
            f"{canonical_name} は価格上限 JP¥{max_price_yen:,} を超えています: JP¥{price_yen:,}"
        )


def extract_card_display_name(card_text: str) -> str:
    for line in (card_text or "").splitlines():
        normalized = normalize_product_name(line)
        if not normalized or normalized == "売り切れ":
            continue
        return normalized
    return ""


def extract_account_summary(body_text: str) -> AccountSummary:
    email_match = re.search(r"通行証：\s*\n([^\n]+)", body_text or "")
    uid_match = re.search(r"UID:\s*\n?([0-9]+)", body_text or "")
    nickname_match = re.search(r"ニックネーム：\s*\n?([^\n]+)", body_text or "")
    if not uid_match or not nickname_match:
        raise HoyoStorePurchaseError("ログイン後の UID / ニックネームを取得できませんでした。")
    return AccountSummary(
        email_masked=(email_match.group(1).strip() if email_match else ""),
        uid=uid_match.group(1).strip(),
        nickname=nickname_match.group(1).strip(),
    )


def assert_expected_account(
    account: AccountSummary,
    *,
    expected_uid: str,
    expected_nickname: str = "",
) -> None:
    try:
        expected = validate_expected_hoyoverse_identity(
            expected_uid=expected_uid,
            expected_nickname=expected_nickname,
        )
    except ValueError as exc:
        raise HoyoStorePurchaseError(str(exc)) from exc
    actual = HoyoverseAccountIdentity(uid=account.uid, nickname=account.nickname)
    if not hoyoverse_identity_matches(actual, expected):
        raise HoyoStorePurchaseError(
            "HoYoVerse 購入画面のアカウントがKeychainの期待identityと一致しないため購入を停止します。"
        )


def _screenshot_sensitive_values(
    account: AccountSummary,
    *,
    payment_panel_text: str = "",
    order_reference: str = "",
) -> tuple[str, ...]:
    values = [account.uid, account.nickname, account.email_masked, order_reference]
    values.extend(CARD_MASK_PATTERN.findall(payment_panel_text or ""))
    return tuple(dict.fromkeys(value for value in values if value))


def _redact_purchase_artifact_payload(result: PurchaseResult) -> dict[str, Any]:
    payload = asdict(result)
    payload["account_uid"] = HOYOVERSE_UID_MASK
    payload["account_nickname"] = HOYOVERSE_NICKNAME_MASK
    if payload.get("order_reference"):
        payload["order_reference"] = HOYOVERSE_ORDER_REFERENCE_MASK
    return payload


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _prune_artifacts(
    directory: Path,
    *,
    now: float | None = None,
    max_files: int = ARTIFACT_MAX_FILES,
) -> None:
    cutoff = (time.time() if now is None else now) - ARTIFACT_RETENTION_SECONDS
    artifacts = [
        path
        for path in directory.iterdir()
        if path.name.startswith(ARTIFACT_FILE_PREFIX)
        and path.is_file()
        and not path.is_symlink()
    ]
    for path in artifacts:
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except FileNotFoundError:
            continue

    remaining = sorted(
        (
            path
            for path in directory.iterdir()
            if path.name.startswith(ARTIFACT_FILE_PREFIX)
            and path.is_file()
            and not path.is_symlink()
        ),
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )
    for path in remaining[max(0, max_files) :]:
        try:
            path.unlink()
        except FileNotFoundError:
            continue


def ensure_output_dir() -> Path:
    directory = OUTPUT_DIR
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = directory.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise HoyoStorePurchaseError("HoYoVerse artifact path は実ディレクトリでなければなりません。")
    get_euid = getattr(os, "geteuid", None)
    if callable(get_euid) and metadata.st_uid != get_euid():
        raise HoyoStorePurchaseError("HoYoVerse artifact path の所有者が実行ユーザーではありません。")
    os.chmod(directory, 0o700)
    _prune_artifacts(directory)
    return directory


def build_artifact_path(prefix: str, suffix: str) -> Path:
    directory = ensure_output_dir()
    _prune_artifacts(directory, max_files=ARTIFACT_MAX_FILES - 1)
    safe_prefix = prefix if prefix.startswith(ARTIFACT_FILE_PREFIX) else f"{ARTIFACT_FILE_PREFIX}{prefix}"
    return directory / f"{safe_prefix}_{timestamp_slug()}_{uuid.uuid4().hex[:8]}{suffix}"


def _load_hoyoverse_keychain_credentials() -> tuple[str, str]:
    from zzz_redemption import load_hoyoverse_keychain_credentials

    return load_hoyoverse_keychain_credentials()


def _load_hoyoverse_keychain_account_identity() -> tuple[str, str]:
    from zzz_redemption import load_hoyoverse_keychain_account_identity

    return load_hoyoverse_keychain_account_identity()


async def _body_text(page: Page) -> str:
    try:
        text = await page.locator("body").inner_text(timeout=5_000)
    except TypeError:
        text = await page.locator("body").inner_text()
    return (text or "").strip()


async def _has_logged_in_markers(page: Page) -> bool:
    body = await _body_text(page)
    return "アカウント詳細" in body and "通行証を変更" in body


async def _has_account_summary(page: Page) -> bool:
    body = await _body_text(page)
    return "UID:" in body and "ニックネーム：" in body


async def _has_product_list(page: Page) -> bool:
    body = await _body_text(page)
    if "お支払い方法" not in body or "商品選択" not in body:
        return False
    cards = page.locator(".product__type-item")
    return await cards.count() > 0


async def _wait_until(predicate, *, timeout_ms: int, interval_ms: int = 500, error_message: str) -> None:
    deadline = asyncio.get_running_loop().time() + (timeout_ms / 1000.0)
    while True:
        if await predicate():
            return
        if asyncio.get_running_loop().time() >= deadline:
            raise HoyoStorePurchaseError(error_message)
        await asyncio.sleep(interval_ms / 1000.0)


async def _wait_for_login_frame(page: Page, *, timeout_ms: int):
    deadline = asyncio.get_running_loop().time() + (timeout_ms / 1000.0)
    while True:
        for frame in page.frames:
            if "account.hoyoverse.com/login-platform" in (frame.url or ""):
                return frame
        if asyncio.get_running_loop().time() >= deadline:
            raise HoyoStorePurchaseError("HoYoVerse のログイン iframe が見つかりませんでした。")
        await asyncio.sleep(0.5)


async def _save_screenshot(
    page: Page,
    prefix: str,
    *,
    sensitive_values: tuple[str, ...] = (),
) -> Path:
    path = build_artifact_path(prefix, ".png")
    temp_path = path.with_name(f".{path.stem}.{uuid.uuid4().hex}.tmp{path.suffix}")
    masks = [page.locator(SENSITIVE_SCREENSHOT_SELECTORS)]
    masks.extend(
        page.get_by_text(value, exact=True)
        for value in sensitive_values
        if str(value or "").strip()
    )
    try:
        await page.screenshot(
            path=temp_path,
            full_page=False,
            mask=masks,
            mask_color="#000000",
        )
        os.chmod(temp_path, 0o600)
        temp_path.replace(path)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass
    return path


async def _save_json(prefix: str, payload: dict[str, Any]) -> Path:
    path = build_artifact_path(prefix, ".json")
    temp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.chmod(temp_path, 0o600)
        temp_path.replace(path)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass
    return path


async def _click_first_visible(locator) -> None:
    count = await locator.count()
    for index in range(count):
        target = locator.nth(index)
        if await target.is_visible():
            await target.click()
            return
    raise HoyoStorePurchaseError("クリック対象が見つかりませんでした。")


async def login_if_needed(page: Page, *, timeout_ms: int) -> None:
    try:
        await _wait_until(
            lambda: _has_logged_in_markers(page),
            timeout_ms=min(timeout_ms, 6_000),
            error_message="pre-login wait timeout",
        )
        return
    except HoyoStorePurchaseError:
        pass

    login_locator = page.locator("button", has_text="ログイン")
    if await login_locator.count() == 0:
        login_locator = page.locator("text=ログイン")
    await _click_first_visible(login_locator)

    login_frame = await _wait_for_login_frame(page, timeout_ms=timeout_ms)
    login_email, login_password = _load_hoyoverse_keychain_credentials()
    if not login_email or not login_password:
        raise HoyoStorePurchaseError(
            "macOS Keychain `seika-hoyoverse` の `login_email` / `login_password` が見つかりません。"
        )

    await login_frame.locator("input[name='username']").fill(login_email)
    await login_frame.locator("input[name='password']").fill(login_password)
    await login_frame.locator("button[type='submit']").click()

    await _wait_until(
        lambda: _has_logged_in_markers(page),
        timeout_ms=timeout_ms,
        error_message="HoYoVerse ログイン完了を確認できませんでした。",
    )


async def ensure_japanese_ui(page: Page, *, timeout_ms: int) -> None:
    async def _is_ready() -> bool:
        body = await _body_text(page)
        return "チャージセンター" in body or "日本語" in body or "ログイン" in body

    await _wait_until(
        _is_ready,
        timeout_ms=timeout_ms,
        error_message="日本語 UI を確認できませんでした。",
    )
    body = await _body_text(page)
    if "English" in body and "チャージセンター" not in body:
        raise HoyoStorePurchaseError("英語 UI のままです。ja-JP 固定で開けていません。")


async def open_product_list(page: Page, *, timeout_ms: int) -> None:
    if await _has_product_list(page):
        return

    start_button = page.locator("button.role__start")
    if await start_button.count() == 0:
        raise HoyoStorePurchaseError("商品一覧へ進む `チャージ` ボタンが見つかりませんでした。")
    await start_button.first.click()
    await _wait_until(
        lambda: _has_product_list(page),
        timeout_ms=timeout_ms,
        error_message="商品一覧が表示されませんでした。",
    )


async def open_product_detail(page: Page, canonical_name: str) -> None:
    cards = page.locator(".product__type-item")
    count = await cards.count()
    for index in range(count):
        card = cards.nth(index)
        text = await card.inner_text()
        display_name = extract_card_display_name(text)
        if display_name != canonical_name:
            continue
        buy_button = card.locator("button.product__buy")
        if await buy_button.count() == 0:
            raise HoyoStorePurchaseError(f"{canonical_name} の購入ボタンが見つかりませんでした。")
        classes = (await buy_button.first.get_attribute("class")) or ""
        if "disable" in classes or "売り切れ" in text:
            raise HoyoStorePurchaseError(f"{canonical_name} は売り切れまたは購入不可です。")
        await buy_button.first.click()
        await asyncio.sleep(0.8)
        return
    raise HoyoStorePurchaseError(f"商品一覧に {canonical_name} が見つかりませんでした。")


async def find_visible_button(page: Page, predicate) -> tuple[Any, str]:
    buttons = page.locator("button")
    count = await buttons.count()
    matches: list[tuple[int, str]] = []
    for index in range(count):
        button = buttons.nth(index)
        if not await button.is_visible():
            continue
        text = normalize_product_name(await button.inner_text())
        if predicate(text):
            matches.append((index, text))
    if not matches:
        raise HoyoStorePurchaseError("条件に一致するボタンが見つかりませんでした。")
    button_index, label = matches[-1]
    return buttons.nth(button_index), label


async def ensure_payment_method(page: Page, *, payment_method: str) -> None:
    active_items = page.locator(".platform__item--active")
    if await active_items.count():
        active_text = normalize_product_name(await active_items.first.inner_text())
        if payment_method in active_text:
            return

    items = page.locator(".platform__item")
    count = await items.count()
    for index in range(count):
        item = items.nth(index)
        text = normalize_product_name(await item.inner_text())
        if payment_method not in text:
            continue
        overlay = item.locator(".list-click")
        if await overlay.count():
            await overlay.first.click(force=True)
        else:
            await item.click(force=True)
        await asyncio.sleep(0.8)
        active_items = page.locator(".platform__item--active")
        if await active_items.count():
            active_text = normalize_product_name(await active_items.first.inner_text())
            if payment_method in active_text:
                return

    raise HoyoStorePurchaseError(f"支払い方法 `{payment_method}` を選択できませんでした。")


async def ensure_quantity_one(page: Page) -> None:
    result = await page.evaluate(
        """() => {
            const controls = [...document.querySelectorAll('input, select')].filter((element) => {
                const attributes = [
                    element.getAttribute('name'),
                    element.getAttribute('id'),
                    element.getAttribute('class'),
                    element.getAttribute('aria-label'),
                    element.getAttribute('data-testid'),
                ].filter(Boolean).join(' ').toLowerCase();
                if (/quantity|purchase[-_ ]?count|product[-_ ]?count/.test(attributes)) {
                    return true;
                }
                let node = element.parentElement;
                for (let depth = 0; node && depth < 3; depth += 1, node = node.parentElement) {
                    if ((node.innerText || '').includes('数量')) {
                        return true;
                    }
                }
                return false;
            });
            if (controls.length !== 1) {
                return {status: controls.length ? 'ambiguous' : 'missing', count: controls.length};
            }
            const control = controls[0];
            if (control.disabled || control.readOnly) {
                return {status: 'readonly'};
            }
            if (control.tagName === 'SELECT') {
                const option = [...control.options].find((item) => item.value === '1' || item.text.trim() === '1');
                if (!option) {
                    return {status: 'no-one-option'};
                }
                control.value = option.value;
            } else {
                const setter = Object.getOwnPropertyDescriptor(
                    window.HTMLInputElement.prototype,
                    'value',
                )?.set;
                if (!setter) {
                    return {status: 'unsupported'};
                }
                setter.call(control, '1');
            }
            control.dispatchEvent(new Event('input', {bubbles: true}));
            control.dispatchEvent(new Event('change', {bubbles: true}));
            return {status: 'ok', value: String(control.value)};
        }"""
    )
    if not isinstance(result, dict) or result.get("status") != "ok":
        status = result.get("status", "invalid") if isinstance(result, dict) else "invalid"
        raise HoyoStorePurchaseError(f"数量UIを1へ設定できませんでした: {status}")
    if str(result.get("value", "")).strip() != "1":
        raise HoyoStorePurchaseError(
            f"数量UIが1ではありません: {result.get('value', 'unknown')}"
        )


async def _payment_panel_text_from_button(button: Any) -> str:
    panel_text = await button.evaluate(
        """(element) => {
            let node = element;
            while (node) {
                const text = (node.innerText || '').trim();
                if (text.includes('お支払い情報') && text.includes('支払いに進む')) {
                    return text;
                }
                node = node.parentElement;
            }
            return (element.parentElement?.innerText || element.innerText || '').trim();
        }"""
    )
    if not isinstance(panel_text, str) or not panel_text.strip():
        raise HoyoStorePurchaseError("お支払い情報パネルの本文を取得できませんでした。")
    return panel_text.strip()


async def bind_unique_payment_action(page: Page) -> BoundPaymentAction:
    buttons = page.locator("button", has_text="支払いに進む")
    visible_matches: list[tuple[Any, str]] = []
    for index in range(await buttons.count()):
        candidate = buttons.nth(index)
        if not await candidate.is_visible():
            continue
        label = normalize_product_name(await candidate.inner_text())
        if "支払いに進む" in label:
            visible_matches.append((candidate, label))
    if len(visible_matches) != 1:
        raise HoyoStorePurchaseError(
            "`支払いに進む` ボタンを一意に特定できませんでした。"
            f" visible_matches={len(visible_matches)}"
        )

    locator, label = visible_matches[0]
    button = await locator.element_handle()
    if button is None:
        raise HoyoStorePurchaseError(
            "`支払いに進む` ボタンのDOM要素を固定できませんでした。"
        )
    panel_text = await _payment_panel_text_from_button(button)
    return BoundPaymentAction(button=button, label=label, panel_text=panel_text)


async def validate_bound_payment_action(action: BoundPaymentAction) -> str:
    try:
        connected = bool(
            await action.button.evaluate("(element) => element.isConnected")
        )
        visible = bool(await action.button.is_visible())
        enabled = bool(await action.button.is_enabled())
        label = normalize_product_name(await action.button.inner_text())
        panel_text = await _payment_panel_text_from_button(action.button)
    except Exception as exc:
        raise HoyoStorePurchaseError(
            "検証済みの支払いボタンをclick直前に再確認できませんでした。"
        ) from exc
    if not connected or not visible or not enabled:
        raise HoyoStorePurchaseError("検証済みの支払いボタンが操作可能ではありません。")
    if label != action.label or panel_text != action.panel_text:
        raise HoyoStorePurchaseError(
            "検証後に支払いボタンまたは支払い情報が変化しました。"
        )
    return panel_text


async def extract_payment_panel_text(page: Page) -> str:
    """Compatibility wrapper that reads the uniquely bound payment panel."""
    return (await bind_unique_payment_action(page)).panel_text


async def execute_purchase(
    target: PurchaseTarget,
    *,
    user_data_dir: Path,
    headless: bool,
    timeout_ms: int,
    price_cap_yen: int,
    payment_method: str,
    expected_uid: str,
    expected_nickname: str,
    dry_run: bool,
) -> PurchaseResult:
    try:
        expected_identity = validate_expected_hoyoverse_identity(
            expected_uid=expected_uid,
            expected_nickname=expected_nickname,
        )
    except ValueError as exc:
        raise HoyoStorePurchaseError(str(exc)) from exc
    pending_path = pending_purchase_path(user_data_dir)
    if not dry_run:
        assert_no_pending_purchase(pending_path)

    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            headless=headless,
            locale=DEFAULT_LOCALE,
            args=build_browser_args(),
            viewport={"width": 1440, "height": 1600},
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(TOPUP_URL, wait_until="domcontentloaded", timeout=timeout_ms)
            await ensure_japanese_ui(page, timeout_ms=timeout_ms)
            await login_if_needed(page, timeout_ms=timeout_ms)
            await _wait_until(
                lambda: _has_account_summary(page),
                timeout_ms=timeout_ms,
                error_message="ログイン後のアカウント要約表示を確認できませんでした。",
            )
            account = extract_account_summary(await _body_text(page))
            assert_expected_account(
                account,
                expected_uid=expected_identity.uid,
                expected_nickname=expected_identity.nickname,
            )
            await open_product_list(page, timeout_ms=timeout_ms)

            artifacts: dict[str, str] = {}
            before_list = await _save_screenshot(
                page,
                "hoyo_store_before_product_select",
                sensitive_values=_screenshot_sensitive_values(account),
            )
            artifacts["before_product_select"] = str(before_list)

            await open_product_detail(page, target.canonical_name)
            await ensure_quantity_one(page)
            detail_button, detail_button_label = await find_visible_button(
                page,
                lambda text: "購入" in text and "JP¥" in text,
            )
            detail_price_yen = parse_price_yen(detail_button_label)
            enforce_price_cap(
                canonical_name=target.canonical_name,
                price_yen=detail_price_yen,
                max_price_yen=price_cap_yen,
            )

            before_detail = await _save_screenshot(
                page,
                "hoyo_store_before_detail_submit",
                sensitive_values=_screenshot_sensitive_values(account),
            )
            artifacts["before_detail_submit"] = str(before_detail)
            await detail_button.click()

            await _wait_until(
                lambda: page.locator("text=お支払い情報").count(),
                timeout_ms=timeout_ms,
                error_message="お支払い情報パネルが表示されませんでした。",
            )
            await ensure_payment_method(page, payment_method=payment_method)
            payment_action = await bind_unique_payment_action(page)
            payment_panel_text = payment_action.panel_text
            confirmation = validate_payment_confirmation(
                panel_text=payment_panel_text,
                canonical_name=target.canonical_name,
                detail_price_yen=detail_price_yen,
                max_price_yen=price_cap_yen,
            )

            before_submit = await _save_screenshot(
                page,
                "hoyo_store_before_payment_submit",
                sensitive_values=_screenshot_sensitive_values(
                    account,
                    payment_panel_text=payment_panel_text,
                ),
            )
            artifacts["before_payment_submit"] = str(before_submit)

            order_reference = ""
            outcome = "dry_run"
            if not dry_run:
                # DOM変更や操作後の値変化を取りこぼさないよう、click直前に全guardを再確認する。
                await ensure_payment_method(page, payment_method=payment_method)
                # persistent profileの切替やDOM更新を考慮し、決済click直前に画面上identityを再取得する。
                account = extract_account_summary(await _body_text(page))
                assert_expected_account(
                    account,
                    expected_uid=expected_identity.uid,
                    expected_nickname=expected_identity.nickname,
                )
                payment_action = await bind_unique_payment_action(page)
                final_panel_text = payment_action.panel_text
                confirmation = validate_payment_confirmation(
                    panel_text=final_panel_text,
                    canonical_name=target.canonical_name,
                    detail_price_yen=detail_price_yen,
                    max_price_yen=price_cap_yen,
                )
                pending_payload = {
                    "schema_version": 1,
                    "status": "submitting",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "canonical_name": target.canonical_name,
                    "price_yen": confirmation.price_yen,
                    "quantity": confirmation.quantity,
                    "account_uid": HOYOVERSE_UID_MASK,
                    "payment_method": payment_method,
                    "order_reference": "",
                }
                # この記録が永続化できなければ、clickは絶対に行わない。
                write_pending_purchase(pending_path, pending_payload)
                try:
                    verified_panel_text = await validate_bound_payment_action(
                        payment_action
                    )
                    verified_confirmation = validate_payment_confirmation(
                        panel_text=verified_panel_text,
                        canonical_name=target.canonical_name,
                        detail_price_yen=detail_price_yen,
                        max_price_yen=price_cap_yen,
                    )
                    if verified_confirmation != confirmation:
                        raise HoyoStorePurchaseError(
                            "pending記録後に支払い確認内容が変化しました。"
                        )
                    await payment_action.button.click()
                    await _wait_until(
                        lambda: page.locator("text=お支払いが完了しました。").count(),
                        timeout_ms=max(timeout_ms, 45_000),
                        error_message="購入完了画面を確認できませんでした。",
                    )
                    completion_text = await _body_text(page)
                    order_reference = extract_order_reference(completion_text)
                except Exception as exc:
                    unknown_payload = {
                        **pending_payload,
                        "status": "unknown_after_submit",
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                        "error_type": type(exc).__name__,
                    }
                    try:
                        write_pending_purchase(pending_path, unknown_payload)
                    except OSError:
                        # submitting記録が残っているため、再実行防止自体は維持される。
                        pass
                    raise HoyoStorePurchaseOutcomeUnknown(
                        "決済submit後の結果を確認できませんでした。"
                        f"再購入せず、注文履歴等を照合してください: {pending_path}"
                    ) from exc

                confirmed_payload = {
                    **pending_payload,
                    "status": "confirmed",
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "order_reference": order_reference,
                }
                write_pending_purchase(pending_path, confirmed_payload)
                try:
                    after_submit = await _save_screenshot(
                        page,
                        "hoyo_store_after_payment_submit",
                        sensitive_values=_screenshot_sensitive_values(
                            account,
                            payment_panel_text=final_panel_text,
                            order_reference=order_reference,
                        ),
                    )
                    artifacts["after_payment_submit"] = str(after_submit)
                except Exception as exc:
                    artifacts["after_payment_submit_error"] = type(exc).__name__
                outcome = "confirmed"
            else:
                dry_run_shot = await _save_screenshot(
                    page,
                    "hoyo_store_dry_run_ready_to_submit",
                    sensitive_values=_screenshot_sensitive_values(
                        account,
                        payment_panel_text=payment_panel_text,
                    ),
                )
                artifacts["dry_run_ready_to_submit"] = str(dry_run_shot)

            result = PurchaseResult(
                requested_name=target.requested_name,
                canonical_name=target.canonical_name,
                detail_button_label=detail_button_label,
                price_yen=confirmation.price_yen,
                payment_method=payment_method,
                account_uid=HOYOVERSE_UID_MASK,
                account_nickname=HOYOVERSE_NICKNAME_MASK,
                dry_run=dry_run,
                saved_card_present=confirmation.saved_card_present,
                outcome=outcome,
                order_reference=order_reference,
                artifacts=artifacts,
            )
            result_json = await _save_json(
                "hoyo_store_purchase_result",
                _redact_purchase_artifact_payload(result),
            )
            artifacts["result_json"] = str(result_json)
            final_result = PurchaseResult(
                requested_name=result.requested_name,
                canonical_name=result.canonical_name,
                detail_button_label=result.detail_button_label,
                price_yen=result.price_yen,
                payment_method=result.payment_method,
                account_uid=result.account_uid,
                account_nickname=result.account_nickname,
                dry_run=result.dry_run,
                saved_card_present=result.saved_card_present,
                outcome=result.outcome,
                order_reference=result.order_reference,
                artifacts=artifacts,
            )
            if not dry_run:
                try:
                    pending_path.unlink()
                except OSError as exc:
                    raise HoyoStorePurchaseError(
                        "購入は確認済みですが保留記録を消せません。"
                        f"再購入せず手動確認してください: order_reference={order_reference} "
                        f"path={pending_path}"
                    ) from exc
            return final_result
        finally:
            try:
                await context.close()
            except Exception:
                # cleanup失敗で決済結果や結果不明例外を上書きしない。
                pass


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="HoYoVerse 公式のゼンレス チャージセンターで指定アイテムを購入します。",
    )
    parser.add_argument("item_name", help="購入するアイテム名。例: マンスリーパス, エリーファンド")
    parser.add_argument(
        "--user-data-dir",
        default=str(DEFAULT_USER_DATA_DIR),
        help="Playwright の persistent profile ディレクトリ",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=DEFAULT_TIMEOUT_MS,
        help="各待機操作の timeout (ms)",
    )
    parser.add_argument(
        "--price-cap-yen",
        type=int,
        default=DEFAULT_PRICE_CAP_YEN,
        help="購入許可する価格上限 (円)",
    )
    parser.add_argument(
        "--payment-method",
        default=DEFAULT_PAYMENT_METHOD,
        help="選択する支払い方法",
    )
    parser.add_argument(
        "--headless",
        dest="headless",
        action="store_true",
        default=True,
        help="headless で実行する（既定値）",
    )
    parser.add_argument(
        "--headed",
        dest="headless",
        action="store_false",
        help="ブラウザを前面表示して実行する",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="実際に `支払いに進む` を押して購入を実行する",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    target = resolve_purchase_target(args.item_name)
    expected_uid, expected_nickname = _load_hoyoverse_keychain_account_identity()
    result = asyncio.run(
        execute_purchase(
            target,
            user_data_dir=Path(args.user_data_dir),
            headless=args.headless,
            timeout_ms=args.timeout_ms,
            price_cap_yen=args.price_cap_yen,
            payment_method=args.payment_method,
            expected_uid=expected_uid,
            expected_nickname=expected_nickname,
            dry_run=not args.execute,
        )
    )
    print(
        json.dumps(
            {
                "requested_name": result.requested_name,
                "canonical_name": result.canonical_name,
                "price_yen": result.price_yen,
                "payment_method": result.payment_method,
                "account_uid": result.account_uid,
                "account_nickname": result.account_nickname,
                "dry_run": result.dry_run,
                "saved_card_present": result.saved_card_present,
                "outcome": result.outcome,
                "order_reference": result.order_reference,
                "artifacts": result.artifacts,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
