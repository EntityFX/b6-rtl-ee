"""D4 hardware I/O profile boundary contracts (no boot proof, opt-in only).

These tests pin safe contract boundaries around the hardware I/O profile/path:
- opt-in attachment only, default S7/default machine path unchanged
- no hosted BlockIo/DubnaIO substitution or import/use by the profile
- unsupported extracodes rejected explicitly (no silent fallback)
- no hardware OS boot proof claim
- no 0x141->0x140 remap claim

They intentionally do not claim hardwareOsBootProven.
"""

from pathlib import Path
import json
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import hardware_io_path as path_module  # noqa: E402
import hardware_io_profile as profile_module  # noqa: E402
from hardware_io_path import HardwareIoPath, UnsupportedExtracode  # noqa: E402
from hardware_io_profile import HardwareIoProfile, HardwareIoProfileError  # noqa: E402
from machine_core import BlockMachine  # noqa: E402


EXTRA_OP = {"*50": 40, "*61": 49, "*64": 52, "*70": 56, "*74": 60}


def extra_half(name, eff=0):
    eff &= 0x7FFF
    half = (EXTRA_OP[name] << 12) | (eff & 0xFFF)
    if eff & 0x7000:
        half |= 1 << 18
    return half & 0xFFFFFF


class D4HardwareIoContractTests(unittest.TestCase):
    def test_report_marks_timing_unknown_and_no_boot_proof_claim(self):
        profile = HardwareIoProfile()
        report = profile.report()

        # Contract: timing is not claimed as known/proven.
        self.assertEqual(report["timing_status"], "unknown")

        # Contract: no hardware OS boot proof claim. If a field exists, it must
        # be false; absence is also acceptable because we do not invent claims.
        if "hardwareOsBootProven" in report:
            self.assertFalse(report["hardwareOsBootProven"])

        # Explicit unsupported/assumption boundaries must be present.
        self.assertIsInstance(report["unsupported"], dict)
        self.assertTrue(report["unsupported"])
        self.assertIsInstance(report["assumptions"], list)
        self.assertTrue(report["assumptions"])
        self.assertIsInstance(report["unmodelled"], list)
        self.assertTrue(report["unmodelled"])
        self.assertIn("host_services", report)
        self.assertIn("none", report["host_services"].lower())

        # Report must remain JSON-serializable for tooling.
        json.dumps(report)

    def test_attaching_profile_is_opt_in_and_does_not_use_hosted_block_io(self):
        default_machine = BlockMachine()
        self.assertIsNone(default_machine.extracode)

        profile = HardwareIoProfile()
        self.assertFalse(profile.attached)
        self.assertIsNone(profile.machine)
        self.assertIsNone(profile.path)
        # Holding an unbound profile must not alter a default machine.
        self.assertIsNone(default_machine.extracode)

        machine = BlockMachine()
        sentinel = object()
        machine.extracode = sentinel
        with self.assertRaises(HardwareIoProfileError):
            HardwareIoProfile(machine)
        self.assertIs(machine.extracode, sentinel)

        attached = HardwareIoProfile(machine, replace_extracode=True)
        self.assertTrue(attached.attached)
        self.assertIs(machine.extracode, attached.path)
        self.assertIsInstance(attached.path, HardwareIoPath)

        # Default machine remains untouched by the explicit opt-in attachment.
        self.assertIsNone(default_machine.extracode)

        # Profile/path modules must not expose hosted BlockIo/DubnaIO surfaces.
        for module in (profile_module, path_module):
            for symbol in ("BlockIo", "DubnaIO", "block_io", "dubna", "drum"):
                self.assertNotIn(symbol, vars(module), f"{module.__name__}.{symbol}")

        report = attached.report()
        self.assertIn("none", report["host_services"].lower())
        self.assertNotEqual(type(attached.path).__name__, "BlockIo")

    def test_unsupported_extracodes_rejected_explicitly_no_silent_fallback(self):
        machine = BlockMachine()
        path = HardwareIoPath(machine)
        machine.a.clock(0o123456)

        for name in ("*64", "*50", "*61", "*63", "*65", "*67", "*72", "*75", "*76"):
            with self.subTest(name=name):
                before_halted = machine.halted
                before_a = machine.a.value
                before_transfers = list(path.transfers)
                with self.assertRaises(UnsupportedExtracode) as caught:
                    path(name, 0o42, machine)
                self.assertEqual(caught.exception.name, name)
                self.assertTrue(caught.exception.reason)
                self.assertEqual(machine.a.value, before_a)
                self.assertEqual(machine.halted, before_halted)
                self.assertEqual(path.transfers, before_transfers)

        self.assertFalse(machine.halted)
        self.assertEqual(path.report()["transferred_words"], 0)
        self.assertEqual(path.report()["pending"], 0)
        rejected = [entry["name"] for entry in path.rejected_calls]
        self.assertEqual(len(path.rejected_calls), 9)
        self.assertEqual(rejected, ["*64", "*50", "*61", "*63", "*65", "*67", "*72", "*75", "*76"])

    def test_no_0x141_remap_claim_in_hardware_io_profile_or_path(self):
        # D4 contract: external 0x141 must not be remapped to 0x140. The
        # hardware I/O profile/path handles extracode ABI, not interrupt
        # delivery remapping; assert they make no 0x141->0x140 remap claim.
        for module in (profile_module, path_module):
            src = Path(module.__file__).read_text(encoding="utf-8").lower()
            self.assertNotIn("0x141", src, f"{module.__name__} mentions 0x141")
            self.assertNotIn("remap 0x141", src)
            self.assertNotIn("0x141 to 0x140", src)
            self.assertNotIn("remapped to 0x140", src)

        profile_report = HardwareIoProfile().report()
        report_text = json.dumps(profile_report, sort_keys=True).lower()
        self.assertNotIn("0x141", report_text)
        self.assertNotIn("remap", report_text)

        path_report = HardwareIoPath().report()
        path_text = json.dumps(path_report, sort_keys=True).lower()
        self.assertNotIn("0x141", path_text)
        self.assertNotIn("remapped to 0x140", path_text)


if __name__ == "__main__":
    unittest.main()
