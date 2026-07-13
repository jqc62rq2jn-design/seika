from __future__ import annotations

import unittest

from hoyoverse_identity import (
    HoyoverseAccountIdentity,
    extract_hoyoverse_account_identity,
    hoyoverse_identity_matches,
    validate_expected_hoyoverse_identity,
)


class HoyoverseIdentityTests(unittest.TestCase):
    def test_extracts_labeled_and_role_summary_identity(self) -> None:
        labeled = extract_hoyoverse_account_identity(
            "ニックネーム： test-user\nUID: 1300542742"
        )
        role_summary = extract_hoyoverse_account_identity(
            "test-user (1300542742)",
            allow_unlabeled_uid=True,
        )

        self.assertEqual(
            labeled,
            HoyoverseAccountIdentity(uid="1300542742", nickname="test-user"),
        )
        self.assertEqual(
            role_summary,
            HoyoverseAccountIdentity(uid="1300542742", nickname=""),
        )

    def test_ambiguous_or_missing_uid_is_unavailable(self) -> None:
        self.assertIsNone(extract_hoyoverse_account_identity("account selected"))
        self.assertIsNone(
            extract_hoyoverse_account_identity(
                "UID: 1300542742 / UID: 1300542999"
            )
        )

    def test_matching_requires_uid_and_configured_nickname(self) -> None:
        actual = HoyoverseAccountIdentity(uid="1300542742", nickname="test-user")
        expected_uid_only = validate_expected_hoyoverse_identity(
            expected_uid="1300542742"
        )
        expected_full = validate_expected_hoyoverse_identity(
            expected_uid="1300542742",
            expected_nickname="test-user",
        )

        self.assertTrue(hoyoverse_identity_matches(actual, expected_uid_only))
        self.assertTrue(hoyoverse_identity_matches(actual, expected_full))
        self.assertFalse(
            hoyoverse_identity_matches(
                HoyoverseAccountIdentity(uid="1300542999", nickname="test-user"),
                expected_full,
            )
        )


if __name__ == "__main__":
    unittest.main()
