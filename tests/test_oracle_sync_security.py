from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class OracleSyncSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = Path(__file__).resolve().parents[1]
        cls.sync_path = (
            cls.repo_root / "ops" / "oracle-always-free" / "sync_to_vm.sh"
        )

    def _git(self, repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def _make_repository(self, root: Path) -> tuple[Path, Path, Path]:
        origin = root / "origin.git"
        repo = root / "repo"
        fake_bin = root / "fake-bin"
        subprocess.run(
            ["git", "init", "--bare", "--initial-branch=master", str(origin)],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        subprocess.run(
            ["git", "init", "--initial-branch=master", str(repo)],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self._git(repo, "config", "user.name", "Security Test")
        self._git(repo, "config", "user.email", "security-test@example.invalid")

        script_target = repo / "ops" / "oracle-always-free" / "sync_to_vm.sh"
        script_target.parent.mkdir(parents=True)
        shutil.copy2(self.sync_path, script_target)
        (repo / "tracked.txt").write_text("reviewed\n", encoding="utf-8")
        (repo / ".gitignore").write_text("ignored-secret\n", encoding="utf-8")
        self._git(repo, "add", ".")
        self._git(repo, "commit", "-m", "reviewed source")
        self._git(repo, "remote", "add", "origin", str(origin))
        self._git(repo, "push", "-u", "origin", "master")

        fake_bin.mkdir()
        fake_rsync = fake_bin / "rsync"
        fake_rsync.write_text(
            """#!/usr/bin/env python3
import json
import os
import pathlib
import sys

args = sys.argv[1:]
manifest_arg = next(arg for arg in args if arg.startswith("--files-from="))
manifest = pathlib.Path(manifest_arg.split("=", 1)[1])
source = pathlib.Path(args[-2]).resolve()
files = [os.fsdecode(item) for item in manifest.read_bytes().split(b"\\0") if item]
if not all(os.path.lexists(source / item) for item in files):
    raise SystemExit("manifest references a path outside the staged archive")
pathlib.Path(os.environ["SYNC_CAPTURE"]).write_text(
    json.dumps({"source": str(source), "files": files}), encoding="utf-8"
)
""",
            encoding="utf-8",
        )
        fake_rsync.chmod(0o755)
        return repo, fake_bin, script_target

    def _run_sync(
        self, repo: Path, fake_bin: Path, script: Path, capture: Path
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}"
        env["SYNC_CAPTURE"] = str(capture)
        return subprocess.run(
            ["bash", str(script), "test@example.invalid", "/srv/seika"],
            cwd=repo,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def test_sync_has_valid_bash_syntax_and_immutable_source_policy(self) -> None:
        result = subprocess.run(
            ["bash", "-n", str(self.sync_path)],
            cwd=self.repo_root,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        script = self.sync_path.read_text(encoding="utf-8")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fetch --quiet --no-tags origin master", script)
        self.assertIn("'origin/master^{commit}'", script)
        self.assertIn('git -C "${REPO_ROOT}" archive', script)
        self.assertIn('--files-from="${manifest_path}"', script)
        self.assertIn('"${staging_dir}/"', script)
        self.assertNotIn('"${REPO_ROOT}/" "${REMOTE_HOST}', script)

    def test_clean_master_syncs_only_origin_master_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repo, fake_bin, script = self._make_repository(root)
            capture = root / "capture.json"

            result = self._run_sync(repo, fake_bin, script, capture)

            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(capture.read_text(encoding="utf-8"))
            tracked = self._git(repo, "ls-files").stdout.splitlines()
            self.assertEqual(payload["files"], tracked)
            self.assertNotEqual(Path(payload["source"]).resolve(), repo.resolve())
            self.assertIn(self._git(repo, "rev-parse", "HEAD").stdout.strip(), result.stdout)
            self.assertIn("Archive SHA-256:", result.stdout)

    def test_sync_rejects_dirty_untracked_and_non_master_worktrees(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repo, fake_bin, script = self._make_repository(root)
            capture = root / "capture.json"

            (repo / "tracked.txt").write_text("locally changed\n", encoding="utf-8")
            dirty = self._run_sync(repo, fake_bin, script, capture)
            self.assertNotEqual(dirty.returncode, 0)
            self.assertIn("clean worktree", dirty.stderr)
            self.assertFalse(capture.exists())
            self._git(repo, "restore", "tracked.txt")

            (repo / "untracked.txt").write_text("local only\n", encoding="utf-8")
            untracked = self._run_sync(repo, fake_bin, script, capture)
            self.assertNotEqual(untracked.returncode, 0)
            self.assertIn("clean worktree", untracked.stderr)
            self.assertFalse(capture.exists())
            (repo / "untracked.txt").unlink()

            self._git(repo, "switch", "-c", "feature")
            feature = self._run_sync(repo, fake_bin, script, capture)
            self.assertNotEqual(feature.returncode, 0)
            self.assertIn("local master branch", feature.stderr)
            self.assertFalse(capture.exists())


if __name__ == "__main__":
    unittest.main()
