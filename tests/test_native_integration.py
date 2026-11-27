"""W1 opt-in integration: default path unchanged, native path owns entries."""

from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "harness"))

import dubna as D  # noqa: E402
from machine_core import BlockMachine, UnsupportedInstruction  # noqa: E402
from native_profile import NativeProfile  # noqa: E402
from memory_control_policy import Word50Policy  # noqa: E402

EXTRACODE_70_VECTOR = 0x178
EXTERNAL_VECTOR = 0x141


def command_word(data):
    return Word50Policy.form(data, False, False)


class NativeIntegrationTests(unittest.TestCase):
    def test_default_machine_stays_hosted_and_has_no_native_profile(self):
        calls = []

        def hosted(name, eff, machine):
            calls.append((name, eff, machine.address.get_m(14)))
            return None

        machine = BlockMachine(extracode=hosted)
        self.assertIsNone(machine.native_profile)
        step = machine.step(D.encode_half("*70", 10))
        self.assertEqual(step.name, "*70")
        self.assertEqual(calls, [("*70", 10, 10)])
        self.assertIsNone(step.jump)

    def test_default_machine_without_host_service_refuses_explicitly(self):
        machine = BlockMachine()
        with self.assertRaises(UnsupportedInstruction):
            machine.step(D.encode_half("*70", 10))

    def test_native_extracode_enters_guest_vector_without_hosted_callback(self):
        calls = []

        def hosted(name, eff, machine):
            calls.append(name)
            return None

        machine = BlockMachine(extracode=hosted, native_profile=NativeProfile)
        self.assertIs(machine.native_profile.machine, machine)
        machine.native_profile.memory.initialize()
        step = machine.step(D.encode_half("*70", 10))
        self.assertEqual(step.name, "*70")
        self.assertEqual(calls, [])
        self.assertEqual(machine.fetch.k, EXTRACODE_70_VECTOR)
        self.assertEqual(machine.address.get_m(14), 10)
        self.assertEqual(machine.supervisor_block.mode, 1)
        self.assertEqual(machine.supervisor_block.saved_flags & 0x330, 0)
        report = machine.native_profile.report()
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertIn("hosted_service_dispatch", report["unsupported"])

    def test_native_fetch_uses_bridge_not_raw_math_memory(self):
        machine = BlockMachine(native_profile=NativeProfile)
        bridge = machine.native_profile.memory
        bridge.initialize()
        raw = command_word(0o040100)
        bridge.import_raw50(0o2000, raw)
        self.assertEqual(machine.native_profile.fetch_word(0o2000), 0o040100)
        self.assertEqual(len(bridge.snapshot()["brs"]), 1)
        self.assertEqual(bridge.snapshot()["brs"][0][1], raw)

    def test_external_delivery_is_sample_boundary_and_gated(self):
        machine = BlockMachine(native_profile=NativeProfile)
        profile = machine.native_profile
        irq = {
            "vector": EXTERNAL_VECTOR, "source": "peripheral",
            "kind": "disk", "index": 0, "ready_bits": 0,
            "peripheral_interrupt_bit": 0, "current_k": 0o1000,
            "timing_status": "unknown",
        }
        machine.fetch.k = 0o1000
        machine.supervisor_block.status = 0xC1F
        profile.io = type("Io", (), {
            "pending_irq": irq,
            "take_interrupt": lambda self: None,
        })()
        self.assertIsNone(profile.deliver_external_if_pending())
        self.assertEqual(machine.fetch.k, 0o1000)
        machine.supervisor_block.status = 0x00F
        entry = profile.deliver_external_if_pending()
        self.assertEqual(entry["vector"], EXTERNAL_VECTOR)
        self.assertEqual(machine.fetch.k, EXTERNAL_VECTOR)
        self.assertEqual(machine.supervisor_block.registers.register(
            "M27", 0).value, 0o1000)


if __name__ == "__main__":
    unittest.main()
