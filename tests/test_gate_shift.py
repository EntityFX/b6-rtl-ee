"""Truth-table test for the NAND ``asn`` barrel shifter.

The shifter is an explicit 96-bit two-direction barrel network.  The oracle is
``floating.alu_shift``; no Python integer arithmetic is part of the evaluated
gate graph.
"""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "harness"))

import gate_shift  # noqa: E402
from floating import alu_shift  # noqa: E402
from netlist import Circuit, bus_inputs  # noqa: E402


class GateShiftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuit = Circuit("asn-shift")
        eff = cls.circuit.input_bus("eff", 15)
        a = cls.circuit.input_bus("a", 48)
        a_out, y_out = gate_shift.build_asn_shift(cls.circuit, eff, a)
        cls.circuit.output_bus("a_out", a_out)
        cls.circuit.output_bus("y_out", y_out)

    @staticmethod
    def _word(levels, prefix):
        return sum((1 << bit) for bit in range(48)
                   if levels[f"{prefix}{bit}"].value == 1)

    def _evaluate(self, nbits, accumulator):
        eff_value = (nbits + 64) & 0x7F
        levels = self.circuit.evaluate(
            bus_inputs("eff", 15, eff_value) | bus_inputs("a", 48, accumulator))
        return self._word(levels, "a_out"), self._word(levels, "y_out")

    def test_all_shift_amounts_match_floating_oracle(self):
        random.seed(1)
        for nbits in range(-64, 64):
            with self.subTest(nbits=nbits):
                accumulator = random.getrandbits(48)
                self.assertEqual(self._evaluate(nbits, accumulator),
                                 alu_shift(accumulator, 0, nbits))

    def test_edge_words_and_zero_shift(self):
        for accumulator in (0, 1, (1 << 47), (1 << 48) - 1,
                            0xAAAAAAAAAAAA, 0x555555555555):
            for nbits in (-64, -48, -1, 0, 1, 47, 48, 63):
                with self.subTest(accumulator=accumulator, nbits=nbits):
                    self.assertEqual(self._evaluate(nbits, accumulator),
                                     alu_shift(accumulator, 0, nbits))


if __name__ == "__main__":
    unittest.main()
