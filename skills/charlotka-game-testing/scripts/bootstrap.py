#!/usr/bin/env python3
"""Finish automatic user-local setup after portable Python is available. MPL-2.0."""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from managed import SKILL, atomic_json, prepare_adb, sha


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--uv', type=Path, required=True)
    p.add_argument('--home', type=Path, required=True)
    p.add_argument('--with-adb', action='store_true')
    p.add_argument('--skip-selftest', action='store_true')
    a = p.parse_args()
    base = a.home.resolve()
    report_file = base / 'setup.json'
    previous = json.loads(report_file.read_text()) if report_file.exists() else {}
    report = {'schemaVersion': 1, 'state': 'preparing', 'python': sys.executable,
              'skill': str(SKILL), 'startedUtc': datetime.now(timezone.utc).isoformat()}
    atomic_json(report_file, report)
    try:
        # Verify the package before installing dependencies or running tests.
        check = SKILL / 'scripts/verify-package.py'
        subprocess.run([sys.executable, str(check)], check=True)
        dependencies = SKILL / 'requirements.lock'
        seal = sha(SKILL / 'references/package-manifest.json')
        import platform
        needs_encoder = not (os.name == 'nt' and platform.machine().lower() == 'arm64')
        if (previous.get('requirementsSha256') != sha(dependencies)
                or importlib.util.find_spec('PIL') is None
                or (needs_encoder and importlib.util.find_spec('imageio_ffmpeg') is None)):
            subprocess.run([str(a.uv), 'pip', 'install', '--python', sys.executable,
                            '--require-hashes', '--no-build', '-r', str(dependencies)], check=True)
        report['requirementsSha256'] = sha(dependencies)
        report['packageManifestSha256'] = seal
        report['uv'] = str(a.uv.resolve())
        if a.with_adb:
            report['adb'] = str(prepare_adb(base))
        elif previous.get('adb') and Path(previous['adb']).is_file():
            report['adb'] = previous['adb']
        if not a.skip_selftest and (previous.get('packageManifestSha256') != seal or previous.get('state') != 'ready'):
            out = base / 'selftests' / uuid.uuid4().hex
            env = os.environ.copy()
            env.pop('CHARLOTKA_PROJECT_ROOT', None)
            subprocess.run([sys.executable, str(SKILL / 'scripts/selftest.py'), '--out', str(out)],
                           env=env, check=True, timeout=300)
            report['selftest'] = str(out / 'selftest.json')
        elif previous.get('selftest'):
            report['selftest'] = previous['selftest']
        report['state'] = 'dependencies_ready' if a.skip_selftest else 'ready'
        report['finishedUtc'] = datetime.now(timezone.utc).isoformat()
        atomic_json(report_file, report)
        print('Setup complete. Managed Python:', sys.executable)
        print('Report:', report_file)
        return 0
    except Exception as error:
        report.update(state='blocked', error=type(error).__name__ + ': ' + str(error))
        atomic_json(report_file, report)
        print('Setup blocked:', report['error'], file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
