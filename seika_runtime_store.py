from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from json_state_backup import JsonStateFileTooLargeError, backup_corrupt_json_file, read_json_state_text
from sensitive_masking import mask_sensitive_ids


POLICY_FEATURES = (
    "join",
    "starter",
    "x_link_translation",
    "link_translation",
    "x_feed",
    "pixiv_feed",
    "youtube_feed",
    "cover_feed",
    "apple_newsroom_feed",
    "white_house_feed",
    "openai_release_feed",
    "zzz_redemption",
)
CODEX_OUTPUT_MODES = {"stream", "final-only"}


@dataclass(frozen=True)
class AuditEntry:
    timestamp: str
    user_id: int
    command: str
    result: str
    detail: str


class SeikaRuntimeStore:
    def __init__(
        self,
        *,
        path: str,
        feature_names: list[str] | tuple[str, ...],
        corrupt_pause_mode: str,
        audit_max_entries: int,
        logger: logging.Logger | None = None,
    ) -> None:
        self.logger = logger or logging.getLogger(__name__)
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.feature_names = tuple(sorted({name for name in feature_names if name}))
        self.corrupt_pause_mode = corrupt_pause_mode if corrupt_pause_mode in {
            "all-paused",
            "all-running",
        } else "all-paused"
        self.audit_max_entries = max(1, int(audit_max_entries))
        self.warning = ""
        self.pause_state_restored = False
        self._payload = self._load_payload()

    def _default_payload(self) -> dict[str, Any]:
        return {
            "manual_paused_features": {},
            "channel_policies": {},
            "audit_log": [],
        }

    def _backup_corrupt_file(self) -> None:
        backup_path = backup_corrupt_json_file(self.path)
        if backup_path is None:
            return
        self.warning = f"corrupted_runtime_state_backup={backup_path.name}"
        self.logger.warning(
            "[runtime_store] corrupted state moved path=%s backup=%s",
            self.path,
            backup_path,
        )

    def _load_payload(self) -> dict[str, Any]:
        try:
            raw = read_json_state_text(self.path)
        except FileNotFoundError:
            return self._default_payload()
        except OSError:
            return self._default_payload()
        except (UnicodeDecodeError, JsonStateFileTooLargeError):
            self._backup_corrupt_file()
            return self._default_payload()
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError:
            self._backup_corrupt_file()
            return self._default_payload()
        if not isinstance(loaded, dict):
            self._backup_corrupt_file()
            return self._default_payload()
        payload = self._default_payload()
        payload["manual_paused_features"] = self._normalize_manual_paused(
            loaded.get("manual_paused_features")
        )
        payload["channel_policies"] = self._normalize_channel_policies(
            loaded.get("channel_policies")
        )
        payload["audit_log"] = self._normalize_audit_log(loaded.get("audit_log"))
        return payload

    def _save(self) -> None:
        tmp_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        tmp_path.write_text(
            json.dumps(self._payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        tmp_path.replace(self.path)

    def _normalize_manual_paused(self, raw: object) -> dict[str, bool]:
        if not isinstance(raw, dict):
            return {}
        normalized: dict[str, bool] = {}
        for feature, paused in raw.items():
            if feature not in self.feature_names:
                continue
            normalized[str(feature)] = bool(paused)
        return normalized

    def _normalize_channel_policies(self, raw: object) -> dict[str, dict[str, object]]:
        if not isinstance(raw, dict):
            return {}
        normalized: dict[str, dict[str, object]] = {}
        for raw_channel_id, raw_policy in raw.items():
            if not isinstance(raw_channel_id, str) or not raw_channel_id.isdigit():
                continue
            if not isinstance(raw_policy, dict):
                continue
            policy: dict[str, object] = {}
            for feature in POLICY_FEATURES:
                value = raw_policy.get(feature)
                if isinstance(value, bool):
                    policy[feature] = value
            output_mode = raw_policy.get("codex_output_mode")
            if isinstance(output_mode, str) and output_mode in CODEX_OUTPUT_MODES:
                policy["codex_output_mode"] = output_mode
            if policy:
                normalized[raw_channel_id] = policy
        return normalized

    def _normalize_audit_log(self, raw: object) -> list[dict[str, object]]:
        if not isinstance(raw, list):
            return []
        entries: list[dict[str, object]] = []
        for item in raw[-self.audit_max_entries :]:
            if not isinstance(item, dict):
                continue
            timestamp = str(item.get("timestamp", "") or "").strip()
            command = str(item.get("command", "") or "").strip()
            result = str(item.get("result", "") or "").strip()
            detail = str(item.get("detail", "") or "").strip()
            try:
                user_id = int(item.get("user_id", 0) or 0)
            except (TypeError, ValueError):
                user_id = 0
            if not timestamp or not command:
                continue
            entries.append(
                {
                    "timestamp": timestamp,
                    "user_id": user_id,
                    "command": command,
                    "result": result,
                    "detail": detail,
                }
            )
        return entries

    def restore_feature_paused(self, defaults: dict[str, bool]) -> dict[str, bool]:
        restored = dict(defaults)
        manual_paused = dict(self._payload.get("manual_paused_features", {}))
        if manual_paused:
            self.pause_state_restored = True
            for feature in self.feature_names:
                if feature in manual_paused:
                    restored[feature] = bool(manual_paused[feature])
            return restored
        if self.warning and self.corrupt_pause_mode == "all-paused":
            self.pause_state_restored = True
            for feature in self.feature_names:
                restored[feature] = True
        return restored

    def set_feature_paused(self, feature: str, paused: bool) -> None:
        if feature not in self.feature_names:
            return
        manual_paused = dict(self._payload.get("manual_paused_features", {}))
        manual_paused[feature] = bool(paused)
        self._payload["manual_paused_features"] = manual_paused
        self._save()

    def get_channel_policy(self, channel_id: int) -> dict[str, object]:
        return dict(self._payload.get("channel_policies", {}).get(str(channel_id), {}))

    def channel_feature_enabled(self, channel_id: int, feature: str) -> bool | None:
        policy = self.get_channel_policy(channel_id)
        value = policy.get(feature)
        return value if isinstance(value, bool) else None

    def codex_output_mode(self, channel_id: int) -> str | None:
        policy = self.get_channel_policy(channel_id)
        value = policy.get("codex_output_mode")
        if isinstance(value, str) and value in CODEX_OUTPUT_MODES:
            return value
        return None

    def set_channel_policy(
        self,
        *,
        channel_id: int,
        feature: str,
        enabled: bool | None = None,
        codex_output_mode: str | None = None,
    ) -> None:
        channel_key = str(channel_id)
        policies = dict(self._payload.get("channel_policies", {}))
        channel_policy = dict(policies.get(channel_key, {}))
        if feature == "codex_output_mode":
            if codex_output_mode in CODEX_OUTPUT_MODES:
                channel_policy["codex_output_mode"] = codex_output_mode
        elif feature in POLICY_FEATURES and enabled is not None:
            channel_policy[feature] = bool(enabled)
        if channel_policy:
            policies[channel_key] = channel_policy
        else:
            policies.pop(channel_key, None)
        self._payload["channel_policies"] = policies
        self._save()

    def clear_channel_policy(self, *, channel_id: int, feature: str | None = None) -> None:
        channel_key = str(channel_id)
        policies = dict(self._payload.get("channel_policies", {}))
        if channel_key not in policies:
            return
        if not feature:
            policies.pop(channel_key, None)
        else:
            channel_policy = dict(policies.get(channel_key, {}))
            channel_policy.pop(feature, None)
            if channel_policy:
                policies[channel_key] = channel_policy
            else:
                policies.pop(channel_key, None)
        self._payload["channel_policies"] = policies
        self._save()

    def append_audit_entry(
        self,
        *,
        user_id: int,
        command: str,
        result: str,
        detail: str = "",
    ) -> None:
        entries = list(self._payload.get("audit_log", []))
        entries.append(
            {
                "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                "user_id": int(user_id),
                "command": mask_sensitive_ids(command),
                "result": mask_sensitive_ids(result),
                "detail": mask_sensitive_ids(detail),
            }
        )
        self._payload["audit_log"] = entries[-self.audit_max_entries :]
        self._save()

    def recent_audit_entries(self, limit: int) -> list[AuditEntry]:
        items = list(self._payload.get("audit_log", []))[-max(1, limit) :]
        result: list[AuditEntry] = []
        for item in reversed(items):
            result.append(
                AuditEntry(
                    timestamp=str(item.get("timestamp", "")),
                    user_id=int(item.get("user_id", 0) or 0),
                    command=str(item.get("command", "")),
                    result=str(item.get("result", "")),
                    detail=str(item.get("detail", "")),
                )
            )
        return result

    def policy_channel_count(self) -> int:
        return len(self._payload.get("channel_policies", {}))
