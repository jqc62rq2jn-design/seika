from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest


class KintaiEnabledGateTests(unittest.TestCase):
    def test_disabled_runtime_blocks_manual_and_auto_before_credentials(self) -> None:
        # Import the real composition in a fresh process, without production state.
        script = textwrap.dedent("""
            import asyncio
            from unittest.mock import AsyncMock, MagicMock, patch
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            with patch('seika_env.load_dotenv'):
                import seika_runtime as runtime
            async def verify():
                assert runtime.config.kintai_enabled is False
                assert runtime.config.kintai_auto_run_enabled is True
                assert runtime.kintai_auto_run_service.config.enabled is False
                with patch.object(runtime, '_build_kintai_config') as build, \
                     patch.object(runtime, '_execute_kintai_run', new_callable=AsyncMock) as execute, \
                     patch.object(runtime, '_ensure_operator', new=AsyncMock(return_value=True)), \
                     patch.object(runtime, '_ensure_leader', new=AsyncMock(return_value=True)):
                    await runtime.kintai_auto_run_service.start()
                    assert runtime.kintai_auto_run_service.task is None
                    for source, send_mail in [('slash', True), ('slash_test', False)]:
                        interaction = MagicMock()
                        interaction.response.send_message = AsyncMock()
                        interaction.response.defer = AsyncMock()
                        await runtime._run_kintai_slash(
                            interaction, request_send_mail=send_mail,
                            source=source, result_tag='test')
                        interaction.response.send_message.assert_awaited_once()
                        assert interaction.response.send_message.await_args.kwargs['ephemeral']
                        interaction.response.defer.assert_not_awaited()
                    build.assert_not_called()
                    execute.assert_not_awaited()
            loop.run_until_complete(verify())
            loop.close()
            print('KINTAI_DISABLED_OK')
        """)
        with tempfile.TemporaryDirectory() as folder:
            env = {
                'PATH': os.environ.get('PATH', ''),
                'HOME': folder,
                'PYTHONPATH': str(Path(__file__).resolve().parents[1]),
                'JOIN_TOKEN': 'test-token',
                'JOIN_TARGET_GUILD_ID': '1',
                'JOIN_TARGET_CHANNEL_ID': '2',
                'SEIKA_KINTAI_ENABLED': 'false',
                'KINTAI_AUTO_RUN_ENABLED': 'true',
                'SEIKA_CODEX_EXEC_ENABLED': 'false',
            }
            result = subprocess.run(
                [sys.executable, '-c', script], cwd=folder, env=env,
                capture_output=True, text=True, timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('KINTAI_DISABLED_OK', result.stdout)
