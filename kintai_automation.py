from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Literal, Mapping
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from json_state_backup import JSON_STATE_MAX_BYTES, JsonStateFileTooLargeError, read_json_state_text


_ALLOWED_DIALOG_MESSAGES = {
    "休憩時間が0分、もしくは未入力となっていますが、よろしいでしょうか？",
    "深夜休憩が100分以上となっています。深夜休憩の入力に間違いはありませんか？",
    "メール送信処理を行いました。",
}

_ALLOWED_URL_PREFIXES = (
    "https://e-timecard.ne.jp/s/EPPLGN01/staff/",
    "https://e-timecard.ne.jp/s/EPPLGN01/login/",
    # 基本情報選択（ログイン後のタブ遷移で表示される）
    "https://e-timecard.ne.jp/s/EPSINP01/",
    # 日々申請画面（環境/導線によって EPSINP01 配下に遷移することがある）
    "https://e-timecard.ne.jp/s/EPSINP01/dailyApply/",
    # 締め申請（締め勤怠）画面
    "https://e-timecard.ne.jp/s/EPSINP01/closetermApply/",
    # 日々申請（タブ遷移先として出る）
    "https://e-timecard.ne.jp/s/EPSINP02/",
    "https://e-timecard.ne.jp/s/EPSINP02/prev/",
    "https://e-timecard.ne.jp/s/EPSINP02/next/",
    "https://e-timecard.ne.jp/s/EPSINP02/apply/",
    # 締め申請（タブ遷移先。GET直叩きではなく commonSubmit による POST 遷移になる）
    "https://e-timecard.ne.jp/s/EPSINP03/",
    # 締め承認申請後のメール送信選択画面
    "https://e-timecard.ne.jp/s/EPSINP03/cloApply/",
    # 申請取消など（画面遷移先として出る可能性がある）
    "https://e-timecard.ne.jp/s/EPSINP03/pullBack/",
    "https://e-timecard.ne.jp/s/EPSINP04/",
)

_DATE_LABEL_PATTERN = re.compile(r"(\d{1,2})月\s*(\d{1,2})日")
_CLOSETERM_MONTH_LABEL_PATTERN = re.compile(r"(\d{4})年\s*(\d{1,2})月")
_FULL_DATE_TOKEN_PATTERN = re.compile(r"(\d{4})\s*[/-年]\s*(\d{1,2})\s*[/-月]\s*(\d{1,2})\s*日?")
_MONTH_DAY_TOKEN_PATTERN = re.compile(r"(\d{1,2})\s*[/-月]\s*(\d{1,2})\s*日?")


class KintaiAutomationError(RuntimeError):
    pass


KintaiWorkplace = Literal["office", "home"]
DEFAULT_KINTAI_WORKPLACE: KintaiWorkplace = "office"
_KINTAI_WORKPLACE_ALIASES: dict[str, KintaiWorkplace] = {
    "office": "office",
    "オフィス": "office",
    "home": "home",
    "自宅": "home",
    "在宅": "home",
}


def normalize_kintai_workplace(
    value: object,
    *,
    default: object | None = None,
) -> KintaiWorkplace:
    candidate = "" if value is None else str(value).strip()
    if not candidate:
        candidate = "" if default is None else str(default).strip()
    normalized = candidate.casefold()
    workplace = _KINTAI_WORKPLACE_ALIASES.get(normalized)
    if workplace is None:
        raise ValueError(
            "勤務場所は office/オフィス または home/自宅 のいずれかで指定してください。"
            f" value={candidate!r}"
        )
    return workplace


def kintai_workplace_selectors(
    workplace: object,
    *,
    row_index: int,
) -> tuple[str, str]:
    normalized = normalize_kintai_workplace(workplace)
    if normalized == "office":
        return f"#workPlaceKbnOffice{row_index}", f"#workPlaceKbnHome{row_index}"
    return f"#workPlaceKbnHome{row_index}", f"#workPlaceKbnOffice{row_index}"


def apply_kintai_workplace_override(
    assignments: tuple[KintaiWorkAssignment, ...],
    workplace: object | None,
) -> tuple[KintaiWorkAssignment, ...]:
    if workplace is None or not str(workplace).strip():
        return assignments
    normalized = normalize_kintai_workplace(workplace)
    return tuple(replace(assignment, workplace=normalized) for assignment in assignments)


def _mapping_workplace_value(mapping: Mapping[str, object]) -> object | None:
    for key in ("workplace", "work_place"):
        if key in mapping and str(mapping.get(key, "")).strip():
            return mapping.get(key)
    return None


def _resolve_assignment_workplace(
    *,
    entry: Mapping[str, object],
    template: Mapping[str, object],
    month_defaults: Mapping[str, object],
    default_workplace: object,
) -> KintaiWorkplace:
    for mapping in (entry, template, month_defaults):
        value = _mapping_workplace_value(mapping)
        if value is not None:
            return normalize_kintai_workplace(value)
    return normalize_kintai_workplace(default_workplace, default=DEFAULT_KINTAI_WORKPLACE)


@dataclass(frozen=True)
class KintaiAutomationConfig:
    login_url: str
    corp_id: str
    user_id: str
    password: str
    timezone: str = "Asia/Tokyo"
    headless: bool = True
    slow_mo_ms: int = 0
    navigation_timeout_seconds: int = 30
    artifacts_dir: str = "data/kintai"
    start_time: str = "2000"
    end_time: str = "3210"
    break_minutes: str = "0"
    night_break_minutes: str = "120"
    workplace: KintaiWorkplace | str = DEFAULT_KINTAI_WORKPLACE
    shift_schedule_path: str = ""
    final_mail_send_enabled: bool = False
    debug_hold_seconds: int = 0


@dataclass(frozen=True)
class KintaiRunResult:
    ok: bool
    skipped: bool
    sent_mail: bool
    reason: str
    final_url: str
    screenshot_path: str
    dialogs: tuple[str, ...]
    source: str


@dataclass(frozen=True)
class KintaiWorkAssignment:
    work_date: dt.date
    apply_run_date: dt.date
    start_time: str
    end_time: str
    break_minutes: str
    night_break_minutes: str
    workplace: KintaiWorkplace


@dataclass(frozen=True)
class KintaiScheduleSelection:
    skipped: bool
    skip_reason: str
    target_date: dt.date | None
    start_time: str
    end_time: str
    break_minutes: str
    night_break_minutes: str
    target_work_dates: tuple[str, ...]
    work_assignments: tuple[KintaiWorkAssignment, ...] = ()


@dataclass(frozen=True)
class KintaiClosingDecision:
    phase: str
    period_start: dt.date
    period_end: dt.date
    work_assignments: tuple[KintaiWorkAssignment, ...]
    target_work_dates: tuple[str, ...]


@dataclass(frozen=True)
class KintaiPreflightDecision:
    skipped: bool
    reason: str
    run_date: dt.date
    target_date: dt.date | None
    start_time: str
    end_time: str
    break_minutes: str
    night_break_minutes: str
    target_work_dates: tuple[str, ...]
    fallback_used: bool = False
    warning: str = ""
    daily_target_date: dt.date | None = None
    closing_decision: KintaiClosingDecision | None = None
    daily_work_assignments: tuple[KintaiWorkAssignment, ...] = ()


_TARGET_MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")
_SHIFT_LABEL_PATTERN = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")


def describe_kintai_screenshot(screenshot_path: str) -> str:
    if not screenshot_path:
        return "未保存"
    try:
        if Path(screenshot_path).is_file():
            return "取得済み"
    except OSError:
        return "未保存"
    return "未保存"


def contains_kintai_trigger(text: str, trigger_phrases: Iterable[str]) -> bool:
    normalized = (text or "").strip()
    if not normalized:
        return False
    for phrase in trigger_phrases:
        candidate = (phrase or "").strip()
        if candidate and candidate in normalized:
            return True
    return False


def is_allowed_kintai_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "e-timecard.ne.jp":
        return False
    normalized = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    return any(normalized.startswith(prefix) for prefix in _ALLOWED_URL_PREFIXES)


def is_execution_context_destroyed_error(exc: BaseException) -> bool:
    return "Execution context was destroyed" in str(exc)


def format_unexpected_kintai_error(exc: BaseException) -> str:
    if is_execution_context_destroyed_error(exc):
        return (
            "予期しないエラー: 画面遷移中に操作が重なりました。"
            "申請・メール送信が完了している場合があります。"
            f" detail={exc}"
        )
    return f"予期しないエラー: {exc}"


def parse_hhmm_to_minutes(value: str) -> int:
    normalized = (value or "").strip()
    if not normalized:
        raise ValueError("empty hhmm")
    if not re.fullmatch(r"\d{3,4}", normalized):
        raise ValueError(f"invalid hhmm format: {value}")
    if len(normalized) == 3:
        normalized = f"0{normalized}"
    hours = int(normalized[:2])
    minutes = int(normalized[2:])
    if not (0 <= minutes < 60):
        raise ValueError(f"invalid minutes: {value}")
    return hours * 60 + minutes


def minutes_to_hhmm(minutes: int) -> str:
    if minutes < 0:
        raise ValueError("minutes must be non-negative")
    hours = minutes // 60
    remain = minutes % 60
    return f"{hours:02d}{remain:02d}"


def add_minutes_to_hhmm(hhmm: str, add_minutes: int) -> str:
    base = parse_hhmm_to_minutes(hhmm)
    return minutes_to_hhmm(base + int(add_minutes))


def parse_schedule_date(raw: object) -> dt.date | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def infer_basic_info_period_year(*, run_date: dt.date, month: int) -> int:
    candidates = (run_date.year - 1, run_date.year, run_date.year + 1)
    best_year = run_date.year
    best_distance = None
    for year in candidates:
        distance = abs((year - run_date.year) * 12 + (month - run_date.month))
        if best_distance is None or distance < best_distance:
            best_year = year
            best_distance = distance
    return best_year


def parse_basic_info_period_end_date(period_text: object, *, run_date: dt.date) -> dt.date | None:
    text = str(period_text or "").strip()
    if not text:
        return None

    parsed_dates: list[dt.date] = []
    for match in _FULL_DATE_TOKEN_PATTERN.finditer(text):
        year, month, day = map(int, match.groups())
        try:
            parsed_dates.append(dt.date(year, month, day))
        except ValueError:
            continue
    if parsed_dates:
        return max(parsed_dates)

    for match in _MONTH_DAY_TOKEN_PATTERN.finditer(text):
        month, day = map(int, match.groups())
        year = infer_basic_info_period_year(run_date=run_date, month=month)
        try:
            parsed_dates.append(dt.date(year, month, day))
        except ValueError:
            continue
    if not parsed_dates:
        return None
    return max(parsed_dates)


def parse_basic_info_period_date_range(
    period_text: object,
    *,
    run_date: dt.date,
) -> tuple[dt.date, dt.date] | None:
    text = str(period_text or "").strip()
    if not text:
        return None

    parsed_dates: list[dt.date] = []
    for match in _FULL_DATE_TOKEN_PATTERN.finditer(text):
        year, month, day = map(int, match.groups())
        try:
            parsed_dates.append(dt.date(year, month, day))
        except ValueError:
            continue
    if parsed_dates:
        return min(parsed_dates), max(parsed_dates)

    for match in _MONTH_DAY_TOKEN_PATTERN.finditer(text):
        month, day = map(int, match.groups())
        year = infer_basic_info_period_year(run_date=run_date, month=month)
        try:
            parsed_dates.append(dt.date(year, month, day))
        except ValueError:
            continue
    if not parsed_dates:
        return None
    return min(parsed_dates), max(parsed_dates)


