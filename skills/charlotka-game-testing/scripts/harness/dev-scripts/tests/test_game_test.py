import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('game_test', SCRIPTS / 'game-test.py')
game = importlib.util.module_from_spec(spec)
spec.loader.exec_module(game)
spec = importlib.util.spec_from_file_location('offline_game', SCRIPTS / 'tests/fixtures/offline_game.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


class OfflineTestingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.map = fixture.prepare(self.root / 'fixture')

    def run_cli(self, mode, name='run', extra=(), expected=0):
        command = [sys.executable, str(SCRIPTS / 'game-test.py'), mode, '--fixture', '--map', str(self.map),
                   '--out', str(self.root / name), '--timeout', '5', '--step-timeout', '.12', *extra]
        result = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads((self.root / name / 'report.json').read_text(encoding='utf-8'))

    def test_exploration_discovers_transition_and_replays_frozen_route(self):
        report = self.run_cli('explore')
        self.assertEqual(report['status'], 'passed')
        self.assertFalse(report['candidate'])
        self.assertEqual(report['graph']['states'], ['menu', 'flight', 'pause'])
        self.assertEqual(report['graph']['transitions'][0]['to'], 'menu')
        self.assertEqual(len(report['steps']), 4)
        route = self.root / 'run/route.json'
        replay = self.run_cli('replay', 'repeat', ['--route', str(route)])
        self.assertEqual(replay['status'], 'passed')
        self.assertTrue((self.root / 'repeat/report.html').is_file())
        self.assertTrue((self.root / 'repeat/junit.xml').is_file())

    def test_recorded_event_source_exports_same_replay_format(self):
        report = self.run_cli('record', extra=['--events', str(self.map.parent / 'events.jsonl')])
        route, _ = game.runner.load_map(self.root / 'run/route.json')
        self.assertEqual(report['status'], 'passed')
        self.assertEqual([s['action'] for s in route['steps']], ['wait', 'events', 'events'])
        self.assertEqual(route['steps'][1]['events'][1]['at_ms'], 20)

    def test_blocked_app_stops_with_bounded_attempts(self):
        report = self.run_cli('explore', extra=['--fixture-fault', 'blocked'], expected=2)
        self.assertEqual(report['status'], 'needs_review')
        self.assertEqual(len(report['graph']['transitions']), 4)

    def test_goal_reached_during_discovery_does_not_override_failed_verification(self):
        report = self.run_cli('explore', extra=['--fixture-fault', 'verification'], expected=3)
        self.assertEqual(report['status'], 'timeout')
        self.assertTrue(report['candidate'])
        self.assertNotEqual(report['last_verified_step'], 'explore-3')

    def test_unknown_screen_times_out_and_keeps_evidence(self):
        report = self.run_cli('explore', extra=['--fixture-fault', 'unknown'], expected=3)
        self.assertEqual(report['status'], 'timeout')
        self.assertTrue((self.root / 'run' / report['last_screenshot']).is_file())

    def test_transport_failure_is_reported(self):
        report = self.run_cli('explore', extra=['--fixture-fault', 'crash'], expected=6)
        self.assertEqual(report['status'], 'error')

    def test_ambiguous_checks_and_wrong_geometry_fail(self):
        data = json.loads(self.map.read_text())
        data['states']['flight'] = data['states']['menu']
        self.map.write_text(json.dumps(data))
        mapping = game.StateMap(self.map)
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            mapping.recognize(fixture.image('menu'))
        self.assertIsNone(mapping.recognize(fixture.image('menu').resize((640, 480))))

    def test_invalid_events_never_reach_backend(self):
        mapping = game.StateMap(self.map)
        from types import SimpleNamespace
        backend = fixture.App(SimpleNamespace(fixture_fault=None), mapping, self.root, float('inf'))
        recorder = game.Recorder(backend, mapping, self.root, {}, float('inf'))
        with self.assertRaises(ValueError):
            recorder.event({'at_ms': 0, 'channel': 'pointer', 'data': {'phase': 'up', 'x': 160, 'y': 180}})
        self.assertEqual(backend.state, 'menu')

    def test_multitouch_gamepad_and_axis_release_contract(self):
        events = [
            {'at_ms': 0, 'channel': 'pointer', 'data': {'phase': 'down', 'x': 20, 'y': 30, 'finger': 1}},
            {'at_ms': 0, 'channel': 'gamepad', 'data': {'action': 'button', 'button': 0, 'pressed': True}},
            {'at_ms': 1, 'channel': 'gamepad', 'data': {'action': 'left_stick', 'x': 32767, 'y': -32768}},
            {'at_ms': 2, 'channel': 'pointer', 'data': {'phase': 'up', 'x': 30, 'y': 40, 'finger': 1}},
            {'at_ms': 2, 'channel': 'gamepad', 'data': {'action': 'button', 'button': 0, 'pressed': False}},
            {'at_ms': 2, 'channel': 'gamepad', 'data': {'action': 'left_stick', 'x': 0, 'y': 0}}]
        game.runner.validate_events(events, (320, 480))
        with self.assertRaisesRegex(ValueError, 'release'):
            game.runner.validate_events(events[:-1], (320, 480))
        events[0]['at_ms'] = 4
        with self.assertRaisesRegex(ValueError, 'ordered'):
            game.runner.validate_events(events, (320, 480))

    def test_map_validation_needs_no_app_exe_or_output(self):
        completed = subprocess.run([sys.executable, str(SCRIPTS / 'run-clickmap.py'), '--validate', '--map',
                                    str(SCRIPTS.parent / 'dev-docs/clickmaps/test-app-calayer.json')],
                                   capture_output=True, text=True, timeout=10)
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_owned_backend_is_closed_after_process_crash(self):
        args = SimpleNamespace(mode='explore', map=self.map, out=self.root / 'crashed', fixture=False,
                               timeout=5, max_actions=10, step_timeout=.2, fixture_fault=None)
        closed = []
        def create(args, mapping, directory, deadline):
            backend = fixture.App(args, mapping, directory, deadline)
            def crash(step):
                raise game.runner.AppExited(9)
            backend.act = crash
            backend.close = lambda: closed.append(True)
            return backend
        with patch.object(game, 'Desktop', side_effect=create):
            code = game.execute(args)
        report = json.loads((args.out / 'report.json').read_text())
        self.assertEqual(code, 4)
        self.assertEqual(report['status'], 'crashed')
        self.assertEqual(closed, [True])


if __name__ == '__main__':
    unittest.main()
