from __future__ import annotations

import shutil
import subprocess

from external_command_limits import KEYCHAIN_READ_TIMEOUT_SECONDS

AEON_LOGIN_KEYCHAIN_SERVICE = "seika-aeon-login"
AEON_LOGIN_ID_ACCOUNT = "login_id"
AEON_LOGIN_PASSWORD_ACCOUNT = "login_password"


def _clean_secret(raw: str | None) -> str:
    if raw is None:
        return ""
    return raw.strip().strip("'").strip('"')


def read_keychain_generic_password(*, service: str, account: str) -> str:
    if not shutil.which("security"):
        return ""
    try:
        completed = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-s",
                service,
                "-a",
                account,
                "-w",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=KEYCHAIN_READ_TIMEOUT_SECONDS,
        )
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
        return ""
    return _clean_secret(completed.stdout)


def load_aeon_keychain_credentials(
    service: str = AEON_LOGIN_KEYCHAIN_SERVICE,
) -> tuple[str, str]:
    return (
        read_keychain_generic_password(service=service, account=AEON_LOGIN_ID_ACCOUNT),
        read_keychain_generic_password(service=service, account=AEON_LOGIN_PASSWORD_ACCOUNT),
    )


def store_keychain_generic_password_interactively(
    *,
    service: str,
    account: str,
    label: str,
) -> None:
    if not shutil.which("security"):
        raise RuntimeError("`security` コマンドが見つかりません。")
    try:
        subprocess.run(
            [
                "security",
                "add-generic-password",
                "-U",
                "-a",
                account,
                "-s",
                service,
                "-l",
                label,
                "-w",
            ],
            check=True,
        )
    except (subprocess.CalledProcessError, OSError) as exc:
        raise RuntimeError(f"Keychain への保存に失敗しました: service={service} account={account}") from exc
