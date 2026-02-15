from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse


_ALLOWED_DIALOG_MESSAGES = {
    "休憩時間が0分、もしくは未入力となっていますが、よろしいでしょうか？",
    "深夜休憩が100分以上となっています。深夜休憩の入力に間違いはありませんか？",
}

_ALLOWED_URL_PREFIXES = (
    "https://e-timecard.ne.jp/s/EPPLGN01/staff/",
    "https://e-timecard.ne.jp/s/EPPLGN01/login/",
    # 日々申請画面（環境/導線によって EPSINP01 配下に遷移することがある）
    "https://e-timecard.ne.jp/s/EPSINP01/dailyApply/",
    "https://e-timecard.ne.jp/s/EPSINP02/prev/",
    "https://e-timecard.ne.jp/s/EPSINP02/next/",
    "https://e-timecard.ne.jp/s/EPSINP02/apply/",
    "https://e-timecard.ne.jp/s/EPSINP04/",
)

_DATE_LABEL_PATTERN = re.compile(r"(\d{1,2})月\s*(\d{1,2})日")


class KintaiAutomationError(RuntimeError):
    pass


@dataclass(frozen=True)
class KintaiAutomationConfig:
    login_url: str
    corp_id: str
    user_id: str
    password: str
    timezone: str = "Asia/Tokyo"
    headless: bool = True
    slow_mo_ms: int = 0
    navigation_timeout_seconds: int = 30
    artifacts_dir: str = "data/kintai"
    start_time: str = "2000"
    end_time: str = "3210"
    break_minutes: str = "0"
    night_break_minutes: str = "120"
    final_mail_send_enabled: bool = False
    debug_hold_seconds: int = 0


@dataclass(frozen=True)
class KintaiRunResult:
    ok: bool
    skipped: bool
    sent_mail: bool
    reason: str
    final_url: str
    screenshot_path: str
    dialogs: tuple[str, ...]
    source: str


def contains_kintai_trigger(text: str, trigger_phrases: Iterable[str]) -> bool:
    normalized = (text or "").strip()
    if not normalized:
        return False
    for phrase in trigger_phrases:
        candidate = (phrase or "").strip()
        if candidate and candidate in normalized:
            return True
    return False


def is_allowed_kintai_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "e-timecard.ne.jp":
        return False
    normalized = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    return any(normalized.startswith(prefix) for prefix in _ALLOWED_URL_PREFIXES)


