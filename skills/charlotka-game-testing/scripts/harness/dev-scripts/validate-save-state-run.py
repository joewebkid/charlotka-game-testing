"""Positive evidence gate for test-save-state.ps1; not game acceptance."""
import argparse
import hashlib
import json
import re
from pathlib import Path


def frame_evidence(path):
    with path.open("rb") as source:
        header = source.readline(128)
        match = re.fullmatch(rb"P6 (\d+) (\d+) 255\n", header)
        if not match:
            raise ValueError(f"Invalid presented-frame header: {path.name}")
        width, height = map(int, match.groups())
        if not (1 <= width <= 8192 and 1 <= height <= 8192):
            raise ValueError("Presented-frame dimensions out of bounds")
        if path.stat().st_size != len(header) + width * height * 3:
            raise ValueError(f"Truncated/trailing frame payload: {path.name}")
        digest = hashlib.sha256(header)
        first_pixel = source.read(3)
        digest.update(first_pixel)
        uniform_pixels = True
        block_size = 1024 * 1024 - 1  # Whole RGB pixels, even across reads.
        while block := source.read(block_size):
            digest.update(block)
            if uniform_pixels and block != first_pixel * (len(block) // 3):
                uniform_pixels = False
    return {"width": width, "height": height, "sha256": digest.hexdigest(),
            "uniform_pixels": uniform_pixels}


def validate(directory):
    report = json.loads((directory / "report.json").read_text(encoding="utf-8-sig"))
    stages = report.get("stages", [])
    expected = ["capture", "restore", "roundtrip"]
    if [stage.get("stage") for stage in stages] != expected:
        raise ValueError("Incomplete capture → fresh-process load → roundtrip run")
    evidence = []
    for stage, filename in zip(stages, ["state.bin", "recaptured.bin", "roundtrip.bin"]):
        name = stage["stage"]
        if stage.get("result") != "snapshot-written":
            raise ValueError(f"Stage {name} failed: {stage.get('result')}")
        state = directory / filename
        if not state.is_file() or state.stat().st_size < 16:
            raise ValueError(f"Missing snapshot: {filename}")
        completed = restored = failed = False
        frame_source = None
        for stream in ["stdout", "stderr"]:
            with (directory / f"{name}.{stream}.log").open(encoding="utf-8", errors="replace") as log:
                for line in log:
                    completed |= bool(re.search(r"Save-state capture \d+ completed \(", line))
                    restored |= "Restored execution state from " in line
                    failed |= bool(re.search(r"Save-state capture \d+ (blocked|failed|cancelled)", line))
                    failed |= "panicked at" in line or "Guest fatal error" in line
                    if "Captured submitted EAGL renderbuffer to " in line:
                        frame_source = "eagl-renderbuffer"
                    elif "Captured presented Core Animation frame to " in line:
                        frame_source = "core-animation"
        if not completed or failed or (name != "capture" and not restored):
            raise ValueError(f"Stage {name} lacks successful core capture/load evidence")
        if frame_source is None:
            raise ValueError(f"Stage {name} lacks an identified frame capture source")
        evidence.append({"stage": name, "snapshot_bytes": state.stat().st_size,
                         "frame_source": frame_source,
                         "frame": frame_evidence(directory / f"{name}.ppm")})
    same_presented_frame = all(stage["frame_source"] == "core-animation" for stage in evidence)
    same_presented_frame &= len({(stage["frame"]["width"], stage["frame"]["height"],
                                  stage["frame"]["sha256"]) for stage in evidence}) == 1
    return {"result": "desktop-roundtrip-passed", "stages": evidence,
            "same_presented_frame": same_presented_frame,
            "limitations": "Not proof of gameplay, audible audio, Android input, or UI undo."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(validate(args.directory), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Incomplete save-state test: {error}\n")
