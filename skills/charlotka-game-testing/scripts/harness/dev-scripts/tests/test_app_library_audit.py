import importlib.util
import plistlib
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "app-library-audit.py"
SPEC = importlib.util.spec_from_file_location("app_library_audit", SCRIPT)
assert SPEC and SPEC.loader
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


def macho_with_commands(commands, *, command_count, subtype=6):
    header = b"\xce\xfa\xed\xfe" + struct.pack(
        "<IIIIII", AUDIT.CPU_TYPE_ARM, subtype, 2, command_count, len(commands), 0
    )
    return header + commands


def macho(*, subtype=6, cryptid=0):
    if cryptid is None:
        return macho_with_commands(b"", command_count=0, subtype=subtype)
    command = struct.pack("<IIIII", AUDIT.LC_ENCRYPTION_INFO, 20, 0, 0, cryptid)
    return macho_with_commands(command, command_count=1, subtype=subtype)


def write_ipa(path, *, identifier="com.example.game", version="1", executable=None):
    executable = executable or macho()
    plist = {
        "CFBundleDisplayName": "Example Game",
        "CFBundleIdentifier": identifier,
        "CFBundleVersion": version,
        "CFBundleExecutable": "Example",
        "MinimumOSVersion": "3.0",
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Payload/Example.app/Info.plist", plistlib.dumps(plist))
        archive.writestr("Payload/Example.app/Example", executable)


class MachOTests(unittest.TestCase):
    def test_arm_subtype_and_cryptid_are_reported(self):
        self.assertEqual(
            AUDIT.macho_slices(macho(subtype=6, cryptid=1)),
            [{"architecture": "armv6", "cryptid": 1}],
        )

    def test_decrypted_arm_slice_is_candidate(self):
        status, encrypted = AUDIT.classify_slices(AUDIT.macho_slices(macho(cryptid=0)))
        self.assertEqual(status, "candidate")
        self.assertFalse(encrypted)

    def test_encrypted_arm_slice_is_rejected(self):
        status, encrypted = AUDIT.classify_slices(AUDIT.macho_slices(macho(cryptid=1)))
        self.assertEqual(status, "encrypted")
        self.assertTrue(encrypted)

    def test_absent_encryption_command_remains_a_candidate(self):
        slices = AUDIT.macho_slices(macho(cryptid=None))
        self.assertEqual(slices, [{"architecture": "armv6", "cryptid": None}])
        self.assertEqual(AUDIT.classify_slices(slices), ("candidate", False))

    def test_short_encryption_commands_are_invalid(self):
        for command, expected_error in [
            (
                struct.pack("<II", AUDIT.LC_ENCRYPTION_INFO, 12) + b"\0" * 4,
                "invalid-encryption-info-command",
            ),
            (
                struct.pack("<II", AUDIT.LC_ENCRYPTION_INFO_64, 20) + b"\0" * 12,
                "invalid-encryption-info-64-command",
            ),
        ]:
            with self.subTest(expected_error=expected_error):
                slices = AUDIT.macho_slices(
                    macho_with_commands(command, command_count=1)
                )
                self.assertEqual(slices[0]["error"], expected_error)
                self.assertEqual(AUDIT.classify_slices(slices), ("invalid", False))

    def test_unparsed_load_command_bytes_are_invalid(self):
        extra = struct.pack("<II", 0x777, 8)
        slices = AUDIT.macho_slices(
            macho_with_commands(extra, command_count=0)
        )
        self.assertEqual(slices[0]["error"], "load-command-size-mismatch")
        self.assertEqual(AUDIT.classify_slices(slices), ("invalid", False))

    def test_decrypted_arm64_does_not_rescue_encrypted_arm32(self):
        slices = [
            {"architecture": "armv7", "cryptid": 1},
            {"architecture": "arm64", "cryptid": 0},
        ]
        self.assertEqual(AUDIT.classify_slices(slices), ("encrypted", True))
        self.assertEqual(
            AUDIT.classify_slices([slices[1]]),
            ("unsupported-architecture", False),
        )


class LibraryTests(unittest.TestCase):
    def test_audit_reads_identity_from_bundle(self):
        with tempfile.TemporaryDirectory() as temporary:
            ipa = Path(temporary) / "misleading-name.ipa"
            write_ipa(ipa, identifier="com.real.identifier", version="42")
            record = AUDIT.audit_ipa(ipa)
        self.assertEqual(record["display_name"], "Example Game")
        self.assertEqual(record["bundle_identifier"], "com.real.identifier")
        self.assertEqual(record["bundle_version"], "42")
        self.assertEqual(record["status"], "candidate")

    def test_report_separates_exact_duplicates_from_identity_collisions(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "first.ipa"
            duplicate = root / "duplicate.ipa"
            collision = root / "collision.ipa"
            write_ipa(first)
            duplicate.write_bytes(first.read_bytes())
            write_ipa(collision, executable=macho() + b"different")
            report = AUDIT.build_report([first, duplicate, collision])
        self.assertEqual(report["archives"], 3)
        self.assertEqual(report["unique_payloads"], 2)
        self.assertEqual(len(report["duplicates"]), 1)
        self.assertEqual(len(report["identity_collisions"]), 1)


if __name__ == "__main__":
    unittest.main()

