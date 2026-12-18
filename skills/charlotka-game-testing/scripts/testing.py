#!/usr/bin/env python3
"""Portable entry point for the packaged Charlotka test harness (MPL-2.0)."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
HARNESS = HERE / 'harness'
SCRIPTS = HARNESS / 'dev-scripts'
COMMANDS = {
    'validate': 'game-test.py', 'record': 'game-test.py',
    'explore': 'game-test.py', 'replay': 'game-test.py',
    'discover': 'discover-ui.py', 'clickmap': 'run-clickmap.py',
    'performance': 'performance_ab.py', 'compare-logs': 'compare-runtime-logs.py',
    'audit': 'app-library-audit.py', 'validate-save': 'validate-save-state-run.py',
    'sweep': 'regression-sweep.ps1', 'save-state': 'test-save-state.ps1',
}


def doctor(root=None):
    checks = {'python_3_11': sys.version_info >= (3, 11),
              'pillow': importlib.util.find_spec('PIL') is not None,
              'tkinter': importlib.util.find_spec('tkinter') is not None,
              'windows_desktop_adapter': os.name == 'nt',
              'cargo': shutil.which('cargo') is not None,
              'adb_optional': shutil.which('adb') is not None}
    if root is not None:
        root = root.resolve()
        checks['project_root_exists'] = root.is_dir()
        for name in ('Cargo.toml', 'superduper_default_options.txt', 'superduper_dylibs', 'superduper_fonts'):
            checks['project:' + name] = (root / name).exists()
        checks['diagnostic_source_present'] = (root / 'src/window/diagnostic_input.rs').is_file()
    return {'checks': checks, 'scope': 'Environment inventory, not game acceptance or runtime capability proof.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
        epilog='Commands: doctor, selftest, ' + ', '.join(COMMANDS) + '. Arguments after the command go to that tool.')
    parser.add_argument('--project-root', type=Path, help='existing emulator checkout, not a working save directory')
    parser.add_argument('command', choices=['doctor', 'selftest', *COMMANDS])
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    root = args.project_root
    if args.command == 'doctor':
        # Also accept the natural `doctor --project-root PATH` spelling.
        tail = argparse.ArgumentParser()
        tail.add_argument('--project-root', type=Path)
        extra = tail.parse_args(args.arguments)
        print(json.dumps(doctor(extra.project_root or root), ensure_ascii=False, indent=2))
        return 0
    env = os.environ.copy()
    if root is not None:
        if not root.is_dir():
            parser.error('project root does not exist')
        env['CHARLOTKA_PROJECT_ROOT'] = str(root.resolve())
    else:
        env.pop('CHARLOTKA_PROJECT_ROOT', None)
    script = HERE / 'selftest.py' if args.command == 'selftest' else SCRIPTS / COMMANDS[args.command]
    if script.suffix == '.ps1':
        shell = shutil.which('powershell.exe') or shutil.which('pwsh')
        if not shell:
            parser.error('PowerShell is required for this Windows adapter')
        command = [shell, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script)]
    else:
        command = [sys.executable, str(script)]
    if args.command in ('validate', 'record', 'explore', 'replay'):
        command.append(args.command)
    return subprocess.call([*command, *args.arguments], env=env)


if __name__ == '__main__':
    raise SystemExit(main())
