from __future__ import annotations

import unittest

from sensitive_masking import MASK_TOKEN, mask_sensitive_ids


class SensitiveMaskingTests(unittest.TestCase):
    def test_masks_keyed_ids(self) -> None:
        text = (
            "user_id=743527170604924939 "
            "channel_id: 969628492314574918 "
            "operator_id = 123456789012345678"
        )
        masked = mask_sensitive_ids(text)
        self.assertEqual(masked.count(MASK_TOKEN), 3)
        self.assertIn("user_id=", masked)
        self.assertIn("channel_id:", masked)
        self.assertIn("operator_id =", masked)

    def test_masks_scoped_ids(self) -> None:
        text = "channel:969628492314574918 user:743527170604924939"
        masked = mask_sensitive_ids(text)
        self.assertEqual(masked, f"channel:{MASK_TOKEN} user:{MASK_TOKEN}")

    def test_masks_discord_mentions(self) -> None:
        text = "<@743527170604924939> <@!743527170604924939> <#969628492314574918> <@&123456789012345678>"
        masked = mask_sensitive_ids(text)
        self.assertEqual(
            masked,
            f"<@{MASK_TOKEN}> <@!{MASK_TOKEN}> <#{MASK_TOKEN}> <@&{MASK_TOKEN}>",
        )

    def test_masks_bare_snowflake_ids(self) -> None:
        text = "owner=743527170604924939 and channel 969628492314574918"
        masked = mask_sensitive_ids(text)
        self.assertEqual(masked.count(MASK_TOKEN), 2)

    def test_keeps_non_sensitive_numbers(self) -> None:
        text = "timeout=300 run_id=abc1234 score=100"
        self.assertEqual(mask_sensitive_ids(text), text)

