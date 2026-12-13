from __future__ import annotations

import io
import ipaddress
import logging
import os
import unittest
from unittest.mock import patch

from sensitive_masking import (
    MaskedLogFormatter,
    EMAIL_MASK_TOKEN,
    IP_MASK_TOKEN,
    MASK_TOKEN,
    PRIVATE_KEY_MASK_TOKEN,
    SECRET_MASK_TOKEN,
    mask_sensitive_ids,
    mask_sensitive_output,
)


class SensitiveMaskingTests(unittest.TestCase):
    def test_masks_keyed_ids(self) -> None:
        text = (
            "user_id=111111111111111111 "
            "channel_id: 969628492314574918 "
            "operator_id = 123456789012345678"
        )
        masked = mask_sensitive_ids(text)
        self.assertEqual(masked.count(MASK_TOKEN), 3)
        self.assertIn("user_id=", masked)
        self.assertIn("channel_id:", masked)
        self.assertIn("operator_id =", masked)

    def test_masks_scoped_ids(self) -> None:
        text = "channel:969628492314574918 user:111111111111111111"
        masked = mask_sensitive_ids(text)
        self.assertEqual(masked, f"channel:{MASK_TOKEN} user:{MASK_TOKEN}")

    def test_masks_discord_mentions(self) -> None:
        text = "<@111111111111111111> <@!111111111111111111> <#969628492314574918> <@&123456789012345678>"
        masked = mask_sensitive_ids(text)
        self.assertEqual(
            masked,
            f"<@{MASK_TOKEN}> <@!{MASK_TOKEN}> <#{MASK_TOKEN}> <@&{MASK_TOKEN}>",
        )

    def test_masks_bare_snowflake_ids(self) -> None:
        text = "owner=111111111111111111 and channel 969628492314574918"
        masked = mask_sensitive_ids(text)
        self.assertEqual(masked.count(MASK_TOKEN), 2)

    def test_keeps_non_sensitive_numbers(self) -> None:
        text = "timeout=300 run_id=abc1234 score=100"
        self.assertEqual(mask_sensitive_ids(text), text)

    def test_masks_secret_key_value_pairs(self) -> None:
        text = (
            "api_key=sk-abcdefghijklmnopqrstuvwxyz "
            "password:supersecret "
            "client_secret=my-client-secret"
        )
        masked = mask_sensitive_ids(text)
        self.assertEqual(masked.count(SECRET_MASK_TOKEN), 3)
        self.assertIn("api_key=", masked)
        self.assertIn("password:", masked)
        self.assertIn("client_secret=", masked)

    def test_masks_prefixed_env_and_structured_secret_values(self) -> None:
        cases = {
            "OPENAI_API_KEY=short-project-key": f"OPENAI_API_KEY={SECRET_MASK_TOKEN}",
            "JOIN_TOKEN = dummy.jwt.value": f"JOIN_TOKEN = {SECRET_MASK_TOKEN}",
            "LOGIN_PASSWORD:\n  dummy password": f"LOGIN_PASSWORD:\n  {SECRET_MASK_TOKEN}",
            '{"password":"dummy-json-value"}': f'{{"password":"{SECRET_MASK_TOKEN}"}}',
            "client_secret: 'dummy yaml value'": f"client_secret: '{SECRET_MASK_TOKEN}'",
            'AUTH_TOKEN="dummy-\\"quoted\\"-value"': f'AUTH_TOKEN="{SECRET_MASK_TOKEN}"',
            '"SERVICE_REFRESH_TOKEN" =\n"dummy\nmultiline"': (
                f'"SERVICE_REFRESH_TOKEN" =\n"{SECRET_MASK_TOKEN}"'
            ),
        }

        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(mask_sensitive_ids(raw), expected)

    def test_secret_key_matching_does_not_mask_similar_non_secret_keys(self) -> None:
        values = (
            "monkey=banana",
            "keyboard=qwerty",
            "token_count=3",
            "password_policy=strict",
            "secretary=alice",
            "api_key_enabled=true",
            "refresh_token_ttl=3600",
        )

        for raw in values:
            with self.subTest(raw=raw):
                self.assertEqual(mask_sensitive_ids(raw), raw)

    def test_masks_bearer_and_query_secret(self) -> None:
        text = (
            "Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345 "
            "https://example.com/callback?token=abc123def456&x=1"
        )
        masked = mask_sensitive_ids(text)
        self.assertIn(f"Bearer {SECRET_MASK_TOKEN}", masked)
        self.assertIn(f"?token={SECRET_MASK_TOKEN}", masked)

    def test_masks_known_token_and_basic_auth_url(self) -> None:
        text = (
            "gho_abcdefghijklmnopqrstuvwxyz1234567890 "
            "https://user:topsecret@example.com/repo.git"
        )
        masked = mask_sensitive_ids(text)
        self.assertIn(SECRET_MASK_TOKEN, masked)
        self.assertIn(f"https://user:{SECRET_MASK_TOKEN}@", masked)

    def test_masks_email_and_ipv4(self) -> None:
        text = "contact=alice@example.com host=161.33.201.103"
        masked = mask_sensitive_ids(text)
        self.assertIn(EMAIL_MASK_TOKEN, masked)
        self.assertIn(IP_MASK_TOKEN, masked)

    def test_masks_private_key_blocks(self) -> None:
        text = (
            "-----BEGIN PRIVATE KEY-----\n"
            "abc123\n"
            "-----END PRIVATE KEY-----"
        )
        self.assertEqual(mask_sensitive_ids(text), PRIVATE_KEY_MASK_TOKEN)

    def test_masks_exact_values_from_secret_environment_keys(self) -> None:
        secret = "runtime-secret-sentinel"
        masked = mask_sensitive_output(
            f"the raw value is {secret}",
            environ={"JOIN_TOKEN": secret, "NORMAL_SETTING": "visible-value"},
        )

        self.assertEqual(masked, f"the raw value is {SECRET_MASK_TOKEN}")

    def test_redact_formatted_record_and_traceback_including_ipv6(self) -> None:
        sink = io.StringIO()
        logger = logging.Logger("private-record")
        handler = logging.StreamHandler(sink)
        handler.setFormatter(MaskedLogFormatter("%(levelname)s: %(message)s"))
        logger.addHandler(handler)
        address = str(ipaddress.IPv6Address(2**123 + 17))
        credential = "test-" + "7" * 18 + "-sentinel"
        with patch.dict(os.environ, {"SEIKA_MUSICLINK_API_KEY": credential}):
            try:
                raise ValueError(f"unavailable [{address}] {credential}")
            except ValueError:
                logger.exception("attempt at 12:34:56 failed for %s", address)
        log = sink.getvalue()
        self.assertIn("ERROR: attempt at 12:34:56 failed", log)
        self.assertIn("ValueError", log)
        self.assertIn(SECRET_MASK_TOKEN, log)
        self.assertNotIn("-sentinel", log)
        self.assertEqual(log.count(IP_MASK_TOKEN), 2)
        self.assertNotIn(address, log)
