from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

import hoyo_store_purchase
from hoyoverse_identity import (
    HOYOVERSE_NICKNAME_MASK,
    HOYOVERSE_ORDER_REFERENCE_MASK,
    HOYOVERSE_UID_MASK,
)
from hoyo_store_purchase import (
    ARTIFACT_MAX_FILES,
    ARTIFACT_RETENTION_SECONDS,
    BoundPaymentAction,
    DEFAULT_PAYMENT_METHOD,
    DEFAULT_PRICE_CAP_YEN,
    ERIDU_FUND_PREMIUM_NAME,
    HoyoStorePurchaseError,
    HoyoStorePurchaseOutcomeUnknown,
    MONTHLY_PASS_NAME,
    assert_no_pending_purchase,
    assert_expected_account,
    bind_unique_payment_action,
    build_argument_parser,
    ensure_output_dir,
    ensure_quantity_one,
    enforce_price_cap,
    execute_purchase,
    extract_account_summary,
    extract_card_display_name,
    extract_order_reference,
    load_pending_purchase,
    normalize_product_name,
    parse_payment_quantity,
    parse_price_yen,
    parse_single_final_price_yen,
    pending_purchase_path,
    resolve_purchase_target,
    _save_json,
    _save_screenshot,
    validate_payment_confirmation,
    write_pending_purchase,
)


VALID_PAYMENT_PANEL = (
    "お支払い情報\n"
    "インターノット会員権\n"
    "数量：1\n"
    "クレジットカード/デビットカード\n"
    "**** 1234\n"
    "合計：JP¥610\n"
    "支払いに進む"
)


class FakePlaywrightManager:
    def __init__(self, playwright) -> None:
        self.playwright = playwright

    async def __aenter__(self):
        return self.playwright

    async def __aexit__(self, exc_type, exc, traceback) -> bool:
        return False


