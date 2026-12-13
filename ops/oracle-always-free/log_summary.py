"""Export only fixed severity counts. Ignore payloads, tracebacks and unknown formats."""
from __future__ import annotations

import re
import sys

LEVEL = re.compile(r"^\[\d{2}:\d{2}:\d{2}\]\[seika\] (DEBUG|INFO|WARNING|ERROR|CRITICAL):")


def main() -> None:
    counts = dict.fromkeys(("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"), 0)
    for line in sys.stdin:
        if match := LEVEL.match(line):
            counts[match[1]] += 1
    for level, count in counts.items():
        print(f"{level}={count}")
    if not sum(counts.values()):
        sys.exit("No matching Seika log entries; service state is unknown.")


if __name__ == "__main__":
    main()
