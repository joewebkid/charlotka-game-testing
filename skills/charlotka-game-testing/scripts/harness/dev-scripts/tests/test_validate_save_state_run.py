import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "validator", Path(__file__).resolve().parents[1] / "validate-save-state-run.py")
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)


class RunEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        stages = ["capture", "restore", "roundtrip"]
        (self.root / "report.json").write_text(json.dumps({"stages": [
            {"stage": name, "result": "snapshot-written"} for name in stages]}))
        for name, state in zip(stages, ["state.bin", "recaptured.bin", "roundtrip.bin"]):
            (self.root / state).write_bytes(b"fixture" * 10)
            (self.root / f"{name}.stdout.log").write_text("")
            (self.root / f"{name}.stderr.log").write_text(
                "Save-state capture 1 completed (70 bytes, core format v25)\n" +
                ("Restored execution state from fixture\n" if name != "capture" else "") +
                "Captured presented Core Animation frame to fixture (2x1 PPM).\n")
            (self.root / f"{name}.ppm").write_bytes(b"P6 2 1 255\n" + bytes(range(6)))

    def test_complete(self):
        result = VALIDATOR.validate(self.root)
        self.assertEqual(result["result"], "desktop-roundtrip-passed")
        self.assertFalse(result["stages"][0]["frame"]["uniform_pixels"])
        self.assertTrue(result["same_presented_frame"])

    def test_mixed_frame_sources_do_not_claim_identical_presented_frame(self):
        with (self.root / "capture.stderr.log").open("a") as log:
            log.write("Captured submitted EAGL renderbuffer to fixture (2x1 PPM).\n")
        result = VALIDATOR.validate(self.root)
        self.assertEqual(result["stages"][0]["frame_source"], "eagl-renderbuffer")
        self.assertFalse(result["same_presented_frame"])

    def test_missing_frame_source_not_success(self):
        (self.root / "restore.stderr.log").write_text(
            "Save-state capture 1 completed (70 bytes)\nRestored execution state from fixture\n")
        with self.assertRaises(ValueError):
            VALIDATOR.validate(self.root)

    def test_android_and_native_core_format_stay_synchronized(self):
        import re
        if not os.environ.get('CHARLOTKA_PROJECT_ROOT'):
            self.skipTest('source synchronization requires an explicit emulator checkout')
        repo = Path(os.environ['CHARLOTKA_PROJECT_ROOT'])
        native = (repo / "src/save_state.rs").read_text(encoding="utf-8")
        android = (repo / "android/app/src/main/java/org/superduper/ExperimentalSaveStateStore.kt").read_text(encoding="utf-8")
        rust_version = re.findall(r"const CORE_FORMAT_VERSION: u32 = (\d+);", native)
        kotlin_version = re.findall(r"const val CORE_FORMAT_VERSION = (\d+)", android)
        self.assertEqual(len(rust_version), 1)
        self.assertEqual(rust_version, kotlin_version)

    def test_file_without_completion_not_success(self):
        (self.root / "capture.stderr.log").write_text("")
        with self.assertRaises(ValueError):
            VALIDATOR.validate(self.root)

    def test_missing_restore_not_success(self):
        (self.root / "restore.stderr.log").write_text("Save-state capture 1 completed (70 bytes)\n")
        with self.assertRaises(ValueError):
            VALIDATOR.validate(self.root)

    def test_incomplete_frame(self):
        (self.root / "roundtrip.ppm").write_bytes(b"P6 2 1 255\n\0")
        with self.assertRaises(ValueError):
            VALIDATOR.validate(self.root)

    def test_crash_after_capture_not_success(self):
        with (self.root / "restore.stderr.log").open("a") as log:
            log.write("thread 'main' panicked at failure\n")
        with self.assertRaises(ValueError):
            VALIDATOR.validate(self.root)

    def test_uniform_colored_frame_marked_not_game_acceptance(self):
        (self.root / "restore.ppm").write_bytes(b"P6 2 1 255\n" + bytes([255, 0, 0]) * 2)
        result = VALIDATOR.validate(self.root)
        self.assertTrue(result["stages"][1]["frame"]["uniform_pixels"])


if __name__ == "__main__":
    unittest.main()
