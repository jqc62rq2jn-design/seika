from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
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
        cls.codex_lock_dir = (
            cls.repo_root / "ops" / "oracle-always-free" / "codex-cli"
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
        self.assertIn(
            "d68048a1e10ecdfcd56a93bf68ac04caf882735d01c997f66d68c5f09d8a338c",
            result.stdout,
        )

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

    def test_codex_cli_uses_reviewed_integrity_locked_graph(self) -> None:
        package_path = self.codex_lock_dir / "package.json"
        lock_path = self.codex_lock_dir / "package-lock.json"
        package = json.loads(package_path.read_text(encoding="utf-8"))
        lock_bytes = lock_path.read_bytes()
        lock = json.loads(lock_bytes)
        script = self.bootstrap_path.read_text(encoding="utf-8")

        self.assertEqual(package["dependencies"], {"@openai/codex": "0.98.0"})
        self.assertEqual(lock["lockfileVersion"], 3)
        self.assertEqual(
            lock["packages"]["node_modules/@openai/codex"]["version"],
            "0.98.0",
        )
        for path, entry in lock["packages"].items():
            if path and str(entry.get("resolved", "")).startswith(
                "https://registry.npmjs.org/"
            ):
                self.assertRegex(entry.get("integrity", ""), r"^sha512-")

        digest = hashlib.sha256(lock_bytes).hexdigest()
        configured_digest = re.search(
            r'^CODEX_LOCK_SHA256="([0-9a-f]{64})"$', script, re.MULTILINE
        )
        self.assertIsNotNone(configured_digest)
        self.assertEqual(configured_digest.group(1), digest)
        self.assertIn("sudo npm ci", script)
        self.assertIn("--ignore-scripts", script)
        self.assertIn("--omit=dev", script)
        self.assertNotIn("npm install -g", script)
        self.assertNotRegex(script, r"npm\s+install\s+.*@openai/codex")

    def test_bootstrap_dry_run_rejects_tampered_codex_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            copied_kit = Path(temp_dir) / "oracle-always-free"
            shutil.copytree(self.bootstrap_path.parent, copied_kit)
            lock_path = copied_kit / "codex-cli" / "package-lock.json"
            lock_path.write_bytes(lock_path.read_bytes() + b"\n")
            env = {
                "PATH": os.environ.get("PATH", ""),
                "SEIKA_BOOTSTRAP_DRY_RUN": "1",
            }

            result = subprocess.run(
                ["bash", str(copied_kit / "bootstrap_vm.sh"), str(self.repo_root)],
                cwd=self.repo_root,
                env=env,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dependency lock digest mismatch", result.stderr)

    def test_vm_env_template_uses_least_privilege_codex_defaults(self) -> None:
        template = self.env_example_path.read_text(encoding="utf-8")

        self.assertIn("SEIKA_CODEX_EXEC_SANDBOX=workspace-write", template)
        self.assertIn("SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS=false", template)
        self.assertNotIn("SEIKA_CODEX_EXEC_SANDBOX=danger-full-access", template)
        self.assertNotIn("SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS=true", template)


if __name__ == "__main__":
    unittest.main()
