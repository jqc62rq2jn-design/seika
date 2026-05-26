from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from kintai_automation import iter_shift_schedule_months
from kintai_automation import load_shift_schedule
from kintai_automation import parse_schedule_date
from kintai_automation import parse_target_month


DEFAULT_SCHEDULE_PATH = "ops/kintai/shift_schedule.json"
DEFAULT_SHIFT_CODE = "H"


class ShiftAlarmTargetError(RuntimeError):
    pass


@dataclass(frozen=True)
class ShiftDateCheckResult:
    target_date: dt.date
    shift_code: str
    matches: bool
    target_month: str


@dataclass(frozen=True)
class AnyShiftDateCheckResult:
    target_date: dt.date
    target_month: str
    has_shift: bool
    matched_shift: str | None


def _normalize_target_month(schedule: Mapping[str, object], requested_month: str | None) -> str:
    if requested_month:
        parsed = parse_target_month(requested_month)
        if parsed is None:
            raise ShiftAlarmTargetError("target_month は YYYY-MM 形式で指定してください。")
        return parsed

    root_month = parse_target_month(schedule.get("target_month"))
    if root_month is None:
        raise ShiftAlarmTargetError("shift_schedule.json に target_month がありません。")
    return root_month


def _select_month_schedule(schedule: Mapping[str, object], target_month: str) -> dict[str, Any]:
    for month in iter_shift_schedule_months(schedule):
        if parse_target_month(month.get("target_month")) == target_month:
            return dict(month)
    raise ShiftAlarmTargetError(f"target_month={target_month} のシフトが見つかりません。")


def list_shift_dates_for_month(
    schedule_path: str,
    *,
    target_month: str,
    shift_code: str = DEFAULT_SHIFT_CODE,
) -> tuple[dt.date, ...]:
    schedule, schedule_error = load_shift_schedule(schedule_path)
    if schedule is None:
        raise ShiftAlarmTargetError(schedule_error or "shift_schedule.json を読み込めませんでした。")

    normalized_month = _normalize_target_month(schedule, target_month)
    month_schedule = _select_month_schedule(schedule, normalized_month)
    entries = month_schedule.get("entries")
    if not isinstance(entries, list):
        raise ShiftAlarmTargetError(f"target_month={normalized_month} の entries がありません。")

    normalized_shift = str(shift_code or "").strip().upper()
    if not normalized_shift:
        raise ShiftAlarmTargetError("shift_code を空にできません。")

    matched_dates: list[dt.date] = []
    for raw_entry in entries:
        if not isinstance(raw_entry, Mapping):
            continue
        work_date = parse_schedule_date(raw_entry.get("work_date") or raw_entry.get("date"))
        entry_shift = str(raw_entry.get("shift") or "").strip().upper()
        if work_date is None or entry_shift != normalized_shift:
            continue
        if work_date.strftime("%Y-%m") != normalized_month:
            continue
        matched_dates.append(work_date)
    return tuple(sorted(matched_dates))


def check_shift_on_date(
    schedule_path: str,
    *,
    target_date: dt.date,
    shift_code: str = DEFAULT_SHIFT_CODE,
) -> ShiftDateCheckResult:
    target_month = target_date.strftime("%Y-%m")
    matched_dates = list_shift_dates_for_month(
        schedule_path,
        target_month=target_month,
        shift_code=shift_code,
    )
    normalized_shift = str(shift_code or "").strip().upper()
    return ShiftDateCheckResult(
        target_date=target_date,
        shift_code=normalized_shift,
        matches=target_date in matched_dates,
        target_month=target_month,
    )


def check_any_shift_on_date(
    schedule_path: str,
    *,
    target_date: dt.date,
) -> AnyShiftDateCheckResult:
    schedule, schedule_error = load_shift_schedule(schedule_path)
    if schedule is None:
        raise ShiftAlarmTargetError(schedule_error or "shift_schedule.json を読み込めませんでした。")

    target_month = target_date.strftime("%Y-%m")
    month_schedule = _select_month_schedule(schedule, target_month)
    entries = month_schedule.get("entries")
    if not isinstance(entries, list):
        raise ShiftAlarmTargetError(f"target_month={target_month} の entries がありません。")

    matched_shift: str | None = None
    for raw_entry in entries:
        if not isinstance(raw_entry, Mapping):
            continue
        work_date = parse_schedule_date(raw_entry.get("work_date") or raw_entry.get("date"))
        entry_shift = str(raw_entry.get("shift") or "").strip().upper()
        if work_date is None or not entry_shift:
            continue
        if work_date != target_date:
            continue
        matched_shift = entry_shift
        break

    return AnyShiftDateCheckResult(
        target_date=target_date,
        target_month=target_month,
        has_shift=matched_shift is not None,
        matched_shift=matched_shift,
    )


def _serialize_month_listing(*, target_month: str, shift_code: str, dates: tuple[dt.date, ...]) -> str:
    return json.dumps(
        {
            "target_month": target_month,
            "shift": shift_code,
            "dates": [value.isoformat() for value in dates],
        },
        ensure_ascii=False,
    )


def _serialize_date_check(result: ShiftDateCheckResult) -> str:
    return json.dumps(
        {
            "date": result.target_date.isoformat(),
            "target_month": result.target_month,
            "shift": result.shift_code,
            "matches": result.matches,
        },
        ensure_ascii=False,
    )


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="shift_schedule.json から指定シフトの対象日を抽出します。",
    )
    parser.add_argument(
        "--schedule",
        default=DEFAULT_SCHEDULE_PATH,
        help="参照する shift_schedule.json のパス。",
    )
    parser.add_argument(
        "--shift",
        default=DEFAULT_SHIFT_CODE,
        help="抽出対象のシフト記号。既定は H。",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--month",
        help="対象月 (YYYY-MM) を指定すると、その月の一致日をすべて返す。",
    )
    group.add_argument(
        "--date",
        help="対象日 (YYYY-MM-DD) を指定すると、その日が一致するかだけ返す。",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    schedule_path = str(Path(args.schedule))
    shift_code = str(args.shift or "").strip().upper()
    if not shift_code:
        raise ShiftAlarmTargetError("shift_code を空にできません。")

    if args.month:
        dates = list_shift_dates_for_month(
            schedule_path,
            target_month=args.month,
            shift_code=shift_code,
        )
        print(_serialize_month_listing(target_month=args.month, shift_code=shift_code, dates=dates))
        return 0

    try:
        target_date = dt.date.fromisoformat(str(args.date))
    except ValueError as exc:
        raise ShiftAlarmTargetError("date は YYYY-MM-DD 形式で指定してください。") from exc

    result = check_shift_on_date(
        schedule_path,
        target_date=target_date,
        shift_code=shift_code,
    )
    print(_serialize_date_check(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
