import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "chips"))
from besm6_core import besm6_highest_bit as oracle_highest_bit  # noqa: E402
from dubna import besm6_to_double, double_to_besm6  # noqa: E402
from floating import (  # noqa: E402
    BIT41, BIT48, R_ADD, R_LOG, R_MULT, FloatingAlu, besm6_highest_bit,
)


class FloatingAluTests(unittest.TestCase):
    def setUp(self):
        self.alu = FloatingAlu()

    def value(self, word):
        return besm6_to_double(word)

    def test_add_sub_known_values(self):
        one, two, three = (double_to_besm6(v) for v in (1.0, 2.0, 3.0))
        self.assertAlmostEqual(self.value(self.alu.add(one, one).a), 2.0)
        self.assertAlmostEqual(self.value(self.alu.add(one, two).a), 3.0)
        self.assertAlmostEqual(self.value(self.alu.sub(three, one).a), 2.0)
        self.assertAlmostEqual(self.value(self.alu.revsub(one, three).a), 2.0)
        self.assertAlmostEqual(self.value(self.alu.add(two, one, True, False).a), -1.0)

    def test_multiply_divide_known_values(self):
        two, three, six = (double_to_besm6(v) for v in (2.0, 3.0, 6.0))
        self.assertAlmostEqual(self.value(self.alu.multiply(two, three).a), 6.0)
        self.assertAlmostEqual(self.value(self.alu.divide(six, two).a), 3.0)
        self.assertAlmostEqual(self.value(self.alu.divide(three, two).a), 1.5)

    def test_zero_and_exponent(self):
        one, zero = double_to_besm6(1.0), 0
        self.assertEqual(self.alu.add(zero, zero).a, 0)
        self.assertAlmostEqual(self.value(self.alu.add_exponent(one, 1).a), 2.0)
        self.assertAlmostEqual(self.value(self.alu.change_sign(one, True).a), -1.0)

    def test_branch_modes(self):
        self.assertTrue(self.alu.branch_zero(R_LOG, 0))
        self.assertFalse(self.alu.branch_zero(R_LOG, 1))
        self.assertTrue(self.alu.branch_one(R_LOG, 1))
        self.assertFalse(self.alu.branch_one(R_LOG, 0))
        self.assertTrue(self.alu.branch_zero(R_ADD, 0))
        self.assertFalse(self.alu.branch_zero(R_ADD, BIT41))
        self.assertTrue(self.alu.branch_one(R_ADD, BIT41))
        self.assertTrue(self.alu.branch_zero(R_MULT, BIT48))
        self.assertTrue(self.alu.branch_one(R_MULT, 0))

    def test_shift_contract(self):
        a, y = self.alu.shift(0x1234, 0x5678, 0)
        self.assertEqual((a, y), (0x1234, 0))
        a, y = self.alu.shift(0x1, 0, 1)
        self.assertEqual(a, 0)
        self.assertEqual(y, 1 << 47)

    def test_highest_bit_matches_csharp_numbering(self):
        # Independent transcription of C# ProcessorBitOperations.Besm6HighestBit
        # and the bit-scan loop from BitOperationOptimizationTests.
        def reference(value):
            value &= (1 << 48) - 1
            if value == 0:
                return 48
            n, count = 32, 0
            while n:
                shifted = value >> n
                if shifted:
                    count += n
                    value = shifted
                n >>= 1
            return 48 - count

        vectors = [0, 1, 2, 6, 0o777, 1 << 46, 1 << 47, (1 << 48) - 1]
        vectors.extend(1 << bit for bit in range(48))
        vectors.extend((0x5A5A5A5A5A5A + step * 0x9E3779B97F4A7) & ((1 << 48) - 1)
                       for step in range(64))
        for value in vectors:
            expected = reference(value)
            self.assertEqual(besm6_highest_bit(value), expected, hex(value))
            self.assertEqual(oracle_highest_bit(value), expected, hex(value))

    def test_overflow_flag_is_preserved(self):
        # Large exponent addition is allowed by the reference arithmetic but
        # must surface overflow rather than silently masking it.
        big = (0x7F << 41) | (1 << 39)
        result = self.alu.add_exponent(big, 1)
        self.assertTrue(result.overflow)


if __name__ == "__main__":
    unittest.main()
