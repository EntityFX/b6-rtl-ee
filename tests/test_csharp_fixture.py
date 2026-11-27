import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from csharp_fixture import checked_file, load_fixture


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.payload = bytearray(32768 * 6)
        self.payload[1032 * 6:1033 * 6] = (0x1A7FFB038602).to_bytes(6, "big")
        self.payload[-6:] = ((1 << 48) - 1).to_bytes(6, "big")
        (self.root / "memory.bin").write_bytes(self.payload)
        (self.root / "input.dub").write_bytes(b"*name test\n")
        self.manifest = {
            "schema": "besm6-csharp-fixture-v1", "loadKind": "hosted-monsys-bootstrap",
            "physicalControlBits": "absent-in-functional-memory-do-not-invent",
            "execution": "not-executed", "hardwareOsBootProven": False,
            "source": {"jobSha256": hashlib.sha256(b"*name test\n").hexdigest()},
            "memory": {"file": "memory.bin", "sha256": hashlib.sha256(self.payload).hexdigest(),
                       "format": "word48-be6", "words": 32768},
            "cpu": {"k": 1032, "a": 42, "y": 101, "r": 6, "c": 18,
                    "applyC": True, "rightHalf": True, "m": [0] + list(range(1, 16))},
            "media": [],
        }

    def save(self):
        path = self.root / "fixture.json"
        path.write_text(json.dumps(self.manifest), encoding="utf-8")
        return path

    def test_complete_load_preserves_state_payload_and_absence_of_controls(self):
        fixture = load_fixture(self.save(), lanes=32)
        self.assertEqual(fixture.memory.read_raw(1032), 0x1A7FFB038602)
        self.assertEqual(fixture.memory.read_raw(32767), (1 << 48) - 1)
        self.assertEqual(fixture.registers.register("A").value, 42)
        self.assertEqual(fixture.registers.register("Y").value, 101)
        self.assertEqual(fixture.registers.register("M16").value, 18)
        self.assertEqual(fixture.registers.register("M15").value, 15)
        self.assertEqual(fixture.registers.register("ApplyC").value, 1)
        self.assertEqual(fixture.registers.register("H").value, 1)
        self.assertFalse(fixture.physical_control_bits_present)
        self.assertFalse(fixture.summary()["hardware_os_boot_proven"])

    def test_hash_and_format_errors_are_not_ignored(self):
        description = self.manifest["memory"].copy()
        description["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA256"):
            checked_file(self.root, description)
        description = self.manifest["memory"].copy()
        description["format"] = "simh-tap-records"
        with self.assertRaisesRegex(ValueError, "word48"):
            checked_file(self.root, description)

    def test_path_escape_is_rejected_before_reading(self):
        description = {**self.manifest["memory"], "file": "../outside.bin"}
        with self.assertRaisesRegex(ValueError, "escapes"):
            checked_file(self.root, description)

    def test_invalid_register_width_does_not_silently_truncate(self):
        self.manifest["cpu"]["r"] = 64
        with self.assertRaisesRegex(ValueError, "Invalid R"):
            load_fixture(self.save())

    def test_bad_job_hash_and_false_boot_claim_are_rejected(self):
        self.manifest["source"]["jobSha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Job hash"):
            load_fixture(self.save())
        self.manifest["hardwareOsBootProven"] = True
        with self.assertRaisesRegex(ValueError, "load-time"):
            load_fixture(self.save())


if __name__ == "__main__":
    unittest.main()
