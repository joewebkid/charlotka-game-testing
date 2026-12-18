#!/usr/bin/env python3
"""Collect one marker-triggered GOF1 pair. Never installs or clears an app."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
import uuid
import zipfile
import xml.etree.ElementTree as ET

PACKAGE = "org.superduper.debug"
BUNDLE = "www.fishlabs.net.GalaxyOnFire"
IPA_SHA = "d777c364af2e8edbf371f2e665f9e4b6aa8470bcbd795b0a742c5c3244789598"
OPTIONS = f"/storage/emulated/0/Android/data/{PACKAGE}/files/superduper_options.txt"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def screenshot(adb):
    data = adb.run("exec-out", "screencap", "-p").stdout
    if (len(data) < 45 or not data.startswith(b"\x89PNG\r\n\x1a\n")
            or data[8:16] != b"\x00\x00\x00\rIHDR"
            or data[-12:] != b"\x00\x00\x00\x00IEND\xaeB`\x82"
            or int.from_bytes(data[16:20], "big") < 1 or int.from_bytes(data[20:24], "big") < 1):
        raise ValueError("Android screenshot is missing/truncated, not a PNG")
    return data


def direct_options(original, defaults=None):
    """Only remove this game's workaround; preserve all other original bytes."""
    text = original.decode("utf-8-sig")
    lines = text.splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines) if re.match(re.escape(BUNDLE) + r"\s*:", line)]
    if not matches and defaults is not None:
        candidates = [line for line in defaults.decode("utf-8-sig").splitlines()
                      if re.match(re.escape(BUNDLE) + r"\s*:", line)]
        if len(candidates) != 1:
            raise ValueError("Expected exactly one embedded GOF1 default")
        newline = "\r\n" if "\r\n" in text else "\n"
        text += ("" if not text or text.endswith("\n") else newline) + candidates[0] + newline
        return direct_options((b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b"") + text.encode())
    if len(matches) != 1:
        raise ValueError("Expected exactly one GOF1 options entry; no settings changed")
    i = matches[0]
    lines[i] = re.sub(r"(?<!\S)--force-composition(?=\s|$)", "", lines[i])
    body = "".join(lines).encode("utf-8")
    return (b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b"") + body


def find_game(xml):
    entries = ET.fromstring(xml).find("string[@name='entries']")
    if entries is None:
        raise ValueError("No game index")
    games = [g for g in json.loads(entries.text) if g.get("bundle_id") == BUNDLE]
    if len(games) != 1 or games[0].get("version") != "1.1.5" or games[0].get("content_hash") != IPA_SHA:
        raise ValueError("Expected the verified GOF1 1.1.5 IPA; refusing a different revision")
    return games[0]


def validate_pair(manifest, files, capture_id):
    if (manifest.get("schemaVersion") != 1 or manifest.get("captureProtocol") != "paired-es1-v1"
            or manifest.get("id") != capture_id or manifest.get("route") != "direct-es1"
            or type(manifest.get("frameId")) is not int or manifest["frameId"] < 1):
        raise ValueError("Wrong capture protocol, ID, route or frame")
    for stage in ("guest", "host"):
        item = manifest[stage]
        expected_name = f"gof1-capture.{capture_id}.{stage}.ppm"
        if item.get("fileName") != expected_name:
            raise ValueError("Unexpected output filename")
        data = files[expected_name]
        if sha(data) != item.get("sha256"):
            raise ValueError("PPM hash mismatch")
        header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", data)
        if not header:
            raise ValueError("Not an RGB8 PPM")
        width, height = (int(v) for v in header.groups())
        if (width != item.get("width") or height != item.get("height") or width < 1 or height < 1
                or width * height > 32_000_000 or len(data) - header.end() != width * height * 3):
            raise ValueError("Truncated PPM or wrong dimensions")


def validate_state(raw, manifest, capture_id):
    if manifest.get("stateFile") != f"gof1-capture.{capture_id}.state.json":
        raise ValueError("Unexpected state filename")
    state = json.loads(raw)
    if (state.get("schemaVersion") != 1 or state.get("captureProtocol") != "paired-es1-v1"
            or state.get("id") != capture_id or state.get("frameId") != manifest["frameId"]
            or state.get("route") != "direct-es1"
            or not isinstance(state.get("presentState"), dict)
            or any(not isinstance(state["presentState"].get(k), dict) for k in ("before", "after", "diff"))):
        raise ValueError("State report does not match captured frame")
    return state


