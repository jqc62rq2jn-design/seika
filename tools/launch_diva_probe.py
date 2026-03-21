#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


DEFAULT_ROOT = Path("/Users/tamakuwa/project_diva_mac")
DEFAULT_LAUNCH_SCRIPT = DEFAULT_ROOT / "dist/Project DIVA Mega Mix Plus.app/Contents/MacOS/launch-diva"
DEFAULT_WINE = DEFAULT_ROOT / "dist/Project DIVA Mega Mix Plus.app/Contents/Resources/CrossOverRuntime/CrossOver-Hosted Application/wine"
DEFAULT_BOTTLE = Path.home() / "Library/Application Support/Project DIVA Mega Mix Plus/Bottle"
DEFAULT_LAUNCHER_LOG = Path.home() / "Library/Logs/Project DIVA Mega Mix Plus/launcher.log"
DEFAULT_WINE_LOG = Path.home() / "Library/Logs/Project DIVA Mega Mix Plus/wine.log"
DEFAULT_STDOUT_LOG = DEFAULT_ROOT / "tmp_diva_launch.log"

IGNORED_TASKS = {
    "winewrapper.exe",
    "services.exe",
    "winedevice.exe",
    "plugplay.exe",
    "svchost.exe",
    "tasklist.exe",
    "conhost.exe",
}

WINE_LOG_PATTERNS = [
    "DivaMegaMix.exe",
    "steam_api64.dll",
    "steamservice.dll",
    "Failed to load module",
    "Steam Service Error",
    "LdrUnloadDll",
    "err:",
    "Unhandled",
    "exception",
]


@dataclass
class TaskObservation:
    timestamp: float
    image_name: str
    pid: int
    mem_usage: str


def parse_tasklist(output: str) -> list[TaskObservation]:
    rows: list[TaskObservation] = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("Image Name") or stripped.startswith("="):
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        image_name = parts[0]
        if image_name in IGNORED_TASKS:
            continue
        try:
            pid = int(parts[1])
        except ValueError:
            continue
        mem_usage = " ".join(parts[-2:])
        rows.append(TaskObservation(timestamp=0.0, image_name=image_name, pid=pid, mem_usage=mem_usage))
    return rows


def run_tasklist(wine: Path, bottle: Path) -> list[TaskObservation]:
    completed = subprocess.run(
        [str(wine), "--bottle", str(bottle), "--scope", "private", "tasklist"],
        check=False,
        capture_output=True,
        text=True,
    )
    return parse_tasklist(completed.stdout)


def tail_lines(path: Path, limit: int) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]


