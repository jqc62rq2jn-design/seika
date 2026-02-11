from __future__ import annotations


_TRUTHY = {"1", "true", "yes", "on"}
_LEADER_ELIGIBLE_ROLES = {"active", "standby"}


def normalize_instance_role(raw_role: str) -> str:
    role = (raw_role or "").strip().lower()
    if not role:
        return "legacy"
    return role


def resolve_leader_eligibility(*, instance_role: str, env_override: str | None) -> bool:
    override = (env_override or "").strip().lower()
    if override:
        return override in _TRUTHY
    return instance_role in _LEADER_ELIGIBLE_ROLES
