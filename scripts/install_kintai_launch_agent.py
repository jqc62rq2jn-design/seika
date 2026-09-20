"""Install the standalone attendance worker and independent local watchdog."""
from __future__ import annotations

import argparse
from pathlib import Path
import os
import plistlib
import subprocess
import sys

LABEL = 'com.tamakuwa.kintai'


def agent_specs(root: Path, python: Path) -> dict[str, dict]:
    common = {'RunAtLoad': True, 'WorkingDirectory': str(root),
              'ProcessType': 'Background', 'Umask': 0o077,
              'EnvironmentVariables': {'PYTHONUNBUFFERED': '1'}}
    return {
        LABEL: {**common, 'Label': LABEL,
                'ProgramArguments': [str(python), str(root / 'kintai_daemon.py'), '--root', str(root)],
                'KeepAlive': True, 'ThrottleInterval': 30, 'ExitTimeOut': 60,
                'StandardOutPath': str(root / 'output/kintai_launchd.log'),
                'StandardErrorPath': str(root / 'output/kintai_launchd.log')},
        LABEL + '-watchdog': {**common, 'Label': LABEL + '-watchdog',
                'ProgramArguments': [str(python), str(root / 'scripts/kintai_watchdog.py'),
                                     '--root', str(root)],
                'StartInterval': 60,
                'StandardOutPath': str(root / 'output/kintai_watchdog.log'),
                'StandardErrorPath': str(root / 'output/kintai_watchdog.log')},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--python', type=Path, default=Path(sys.executable))
    args = parser.parse_args()
    root = args.root.resolve()
    python = args.python.absolute()  # Preserve virtualenv symlink identity.
    subprocess.run([str(python), str(root / 'kintai_daemon.py'), '--root', str(root), '--check'], check=True)
    domain = f'gui/{os.getuid()}'
    # Never replace an existing/running job: installation is for the first cutover.
    directory = Path.home() / 'Library/LaunchAgents'
    specs = agent_specs(root, python)
    for label in specs:
        if (directory / f'{label}.plist').exists():
            raise SystemExit(f'{label} already installed; inspect before updating')
    old = subprocess.run(['launchctl', 'print', f'{domain}/com.tamakuwa.seika'], capture_output=True)
    if old.returncode == 0:
        raise SystemExit('Mac Seika is still loaded; refuse concurrent attendance ownership')
    directory.mkdir(parents=True, exist_ok=True)
    (root / 'output').mkdir(exist_ok=True)
    for label, data in specs.items():
        path = directory / f'{label}.plist'
        with path.open('xb') as stream:
            plistlib.dump(data, stream)
        subprocess.run(['launchctl', 'enable', f'{domain}/{label}'], check=True)
        subprocess.run(['launchctl', 'bootstrap', domain, str(path)], check=True)
    print('Standalone attendance worker and watchdog registered.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
