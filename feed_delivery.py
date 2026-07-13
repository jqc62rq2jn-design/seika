from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


_NONCE_PERSON = b"seika-feed-v1"
_MAX_NONCE = (1 << 63) - 1


@dataclass(frozen=True)
class FeedDeliveryReceipt:
    status: str
    nonce: int
    message_id: str = ""


def build_feed_delivery_nonce(feed_name: str, item_key: str) -> int:
    payload = f"{feed_name}\0{item_key}".encode("utf-8")
    digest = hashlib.blake2b(payload, digest_size=8, person=_NONCE_PERSON).digest()
    return (int.from_bytes(digest, "big") & _MAX_NONCE) or 1


def _delivery_key(feed_name: str, item_key: str) -> str:
    return f"{feed_name}:{item_key}"


def _utc_now_text() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def has_pending_feed_delivery(state_store: Any, *, feed_name: str, item_key: str) -> bool:
    state = getattr(state_store, "state", None)
    if not isinstance(state, dict):
        return False
    outbox = state.get("delivery_outbox")
    if not isinstance(outbox, dict):
        return False
    entry = outbox.get(_delivery_key(feed_name, item_key))
    return isinstance(entry, dict) and entry.get("status") == "pending"


def prepare_feed_delivery(state_store: Any, *, feed_name: str, item_key: str) -> int:
    nonce = build_feed_delivery_nonce(feed_name, item_key)
    key = _delivery_key(feed_name, item_key)
    state = getattr(state_store, "state", None)
    if not isinstance(state, dict):
        state = {}
        state_store.state = state
    outbox = dict(state.setdefault("delivery_outbox", {}))
    previous = outbox.get(key)
    attempts = 0
    prepared_at = _utc_now_text()
    if isinstance(previous, dict):
        try:
            attempts = int(previous.get("attempts", 0) or 0)
        except (TypeError, ValueError):
            attempts = 0
        prepared_at = str(previous.get("prepared_at", "") or prepared_at)
    outbox[key] = {
        "status": "pending",
        "nonce": str(nonce),
        "attempts": attempts + 1,
        "prepared_at": prepared_at,
        "last_attempt_at": _utc_now_text(),
    }
    state["delivery_outbox"] = outbox
    state_store.dirty = True
    # A message is never sent unless its deterministic nonce is durable first.
    state_store.save(force=True)
    return nonce


def delivered_feed_receipt(*, nonce: int, message: object) -> FeedDeliveryReceipt:
    raw_message_id = getattr(message, "id", "")
    message_id = str(raw_message_id) if isinstance(raw_message_id, (int, str)) else ""
    return FeedDeliveryReceipt(status="sent", nonce=nonce, message_id=message_id)


def suppressed_feed_receipt(*, feed_name: str, item_key: str) -> FeedDeliveryReceipt:
    return FeedDeliveryReceipt(
        status="suppressed",
        nonce=build_feed_delivery_nonce(feed_name, item_key),
    )


def checkpoint_feed_delivery(
    state_store: Any,
    *,
    feed_name: str,
    item_key: str,
    mark_notified: Callable[[], None],
    receipt: FeedDeliveryReceipt,
    max_receipts: int,
) -> None:
    mark_notified()
    key = _delivery_key(feed_name, item_key)
    state = getattr(state_store, "state", None)
    if not isinstance(state, dict):
        state = {}
        state_store.state = state
    outbox = dict(state.setdefault("delivery_outbox", {}))
    outbox.pop(key, None)
    state["delivery_outbox"] = outbox

    receipts = dict(state.setdefault("delivery_receipts", {}))
    receipts[key] = {
        "status": receipt.status,
        "nonce": str(receipt.nonce),
        "message_id": receipt.message_id,
        "completed_at": _utc_now_text(),
    }
    while len(receipts) > max(1, max_receipts):
        oldest_key = next(iter(receipts))
        receipts.pop(oldest_key, None)
    state["delivery_receipts"] = receipts
    state_store.dirty = True
    # Item-level persistence means a later item failure cannot roll this send back.
    state_store.save(force=True)
