#!/usr/bin/env python3
"""Record, explore and replay visual routes on a PC, without an Android device."""
import argparse
from collections import Counter
import copy
import html
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('clickmap', HERE / 'run-clickmap.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def save(path, value):
    runner.write_atomic(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


class StateMap:
    def __init__(self, path):
        self.path = path.resolve()
        self.data = json.loads(path.read_text(encoding='utf-8-sig'))
        data = self.data
        if data['ui_map_version'] != 1:
            raise ValueError('unsupported UI map version')
        self.states = data['states']
        self.start, self.goal = data['start'], data['goal']
        if self.start not in self.states or self.goal not in self.states:
            raise ValueError('start and goal need independent visual checks')
        self.actions = data['actions']
        if len({a['id'] for a in self.actions}) != len(self.actions):
            raise ValueError('duplicate action IDs')
        steps = []
        for name, check in self.states.items():
            if not re.fullmatch(r'[a-zA-Z0-9_-]+', name):
                raise ValueError('state IDs must be safe simple names')
            steps.append({'id': name, 'action': 'capture', 'checkpoint': self.absolute(check)})
        for action in self.actions:
            if action['action'] not in runner.INPUT_ACTIONS:
                raise ValueError('exploration actions must be input actions')
            if set(action.get('on', [])) - self.states.keys():
                raise ValueError('action refers to unknown states')
            steps.append({**action, 'id': 'action-' + action['id']})
        with tempfile.TemporaryDirectory() as temp:
            route = Path(temp) / 'validation.json'
            save(route, self.route(steps))
            runner.load_map(route)
        self.references = {}
        for name, check in self.states.items():
            with Image.open(self.absolute(check)['reference']) as source:
                box = tuple(check.get('crop', (0, 0, source.width, source.height)))
                self.references[name] = (source.size, box, source.convert('RGB').crop(box), check.get('threshold', 10))

    def absolute(self, check):
        return {**check, 'reference': str((self.path.parent / check['reference']).resolve())}

    def route(self, steps):
        return {key: copy.deepcopy(self.data[key]) for key in ('app', 'window', 'options', 'capture_source', 'capture_rotation') if key in self.data} | {
            'clickmap_version': 1, 'milestone': {'rating': 1, 'describes': 'Testing route only; no compatibility rating approval.'},
            'steps': steps,
        }

    def recognize(self, frame, directory=None, deadline=None):
        matches = []
        ocr = {}
        for name, (size, box, expected, threshold) in self.references.items():
            if frame.size == size:
                check = self.states[name]
                if 'ocr_anchors' in check or 'ocr_signature' in check:
                    if directory is None or deadline is None:
                        raise ValueError('OCR maps require an observation directory and deadline')
                    language = check.get('ocr_language', 'en-US')
                    vision = runner.vision_module()
                    if language not in ocr:
                        ocr[language] = vision.read(frame, directory, deadline, language)
                    found = ocr[language]
                    matched = vision.anchors_match(check['ocr_anchors'], found) if 'ocr_anchors' in check else vision.signature(found) == check['ocr_signature']
                    if matched:
                        matches.append(name)
                    continue
                score = sum(ImageStat.Stat(ImageChops.difference(frame.crop(box), expected)).mean) / 3
                if score <= threshold:
                    matches.append(name)
        if len(matches) > 1:
            raise ValueError('ambiguous visual states: ' + ', '.join(matches))
        return matches[0] if matches else None

    def step(self, state, action=None):
        step = copy.deepcopy(action) if action else {'action': 'wait'}
        step.pop('on', None)
        step['checkpoint'] = self.absolute(self.states[state])
        step['settle_ms'] = 0
        return step

    def export(self, steps, directory):
        frozen = copy.deepcopy(steps)
        (directory / 'references').mkdir(exist_ok=True)
        for step in frozen:
            if 'checkpoint' in step:
                source = Path(step['checkpoint']['reference'])
                relative = 'references/' + runner.sha256(source) + '.png'
                shutil.copyfile(source, directory / relative)
                step['checkpoint']['reference'] = relative
        route = directory / 'route.json'
        save(route, self.route(frozen))
        runner.load_map(route)
        return route


def make_desktop(args, mapping, directory, deadline):
    if getattr(args, 'target', None):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from bridge import make_legacy
        return make_legacy(args, mapping, directory, deadline, runner)
    return Desktop(args, mapping, directory, deadline)


class Desktop:
    def __init__(self, args, mapping, directory, deadline):
        self.directory, self.process = directory, None
        self.size = tuple(mapping.data['window'][key] for key in ('width', 'height'))
        runner.stage_runtime(directory, args.sandbox)
        self.identity = runner.identify(args.exe, args.app, directory, max(.01, min(30, deadline - time.monotonic())))
        if self.identity['identifier'] != mapping.data['app']['bundle_identifier']:
            raise ValueError('application bundle ID differs from UI map')
        self.identity.update(exe_sha256=runner.sha256(args.exe), recorded_version=mapping.data['app'].get('version'))
        self.identity['default_options_sha256'] = runner.sha256(directory / 'superduper_default_options.txt')
        if args.app.is_file():
            self.identity['app_sha256'] = runner.sha256(args.app)
        environment = runner.launch_environment(directory, mapping.data.get('capture_source', 'auto'))
        with (directory / 'stdout.log').open('wb') as out, (directory / 'stderr.log').open('wb') as err:
            self.process = subprocess.Popen([str(args.exe), str(args.app), '--no-error-popup', *mapping.data.get('options', [])],
                                            cwd=directory, env=environment, stdout=out, stderr=err, creationflags=runner.NO_CONSOLE)
        self.replay = runner.Replay(self.process, directory, deadline, self.size, mapping.data.get('capture_rotation', 0))

    def frame(self, deadline):
        return self.replay.frame(deadline)

    def act(self, step):
        self.replay.act(step, {})

    def event(self, event):
        size = self.replay.until(lambda: runner.client_size(self.process.pid), time.monotonic() + 5, 'no emulator window')
        if size != self.size:
            raise ValueError('client geometry changed during recording')
        self.replay.event(event)

    def check(self, deadline):
        self.replay.check(deadline, 'total timeout')

    def close(self):
        if self.process:
            observed = self.process.poll()
            if observed is not None:
                raise runner.AppExited(observed)
            self.process.kill()
            self.process.wait(timeout=5)


def observe(backend, mapping, directory, number, deadline):
    while True:
        backend.check(deadline)
        frame = backend.frame(deadline)
        frame.save(directory / f'{number:03d}.png')
        state = mapping.recognize(frame, directory, deadline)
        if state:
            return state, f'{number:03d}.png'
        time.sleep(.04)


def replay_route(backend, mapping, route_path, report, directory, deadline):
    route, references = runner.load_map(route_path)
    for field in ('app', 'window', 'options', 'capture_source', 'capture_rotation'):
        if route.get(field) != mapping.data.get(field):
            raise ValueError('route and UI map differ: ' + field)
    report['phase'] = 'verification'
    for index, step in enumerate(route['steps']):
        report['current_step'] = step['id']
        save(directory / 'report.json', report)
        backend.check(deadline)
        began = time.monotonic()
        backend.act(step)
        if step.get('settle_ms', 0):
            wake = time.monotonic() + step['settle_ms'] / 1000
            while time.monotonic() < wake:
                backend.check(deadline)
                time.sleep(.02)
        if step['id'] not in references:
            raise ValueError('replay requires a checkpoint on every step')
        size, box, expected, threshold = references[step['id']]
        until = min(deadline, time.monotonic() + step['checkpoint'].get('timeout_seconds', 30))
        while True:
            backend.check(until)
            frame = backend.frame(until)
            shot = f'verify-{index:03d}.png'
            frame.save(directory / shot)
            report['last_screenshot'] = shot
            matched, _ = runner.frame_matches(frame, references[step['id']], step['checkpoint'], directory, until)
            if matched:
                backend.check(until)
                break
            time.sleep(.04)
        report['steps'].append({'id': step['id'], 'status': 'verified', 'seconds': round(time.monotonic() - began, 3)})
        report['last_verified_step'] = step['id']
    report['current_step'] = None


def explore(backend, mapping, directory, report, deadline, max_actions, step_timeout):
    state, shot = observe(backend, mapping, directory, 0, min(deadline, time.monotonic() + step_timeout))
    if state != mapping.start:
        raise ValueError('unexpected initial state: ' + state)
    steps = [mapping.step(state)]
    steps[0]['id'] = 'initial'
    attempts = Counter()
    report['graph'] = {'states': [state], 'transitions': []}
    for index in range(max_actions + 1):
        report.update(last_state=state, last_screenshot=shot)
        save(directory / 'report.json', report)
        if state == mapping.goal:
            return mapping.export(steps, directory)
        if index == max_actions:
            break
        choices = [a for a in mapping.actions if not a.get('on') or state in a['on']]
        if not choices:
            raise ValueError('no available actions in ' + state)
        action = min(choices, key=lambda a: attempts[state, a['id']])
        if attempts[state, action['id']] >= 2:
            raise ValueError('no progress: action budget for this state exhausted')
        attempts[state, action['id']] += 1
        report['current_step'] = action['id']
        save(directory / 'report.json', report)
        backend.act(action)
        # Let asynchronous app input advance before accepting a stable source screen.
        wake = time.monotonic() + action.get('settle_ms', 250) / 1000
        while time.monotonic() < wake:
            backend.check(deadline)
            time.sleep(.02)
        previous = state
        state, shot = observe(backend, mapping, directory, index + 1, min(deadline, time.monotonic() + step_timeout))
        report['graph']['transitions'].append({'from': previous, 'action': action['id'], 'to': state, 'screenshot': shot})
        if state not in report['graph']['states']:
            report['graph']['states'].append(state)
        step = mapping.step(state, action)
        step['id'] = f'explore-{index + 1}'
        steps.append(step)
    raise ValueError('goal not reached within action budget')


class Recorder:
    def __init__(self, backend, mapping, directory, report, deadline):
        self.backend, self.mapping, self.directory = backend, mapping, directory
        self.report, self.deadline = report, deadline
        self.events, self.steps = [], []
        self.began = time.monotonic()
        self.mark()

    def event(self, event):
        if len(self.events) >= 10000:
            raise ValueError('mark a checkpoint before recording more events')
        runner.validate_events(self.events + [event], tuple(self.mapping.data['window'][k] for k in ('width', 'height')), require_released=False)
        self.backend.event(event)
        self.events.append(copy.deepcopy(event))
        with (self.directory / 'events.jsonl').open('a', encoding='utf-8') as log:
            log.write(json.dumps({'step': len(self.steps), **event}) + '\n')

    def mark(self):
        if self.events:
            runner.validate_events(self.events, tuple(self.mapping.data['window'][k] for k in ('width', 'height')))
        state, shot = observe(self.backend, self.mapping, self.directory, len(self.steps), min(self.deadline, time.monotonic() + 5))
        if not self.steps and state != self.mapping.start:
            raise ValueError('unexpected initial recording state')
        action = {'action': 'events', 'events': self.events} if self.events else {'action': 'wait'}
        step = self.mapping.step(state, action)
        step['id'] = f'recorded-{len(self.steps)}'
        self.steps.append(step)
        self.events = []
        self.began = time.monotonic()
        self.report.update(last_state=state, last_screenshot=shot)

    def finish(self):
        if self.events:
            self.mark()
        if self.report['last_state'] != self.mapping.goal:
            raise ValueError('recording did not reach the requested goal')
        return self.mapping.export(self.steps, self.directory)


def record_panel(recorder):
    import tkinter as tk
    from PIL import ImageTk
    window = tk.Tk()
    window.title('Emulator Test Kit — scenario recording')
    status = tk.StringVar(value='Click the frame. Release held controls before creating a checkpoint.')
    width, height = (recorder.mapping.data['window'][k] for k in ('width', 'height'))
    canvas = tk.Canvas(window, width=width, height=height, highlightthickness=0)
    canvas.pack()
    tk.Label(window, textvariable=status, wraplength=width).pack()
    held = False
    error, result = [], []

    def guarded(callback):
        try:
            return callback()
        except Exception as exc:
            error.append(exc)
            window.destroy()

    def refresh():
        recorder.backend.check(recorder.deadline)
        frame = recorder.backend.frame(min(recorder.deadline, time.monotonic() + 5))
        if frame.size != (width, height):
            raise ValueError('panel requires matching renderer and client geometry')
        canvas.photo = ImageTk.PhotoImage(frame)
        canvas.delete('all')
        canvas.create_image(0, 0, image=canvas.photo, anchor='nw')
        window.after(200, lambda: guarded(refresh))

    def pointer(phase, event):
        nonlocal held
        x, y = max(0, min(width - 1, event.x)), max(0, min(height - 1, event.y))
        recorder.event({'at_ms': round((time.monotonic() - recorder.began) * 1000),
                        'channel': 'pointer', 'data': {'phase': phase, 'x': x, 'y': y}})
        held = phase != 'up'

    canvas.bind('<ButtonPress-1>', lambda e: guarded(lambda: pointer('down', e)))
    canvas.bind('<B1-Motion>', lambda e: guarded(lambda: pointer('move', e)) if held else None)
    canvas.bind('<ButtonRelease-1>', lambda e: guarded(lambda: pointer('up', e)) if held else None)
    def mark():
        recorder.mark()
        status.set('Verified screen: ' + recorder.report['last_state'])
    def finish():
        result.append(recorder.finish())
        window.destroy()
    tk.Button(window, text='Checkpoint', command=lambda: guarded(mark)).pack(side='left')
    tk.Button(window, text='Finish', command=lambda: guarded(finish)).pack(side='right')
    controls = tk.Frame(window)
    controls.pack()
    def gamepad(data):
        recorder.event({'at_ms': round((time.monotonic() - recorder.began) * 1000), 'channel': 'gamepad', 'data': data})
    for label, button in [('A', 0), ('B', 1), ('X', 2), ('Y', 3), ('Start', 6)]:
        widget = tk.Button(controls, text=label)
        widget.pack(side='left')
        widget.bind('<ButtonPress-1>', lambda e, b=button: guarded(lambda: gamepad({'action': 'button', 'button': b, 'pressed': True})))
        widget.bind('<ButtonRelease-1>', lambda e, b=button: guarded(lambda: gamepad({'action': 'button', 'button': b, 'pressed': False})))
    stick = tk.Frame(window)
    stick.pack()
    for label, x, y in [('←', -32768, 0), ('↑', 0, -32768), ('↓', 0, 32767), ('→', 32767, 0)]:
        widget = tk.Button(stick, text=label)
        widget.pack(side='left')
        widget.bind('<ButtonPress-1>', lambda e, x=x, y=y: guarded(lambda: gamepad({'action': 'left_stick', 'x': x, 'y': y})))
        widget.bind('<ButtonRelease-1>', lambda e: guarded(lambda: gamepad({'action': 'left_stick', 'x': 0, 'y': 0})))
    def cancel():
        window.destroy()
    window.protocol('WM_DELETE_WINDOW', cancel)
    guarded(refresh)
    window.mainloop()
    if error:
        raise error[0]
    if not result:
        raise KeyboardInterrupt()
    return result[0]


def write_reports(directory, report):
    save(directory / 'report.json', report)
    text = html.escape(json.dumps(report, ensure_ascii=False, indent=2))
    (directory / 'report.html').write_text('<!doctype html><meta charset="utf-8"><title>Game test</title><h1>' + html.escape(report['status']) + '</h1><pre>' + text + '</pre>', encoding='utf-8')
    suite = ET.Element('testsuite', name='game-test', tests='1', failures=str(int(report['status'] != 'passed')))
    case = ET.SubElement(suite, 'testcase', name=report['mode'], time=str(report['elapsed_seconds']))
    if report['status'] != 'passed':
        ET.SubElement(case, 'failure', message=report.get('detail', report['status'])).text = report.get('last_verified_step')
    ET.ElementTree(suite).write(directory / 'junit.xml', encoding='utf-8', xml_declaration=True)


def execute(args):
    began = time.monotonic()
    deadline = began + args.timeout
    directory = args.out
    directory.mkdir(parents=True, exist_ok=False)
    report = {'mode': args.mode, 'status': 'running', 'phase': args.mode, 'steps': [],
              'last_verified_step': None, 'scope': 'PC fixture' if args.fixture else 'Windows emulator; no Android acceptance'}
    backend = None
    def create(folder):
        folder.mkdir(exist_ok=True)
        if args.fixture:
            fixture_spec = importlib.util.spec_from_file_location('offline_fixture', HERE / 'tests/fixtures/offline_game.py')
            module = importlib.util.module_from_spec(fixture_spec)
            fixture_spec.loader.exec_module(module)
            return module.App(args, mapping, folder, deadline)
        return make_desktop(args, mapping, folder, deadline)
    try:
        mapping = StateMap(args.map)
        report['source_map_sha256'] = runner.sha256(args.map)
        backend = create(directory / 'session')
        report['app'] = backend.identity
        if args.mode == 'explore':
            route = explore(backend, mapping, directory, report, deadline, args.max_actions, args.step_timeout)
        elif args.mode == 'record':
            recorder = Recorder(backend, mapping, directory, report, deadline)
            if args.events:
                for line in args.events.read_text(encoding='utf-8-sig').splitlines():
                    event = json.loads(line)
                    if event == {'checkpoint': True}:
                        recorder.mark()
                    else:
                        wake = recorder.began + event['at_ms'] / 1000
                        while time.monotonic() < wake:
                            backend.check(deadline)
                            time.sleep(.005)
                        recorder.event(event)
                route = recorder.finish()
            else:
                route = record_panel(recorder)
        else:
            route = args.route
            if route is None:
                raise ValueError('--route is required for replay')
        report['route'] = str(route)
        report['route_sha256'] = runner.sha256(route)
        if args.mode != 'replay':
            report['candidate'] = True
            save(directory / 'report.json', report)
            backend.close()
            backend = create(directory / 'verification')
        replay_route(backend, mapping, route, report, directory, deadline)
        report.update(status='passed', candidate=False)
    except runner.AppExited as error:
        report.update(status='crashed' if error.code else 'exited_early', detail=str(error))
    except (TimeoutError, subprocess.TimeoutExpired) as error:
        report.update(status='timeout', detail=str(error))
    except KeyboardInterrupt:
        report.update(status='cancelled', detail='recording cancelled')
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as error:
        report.update(status='needs_review' if 'no progress' in str(error) or 'goal not reached' in str(error) else 'error', detail=str(error))
    finally:
        if backend:
            try:
                backend.close()
            except runner.AppExited as error:
                report['exit_code'] = error.code
                if error.code or report['status'] in {'running', 'passed'}:
                    report.update(status='crashed' if error.code else 'exited_early', detail=str(error))
            except (OSError, subprocess.TimeoutExpired) as error:
                report.update(status='error', detail='cleanup failed: ' + str(error))
        for folder in ('session', 'verification'):
            for path in (directory / folder / 'superduper_diagnostics').rglob('guest-failure-*.json'):
                try:
                    failure = json.loads(path.read_text(encoding='utf-8'))
                    if failure.get('bundleId') == report.get('app', {}).get('identifier'):
                        report.update(status='crashed', detail=failure.get('message', 'guest failure'))
                except (OSError, ValueError):
                    pass
        screenshots = list(directory.glob('*.png'))
        if screenshots:
            report['last_screenshot'] = max(screenshots, key=lambda p: p.stat().st_mtime_ns).name
        report['elapsed_seconds'] = round(time.monotonic() - began, 3)
        write_reports(directory, report)
    print(f"{report['status']}: {directory / 'report.json'}", flush=True)
    return runner.EXIT_CODES[report['status']]


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'discover':
        return subprocess.call([sys.executable, str(HERE / 'discover-ui.py'), *sys.argv[2:]])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['validate', 'record', 'explore', 'replay', 'discover'])
    parser.add_argument('--map', type=Path, required=True)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--route', type=Path)
    parser.add_argument('--events', type=Path, help='JSONL recording source for automation; otherwise opens the recording panel')
    parser.add_argument('--app', type=Path)
    parser.add_argument('--exe', type=Path)
    parser.add_argument('--target', type=Path, help='neutral adapter target JSON instead of a Charlotka exe')
    parser.add_argument('--sandbox', type=Path)
    parser.add_argument('--timeout', type=runner.positive_seconds, default=90)
    parser.add_argument('--step-timeout', type=runner.positive_seconds, default=10)
    parser.add_argument('--max-actions', type=int, default=20)
    parser.add_argument('--background', action='store_true')
    parser.add_argument('--fixture', action='store_true', help='synthetic app only; never game/device acceptance')
    parser.add_argument('--fixture-fault', choices=['blocked', 'crash', 'unknown', 'verification'], help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        for key in ('map', 'out', 'route', 'events', 'app', 'exe', 'sandbox', 'target'):
            if getattr(args, key) is not None:
                setattr(args, key, getattr(args, key).resolve())
        if args.mode == 'validate':
            mapping = StateMap(args.map)
            print(f'valid: {len(mapping.states)} states, {len(mapping.actions)} actions')
            return 0
        if not args.out or args.out.exists():
            raise ValueError('--out must name a new directory')
        if args.sandbox and (not args.sandbox.is_dir() or args.out.is_relative_to(args.sandbox)):
            raise ValueError('--sandbox must be a test copy outside --out')
        if not 1 <= args.max_actions <= 1000:
            raise ValueError('--max-actions must be in 1..1000')
        if not args.fixture and not args.target and (os.name != 'nt' or not args.app or not args.exe):
            raise ValueError('desktop mode requires Windows, --app and --exe')
        if args.target and not args.app:
            raise ValueError('--target also requires the local application')
        if args.background:
            if args.mode == 'record' and not args.events:
                raise ValueError('interactive recording must run in the foreground')
            worker = [sys.executable, str(Path(__file__).resolve()), *(a for a in sys.argv[1:] if a != '--background')]
            flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == 'nt' else 0
            process = subprocess.Popen(worker, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=flags, start_new_session=os.name != 'nt')
            print(f'started PID {process.pid}; report: {args.out / "report.json"}')
            return 0
        return execute(args)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    raise SystemExit(main())
