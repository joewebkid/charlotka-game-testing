"""Verify diagnostic grouping, evidence locations and the command-line tool."""
import hashlib
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


TOOL = Path(__file__).resolve().parents[1] / "compare-runtime-logs.py"


class RuntimeLogComparison(unittest.TestCase):
    def compare(self, first, second):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "first.log"
            right = root / "second.log"
            out = root / "report"
            left.write_bytes(first)
            right.write_bytes(second)
            command = [sys.executable, str(TOOL), str(left), str(right), "--out", str(out)]
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            data = json.loads((out / "log-comparison.json").read_text(encoding="utf-8"))
            report = (out / "log-comparison.md").read_text(encoding="utf-8")
            return data, report, result.stdout

    def test_android_pids_and_utf16_vary_but_original_line_numbers_remain(self):
        left_message = (
            "11-23 16:00:00.123  123  456 W SDL     : superduper::dyld: "
            "Warning: call to unimplemented function _foo at 0x540c4; installing return-0 stub"
        )
        right_message = (
            "W/SDL     ( 987): superduper::dyld: "
            "Warning: call to unimplemented function _foo at 0x68144; installing return-0 stub"
        )
        raw = ("--------- beginning of main\r\n" + left_message + "\r\n").encode("utf-16")
        data, report, stdout = self.compare(raw, (right_message + "\n" + right_message).encode())
        self.assertEqual(data["groups"], {"shared": 1, "only_first": 0, "only_second": 0})
        self.assertEqual(data["logs"][0]["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(data["logs"][0]["lines"], 2)
        groups = data["logs"][0]["diagnostics"]
        key = next(iter(groups))
        self.assertIn("_foo at <address>", key)
        self.assertEqual(groups[key], [{"line": 2, "text": left_message}])
        self.assertEqual(len(data["logs"][1]["diagnostics"][key]), 2)
        self.assertIn("| 1 (2) | 2 (1) |", report)
        self.assertIn("not calls", report)
        self.assertIn("1 shared", stdout)

    def test_gl_codes_invalid_receivers_and_null_page_offsets_stay_distinct(self):
        messages = [
            "Warning: GL error (0x0500)",
            "WARNING: invalid receiver (0xdeadbeef)",
            "touchHLE::mem: NULL-PAGE READ at 0x00000004 (size: 0x4) (unique sites logged: 1/9)",
            "touchHLE::mem: further NULL-PAGE warnings silenced after 9 unique sites",
        ]
        left = "\n".join(messages + ["Optional feature is unavailable", "Init done"]).encode()
        right = "\n".join(
            m.replace("0x0500", "0x0501")
            .replace("0xdeadbeef", "0xdeadbeee")
            .replace("0x00000004", "0x00000008")
            .replace("1/9", "2/9")
            for m in messages
        ).encode()
        data, _, _ = self.compare(left, right)
        self.assertEqual(data["groups"], {"shared": 1, "only_first": 3, "only_second": 3})
        self.assertEqual(len(data["logs"][0]["diagnostics"]), 4)
        self.assertTrue(any("unique sites logged: <limit>" in k for k in data["logs"][1]["diagnostics"]))

    def test_panic_and_severity_are_counted_without_double_counting_recap(self):
        log = (
            "Super Duper crashed: device disconnected\n"
            "thread 'main' panicked at src/example.rs:42:9:\n"
            "(panic is followed by state immediately after panic)\n"
            "11-26 15:17:01.256  10  11 E Renderer: GPU reset\n"
        ).encode()
        data, _, _ = self.compare(log, b"")
        self.assertEqual(data["groups"], {"shared": 0, "only_first": 3, "only_second": 0})

    def test_existing_output_and_missing_input_leave_evidence_unchanged(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "first.log"
            first.write_bytes(b"Warning: original")
            out = root / "existing"
            out.mkdir()
            report = out / "log-comparison.md"
            report.write_bytes(b"previous report")
            cmd = [sys.executable, str(TOOL), str(first)]
            result = subprocess.run(
                cmd + [str(first), "--out", str(out)], capture_output=True
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(report.read_bytes(), b"previous report")
            new_out = root / "new"
            missing = subprocess.run(
                cmd + [str(root / "missing.log"), "--out", str(new_out)], capture_output=True
            )
            self.assertEqual(missing.returncode, 2)
            self.assertFalse(new_out.exists())
            self.assertEqual(first.read_bytes(), b"Warning: original")


if __name__ == "__main__":
    unittest.main()
