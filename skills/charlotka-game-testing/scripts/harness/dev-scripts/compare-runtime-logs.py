#!/usr/bin/env python3
"""Compare recorded Super Duper diagnostics in two local runtime logs."""

# MPL-2.0. See https://mozilla.org/MPL/2.0/.

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re


THREADTIME = re.compile(
    r"^\d\d-\d\d\s+\d\d:\d\d:\d\d\.\d+\s+\d+\s+\d+\s+"
    r"([VDIWEFA])\s+([^:]+):\s*(.*)$"
)
BRIEF = re.compile(r"^([VDIWEFA])/([^(:]+)\(\s*\d+\):\s*(.*)$")
DIAGNOSTIC = re.compile(
    r"\b(?:warning|error|todo|unsupported):\s*"
    r"|\b(?:super duper crashed|hyperhle errored|guest application stopped):"
    r"|\b(?:panic in thread|panicked at|call to faked class|skipping unsupported)\b"
    r"|\b(?:null[- ]page (?:read|write)|further null[- ]page warnings silenced)\b"
    r"|\b(?:not json-serializable|not a valid json object|is unimplemented)\b"
    r"|\b(?:produced|left) GL error 0x[\da-f]+\b",
    re.IGNORECASE,
)
MISSING_IMPORT = re.compile(
    r"(\bcall to unimplemented function \S+ at )0x[\da-f]+\b", re.IGNORECASE
)
FAKED_CLASS = re.compile(
    r'(\bcall to faked class "[^"]+" )\(0x[\da-f]+\)', re.IGNORECASE
)


def diagnostic_key(line):
    message = line.strip()
    android_prefix = ""
    priority = None
    match = THREADTIME.match(message) or BRIEF.match(message)
    if match:
        priority, tag, message = match.groups()
        android_prefix = f"{priority}/{tag.strip()}: "

    lower = message.lower()
    if "(panic is followed" in lower or "state immediately after panic" in lower:
        return None
    if priority not in ("W", "E", "F", "A") and not DIAGNOSTIC.search(message):
        return None

    # Normalize only address fields we can identify. A null-page offset,
    # invalid receiver, or parenthesized hexadecimal GL code is evidence.
    message = MISSING_IMPORT.sub(r"\1<address>", message)
    message = FAKED_CLASS.sub(r"\1(<address>)", message)
    message = re.sub(r"\bunique sites logged: \d+/\d+", "unique sites logged: <limit>", message)
    return android_prefix + message


def read_log(path):
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    # Split after decoding so CRLF and UTF-16 produce the same source line numbers.
    lines = raw.decode(encoding, errors="replace").splitlines()
    diagnostics = defaultdict(list)
    for number, line in enumerate(lines, 1):
        key = diagnostic_key(line)
        if key is not None:
            diagnostics[key].append({"line": number, "text": line})
    return {
        "path": str(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "lines": len(lines),
        "diagnostics": dict(diagnostics),
    }


def markdown_cell(value):
    return "`" + value.replace("`", "'").replace("|", "\\|") + "`"


def compare(first, second):
    logs = [read_log(first), read_log(second)]
    left, right = (log["diagnostics"] for log in logs)
    shared = left.keys() & right.keys()
    keys = left.keys() | right.keys()
    groups = {
        "shared": len(shared),
        "only_first": len(left.keys() - shared),
        "only_second": len(right.keys() - shared),
    }
    report = [
        "# Runtime diagnostic comparison",
        "",
        "Counts reflect recorded lines, not calls. Rate limits and logging settings can "
        "hide events; this comparison does not establish playability or a performance change.",
        "",
    ]
    for label, log in zip(("First", "Second"), logs):
        count = sum(map(len, log["diagnostics"].values()))
        report.append(
            f"- {label}: {markdown_cell(log['path'])}, {log['lines']} lines, "
            f"{count} diagnostic occurrences; SHA-256 `{log['sha256']}`."
        )
    report += [
        "",
        f"Shared: **{groups['shared']}**. Only first: **{groups['only_first']}**. "
        f"Only second: **{groups['only_second']}**.",
        "",
        "| Diagnostic | First count (line) | Second count (line) |",
        "|---|---:|---:|",
    ]
    for key in sorted(keys, key=lambda k: (k in shared, k)):
        positions = []
        for diagnostics in (left, right):
            occurrences = diagnostics.get(key, [])
            positions.append(f"{len(occurrences)} ({occurrences[0]['line']})" if occurrences else "0")
        report.append(f"| {markdown_cell(key)} | {positions[0]} | {positions[1]} |")
    return {"logs": logs, "groups": groups}, "\n".join(report) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    try:
        data, report = compare(args.first, args.second)
        # Keep prior evidence and never overwrite an input log or report.
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "log-comparison.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (args.out / "log-comparison.md").write_text(report, encoding="utf-8")
    except OSError as error:
        parser.error(str(error))
    print("{shared} shared; {only_first} only first; {only_second} only second".format(
        **data["groups"]
    ))


if __name__ == "__main__":
    main()
