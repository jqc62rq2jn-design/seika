from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.materialize_python_lock import materialize_hashed_lock, materialize_lock


REPO_ROOT = Path(__file__).resolve().parent.parent
LOCK_FILES = (
    "requirements.txt",
    "requirements-x-feed.txt",
    "requirements-test.txt",
    "requirements-vm.txt",
    "requirements-lint.txt",
    "requirements-audit.txt",
    "requirements-lock-tools.txt",
)


class PythonDependencySecurityTests(unittest.TestCase):
    def test_repository_locks_pass_policy(self) -> None:
        result = subprocess.run(
            ["python3", "scripts/check_python_dependency_locks.py"],
            cwd=REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("lock policy passed for 7 files", result.stdout)

    def test_all_installable_locks_are_exact_and_hash_pinned(self) -> None:
        for lock_name in LOCK_FILES:
            with self.subTest(lock=lock_name):
                text = (REPO_ROOT / lock_name).read_text(encoding="utf-8")
                self.assertIn("--generate-hashes", text.splitlines()[1])
                self.assertRegex(text, r"(?m)^[-A-Za-z0-9_.]+==[^\s;]+")
                self.assertRegex(text, r"--hash=sha256:[0-9a-f]{64}")
                self.assertNotIn("--index-url", text)
                self.assertNotIn("--extra-index-url", text)

    def test_universal_vm_lock_materializes_each_reviewed_branch(self) -> None:
        lock = REPO_ROOT / "requirements-vm.txt"
        py310 = materialize_lock(lock, "3.10", "aarch64")
        py314 = materialize_lock(lock, "3.14", "x86_64")

        self.assertIn("pillow==12.3.0", py310)
        self.assertIn("pillow==12.3.0", py314)
        self.assertTrue(any(line.startswith("playwright==") for line in py310))
        self.assertTrue(any(line.startswith("playwright==") for line in py314))
        self.assertEqual(len(py310), len({line.split("==", 1)[0] for line in py310}))
        self.assertEqual(len(py314), len({line.split("==", 1)[0] for line in py314}))
        self.assertFalse(any(";" in line or "@" in line for line in py310 + py314))
        hashed = materialize_hashed_lock(lock, "3.11", "x86_64")
        self.assertTrue(all("--hash=sha256:" in block for block in hashed))

    def test_materializer_rejects_non_exact_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            lock = Path(temp_dir) / "unsafe.txt"
            lock.write_text("example>=1\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "not exactly pinned"):
                materialize_lock(lock, "3.11", "x86_64")

    def test_ci_and_vm_only_install_reviewed_hash_locks(self) -> None:
        ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8"
        )
        bootstrap = (
            REPO_ROOT / "ops" / "oracle-always-free" / "bootstrap_vm.sh"
        ).read_text(encoding="utf-8")

        for lock_name in (
            "requirements-lock-tools.txt",
            "requirements-lint.txt",
            "requirements-test.txt",
            "requirements-vm.txt",
        ):
            self.assertRegex(
                ci,
                rf"pip install --require-hashes -r {re.escape(lock_name)}",
            )
        self.assertNotIn("pip install --upgrade pip", ci)
        self.assertNotRegex(ci, r"pip install(?: --[^\n]+)* -r requirements.*\.in")
        self.assertIn(
            'pip install --require-hashes -r "${PYTHON_LOCK}"', bootstrap
        )
        self.assertIn('PYTHON_LOCK="${APP_DIR}/requirements-vm.txt"', bootstrap)
        self.assertNotIn("pip\" install --upgrade", bootstrap)
        self.assertNotRegex(bootstrap, r"pip[^\n]*install pytest")

    def test_dependency_audit_is_scheduled_and_emits_sboms(self) -> None:
        workflow = (
            REPO_ROOT / ".github" / "workflows" / "dependency-security.yml"
        ).read_text(encoding="utf-8")

        self.assertIn("schedule:", workflow)
        self.assertIn("python -m pip_audit", workflow)
        self.assertIn("--disable-pip", workflow)
        self.assertIn("--require-hashes", workflow)
        self.assertIn("--format cyclonedx-json", workflow)
        self.assertIn("for python_version in 3.10 3.11 3.12 3.13 3.14", workflow)
        self.assertIn("for machine in x86_64 aarch64", workflow)
        self.assertRegex(
            workflow,
            r"(?m)^ +uses: actions/upload-artifact@[0-9a-f]{40} # v7\.0\.2$",
        )
        self.assertIn("permissions:\n  contents: read", workflow)

    def test_dependabot_reviews_python_dependency_updates(self) -> None:
        dependabot = (REPO_ROOT / ".github" / "dependabot.yml").read_text(
            encoding="utf-8"
        )

        self.assertIn("package-ecosystem: pip", dependabot)
        self.assertIn("target-branch: master", dependabot)
        self.assertIn("interval: weekly", dependabot)
        self.assertIn("reviewers:\n      - jqc62rq2jn-design", dependabot)


if __name__ == "__main__":
    unittest.main()
