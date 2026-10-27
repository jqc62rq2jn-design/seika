from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
from dataclasses import dataclass
from typing import Any, Mapping
from uuid import uuid4

from external_command_limits import OSASCRIPT_TIMEOUT_SECONDS
from kintai_automation import choose_hhmm
from kintai_automation import iter_shift_schedule_months
from kintai_automation import load_shift_schedule
from kintai_automation import parse_schedule_date
from kintai_automation import parse_target_month


MARKER_PREFIX = "seika-shift-sync"
DEFAULT_CALENDAR_NAME = "カレンダー"

_APPLE_MONTH_NAMES = {
    1: "January",
    2: "February",
    3: "March",
    4: "April",
    5: "May",
    6: "June",
    7: "July",
    8: "August",
    9: "September",
    10: "October",
    11: "November",
    12: "December",
}


class ShiftCalendarSyncError(RuntimeError):
    pass


@dataclass(frozen=True)
class ShiftCalendarEvent:
    target_month: str
    work_date: dt.date
    shift_code: str
    title: str
    label: str
    start_at: dt.datetime
    end_at: dt.datetime
    description: str


@dataclass(frozen=True)
class ShiftCalendarSyncResult:
    target_month: str
    calendar_name: str
    deleted_count: int
    created_count: int
    dry_run: bool
    events: tuple[ShiftCalendarEvent, ...]


def _normalize_target_month(schedule: Mapping[str, object], requested_month: str | None) -> str:
    if requested_month:
        parsed = parse_target_month(requested_month)
        if parsed is None:
            raise ShiftCalendarSyncError("target_month は YYYY-MM 形式で指定してください。")
        return parsed
    root_month = parse_target_month(schedule.get("target_month"))
    if root_month is None:
        raise ShiftCalendarSyncError("shift_schedule.json に target_month がありません。")
    return root_month


def _select_month_schedule(schedule: Mapping[str, object], target_month: str) -> dict[str, Any]:
    for month in iter_shift_schedule_months(schedule):
        if parse_target_month(month.get("target_month")) == target_month:
            return dict(month)
    raise ShiftCalendarSyncError(f"target_month={target_month} のシフトが見つかりません。")


def _parse_event_datetime(base_date: dt.date, hhmm: str) -> dt.datetime:
    if len(hhmm) < 4 or not hhmm.isdigit():
        raise ShiftCalendarSyncError(f"時刻形式が不正です: {hhmm}")
    hours = int(hhmm[:-2])
    minutes = int(hhmm[-2:])
    if not 0 <= minutes < 60:
        raise ShiftCalendarSyncError(f"分の値が不正です: {hhmm}")
    day_offset, normalized_hour = divmod(hours, 24)
    return dt.datetime.combine(
        base_date + dt.timedelta(days=day_offset),
        dt.time(hour=normalized_hour, minute=minutes),
    )


def _build_event_description(
    *,
    owner: str,
    target_month: str,
    work_date: dt.date,
    shift_code: str,
    label: str,
    source_path: str,
) -> str:
    return (
        f"{MARKER_PREFIX}|target_month={target_month}|owner={owner}|date={work_date.isoformat()}"
        f"|shift={shift_code}|label={label}|source={source_path}"
    )


