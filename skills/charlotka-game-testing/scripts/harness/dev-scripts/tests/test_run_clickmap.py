import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


spec = importlib.util.spec_from_file_location(
    "run_clickmap", Path(__file__).resolve().parents[1] / "run-clickmap.py"
)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class ClickmapReportTests(unittest.TestCase):
    def test_verified_final_step_does_not_hide_unverified_intermediate_step(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            args = SimpleNamespace(timeout=10, map=directory / 'map.json', app=directory / 'Mock.app',
                                   exe=directory / 'mock.exe', sandbox=None)
            args.exe.touch()
            route = {'window': {'width': 320, 'height': 480}, 'app': {'bundle_identifier': 'fixture'},
                     'steps': [{'id': 'unverified', 'action': 'wait'}, {'id': 'verified', 'action': 'wait'}]}
            process = Mock(poll=Mock(return_value=None))
            replay = Mock(last_frame=None)
            with (patch.object(runner, 'load_map', return_value=(route, {'verified': object()})),
                  patch.object(runner, 'stage_runtime'),
                  patch.object(runner, 'identify', return_value={'identifier': 'fixture'}),
                  patch.object(runner.subprocess, 'Popen', return_value=process),
                  patch.object(runner, 'Replay', return_value=replay),
                  contextlib.redirect_stdout(io.StringIO())):
                code = runner.run(args, directory)
            report = json.loads((directory / 'report.json').read_text())
            self.assertEqual(code, runner.EXIT_CODES['needs_review'])
            self.assertEqual(report['last_verified_step'], 'verified')

    def test_guest_failure_report_overrides_zero_process_exit(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            route = runner.ROOT / "dev-docs/clickmaps/test-app-calayer.json"
            args = SimpleNamespace(timeout=10, map=route, app=directory / "Mock.app",
                                   exe=directory / "mock.exe", sandbox=None)
            args.exe.touch()
            app = {"identifier": "com.yourcompany.TestApp", "version": "1.0"}

            def launch(*args, **kwargs):
                diagnostics = directory / "superduper_diagnostics"
                diagnostics.mkdir()
                (diagnostics / "guest-failure-1.json").write_text(json.dumps({
                    "bundleId": app["identifier"],
                    "kind": "guest-fatal-error",
                    "message": "The guest called abort()",
                }), encoding="utf-8")
                return Mock(poll=Mock(return_value=0))

            with (patch.object(runner, "stage_runtime"),
                  patch.object(runner, "identify", return_value=app),
                  patch.object(runner.subprocess, "Popen", side_effect=launch),
                  contextlib.redirect_stdout(io.StringIO())):
                code = runner.run(args, directory)

            report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(code, runner.EXIT_CODES["crashed"])
            self.assertEqual(report["status"], "crashed")
            self.assertEqual(report["exit_code"], 0)
            self.assertEqual(report["detail"], "The guest called abort()")
            self.assertEqual(report["steps"][0]["status"], "crashed")


if __name__ == "__main__":
    unittest.main()
