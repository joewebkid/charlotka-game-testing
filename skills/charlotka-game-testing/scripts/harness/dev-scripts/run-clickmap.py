#!/usr/bin/env python3
"""Replay a Windows Super Duper clickmap without using the desktop cursor."""

import argparse
import base64
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import importlib.util

from PIL import Image, ImageChops, ImageStat


ROOT = Path(os.environ.get("CHARLOTKA_PROJECT_ROOT", Path(__file__).resolve().parents[1])).resolve()
NO_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INPUT_ACTIONS = {"tap", "swipe", "type", "key", "events"}
EXIT_CODES = {"passed": 0, "needs_review": 2, "timeout": 3, "crashed": 4,
              "exited_early": 5, "error": 6, "cancelled": 130}


def vision_module():
    spec = importlib.util.spec_from_file_location('ui_vision', Path(__file__).with_name('ui-vision.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def frame_matches(current, reference, check, directory, deadline):
    size, box, expected, threshold = reference
    if current.size != size:
        return False, None
    if 'ocr_signature' in check or 'ocr_anchors' in check:
        vision = vision_module()
        lines = vision.read(current, directory, deadline, check.get('ocr_language', 'en-US'))
        if 'ocr_anchors' in check:
            return vision.anchors_match(check['ocr_anchors'], lines), None
        return vision.signature(lines) == check['ocr_signature'], None
    means = ImageStat.Stat(ImageChops.difference(expected, current.crop(box))).mean
    score = sum(means) / len(means)
    return score <= threshold, round(score, 3)


def write_atomic(path, data):
    staged = path.with_suffix(".next")
    staged.write_text(data, encoding="utf-8")
    for attempt in range(10):
        try:
            staged.replace(path)
            return
        except PermissionError:
            # A Windows reader may briefly hold report.json open.
            if attempt == 9:
                raise
            time.sleep(0.03)


def positive_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("timeout must be positive and finite")
    return seconds


def load_map(path):
    route = json.loads(path.read_text(encoding="utf-8-sig"))
    if route["clickmap_version"] != 1 or not route["steps"]:
        raise ValueError("expected clickmap version 1 with at least one step")
    if route.get("capture_source", "auto") not in {"auto", "eagl", "composition"}:
        raise ValueError("capture_source must be auto, eagl or composition")
    if route.get('capture_rotation', 0) not in (0, 90, 180, 270):
        raise ValueError('capture_rotation must be 0, 90, 180 or 270 clockwise degrees')
    width, height = (route["window"][axis] for axis in ("width", "height"))
    if any(type(size) is not int or size < 1 for size in (width, height)):
        raise ValueError("window width and height must be positive integers")
    names = set()
    references = {}
    for index, step in enumerate(route["steps"], 1):
        name = step.setdefault("id", f"step{index}")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError(f"invalid or duplicate step id {name!r}")
        names.add(name)
        action = step["action"]
        if action not in INPUT_ACTIONS | {"wait", "capture"}:
            raise ValueError(f"{name}: unsupported action {action!r}")
        if step.get("requires_save_state", "none") not in {"none", "present", "absent"}:
            raise ValueError(f"{name}: invalid requires_save_state")
        for field in {"tap": ("at",), "swipe": ("from_xy", "to_xy")}.get(action, ()):
            x, y = step[field]
            if not (type(x) is int and type(y) is int and 0 <= x < width and 0 <= y < height):
                raise ValueError(f"{name}: {field} is outside the recorded client area")
        if action == "key" and step["scancode"] not in (14, 28):
            raise ValueError(f"{name}: diagnostic keys support only Return (28) and Backspace (14)")
        if action == "type":
            value = step["text"]
            if not 1 <= len(value.encode("utf-8")) <= 256 or "\0" in value:
                raise ValueError(f"{name}: text must contain 1–256 UTF-8 bytes and no NUL")
        if action == "events":
            validate_events(step["events"], (width, height))
        defaults = route.get("defaults", {})
        for field, minimum in (("press_ms", 1), ("duration_ms", 1), ("settle_ms", 0)):
            value = step.get(field, defaults.get(field, minimum))
            if type(value) is not int or value < minimum:
                raise ValueError(f"{name}: {field} must be an integer >= {minimum}")
        if "checkpoint" in step:
            check = step["checkpoint"]
            if 'ocr_signature' in check:
                values = check['ocr_signature']
                if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v for v in values):
                    raise ValueError('OCR signature must be a nonempty list of strings')
            if 'ocr_anchors' in check:
                anchors = check['ocr_anchors']
                if not isinstance(anchors, list) or not anchors:
                    raise ValueError('OCR anchors must be a nonempty list')
                for anchor in anchors:
                    if not isinstance(anchor['text'], str) or not any(c.isalnum() for c in anchor['text']) or len(anchor['box']) != 4:
                        raise ValueError('OCR anchors need text and a four-coordinate box')
            template = (path.parent / check["reference"]).resolve()
            with Image.open(template) as image:
                for anchor in check.get('ocr_anchors', []):
                    coords = anchor['box']
                    if (any(type(v) not in (int, float) or not math.isfinite(v) for v in coords)
                            or not (0 <= coords[0] < coords[2] <= image.width and 0 <= coords[1] < coords[3] <= image.height)):
                        raise ValueError('OCR anchor box is outside the reference')
                box = tuple(check.get("crop", (0, 0, image.width, image.height)))
                left, top, right, bottom = box
                if (any(type(coord) is not int for coord in box)
                        or not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height)):
                    raise ValueError(f"{name}: checkpoint crop is outside its reference")
                threshold = float(check.get("threshold", 10))
                if not 0 <= threshold < 255:
                    raise ValueError(f"{name}: checkpoint threshold must be in [0, 255)")
                positive_seconds(check.get("timeout_seconds", 30))
                references[name] = (image.size, box, image.convert("RGB").crop(box), threshold)
    return route, references


