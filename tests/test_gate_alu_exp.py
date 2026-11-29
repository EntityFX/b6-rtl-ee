"""Oracle tests for the NAND exponent/shift opcode network.

``chips/gate_alu_exp.py`` builds explicit NAND graphs for ``e+x``, ``e-x``,
``e+n``, ``e-n`` and ``asx``.  The independent reference is
``floating.alu_add_exponent`` / ``floating.alu_shift`` composed the way
``harness.besm6_core`` composes them (overflow replaces A with SATURATE and
keeps the incoming Y).  The oracle is never called from the gate graph.

Covered here: boundary and random vectors for all five opcodes, the zero and
``-1`` mantissa normalization special cases, negative-exponent and overflow
results, X propagation, one-hot opcode selection and the optional R mode bus
(normalization / overflow disable).
"""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "harness"))

import gate_alu_exp as G  # noqa: E402
import floating  # noqa: E402
from netlist import Circuit, bus_inputs  # noqa: E402

MASK48 = (1 << 48) - 1
BITS40 = (1 << 40) - 1
BITS41 = (1 << 41) - 1
BIT40 = 1 << 40
SATURATE = 0xFEFFFFFFFFFF

# Recorded sizes of the explicit netlists (regression guard, not a BOM claim).
EXP_OPS_GATES = 11308
EXP_OPS_DEPTH = 115
EXP_OPCODE_GATES = 13228
EXP_OPCODE_DEPTH = 125

PORT = {
    "e+x": "e_px", "e-x": "e_mx", "e+n": "e_pn",
    "e-n": "e_mn", "asx": "asx",
}


def _word(levels, prefix):
    value = 0
    for bit in range(48):
        level = levels[f"{prefix}{bit}"]
        if level.value == 1:
            value |= 1 << bit
        elif level.value != 0:
            raise AssertionError(
                f"non-binary level at {prefix}{bit}: {level!r}")
    return value


def _oracle_exponent(acc, delta, mode, prev_y):
    """floating.alu_add_exponent plus besm6_core.apply overflow handling."""
    a, y, _round, overflow = floating.alu_add_exponent(
        acc, delta, mode, prev_y)
    if overflow:
        return SATURATE, prev_y
    return a, y


def _oracle_ops(acc, y, eff, mem, mode=0):
    exponent = (mem >> 41) & 0x7F
    address = eff & 0x7F
    return {
        "e+x": _oracle_exponent(acc, exponent, mode, y),
        "e-x": _oracle_exponent(acc, -exponent, mode, y),
        "e+n": _oracle_exponent(acc, address, mode, y),
        "e-n": _oracle_exponent(acc, -address, mode, y),
        "asx": floating.alu_shift(acc, y, exponent - 64),
    }


def _inputs(acc, y, eff, mem, mode=None):
    levels = (bus_inputs("a", 48, acc) | bus_inputs("y", 48, y)
              | bus_inputs("eff", 15, eff) | bus_inputs("mem", 50, mem))
    if mode is not None:
        levels |= bus_inputs("mode", 6, mode)
    return levels


def _pack(exponent, mantissa):
    return ((exponent & 0x7F) << 41) | (mantissa & BITS41)


class GateAluExpOpsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuit = G.build_exp_ops_circuit()
        cls.resources = cls.circuit.resources()

    def _evaluate(self, acc, y, eff, mem):
        levels = self.circuit.evaluate(_inputs(acc, y, eff, mem))
        return {name: (_word(levels, PORT[name] + "_a"),
                       _word(levels, PORT[name] + "_y"))
                for name in G.OP_NAMES}

    def test_netlist_shape_and_size(self):
        self.assertEqual(len(self.circuit.inputs), 48 + 48 + 15 + 50)
        self.assertEqual(len(self.circuit.outputs), 5 * 2 * 48)
        self.assertEqual(self.resources["nand_gates"], EXP_OPS_GATES)
        self.assertEqual(self.resources["max_logic_depth"], EXP_OPS_DEPTH)
        self.assertEqual(set(self.circuit.outputs),
                         {f"{PORT[name]}_{suffix}{bit}"
                          for name in G.OP_NAMES
                          for suffix in ("a", "y") for bit in range(48)})

    def test_boundary_vectors(self):
        accumulated = (
            0, 1, 2, (1 << 39) - 1, 1 << 39, (1 << 40) - 1, BIT40, BITS41,
            (0x7F << 41), _pack(0x7F, BITS41), _pack(0x3F, BIT40),
            _pack(1, 1 << 39), _pack(0x7E, 0x2AAAAAAAAAA),
        )
        operand_exponents = (0, 1, 63, 64, 65, 127)
        for acc in accumulated:
            for exponent in operand_exponents:
                mem = _pack(exponent, 0x15555555555)
                eff = exponent | 0x100
                with self.subTest(acc=hex(acc), exponent=exponent):
                    self.assertEqual(
                        self._evaluate(acc, 0xABCDEF123456, eff, mem),
                        _oracle_ops(acc, 0xABCDEF123456, eff, mem))

    def test_address_operand_boundaries(self):
        for acc in (0, _pack(2, 1 << 39), _pack(0x7F, 0), _pack(0, BITS41)):
            for address in (0, 1, 0x3F, 0x40, 0x7E, 0x7F, 0x180, 0x7FFF):
                with self.subTest(acc=hex(acc), address=address):
                    self.assertEqual(
                        self._evaluate(acc, 0x0123456789AB, address, 0),
                        _oracle_ops(acc, 0x0123456789AB, address, 0))

    def test_denormal_and_special_mantissas(self):
        mantissas = (
            0, 1, 2, 3, (1 << 39) - 1, 1 << 39, (1 << 40) - 1, BITS41,
            BITS41 - 1, BIT40 + 1, (BITS41 & ~BIT40) | 1,
        )
        for mantissa in mantissas:
            for exponent in (0, 1, 0x40, 0x7F):
                acc = _pack(exponent, mantissa)
                mem = _pack(1, 0)
                with self.subTest(mantissa=hex(mantissa), exponent=exponent):
                    self.assertEqual(self._evaluate(acc, 0, 0, mem),
                                     _oracle_ops(acc, 0, 0, mem))

    def test_asx_all_shift_amounts(self):
        words = (0xAAAAAAAAAAAA, 0x555555555555, 0xF0F0F0F0F0F0, 1 << 47)
        amounts = set(range(0, 128, 4)) | {0, 62, 63, 64, 65, 126, 127}
        for amount in sorted(amounts):
            for word in words:
                with self.subTest(amount=amount, word=hex(word)):
                    mem = _pack(amount, 0)
                    self.assertEqual(
                        self._evaluate(word, 0x123456789ABC, 0, mem),
                        _oracle_ops(word, 0x123456789ABC, 0, mem))

    def test_overflow_saturates_and_keeps_y(self):
        acc = _pack(0x7F, 1 << 39)
        operand = _pack(1, 0)
        y = 0xDEADBEEF0000
        results = self._evaluate(acc, y, 0, operand)
        self.assertEqual(results["e+x"], (SATURATE, y))
        self.assertEqual(results["e-x"],
                         _oracle_ops(acc, y, 0, operand)["e-x"])

    def test_negative_exponent_zeroes_a_and_trims_y(self):
        acc = _pack(0, 1 << 39)
        operand = _pack(1, 0)
        y = 0xFFFF12345678
        results = self._evaluate(acc, y, 0, operand)
        self.assertEqual(results["e-x"], (0, y & 0xFF0000000000))
        self.assertEqual(results["e-x"],
                         _oracle_ops(acc, y, 0, operand)["e-x"])

    def test_random_vectors(self):
        random.seed(0xB356)
        for index in range(40):
            acc = random.getrandbits(48)
            if index % 2 == 0:
                # Bias half the vectors into the denormal/zero/-1 corners.
                mantissa = random.getrandbits(41)
                pick = index % 6
                if pick == 0:
                    mantissa &= (1 << 39) - 1
                elif pick == 1:
                    mantissa |= BITS41 & ~BITS40
                elif pick == 2:
                    mantissa = 0
                elif pick == 3:
                    mantissa = BITS41
                elif pick == 4:
                    mantissa = BIT40
                acc = _pack(random.getrandbits(7), mantissa)
            y = random.getrandbits(48)
            eff = random.getrandbits(15)
            mem = random.getrandbits(50)
            with self.subTest(index=index):
                self.assertEqual(self._evaluate(acc, y, eff, mem),
                                 _oracle_ops(acc, y, eff, mem))

    def test_unknown_input_propagates_x(self):
        levels = _inputs(0, 0, 0, 0)
        levels["a0"] = "X"
        evaluated = self.circuit.evaluate(levels)
        values = {level.value for level in evaluated.values()}
        self.assertIn("X", values)


class GateAluExpOpcodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuit = Circuit("exp-opcode-select")
        cls.a = cls.circuit.input_bus("a", 48)
        cls.y = cls.circuit.input_bus("y", 48)
        cls.eff = cls.circuit.input_bus("eff", 15)
        cls.mem = cls.circuit.input_bus("mem", 50)
        cls.hits = {name: cls.circuit.input(f"{PORT[name]}_hit")
                    for name in G.OP_NAMES}
        a_out, y_out = G.build_exp_opcode(
            cls.circuit, cls.hits, cls.a, cls.y, cls.eff, cls.mem)
        cls.circuit.output_bus("a_out", a_out)
        cls.circuit.output_bus("y_out", y_out)

    def test_netlist_size(self):
        resources = self.circuit.resources()
        self.assertEqual(resources["nand_gates"], EXP_OPCODE_GATES)
        self.assertEqual(resources["max_logic_depth"], EXP_OPCODE_DEPTH)

    def _evaluate(self, acc, y, eff, mem, selected):
        levels = _inputs(acc, y, eff, mem)
        for name in G.OP_NAMES:
            levels[f"{PORT[name]}_hit"] = 1 if name == selected else 0
        evaluated = self.circuit.evaluate(levels)
        return _word(evaluated, "a_out"), _word(evaluated, "y_out")

    def test_each_opcode_selects_its_result(self):
        vectors = (
            (_pack(0x3F, 0x1AAAAAAAAAA), 0x123456789ABC, 0x41, _pack(0x42, 0)),
            (_pack(0, BITS41), 0xFFFFFF000000, 0x7F, _pack(0x7F, 1)),
            (_pack(0x7F, 1 << 39), 0x800000000001, 0, _pack(1, 0)),
        )
        for acc, y, eff, mem in vectors:
            expected = _oracle_ops(acc, y, eff, mem)
            for name in G.OP_NAMES:
                with self.subTest(name=name, acc=hex(acc)):
                    self.assertEqual(self._evaluate(acc, y, eff, mem, name),
                                     expected[name])

    def test_no_hit_passes_through(self):
        acc, y = 0x0123456789AB, 0xFEDCBA987654
        self.assertEqual(self._evaluate(acc, y, 0x7FFF, MASK48, None),
                         (acc, y))

    def test_selection_is_exclusive(self):
        # A different op's operand fields must not leak into the chosen result.
        acc = _pack(0x10, 1 << 39)
        y = 0x0F0F0F0F0F0F
        self.assertEqual(self._evaluate(acc, y, 0x3FFF, 0, "e+n"),
                         _oracle_ops(acc, y, 0x3FFF, 0)["e+n"])


class GateAluExpModeTests(unittest.TestCase):
    """The optional R bus drives R_NORM_DISABLE (bit 0),
    R_OVF_DISABLE (bit 5)."""

    @classmethod
    def setUpClass(cls):
        cls.circuit = Circuit("exp-ops-mode")
        cls.a = cls.circuit.input_bus("a", 48)
        cls.y = cls.circuit.input_bus("y", 48)
        cls.eff = cls.circuit.input_bus("eff", 15)
        cls.mem = cls.circuit.input_bus("mem", 50)
        cls.mode = cls.circuit.input_bus("mode", 6)
        results = G.build_exp_ops(
            cls.circuit, cls.a, cls.y, cls.eff, cls.mem, mode=cls.mode)
        for name in G.EXP_OPS:
            a_out, y_out = results[name]
            cls.circuit.output_bus(f"{PORT[name]}_a", a_out)
            cls.circuit.output_bus(f"{PORT[name]}_y", y_out)

    def test_modes_match_oracle(self):
        vectors = (
            (_pack(0x7F, 1 << 39), 0x1234, _pack(1, 0)),
            (_pack(0, 1 << 39), 0xFFFF12345678, _pack(1, 0)),
            (_pack(0x10, 0), 0xABCDEF, _pack(3, 0)),
            (_pack(0x20, BITS41), 0x0, _pack(0x7F, 0)),
        )
        for mode in (0, G.R_NORM_DISABLE, G.R_OVF_DISABLE,
                     G.R_NORM_DISABLE | G.R_OVF_DISABLE):
            for acc, y, mem in vectors:
                levels = self.circuit.evaluate(
                    _inputs(acc, y, 0, mem, mode=mode))
                expected = _oracle_ops(acc, y, 0, mem, mode=mode)
                for name in G.EXP_OPS:
                    with self.subTest(mode=mode, name=name, acc=hex(acc)):
                        got = (_word(levels, f"{PORT[name]}_a"),
                               _word(levels, f"{PORT[name]}_y"))
                        self.assertEqual(got, expected[name])


if __name__ == "__main__":
    unittest.main()
