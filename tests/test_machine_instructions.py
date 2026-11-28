import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "chips"))
import dubna as D  # noqa: E402
from floating import R_LOG  # noqa: E402
from machine_core import BlockMachine, DebugWatchAbort  # noqa: E402


class InstructionBlockTests(unittest.TestCase):
    def setUp(self):
        self.machine = BlockMachine()
        self.machine.fetch.branch(0o1000)

    def step(self, name, addr=0, reg=0):
        return self.machine.step(D.encode_half(name, addr, reg))

    def test_e67_fetch_watch_arms_and_redirects(self):
        io = self.machine.attach_block_io()
        control = (0o700 << 24) | (0 << 20) | 0o200
        self.machine.memory.write_math(0o500, control)
        self.machine.a.clock(0o777)
        self.step("*67", 0o500)
        self.assertEqual(self.machine.fetch.k, 0o700)
        self.assertEqual(self.machine.fetch.half, 0)
        self.assertEqual(self.machine.a.value, 0o777)
        self.assertTrue(self.machine.debug_fetch_armed)
        self.machine.address.c = 0o123
        self.machine.address.apply_c = True
        self.machine.fetch.branch(0o200)
        result = self.machine.step()
        self.assertEqual(result.name, "<debug-watch>")
        self.assertEqual(self.machine.fetch.k, 0o1000)
        self.assertEqual(self.machine.address.c, 0)
        self.assertFalse(self.machine.address.apply_c)
        self.assertFalse(self.machine.debug_fetch_armed)

    def test_e67_memory_watch_aborts_data_access(self):
        self.machine.arm_debug_watch(0, False, 2, 0o300, 0o1000)
        with self.assertRaises(DebugWatchAbort):
            self.machine.read(0o300)
        self.assertEqual(self.machine.fetch.k, 0o1000)
        self.assertEqual(self.machine.address.c, 0)
        self.assertFalse(self.machine.debug_memory_armed)

    def test_vjm_saves_return_address(self):
        result = self.step("vjm", 0o2000, 3)
        # C# advances the half before saving the return point.
        self.assertEqual(self.machine.address.get_m(3), 0o1001)
        self.assertEqual(result.jump, 0o2000)
        self.assertEqual(self.machine.fetch.k, 0o2000)

    def test_xts_second_operand_uses_incremented_m15(self):
        self.machine.a.clock(0o555)
        self.machine.address.set_m(15, 0o100)
        self.machine.memory.write_math(0o101, 0o777)
        self.step("xts", 0, 15)
        # A store stays in БРЗ until publication; the operand path sees it.
        self.assertEqual(self.machine.read(0o100), 0o555)
        self.assertEqual(self.machine.address.get_m(15), 0o101)
        self.assertEqual(self.machine.a.value, 0o777)

    def test_anx_uses_csharp_highest_bit_numbering(self):
        # C# ProcessorBitOperations.Besm6HighestBit(6) is 46: BESM bit 0 is the
        # 48-bit word's bit 47. A=6 therefore shifts Y left until bit 47 is set.
        self.machine.address.set_m(1, 0o100)
        operand = 0o777
        self.machine.memory.write_math(0o111, operand)
        self.machine.a.clock(6)
        self.machine.y.clock(0)
        self.step("anx", 0o11, 1)
        self.assertEqual(self.machine.a.value, operand + 46)
        self.assertEqual(self.machine.y.value, 1 << 47)
        self.assertTrue(self.machine.mode & R_LOG)

        self.machine.a.clock(0)
        self.machine.y.clock(0o123)
        self.step("anx", 0o11, 1)
        self.assertEqual(self.machine.a.value, operand)
        self.assertEqual(self.machine.y.value, 0)

    def test_its_pushes_a_and_sti_pops_to_index(self):
        self.machine.a.clock(0o1234)
        self.machine.address.set_m(15, 0o100)
        self.step("its", 2)
        self.assertEqual(self.machine.read(0o100), 0o1234)
        self.assertEqual(self.machine.address.get_m(15), 0o101)
        # C# BeginSti/FinishSti: the popped stack pointer supplies the load
        # address; the target register gets the original A's low 15 bits.
        self.step("sti", 2)
        self.assertEqual(self.machine.address.get_m(2), 0)
        self.assertEqual(self.machine.a.value, 0o1234)
        self.assertEqual(self.machine.address.get_m(15), 0o100)

    def test_stx_pops_stack_value(self):
        self.machine.a.clock(0o55)
        self.machine.address.set_m(15, 0o101)
        self.machine.memory.write_math(0o100, 0o66)
        self.step("stx", 0o300)
        self.assertEqual(self.machine.read(0o300), 0o55)
        self.assertEqual(self.machine.a.value, 0o66)
        self.assertEqual(self.machine.address.get_m(15), 0o100)

    def test_exponent_immediate_instructions_use_bias_64(self):
        from dubna import besm6_to_double, double_to_besm6
        self.machine.a.clock(double_to_besm6(1.0))
        # C# ExecuteExponentImmediate adds (eff & 0x7F) - 64.
        self.step("e+n", 0o101)
        self.assertAlmostEqual(besm6_to_double(self.machine.a.value), 2.0)

        self.machine.a.clock(double_to_besm6(1.0))
        self.step("e-n", 0o77)
        self.assertAlmostEqual(besm6_to_double(self.machine.a.value), 2.0)

    def test_exponent_memory_instructions_use_bias_64(self):
        from dubna import besm6_to_double, double_to_besm6
        self.machine.memory.write_math(0o500, double_to_besm6(1.0))
        self.machine.a.clock(double_to_besm6(1.0))
        # 1.0 has exponent 65, so C# adds 65-64 = +1.
        self.step("e+x", 0o500)
        self.assertAlmostEqual(besm6_to_double(self.machine.a.value), 2.0)

        self.machine.a.clock(double_to_besm6(1.0))
        self.step("e-x", 0o500)
        self.assertAlmostEqual(besm6_to_double(self.machine.a.value), 0.5)

    def test_address_zero_is_zero_operand_not_storage(self):
        self.machine.a.clock(0o777)
        self.step("atx", 0)
        self.assertEqual(self.machine.read(0), 0)
        self.step("xta", 0)
        self.assertEqual(self.machine.a.value, 0)
        # Instruction fetch at K=0 still reads the real word.
        self.machine.memory.write_math(0, D.encode_half("stop", 0) << 24)
        self.assertEqual(self.machine._fetch_word(0), D.encode_half("stop", 0) << 24)

    def test_address_zero_reg15_load_pops_stack(self):
        self.machine.address.set_m(15, 0o200)
        self.machine.memory.write_math(0o177, 0o555)
        self.step("arx", 0, 15)
        self.assertEqual(self.machine.address.get_m(15), 0o177)
        self.assertEqual(self.machine.a.value, 0o555)

    def test_utc_sets_c_not_pc(self):
        self.step("utc", 0o1234)
        self.assertEqual(self.machine.address.c, 0o1234)
        self.assertTrue(self.machine.address.apply_c)
        self.assertEqual(self.machine.fetch.k, 0o1000)

    def test_wtc_sets_c_from_memory(self):
        self.machine.memory.write_math(0o200, 0o4321)
        self.step("wtc", 0o200)
        self.assertEqual(self.machine.address.c, 0o4321)
        self.assertTrue(self.machine.address.apply_c)

    def test_zero_utc_and_wtc_clear_apply_c_without_changing_c(self):
        # CSharpBridge reference uses the Dubna profile (no supervisor):
        # FinalizeInstruction keeps the old C when NextC is zero.
        self.machine.address.c = 0o777
        self.machine.address.apply_c = False
        self.step("utc", 0)
        self.assertEqual(self.machine.address.c, 0o777)
        self.assertFalse(self.machine.address.apply_c)
        self.machine.address.apply_c = True
        self.machine.memory.write_math(0o200, 0)
        self.step("wtc", 0o200)
        self.assertEqual(self.machine.address.c, 0o777)
        self.assertFalse(self.machine.address.apply_c)

    def test_apply_c_is_consumed_by_the_next_instruction(self):
        self.machine.address.c = 0o100
        self.machine.address.apply_c = True
        self.machine.memory.write_math(0o1234, 0o777)
        self.step("xta", 0o1134)
        self.assertEqual(self.machine.a.value, 0o777)
        self.assertFalse(self.machine.address.apply_c)

    def test_vtm_uses_c_modified_address_not_raw_field(self):
        # Regression for MONSYS boot step 64: disasm prints `(16)` in OCTAL,
        # i.e. register 14; C# writes the C-modified address into M14.
        self.machine.address.c = 0o53401
        self.machine.address.apply_c = True
        self.step("vtm", 0, 14)
        self.assertEqual(self.machine.address.get_m(14), 0o53401)
        self.assertFalse(self.machine.address.apply_c)

    def test_utc_uses_c_modified_address(self):
        self.machine.address.c = 0o100
        self.machine.address.apply_c = True
        self.step("utc", 0o1234)
        self.assertEqual(self.machine.address.c, 0o1334)
        self.assertTrue(self.machine.address.apply_c)

    def test_xts_writes_saved_a_then_reads_operand(self):
        self.machine.a.clock(0o123)
        self.machine.address.set_m(15, 0o100)
        self.machine.memory.write_math(0o200, 0o456)
        self.step("xts", 0o200)
        self.assertEqual(self.machine.read(0o100), 0o123)
        self.assertEqual(self.machine.a.value, 0o456)
        self.assertEqual(self.machine.address.get_m(15), 0o101)


if __name__ == "__main__":
    unittest.main()
