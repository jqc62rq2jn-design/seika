from __future__ import annotations

import asyncio
import logging
import platform
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

import discord

from external_command_limits import OSASCRIPT_TIMEOUT_SECONDS
from features.common import resolve_referenced_message


_INTENT_RE = re.compile(
    r"(辞書登録|単語登録|ユーザー辞書|辞書に登録|変換登録|変換候補|登録して|登録しといて)"
)
_GENERIC_REFERENCE_RE = re.compile(r"^(これ|これを|それ|それを|この語句|この単語|この内容)[、, ]*")
_QUOTE_RE = re.compile(r"[「『\"“](.+?)[」』\"”]")
_LABEL_RE = re.compile(r"(読み|よみ|語句|単語|変換語句|変換内容|変換候補|登録語句|内容)")
_SURFACE_FIRST_RE = re.compile(
    r"(?P<surface>[「『\"“].+?[」』\"”]|[^\s、,。!?]+)\s*(?:を|は)\s*"
    r"(?P<reading>[「『\"“].+?[」』\"”]|[^\s、,。!?]+)\s*(?:で|として)\s*"
    r"(?:辞書登録|単語登録|ユーザー辞書|登録)"
)
_READING_FIRST_RE = re.compile(
    r"(?P<reading>[「『\"“].+?[」』\"”]|[^\s、,。!?]+)\s*(?:で|として)\s*"
    r"(?P<surface>[「『\"“].+?[」』\"”]|[^\s、,。!?]+)\s*(?:を|は)?\s*"
    r"(?:辞書登録|単語登録|ユーザー辞書|登録)"
)
_STRIP_EDGE_CHARS = " 　\t\r\n,，.．:：;；!?！？/／()（）[]［］{}｛｝"
_TRAILING_NOISE_RE = re.compile(
    r"(?:で|として|を)?\s*(?:辞書登録|単語登録|変換登録|登録)(?:して|しといて|お願いします|頼む|お願い)?\s*$"
)
_CLIPBOARD_RESTORE_FAILURE_MARKER = "SEIKA_CLIPBOARD_RESTORE_FAILED"


class DictionaryRegistrationClipboardRestoreError(RuntimeError):
    pass


@dataclass(frozen=True)
class PreparedDictionaryRegistration:
    intent_detected: bool = False
    reading: str = ""
    surface: str = ""
    notes: tuple[str, ...] = ()

    def is_ready(self) -> bool:
        return self.intent_detected and bool(self.reading and self.surface)


@dataclass(frozen=True)
class DictionaryRegistrationResult:
    status: str
    reading: str = ""
    surface: str = ""
    detail: str = ""

    def success(self) -> bool:
        return self.status == "success"


def _normalize_text(text: str) -> str:
    return " ".join((text or "").split())


def _unwrap_token(value: str) -> str:
    normalized = _normalize_text(value).strip(_STRIP_EDGE_CHARS)
    if len(normalized) >= 2 and normalized[0] in "「『\"“" and normalized[-1] in "」』\"”":
        normalized = normalized[1:-1]
    return _normalize_text(normalized).strip(_STRIP_EDGE_CHARS)


def _cleanup_labeled_segment(text: str) -> str:
    normalized = _normalize_text(text)
    normalized = re.sub(r"^(?:は|を|:|：)\s*", "", normalized)
    normalized = _TRAILING_NOISE_RE.sub("", normalized)
    return _unwrap_token(normalized)


def _surface_from_reference(text: str) -> str:
    normalized = _normalize_text(text)
    if not normalized:
        return ""
    quotes = tuple(_unwrap_token(item) for item in _QUOTE_RE.findall(normalized))
    if quotes:
        return quotes[0]
    return normalized.strip(_STRIP_EDGE_CHARS)


def _is_generic_reference_text(text: str) -> bool:
    normalized = _normalize_text(text).strip(_STRIP_EDGE_CHARS)
    return bool(_GENERIC_REFERENCE_RE.fullmatch(normalized))


