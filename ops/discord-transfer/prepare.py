"""Stage a credential-free Discord profile in a fresh, stopped POSIX checkout."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import stat


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "data"
FILES = {
    ROOT / ".env": HERE / "bot.env.example",
    DATA / "seika_runtime_state.json": HERE / "runtime-state.example.json",
}


def check_staging() -> None:
    info = DATA.lstat()
    if not (
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o700
    ):
        raise SystemExit("Expected a private staging data directory.")
    if set(DATA.iterdir()) != {DATA / "seika_runtime_state.json"}:
        raise SystemExit("Unexpected data. Do not replace existing state.")
    for path, template in FILES.items():
        info = path.lstat()
        if not (
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_nlink == 1
            and info.st_size == template.stat().st_size
            and path.read_bytes() == template.read_bytes()
        ):
            raise SystemExit(
                f"Expected an unchanged, private staging file: {path.name}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="verify blank staging files only"
    )
    args = parser.parse_args()
    if not (ROOT / "seika.py").is_file() or ROOT.stat().st_uid != os.getuid():
        raise SystemExit("Use your own fresh Seika checkout.")
    if not args.check:
        if any(os.path.lexists(path) for path in (ROOT / ".env", DATA)):
            raise SystemExit(
                "Existing .env or data. Use a fresh checkout. Nothing changed."
            )
        os.umask(0o077)
        DATA.mkdir(mode=0o700)
        for path, template in FILES.items():
            with path.open("xb") as dest:
                dest.write(template.read_bytes())
    check_staging()
    print(
        "Blank profile and pause state verified. No login, service installation or start."
    )


if __name__ == "__main__":
    try:
        main()
    except OSError as exc:
        raise SystemExit(
            f"Staging unavailable ({exc.__class__.__name__}). Check the checkout."
        ) from None
