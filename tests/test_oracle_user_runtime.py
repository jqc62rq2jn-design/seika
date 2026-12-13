from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


OPS = Path(__file__).resolve().parents[1] / "ops" / "oracle-always-free"


class UserOnlyPolicyTests(unittest.TestCase):
    def test_supported_scripts_are_rootless_and_never_restart_or_kill(self) -> None:
        for path in [*OPS.rglob("*.sh"), *OPS.glob("*.md")]:
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(
                    text, r"\b(sudo|apt-get|pkill|killall)\b|/etc/systemd/|--with-deps\b"
                )
                self.assertNotRegex(text, r"\bsystemctl\s+(?:--[\w-]+\s+)*restart\b")
        for path in OPS.glob("*.service"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?m)^(?:User|Group)=")
        self.assertNotIn("multi-user.target", (OPS / "seika.service").read_text())

    def test_retired_installer_fails_before_making_any_change(self) -> None:
        result = subprocess.run(
            ["bash", str(OPS / "legacy" / "install_systemd_active_standby.sh")],
            capture_output=True, text=True, timeout=5, check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Retired", result.stderr)


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.geteuid() != 0, "non-root Linux fixture"
)
class UserKitTests(unittest.TestCase):
    """Use only a disposable home, fake manager/process table and a non-networking program."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.app = self.home / "seika"
        self.ops = self.app / "ops" / "oracle-always-free"
        shutil.copytree(OPS, self.ops)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.units = self.home / ".config/systemd/user"
        self.control = self.home / "manager"
        self.marker = self.home / "launched"
        self.environment = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "XDG_RUNTIME_DIR": str(self.home / "runtime"),
        }
        (self.app / "requirements-vm.txt").write_text("# test-only lock\n")
        (self.app / "seika.py").write_text(
            "from pathlib import Path\n(Path.home() / 'launched').touch()\n"
        )
        self.env_file = self.app / ".env"
        self.env_file.write_text("# no credentials in this offline fixture\n")
        self.env_file.chmod(0o600)
        python_bin = self.app / ".venv/bin/python"
        python_bin.parent.mkdir(parents=True)
        python_bin.symlink_to(sys.executable)
        self.make_tool("ps", 'echo "${FAKE_PS:-1 init}"')
        self.make_tool("systemctl", r'''
echo "$*" >> "$HOME/manager"
case "$*" in
  "--user show -p Version") exit "${NO_MANAGER:-0}" ;;
  *" -p LoadState,ActiveState,UnitFileState "*)
    if [[ "${BUSY_UNIT:-none}" == "${!#}" ]]; then
      printf '%s\n' LoadState=loaded 'ActiveState=active' 'UnitFileState=enabled'
    else
      echo 'LoadState=not-found'
      exit 4
    fi ;;
  "--user daemon-reload"|"--user is-active --quiet seika.service") exit 0 ;;
  "--user show -p MainPID --value seika.service") echo 101 ;;
  "--user show -p WorkingDirectory --value seika.service") echo "$HOME/seika" ;;
  "--user cat seika-vnc.service") exit 1 ;;
  *) exit 91 ;;
esac''')

    def make_tool(self, name: str, body: str) -> None:
        tool = self.bin / name
        tool.write_text("#!/usr/bin/env bash\nset -eu\n" + body + "\n")
        tool.chmod(0o700)

    def script(self, name: str, *args: str, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.ops / name), *args], capture_output=True, text=True, check=False,
            env={**self.environment, **extra}, cwd=self.app, timeout=15,
        )

    def test_dry_run_and_install_leave_processes_and_configuration_untouched(self) -> None:
        dry = self.script("install_systemd.sh", SEIKA_UNIT_DRY_RUN="1")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertFalse(self.control.exists())
        self.assertFalse(self.units.exists())
        self.assertIn("WantedBy=default.target", dry.stdout)
        self.assertIn("RestartPreventExitStatus=78", dry.stdout)
        self.assertIn(f"WorkingDirectory={self.app}", dry.stdout)
        self.assertNotIn("__APP_DIR__", dry.stdout)
        self.assertNotIn("__NODE_DIR__", dry.stdout)
        original = self.env_file.read_bytes()
        installed = self.script("install_systemd.sh")
        self.assertEqual(installed.returncode, 0, installed.stderr)
        unit = self.units / "seika.service"
        self.assertEqual(unit.read_text(), dry.stdout)
        self.assertEqual(stat.S_IMODE(unit.stat().st_mode), 0o600)
        self.assertEqual(original, self.env_file.read_bytes())
        self.assertFalse(self.marker.exists())
        calls = self.control.read_text()
        self.assertIn("--user daemon-reload", calls)
        self.assertFalse(re.search(r"\b(start|stop|enable|disable|restart)\b", calls))

    def test_missing_manager_or_active_unit_is_not_overwritten(self) -> None:
        for options in (
            {"NO_MANAGER": "1"}, {"BUSY_UNIT": "seika-active.service"},
            {"BUSY_UNIT": "seika.service"}, {"FAKE_PS": "101 /usr/bin/python3 -u /old/seika.py"},
        ):
            with self.subTest(options=options):
                result = self.script("install_systemd.sh", **options)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.units.exists())
        self.assertFalse(self.marker.exists())

    def test_start_guard_rejects_permissions_concurrency_and_legacy_processes(self) -> None:
        import fcntl

        self.env_file.chmod(0o644)
        self.assertEqual(self.script("run_user.sh", "--foreground").returncode, 78)
        self.env_file.chmod(0o600)
        lock = self.home / ".local/state/seika/instance.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            blocked = self.script("run_user.sh", "--unit")
            self.assertEqual(blocked.returncode, 78)
            self.assertIn("lock", blocked.stderr)
        for existing in ("101 /bin/python3.11 /old/seika.py", "102 python -m seika"):
            blocked = self.script("run_user.sh", "--foreground", FAKE_PS=existing)
            self.assertEqual(blocked.returncode, 78)
            self.assertIn("already exists", blocked.stderr)
        self.assertFalse(self.marker.exists())
        launched = self.script("run_user.sh", "--foreground", FAKE_PS="12 python3 another.py")
        self.assertEqual(launched.returncode, 0, launched.stderr)
        self.assertTrue(self.marker.exists())

    def test_acceptance_refuses_legacy_restart_flags_and_inconsistent_process_status(self) -> None:
        for key in ("RUN_CRASH_TEST", "RUN_DIRECT_SYSTEMCTL_RESTART"):
            self.assertNotEqual(self.script("acceptance_tests.sh", **{key: "1"}).returncode, 0)
        self.assertFalse(self.control.exists())
        pids = "101 python seika.py"
        self.assertNotEqual(self.script("acceptance_tests.sh", FAKE_PS=pids + "\n102 python seika.py").returncode, 0)
        result = self.script("acceptance_tests.sh", FAKE_PS=pids)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("not a Discord connectivity test", result.stdout)
        self.assertFalse(self.marker.exists())

    def test_backups_are_private_unique_and_only_mark_complete_on_both_transfers(self) -> None:
        self.make_tool("rsync", r'''
echo "Do not forward this endpoint" >&2
case "${!#}" in
  */.env) echo mock > "${!#}" ;;
  */data/) [[ "${FAIL_STATE:-0}" == 0 ]] || exit 1; echo data > "${!#}state" ;;
  *) exit 1 ;;
esac''')
        base = self.home / "snapshots"
        for code in (0, 0, 1):
            result = self.script("backup_runtime_state.sh", "test-vm", "/srv/seika", str(base), FAIL_STATE=str(code))
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertNotIn("test-vm", result.stdout + result.stderr)
            self.assertNotIn("endpoint", result.stdout + result.stderr)
        self.assertEqual(len(list(base.iterdir())), 3)
        done = list(base.glob("*/TRANSFER_OK"))
        self.assertEqual(len(done), 2)
        for marker in done:
            self.assertEqual(stat.S_IMODE(marker.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((marker.parent / ".env").stat().st_mode), 0o600)
            self.assertEqual((marker.parent / "data/state").read_text(), "data\n")
        target = self.home / "new-checkout"
        incomplete = next(s for s in base.iterdir() if not (s / "TRANSFER_OK").exists())
        restore = "restore_runtime_state.sh"
        self.assertNotEqual(self.script(restore, str(incomplete), str(target)).returncode, 0)
        self.assertFalse(target.exists())
        restored = self.script(restore, str(done[0].parent), str(target))
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual((target / "data/state").read_text(), "data\n")
        self.assertEqual(stat.S_IMODE((target / ".env").stat().st_mode), 0o600)
        (target / ".env").write_text("existing\n")
        self.assertNotEqual(self.script(restore, str(done[0].parent), str(target)).returncode, 0)
        self.assertEqual((target / ".env").read_text(), "existing\n")