class ExecutePurchaseHarness:
    def __init__(
        self,
        *,
        panel_text: str = VALID_PAYMENT_PANEL,
        wait_side_effect=None,
        completion_text: str = "お支払いが完了しました。\n注文番号：ORDER_123456",
        pay_error: Exception | None = None,
        quantity_error: Exception | None = None,
        pending_error: Exception | None = None,
        payment_method_error: Exception | None = None,
        initial_account_text: str | None = None,
        final_account_text: str | None = None,
    ) -> None:
        self.events: list[str] = []
        self.page = MagicMock()
        self.page.goto = AsyncMock()
        self.context = MagicMock()
        self.context.pages = [self.page]
        self.context.close = AsyncMock()
        self.context.new_page = AsyncMock(return_value=self.page)
        self.launch_context = AsyncMock(return_value=self.context)
        self.playwright = SimpleNamespace(
            chromium=SimpleNamespace(launch_persistent_context=self.launch_context)
        )
        self.manager = FakePlaywrightManager(self.playwright)

        async def detail_click() -> None:
            self.events.append("detail_click")

        async def pay_click() -> None:
            self.events.append("pay_click")
            if pay_error is not None:
                raise pay_error

        async def quantity_guard(*args, **kwargs) -> None:
            self.events.append("quantity_guard")
            if quantity_error is not None:
                raise quantity_error

        def payment_guard(**kwargs):
            self.events.append("payment_guard")
            return validate_payment_confirmation(**kwargs)

        def pending_write(path, payload) -> None:
            self.events.append(f"pending:{payload['status']}")
            if pending_error is not None:
                raise pending_error
            write_pending_purchase(path, payload)

        async def bound_action_guard(action: BoundPaymentAction) -> str:
            self.events.append("payment_action_guard")
            if action.button is not self.pay_button:
                raise AssertionError("validated and clicked payment actions differ")
            return panel_text

        self.detail_button = MagicMock()
        self.detail_button.click = AsyncMock(side_effect=detail_click)
        self.pay_button = MagicMock()
        self.pay_button.click = AsyncMock(side_effect=pay_click)
        self.wait = AsyncMock(side_effect=wait_side_effect)
        self.quantity_guard = AsyncMock(side_effect=quantity_guard)
        self.payment_method_guard = AsyncMock(side_effect=payment_method_error)
        self.payment_action_reader = AsyncMock(
            side_effect=[
                BoundPaymentAction(self.pay_button, "支払いに進む", panel_text),
                BoundPaymentAction(self.pay_button, "支払いに進む", panel_text),
            ]
        )
        self.bound_action_guard = AsyncMock(side_effect=bound_action_guard)
        default_account_text = (
            "チャージアカウント\nUID:\n1300542742\nニックネーム：\ntest-user\n"
        )
        initial_account_text = initial_account_text or default_account_text
        final_account_text = (
            default_account_text if final_account_text is None else final_account_text
        )
        self.body_reader = AsyncMock(
            side_effect=[initial_account_text, final_account_text, completion_text]
        )
        self.stack = ExitStack()
        self.factory = self.stack.enter_context(
            patch("hoyo_store_purchase.async_playwright", return_value=self.manager)
        )
        self.stack.enter_context(
            patch("hoyo_store_purchase.ensure_japanese_ui", new=AsyncMock())
        )
        self.stack.enter_context(
            patch("hoyo_store_purchase.login_if_needed", new=AsyncMock())
        )
        self.stack.enter_context(patch("hoyo_store_purchase._wait_until", new=self.wait))
        self.stack.enter_context(patch("hoyo_store_purchase._body_text", new=self.body_reader))
        self.stack.enter_context(
            patch("hoyo_store_purchase.open_product_list", new=AsyncMock())
        )
        self.stack.enter_context(
            patch("hoyo_store_purchase.open_product_detail", new=AsyncMock())
        )
        self.stack.enter_context(
            patch("hoyo_store_purchase.ensure_quantity_one", new=self.quantity_guard)
        )
        self.stack.enter_context(
            patch(
                "hoyo_store_purchase.find_visible_button",
                new=AsyncMock(return_value=(self.detail_button, "購入 JP¥610")),
            )
        )
        self.stack.enter_context(
            patch(
                "hoyo_store_purchase.ensure_payment_method",
                new=self.payment_method_guard,
            )
        )
        self.stack.enter_context(
            patch(
                "hoyo_store_purchase.bind_unique_payment_action",
                new=self.payment_action_reader,
            )
        )
        self.stack.enter_context(
            patch(
                "hoyo_store_purchase.validate_bound_payment_action",
                new=self.bound_action_guard,
            )
        )
        self.stack.enter_context(
            patch("hoyo_store_purchase.validate_payment_confirmation", side_effect=payment_guard)
        )
        self.stack.enter_context(
            patch("hoyo_store_purchase.write_pending_purchase", side_effect=pending_write)
        )
        self.stack.enter_context(
            patch(
                "hoyo_store_purchase._save_screenshot",
                new=AsyncMock(return_value=Path("/tmp/mock-hoyo.png")),
            )
        )
        self.save_json = self.stack.enter_context(
            patch(
                "hoyo_store_purchase._save_json",
                new=AsyncMock(return_value=Path("/tmp/mock-hoyo.json")),
            )
        )

    async def run(
        self,
        *,
        user_data_dir: Path,
        dry_run: bool = False,
        expected_uid: str = "1300542742",
        expected_nickname: str = "test-user",
    ):
        return await execute_purchase(
            resolve_purchase_target("マンスリーパス"),
            user_data_dir=user_data_dir,
            headless=True,
            timeout_ms=1_000,
            price_cap_yen=DEFAULT_PRICE_CAP_YEN,
            payment_method=DEFAULT_PAYMENT_METHOD,
            expected_uid=expected_uid,
            expected_nickname=expected_nickname,
            dry_run=dry_run,
        )

    def close(self) -> None:
        self.stack.close()


