"""Differential tests for the explicit-NAND ``a*x`` / ``a/x`` block.

The evaluated circuits are real acyclic NAND graphs from
``chips/gate_alu_muldiv_full.py`` (re-exported through
``chips/gate_alu_muldiv.build_muldiv``).  ``chips/floating.py`` is imported
here, in the test file only, as the independent oracle; no evaluated module
imports it.

Covered:

* ``alu_multiply`` / ``alu_divide`` equality on edge and random vectors,
  including zero operands, denormal and boundary mantissas, the ``+2**39``
  divisor special case, the denormal (invalid) divisor check, all six mode
  bits and the previous-Y input;
* the shared ``normalize_evaluate`` port on its own, with ``i = 0..3``,
  normalisation disabled, rounding disabled and signed exponents;
* four-state X propagation and the absence of high impedance;
* the one-hot opcode wrapper;
* measured NAND sections, quad packages and logic depth of the built graphs;
* the evaluated module source importing no executor/oracle.

The legacy cost archetype tests (array multiplier, restoring divider, leading
one detector, barrel shifter) are kept unchanged.
"""
from __future__ import annotations

from pathlib import Path
import random
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
ROOT = SIM
for entry in (ROOT / "chips", ROOT):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import floating as F  # noqa: E402  (oracle, test-only)
from netlist import Logic, bus_inputs, bus_value  # noqa: E402
import gate_alu_muldiv as muldiv  # noqa: E402
import gate_alu_muldiv_full as full  # noqa: E402

WORD = 48
MASK48 = (1 << WORD) - 1
BITS41 = (1 << 41) - 1
BITS40 = (1 << 40) - 1
BIT40 = 1 << 40


def _word(exponent, mantissa):
    """Pack a 7-bit exponent and a 41-bit signed mantissa."""
    return ((exponent & 0x7F) << 41) | (mantissa & BITS41)


MODES = ((0, 0), (0, 0xA5A5A5A5A5A5), (1, 0x0123456789AB), (2, 5),
         (3, 0), (0x20, 0xFFFFFFFFFFFF), (0x21, 0x8000000000),
         (0x1F, 1), (0x3F, 0x123456789ABC))

_CIRCUITS = {}


def _networks():
    if not _CIRCUITS:
        _CIRCUITS["multiply"] = full.build_multiply_network()
        _CIRCUITS["divide"] = full.build_divide_network()
        _CIRCUITS["normalize"] = full.build_normalize_network()
        wrapper, hits = full.build_muldiv_circuit()
        _CIRCUITS["wrapper"] = wrapper
        _CIRCUITS["hits"] = hits
    return _CIRCUITS


def _drive(circuit, a, b, mode, prev_y):
    inputs = {}
    inputs.update(bus_inputs("a", WORD, a))
    inputs.update(bus_inputs("b", WORD, b))
    inputs.update(bus_inputs("y", WORD, prev_y))
    for bit in range(full.MODE_BITS):
        inputs[f"r{bit}"] = Logic.ONE if (mode >> bit) & 1 else Logic.ZERO
    return inputs


def _evaluate(circuit, inputs):
    outputs = circuit.evaluate(inputs)
    for level in outputs.values():
        if level is Logic.Z:
            raise AssertionError("high-impedance output in a NAND block")
    return outputs


# ── vector construction ───────────────────────────────────────────────────
_EDGE_MANTISSAS = (0, 1, -1, 2, -2, -3, (1 << 39) - 1, 1 << 39,
                   -(1 << 39), (1 << 39) + 1, BIT40 - 1, -BIT40)
_EDGE_EXPONENTS = (0, 1, 63, 64, 65, 126, 127)
_EDGE_WORDS = tuple(_word(e, m) for e in _EDGE_EXPONENTS
                    for m in _EDGE_MANTISSAS)
_WORD_ONE = _word(64, 1)