def validate_events(events, size, require_released=True):
    if not isinstance(events, list) or not 1 <= len(events) <= 10000:
        raise ValueError("events must contain 1..10000 input events")
    previous = -1
    fingers, buttons, stick = set(), set(), (0, 0)
    for event in events:
        stamp = event["at_ms"]
        if type(stamp) is not int or not previous <= stamp <= 300000 or stamp < 0:
            raise ValueError("event times must be ordered integers in 0..300000 ms")
        previous = stamp
        data = event["data"]
        if event["channel"] == "pointer":
            if set(data) - {"phase", "x", "y", "finger"}:
                raise ValueError("recorded pointer events accept host coordinates and fingers only")
            phase, finger = data["phase"], data.get("finger", 0)
            if type(finger) is not int or not 0 <= finger <= 9:
                raise ValueError("finger must be in 0..9")
            x, y = data["x"], data["y"]
            if any(type(v) not in (int, float) or not math.isfinite(v) for v in (x, y)):
                raise ValueError("pointer coordinates must be finite")
            if not (0 <= x < size[0] and 0 <= y < size[1]):
                raise ValueError("pointer event is outside the recorded client area")
            if phase == "down" and finger not in fingers:
                fingers.add(finger)
            elif phase in {"move", "up"} and finger in fingers:
                if phase == "up":
                    fingers.remove(finger)
            else:
                raise ValueError("unbalanced pointer phases")
        elif event["channel"] == "gamepad":
            if data.get("action") == "button" and set(data) == {"action", "button", "pressed"}:
                button, pressed = data["button"], data["pressed"]
                if type(button) is not int or not 0 <= button < 15 or type(pressed) is not bool:
                    raise ValueError("invalid gamepad button")
                if pressed and button not in buttons:
                    buttons.add(button)
                elif not pressed and button in buttons:
                    buttons.remove(button)
                else:
                    raise ValueError("unbalanced gamepad button")
            elif data.get("action") == "left_stick" and set(data) == {"action", "x", "y"}:
                stick = (data["x"], data["y"])
                if any(type(v) is not int or not -32768 <= v <= 32767 for v in stick):
                    raise ValueError("invalid gamepad axis")
            else:
                raise ValueError("unsupported gamepad event")
        else:
            raise ValueError("input channel must be pointer or gamepad")
    if require_released and (fingers or buttons or stick != (0, 0)):
        raise ValueError("event step must release all fingers/buttons and centre the stick")


