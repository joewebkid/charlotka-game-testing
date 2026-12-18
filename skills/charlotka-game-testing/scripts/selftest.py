#!/usr/bin/env python3
"""Run packaged offline checks. Never contacts a phone or installs software. MPL-2.0."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
H = HERE / 'harness/dev-scripts'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--desktop-exe', type=Path)
    a = p.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    suites = [
        ('portable', [sys.executable, '-m', 'unittest', 'discover', '-s', str(HERE / 'tests'), '-v']),
        ('harness', [sys.executable, '-m', 'unittest', 'discover', '-s', str(H / 'tests'), '-p', 'test_*.py', '-v']),
        ('performance', [sys.executable, '-m', 'unittest', 'discover', '-s', str(H), '-p', 'test_performance_ab.py', '-v']),
        ('infrastructure', [sys.executable, str(H / 'check-game-testing.py'), '--out', str(out / 'infrastructure')]),
    ]
    if a.desktop_exe:
        suites[-1][1].extend(['--desktop-exe', str(a.desktop_exe.resolve())])
    shell = shutil.which('powershell.exe') if os.name == 'nt' else None
    if shell:
        for test in ('test-with-phone-game-test.ps1', 'test-harness-process.ps1'):
            suites.append((test, [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(H / 'tests' / test)]))
    results = []
    for name, command in suites:
        with (out / (name + '.log')).open('xb') as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=180, check=False)
        results.append({'suite': name, 'exitCode': result.returncode, 'log': name + '.log'})
        print(f'{name}: {result.returncode}', flush=True)
        if result.returncode:
            break
    data = {'scope': 'tooling/fixtures; no game or physical-device acceptance',
            'suites': results, 'status': 'passed' if all(r['exitCode'] == 0 for r in results) else 'failed',
            'note': 'Infrastructure also repeats some unit suites; do not sum overlapping counts.'}
    (out / 'selftest.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    return 0 if data['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