def basic_info_period_contains_date(
    period_text: object,
    *,
    target_date: dt.date,
    run_date: dt.date,
) -> bool:
    period_range = parse_basic_info_period_date_range(period_text, run_date=run_date)
    if period_range is None:
        return False
    period_start, period_end = period_range
    return period_start <= target_date <= period_end


def select_basic_info_selection_row(
    rows: Iterable[Mapping[str, object]],
    *,
    run_date: dt.date,
    button_kind: str,
    target_date: dt.date | None = None,
    require_unsubmitted: bool = True,
) -> tuple[Mapping[str, object] | None, str]:
    if button_kind not in {"daily", "close"}:
        raise ValueError(f"unsupported button kind: {button_kind}")

    flag_key = "hasDaily" if button_kind == "daily" else "hasClose"
    button_label = "日々勤怠" if button_kind == "daily" else "締め勤怠"

    def _row_label(row: Mapping[str, object]) -> str:
        return f"{str(row.get('jobCode', '') or '').strip()} {str(row.get('period', '') or '').strip()}".strip()

    def _is_unsubmitted(row: Mapping[str, object]) -> bool:
        return "あり" in str(row.get("unsubmittedText", "") or "")

    candidates = [row for row in rows if bool(row.get(flag_key))]
    if target_date is not None:
        candidates = [
            row
            for row in candidates
            if basic_info_period_contains_date(
                row.get("period", ""),
                target_date=target_date,
                run_date=run_date,
            )
        ]
        if not candidates:
            return None, (
                f"基本情報選択画面で target_date={target_date.isoformat()} を含む"
                f"「{button_label}」行が見つかりませんでした。"
            )
        if require_unsubmitted:
            candidates = [row for row in candidates if _is_unsubmitted(row)]
            if not candidates:
                return None, (
                    f"基本情報選択画面で target_date={target_date.isoformat()} を含む"
                    f"「{button_label}」行は見つかりましたが、未申請=あり の候補がありませんでした。"
                )
        elif len(candidates) > 1:
            unsubmitted_candidates = [row for row in candidates if _is_unsubmitted(row)]
            if len(unsubmitted_candidates) == 1:
                candidates = unsubmitted_candidates
    else:
        if require_unsubmitted:
            candidates = [row for row in candidates if _is_unsubmitted(row)]
        if not candidates:
            return None, "基本情報選択画面が表示されましたが、未申請=あり の行が見つかりませんでした。"

    if len(candidates) != 1:
        joined = ", ".join(_row_label(row) for row in candidates)
        if target_date is not None:
            return None, (
                f"基本情報選択画面で target_date={target_date.isoformat()} に対応する"
                f"「{button_label}」候補が複数あり、対象を特定できませんでした: {joined}"
            )
        return None, (
            f"基本情報選択画面で未申請=あり の候補が複数あり、対象を特定できませんでした: {joined}"
        )

    return candidates[0], ""


def detect_stale_basic_info_period(
    rows: Iterable[Mapping[str, object]],
    *,
    run_date: dt.date,
) -> str:
    actionable_rows: list[Mapping[str, object]] = []
    for row in rows:
        period_text = str(row.get("period", "") or "").strip()
        if not period_text:
            continue
        if not (bool(row.get("hasDaily")) or bool(row.get("hasClose"))):
            continue
        actionable_rows.append(row)

    if len(actionable_rows) != 1:
        return ""

    only_row = actionable_rows[0]
    only_period = str(only_row.get("period", "") or "").strip()
    period_end = parse_basic_info_period_end_date(only_period, run_date=run_date)
    if period_end is None:
        return ""
    if period_end >= run_date:
        return ""
    return (
        "基本情報選択画面の表示期間が古いままです。勤怠表の更新が必要です。 "
        f"only_period={only_period} only_period_end={period_end.isoformat()} run_date={run_date.isoformat()}"
    )


def parse_optional_int(raw: object) -> int | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def parse_shift_label_range_minutes(label: object) -> tuple[int, int] | None:
    if label is None:
        return None
    text = str(label).strip()
    match = _SHIFT_LABEL_PATTERN.fullmatch(text)
    if not match:
        return None
    start_hour, start_min, end_hour, end_min = map(int, match.groups())
    return start_hour * 60 + start_min, end_hour * 60 + end_min


def parse_target_month(raw: object) -> str | None:
    text = str(raw or "").strip()
    if not _TARGET_MONTH_PATTERN.fullmatch(text):
        return None
    return text


def add_months_to_target_month(target_month: str, delta_months: int) -> str:
    normalized = parse_target_month(target_month)
    if normalized is None:
        raise ValueError(f"invalid target_month: {target_month}")
    year, month = map(int, normalized.split("-"))
    absolute = year * 12 + (month - 1) + int(delta_months)
    if absolute < 0:
        raise ValueError("target_month result must be non-negative")
    next_year = absolute // 12
    next_month = absolute % 12 + 1
    return f"{next_year:04d}-{next_month:02d}"


def derive_effective_apply_offset_days(template: Mapping[str, object]) -> int:
    explicit = parse_optional_int(template.get("apply_offset_days"))
    if explicit is not None:
        return max(0, explicit)

    label_range = parse_shift_label_range_minutes(template.get("label"))
    if label_range is not None:
        start_minutes, end_minutes = label_range
        return 1 if end_minutes <= start_minutes else 0

    try:
        start_minutes = parse_hhmm_to_minutes(str(template.get("start_time", "")).strip())
        end_minutes = parse_hhmm_to_minutes(str(template.get("end_time", "")).strip())
    except ValueError:
        return 0

    # 24時超え（例: 3200）も夜勤扱いにする。
    if end_minutes >= 24 * 60:
        return 1
    return 1 if end_minutes <= start_minutes else 0


def normalize_hhmm_or_none(raw: object) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return minutes_to_hhmm(parse_hhmm_to_minutes(text))
    except ValueError:
        return None


def choose_hhmm(*candidates: object) -> str:
    for candidate in candidates:
        normalized = normalize_hhmm_or_none(candidate)
        if normalized is not None:
            return normalized
    raise ValueError("no valid hhmm candidate")


def load_shift_schedule(path: str) -> tuple[dict[str, Any] | None, str]:
    schedule_path = (path or "").strip()
    if not schedule_path:
        return None, ""
    try:
        raw = read_json_state_text(Path(schedule_path), max_bytes=JSON_STATE_MAX_BYTES)
    except FileNotFoundError:
        return None, f"シフトJSONが見つかりません: {schedule_path}"
    except JsonStateFileTooLargeError:
        return None, f"シフトJSONが大きすぎます: {schedule_path}"
    except UnicodeDecodeError:
        return None, f"シフトJSONをUTF-8として読めません: {schedule_path}"
    except OSError as exc:
        return None, f"シフトJSONの読み込みに失敗しました: {exc}"

    try:
        loaded = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, f"シフトJSONの形式が不正です: {exc}"
    if not isinstance(loaded, dict):
        return None, "シフトJSONのルートはオブジェクトである必要があります。"
    return loaded, ""


def _extract_root_month_schedule(schedule: Mapping[str, object]) -> dict[str, Any] | None:
    root_month = {key: value for key, value in dict(schedule).items() if key != "months"}
    if not root_month:
        return None
    if not any(key in root_month for key in ("target_month", "shift_templates", "entries", "version", "updated_at")):
        return None
    return root_month


def iter_shift_schedule_months(schedule: Mapping[str, object]) -> tuple[dict[str, Any], ...]:
    months_raw = schedule.get("months")
    months: list[dict[str, Any]] = []
    if isinstance(months_raw, list):
        for raw_month in months_raw:
            if isinstance(raw_month, Mapping):
                months.append(dict(raw_month))
    if months:
        return tuple(months)
    root_month = _extract_root_month_schedule(schedule)
    if root_month is None:
        return ()
    return (root_month,)


def normalize_shift_schedule(schedule: Mapping[str, object]) -> dict[str, Any]:
    months = list(iter_shift_schedule_months(schedule))
    if not months:
        return dict(schedule)

    valid_months = [month for month in months if parse_target_month(month.get("target_month")) is not None]
    if valid_months:
        ordered_months = sorted(valid_months, key=lambda month: str(month.get("target_month")))
        primary_month = dict(ordered_months[-1])
    else:
        ordered_months = list(months)
        primary_month = dict(ordered_months[-1])
    primary_month["months"] = [dict(month) for month in ordered_months]
    return primary_month


def upsert_shift_schedule_month(
    schedule: Mapping[str, object],
    month_schedule: Mapping[str, object],
    *,
    max_months: int = 3,
) -> dict[str, Any]:
    if max_months <= 0:
        raise ValueError("max_months must be positive")

    month_target = parse_target_month(month_schedule.get("target_month"))
    if month_target is None:
        raise ValueError("month_schedule.target_month が未設定または不正です（YYYY-MM）。")

    existing_by_month: dict[str, dict[str, Any]] = {}
    for month in iter_shift_schedule_months(schedule):
        existing_target = parse_target_month(month.get("target_month"))
        if existing_target is None:
            raise ValueError("既存 months に不正な target_month があります。")
        existing_by_month[existing_target] = dict(month)

    existing_by_month[month_target] = dict(month_schedule)
    ordered_months = sorted(existing_by_month.values(), key=lambda month: str(month.get("target_month")))
    kept_months = ordered_months[-max_months:]
    return normalize_shift_schedule({"months": kept_months})


def _validate_shift_schedule_month(month: Mapping[str, object], *, target_month: str) -> str:
    if month.get("version") in (None, ""):
        return f"target_month={target_month} の version が未設定です。"

    updated_at_raw = str(month.get("updated_at", "")).strip()
    if updated_at_raw:
        normalized = updated_at_raw.replace("Z", "+00:00")
        try:
            dt.datetime.fromisoformat(normalized)
        except ValueError:
            return f"target_month={target_month} の updated_at の形式が不正です（ISO 8601）。"

    shift_templates = month.get("shift_templates")
    if not isinstance(shift_templates, dict) or not shift_templates:
        return f"target_month={target_month} の shift_templates が未設定です。"

    workplace_mappings: list[tuple[str, Mapping[str, object]]] = []
    month_defaults = month.get("defaults")
    if isinstance(month_defaults, Mapping):
        workplace_mappings.append(("defaults", month_defaults))
    for shift_code, template in shift_templates.items():
        if isinstance(template, Mapping):
            workplace_mappings.append((f"shift_templates.{shift_code}", template))

    entries = month.get("entries")
    if not isinstance(entries, list) or not entries:
        return f"target_month={target_month} の entries が未設定です。"

    has_target_month_entry = False
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        workplace_mappings.append(("entries[]", entry))
        work_date = parse_schedule_date(entry.get("work_date") or entry.get("date"))
        if work_date and work_date.strftime("%Y-%m") == target_month:
            has_target_month_entry = True
    if not has_target_month_entry:
        return f"entries に target_month={target_month} の勤務日がありません。"
    for location, mapping in workplace_mappings:
        workplace_value = _mapping_workplace_value(mapping)
        if workplace_value is None:
            continue
        try:
            normalize_kintai_workplace(workplace_value)
        except ValueError as exc:
            return f"target_month={target_month} の {location} に不正な勤務場所があります: {exc}"
    return ""


