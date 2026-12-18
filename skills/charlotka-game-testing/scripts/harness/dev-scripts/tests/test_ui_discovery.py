import importlib.util
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


discovery = load('test_discovery', HERE / 'discover-ui.py')
fixture = load('discovery_fixture', HERE / 'tests/fixtures/offline_game.py')
vision = discovery.vision


class DiscoveryTests(unittest.TestCase):
    def test_ocr_spacing_is_tolerated_but_opposite_choices_are_distinct(self):
        self.assertTrue(vision.same_label('Sta rt Ga me', 'Start Game'))
        self.assertTrue(vision.same_label('0K', 'OK'))
        self.assertFalse(vision.same_label('Audio On', 'Audio Off'))
        self.assertFalse(vision.same_label('Yes', 'No'))

    def test_same_text_at_another_location_cannot_verify_a_button(self):
        expected = [{'text': 'Continue', 'box': [20, 30, 90, 45]}]
        self.assertFalse(vision.anchors_match(expected, [{'text': 'Continue', 'box': [20, 150, 90, 165]}]))

    def test_animated_text_is_filtered_without_suppressing_stable_controls(self):
        before = [{'text': 'Start Game', 'box': [100, 100, 170, 112]}, {'text': 'random 123', 'box': [10, 5, 90, 17]}]
        after = [{'text': 'Sta rt Game', 'box': [100, 100, 170, 112]}, {'text': 'completely different', 'box': [10, 5, 130, 17]}]
        stable = vision.stable_lines(before, after, (320, 480))
        self.assertEqual([line['text'] for line in stable], ['Sta rt Game'])

    def test_candidates_are_derived_from_boxes_and_external_actions_are_filtered(self):
        lines = [{'text': 'Play', 'box': [80, 150, 180, 170]}, {'text': 'Buy', 'box': [10, 20, 40, 30]},
                 {'text': 'Exit', 'box': [40, 20, 70, 30]}, {'text': 'More Games', 'box': [40, 50, 100, 60]}]
        candidates = vision.candidates(lines, (320, 480))
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]['at'], [130, 160])
        self.assertFalse(candidates[0]['confirmed'])

    def test_two_frames_recover_a_button_missed_in_one_observation(self):
        lines = [{'text': 'New Campaign', 'box': [100, 150, 220, 162]},
                 {'text': 'New Camppjqn', 'box': [100, 151, 220, 163]},
                 {'text': 'Back', 'box': [20, 290, 60, 302]}]
        merged = vision.merge_candidates(lines, (568, 320))
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]['at'], [160, 156])

    def test_builds_a_map_from_observations_and_independently_replays_it(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            args = SimpleNamespace(step_timeout=2, language='en-US', max_actions=8, max_states=3,
                                   goal_text=None, settle_seconds=.01, fixture_fault=None)
            deadline = time.monotonic() + 10
            crawler = discovery.Discovery(args, directory, deadline)
            crawler.base = {'app': {'bundle_identifier': 'fixture.offline', 'version': '1'},
                            'window': {'width': 320, 'height': 480}, 'options': [], 'capture_source': 'composition'}
            colors = {fixture.image(name).getpixel((0, 0)): name for name in fixture.COLORS}
            def read(frame, *args):
                state = colors[frame.getpixel((0, 0))]
                label = {'menu': 'Play', 'flight': 'Next', 'pause': 'Done'}[state]
                return [{'text': state, 'box': [10, 30, 70, 42]}, {'text': label, 'box': [130, 174, 190, 186]}]
            def create(folder):
                backend = fixture.App(args, SimpleNamespace(start='menu', data=crawler.base), folder, deadline)
                backend.process = SimpleNamespace(pid=123)
                backend.size = (320, 480)
                backend.replay = SimpleNamespace(size=backend.size, until=lambda ready, *a: ready(), rotation=0, pause=lambda seconds: None)
                return backend
            with (patch.object(discovery.runner, 'client_size', return_value=(320, 480)),
                  patch.object(crawler, 'orient', return_value=0), patch.object(vision, 'read', side_effect=read),
                  patch.object(discovery.runner, 'vision_module', return_value=vision)):
                mapping, route, target = crawler.crawl(create, {'status': 'running'})
                self.assertEqual(len(crawler.states), 3)
                self.assertEqual(len(mapping.actions), 2)
                report = {'steps': []}
                discovery.game.replay_route(create(directory / 'verification'), mapping, route, report, directory, deadline)
                self.assertEqual(len(report['steps']), 3)
                self.assertEqual(crawler.states[target]['signature'], ['done', 'pause'])
                self.assertIn('Discovered UI map', (directory / 'interface-map.html').read_text())


if __name__ == '__main__':
    unittest.main()
