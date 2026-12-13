from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
OPS_DIR = REPO_ROOT / "ops" / "oracle-always-free"


class PlaywrightGuiDebugSecurityTests(unittest.TestCase):
    def test_shell_scripts_have_valid_bash_syntax(self) -> None:
        for script_name in (
            "acceptance_tests.sh",
            "create_xauthority.sh",
            "install_playwright_gui_debug.sh",
        ):
            with self.subTest(script=script_name):
                result = subprocess.run(
                    ["bash", "-n", str(OPS_DIR / script_name)],
                    cwd=REPO_ROOT,
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_x11_units_require_auth_and_are_short_lived(self) -> None:
        xvfb = (OPS_DIR / "seika-xvfb.service").read_text(encoding="utf-8")
        vnc = (OPS_DIR / "seika-vnc.service").read_text(encoding="utf-8")
        openbox = (OPS_DIR / "seika-openbox.service").read_text(encoding="utf-8")

        self.assertNotRegex(xvfb, re.compile(r"(?:^|\s)-ac(?:\s|$)"))
        self.assertIn("-auth __XAUTHORITY__", xvfb)
        self.assertNotRegex(vnc, re.compile(r"(?:^|\s)-nopw(?:\s|$)"))
        self.assertIn("-auth __XAUTHORITY__", vnc)
        self.assertIn("-rfbauth __VNC_PASSWORD_FILE__", vnc)
        self.assertIn("-localhost", vnc)
        self.assertIn("-once", vnc)
        self.assertIn("IPAddressDeny=any", vnc)
        self.assertIn("IPAddressAllow=localhost", vnc)

        for unit in (xvfb, vnc, openbox):
            with self.subTest(unit=unit.splitlines()[1]):
                self.assertNotIn("[Install]", unit)
                self.assertNotIn("WantedBy=", unit)
                self.assertIn("Restart=no", unit)
                self.assertIn("RuntimeMaxSec=__MAX_RUNTIME_SECONDS__", unit)
                self.assertIn("UMask=0077", unit)
                self.assertIn("NoNewPrivileges=true", unit)
                self.assertIn("ProtectSystem=strict", unit)
                self.assertIn("ProtectHome=read-only", unit)
                self.assertIn("PrivateDevices=true", unit)
                self.assertIn("CapabilityBoundingSet=", unit)

    def test_installer_creates_restricted_password_and_leaves_units_disabled(self) -> None:
        installer = (OPS_DIR / "install_playwright_gui_debug.sh").read_text(
            encoding="utf-8"
        )

        self.assertNotIn("systemctl enable", installer)
        self.assertNotRegex(installer, r"(?m)^\s*systemctl (?:--user )?(?:disable|enable|start|stop|restart)\b")
        self.assertIn("for scope in --system --user", installer)
        self.assertIn("ActiveState=inactive", installer)
        self.assertIn('enable_state="$(systemctl --user is-enabled', installer)
        self.assertIn('"${enable_state}" != "static"', installer)
        self.assertIn("systemctl --user is-active --quiet", installer)
        self.assertIn('-storepasswd "${VNC_PASSWORD_FILE}"', installer)
        self.assertIn('chmod 0600 -- "${VNC_PASSWORD_FILE}"', installer)
        self.assertIn('test -L "${VNC_PASSWORD_FILE}"', installer)
        self.assertIn("SEIKA_GUI_DEBUG_MAX_RUNTIME_SECONDS", installer)
        self.assertIn("SEIKA_VNC_ROTATE_PASSWORD", installer)

    def test_xauthority_cookie_is_not_exposed_in_process_arguments(self) -> None:
        helper = (OPS_DIR / "create_xauthority.sh").read_text(encoding="utf-8")

        self.assertIn('cookie="$(/usr/bin/mcookie)"', helper)
        self.assertIn('| /usr/bin/xauth -f "${XAUTHORITY_FILE}"', helper)
        self.assertNotRegex(helper, re.compile(r"xauth[^\n]*\$\{cookie\}"))
        self.assertIn('chmod 0600 -- "${XAUTHORITY_FILE}"', helper)

    def test_acceptance_checks_effective_access_and_listener(self) -> None:
        acceptance = (OPS_DIR / "acceptance_tests.sh").read_text(encoding="utf-8")

        self.assertIn('enable_state="$(systemctl --user is-enabled', acceptance)
        self.assertIn('"${enable_state}" != "static"', acceptance)
        self.assertIn("RuntimeMaxUSec", acceptance)
        self.assertIn("NoNewPrivileges=yes", acceptance)
        self.assertIn("CapabilityBoundingSet", acceptance)
        self.assertIn("stat -c '%a %U'", acceptance)
        self.assertIn('ss -H -ltn "sport = :${vnc_port}"', acceptance)
        self.assertIn("127.0.0.1:*", acceptance)
        self.assertIn(r"\[::1\]:*", acceptance)


if __name__ == "__main__":
    unittest.main()