def build_shift_calendar_events(
    schedule_month: Mapping[str, object],
    *,
    source_path: str,
) -> tuple[ShiftCalendarEvent, ...]:
    target_month = parse_target_month(schedule_month.get("target_month"))
    if target_month is None:
        raise ShiftCalendarSyncError("月次シフトの target_month が不正です。")

    shift_templates = schedule_month.get("shift_templates")
    if not isinstance(shift_templates, Mapping) or not shift_templates:
        raise ShiftCalendarSyncError(f"target_month={target_month} の shift_templates がありません。")

    entries = schedule_month.get("entries")
    if not isinstance(entries, list):
        raise ShiftCalendarSyncError(f"target_month={target_month} の entries がありません。")

    owner = str(schedule_month.get("owner") or "").strip() or "unknown"
    events: list[ShiftCalendarEvent] = []
    for raw_entry in entries:
        if not isinstance(raw_entry, Mapping):
            continue
        work_date = parse_schedule_date(raw_entry.get("work_date") or raw_entry.get("date"))
        shift_code = str(raw_entry.get("shift") or "").strip()
        if work_date is None or not shift_code:
            continue
        if work_date.strftime("%Y-%m") != target_month:
            continue

        template = shift_templates.get(shift_code)
        if not isinstance(template, Mapping):
            raise ShiftCalendarSyncError(
                f"target_month={target_month} date={work_date.isoformat()} の shift={shift_code} に対応する template がありません。"
            )

        start_time = choose_hhmm(raw_entry.get("start_time"), template.get("start_time"))
        end_time = choose_hhmm(raw_entry.get("end_time"), template.get("end_time"))
        label = str(template.get("label") or "").strip() or f"{start_time}-{end_time}"
        start_at = _parse_event_datetime(work_date, start_time)
        end_at = _parse_event_datetime(work_date, end_time)
        if end_at <= start_at:
            raise ShiftCalendarSyncError(
                f"target_month={target_month} date={work_date.isoformat()} の終了時刻が開始時刻以前です。"
            )

        events.append(
            ShiftCalendarEvent(
                target_month=target_month,
                work_date=work_date,
                shift_code=shift_code,
                title=f"シフト{shift_code}",
                label=label,
                start_at=start_at,
                end_at=end_at,
                description=_build_event_description(
                    owner=owner,
                    target_month=target_month,
                    work_date=work_date,
                    shift_code=shift_code,
                    label=label,
                    source_path=source_path,
                ),
            )
        )
    return tuple(sorted(events, key=lambda event: (event.start_at, event.title)))


def _applescript_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _render_applescript_date(var_name: str, value: dt.datetime) -> str:
    return "\n".join(
        (
            f"set {var_name} to current date",
            f"set year of {var_name} to {value.year}",
            f"set month of {var_name} to {_APPLE_MONTH_NAMES[value.month]}",
            f"set day of {var_name} to {value.day}",
            f"set time of {var_name} to {(value.hour * 3600) + (value.minute * 60) + value.second}",
        )
    )


