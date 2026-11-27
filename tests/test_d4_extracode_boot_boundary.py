"""D4.3 contract tests: boot-critical extracode/host-free boundary.

Pins safe, grounded behavior only:
- Boot-critical extracodes named by the D4 plan remain explicitly classified in
  the dispatch table; hardware-path execution requires explicit callbacks and
  never silently falls back to hosted BlockIo/DubnaIO services.
- HardwareIoPath/HardwareIoProfile refuse unsupported extracodes explicitly.
- Default BlockMachine/S7 path is unchanged by importing profile modules.
- No hardware OS boot proof is claimed.

This test does NOT claim hardwareOsBootProven, does NOT remap 0x141 to 0x140,
and does NOT introduce host substitution, BlockIo, DubnaIO, or fake boot.
"""

from pathlib import Path
import json
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import extracode_dispatch as dispatch_module  # noqa: E402
import hardware_io_path as path_module  # noqa: E402
import hardware_io_profile as profile_module  # noqa: E402
from extracode_dispatch import (  # noqa: E402
    DISPATCH_TABLE,
    HARDWARE,
    HOSTED,
    ExtracodeDispatch,
    UnsupportedExtracode as DispatchUnsupportedExtracode,
)
from hardware_io_path import (  # noqa: E402
    HardwareIoPath,
    UnsupportedExtracode as PathUnsupportedExtracode,
)
from hardware_io_profile import HardwareIoProfile  # noqa: E402
from machine_core import BlockMachine, UnsupportedInstruction  # noqa: E402


# D4-named boot-critical extracodes. Assert their *actual* dispatch-table
# classification; do not normalize or remap kinds.
BOOT_CRITICAL_EXTRACODES = (
    "*64", "*50", "*61", "*63", "*65", "*67", "*72", "*75", "*76",
)

EXPECTED_DISPATCH_KINDS = {
    "*50": HOSTED,
    "*61": HARDWARE,
    "*63": HOSTED,
    "*64": HARDWARE,
    "*65": HOSTED,
    "*67": HARDWARE,
    "*72": HOSTED,
    "*75": HARDWARE,
    "*76": HOSTED,
}


class _Cell:
    def __init__(self, value=0):
        self.value = value

    def clock(self, value):
        self.value = value


class _Address:
    def __init__(self):
        self.m = [0] * 16

    def get_m(self, index):
        return self.m[index]

    def set_m(self, index, value):
        self.m[index] = value


class _Memory:
    def __init__(self):
        self.words = {}

    def read_math(self, address):
        return self.words.get(address & 0x7FFF, 0)


class _FakeMachine:
    def __init__(self):
        self.a = _Cell(0o123456)
        self.address = _Address()
        self.address.set_m(14, 0o500)
        self.memory = _Memory()
        self.halted = False


