from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.check_github_action_pins import validate_workflow


REPO_ROOT = Path(__file__).resolve().parent.parent
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


class GitHubActionsSecurityTests(unittest.TestCase):
    def _validate_text(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "workflow.yml"
            path.write_text(text, encoding="utf-8")
            return validate_workflow(path)

    def test_repository_workflows_pass_pin_policy(self) -> None:
        result = subprocess.run(
            ["python3", "scripts/check_github_action_pins.py"],
            cwd=REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pin policy passed", result.stdout)

    def test_mutable_remote_action_ref_is_rejected(self) -> None:
        errors = self._validate_text("steps:\n  - uses: actions/checkout@v4\n")

        self.assertEqual(len(errors), 1)
        self.assertIn("full commit SHA", errors[0])

    def test_sha_without_version_comment_is_rejected(self) -> None:
        errors = self._validate_text(
            "steps:\n"
            "  - uses: actions/checkout@34e114876b0b11c390a56381ad16ebd13914f8d5\n"
        )

        self.assertEqual(len(errors), 1)
        self.assertIn("version comment", errors[0])

    def test_reviewed_version_update_remains_allowed(self) -> None:
        errors = self._validate_text(
            "steps:\n"
            "  - uses: actions/checkout@bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb # v7.0.0\n"
        )

        self.assertEqual(errors, [])

    def test_flow_style_uses_key_cannot_bypass_policy(self) -> None:
        errors = self._validate_text(
            "steps:\n  - { uses: actions/checkout@v4, name: checkout }\n"
        )

        self.assertEqual(len(errors), 1)
        self.assertIn("canonical single-line YAML syntax", errors[0])

    def test_local_and_digest_pinned_docker_actions_are_allowed(self) -> None:
        errors = self._validate_text(
            "steps:\n"
            "  - uses: ./.github/actions/local\n"
            "  - uses: docker://example/image@sha256:"
            + "a" * 64
            + "\n"
        )

        self.assertEqual(errors, [])

    def test_ci_uses_reviewed_action_commits_and_read_only_token(self) -> None:
        workflow = CI_WORKFLOW.read_text(encoding="utf-8")

        self.assertNotIn("actions/checkout@v4", workflow)
        self.assertNotIn("actions/setup-python@v5", workflow)
        checkout_refs = re.findall(
            r"uses: actions/checkout@([0-9a-f]{40}) # (v[0-9]+(?:\.[0-9]+){0,2})",
            workflow,
        )
        setup_python_refs = re.findall(
            r"uses: actions/setup-python@([0-9a-f]{40}) # (v[0-9]+(?:\.[0-9]+){0,2})",
            workflow,
        )
        self.assertEqual(len(checkout_refs), 3)
        self.assertEqual(len(set(checkout_refs)), 1)
        self.assertEqual(len(setup_python_refs), 3)
        self.assertEqual(len(set(setup_python_refs)), 1)
        self.assertEqual(workflow.count("persist-credentials: false"), 3)
        self.assertIn("permissions:\n  contents: read", workflow)

    def test_dependabot_and_codeowners_require_reviewed_updates(self) -> None:
        dependabot = (REPO_ROOT / ".github" / "dependabot.yml").read_text(
            encoding="utf-8"
        )
        codeowners = (REPO_ROOT / ".github" / "CODEOWNERS").read_text(
            encoding="utf-8"
        )

        self.assertIn("package-ecosystem: github-actions", dependabot)
        self.assertIn("interval: weekly", dependabot)
        self.assertIn("reviewers:\n      - jqc62rq2jn-design", dependabot)
        self.assertIn("/.github/workflows/ @jqc62rq2jn-design", codeowners)
        self.assertIn("/scripts/check_github_action_pins.py", codeowners)


if __name__ == "__main__":
    unittest.main()
