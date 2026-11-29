"""Tests for the a*x / a/x feasibility module and its NAND archetypes.

The tested circuits are real explicit NAND graphs from
``chips.gate_alu_muldiv``.  ``chips.floating`` is imported only here, as the
differential oracle for the signed-product split; it is never part of the
evaluated graph.  The combinational ``build_muldiv`` contract must refuse
instead of returning a Python integer.
"""
from __future__ import annotations

from pathlib import Path
import random
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for entry in (ROOT / "chips", ROOT):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from netlist import Logic, bus_inputs, bus_value  # noqa: E402
import gate_alu_muldiv as muldiv  # noqa: E402


def _evaluate(circuit, inputs):
    outputs = circuit.evaluate(inputs)
    for level in outputs.values():
        if level not in (Logic.ZERO, Logic.ONE):
            raise AssertionError(f"non-binary output: {level!r}")
    return outputs


class ArrayMultiplierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuits = {
            width: muldiv.build_unsigned_array_multiplier(width)
            for width in (1, 2, 3, 4, 5)
        }
        cls.wide = muldiv.build_unsigned_array_multiplier(muldiv.MANTISSA_BITS)

    def test_small_exhaustive(self):
        for width, circuit in self.circuits.items():
            for a in range(1 << width):
                for b in range(1 << width):
                    outputs = _evaluate(
                        circuit, bus_inputs("a", width, a)
                        | bus_inputs("b", width, b))
                    self.assertEqual(
                        bus_value(outputs, "p", 2 * width), a * b,
                        f"width={width} a={a} b={b}")

    def test_41_bit_vectors(self):
        rng = random.Random(0x4D554C)
        values = [
            (0, 0), (1, 1), ((1 << 40) - 1, (1 << 40) - 1),
            (1 << 40, 1 << 40), ((1 << 41) - 1, 2), (0, (1 << 41) - 1),
        ]
        values += [(rng.getrandbits(41), rng.getrandbits(41))
                   for _ in range(8)]
        for a, b in values:
            outputs = _evaluate(
                self.wide, bus_inputs("a", 41, a) | bus_inputs("b", 41, b))
            self.assertEqual(bus_value(outputs, "p", 82), a * b)

    def test_signed_product_split_matches_floating_oracle(self):
        """Only the test uses the oracle; the graph never imports it."""
        from floating import ME

        rng = random.Random(0x464C4F41)
        for _ in range(12):
            word_a = rng.getrandbits(48)
            word_b = rng.getrandbits(48)
            ma, mb = ME(word_a).mantissa, ME(word_b).mantissa
            outputs = _evaluate(
                self.wide,
                bus_inputs("a", 41, abs(ma)) | bus_inputs("b", 41, abs(mb)))
            magnitude = bus_value(outputs, "p", 82)
            product = -magnitude if (ma < 0) ^ (mb < 0) else magnitude
            oracle = ME(word_a)
            low = oracle.multiply(mb)
            self.assertEqual(oracle.mantissa, product >> 40)
            self.assertEqual(low, product & ((1 << 40) - 1))

    def test_cost_is_reported_for_a_working_circuit(self):
        resources = self.wide.resources()
        self.assertEqual(resources["nand_gates"], 33620)
        self.assertEqual(resources["quad_nand_packages"], 8405)
        self.assertEqual(resources["max_logic_depth"], 410)


class RestoringDividerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuits = {
            width: muldiv.build_restoring_divider(width)
            for width in (1, 2, 3, 4)
        }
        cls.wide = muldiv.build_restoring_divider(muldiv.MANTISSA_BITS)

    def test_small_exhaustive(self):
        for width, circuit in self.circuits.items():
            for dividend in range(1 << width):
                for divisor in range(1, 1 << width):
                    outputs = _evaluate(
                        circuit,
                        bus_inputs("x", width, dividend)
                        | bus_inputs("d", width, divisor))
                    quotient = bus_value(outputs, "q", width)
                    remainder = bus_value(outputs, "r", width + 1)
                    self.assertEqual(
                        (quotient, remainder), divmod(dividend, divisor),
                        f"width={width} x={dividend} d={divisor}")

    def test_41_bit_vectors(self):
        rng = random.Random(0x444956)
        values = [(0, 1), (1, 1), ((1 << 41) - 1, 1),
                  ((1 << 41) - 1, (1 << 41) - 1), (1, (1 << 41) - 1)]
        values += [(rng.getrandbits(41), rng.getrandbits(41) or 1)
                   for _ in range(8)]
        for dividend, divisor in values:
            outputs = _evaluate(
                self.wide,
                bus_inputs("x", 41, dividend)
                | bus_inputs("d", 41, divisor))
            self.assertEqual(
                (bus_value(outputs, "q", 41), bus_value(outputs, "r", 42)),
                divmod(dividend, divisor))

    def test_cost_is_reported_for_a_working_circuit(self):
        resources = self.wide.resources()
        self.assertEqual(resources["nand_gates"], 22428)
        self.assertEqual(resources["quad_nand_packages"], 5607)
        self.assertEqual(resources["max_logic_depth"], 3611)