class D4ExtracodeBootBoundaryContractTests(unittest.TestCase):
    def test_boot_critical_extracodes_are_present_and_classified_as_actual(self):
        self.assertEqual(set(BOOT_CRITICAL_EXTRACODES),
                         set(EXPECTED_DISPATCH_KINDS))
        for name in BOOT_CRITICAL_EXTRACODES:
            with self.subTest(name=name):
                self.assertIn(name, DISPATCH_TABLE)
                entry = DISPATCH_TABLE[name]
                self.assertEqual(entry.kind, EXPECTED_DISPATCH_KINDS[name])
                self.assertIn(entry.kind, (HOSTED, HARDWARE))
                # Contract boundary: entry is explicit; no hidden host fallback.
                self.assertTrue(entry.side_effects)
                self.assertTrue(entry.source)

    def test_dispatch_without_callback_refuses_explicitly_no_host_fallback(self):
        dispatch = ExtracodeDispatch()
        for name in BOOT_CRITICAL_EXTRACODES:
            with self.subTest(name=name):
                machine = _FakeMachine()
                before_a = machine.a.value
                before_m14 = machine.address.get_m(14)
                before_halted = machine.halted
                with self.assertRaises(DispatchUnsupportedExtracode) as caught:
                    dispatch.dispatch(name, {}, machine)
                exc = caught.exception
                self.assertEqual(exc.name, name)
                self.assertEqual(exc.kind, DISPATCH_TABLE[name].kind)
                # No silent success, no host substitution.
                self.assertTrue(exc.reason)
                if DISPATCH_TABLE[name].kind == HOSTED:
                    self.assertIn("BlockIo is not substituted", exc.reason)
                else:
                    self.assertIn("no hardware callback is registered", exc.reason)
                # Refusal must not mutate observable machine state.
                self.assertEqual(machine.a.value, before_a)
                self.assertEqual(machine.address.get_m(14), before_m14)
                self.assertEqual(machine.halted, before_halted)
                self.assertEqual(dispatch.registered_callbacks, ())

    def test_hardware_io_path_refuses_boot_critical_extracodes_explicitly(self):
        machine = BlockMachine()
        path = HardwareIoPath(machine)
        machine.a.clock(0o123456)
        for name in BOOT_CRITICAL_EXTRACODES:
            with self.subTest(name=name):
                before_a = machine.a.value
                before_halted = machine.halted
                before_transfers = len(path.transfers)
                before_words = path.report()["transferred_words"]
                with self.assertRaises(PathUnsupportedExtracode) as caught:
                    path(name, 0o42, machine)
                exc = caught.exception
                self.assertEqual(exc.name, name)
                self.assertTrue(exc.reason)
                self.assertEqual(machine.a.value, before_a)
                self.assertEqual(machine.halted, before_halted)
                self.assertEqual(len(path.transfers), before_transfers)
                self.assertEqual(path.report()["transferred_words"], before_words)
        self.assertEqual(path.report()["pending"], 0)
        self.assertFalse(path.halted)

    def test_hardware_io_profile_path_refuses_boot_critical_extracodes(self):
        machine = BlockMachine()
        profile = HardwareIoProfile(machine)
        machine.a.clock(0o7654321)
        for name in BOOT_CRITICAL_EXTRACODES:
            with self.subTest(name=name):
                before_a = machine.a.value
                before_halted = machine.halted
                with self.assertRaises(PathUnsupportedExtracode) as caught:
                    profile.path(name, 0o7, machine)
                self.assertEqual(caught.exception.name, name)
                self.assertEqual(machine.a.value, before_a)
                self.assertEqual(machine.halted, before_halted)
        report = profile.report()
        self.assertEqual(report["transfer_count"], 0)
        self.assertEqual(report["transferred_words"], 0)
        self.assertEqual(report["pending"], 0)

    def test_default_block_machine_unchanged_by_importing_profile_modules(self):
        # Importing contract/profile modules must not install hosted services or
        # mutate BlockMachine defaults.
        default_machine = BlockMachine()
        self.assertIsNone(default_machine.extracode)
        self.assertFalse(default_machine.halted)

        # An unattached profile object must not alter an unrelated default machine.
        profile = HardwareIoProfile()
        self.assertFalse(profile.attached)
        self.assertIsNone(default_machine.extracode)

        # Modules must not expose hosted BlockIo/DubnaIO surfaces.
        for module in (dispatch_module, path_module, profile_module):
            for symbol in ("BlockIo", "DubnaIO", "block_io", "dubna", "drum"):
                self.assertNotIn(symbol, vars(module), f"{module.__name__}.{symbol}")

        # Default machine still has no extracode service attached after imports.
        fresh = BlockMachine()
        self.assertIsNone(fresh.extracode)
        # Known extracode without attached service is refused explicitly by core.
        # *64 is opcode 0o64 in the 24-bit half-word; place it in the left half.
        left_half = (0o64 << 12)  # eff=0
        fresh.memory.write_math(0, left_half << 24)
        fresh.fetch.k = 0
        fresh.fetch.half = 0
        with self.assertRaises(UnsupportedInstruction) as caught:
            fresh.step()
        self.assertIn("hosted service is not attached", str(caught.exception))

    def test_reports_have_no_hardware_os_boot_proven_claim(self):
        dispatch = ExtracodeDispatch()
        dispatch_report = dispatch.report()
        json.dumps(dispatch_report)
        # Dispatch report is a contract table; it must not claim boot proof.
        self.assertNotIn("hardwareOsBootProven", dispatch_report)
        self.assertNotIn("hardware_os_boot_proven", dispatch_report)

        profile = HardwareIoProfile()
        profile_report = profile.report()
        json.dumps(profile_report)
        self.assertEqual(profile_report["timing_status"], "unknown")
        if "hardwareOsBootProven" in profile_report:
            self.assertFalse(profile_report["hardwareOsBootProven"])
        self.assertIn("none", profile_report["host_services"].lower())

        attached = HardwareIoProfile(BlockMachine())
        attached_report = attached.report()
        json.dumps(attached_report)
        if "hardwareOsBootProven" in attached_report:
            self.assertFalse(attached_report["hardwareOsBootProven"])
        self.assertEqual(attached_report["timing_status"], "unknown")


if __name__ == "__main__":
    unittest.main()
