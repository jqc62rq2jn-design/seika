from __future__ import annotations

import asyncio
import logging
from typing import Any

from codex_job_queue import CodexJob, CodexJobQueue


class CodexJobLeaseLostError(RuntimeError):
    """Raised when a worker no longer owns the claimed Codex job."""


async def monitor_codex_job_lease(
    *,
    queue: CodexJobQueue,
    job: CodexJob,
    worker_id: str,
    protected_task: asyncio.Task[Any],
    lease_lost: asyncio.Event,
    interval_seconds: float,
    logger: logging.Logger,
) -> None:
    """Refresh a job lease and cancel its task as soon as ownership is lost."""

    interval = max(0.01, float(interval_seconds))
    while True:
        await asyncio.sleep(interval)
        try:
            owned = await asyncio.to_thread(
                queue.touch_running,
                job_id=job.job_id,
                worker_id=worker_id,
                lease_token=job.lease_token,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "[codex_worker] lease heartbeat failed; cancel job_id=%s",
                job.job_id,
            )
            owned = False

        if owned:
            continue

        lease_lost.set()
        logger.error(
            "[codex_worker] lease lost; cancel job_id=%s worker_id=%s",
            job.job_id,
            worker_id,
        )
        if not protected_task.done():
            protected_task.cancel()
        return
