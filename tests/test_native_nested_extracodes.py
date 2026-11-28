"""Test-only nested *57/*70 supervisor ABI, never a real OS handler."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))
sys.path.insert(0, str(ROOT / "harness"))
import dubna as D  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from memory_control_policy import Word50Policy  # noqa: E402
from native_profile import NativeProfile  # noqa: E402
from supervisor_block import EXTRACODE, MATHEMATICAL, UnsupportedModifier  # noqa: E402


def command(left, right=0):
    # Test-only synthetic control bits, not a physical tape image.
    return Word50Policy.form(D.encode_word(left, right), False, False)


class NativeNestedExtracodeTests(unittest.TestCase):
    def test_nested_57_70_saves_m23_m26_and_returns_without_host(self):
        calls = []
        machine = BlockMachine(extracode=lambda *args: calls.append(args),
                               native_profile=NativeProfile)
        bridge = machine.native_profile.memory
        machine.supervisor_block.mode = MATHEMATICAL
        machine.fetch.branch(0o2000)
        bridge.import_raw50(0o2000, command(D.encode_half("*57", 0o50)))

        # Entire continuation is a synthetic ABI exercise: no FIND, no DMA.
        words = {
            0o557: command(D.encode_half("uj", 0o1000)),
            0o570: command(D.encode_half("ij", 0, 2)),
            0o1000: command(D.encode_half("ita", 0o27), D.encode_half("ati", 0o11)),
            0o1001: command(D.encode_half("ita", 0o32), D.encode_half("ati", 0o10)),
            0o1002: command(D.encode_half("*70", 0o123)),
            0o1003: command(D.encode_half("ita", 0o11), D.encode_half("ati", 0o27)),
            0o1004: command(D.encode_half("ita", 0o10), D.encode_half("ati", 0o32)),
            0o1005: command(D.encode_half("ij", 0, 2)),
        }
        for address, word in words.items():
            bridge.write_raw(address, word)
        first = machine.step()
        self.assertEqual(first.name, "*57")
        self.assertEqual(machine.fetch.k, 0o557)
        outer_m23 = machine.address.registers.register("M23").value
        self.assertEqual(machine.address.registers.register("M26").value, 0o2001)
        observed = [machine.step().name for _ in range(12)]
        self.assertEqual(observed, ["uj", "ita", "ati", "ita", "ati", "*70",
                                    "ij", "ita", "ati", "ita", "ati", "ij"])
        self.assertEqual((machine.fetch.k, machine.fetch.half), (0o2001, 0))
        self.assertEqual(machine.supervisor_block.mode, MATHEMATICAL)
        self.assertEqual(machine.address.registers.register("M23").value, outer_m23)
        self.assertEqual(machine.address.registers.register("M26").value, 0o2001)
        self.assertEqual(calls, [])
        self.assertFalse(machine.native_profile.report()["hardwareOsBootProven"])

    def test_special_modifiers_only_in_native_supervisor(self):
        machine = BlockMachine(native_profile=NativeProfile)
        machine.supervisor_block.mode = EXTRACODE
        machine.a.clock(0o12345)
        machine.step(D.encode_half("ati", 0o32))
        self.assertEqual(machine.address.registers.register("M26").value, 0o12345)
        machine.a.clock(0)
        machine.step(D.encode_half("ita", 0o32))
        self.assertEqual(machine.a.value, 0o12345)
        with self.assertRaises(UnsupportedModifier):
            machine.step(D.encode_half("ita", 0o21))  # M17 is write-only

        machine.supervisor_block.mode = MATHEMATICAL
        machine.address.set_m(10, 0o67)
        machine.step(D.encode_half("ita", 0o32))  # mathematical mode: low 4 bits
        self.assertEqual(machine.a.value, 0o67)

    def test_supervisor_stack_and_index_operations_on_m26(self):
        machine = BlockMachine(native_profile=NativeProfile)
        machine.supervisor_block.mode = EXTRACODE
        machine.address.set_m(15, 0o1400)
        machine.supervisor_block.write_modifier(26, 0o1234)
        machine.a.clock(0o777)
        machine.step(D.encode_half("its", 0o32))
        self.assertEqual((machine.address.get_m(15), machine.a.value), (0o1401, 0o1234))
        machine.a.clock(0o555)
        machine.step(D.encode_half("sti", 0o32))
        self.assertEqual((machine.address.get_m(15), machine.a.value), (0o1400, 0o777))
        self.assertEqual(machine.supervisor_block.read_modifier(26), 0o555)
        machine.address.set_m(3, 0o246)
        machine.step(D.encode_half("mtj", 0o32, 3))
        self.assertEqual(machine.supervisor_block.read_modifier(26), 0o246)
        machine.address.set_m(3, 0o135)
        machine.step(D.encode_half("j+m", 0o32, 3))
        # C# adds the existing value only for ordinary M0..M15.
        self.assertEqual(machine.supervisor_block.read_modifier(26), 0o135)

    def test_supervisor_vtm_utm_register_zero_control_flags(self):
        machine = BlockMachine(native_profile=NativeProfile)
        machine.supervisor_block.mode = EXTRACODE
        machine.supervisor_block.status = 0xC1F
        machine.step(D.encode_half("vtm", 0o2, 0))
        self.assertEqual(machine.supervisor_block.status, (0xC1F & ~0x403) | 0x002)
        machine.step(D.encode_half("utm", 0o2001, 0))
        self.assertEqual(machine.supervisor_block.status,
                         (0xC1F & ~0x403) | (0o2001 & 0x403))
        self.assertEqual(machine.address.get_m(0), 0)


if __name__ == "__main__":
    unittest.main()
