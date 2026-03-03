import unittest
import datetime as dt

from seika_runtime_policy import (
    describe_quiet_hours,
    is_feature_in_quiet_hours,
    parse_quiet_hours_spec,
    resolve_codex_output_mode,
    should_start_codex_worker,
)


class SeikaRuntimePolicyTests(unittest.TestCase):
    def test_should_start_codex_worker_true_only_for_enabled_leader(self) -> None:
        self.assertTrue(should_start_codex_worker(leader=True, worker_enabled=True))
        self.assertFalse(should_start_codex_worker(leader=True, worker_enabled=False))
        self.assertFalse(should_start_codex_worker(leader=False, worker_enabled=True))
        self.assertFalse(should_start_codex_worker(leader=False, worker_enabled=False))

    def test_parse_quiet_hours_spec_supports_multiple_windows(self) -> None:
        self.assertEqual(
            parse_quiet_hours_spec("00:00-08:00,23:00-01:00"),
            ((0, 480), (1380, 60)),
        )

    def test_is_feature_in_quiet_hours_handles_cross_midnight(self) -> None:
        rules = {"starter": ((1380, 60),)}
        now = dt.datetime(2026, 3, 3, 15, 30, tzinfo=dt.timezone.utc)
        self.assertTrue(
            is_feature_in_quiet_hours(
                feature="starter",
                quiet_hours_rules=rules,
                timezone_name="Asia/Tokyo",
                now=now,
            )
        )

    def test_describe_quiet_hours_formats_rules(self) -> None:
        self.assertEqual(
            describe_quiet_hours({"starter": ((0, 480),), "x_feed": ((1380, 60),)}),
            "starter=00:00-08:00 x_feed=23:00-01:00",
        )

    def test_resolve_codex_output_mode_prefers_override_then_policy(self) -> None:
        self.assertEqual(
            resolve_codex_output_mode(
                default_mode="stream",
                channel_policy_mode="final-only",
                override_mode=None,
            ),
            "final-only",
        )
        self.assertEqual(
            resolve_codex_output_mode(
                default_mode="stream",
                channel_policy_mode="final-only",
                override_mode="stream",
            ),
            "stream",
        )


if __name__ == "__main__":
    unittest.main()
