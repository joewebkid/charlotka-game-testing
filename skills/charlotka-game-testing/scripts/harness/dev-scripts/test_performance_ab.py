import json
from pathlib import Path
import tempfile
import unittest
import performance_ab as ab


def fixture(values, epoch=7):
    window = values[-2048:]
    summary = dict(schema=1, kind="summary", epoch=epoch, enabled=True, elapsed_ns=1,
                   total=len(values), retained=len(window), new=len(values), lost=0, clamped=0,
                   window_us=sum(window), phases={})
    summary.update({f"p{p}_us": ab.percentile(window, p) for p in (50, 95, 99)})
    frames = dict(schema=1, kind="frames", epoch=epoch, first_seq=1, us=values)
    return "\n".join(json.dumps(item, separators=(",", ":")) for item in (summary, frames))


class HarnessTests(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(ab.percentile(list(range(1, 101)), 99), 99)
        self.assertEqual(ab.percentile([1, 8], 50), 1)

    def test_complete_capture_matches_raw_percentiles(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            path.write_text(fixture([10_000] * 100), encoding="utf-8")
            values, _ = ab.read_run(path, 7)
            self.assertEqual(ab.summarize(values, 0.2, 0.5)["samples"], 50)

    def test_rejects_gap_truncation_loss_wrong_epoch_and_short_run(self):
        base = fixture([10_000] * 100)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            for corrupt in (base.replace('"first_seq":1', '"first_seq":2'),
                            base[:-3], base.replace('"lost":0', '"lost":1'),
                            base.replace('"p99_us":10000', '"p99_us":99')):
                path.write_text(corrupt, encoding="utf-8")
                with self.assertRaises(ValueError):
                    ab.read_run(path, 7)
            path.write_text(base, encoding="utf-8")
            with self.assertRaises(ValueError):
                ab.read_run(path, 8)
            with self.assertRaises(ValueError):
                ab.summarize([10_000] * 100, 0, 900)

    def test_matched_metadata_and_direction_of_delta(self):
        meta = {field: "same" for field in ab.MATCH}
        meta.update(epoch=7, ipa_sha256="a" * 64, build_sha256="b" * 64, source_manifest_sha256="c" * 64,
                    variant="release", run_id="synthetic")
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder) / "a.jsonl", Path(folder) / "b.jsonl"
            a.write_text(fixture([20_000] * 100), encoding="utf-8")
            b.write_text(fixture([10_000] * 200), encoding="utf-8")
            report = ab.compare(a, b, meta, meta, 0, 1)
            self.assertEqual(report["delta_percent_b_vs_a"]["p99_us"], -50)
            with self.assertRaises(ValueError):
                ab.compare(a, b, meta, dict(meta, scene="different"), 0, 1)

    def test_capture_timeout_only_runs_explicit_logcat(self):
        from unittest.mock import patch
        import subprocess
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "capture.jsonl"
            argv = ["performance_ab.py", "capture", "--serial", "TEST-DEVICE", "--pid", "123",
                    "--seconds", "1", "--output", str(output)]
            with patch("sys.argv", argv), patch.object(ab.subprocess, "run") as run:
                run.side_effect = subprocess.TimeoutExpired("adb", 1)
                ab.main()
                self.assertEqual(run.call_args.args[0], ["adb", "-s", "TEST-DEVICE", "logcat",
                    "--pid=123", "-v", "raw", "-T", "1", "-s", "SuperDuperPerf:I"])
                self.assertEqual(run.call_args.kwargs["timeout"], 1)
            self.assertTrue(output.exists())


if __name__ == "__main__":
    unittest.main()
