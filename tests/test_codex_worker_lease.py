from __future__ import annotations

import asyncio
import logging
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from codex_job_queue import CodexJobQueue
from codex_worker_lease import monitor_codex_job_lease


class CodexWorkerLeaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_heartbeat_cancels_stale_worker_after_job_is_reclaimed(self) -> None:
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

            protected_task = asyncio.create_task(asyncio.Event().wait())
            lease_lost = asyncio.Event()
            monitor_task = asyncio.create_task(
                monitor_codex_job_lease(
                    queue=queue,
                    job=stale_claim,
                    worker_id="old-worker",
                    protected_task=protected_task,
                    lease_lost=lease_lost,
                    interval_seconds=0.01,
                    logger=logging.getLogger(__name__),
                )
            )

            await asyncio.wait_for(lease_lost.wait(), timeout=1)
            await asyncio.wait_for(monitor_task, timeout=1)
            with self.assertRaises(asyncio.CancelledError):
                await protected_task


if __name__ == "__main__":
    unittest.main()
