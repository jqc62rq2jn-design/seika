#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def safe_json_loads(line: str) -> dict | None:
    try:
        return json.loads(line)
    except Exception:
        return None


def short(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "..."


def summarize_event(payload: dict) -> str | None:
    event_type = payload.get("type")
    if event_type == "item.started":
        item = payload.get("item", {})
        kind = item.get("type")
        if kind == "command_execution":
            return f"command started: {short(str(item.get('command', '')))}"
        return f"item started: {kind or 'unknown'}"
    if event_type == "item.completed":
        item = payload.get("item", {})
        kind = item.get("type")
        if kind == "command_execution":
            exit_code = item.get("exit_code")
            return f"command completed (exit {exit_code}): {short(str(item.get('command', '')))}"
        if kind == "agent_message":
            return f"agent note: {short(str(item.get('text', '')))}"
        return f"item completed: {kind or 'unknown'}"
    if event_type == "turn.started":
        return "turn started"
    if event_type == "turn.completed":
        usage = payload.get("turn", {}).get("usage", {})
        return f"turn completed: input={usage.get('input_tokens', '?')} output={usage.get('output_tokens', '?')}"
    if event_type == "thread.started":
        return "thread started"
    if event_type == "thread.completed":
        return "thread completed"
    if event_type == "error":
        return f"error: {short(str(payload.get('message', '')))}"
    return None


def process_snapshot() -> list[str]:
    cmd = (
        "pgrep -fal 'codex_nonstop_supervisor_loop|codex exec.*project_diva_mac|"
        "caffeinate .*project_diva_mac|codex_diva_supervisor' || true"
    )
    completed = subprocess.run(
        ["/bin/zsh", "-lc", cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor codex exec for 3 hours and write commentary locally.")
    parser.add_argument("--root", type=Path, default=Path("/Users/tamakuwa/project_diva_mac"))
    parser.add_argument("--duration-seconds", type=int, default=3 * 60 * 60)
    parser.add_argument("--interval-seconds", type=int, default=15)
    args = parser.parse_args()

    nonstop_dir = args.root / "native_dist" / "nonstop_exec"
    events_path = nonstop_dir / "current_events.jsonl"
    progress_path = nonstop_dir / "current_progress.md"
    status_path = nonstop_dir / "current_status.txt"
    runs_dir = nonstop_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    commentary_path = runs_dir / f"monitor_commentary_{stamp}.md"
    jsonl_path = runs_dir / f"monitor_commentary_{stamp}.jsonl"
    pointer_path = nonstop_dir / "current_monitor.txt"
    pid_path = nonstop_dir / "current_monitor.pid"

    pointer_path.write_text(str(commentary_path) + "\n", encoding="utf-8")
    pid_path.write_text(str(os.getpid()) + "\n", encoding="utf-8")

    commentary_path.write_text(
        "# Codex Exec 3h Monitor\n\n"
        f"- started_at_utc: {utc_now()}\n"
        f"- duration_seconds: {args.duration_seconds}\n"
        f"- interval_seconds: {args.interval_seconds}\n\n",
        encoding="utf-8",
    )

    last_event_line_count = 0
    last_progress = ""
    start = time.time()

    while time.time() - start < args.duration_seconds:
        now = utc_now()
        process_lines = process_snapshot()
        progress = read_text(progress_path).strip()
        status = read_text(status_path).strip()
        event_lines = read_text(events_path).splitlines()
        new_events = event_lines[last_event_line_count:]
        last_event_line_count = len(event_lines)

        summaries: list[str] = []
        for line in new_events[-20:]:
            payload = safe_json_loads(line)
            if payload is None:
                continue
            summary = summarize_event(payload)
            if summary:
                summaries.append(summary)

        progress_changed = progress != last_progress
        if progress_changed:
            last_progress = progress

        record = {
            "timestamp_utc": now,
            "processes": process_lines,
            "progress_changed": progress_changed,
            "progress_headline": progress.splitlines()[0] if progress else "",
            "status_headline": status.splitlines()[0] if status else "",
            "event_summaries": summaries,
        }
        with jsonl_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

        if progress_changed or summaries:
            with commentary_path.open("a", encoding="utf-8") as handle:
                handle.write(f"## {now}\n")
                if process_lines:
                    handle.write("- processes:\n")
                    for line in process_lines:
                        handle.write(f"  - {line}\n")
                else:
                    handle.write("- processes: none\n")
                if progress:
                    handle.write("- progress:\n")
                    for line in progress.splitlines()[:4]:
                        handle.write(f"  - {line}\n")
                if status:
                    handle.write("- status:\n")
                    for line in status.splitlines()[:3]:
                        handle.write(f"  - {line}\n")
                if summaries:
                    handle.write("- commentary:\n")
                    for summary in summaries:
                        handle.write(f"  - {summary}\n")
                handle.write("\n")

        time.sleep(args.interval_seconds)

    with commentary_path.open("a", encoding="utf-8") as handle:
        handle.write(f"## {utc_now()}\n")
        handle.write("- monitor finished: duration reached\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