def _multiply_vectors():
    pairs = [
        (0, 0),
        (0, _WORD_ONE),
        (_WORD_ONE, 0),
        (_WORD_ONE, _WORD_ONE),
        (_word(64, -BIT40), _word(64, -BIT40)),
        (_word(64, BIT40 - 1), _word(64, BIT40 - 1)),
        (_word(64, -(1 << 39)), _word(64, 1 << 39)),
        (_word(64, -1), _word(64, 1)),
        (_word(0, 1), _word(127, -1)),
        (_word(127, -BIT40), _word(0, BIT40 - 1)),
        (_word(65, 3), _word(66, -5)),
        (_word(64, 0), _word(64, 0)),
        (_word(0, 0), _word(127, BIT40 - 1)),
    ]
    steps = (1, 5, 11, 17, 23, 29, 37, 43, 47, 53, 61, 67)
    for index, step in enumerate(steps):
        pairs.append((_EDGE_WORDS[index * 3],
                      _EDGE_WORDS[(index * 3 + step) % len(_EDGE_WORDS)]))
    rng = random.Random(0x4D554C31)
    for _ in range(14):
        pairs.append((rng.getrandbits(48), rng.getrandbits(48)))
    vectors = []
    for index, (left, right) in enumerate(pairs):
        mode, prev_y = MODES[index % len(MODES)]
        vectors.append((left, right, mode, prev_y))
    return vectors


_DIV_DIVIDENDS = (
    0, _word(64, 1), _word(64, -1), _word(64, -BIT40), _word(64, BIT40 - 1),
    _word(127, 1 << 39), _word(0, -1), _word(65, -(1 << 39)),
    _word(64, 0x5555555555), _word(0, 0),
)


def _divide_vectors():
    pairs = [
        (0, _word(64, 0)),
        (_WORD_ONE, _word(64, 0)),
        (_word(64, -BIT40), _word(64, -BIT40)),
        (_word(64, -BIT40), _word(64, 1 << 39)),
        (_word(64, BIT40 - 1), _word(64, 1 << 39)),
        (_word(64, 1 << 39), _word(64, 1 << 39)),
        (_word(64, BIT40 - 1), _word(64, 1)),
        (_word(64, -BIT40), _word(64, 1)),
        (_word(64, 1), _word(64, -1)),
        (_word(64, -1), _word(64, 1)),
        (_word(64, 1 << 39), _word(64, (1 << 39) + 1)),
        (_word(64, -(1 << 39)), _word(64, (1 << 39) + 1)),
        (_word(0, 1), _word(127, -1)),
        (_word(127, BIT40 - 1), _word(65, 2)),
        (_word(64, 3), _word(64, 3)),
        (_word(64, -3), _word(65, 3)),
    ]
    divisors = (_word(64, 1), _word(64, -1), _word(64, 2),
                _word(64, (1 << 39) + 1), _word(64, BIT40 - 1),
                _word(0, 1), _word(127, -BIT40))
    for index, divisor in enumerate(divisors):
        pairs.append((_DIV_DIVIDENDS[index % len(_DIV_DIVIDENDS)], divisor))
        pairs.append((_DIV_DIVIDENDS[(index + 4) % len(_DIV_DIVIDENDS)],
                      divisor))
    rng = random.Random(0x44495631)
    for _ in range(12):
        pairs.append((rng.getrandbits(48), rng.getrandbits(48)))
    vectors = []
    for index, (left, right) in enumerate(pairs):
        mode, prev_y = MODES[index % len(MODES)]
        vectors.append((left, right, mode, prev_y))
    return vectors


_NORMALIZE_VECTORS = (
    (0, 0, 64, False, 0, 0),
    (0, 0, 0, False, 0, 0xA5A500000000),
    (0, 0, 0, False, 1, 0xA5A500000000),
    (0, 0, 0, True, 0, 0),
    (1, 0, 64, True, 0, 0),
    (-1, 0, 64, False, 0, 0),
    (1 << 39, 0, 64, False, 0, 0),
    (-(1 << 39), 0, 64, False, 0, 0),
    (2, BITS40, 64, False, 0, 0),
    (-2, BITS40, 64, False, 0, 0),
    (-2, 0, 65, False, 0x3F, 0x123456789ABC),
    (BIT40, 0, 64, False, 0, 0),
    (-BIT40, 0, 64, False, 0, 0),
    (3, 0, 0, False, 0, 0),
    (-3, 0, 0, False, 0, 0),
    (0, 1, 127, True, 0, 0),
    (1, (1 << 39) + 1, 1, True, 2, 0),
    (-1, 1, 127, False, 0x20, 0),
    (0, 0, 128, False, 0, 0),
    (1, 0, 190, False, 0, 0),
    (1, 0, 129, False, 0x20, 0),
    (-1, 0, 1, False, 0, 0),
    (0, 0, -80, False, 0, 0),
)


