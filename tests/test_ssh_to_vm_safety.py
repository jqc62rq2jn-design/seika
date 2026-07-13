from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SSH_HELPER = REPO_ROOT / "ops/oracle-always-free/ssh_to_vm.sh"
OPS_README = REPO_ROOT / "ops/oracle-always-free/README.md"
ROOT_README = REPO_ROOT / "README.md"
SSH_SHORTCUT = REPO_ROOT / "ssh_seika.command"
IPV4_LITERAL_PATTERN = re.compile(r"(?<![0-9])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9])")


class SSHToVMSafetyTests(unittest.TestCase):
    def _base_env(self, *, home: Path) -> dict[str, str]:
        environment = {
            "HOME": str(home),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        }
        return environment

    def test_helper_has_no_fixed_host_key_or_key_discovery(self) -> None:
        helper_text = SSH_HELPER.read_text(encoding="utf-8")
        ops_readme = OPS_README.read_text(encoding="utf-8")
        root_readme = ROOT_README.read_text(encoding="utf-8")
        docs_text = "\n".join(
            (
                ops_readme.split("## SSH接続（ローカルから）", 1)[1].split(
                    "## 最短実行順", 1
                )[0],
                root_readme.split("### Oracle VMへSSHする（Mac）", 1)[1].split(
                    "## Public Feed Fixtures", 1
                )[0],
                SSH_SHORTCUT.read_text(encoding="utf-8"),
            )
        )

        self.assertIsNone(IPV4_LITERAL_PATTERN.search(helper_text))
        self.assertIsNone(IPV4_LITERAL_PATTERN.search(docs_text))
        self.assertNotIn("Downloads", helper_text)
        self.assertNotIn("candidates=", helper_text)
        self.assertNotIn("ssh-key-*.key", helper_text)

    def test_no_argument_run_fails_before_ssh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = subprocess.run(
                ["bash", str(SSH_HELPER)],
                cwd=REPO_ROOT,
                env=self._base_env(home=Path(tmp_dir)),
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SSH target is required", result.stderr)

    def test_option_like_target_is_rejected_before_ssh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            key_path = Path(tmp_dir) / "explicit.key"
            key_path.write_text("test-only-key", encoding="utf-8")
            result = subprocess.run(
                ["bash", str(SSH_HELPER), "-oProxyCommand=false", str(key_path)],
                cwd=REPO_ROOT,
                env=self._base_env(home=Path(tmp_dir)),
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must not start", result.stderr)

    def test_explicit_arguments_are_passed_to_fake_ssh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_root = Path(tmp_dir)
            fake_bin = temp_root / "bin"
            fake_bin.mkdir()
            capture_path = temp_root / "ssh-args.txt"
            fake_ssh = fake_bin / "ssh"
            fake_ssh.write_text(
                "#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > \"${SSH_CAPTURE}\"\n",
                encoding="utf-8",
            )
            fake_ssh.chmod(0o700)
            key_path = temp_root / "explicit.key"
            key_path.write_text("test-only-key", encoding="utf-8")

            environment = self._base_env(home=temp_root)
            environment.update(
                {
                    "PATH": f"{fake_bin}:/usr/bin:/bin",
                    "SSH_CAPTURE": str(capture_path),
                }
            )
            result = subprocess.run(
                [
                    "bash",
                    str(SSH_HELPER),
                    "test-user@example.invalid",
                    str(key_path),
                    "--check",
                ],
                cwd=REPO_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            captured_args = capture_path.read_text(encoding="utf-8").splitlines()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(key_path), captured_args)
        self.assertIn("test-user@example.invalid", captured_args)
        self.assertIn("BatchMode=yes", captured_args)

    def test_environment_values_are_explicit_alternative(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_root = Path(tmp_dir)
            fake_bin = temp_root / "bin"
            fake_bin.mkdir()
            capture_path = temp_root / "ssh-args.txt"
            fake_ssh = fake_bin / "ssh"
            fake_ssh.write_text(
                "#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > \"${SSH_CAPTURE}\"\n",
                encoding="utf-8",
            )
            fake_ssh.chmod(0o700)
            key_path = temp_root / "configured.key"
            key_path.write_text("test-only-key", encoding="utf-8")

            environment = self._base_env(home=temp_root)
            environment.update(
                {
                    "PATH": f"{fake_bin}:/usr/bin:/bin",
                    "SSH_CAPTURE": str(capture_path),
                    "SEIKA_VM_USER": "configured-user",
                    "SEIKA_VM_HOST": "example.invalid",
                    "SEIKA_SSH_KEY_PATH": "~/configured.key",
                }
            )
            result = subprocess.run(
                ["bash", str(SSH_HELPER), "--check"],
                cwd=REPO_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            captured_args = capture_path.read_text(encoding="utf-8").splitlines()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("configured-user@example.invalid", captured_args)
        self.assertIn(str(key_path), captured_args)


if __name__ == "__main__":
    unittest.main()