def is_shift_schedule_current_for_run_date(
    schedule: Mapping[str, object],
    *,
    run_date: dt.date,
) -> tuple[bool, str]:
    months = iter_shift_schedule_months(schedule)
    if not months:
        return False, "months または単月シフトが未設定です。"
    if len(months) > 3:
        return False, "months が 3 か月を超えています。"

    months_by_target: dict[str, Mapping[str, object]] = {}
    for month in months:
        target_month = parse_target_month(month.get("target_month"))
        if target_month is None:
            return False, "months[].target_month が未設定または不正です（YYYY-MM）。"
        if target_month in months_by_target:
            return False, f"target_month={target_month} が重複しています。"
        months_by_target[target_month] = month

    # Auto-run should depend on whether the schedule can identify the work date
    # for the specific run date, not on whether future months are already loaded.
    for target_month in sorted(months_by_target):
        reason = _validate_shift_schedule_month(months_by_target[target_month], target_month=target_month)
        if reason:
            return False, reason

    return True, ""


def select_shift_schedule_for_run_date(
    schedule: Mapping[str, object],
    *,
    run_date: dt.date,
    default_start_time: str,
    default_end_time: str,
    default_break_minutes: str,
    default_night_break_minutes: str,
    default_workplace: object = DEFAULT_KINTAI_WORKPLACE,
) -> KintaiScheduleSelection:
    matches, match_error = _collect_matching_work_assignments(
        schedule,
        default_start_time=default_start_time,
        default_end_time=default_end_time,
        default_break_minutes=default_break_minutes,
        default_night_break_minutes=default_night_break_minutes,
        default_workplace=default_workplace,
        predicate=lambda work_date, _entry, template, _month_defaults: (
            work_date + dt.timedelta(days=derive_effective_apply_offset_days(template)) == run_date
        ),
    )
    target_work_dates = tuple(assignment.work_date.isoformat() for assignment in matches)
    if match_error:
        return KintaiScheduleSelection(
            skipped=True,
            skip_reason=match_error,
            target_date=None,
            start_time=default_start_time,
            end_time=default_end_time,
            break_minutes=default_break_minutes,
            night_break_minutes=default_night_break_minutes,
            target_work_dates=target_work_dates,
            work_assignments=(),
        )
    if not matches:
        return KintaiScheduleSelection(
            skipped=True,
            skip_reason=(
                "run_date に一致する勤務日がシフトJSONにありません。"
                f" run_date={run_date.isoformat()}"
            ),
            target_date=None,
            start_time=default_start_time,
            end_time=default_end_time,
            break_minutes=default_break_minutes,
            night_break_minutes=default_night_break_minutes,
            target_work_dates=target_work_dates,
            work_assignments=(),
        )
    if len(matches) > 1:
        return KintaiScheduleSelection(
            skipped=True,
            skip_reason=(
                "run_date に一致する勤務日が複数あり対象を特定できません。"
                f" run_date={run_date.isoformat()} targets={list(target_work_dates)}"
            ),
            target_date=None,
            start_time=default_start_time,
            end_time=default_end_time,
            break_minutes=default_break_minutes,
            night_break_minutes=default_night_break_minutes,
            target_work_dates=target_work_dates,
            work_assignments=matches,
        )
    assignment = matches[0]

    return KintaiScheduleSelection(
        skipped=False,
        skip_reason="",
        target_date=assignment.work_date,
        start_time=assignment.start_time,
        end_time=assignment.end_time,
        break_minutes=assignment.break_minutes,
        night_break_minutes=assignment.night_break_minutes,
        target_work_dates=target_work_dates,
        work_assignments=(assignment,),
    )


def resolve_kintai_preflight(
    config: KintaiAutomationConfig,
    *,
    run_date: dt.date,
    require_schedule: bool,
    auto_run: bool = False,
) -> KintaiPreflightDecision:
    target_date = run_date - dt.timedelta(days=1)
    target_work_dates: tuple[str, ...] = (target_date.isoformat(),)
    fallback = KintaiPreflightDecision(
        skipped=False,
        reason="",
        run_date=run_date,
        target_date=target_date,
        start_time=config.start_time,
        end_time=config.end_time,
        break_minutes=config.break_minutes,
        night_break_minutes=config.night_break_minutes,
        target_work_dates=target_work_dates,
        daily_target_date=target_date,
    )

    schedule_path = (config.shift_schedule_path or "").strip()
    if not schedule_path:
        if require_schedule:
            return KintaiPreflightDecision(
                skipped=True,
                reason="シフトJSONが未設定です。",
                run_date=run_date,
                target_date=None,
                start_time=config.start_time,
                end_time=config.end_time,
                break_minutes=config.break_minutes,
                night_break_minutes=config.night_break_minutes,
                target_work_dates=(),
            )
        return fallback

    schedule, schedule_error = load_shift_schedule(schedule_path)
    if schedule_error:
        if require_schedule:
            return KintaiPreflightDecision(
                skipped=True,
                reason=schedule_error,
                run_date=run_date,
                target_date=None,
                start_time=config.start_time,
                end_time=config.end_time,
                break_minutes=config.break_minutes,
                night_break_minutes=config.night_break_minutes,
                target_work_dates=(),
            )
        return KintaiPreflightDecision(
            skipped=False,
            reason="",
            run_date=run_date,
            target_date=fallback.target_date,
            start_time=fallback.start_time,
            end_time=fallback.end_time,
            break_minutes=fallback.break_minutes,
            night_break_minutes=fallback.night_break_minutes,
            target_work_dates=fallback.target_work_dates,
            fallback_used=True,
            warning=schedule_error,
            daily_target_date=fallback.daily_target_date,
        )

    if schedule is None:
        if require_schedule:
            return KintaiPreflightDecision(
                skipped=True,
                reason="シフトJSONを読み込めませんでした。",
                run_date=run_date,
                target_date=None,
                start_time=config.start_time,
                end_time=config.end_time,
                break_minutes=config.break_minutes,
                night_break_minutes=config.night_break_minutes,
                target_work_dates=(),
            )
        return fallback

    current, current_reason = is_shift_schedule_current_for_run_date(
        schedule,
        run_date=run_date,
    )
    if not current:
        return KintaiPreflightDecision(
            skipped=True,
            reason=(
                "シフトJSONが自動実行要件を満たしていないため停止しました。"
                f" {current_reason} run_date={run_date.isoformat()}"
            ),
            run_date=run_date,
            target_date=None,
            start_time=config.start_time,
            end_time=config.end_time,
            break_minutes=config.break_minutes,
            night_break_minutes=config.night_break_minutes,
            target_work_dates=(),
        )

    selection = select_shift_schedule_for_run_date(
        schedule,
        run_date=run_date,
        default_start_time=config.start_time,
        default_end_time=config.end_time,
        default_break_minutes=config.break_minutes,
        default_night_break_minutes=config.night_break_minutes,
        default_workplace=config.workplace,
    )
    due_assignments, due_assignment_error = collect_shift_schedule_due_assignments(
        schedule,
        run_date=run_date,
        default_start_time=config.start_time,
        default_end_time=config.end_time,
        default_break_minutes=config.break_minutes,
        default_night_break_minutes=config.night_break_minutes,
        default_workplace=config.workplace,
    )
    if due_assignment_error:
        return KintaiPreflightDecision(
            skipped=True,
            reason=due_assignment_error,
            run_date=run_date,
            target_date=None,
            start_time=config.start_time,
            end_time=config.end_time,
            break_minutes=config.break_minutes,
            night_break_minutes=config.night_break_minutes,
            target_work_dates=(),
        )

    closing_decision: KintaiClosingDecision | None = None
    if auto_run:
        closing_decision, closing_error = resolve_auto_run_closing_decision(
            schedule,
            run_date=run_date,
            default_start_time=config.start_time,
            default_end_time=config.end_time,
            default_break_minutes=config.break_minutes,
            default_night_break_minutes=config.night_break_minutes,
            default_workplace=config.workplace,
        )
        if closing_error:
            return KintaiPreflightDecision(
                skipped=True,
                reason=closing_error,
                run_date=run_date,
                target_date=None,
                start_time=config.start_time,
                end_time=config.end_time,
                break_minutes=config.break_minutes,
                night_break_minutes=config.night_break_minutes,
                target_work_dates=(),
            )

    if closing_decision is not None:
        due_assignments = tuple(
            assignment
            for assignment in due_assignments
            if assignment.work_date >= closing_decision.period_start
        )

    latest_due_assignment = due_assignments[-1] if due_assignments else None
    due_target_work_dates = tuple(assignment.work_date.isoformat() for assignment in due_assignments)
    target_work_dates = due_target_work_dates or selection.target_work_dates
    if closing_decision is not None and should_skip_daily_assignment_for_catchup_closing(
        source="auto_run" if auto_run else "manual",
        run_date=run_date,
        daily_target_date=latest_due_assignment.work_date if latest_due_assignment is not None else selection.target_date,
        closing_decision=closing_decision,
    ):
        return KintaiPreflightDecision(
            skipped=False,
            reason="",
            run_date=run_date,
            target_date=closing_decision.period_end,
            start_time=config.start_time,
            end_time=config.end_time,
            break_minutes=config.break_minutes,
            night_break_minutes=config.night_break_minutes,
            target_work_dates=closing_decision.target_work_dates,
            daily_target_date=None,
            closing_decision=closing_decision,
            daily_work_assignments=due_assignments,
        )
    if (
        closing_decision is not None
        and run_date > closing_decision.period_end
        and latest_due_assignment is not None
        and latest_due_assignment.apply_run_date < run_date
        and all(assignment.work_date.isoformat() in closing_decision.target_work_dates for assignment in due_assignments)
    ):
        return KintaiPreflightDecision(
            skipped=False,
            reason="",
            run_date=run_date,
            target_date=closing_decision.period_end,
            start_time=config.start_time,
            end_time=config.end_time,
            break_minutes=config.break_minutes,
            night_break_minutes=config.night_break_minutes,
            target_work_dates=closing_decision.target_work_dates,
            daily_target_date=None,
            closing_decision=closing_decision,
            daily_work_assignments=due_assignments,
        )
    if latest_due_assignment is not None:
        return KintaiPreflightDecision(
            skipped=False,
            reason="",
            run_date=run_date,
            target_date=latest_due_assignment.work_date,
            start_time=latest_due_assignment.start_time,
            end_time=latest_due_assignment.end_time,
            break_minutes=latest_due_assignment.break_minutes,
            night_break_minutes=latest_due_assignment.night_break_minutes,
            target_work_dates=target_work_dates,
            daily_target_date=latest_due_assignment.work_date,
            closing_decision=closing_decision,
            daily_work_assignments=due_assignments,
        )
    if selection.skipped or selection.target_date is None:
        if closing_decision is not None:
            return KintaiPreflightDecision(
                skipped=False,
                reason="",
                run_date=run_date,
                target_date=closing_decision.period_end,
                start_time=config.start_time,
                end_time=config.end_time,
                break_minutes=config.break_minutes,
                night_break_minutes=config.night_break_minutes,
                target_work_dates=target_work_dates,
                daily_target_date=None,
                closing_decision=closing_decision,
                daily_work_assignments=due_assignments,
            )
        return KintaiPreflightDecision(
            skipped=True,
            reason=(
                selection.skip_reason
                + f" run_date={run_date.isoformat()} target_work_dates={list(target_work_dates)}"
            ),
            run_date=run_date,
            target_date=None,
            start_time=config.start_time,
            end_time=config.end_time,
            break_minutes=config.break_minutes,
            night_break_minutes=config.night_break_minutes,
            target_work_dates=target_work_dates,
        )

    return KintaiPreflightDecision(
        skipped=False,
        reason="",
        run_date=run_date,
        target_date=selection.target_date,
        start_time=selection.start_time,
        end_time=selection.end_time,
        break_minutes=selection.break_minutes,
        night_break_minutes=selection.night_break_minutes,
        target_work_dates=target_work_dates,
        daily_target_date=selection.target_date,
        closing_decision=closing_decision,
        daily_work_assignments=due_assignments,
    )


