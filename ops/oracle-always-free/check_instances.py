"""Read-only Linux process and service checks. Never print command lines or environments."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path


def bot_pids() -> set[int]:
    output = subprocess.check_output(
        ["ps", "-ww", "-eo", "pid=,args="], text=True, errors="replace", timeout=10
    )
    result = set()
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 3 or not re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", Path(fields[1]).name):
            continue
        for i, arg in enumerate(fields[2:], 2):
            if arg == "-m":
                if fields[i + 1:i + 2] == ["seika"]:
                    result.add(int(fields[0]))
                break
            if arg == "-c" or not arg.startswith("-"):
                if Path(arg).name == "seika.py":
                    result.add(int(fields[0]))
                break
    return result


def check_inactive(scope: str, name: str, *, allow_enabled: bool = False) -> None:
    result = subprocess.run(
        ["systemctl", scope, "show", "-p", "LoadState,ActiveState,UnitFileState", name],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=False,
    )
    values = dict(pair.split("=", 1) for pair in result.stdout.splitlines() if "=" in pair)
    # Some managers return the unknown-unit status along with LoadState=not-found.
    if result.returncode in (0, 4) and values.get("LoadState") == "not-found":
        return
    result.check_returncode()
    state = values.get("UnitFileState", "")
    permitted = {"disabled", "masked", "masked-runtime", "static"}
    if allow_enabled:
        permitted.update({"enabled", "enabled-runtime"})
    if state not in permitted or values.get("ActiveState") != "inactive":
        raise RuntimeError(f"Check {scope} {name} with its owner; it is not safely inactive.")


def inspect(mode: str, pid: int | None) -> None:
    pids = bot_pids()
    if mode == "active":
        if not pid or pids != {pid}:
            raise RuntimeError(f"Expected only the service MainPID; found {len(pids)} bot processes.")
    elif pids:
        raise RuntimeError("A bot process already exists; leave it running and consult its owner.")
    if Path("/run/systemd/system").is_dir():
        for name in ("seika", "seika-active", "seika-standby"):
            check_inactive("--system", f"{name}.service")
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if mode != "foreground" or (runtime / "bus").exists():
        for name in ("seika-active", "seika-standby"):
            check_inactive("--user", f"{name}.service")
        if mode in {"foreground", "install"}:
            check_inactive("--user", "seika.service", allow_enabled=mode == "install")
    elif any((config / "systemd/user/default.target.wants").glob("seika*.service")):
        raise RuntimeError("User unit is enabled. Verify it with a working user manager first.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["foreground", "install", "unit", "active"])
    parser.add_argument("pid", type=int, nargs="?")
    args = parser.parse_args()
    try:
        inspect(args.mode, args.pid)
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, subprocess.SubprocessError, ValueError):
        sys.exit("Cannot verify service/process state; inspect the service manager and ps availability.")