def render_calendar_sync_applescript(
    events: tuple[ShiftCalendarEvent, ...],
    *,
    target_month: str,
    calendar_name: str = DEFAULT_CALENDAR_NAME,
    transaction_token: str | None = None,
) -> str:
    token = transaction_token or uuid4().hex
    if re.fullmatch(r"[0-9a-f]{32}", token) is None:
        raise ShiftCalendarSyncError("Calendar同期transaction tokenが不正です。")
    month_start = dt.datetime.strptime(f"{target_month}-01 00:00", "%Y-%m-%d %H:%M")
    if month_start.month == 12:
        next_month_start = month_start.replace(year=month_start.year + 1, month=1)
    else:
        next_month_start = month_start.replace(month=month_start.month + 1)

    select_calendar = (
        f'set targetCal to first calendar whose name is {_applescript_quote(calendar_name)} and writable is true'
        if calendar_name
        else "set targetCal to first calendar whose writable is true"
    )
    marker = f"target_month={target_month}"
    transaction_marker = f"{MARKER_PREFIX}-staging|token={token}"
    event_blocks: list[str] = []
    for index, event in enumerate(events, start=1):
        start_var = f"eventStart{index}"
        end_var = f"eventEnd{index}"
        staged_var = f"stagedEvent{index}"
        staging_description = f"{transaction_marker}|{event.description}"
        final_description = f"{event.description}|sync_token={token}"
        event_blocks.extend(
            (
                _render_applescript_date(start_var, event.start_at),
                _render_applescript_date(end_var, event.end_at),
                (
                    "tell targetCal\n"
                    f"    set {staged_var} to make new event with properties {{summary:{_applescript_quote(event.title)}, start date:{start_var}, end date:{end_var}, description:{_applescript_quote(staging_description)}}}\n"
                    "end tell"
                ),
                f"copy {staged_var} to end of stagedEvents",
                f"copy {_applescript_quote(final_description)} to end of finalDescriptions",
                "set createdCount to createdCount + 1",
            )
        )

    body = [
        'tell application "Calendar"',
        f"    {select_calendar}",
        "    if targetCal is missing value then error \"書き込み可能なカレンダーが見つかりません。\"",
        f"    set markerPrefix to {_applescript_quote(MARKER_PREFIX)}",
        f"    set monthMarker to {_applescript_quote(marker)}",
        f"    set transactionMarker to {_applescript_quote(transaction_marker)}",
        _render_applescript_date("rangeStart", month_start),
        _render_applescript_date("rangeEnd", next_month_start),
        "    set existingEvents to every event of targetCal",
        "    set eventsToDelete to {}",
        "    set oldSnapshots to {}",
        "    set deletedSnapshots to {}",
        "    set stagedEvents to {}",
        "    set finalDescriptions to {}",
        "    set deletedCount to 0",
        "    set createdCount to 0",
        f"    set expectedCount to {len(events)}",
        "    repeat with existingEvent in existingEvents",
        "        set eventStartDate to start date of existingEvent",
        "        if eventStartDate is less than rangeStart or eventStartDate is greater than or equal to rangeEnd then",
        "            -- skip events outside target month",
        "        else",
        "        try",
        "            set descText to description of existingEvent",
        "        on error",
        "            set descText to \"\"",
        "        end try",
        "        if descText is not \"\" and (offset of markerPrefix in descText) is 1 and descText contains monthMarker then",
        "            copy existingEvent to end of eventsToDelete",
        "            set oldSummary to summary of existingEvent",
        "            copy start date of existingEvent to oldStart",
        "            copy end date of existingEvent to oldEnd",
        "            copy {oldSummary, oldStart, oldEnd, descText} to end of oldSnapshots",
        "        end if",
        "        end if",
        "    end repeat",
        "    try",
        *event_blocks,
        "        if createdCount is not expectedCount then error \"staging event count mismatch\"",
        "        set verifiedCount to 0",
        "        repeat with stagedEventRef in stagedEvents",
        "            set stagedEvent to contents of stagedEventRef",
        "            set stagedDescription to description of stagedEvent",
        "            if stagedDescription contains transactionMarker then set verifiedCount to verifiedCount + 1",
        "        end repeat",
        "        if verifiedCount is not expectedCount then error \"staging event verification failed\"",
        "        repeat with eventIndex from 1 to expectedCount",
        "            set stagedEvent to item eventIndex of stagedEvents",
        "            set description of stagedEvent to item eventIndex of finalDescriptions",
        "        end repeat",
        "        set promotedCount to 0",
        "        repeat with eventIndex from 1 to expectedCount",
        "            set stagedEvent to item eventIndex of stagedEvents",
        "            if description of stagedEvent is item eventIndex of finalDescriptions then set promotedCount to promotedCount + 1",
        "        end repeat",
        "        if promotedCount is not expectedCount then error \"staging event promotion failed\"",
        "        repeat with existingIndex from 1 to count of eventsToDelete",
        "            set existingEvent to item existingIndex of eventsToDelete",
        "            delete existingEvent",
        "            copy item existingIndex of oldSnapshots to end of deletedSnapshots",
        "            set deletedCount to deletedCount + 1",
        "        end repeat",
        '    return "calendar=" & (name of targetCal) & "|deleted=" & deletedCount & "|created=" & createdCount',
        "    on error originalMessage number originalNumber",
        "        set rollbackFailed to false",
        "        set restoredCount to 0",
        "        repeat with oldSnapshotRef in deletedSnapshots",
        "            try",
        "                set oldSnapshot to contents of oldSnapshotRef",
        "                set oldSummary to item 1 of oldSnapshot",
        "                set oldStart to item 2 of oldSnapshot",
        "                set oldEnd to item 3 of oldSnapshot",
        "                set oldDescription to item 4 of oldSnapshot",
        "                tell targetCal",
        "                    make new event with properties {summary:oldSummary, start date:oldStart, end date:oldEnd, description:oldDescription}",
        "                end tell",
        "                set restoredCount to restoredCount + 1",
        "            on error",
        "                set rollbackFailed to true",
        "            end try",
        "        end repeat",
        "        if restoredCount is not (count of deletedSnapshots) then set rollbackFailed to true",
        "        if rollbackFailed is false then",
        "            repeat with stagedEventRef in stagedEvents",
        "                try",
        "                    set stagedEvent to contents of stagedEventRef",
        "                    delete stagedEvent",
        "                on error",
        "                    set rollbackFailed to true",
        "                end try",
        "            end repeat",
        "        end if",
        "        if rollbackFailed then",
        "            error \"calendar sync failed; rollback=failed; original=\" & originalMessage number originalNumber",
        "        else",
        "            error \"calendar sync failed; rollback=ok; original=\" & originalMessage number originalNumber",
        "        end if",
        "    end try",
        "end tell",
    ]
    return "\n".join(body)


