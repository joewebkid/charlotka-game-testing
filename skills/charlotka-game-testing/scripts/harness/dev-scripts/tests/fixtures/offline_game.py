"""Artificial three-screen app for runner contracts; never compatibility evidence."""
import json
from pathlib import Path
import time

from PIL import Image, ImageDraw

COLORS = {'menu': '#203c60', 'flight': '#124b32', 'pause': '#704321'}


def image(state):
    frame = Image.new('RGB', (320, 480), COLORS.get(state, '#990099'))
    drawing = ImageDraw.Draw(frame)
    drawing.text((20, 30), state, fill='white')
    drawing.rectangle((100, 150, 220, 210), outline='white', width=3)
    return frame


def prepare(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for state in COLORS:
        image(state).save(directory / (state + '.png'))
    data = {'ui_map_version': 1, 'app': {'bundle_identifier': 'fixture.offline', 'version': '1'},
            'window': {'width': 320, 'height': 480}, 'start': 'menu', 'goal': 'pause',
            'states': {state: {'reference': state + '.png', 'threshold': 0, 'timeout_seconds': .3} for state in COLORS},
            'actions': [
                {'id': 'miss', 'action': 'tap', 'at': [10, 10], 'on': ['menu'], 'settle_ms': 0},
                {'id': 'play', 'action': 'tap', 'at': [160, 180], 'on': ['menu'], 'settle_ms': 0},
                {'id': 'pause', 'action': 'tap', 'at': [160, 180], 'on': ['flight'], 'settle_ms': 0}]}
    path = directory / 'ui-map.json'
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    events = []
    for _ in range(2):
        events.extend([{'at_ms': 0, 'channel': 'pointer', 'data': {'phase': 'down', 'x': 160, 'y': 180}},
                       {'at_ms': 20, 'channel': 'pointer', 'data': {'phase': 'up', 'x': 160, 'y': 180}}, {'checkpoint': True}])
    (directory / 'events.jsonl').write_text('\n'.join(json.dumps(e) for e in events) + '\n', encoding='utf-8')
    return path


class App:
    def __init__(self, args, mapping, directory, deadline):
        self.state = mapping.start
        self.deadline = deadline
        self.fault = args.fixture_fault
        self.directory = directory
        self.identity = {'identifier': mapping.data['app']['bundle_identifier'], 'fixture': True}
        self.down = set()

    def check(self, deadline):
        if time.monotonic() >= min(self.deadline, deadline):
            raise TimeoutError('fixture step/total timeout')

    def frame(self, deadline):
        self.check(deadline)
        return image(self.state)

    def tap(self, x, y):
        if self.fault == 'crash':
            raise OSError('synthetic transport crash')
        if self.fault == 'unknown':
            self.state = 'unknown'
        elif self.fault == 'blocked' or self.fault == 'verification' and self.directory.name == 'verification':
            pass
        elif 100 <= x <= 220 and 150 <= y <= 210:
            self.state = {'menu': 'flight', 'flight': 'pause', 'pause': 'flight'}[self.state]

    def event(self, event):
        data = event['data']
        if event['channel'] == 'pointer':
            finger = data.get('finger', 0)
            if data['phase'] == 'down':
                self.down.add(finger)
            elif data['phase'] == 'up' and finger in self.down:
                self.down.remove(finger)
                self.tap(data['x'], data['y'])

    def act(self, step):
        if step['action'] == 'tap':
            self.tap(*step['at'])
        elif step['action'] == 'events':
            began = time.monotonic()
            for event in step['events']:
                while time.monotonic() < began + event['at_ms'] / 1000:
                    self.check(self.deadline)
                    time.sleep(.002)
                self.event(event)

    def close(self):
        pass


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    print(prepare(parser.parse_args().out))