def launch_environment(directory, capture_source):
    environment = os.environ.copy()
    for key in ("SUPERDUPER_FRAME_CAPTURE_EAGL_ONLY", "SUPERDUPER_FRAME_CAPTURE_COMPOSITION_ONLY"):
        environment.pop(key, None)
    environment.update({
        "SUPERDUPER_DIAGNOSTIC_POINTER_REQUEST": str(directory / "pointer.json"),
        "SUPERDUPER_DIAGNOSTIC_GAMEPAD_REQUEST": str(directory / "gamepad.json"),
        "SUPERDUPER_FRAME_CAPTURE_REQUEST": str(directory / "frame.request"),
        "SUPERDUPER_FRAME_CAPTURE_OUTPUT": str(directory / "frame.ppm"),
        "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "1",
    })
    if capture_source != "auto":
        environment[f"SUPERDUPER_FRAME_CAPTURE_{capture_source.upper()}_ONLY"] = "1"
    return environment


def stage_runtime(directory, sandbox):
    shutil.copyfile(ROOT / "superduper_default_options.txt", directory / "superduper_default_options.txt")
    for resource in ("superduper_dylibs", "superduper_fonts"):
        source = ROOT / resource
        if source.is_dir():
            quote = lambda path: "'" + str(path).replace("'", "''") + "'"
            command = (
                "$ErrorActionPreference = 'Stop'\n"
                f"New-Item -ItemType Junction -Path {quote(directory / resource)} "
                f"-Target {quote(source)} | Out-Null"
            )
            encoded = base64.b64encode(command.encode("utf-16le")).decode("ascii")
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                           check=True, timeout=15, creationflags=NO_CONSOLE)
    if sandbox:
        shutil.copytree(sandbox, directory / "superduper_sandbox")


