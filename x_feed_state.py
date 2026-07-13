from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from json_state_backup import load_versioned_json_dict_with_backup
from state_schema import (
    FEED_STATE_SCHEMA_VERSION,
    migrate_target_feed_state,
    validate_target_feed_state,
)


@dataclass
class Tweet:
    account: str
    tweet_id: str
    url: str
    text: str
    is_reply: bool
    is_pinned: bool
    display_name: str = ""
    media_kind: str = "none"


class JsonStateStore:
    def __init__(self, path: Path, max_notified_ids: int) -> None:
        self.path = path
        self.max_notified_ids = max_notified_ids
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state = self._load()
        self.dirty = False

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": FEED_STATE_SCHEMA_VERSION,
            "accounts": {},
            "delivery_outbox": {},
            "delivery_receipts": {},
        }

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return self._default_state()
        return load_versioned_json_dict_with_backup(
            self.path,
            default_factory=self._default_state,
            current_version=FEED_STATE_SCHEMA_VERSION,
            migrator=lambda state, version: migrate_target_feed_state(
                state,
                version,
                collection_key="accounts",
            ),
            validator=lambda state: validate_target_feed_state(
                state,
                collection_key="accounts",
            ),
            file_label="X feed state",
        )

    def ensure_account(self, handle: str) -> dict[str, Any]:
        accounts = self.state.setdefault("accounts", {})
        account = accounts.setdefault(
            handle,
            {"bootstrapped": False, "latest_seen_id": None, "notified_ids": []},
        )
        account.setdefault("bootstrapped", False)
        account.setdefault("latest_seen_id", None)
        account.setdefault("notified_ids", [])
        return account

    def is_bootstrapped(self, handle: str) -> bool:
        return bool(self.ensure_account(handle)["bootstrapped"])

    def set_bootstrapped(self, handle: str, value: bool) -> None:
        self.ensure_account(handle)["bootstrapped"] = value
        self.dirty = True

    def has_notified(self, handle: str, tweet_id: str) -> bool:
        return tweet_id in self.ensure_account(handle)["notified_ids"]

    def add_notified(self, handle: str, tweet_id: str) -> None:
        account = self.ensure_account(handle)
        notified_ids = account["notified_ids"]
        if tweet_id in notified_ids:
            return
        notified_ids.append(tweet_id)
        if len(notified_ids) > self.max_notified_ids:
            account["notified_ids"] = notified_ids[-self.max_notified_ids :]
        self.dirty = True

    def set_latest_seen(self, handle: str, tweet_id: str | None) -> None:
        account = self.ensure_account(handle)
        if account.get("latest_seen_id") != tweet_id:
            account["latest_seen_id"] = tweet_id
            self.dirty = True

    def latest_seen_id(self, handle: str) -> str | None:
        latest_seen_id = self.ensure_account(handle).get("latest_seen_id")
        return str(latest_seen_id) if latest_seen_id else None

    def save(self, force: bool = False) -> None:
        if not self.dirty and not force:
            return
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self.state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)
        self.dirty = False
