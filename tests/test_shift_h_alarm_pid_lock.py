from __future__ import annotations

import multiprocessing
import os
import signal
import tempfile
import unittest
from pathlib import Path
from queue import Empty
from unittest.mock import patch

from shift_h_alarm import (
    ShiftHAlarmError,
    _acquire_alarm_pid_lease,
    _read_alarm_pid_record,
    stop_alarm_process,
)


def _lease_worker(pid_path_raw, start_event, release_event, result_queue) -> None:
    start_event.wait(10)
    try:
        lease = _acquire_alarm_pid_lease(Path(pid_path_raw))
    except ShiftHAlarmError as exc:
        result_queue.put(("blocked", os.getpid(), str(exc)))
        return
    result_queue.put(("acquired", os.getpid(), lease.record.owner_token))
    try:
        release_event.wait(10)
    finally:
        lease.release()


def _replace_pid_record_worker(pid_path_raw, replacement_token, result_queue) -> None:
    Path(pid_path_raw).write_text(
        f"pid={os.getpid()} token={replacement_token}\n",
        encoding="utf-8",
    )
    result_queue.put(os.getpid())


class ShiftHAlarmPidLockTests(unittest.TestCase):
    def _context(self):
        return multiprocessing.get_context("spawn")

    def _finish_processes(self, processes, release_event) -> None:
        release_event.set()
        for process in processes:
            process.join(timeout=10)
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
            self.assertFalse(process.is_alive())
            self.assertEqual(process.exitcode, 0)

    def _get_result(self, result_queue):
        try:
            return result_queue.get(timeout=10)
        except Empty as exc:
            self.fail(f"lock worker did not return a result: {exc}")

    def test_simultaneous_processes_allow_exactly_one_owner(self) -> None:
        context = self._context()
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            start_event = context.Event()
            release_event = context.Event()
            result_queue = context.Queue()
            processes = [
                context.Process(
                    target=_lease_worker,
                    args=(str(pid_path), start_event, release_event, result_queue),
                )
                for _ in range(2)
            ]
            for process in processes:
                process.start()
            start_event.set()
            try:
                results = [self._get_result(result_queue) for _ in processes]
                self.assertEqual(
                    sorted(result[0] for result in results),
                    ["acquired", "blocked"],
                )
                acquired = next(result for result in results if result[0] == "acquired")
                record = _read_alarm_pid_record(pid_path)
                self.assertIsNotNone(record)
                assert record is not None
                self.assertEqual(record.pid, acquired[1])
                self.assertEqual(record.owner_token, acquired[2])
            finally:
                self._finish_processes(processes, release_event)

    def test_stale_record_is_atomically_taken_over(self) -> None:
        context = self._context()
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            stale_token = "a" * 32
            pid_path.write_text(
                f"pid=999999 token={stale_token}\n",
                encoding="utf-8",
            )
            start_event = context.Event()
            release_event = context.Event()
            result_queue = context.Queue()
            process = context.Process(
                target=_lease_worker,
                args=(str(pid_path), start_event, release_event, result_queue),
            )
            process.start()
            start_event.set()
            try:
                result = self._get_result(result_queue)
                self.assertEqual(result[0], "acquired")
                record = _read_alarm_pid_record(pid_path)
                self.assertIsNotNone(record)
                assert record is not None
                self.assertEqual(record.pid, process.pid)
                self.assertEqual(record.owner_token, result[2])
                self.assertNotEqual(record.owner_token, stale_token)
            finally:
                self._finish_processes([process], release_event)
            self.assertFalse(pid_path.exists())

    def test_cleanup_does_not_remove_replaced_owner_token(self) -> None:
        context = self._context()
        replacement_token = "b" * 32
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            lease = _acquire_alarm_pid_lease(pid_path)
            result_queue = context.Queue()
            process = context.Process(
                target=_replace_pid_record_worker,
                args=(str(pid_path), replacement_token, result_queue),
            )
            process.start()
            replacement_pid = self._get_result(result_queue)
            process.join(timeout=10)
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
            self.assertEqual(process.exitcode, 0)

            lease.release()

            record = _read_alarm_pid_record(pid_path)
            self.assertIsNotNone(record)
            assert record is not None
            self.assertEqual(record.pid, replacement_pid)
            self.assertEqual(record.owner_token, replacement_token)

    def test_stale_token_record_never_signals_reused_pid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            pid_path.write_text(
                f"pid={os.getpid()} token={'c' * 32}\n",
                encoding="utf-8",
            )

            with (
                patch("shift_h_alarm._is_alarm_process", return_value=True),
                patch("shift_h_alarm.os.kill") as kill_mock,
            ):
                stopped = stop_alarm_process(pid_path)

            self.assertFalse(stopped)
            kill_mock.assert_not_called()
            self.assertFalse(pid_path.exists())

    def test_acquire_rejects_running_legacy_owner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            pid_path.write_text("12345", encoding="utf-8")

            with patch("shift_h_alarm._is_alarm_process", return_value=True):
                with self.assertRaisesRegex(ShiftHAlarmError, "pid=12345"):
                    _acquire_alarm_pid_lease(pid_path)

            self.assertEqual(pid_path.read_text(encoding="utf-8"), "12345")

    def test_stop_signals_process_that_holds_matching_token_lock(self) -> None:
        context = self._context()
        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_path = Path(tmp_dir) / "alarm.pid"
            start_event = context.Event()
            release_event = context.Event()
            result_queue = context.Queue()
            process = context.Process(
                target=_lease_worker,
                args=(str(pid_path), start_event, release_event, result_queue),
            )
            process.start()
            start_event.set()
            try:
                result = self._get_result(result_queue)
                self.assertEqual(result[0], "acquired")
                with (
                    patch("shift_h_alarm._is_alarm_process", return_value=True),
                    patch("shift_h_alarm.os.kill") as kill_mock,
                ):
                    stopped = stop_alarm_process(pid_path)
                self.assertTrue(stopped)
                kill_mock.assert_called_once_with(process.pid, signal.SIGTERM)
            finally:
                self._finish_processes([process], release_event)


if __name__ == "__main__":
    unittest.main()