class HoyoStorePurchaseTests(unittest.TestCase):
    def test_resolve_purchase_target_maps_monthly_pass_alias(self) -> None:
        target = resolve_purchase_target("マンスリーパス")
        self.assertEqual(target.canonical_name, MONTHLY_PASS_NAME)
        self.assertFalse(target.requires_explicit_direct_match)

    def test_resolve_purchase_target_maps_eridu_fund_to_premium(self) -> None:
        target = resolve_purchase_target("エリーファンド")
        self.assertEqual(target.canonical_name, ERIDU_FUND_PREMIUM_NAME)

    def test_resolve_purchase_target_rejects_growth_plan(self) -> None:
        with self.assertRaisesRegex(HoyoStorePurchaseError, "成長プラン"):
            resolve_purchase_target("エリーファンド• 成長プラン")

    def test_resolve_purchase_target_requires_direct_monochrome_name(self) -> None:
        with self.assertRaisesRegex(HoyoStorePurchaseError, "直接指定"):
            resolve_purchase_target("モノクローム")

    def test_resolve_purchase_target_accepts_direct_monochrome_name(self) -> None:
        target = resolve_purchase_target("モノクローム x300")
        self.assertEqual(target.canonical_name, "モノクローム ×300")
        self.assertTrue(target.requires_explicit_direct_match)

    def test_normalize_product_name_unifies_spacing_and_symbols(self) -> None:
        self.assertEqual(normalize_product_name(" エリーファンド・プレミアムプラン "), ERIDU_FUND_PREMIUM_NAME)
        self.assertEqual(normalize_product_name("モノクロームx980"), "モノクローム ×980")

    def test_parse_price_yen_prefers_last_jpy_value(self) -> None:
        self.assertEqual(parse_price_yen("JP¥2,700\nJP¥2,480"), 2480)
        self.assertEqual(parse_price_yen("価格\n2,480\n合計\nJP¥2,480"), 2480)

    def test_parse_single_final_price_requires_unambiguous_payment_amount(self) -> None:
        self.assertEqual(parse_single_final_price_yen("合計\nJP¥610"), 610)
        self.assertEqual(
            parse_single_final_price_yen("商品価格 JP¥700\n合計 JP¥610"),
            610,
        )
        with self.assertRaisesRegex(HoyoStorePurchaseError, "複数金額"):
            parse_single_final_price_yen("JP¥610\nJP¥620")
        with self.assertRaisesRegex(HoyoStorePurchaseError, "取得できません"):
            parse_single_final_price_yen("価格は画面で確認")

    def test_validate_payment_confirmation_checks_every_money_guard(self) -> None:
        confirmation = validate_payment_confirmation(
            panel_text=VALID_PAYMENT_PANEL,
            canonical_name=MONTHLY_PASS_NAME,
            detail_price_yen=610,
            max_price_yen=DEFAULT_PRICE_CAP_YEN,
        )
        self.assertEqual(confirmation.price_yen, 610)
        self.assertEqual(confirmation.quantity, 1)
        self.assertTrue(confirmation.saved_card_present)

        invalid_panels = {
            "商品": VALID_PAYMENT_PANEL.replace(MONTHLY_PASS_NAME, "モノクローム ×60"),
            "金額": VALID_PAYMENT_PANEL.replace("JP¥610", "JP¥620"),
            "数量": VALID_PAYMENT_PANEL.replace("数量：1", "数量：2"),
            "数量を一意": VALID_PAYMENT_PANEL.replace("数量：1\n", ""),
            "保存済みカード": VALID_PAYMENT_PANEL.replace("**** 1234\n", ""),
        }
        for expected_message, panel_text in invalid_panels.items():
            with self.subTest(expected_message=expected_message):
                with self.assertRaisesRegex(HoyoStorePurchaseError, expected_message):
                    validate_payment_confirmation(
                        panel_text=panel_text,
                        canonical_name=MONTHLY_PASS_NAME,
                        detail_price_yen=610,
                        max_price_yen=DEFAULT_PRICE_CAP_YEN,
                    )

    def test_parse_payment_quantity_rejects_ambiguous_quantity(self) -> None:
        self.assertEqual(parse_payment_quantity("数量：1"), 1)
        with self.assertRaisesRegex(HoyoStorePurchaseError, "一意"):
            parse_payment_quantity("数量：1\n購入数量：1")

    def test_extract_order_reference_requires_one_reference(self) -> None:
        self.assertEqual(extract_order_reference("注文番号：ORDER_123456"), "ORDER_123456")
        with self.assertRaisesRegex(HoyoStorePurchaseError, "一意"):
            extract_order_reference("お支払いが完了しました。")

    def test_pending_purchase_round_trip_blocks_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = pending_purchase_path(Path(tmp_dir))
            payload = {
                "schema_version": 1,
                "status": "unknown_after_submit",
                "canonical_name": MONTHLY_PASS_NAME,
            }
            write_pending_purchase(path, payload)

            self.assertEqual(load_pending_purchase(path), payload)
            with self.assertRaisesRegex(
                HoyoStorePurchaseOutcomeUnknown, "再購入を禁止"
            ):
                assert_no_pending_purchase(path)

    def test_pending_purchase_malformed_file_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = pending_purchase_path(Path(tmp_dir))
            path.write_text("not-json", encoding="utf-8")
            with self.assertRaisesRegex(
                HoyoStorePurchaseOutcomeUnknown, "自動購入を停止"
            ):
                load_pending_purchase(path)

    def test_enforce_price_cap_rejects_over_cap(self) -> None:
        with self.assertRaisesRegex(HoyoStorePurchaseError, "価格上限"):
            enforce_price_cap(
                canonical_name="モノクローム ×1980",
                price_yen=3680,
                max_price_yen=DEFAULT_PRICE_CAP_YEN,
            )

    def test_extract_card_display_name_uses_first_non_empty_line(self) -> None:
        text = "\nインターノット会員権\n\nJP¥610\n"
        self.assertEqual(extract_card_display_name(text), MONTHLY_PASS_NAME)

    def test_extract_account_summary_parses_uid_and_nickname(self) -> None:
        body = (
            "チャージアカウント\n"
            "サーバー：\nAsia\n"
            "UID:\n1300542742\n"
            "ニックネーム：\nメス堕ち王子様\n"
            "通行証：\nba****com\n"
        )
        account = extract_account_summary(body)
        self.assertEqual(account.uid, "1300542742")
        self.assertEqual(account.nickname, "メス堕ち王子様")
        self.assertEqual(account.email_masked, "ba****com")

    def test_expected_account_requires_matching_uid_and_optional_nickname(self) -> None:
        account = extract_account_summary(
            "UID:\n1300542742\nニックネーム：\ntest-user\n"
        )

        assert_expected_account(
            account,
            expected_uid="1300542742",
            expected_nickname="test-user",
        )
        for expected_uid, expected_nickname in (
            ("1300542743", ""),
            ("1300542742", "other-user"),
        ):
            with self.subTest(
                expected_uid=expected_uid,
                expected_nickname=expected_nickname,
            ):
                with self.assertRaisesRegex(HoyoStorePurchaseError, "一致しない"):
                    assert_expected_account(
                        account,
                        expected_uid=expected_uid,
                        expected_nickname=expected_nickname,
                    )

    def test_expected_uid_is_mandatory_and_validated(self) -> None:
        account = extract_account_summary(
            "UID:\n1300542742\nニックネーム：\ntest-user\n"
        )
        for invalid_uid in ("", "not-a-uid", "123"):
            with self.subTest(invalid_uid=invalid_uid):
                with self.assertRaisesRegex(HoyoStorePurchaseError, "expected_uid"):
                    assert_expected_account(account, expected_uid=invalid_uid)

    def test_legacy_output_directory_is_git_ignored(self) -> None:
        ignore_lines = {
            line.strip()
            for line in (Path(__file__).parents[1] / ".gitignore").read_text(
                encoding="utf-8"
            ).splitlines()
        }
        self.assertIn("/output/", ignore_lines)

    def test_cli_defaults_to_headless_dry_run(self) -> None:
        parser = build_argument_parser()
        args = parser.parse_args(["マンスリーパス"])
        self.assertTrue(args.headless)
        self.assertFalse(args.execute)

    def test_cli_allows_headed_execute(self) -> None:
        parser = build_argument_parser()
        args = parser.parse_args(["マンスリーパス", "--headed", "--execute"])
        self.assertFalse(args.headless)
        self.assertTrue(args.execute)


class HoyoStorePurchaseAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_artifacts_are_private_bounded_and_not_full_page(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir) / "private-artifacts"
            with patch.object(hoyo_store_purchase, "OUTPUT_DIR", output_dir):
                directory = ensure_output_dir()
                self.assertEqual(directory.stat().st_mode & 0o777, 0o700)

                old_path = directory / "hoyo_store_old.png"
                old_path.write_bytes(b"old")
                old_mtime = time.time() - ARTIFACT_RETENTION_SECONDS - 1
                os.utime(old_path, (old_mtime, old_mtime))
                for index in range(ARTIFACT_MAX_FILES + 2):
                    candidate = directory / f"hoyo_store_recent_{index:03d}.json"
                    candidate.write_text("{}", encoding="utf-8")
                    recent_mtime = time.time() + index
                    os.utime(candidate, (recent_mtime, recent_mtime))

                ensure_output_dir()
                retained = list(directory.glob("hoyo_store_*"))
                self.assertFalse(old_path.exists())
                self.assertLessEqual(len(retained), ARTIFACT_MAX_FILES)

                page = MagicMock()
                page.locator.return_value = object()
                page.get_by_text.return_value = object()

                async def write_screenshot(*, path, **_kwargs) -> None:
                    Path(path).write_bytes(b"png")

                page.screenshot = AsyncMock(side_effect=write_screenshot)
                screenshot_path = await _save_screenshot(
                    page,
                    "hoyo_store_test",
                    sensitive_values=("1300542742", "test-user"),
                )
                screenshot_kwargs = page.screenshot.await_args.kwargs
                self.assertFalse(screenshot_kwargs["full_page"])
                self.assertEqual(screenshot_kwargs["mask_color"], "#000000")
                self.assertGreaterEqual(len(screenshot_kwargs["mask"]), 3)
                self.assertEqual(screenshot_path.stat().st_mode & 0o777, 0o600)

                json_path = await _save_json(
                    "hoyo_store_test",
                    {"account_uid": HOYOVERSE_UID_MASK},
                )
                self.assertEqual(json_path.stat().st_mode & 0o777, 0o600)

    async def test_ensure_quantity_one_sets_and_verifies_single_control(self) -> None:
        page = MagicMock()
        page.evaluate = AsyncMock(return_value={"status": "ok", "value": "1"})
        await ensure_quantity_one(page)
        page.evaluate.assert_awaited_once()

        for result in (
            {"status": "ok", "value": "2"},
            {"status": "missing", "count": 0},
            {"status": "ambiguous", "count": 2},
        ):
            with self.subTest(result=result):
                page.evaluate = AsyncMock(return_value=result)
                with self.assertRaises(HoyoStorePurchaseError):
                    await ensure_quantity_one(page)

    async def test_bind_payment_action_rejects_duplicate_visible_controls(self) -> None:
        first = SimpleNamespace(
            is_visible=AsyncMock(return_value=True),
            inner_text=AsyncMock(return_value="支払いに進む"),
            element_handle=AsyncMock(),
        )
        second = SimpleNamespace(
            is_visible=AsyncMock(return_value=True),
            inner_text=AsyncMock(return_value="支払いに進む"),
            element_handle=AsyncMock(),
        )
        buttons = SimpleNamespace(
            count=AsyncMock(return_value=2),
            nth=lambda index: (first, second)[index],
        )
        page = SimpleNamespace(locator=lambda *_args, **_kwargs: buttons)

        with self.assertRaisesRegex(HoyoStorePurchaseError, "一意に特定"):
            await bind_unique_payment_action(page)

        first.element_handle.assert_not_awaited()
        second.element_handle.assert_not_awaited()

    async def test_execute_clicks_only_after_all_guards_and_pending_checkpoint(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            user_data_dir = Path(tmp_dir)
            harness = ExecutePurchaseHarness()
            try:
                result = await harness.run(user_data_dir=user_data_dir)
            finally:
                harness.close()

            self.assertEqual(result.outcome, "confirmed")
            self.assertEqual(result.order_reference, "ORDER_123456")
            self.assertEqual(result.price_yen, 610)
            self.assertEqual(result.account_uid, HOYOVERSE_UID_MASK)
            self.assertEqual(result.account_nickname, HOYOVERSE_NICKNAME_MASK)
            artifact_payload = harness.save_json.await_args.args[1]
            self.assertEqual(artifact_payload["account_uid"], HOYOVERSE_UID_MASK)
            self.assertEqual(
                artifact_payload["account_nickname"], HOYOVERSE_NICKNAME_MASK
            )
            self.assertEqual(
                artifact_payload["order_reference"], HOYOVERSE_ORDER_REFERENCE_MASK
            )
            self.assertNotIn("1300542742", json.dumps(artifact_payload))
            self.assertNotIn("test-user", json.dumps(artifact_payload))
            self.assertNotIn("ORDER_123456", json.dumps(artifact_payload))
            self.assertEqual(
                harness.events,
                [
                    "quantity_guard",
                    "detail_click",
                    "payment_guard",
                    "payment_guard",
                    "pending:submitting",
                    "payment_action_guard",
                    "payment_guard",
                    "pay_click",
                    "pending:confirmed",
                ],
            )
            harness.pay_button.click.assert_awaited_once()
            harness.context.close.assert_awaited_once()
            self.assertFalse(pending_purchase_path(user_data_dir).exists())

    async def test_execute_guard_failures_never_click_payment(self) -> None:
        cases = (
            (
                "price mismatch",
                VALID_PAYMENT_PANEL.replace("JP¥610", "JP¥620"),
                None,
            ),
            (
                "quantity unknown",
                VALID_PAYMENT_PANEL.replace("数量：1\n", ""),
                None,
            ),
            (
                "quantity ui changed",
                VALID_PAYMENT_PANEL,
                HoyoStorePurchaseError("quantity UI changed"),
            ),
        )
        for name, panel_text, quantity_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp_dir:
                user_data_dir = Path(tmp_dir)
                harness = ExecutePurchaseHarness(
                    panel_text=panel_text,
                    quantity_error=quantity_error,
                )
                try:
                    with self.assertRaises(HoyoStorePurchaseError):
                        await harness.run(user_data_dir=user_data_dir)
                finally:
                    harness.close()

                harness.pay_button.click.assert_not_awaited()
                harness.context.close.assert_awaited_once()
                self.assertFalse(pending_purchase_path(user_data_dir).exists())

    async def test_execute_rechecks_account_immediately_before_payment(self) -> None:
        cases = (
            (
                "mismatch",
                "UID:\n1300542999\nニックネーム：\nother-user\n",
                "一致しない",
            ),
            ("unavailable", "チャージアカウント\n", "取得できません"),
        )
        for name, final_account_text, expected_error in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp_dir:
                user_data_dir = Path(tmp_dir)
                harness = ExecutePurchaseHarness(final_account_text=final_account_text)
                try:
                    with self.assertRaisesRegex(HoyoStorePurchaseError, expected_error):
                        await harness.run(user_data_dir=user_data_dir)
                finally:
                    harness.close()

                harness.pay_button.click.assert_not_awaited()
                self.assertFalse(pending_purchase_path(user_data_dir).exists())

    async def test_execute_rejects_missing_expected_uid_before_browser_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            harness = ExecutePurchaseHarness()
            try:
                with self.assertRaisesRegex(HoyoStorePurchaseError, "expected_uid"):
                    await harness.run(
                        user_data_dir=Path(tmp_dir),
                        expected_uid="",
                        expected_nickname="",
                    )
            finally:
                harness.close()

            self.assertEqual(harness.factory.call_count, 0)

    async def test_payment_method_or_checkpoint_failure_never_clicks_payment(self) -> None:
        cases = (
            {
                "name": "payment method",
                "payment_method_error": HoyoStorePurchaseError("payment method changed"),
            },
            {
                "name": "pending checkpoint",
                "pending_error": OSError("disk full"),
            },
        )
        for case in cases:
            with self.subTest(name=case["name"]), tempfile.TemporaryDirectory() as tmp_dir:
                user_data_dir = Path(tmp_dir)
                harness = ExecutePurchaseHarness(
                    pending_error=case.get("pending_error"),
                    payment_method_error=case.get("payment_method_error"),
                )
                try:
                    with self.assertRaises((HoyoStorePurchaseError, OSError)):
                        await harness.run(user_data_dir=user_data_dir)
                finally:
                    harness.close()

                harness.pay_button.click.assert_not_awaited()
                harness.context.close.assert_awaited_once()
                self.assertFalse(pending_purchase_path(user_data_dir).exists())

    async def test_post_submit_failures_are_unknown_and_block_retry(self) -> None:
        cases = (
            {
                "name": "timeout",
                "wait_side_effect": [
                    None,
                    None,
                    HoyoStorePurchaseError("completion timeout"),
                ],
            },
            {
                "name": "connection break",
                "pay_error": RuntimeError("connection lost"),
            },
            {
                "name": "completion dom changed",
                "completion_text": "お支払いが完了しました。",
            },
        )
        for case in cases:
            with self.subTest(name=case["name"]), tempfile.TemporaryDirectory() as tmp_dir:
                user_data_dir = Path(tmp_dir)
                harness = ExecutePurchaseHarness(
                    wait_side_effect=case.get("wait_side_effect"),
                    completion_text=case.get(
                        "completion_text",
                        "お支払いが完了しました。\n注文番号：ORDER_123456",
                    ),
                    pay_error=case.get("pay_error"),
                )
                try:
                    with self.assertRaisesRegex(
                        HoyoStorePurchaseOutcomeUnknown, "再購入せず"
                    ):
                        await harness.run(user_data_dir=user_data_dir)

                    pending_path = pending_purchase_path(user_data_dir)
                    pending = json.loads(pending_path.read_text(encoding="utf-8"))
                    self.assertEqual(pending["status"], "unknown_after_submit")
                    launch_count = harness.factory.call_count
                    with self.assertRaisesRegex(
                        HoyoStorePurchaseOutcomeUnknown, "再購入を禁止"
                    ):
                        await harness.run(user_data_dir=user_data_dir)
                    self.assertEqual(harness.factory.call_count, launch_count)
                finally:
                    harness.close()

                harness.pay_button.click.assert_awaited_once()
                harness.context.close.assert_awaited_once()

    async def test_dry_run_never_creates_pending_or_clicks_payment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            user_data_dir = Path(tmp_dir)
            harness = ExecutePurchaseHarness()
            try:
                result = await harness.run(user_data_dir=user_data_dir, dry_run=True)
            finally:
                harness.close()

            self.assertEqual(result.outcome, "dry_run")
            self.assertEqual(result.order_reference, "")
            harness.pay_button.click.assert_not_awaited()
            self.assertFalse(pending_purchase_path(user_data_dir).exists())
            harness.context.close.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
