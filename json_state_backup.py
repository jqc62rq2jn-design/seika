from __future__ import annotations

import copy
import datetime as dt
import json
import logging
import math
import re
from collections import defaultdict
from collections.abc import Callable
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


JSON_STATE_MAX_BYTES = 5 * 1024 * 1024
BROKEN_BACKUP_MAX_PER_PATH = 5
BROKEN_BACKUP_MAX_BYTES_PER_PATH = 10 * 1024 * 1024
BROKEN_BACKUP_MAX_TOTAL_COUNT = 100
BROKEN_BACKUP_MAX_AGE_DAYS = 30
BROKEN_BACKUP_MAX_TOTAL_BYTES = 50 * 1024 * 1024
BROKEN_BACKUP_WARNING_RATIO = 0.8
_BROKEN_TIMESTAMP_RE = re.compile(
    r"\.broken\.(\d{8}T\d{6}\.\d{6}Z)(?:\.\d+)?$"
)


class JsonStateFileTooLargeError(RuntimeError):
    pass


class JsonStateSchemaError(ValueError):
    pass


class JsonStateFutureVersionError(JsonStateSchemaError):
    pass


@dataclass(frozen=True)
class BrokenBackupUsage:
    count: int
    total_bytes: int
    oldest_age_days: int
    max_per_source_count: int
    max_per_source_bytes: int
    warning: bool


@dataclass(frozen=True)
class BrokenBackupPruneResult:
    scanned_count: int
    deleted_count: int
    deleted_bytes: int
    failed_count: int
    remaining: BrokenBackupUsage


@dataclass(frozen=True)
class _BrokenBackupEntry:
    path: Path
    source_key: str
    created_at: dt.datetime
    size: int


def _normalize_roots(roots: Path | Iterable[Path]) -> tuple[Path, ...]:
    candidates = (roots,) if isinstance(roots, Path) else tuple(roots)
    normalized: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        path = Path(candidate)
        key = str(path.absolute())
        if key in seen:
            continue
        seen.add(key)
        normalized.append(path)
    return tuple(normalized)


def _backup_created_at(path: Path, *, fallback_mtime: float) -> dt.datetime:
    match = _BROKEN_TIMESTAMP_RE.search(path.name)
    if match:
        try:
            return dt.datetime.strptime(
                match.group(1),
                "%Y%m%dT%H%M%S.%fZ",
            ).replace(tzinfo=dt.timezone.utc)
        except ValueError:
            pass
    return dt.datetime.fromtimestamp(fallback_mtime, tz=dt.timezone.utc)


def _collect_broken_backup_entries(
    roots: Path | Iterable[Path],
) -> list[_BrokenBackupEntry]:
    entries: list[_BrokenBackupEntry] = []
    seen_paths: set[str] = set()
    for root in _normalize_roots(roots):
        if not root.exists():
            continue
        try:
            candidates = root.rglob("*.broken.*")
            for path in candidates:
                path_key = str(path.absolute())
                if path_key in seen_paths or path.is_symlink():
                    continue
                seen_paths.add(path_key)
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if not path.is_file():
                    continue
                source_name = path.name.split(".broken.", 1)[0]
                entries.append(
                    _BrokenBackupEntry(
                        path=path,
                        source_key=str(path.parent.absolute() / source_name),
                        created_at=_backup_created_at(
                            path,
                            fallback_mtime=stat.st_mtime,
                        ),
                        size=stat.st_size,
                    )
                )
        except OSError:
            logging.warning("[state_backup] backup scan failed root=%s", root)
    return entries


def collect_broken_backup_usage(
    roots: Path | Iterable[Path],
    *,
    now: dt.datetime | None = None,
) -> BrokenBackupUsage:
    entries = _collect_broken_backup_entries(roots)
    current = now or dt.datetime.now(dt.timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=dt.timezone.utc)
    oldest_age_days = 0
    if entries:
        oldest = min(entry.created_at for entry in entries)
        oldest_age_days = max(0, (current - oldest).days)
    per_source: dict[str, int] = defaultdict(int)
    bytes_per_source: dict[str, int] = defaultdict(int)
    for entry in entries:
        per_source[entry.source_key] += 1
        bytes_per_source[entry.source_key] += entry.size
    max_per_source_count = max(per_source.values(), default=0)
    max_per_source_bytes = max(bytes_per_source.values(), default=0)
    total_bytes = sum(entry.size for entry in entries)
    warning = (
        len(entries)
        >= math.ceil(BROKEN_BACKUP_MAX_TOTAL_COUNT * BROKEN_BACKUP_WARNING_RATIO)
        or total_bytes
        >= math.ceil(BROKEN_BACKUP_MAX_TOTAL_BYTES * BROKEN_BACKUP_WARNING_RATIO)
        or oldest_age_days
        >= math.ceil(BROKEN_BACKUP_MAX_AGE_DAYS * BROKEN_BACKUP_WARNING_RATIO)
        or max_per_source_count
        >= math.ceil(BROKEN_BACKUP_MAX_PER_PATH * BROKEN_BACKUP_WARNING_RATIO)
        or max_per_source_bytes
        >= math.ceil(BROKEN_BACKUP_MAX_BYTES_PER_PATH * BROKEN_BACKUP_WARNING_RATIO)
    )
    return BrokenBackupUsage(
        count=len(entries),
        total_bytes=total_bytes,
        oldest_age_days=oldest_age_days,
        max_per_source_count=max_per_source_count,
        max_per_source_bytes=max_per_source_bytes,
        warning=warning,
    )