class _MEStub:
    """The only attributes ``normalize_evaluate`` reads."""

    __slots__ = ("mantissa", "exponent")

    def __init__(self, mantissa, exponent):
        self.mantissa = mantissa
        self.exponent = exponent


# ── differential checks ───────────────────────────────────────────────────
class MultiplyNetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuit = _networks()["multiply"]

    def _check(self, left, right, mode, prev_y):
        outputs = _evaluate(
            self.circuit, _drive(self.circuit, left, right, mode, prev_y))
        acc = bus_value(outputs, "a_out", WORD)
        frac = bus_value(outputs, "y_out", WORD)
        want_acc, want_frac, want_round, want_overflow = F.alu_multiply(
            left, right, mode, prev_y)
        message = (f"a*x a={left:#014x} b={right:#014x} "
                   f"r={mode:#04x} y={prev_y:#014x}")
        self.assertEqual((acc, frac), (want_acc, want_frac), message)
        self.assertEqual(outputs["flag_round_output"],
                         Logic.ONE if want_round else Logic.ZERO, message)
        self.assertEqual(outputs["flag_overflow"],
                         Logic.ONE if want_overflow else Logic.ZERO, message)
        self.assertEqual(outputs["flag_zero"],
                         Logic.ONE if want_acc == 0 else Logic.ZERO, message)
        self.assertEqual(outputs["flag_negative"],
                         Logic.ONE if (want_acc >> 40) & 1 else Logic.ZERO,
                         message)
        self.assertIs(outputs["flag_divisor_invalid"], Logic.ZERO, message)

    def test_matches_oracle_on_edge_and_random_vectors(self):
        vectors = _multiply_vectors()
        self.assertGreaterEqual(len(vectors), 34)
        for left, right, mode, prev_y in vectors:
            self._check(left, right, mode, prev_y)

    def test_denormal_high_part_is_shifted(self):
        """``|ma| = |mb| = 2**40`` gives a ``+2**40`` high part."""
        left = _word(65, -BIT40)
        right = _word(66, -BIT40)
        outputs = _evaluate(
            self.circuit, _drive(self.circuit, left, right, 0, 0))
        acc = bus_value(outputs, "a_out", WORD)
        want = F.alu_multiply(left, right, 0, 0)[0]
        self.assertEqual(acc, want)
        self.assertEqual((acc >> 41) & 0x7F, 68)

    def test_zero_operand_keeps_upper_previous_y(self):
        previous_y = 0xA5C300001234
        expected_y = previous_y & ~BITS40 & MASK48
        for left, right in ((0, _word(64, 5)), (_word(64, -7), 0), (0, 0)):
            outputs = _evaluate(
                self.circuit, _drive(self.circuit, left, right, 0, previous_y))
            self.assertEqual(bus_value(outputs, "a_out", WORD), 0)
            self.assertEqual(bus_value(outputs, "y_out", WORD), expected_y)
            self.assertEqual(outputs["flag_zero"], Logic.ONE)
            self.assertEqual(outputs["flag_overflow"], Logic.ZERO)

    def test_unknown_inputs_propagate_and_stay_four_state(self):
        inputs = {f"a{bit}": Logic.X for bit in range(WORD)}
        inputs.update({f"b{bit}": Logic.X for bit in range(WORD)})
        inputs.update({f"y{bit}": Logic.X for bit in range(WORD)})
        inputs.update({f"r{bit}": Logic.ZERO for bit in range(full.MODE_BITS)})
        outputs = _evaluate(self.circuit, inputs)
        for bit in range(WORD):
            self.assertIs(outputs[f"a_out{bit}"], Logic.X)
        inputs = _drive(self.circuit, 0, _WORD_ONE, 0, 0)
        inputs["a0"] = Logic.X
        outputs = _evaluate(self.circuit, inputs)
        self.assertTrue(any(outputs[f"a_out{bit}"] is Logic.X
                            for bit in range(WORD)))


class DivideNetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuit = _networks()["divide"]

    def _check(self, left, right, mode, prev_y):
        outputs = _evaluate(
            self.circuit, _drive(self.circuit, left, right, mode, prev_y))
        acc = bus_value(outputs, "a_out", WORD)
        frac = bus_value(outputs, "y_out", WORD)
        want_acc, want_frac, want_round, want_overflow = F.alu_divide(
            left, right, mode, prev_y)
        message = (f"a/x a={left:#014x} b={right:#014x} "
                   f"r={mode:#04x} y={prev_y:#014x}")
        self.assertEqual((acc, frac), (want_acc, want_frac), message)
        self.assertEqual(outputs["flag_round_output"],
                         Logic.ONE if want_round else Logic.ZERO, message)
        self.assertEqual(outputs["flag_overflow"],
                         Logic.ONE if want_overflow else Logic.ZERO, message)
        self.assertEqual(outputs["flag_zero"],
                         Logic.ONE if want_acc == 0 else Logic.ZERO, message)
        self.assertEqual(outputs["flag_negative"],
                         Logic.ONE if (want_acc >> 40) & 1 else Logic.ZERO,
                         message)
        invalid = ((right >> 40) & 1) == ((right >> 39) & 1)
        self.assertEqual(outputs["flag_divisor_invalid"],
                         Logic.ONE if invalid else Logic.ZERO, message)

    def test_matches_oracle_on_edge_and_random_vectors(self):
        vectors = _divide_vectors()
        self.assertGreaterEqual(len(vectors), 40)
        for left, right, mode, prev_y in vectors:
            self._check(left, right, mode, prev_y)

    def test_denormal_divisor_returns_zero_words(self):
        for divisor in (0, _word(64, 0), _word(127, 1), _word(0, -1)):
            outputs = _evaluate(
                self.circuit,
                _drive(self.circuit, _WORD_ONE, divisor, 0, 0xFFFFFFFFFF))
            self.assertEqual(bus_value(outputs, "a_out", WORD), 0)
            self.assertEqual(bus_value(outputs, "y_out", WORD), 0)
            self.assertEqual(outputs["flag_divisor_invalid"], Logic.ONE)
            self.assertEqual(outputs["flag_overflow"], Logic.ZERO)

    def test_special_plus_2_39_divisor(self):
        special = _word(64, 1 << 39)
        for dividend in (_WORD_ONE, _word(64, -1), _word(64, -BIT40)):
            outputs = _evaluate(
                self.circuit, _drive(self.circuit, dividend, special, 0, 0))
            acc = bus_value(outputs, "a_out", WORD)
            self.assertEqual(acc, F.alu_divide(dividend, special, 0, 0)[0])
            self.assertIs(outputs["flag_divisor_invalid"], Logic.ZERO)

    def test_small_divisor_and_large_remainder(self):
        """Exercise the saturated-remainder path (|r| >= 2**41)."""
        for dividend in (_word(64, BIT40 - 1), _word(64, -BIT40),
                         _word(64, 1), _word(127, -(1 << 39))):
            for divisor in (_word(64, 1), _word(64, -1), _word(64, 2),
                            _word(64, -2), _word(0, 1)):
                self._check(dividend, divisor, 0, 0)

    def test_unknown_inputs_propagate_and_stay_four_state(self):
        inputs = {f"a{bit}": Logic.X for bit in range(WORD)}
        inputs.update({f"b{bit}": Logic.X for bit in range(WORD)})
        inputs.update({f"y{bit}": Logic.X for bit in range(WORD)})
        inputs.update({f"r{bit}": Logic.ZERO for bit in range(full.MODE_BITS)})
        outputs = _evaluate(self.circuit, inputs)
        self.assertTrue(any(outputs[f"a_out{bit}"] is Logic.X
                            for bit in range(WORD)))
        self.assertTrue(any(outputs[f"y_out{bit}"] is Logic.X
                            for bit in range(WORD)))


class NormalizePortTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.circuit = _networks()["normalize"]

    def _check(self, mantissa, y40, exponent, round_in, mode, prev_y):
        inputs = bus_inputs("mant", 44, mantissa & ((1 << 44) - 1))
        inputs.update(bus_inputs("y40", 40, y40))
        inputs.update(bus_inputs("exp", 9, exponent & 0x1FF))
        inputs["round"] = Logic.ONE if round_in else Logic.ZERO
        inputs.update({f"r{bit}": Logic.ONE if (mode >> bit) & 1
                       else Logic.ZERO for bit in range(full.MODE_BITS)})
        inputs.update(bus_inputs("y", WORD, prev_y))
        outputs = _evaluate(self.circuit, inputs)
        acc = bus_value(outputs, "a_out", WORD)
        frac = bus_value(outputs, "y_out", WORD)
        stub = _MEStub(F._sign_extend(mantissa & ((1 << 44) - 1), 44),
                       exponent)
        want_acc, want_frac, want_round, want_overflow = \
            F.normalize_evaluate(stub, y40, round_in, mode, prev_y)
        message = (f"normalize mant={mantissa:#x} y={y40:#x} "
                   f"exp={exponent} round={round_in} r={mode:#04x}")
        self.assertEqual((acc, frac), (want_acc, want_frac), message)
        self.assertEqual(outputs["flag_round_output"],
                         Logic.ONE if want_round else Logic.ZERO, message)
        self.assertEqual(outputs["flag_overflow"],
                         Logic.ONE if want_overflow else Logic.ZERO, message)
        self.assertEqual(outputs["flag_zero"],
                         Logic.ONE if want_acc == 0 else Logic.ZERO, message)
        self.assertEqual(outputs["flag_negative"],
                         Logic.ONE if (want_acc >> 40) & 1 else Logic.ZERO,
                         message)

    def test_matches_oracle(self):
        for mantissa, y40, exponent, round_in, mode, prev_y in \
                _NORMALIZE_VECTORS:
            self._check(mantissa, y40, exponent, round_in, mode, prev_y)

    def test_random_vectors(self):
        rng = random.Random(0x4E4F524D)
        for _ in range(24):
            mantissa = rng.getrandbits(41) - (1 << 40)
            y40 = rng.getrandbits(40)
            exponent = rng.randrange(-100, 200)
            round_in = rng.random() < 0.5
            mode = rng.choice((0, 1, 2, 3, 0x20, 0x21, 0x3F, 0x1F))
            prev_y = rng.getrandbits(48)
            self._check(mantissa, y40, exponent, round_in, mode, prev_y)


class OpcodeWrapperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        networks = _networks()
        cls.wrapper = networks["wrapper"]
        cls.hits = networks["hits"]

    def _drive(self, left, right, mode, prev_y, selected):
        inputs = _drive(self.wrapper, left, right, mode, prev_y)
        for name, wire in self.hits.items():
            index = full.MULDIV_OPS.index(name)
            inputs[f"hit{index}"] = (
                Logic.ONE if name == selected else Logic.ZERO)
        return inputs

    def test_one_hot_selection_matches_both_oracles(self):
        vectors = _multiply_vectors()[:6] + _divide_vectors()[:6]
        for index, (left, right, mode, prev_y) in enumerate(vectors):
            selected = full.MULDIV_OPS[index % 2]
            outputs = _evaluate(
                self.wrapper,
                self._drive(left, right, mode, prev_y, selected))
            acc = bus_value(outputs, "a_out", WORD)
            frac = bus_value(outputs, "y_out", WORD)
            oracle = (F.alu_multiply if selected == "a*x" else F.alu_divide)
            want_acc, want_frac, want_round, want_overflow = oracle(
                left, right, mode, prev_y)
            message = (f"wrapper {selected} a={left:#014x} b={right:#014x}")
            self.assertEqual((acc, frac), (want_acc, want_frac), message)
            self.assertEqual(outputs["flag_overflow"],
                             Logic.ONE if want_overflow else Logic.ZERO,
                             message)
            self.assertEqual(outputs["flag_round_output"],
                             Logic.ONE if want_round else Logic.ZERO,
                             message)
            self.assertEqual(outputs["flag_zero"],
                             Logic.ONE if want_acc == 0 else Logic.ZERO,
                             message)

    def test_no_hit_drives_zero(self):
        inputs = _drive(self.wrapper, MASK48, MASK48, 0, MASK48)
        for index in range(len(full.MULDIV_OPS)):
            inputs[f"hit{index}"] = Logic.ZERO
        outputs = _evaluate(self.wrapper, inputs)
        self.assertEqual(bus_value(outputs, "a_out", WORD), 0)
        self.assertEqual(bus_value(outputs, "y_out", WORD), 0)
        for flag in full.FLAG_ORDER:
            self.assertIs(outputs[f"flag_{flag}"], Logic.ZERO, flag)

    def test_missing_hit_wire_is_rejected(self):
        circuit = muldiv.Circuit("partial")
        a = circuit.input_bus("a", WORD)
        b = circuit.input_bus("b", WORD)
        r = circuit.input_bus("r", full.MODE_BITS)
        y = circuit.input_bus("y", WORD)
        with self.assertRaises(ValueError):
            full.build_muldiv_opcode(circuit, {"a*x": circuit.input("hit")},
                                     a, b, r, y)
        with self.assertRaises(ValueError):
            full.build_muldiv_opcode(circuit, {}, a[:47], b, r, y)


