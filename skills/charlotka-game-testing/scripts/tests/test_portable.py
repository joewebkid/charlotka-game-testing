import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), SCRIPTS / (name + '.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


evidence, pair, gates, launcher = (load(n) for n in ('evidence', 'paired-frame', 'core-gates', 'testing'))


class PortableTests(unittest.TestCase):
    def test_selected_screenshot_is_linked_and_app_is_only_hashed(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'input'
            source.mkdir()
            Image.new('RGB', (12, 9)).save(source / 'scene.png')
            (source / 'report.json').write_text('{}')
            (source / 'ignored.log').write_text('must not be copied')
            app = root / 'private.ipa'
            app.write_bytes(b'local identity')
            data = evidence.collect(source, root / 'bundle', ['report.json', 'scene.png'], app=app)
            self.assertEqual(data['screenshots'], ['files/scene.png'])
            self.assertEqual(data['files'][1]['image'], {'width': 12, 'height': 9})
            self.assertFalse((root / 'bundle/files/ignored.log').exists())
            self.assertFalse((root / 'bundle/private.ipa').exists())
            self.assertEqual(data['privacy'], 'PRIVATE_UNREVIEWED')
            self.assertEqual(evidence.sha(app), data['identities']['app']['sha256'])

    def test_evidence_rejects_escape_duplicate_binary_and_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'ok.json').write_text('{}')
            (root / 'no.ipa').write_bytes(b'not exported')
            for names in (['../escape.json'], ['ok.json', 'ok.json'], ['no.ipa']):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    evidence.collect(root, root / 'out', names)
            self.assertFalse((root / 'out').exists())
            with self.assertRaises(ValueError):
                evidence.collect(root, root, ['ok.json'])

    def test_symlink_cannot_export_outside_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'private.json').write_text('{}')
            source = root / 'input'
            source.mkdir()
            try:
                (source / 'link.json').symlink_to(root / 'private.json')
            except OSError:
                self.skipTest('symlink creation unavailable')
            with self.assertRaises(ValueError):
                evidence.collect(source, root / 'out', ['link.json'])

    def make_pair(self, root, capture_id='test'):
        from PIL import Image
        output = root / 'frame.ppm'
        data = {'captureProtocol': 'paired-es1-v1', 'id': capture_id, 'frameId': 4,
                'route': 'direct-es1', 'hostErrorsBeforeRead': []}
        for kind in ('guest', 'host'):
            name = f'frame.{capture_id}.{kind}.ppm'
            Image.new('RGB', (4, 3)).save(root / name)
            data[kind] = {'fileName': name, 'width': 4, 'height': 3,
                          'sha256': pair.digest(root / name)}
        manifest = root / f'frame.{capture_id}.json'
        manifest.write_text(json.dumps(data))
        return manifest, output, data

    def test_pair_rejects_wrong_hash_identity_and_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest, output, data = self.make_pair(root)
            self.assertEqual(pair.validate(manifest, output, 'test')[0]['frameId'], 4)
            for field, value in (('id', 'other'), ('route', 'compositor')):
                broken = {**data, field: value}
                manifest.write_text(json.dumps(broken))
                with self.assertRaises(ValueError):
                    pair.validate(manifest, output, 'test')
            data['guest']['fileName'] = '../outside.ppm'
            manifest.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                pair.validate(manifest, output, 'test')
            data['guest']['fileName'] = 'frame.test.guest.ppm'
            data['host']['sha256'] = '0' * 64
            manifest.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                pair.validate(manifest, output, 'test')

    def test_pair_capture_waits_and_creates_pngs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            request = root / 'request'
            failure = []
            def runtime():
                try:
                    deadline = time.monotonic() + 2
                    while not request.exists():
                        if time.monotonic() > deadline:
                            raise TimeoutError('marker missing')
                        time.sleep(.01)
                    self.assertEqual(request.read_text().strip(), 'paired-es1 test')
                    self.make_pair(root)
                except BaseException as error:
                    failure.append(error)
            thread = threading.Thread(target=runtime)
            thread.start()
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    pair.capture(request, root / 'frame.ppm', 'test', root / 'out', 2)
            finally:
                thread.join(3)
            self.assertFalse(failure)
            self.assertTrue((root / 'out/frame.test.host.png').is_file())
            self.assertTrue((root / 'out/frame.test.json').is_file())

    def test_capture_does_not_replace_pending_request_or_reuse_id(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            request = root / 'request'
            request.write_text('someone else')
            with self.assertRaises(FileExistsError):
                pair.capture(request, root / 'frame.ppm', 'new', root / 'out', 1)
            self.assertEqual(request.read_text(), 'someone else')
            self.make_pair(root)
            with self.assertRaises(ValueError):
                pair.capture(request, root / 'frame.ppm', 'test', root / 'out', 1)

    def test_core_gates_are_dry_run_and_serial(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'Cargo.toml').write_text('[package]\nname="fixture"')
            with patch.object(gates.subprocess, 'run') as command, contextlib.redirect_stdout(io.StringIO()):
                result = gates.run(root, root / 'cache', root / 'out', ['lib', 'arm32', 'arm64'])
            self.assertEqual(result, 0)
            command.assert_not_called()
            data = json.loads((root / 'out/gates.json').read_text())
            self.assertEqual([x['gate'] for x in data['gates']], ['lib', 'arm32', 'arm64'])
            self.assertFalse(data['executed'])
            for row in data['gates']:
                self.assertIn('--offline', row['command'])
                self.assertEqual(row['command'][row['command'].index('-j') + 1], '1')

    def test_core_stops_on_failure_and_arm64_drops_msvc_environment(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'Cargo.toml').write_text('fixture')
            with patch.dict(os.environ, {'ARM_INTERPRETER_INCLUDE': 'MSVC', 'ARM_INTERPRETER_CC': 'cl'}):
                with patch.object(gates.subprocess, 'run', return_value=SimpleNamespace(returncode=1)) as command:
                    result = gates.run(root, root / 'cache', root / 'out', ['arm64', 'lib'], execute=True)
            self.assertEqual(result, 1)
            self.assertEqual(command.call_count, 1)
            self.assertNotIn('ARM_INTERPRETER_INCLUDE', command.call_args.kwargs['env'])
            self.assertNotIn('ARM_INTERPRETER_CC', command.call_args.kwargs['env'])
            data = json.loads((root / 'out/gates.json').read_text())
            self.assertEqual(data['gates'][1]['status'], 'planned')

    def test_launcher_resolves_project_without_changing_cwd_or_caller_environment(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            before = Path.cwd()
            with patch.object(launcher.subprocess, 'call', return_value=0) as call:
                self.assertEqual(launcher.main(['--project-root', str(root), 'discover', '--help']), 0)
            self.assertEqual(Path.cwd(), before)
            self.assertEqual(call.call_args.kwargs['env']['CHARLOTKA_PROJECT_ROOT'], str(root.resolve()))
            self.assertTrue(call.call_args.args[0][1].endswith('discover-ui.py'))
            self.assertEqual(call.call_args.args[0][-1], '--help')

    def test_doctor_is_inventory_not_compatibility_verdict(self):
        with tempfile.TemporaryDirectory() as temp:
            report = launcher.doctor(Path(temp))
            self.assertFalse(report['checks']['project:Cargo.toml'])
            self.assertIn('not game acceptance', report['scope'])


if __name__ == '__main__':
    unittest.main()
