from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ops/oracle-always-free/log_summary.py"


class LogExportTests(unittest.TestCase):
    def test_export_only_counts_known_levels_and_never_echoes_raw_lines(self) -> None:
        sample = (
            "[01:23:45][seika] ERROR: hidden test payload\n"
            "  unstructured exception with more private details\n"
            "[01:23:46][seika] INFO: activity\n"
            "[01:23:50][seika] ERROR: one more\n"
        )
        result = subprocess.run(
            [sys.executable, str(SCRIPT)], input=sample,
            capture_output=True, text=True, check=True, timeout=5,
        )
        self.assertEqual(result.stdout, "DEBUG=0\nINFO=1\nWARNING=0\nERROR=2\nCRITICAL=0\n")
        self.assertFalse(result.stderr)

    def test_empty_or_unrecognized_stream_is_not_reported_healthy(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT)], input="unknown\n",
            capture_output=True, text=True, check=False, timeout=5,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No matching", result.stderr)
