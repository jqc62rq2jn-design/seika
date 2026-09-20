from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from kintai_daemon import make_service, serve
from scripts.install_kintai_launch_agent import agent_specs, LABEL
from scripts.kintai_watchdog import needs_attention
from seika_leader_lock import SeikaLeaderLock
from tests import test_kintai_auto_run_service as fixtures


class StandaloneAttendanceTests(unittest.IsolatedAsyncioTestCase):
    def make_fixture(self, folder):
        fixture = fixtures.KintaiAutoRunServiceTests()
        service, execute, _, _ = fixture._build_service(tmp_dir=folder)
        service.config = replace(service.config, catch_up_after_window=True, channel_id=0)
        service.discord_client = None
        return service, execute

    async def test_late_boot_catches_up_once_and_restart_keeps_claim(self):
        with tempfile.TemporaryDirectory() as folder:
            service, execute = self.make_fixture(folder)
            now = datetime(2026, 3, 3, 13, 0, tzinfo=ZoneInfo('Asia/Tokyo'))
            self.assertTrue(await service.maybe_tick(now=now))
            self.assertFalse(await service.maybe_tick(now=now))
            restarted, other_execute = self.make_fixture(folder)
            self.assertFalse(await restarted.maybe_tick(now=now))
            execute.assert_awaited_once()
            other_execute.assert_not_awaited()

    async def test_before_due_time_does_not_submit(self):
        with tempfile.TemporaryDirectory() as folder:
            service, execute = self.make_fixture(folder)
            await service.maybe_tick(now=datetime(2026, 3, 3, 7, 0, tzinfo=ZoneInfo('Asia/Tokyo')))
            execute.assert_not_awaited()

    async def test_interrupted_submission_is_not_retried_after_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            service, execute = self.make_fixture(folder)
            execute.side_effect = asyncio.CancelledError
            now = datetime(2026, 3, 3, 13, 0, tzinfo=ZoneInfo('Asia/Tokyo'))
            with self.assertRaises(asyncio.CancelledError):
                await service.maybe_tick(now=now)
            restarted, other_execute = self.make_fixture(folder)
            await restarted.maybe_tick(now=now)
            other_execute.assert_not_awaited()
            self.assertEqual(restarted.status_snapshot(now=now).today_status, 'started')

    async def test_loop_recovers_from_transient_preclaim_error(self):
        with tempfile.TemporaryDirectory() as folder:
            service, _ = self.make_fixture(folder)
            stop = asyncio.Event()
            attempts = []
            async def tick():
                attempts.append(1)
                if len(attempts) == 1:
                    raise OSError('network unavailable')
                stop.set()
            with patch.object(service, 'maybe_tick', new=tick):
                await serve(service, Path(folder) / 'health.json', stop=stop, interval=.001)
            self.assertEqual(len(attempts), 2)
            self.assertEqual(json.loads((Path(folder) / 'health.json').read_text())['status'], 'stopped')

    async def test_timeout_cancels_worker_and_reports_attention(self):
        with tempfile.TemporaryDirectory() as folder:
            service, _ = self.make_fixture(folder)
            stop = asyncio.Event()
            cancelled = asyncio.Event()
            async def tick():
                try:
                    await asyncio.sleep(10)
                finally:
                    cancelled.set()
            path = Path(folder) / 'health.json'
            with patch.object(service, 'maybe_tick', new=tick):
                task = asyncio.create_task(serve(service, path, stop=stop, timeout=.01, interval=10))
                await asyncio.wait_for(cancelled.wait(), 1)
                for _ in range(100):
                    if path.exists() and json.loads(path.read_text()).get('status') == 'attention':
                        break
                    await asyncio.sleep(.001)
                self.assertEqual(json.loads(path.read_text())['error'], 'TimeoutError')
                stop.set()
                await task


    def test_service_does_not_require_discord_token_and_uses_existing_state_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, {
                'KINTAI_AUTO_RUN_STATE_PATH': str(Path(folder) / 'state.json'),
                'KINTAI_AUTO_RUN_PLAN_PATH': str(Path(folder) / 'plan.json'),
                'KINTAI_AUTO_RUN_SEND_MAIL': 'true',
                'KINTAI_ENABLED': 'false',
            }, clear=True):
                service = make_service()
            self.assertIsNone(service.discord_client)
            self.assertTrue(service.config.enabled)
            self.assertTrue(service.config.catch_up_after_window)
            self.assertEqual(service.state_path, Path(folder) / 'state.json')

    def test_shared_lock_rejects_second_owner(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'leader.lock'
            a, b = SeikaLeaderLock(path), SeikaLeaderLock(path)
            self.assertTrue(a.acquire())
            try:
                self.assertFalse(b.acquire())
            finally:
                a.release()
            self.assertTrue(b.acquire())
            b.release()

    def test_launchd_has_login_start_restart_and_separate_watchdog(self):
        specs = agent_specs(Path('/app'), Path('/venv/bin/python'))
        self.assertTrue(specs[LABEL]['KeepAlive'])
        self.assertTrue(specs[LABEL]['RunAtLoad'])
        self.assertEqual(specs[LABEL]['Umask'], 0o077)
        self.assertEqual(specs[LABEL + '-watchdog']['StartInterval'], 60)
        self.assertNotIn('seika.py', str(specs))

    def test_watchdog_reports_stale_failure_and_stopped(self):
        now = 10000
        from datetime import timezone
        recent = datetime.fromtimestamp(now - 20, timezone.utc).isoformat()
        self.assertFalse(needs_attention({'updated_at': recent, 'status': 'running'}, now))
        self.assertTrue(needs_attention({'updated_at': recent, 'status': 'attention'}, now))
        self.assertTrue(needs_attention({'updated_at': recent, 'status': 'stopped'}, now))
        self.assertTrue(needs_attention({'updated_at': recent, 'status': 'running'}, now + 800))
        self.assertTrue(needs_attention({}, now))

    def test_missing_current_schedule_is_an_error_not_a_day_off(self):
        from kintai_daemon import validate_schedule, MissingScheduleMonth
        with tempfile.TemporaryDirectory() as folder:
            service, _ = self.make_fixture(folder)
            config = service.build_kintai_config()
            validate_schedule(config, datetime(2026, 3, 3))
            with self.assertRaises(MissingScheduleMonth):
                validate_schedule(config, datetime(2026, 5, 3))
