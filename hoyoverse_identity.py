from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


HOYOVERSE_UID_MASK = "[uid_masked]"
HOYOVERSE_NICKNAME_MASK = "[nickname_masked]"
HOYOVERSE_ORDER_REFERENCE_MASK = "[order_reference_masked]"
_UID_PATTERN = re.compile(r"^[0-9]{6,12}$")
_LABELED_UID_PATTERN = re.compile(
    r"(?:\bUID|User\s*ID|ユーザーID)\s*[:：]?\s*([0-9]{6,12})(?![0-9])",
    re.IGNORECASE,
)
_UNLABELED_UID_PATTERN = re.compile(r"(?<![0-9])([0-9]{6,12})(?![0-9])")
_NICKNAME_PATTERN = re.compile(
    r"(?:ニックネーム|Nickname|Character\s*Name)\s*[:：]?\s*([^\r\n]{1,80})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class HoyoverseAccountIdentity:
    uid: str
    nickname: str = ""


def normalize_identity_value(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value or "").split())


def validate_expected_hoyoverse_identity(
    *,
    expected_uid: str,
    expected_nickname: str = "",
) -> HoyoverseAccountIdentity:
    uid = normalize_identity_value(expected_uid)
    nickname = normalize_identity_value(expected_nickname)
    if not _UID_PATTERN.fullmatch(uid):
        raise ValueError(
            "macOS Keychain `seika-hoyoverse` の `expected_uid` に "
            "6〜12桁のUIDを設定してください。"
        )
    return HoyoverseAccountIdentity(uid=uid, nickname=nickname)


def extract_hoyoverse_account_identity(
    text: str,
    *,
    allow_unlabeled_uid: bool = False,
) -> HoyoverseAccountIdentity | None:
    normalized = unicodedata.normalize("NFKC", text or "")
    uid_matches = list(dict.fromkeys(_LABELED_UID_PATTERN.findall(normalized)))
    if not uid_matches and allow_unlabeled_uid:
        uid_matches = list(dict.fromkeys(_UNLABELED_UID_PATTERN.findall(normalized)))
    if len(uid_matches) != 1:
        return None

    nickname_match = _NICKNAME_PATTERN.search(normalized)
    nickname = normalize_identity_value(nickname_match.group(1)) if nickname_match else ""
    return HoyoverseAccountIdentity(uid=uid_matches[0], nickname=nickname)


def hoyoverse_identity_matches(
    actual: HoyoverseAccountIdentity | None,
    expected: HoyoverseAccountIdentity,
) -> bool:
    if actual is None or actual.uid != expected.uid:
        return False
    if expected.nickname and normalize_identity_value(actual.nickname) != expected.nickname:
        return False
    return True
