from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import asdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO
from uuid import uuid4
from zoneinfo import ZoneInfo

from external_command_limits import OSASCRIPT_TIMEOUT_SECONDS
from json_state_backup import JSON_STATE_MAX_BYTES, JsonStateFileTooLargeError, read_json_state_text
from local_text_limits import PID_TEXT_MAX_BYTES, LocalTextFileTooLargeError, read_local_text
from shift_alarm_targets import AnyShiftDateCheckResult
from shift_alarm_targets import DEFAULT_SHIFT_CODE
from shift_alarm_targets import ShiftAlarmTargetError
from shift_alarm_targets import check_any_shift_on_date


DEFAULT_LABEL = "com.tamakuwa.shift-h-alarm"
DEFAULT_CONFIG_PATH = Path("data/shift_h_alarm/config.json")
DEFAULT_TIMEZONE = "Asia/Tokyo"
DEFAULT_HOUR = 17
DEFAULT_MINUTE = 50
DEFAULT_SOUND_PATH = Path("assets/shift_h_alarm/codex_alarm_sample_v2_wake_fixed.aiff")
DEFAULT_REPEAT_INTERVAL_SECONDS = 6
DEFAULT_MAX_RUNTIME_SECONDS = 0
DEFAULT_BOOST_OUTPUT_VOLUME = True
DEFAULT_ALARM_OUTPUT_VOLUME = 100
DEFAULT_NOTIFICATION_TITLE = "シフトアラーム"
DEFAULT_NOTIFICATION_BODY = "今日はシフトがあります。"
DEFAULT_PID_PATH = Path("tmp/shift_h_alarm.pid")
DEFAULT_STOP_DIALOG_BUTTON = "OK"
DEFAULT_STOP_DIALOG_MESSAGE = "アラームを停止するには OK を押してください。"


class ShiftHAlarmError(RuntimeError):
    pass


@dataclass(frozen=True)
class ShiftHAlarmConfig:
    schedule_path: str
    shift_code: str
    timezone: str
    daily_hour: int
    daily_minute: int
    sound_path: str
    repeat_interval_seconds: int
    max_runtime_seconds: int
    boost_output_volume: bool
    alarm_output_volume: int
    notification_title: str
    notification_body: str
    pid_path: str


def default_config_path(repo_root: Path | None = None) -> Path:
    root = repo_root or Path(__file__).resolve().parent
    return root / DEFAULT_CONFIG_PATH


def build_default_config(repo_root: Path | None = None) -> ShiftHAlarmConfig:
    root = repo_root or Path(__file__).resolve().parent
    return ShiftHAlarmConfig(
        schedule_path=str(root / "ops" / "kintai" / "shift_schedule.json"),
        shift_code=DEFAULT_SHIFT_CODE,
        timezone=DEFAULT_TIMEZONE,
        daily_hour=DEFAULT_HOUR,
        daily_minute=DEFAULT_MINUTE,
        sound_path=str(root / DEFAULT_SOUND_PATH),
        repeat_interval_seconds=DEFAULT_REPEAT_INTERVAL_SECONDS,
        max_runtime_seconds=DEFAULT_MAX_RUNTIME_SECONDS,
        boost_output_volume=DEFAULT_BOOST_OUTPUT_VOLUME,
        alarm_output_volume=DEFAULT_ALARM_OUTPUT_VOLUME,
        notification_title=DEFAULT_NOTIFICATION_TITLE,
        notification_body=DEFAULT_NOTIFICATION_BODY,
        pid_path=str(root / DEFAULT_PID_PATH),
    )


def write_config(path: Path, config: ShiftHAlarmConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), ensure_ascii=False, indent=2), encoding="utf-8")