def _extract_labeled_values(text: str) -> tuple[str, str]:
    matches = list(_LABEL_RE.finditer(text or ""))
    if not matches:
        return "", ""
    reading = ""
    surface = ""
    for idx, match in enumerate(matches):
        label = match.group(1)
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        candidate = _cleanup_labeled_segment(text[start:end])
        if not candidate:
            continue
        if label in {"読み", "よみ"} and not reading:
            reading = candidate
        elif label not in {"読み", "よみ"} and not surface:
            surface = candidate
    return reading, surface


def _extract_pair_from_patterns(text: str) -> tuple[str, str]:
    for pattern in (_SURFACE_FIRST_RE, _READING_FIRST_RE):
        match = pattern.search(text or "")
        if match is None:
            continue
        return _unwrap_token(match.group("reading")), _unwrap_token(match.group("surface"))
    return "", ""


class DictionaryRegistrationClient:
    def __init__(
        self,
        *,
        logger: logging.Logger | None = None,
        platform_system: Callable[[], str] | None = None,
        osascript_runner: Callable[[str], str] | None = None,
    ) -> None:
        self.logger = logger or logging.getLogger(__name__)
        self._platform_system = platform_system or platform.system
        self._osascript_runner = osascript_runner or self._run_osascript

    async def prepare_request_for_message(
        self,
        message: discord.Message,
        *,
        prompt_text: str,
    ) -> PreparedDictionaryRegistration:
        message_text = _normalize_text(prompt_text)
        if not _INTENT_RE.search(message_text):
            return PreparedDictionaryRegistration()

        referenced_text = ""
        referenced_message = await resolve_referenced_message(message)
        if referenced_message is not None:
            referenced_text = _surface_from_reference(
                str(getattr(referenced_message, "content", "") or "")
            )

        reading, surface = _extract_labeled_values(message_text)
        if not (reading and surface):
            pattern_reading, pattern_surface = _extract_pair_from_patterns(message_text)
            reading = reading or pattern_reading
            surface = surface or pattern_surface

        quoted_values = tuple(_unwrap_token(item) for item in _QUOTE_RE.findall(message_text))
        if not surface and quoted_values:
            if reading and reading != quoted_values[0]:
                surface = quoted_values[0]
            elif len(quoted_values) >= 2:
                surface = quoted_values[0]
                reading = reading or quoted_values[1]
        if (
            not reading
            and len(quoted_values) == 1
            and referenced_text
            and _GENERIC_REFERENCE_RE.search(message_text)
        ):
            reading = quoted_values[0]
        if not reading and len(quoted_values) >= 2 and surface == quoted_values[0]:
            reading = quoted_values[1]

        if surface and _is_generic_reference_text(surface) and referenced_text:
            surface = referenced_text

        if not surface and referenced_text and _GENERIC_REFERENCE_RE.search(message_text):
            surface = referenced_text

        notes: list[str] = []
        if not reading:
            notes.append("読みが足りない")
        if not surface:
            notes.append("語句が足りない")
        return PreparedDictionaryRegistration(
            intent_detected=True,
            reading=_unwrap_token(reading),
            surface=_unwrap_token(surface),
            notes=tuple(notes),
        )

    async def register_prepared_request(
        self,
        request: PreparedDictionaryRegistration,
    ) -> DictionaryRegistrationResult:
        if not request.intent_detected:
            return DictionaryRegistrationResult(status="ignored")
        if not request.is_ready():
            return DictionaryRegistrationResult(
                status="needs_clarification",
                reading=request.reading,
                surface=request.surface,
                detail="読みと語句の両方が必要",
            )
        return await asyncio.to_thread(
            self._register_entry_sync,
            request.reading,
            request.surface,
        )

    def _register_entry_sync(self, reading: str, surface: str) -> DictionaryRegistrationResult:
        if self._platform_system() != "Darwin":
            return DictionaryRegistrationResult(
                status="unsupported",
                reading=reading,
                surface=surface,
                detail="macOS以外では辞書登録できない",
            )
        try:
            modal_open = self._text_replacements_modal_open()
            if not modal_open:
                self._ensure_text_replacements_modal()
            self._submit_entry(reading=reading, surface=surface)
            self._close_modal()
        except DictionaryRegistrationClipboardRestoreError:
            self.logger.exception(
                "[dictionary_registration] clipboard restore failed reading=%s surface=%s",
                reading,
                surface,
            )
            return DictionaryRegistrationResult(
                status="failed",
                reading=reading,
                surface=surface,
                detail="clipboard_restore_failed",
            )
        except Exception as exc:
            self.logger.exception(
                "[dictionary_registration] UI operation failed reading=%s surface=%s",
                reading,
                surface,
            )
            return DictionaryRegistrationResult(
                status="failed",
                reading=reading,
                surface=surface,
                detail=f"ui_operation_failed:{type(exc).__name__}",
            )
        return DictionaryRegistrationResult(
            status="success",
            reading=reading,
            surface=surface,
        )

    def _text_replacements_modal_open(self) -> bool:
        script = """
tell application "System Events"
  tell process "System Settings"
    set frontmost to true
    try
      if exists sheet 1 of front window then
        return "true"
      end if
    on error
      return "false"
    end try
    return "false"
  end tell
end tell
"""
        return self._osascript_runner(script).strip().lower() == "true"

    def _ensure_text_replacements_modal(self) -> None:
        script = """
tell application "System Settings"
  reveal anchor "TextReplacements" of pane id "com.apple.Keyboard-Settings.extension"
  activate
  delay 0.6
end tell
"""
        self._osascript_runner(script)

    def _submit_entry(self, *, reading: str, surface: str) -> None:
        safe_reading = reading.replace("\\", "\\\\").replace("\"", "\\\"")
        safe_surface = surface.replace("\\", "\\\\").replace("\"", "\\\"")
        script = f"""
tell application "System Events"
  tell process "System Settings"
    set frontmost to true
    delay 0.3
    set grp to UI element 1 of UI element 1 of UI element 1 of sheet 1 of front window
    click button 1 of grp
    delay 0.3
    set clipboardCaptured to false
    set originalClipboard to missing value
    try
      set originalClipboard to the clipboard
      set clipboardCaptured to true
      set the clipboard to "{safe_reading}"
      keystroke "v" using command down
      delay 0.1
      key code 48
      delay 0.1
      set the clipboard to "{safe_surface}"
      keystroke "v" using command down
      delay 0.1
      key code 36
      delay 0.3
    on error originalErrorMessage number originalErrorNumber
      if clipboardCaptured then
        try
          set the clipboard to originalClipboard
        on error restoreErrorMessage number restoreErrorNumber
          error "{_CLIPBOARD_RESTORE_FAILURE_MARKER}" number restoreErrorNumber
        end try
      end if
      error originalErrorMessage number originalErrorNumber
    end try
    try
      set the clipboard to originalClipboard
    on error restoreErrorMessage number restoreErrorNumber
      error "{_CLIPBOARD_RESTORE_FAILURE_MARKER}" number restoreErrorNumber
    end try
  end tell
end tell
"""
        try:
            self._osascript_runner(script)
        except Exception as exc:
            error_parts = [str(exc)]
            for attribute in ("stderr", "stdout"):
                value = getattr(exc, attribute, None)
                if value:
                    error_parts.append(str(value))
            if _CLIPBOARD_RESTORE_FAILURE_MARKER in "\n".join(error_parts):
                raise DictionaryRegistrationClipboardRestoreError(
                    "clipboard restoration failed"
                ) from exc
            raise

    def _close_modal(self) -> None:
        script = """
tell application "System Events"
  tell process "System Settings"
    set frontmost to true
    delay 0.2
    click UI element 2 of UI element 1 of sheet 1 of front window
    delay 0.2
  end tell
end tell
"""
        self._osascript_runner(script)

    @staticmethod
    def _run_osascript(script: str) -> str:
        completed = subprocess.run(
            ["/usr/bin/osascript", "-"],
            input=script,
            text=True,
            capture_output=True,
            check=True,
            timeout=OSASCRIPT_TIMEOUT_SECONDS,
        )
        return str(completed.stdout or "").strip()