def client_size(pid):
    user32 = ctypes.windll.user32
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    user32.EnumWindows.argtypes = (callback, wintypes.LPARAM)
    sizes = []

    @callback
    def collect(window, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(window):
            rect = wintypes.RECT()
            if user32.GetClientRect(window, ctypes.byref(rect)):
                sizes.append((rect.right, rect.bottom))
        return True

    user32.EnumWindows(collect, 0)
    if len(sizes) > 1:
        raise ValueError(f"emulator has multiple visible windows: {sizes}")
    return next(iter(sizes), None)


class AppExited(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(f"emulator exited before completing the route (code {code})")


class Replay:
    def __init__(self, process, directory, deadline, size, rotation=0):
        self.process = process
        self.directory = directory
        self.deadline = deadline
        self.size = size
        self.last_frame = None
        self.rotation = rotation

    def check(self, deadline, reason):
        code = self.process.poll()
        if code is not None:
            raise AppExited(code)
        if time.monotonic() >= min(self.deadline, deadline):
            raise TimeoutError(reason)

    def until(self, ready, deadline, reason):
        while True:
            self.check(deadline, reason)
            result = ready()
            if result:
                return result
            time.sleep(0.04)

    def pause(self, seconds):
        wake = time.monotonic() + seconds
        self.until(lambda: time.monotonic() >= wake, self.deadline, "total timeout during step delay")

    def pointer(self, phase, point=(0, 0), **extra):
        request = self.directory / "pointer.json"
        x, y = point
        write_atomic(request, json.dumps({"phase": phase, "x": x, "y": y, **extra}, ensure_ascii=False))
        self.until(lambda: not request.exists(), time.monotonic() + 8,
                   f"emulator did not consume {phase} input; check the diagnostic input build")

    def event(self, event):
        if event["channel"] == "pointer":
            data = event["data"].copy()
            self.pointer(data.pop("phase"), (data.pop("x"), data.pop("y")), **data)
        else:
            request = self.directory / "gamepad.json"
            write_atomic(request, json.dumps(event["data"]))
            self.until(lambda: not request.exists(), time.monotonic() + 8,
                       "emulator did not consume gamepad input")

    def act(self, step, defaults):
        action = step["action"]
        if action not in INPUT_ACTIONS:
            return
        size = self.until(lambda: client_size(self.process.pid), time.monotonic() + 10,
                          "emulator window did not appear")
        if size != self.size:
            raise ValueError(f"emulator client is {size}, clickmap requires {self.size}")
        if action == "events":
            began = time.monotonic()
            for event in step["events"]:
                self.pause(max(0, began + event["at_ms"] / 1000 - time.monotonic()))
                self.event(event)
        elif action == "tap":
            self.pointer("down", step["at"])
            self.pause(step.get("press_ms", defaults.get("press_ms", 120)) / 1000)
            self.pointer("up", step["at"])
        elif action == "swipe":
            start, end = step["from_xy"], step["to_xy"]
            duration = step.get("duration_ms", 400) / 1000
            moves = max(2, min(30, round(duration * 20)))
            self.pointer("down", start)
            began = time.monotonic()
            for index in range(1, moves + 1):
                fraction = index / moves
                self.pause(max(0, began + duration * fraction - time.monotonic()))
                point = [a + (b - a) * fraction for a, b in zip(start, end)]
                self.pointer("move", point)
            self.pointer("up", end)
        elif action == "type":
            self.pointer("text", text=step["text"])
        else:
            self.pointer({14: "backspace", 28: "return"}[step["scancode"]])

    def frame(self, deadline):
        marker, output = (self.directory / name for name in ("frame.request", "frame.ppm"))
        output.unlink(missing_ok=True)
        write_atomic(marker, "capture\n")
        self.until(lambda: not marker.exists() and output.is_file(), deadline,
                   "renderer did not return a fresh frame")
        with Image.open(output) as image:
            self.last_frame = image.convert("RGB")
            if self.rotation:
                self.last_frame = self.last_frame.rotate(-self.rotation, expand=True)
        return self.last_frame

    def checkpoint(self, step, reference, entry):
        size, box, expected, threshold = reference
        deadline = time.monotonic() + positive_seconds(step["checkpoint"].get("timeout_seconds", 30))
        entry["reference"] = step["checkpoint"]["reference"]
        while True:
            self.check(deadline, "checkpoint did not match before its timeout")
            try:
                current = self.frame(deadline)
            except TimeoutError as error:
                if "frame_size" in entry:
                    raise TimeoutError("checkpoint did not match before its timeout") from error
                raise
            entry["frame_size"] = list(current.size)
            entry["reference_size"] = list(size)
            entry.pop("difference", None)
            matched, score = frame_matches(current, reference, step['checkpoint'], self.directory, deadline)
            entry['difference'] = score
            if matched:
                self.check(deadline, "checkpoint matched after its timeout")
                return
            time.sleep(max(0, min(0.4, deadline - time.monotonic(), self.deadline - time.monotonic())))


def identify(exe, app, directory, timeout):
    completed = subprocess.run([exe, "--info", app], cwd=directory, capture_output=True,
                               encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_CONSOLE)
    info = completed.stdout + completed.stderr
    (directory / "app-info.log").write_text(info, encoding="utf-8")
    completed.check_returncode()
    result = {}
    for field in ("Identifier", "Version"):
        match = re.search(rf"^- {field}:[ \t]*(.+)$", info, re.MULTILINE)
        if not match:
            raise ValueError(f"--info did not report {field}")
        result[field.lower()] = match.group(1).strip()
    return result


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def log_tail(path):
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 8192))
        return stream.read().decode("utf-8", errors="replace").splitlines()[-24:]


