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
from native_io_bridge import NativeIoBridge  # noqa: E402
from memory_control_policy import Word50Policy  # noqa: E402
from uvu_block import CHANNEL3_FREE  # noqa: E402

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
            "pending_irq": lambda self: irq,
            "take_pending_irq": lambda self: irq,
        })()
        self.assertIsNone(profile.deliver_external_if_pending())
        self.assertEqual(machine.fetch.k, 0o1000)
        machine.supervisor_block.status = 0x00F
        entry = profile.deliver_external_if_pending()
        self.assertEqual(entry["vector"], EXTERNAL_VECTOR)
        self.assertEqual(machine.fetch.k, EXTERNAL_VECTOR)
        self.assertEqual(machine.supervisor_block.registers.register(
            "M27", 0).value, 0o1000)

    def test_real_bridge_completion_reaches_external_vector_once(self):
        calls = []
        machine = BlockMachine(extracode=lambda *args: calls.append(args),
                               native_profile=NativeProfile)
        profile = machine.native_profile
        bridge = profile.memory
        io = NativeIoBridge(bridge.dma_read_word, bridge.dma_write_word, machine=machine,
                            uvu_block=machine.uvu_block)
        profile.attach_io(io)
        raw = Word50Policy.form(0o123456, True, True)  # synthetic test media
        io.attach_disk(0, [raw] * 1032)
        control = (24 << 12) | (1 << 30) | (1 << 39)
        io.begin_e70(control)
        self.assertEqual(io.run(), 1032)  # service and data words
        self.assertIsNotNone(io.pending_irq())
        machine.fetch.branch(0o2000)
        machine.supervisor_block.status = 0x00F
        self.assertIsNone(profile.deliver_external_if_pending())  # source mask is zero
        self.assertIsNotNone(io.pending_irq())
        machine.uvu_block.set_external_mask(CHANNEL3_FREE)  # test driver, not guest ack
        machine.supervisor_block.status = 0x40F
        self.assertIsNone(profile.deliver_external_if_pending())
        self.assertIsNotNone(io.pending_irq())
        machine.supervisor_block.status = 0x00F
        entry = machine.step()
        self.assertEqual(entry.name, "<external-entry>")
        self.assertEqual(machine.fetch.k, EXTERNAL_VECTOR)
        self.assertEqual(machine.address.registers.register("M27").value, 0o2000)
        self.assertIsNone(io.pending_irq())
        self.assertTrue(profile.irq_delivery.snapshot()["ack_required"])
        self.assertEqual(calls, [])
        self.assertFalse(profile.report()["hardwareOsBootProven"])

    def test_io_callbacks_cannot_use_another_memory_owner(self):
        machine = BlockMachine(native_profile=NativeProfile)
        other = BlockMachine(native_profile=NativeProfile)
        memory = other.native_profile.memory
        io = NativeIoBridge(memory.dma_read_word, memory.dma_write_word,
                            machine=machine)
        with self.assertRaisesRegex(RuntimeError, "memory owner"):
            machine.native_profile.attach_io(io)
        self.assertIsNone(machine.native_profile.io)
        own = machine.native_profile.memory
        split_irq = NativeIoBridge(own.dma_read_word, own.dma_write_word,
                                   machine=machine)
        with self.assertRaisesRegex(RuntimeError, "interrupt block"):
            machine.native_profile.attach_io(split_irq)
        self.assertIsNone(machine.native_profile.io)


if __name__ == "__main__":
    unittest.main()
