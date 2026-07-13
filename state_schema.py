from __future__ import annotations

from typing import Any

from json_state_backup import JsonStateSchemaError


FEED_STATE_SCHEMA_VERSION = 2


def _fail(path: str, expected: str) -> None:
    raise JsonStateSchemaError(f"{path} must be {expected}")


def require_dict(value: object, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(path, "an object")
    return value


def require_bool(value: object, path: str) -> bool:
    if type(value) is not bool:
        _fail(path, "a boolean")
    return value


def require_string(value: object, path: str, *, allow_empty: bool = True) -> str:
    if not isinstance(value, str) or (not allow_empty and not value):
        _fail(path, "a string")
    return value


def require_optional_string(value: object, path: str) -> str | None:
    if value is not None and not isinstance(value, str):
        _fail(path, "a string or null")
    return value


def require_non_negative_int(value: object, path: str) -> int:
    if type(value) is not int or value < 0:
        _fail(path, "a non-negative integer")
    return value


def require_string_list(value: object, path: str) -> list[str]:
    if not isinstance(value, list):
        _fail(path, "an array of strings")
    for index, item in enumerate(value):
        require_string(item, f"{path}[{index}]", allow_empty=False)
    return value


def migrate_single_feed_state(
    state: dict[str, Any], _from_version: int
) -> dict[str, Any]:
    state.setdefault("bootstrapped", False)
    state.setdefault("latest_seen_id", None)
    state.setdefault("notified_ids", [])
    state.setdefault("delivery_outbox", {})
    state.setdefault("delivery_receipts", {})
    return state


def validate_single_feed_state(state: dict[str, Any]) -> None:
    require_bool(state.get("bootstrapped"), "bootstrapped")
    require_optional_string(state.get("latest_seen_id"), "latest_seen_id")
    require_string_list(state.get("notified_ids"), "notified_ids")
    validate_feed_delivery_state(state)


def migrate_target_feed_state(
    state: dict[str, Any],
    _from_version: int,
    *,
    collection_key: str,
) -> dict[str, Any]:
    collection = state.setdefault(collection_key, {})
    if isinstance(collection, dict):
        for entry in collection.values():
            if not isinstance(entry, dict):
                continue
            entry.setdefault("bootstrapped", False)
            entry.setdefault("latest_seen_id", None)
            entry.setdefault("notified_ids", [])
    state.setdefault("delivery_outbox", {})
    state.setdefault("delivery_receipts", {})
    return state


def validate_target_feed_state(state: dict[str, Any], *, collection_key: str) -> None:
    collection = require_dict(state.get(collection_key), collection_key)
    for target, entry_value in collection.items():
        require_string(target, f"{collection_key} key", allow_empty=False)
        entry = require_dict(entry_value, f"{collection_key}.{target}")
        require_bool(
            entry.get("bootstrapped"), f"{collection_key}.{target}.bootstrapped"
        )
        require_optional_string(
            entry.get("latest_seen_id"),
            f"{collection_key}.{target}.latest_seen_id",
        )
        require_string_list(
            entry.get("notified_ids"),
            f"{collection_key}.{target}.notified_ids",
        )
    validate_feed_delivery_state(state)


def validate_feed_delivery_state(state: dict[str, Any]) -> None:
    outbox = require_dict(state.get("delivery_outbox"), "delivery_outbox")
    for key, entry_value in outbox.items():
        require_string(key, "delivery_outbox key", allow_empty=False)
        entry = require_dict(entry_value, f"delivery_outbox.{key}")
        if entry.get("status") != "pending":
            _fail(f"delivery_outbox.{key}.status", "'pending'")
        require_string(
            entry.get("nonce"), f"delivery_outbox.{key}.nonce", allow_empty=False
        )
        require_non_negative_int(
            entry.get("attempts"), f"delivery_outbox.{key}.attempts"
        )
        require_string(
            entry.get("prepared_at"),
            f"delivery_outbox.{key}.prepared_at",
            allow_empty=False,
        )
        require_string(
            entry.get("last_attempt_at"),
            f"delivery_outbox.{key}.last_attempt_at",
            allow_empty=False,
        )

    receipts = require_dict(state.get("delivery_receipts"), "delivery_receipts")
    for key, entry_value in receipts.items():
        require_string(key, "delivery_receipts key", allow_empty=False)
        entry = require_dict(entry_value, f"delivery_receipts.{key}")
        if entry.get("status") not in {"sent", "suppressed"}:
            _fail(f"delivery_receipts.{key}.status", "'sent' or 'suppressed'")
        require_string(
            entry.get("nonce"), f"delivery_receipts.{key}.nonce", allow_empty=False
        )
        require_string(entry.get("message_id"), f"delivery_receipts.{key}.message_id")
        require_string(
            entry.get("completed_at"),
            f"delivery_receipts.{key}.completed_at",
            allow_empty=False,
        )
