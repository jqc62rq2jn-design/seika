from __future__ import annotations

import datetime as dt
import json
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping

from json_state_backup import backup_corrupt_json_file


_TOKEN_RE = re.compile(r"[0-9A-Za-zぁ-んァ-ヶー一-龠]{2,}")
_STOPWORDS = {
    "です",
    "ます",
    "した",
    "して",
    "する",
    "いる",
    "ある",
    "こと",
    "これ",
    "それ",
    "ため",
    "よう",
    "感じ",
    "最近",
    "直近",
}


@dataclass(frozen=True)
class RawMemoryEntry:
    speaker: str
    text: str
    channel_id: int
    created_at: str
    guild_id: int = 0
    scope_key: str = ""
    speaker_name: str = ""
    message_id: int | None = None
    reply_to_message_id: int | None = None
    purpose: str = ""
    response_mode: str = ""


@dataclass(frozen=True)
class WorkingMemorySnapshot:
    summary: str = ""
    recurring_topics: tuple[str, ...] = ()
    last_user_message_at: str = ""
    last_bot_reply_at: str = ""


@dataclass(frozen=True)
class RetrievedMemory:
    speaker: str
    text: str
    channel_id: int
    created_at: str
    reason: str

    def to_prompt_line(self) -> str:
        label = "bot" if self.speaker == "bot" else "user"
        stamp = self.created_at.replace("T", " ")[:16]
        return f"{stamp} [{label}] {self.text}"


@dataclass(frozen=True)
class TalkMemoryContext:
    working_memory: WorkingMemorySnapshot = field(default_factory=WorkingMemorySnapshot)
    retrieved_memories: tuple[RetrievedMemory, ...] = ()

    def retrieved_prompt_lines(self) -> tuple[str, ...]:
        return tuple(item.to_prompt_line() for item in self.retrieved_memories)


