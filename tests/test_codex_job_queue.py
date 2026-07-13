from __future__ import annotations

import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
import sqlite3
from unittest.mock import patch

from codex_job_queue import CodexJobQueue


class CodexJobQueueTests(unittest.TestCase):
    def test_init_db_retries_connect_after_operational_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "jobs.sqlite3"
            real_connect = sqlite3.connect
            attempts = {"count": 0}

            def flaky_connect(path: str, timeout: float = 5.0):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    raise sqlite3.OperationalError("unable to open database file")
                return real_connect(path, timeout=timeout)

            with patch("codex_job_queue.sqlite3.connect", side_effect=flaky_connect):
                queue = CodexJobQueue(str(db_path))

            self.assertGreaterEqual(attempts["count"], 2)
            self.assertIsNone(queue.claim_next(worker_id="w1", stale_after_seconds=60))

    def test_relative_db_path_is_anchored_at_initial_cwd(self) -> None:
        original_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as tmpdir, tempfile.TemporaryDirectory() as other:
            os.chdir(tmpdir)
            try:
                queue = CodexJobQueue("data/jobs.sqlite3")
            finally:
                os.chdir(original_cwd)

            os.chdir(other)
            try:
                queue.enqueue(
                    source="mention",
                    user_id=1,
                    channel_id=100,
                    prompt="hello",
                    thread_key="channel:100",
                )
            finally:
                os.chdir(original_cwd)

            anchored_path = Path(tmpdir) / "data" / "jobs.sqlite3"
            self.assertTrue(anchored_path.exists())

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
            self.assertEqual(claimed.output_mode, "stream")

            self.assertTrue(
                queue.complete(
                    job_id=claimed.job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token,
                )
            )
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

    def test_enqueue_preserves_output_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CodexJobQueue(str(Path(tmpdir) / "jobs.sqlite3"))
            queue.enqueue(
                source="mention",
                user_id=1,
                channel_id=100,
                prompt="hello",
                thread_key="channel:100",
                output_mode="final-only",
            )

            claimed = queue.claim_next(worker_id="w1", stale_after_seconds=60)
            self.assertIsNotNone(claimed)
            assert claimed is not None
            self.assertEqual(claimed.output_mode, "final-only")

    def test_claim_next_reclaims_stale_running_job(self) -> None:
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
            with closing(sqlite3.connect(str(db_path))) as conn:
                with conn:
                    conn.execute(
                        "UPDATE codex_jobs SET updated_at = 0 WHERE job_id = ?",
                        (first.job_id,),
                    )

            reclaimed = queue.claim_next(worker_id="w2", stale_after_seconds=30)
            self.assertIsNotNone(reclaimed)
            assert reclaimed is not None
            self.assertEqual(reclaimed.job_id, first.job_id)
            self.assertEqual(reclaimed.attempts, 2)
            self.assertNotEqual(reclaimed.lease_token, first.lease_token)

    def test_stale_worker_cannot_mutate_job_after_reclaim(self) -> None:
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
            stale_claim = queue.claim_next(worker_id="old-worker", stale_after_seconds=60)
            self.assertIsNotNone(stale_claim)
            assert stale_claim is not None

            with closing(sqlite3.connect(str(db_path))) as conn:
                with conn:
                    conn.execute(
                        "UPDATE codex_jobs SET updated_at = 0 WHERE job_id = ?",
                        (stale_claim.job_id,),
                    )

            current_claim = queue.claim_next(worker_id="new-worker", stale_after_seconds=30)
            self.assertIsNotNone(current_claim)
            assert current_claim is not None
            self.assertNotEqual(current_claim.lease_token, stale_claim.lease_token)

            self.assertFalse(
                queue.touch_running(
                    job_id=stale_claim.job_id,
                    worker_id="old-worker",
                    lease_token=stale_claim.lease_token,
                )
            )
            self.assertFalse(
                queue.is_lease_owner(
                    job_id=stale_claim.job_id,
                    worker_id="old-worker",
                    lease_token=stale_claim.lease_token,
                )
            )
            self.assertFalse(
                queue.try_mark_final_report_sent(
                    job_id=stale_claim.job_id,
                    worker_id="old-worker",
                    lease_token=stale_claim.lease_token,
                )
            )
            self.assertFalse(
                queue.complete(
                    job_id=stale_claim.job_id,
                    worker_id="old-worker",
                    lease_token=stale_claim.lease_token,
                )
            )
            self.assertFalse(
                queue.requeue(
                    job_id=stale_claim.job_id,
                    worker_id="old-worker",
                    lease_token=stale_claim.lease_token,
                    error_text="stale worker failed",
                )
            )

            self.assertTrue(
                queue.touch_running(
                    job_id=current_claim.job_id,
                    worker_id="new-worker",
                    lease_token=current_claim.lease_token,
                )
            )
            self.assertTrue(
                queue.try_mark_final_report_sent(
                    job_id=current_claim.job_id,
                    worker_id="new-worker",
                    lease_token=current_claim.lease_token,
                )
            )
            self.assertTrue(
                queue.complete(
                    job_id=current_claim.job_id,
                    worker_id="new-worker",
                    lease_token=current_claim.lease_token,
                )
            )

    def test_try_mark_final_report_sent_is_idempotent(self) -> None:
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

            self.assertTrue(
                queue.try_mark_final_report_sent(
                    job_id=job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token,
                )
            )
            self.assertFalse(
                queue.try_mark_final_report_sent(
                    job_id=job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token,
                )
            )

    def test_init_db_adds_missing_final_report_sent_column(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "jobs.sqlite3"
            with closing(sqlite3.connect(str(db_path))) as conn:
                with conn:
                    conn.execute(
                        """
                        CREATE TABLE codex_jobs (
                            job_id TEXT PRIMARY KEY,
                            source TEXT NOT NULL,
                            user_id INTEGER NOT NULL,
                            channel_id INTEGER NOT NULL,
                            prompt TEXT NOT NULL,
                            thread_key TEXT NOT NULL,
                            status TEXT NOT NULL,
                            attempts INTEGER NOT NULL DEFAULT 0,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL,
                            worker_id TEXT,
                            last_error TEXT
                        )
                        """
                    )

            queue = CodexJobQueue(str(db_path))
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
            self.assertTrue(
                queue.try_mark_final_report_sent(
                    job_id=job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token,
                )
            )

            with closing(sqlite3.connect(str(db_path))) as conn:
                columns = {
                    str(row[1])
                    for row in conn.execute("PRAGMA table_info(codex_jobs)").fetchall()
                }
            self.assertIn("final_report_sent_at", columns)
            self.assertIn("lease_token", columns)

    def test_requeue_deletes_job_when_final_report_was_sent(self) -> None:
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

            self.assertTrue(
                queue.try_mark_final_report_sent(
                    job_id=job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token,
                )
            )
            self.assertTrue(queue.has_final_report_sent(job_id=job_id))

            self.assertTrue(
                queue.requeue(
                    job_id=job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token,
                    error_text="post-complete error",
                )
            )
            self.assertIsNone(queue.claim_next(worker_id="w2", stale_after_seconds=60))

    def test_requeue_keeps_job_when_final_report_send_failed_before_mark(self) -> None:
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

            self.assertTrue(
                queue.requeue(
                    job_id=job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token,
                    error_text="discord send failed",
                )
            )

            reclaimed = queue.claim_next(worker_id="w2", stale_after_seconds=60)
            self.assertIsNotNone(reclaimed)
            assert reclaimed is not None
            self.assertEqual(reclaimed.job_id, job_id)
            self.assertEqual(reclaimed.attempts, 2)

    def test_claim_next_cleans_stale_finalized_running_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "jobs.sqlite3"
            queue = CodexJobQueue(str(db_path))
            first_job_id = queue.enqueue(
                source="mention",
                user_id=1,
                channel_id=100,
                prompt="hello",
                thread_key="channel:100",
            )
            first_claim = queue.claim_next(worker_id="w1", stale_after_seconds=60)
            self.assertIsNotNone(first_claim)
            assert first_claim is not None
            self.assertEqual(first_claim.job_id, first_job_id)

            self.assertTrue(
                queue.try_mark_final_report_sent(
                    job_id=first_job_id,
                    worker_id="w1",
                    lease_token=first_claim.lease_token,
                )
            )
            with closing(sqlite3.connect(str(db_path))) as conn:
                with conn:
                    conn.execute(
                        "UPDATE codex_jobs SET updated_at = 0 WHERE job_id = ?",
                        (first_job_id,),
                    )

            self.assertIsNone(queue.claim_next(worker_id="w2", stale_after_seconds=30))

            second_result = queue.enqueue_or_get_active(
                source="mention",
                user_id=2,
                channel_id=100,
                prompt="next",
                thread_key="channel:100",
            )
            self.assertTrue(second_result.accepted)
            second_claim = queue.claim_next(worker_id="w2", stale_after_seconds=30)
            self.assertIsNotNone(second_claim)
            assert second_claim is not None
            self.assertEqual(second_claim.job_id, second_result.job_id)
            self.assertEqual(second_claim.attempts, 1)

    def test_purge_queued_by_thread_key_deletes_only_matching_queued_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CodexJobQueue(str(Path(tmpdir) / "jobs.sqlite3"))
            keep_id = queue.enqueue(
                source="mention",
                user_id=1,
                channel_id=100,
                prompt="keep",
                thread_key="channel:100",
            )
            purge_id = queue.enqueue(
                source="mention",
                user_id=2,
                channel_id=101,
                prompt="purge",
                thread_key="channel:101",
            )
            claimed = queue.claim_next(worker_id="w1", stale_after_seconds=60)
            self.assertIsNotNone(claimed)
            assert claimed is not None
            self.assertEqual(claimed.job_id, keep_id)

            # One job is running (claimed), one is still queued; purge must only remove queued rows.
            purged = queue.purge_queued_by_thread_key(thread_key="channel:101")
            self.assertEqual(purged, 1)

            # Ensure the purged job is gone; the running job should remain until completed.
            self.assertTrue(
                queue.complete(
                    job_id=claimed.job_id,
                    worker_id="w1",
                    lease_token=claimed.lease_token,
                )
            )
            self.assertIsNone(queue.claim_next(worker_id="w2", stale_after_seconds=60))
            self.assertNotEqual(keep_id, purge_id)

    def test_count_queued_by_thread_key_counts_only_matching_queued_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CodexJobQueue(str(Path(tmpdir) / "jobs.sqlite3"))
            first_id = queue.enqueue(
                source="mention",
                user_id=1,
                channel_id=100,
                prompt="first",
                thread_key="channel:100",
            )
            duplicate_result = queue.enqueue_or_get_active(
                source="mention",
                user_id=2,
                channel_id=101,
                prompt="second",
                thread_key="channel:100",
            )
            self.assertFalse(duplicate_result.accepted)
            self.assertEqual(duplicate_result.job_id, first_id)
            queue.enqueue(
                source="mention",
                user_id=3,
                channel_id=102,
                prompt="other",
                thread_key="channel:200",
            )

            claimed = queue.claim_next(worker_id="w1", stale_after_seconds=60)
            self.assertIsNotNone(claimed)
            assert claimed is not None
            self.assertEqual(claimed.job_id, first_id)

            self.assertEqual(queue.count_queued_by_thread_key(thread_key="channel:100"), 0)
            self.assertEqual(queue.count_queued_by_thread_key(thread_key="channel:200"), 1)
            self.assertEqual(queue.count_queued_by_thread_key(thread_key="channel:999"), 0)

    def test_enqueue_or_get_active_returns_running_job_for_same_thread(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CodexJobQueue(str(Path(tmpdir) / "jobs.sqlite3"))
            first = queue.enqueue_or_get_active(
                source="mention",
                user_id=1,
                channel_id=100,
                prompt="first",
                thread_key="channel:100",
            )
            self.assertTrue(first.accepted)
            claimed = queue.claim_next(worker_id="w1", stale_after_seconds=60)
            self.assertIsNotNone(claimed)
            assert claimed is not None

            duplicate = queue.enqueue_or_get_active(
                source="mention",
                user_id=2,
                channel_id=100,
                prompt="duplicate",
                thread_key="channel:100",
            )
            self.assertFalse(duplicate.accepted)
            self.assertEqual(duplicate.job_id, claimed.job_id)
            self.assertEqual(duplicate.status, "running")

    def test_purge_queued_job_ids_by_thread_key_returns_removed_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue = CodexJobQueue(str(Path(tmpdir) / "jobs.sqlite3"))
            queued_id = queue.enqueue(
                source="mention",
                user_id=1,
                channel_id=100,
                prompt="queued",
                thread_key="channel:100",
            )
            queue.enqueue(
                source="mention",
                user_id=2,
                channel_id=101,
                prompt="other",
                thread_key="channel:200",
            )

            purged_ids = queue.purge_queued_job_ids_by_thread_key(thread_key="channel:100")
            self.assertEqual(purged_ids, [queued_id])
            self.assertEqual(queue.count_queued_by_thread_key(thread_key="channel:100"), 0)

    def test_each_queue_operation_closes_sqlite_connection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "jobs.sqlite3"
            real_connect = sqlite3.connect
            close_calls = {"count": 0}

            class TrackingConnection(sqlite3.Connection):
                def close(self) -> None:
                    close_calls["count"] += 1
                    super().close()

            def tracking_connect(path: str, timeout: float = 5.0):
                return real_connect(path, timeout=timeout, factory=TrackingConnection)

            with patch("codex_job_queue.sqlite3.connect", side_effect=tracking_connect):
                queue = CodexJobQueue(str(db_path))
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
                self.assertTrue(
                    queue.complete(
                        job_id=job_id,
                        worker_id="w1",
                        lease_token=claimed.lease_token,
                    )
                )

            # init + enqueue + claim + complete で少なくとも4回 close される。
            self.assertGreaterEqual(close_calls["count"], 4)