def prune_broken_backups(
    root: Path,
    *,
    protected_path: Path | None = None,
    now: dt.datetime | None = None,
    max_per_path: int = BROKEN_BACKUP_MAX_PER_PATH,
    max_bytes_per_path: int = BROKEN_BACKUP_MAX_BYTES_PER_PATH,
    max_total_count: int = BROKEN_BACKUP_MAX_TOTAL_COUNT,
    max_age_days: int = BROKEN_BACKUP_MAX_AGE_DAYS,
    max_total_bytes: int = BROKEN_BACKUP_MAX_TOTAL_BYTES,
) -> BrokenBackupPruneResult:
    if min(
        max_per_path,
        max_bytes_per_path,
        max_total_count,
        max_age_days,
        max_total_bytes,
    ) < 1:
        raise ValueError("broken backup retention limits must be positive")
    current = now or dt.datetime.now(dt.timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=dt.timezone.utc)
    entries = _collect_broken_backup_entries(root)
    protected_key = str(protected_path.absolute()) if protected_path is not None else ""
    selected: dict[str, tuple[_BrokenBackupEntry, str]] = {}

    def select(entry: _BrokenBackupEntry, reason: str) -> None:
        key = str(entry.path.absolute())
        if key == protected_key or key in selected:
            return
        selected[key] = (entry, reason)

    cutoff = current - dt.timedelta(days=max_age_days)
    for entry in entries:
        if entry.created_at < cutoff:
            select(entry, "age")

    def remaining_entries() -> list[_BrokenBackupEntry]:
        return [
            entry
            for entry in entries
            if str(entry.path.absolute()) not in selected
        ]

    grouped: dict[str, list[_BrokenBackupEntry]] = defaultdict(list)
    for entry in remaining_entries():
        grouped[entry.source_key].append(entry)
    for source_entries in grouped.values():
        source_entries.sort(key=lambda item: (item.created_at, item.path.name))
        excess = max(0, len(source_entries) - max_per_path)
        for entry in source_entries:
            if excess == 0:
                break
            if str(entry.path.absolute()) == protected_key:
                continue
            select(entry, "per_path_count")
            excess -= 1

    grouped = defaultdict(list)
    for entry in remaining_entries():
        grouped[entry.source_key].append(entry)
    for source_entries in grouped.values():
        source_entries.sort(key=lambda item: (item.created_at, item.path.name))
        source_bytes = sum(entry.size for entry in source_entries)
        for entry in source_entries:
            if source_bytes <= max_bytes_per_path:
                break
            if str(entry.path.absolute()) == protected_key:
                continue
            select(entry, "per_path_bytes")
            source_bytes -= entry.size

    global_entries = sorted(
        remaining_entries(),
        key=lambda item: (item.created_at, item.path.name),
    )
    excess = max(0, len(global_entries) - max_total_count)
    for entry in global_entries:
        if excess == 0:
            break
        if str(entry.path.absolute()) == protected_key:
            continue
        select(entry, "total_count")
        excess -= 1

    byte_entries = sorted(
        remaining_entries(),
        key=lambda item: (item.created_at, item.path.name),
    )
    remaining_bytes = sum(entry.size for entry in byte_entries)
    for entry in byte_entries:
        if remaining_bytes <= max_total_bytes:
            break
        if str(entry.path.absolute()) == protected_key:
            continue
        select(entry, "total_bytes")
        remaining_bytes -= entry.size

    deleted_count = 0
    deleted_bytes = 0
    failed_count = 0
    reason_counts: dict[str, int] = defaultdict(int)
    deleted_names: list[str] = []
    for entry, reason in sorted(
        selected.values(),
        key=lambda item: (item[0].created_at, item[0].path.name),
    ):
        try:
            entry.path.unlink()
        except FileNotFoundError:
            continue
        except OSError:
            failed_count += 1
            continue
        deleted_count += 1
        deleted_bytes += entry.size
        reason_counts[reason] += 1
        if len(deleted_names) < 10:
            deleted_names.append(entry.path.name)

    remaining = collect_broken_backup_usage(root, now=current)
    if deleted_count or failed_count:
        log = logging.warning if failed_count else logging.info
        log(
            "[state_backup] retention scope=%s scanned=%d deleted=%d deleted_bytes=%d "
            "failed=%d reasons=%s files=%s remaining_count=%d remaining_bytes=%d",
            root,
            len(entries),
            deleted_count,
            deleted_bytes,
            failed_count,
            dict(reason_counts),
            deleted_names,
            remaining.count,
            remaining.total_bytes,
        )
    return BrokenBackupPruneResult(
        scanned_count=len(entries),
        deleted_count=deleted_count,
        deleted_bytes=deleted_bytes,
        failed_count=failed_count,
        remaining=remaining,
    )


