#!/usr/bin/env python3
"""Build a visual UI map from live Windows emulator frames, without a seed map."""
import argparse
import copy
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import re
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


game = load('discovery_game', HERE / 'game-test.py')
vision = load('discovery_vision', HERE / 'ui-vision.py')
runner = game.runner


class Discovery:
    def __init__(self, args, directory, deadline):
        self.args, self.directory, self.deadline = args, directory, deadline
        self.states, self.transitions = {}, []
        self.serial = 0
        self.start = None
        self.base = None

    def observation(self, backend):
        end = min(self.deadline, time.monotonic() + self.args.step_timeout)
        previous = None
        previous_frame = None
        stable_non_text_frames = 0
        while True:
            backend.check(end)
            frame = backend.frame(end)
            lines = vision.read(frame, self.directory, end, self.args.language)
            stable = vision.stable_lines(previous or [], lines, frame.size)
            key = vision.signature(stable)
            self.serial += 1
            stem = f'observation-{self.serial:04d}'
            frame.save(self.directory / (stem + '.png'))
            game.save(self.directory / (stem + '.json'), {'lines': lines, 'signature': key})
            actionable = any(c['priority'] > 0 for c in vision.candidates(stable, frame.size))
            transient = any(re.search(r'loading|pleasewait|initializ|connecting', s) for s in key)
            if key and not transient and (len(stable) >= 2 or actionable):
                return frame, stable, key, stem + '.png', (previous or []) + lines
            if not key and not transient:
                luma = vision.frame_mean_luma(frame)
                diff = vision.frame_visual_diff(previous_frame, frame)
                if luma >= 4.0 and diff <= 3.0:
                    stable_non_text_frames += 1
                    if stable_non_text_frames >= 3:
                        w, h = frame.size
                        fallback_line = {'text': 'tap_center', 'box': [w // 4, h // 4, 3 * w // 4, 3 * h // 4]}
                        return frame, [fallback_line], ['visual_fallback'], stem + '.png', [fallback_line]
                else:
                    stable_non_text_frames = 0
            else:
                stable_non_text_frames = 0
            previous = lines
            previous_frame = frame

    def state(self, observation, path):
        frame, lines, key, shot, all_lines = observation
        name = 's-' + hashlib.sha256('\n'.join(key).encode('utf-8')).hexdigest()[:12]
        for existing, state in self.states.items():
            if vision.anchors_match(state['lines'], lines) and vision.anchors_match(lines, state['lines']):
                for candidate in vision.merge_candidates(all_lines, frame.size):
                    if not any(vision.near(candidate['box'], known['box']) for known in state['candidates']):
                        state['candidates'].append(candidate)
                state['candidates'].sort(key=lambda c: (-c['priority'], c['at'][1]))
                return existing
        if name not in self.states:
            reference = 'references/' + name + '.png'
            (self.directory / 'references').mkdir(exist_ok=True)
            frame.save(self.directory / reference)
            self.states[name] = {'signature': key, 'lines': lines, 'reference': reference,
                                 'candidates': vision.merge_candidates(all_lines, frame.size), 'path': copy.deepcopy(path),
                                 'screenshot': shot}
        return name

    def checkpoint(self, name):
        state = self.states[name]
        return {'reference': state['reference'], 'ocr_anchors': state['lines'],
                'ocr_language': self.args.language, 'timeout_seconds': self.args.step_timeout}

    def step(self, name, action=None):
        return {**(copy.deepcopy(action) if action else {'action': 'wait'}),
                'checkpoint': self.checkpoint(name), 'settle_ms': 0}

    def write_map(self, goal, validate=True):
        actions = []
        for edge in self.transitions:
            if edge['from'] != edge['to'] and edge['kind'] == 'input':
                actions.append({**edge['action'], 'on': [edge['from']]})
        data = {**self.base, 'ui_map_version': 1, 'start': self.start, 'goal': goal,
                'states': {name: self.checkpoint(name) for name in self.states}, 'actions': actions}
        game.save(self.directory / 'interface-map.json', data)
        graph = {'states': self.states, 'transitions': self.transitions, 'scope': 'Partial observed map; OCR regions are candidates until a transition is observed and replayed.'}
        game.save(self.directory / 'graph.json', graph)
        cards = []
        width, height = (self.base['window'][k] for k in ('width', 'height'))
        for name, state in self.states.items():
            overlays = []
            for candidate in state['candidates']:
                left, top, right, bottom = candidate['box']
                color = '#41c97c' if candidate['confirmed'] else '#777' if candidate.get('result') == 'no_effect' else '#ffca50'
                title = html.escape(candidate['text'] + ': ' + candidate.get('result', 'untried'), quote=True)
                overlays.append(f'<span title="{title}" style="position:absolute;left:{left/width*100:.2f}%;top:{top/height*100:.2f}%;width:{(right-left)/width*100:.2f}%;height:{(bottom-top)/height*100:.2f}%;border:1px solid {color}"></span>')
            edges = [f'<li>{html.escape(edge["label"])} → <a href="#{edge["to"]}">{edge["to"]}</a> ({"replayed" if edge["verified"] else "observed"})</li>'
                     for edge in self.transitions if edge['from'] == name]
            cards.append(f'<section id="{name}"><h2>{name}</h2><p>{html.escape(" / ".join(state["signature"]))}</p><div style="position:relative;max-width:{width}px"><img alt="Observed UI" style="display:block;width:100%" src="{state["reference"]}">{"".join(overlays)}</div><ul>{"".join(edges)}</ul></section>')
        (self.directory / 'interface-map.html').write_text('<!doctype html><meta charset="utf-8"><title>Discovered UI map</title><style>body{background:#171b20;color:#eee;font:16px system-ui;margin:2em}a{color:#8fd0ff}section{margin-bottom:3em}img{border:1px solid #555}</style><h1>Discovered UI map</h1><p>Green: replayed transition. Yellow: candidate. Gray: no observed effect. Coverage is partial.</p>' + ''.join(cards), encoding='utf-8')
        return game.StateMap(self.directory / 'interface-map.json') if validate else None

    def orient(self, backend):
        raw = backend.frame(min(self.deadline, time.monotonic() + self.args.step_timeout))
        choices = []
        for rotation in (0, 90, 180, 270):
            frame = raw.rotate(-rotation, expand=True) if rotation else raw
            if frame.size == backend.size:
                lines = vision.read(frame, self.directory, self.deadline, self.args.language)
                score = sum(len(vision.normalize(line['text'])) for line in lines)
                choices.append((score, -rotation, rotation))
        if not choices:
            raise ValueError('renderer size cannot be mapped to the client by a right-angle rotation')
        _, _, rotation = max(choices)
        backend.replay.rotation = rotation
        return rotation

    def crawl(self, create, report):
        backend = create(self.directory / 'session')
        try:
            backend.size = (backend.frame(self.deadline).size if getattr(self.args, 'target', None) else
                backend.replay.until(lambda: runner.client_size(backend.process.pid), self.deadline, 'no emulator client'))
            backend.replay.size = backend.size
            self.base = {**self.base, 'window': dict(zip(('width', 'height'), backend.size)), 'capture_rotation': self.orient(backend)}
            observation = self.observation(backend)
            current = self.state(observation, [])
            self.start = current
            path = [self.step(current)]
            self.states[current]['path'] = path
            for _ in range(self.args.max_actions):
                report.update(states=len(self.states), transitions=len(self.transitions), last_state=current,
                              last_screenshot=self.states[current]['screenshot'])
                self.write_map(current)
                game.save(self.directory / 'report.json', report)
                if self.args.goal_text and any(vision.normalize(self.args.goal_text).replace(' ', '') in s for s in self.states[current]['signature']):
                    report['completion_reason'] = 'requested_text_observed'
                    break
                if len(self.states) >= self.args.max_states:
                    report['completion_reason'] = 'state_budget'
                    break
                candidate = next((c for c in self.states[current]['candidates'] if 'result' not in c), None)
                if candidate is None:
                    frontier = next((name for name, state in self.states.items() if any('result' not in c for c in state['candidates'])), None)
                    if frontier is None:
                        report['completion_reason'] = 'ocr_frontier_exhausted'
                        break
                    backend.close()
                    backend = None
                    backend = create(self.directory / f'restart-{self.serial}')
                    backend.size = tuple(self.base['window'][k] for k in ('width', 'height'))
                    backend.replay.size = backend.size
                    backend.replay.rotation = self.base['capture_rotation']
                    prefix = self.export(frontier)
                    check = {'steps': [], 'last_verified_step': None}
                    game.replay_route(backend, self.write_map(frontier), prefix, check, self.directory, self.deadline)
                    current, path = frontier, copy.deepcopy(self.states[frontier]['path'])
                    candidate = next(c for c in self.states[current]['candidates'] if 'result' not in c)
                action = {'id': f'action-{len(self.transitions)}', 'action': 'tap', 'at': candidate['at'],
                          'press_ms': 250, 'expect': candidate['text']}
                report['current_step'] = action['id']
                game.save(self.directory / 'report.json', report)
                backend.act(action)
                backend.replay.pause(self.args.settle_seconds)
                observation = self.observation(backend)
                target = self.state(observation, [])
                candidate.update(result='transition' if current != target else 'no_effect', confirmed=False)
                self.transitions.append({'from': current, 'to': target, 'action': action,
                                         'kind': 'input', 'label': candidate['text'], 'verified': False})
                if target != current:
                    path = path + [self.step(target, action)]
                    if not self.states[target]['path']:
                        self.states[target]['path'] = copy.deepcopy(path)
                current = target
            else:
                report['completion_reason'] = 'action_budget'
            if self.args.goal_text and not any(vision.normalize(self.args.goal_text).replace(' ', '') in s for s in self.states[current]['signature']):
                report['goal_reached'] = False
            elif self.args.goal_text:
                report['goal_reached'] = True
            report.update(last_state=current, last_screenshot=self.states[current]['screenshot'])
            return self.write_map(current), self.export(current), current
        finally:
            if backend:
                backend.close()

    def export(self, target):
        steps = copy.deepcopy(self.states[target]['path'])
        for index, step in enumerate(steps):
            step['id'] = f'learned-{index}'
        route = {**self.base, 'clickmap_version': 1, 'steps': steps,
                 'milestone': {'rating': 1, 'describes': 'Automatically discovered UI route; not compatibility approval.'}}
        path = self.directory / 'route.json'
        game.save(path, route)
        runner.load_map(path)
        return path


def execute(args):
    began = time.monotonic()
    deadline = began + args.timeout
    directory = args.out
    directory.mkdir(parents=True, exist_ok=False)
    report = {'mode': 'discover', 'status': 'running', 'phase': 'discovery', 'candidate': True,
              'steps': [], 'last_verified_step': None, 'seed_map': None, 'scope': 'Windows UI discovery; partial coverage'}
    crawler = Discovery(args, directory, deadline)
    backend = None
    try:
        if getattr(args, 'target', None):
            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
            from emutest import identity as app_identity
            identity = app_identity(args.app)
        else:
            identity = runner.identify(args.exe, args.app, directory, min(30, args.timeout))
        crawler.base = {'app': {'bundle_identifier': identity['identifier'], 'version': identity['version']},
                        'window': {'width': 1, 'height': 1}, 'options': args.option,
                        'capture_source': args.capture_source}
        report['app'] = {**identity, 'exe_sha256': runner.sha256(args.exe) if args.exe else None, 'ipa_sha256': runner.sha256(args.app) if args.app.is_file() else None}
        def create(folder):
            folder.mkdir(exist_ok=True)
            return game.make_desktop(args, SimpleNamespace(data=crawler.base), folder, deadline)
        mapping, route, target = crawler.crawl(create, report)
        report.update(route=str(route), interface_map=str(directory / 'interface-map.json'),
                      map_html='interface-map.html', states=len(crawler.states), transitions=len(crawler.transitions), phase='verification')
        game.save(directory / 'report.json', report)
        backend = create(directory / 'verification')
        game.replay_route(backend, mapping, route, report, directory, deadline)
        report.update(status='passed' if report.get('goal_reached', True) else 'needs_review', candidate=False,
                      route_sha256=runner.sha256(route), coverage_complete=False)
        verified_ids = {step.get('id') for step in crawler.states[target]['path']}
        for edge in crawler.transitions:
            edge['verified'] = edge['action']['id'] in verified_ids and edge['from'] != edge['to']
            if edge['verified']:
                for candidate in crawler.states[edge['from']]['candidates']:
                    if candidate['at'] == edge['action']['at']:
                        candidate['confirmed'] = True
        crawler.write_map(target)
    except runner.AppExited as error:
        report.update(status='crashed' if error.code else 'exited_early', detail=str(error))
    except (TimeoutError, subprocess.TimeoutExpired) as error:
        report.update(status='timeout', detail=str(error))
    except KeyboardInterrupt:
        report.update(status='cancelled', detail='discovery cancelled')
    except Exception as error:
        report.update(status='error', detail=f'{type(error).__name__}: {error}')
    finally:
        if backend:
            try:
                backend.close()
            except runner.AppExited as error:
                report.update(status='crashed' if error.code else 'exited_early', detail=str(error))
            except (OSError, subprocess.TimeoutExpired) as error:
                report.update(status='error', detail='cleanup failed: ' + str(error))
        if crawler.states:
            goal = report.get('last_state') or next(iter(crawler.states))
            crawler.write_map(goal, validate=False)
        for path in directory.glob('*/superduper_diagnostics/guest-failure-*.json'):
            try:
                failure = json.loads(path.read_text(encoding='utf-8'))
                if failure.get('bundleId') == report.get('app', {}).get('identifier'):
                    report.update(status='crashed', detail=failure.get('message') or failure.get('kind'))
            except (OSError, ValueError):
                pass
        report['elapsed_seconds'] = round(time.monotonic() - began, 3)
        report['observations'] = crawler.serial
        game.write_reports(directory, report)
    print(f"{report['status']}: {directory / 'report.json'}", flush=True)
    return runner.EXIT_CODES[report['status']]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--exe', type=Path)
    parser.add_argument('--target', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--sandbox', type=Path)
    parser.add_argument('--option', action='append', default=[])
    parser.add_argument('--capture-source', choices=['auto', 'eagl', 'composition'], default='eagl')
    parser.add_argument('--language', default='en-US')
    parser.add_argument('--goal-text')
    parser.add_argument('--timeout', type=runner.positive_seconds, default=300)
    parser.add_argument('--step-timeout', type=runner.positive_seconds, default=25)
    parser.add_argument('--settle-seconds', type=runner.positive_seconds, default=.6)
    parser.add_argument('--max-actions', type=int, default=30)
    parser.add_argument('--max-states', type=int, default=10)
    parser.add_argument('--background', action='store_true')
    args = parser.parse_args()
    for key in ('app', 'exe', 'out', 'sandbox', 'target'):
        if getattr(args, key) is not None:
            setattr(args, key, getattr(args, key).resolve())
    if os.name != 'nt':
        parser.error('requires local Windows OCR and graphical session')
    if not args.exe and not args.target:
        parser.error('provide --exe or a neutral --target adapter')
    if args.out.exists() or not 1 <= args.max_actions <= 1000 or not 1 <= args.max_states <= 1000:
        parser.error('use a new --out and budgets in 1..1000')
    if args.sandbox and (not args.sandbox.is_dir() or args.out.is_relative_to(args.sandbox)):
        parser.error('--sandbox must be a test copy outside --out')
    if args.background:
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *(v for v in sys.argv[1:] if v != '--background')],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        print(f'started PID {process.pid}; report: {args.out / "report.json"}')
        return 0
    return execute(args)


if __name__ == '__main__':
    raise SystemExit(main())