class Adb:
    def __init__(self, executable, serial):
        self.prefix = [executable, "-s", serial]

    def run(self, *args, check=True):
        result = subprocess.run(self.prefix + list(args), capture_output=True, timeout=35)
        if check and result.returncode:
            raise RuntimeError(f"ADB {args[:3]} failed: {result.stderr.decode(errors='replace')[:300]}")
        return result

    def app_file(self, path, check=True):
        return self.raw_file(path, private=True, check=check)

    def raw_file(self, path, private=False, check=True):
        # Some adbd builds translate LF even with shell -T. exec-out is raw,
        # but needs its own remote status witness (its local exit code is not it).
        token = "CAPTURE_" + uuid.uuid4().hex
        script = f'cat {shlex.quote(path)}; rc=$?; printf "\\n{token}:%s" "$rc"'
        command = (f"run-as {PACKAGE} " if private else "") + "sh -c " + shlex.quote(script)
        result = self.run("exec-out", command, check=False)
        body, separator, status = result.stdout.rpartition(("\n" + token + ":").encode())
        if result.returncode or not separator or not re.fullmatch(rb"[0-9]{1,3}", status) or int(status) > 255:
            raise RuntimeError("Raw ADB read missing valid remote status")
        result.stdout, result.returncode = body, int(status)
        if check and result.returncode:
            raise RuntimeError(f"Remote file read failed ({result.returncode}): {path}")
        return result

    def options(self):
        return self.raw_file(OPTIONS).stdout

    def publish_options(self, local, temporary):
        self.run("push", str(local), temporary)
        self.run("shell", "mv", temporary, OPTIONS)