def render_calendar_staging_cleanup_applescript(
    *,
    transaction_token: str,
    calendar_name: str = DEFAULT_CALENDAR_NAME,
) -> str:
    if re.fullmatch(r"[0-9a-f]{32}", transaction_token) is None:
        raise ShiftCalendarSyncError("Calendar同期transaction tokenが不正です。")
    select_calendar = (
        f'set targetCal to first calendar whose name is {_applescript_quote(calendar_name)} and writable is true'
        if calendar_name
        else "set targetCal to first calendar whose writable is true"
    )
    transaction_marker = f"{MARKER_PREFIX}-staging|token={transaction_token}"
    return "\n".join(
        (
            'tell application "Calendar"',
            f"    {select_calendar}",
            "    if targetCal is missing value then error \"書き込み可能なカレンダーが見つかりません。\"",
            f"    set transactionMarker to {_applescript_quote(transaction_marker)}",
            "    set stagedEvents to {}",
            "    repeat with existingEvent in every event of targetCal",
            "        try",
            "            set descText to description of existingEvent",
            "        on error",
            "            set descText to \"\"",
            "        end try",
            "        if descText contains transactionMarker then copy existingEvent to end of stagedEvents",
            "    end repeat",
            "    set cleanupCount to 0",
            "    repeat with stagedEvent in stagedEvents",
            "        delete stagedEvent",
            "        set cleanupCount to cleanupCount + 1",
            "    end repeat",
            '    return "cleaned=" & cleanupCount',
            "end tell",
        )
    )