def filter_log_lines(lines: Iterable[str], patterns: list[str]) -> list[str]:
    lowered = [pattern.lower() for pattern in patterns]
    selected: list[str] = []
    for line in lines:
        if any(pattern in line.lower() for pattern in lowered):
            selected.append(line)
    return selected


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Launch Project DIVA under CrossOver and summarize task/log activity")
    parser.add_argument("--launch-script", type=Path, default=DEFAULT_LAUNCH_SCRIPT, help="launch-diva path")
    parser.add_argument("--wine", type=Path, default=DEFAULT_WINE, help="Bundled wine path")
    parser.add_argument("--bottle", type=Path, default=DEFAULT_BOTTLE, help="Bottle path")
    parser.add_argument("--launcher-log", type=Path, default=DEFAULT_LAUNCHER_LOG, help="launcher log path")
    parser.add_argument("--wine-log", type=Path, default=DEFAULT_WINE_LOG, help="wine log path")
    parser.add_argument("--stdout-log", type=Path, default=DEFAULT_STDOUT_LOG, help="stdout/stderr capture path")
    parser.add_argument("--duration", type=float, default=25.0, help="Observation window in seconds")
    parser.add_argument("--interval", type=float, default=0.5, help="Polling interval in seconds")
    parser.add_argument("--no-launch", action="store_true", help="Observe only; do not invoke launch-diva")
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    start_stdout_size = args.stdout_log.stat().st_size if args.stdout_log.exists() else 0
    process: subprocess.Popen[str] | None = None

    if not args.no_launch:
        args.stdout_log.parent.mkdir(parents=True, exist_ok=True)
        handle = args.stdout_log.open("ab")
        process = subprocess.Popen([str(args.launch_script)], stdout=handle, stderr=subprocess.STDOUT)
        handle.close()

    start_time = time.monotonic()
    seen: dict[str, TaskObservation] = {}
    samples: list[TaskObservation] = []

    while time.monotonic() - start_time < args.duration:
        now = time.monotonic() - start_time
        for row in run_tasklist(args.wine, args.bottle):
            row.timestamp = round(now, 3)
            key = f"{row.image_name}:{row.pid}"
            if key not in seen:
                seen[key] = row
            samples.append(row)
        time.sleep(args.interval)

    launcher_lines = tail_lines(args.launcher_log, 80)
    wine_lines = tail_lines(args.wine_log, 4000)
    filtered_wine_lines = filter_log_lines(wine_lines, WINE_LOG_PATTERNS)[-120:]

    stdout_tail = []
    if args.stdout_log.exists():
        with args.stdout_log.open("rb") as handle:
            handle.seek(start_stdout_size)
            stdout_tail = handle.read().decode("utf-8", errors="replace").splitlines()[-80:]

    summary = {
        "launchScript": str(args.launch_script),
        "duration": args.duration,
        "interval": args.interval,
        "launched": not args.no_launch,
        "launcherProcessRunning": process.poll() is None if process else None,
        "observedTasks": [asdict(item) for item in sorted(seen.values(), key=lambda item: (item.timestamp, item.image_name, item.pid))],
        "taskCounts": defaultdict(int),
        "taskStats": {},
        "launcherLogTail": launcher_lines,
        "wineLogMatches": filtered_wine_lines,
        "stdoutTail": stdout_tail,
    }
    task_stats: dict[str, dict[str, object]] = {}
    for item in samples:
        summary["taskCounts"][item.image_name] += 1
        stats = task_stats.setdefault(
            item.image_name,
            {
                "firstSeen": item.timestamp,
                "lastSeen": item.timestamp,
                "samples": 0,
                "pids": set(),
            },
        )
        stats["firstSeen"] = min(stats["firstSeen"], item.timestamp)
        stats["lastSeen"] = max(stats["lastSeen"], item.timestamp)
        stats["samples"] += 1
        stats["pids"].add(item.pid)
    summary["taskCounts"] = dict(sorted(summary["taskCounts"].items()))
    summary["taskStats"] = {
        image_name: {
            "firstSeen": round(stats["firstSeen"], 3),
            "lastSeen": round(stats["lastSeen"], 3),
            "samples": stats["samples"],
            "pids": sorted(stats["pids"]),
        }
        for image_name, stats in sorted(task_stats.items())
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(f"launch_script: {args.launch_script}")
    print(f"launched: {not args.no_launch}")
    print(f"launcher_process_running: {summary['launcherProcessRunning']}")
    print("observed_tasks:")
    if summary["observedTasks"]:
        for item in summary["observedTasks"]:
            print(
                f"  t={item['timestamp']:.3f}s  {item['image_name']}  pid={item['pid']}  mem={item['mem_usage']}"
            )
    else:
        print("  none")

    print("task_counts:")
    if summary["taskCounts"]:
        for image_name, count in summary["taskCounts"].items():
            print(f"  {image_name}: {count}")
    else:
        print("  none")

    print("task_stats:")
    if summary["taskStats"]:
        for image_name, stats in summary["taskStats"].items():
            print(
                f"  {image_name}: first={stats['firstSeen']:.3f}s last={stats['lastSeen']:.3f}s "
                f"samples={stats['samples']} pids={stats['pids']}"
            )
    else:
        print("  none")

    print("launcher_log_tail:")
    for line in summary["launcherLogTail"][-20:]:
        print(f"  {line}")

    print("wine_log_matches:")
    for line in summary["wineLogMatches"][-40:]:
        print(f"  {line}")

    if summary["stdoutTail"]:
        print("stdout_tail:")
        for line in summary["stdoutTail"][-20:]:
            print(f"  {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
