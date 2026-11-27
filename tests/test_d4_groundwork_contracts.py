"""D4 groundwork contracts: hosted boundary, opt-in hardware path, no fake boot.

These tests pin existing invariants for the D4 (cold OS boot on target
hardware) groundwork slice. They must pass on the current codebase and must not
require changes to default runtime behavior.
"""

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from block_io import BlockIo  # noqa: E402
from extracode_dispatch import ExtracodeDispatch, UnsupportedExtracode as DispatchUnsupported  # noqa: E402
from hardware_io_path import HardwareIoPath, UnsupportedExtracode as PathUnsupported  # noqa: E402
from hardware_io_profile import HardwareIoProfile, HardwareIoProfileError  # noqa: E402
from interrupt_delivery import InterruptDelivery, UnsupportedDelivery  # noqa: E402
from machine_core import BlockMachine  # noqa: E402


class D4GroundworkContractsTests(unittest.TestCase):
    def test_default_machine_has_no_host_free_guest_os_boot(self):
        machine = BlockMachine()

        # Default execution path has no extracode service installed.
        self.assertIsNone(machine.extracode)
        # Hardware blocks are integrated by default, but that is not OS boot.
        self.assertIsNotNone(machine.hardware_blocks)
        self.assertIsNone(machine.observe_modules)

        # Hosted I/O is explicit opt-in only.
        io = machine.attach_block_io()
        self.assertIsInstance(io, BlockIo)
        self.assertIs(machine.extracode, io)

    def test_hardware_io_profile_is_explicit_opt_in(self):
        default_machine = BlockMachine()
        self.assertIsNone(default_machine.extracode)

        profile = HardwareIoProfile()
        self.assertFalse(profile.attached)
        self.assertIsNone(profile.machine)
        self.assertIsNone(profile.path)

        # Constructing/holding an unbound profile must not change another machine.
        self.assertIsNone(default_machine.extracode)

        machine = BlockMachine()
        sentinel = object()
        machine.extracode = sentinel
        with self.assertRaises(HardwareIoProfileError):
            HardwareIoProfile(machine)
        self.assertIs(machine.extracode, sentinel)

        attached = HardwareIoProfile(machine, replace_extracode=True)
        self.assertIs(machine.extracode, attached.path)
        self.assertIsInstance(attached.path, HardwareIoPath)
        self.assertTrue(attached.report()["attached"])

    def test_unsupported_extracodes_are_not_silently_substituted(self):
        machine = BlockMachine()
        path = HardwareIoPath(machine)

        for name in ("*64", "*50", "*61", "*63", "*65", "*67", "*72", "*75", "*76"):
            with self.subTest(name=name):
                with self.assertRaises(PathUnsupported) as caught:
                    path(name, 0o42, machine)
                self.assertEqual(caught.exception.name, name)
                self.assertTrue(caught.exception.reason)

        self.assertFalse(machine.halted)
        self.assertEqual(path.transfers, [])
        self.assertEqual(path.report()["transferred_words"], 0)
        self.assertIn("none", path.report()["host_services"].lower())

        dispatch = ExtracodeDispatch()
        for name in ("*64", "*50", "*70", "*61"):
            with self.subTest(dispatch=name):
                with self.assertRaises(DispatchUnsupported):
                    dispatch.dispatch(name, {}, BlockMachine())

    def test_interrupt_delivery_refuses_external_vector(self):
        delivery = InterruptDelivery()
        with self.assertRaises(UnsupportedDelivery) as caught:
            delivery.deliver_signal(1, 0, 0, vector=0x141, source="external")
        self.assertEqual(caught.exception.vector, 0x141)
        self.assertIn("0x140", str(caught.exception))

    def test_s7_boundary_docs_remain_hosted_and_unproven(self):
        status = (SIM / "docs" / "s7-boot-status.md").read_text(encoding="utf-8")
        self.assertIn("hardwareOsBootProven: false", status)
        self.assertIn("D4", status)
        self.assertRegex(status.lower(), r"hosted")

        plan = (SIM / "docs" / "hardware-implementation-plan.md").read_text(
            encoding="utf-8")
        self.assertIn("hardwareOsBootProven: false", plan)
        self.assertIn("D4", plan)

        import block_io as block_io_module

        block_io_doc = " ".join((block_io_module.__doc__ or "").lower().split())
        self.assertIn("hosted block-i/o boundary", block_io_doc)
        self.assertIn("do not execute besm instructions", block_io_doc)


if __name__ == "__main__":
    unittest.main()