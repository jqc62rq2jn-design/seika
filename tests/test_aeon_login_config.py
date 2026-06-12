from __future__ import annotations

import subprocess
import unittest
from unittest.mock import patch

from aeon_login_config import (
    AEON_LOGIN_ID_ACCOUNT,
    AEON_LOGIN_PASSWORD_ACCOUNT,
    AEON_LOGIN_KEYCHAIN_SERVICE,
    load_aeon_keychain_credentials,
    read_keychain_generic_password,
    store_keychain_generic_password_interactively,
)


class AeonKeychainConfigTests(unittest.TestCase):
    def test_read_keychain_generic_password_returns_empty_when_security_missing(self) -> None:
        with patch("aeon_login_config.shutil.which", return_value=""):
            self.assertEqual(
                read_keychain_generic_password(service="svc", account="acct"),
                "",
            )

    def test_load_aeon_keychain_credentials_reads_login_id_and_password(self) -> None:
        def fake_run(args, capture_output, text, check, timeout):
            account = args[args.index("-a") + 1]
            value = {
                AEON_LOGIN_ID_ACCOUNT: "aeon-user\n",
                AEON_LOGIN_PASSWORD_ACCOUNT: "aeon-pass\n",
            }[account]
            return type("Completed", (), {"stdout": value})()

        with patch("aeon_login_config.shutil.which", return_value="/usr/bin/security"):
            with patch("aeon_login_config.subprocess.run", side_effect=fake_run):
                self.assertEqual(
                    load_aeon_keychain_credentials(AEON_LOGIN_KEYCHAIN_SERVICE),
                    ("aeon-user", "aeon-pass"),
                )

    def test_load_aeon_keychain_credentials_returns_empty_on_timeout(self) -> None:
        with patch("aeon_login_config.shutil.which", return_value="/usr/bin/security"):
            with patch(
                "aeon_login_config.subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd=["security"], timeout=3),
            ):
                self.assertEqual(load_aeon_keychain_credentials(AEON_LOGIN_KEYCHAIN_SERVICE), ("", ""))

    def test_store_keychain_generic_password_interactively_uses_prompt_mode(self) -> None:
        with patch("aeon_login_config.shutil.which", return_value="/usr/bin/security"):
            with patch("aeon_login_config.subprocess.run") as run:
                store_keychain_generic_password_interactively(
                    service="svc",
                    account="acct",
                    label="label",
                )

        run.assert_called_once_with(
            [
                "security",
                "add-generic-password",
                "-U",
                "-a",
                "acct",
                "-s",
                "svc",
                "-l",
                "label",
                "-w",
            ],
            check=True,
        )

    def test_store_keychain_generic_password_interactively_raises_runtime_error_on_failure(self) -> None:
        with patch("aeon_login_config.shutil.which", return_value="/usr/bin/security"):
            with patch(
                "aeon_login_config.subprocess.run",
                side_effect=subprocess.CalledProcessError(1, ["security"]),
            ):
                with self.assertRaises(RuntimeError):
                    store_keychain_generic_password_interactively(
                        service="svc",
                        account="acct",
                        label="label",
                    )


if __name__ == "__main__":
    unittest.main()
