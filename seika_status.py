from __future__ import annotations

from pathlib import Path


def summarize_ids(ids: set[int], *, max_items: int = 5) -> str:
    values = sorted(ids)
    if not values:
        return "none"
    if len(values) <= max_items:
        return ",".join(str(v) for v in values)
    preview = ",".join(str(v) for v in values[:max_items])
    return f"{preview},...(+{len(values) - max_items})"


def _detect_lock_state(lock_path: Path) -> str:
    if not lock_path.exists():
        return "absent"
    try:
        raw = lock_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return "exists(unreadable)"
    if raw.startswith("pid="):
        pid_str = raw.removeprefix("pid=").strip()
        if pid_str.isdigit():
            proc_path = Path("/proc") / pid_str
            if proc_path.exists():
                return f"held(pid={pid_str})"
            return f"stale(pid={pid_str})"
    return "exists"


def detect_x_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def detect_pixiv_feed_lock_state(lock_path: Path) -> str:
    return _detect_lock_state(lock_path)


def build_status_lines(
    *,
    join_state: str,
    starter_state: str,
    x_feed_state: str,
    x_feed_started: bool,
    x_feed_enabled: bool,
    pixiv_feed_state: str,
    pixiv_feed_started: bool,
    pixiv_feed_enabled: bool,
    tokens_today: int,
    token_budget: int,
    operator_user_ids: set[int],
    target_channel_ids: set[int],
    codex_enabled: bool,
    codex_public: bool,
    codex_sandbox: str,
    codex_timeout_seconds: int,
    codex_locked_keys: int,
    starter_check_interval_seconds: int,
    x_feed_lock_path: Path,
    pixiv_feed_lock_path: Path,
    verbose: bool = False,
) -> list[str]:
    channels_summary = summarize_ids(target_channel_ids, max_items=5)
    operators_summary = summarize_ids(operator_user_ids, max_items=8)
    x_feed_lock_state = (
        "disabled" if not x_feed_enabled else detect_x_feed_lock_state(x_feed_lock_path)
    )
    pixiv_feed_lock_state = (
        "disabled" if not pixiv_feed_enabled else detect_pixiv_feed_lock_state(pixiv_feed_lock_path)
    )

    lines = [
        f"join: {join_state}",
        f"starter: {starter_state}",
        f"x_feed: {x_feed_state} (started={x_feed_started}, enabled={x_feed_enabled})",
        f"pixiv_feed: {pixiv_feed_state} (started={pixiv_feed_started}, enabled={pixiv_feed_enabled})",
        f"tokens_today: {tokens_today}/{token_budget}",
        f"channels: {len(target_channel_ids)} [{channels_summary}]",
        (
            "codex: "
            f"enabled={codex_enabled} public={codex_public} sandbox={codex_sandbox} "
            f"timeout={codex_timeout_seconds}s active_keys={codex_locked_keys}"
        ),
        f"starter_check_interval: {starter_check_interval_seconds}s",
        f"x_feed_lock: {x_feed_lock_state}",
        f"pixiv_feed_lock: {pixiv_feed_lock_state}",
        f"operators: {operators_summary}",
    ]
    if verbose:
        lines.append(
            "channels_verbose: "
            + (",".join(str(v) for v in sorted(target_channel_ids)) if target_channel_ids else "none")
        )
        lines.append(f"x_feed_lock_path: {x_feed_lock_path}")
        lines.append(f"pixiv_feed_lock_path: {pixiv_feed_lock_path}")
        lines.append(
            "operators_verbose: "
            + (",".join(str(v) for v in sorted(operator_user_ids)) if operator_user_ids else "none")
        )
    return lines
