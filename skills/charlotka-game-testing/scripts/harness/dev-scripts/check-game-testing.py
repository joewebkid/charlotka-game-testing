#!/usr/bin/env python3
"""Verify both testing modes without a phone; optionally use Windows TestApp."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROJECT = Path(os.environ.get('CHARLOTKA_PROJECT_ROOT', ROOT)).resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True, help='new evidence directory')
    parser.add_argument('--desktop-exe', type=Path, help='optional diagnostic Windows emulator; no build or device operation')
    args = parser.parse_args()
    directory = args.out.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    rows = []

    def run(name, arguments, expected=0, timeout=45):
        completed = subprocess.run([sys.executable, *map(str, arguments)], cwd=ROOT, capture_output=True,
                                   encoding='utf-8', errors='replace', timeout=timeout)
        (directory / (name + '.log')).write_text(completed.stdout + completed.stderr, encoding='utf-8')
        rows.append({'name': name, 'exit': completed.returncode, 'expected': expected})
        assert completed.returncode == expected, f'{name}: see {directory / (name + ".log")}'

    run('unit', ['-m', 'unittest', 'discover', '-s', HERE / 'tests', '-p', 'test_game_test.py', '-v'])
    run('existing-runner', ['-m', 'unittest', 'discover', '-s', HERE / 'tests', '-p', 'test_run_clickmap.py', '-v'])
    run('recording-panel', ['-m', 'unittest', 'discover', '-s', HERE / 'tests', '-p', 'test_game_test_panel.py', '-v'])
    run('ui-discovery-unit', ['-m', 'unittest', 'discover', '-s', HERE / 'tests', '-p', 'test_ui_discovery.py', '-v'])
    fixture = directory / 'fixture'
    run('prepare', [HERE / 'tests/fixtures/offline_game.py', fixture])
    base = [HERE / 'game-test.py']
    common = ['--fixture', '--map', fixture / 'ui-map.json', '--timeout', '10']
    run('validate', [*base, 'validate', *common])
    run('record', [*base, 'record', *common, '--events', fixture / 'events.jsonl', '--out', directory / 'record'])
    run('explore', [*base, 'explore', *common, '--out', directory / 'explore'])
    run('negative', [*base, 'explore', *common, '--fixture-fault', 'verification', '--out', directory / 'negative'], expected=3)
    for number in range(10):
        run(f'repeat-{number}', [*base, 'replay', *common, '--route', directory / 'explore/route.json', '--out', directory / f'repeat-{number}'])
    background = directory / 'background'
    run('background-launch', [*base, 'explore', *common, '--out', background, '--background'])
    until = time.monotonic() + 20
    while time.monotonic() < until:
        report_path = background / 'report.json'
        if report_path.exists():
            report = json.loads(report_path.read_text(encoding='utf-8'))
            if report['status'] != 'running':
                assert report['status'] == 'passed', report
                break
        time.sleep(.05)
    else:
        raise TimeoutError('background job did not finish')
    rows.append({'name': 'background-completed', 'status': report['status']})
    if args.desktop_exe:
        desktop_map = ROOT / 'dev-docs/testing/test-app-ui-map.json'
        desktop = ['--map', desktop_map, '--exe', args.desktop_exe.resolve(), '--app', PROJECT / 'tests/TestApp.app', '--timeout', '40']
        run('desktop-explore', [*base, 'explore', *desktop, '--out', directory / 'desktop-explore'], timeout=50)
        events = directory / 'desktop-events.jsonl'
        stream = [{'at_ms': 0, 'channel': 'pointer', 'data': {'phase': 'down', 'x': 150, 'y': 340}},
                  {'at_ms': 150, 'channel': 'pointer', 'data': {'phase': 'up', 'x': 150, 'y': 340}}]
        events.write_text('\n'.join(json.dumps(e) for e in stream) + '\n', encoding='utf-8')
        run('desktop-record', [*base, 'record', *desktop, '--events', events, '--out', directory / 'desktop-record'], timeout=50)
        run('desktop-common-runner', [HERE / 'run-clickmap.py', '--map', directory / 'desktop-record/route.json',
                                     '--exe', args.desktop_exe.resolve(), '--app', PROJECT / 'tests/TestApp.app',
                                     '--out', directory / 'desktop-common-runner', '--timeout', '30'], timeout=40)
    result = {'status': 'passed', 'checks': rows, 'scope': 'PC infrastructure and optional Windows TestApp only; no phone/game acceptance'}
    (directory / 'checks.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(f'PASS: {len(rows)} checks; {directory / "checks.json"}')


if __name__ == '__main__':
    main()
