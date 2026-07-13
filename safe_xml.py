from __future__ import annotations

import importlib.metadata
import pyexpat
import xml.etree.ElementTree as StdlibElementTree
from dataclasses import dataclass
from functools import lru_cache

try:
    from defusedxml import ElementTree as DefusedElementTree
    from defusedxml.common import DTDForbidden, DefusedXmlException, EntitiesForbidden
except (ImportError, ModuleNotFoundError):
    DefusedElementTree = None

    class DefusedXmlException(Exception):
        pass

    class DTDForbidden(DefusedXmlException):
        pass

    class EntitiesForbidden(DefusedXmlException):
        pass


MAX_REMOTE_XML_CHARS = 8 * 1024 * 1024
MAX_REMOTE_XML_TOKEN_CHARS = 256 * 1024
_XML_TOKEN_DELIMITERS = frozenset("<>&;=/\"' \t\r\n")


class UnsafeRemoteXMLRuntimeError(RuntimeError):
    pass


class RemoteXMLSecurityError(StdlibElementTree.ParseError):
    pass


@dataclass(frozen=True)
class RemoteXMLRuntimeStatus:
    safe: bool
    parser_name: str
    parser_version: str
    expat_version: str
    detail: str


def _defusedxml_version() -> str:
    try:
        return importlib.metadata.version("defusedxml")
    except importlib.metadata.PackageNotFoundError:
        return "missing"


def _validate_xml_bounds(xml_text: str) -> None:
    if len(xml_text) > MAX_REMOTE_XML_CHARS:
        raise RemoteXMLSecurityError("remote XML document exceeds the character limit")

    token_chars = 0
    for character in xml_text:
        if character in _XML_TOKEN_DELIMITERS:
            token_chars = 0
            continue
        token_chars += 1
        if token_chars > MAX_REMOTE_XML_TOKEN_CHARS:
            raise RemoteXMLSecurityError("remote XML contains an oversized lexical token")


@lru_cache(maxsize=1)
def get_remote_xml_runtime_status() -> RemoteXMLRuntimeStatus:
    parser_version = _defusedxml_version()
    expat_version = str(getattr(pyexpat, "EXPAT_VERSION", "unknown"))
    if DefusedElementTree is None:
        return RemoteXMLRuntimeStatus(
            safe=False,
            parser_name="defusedxml.ElementTree",
            parser_version=parser_version,
            expat_version=expat_version,
            detail="defusedxml is unavailable",
        )

    try:
        DefusedElementTree.fromstring(
            "<!DOCTYPE root><root/>",
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except DTDForbidden:
        pass
    except Exception as exc:
        return RemoteXMLRuntimeStatus(
            safe=False,
            parser_name="defusedxml.ElementTree",
            parser_version=parser_version,
            expat_version=expat_version,
            detail=f"DOCTYPE protection self-test failed: {type(exc).__name__}",
        )
    else:
        return RemoteXMLRuntimeStatus(
            safe=False,
            parser_name="defusedxml.ElementTree",
            parser_version=parser_version,
            expat_version=expat_version,
            detail="DOCTYPE protection self-test allowed a DTD",
        )

    try:
        DefusedElementTree.fromstring(
            '<!DOCTYPE root [<!ENTITY value "expanded">]><root>&value;</root>',
            forbid_dtd=False,
            forbid_entities=True,
            forbid_external=True,
        )
    except EntitiesForbidden:
        pass
    except Exception as exc:
        return RemoteXMLRuntimeStatus(
            safe=False,
            parser_name="defusedxml.ElementTree",
            parser_version=parser_version,
            expat_version=expat_version,
            detail=f"entity protection self-test failed: {type(exc).__name__}",
        )
    else:
        return RemoteXMLRuntimeStatus(
            safe=False,
            parser_name="defusedxml.ElementTree",
            parser_version=parser_version,
            expat_version=expat_version,
            detail="entity protection self-test allowed an entity declaration",
        )

    try:
        _validate_xml_bounds("x" * (MAX_REMOTE_XML_TOKEN_CHARS + 1))
    except RemoteXMLSecurityError:
        pass
    else:
        return RemoteXMLRuntimeStatus(
            safe=False,
            parser_name="defusedxml.ElementTree",
            parser_version=parser_version,
            expat_version=expat_version,
            detail="lexical token bound self-test failed",
        )

    return RemoteXMLRuntimeStatus(
        safe=True,
        parser_name="defusedxml.ElementTree",
        parser_version=parser_version,
        expat_version=expat_version,
        detail="DTD/entities/external references forbidden; document and token bounds active",
    )


def ensure_remote_xml_parser_safe() -> None:
    status = get_remote_xml_runtime_status()
    if not status.safe:
        raise UnsafeRemoteXMLRuntimeError(status.detail)


def parse_remote_xml(xml_text: str) -> StdlibElementTree.Element:
    ensure_remote_xml_parser_safe()
    if not isinstance(xml_text, str):
        raise RemoteXMLSecurityError("remote XML must be text")
    _validate_xml_bounds(xml_text)
    try:
        return DefusedElementTree.fromstring(
            xml_text,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except DefusedXmlException as exc:
        raise RemoteXMLSecurityError("remote XML contains forbidden DTD or entity content") from exc


__all__ = [
    "MAX_REMOTE_XML_CHARS",
    "MAX_REMOTE_XML_TOKEN_CHARS",
    "RemoteXMLRuntimeStatus",
    "RemoteXMLSecurityError",
    "UnsafeRemoteXMLRuntimeError",
    "ensure_remote_xml_parser_safe",
    "get_remote_xml_runtime_status",
    "parse_remote_xml",
]