def _build_work_assignment(
    *,
    work_date: dt.date,
    entry: Mapping[str, object],
    template: Mapping[str, object],
    month_defaults: Mapping[str, object],
    default_start_time: str,
    default_end_time: str,
    default_break_minutes: str,
    default_night_break_minutes: str,
    default_workplace: object,
) -> KintaiWorkAssignment:
    apply_offset = derive_effective_apply_offset_days(template)
    overtime_plus_minutes = parse_optional_int(
        entry.get(
            "overtime_plus_minutes",
            template.get("overtime_plus_minutes", month_defaults.get("overtime_plus_minutes")),
        )
    )
    overtime_plus_minutes = 0 if overtime_plus_minutes is None else overtime_plus_minutes

    start_time = choose_hhmm(entry.get("start_time"), template.get("start_time"), default_start_time)
    end_time_base = choose_hhmm(entry.get("end_time"), template.get("end_time"), default_end_time)
    end_time = add_minutes_to_hhmm(end_time_base, overtime_plus_minutes)

    break_minutes = str(entry.get("break_minutes", template.get("break_minutes", default_break_minutes))).strip()
    if not break_minutes:
        break_minutes = default_break_minutes
    night_break_minutes = str(
        entry.get("night_break_minutes", template.get("night_break_minutes", default_night_break_minutes))
    ).strip()
    if not night_break_minutes:
        night_break_minutes = default_night_break_minutes
    workplace = _resolve_assignment_workplace(
        entry=entry,
        template=template,
        month_defaults=month_defaults,
        default_workplace=default_workplace,
    )

    return KintaiWorkAssignment(
        work_date=work_date,
        apply_run_date=work_date + dt.timedelta(days=apply_offset),
        start_time=start_time,
        end_time=end_time,
        break_minutes=break_minutes,
        night_break_minutes=night_break_minutes,
        workplace=workplace,
    )


def _collect_matching_work_assignments(
    schedule: Mapping[str, object],
    *,
    default_start_time: str,
    default_end_time: str,
    default_break_minutes: str,
    default_night_break_minutes: str,
    default_workplace: object,
    predicate: Callable[[dt.date, Mapping[str, object], Mapping[str, object], Mapping[str, object]], bool],
) -> tuple[tuple[KintaiWorkAssignment, ...], str]:
    months = iter_shift_schedule_months(schedule)
    if not months:
        return (), "シフトJSONの必須要素が不足しています（months または単月シフト）。"

    assignments_by_date: dict[dt.date, KintaiWorkAssignment] = {}
    for month in months:
        shift_templates = month.get("shift_templates")
        entries = month.get("entries")
        month_defaults = month.get("defaults")
        if not isinstance(shift_templates, Mapping) or not isinstance(entries, list):
            continue
        if not isinstance(month_defaults, Mapping):
            month_defaults = {}
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            work_date = parse_schedule_date(entry.get("work_date") or entry.get("date"))
            if work_date is None:
                continue
            shift_code = str(entry.get("shift", "")).strip()
            if not shift_code:
                continue
            template = shift_templates.get(shift_code)
            if not isinstance(template, Mapping):
                continue
            if not predicate(work_date, entry, template, month_defaults):
                continue
            try:
                assignment = _build_work_assignment(
                    work_date=work_date,
                    entry=entry,
                    template=template,
                    month_defaults=month_defaults,
                    default_start_time=default_start_time,
                    default_end_time=default_end_time,
                    default_break_minutes=default_break_minutes,
                    default_night_break_minutes=default_night_break_minutes,
                    default_workplace=default_workplace,
                )
            except ValueError as exc:
                return (), f"シフトJSONの入力値が不正です: {exc}"
            if work_date in assignments_by_date:
                return (
                    (),
                    "同一勤務日に複数の勤怠候補があり対象を特定できません。"
                    f" work_date={work_date.isoformat()}",
                )
            assignments_by_date[work_date] = assignment

    ordered_dates = sorted(assignments_by_date)
    return tuple(assignments_by_date[work_date] for work_date in ordered_dates), ""


def collect_shift_schedule_period_assignments(
    schedule: Mapping[str, object],
    *,
    period_start: dt.date,
    period_end: dt.date,
    default_start_time: str,
    default_end_time: str,
    default_break_minutes: str,
    default_night_break_minutes: str,
    default_workplace: object = DEFAULT_KINTAI_WORKPLACE,
) -> tuple[tuple[KintaiWorkAssignment, ...], str]:
    return _collect_matching_work_assignments(
        schedule,
        default_start_time=default_start_time,
        default_end_time=default_end_time,
        default_break_minutes=default_break_minutes,
        default_night_break_minutes=default_night_break_minutes,
        default_workplace=default_workplace,
        predicate=lambda work_date, _entry, _template, _month_defaults: period_start <= work_date <= period_end,
    )


def collect_shift_schedule_due_assignments(
    schedule: Mapping[str, object],
    *,
    run_date: dt.date,
    default_start_time: str,
    default_end_time: str,
    default_break_minutes: str,
    default_night_break_minutes: str,
    default_workplace: object = DEFAULT_KINTAI_WORKPLACE,
) -> tuple[tuple[KintaiWorkAssignment, ...], str]:
    current_month_start = run_date.replace(day=1)
    previous_month_end = current_month_start - dt.timedelta(days=1)
    oldest_relevant_work_date = previous_month_end.replace(day=16)
    return _collect_matching_work_assignments(
        schedule,
        default_start_time=default_start_time,
        default_end_time=default_end_time,
        default_break_minutes=default_break_minutes,
        default_night_break_minutes=default_night_break_minutes,
        default_workplace=default_workplace,
        predicate=lambda work_date, _entry, template, _month_defaults: (
            oldest_relevant_work_date <= work_date
            and work_date + dt.timedelta(days=derive_effective_apply_offset_days(template)) <= run_date
        ),
    )


def should_consider_closing_for_source(source: str) -> bool:
    normalized = (source or "").strip()
    return normalized in {"auto_run", "slash", "slash_test"}


def should_skip_daily_assignment_for_catchup_closing(
    *,
    source: str,
    run_date: dt.date,
    daily_target_date: dt.date | None,
    closing_decision: KintaiClosingDecision | None,
) -> bool:
    _ = (source or "").strip()
    _ = run_date
    if closing_decision is None:
        return False
    if daily_target_date is None:
        return False
    if daily_target_date.isoformat() in closing_decision.target_work_dates:
        return False
    return daily_target_date > closing_decision.period_end


def should_trigger_first_half_closing_early(
    assignments: tuple[KintaiWorkAssignment, ...],
    *,
    run_date: dt.date,
) -> bool:
    if not assignments:
        return False
    return max(assignment.work_date for assignment in assignments) <= run_date


def resolve_auto_run_closing_decision(
    schedule: Mapping[str, object],
    *,
    run_date: dt.date,
    default_start_time: str,
    default_end_time: str,
    default_break_minutes: str,
    default_night_break_minutes: str,
    default_workplace: object = DEFAULT_KINTAI_WORKPLACE,
) -> tuple[KintaiClosingDecision | None, str]:
    current_month_start = run_date.replace(day=1)
    previous_month_end = current_month_start - dt.timedelta(days=1)
    previous_month_start = previous_month_end.replace(day=1)

    candidates: list[tuple[str, dt.date, dt.date]] = [
        ("second_half", previous_month_start.replace(day=16), previous_month_end),
        ("first_half", current_month_start, current_month_start.replace(day=15)),
    ]

    for phase, period_start, period_end in candidates:
        assignments, assignment_error = collect_shift_schedule_period_assignments(
            schedule,
            period_start=period_start,
            period_end=period_end,
            default_start_time=default_start_time,
            default_end_time=default_end_time,
            default_break_minutes=default_break_minutes,
            default_night_break_minutes=default_night_break_minutes,
            default_workplace=default_workplace,
        )
        if assignment_error:
            return None, assignment_error
        if not assignments:
            continue
        if phase == "second_half":
            should_check = 1 <= run_date.day <= 15
        else:
            should_check = run_date.day >= 16 or should_trigger_first_half_closing_early(
                assignments,
                run_date=run_date,
            )
        if not should_check:
            continue
        return (
            KintaiClosingDecision(
                phase=phase,
                period_start=period_start,
                period_end=period_end,
                work_assignments=assignments,
                target_work_dates=tuple(assignment.work_date.isoformat() for assignment in assignments),
            ),
            "",
        )

    return None, ""


