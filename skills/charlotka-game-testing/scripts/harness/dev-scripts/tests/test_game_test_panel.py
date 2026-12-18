"""Exercise the recording panel without moving the real cursor or a phone."""
import importlib.util
import os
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


@unittest.skipUnless(os.name == 'nt' and not os.environ.get('CHARLOTKA_SKIP_GUI_TESTS'),
                     'requires a Windows graphical session; not headless CI')
class RecordingPanelTests(unittest.TestCase):
    def test_panel_records_pointer_and_virtual_controller_controls(self):
        import tkinter as tk
        game = load('game_test_panel', HERE / 'game-test.py')
        fixture = load('game_test_panel_fixture', HERE / 'tests/fixtures/offline_game.py')
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            mapping = game.StateMap(fixture.prepare(directory / 'fixture'))
            backend = fixture.App(SimpleNamespace(fixture_fault=None), mapping, directory, time.monotonic() + 10)
            recorder = game.Recorder(backend, mapping, directory, {}, time.monotonic() + 10)
            root = tk.Tk()
            def buttons(widget):
                result = []
                for child in widget.winfo_children():
                    if isinstance(child, tk.Button):
                        result.append(child)
                    result.extend(buttons(child))
                return result
            def drive():
                canvas = next(child for child in root.winfo_children() if isinstance(child, tk.Canvas))
                controls = {widget.cget('text'): widget for widget in buttons(root)}
                commands = [lambda: controls['A'].event_generate('<ButtonPress-1>', x=2, y=2),
                            lambda: controls['A'].event_generate('<ButtonRelease-1>', x=2, y=2),
                            lambda: controls['→'].event_generate('<ButtonPress-1>', x=2, y=2),
                            lambda: controls['→'].event_generate('<ButtonRelease-1>', x=2, y=2),
                            lambda: canvas.event_generate('<ButtonPress-1>', x=160, y=180),
                            lambda: canvas.event_generate('<ButtonRelease-1>', x=160, y=180),
                            lambda: controls['Контрольная точка'].invoke(),
                            lambda: canvas.event_generate('<ButtonPress-1>', x=160, y=180),
                            lambda: canvas.event_generate('<ButtonRelease-1>', x=160, y=180),
                            lambda: controls['Завершить'].invoke()]
                for index, command in enumerate(commands):
                    root.after(80 * index, command)
            root.after(250, drive)
            root.after(7000, root.destroy)
            with patch.object(tk, 'Tk', return_value=root):
                route = game.record_panel(recorder)
            frozen, _ = game.runner.load_map(route)
            self.assertEqual(backend.state, 'pause')
            events = frozen['steps'][1]['events']
            self.assertEqual([e['channel'] for e in events[:4]], ['gamepad'] * 4)
            self.assertEqual(events[2]['data']['x'], 32767)
            self.assertEqual(events[3]['data']['x'], 0)
            self.assertEqual([e['data']['phase'] for e in events[4:]], ['down', 'up'])


if __name__ == '__main__':
    unittest.main()
