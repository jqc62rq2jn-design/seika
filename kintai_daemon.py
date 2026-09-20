"""Standalone attendance scheduler. No Discord client or Seika runtime is imported."""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
from datetime import datetime, timezone, timedelta
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import sys
import tempfile

from dotenv import load_dotenv

from kintai_auto_run_service import KintaiAutoRunConfig, KintaiAutoRunService
from kintai_automation import run_kintai_automation, load_shift_schedule, iter_shift_schedule_months
from kintai_config import build_kintai_config
from seika_env import _load_kintai_auto_run_config
from seika_leader_lock import SeikaLeaderLock

LOG = logging.getLogger('kintai_daemon')


def write_health(path: Path, **fields: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {'pid': os.getpid(), 'updated_at': datetime.now(timezone.utc).isoformat(), **fields}
    fd, name = tempfile.mkstemp(prefix='.health-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def make_service() -> KintaiAutoRunService:
    settings = _load_kintai_auto_run_config(set())
    # This process is explicitly enabled by its installed LaunchAgent, independently
    # of the disabled Discord bot. Preserve all existing schedule/state locations.
    config = KintaiAutoRunConfig(
        enabled=True,
        window_start=str(settings['kintai_auto_run_window_start']),
        window_end=str(settings['kintai_auto_run_window_end']),
        timezone=str(settings['kintai_auto_run_timezone']),
        send_mail=bool(settings['kintai_auto_run_send_mail']),
        state_path=str(settings['kintai_auto_run_state_path']),
        plan_path=str(settings['kintai_auto_run_plan_path']),
        channel_id=0,
        catch_up_after_window=True,
    )

    async def execute(config, send_mail, source):
        inhibitor = None
        if sys.platform == 'darwin':
            # Prevent idle sleep only during a submission; never change power settings.
            inhibitor = await asyncio.create_subprocess_exec('/usr/bin/caffeinate', '-i')
        try:
            return await run_kintai_automation(config, request_send_mail=send_mail, source=source)
        finally:
            if inhibitor and inhibitor.returncode is None:
                inhibitor.terminate()
                await inhibitor.wait()

    return KintaiAutoRunService(
        discord_client=None, config=config, build_kintai_config=build_kintai_config,
        execute_run=execute, execution_lock=asyncio.Lock(), logger=LOG,
    )


class MissingScheduleMonth(ValueError):
    pass


def validate_schedule(config, now: datetime) -> None:
    schedule, error = load_shift_schedule(config.shift_schedule_path)
    if schedule is None or error:
        raise ValueError('shift schedule invalid or missing')
    months = {str(month.get('target_month', '')) for month in iter_shift_schedule_months(schedule)}
    required = {now.strftime('%Y-%m'), (now - timedelta(days=1)).strftime('%Y-%m')}
    if not required.issubset(months):
        raise MissingScheduleMonth('current or previous work day schedule is missing')


def check_configuration(service: KintaiAutoRunService) -> dict:
    service._validate_runtime_config()
    config = service.build_kintai_config()
    if not all((config.corp_id, config.user_id, config.password)):
        raise ValueError('attendance credentials missing')
    if not config.shift_schedule_path or not Path(config.shift_schedule_path).is_file():
        raise ValueError('shift schedule missing')
    if not service.config.send_mail:
        raise ValueError('automatic submission mail is disabled')
    validate_schedule(config, service._local_now())
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).is_file():
            raise ValueError('Playwright Chromium missing')
    # Validate historical state without changing it or triggering a website visit.
    service._load_state_payload()
    return {'configuration': 'ok', 'catch_up_after_window': True,
            'state_path': str(service.state_path), 'plan_path': str(service.plan_path)}


async def serve(service: KintaiAutoRunService, health_path: Path,
                *, stop: asyncio.Event | None = None, timeout: float = 600,
                interval: float = 15, pre_tick=None) -> None:
    stop = stop or asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    error = ''
    while not stop.is_set():
        write_health(health_path, status='checking', error=error)
        try:
            # Errors before the persisted claim retry on the next tick. Errors after
            # a claim remain "started" and require review, never an automatic resend.
            if pre_tick is not None:
                pre_tick()
            tick = asyncio.create_task(service.maybe_tick())
            stopper = asyncio.create_task(stop.wait())
            done, _ = await asyncio.wait({tick, stopper}, timeout=timeout,
                                         return_when=asyncio.FIRST_COMPLETED)
            stopper.cancel()
            await asyncio.gather(stopper, return_exceptions=True)
            if tick not in done:
                tick.cancel()
                await asyncio.gather(tick, return_exceptions=True)
                if not stop.is_set():
                    raise TimeoutError('attendance operation exceeded time limit')
                break
            await tick
            error = service.last_status_error()
            snapshot = service.status_snapshot()
            problem = snapshot.today_status in {'started', 'failure'} or bool(error)
            write_health(health_path, status='attention' if problem else 'running',
                         error=error, **asdict(snapshot))
        except Exception as exc:
            # Never publish credential-bearing exception messages in the health file.
            error = type(exc).__name__
            LOG.error('Attendance scheduler error: %s', error)
            write_health(health_path, status='attention', error=error)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
    write_health(health_path, status='stopped', error=error)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--check', action='store_true', help='No website access or submissions')
    parser.add_argument('--status', action='store_true')
    args = parser.parse_args(argv)
    os.chdir(args.root.resolve())
    load_dotenv(args.root.resolve() / '.env')
    health_path = Path('data/kintai_daemon/health.json')
    if args.status:
        print(health_path.read_text() if health_path.exists() else '{"status":"not_started"}')
        return 0 if health_path.exists() else 1
    service = make_service()
    if args.check:
        print(json.dumps(check_configuration(service)))
        return 0
    Path('output').mkdir(exist_ok=True)
    handler = RotatingFileHandler('output/kintai_daemon.log', maxBytes=2_000_000,
                                  backupCount=3, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)
    # Same host-level lock as Seika: the disabled Mac bot cannot become a second writer.
    lock = SeikaLeaderLock(Path('data/.seika_leader.lock'))
    if not lock.acquire():
        write_health(health_path, status='attention', error='another_attendance_or_bot_process')
        return 2
    try:
        check_configuration(service)
        asyncio.run(serve(service, health_path, pre_tick=lambda: validate_schedule(
            service.build_kintai_config(), service._local_now())))
    except Exception as exc:
        write_health(health_path, status='attention', error=type(exc).__name__)
        LOG.error('Attendance worker startup failed: %s', type(exc).__name__)
        return 1
    finally:
        lock.release()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
