from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


@dataclass(frozen=True)
class CodexJob:
    job_id: str
    source: str
    user_id: int
    channel_id: int
    prompt: str
    thread_key: str
    output_mode: str
    attempts: int
    lease_token: str


@dataclass(frozen=True)
class CodexJobEnqueueResult:
    accepted: bool
    job_id: str
    status: str


class CodexJobQueue:
    def __init__(self, db_path: str) -> None:
        raw_path = Path(db_path).expanduser()
        if raw_path.is_absolute():
            self._path = raw_path
        else:
            # Resolve once at initialization so runtime chdir does not break DB access.
            self._path = (Path.cwd() / raw_path).resolve()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        max_attempts = 3
        last_error: sqlite3.OperationalError | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                conn = sqlite3.connect(str(self._path), timeout=5.0)
                conn.row_factory = sqlite3.Row
                return conn
            except sqlite3.OperationalError as exc:
                last_error = exc
                # 親ディレクトリ再作成直後や一時的なFD逼迫でopenに失敗することがあるため再試行する。
                self._path.parent.mkdir(parents=True, exist_ok=True)
                if attempt < max_attempts:
                    time.sleep(0.05 * attempt)
                    continue
                break
        if last_error is not None:
            raise last_error
        raise sqlite3.OperationalError("failed to open codex job queue database")

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            if conn.in_transaction:
                conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS codex_jobs (
                    job_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL,
                    prompt TEXT NOT NULL,
                    thread_key TEXT NOT NULL,
                    output_mode TEXT NOT NULL DEFAULT 'stream',
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    final_report_sent_at REAL,
                    worker_id TEXT,
                    lease_token TEXT,
                    last_error TEXT
                )
                """
            )
            columns = {
                str(row["name"])
                for row in conn.execute("PRAGMA table_info(codex_jobs)").fetchall()
            }
            if "final_report_sent_at" not in columns:
                conn.execute("ALTER TABLE codex_jobs ADD COLUMN final_report_sent_at REAL")
            if "output_mode" not in columns:
                conn.execute(
                    "ALTER TABLE codex_jobs ADD COLUMN output_mode TEXT NOT NULL DEFAULT 'stream'"
                )
            if "lease_token" not in columns:
                conn.execute("ALTER TABLE codex_jobs ADD COLUMN lease_token TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_codex_jobs_status_created "
                "ON codex_jobs(status, created_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_codex_jobs_thread_status "
                "ON codex_jobs(thread_key, status)"
            )

    def enqueue(
        self,
        *,
        source: str,
        user_id: int,
        channel_id: int,
        prompt: str,
        thread_key: str,
        output_mode: str = "stream",
    ) -> str:
        result = self.enqueue_or_get_active(
            source=source,
            user_id=user_id,
            channel_id=channel_id,
            prompt=prompt,
            thread_key=thread_key,
            output_mode=output_mode,
        )
        return result.job_id

    def enqueue_or_get_active(
        self,
        *,
        source: str,
        user_id: int,
        channel_id: int,
        prompt: str,
        thread_key: str,
        output_mode: str = "stream",
    ) -> CodexJobEnqueueResult:
        now = time.time()
        job_id = uuid.uuid4().hex[:12]
        with self._connection() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    """
                    SELECT job_id, status
                    FROM codex_jobs
                    WHERE thread_key = ?
                      AND status IN ('queued', 'running')
                    ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END, created_at ASC
                    LIMIT 1
                    """,
                    (thread_key,),
                ).fetchone()
                if existing is not None:
                    conn.execute("COMMIT")
                    return CodexJobEnqueueResult(
                        accepted=False,
                        job_id=str(existing["job_id"]),
                        status=str(existing["status"]),
                    )

                conn.execute(
                    """
                    INSERT INTO codex_jobs (
                        job_id, source, user_id, channel_id, prompt, thread_key,
                        output_mode, status, attempts, created_at, updated_at,
                        final_report_sent_at, worker_id, lease_token, last_error
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?, NULL, NULL, NULL, NULL)
                    """,
                    (
                        job_id,
                        source,
                        user_id,
                        channel_id,
                        prompt,
                        thread_key,
                        output_mode,
                        now,
                        now,
                    ),
                )
                conn.execute("COMMIT")
                return CodexJobEnqueueResult(
                    accepted=True,
                    job_id=job_id,
                    status="queued",
                )
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def claim_next(self, *, worker_id: str, stale_after_seconds: int) -> CodexJob | None:
        now = time.time()
        stale_before = now - max(1, stale_after_seconds)
        with self._connection() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Final report送信済みジョブは再実行不要なのでキューから除去する。
                conn.execute(
                    """
                    DELETE FROM codex_jobs
                    WHERE status = 'queued'
                      AND final_report_sent_at IS NOT NULL
                    """
                )
                # keepaliveが途絶えて stale になった running ジョブは回収して再キューイングする。
                conn.execute(
                    """
                    UPDATE codex_jobs
                    SET status = 'queued',
                        updated_at = ?,
                        worker_id = NULL,
                        lease_token = NULL,
                        last_error = ?
                    WHERE status = 'running'
                      AND final_report_sent_at IS NULL
                      AND updated_at < ?
                    """,
                    (now, "stale running lease recovered", stale_before),
                )
                conn.execute(
                    """
                    DELETE FROM codex_jobs
                    WHERE status = 'running'
                      AND final_report_sent_at IS NOT NULL
                      AND updated_at < ?
                    """,
                    (stale_before,),
                )
                row = conn.execute(
                    """
                    SELECT *
                    FROM codex_jobs j
                    WHERE j.status = 'queued'
                      AND NOT EXISTS (
                        SELECT 1
                        FROM codex_jobs r
                        WHERE r.status = 'running'
                          AND r.thread_key = j.thread_key
                      )
                    ORDER BY j.created_at ASC
                    LIMIT 1
                    """
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return None

                attempts = int(row["attempts"]) + 1
                lease_token = uuid.uuid4().hex
                claimed = conn.execute(
                    """
                    UPDATE codex_jobs
                    SET status = 'running',
                        attempts = ?,
                        updated_at = ?,
                        worker_id = ?,
                        lease_token = ?,
                        last_error = NULL
                    WHERE job_id = ?
                      AND status = 'queued'
                      AND worker_id IS NULL
                    """,
                    (attempts, now, worker_id, lease_token, row["job_id"]),
                ).rowcount
                if claimed != 1:
                    raise RuntimeError("codex job claim lost before update")
                conn.execute("COMMIT")
                return CodexJob(
                    job_id=str(row["job_id"]),
                    source=str(row["source"]),
                    user_id=int(row["user_id"]),
                    channel_id=int(row["channel_id"]),
                    prompt=str(row["prompt"]),
                    thread_key=str(row["thread_key"]),
                    output_mode=str(row["output_mode"] or "stream"),
                    attempts=attempts,
                    lease_token=lease_token,
                )
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def touch_running(self, *, job_id: str, worker_id: str, lease_token: str) -> bool:
        with self._connection() as conn:
            updated = conn.execute(
                """
                UPDATE codex_jobs
                SET updated_at = ?
                WHERE job_id = ?
                  AND status = 'running'
                  AND worker_id = ?
                  AND lease_token = ?
                """,
                (time.time(), job_id, worker_id, lease_token),
            ).rowcount
        return updated == 1

    def is_lease_owner(self, *, job_id: str, worker_id: str, lease_token: str) -> bool:
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM codex_jobs
                WHERE job_id = ?
                  AND status = 'running'
                  AND worker_id = ?
                  AND lease_token = ?
                """,
                (job_id, worker_id, lease_token),
            ).fetchone()
        return row is not None

    def complete(self, *, job_id: str, worker_id: str, lease_token: str) -> bool:
        with self._connection() as conn:
            deleted = conn.execute(
                """
                DELETE FROM codex_jobs
                WHERE job_id = ?
                  AND worker_id = ?
                  AND lease_token = ?
                """,
                (job_id, worker_id, lease_token),
            ).rowcount
        return deleted == 1

    def requeue(
        self,
        *,
        job_id: str,
        worker_id: str,
        lease_token: str,
        error_text: str,
    ) -> bool:
        with self._connection() as conn:
            deleted = conn.execute(
                """
                DELETE FROM codex_jobs
                WHERE job_id = ?
                  AND worker_id = ?
                  AND lease_token = ?
                  AND final_report_sent_at IS NOT NULL
                """,
                (job_id, worker_id, lease_token),
            ).rowcount
            if deleted:
                return True
            updated = conn.execute(
                """
                UPDATE codex_jobs
                SET status = 'queued',
                    updated_at = ?,
                    worker_id = NULL,
                    lease_token = NULL,
                    last_error = ?
                WHERE job_id = ?
                  AND worker_id = ?
                  AND lease_token = ?
                """,
                (time.time(), error_text[:500], job_id, worker_id, lease_token),
            ).rowcount
        return updated == 1

    def try_mark_final_report_sent(
        self,
        *,
        job_id: str,
        worker_id: str,
        lease_token: str,
    ) -> bool:
        now = time.time()
        with self._connection() as conn:
            updated = conn.execute(
                """
                UPDATE codex_jobs
                SET final_report_sent_at = ?,
                    updated_at = ?
                WHERE job_id = ?
                  AND status = 'running'
                  AND worker_id = ?
                  AND lease_token = ?
                  AND final_report_sent_at IS NULL
                """,
                (now, now, job_id, worker_id, lease_token),
            ).rowcount
        return updated == 1

    def has_final_report_sent(self, *, job_id: str) -> bool:
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT final_report_sent_at
                FROM codex_jobs
                WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
        return row is not None and row["final_report_sent_at"] is not None

    def purge_queued_by_thread_key(self, *, thread_key: str) -> int:
        """Delete queued jobs for the given thread_key.

        This is intended for operator-initiated cleanup when a thread is stuck.
        """
        return len(self.purge_queued_job_ids_by_thread_key(thread_key=thread_key))

    def purge_queued_job_ids_by_thread_key(self, *, thread_key: str) -> list[str]:
        normalized = (thread_key or "").strip()
        if not normalized:
            return []
        with self._connection() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                rows = conn.execute(
                    "SELECT job_id FROM codex_jobs WHERE status = 'queued' AND thread_key = ?",
                    (normalized,),
                ).fetchall()
                if not rows:
                    conn.execute("COMMIT")
                    return []
                conn.execute(
                    "DELETE FROM codex_jobs WHERE status = 'queued' AND thread_key = ?",
                    (normalized,),
                )
                conn.execute("COMMIT")
                return [str(row["job_id"]) for row in rows]
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def count_queued_by_thread_key(self, *, thread_key: str) -> int:
        normalized = (thread_key or "").strip()
        if not normalized:
            return 0
        with self._connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM codex_jobs WHERE status = 'queued' AND thread_key = ?",
                (normalized,),
            ).fetchone()
            if row is None:
                return 0
            return int(row["count"] or 0)