def load_config(path: Path) -> ShiftHAlarmConfig:
    try:
        raw = json.loads(read_json_state_text(path, max_bytes=JSON_STATE_MAX_BYTES))
    except FileNotFoundError as exc:
        raise ShiftHAlarmError(f"shift_h_alarm config が見つかりません: {path}") from exc
    except JsonStateFileTooLargeError as exc:
        raise ShiftHAlarmError(f"shift_h_alarm config が大きすぎます: {path}") from exc
    except UnicodeDecodeError as exc:
        raise ShiftHAlarmError(f"shift_h_alarm config をUTF-8として読めません: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ShiftHAlarmError(f"shift_h_alarm config の形式が不正です: {exc}") from exc
    if not isinstance(raw, dict):
        raise ShiftHAlarmError("shift_h_alarm config は辞書である必要があります。")

    config = ShiftHAlarmConfig(
        schedule_path=str(raw.get("schedule_path") or "").strip(),
        shift_code=str(raw.get("shift_code") or DEFAULT_SHIFT_CODE).strip().upper(),
        timezone=str(raw.get("timezone") or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE,
        daily_hour=int(raw.get("daily_hour", DEFAULT_HOUR)),
        daily_minute=int(raw.get("daily_minute", DEFAULT_MINUTE)),
        sound_path=str(raw.get("sound_path") or "").strip() or str(DEFAULT_SOUND_PATH),
        repeat_interval_seconds=int(raw.get("repeat_interval_seconds", DEFAULT_REPEAT_INTERVAL_SECONDS)),
        max_runtime_seconds=int(raw.get("max_runtime_seconds", DEFAULT_MAX_RUNTIME_SECONDS)),
        boost_output_volume=bool(raw.get("boost_output_volume", DEFAULT_BOOST_OUTPUT_VOLUME)),
        alarm_output_volume=int(raw.get("alarm_output_volume", DEFAULT_ALARM_OUTPUT_VOLUME)),
        notification_title=str(raw.get("notification_title") or DEFAULT_NOTIFICATION_TITLE).strip()
        or DEFAULT_NOTIFICATION_TITLE,
        notification_body=str(raw.get("notification_body") or DEFAULT_NOTIFICATION_BODY).strip()
        or DEFAULT_NOTIFICATION_BODY,
        pid_path=str(raw.get("pid_path") or "").strip(),
    )
    validate_config(config)
    return config


def validate_config(config: ShiftHAlarmConfig) -> None:
    if not config.schedule_path:
        raise ShiftHAlarmError("schedule_path が未設定です。")
    if not config.shift_code:
        raise ShiftHAlarmError("shift_code を空にできません。")
    if not (0 <= int(config.daily_hour) <= 23):
        raise ShiftHAlarmError("daily_hour は 0-23 の範囲で指定してください。")
    if not (0 <= int(config.daily_minute) <= 59):
        raise ShiftHAlarmError("daily_minute は 0-59 の範囲で指定してください。")
    if int(config.repeat_interval_seconds) < 0:
        raise ShiftHAlarmError("repeat_interval_seconds は 0 以上で指定してください。")
    if int(config.max_runtime_seconds) < 0:
        raise ShiftHAlarmError("max_runtime_seconds は 0 以上で指定してください。")
    if not (0 <= int(config.alarm_output_volume) <= 100):
        raise ShiftHAlarmError("alarm_output_volume は 0-100 の範囲で指定してください。")
    if not config.sound_path:
        raise ShiftHAlarmError("sound_path が未設定です。")
    if not Path(config.sound_path).exists():
        raise ShiftHAlarmError(f"sound_path が見つかりません: {config.sound_path}")
    if not config.pid_path:
        raise ShiftHAlarmError("pid_path が未設定です。")


def local_today(*, timezone_name: str) -> dt.date:
    tz = ZoneInfo(timezone_name)
    return dt.datetime.now(tz).date()


def should_trigger_today(config: ShiftHAlarmConfig, *, target_date: dt.date | None = None) -> bool:
    result = resolve_shift_status_for_alarm(config, target_date=target_date)
    return result is None or result.has_shift


def resolve_shift_status_for_alarm(
    config: ShiftHAlarmConfig,
    *,
    target_date: dt.date | None = None,
) -> AnyShiftDateCheckResult | None:
    check_date = target_date or local_today(timezone_name=config.timezone)
    try:
        return check_any_shift_on_date(
            config.schedule_path,
            target_date=check_date,
        )
    except ShiftAlarmTargetError:
        # fail-open: 判定できない日は鳴らす
        return None


def _display_notification(title: str, body: str) -> None:
    try:
        subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                f'display notification {json.dumps(body, ensure_ascii=False)} with title {json.dumps(title, ensure_ascii=False)}',
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=OSASCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return


def _start_stop_dialog(*, title: str, message: str, button: str) -> subprocess.Popen[bytes] | None:
    try:
        return subprocess.Popen(
            [
                "/usr/bin/osascript",
                "-e",
                (
                    f"display dialog {json.dumps(message, ensure_ascii=False)} "
                    f"with title {json.dumps(title, ensure_ascii=False)} "
                    f"buttons {{{json.dumps(button, ensure_ascii=False)}}} "
                    f"default button {json.dumps(button, ensure_ascii=False)}"
                ),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None


def _terminate_process(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()


def _consume_stop_dialog_result(
    process: subprocess.Popen[bytes] | None,
) -> tuple[bool, subprocess.Popen[bytes] | None]:
    if process is None:
        return False, None
    return_code = process.poll()
    if return_code is None:
        return False, process
    if return_code == 0:
        return True, None
    return False, None


@dataclass(frozen=True)
class VolumeSettings:
    output_volume: int
    output_muted: bool


def parse_volume_settings(output: str) -> VolumeSettings | None:
    volume_match = re.search(r"output volume:(\d+)", output)
    muted_match = re.search(r"output muted:(true|false)", output)
    if not volume_match or not muted_match:
        return None
    return VolumeSettings(
        output_volume=int(volume_match.group(1)),
        output_muted=muted_match.group(1) == "true",
    )


def get_volume_settings() -> VolumeSettings | None:
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", "get volume settings"],
            check=False,
            capture_output=True,
            text=True,
            timeout=OSASCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return None
    if result.returncode != 0:
        return None
    return parse_volume_settings(result.stdout.strip())


def set_output_volume(volume: int) -> None:
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", f"set volume output volume {int(volume)}"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=OSASCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return


def set_output_muted(muted: bool) -> None:
    command = "set volume with output muted" if muted else "set volume without output muted"
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", command],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=OSASCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return


def apply_alarm_volume(config: ShiftHAlarmConfig) -> VolumeSettings | None:
    previous = get_volume_settings()
    if not config.boost_output_volume:
        return previous
    set_output_muted(False)
    set_output_volume(config.alarm_output_volume)
    return previous


def restore_output_volume(previous: VolumeSettings | None) -> None:
    if previous is None:
        return
    set_output_volume(previous.output_volume)
    set_output_muted(previous.output_muted)


def _pid_is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _alarm_process_script_path() -> str:
    return str(Path(__file__).resolve())


def _get_process_command(pid: int) -> str | None:
    try:
        result = subprocess.run(
            ["/bin/ps", "-o", "command=", "-p", str(pid)],
            check=False,
            capture_output=True,
            text=True,
            timeout=OSASCRIPT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return None
    if result.returncode != 0:
        return None
    command = result.stdout.strip()
    return command or None


def _is_alarm_process(pid: int) -> bool:
    if not _pid_is_running(pid):
        return False
    command = _get_process_command(pid)
    if not command:
        return False
    return _alarm_process_script_path() in command


@dataclass(frozen=True)
class _AlarmPidRecord:
    pid: int
    owner_token: str


@dataclass
class _AlarmPidLease:
    pid_path: Path
    lock_handle: TextIO
    record: _AlarmPidRecord
    released: bool = False

    def release(self) -> None:
        if self.released:
            return
        try:
            if _read_alarm_pid_record(self.pid_path) == self.record:
                _cleanup_pid(self.pid_path)
        finally:
            try:
                fcntl.flock(self.lock_handle.fileno(), fcntl.LOCK_UN)
            finally:
                self.lock_handle.close()
                self.released = True


_PID_RECORD_PATTERN = re.compile(r"^pid=(\d+)\s+token=([0-9a-f]{32})$")


def _alarm_lock_path(pid_path: Path) -> Path:
    return pid_path.with_name(pid_path.name + ".lock")


def _parse_alarm_pid_record(raw: str) -> _AlarmPidRecord | None:
    normalized = raw.strip()
    if normalized.isdigit():
        pid = int(normalized)
        return _AlarmPidRecord(pid=pid, owner_token="") if pid > 0 else None
    match = _PID_RECORD_PATTERN.fullmatch(normalized)
    if match is None:
        return None
    pid = int(match.group(1))
    if pid <= 0:
        return None
    return _AlarmPidRecord(pid=pid, owner_token=match.group(2))


def _read_alarm_pid_record(pid_path: Path) -> _AlarmPidRecord | None:
    try:
        raw = read_local_text(pid_path, max_bytes=PID_TEXT_MAX_BYTES)
    except (FileNotFoundError, OSError, UnicodeDecodeError, LocalTextFileTooLargeError):
        return None
    return _parse_alarm_pid_record(raw)


def _write_alarm_pid_record(pid_path: Path, record: _AlarmPidRecord) -> None:
    pid_path.parent.mkdir(parents=True, exist_ok=True)
    payload = f"pid={record.pid} token={record.owner_token}\n"
    temp_path = pid_path.with_name(f".{pid_path.name}.{record.owner_token}.tmp")
    try:
        with temp_path.open("x", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temp_path.replace(pid_path)
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def _try_lock_alarm_file(lock_handle: TextIO) -> bool:
    try:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _open_alarm_lock(pid_path: Path) -> TextIO:
    lock_path = _alarm_lock_path(pid_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    return lock_path.open("a+", encoding="utf-8")


def _acquire_alarm_pid_lease(pid_path: Path) -> _AlarmPidLease:
    lock_handle = _open_alarm_lock(pid_path)
    if not _try_lock_alarm_file(lock_handle):
        lock_handle.close()
        existing = _read_alarm_pid_record(pid_path)
        suffix = f": pid={existing.pid}" if existing is not None else ""
        raise ShiftHAlarmError(f"すでにアラームが動作中です{suffix}")

    try:
        existing = _read_alarm_pid_record(pid_path)
        if existing is not None and _is_alarm_process(existing.pid):
            raise ShiftHAlarmError(f"すでにアラームが動作中です: pid={existing.pid}")

        record = _AlarmPidRecord(pid=os.getpid(), owner_token=uuid4().hex)
        _write_alarm_pid_record(pid_path, record)
    except Exception:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        lock_handle.close()
        raise
    return _AlarmPidLease(pid_path=pid_path, lock_handle=lock_handle, record=record)


def _cleanup_pid(pid_path: Path) -> None:
    try:
        pid_path.unlink()
    except FileNotFoundError:
        return


def stop_alarm_process(pid_path: Path) -> bool:
    if not pid_path.exists():
        return False
    lock_handle = _open_alarm_lock(pid_path)
    lock_acquired = _try_lock_alarm_file(lock_handle)
    try:
        record = _read_alarm_pid_record(pid_path)
        if lock_acquired:
            # New-format owners hold the sidecar lock for their full lifetime. If the
            # lock is free, their record is stale even when the PID has been reused.
            if record is not None and not record.owner_token and _is_alarm_process(record.pid):
                os.kill(record.pid, signal.SIGTERM)
                return True
            _cleanup_pid(pid_path)
            return False

        if record is None or not record.owner_token:
            return False
        if not _is_alarm_process(record.pid):
            return False
        if _read_alarm_pid_record(pid_path) != record:
            return False
        if _try_lock_alarm_file(lock_handle):
            lock_acquired = True
            if _read_alarm_pid_record(pid_path) == record:
                _cleanup_pid(pid_path)
            return False
        if _read_alarm_pid_record(pid_path) != record:
            return False
        os.kill(record.pid, signal.SIGTERM)
        return True
    finally:
        if lock_acquired:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        lock_handle.close()


def run_alarm_loop(config: ShiftHAlarmConfig) -> int:
    pid_path = Path(config.pid_path)
    pid_lease = _acquire_alarm_pid_lease(pid_path)

    stop_requested = False

    def _handle_stop(_signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True

    previous_volume: VolumeSettings | None = None
    dialog_process: subprocess.Popen[bytes] | None = None
    try:
        signal.signal(signal.SIGTERM, _handle_stop)
        signal.signal(signal.SIGINT, _handle_stop)

        started_at = time.monotonic()
        previous_volume = apply_alarm_volume(config)
        _display_notification(config.notification_title, config.notification_body)
        dialog_process = _start_stop_dialog(
            title=config.notification_title,
            message=DEFAULT_STOP_DIALOG_MESSAGE,
            button=DEFAULT_STOP_DIALOG_BUTTON,
        )

        while not stop_requested:
            dialog_requested_stop, dialog_process = _consume_stop_dialog_result(dialog_process)
            if dialog_requested_stop:
                stop_requested = True
                break
            elapsed = time.monotonic() - started_at
            if config.max_runtime_seconds > 0 and elapsed >= config.max_runtime_seconds:
                break

            child = subprocess.Popen(
                ["/usr/bin/afplay", config.sound_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            while child.poll() is None and not stop_requested:
                dialog_requested_stop, dialog_process = _consume_stop_dialog_result(dialog_process)
                if dialog_requested_stop:
                    stop_requested = True
                    break
                time.sleep(0.2)
            if stop_requested and child.poll() is None:
                _terminate_process(child)
            if stop_requested:
                break

            remaining = config.repeat_interval_seconds
            if config.max_runtime_seconds > 0:
                remaining = min(
                    config.repeat_interval_seconds,
                    max(0, int(config.max_runtime_seconds - (time.monotonic() - started_at))),
                )
            end_wait = time.monotonic() + remaining
            while time.monotonic() < end_wait and not stop_requested:
                dialog_requested_stop, dialog_process = _consume_stop_dialog_result(dialog_process)
                if dialog_requested_stop:
                    stop_requested = True
                    break
                time.sleep(0.2)
    finally:
        try:
            _terminate_process(dialog_process)
            restore_output_volume(previous_volume)
        finally:
            pid_lease.release()

    return 0


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="シフトがある日に鳴るバックグラウンドアラームを制御します。")
    parser.add_argument(
        "--config",
        default=str(default_config_path()),
        help="shift_h_alarm config のパス。",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run-once", help="今日に何らかのシフトがあればアラームを鳴らします。")
    run_parser.add_argument(
        "--date",
        help="テスト用に判定対象日を YYYY-MM-DD で指定します。未指定時は今日。",
    )
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="鳴動は行わず、今日にシフトがあるかどうかだけ確認します。",
    )

    subparsers.add_parser("stop", help="現在鳴動中のアラームを停止します。")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    config = load_config(Path(args.config))

    if args.command == "stop":
        stopped = stop_alarm_process(Path(config.pid_path))
        print(json.dumps({"stopped": stopped}, ensure_ascii=False))
        return 0

    target_date: dt.date | None = None
    if args.date:
        try:
            target_date = dt.date.fromisoformat(args.date)
        except ValueError as exc:
            raise ShiftHAlarmError("date は YYYY-MM-DD 形式で指定してください。") from exc

    shift_status = resolve_shift_status_for_alarm(config, target_date=target_date)
    matches = shift_status is None or shift_status.has_shift
    payload = {
        "date": (target_date or local_today(timezone_name=config.timezone)).isoformat(),
        "default_trigger": shift_status is None,
        "matched_shift": None if shift_status is None else shift_status.matched_shift,
        "matches": matches,
        "dry_run": bool(args.dry_run),
    }
    if args.dry_run or not matches:
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    print(json.dumps(payload, ensure_ascii=False))
    return run_alarm_loop(config)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ShiftHAlarmError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
