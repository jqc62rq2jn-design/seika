from __future__ import annotations

import argparse
import asyncio
import json
import re
import unicodedata
from dataclasses import asdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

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
OUTPUT_DIR = Path("output/playwright")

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


class HoyoStorePurchaseError(RuntimeError):
    pass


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


def timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def ensure_output_dir() -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return OUTPUT_DIR


def build_artifact_path(prefix: str, suffix: str) -> Path:
    return ensure_output_dir() / f"{prefix}_{timestamp_slug()}{suffix}"


def _load_hoyoverse_keychain_credentials() -> tuple[str, str]:
    from zzz_redemption import load_hoyoverse_keychain_credentials

    return load_hoyoverse_keychain_credentials()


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


async def _save_screenshot(page: Page, prefix: str) -> Path:
    path = build_artifact_path(prefix, ".png")
    await page.screenshot(path=path, full_page=True)
    return path


async def _save_json(prefix: str, payload: dict[str, Any]) -> Path:
    path = build_artifact_path(prefix, ".json")
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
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


async def extract_payment_panel_text(page: Page) -> str:
    submit_button = page.locator("button", has_text="支払いに進む").first
    if await submit_button.count() == 0:
        raise HoyoStorePurchaseError("`支払いに進む` ボタンが見つかりませんでした。")
    panel_text = await submit_button.evaluate(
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


async def execute_purchase(
    target: PurchaseTarget,
    *,
    user_data_dir: Path,
    headless: bool,
    timeout_ms: int,
    price_cap_yen: int,
    payment_method: str,
    dry_run: bool,
) -> PurchaseResult:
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
            await open_product_list(page, timeout_ms=timeout_ms)

            artifacts: dict[str, str] = {}
            before_list = await _save_screenshot(page, "hoyo_store_before_product_select")
            artifacts["before_product_select"] = str(before_list)

            await open_product_detail(page, target.canonical_name)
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

            before_detail = await _save_screenshot(page, "hoyo_store_before_detail_submit")
            artifacts["before_detail_submit"] = str(before_detail)
            await detail_button.click()

            await _wait_until(
                lambda: page.locator("text=お支払い情報").count(),
                timeout_ms=timeout_ms,
                error_message="お支払い情報パネルが表示されませんでした。",
            )
            await ensure_payment_method(page, payment_method=payment_method)
            payment_panel_text = await extract_payment_panel_text(page)
            if target.canonical_name not in payment_panel_text:
                raise HoyoStorePurchaseError(
                    f"お支払い情報パネルに対象商品 `{target.canonical_name}` が見つかりませんでした。"
                )
            saved_card_present = bool(CARD_MASK_PATTERN.search(payment_panel_text))
            if not saved_card_present:
                raise HoyoStorePurchaseError("保存済みカードを確認できませんでした。")
            try:
                payment_price_yen = parse_price_yen(payment_panel_text)
            except HoyoStorePurchaseError:
                payment_price_yen = detail_price_yen
            enforce_price_cap(
                canonical_name=target.canonical_name,
                price_yen=payment_price_yen,
                max_price_yen=price_cap_yen,
            )

            before_submit = await _save_screenshot(page, "hoyo_store_before_payment_submit")
            artifacts["before_payment_submit"] = str(before_submit)

            if not dry_run:
                pay_button, _ = await find_visible_button(
                    page,
                    lambda text: "支払いに進む" in text,
                )
                await pay_button.click()
                await _wait_until(
                    lambda: page.locator("text=お支払いが完了しました。").count(),
                    timeout_ms=max(timeout_ms, 45_000),
                    error_message="購入完了画面を確認できませんでした。",
                )
                after_submit = await _save_screenshot(page, "hoyo_store_after_payment_submit")
                artifacts["after_payment_submit"] = str(after_submit)
            else:
                dry_run_shot = await _save_screenshot(page, "hoyo_store_dry_run_ready_to_submit")
                artifacts["dry_run_ready_to_submit"] = str(dry_run_shot)

            result = PurchaseResult(
                requested_name=target.requested_name,
                canonical_name=target.canonical_name,
                detail_button_label=detail_button_label,
                price_yen=payment_price_yen,
                payment_method=payment_method,
                account_uid=account.uid,
                account_nickname=account.nickname,
                dry_run=dry_run,
                saved_card_present=saved_card_present,
                artifacts=artifacts,
            )
            result_json = await _save_json(
                "hoyo_store_purchase_result",
                asdict(result),
            )
            artifacts["result_json"] = str(result_json)
            return PurchaseResult(
                requested_name=result.requested_name,
                canonical_name=result.canonical_name,
                detail_button_label=result.detail_button_label,
                price_yen=result.price_yen,
                payment_method=result.payment_method,
                account_uid=result.account_uid,
                account_nickname=result.account_nickname,
                dry_run=result.dry_run,
                saved_card_present=result.saved_card_present,
                artifacts=artifacts,
            )
        finally:
            await context.close()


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
    result = asyncio.run(
        execute_purchase(
            target,
            user_data_dir=Path(args.user_data_dir),
            headless=args.headless,
            timeout_ms=args.timeout_ms,
            price_cap_yen=args.price_cap_yen,
            payment_method=args.payment_method,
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
                "artifacts": result.artifacts,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
