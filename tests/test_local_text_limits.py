from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from local_text_limits import LocalTextFileTooLargeError, lock_holder_suffix, read_local_text


class LocalTextLimitsTests(unittest.TestCase):
    def test_read_local_text_rejects_oversized_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "local.txt"
            path.write_text("12345", encoding="utf-8")

            with self.assertRaises(LocalTextFileTooLargeError):
                read_local_text(path, max_bytes=4)

    def test_lock_holder_suffix_preserves_pid_holder(self) -> None:
        self.assertEqual(lock_holder_suffix(io.StringIO("pid=12345\n")), " (pid=12345)")

    def test_lock_holder_suffix_omits_non_pid_holder(self) -> None:
        suffix = lock_holder_suffix(io.StringIO("secret-token-value\nmore text"))
        self.assertEqual(suffix, " (holder omitted)")


if __name__ == "__main__":
    unittest.main()
