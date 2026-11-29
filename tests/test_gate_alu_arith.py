"""Differential tests for ``chips/gate_alu_arith.py``.

Every implemented opcode is compared against the independent Python oracle in
``chips/floating.py`` on edge and representative vectors, including all
modelled mode bits and the previous-Y input.  Structural tests check that the
graph is an explicit acyclic NAND netlist, that unknown levels propagate instead
of silently resolving to 0/1, and that the evaluated path imports no Python
executor.
"""
from __future__ import annotations

from pathlib import Path
import random
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import floating as F  # noqa: E402
import gate_alu_arith as G  # noqa: E402
from netlist import Circuit, Logic, bus_inputs, bus_value  # noqa: E402

WORD = 48
MASK48 = (1 << WORD) - 1
BITS41 = (1 << 41) - 1


def _word(exponent, mantissa):
    """Pack a 7-bit exponent and a 41-bit signed mantissa into a word."""
    return ((exponent & 0x7F) << 41) | (mantissa & BITS41)


def _additive_pairs():
    mants = (0, 1, -1, 2, -2, BITS41, -(1 << 40))
    pairs = [(_word(64, left), _word(64, right))
             for left in mants for right in mants]
    for gap in (1, 40, 41, 81, 127):
        for exponent in (0, 64):
            for left, right in ((1, 1), (-1, -1), (1, -1), (-1, 1)):
                pairs.append((_word(exponent, left),
                              _word((exponent + gap) & 0x7F, right)))
                pairs.append((_word((exponent + gap) & 0x7F, left),
                              _word(exponent, right)))
    return pairs


MODES = ((0, 0), (0, 0xFFFFFFFFFFFF), (1, 0x123456789ABC),
         (0x20, 0), (0x21, 0x8000000000), (2, 5))

EDGE_PAIRS = (
    (0, 0),
    (MASK48, 0),
    (0, MASK48),
    (MASK48, MASK48),
    (1, MASK48),
    (MASK48, 1),
    (1 << 40, 0),
    (0, 1 << 40),
)


def _vectors(count=96, seed=2026):
    rng = random.Random(seed)
    vectors = []
    index = 0
    for left, right in EDGE_PAIRS:
        mode, prev_y = MODES[index % len(MODES)]
        vectors.append((left, right, mode, prev_y))
        index += 1
    for left, right in _additive_pairs():
        mode, prev_y = MODES[index % len(MODES)]
        vectors.append((left, right, mode, prev_y))
        index += 1
    for _ in range(count):
        vectors.append((rng.getrandbits(48), rng.getrandbits(48),
                        rng.choice((0, 1, 2, 3, 0x20, 0x21, 0x3F)),
                        rng.getrandbits(48)))
    return vectors


VECTORS = _vectors()


def _drive(circuit, left, right, mode, prev_y):
    inputs = {}
    inputs.update(bus_inputs("a", WORD, left))
    inputs.update(bus_inputs("b", WORD, right))
    for bit in range(G.MODE_BITS):
        inputs[f"r{bit}"] = Logic.ONE if (mode >> bit) & 1 else Logic.ZERO
    inputs.update(bus_inputs("y", WORD, prev_y))
    return inputs


def _build(op):
    circuit, ops = G.build_arith_circuit(names=(op,))
    tag = f"op{G.ARITH_OPS.index(op)}"
    return circuit, tag, ops[op]


def _oracle(op, left, right, mode, prev_y):
    if op in G.ADDITIVE_OPS:
        negate_a, negate_b = {
            "a+x": (False, False), "a-x": (False, True),
            "x-a": (True, False), "amx": (True, True),
        }[op]
        acc, frac, _round, overflow = F.alu_add(
            left, right, negate_a, negate_b, mode, prev_y)
        return acc, frac, int(overflow)
    if op == "avx":
        acc, frac, _round, overflow = F.alu_change_sign(
            left, (right >> 40) & 1, mode, prev_y)
        return acc, frac, int(overflow)
    if op == "arx":
        return F.cyclic_add(left, right), 0, 0
    if op == "acx":
        return F.cyclic_add(F.besm6_count_ones(left), right), 0, 0
    if op == "apx":
        return F.pack(left, right), 0, 0
    if op == "aux":
        return F.unpack(left, right), 0, 0
    if op == "anx":
        if left == 0:
            return F.cyclic_add(0, right), 0, 0
        bit = F.besm6_highest_bit(left)
        _acc, frac = F.alu_shift(left, 0, 48 - bit)
        return F.cyclic_add(bit, right), frac, 0
    raise AssertionError(f"Unhandled opcode {op}")


class GateAluArithTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared, cls.shared_ops = cls._build_shared()

    @staticmethod
    def _build_shared():
        circuit = Circuit("shared-arith")
        a = circuit.input_bus("a", WORD)
        b = circuit.input_bus("b", WORD)
        r = circuit.input_bus("r", G.MODE_BITS)
        y = circuit.input_bus("y", WORD)
        hits = {name: circuit.input(f"hit{index}")
                for index, name in enumerate(G.ARITH_OPS)}
        a_out, y_out, flags = G.build_arith_opcode(circuit, hits, a, b, r, y)
        circuit.output_bus("a_out", a_out)
        circuit.output_bus("y_out", y_out)
        for flag, wire in flags.items():
            circuit.output(f"flag_{flag}", wire)
        return circuit, hits

    def _check_one(self, op, circuit, tag, left, right, mode, prev_y):
        out = circuit.evaluate(_drive(circuit, left, right, mode, prev_y))
        acc = bus_value(out, f"{tag}_a", WORD)
        frac = bus_value(out, f"{tag}_y", WORD)
        want_acc, want_frac, overflow = _oracle(
            op, left, right, mode, prev_y)
        message = (f"{op} a={left:#014x} b={right:#014x} "
                   f"r={mode:#04x} y={prev_y:#014x}")
        self.assertEqual((acc, frac), (want_acc, want_frac), message)
        self.assertEqual(out[f"{tag}_overflow"],
                         Logic.ONE if overflow else Logic.ZERO, message)
        self.assertEqual(out[f"{tag}_zero"],
                         Logic.ONE if want_acc == 0 else Logic.ZERO, message)
        self.assertEqual(out[f"{tag}_negative"],
                         Logic.ONE if (want_acc >> 40) & 1 else Logic.ZERO,
                         message)

    def test_opcode_catalog_and_flags(self):
        self.assertEqual(G.ARITH_OPS,
                         ("a+x", "a-x", "x-a", "amx", "arx", "avx",
                          "apx", "aux", "acx", "anx"))
        self.assertEqual(G.ADDITIVE_OPS, ("a+x", "a-x", "x-a", "amx"))
        self.assertEqual(G.FLAG_ORDER, ("overflow", "zero", "negative"))
        circuit = Circuit("catalog")
        a = circuit.input_bus("a", WORD)
        b = circuit.input_bus("b", WORD)
        r = circuit.input_bus("r", G.MODE_BITS)
        y = circuit.input_bus("y", WORD)
        subset = G.build_arith_ops(circuit, a, b, r, y, names=("a+x",))
        self.assertEqual(set(subset), {"a+x"})
        self.assertEqual(set(subset["a+x"]["flags"]), set(G.FLAG_ORDER))
        self.assertEqual(len(VECTORS),
                         len(EDGE_PAIRS) + len(_additive_pairs()) + 96)

    def test_additive_ops_match_oracle(self):
        for op in G.ADDITIVE_OPS:
            circuit, tag, entry = _build(op)
            self.assertEqual(len(entry["a_out"]), WORD)
            self.assertEqual(len(entry["y_out"]), WORD)
            for left, right, mode, prev_y in VECTORS:
                self._check_one(op, circuit, tag, left, right, mode, prev_y)

    def test_change_sign_matches_oracle(self):
        circuit, tag, _entry = _build("avx")
        for left, right, mode, prev_y in VECTORS:
            self._check_one("avx", circuit, tag, left, right, mode, prev_y)

    def test_logical_ops_match_oracle(self):
        for op in ("arx", "acx", "anx", "apx", "aux"):
            circuit, tag, _entry = _build(op)
            for left, right, mode, prev_y in VECTORS:
                self._check_one(op, circuit, tag, left, right, mode, prev_y)

    def test_shared_opcode_selection_matches_oracle(self):
        circuit = self.shared
        hits = self.shared_ops
        for index, (left, right, mode, prev_y) in enumerate(VECTORS[:12]):
            for op in G.ARITH_OPS:
                inputs = _drive(circuit, left, right, mode, prev_y)
                for name, wire in hits.items():
                    inputs[f"hit{G.ARITH_OPS.index(name)}"] = (
                        Logic.ONE if name == op else Logic.ZERO)
                out = circuit.evaluate(inputs)
                acc = bus_value(out, "a_out", WORD)
                frac = bus_value(out, "y_out", WORD)
                want_acc, want_frac, overflow = _oracle(
                    op, left, right, mode, prev_y)
                message = (f"shared {op} vector {index} "
                           f"a={left:#014x} b={right:#014x}")
                self.assertEqual((acc, frac), (want_acc, want_frac), message)
                self.assertEqual(out["flag_overflow"],
                                 Logic.ONE if overflow else Logic.ZERO)
                self.assertEqual(out["flag_zero"],
                                 Logic.ONE if want_acc == 0 else Logic.ZERO)
                self.assertEqual(
                    out["flag_negative"],
                    Logic.ONE if (want_acc >> 40) & 1 else Logic.ZERO)
        # With no hit wire asserted the shared network drives zero, not the
        # last unselected opcode's data.
        inputs = _drive(circuit, MASK48, 1, 0, MASK48)
        for index in range(len(G.ARITH_OPS)):
            inputs[f"hit{index}"] = Logic.ZERO
        out = circuit.evaluate(inputs)
        self.assertEqual(bus_value(out, "a_out", WORD), 0)
        self.assertEqual(bus_value(out, "y_out", WORD), 0)

    def test_zero_result_keeps_high_previous_y(self):
        prev_y = 0xA5F000001234
        expected_y = prev_y & ~((1 << 40) - 1)
        for op in G.ADDITIVE_OPS:
            circuit, tag, _entry = _build(op)
            if op == "a+x":
                left, right = _word(64, 5), _word(64, -5)
            elif op == "a-x":
                left, right = _word(64, 5), _word(64, 5)
            elif op == "x-a":
                left, right = _word(64, 5), _word(64, 5)
            else:
                left, right = _word(64, 5), _word(64, 5)
            out = circuit.evaluate(_drive(circuit, left, right, 0, prev_y))
            self.assertEqual(bus_value(out, f"{tag}_a", WORD), 0, op)
            self.assertEqual(bus_value(out, f"{tag}_y", WORD),
                             expected_y, op)
            self.assertEqual(out[f"{tag}_zero"], Logic.ONE, op)

    def test_four_state_unknowns_and_no_high_impedance(self):
        circuit, tag, _entry = _build("arx")
        inputs = {f"a{bit}": Logic.X for bit in range(WORD)}
        inputs.update({f"b{bit}": Logic.X for bit in range(WORD)})
        inputs.update({f"r{bit}": Logic.ZERO for bit in range(G.MODE_BITS)})
        inputs.update({f"y{bit}": Logic.ZERO for bit in range(WORD)})
        out = circuit.evaluate(inputs)
        for bit in range(WORD):
            self.assertIs(out[f"{tag}_a{bit}"], Logic.X)
            self.assertIs(out[f"{tag}_y{bit}"], Logic.ZERO)
        self.assertNotIn(Logic.Z, out.values())

        # A single unknown on A must reach the corresponding sum bit instead
        # of resolving to a silent 0/1.
        inputs = _drive(circuit, 0, 0, 0, 0)
        inputs["a0"] = Logic.X
        out = circuit.evaluate(inputs)
        self.assertIs(out[f"{tag}_a0"], Logic.X)

    def test_netlist_is_acyclic_and_reports_packages(self):
        circuit, _ops = G.build_arith_circuit()
        gates = circuit.gates
        self.assertEqual(len(gates), 80263)
        for gate in gates:
            self.assertLess(gate.a.index, gate.y.index)
            self.assertLess(gate.b.index, gate.y.index)
        resources = circuit.resources()
        self.assertEqual(resources["nand_gates"], len(gates))
        self.assertEqual(resources["quad_nand_packages"],
                         (len(gates) + 3) // 4)
        self.assertGreater(resources["max_logic_depth"], 100)
        self.assertFalse(resources["scope"].startswith("electrical"))
        shared = self.shared.resources()
        self.assertLess(shared["nand_gates"], len(gates))

    def test_evaluated_path_imports_no_executor(self):
        source = Path(G.__file__).read_text(encoding="utf-8")
        for line in source.splitlines():
            stripped = line.strip()
            if not stripped.startswith(("import ", "from ")):
                continue
            for forbidden in ("floating", "harness", "besm6_core",
                              "k584", "random", "numpy"):
                self.assertNotIn(forbidden, stripped,
                                 f"executor import: {stripped}")
        self.assertFalse(hasattr(G, "floating"))
        self.assertFalse(hasattr(G, "besm6_core"))

    def test_api_rejects_bad_widths_and_names(self):
        circuit = Circuit("bad")
        a = circuit.input_bus("a", WORD)
        b = circuit.input_bus("b", WORD)
        r = circuit.input_bus("r", G.MODE_BITS)
        y = circuit.input_bus("y", WORD)
        with self.assertRaises(ValueError):
            G.build_arith_ops(circuit, a, b, r, y, names=("a*x",))
        with self.assertRaises(ValueError):
            G.build_arith_ops(circuit, a[:47], b, r, y)
        with self.assertRaises(ValueError):
            G.build_arith_ops(circuit, a, b, r[:5], y)
        hits = {name: circuit.input(f"h{index}")
                for index, name in enumerate(G.ARITH_OPS[:-1])}
        with self.assertRaises(ValueError):
            G.build_arith_opcode(circuit, hits, a, b, r, y)

    def test_combined_gate_count_is_sum_of_individual_opcodes(self):
        total = 0
        for op in G.ARITH_OPS:
            circuit, _tag, _entry = _build(op)
            self.assertGreater(len(circuit.gates), 500, op)
            total += len(circuit.gates)
        combined, _ops = G.build_arith_circuit()
        self.assertEqual(len(combined.gates), total)


if __name__ == "__main__":
    unittest.main()
