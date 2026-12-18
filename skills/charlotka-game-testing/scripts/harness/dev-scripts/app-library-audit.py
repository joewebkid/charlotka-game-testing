#!/usr/bin/env python3
"""Audit a local Super Duper app collection before spending time on runtime tests.

The audit is read-only. It records bundle identity, content hashes, Mach-O
architectures and FairPlay ``cryptid`` values, then reports exact duplicate
archives and conflicting copies of the same bundle version. It never extracts,
modifies or uploads an application.

This is a preflight tool, not a compatibility result. A runnable-looking file
still has to be launched with the exact Super Duper build on the claimed host.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import plistlib
import struct
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Iterable
from zipfile import BadZipFile, ZipFile


LC_ENCRYPTION_INFO = 0x21
LC_ENCRYPTION_INFO_64 = 0x2C
ENCRYPTION_INFO_SIZE = 20
ENCRYPTION_INFO_64_SIZE = 24
CPU_TYPE_ARM = 12
CPU_TYPE_X86 = 7
CPU_ARCH_ABI64 = 0x01000000
ARM_SUBTYPES = {
    5: "armv4t",
    6: "armv6",
    7: "armv5tej",
    8: "xscale",
    9: "armv7",
    10: "armv7f",
    11: "armv7s",
    12: "armv7k",
}


def sha256_stream(chunks: Iterable[bytes]) -> str:
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as source:
        return sha256_stream(iter(lambda: source.read(1024 * 1024), b""))


def sha256_directory(path: Path) -> str:
    """Return a stable tree hash without depending on file-system timestamps."""
    digest = hashlib.sha256()
    files = sorted(
        (item for item in path.rglob("*") if item.is_file()),
        key=lambda item: item.relative_to(path).as_posix().casefold(),
    )
    for item in files:
        relative = item.relative_to(path).as_posix().encode("utf-8")
        digest.update(struct.pack(">I", len(relative)))
        digest.update(relative)
        digest.update(struct.pack(">Q", item.stat().st_size))
        with item.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def architecture_name(cpu_type: int, cpu_subtype: int) -> str:
    base_subtype = cpu_subtype & 0x00FFFFFF
    if cpu_type == CPU_TYPE_ARM:
        return ARM_SUBTYPES.get(base_subtype, f"arm-subtype-{base_subtype}")
    if cpu_type == CPU_TYPE_ARM | CPU_ARCH_ABI64:
        return "arm64"
    if cpu_type == CPU_TYPE_X86:
        return "x86"
    if cpu_type == CPU_TYPE_X86 | CPU_ARCH_ABI64:
        return "x86_64"
    return f"cpu-{cpu_type:#x}-subtype-{base_subtype}"


def thin_macho(blob: bytes, offset: int = 0, size: int | None = None) -> dict[str, Any]:
    end = len(blob) if size is None else min(len(blob), offset + size)
    magic = blob[offset : offset + 4]
    formats = {
        b"\xce\xfa\xed\xfe": ("<", False),
        b"\xfe\xed\xfa\xce": (">", False),
        b"\xcf\xfa\xed\xfe": ("<", True),
        b"\xfe\xed\xfa\xcf": (">", True),
    }
    if magic not in formats:
        return {"architecture": "unknown", "cryptid": None, "error": "not-mach-o"}
    endian, is_64 = formats[magic]
    header_size = 32 if is_64 else 28
    if offset + header_size > end:
        return {
            "architecture": "unknown",
            "cryptid": None,
            "error": "truncated-header",
        }
    cpu_type, cpu_subtype, _file_type, command_count, commands_size = struct.unpack_from(
        f"{endian}IIIII", blob, offset + 4
    )
    architecture = architecture_name(cpu_type, cpu_subtype)
    cursor = offset + header_size
    commands_end = cursor + commands_size
    if commands_end > end:
        return {
            "architecture": architecture,
            "cryptid": None,
            "error": "truncated-load-commands",
        }
    cryptid: int | None = None
    for _ in range(command_count):
        if cursor + 8 > commands_end:
            return {
                "architecture": architecture,
                "cryptid": cryptid,
                "error": "truncated-load-command",
            }
        command, command_size = struct.unpack_from(f"{endian}II", blob, cursor)
        if command_size < 8 or cursor + command_size > commands_end:
            return {
                "architecture": architecture,
                "cryptid": cryptid,
                "error": "invalid-load-command",
            }
        if command == LC_ENCRYPTION_INFO and command_size < ENCRYPTION_INFO_SIZE:
            return {
                "architecture": architecture,
                "cryptid": cryptid,
                "error": "invalid-encryption-info-command",
            }
        if command == LC_ENCRYPTION_INFO_64 and command_size < ENCRYPTION_INFO_64_SIZE:
            return {
                "architecture": architecture,
                "cryptid": cryptid,
                "error": "invalid-encryption-info-64-command",
            }
        if command in (LC_ENCRYPTION_INFO, LC_ENCRYPTION_INFO_64):
            cryptid = struct.unpack_from(f"{endian}I", blob, cursor + 16)[0]
        cursor += command_size
    if cursor != commands_end:
        return {
            "architecture": architecture,
            "cryptid": cryptid,
            "error": "load-command-size-mismatch",
        }
    return {"architecture": architecture, "cryptid": cryptid}


def macho_slices(blob: bytes) -> list[dict[str, Any]]:
    magic = blob[:4]
    if magic not in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
        return [thin_macho(blob)]
    endian = ">" if magic == b"\xca\xfe\xba\xbe" else "<"
    if len(blob) < 8:
        return [{"architecture": "unknown", "cryptid": None, "error": "truncated-fat-header"}]
    count = struct.unpack_from(f"{endian}I", blob, 4)[0]
    if count > 64 or 8 + count * 20 > len(blob):
        return [{"architecture": "unknown", "cryptid": None, "error": "invalid-fat-table"}]
    result = []
    for index in range(count):
        _cpu, _subtype, offset, size, _align = struct.unpack_from(
            f"{endian}IIIII", blob, 8 + index * 20
        )
        if offset + size > len(blob):
            result.append(
                {"architecture": "unknown", "cryptid": None, "error": "truncated-fat-slice"}
            )
        else:
            result.append(thin_macho(blob, offset, size))
    return result


def plist_value(plist: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = plist.get(key)
        if value not in (None, "", []):
            return value
    return None


def classify_slices(slices: list[dict[str, Any]]) -> tuple[str, bool]:
    arm32 = [
        item for item in slices
        if (arch := item.get("architecture", "")) != "arm64"
        and (arch.startswith("arm") or arch == "xscale")
    ]
    runnable = [item for item in arm32 if item.get("cryptid") in (None, 0) and not item.get("error")]
    if runnable:
        return "candidate", False
    if any(item.get("cryptid") not in (None, 0) for item in arm32):
        return "encrypted", True
    if arm32:
        return "invalid", False
    return "unsupported-architecture", False


def app_record(
    path: Path,
    *,
    plist: dict[str, Any],
    executable: bytes,
    content_sha256: str,
    content_bytes: int,
) -> dict[str, Any]:
    slices = macho_slices(executable) if executable else []
    status, encrypted = classify_slices(slices)
    return {
        "path": str(path.resolve()),
        "file_name": path.name,
        "kind": "ipa" if path.is_file() else "app",
        "content_bytes": content_bytes,
        "content_sha256": content_sha256,
        "status": status,
        "display_name": str(plist_value(plist, "CFBundleDisplayName", "CFBundleName") or path.stem),
        "bundle_identifier": plist_value(plist, "CFBundleIdentifier"),
        "bundle_version": str(plist_value(plist, "CFBundleVersion") or ""),
        "short_version": str(plist_value(plist, "CFBundleShortVersionString") or ""),
        "minimum_os_version": str(plist_value(plist, "MinimumOSVersion") or ""),
        "device_families": plist_value(plist, "UIDeviceFamily") or [],
        "executable": plist_value(plist, "CFBundleExecutable"),
        "executable_sha256": hashlib.sha256(executable).hexdigest() if executable else None,
        "slices": slices,
        "encrypted": encrypted,
    }


def audit_ipa(path: Path) -> dict[str, Any]:
    content_sha256 = sha256_file(path)
    base = {
        "path": str(path.resolve()),
        "file_name": path.name,
        "kind": "ipa",
        "content_bytes": path.stat().st_size,
        "content_sha256": content_sha256,
    }
    try:
        with ZipFile(path) as archive:
            info_entries = [
                item
                for item in archive.infolist()
                if len(PurePosixPath(item.filename).parts) == 3
                and PurePosixPath(item.filename).parts[0] == "Payload"
                and PurePosixPath(item.filename).parts[1].lower().endswith(".app")
                and PurePosixPath(item.filename).name == "Info.plist"
            ]
            if len(info_entries) != 1:
                return {
                    **base,
                    "status": "invalid",
                    "error": f"expected one Payload/*.app/Info.plist, found {len(info_entries)}",
                }
            info_entry = info_entries[0]
            plist = plistlib.loads(archive.read(info_entry))
            executable_name = plist_value(plist, "CFBundleExecutable")
            if not executable_name:
                return {**base, "status": "invalid", "error": "missing CFBundleExecutable"}
            app_root = PurePosixPath(info_entry.filename).parent
            executable = archive.read(str(app_root / str(executable_name)))
            return app_record(
                path,
                plist=plist,
                executable=executable,
                content_sha256=content_sha256,
                content_bytes=path.stat().st_size,
            )
    except (BadZipFile, OSError, plistlib.InvalidFileException, KeyError, ValueError) as error:
        return {**base, "status": "invalid", "error": str(error)}


def audit_app(path: Path) -> dict[str, Any]:
    content_sha256 = sha256_directory(path)
    files = [item for item in path.rglob("*") if item.is_file()]
    content_bytes = sum(item.stat().st_size for item in files)
    base = {
        "path": str(path.resolve()),
        "file_name": path.name,
        "kind": "app",
        "content_bytes": content_bytes,
        "content_sha256": content_sha256,
    }
    try:
        plist = plistlib.loads((path / "Info.plist").read_bytes())
        executable_name = plist_value(plist, "CFBundleExecutable")
        if not executable_name:
            return {**base, "status": "invalid", "error": "missing CFBundleExecutable"}
        executable = (path / str(executable_name)).read_bytes()
        return app_record(
            path,
            plist=plist,
            executable=executable,
            content_sha256=content_sha256,
            content_bytes=content_bytes,
        )
    except (OSError, plistlib.InvalidFileException, ValueError) as error:
        return {**base, "status": "invalid", "error": str(error)}


def app_paths(inputs: Iterable[str]) -> list[Path]:
    found: set[Path] = set()
    for raw in inputs:
        path = Path(raw)
        if path.is_file() and path.suffix.casefold() == ".ipa":
            found.add(path.resolve())
        elif path.is_dir() and path.suffix.casefold() == ".app":
            found.add(path.resolve())
        elif path.is_dir():
            found.update(candidate.resolve() for candidate in path.rglob("*.ipa") if candidate.is_file())
            found.update(candidate.resolve() for candidate in path.rglob("*.app") if candidate.is_dir())
    return sorted(found, key=lambda item: str(item).casefold())


def build_report(paths: Iterable[Path]) -> dict[str, Any]:
    records = [audit_ipa(path) if path.is_file() else audit_app(path) for path in paths]
    by_hash: dict[str, list[str]] = {}
    by_identity: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for record in records:
        by_hash.setdefault(record["content_sha256"], []).append(record["path"])
        identifier = record.get("bundle_identifier")
        version = record.get("bundle_version")
        if identifier and version:
            by_identity.setdefault((identifier, version), []).append(record)
    collisions = []
    for (identifier, version), group in by_identity.items():
        hashes = {record["content_sha256"] for record in group}
        if len(hashes) > 1:
            collisions.append(
                {
                    "bundle_identifier": identifier,
                    "bundle_version": version,
                    "copies": [
                        {"path": record["path"], "content_sha256": record["content_sha256"]}
                        for record in group
                    ],
                }
            )
    counts: dict[str, int] = {}
    for record in records:
        counts[record["status"]] = counts.get(record["status"], 0) + 1
    return {
        "schema": 1,
        "archives": len(records),
        "unique_payloads": len(by_hash),
        "status_counts": counts,
        "duplicates": [group for group in by_hash.values() if len(group) > 1],
        "identity_collisions": collisions,
        "apps": records,
    }


def print_summary(report: dict[str, Any]) -> None:
    print(
        f"Audited {report['archives']} app(s); "
        f"{report['unique_payloads']} unique payload(s)."
    )
    counts = report["status_counts"]
    if counts:
        print("Status: " + ", ".join(f"{key}={counts[key]}" for key in sorted(counts)))
    if report["duplicates"]:
        print(f"Exact duplicate groups: {len(report['duplicates'])}")
    if report["identity_collisions"]:
        print(f"Bundle/version collisions: {len(report['identity_collisions'])}")
    for app in report["apps"]:
        identity = app.get("bundle_identifier") or "?"
        version = app.get("bundle_version") or "?"
        detail = f" [{app.get('error')}]" if app.get("error") else ""
        print(f"{app['status']:<24} {app['file_name']} ({identity} {version}){detail}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "paths",
        nargs="*",
        default=[str(Path(__file__).resolve().parent.parent / "ipas")],
        help="IPA files, .app bundles or directories to scan (default: ipas)",
    )
    parser.add_argument("--output", help="write the complete JSON report to this path")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a summary")
    parser.add_argument(
        "--require-runnable",
        action="store_true",
        help="exit non-zero when any discovered app is not a decrypted ARM32 candidate",
    )
    args = parser.parse_args()
    paths = app_paths(args.paths)
    report = build_report(paths)
    encoded = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        Path(args.output).write_text(encoded, encoding="utf-8")
    if args.json:
        print(encoded, end="")
    else:
        print_summary(report)
    if not paths:
        return 2
    if args.require_runnable and any(app["status"] != "candidate" for app in report["apps"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

