from __future__ import annotations

import unittest

from seika_leader_policy import normalize_instance_role, resolve_leader_eligibility


class SeikaLeaderPolicyTests(unittest.TestCase):
    def test_normalize_instance_role_defaults_to_legacy(self) -> None:
        self.assertEqual(normalize_instance_role(""), "legacy")
        self.assertEqual(normalize_instance_role("  "), "legacy")
        self.assertEqual(normalize_instance_role("ACTIVE"), "active")

    def test_resolve_leader_eligibility_uses_role_by_default(self) -> None:
        self.assertTrue(resolve_leader_eligibility(instance_role="active", env_override=""))
        self.assertTrue(resolve_leader_eligibility(instance_role="standby", env_override=""))
        self.assertFalse(resolve_leader_eligibility(instance_role="legacy", env_override=""))

    def test_resolve_leader_eligibility_honors_override(self) -> None:
        self.assertTrue(resolve_leader_eligibility(instance_role="legacy", env_override="true"))
        self.assertFalse(resolve_leader_eligibility(instance_role="active", env_override="false"))
