from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path


class OracleBootstrapSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = Path(__file__).resolve().parents[1]
        cls.bootstrap_path = (
            cls.repo_root / "ops" / "oracle-always-free" / "bootstrap_vm.sh"
        )
        cls.env_example_path = (
            cls.repo_root / "ops" / "oracle-always-free" / ".env.oracle.example"
        )

    def test_bootstrap_has_valid_bash_syntax(self) -> None:
        result = subprocess.run(
            ["bash", "-n", str(self.bootstrap_path)],
            cwd=self.repo_root,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_bootstrap_dry_run_requires_no_network_or_root_changes(self) -> None:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "SEIKA_BOOTSTRAP_DRY_RUN": "1",
        }
        result = subprocess.run(
            ["bash", str(self.bootstrap_path), str(self.repo_root)],
            cwd=self.repo_root,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dry-run:", result.stdout)
        self.assertIn("6F71F525282841EEDAF851B42F59B5F99B1BE0B4", result.stdout)

        acceptance_script = (
            self.repo_root / "ops" / "oracle-always-free" / "acceptance_tests.sh"
        ).read_text(encoding="utf-8")
        self.assertIn("SEIKA_BOOTSTRAP_DRY_RUN=1", acceptance_script)

    def test_bootstrap_uses_pinned_key_and_version_controlled_repository(self) -> None:
        script = self.bootstrap_path.read_text(encoding="utf-8")
        source_path = (
            self.repo_root
            / "ops"
            / "oracle-always-free"
            / "nodesource-node22.sources"
        )
        preferences_path = source_path.with_name("nodesource-nodejs.pref")

        self.assertNotIn("setup_22.x", script)
        self.assertNotRegex(script, r"curl[^\n]*\|[^\n]*(?:bash|sh)")
        self.assertIn("sys.version_info < (3, 10)", script)
        self.assertIn(
            'NODESOURCE_KEY_FINGERPRINT="6F71F525282841EEDAF851B42F59B5F99B1BE0B4"',
            script,
        )
        self.assertIn(
            'NODESOURCE_KEY_SHA256="b42e0321dabdc24e892115da705cf061167eac12a317f23d329862d0aa0a271d"',
            script,
        )
        self.assertEqual(
            source_path.read_text(encoding="utf-8"),
            (
                "Types: deb\n"
                "URIs: https://deb.nodesource.com/node_22.x\n"
                "Suites: nodistro\n"
                "Components: main\n"
                "Signed-By: /usr/share/keyrings/nodesource.gpg\n"
            ),
        )
        self.assertEqual(
            preferences_path.read_text(encoding="utf-8"),
            (
                "Package: nodejs\n"
                "Pin: origin deb.nodesource.com\n"
                "Pin-Priority: 600\n"
            ),
        )

    def test_vm_env_template_uses_least_privilege_codex_defaults(self) -> None:
        template = self.env_example_path.read_text(encoding="utf-8")

        self.assertIn("SEIKA_CODEX_EXEC_SANDBOX=workspace-write", template)
        self.assertIn("SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS=false", template)
        self.assertNotIn("SEIKA_CODEX_EXEC_SANDBOX=danger-full-access", template)
        self.assertNotIn("SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS=true", template)


if __name__ == "__main__":
    unittest.main()