def prune_broken_backups_best_effort(
    root: Path,
    *,
    protected_path: Path | None = None,
) -> BrokenBackupPruneResult | None:
    try:
        return prune_broken_backups(root, protected_path=protected_path)
    except Exception:
        # Retention is secondary to preserving the newly recovered state and its
        # corruption evidence. Doctor will keep surfacing any resulting pressure.
        logging.exception(
            "[state_backup] retention failed scope=%s protected=%s",
            root,
            protected_path,
        )
        return None


def backup_corrupt_json_file(path: Path) -> Path | None:
    if not path.exists():
        return None
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup_path = path.with_suffix(f"{path.suffix}.broken.{timestamp}")
    counter = 1
    while backup_path.exists():
        backup_path = path.with_suffix(f"{path.suffix}.broken.{timestamp}.{counter}")
        counter += 1
    path.replace(backup_path)
    prune_broken_backups_best_effort(path.parent, protected_path=backup_path)
    return backup_path


def read_json_state_text(path: Path, *, max_bytes: int = JSON_STATE_MAX_BYTES) -> str:
    if max_bytes < 1:
        raise ValueError("max_bytes must be positive")
    if path.stat().st_size > max_bytes:
        raise JsonStateFileTooLargeError(f"JSON state file is too large: {path}")
    with path.open("rb") as handle:
        payload = handle.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise JsonStateFileTooLargeError(f"JSON state file is too large: {path}")
    return payload.decode("utf-8")


def load_json_dict_with_backup(
    path: Path,
    *,
    default_factory: Callable[[], dict[str, Any]],
    file_label: str = "state ファイル",
    max_bytes: int = JSON_STATE_MAX_BYTES,
) -> dict[str, Any]:
    try:
        raw = read_json_state_text(path, max_bytes=max_bytes)
    except FileNotFoundError:
        return default_factory()
    except OSError:
        return default_factory()
    except JsonStateFileTooLargeError:
        backup = backup_corrupt_json_file(path)
        logging.warning("%sが大きすぎるため %s に退避しました。", file_label, backup)
        return default_factory()
    except UnicodeDecodeError:
        backup = backup_corrupt_json_file(path)
        logging.warning("%sをUTF-8として読めないため %s に退避しました。", file_label, backup)
        return default_factory()

    try:
        loaded = json.loads(raw)
    except json.JSONDecodeError:
        backup = backup_corrupt_json_file(path)
        logging.warning("%sが壊れていたため %s に退避しました。", file_label, backup)
        return default_factory()

    if not isinstance(loaded, dict):
        backup = backup_corrupt_json_file(path)
        logging.warning("%sのJSONルートが不正なため %s に退避しました。", file_label, backup)
        return default_factory()

    return loaded


def load_versioned_json_dict_with_backup(
    path: Path,
    *,
    default_factory: Callable[[], dict[str, Any]],
    current_version: int,
    validator: Callable[[dict[str, Any]], None],
    migrator: Callable[[dict[str, Any], int], dict[str, Any]] | None = None,
    file_label: str = "state ファイル",
    max_bytes: int = JSON_STATE_MAX_BYTES,
) -> dict[str, Any]:
    if current_version < 1:
        raise ValueError("current_version must be positive")
    loaded = load_json_dict_with_backup(
        path,
        default_factory=default_factory,
        file_label=file_label,
        max_bytes=max_bytes,
    )
    try:
        raw_version = loaded.get("schema_version", 0)
        if type(raw_version) is not int or raw_version < 0:
            raise JsonStateSchemaError("schema_version must be a non-negative integer")
        if raw_version > current_version:
            raise JsonStateFutureVersionError(
                f"unsupported future schema_version={raw_version}; current={current_version}"
            )
        migrated = copy.deepcopy(loaded)
        if migrator is not None and raw_version < current_version:
            migrated = migrator(migrated, raw_version)
            if not isinstance(migrated, dict):
                raise JsonStateSchemaError("state migrator must return an object")
        migrated["schema_version"] = current_version
        validator(migrated)
        return migrated
    except JsonStateFutureVersionError:
        logging.error(
            "%sのschema versionが実装より新しいため読み込みを停止します path=%s",
            file_label,
            path,
        )
        raise
    except JsonStateSchemaError as exc:
        backup = backup_corrupt_json_file(path)
        logging.warning(
            "%sのnested schemaが不正なため %s に退避しました reason=%s",
            file_label,
            backup,
            exc,
        )
        fallback = default_factory()
        fallback["schema_version"] = current_version
        validator(fallback)
        return fallback