async def run_kintai_automation(
    config: KintaiAutomationConfig,
    *,
    source: str,
    request_send_mail: bool,
    logger: logging.Logger | None = None,
) -> KintaiRunResult:
    active_logger = logger or logging.getLogger(__name__)
    should_send_mail = request_send_mail and config.final_mail_send_enabled

    artifacts_dir = Path(config.artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    screenshot_path = artifacts_dir / f"kintai-{stamp}.png"

    try:
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
        from playwright.async_api import async_playwright
    except ImportError:
        return KintaiRunResult(
            ok=False,
            skipped=False,
            sent_mail=False,
            reason=(
                "playwright が見つかりません。"
                "`pip install playwright && playwright install chromium` を実行してください。"
            ),
            final_url="",
            screenshot_path=str(screenshot_path),
            dialogs=(),
            source=source,
        )

    dialog_messages: list[str] = []
    unexpected_dialog_messages: list[str] = []
    page = None
    final_url = ""
    sent_mail = False
    hold_seconds = max(0, int(config.debug_hold_seconds or 0))
    slow_mo_ms = max(0, int(config.slow_mo_ms or 0))

    async def _save_screenshot() -> None:
        if page is None:
            return
        try:
            await page.screenshot(path=str(screenshot_path), full_page=True)
        except Exception:
            active_logger.debug("[kintai] screenshot failed", exc_info=True)

    async def _assert_allowed_url() -> None:
        nonlocal final_url
        final_url = page.url if page is not None else ""
        if not is_allowed_kintai_url(final_url):
            raise KintaiAutomationError(f"許可されていないURLへ遷移しました: {final_url}")

    async def _assert_login_signature() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        title = await page.title()
        if title != "e-TimeCard":
            raise KintaiAutomationError(f"ログイン画面のタイトル不一致: {title}")
        required = ("#compId", "#userId", 'input[name="pwd"]')
        for selector in required:
            if await page.locator(selector).count() == 0:
                raise KintaiAutomationError(f"ログイン画面の必須要素が見つかりません: {selector}")

    async def _is_basic_info_selection_signature() -> bool:
        if page is None:
            return False
        # 「基本情報選択」ページ（ログイン直後に出ることがある）
        # 入力画面にも上部タブとして「基本情報選択」が出る場合があるため、
        # テーブルヘッダ（Jobコード/未申請）で判別する。
        if await page.locator("table >> text=Jobコード").count() == 0:
            return False
        if await page.locator("table >> text=未申請").count() == 0:
            return False
        # 日々勤怠ボタンが少なくとも1つあること
        if (
            await page.locator('input[value*="日々"], button:has-text("日々"), a:has-text("日々")').count()
            == 0
        ):
            return False
        return True

    async def _select_basic_info_daily_apply() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")

        # 未申請=あり の行を特定し、その行の「日々勤怠」ボタンをクリックする。
        matches = await page.evaluate(
            """
            () => {
              const tables = Array.from(document.querySelectorAll("table"));
              const results = [];

              for (const table of tables) {
                const headerRow = table.querySelector("tr");
                if (!headerRow) continue;

                const headers = Array.from(headerRow.querySelectorAll("th,td")).map((c) =>
                  (c.innerText || "").trim()
                );
                const unsubmittedIdx = headers.findIndex((h) => h.includes("未申請"));
                if (unsubmittedIdx < 0) continue;

                const rows = Array.from(table.querySelectorAll("tr")).slice(1);
                for (const row of rows) {
                  const cells = Array.from(row.querySelectorAll("th,td"));
                  if (cells.length <= unsubmittedIdx) continue;
                  const unsubmittedText = (cells[unsubmittedIdx].innerText || "").trim();
                  if (!unsubmittedText.includes("あり")) continue;

                  // 日々勤怠ボタンを探す（締め勤怠と誤クリックしないため「日々」を条件にする）
                  const daily =
                    row.querySelector('input[value*="日々"]') ||
                    Array.from(row.querySelectorAll("button,a")).find((el) =>
                      ((el.innerText || el.textContent || \"\").trim().includes(\"日々\"))
                    );
                  if (!daily) continue;

                  const jobCode = (cells[0]?.innerText || \"\").trim();
                  const period = (cells[1]?.innerText || \"\").trim();
                  results.push({ jobCode, period });
                }
              }

              return results;
            }
            """
        )
        if not matches:
            raise KintaiAutomationError(
                "基本情報選択画面が表示されましたが、未申請=あり の行が見つかりませんでした。"
            )
        if len(matches) != 1:
            joined = ", ".join(
                f"{m.get('jobCode','').strip()} {m.get('period','').strip()}".strip()
                for m in matches
            )
            raise KintaiAutomationError(
                "基本情報選択画面で未申請=あり の候補が複数あり、対象を特定できませんでした: "
                + joined
            )

        button_handle = await page.evaluate_handle(
            """
            () => {
              const tables = Array.from(document.querySelectorAll("table"));

              for (const table of tables) {
                const headerRow = table.querySelector("tr");
                if (!headerRow) continue;

                const headers = Array.from(headerRow.querySelectorAll("th,td")).map((c) =>
                  (c.innerText || "").trim()
                );
                const unsubmittedIdx = headers.findIndex((h) => h.includes("未申請"));
                if (unsubmittedIdx < 0) continue;

                const rows = Array.from(table.querySelectorAll("tr")).slice(1);
                for (const row of rows) {
                  const cells = Array.from(row.querySelectorAll("th,td"));
                  if (cells.length <= unsubmittedIdx) continue;
                  const unsubmittedText = (cells[unsubmittedIdx].innerText || "").trim();
                  if (!unsubmittedText.includes("あり")) continue;

                  const daily =
                    row.querySelector('input[value*="日々"]') ||
                    Array.from(row.querySelectorAll("button,a")).find((el) =>
                      ((el.innerText || el.textContent || \"\").trim().includes(\"日々\"))
                    );
                  if (!daily) continue;
                  return daily;
                }
              }

              return null;
            }
            """
        )
        button = button_handle.as_element()
        if button is None:
            raise KintaiAutomationError(
                "基本情報選択画面で「日々勤怠」ボタンの特定に失敗しました。"
            )

        active_logger.info("[kintai] basic info selection page detected; clicking daily apply")
        await button.click()
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(0.2)
        await _assert_allowed_url()

    async def _assert_input_signature() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        has_header = await page.locator("text=勤怠情報").count()
        if has_header == 0:
            raise KintaiAutomationError("入力画面シグネチャが不一致です（勤怠情報見出しなし）。")
        required = ("#startTime", "#endTime")
        for selector in required:
            if await page.locator(selector).count() == 0:
                raise KintaiAutomationError(f"入力画面の必須要素が見つかりません: {selector}")

    async def _assert_mail_signature() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        body_text = await page.locator("body").inner_text()
        if "日々承認申請メールを送信します" not in body_text:
            raise KintaiAutomationError("メール送信画面シグネチャが不一致です（説明文なし）。")
        required = (
            'input[name="approverList[0].approverchk"]',
            'input[name="send"][value="メール送信"]',
        )
        for selector in required:
            if await page.locator(selector).count() == 0:
                raise KintaiAutomationError(f"メール送信画面の必須要素が見つかりません: {selector}")

    async def _extract_date_label() -> str:
        if page is None:
            return ""
        header_text = await page.locator("body").inner_text()
        match = _DATE_LABEL_PATTERN.search(header_text)
        if not match:
            return ""
        month = int(match.group(1))
        day = int(match.group(2))
        return f"{month:02d}-{day:02d}"

    async def _handle_dialog(dialog) -> None:
        # playwright のバージョン差で message が property の場合と method の場合があるため両対応。
        message_attr = getattr(dialog, "message", "")
        raw_message = message_attr() if callable(message_attr) else message_attr
        message = (raw_message or "").strip()
        dialog_messages.append(message)
        if message in _ALLOWED_DIALOG_MESSAGES:
            await dialog.accept()
            return
        unexpected_dialog_messages.append(message)
        await dialog.dismiss()

    try:
        async with async_playwright() as playwright:
            launch_kwargs: dict[str, object] = {"headless": config.headless}
            if slow_mo_ms > 0:
                launch_kwargs["slow_mo"] = slow_mo_ms
            browser = await playwright.chromium.launch(**launch_kwargs)
            context = await browser.new_context(
                locale="ja-JP",
                timezone_id=config.timezone,
            )
            page = await context.new_page()
            timeout_ms = max(5, config.navigation_timeout_seconds) * 1000
            page.set_default_timeout(timeout_ms)
            page.on("dialog", lambda dialog: asyncio.create_task(_handle_dialog(dialog)))

            async def _maybe_hold() -> None:
                if hold_seconds <= 0:
                    return
                if page is None:
                    await asyncio.sleep(hold_seconds)
                    return
                active_logger.info(
                    "[kintai] debug hold seconds=%s headless=%s url=%s",
                    hold_seconds,
                    config.headless,
                    page.url,
                )
                await asyncio.sleep(hold_seconds)

            try:
                await page.goto(config.login_url, wait_until="domcontentloaded")
                await _assert_allowed_url()
                await _assert_login_signature()

                await page.locator("#compId").fill(config.corp_id)
                await page.locator("#userId").fill(config.user_id)
                await page.locator('input[name="pwd"]').fill(config.password)
                await page.locator('a:has(img[alt="ログイン"])').click()
                await page.wait_for_load_state("networkidle")
                await _assert_allowed_url()
                if await _is_basic_info_selection_signature():
                    await _select_basic_info_daily_apply()
                await _assert_input_signature()

                before_date = await _extract_date_label()
                await page.locator('a[onclick*="/s/EPSINP02/prev"]').click()
                await page.wait_for_load_state("networkidle")
                await _assert_allowed_url()
                await _assert_input_signature()
                after_date = await _extract_date_label()
                if before_date and after_date and before_date == after_date:
                    raise KintaiAutomationError("前日ボタン押下後も日付が変化しませんでした。")

                apply_selector = 'input[name="regist"][value="申請"]'
                apply_count = await page.locator(apply_selector).count()
                if apply_count == 0:
                    cancel_count = await page.locator('input[name="regist"][value="申請取消"]').count()
                    if cancel_count > 0:
                        await _save_screenshot()
                        await _maybe_hold()
                        return KintaiRunResult(
                            ok=True,
                            skipped=True,
                            sent_mail=False,
                            reason="前日分は既に申請済みのため、処理を停止しました。",
                            final_url=page.url,
                            screenshot_path=str(screenshot_path),
                            dialogs=tuple(dialog_messages),
                            source=source,
                        )
                    raise KintaiAutomationError("申請ボタンが見つかりませんでした。")

                office_locator = page.locator("#workPlaceKbnOffice")
                if await office_locator.count() == 0:
                    raise KintaiAutomationError(
                        "就業場所（オフィス）チェックボックスが見つかりませんでした。"
                    )

                # e-TimeCard 側で change 発火を前提に値反映されるケースがあるため、
                # Playwright の操作に加えて DOM でも明示的に checked/change を確定させる。
                if not await office_locator.is_checked():
                    await office_locator.check(force=True)

                office_checked = await page.evaluate(
                    """
                    () => {
                        const office = document.querySelector("#workPlaceKbnOffice");
                        if (!office) return false;
                        office.checked = true;
                        office.dispatchEvent(new Event("change", { bubbles: true }));
                        return office.checked === true;
                    }
                    """
                )
                if not office_checked:
                    raise KintaiAutomationError(
                        "就業場所（オフィス）をチェック状態にできませんでした。"
                    )

                home_locator = page.locator("#workPlaceKbnHome")
                if await home_locator.count() > 0 and await home_locator.is_checked():
                    await home_locator.uncheck()

                await page.locator("#startTime").fill(config.start_time)
                await page.locator("#endTime").fill(config.end_time)
                await page.locator("#rstTime").fill(config.break_minutes)
                await page.locator("#nightRstTime").fill(config.night_break_minutes)

                daily_check = page.locator('input[name="dailyChk"]')
                if await daily_check.count() == 0:
                    raise KintaiAutomationError("dailyChk チェックボックスが見つかりませんでした。")
                if not await daily_check.is_checked():
                    await daily_check.check()
                daily_checked = await page.evaluate(
                    """
                    () => {
                        const checkbox = document.querySelector('input[name="dailyChk"]');
                        if (!checkbox) return { ok: false, reason: "missing" };
                        if (checkbox.type !== "checkbox") {
                            return { ok: false, reason: "type=" + checkbox.type };
                        }
                        checkbox.checked = true;
                        checkbox.dispatchEvent(new Event("change", { bubbles: true }));
                        return { ok: checkbox.checked === true, reason: "" };
                    }
                    """
                )
                if not daily_checked.get("ok", False):
                    reason = daily_checked.get("reason") or "unknown"
                    raise KintaiAutomationError(
                        f"承認者へ日々承認の依頼メールを送信するチェックがONになりませんでした: {reason}"
                    )

                # e-TimeCardの「申請」はクリックで遷移が走るが、Playwrightのclickは暗黙に遷移完了待ちを行い
                # JSダイアログ等で遷移が止まると click 自体が timeout することがある。
                # ここでは click の遷移待ちを無効化し、明示的に「URL遷移 or メール送信画面要素」のどちらかを待つ。
                await page.locator(apply_selector).click(no_wait_after=True)

                # 遷移しないケース（確認ダイアログをdismissした等）でも原因が分かるように情報を残す。
                nav_task = asyncio.create_task(
                    page.wait_for_url(re.compile(r".*/s/EPSINP02/apply/.*")),
                    name="kintai-wait-apply-url",
                )
                mail_task = asyncio.create_task(
                    page.wait_for_selector(
                        'input[name="approverList[0].approverchk"]', state="attached"
                    ),
                    name="kintai-wait-mail-form",
                )
                done, pending = await asyncio.wait(
                    {nav_task, mail_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

                if unexpected_dialog_messages:
                    dialogs = ", ".join(unexpected_dialog_messages)
                    raise KintaiAutomationError(
                        f"許可されていない確認ダイアログを検知したため停止しました: {dialogs}"
                    )

                if nav_task.done() and nav_task.exception() is None:
                    pass
                elif mail_task.done() and mail_task.exception() is None:
                    pass
                else:
                    dialogs = ", ".join(dialog_messages) if dialog_messages else "(none)"
                    raise KintaiAutomationError(
                        "申請後の遷移待ちがタイムアウトしました。"
                        f"current_url={page.url} dialogs={dialogs}"
                    )
                await page.wait_for_load_state("networkidle")
                await asyncio.sleep(0.2)
                await _assert_allowed_url()

                await _assert_mail_signature()

                approver_checkbox = page.locator('input[name="approverList[0].approverchk"]')
                if not await approver_checkbox.is_checked():
                    await approver_checkbox.check()

                if should_send_mail:
                    await page.locator('input[name="send"][value="メール送信"]').click()
                    sent_mail = True
                    await page.wait_for_load_state("networkidle")
                    await _assert_allowed_url()

                await _save_screenshot()
                await _maybe_hold()
                return KintaiRunResult(
                    ok=True,
                    skipped=False,
                    sent_mail=sent_mail,
                    reason="勤怠処理が完了しました。",
                    final_url=page.url,
                    screenshot_path=str(screenshot_path),
                    dialogs=tuple(dialog_messages),
                    source=source,
                )
            except (KintaiAutomationError, PlaywrightTimeoutError) as exc:
                await _save_screenshot()
                await _maybe_hold()
                return KintaiRunResult(
                    ok=False,
                    skipped=False,
                    sent_mail=sent_mail,
                    reason=str(exc),
                    final_url=page.url if page is not None else final_url,
                    screenshot_path=str(screenshot_path),
                    dialogs=tuple(dialog_messages),
                    source=source,
                )
            except Exception as exc:
                await _save_screenshot()
                await _maybe_hold()
                active_logger.exception("[kintai] unexpected error source=%s", source)
                return KintaiRunResult(
                    ok=False,
                    skipped=False,
                    sent_mail=sent_mail,
                    reason=f"予期しないエラー: {exc}",
                    final_url=page.url if page is not None else final_url,
                    screenshot_path=str(screenshot_path),
                    dialogs=tuple(dialog_messages),
                    source=source,
                )
    except Exception as exc:
        await _save_screenshot()
        active_logger.exception("[kintai] outer error source=%s", source)
        return KintaiRunResult(
            ok=False,
            skipped=False,
            sent_mail=sent_mail,
            reason=f"予期しないエラー: {exc}",
            final_url=final_url,
            screenshot_path=str(screenshot_path),
            dialogs=tuple(dialog_messages),
            source=source,
        )
