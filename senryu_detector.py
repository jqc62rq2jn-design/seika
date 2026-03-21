from __future__ import annotations

from dataclasses import dataclass
import re

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_MENTION_RE = re.compile(r"<[@#:]!?[^>]+>")
_ALLOWED_BREAK_CHARS = set(" \t\r\n、。，．,!?！？・…〜～/\\|()（）[]【】『』「」ー-―—")
_SMALL_KANA = set("ぁぃぅぇぉゃゅょゎゕゖゝゞゟゔゎァィゥェォャュョヮヵヶヽヾ")
_COUNTED_SPECIALS = set("んッっン")
_KANA_RANGES = (
    (0x3041, 0x309F),
    (0x30A1, 0x30FF),
)


@dataclass(frozen=True)
class SenryuDetection:
    original_text: str
    display_lines: tuple[str, str, str]
    mora_lines: tuple[str, str, str]
    mora_counts: tuple[int, int, int]


@dataclass(frozen=True)
class _MoraUnit:
    text: str
    count: int


@dataclass(frozen=True)
class _Segment:
    original: str
    units: tuple[_MoraUnit, ...]



def detect_senryu(text: str) -> SenryuDetection | None:
    normalized = _normalize_message_text(text)
    if not normalized:
        return None

    line_based = _detect_line_based(normalized)
    if line_based is not None:
        return line_based

    for segment in _extract_kana_segments(normalized):
        if len(segment.units) != 17:
            continue
        display_lines = _split_display_lines(segment.units)
        if display_lines is None:
            continue
        return SenryuDetection(
            original_text=text,
            display_lines=display_lines,
            mora_lines=display_lines,
            mora_counts=(5, 7, 5),
        )
    return None



def _normalize_message_text(text: str) -> str:
    normalized = str(text or "")
    normalized = _URL_RE.sub(" ", normalized)
    normalized = _MENTION_RE.sub(" ", normalized)
    return normalized.strip()



def _detect_line_based(text: str) -> SenryuDetection | None:
    raw_lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in raw_lines if line]
    if len(lines) != 3:
        return None
    mora_lines = tuple(_kana_only(line) for line in lines)
    counts = tuple(_count_moras(line) for line in mora_lines)
    if counts != (5, 7, 5):
        return None
    return SenryuDetection(
        original_text=text,
        display_lines=(lines[0], lines[1], lines[2]),
        mora_lines=(mora_lines[0], mora_lines[1], mora_lines[2]),
        mora_counts=(5, 7, 5),
    )



def _extract_kana_segments(text: str) -> list[_Segment]:
    segments: list[_Segment] = []
    current_chars: list[str] = []
    current_units: list[_MoraUnit] = []

    def flush() -> None:
        if current_units:
            segments.append(
                _Segment(original="".join(current_chars).strip(), units=tuple(current_units))
            )
        current_chars.clear()
        current_units.clear()

    for char in text:
        if _is_kana(char) or char == "ー":
            current_chars.append(char)
            _append_mora_unit(current_units, char)
            continue
        if char in _ALLOWED_BREAK_CHARS:
            if current_units:
                current_chars.append(char)
            continue
        flush()
    flush()
    return segments



def _split_display_lines(units: tuple[_MoraUnit, ...]) -> tuple[str, str, str] | None:
    if len(units) != 17:
        return None
    first = "".join(unit.text for unit in units[:5]).strip()
    second = "".join(unit.text for unit in units[5:12]).strip()
    third = "".join(unit.text for unit in units[12:]).strip()
    if not first or not second or not third:
        return None
    return (first, second, third)



def _append_mora_unit(units: list[_MoraUnit], char: str) -> None:
    if char == "ー":
        if units:
            last = units[-1]
            units[-1] = _MoraUnit(text=f"{last.text}{char}", count=last.count)
        return
    if char in _SMALL_KANA:
        if units:
            last = units[-1]
            units[-1] = _MoraUnit(text=f"{last.text}{char}", count=last.count)
        else:
            units.append(_MoraUnit(text=char, count=1))
        return
    if char in _COUNTED_SPECIALS:
        units.append(_MoraUnit(text=char, count=1))
        return
    units.append(_MoraUnit(text=char, count=1))



def _kana_only(text: str) -> str:
    return "".join(char for char in text if _is_kana(char) or char == "ー")



def _count_moras(text: str) -> int:
    units: list[_MoraUnit] = []
    for char in text:
        _append_mora_unit(units, char)
    return sum(unit.count for unit in units)



def _is_kana(char: str) -> bool:
    code = ord(char)
    for start, end in _KANA_RANGES:
        if start <= code <= end:
            return True
    return False
