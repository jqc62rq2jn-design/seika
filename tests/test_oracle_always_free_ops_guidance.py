from __future__ import annotations

import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


class OracleAlwaysFreeOpsGuidanceTests(unittest.TestCase):
    def test_runbook_uses_safe_restart_guidance(self) -> None:
        text = (REPO_ROOT / "ops/oracle-always-free/RUNBOOK.md").read_text(encoding="utf-8")

        self.assertIn("/seika restart", text)
        self.assertNotIn("sudo systemctl restart seika", text)

    def test_prepare_x_login_guides_safe_restart_path(self) -> None:
        text = (REPO_ROOT / "ops/oracle-always-free/prepare_x_login.sh").read_text(encoding="utf-8")

        self.assertIn("/seika restart", text)
        self.assertNotIn("sudo systemctl restart seika", text)

    def test_acceptance_tests_default_to_safe_restart_flow(self) -> None:
        text = (REPO_ROOT / "ops/oracle-always-free/acceptance_tests.sh").read_text(encoding="utf-8")

        self.assertIn("RUN_DIRECT_SYSTEMCTL_RESTART", text)
        self.assertIn("/seika restart", text)

    def test_ops_readme_mentions_safe_restart_path(self) -> None:
        text = (REPO_ROOT / "ops/oracle-always-free/README.md").read_text(encoding="utf-8")

        self.assertIn("/seika restart", text)


if __name__ == "__main__":
    unittest.main()