class PublicEntryTests(unittest.TestCase):
    def test_build_muldiv_now_delegates_to_the_nand_block(self):
        circuit = full.Circuit("entry")
        a = circuit.input_bus("a", WORD)
        b = circuit.input_bus("b", WORD)
        r = circuit.input_bus("r", full.MODE_BITS)
        y = circuit.input_bus("y", WORD)
        hits = {name: circuit.input(f"hit{index}")
                for index, name in enumerate(full.MULDIV_OPS)}
        a_out, y_out, flags = muldiv.build_muldiv(circuit, hits, a, b, r, y)
        circuit.output_bus("a_out", a_out)
        circuit.output_bus("y_out", y_out)
        for name, wire in flags.items():
            circuit.output(f"flag_{name}", wire)
        self.assertGreater(len(circuit.gates), 100000)
        for name, wire in hits.items():
            self.assertTrue(hasattr(wire, "index"))
        left, right, mode, prev_y = _multiply_vectors()[3]
        inputs = _drive(circuit, left, right, mode, prev_y)
        inputs["hit0"] = Logic.ONE
        inputs["hit1"] = Logic.ZERO
        outputs = _evaluate(circuit, inputs)
        self.assertEqual(bus_value(outputs, "a_out", WORD),
                         F.alu_multiply(left, right, mode, prev_y)[0])

    def test_report_records_the_implementation(self):
        report = muldiv.feasibility_report()
        self.assertEqual(report["decision"], "combinational-explicit-nand")
        self.assertEqual(report["build_muldiv_status"], "implemented")
        measured = report["measured"]
        self.assertEqual(set(measured),
                         {"multiply", "divide", "normalize",
                          "opcode_wrapper", "note"})
        for name in ("multiply", "divide", "normalize", "opcode_wrapper"):
            self.assertGreater(measured[name]["nand_gates"], 1000, name)
            self.assertEqual(
                measured[name]["quad_nand_packages"],
                (measured[name]["nand_gates"] + 3) // 4, name)
        self.assertLessEqual(measured["multiply"]["nand_gates"], 40000)
        self.assertGreater(report["ratio_sequential_to_composite_gates"], 0)


class StructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.networks = _networks()

    def test_netlists_are_acyclic_and_report_packages(self):
        expected = {
            "multiply": (31527, 597),
            "divide": (71464, 4611),
            "normalize": (9463, 161),
            "wrapper": (104001, 4615),
        }
        for name, (gates, depth) in expected.items():
            circuit = self.networks[name]
            self.assertEqual(len(circuit.gates), gates, name)
            for gate in circuit.gates:
                self.assertLess(gate.a.index, gate.y.index, name)
                self.assertLess(gate.b.index, gate.y.index, name)
            resources = circuit.resources()
            self.assertEqual(resources["nand_gates"], gates, name)
            self.assertEqual(resources["quad_nand_packages"],
                             (gates + 3) // 4, name)
            self.assertEqual(resources["max_logic_depth"], depth, name)
            self.assertFalse(resources["scope"].startswith("electrical"))

    def test_measured_resources_are_stable(self):
        measured = full.measure_resources()
        cached = self.networks
        self.assertEqual(measured["multiply"]["nand_gates"],
                         len(cached["multiply"].gates))
        self.assertEqual(measured["divide"]["nand_gates"],
                         len(cached["divide"].gates))
        self.assertEqual(measured["normalize"]["nand_gates"],
                         len(cached["normalize"].gates))
        self.assertEqual(measured["opcode_wrapper"]["nand_gates"],
                         len(cached["wrapper"].gates))

    def test_evaluated_path_imports_no_executor(self):
        for module in (full, muldiv):
            source = Path(module.__file__).read_text(encoding="utf-8")
            for line in source.splitlines():
                stripped = line.strip()
                if not stripped.startswith(("import ", "from ")):
                    continue
                for forbidden in ("floating", "harness", "besm6_core",
                                  "k584", "random", "numpy"):
                    self.assertNotIn(forbidden, stripped,
                                     f"executor import in {module.__name__}: "
                                     f"{stripped}")
            self.assertFalse(hasattr(module, "floating"))
            self.assertFalse(hasattr(module, "besm6_core"))
        self.assertFalse(hasattr(full, "alu_multiply"))
        self.assertFalse(hasattr(full, "alu_divide"))


# ── legacy cost archetypes ────────────────────────────────────────────────
def _arith_evaluate(circuit, inputs):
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
                    outputs = _arith_evaluate(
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
            outputs = _arith_evaluate(
                self.wide, bus_inputs("a", 41, a) | bus_inputs("b", 41, b))
            self.assertEqual(bus_value(outputs, "p", 82), a * b)

    def test_signed_product_split_matches_floating_oracle(self):
        """Only the test uses the oracle; the graph never imports it."""
        rng = random.Random(0x464C4F41)
        for _ in range(12):
            word_a = rng.getrandbits(48)
            word_b = rng.getrandbits(48)
            ma, mb = F.ME(word_a).mantissa, F.ME(word_b).mantissa
            outputs = _arith_evaluate(
                self.wide,
                bus_inputs("a", 41, abs(ma)) | bus_inputs("b", 41, abs(mb)))
            magnitude = bus_value(outputs, "p", 82)
            product = -magnitude if (ma < 0) ^ (mb < 0) else magnitude
            oracle = F.ME(word_a)
            low = oracle.multiply(mb)
            self.assertEqual(oracle.mantissa, product >> 40)
            self.assertEqual(low, product & BITS40)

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
                    outputs = _arith_evaluate(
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
            outputs = _arith_evaluate(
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
                outputs = _arith_evaluate(circuit,
                                          bus_inputs("x", width, value))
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
                    outputs = _arith_evaluate(
                        circuit,
                        bus_inputs("x", width, value)
                        | bus_inputs("s", 6, shift))
                    self.assertEqual(
                        bus_value(outputs, "y", width), value >> shift)


class OracleContractTests(unittest.TestCase):
    """Pin the oracle behaviour the gate block must reproduce."""

    def test_multiply_zero_preserves_upper_y_only(self):
        previous_y = 0xA5A5A5A5A5A5
        a_out, y_out, round_flag, overflow = F.alu_multiply(
            0, (64 << 41) | 1, 0, previous_y)
        self.assertEqual(a_out, 0)
        self.assertEqual(y_out, previous_y & ~BITS40 & MASK48)
        self.assertFalse(round_flag)
        self.assertFalse(overflow)

    def test_divisor_check_is_denormal_not_literal_zero(self):
        negative = (64 << 41) | (1 << 40) | (1 << 39)
        positive = (64 << 41) | (1 << 39)
        self.assertEqual(F.alu_divide(positive, negative, 0, 0),
                         (0, 0, False, False))
        self.assertNotEqual(F.alu_divide(positive, positive, 0, 0)[0], 0)


if __name__ == "__main__":
    unittest.main()