class TalkMemoryStore:
    def __init__(
        self,
        path: str | Path,
        *,
        logger: logging.Logger | None = None,
        max_raw_entries_per_user: int = 200,
        max_retrieved_entries: int = 4,
    ) -> None:
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.logger = logger or logging.getLogger(__name__)
        self.max_raw_entries_per_user = max(20, int(max_raw_entries_per_user))
        self.max_retrieved_entries = max(1, int(max_retrieved_entries))

    def record_user_message(
        self,
        *,
        user_id: int | None,
        user_name: str,
        channel_id: int,
        guild_id: int | None = None,
        scope_key: str = "",
        text: str,
        created_at: dt.datetime,
        message_id: int | None = None,
        reply_to_message_id: int | None = None,
    ) -> None:
        normalized = self._normalize_text(text)
        if user_id is None or user_id <= 0 or not normalized:
            return
        self._append_entry(
            user_id=user_id,
            user_name=user_name,
            entry=RawMemoryEntry(
                speaker="user",
                speaker_name=user_name,
                text=normalized,
                channel_id=channel_id,
                guild_id=int(guild_id or 0),
                scope_key=self._resolve_scope_key(
                    scope_key=scope_key,
                    guild_id=guild_id,
                    channel_id=channel_id,
                ),
                created_at=self._isoformat(created_at),
                message_id=message_id,
                reply_to_message_id=reply_to_message_id,
            ),
        )

    def record_bot_reply(
        self,
        *,
        user_id: int | None,
        user_name: str,
        channel_id: int,
        guild_id: int | None = None,
        scope_key: str = "",
        text: str,
        created_at: dt.datetime,
        purpose: str,
        response_mode: str,
        reply_to_message_id: int | None = None,
    ) -> None:
        normalized = self._normalize_text(text)
        if user_id is None or user_id <= 0 or not normalized:
            return
        self._append_entry(
            user_id=user_id,
            user_name=user_name,
            entry=RawMemoryEntry(
                speaker="bot",
                speaker_name="seika",
                text=normalized,
                channel_id=channel_id,
                guild_id=int(guild_id or 0),
                scope_key=self._resolve_scope_key(
                    scope_key=scope_key,
                    guild_id=guild_id,
                    channel_id=channel_id,
                ),
                created_at=self._isoformat(created_at),
                reply_to_message_id=reply_to_message_id,
                purpose=purpose,
                response_mode=response_mode,
            ),
        )

    def build_context(
        self,
        *,
        user_id: int | None,
        channel_id: int,
        guild_id: int | None = None,
        scope_key: str = "",
        latest_text: str,
    ) -> TalkMemoryContext:
        if user_id is None or user_id <= 0:
            return TalkMemoryContext()
        payload = self._load_payload()
        bucket = self._normalize_user_bucket(payload.get("users", {}).get(str(user_id)))
        if bucket is None:
            return TalkMemoryContext()
        raw_entries = self._scoped_raw_entries(
            raw_entries=self._raw_entries_from_bucket(bucket),
            channel_id=channel_id,
            guild_id=guild_id,
            scope_key=scope_key,
        )
        if not raw_entries:
            return TalkMemoryContext()
        working_memory = self._build_working_memory_snapshot(
            raw_entries,
            display_name=str(bucket.get("display_name", "") or ""),
        )
        retrieved = self._retrieve_memories(
            raw_entries=raw_entries,
            channel_id=channel_id,
            latest_text=latest_text,
        )
        return TalkMemoryContext(
            working_memory=working_memory,
            retrieved_memories=retrieved,
        )

    def _append_entry(self, *, user_id: int, user_name: str, entry: RawMemoryEntry) -> None:
        payload = self._load_payload()
        users = dict(payload.get("users", {}))
        bucket = self._normalize_user_bucket(users.get(str(user_id))) or self._default_user_bucket()
        bucket["display_name"] = user_name or bucket.get("display_name", "")
        raw_items = list(bucket.get("raw_memory", []))
        raw_items.append(asdict(entry))
        bucket["raw_memory"] = raw_items[-self.max_raw_entries_per_user :]
        bucket["working_memory"] = self._build_working_memory_bucket(
            bucket["raw_memory"],
            display_name=str(bucket.get("display_name", "") or ""),
        )
        users[str(user_id)] = bucket
        payload["users"] = users
        payload["updated_at"] = self._isoformat(dt.datetime.now(dt.timezone.utc))
        self._save_payload(payload)

    def _retrieve_memories(
        self,
        *,
        raw_entries: tuple[RawMemoryEntry, ...],
        channel_id: int,
        latest_text: str,
    ) -> tuple[RetrievedMemory, ...]:
        if not raw_entries:
            return ()
        latest_tokens = set(self._extract_tokens(latest_text))
        scored: list[tuple[float, int, RetrievedMemory]] = []
        total = len(raw_entries)
        for index, entry in enumerate(raw_entries):
            score = (index + 1) / max(1, total)
            reasons: list[str] = []
            if entry.channel_id == channel_id:
                score += 2.0
                reasons.append("same_channel")
            entry_tokens = set(self._extract_tokens(entry.text))
            overlap = latest_tokens & entry_tokens
            if overlap:
                score += 3.0 + len(overlap)
                reasons.append("topic_overlap")
            elif not latest_tokens and entry.speaker == "user":
                score += 0.5
                reasons.append("recent_user")
            scored.append(
                (
                    score,
                    index,
                    RetrievedMemory(
                        speaker=entry.speaker,
                        text=entry.text,
                        channel_id=entry.channel_id,
                        created_at=entry.created_at,
                        reason=",".join(reasons) or "recent",
                    ),
                )
            )
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        selected = scored[: self.max_retrieved_entries]
        selected.sort(key=lambda item: item[1])
        return tuple(item[2] for item in selected)

    def _build_working_memory_bucket(
        self,
        raw_memory: list[dict[str, Any]],
        *,
        display_name: str,
    ) -> dict[str, Any]:
        entries = tuple(self._entry_from_mapping(item) for item in raw_memory)
        user_entries = [entry for entry in entries if entry.speaker == "user"]
        bot_entries = [entry for entry in entries if entry.speaker == "bot"]
        topics = self._collect_topics(entry.text for entry in user_entries)
        recent_user_snippets = [
            self._clip(entry.text, 36)
            for entry in user_entries[-2:]
            if entry.text
        ]
        parts: list[str] = []
        subject = display_name or "この相手"
        if topics:
            parts.append(f"{subject} は最近 {', '.join(topics)} の話題に触れがち")
        if recent_user_snippets:
            parts.append(f"直近の言及は {' / '.join(recent_user_snippets)}")
        summary = "。".join(parts).strip()
        if summary and not summary.endswith("。"):
            summary += "。"
        return {
            "summary": summary[:240],
            "recurring_topics": topics,
            "last_user_message_at": user_entries[-1].created_at if user_entries else "",
            "last_bot_reply_at": bot_entries[-1].created_at if bot_entries else "",
        }

    def _build_working_memory_snapshot(
        self,
        raw_entries: tuple[RawMemoryEntry, ...],
        *,
        display_name: str,
    ) -> WorkingMemorySnapshot:
        bucket = self._build_working_memory_bucket(
            [asdict(entry) for entry in raw_entries],
            display_name=display_name,
        )
        return WorkingMemorySnapshot(
            summary=str(bucket.get("summary", "") or ""),
            recurring_topics=tuple(
                str(item)
                for item in bucket.get("recurring_topics", [])
                if str(item).strip()
            ),
            last_user_message_at=str(bucket.get("last_user_message_at", "") or ""),
            last_bot_reply_at=str(bucket.get("last_bot_reply_at", "") or ""),
        )

    def _collect_topics(self, texts: Any) -> list[str]:
        scores: dict[str, float] = {}
        for index, text in enumerate(texts):
            tokens = self._extract_tokens(str(text or ""))
            weight = 1.0 + (index * 0.15)
            for token in tokens:
                scores[token] = scores.get(token, 0.0) + weight
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        return [token for token, _score in ranked[:4]]

    def _working_memory_from_bucket(self, bucket: Mapping[str, Any]) -> WorkingMemorySnapshot:
        working = bucket.get("working_memory")
        if not isinstance(working, Mapping):
            return WorkingMemorySnapshot()
        topics = working.get("recurring_topics")
        recurring_topics = tuple(str(item) for item in topics if str(item).strip()) if isinstance(topics, list) else ()
        return WorkingMemorySnapshot(
            summary=str(working.get("summary", "") or ""),
            recurring_topics=recurring_topics,
            last_user_message_at=str(working.get("last_user_message_at", "") or ""),
            last_bot_reply_at=str(working.get("last_bot_reply_at", "") or ""),
        )

    def _raw_entries_from_bucket(self, bucket: Mapping[str, Any]) -> tuple[RawMemoryEntry, ...]:
        raw_memory = bucket.get("raw_memory")
        if not isinstance(raw_memory, list):
            return ()
        return tuple(self._entry_from_mapping(item) for item in raw_memory if isinstance(item, Mapping))

    def _scoped_raw_entries(
        self,
        *,
        raw_entries: tuple[RawMemoryEntry, ...],
        channel_id: int,
        guild_id: int | None,
        scope_key: str,
    ) -> tuple[RawMemoryEntry, ...]:
        normalized_scope_key = self._resolve_scope_key(
            scope_key=scope_key,
            guild_id=guild_id,
            channel_id=channel_id,
        )
        normalized_guild_id = int(guild_id or 0)
        scoped_entries: list[RawMemoryEntry] = []
        for entry in raw_entries:
            if normalized_scope_key:
                if entry.scope_key != normalized_scope_key:
                    continue
            if entry.channel_id != channel_id:
                continue
            if normalized_guild_id > 0 and entry.guild_id != normalized_guild_id:
                continue
            scoped_entries.append(entry)
        return tuple(scoped_entries)

    def _entry_from_mapping(self, item: Mapping[str, Any]) -> RawMemoryEntry:
        return RawMemoryEntry(
            speaker=str(item.get("speaker", "") or ""),
            speaker_name=str(item.get("speaker_name", "") or ""),
            text=self._normalize_text(str(item.get("text", "") or "")),
            channel_id=int(item.get("channel_id", 0) or 0),
            guild_id=int(item.get("guild_id", 0) or 0),
            scope_key=str(item.get("scope_key", "") or ""),
            created_at=str(item.get("created_at", "") or ""),
            message_id=self._coerce_optional_int(item.get("message_id")),
            reply_to_message_id=self._coerce_optional_int(item.get("reply_to_message_id")),
            purpose=str(item.get("purpose", "") or ""),
            response_mode=str(item.get("response_mode", "") or ""),
        )

    def _normalize_user_bucket(self, raw: object) -> dict[str, Any] | None:
        if not isinstance(raw, Mapping):
            return None
        bucket = self._default_user_bucket()
        bucket["display_name"] = str(raw.get("display_name", "") or "")
        raw_memory = raw.get("raw_memory")
        if isinstance(raw_memory, list):
            bucket["raw_memory"] = [dict(item) for item in raw_memory if isinstance(item, Mapping)]
        working_memory = raw.get("working_memory")
        if isinstance(working_memory, Mapping):
            bucket["working_memory"] = dict(working_memory)
        return bucket

    def _default_user_bucket(self) -> dict[str, Any]:
        return {
            "display_name": "",
            "raw_memory": [],
            "working_memory": {
                "summary": "",
                "recurring_topics": [],
                "last_user_message_at": "",
                "last_bot_reply_at": "",
            },
        }

    def _default_payload(self) -> dict[str, Any]:
        return {
            "version": 2,
            "updated_at": "",
            "users": {},
        }

    def _load_payload(self) -> dict[str, Any]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return self._default_payload()
        except OSError:
            self.logger.exception("[talk_memory] failed to read path=%s", self.path)
            return self._default_payload()
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError:
            backup_corrupt_json_file(self.path)
            self.logger.warning("[talk_memory] corrupted json moved path=%s", self.path)
            return self._default_payload()
        if not isinstance(loaded, Mapping):
            backup_corrupt_json_file(self.path)
            self.logger.warning("[talk_memory] invalid json root moved path=%s", self.path)
            return self._default_payload()
        payload = self._default_payload()
        payload.update(dict(loaded))
        users = payload.get("users")
        if not isinstance(users, Mapping):
            payload["users"] = {}
        else:
            normalized_users: dict[str, Any] = {}
            for key, value in users.items():
                if not isinstance(key, str):
                    continue
                bucket = self._normalize_user_bucket(value)
                if bucket is not None:
                    normalized_users[key] = bucket
            payload["users"] = normalized_users
        return payload

    def _save_payload(self, payload: Mapping[str, Any]) -> None:
        tmp_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(self.path)

    @staticmethod
    def _normalize_text(text: str) -> str:
        normalized = " ".join((text or "").split())
        return normalized[:400]

    @staticmethod
    def _clip(text: str, max_chars: int) -> str:
        normalized = " ".join((text or "").split())
        if len(normalized) <= max_chars:
            return normalized
        return normalized[: max_chars - 1] + "…"

    @staticmethod
    def _coerce_optional_int(value: object) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None

    @staticmethod
    def _extract_tokens(text: str) -> tuple[str, ...]:
        tokens = []
        for token in _TOKEN_RE.findall(str(text or "").lower()):
            if token in _STOPWORDS:
                continue
            tokens.append(token)
        return tuple(tokens)

    @staticmethod
    def _isoformat(value: dt.datetime) -> str:
        current = value
        if current.tzinfo is None:
            current = current.replace(tzinfo=dt.timezone.utc)
        return current.astimezone(dt.timezone.utc).isoformat()

    @classmethod
    def talk_scope_key(
        cls,
        *,
        channel_id: int,
        guild_id: int | None = None,
        talk_scope: str = "conversation",
    ) -> str:
        normalized_channel_id = int(channel_id or 0)
        if normalized_channel_id <= 0:
            return ""
        normalized_scope = " ".join((talk_scope or "conversation").split()) or "conversation"
        normalized_guild_id = int(guild_id or 0)
        if normalized_guild_id > 0:
            return (
                f"talk:{normalized_scope}:guild:{normalized_guild_id}:"
                f"channel:{normalized_channel_id}"
            )
        return f"talk:{normalized_scope}:channel:{normalized_channel_id}"

    @classmethod
    def _resolve_scope_key(
        cls,
        *,
        scope_key: str,
        guild_id: int | None,
        channel_id: int,
    ) -> str:
        normalized_scope_key = " ".join((scope_key or "").split())
        if normalized_scope_key:
            return normalized_scope_key
        return cls.talk_scope_key(channel_id=channel_id, guild_id=guild_id)
