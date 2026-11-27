"""Native *57 vector/return boundary; synthetic control bits are test-only.

The tape vector payload is real, but the continuation is a synthetic IJ stub.
This does not implement FIND or assert that MONSYS guest handlers work.
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))
sys.path.insert(0, str(ROOT / "harness"))
import dubna as D  # noqa: E402
from machine_core import BlockMachine, UnsupportedInstruction  # noqa: E402
from memory_control_policy import Word50Policy  # noqa: E402
from native_profile import NativeProfile  # noqa: E402
from physical_memory_bridge import ControlBitsAbsent  # noqa: E402
from supervisor_block import EXTRACODE, MATHEMATICAL  # noqa: E402

VECTOR = 0x16F  # 0x140 + octal 057
ENTRY = 0o2000
TARGET = 0o50
TAPE_VECTOR_OFFSET = 29696 + VECTOR


def synthetic_command(payload):
    # Explicitly test-only control policy, not recovered from the tape.
    return Word50Policy.form(payload, False, False)


class NativeE57GuestEntryTests(unittest.TestCase):
    def make_machine(self):
        calls = []
        machine = BlockMachine(extracode=lambda *args: calls.append(args),
                               native_profile=NativeProfile)
        machine.supervisor_block.mode = MATHEMATICAL
        machine.fetch.branch(ENTRY)
        machine.address.set_m(13, TARGET)
        return machine, calls

    def test_default_path_still_explicitly_refuses(self):
        machine = BlockMachine(extracode=lambda *args: self.fail("host callback"))
        with self.assertRaises(UnsupportedInstruction):
            machine.step(D.encode_half("*57", 0, 13))

    def test_real_vector_with_synthetic_controls_and_return_stub(self):
        tape = (ROOT / "tapes" / "monsys.9").read_bytes()
        vector_word = int.from_bytes(tape[TAPE_VECTOR_OFFSET * 6:
                                          TAPE_VECTOR_OFFSET * 6 + 6], "big")
        self.assertEqual(vector_word, 0xDC0000090000)  # uj (15), utc
        for original_half in (0, 1):
            with self.subTest(original_half=original_half):
                machine, calls = self.make_machine()
                bridge = machine.native_profile.memory
                e57 = D.encode_half("*57", 0, 13)
                source_word = D.encode_word(e57, e57)
                bridge.import_raw50(ENTRY, synthetic_command(source_word))
                # Supervisor must fetch physical page zero even when the
                # mathematical page-zero assignment points elsewhere.
                bridge.mapping.set_page(0, 2)
                bridge.write_raw(VECTOR, synthetic_command(vector_word))
                # This is deliberately not an OS implementation: IJ 2 simply
                # returns without claiming FIND or touching any device.
                bridge.write_raw(TARGET, synthetic_command(
                    D.encode_word(D.encode_half("ij", 0, 2), 0)))
                machine.fetch.half = original_half
                entered = machine.step()
                self.assertEqual(entered.name, "*57")
                self.assertEqual((machine.fetch.k, machine.fetch.half), (VECTOR, 0))
                self.assertEqual(machine.supervisor_block.mode, EXTRACODE)
                self.assertEqual(machine.address.get_m(14), TARGET)
                self.assertEqual(machine.address.registers.register("M26").value,
                                 ENTRY + 1)
                self.assertEqual(machine.step().name, "uj")
                self.assertEqual((machine.fetch.k, machine.fetch.half), (TARGET, 0))
                self.assertEqual(machine.step().name, "ij")
                self.assertEqual((machine.fetch.k, machine.fetch.half), (ENTRY + 1, 0))
                self.assertEqual(machine.supervisor_block.mode, MATHEMATICAL)
                self.assertEqual(calls, [])
                self.assertFalse(machine.native_profile.report()["hardwareOsBootProven"])

    def test_return_word_wraps_at_address_limit(self):
        for original_half in (0, 1):
            with self.subTest(original_half=original_half):
                machine, calls = self.make_machine()
                machine.fetch.branch(0o77777)
                machine.fetch.half = original_half
                machine.step(D.encode_half("*57", 0, 13))
                self.assertEqual(machine.address.registers.register("M26").value, 0)
                self.assertEqual(machine.fetch.k, VECTOR)
                self.assertEqual(calls, [])

    def test_all_csharp_extracode_vectors_are_native_only(self):
        cases = [(f"*{code:o}", 0x140 + code) for code in range(0o50, 0o100)]
        cases += [("*20", 0x170), ("*21", 0x171)]
        for name, vector in cases:
            with self.subTest(name=name):
                machine, calls = self.make_machine()
                machine.mode = 0o12
                result = machine.step(D.encode_half(name, 0o12))
                self.assertEqual(result.name, name)
                self.assertEqual(machine.fetch.k, vector)
                self.assertEqual(machine.address.get_m(14), 0o12)
                self.assertEqual(machine.address.registers.register("M26").value,
                                 ENTRY + 1)
                self.assertEqual(machine.mode, 0o12)
                self.assertFalse(machine.halted)  # *74 also enters the vector
                self.assertEqual(calls, [])

    def test_missing_control_bits_refuse_guest_fetch(self):
        machine, calls = self.make_machine()
        bridge = machine.native_profile.memory
        bridge.import_raw50(ENTRY, synthetic_command(
            D.encode_word(D.encode_half("*57", 0, 13), 0)))
        bridge.import_functional_48(VECTOR, 0xDC0000090000)
        machine.step()
        with self.assertRaises(ControlBitsAbsent):
            machine.step()
        self.assertEqual((machine.fetch.k, machine.fetch.half), (VECTOR, 0))
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