def _parse_sync_result(stdout: str, *, target_month: str, dry_run: bool, events: tuple[ShiftCalendarEvent, ...]) -> ShiftCalendarSyncResult:
    values: dict[str, str] = {}
    for part in (stdout or "").strip().split("|"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        values[key.strip()] = value.strip()
    return ShiftCalendarSyncResult(
        target_month=target_month,
        calendar_name=values.get("calendar", ""),
        deleted_count=int(values.get("deleted", "0")),
        created_count=int(values.get("created", "0")),
        dry_run=dry_run,
        events=events,
    )


def _cleanup_staged_calendar_events(
    *,
    transaction_token: str,
    calendar_name: str,
) -> tuple[bool, str]:
    cleanup_script = render_calendar_staging_cleanup_applescript(
        transaction_token=transaction_token,
        calendar_name=calendar_name,
    )
    try:
        completed = subprocess.run(
            ["osascript", "-e", cleanup_script],
            capture_output=True,
            text=True,
            check=False,
            timeout=OSASCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return False, "staging cleanup timed out"
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip() or str(completed.returncode)
        return False, f"staging cleanup failed: {detail}"
    return True, ""


def sync_shift_month_to_calendar(
    schedule_path: str,
    *,
    target_month: str | None = None,
    calendar_name: str = DEFAULT_CALENDAR_NAME,
    dry_run: bool = False,
) -> ShiftCalendarSyncResult:
    schedule, schedule_error = load_shift_schedule(schedule_path)
    if schedule is None:
        raise ShiftCalendarSyncError(schedule_error or "shift_schedule.json を読み込めませんでした。")
    resolved_month = _normalize_target_month(schedule, target_month)
    month_schedule = _select_month_schedule(schedule, resolved_month)
    events = build_shift_calendar_events(month_schedule, source_path=schedule_path)
    if dry_run:
        return ShiftCalendarSyncResult(
            target_month=resolved_month,
            calendar_name=calendar_name,
            deleted_count=0,
            created_count=len(events),
            dry_run=True,
            events=events,
        )

    transaction_token = uuid4().hex
    script = render_calendar_sync_applescript(
        events,
        target_month=resolved_month,
        calendar_name=calendar_name,
        transaction_token=transaction_token,
    )
    try:
        completed = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            check=False,
            timeout=OSASCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        cleanup_ok, cleanup_error = _cleanup_staged_calendar_events(
            transaction_token=transaction_token,
            calendar_name=calendar_name,
        )
        cleanup_detail = (
            "staging cleanupは完了しました。"
            if cleanup_ok
            else f"staging cleanupも失敗しました: {cleanup_error}"
        )
        raise ShiftCalendarSyncError(
            f"Calendar 連携がタイムアウトしました。{cleanup_detail}"
        ) from exc
    if completed.returncode != 0:
        stderr = (completed.stderr or "").strip()
        cleanup_ok, cleanup_error = _cleanup_staged_calendar_events(
            transaction_token=transaction_token,
            calendar_name=calendar_name,
        )
        cleanup_detail = "" if cleanup_ok else f"; {cleanup_error}"
        raise ShiftCalendarSyncError(
            f"Calendar 連携に失敗しました: {stderr or completed.returncode}{cleanup_detail}"
        )
    result = _parse_sync_result(
        completed.stdout,
        target_month=resolved_month,
        dry_run=False,
        events=events,
    )
    if result.created_count != len(events):
        raise ShiftCalendarSyncError(
            "Calendar 連携の作成件数が一致しません。"
            f" expected={len(events)} actual={result.created_count}"
        )
    return result


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="shift_schedule.json を macOS Calendar に同期します。")
    parser.add_argument(
        "--schedule",
        default="ops/kintai/shift_schedule.json",
        help="読み込む shift_schedule.json のパス",
    )
    parser.add_argument(
        "--month",
        dest="target_month",
        default="",
        help="同期対象の target_month (YYYY-MM)。未指定時は JSON の target_month を使う。",
    )
    parser.add_argument(
        "--calendar-name",
        default=DEFAULT_CALENDAR_NAME,
        help="同期先カレンダー名。既定はiCloudの「カレンダー」。",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Calendar へは書き込まず、同期対象イベントだけ出力する。",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    result = sync_shift_month_to_calendar(
        args.schedule,
        target_month=(args.target_month or "").strip() or None,
        calendar_name=(args.calendar_name or "").strip(),
        dry_run=bool(args.dry_run),
    )
    payload = {
        "target_month": result.target_month,
        "calendar_name": result.calendar_name,
        "deleted_count": result.deleted_count,
        "created_count": result.created_count,
        "dry_run": result.dry_run,
        "events": [
            {
                "date": event.work_date.isoformat(),
                "shift": event.shift_code,
                "title": event.title,
                "label": event.label,
                "start_at": event.start_at.isoformat(timespec="minutes"),
                "end_at": event.end_at.isoformat(timespec="minutes"),
            }
            for event in result.events
        ],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
