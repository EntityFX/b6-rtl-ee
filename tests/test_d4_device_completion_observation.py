"""D4.3 device-completion observation boundary contracts.

These tests pin only currently exposed behavior around device-completion
observation. They do not claim hardware OS boot proof, guest interrupt
delivery, completion-delay timing, or hosted I/O substitution.
"""

from pathlib import Path
import json
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import hardware_io_path as path_module  # noqa: E402
import hardware_io_profile as profile_module  # noqa: E402
from hardware_io_path import HardwareIoPath  # noqa: E402
from hardware_io_profile import HardwareIoProfile, HardwareIoProfileError  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from uvu_transfer import ZONE_WORDS  # noqa: E402

MASK48 = (1 << 48) - 1
EXTRA_OP = {"*70": 56, "*74": 60}


def extra_half(name, eff=0):
    eff &= 0x7FFF
    half = (EXTRA_OP[name] << 12) | (eff & 0xFFF)
    if eff & 0x7000:
        half |= 1 << 18
    return half & 0xFFFFFF


def e70_disk(unit, zone, is_read, page=1):
    control = ((unit & 0x3F) << 12) | ((page & 0x1F) << 30) | (zone & 0xFFF)
    if is_read:
        control |= 1 << 39
    return control


class D4DeviceCompletionObservationTests(unittest.TestCase):
    def test_reports_expose_unknown_timing_and_no_completion_delay_claim(self):
        path_report = HardwareIoPath().report()
        profile_report = HardwareIoProfile().report()

        self.assertEqual(path_report["timing_status"], "unknown")
        self.assertEqual(profile_report["timing_status"], "unknown")

        path_assumptions = " ".join(path_report["assumptions"]).lower()
        path_unmodelled = " ".join(path_report["unmodelled"]).lower()
        profile_assumptions = " ".join(profile_report["assumptions"]).lower()
        profile_unmodelled = " ".join(profile_report["unmodelled"]).lower()

        self.assertIn("no completion delay or interrupt latency is claimed",
                      path_assumptions)
        self.assertIn("asynchronous completion delay, interrupt latency and electrical timing",
                      path_unmodelled)
        self.assertIn("no completion delay or interrupt latency is claimed",
                      profile_assumptions)
        self.assertIn("asynchronous completion delay, interrupt latency and electrical timing",
                      profile_unmodelled)

        for report in (path_report, profile_report):
            text = json.dumps(report, sort_keys=True).lower()
            self.assertNotIn("hardwareosbootproven", text)
            self.assertNotIn("completion delay is known", text)
            self.assertNotIn("timing proven", text)

    def test_ready_bits_observable_without_guest_delivery_claim(self):
        machine = BlockMachine()
        profile = HardwareIoProfile(machine, auto_run=False)
        path = profile.path
        profile.attach_disk(0, [0] * ZONE_WORDS, read_only=True)

        ready_before = path.ready()
        self.assertTrue(ready_before["bound"])
        for key in ("channel3_free", "channel4_free", "drum1_free",
                    "drum2_free", "bits"):
            self.assertIn(key, ready_before)

        machine.a.clock(e70_disk(24, 0, is_read=True, page=1))
        machine.step(extra_half("*70", 0))

        pending_ready = path.ready()
        self.assertEqual(path.status()["pending"], 1)
        self.assertFalse(pending_ready["channel3_free"])

        executed = profile.run_pending()
        self.assertEqual(executed, 1032)
        done_ready = path.ready()
        self.assertEqual(path.status()["pending"], 0)
        self.assertTrue(done_ready["channel3_free"])

        # Ready bits are observable, but reports must not claim guest delivery.
        for report in (path.report(), profile.report(), path.adapter.report()):
            text = json.dumps(report, sort_keys=True).lower()
            self.assertNotIn("guest handler delivered", text)
            self.assertNotIn("interrupt delivered to guest", text)
            self.assertNotIn("guest interrupt handler wired", text)

        adapter_report = path.adapter.report()
        self.assertEqual(adapter_report["timing_status"], "unknown")
        self.assertIn("ready_source", adapter_report)
        self.assertIn("engine.interrupt_bits", adapter_report["ready_source"])

    def test_no_device_completion_interrupt_controller_guest_handler_wiring(self):
        # Modules in this slice expose observation/state only; no guest handler.
        for module in (path_module, profile_module):
            self.assertFalse(hasattr(module, "deliver_guest_interrupt"))
            self.assertFalse(hasattr(module, "GuestInterruptHandler"))
            src = Path(module.__file__).read_text(encoding="utf-8").lower()
            self.assertNotIn("guest handler", src)
            self.assertNotIn("deliver_interrupt", src)
            self.assertNotIn("interrupt controller -> guest", src)

        path_report = HardwareIoPath().report()
        profile_report = HardwareIoProfile().report()
        self.assertIn("guest os extracode/interrupt handler and s7 boot integration",
                      " ".join(path_report["unmodelled"]).lower())
        self.assertIn("guest os extracode/interrupt handler and the hosted service table",
                      " ".join(profile_report["unmodelled"]).lower())

        # Adapter/engine ready observation is not guest delivery wiring.
        machine = BlockMachine()
        profile = HardwareIoProfile(machine)
        profile.attach_disk(0, [0] * ZONE_WORDS, read_only=True)
        machine.a.clock(e70_disk(24, 0, is_read=True, page=1))
        machine.step(extra_half("*70", 0))
        self.assertTrue(profile.path.ready()["channel3_free"])
        self.assertFalse(machine.halted)

    def test_opt_in_attach_only_and_no_host_blockio_dubna_substitution(self):
        default_machine = BlockMachine()
        self.assertIsNone(default_machine.extracode)

        profile = HardwareIoProfile()
        self.assertFalse(profile.attached)
        self.assertIsNone(default_machine.extracode)

        machine = BlockMachine()
        sentinel = object()
        machine.extracode = sentinel
        with self.assertRaises(HardwareIoProfileError):
            HardwareIoProfile(machine)
        self.assertIs(machine.extracode, sentinel)

        attached = HardwareIoProfile(machine, replace_extracode=True)
        self.assertIs(machine.extracode, attached.path)
        self.assertIsNone(default_machine.extracode)

        for module in (profile_module, path_module):
            for symbol in ("BlockIo", "DubnaIO", "block_io", "dubna"):
                self.assertNotIn(symbol, vars(module))

        for report in (attached.report(), attached.path.report()):
            self.assertIn("none", report["host_services"].lower())
            text = json.dumps(report, sort_keys=True).lower()
            self.assertNotIn("host substitution", text)


if __name__ == "__main__":
    unittest.main()
