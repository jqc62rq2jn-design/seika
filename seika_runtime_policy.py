from __future__ import annotations


def should_start_codex_worker(*, leader: bool, worker_enabled: bool) -> bool:
    return leader and worker_enabled
