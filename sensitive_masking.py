from __future__ import annotations

import ipaddress
import logging
import os
import re
from collections.abc import Mapping

MASK_TOKEN = "[id_masked]"
SECRET_MASK_TOKEN = "[secret_masked]"
EMAIL_MASK_TOKEN = "[email_masked]"
IP_MASK_TOKEN = "[ip_masked]"
PRIVATE_KEY_MASK_TOKEN = "[private_key_masked]"

_KEYED_ID_PATTERN = re.compile(
    r"(?i)\b((?:user|channel|guild|thread|message|role|member|operator)_id\s*[:=]\s*)(\d{15,20})\b"
)
_SCOPED_ID_PATTERN = re.compile(
    r"(?i)\b((?:user|channel|guild|thread|message|role|member|operator)\s*:\s*)(\d{15,20})\b"
)
_DISCORD_MENTION_PATTERN = re.compile(r"<([@#][!&]?)(\d{15,20})>")
_BARE_ID_PATTERN = re.compile(r"(?<!\d)(\d{15,20})(?!\d)")
_PRIVATE_KEY_BLOCK_PATTERN = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
)
_AUTH_BEARER_PATTERN = re.compile(r"(?i)\b(Bearer\s+)([A-Za-z0-9._~+/=-]{10,})")
_QUERY_SECRET_PATTERN = re.compile(
    r"(?i)([?&](?:token|access_token|refresh_token|id_token|api_key|apikey|key|secret|password)=)([^&#\s]+)"
)
_SECRET_KEY_NAME = (
    r"(?:[A-Za-z0-9]+[_-])*"
    r"(?:api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|auth[_-]?token|"
    r"client[_-]?secret|token|secret|password|passwd|key)"
)
_SECRET_ENV_NAME_PATTERN = re.compile(rf"(?i)^{_SECRET_KEY_NAME}$")
_QUOTED_KEY_VALUE_SECRET_PATTERN = re.compile(
    rf"""(?isx)
    (?P<prefix>
        (?<![A-Za-z0-9_-])
        ["']?{_SECRET_KEY_NAME}["']?
        \s*[:=]\s*
    )
    (?P<quote>["'])
    (?P<value>(?:\\.|(?!(?P=quote)).)*)
    (?P=quote)
    """
)
_UNQUOTED_KEY_VALUE_SECRET_PATTERN = re.compile(
    rf"""(?imx)
    (?P<prefix>
        (?<![A-Za-z0-9_-])
        ["']?{_SECRET_KEY_NAME}["']?
        \s*[:=]\s*
    )
    (?P<value>
        (?!\s*["'])
        .*?
    )
    (?=
        \s+(?=["']?[A-Za-z_][A-Za-z0-9_-]*["']?\s*[:=])
        | [,;&}}\]]
        | \r?$
    )
    """
)
_BASIC_AUTH_URL_PATTERN = re.compile(r"(https?://[^/\s:@]+:)([^/\s@]+)(@)")
_KNOWN_TOKEN_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[aboprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
)
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IPV4_PATTERN = re.compile(
    r"\b(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}\b"
)


_IPV6_CANDIDATE = re.compile(
    r"(?<![\w:])(?=[\da-f:.]{0,39}:)[\da-f:.]{2,46}(?![\w:])", re.IGNORECASE
)


def _mask_ipv6(match: re.Match[str]) -> str:
    candidate = match[0].rstrip(".")
    if candidate.count(":") < 2:
        return match[0]
    try:
        ipaddress.IPv6Address(candidate)
    except ValueError:
        return match[0]
    return IP_MASK_TOKEN + match[0][len(candidate):]


def _mask_quoted_key_value_secret(match: re.Match[str]) -> str:
    quote = match.group("quote")
    return f"{match.group('prefix')}{quote}{SECRET_MASK_TOKEN}{quote}"


def mask_sensitive_ids(text: str) -> str:
    if not text:
        return text

    masked = _PRIVATE_KEY_BLOCK_PATTERN.sub(PRIVATE_KEY_MASK_TOKEN, text)
    masked = _AUTH_BEARER_PATTERN.sub(rf"\1{SECRET_MASK_TOKEN}", masked)
    masked = _QUERY_SECRET_PATTERN.sub(rf"\1{SECRET_MASK_TOKEN}", masked)
    masked = _QUOTED_KEY_VALUE_SECRET_PATTERN.sub(_mask_quoted_key_value_secret, masked)
    masked = _UNQUOTED_KEY_VALUE_SECRET_PATTERN.sub(rf"\g<prefix>{SECRET_MASK_TOKEN}", masked)
    masked = _BASIC_AUTH_URL_PATTERN.sub(rf"\1{SECRET_MASK_TOKEN}\3", masked)
    for token_pattern in _KNOWN_TOKEN_PATTERNS:
        masked = token_pattern.sub(SECRET_MASK_TOKEN, masked)

    masked = _EMAIL_PATTERN.sub(EMAIL_MASK_TOKEN, masked)
    masked = _IPV6_CANDIDATE.sub(_mask_ipv6, masked)
    masked = _IPV4_PATTERN.sub(IP_MASK_TOKEN, masked)

    masked = _KEYED_ID_PATTERN.sub(rf"\1{MASK_TOKEN}", masked)
    masked = _SCOPED_ID_PATTERN.sub(rf"\1{MASK_TOKEN}", masked)
    masked = _DISCORD_MENTION_PATTERN.sub(rf"<\1{MASK_TOKEN}>", masked)
    masked = _BARE_ID_PATTERN.sub(MASK_TOKEN, masked)
    return masked


def mask_sensitive_output(
    text: str,
    *,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Mask structured secrets plus exact secret values known to the runtime."""
    # Match the complete secret before generic ID/IP replacements can split it.
    masked = text
    source = os.environ if environ is None else environ
    secret_values = {
        str(value).strip()
        for key, value in source.items()
        if _SECRET_ENV_NAME_PATTERN.fullmatch(str(key or ""))
        and len(str(value).strip()) >= 8
    }
    for secret_value in sorted(secret_values, key=len, reverse=True):
        masked = masked.replace(secret_value, SECRET_MASK_TOKEN)
    return mask_sensitive_ids(masked)


class MaskedLogFormatter(logging.Formatter):
    """Redact after %-substitution and exception/stack rendering, before the stream."""

    def format(self, record: logging.LogRecord) -> str:
        return mask_sensitive_output(super().format(record))
