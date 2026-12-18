#!/usr/bin/env python3
"""Plan or run serial core gates in a separately installed checkout. MPL-2.0."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess


def commands(root, target, gates, features):
    if not (root / 'Cargo.toml').is_file():
        raise ValueError('project root must contain Cargo.toml')
    rows = []
    for gate in gates:
        common = ['--offline', '-j', '1', '--target-dir', str(target)]
        if features:
            common += ['--features', features]
        if gate == 'lib':
            command = ['cargo', 'test', *common, '--lib', '--', '--test-threads=1']
        elif gate in ('arm32', 'testapp'):
            command = ['cargo', 'test', *common, '--test', 'integration',
                       'arm32' if gate == 'arm32' else 'test_app', '--', '--nocapture', '--test-threads=1']
        elif gate == 'build':
            command = ['cargo', 'build', *common, '--bin', 'superduper']
        else:
            command = ['cargo', 'ndk', '--target', 'aarch64-linux-android', '--platform', '21',
                       '--', 'check', '--release', '--lib', *common]
        rows.append({'gate': gate, 'command': command, 'status': 'planned'})
    return rows


def run(root, target, output, gates, features='arm-interpreter', execute=False, toolchain=None):
    root, target, output = root.resolve(strict=True), target.resolve(), output.resolve()
    rows = commands(root, target, gates, features)
    output.mkdir(parents=True, exist_ok=False)
    cargo_hash = hashlib.sha256((root / 'Cargo.toml').read_bytes()).hexdigest()
    report = {'schemaVersion': 1, 'executed': execute, 'cargoTomlSha256': cargo_hash,
              'acceptance': 'compile/API gates only; no game/device acceptance', 'gates': rows}
    env = os.environ.copy()
    if toolchain:
        env['RUSTUP_TOOLCHAIN'] = toolchain
    def save():
        # This is this run's own report; preserve other runs through a new output directory.
        (output / 'gates.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    save()
    if not execute:
        print(json.dumps(report, indent=2))
        return 0
    for index, row in enumerate(rows):
        local_env = env.copy()
        if row['gate'] == 'arm64':
            for name in ('ARM_INTERPRETER_INCLUDE', 'ARM_INTERPRETER_CC'):
                local_env.pop(name, None)
        row['startedUtc'] = datetime.now(timezone.utc).isoformat()
        row['status'] = 'running'
        row['log'] = f'{index:02d}-{row["gate"]}.log'
        save()
        try:
            with (output / row['log']).open('xb') as log:
                completed = subprocess.run(row['command'], cwd=root, env=local_env,
                                           stdout=log, stderr=subprocess.STDOUT, check=False)
            row['exitCode'] = completed.returncode
            row['status'] = 'passed' if completed.returncode == 0 else 'failed'
        except (OSError, KeyboardInterrupt) as error:
            row['status'] = 'interrupted' if isinstance(error, KeyboardInterrupt) else 'blocked'
            row['error'] = str(error)
            save()
            return 130 if row['status'] == 'interrupted' else 2
        row['finishedUtc'] = datetime.now(timezone.utc).isoformat()
        save()
        if completed.returncode:
            return 1
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project-root', type=Path, required=True)
    p.add_argument('--target-dir', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--gate', choices=['lib', 'build', 'arm32', 'testapp', 'arm64'], action='append', required=True)
    p.add_argument('--features', default='arm-interpreter')
    p.add_argument('--toolchain')
    p.add_argument('--execute', action='store_true')
    a = p.parse_args()
    try:
        return run(a.project_root, a.target_dir, a.out, a.gate, a.features, a.execute, a.toolchain)
    except (OSError, ValueError) as error:
        p.error(str(error))


if __name__ == '__main__':
    raise SystemExit(main())