def run(args, directory):
    began = time.monotonic()
    deadline = began + args.timeout
    report_file = directory / "report.json"
    report = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat(),
              "map": str(args.map), "app_path": str(args.app), "exe": str(args.exe),
              "last_completed_step": None, "last_verified_step": None, "current_step": None,
              "steps": []}
    process = None
    entry = None

    def save():
        report["elapsed_seconds"] = round(time.monotonic() - began, 2)
        write_atomic(report_file, json.dumps(report, ensure_ascii=False, indent=2) + "\n")

    save()
    try:
        route, references = load_map(args.map)
        stage_runtime(directory, args.sandbox)
        report["app_info_log"] = "app-info.log"
        report["app"] = identify(args.exe, args.app, directory, max(0.01, min(30, deadline - time.monotonic())))
        if report["app"]["identifier"] != route["app"]["bundle_identifier"]:
            raise ValueError(f"clickmap belongs to {route['app']['bundle_identifier']}, "
                             f"selected app is {report['app']['identifier']}")
        report["app"]["recorded_version"] = route["app"].get("version")
        report["app"]["recorded_sha256"] = route["app"].get("sha256")
        if args.app.is_file():
            report["app"]["sha256"] = sha256(args.app)
        report["exe_sha256"] = sha256(args.exe)
        report["milestone"] = route.get("milestone", {})
        report["sandbox_seed"] = str(args.sandbox) if args.sandbox else None
        report["options"] = route.get("options", [])
        report["capture_source"] = route.get("capture_source", "auto")
        if time.monotonic() >= deadline:
            raise TimeoutError("total timeout preparing app")
        environment = launch_environment(directory, report["capture_source"])
        with (directory / "stdout.log").open("wb") as stdout, (directory / "stderr.log").open("wb") as stderr:
            process = subprocess.Popen([args.exe, args.app, "--no-error-popup", *report["options"]],
                                       cwd=directory, env=environment, stdout=stdout, stderr=stderr,
                                       creationflags=NO_CONSOLE)
        size = tuple(route["window"][axis] for axis in ("width", "height"))
        replay = Replay(process, directory, deadline, size, route.get('capture_rotation', 0))
        defaults = route.get("defaults", {})
        for index, step in enumerate(route["steps"], 1):
            name = step["id"]
            condition = step.get("requires_save_state", "none")
            if condition != "none" and (condition == "present") != bool(args.sandbox):
                report["steps"].append({"id": name, "status": "skipped", "requires_save_state": condition})
                continue
            entry = {"id": name, "status": "running", "expect": step.get("expect")}
            report["current_step"] = name
            report["steps"].append(entry)
            step_began = time.monotonic()
            save()
            replay.last_frame = None
            try:
                replay.act(step, defaults)
                settle = step.get("settle_ms", 0 if name in references else defaults.get("settle_ms", 1500))
                replay.pause(settle / 1000)
                if name in references:
                    replay.checkpoint(step, references[name], entry)
                    entry["status"] = "verified"
                    report["last_verified_step"] = name
                else:
                    replay.frame(time.monotonic() + 8)
                    entry["status"] = "observed"
                report["last_completed_step"] = name
            finally:
                entry["elapsed_seconds"] = round(time.monotonic() - step_began, 2)
                if replay.last_frame is not None:
                    shot = f"{index:02d}.png"
                    replay.last_frame.save(directory / shot)
                    entry["screenshot"] = shot
                    report["last_screenshot"] = shot
                save()
        replay.check(deadline, "total timeout at the end of the route")
        report["current_step"] = None
        required = [step for step in report["steps"] if step["status"] != "skipped"]
        if required and all(step["status"] == "verified" for step in required):
            report["status"] = "passed"
        else:
            report["status"] = "needs_review"
            report["detail"] = "Every executed step needs a checkpoint; review unverified steps."
    except AppExited as error:
        report.update(status="crashed" if error.code else "exited_early",
                      exit_code=error.code, detail=str(error))
    except (TimeoutError, subprocess.TimeoutExpired) as error:
        report.update(status="timeout", detail=str(error))
    except KeyboardInterrupt:
        report.update(status="cancelled", detail="run interrupted")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.CalledProcessError) as error:
        report.update(status="error", detail=str(error))
    finally:
        observed_exit = process.poll() if process else None
        try:
            if process and observed_exit is None:
                process.kill()
                process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired) as error:
            report["cleanup_error"] = str(error)
            if report["status"] == "passed":
                report["status"] = "error"
        combined_logs = ""
        for log in ("stderr.log", "stdout.log"):
            path = directory / log
            if path.is_file():
                tail = log_tail(path)
                report[log] = {"path": log, "tail": tail}
                combined_logs += "\n" + ("\n".join(tail) if isinstance(tail, list) else str(tail))
        if combined_logs.strip():
            try:
                import importlib.util as _ilu
                _vspec = _ilu.spec_from_file_location("clickmap_vision", Path(__file__).with_name("ui-vision.py"))
                _vmod = _ilu.module_from_spec(_vspec)
                _vspec.loader.exec_module(_vmod)
                report["log_classification"] = _vmod.classify_emulator_log(combined_logs)
            except Exception:
                pass
        failures = directory / "superduper_diagnostics"
        failure_paths = sorted(failures.rglob("guest-failure-*.json"))
        report["guest_failure_reports"] = [str(path.relative_to(directory)) for path in failure_paths]
        for path in failure_paths:
            try:
                failure = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(failure, dict) and failure.get("bundleId") == report.get("app", {}).get("identifier"):
                report.update(status="crashed", detail=failure.get("message") or failure.get("kind"))
                report["guest_failure_kind"] = failure.get("kind")
                if process:
                    report.setdefault("exit_code", observed_exit)
                break
        if entry and entry["status"] == "running":
            entry.update(status=report["status"], detail=report.get("detail"))
        save()
    print(f"{report['status']}: {report_file}", flush=True)
    return EXIT_CODES[report["status"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--app", type=Path, help="IPA or unpacked .app; required except with --validate")
    parser.add_argument("--exe", type=Path, default=ROOT / "target/release/superduper.exe")
    parser.add_argument("--out", type=Path, help="new directory for the run and its evidence; required except with --validate")
    parser.add_argument("--timeout", type=float, default=300, help="total time budget in seconds")
    parser.add_argument("--sandbox", type=Path, help="existing test sandbox copied before launch")
    parser.add_argument("--background", action="store_true", help="start an independent run and return immediately")
    parser.add_argument("--validate", action="store_true", help="validate map and references without launching")
    args = parser.parse_args()
    if os.name != "nt" and not args.validate:
        parser.error("this runner requires a Windows graphical session")
    try:
        args.timeout = positive_seconds(args.timeout)
        if args.validate:
            route, references = load_map(args.map.resolve())
            print(f"valid: {len(route['steps'])} steps, {len(references)} checkpoints")
            return 0
        if args.app is None:
            raise ValueError("--app is required for replay")
        if args.out is None:
            raise ValueError("--out is required for replay")
        for field in ("map", "app", "exe", "out", "sandbox"):
            path = getattr(args, field)
            if path is not None:
                setattr(args, field, path.resolve())
        if args.sandbox and (not args.sandbox.is_dir() or args.out.is_relative_to(args.sandbox)):
            raise ValueError("--sandbox must be an existing directory, and --out must be outside it")
        if args.background:
            if args.out.exists():
                raise FileExistsError(f"run directory already exists: {args.out}")
            worker = [sys.executable, str(Path(__file__).resolve()),
                      *(value for value in sys.argv[1:] if value != "--background")]
            process = subprocess.Popen(worker, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, creationflags=subprocess.DETACHED_PROCESS
                                       | subprocess.CREATE_NEW_PROCESS_GROUP)
            print(f"started PID {process.pid}; report: {args.out / 'report.json'}", flush=True)
            return 0
        args.out.mkdir(parents=True, exist_ok=False)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return run(args, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