def collect(args):
    package = json.loads(args.package.read_text(encoding="utf-8"))
    apk = args.package.parent / package["apkFile"]
    if package.get("package") != PACKAGE or package.get("captureProtocol") != "paired-es1-v1" or sha(apk.read_bytes()) != package["apkSha256"]:
        raise ValueError("Prepared package manifest/APK mismatch")
    adb = Adb(args.adb, args.serial)
    remote = adb.run("shell", "pm", "path", PACKAGE).stdout.decode().strip().splitlines()
    if len(remote) != 1 or not remote[0].startswith("package:/data/app/"):
        raise ValueError("Expected one installed diagnostic Debug APK")
    installed = adb.run("shell", "sha256sum", remote[0][8:]).stdout.decode().split()[0]
    if installed != package["apkSha256"]:
        raise ValueError("Diagnostic APK is not installed. Install the prepared APK first; no settings changed")
    game = find_game(adb.app_file("shared_prefs/games.xml").stdout)
    uuid.UUID(game["id"])
    if adb.app_file("files/gof1-capture.request", check=False).returncode == 0:
        raise ValueError("An earlier capture request is still pending; no settings changed")
    capture_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
    output = args.output / capture_id
    output.mkdir(parents=True, exist_ok=False)
    original = adb.options()
    (output / "options-before.txt").write_bytes(original)
    prepared = output / "options-direct.txt"
    defaults = None
    if not any(re.match(re.escape(BUNDLE) + r"\s*:", line)
               for line in original.decode("utf-8-sig").splitlines()):
        with zipfile.ZipFile(apk) as archive:
            defaults = archive.read("assets/superduper_default_options.txt")
    direct = direct_options(original, defaults)
    prepared.write_bytes(direct)
    option_temp = OPTIONS + ".capture-" + capture_id
    marker_temp = "files/gof1-capture." + capture_id + ".request.tmp"
    marker_bytes = ("paired-es1 " + capture_id).encode()
    changed = False
    try:
        adb.run("shell", "am", "force-stop", PACKAGE)
        if adb.options() != original:
            raise RuntimeError("Settings changed concurrently; no test settings published")
        changed = True
        adb.publish_options(prepared, option_temp)
        adb.run("shell", "am", "start", "-n", f"{PACKAGE}/org.superduper.DebugLaunchActivity",
                "--es", "org.superduper.GAME_ID", game["id"])
        input("Open the screen with the text problem, then press Enter here: ")
        focus = adb.run("shell", "dumpsys", "window").stdout.decode(errors="replace")
        if not any(PACKAGE in line and "EmulatorActivity" in line for line in focus.splitlines() if "mCurrentFocus" in line):
            raise ValueError("Emulator is not foreground; refusing to capture another app")
        (output / "control-before-marker.png").write_bytes(screenshot(adb))
        marker = (f"printf '%s' 'paired-es1 {capture_id}' > {marker_temp}"
                  f" && mv {marker_temp} files/gof1-capture.request")
        # adb shell adds a remote shell layer; preserve the inner redirection.
        adb.run("shell", f'run-as {PACKAGE} sh -c "{marker}"')
        manifest_name = f"gof1-capture.{capture_id}.json"
        deadline = time.monotonic() + args.timeout
        raw = None
        while time.monotonic() < deadline:
            # Native clears the marker only after flushing the completion/error
            # record. File existence alone could expose a partial JSON write.
            if adb.app_file("files/gof1-capture.request", check=False).returncode == 0:
                time.sleep(0.25)
                continue
            error = adb.app_file(f"files/gof1-capture.{capture_id}.error.json", check=False)
            if error.returncode == 0:
                (output / "capture-error.json").write_bytes(error.stdout)
                raise RuntimeError("Native capture failed; see capture-error.json")
            candidate = adb.app_file("files/" + manifest_name, check=False)
            if candidate.returncode == 0:
                raw = candidate.stdout
                break
            time.sleep(0.25)
        if raw is None:
            raise TimeoutError("No complete pair; no successful capture is claimed")
        manifest = json.loads(raw)
        files = {f"gof1-capture.{capture_id}.{stage}.ppm": adb.app_file(
            f"files/gof1-capture.{capture_id}.{stage}.ppm").stdout for stage in ("guest", "host")}
        validate_pair(manifest, files, capture_id)
        if manifest.get("stateFile") or package.get("presentStateProbe"):
            expected_state = f"gof1-capture.{capture_id}.state.json"
            state_raw = adb.app_file("files/" + expected_state).stdout
            validate_state(state_raw, manifest, capture_id)
            files[expected_state] = state_raw
        for name, data in files.items():
            (output / name).write_bytes(data)
        (output / manifest_name).write_bytes(raw)
        (output / "control-after-marker.png").write_bytes(screenshot(adb))
        pid = adb.run("shell", "pidof", PACKAGE, check=False).stdout.decode().strip()
        if pid.isdigit():
            (output / "app-log.txt").write_bytes(adb.run("logcat", "-d", "--pid=" + pid, "-t", "600", "-v", "threadtime").stdout)
        (output / "session.json").write_text(json.dumps({"serial": args.serial, "package": PACKAGE,
            "apkSha256": installed, "ipaSha256": IPA_SHA, "captureId": capture_id,
            "pairedReadbackPerturbsTiming": True}, indent=2), encoding="utf-8")
    finally:
        if changed:
            try:
                adb.run("shell", "am", "force-stop", PACKAGE)
                # The game is stopped: remove only this invocation's pending marker.
                pending = adb.app_file("files/gof1-capture.request", check=False)
                if pending.returncode == 0 and pending.stdout == marker_bytes:
                    adb.run("shell", "run-as", PACKAGE, "rm", "files/gof1-capture.request")
                adb.run("shell", "run-as", PACKAGE, "rm", "-f", marker_temp)
                if adb.options() not in (original, direct):
                    raise RuntimeError("Settings changed concurrently; refusing to overwrite them")
                adb.publish_options(output / "options-before.txt", option_temp)
                if adb.options() != original:
                    raise RuntimeError("Restored file differs from its backup")
                adb.run("shell", "rm", "-f", option_temp)
            except Exception as error:
                raise RuntimeError(f"OPTIONS RESTORE FAILED. Restore {output / 'options-before.txt'} manually") from error
            (output / "options-restored.sha256").write_text(sha(original), encoding="ascii")
            adb.run("shell", "input", "keyevent", "KEYCODE_HOME")
    print(f"Validated pair and restored options: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--package", type=Path, required=True, help="Prepared package.json, not an Android package name")
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--output", type=Path, default=Path("artifacts/gof1-pairs"))
    parser.add_argument("--timeout", type=int, choices=range(1, 61), default=20)
    collect(parser.parse_args())


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        print(f"Capture did not complete: {error}", file=sys.stderr)
        raise SystemExit(2)