async def run_kintai_automation(
    config: KintaiAutomationConfig,
    *,
    source: str,
    request_send_mail: bool,
    workplace: object | None = None,
    logger: logging.Logger | None = None,
) -> KintaiRunResult:
    active_logger = logger or logging.getLogger(__name__)
    should_send_mail = request_send_mail and config.final_mail_send_enabled

    artifacts_dir = Path(config.artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    screenshot_path = artifacts_dir / f"kintai-{stamp}.png"
    try:
        config_workplace = normalize_kintai_workplace(
            config.workplace,
            default=DEFAULT_KINTAI_WORKPLACE,
        )
        workplace_override = (
            normalize_kintai_workplace(workplace)
            if workplace is not None and str(workplace).strip()
            else None
        )
    except ValueError as exc:
        return KintaiRunResult(
            ok=False,
            skipped=False,
            sent_mail=False,
            reason=str(exc),
            final_url="",
            screenshot_path=str(screenshot_path),
            dialogs=(),
            source=source,
        )
    tz = ZoneInfo(config.timezone)
    now_local = dt.datetime.now(tz)
    run_date = now_local.date()
    preflight = resolve_kintai_preflight(
        config,
        run_date=run_date,
        require_schedule=False,
        auto_run=should_consider_closing_for_source(source),
    )
    if preflight.warning:
        active_logger.warning(
            "[kintai] shift schedule load failed; fallback to fixed config detail=%s",
            preflight.warning,
        )
    if preflight.skipped or preflight.target_date is None:
        return KintaiRunResult(
            ok=True,
            skipped=True,
            sent_mail=False,
            reason=preflight.reason,
            final_url="",
            screenshot_path=str(screenshot_path),
            dialogs=(),
            source=source,
        )

    target_date = preflight.target_date
    input_start_time = preflight.start_time
    input_end_time = preflight.end_time
    input_break_minutes = preflight.break_minutes
    input_night_break_minutes = preflight.night_break_minutes
    target_work_dates = preflight.target_work_dates

    def _decision_context() -> str:
        joined = ", ".join(target_work_dates) if target_work_dates else "none"
        return f"run_date={run_date.isoformat()} target_work_dates=[{joined}]"

    def _with_context(reason: str) -> str:
        return f"{reason} ({_decision_context()})"

    try:
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
        from playwright.async_api import async_playwright
    except ImportError:
        return KintaiRunResult(
            ok=False,
            skipped=False,
            sent_mail=False,
            reason=_with_context(
                "playwright が見つかりません。"
                "`pip install playwright && playwright install chromium` を実行してください。"
            ),
            final_url="",
            screenshot_path=str(screenshot_path),
            dialogs=(),
            source=source,
        )

    dialog_messages: list[str] = []
    unexpected_dialog_messages: list[str] = []
    page = None
    final_url = ""
    sent_mail = False
    hold_seconds = max(0, int(config.debug_hold_seconds or 0))
    slow_mo_ms = max(0, int(config.slow_mo_ms or 0))

    async def _save_screenshot() -> None:
        if page is None:
            return
        try:
            await page.screenshot(path=str(screenshot_path), full_page=True)
        except Exception:
            active_logger.debug("[kintai] screenshot failed", exc_info=True)

    async def _assert_allowed_url() -> None:
        nonlocal final_url
        final_url = page.url if page is not None else ""
        if not is_allowed_kintai_url(final_url):
            raise KintaiAutomationError(f"許可されていないURLへ遷移しました: {final_url}")

    async def _assert_login_signature() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        title = await page.title()
        if title != "e-TimeCard":
            raise KintaiAutomationError(f"ログイン画面のタイトル不一致: {title}")
        required = ("#compId", "#userId", 'input[name="pwd"]')
        for selector in required:
            if await page.locator(selector).count() == 0:
                raise KintaiAutomationError(f"ログイン画面の必須要素が見つかりません: {selector}")

    async def _is_basic_info_selection_signature() -> bool:
        if page is None:
            return False
        # 「基本情報選択」ページ（ログイン直後に出ることがある）
        # 締め申請画面にも「Jobコード」「未申請」の文言が別テーブルで出ることがあるため、
        # 同一テーブル内に両方が存在し、かつ「日々勤怠/締め勤怠」導線があることで判別する。
        return bool(
            await page.evaluate(
                """
                () => {
                  const tables = Array.from(document.querySelectorAll("table"));
                  for (const table of tables) {
                    const text = (table.innerText || "").replace(/\\s+/g, " ").trim();
                    if (!text.includes("Jobコード") || !text.includes("未申請")) continue;

                    const candidates = Array.from(table.querySelectorAll("input,button,a"));
                    const hasKintai = candidates.some((el) => {
                      const value = (el.value || "").trim();
                      const label = ((el.innerText || el.textContent || "") + "").trim();
                      const combined = `${value} ${label}`;
                      return combined.includes("勤怠") && (combined.includes("日々") || combined.includes("締め"));
                    });
                    if (!hasKintai) continue;
                    return true;
                  }
                  return false;
                }
                """
            )
        )

    async def _extract_basic_info_selection_rows() -> list[dict[str, object]]:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        rows = await page.evaluate(
            """
            () => {
              const tables = Array.from(document.querySelectorAll("table"));
              const results = [];
              let rowOrder = 0;

              for (const table of tables) {
                const headerRow = table.querySelector("tr");
                if (!headerRow) continue;

                const headers = Array.from(headerRow.querySelectorAll("th,td")).map((c) =>
                  (c.innerText || "").trim()
                );
                const unsubmittedIdx = headers.findIndex((h) => h.includes("未申請"));
                if (unsubmittedIdx < 0) continue;

                const rows = Array.from(table.querySelectorAll("tr")).slice(1);
                for (const row of rows) {
                  const cells = Array.from(row.querySelectorAll("th,td"));
                  if (cells.length === 0) continue;

                  const controls = Array.from(row.querySelectorAll("input,button,a"));
                  const hasDaily = controls.some((el) => {
                    const value = (el.value || "").trim();
                    const label = ((el.innerText || el.textContent || "") + "").trim();
                    const combined = `${value} ${label}`;
                    return combined.includes("日々") && combined.includes("勤怠");
                  });
                  const hasClose = controls.some((el) => {
                    const value = (el.value || "").trim();
                    const label = ((el.innerText || el.textContent || "") + "").trim();
                    const combined = `${value} ${label}`;
                    return combined.includes("締め") && combined.includes("勤怠");
                  });
                  if (!hasDaily && !hasClose) continue;

                  const unsubmittedText =
                    unsubmittedIdx >= 0 && cells.length > unsubmittedIdx
                      ? (cells[unsubmittedIdx].innerText || "").trim()
                      : "";

                  results.push({
                    jobCode: (cells[0]?.innerText || "").trim(),
                    period: (cells[1]?.innerText || "").trim(),
                    unsubmittedText,
                    rowOrder,
                    hasDaily,
                    hasClose,
                  });
                  rowOrder += 1;
                }
              }

              return results;
            }
            """
        )
        if not isinstance(rows, list):
            return []
        return [row for row in rows if isinstance(row, dict)]

    async def _raise_if_basic_info_period_stale() -> None:
        rows = await _extract_basic_info_selection_rows()
        stale_reason = detect_stale_basic_info_period(rows, run_date=run_date)
        if stale_reason:
            raise KintaiAutomationError(stale_reason)

    async def _click_basic_info_control(*, row_order: int, button_kind: str) -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")

        button_handle = await page.evaluate_handle(
            """
            ({ rowOrder, buttonKind }) => {
              const tables = Array.from(document.querySelectorAll("table"));
              let currentRowOrder = 0;

              const pickControl = (row) => {
                if (buttonKind === "daily") {
                  return (
                    row.querySelector('input[value*="日々"]') ||
                    Array.from(row.querySelectorAll("button,a")).find((el) =>
                      ((el.innerText || el.textContent || "").trim().includes("日々"))
                    )
                  );
                }
                return (
                  row.querySelector('input[value*="締め"]') ||
                  Array.from(row.querySelectorAll("button,a")).find((el) =>
                    ((el.innerText || el.textContent || "").trim().includes("締め"))
                  )
                );
              };

              for (const table of tables) {
                const headerRow = table.querySelector("tr");
                if (!headerRow) continue;

                const headers = Array.from(headerRow.querySelectorAll("th,td")).map((c) =>
                  (c.innerText || "").trim()
                );
                const unsubmittedIdx = headers.findIndex((h) => h.includes("未申請"));
                if (unsubmittedIdx < 0) continue;

                const rows = Array.from(table.querySelectorAll("tr")).slice(1);
                for (const row of rows) {
                  const cells = Array.from(row.querySelectorAll("th,td"));
                  if (cells.length === 0) continue;

                  const controls = Array.from(row.querySelectorAll("input,button,a"));
                  const hasDaily = controls.some((el) => {
                    const value = (el.value || "").trim();
                    const label = ((el.innerText || el.textContent || "") + "").trim();
                    const combined = `${value} ${label}`;
                    return combined.includes("日々") && combined.includes("勤怠");
                  });
                  const hasClose = controls.some((el) => {
                    const value = (el.value || "").trim();
                    const label = ((el.innerText || el.textContent || "") + "").trim();
                    const combined = `${value} ${label}`;
                    return combined.includes("締め") && combined.includes("勤怠");
                  });
                  if (!hasDaily && !hasClose) continue;

                  if (currentRowOrder === rowOrder) {
                    return pickControl(row);
                  }
                  currentRowOrder += 1;
                }
              }

              return null;
            }
            """,
            {"rowOrder": int(row_order), "buttonKind": button_kind},
        )
        button = button_handle.as_element()
        if button is None:
            label = "日々勤怠" if button_kind == "daily" else "締め勤怠"
            raise KintaiAutomationError(
                f"基本情報選択画面で「{label}」ボタンの特定に失敗しました。"
            )

        await button.click()
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(0.2)
        await _assert_allowed_url()

    async def _open_basic_info_selection_page() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        if await _is_basic_info_selection_signature():
            return

        selection_tab = page.locator(
            'a[onclick*="/s/EPSINP01/"], [onclick*="/s/EPSINP01/"], a[href*="EPSINP01"], '
            'a:has-text("基本情報選択"), button:has-text("基本情報選択"), '
            '[role="tab"]:has-text("基本情報選択"), [onclick]:has-text("基本情報選択")'
        )
        if await selection_tab.count() == 0:
            raise KintaiAutomationError("基本情報選択タブが見つかりませんでした。")

        active_logger.info("[kintai] navigating to basic info selection page")
        await selection_tab.first.click()
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(0.2)
        await _assert_allowed_url()
        if not await _is_basic_info_selection_signature():
            raise KintaiAutomationError("基本情報選択画面へ遷移できませんでした。")

    async def _select_basic_info_daily_apply(target_date: dt.date | None = None) -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        await _raise_if_basic_info_period_stale()
        rows = await _extract_basic_info_selection_rows()
        row, select_error = select_basic_info_selection_row(
            rows,
            run_date=run_date,
            button_kind="daily",
            target_date=target_date,
            require_unsubmitted=True,
        )
        if row is None:
            raise KintaiAutomationError(select_error)
        active_logger.info("[kintai] basic info selection page detected; clicking daily apply")
        await _click_basic_info_control(row_order=int(row.get("rowOrder", 0)), button_kind="daily")

    async def _select_basic_info_close_apply(target_date: dt.date | None = None) -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        await _raise_if_basic_info_period_stale()
        rows = await _extract_basic_info_selection_rows()
        row, select_error = select_basic_info_selection_row(
            rows,
            run_date=run_date,
            button_kind="close",
            target_date=target_date,
            require_unsubmitted=(target_date is None),
        )
        if row is None:
            raise KintaiAutomationError(select_error)
        active_logger.info("[kintai] basic info selection page detected; clicking close apply")
        await _click_basic_info_control(row_order=int(row.get("rowOrder", 0)), button_kind="close")

    async def _is_closeterm_apply_signature() -> bool:
        if page is None:
            return False
        # 締め申請画面は「未申請」状態だと入力フォームがあるが、
        # 「申請中/承認済」状態だと入力欄が無く一覧表示のみになることがある。
        # そのため、フォームの有無に依存しすぎないシグネチャにする。
        if await page.locator("text=タイムカード").count() == 0:
            return False

        # 入力フォームがある場合は強いシグネチャ。
        if (
            await page.locator('input[id^="startTimeInput"]').count() > 0
            and await page.locator('input[id^="endTimeInput"]').count() > 0
        ):
            return True

        # フォームが無い場合でも、締め申請の prev/next ナビゲーションと
        # 日別履歴リンクがあれば締め申請画面とみなす。
        if await page.locator('[onclick*="/s/EPSINP03/prev"], [onclick*="/s/EPSINP03/next"]').count() == 0:
            return False
        if await page.locator('[onclick*="/s/EPSINP03/dayHistory/"]').count() == 0:
            return False
        return True

    async def _assert_closeterm_apply_signature() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        if not await _is_closeterm_apply_signature():
            raise KintaiAutomationError("締め申請入力画面シグネチャが不一致です。")

    async def _assert_daily_input_signature() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        has_header = await page.locator("text=勤怠情報").count()
        if has_header == 0:
            raise KintaiAutomationError("入力画面シグネチャが不一致です（勤怠情報見出しなし）。")
        required = ("#startTime", "#endTime")
        for selector in required:
            if await page.locator(selector).count() == 0:
                raise KintaiAutomationError(f"入力画面の必須要素が見つかりません: {selector}")

    async def _assert_mail_signature() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        body_text = await page.locator("body").inner_text()
        # 日々/締め で文言が変わる可能性があるため、共通部分で判定する。
        if ("申請メールを送信します" not in body_text) and ("メール送信ボタン" not in body_text):
            raise KintaiAutomationError("メール送信画面シグネチャが不一致です（説明文なし）。")
        required = (
            'input[name="approverList[0].approverchk"]',
            'input[name="send"][value="メール送信"]',
        )
        for selector in required:
            if await page.locator(selector).count() == 0:
                raise KintaiAutomationError(f"メール送信画面の必須要素が見つかりません: {selector}")

    async def _extract_closeterm_year_month() -> tuple[int, int] | None:
        if page is None:
            return None
        header_text = await page.locator("body").inner_text()
        month_match = _CLOSETERM_MONTH_LABEL_PATTERN.search(header_text)
        if not month_match:
            return None
        return int(month_match.group(1)), int(month_match.group(2))

    async def _extract_closeterm_rows() -> list[dict]:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        # 締め申請は複数日の行が表示されるため、対象日の行インデックス（i）を抽出して操作する。
        rows = await page.evaluate(
            """
            () => {
              const results = [];
              const trs = Array.from(document.querySelectorAll("tr"));
              for (const row of trs) {
                const firstCell = row.querySelector("th,td");
                if (!firstCell) continue;
                const dayText = (firstCell.innerText || "").trim();
                const dm = dayText.match(/^(\\d{1,2})\\s*日/);
                if (!dm) continue;
                const day = parseInt(dm[1], 10);

                // 「締め申請」日別行には、インデックス付きの input/id や per-row ボタンが存在する。
                // これに該当しない行（例: 合計/締め申請ボタン行）は除外する。
                const hasDailyElements = row.querySelector(
                  'input[id^="weekCnt"], input[id^="holidayflg"], input[id^="startTimeInput"], input[id^="remark"], input[name="regist"], ' +
                  '[onclick*="apply("], [onclick*="setRegTime("], [onclick*="pullBack"], ' +
                  '[onclick*="/s/EPSINP03/dayHistory/"], [onclick*="/s/EPSINP03/remarkAdvance/"]'
                );
                if (!hasDailyElements) continue;

                let idx = null;

                // 可能なら id の末尾数字（インデックス）から抽出する。
                const idPrefixes = [
                  "startTimeInput",
                  "endTimeInput",
                  "rstTimeInput",
                  "nightRstTimeInput",
                  "workPlaceKbnOffice",
                  "workPlaceKbnHome",
                  "remark",
                ];
                for (const prefix of idPrefixes) {
                  const el = row.querySelector(`input[id^=\"${prefix}\"]`);
                  if (!el) continue;
                  const m = (el.id || "").match(/(\\d+)$/);
                  if (m) {
                    idx = parseInt(m[1], 10);
                    break;
                  }
                }

                // 申請済み行などで入力要素が無い場合は onclick から補完する。
                if (idx === null) {
                  const onclickEls = Array.from(row.querySelectorAll("[onclick]"));
                  for (const el of onclickEls) {
                    const onclick = (el.getAttribute("onclick") || "").trim();
                    // apply(14); / setRegTime(14);
                    let m = onclick.match(/(?:apply|setRegTime)\\((\\d+)\\)/);
                    if (m) {
                      idx = parseInt(m[1], 10);
                      break;
                    }
                    // commonSubmit(...,'14');
                    m = onclick.match(/'(\\d+)'\\s*\\)\\s*;?/);
                    if (m) {
                      idx = parseInt(m[1], 10);
                      break;
                    }
                  }
                }

                const hasApply = !!row.querySelector('input[name="regist"][value="申請"]');
                const hasCancel = !!row.querySelector('input[name="regist"][value="申請取消"]');
                results.push({ idx, day, dayText, hasApply, hasCancel });
              }
              return results;
            }
            """
        )
        if not isinstance(rows, list):
            return []
        return [r for r in rows if isinstance(r, dict)]

    async def _ensure_closeterm_apply_page(target_date: dt.date | None = None) -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")

        if await _is_basic_info_selection_signature():
            await _select_basic_info_close_apply(target_date=target_date)

        # ログイン直後に日々申請タブへ着地することがあるため、必ず「締め申請」を選択する。
        if not await _is_closeterm_apply_signature():
            # e-TimeCard のタブ遷移は commonSubmit(...) による POST で実装されているため、
            # URL 直叩き（page.goto）ではログイン画面へ戻される。必ずタブクリックで遷移する。
            close_tab = page.locator('a[onclick*="/s/EPSINP03/"], [onclick*="/s/EPSINP03/"]')
            if await close_tab.count() == 0:
                # 古い導線/別DOMの場合はテキスト/closetermApply を手掛かりにする。
                close_tab = page.locator('a[href*="closetermApply"], [onclick*="closetermApply"]')
            if await close_tab.count() == 0:
                close_tab = page.locator(
                    'a:has-text("締め申請"), button:has-text("締め申請"), '
                    '[role="tab"]:has-text("締め申請"), [onclick]:has-text("締め申請"), '
                    'li:has-text("締め申請"), div:has-text("締め申請")'
                )
            if await close_tab.count() == 0:
                raise KintaiAutomationError("締め申請タブが見つかりませんでした。")
            active_logger.info("[kintai] navigating to close apply tab")
            await close_tab.first.click()
            await page.wait_for_load_state("networkidle")
            await asyncio.sleep(0.2)
            await _assert_allowed_url()
            if await _is_basic_info_selection_signature():
                await _select_basic_info_close_apply(target_date=target_date)

        await _assert_closeterm_apply_signature()

        if target_date is None:
            return

        ym = await _extract_closeterm_year_month()
        rows = await _extract_closeterm_rows()
        visible_days = {
            int(r.get("day"))
            for r in rows
            if r.get("day") is not None and r.get("idx") is not None
        }
        if ym == (target_date.year, target_date.month) and int(target_date.day) in visible_days:
            return

        await _open_basic_info_selection_page()
        await _select_basic_info_close_apply(target_date=target_date)
        await _assert_closeterm_apply_signature()

    async def _closeterm_has_input_form() -> bool:
        if page is None:
            return False
        return bool(
            await page.locator('input[id^="startTimeInput"]').count() > 0
            and await page.locator('input[id^="endTimeInput"]').count() > 0
        )

    async def _click_closeterm_status_tab(label: str) -> None:
        """締め申請画面の状態タブ（未申請/申請中/承認済）をクリックする。

        DOMが環境によって揺れるため、ul/li の構造から「タブらしい」コンテナを推定してクリックする。
        クリックできない場合は異常として停止する（誤操作防止）。
        """
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")

        await _assert_closeterm_apply_signature()

        handle = await page.evaluate_handle(
            """
            (label) => {
              const norm = (s) => (s || "").replace(/[\\s\\u00a0]+/g, "").trim();
              const target = norm(label);
              const expected = ["未申請", "申請中", "承認済"].map(norm);

              const uls = Array.from(document.querySelectorAll("ul"));
              const containers = [];
              for (const ul of uls) {
                const lis = Array.from(ul.querySelectorAll(":scope > li"));
                if (lis.length < 2 || lis.length > 6) continue;
                const liTexts = lis.map((li) => norm(li.textContent));
                const matchCount = expected.filter((t) => liTexts.some((x) => x.includes(t))).length;
                if (matchCount < 2) continue;
                containers.push({ ul, matchCount, len: lis.length });
              }
              containers.sort((a, b) => (b.matchCount - a.matchCount) || (a.len - b.len));
              const container = containers[0]?.ul || null;

              const root = container || document.body;
              const lis = Array.from(root.querySelectorAll("li"));
              const li = lis.find((x) => norm(x.textContent).includes(target)) || null;
              if (!li) return null;

              const clickTarget =
                li.querySelector("a[onclick],a[href],button,[role='tab'],[onclick]") ||
                li;
              return clickTarget;
            }
            """,
            label,
        )
        el = handle.as_element()
        if el is None:
            raise KintaiAutomationError(f"締め申請画面の状態タブが見つかりませんでした: {label}")

        await el.click(no_wait_after=True)
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(0.2)
        await _assert_allowed_url()
        if await _is_basic_info_selection_signature():
            await _select_basic_info_close_apply()
        await _assert_closeterm_apply_signature()

    async def _try_ensure_closeterm_unsubmitted_editable() -> bool:
        """締め申請画面を「未申請（編集可能）」状態にできるなら切り替える。

        画面状態によっては未申請へ切り替えできないことがあるため、失敗しても例外にせず False を返す。
        """
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")

        await _assert_closeterm_apply_signature()

        # すでに入力フォームがあるなら未申請扱いとして続行する。
        if await _closeterm_has_input_form():
            return True

        # タブが「申請中/承認済」に残っていることがあるため、明示的に「未申請」を選択する。
        try:
            await _click_closeterm_status_tab("未申請")
        except KintaiAutomationError:
            return False
        return await _closeterm_has_input_form()

    async def _click_closeterm_prev() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        prev = page.locator('a[onclick*="/s/EPSINP03/prev"], [onclick*="/s/EPSINP03/prev"]')
        if await prev.count() == 0:
            raise KintaiAutomationError("締め申請画面の前（prev）ボタンが見つかりませんでした。")
        await prev.first.click()
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(0.2)
        await _assert_allowed_url()
        if await _is_basic_info_selection_signature():
            await _select_basic_info_close_apply()
        await _assert_closeterm_apply_signature()

    async def _click_closeterm_next() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")
        nxt = page.locator('a[onclick*="/s/EPSINP03/next"], [onclick*="/s/EPSINP03/next"]')
        if await nxt.count() == 0:
            raise KintaiAutomationError("締め申請画面の次（next）ボタンが見つかりませんでした。")
        await nxt.first.click()
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(0.2)
        await _assert_allowed_url()
        if await _is_basic_info_selection_signature():
            await _select_basic_info_close_apply()
        await _assert_closeterm_apply_signature()

    async def _ensure_closeterm_target_date_visible(target_date: dt.date) -> list[dict]:
        """締め申請画面で target_date の行が表示されるまで prev/next を操作する。"""
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")

        for _ in range(12):
            await _assert_closeterm_apply_signature()
            ym = await _extract_closeterm_year_month()
            if ym is None:
                raise KintaiAutomationError("締め申請画面の年月ラベルが取得できませんでした。")
            page_year, page_month = ym

            rows = await _extract_closeterm_rows()
            target_day = int(target_date.day)
            visible_days = sorted(
                {
                    int(r.get("day"))
                    for r in rows
                    if r.get("day") is not None and r.get("idx") is not None
                }
            )

            if (page_year, page_month) != (target_date.year, target_date.month):
                if (page_year, page_month) > (target_date.year, target_date.month):
                    await _click_closeterm_prev()
                    continue
                await _click_closeterm_next()
                continue

            if target_day in visible_days:
                return rows

            if visible_days:
                if target_day < min(visible_days):
                    await _click_closeterm_prev()
                    continue
                if target_day > max(visible_days):
                    await _click_closeterm_next()
                    continue

            break

        ym = await _extract_closeterm_year_month()
        rows = await _extract_closeterm_rows()
        visible_days = sorted(
            {
                int(r.get("day"))
                for r in rows
                if r.get("day") is not None and r.get("idx") is not None
            }
        )
        raise KintaiAutomationError(
            "締め申請画面で対象日の行が表示されませんでした。"
            f"target_date={target_date.isoformat()} page_ym={ym} "
            f"visible_days={visible_days} url={page.url}"
        )

    async def _get_closeterm_row_locator(row_index: int, target_day: int):
        """締め申請の対象行(tr)を返す。入力欄が無い画面でも特定できるように複数の手掛かりを使う。"""
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")

        # 入力欄がある場合は id 末尾インデックスが使える。
        anchor_locator = page.locator(f"#remark{row_index}")
        if await anchor_locator.count() == 0:
            anchor_locator = page.locator(f"#startTimeInput{row_index}")
        if await anchor_locator.count() > 0:
            return anchor_locator.first.locator("xpath=ancestor::tr[1]")

        # 入力欄が無い場合は日別履歴リンクの onclick 末尾インデックスから特定する。
        idx_str = str(int(row_index))
        day_history_anchor = page.locator(
            f"xpath=//*[@onclick and contains(@onclick, \"/s/EPSINP03/dayHistory/\") and contains(@onclick, \"'{idx_str}'\")]"
        )
        if await day_history_anchor.count() == 0:
            day_history_anchor = page.locator(
                f"xpath=//*[@onclick and contains(@onclick, \"/s/EPSINP03/remarkAdvance/\") and contains(@onclick, \"'{idx_str}'\")]"
            )
        if await day_history_anchor.count() > 0:
            return day_history_anchor.first.locator("xpath=ancestor::tr[1]")

        # 最後の手段: 日付(XX日)で行を拾う（同一日が複数あった場合は誤操作防止のため停止）。
        day_row = page.locator(
            f'xpath=//tr[starts-with(normalize-space((./th|./td)[1]), "{int(target_day)}日")]'
        )
        if await day_row.count() == 1:
            return day_row.first
        if await day_row.count() > 1:
            raise KintaiAutomationError(
                "対象日の行が複数見つかったため停止しました。"
                f"target_day={target_day} count={await day_row.count()}"
            )
        raise KintaiAutomationError("対象日の行アンカー要素が見つかりませんでした。")

    async def _ensure_closing_mail_request_checked() -> None:
        if page is None:
            raise KintaiAutomationError("ページが初期化されていません。")

        # 締め承認申請時の「締め承認の依頼メールを送信する」チェックボックス。
        # 画面に closingChk1/closingChk2 が存在するため両方ONにする。
        closing_checks = page.locator(
            'input[type="checkbox"][id^="closingChk"], input[type="checkbox"][name^="closingChk"]'
        )
        if await closing_checks.count() == 0:
            raise KintaiAutomationError(
                "締め承認の依頼メールを送信するチェックボックスが見つかりませんでした。"
            )
        for i in range(await closing_checks.count()):
            checkbox = closing_checks.nth(i)
            if not await checkbox.is_checked():
                await checkbox.check(force=True)
            if not await checkbox.is_checked():
                raise KintaiAutomationError(
                    "締め承認の依頼メールを送信するチェックがONになりませんでした。"
                    f" index={i}"
                )

    async def _extract_date_label() -> str:
        if page is None:
            return ""
        header_text = await page.locator("body").inner_text()
        match = _DATE_LABEL_PATTERN.search(header_text)
        if not match:
            return ""
        month = int(match.group(1))
        day = int(match.group(2))
        return f"{month:02d}-{day:02d}"

    async def _handle_dialog(dialog) -> None:
        # playwright のバージョン差で message が property の場合と method の場合があるため両対応。
        message_attr = getattr(dialog, "message", "")
        raw_message = message_attr() if callable(message_attr) else message_attr
        message = (raw_message or "").strip()
        dialog_messages.append(message)
        if message in _ALLOWED_DIALOG_MESSAGES:
            await dialog.accept()
            return
        unexpected_dialog_messages.append(message)
        await dialog.dismiss()

    try:
        async with async_playwright() as playwright:
            launch_kwargs: dict[str, object] = {"headless": config.headless}
            if slow_mo_ms > 0:
                launch_kwargs["slow_mo"] = slow_mo_ms
            browser = await playwright.chromium.launch(**launch_kwargs)
            context = await browser.new_context(
                locale="ja-JP",
                timezone_id=config.timezone,
            )
            page = await context.new_page()
            timeout_ms = max(5, config.navigation_timeout_seconds) * 1000
            page.set_default_timeout(timeout_ms)
            page.on("dialog", lambda dialog: asyncio.create_task(_handle_dialog(dialog)))

            async def _maybe_hold() -> None:
                if hold_seconds <= 0:
                    return
                if page is None:
                    await asyncio.sleep(hold_seconds)
                    return
                active_logger.info(
                    "[kintai] debug hold seconds=%s headless=%s url=%s",
                    hold_seconds,
                    config.headless,
                    page.url,
                )
                await asyncio.sleep(hold_seconds)

            try:
                await page.goto(config.login_url, wait_until="domcontentloaded")
                await _assert_allowed_url()
                await _assert_login_signature()

                await page.locator("#compId").fill(config.corp_id)
                await page.locator("#userId").fill(config.user_id)
                await page.locator('input[name="pwd"]').fill(config.password)
                # ログインボタンのDOMが環境差で変わる（画像リンク or submit）ため、複数パターンに対応。
                login_button = page.locator(
                    'a:has(img[alt="ログイン"]), input[type="submit"], input[type="image"], '
                    'button[type="submit"], button:has-text("ログイン"), input[value="ログイン"]'
                )
                if await login_button.count() > 0:
                    await login_button.first.click()
                else:
                    # 明確な submit 要素が無い場合は Enter 送信を試す。
                    await page.locator('input[name="pwd"]').press("Enter")
                await page.wait_for_load_state("networkidle")
                await asyncio.sleep(0.2)
                await _assert_allowed_url()

                # ログイン失敗時はログイン画面のままになるため、早めに異常系として止める。
                #（以降の処理はログイン後のセッションを前提にしている）
                if (
                    await page.locator("#compId").count() > 0
                    and await page.locator("#userId").count() > 0
                    and await page.locator('input[name="pwd"]').count() > 0
                ):
                    body_text = await page.locator("body").inner_text()
                    # 画面全体を返すとノイズが多いため、メッセージになりそうな行だけ拾う。
                    lines = [line.strip() for line in body_text.splitlines() if line.strip()]
                    hints = [
                        line
                        for line in lines
                        if ("エラー" in line)
                        or ("失敗" in line)
                        or ("正" in line and "入力" in line)
                        or ("パスワード" in line)
                        or ("企業ID" in line)
                        or ("ユーザID" in line)
                    ][:5]
                    extra = f" hints={hints}" if hints else ""
                    raise KintaiAutomationError(
                        "ログイン後もログイン画面が表示されています（認証に失敗した可能性があります）。"
                        + extra
                    )

                await _ensure_closeterm_apply_page(target_date=target_date)

                def _task_ok(task: asyncio.Task[object]) -> bool:
                    if not task.done():
                        return False
                    if task.cancelled():
                        return False
                    return task.exception() is None

                closing_decision = preflight.closing_decision
                skip_daily_assignment = should_skip_daily_assignment_for_catchup_closing(
                    source=source,
                    run_date=run_date,
                    daily_target_date=preflight.daily_target_date,
                    closing_decision=closing_decision,
                )
                daily_due_assignments = (
                    tuple(preflight.daily_work_assignments)
                    if preflight.daily_work_assignments
                    else (
                        (
                            KintaiWorkAssignment(
                                work_date=preflight.daily_target_date,
                                apply_run_date=run_date,
                                start_time=input_start_time,
                                end_time=input_end_time,
                                break_minutes=input_break_minutes,
                                night_break_minutes=input_night_break_minutes,
                                workplace=config_workplace,
                            ),
                        )
                        if preflight.daily_target_date is not None
                        else ()
                    )
                )
                daily_due_assignments = apply_kintai_workplace_override(
                    daily_due_assignments,
                    workplace_override,
                )
                closing_work_dates = (
                    {assignment.work_date for assignment in closing_decision.work_assignments}
                    if closing_decision is not None
                    else set()
                )
                closing_phase_assignments = tuple(
                    assignment for assignment in daily_due_assignments if assignment.work_date in closing_work_dates
                )
                post_closing_assignments = tuple(
                    assignment for assignment in daily_due_assignments if assignment.work_date not in closing_work_dates
                )
                did_closing_approval = False
                closing_skipped_reason = ""
                closing_state = ""
                applied_work_dates: list[str] = []
                already_applied_work_dates: list[str] = []

                async def _resolve_closeterm_assignment_row(
                    assignment: KintaiWorkAssignment,
                ) -> tuple[str, int, object, object]:
                    target_day = assignment.work_date.day
                    await _ensure_closeterm_target_date_visible(assignment.work_date)
                    await _try_ensure_closeterm_unsubmitted_editable()
                    editable = await _closeterm_has_input_form()
                    rows = await _ensure_closeterm_target_date_visible(assignment.work_date)
                    matches = [r for r in rows if r.get("day") == target_day and r.get("idx") is not None]
                    if not matches:
                        available = ", ".join(
                            str(r.get("day"))
                            for r in rows
                            if isinstance(r, dict) and r.get("day") is not None and r.get("idx") is not None
                        )
                        raise KintaiAutomationError(
                            "締め申請画面で対象日の行を特定できませんでした。"
                            f"target_date={assignment.work_date.isoformat()} available_days=[{available}]"
                        )
                    if len(matches) != 1:
                        raise KintaiAutomationError(
                            "締め申請画面で対象日の行が複数見つかりました。"
                            f"target_date={assignment.work_date.isoformat()} matches={matches}"
                        )

                    row_index_raw = matches[0].get("idx")
                    if row_index_raw is None:
                        raise KintaiAutomationError(
                            "締め申請画面で対象日の行インデックスが取得できませんでした。"
                        )
                    row_index = int(row_index_raw)
                    row_locator = await _get_closeterm_row_locator(row_index, target_day)
                    row_apply = row_locator.locator('input[name="regist"][value="申請"]')
                    if await row_apply.count() > 0:
                        return "needs_apply", row_index, row_locator, row_apply

                    row_cancel = row_locator.locator('input[name="regist"][value="申請取消"]')
                    if await row_cancel.count() > 0:
                        return "already_applied", row_index, row_locator, row_apply

                    row_text = (await row_locator.inner_text()).strip()
                    if ("申請中" in row_text) or ("承認済" in row_text):
                        return "already_applied", row_index, row_locator, row_apply

                    if not editable:
                        close_cancel = page.locator('input[name="regist"][value="締め申請取消"]')
                        if await close_cancel.count() > 0:
                            return "already_applied", row_index, row_locator, row_apply

                        current_tab = page.locator("ul.cols4 li.current span, ul.cols4 li.current")
                        current_tab_text = (
                            (await current_tab.first.inner_text()).strip()
                            if await current_tab.count() > 0
                            else ""
                        )
                        if ("申請中" in current_tab_text) or ("承認済" in current_tab_text):
                            return "already_applied", row_index, row_locator, row_apply

                        raise KintaiAutomationError(
                            "締め申請画面が編集不可（入力欄なし）で、対象日が申請済みとも判定できませんでした。"
                            f"target_date={assignment.work_date.isoformat()} url={page.url}"
                        )

                    raise KintaiAutomationError("対象日の申請ボタンが見つかりませんでした。")

                async def _submit_work_assignment(
                    assignment: KintaiWorkAssignment,
                    *,
                    row_index: int,
                    row_apply,
                ) -> None:
                    selected_selector, counterpart_selector = kintai_workplace_selectors(
                        assignment.workplace,
                        row_index=row_index,
                    )
                    selected_locator = page.locator(selected_selector)
                    workplace_label = "オフィス" if assignment.workplace == "office" else "自宅"
                    if await selected_locator.count() == 0:
                        raise KintaiAutomationError(
                            f"対象日の就業場所（{workplace_label}）チェックボックスが見つかりませんでした。"
                        )

                    if not await selected_locator.is_checked():
                        await selected_locator.check(force=True)
                    if not await selected_locator.is_checked():
                        raise KintaiAutomationError(
                            f"対象日の就業場所（{workplace_label}）をチェック状態にできませんでした。"
                        )

                    counterpart_locator = page.locator(counterpart_selector)
                    if await counterpart_locator.count() > 0 and await counterpart_locator.is_checked():
                        await counterpart_locator.uncheck()
                    if await counterpart_locator.count() > 0 and await counterpart_locator.is_checked():
                        raise KintaiAutomationError(
                            "対象日の就業場所チェックを一つに絞れませんでした。"
                        )
                    if not await selected_locator.is_checked():
                        raise KintaiAutomationError(
                            f"対象日の就業場所（{workplace_label}）チェックが解除されました。"
                        )

                    await page.locator(f"#startTimeInput{row_index}").fill(assignment.start_time)
                    await page.locator(f"#endTimeInput{row_index}").fill(assignment.end_time)
                    await page.locator(f"#rstTimeInput{row_index}").fill(assignment.break_minutes)
                    await page.locator(f"#nightRstTimeInput{row_index}").fill(assignment.night_break_minutes)

                    daily_check = page.locator('input[name="dailyChk"]')
                    if await daily_check.count() == 0:
                        raise KintaiAutomationError("dailyChk チェックボックスが見つかりませんでした。")
                    if not await daily_check.is_checked():
                        await daily_check.check(force=True)
                    if not await daily_check.is_checked():
                        raise KintaiAutomationError(
                            "承認者へ日々承認の依頼メールを送信するチェックがONになりませんでした。"
                        )

                    await row_apply.first.click(no_wait_after=True)

                    nav_task = asyncio.create_task(
                        page.wait_for_url(
                            re.compile(r".*/s/(EPSINP02/apply|EPSINP03/cloApply|EPSINP04)/.*")
                        ),
                        name="kintai-wait-apply-url",
                    )
                    mail_task = asyncio.create_task(
                        page.wait_for_selector(
                            'input[name="approverList[0].approverchk"]', state="attached"
                        ),
                        name="kintai-wait-mail-form",
                    )
                    _, pending = await asyncio.wait(
                        {nav_task, mail_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)

                    if unexpected_dialog_messages:
                        dialogs = ", ".join(unexpected_dialog_messages)
                        raise KintaiAutomationError(
                            f"許可されていない確認ダイアログを検知したため停止しました: {dialogs}"
                        )

                    if not (_task_ok(nav_task) or _task_ok(mail_task)):
                        dialogs = ", ".join(dialog_messages) if dialog_messages else "(none)"
                        raise KintaiAutomationError(
                            "申請後の遷移待ちがタイムアウトしました。"
                            f"current_url={page.url} dialogs={dialogs}"
                        )

                    await page.wait_for_load_state("networkidle")
                    await asyncio.sleep(0.2)
                    await _assert_allowed_url()
                    await _assert_mail_signature()

                    approver_checkbox = page.locator('input[name="approverList[0].approverchk"]')
                    if not await approver_checkbox.is_checked():
                        await approver_checkbox.check()

                    if should_send_mail:
                        await page.locator('input[name="send"][value="メール送信"]').click()
                        sent_mail = True
                        await page.wait_for_load_state("networkidle")
                        await _assert_allowed_url()

                async def _process_assignments(assignments: tuple[KintaiWorkAssignment, ...]) -> None:
                    ordered_assignments = tuple(
                        assignment
                        for _, assignment in sorted(
                            {assignment.work_date: assignment for assignment in assignments}.items()
                        )
                    )
                    for index, assignment in enumerate(ordered_assignments):
                        await _ensure_closeterm_apply_page(target_date=assignment.work_date)
                        row_status, row_index, _row_locator, row_apply = await _resolve_closeterm_assignment_row(
                            assignment
                        )
                        work_date_key = assignment.work_date.isoformat()
                        if row_status == "already_applied":
                            already_applied_work_dates.append(work_date_key)
                            continue

                        await _submit_work_assignment(
                            assignment,
                            row_index=row_index,
                            row_apply=row_apply,
                        )
                        applied_work_dates.append(work_date_key)
                        if index < len(ordered_assignments) - 1:
                            await _ensure_closeterm_apply_page(
                                target_date=ordered_assignments[index + 1].work_date
                            )

                assignments_before_closing = (
                    closing_phase_assignments
                    if closing_decision is not None
                    else (() if skip_daily_assignment else daily_due_assignments)
                )
                if assignments_before_closing:
                    await _process_assignments(assignments_before_closing)
                    if closing_decision is not None:
                        await _ensure_closeterm_apply_page(target_date=closing_decision.period_end)

                if closing_decision is not None:
                    closing_target_date = closing_decision.period_end
                    await _ensure_closeterm_apply_page(target_date=closing_target_date)
                    await _ensure_closeterm_target_date_visible(closing_target_date)

                    if page is None:
                        raise KintaiAutomationError("ページが初期化されていません。")

                    closing_checks = page.locator(
                        'input[type="checkbox"][id^="closingChk"], input[type="checkbox"][name^="closingChk"]'
                    )
                    close_apply = page.locator(
                        'input[name="regist"][value="締め承認申請"], input[name="regist"][value="締め承認再申請"]'
                    )
                    close_cancel = page.locator('input[name="regist"][value="締め申請取消"]')
                    current_tab = page.locator("ul.cols4 li.current span, ul.cols4 li.current")
                    current_tab_text = (
                        (await current_tab.first.inner_text()).strip()
                        if await current_tab.count() > 0
                        else ""
                    )

                    if (await close_apply.count() == 0) or (await closing_checks.count() == 0):
                        if "承認済" in current_tab_text:
                            closing_state = "approved"
                            closing_skipped_reason = (
                                f"締め状況が{current_tab_text}のため締め承認申請をスキップしました。"
                            )
                        elif (await close_cancel.count() > 0) or ("申請中" in current_tab_text):
                            closing_state = "pending"
                            closing_skipped_reason = (
                                f"締め状況が{current_tab_text or '申請中/承認済'}のため締め承認申請をスキップしました。"
                            )
                        else:
                            raise KintaiAutomationError(
                                "締め承認申請に必要な要素が見つかりませんでした。"
                                f"closing_target_date={closing_target_date.isoformat()} url={page.url}"
                            )
                    else:
                        await _ensure_closing_mail_request_checked()
                        await close_apply.first.click(no_wait_after=True)

                        mail_task = asyncio.create_task(
                            page.wait_for_selector(
                                'input[name="approverList[0].approverchk"]', state="attached"
                            ),
                            name="kintai-wait-closing-mail-form",
                        )
                        error_task = asyncio.create_task(
                            page.wait_for_function(
                                "() => document.body && document.body.innerText.includes('締め承認申請を行うことができません')",
                            ),
                            name="kintai-wait-closing-error",
                        )
                        done, pending = await asyncio.wait(
                            {mail_task, error_task},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for task in pending:
                            task.cancel()
                        if pending:
                            await asyncio.gather(*pending, return_exceptions=True)

                        if unexpected_dialog_messages:
                            dialogs = ", ".join(unexpected_dialog_messages)
                            raise KintaiAutomationError(
                                f"許可されていない確認ダイアログを検知したため停止しました: {dialogs}"
                            )

                        if error_task in done and not _task_ok(mail_task):
                            body_text = await page.locator("body").inner_text()
                            lines = [line.strip() for line in body_text.splitlines() if line.strip()]
                            err_lines = [line for line in lines if "締め承認申請" in line or "できません" in line][:5]
                            raise KintaiAutomationError(
                                "締め承認申請ができませんでした。"
                                f"closing_target_date={closing_target_date.isoformat()} url={page.url} "
                                f"errors={err_lines}"
                            )

                        if not _task_ok(mail_task):
                            dialogs = ", ".join(dialog_messages) if dialog_messages else "(none)"
                            raise KintaiAutomationError(
                                "締め承認申請後の遷移待ちがタイムアウトしました。"
                                f"current_url={page.url} dialogs={dialogs}"
                            )

                        await page.wait_for_load_state("networkidle")
                        await asyncio.sleep(0.2)
                        await _assert_allowed_url()
                        await _assert_mail_signature()

                        approver_checkbox = page.locator('input[name="approverList[0].approverchk"]')
                        if not await approver_checkbox.is_checked():
                            await approver_checkbox.check()

                        if should_send_mail:
                            await page.locator('input[name="send"][value="メール送信"]').click()
                            sent_mail = True
                            await page.wait_for_load_state("networkidle")
                            await _assert_allowed_url()

                        did_closing_approval = True

                should_process_post_closing_assignments = bool(
                    post_closing_assignments
                    and (
                        closing_decision is None
                        or did_closing_approval
                        or closing_state == "approved"
                        or not skip_daily_assignment
                    )
                )
                if should_process_post_closing_assignments:
                    await _ensure_closeterm_apply_page(target_date=post_closing_assignments[0].work_date)
                    await _process_assignments(post_closing_assignments)

                latest_daily_assignment = daily_due_assignments[-1] if daily_due_assignments else None
                daily_work_date_key = (
                    latest_daily_assignment.work_date.isoformat() if latest_daily_assignment is not None else ""
                )
                daily_skipped = bool(
                    daily_work_date_key and daily_work_date_key in already_applied_work_dates
                )
                if did_closing_approval:
                    if applied_work_dates:
                        reason = "不足分の勤怠処理と締め承認申請が完了しました。"
                    else:
                        reason = "必要な勤怠は申請済みで、締め承認申請が完了しました。"
                elif closing_skipped_reason:
                    if applied_work_dates:
                        reason = "不足分の勤怠処理は完了しました。 " + closing_skipped_reason
                    else:
                        reason = closing_skipped_reason
                elif applied_work_dates:
                    reason = "勤怠処理が完了しました。"
                elif daily_skipped:
                    reason = (
                        "対象日（"
                        + daily_work_date_key
                        + "）は申請済みのため勤怠入力をスキップしました。"
                    )
                else:
                    reason = "必要な勤怠は既に申請済みでした。"

                await _save_screenshot()
                await _maybe_hold()
                return KintaiRunResult(
                    ok=True,
                    skipped=not applied_work_dates and not did_closing_approval,
                    sent_mail=sent_mail,
                    reason=_with_context(reason),
                    final_url=page.url,
                    screenshot_path=str(screenshot_path),
                    dialogs=tuple(dialog_messages),
                    source=source,
                )
            except (KintaiAutomationError, PlaywrightTimeoutError) as exc:
                await _save_screenshot()
                await _maybe_hold()
                return KintaiRunResult(
                    ok=False,
                    skipped=False,
                    sent_mail=sent_mail,
                    reason=_with_context(str(exc)),
                    final_url=page.url if page is not None else final_url,
                    screenshot_path=str(screenshot_path),
                    dialogs=tuple(dialog_messages),
                    source=source,
                )
            except Exception as exc:
                await _save_screenshot()
                await _maybe_hold()
                active_logger.exception("[kintai] unexpected error source=%s", source)
                return KintaiRunResult(
                    ok=False,
                    skipped=False,
                    sent_mail=sent_mail,
                    reason=_with_context(format_unexpected_kintai_error(exc)),
                    final_url=page.url if page is not None else final_url,
                    screenshot_path=str(screenshot_path),
                    dialogs=tuple(dialog_messages),
                    source=source,
                )
    except Exception as exc:
        await _save_screenshot()
        active_logger.exception("[kintai] outer error source=%s", source)
        return KintaiRunResult(
            ok=False,
            skipped=False,
            sent_mail=sent_mail,
            reason=_with_context(format_unexpected_kintai_error(exc)),
            final_url=final_url,
            screenshot_path=str(screenshot_path),
            dialogs=tuple(dialog_messages),
            source=source,
        )
