"""Collect version-1 metrics and compare matched Release runs; Python stdlib only.

Capture never launches/stops the app, clears logs/data, installs, or selects a
device. Analysis fails on gaps, resets, clamps and mismatched run conditions.
"""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path
import subprocess


MATCH = ("device", "ipa_sha256", "scene", "settings", "cache_state", "thermal_protocol")


def percentile(values, p):
    if not values:
        raise ValueError("empty measurement window")
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) * p / 100) - 1]


def read_run(path, epoch):
    samples, summaries = [], []
    for number, text in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        # Accept `adb logcat -v raw` or a prefix from -v threadtime.
        offset = text.find('{"schema":')
        if offset < 0:
            continue
        try:
            item = json.loads(text[offset:])
        except json.JSONDecodeError as error:
            raise ValueError(f"{path}:{number}: truncated/invalid metric JSON") from error
        if item.get("schema") != 1:
            raise ValueError("unsupported metrics schema")
        if item.get("epoch") != epoch:
            continue
        if item.get("kind") == "summary":
            if item["lost"] or item["clamped"]:
                raise ValueError("overwritten or clamped intervals; repeat capture")
            summaries.append(item)
        elif item.get("kind") == "frames":
            if item["first_seq"] != len(samples) + 1:
                raise ValueError("missing, repeated or reordered intervals")
            values = item["us"]
            if not values or any(type(n) is not int or n < 0 or n > 0xFFFFFFFF for n in values):
                raise ValueError("invalid interval")
            samples.extend(values)
        else:
            raise ValueError("unsupported record kind")
    if not samples or not summaries or summaries[-1]["total"] != len(samples):
        raise ValueError("incomplete capture or wrong epoch")
    previous_total = 0
    for summary in summaries:
        total = summary["total"]
        if total < previous_total or total > len(samples):
            raise ValueError("invalid cumulative sample count")
        previous_total = total
        window = samples[max(0, total - 2048):total]
        if len(window) != summary["retained"] or sum(window) != summary["window_us"]:
            raise ValueError("summary does not match raw window")
        for p in (50, 95, 99):
            expected = percentile(window, p) if window else None
            if summary[f"p{p}_us"] != expected:
                raise ValueError("percentile/export mismatch")
    return samples, summaries[-1]


def summarize(samples, start_seconds, duration_seconds):
    start, end = start_seconds * 1_000_000, (start_seconds + duration_seconds) * 1_000_000
    elapsed, selected = 0, []
    for sample in samples:
        previous = elapsed
        elapsed += sample
        if previous >= start and elapsed <= end:
            selected.append(sample)
    if elapsed < end:
        raise ValueError(f"capture covers {elapsed / 1e6:.2f}s; need at least {end / 1e6:.2f}s")
    return {"samples": len(selected), "sample_duration_us": sum(selected),
            "p50_us": percentile(selected, 50), "p95_us": percentile(selected, 95),
            "p99_us": percentile(selected, 99), "max_us": max(selected),
            "mean_us": sum(selected) / len(selected),
            "over_33_334_us": sum(n > 33_334 for n in selected),
            "over_50_000_us": sum(n > 50_000 for n in selected)}


def compare(a_path, b_path, a_meta, b_meta, start=120, duration=900):
    for meta in (a_meta, b_meta):
        for field in MATCH + ("epoch", "build_sha256", "source_manifest_sha256", "variant", "run_id"):
            if field not in meta or meta[field] is None or meta[field] == "":
                raise ValueError(f"missing metadata: {field}")
        if type(meta["epoch"]) is not int or meta["epoch"] < 1:
            raise ValueError("epoch must be a positive integer from the native summary")
        for field in ("ipa_sha256", "build_sha256", "source_manifest_sha256"):
            if not isinstance(meta[field], str) or not re.fullmatch("[0-9a-fA-F]{64}", meta[field]):
                raise ValueError(f"invalid SHA-256: {field}")
    for field in MATCH:
        if a_meta[field] != b_meta[field]:
            raise ValueError(f"A/B conditions differ: {field}")
    a, a_summary = read_run(a_path, a_meta["epoch"])
    b, b_summary = read_run(b_path, b_meta["epoch"])
    a_stats, b_stats = summarize(a, start, duration), summarize(b, start, duration)
    return {"schema": 1, "start_seconds_after_first_swap": start, "duration_seconds": duration,
            "a": {"metadata": a_meta, "stats": a_stats, "epoch_phases_inclusive": a_summary["phases"]},
            "b": {"metadata": b_meta, "stats": b_stats, "epoch_phases_inclusive": b_summary["phases"]},
            "delta_percent_b_vs_a": {key: None if a_stats[key] == 0 else
                100 * (b_stats[key] / a_stats[key] - 1) for key in ("p50_us", "p95_us", "p99_us", "mean_us")},
            "input_sha256": {str(p): hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in (a_path, b_path)},
            "acceptance": "pending physical visual/input/audio/save and thermal review; no automatic verdict"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    capture = sub.add_parser("capture", help="Capture only; explicit device and app PID required")
    capture.add_argument("--serial", required=True)
    capture.add_argument("--pid", type=int, required=True)
    capture.add_argument("--seconds", type=int, default=1030)
    capture.add_argument("--output", type=Path, required=True)
    analyze = sub.add_parser("analyze")
    for flag in ("a", "b", "a-meta", "b-meta", "output"):
        analyze.add_argument("--" + flag, type=Path, required=True)
    analyze.add_argument("--start-seconds", type=float, default=120)
    analyze.add_argument("--duration-seconds", type=float, default=900)
    args = parser.parse_args()
    if args.action == "capture":
        if args.seconds <= 0 or args.pid <= 0:
            parser.error("positive seconds and PID required")
        # Exclusive creation prevents accidentally overwriting evidence.
        with args.output.open("x", encoding="utf-8") as output:
            try:
                subprocess.run(["adb", "-s", args.serial, "logcat", f"--pid={args.pid}",
                                "-v", "raw", "-T", "1", "-s", "SuperDuperPerf:I"],
                               stdout=output, check=True, timeout=args.seconds)
            except subprocess.TimeoutExpired:
                pass # subprocess.run kills/reaps only the logcat client.
    else:
        if args.start_seconds < 0 or args.duration_seconds <= 0:
            parser.error("nonnegative start and positive duration required")
        try:
            report = compare(args.a, args.b,
                             json.loads(args.a_meta.read_text(encoding="utf-8-sig")),
                             json.loads(args.b_meta.read_text(encoding="utf-8-sig")),
                             args.start_seconds, args.duration_seconds)
        except (KeyError, ValueError) as error:
            parser.error(str(error))
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, ensure_ascii=False)
        print(f"Saved {args.output}; negative delta means shorter host swap intervals.")


if __name__ == "__main__":
    main()
