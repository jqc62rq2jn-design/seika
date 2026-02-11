from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import sqlite3

from codex_job_queue import CodexJobQueue


class CodexJobQueueTests(unittest.TestCase):
    def test_enqueue_and_claim_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CodexJobQueue(str(Path(tmpdir) / "jobs.sqlite3"))
            job_id = queue.enqueue(
                source="mention",
                user_id=1,
                channel_id=100,
                prompt="hello",
                thread_key="channel:100",
            )
            claimed = queue.claim_next(worker_id="w1", stale_after_seconds=60)
            self.assertIsNotNone(claimed)
            assert claimed is not None
            self.assertEqual(claimed.job_id, job_id)
            self.assertEqual(claimed.attempts, 1)

            queue.complete(job_id=claimed.job_id, worker_id="w1")
            self.assertIsNone(queue.claim_next(worker_id="w1", stale_after_seconds=60))

    def test_claim_skips_same_thread_while_running(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CodexJobQueue(str(Path(tmpdir) / "jobs.sqlite3"))
            queue.enqueue(
                source="mention",
                user_id=1,
                channel_id=100,
                prompt="hello1",
                thread_key="channel:100",
            )
            queue.enqueue(
                source="mention",
                user_id=2,
                channel_id=100,
                prompt="hello2",
                thread_key="channel:100",
            )
            queue.enqueue(
                source="mention",
                user_id=3,
                channel_id=101,
                prompt="hello3",
                thread_key="channel:101",
            )

            first = queue.claim_next(worker_id="w1", stale_after_seconds=60)
            self.assertIsNotNone(first)
            second = queue.claim_next(worker_id="w2", stale_after_seconds=60)
            self.assertIsNotNone(second)
            assert first is not None and second is not None
            self.assertNotEqual(first.thread_key, second.thread_key)

    def test_reclaim_stale_running_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "jobs.sqlite3"
            queue = CodexJobQueue(str(db_path))
            queue.enqueue(
                source="dm_codex",
                user_id=10,
                channel_id=200,
                prompt="recover",
                thread_key="user:10",
            )
            first = queue.claim_next(worker_id="w1", stale_after_seconds=60)
            self.assertIsNotNone(first)
            assert first is not None

            # Make the running lease stale by forcing updated_at into the past.
            with sqlite3.connect(str(db_path)) as conn:
                conn.execute(
                    "UPDATE codex_jobs SET updated_at = 0 WHERE job_id = ?",
                    (first.job_id,),
                )

            reclaimed = queue.claim_next(worker_id="w2", stale_after_seconds=30)
            self.assertIsNotNone(reclaimed)
            assert reclaimed is not None
            self.assertEqual(reclaimed.job_id, first.job_id)
            self.assertEqual(reclaimed.attempts, 2)
