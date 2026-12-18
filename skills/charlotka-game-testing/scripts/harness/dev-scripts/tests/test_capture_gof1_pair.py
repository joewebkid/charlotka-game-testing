import importlib.util
import base64
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "capture-gof1-pair.py"
spec = importlib.util.spec_from_file_location("capture_pair", MODULE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aNnUAAAAASUVORK5CYII=')


class CapturePairTests(unittest.TestCase):
    def test_empty_error_or_truncated_screenshot_cannot_pass(self):
        adb = SimpleNamespace(run=lambda *_: SimpleNamespace(stdout=PNG))
        self.assertEqual(m.screenshot(adb), PNG)
        for body in (b"", b"screencap failed", PNG[:-1]):
            adb = SimpleNamespace(run=lambda *_, body=body: SimpleNamespace(stdout=body))
            with self.assertRaises(ValueError): m.screenshot(adb)
    def test_raw_transport_preserves_binary_and_remote_status(self):
        body = b"\x00\xff\r\n\nCAPTURE_other:0\x03"
        for status in (0, 1, 255):
            with self.subTest(status=status), patch.object(m.uuid, "uuid4", return_value=SimpleNamespace(hex="fixed")):
                result = SimpleNamespace(stdout=body + b"\nCAPTURE_fixed:" + str(status).encode(), stderr=b"", returncode=0)
                with patch.object(m.subprocess, "run", return_value=result) as run:
                    actual = m.Adb("adb", "serial").app_file("files/request", check=False)
                    self.assertEqual((actual.stdout, actual.returncode), (body, status))
                    args = run.call_args.args[0]
                    self.assertEqual(args[:4], ["adb", "-s", "serial", "exec-out"])
                    self.assertIn("run-as " + m.PACKAGE, args[4])
        for raw in (b"", body, body + b"\nCAPTURE_fixed:256", body + b"\nCAPTURE_fixed:0garbage"):
            with patch.object(m.uuid, "uuid4", return_value=SimpleNamespace(hex="fixed")), \
                 patch.object(m.subprocess, "run", return_value=SimpleNamespace(stdout=raw, stderr=b"", returncode=0)):
                with self.assertRaises(RuntimeError): m.Adb("adb", "serial").options()
        with patch.object(m.uuid, "uuid4", return_value=SimpleNamespace(hex="fixed")), \
             patch.object(m.subprocess, "run", return_value=SimpleNamespace(stdout=b"\nCAPTURE_fixed:1", stderr=b"", returncode=0)):
            with self.assertRaises(RuntimeError): m.Adb("adb", "serial").app_file("missing")

    def test_missing_profile_uses_only_verified_embedded_default(self):
        original = b"\xef\xbb\xbfother: --keep\r\n"
        defaults = ("other: ignored\n" + m.BUNDLE + ": --landscape-right --force-composition\n").encode()
        actual = m.direct_options(original, defaults)
        self.assertTrue(actual.startswith(original))
        self.assertIn(b"--landscape-right", actual)
        self.assertNotIn(b"--force-composition", actual)
        for wrong in (b"other: x", defaults + defaults):
            with self.assertRaises(ValueError): m.direct_options(original, wrong)
    def test_only_one_game_workaround_changes_and_bom_crlf_survive(self):
        before = b"\xef\xbb\xbfother: --force-composition\r\n" + m.BUNDLE.encode() + b": --preferred-languages=en --force-composition\r\n"
        after = m.direct_options(before)
        self.assertTrue(after.startswith(b"\xef\xbb\xbfother: --force-composition\r\n"))
        self.assertTrue(after.endswith(b"--preferred-languages=en \r\n"))
        self.assertEqual(m.direct_options(after), after)

    def test_missing_duplicate_or_invalid_utf8_options_are_rejected(self):
        for data in [b"other: flags", (m.BUNDLE + ": a\n" + m.BUNDLE + ": b").encode(), b"\xff"]:
            with self.assertRaises(ValueError):
                m.direct_options(data)

    def pair(self):
        capture_id = "test-1"
        data = b"P6\n1 1\n255\n\x00\x01\x02"
        files, manifest = {}, {"schemaVersion": 1, "captureProtocol": "paired-es1-v1", "id": capture_id, "frameId": 7, "route": "direct-es1"}
        for stage in ("guest", "host"):
            name = f"gof1-capture.{capture_id}.{stage}.ppm"
            files[name] = data
            manifest[stage] = {"fileName": name, "sha256": m.sha(data), "width": 1, "height": 1}
        return capture_id, files, manifest

    def test_state_report_matches_exact_frame_and_filename(self):
        capture_id, _, manifest = self.pair()
        manifest['stateFile'] = f'gof1-capture.{capture_id}.state.json'
        state = dict(schemaVersion=1, captureProtocol='paired-es1-v1', id=capture_id,
                     frameId=7, route='direct-es1', presentState=dict(before={}, after={}, diff={}))
        m.validate_state(json.dumps(state).encode(), manifest, capture_id)
        for bad in (b'', b'{', json.dumps({**state, 'id': 'wrong'}).encode(),
                    json.dumps({**state, 'frameId': 8}).encode(),
                    json.dumps({**state, 'presentState': {}}).encode()):
            with self.assertRaises((ValueError, KeyError)): m.validate_state(bad, manifest, capture_id)
        manifest['stateFile'] = '../other'
        with self.assertRaises(ValueError): m.validate_state(json.dumps(state).encode(), manifest, capture_id)

    def test_complete_matching_pair_is_accepted(self):
        capture_id, files, manifest = self.pair()
        m.validate_pair(manifest, files, capture_id)

    def test_truncated_wrong_hash_path_route_frame_or_id_cannot_pass(self):
        for change in ("truncated", "hash", "path", "route", "frame", "id"):
            capture_id, files, manifest = self.pair()
            if change == "truncated":
                files[manifest["guest"]["fileName"]] = b"P6\n1 1\n255\n"
                manifest["guest"]["sha256"] = m.sha(files[manifest["guest"]["fileName"]])
            elif change == "hash": manifest["host"]["sha256"] = "0" * 64
            elif change == "path": manifest["guest"]["fileName"] = "../outside.ppm"
            elif change == "route": manifest["route"] = "composition"
            elif change == "frame": manifest["frameId"] = 0
            elif change == "id": manifest["id"] = "another"
            with self.subTest(change=change), self.assertRaises(ValueError):
                m.validate_pair(manifest, files, capture_id)

    def test_game_identity_is_exact(self):
        game = {"bundle_id": m.BUNDLE, "version": "1.1.5", "content_hash": m.IPA_SHA, "id": "test"}
        def index(games):
            return '<map><string name="entries">' + json.dumps(games).replace('"', '&quot;') + '</string></map>'
        self.assertEqual(m.find_game(index([game]))["id"], "test")
        for games in ([], [game, game], [{**game, "content_hash": "wrong"}]):
            with self.assertRaises(ValueError): m.find_game(index(games))

    def test_full_pair_and_timeout_cleanup_without_a_phone(self):
        original = (m.BUNDLE + ": --force-composition\n").encode()
        for timeout, missing in ((False, False), (True, False), (False, True), (True, True)):
            original = b"other: --keep\r\n" if missing else (m.BUNDLE + ": --force-composition\n").encode()
            with self.subTest(timeout=timeout), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                apk = root / "capture.apk"
                apk.write_bytes(b"test package")
                if missing:
                    with m.zipfile.ZipFile(apk, "w") as archive:
                        archive.writestr("assets/superduper_default_options.txt", m.BUNDLE + ": --landscape-right\n")
                digest = m.sha(apk.read_bytes())
                package = root / "package.json"
                package.write_text(json.dumps({"apkFile": apk.name, "package": m.PACKAGE,
                    "captureProtocol": "paired-es1-v1", "apkSha256": digest}), encoding="utf-8")
                capture_id, files, manifest = self.pair()
                class FakeAdb:
                    live = original
                    staged = original
                    pending = None
                    def __init__(self, *_): pass
                    def run(self, *args, **_):
                        body = b""
                        if args[:3] == ("shell", "pm", "path"): body = b"package:/data/app/test/base.apk\n"
                        elif args[:2] == ("shell", "sha256sum"): body = digest.encode()
                        elif args[:4] == ("shell", "-T", "cat", m.OPTIONS): body = FakeAdb.live
                        elif args[0] == "push": FakeAdb.staged = Path(args[1]).read_bytes()
                        elif args[:2] == ("shell", "mv"): FakeAdb.live = FakeAdb.staged
                        elif args[:3] == ("shell", "dumpsys", "window"): body = b"mCurrentFocus org.superduper.debug/EmulatorActivity"
                        elif args[:3] == ("exec-out", "screencap", "-p"): body = PNG
                        elif len(args) == 2 and args[0] == "shell" and "printf" in args[1]:
                            self.assert_atomic = " && mv " in args[1]
                            if not self.assert_atomic: raise AssertionError("marker not atomic")
                            FakeAdb.pending = ("paired-es1 " + capture_id).encode() if timeout else None
                        elif args[:4] == ("shell", "run-as", m.PACKAGE, "rm") and "files/gof1-capture.request" in args:
                            FakeAdb.pending = None
                        return SimpleNamespace(stdout=body, returncode=0)
                    def options(self): return FakeAdb.live
                    publish_options = m.Adb.publish_options
                    def app_file(self, path, **_):
                        if path == "shared_prefs/games.xml":
                            game = {"bundle_id": m.BUNDLE, "version": "1.1.5", "content_hash": m.IPA_SHA,
                                "id": "2ded04c8-7ddf-4f8d-8277-05414b31b57e"}
                            body = ('<map><string name="entries">' + json.dumps([game]) + '</string></map>').encode()
                        elif path == "files/gof1-capture.request":
                            return SimpleNamespace(stdout=FakeAdb.pending or b"", returncode=0 if FakeAdb.pending else 1)
                        elif path.endswith(".error.json"): return SimpleNamespace(stdout=b"", returncode=1)
                        elif path == f"files/gof1-capture.{capture_id}.json": body = json.dumps(manifest).encode()
                        else: body = files[Path(path).name]
                        return SimpleNamespace(stdout=body, returncode=0)
                args = SimpleNamespace(package=package, adb="not executed", serial="test", output=root / "results", timeout=1)
                with patch.object(m, "Adb", FakeAdb), patch("builtins.input", return_value=""), \
                        patch.object(m.time, "strftime", return_value="test"), \
                        patch.object(m.uuid, "uuid4", return_value=SimpleNamespace(hex="1")):
                    if timeout:
                        # Avoid waiting; first call sets deadline, second is past it.
                        with patch.object(m.time, "monotonic", side_effect=[0, 2]):
                            with self.assertRaises(TimeoutError): m.collect(args)
                    else: m.collect(args)
                self.assertEqual(FakeAdb.live, original)
                self.assertIsNone(FakeAdb.pending)
                self.assertEqual(len(list((root / "results").glob("*/session.json"))), 0 if timeout else 1)

    def test_cancel_and_partial_push_restore_original_options_without_a_phone(self):
        original = (m.BUNDLE + ": --force-composition\nother: --flag\n").encode()
        for failure in ("cancel", "partial-push", "concurrent-edit"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                apk = root / "capture.apk"
                apk.write_bytes(b"test package")
                digest = m.sha(apk.read_bytes())
                package = root / "package.json"
                package.write_text(json.dumps({"apkFile": apk.name, "package": m.PACKAGE,
                    "captureProtocol": "paired-es1-v1", "apkSha256": digest}), encoding="utf-8")
                class FakeAdb:
                    live_options = original
                    pushes = 0
                    def __init__(self, *_): pass
                    staged = original
                    def run(self, *args, **_):
                        if args[:3] == ("shell", "pm", "path"):
                            return SimpleNamespace(stdout=b"package:/data/app/test/base.apk\n", returncode=0)
                        if args[:2] == ("shell", "sha256sum"):
                            return SimpleNamespace(stdout=(digest + "  base.apk\n").encode(), returncode=0)
                        if args[:4] == ("shell", "-T", "cat", m.OPTIONS):
                            return SimpleNamespace(stdout=FakeAdb.live_options, returncode=0)
                        if args[0] == "push":
                            FakeAdb.staged = Path(args[1]).read_bytes()
                            FakeAdb.pushes += 1
                            if failure == "partial-push" and FakeAdb.pushes == 1:
                                raise RuntimeError("connection failed after partial push")
                        if args[:2] == ("shell", "mv"):
                            FakeAdb.live_options = FakeAdb.staged
                        return SimpleNamespace(stdout=b"", returncode=0)
                    def options(self): return FakeAdb.live_options
                    publish_options = m.Adb.publish_options
                    def app_file(self, path, **_):
                        if path == "files/gof1-capture.request":
                            return SimpleNamespace(stdout=b"", returncode=1)
                        game = {"bundle_id": m.BUNDLE, "version": "1.1.5", "content_hash": m.IPA_SHA,
                            "id": "2ded04c8-7ddf-4f8d-8277-05414b31b57e"}
                        xml = '<map><string name="entries">' + json.dumps([game]).replace('"', '&quot;') + '</string></map>'
                        return SimpleNamespace(stdout=xml.encode(), returncode=0)
                args = SimpleNamespace(package=package, adb="not executed", serial="test", output=root / "results", timeout=1)
                def interrupt(_):
                    if failure == "concurrent-edit":
                        FakeAdb.live_options = b"other editor's settings"
                    raise RuntimeError("cancelled")
                with patch.object(m, "Adb", FakeAdb), patch("builtins.input", side_effect=interrupt):
                    with self.assertRaises(RuntimeError): m.collect(args)
                conflict = failure == "concurrent-edit"
                self.assertEqual(FakeAdb.live_options, b"other editor's settings" if conflict else original)
                self.assertEqual(FakeAdb.pushes, 1 if conflict else 2)
                restored = list((root / "results").glob("*/options-restored.sha256"))
                self.assertEqual(len(restored), 0 if conflict else 1)
                if not conflict: self.assertEqual(restored[0].read_text(), m.sha(original))


if __name__ == "__main__":
    unittest.main()
