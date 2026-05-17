from __future__ import annotations

import unittest

from hoyo_store_purchase import (
    DEFAULT_PRICE_CAP_YEN,
    ERIDU_FUND_PREMIUM_NAME,
    MONTHLY_PASS_NAME,
    HoyoStorePurchaseError,
    build_argument_parser,
    enforce_price_cap,
    extract_account_summary,
    extract_card_display_name,
    normalize_product_name,
    parse_price_yen,
    resolve_purchase_target,
)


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


if __name__ == "__main__":
    unittest.main()
