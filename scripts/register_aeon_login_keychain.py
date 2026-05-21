#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aeon_login_config import (
    AEON_LOGIN_ID_ACCOUNT,
    AEON_LOGIN_KEYCHAIN_SERVICE,
    AEON_LOGIN_PASSWORD_ACCOUNT,
    load_aeon_keychain_credentials,
    store_keychain_generic_password_interactively,
)


def _print_step(message: str) -> None:
    print()
    print(message)


def main() -> int:
    print("イオンネットスーパーの資格情報を macOS Keychain に保存します。")
    print("このスクリプト自体は資格情報を表示・保存しません。保存は `security` の対話プロンプトで行います。")

    _print_step(
        "1/2: 次の Keychain プロンプトには、イオンのログインIDを入力してください。"
    )
    store_keychain_generic_password_interactively(
        service=AEON_LOGIN_KEYCHAIN_SERVICE,
        account=AEON_LOGIN_ID_ACCOUNT,
        label="seika aeon login id",
    )

    _print_step(
        "2/2: 次の Keychain プロンプトには、イオンのログインパスワードを入力してください。"
    )
    store_keychain_generic_password_interactively(
        service=AEON_LOGIN_KEYCHAIN_SERVICE,
        account=AEON_LOGIN_PASSWORD_ACCOUNT,
        label="seika aeon login password",
    )

    login_id, login_password = load_aeon_keychain_credentials()
    print()
    print("登録結果:")
    print(f"- service: {AEON_LOGIN_KEYCHAIN_SERVICE}")
    print(f"- {AEON_LOGIN_ID_ACCOUNT}: {'stored' if bool(login_id) else 'missing'}")
    print(f"- {AEON_LOGIN_PASSWORD_ACCOUNT}: {'stored' if bool(login_password) else 'missing'}")
    print("値そのものは表示していません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