class SharedBlockTests(unittest.TestCase):
    def test_leading_one_detector(self):
        for width in (1, 2, 5, 8):
            circuit = muldiv.build_leading_one_detector(width)
            for value in range(1 << width):
                outputs = _evaluate(circuit, bus_inputs("x", width, value))
                one_hot = [bit for bit in range(width)
                           if outputs[f"oh{bit}"] is Logic.ONE]
                any_level = outputs["any"]
                if value == 0:
                    self.assertEqual(one_hot, [])
                    self.assertIs(any_level, Logic.ZERO)
                else:
                    self.assertEqual(one_hot, [value.bit_length() - 1])
                    self.assertIs(any_level, Logic.ONE)

    def test_barrel_shifter(self):
        for width in (8, 16, 20):
            circuit = muldiv.build_barrel_shifter(width, 6)
            for shift in (0, 1, 2, 3, 7, 8, 15, 31, 63):
                for value in (0, 1, (1 << width) - 1,
                              0xA5A5 & ((1 << width) - 1)):
                    outputs = _evaluate(
                        circuit,
                        bus_inputs("x", width, value)
                        | bus_inputs("s", 6, shift))
                    self.assertEqual(
                        bus_value(outputs, "y", width), value >> shift)


class OracleContractTests(unittest.TestCase):
    """Pin the oracle behaviour the future sequential block must reproduce."""

    def test_multiply_zero_preserves_upper_y_only(self):
        from floating import BITS40, MASK48, alu_multiply

        previous_y = 0xA5A5A5A5A5A5
        a_out, y_out, round_flag, overflow = alu_multiply(
            0, (64 << 41) | 1, 0, previous_y)
        self.assertEqual(a_out, 0)
        self.assertEqual(y_out, previous_y & ~BITS40 & MASK48)
        self.assertFalse(round_flag)
        self.assertFalse(overflow)

    def test_divisor_check_is_denormal_not_literal_zero(self):
        from floating import alu_divide

        # Bits 40 and 39 are both 1: a canonical negative normalized mantissa.
        negative = (64 << 41) | (1 << 40) | (1 << 39)
        positive = (64 << 41) | (1 << 39)
        self.assertEqual(alu_divide(positive, negative, 0, 0),
                         (0, 0, False, False))
        self.assertNotEqual(alu_divide(positive, positive, 0, 0)[0], 0)


class FeasibilityDecisionTests(unittest.TestCase):
    def test_build_muldiv_refuses(self):
        with self.assertRaises(NotImplementedError) as caught:
            muldiv.build_muldiv(None, {}, (), (), (), ())
        message = str(caught.exception)
        self.assertIn("gate-alu-muldiv-plan.md", message)
        self.assertIn("sequential", message)

    def test_module_does_not_import_the_oracle(self):
        source = (ROOT / "chips" / "gate_alu_muldiv.py").read_text("utf-8")
        self.assertNotIn("from floating", source)
        self.assertNotIn("import floating", source)

    def test_report_chooses_sequential(self):
        report = muldiv.feasibility_report()
        self.assertEqual(report["decision"], "sequential-multi-cycle")
        combinational = report["combinational"]
        sequential = report["sequential"]
        self.assertGreater(
            combinational["estimated_total_nand_gates"], 55000)
        self.assertGreater(
            combinational["estimated_max_logic_depth"], 3000)
        self.assertLess(
            sequential["serial_normalizer"]["nand_gates"], 3000)
        self.assertEqual(
            sum(sequential["state_bits"].values()),
            sequential["total_state_bits"])
        self.assertEqual(
            sequential["serial_normalizer"]["cycles"],
            {"multiply_worst": 86, "divide_worst": 85, "typical": 46})

    def test_sequential_is_far_cheaper_than_combinational(self):
        report = muldiv.feasibility_report()
        combinational = report["combinational"]["estimated_total_nand_gates"]
        sequential = report["sequential"]["serial_normalizer"]["nand_gates"]
        self.assertGreater(combinational / sequential, 20.0)


if __name__ == "__main__":
    unittest.main()
