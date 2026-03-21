#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

try:
    import frida
except ModuleNotFoundError:
    root = Path(__file__).resolve().parents[1]
    fallback_site_packages = next((root / ".venv_re" / "lib").glob("python*/site-packages"), None)
    if fallback_site_packages is None:
        raise
    sys.path.insert(0, str(fallback_site_packages))
    import frida


DEFAULT_ROOT = Path("/Users/tamakuwa/project_diva_mac")
DEFAULT_AGENT = DEFAULT_ROOT / "tools/frida_diva_agent.js"
DEFAULT_LAUNCH_SCRIPT = DEFAULT_ROOT / "dist/Project DIVA Mega Mix Plus.app/Contents/MacOS/launch-diva"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Wait for DivaMegaMix.exe and attach a Frida agent")
    parser.add_argument("--process", default="DivaMegaMix.exe", help="Process name to wait for")
    parser.add_argument("--agent", type=Path, default=DEFAULT_AGENT, help="Frida JS agent path")
    parser.add_argument("--launch-script", type=Path, default=DEFAULT_LAUNCH_SCRIPT, help="launch-diva path")
    parser.add_argument("--launch", action="store_true", help="Invoke launch-diva before waiting")
    parser.add_argument("--spawn", nargs=argparse.REMAINDER, help="Spawn this command under Frida instead of attaching later")
    parser.add_argument("--cwd", help="Working directory for --spawn")
    parser.add_argument("--timeout", type=float, default=30.0, help="How long to wait for the process")
    parser.add_argument("--observe", type=float, default=15.0, help="How long to keep the session alive after attach")
    parser.add_argument("--out", type=Path, help="Write send() payloads as JSON Lines")
    parser.add_argument("--only-type", action="append", default=[], help="Only print/store these payload types")
    return parser


def find_process(device: frida.core.Device, name: str) -> frida.core.Process | None:
    for process in device.enumerate_processes():
        if process.name == name:
            return process
    return None


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.launch:
        subprocess.Popen([str(args.launch_script)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    device = frida.get_local_device()
    spawned_pid: int | None = None
    try:
        if args.spawn:
            spawned_pid = device.spawn(args.spawn, cwd=args.cwd)
            print(json.dumps({"event": "spawned", "pid": spawned_pid, "argv": args.spawn}, ensure_ascii=False))
            session = device.attach(spawned_pid)
        else:
            deadline = time.monotonic() + args.timeout
            process = None
            while time.monotonic() < deadline:
                process = find_process(device, args.process)
                if process is not None:
                    break
                time.sleep(0.25)

            if process is None:
                raise SystemExit(f"process not found within timeout: {args.process}")

            print(json.dumps({"event": "process-found", "pid": process.pid, "name": process.name}, ensure_ascii=False))
            session = device.attach(process.pid)
    except frida.PermissionDeniedError as error:
        payload = {
            "event": "attach-error",
            "errorType": "PermissionDeniedError",
            "message": str(error),
            "mode": "spawn" if args.spawn else "attach",
            "process": args.process if not args.spawn else None,
            "spawnArgv": args.spawn or None,
        }
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        return 1
    source = args.agent.read_text(encoding="utf-8")
    script = session.create_script(source)
    allowed_types = set(args.only_type)
    out_handle = None
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        out_handle = args.out.open("w", encoding="utf-8")

    def on_message(message, data):
        if message["type"] == "send":
            payload = message["payload"]
            payload_type = payload.get("type")
            if allowed_types and payload_type not in allowed_types:
                return
            line = json.dumps(payload, ensure_ascii=False)
            print(line)
            if out_handle is not None:
                out_handle.write(line + "\n")
                out_handle.flush()
        else:
            print(json.dumps(message, ensure_ascii=False), file=sys.stderr)

    script.on("message", on_message)
    script.load()
    if spawned_pid is not None:
        device.resume(spawned_pid)

    time.sleep(args.observe)

    script.unload()
    session.detach()
    if out_handle is not None:
        out_handle.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
