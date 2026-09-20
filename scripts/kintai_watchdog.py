"""Local, rate-limited attendance failure notification; never submits attendance."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time


def needs_attention(payload: dict, now: float) -> bool:
    try:
        updated = datetime.fromisoformat(payload['updated_at']).timestamp()
    except (KeyError, TypeError, ValueError):
        return True
    return now - updated > 720 or payload.get('status') in {'attention', 'stopped'}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    directory = args.root / 'data/kintai_daemon'
    try:
        payload = json.loads((directory / 'health.json').read_text())
    except (OSError, ValueError):
        payload = {}
    now = time.time()
    if not needs_attention(payload, now):
        return 0
    directory.mkdir(parents=True, exist_ok=True)
    alert = directory / 'attention.json'
    try:
        previous = json.loads(alert.read_text())
        if now - float(previous['notified_at']) < 3600:
            return 0
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # Fixed text only: credentials and website diagnostics never enter a notification.
    result = subprocess.run([
        '/usr/bin/osascript', '-e',
        'display notification "勤怠の自動実行に確認が必要です。kintai_daemon --status とログを確認してください。" '
        'with title "勤怠ジョブ：要確認" sound name "Glass"',
    ], capture_output=True, timeout=15)
    alert.write_text(json.dumps({'notified_at': now, 'notification_exit': result.returncode,
                                'at': datetime.now(timezone.utc).isoformat()}))
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())
