"""Explicit NAND support network for BESM-6 exponent and mantissa alignment.

This module adds three small, independent zero-delay circuits:

* ``build_exponent_compare`` -- 7-bit ordering and |e_a - e_b|;
* ``build_mantissa_flags``   -- sign/denormal/zero for a 41-bit mantissa;
* ``build_barrel_shifter``   -- saturated 0..40 right shift of 41 bits.

``FloatingAligner`` is the integer-facing wrapper.  It does not implement an
ALU: normalization, rounding, the low register, overflow handling and the
actual addition remain in ``floating.py``.  No gate delays, pin numbers or
electrical properties are claimed; the netlist is a functional four-NAND
allocation only.

Mantissa convention: the 41-bit field is signed two's complement with the sign
at bit 40.  The flag circuit additionally receives bit 41 so that the same
``bit40 ^ bit41`` test as ``floating.ME.is_denormal`` can detect an
intermediate result that no longer fits in 41 bits.  For a canonical
sign-extended value bit 41 repeats bit 40, so a fresh negative operand is not
denormal.  The shifter, in contrast, works on the raw unsigned 41-bit pattern.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from floating import ME, alu_add  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, mux2, not1, or2, xor2,
)

EXPONENT_BITS = 7
MANTISSA_BITS = 41
MANTISSA_EXT_BITS = 42
SHIFT_BITS = 6
MAX_EXPONENT = (1 << EXPONENT_BITS) - 1
LOW40_MASK = (1 << 40) - 1
MANTISSA_MASK = (1 << MANTISSA_BITS) - 1
EXT_MASK = (1 << MANTISSA_EXT_BITS) - 1
MANTISSA_SIGN = 1 << 40
MAX_SHIFT = 40
SHIFT_MASK = (1 << SHIFT_BITS) - 1


def _or_reduce(c, wires):
    """OR tree; an empty input is the circuit constant zero."""
    current = list(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        following = [or2(c, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _bit(outputs, name):
    """Convert a four-state output to 0/1, refusing X/Z instead of zeroing."""
    level = outputs[name]
    if level is Logic.ONE:
        return 1
    if level is Logic.ZERO:
        return 0
    raise ValueError(f"Output {name!r} is {level.value!r}, not a defined level")


def build_exponent_compare():
    """7-bit exponent comparator and absolute difference.

    Both differences are formed with the generic NAND adder:
    ``ea + ~eb + 1`` and ``eb + ~ea + 1``.  Their carry-outs distinguish
    greater/equal without a signed intermediate.  The selected low value is
    ``|ea - eb|``; the same select drives ``max_exp``.
    """
    c = Circuit("besm6-exponent-compare")
    ea = c.input_bus("ea", EXPONENT_BITS)
    eb = c.input_bus("eb", EXPONENT_BITS)

    diff_ab, ge_ab = adder(c, ea, tuple(not1(c, bit) for bit in eb), c.one)
    diff_ba, ge_ba = adder(c, eb, tuple(not1(c, bit) for bit in ea), c.one)

    ge_ab_bar = not1(c, ge_ab)
    ge_ba_bar = not1(c, ge_ba)
    eq = and2(c, ge_ab, ge_ba)
    a_gt_b = and2(c, ge_ab, ge_ba_bar)
    b_gt_a = and2(c, ge_ab_bar, ge_ba)

    # select=ge_ab: 0 -> b>a branch, 1 -> a>=b branch.
    diff = tuple(mux2(c, ge_ab, diff_ba[i], diff_ab[i], ge_ab_bar)
                 for i in range(EXPONENT_BITS))
    max_exp = tuple(mux2(c, ge_ab, eb[i], ea[i], ge_ab_bar)
                    for i in range(EXPONENT_BITS))

    c.output("eq", eq)
    c.output("a_gt_b", a_gt_b)
    c.output("b_gt_a", b_gt_a)
    c.output_bus("diff", diff)
    c.output_bus("max_exp", max_exp)
    return c


def build_mantissa_flags():
    """Sign, denormal and zero flags for a 41-bit mantissa plus extension.

    ``negative`` is bit 40.  ``denormal`` compares bit 40 with bit 41, i.e.
    the same test as ``ME.is_denormal`` after sign extension.  ``zero`` ignores
    the sign and tests only the 40 magnitude bits.
    """
    c = Circuit("besm6-mantissa-flags")
    m = c.input_bus("m", MANTISSA_EXT_BITS)

    negative = m[40]
    denormal = xor2(c, m[40], m[41])
    zero = not1(c, _or_reduce(c, m[:40]))

    c.output("negative", negative)
    c.output("denormal", denormal)
    c.output("zero", zero)
    return c


def build_barrel_shifter():
    """41-bit logical right shifter with saturation at 40.

    The requested 6-bit shift is clamped to 0..40 before six mux stages with
    weights 32, 16, 8, 4, 2, 1.  ``too_large`` is set when the request was
    41..63.  Output ``shift_count`` is the clamped count, so ``shifted`` is
    always ``m >> shift_count`` for an unsigned mantissa.
    """
    c = Circuit("besm6-barrel-shift41")
    m = c.input_bus("m", MANTISSA_BITS)
    shift = c.input_bus("shift", SHIFT_BITS)

    # shift - 41; carry-out is 1 exactly when shift >= 41.
    minus_41 = tuple(c.zero if (41 >> i) & 1 else c.one
                     for i in range(SHIFT_BITS))
    _, too_large = adder(c, shift, minus_41, c.one)

    # Clamp: too_large ? 40 : shift.
    forty = tuple(c.one if (40 >> i) & 1 else c.zero
                  for i in range(SHIFT_BITS))
    too_large_bar = not1(c, too_large)
    shift_count = tuple(mux2(c, too_large, shift[i], forty[i], too_large_bar)
                        for i in range(SHIFT_BITS))

    current = m
    for weight, select_bit in ((32, 5), (16, 4), (8, 3), (4, 2), (2, 1), (1, 0)):
        select = shift_count[select_bit]
        select_bar = not1(c, select)
        following = []
        for i in range(MANTISSA_BITS):
            high = current[i + weight] if i + weight < MANTISSA_BITS else c.zero
            following.append(mux2(c, select, current[i], high, select_bar))
        current = tuple(following)

    c.output_bus("shifted", current)
    c.output_bus("shift_count", shift_count)
    c.output("too_large", too_large)
    return c


@dataclass(frozen=True)
class ExponentCompare:
    eq: int
    a_gt_b: int
    b_gt_a: int
    diff: int
    max_exp: int


@dataclass(frozen=True)
class MantissaFlags:
    negative: int
    denormal: int
    zero: int


@dataclass(frozen=True)
class Alignment:
    shifted41: int
    shift_count6: int
    too_large: int


class FloatingAligner:
    """Integer wrapper around the three explicit NAND circuits.

    This is a compare/flags/shift helper, not a complete floating ALU.  It
    never converts X, Z or ``None`` into zero: invalid integer inputs raise
    ``ValueError`` and undefined netlist outputs raise on extraction.
    """

    def __init__(self):
        self._compare_circuit = None
        self._flags_circuit = None
        self._shift_circuit = None

    @property
    def compare_circuit(self):
        if self._compare_circuit is None:
            self._compare_circuit = build_exponent_compare()
        return self._compare_circuit

    @property
    def flags_circuit(self):
        if self._flags_circuit is None:
            self._flags_circuit = build_mantissa_flags()
        return self._flags_circuit

    @property
    def shift_circuit(self):
        if self._shift_circuit is None:
            self._shift_circuit = build_barrel_shifter()
        return self._shift_circuit

    @property
    def packages(self):
        return self.resources()["quad_nand_packages"]

    @staticmethod
    def _integer(value, low, high, label):
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{label} must be an integer in {low}..{high}")
        return value

    def compare(self, exponents):
        """Compare a pair of 7-bit exponents and return |e_a - e_b| and max."""
        if type(exponents) not in (tuple, list) or len(exponents) != 2:
            raise ValueError("exponents must be a pair of two integers")
        ea = self._integer(exponents[0], 0, MAX_EXPONENT, "e_a")
        eb = self._integer(exponents[1], 0, MAX_EXPONENT, "e_b")
        outputs = self.compare_circuit.evaluate({
            **bus_inputs("ea", EXPONENT_BITS, ea),
            **bus_inputs("eb", EXPONENT_BITS, eb),
        })
        return ExponentCompare(
            eq=_bit(outputs, "eq"),
            a_gt_b=_bit(outputs, "a_gt_b"),
            b_gt_a=_bit(outputs, "b_gt_a"),
            diff=bus_value(outputs, "diff", EXPONENT_BITS),
            max_exp=bus_value(outputs, "max_exp", EXPONENT_BITS),
        )

    def flags(self, mantissa41):
        """Flags for a signed, sign-extended 41-bit mantissa.

        Accepted range is the signed 42-bit range ``-2^41 .. 2^41-1`` so that
        an overflowing intermediate sum can still be inspected.  A canonical
        41-bit operand lies in ``-2^40 .. 2^40-1``.
        """
        value = self._integer(mantissa41, -(1 << 41), (1 << 41) - 1,
                              "mantissa41")
        outputs = self.flags_circuit.evaluate(
            bus_inputs("m", MANTISSA_EXT_BITS, value & EXT_MASK))
        return MantissaFlags(
            negative=_bit(outputs, "negative"),
            denormal=_bit(outputs, "denormal"),
            zero=_bit(outputs, "zero"),
        )

    def align(self, mantissa41, shift):
        """Logical right shift of an unsigned 41-bit mantissa, saturated at 40."""
        mantissa = self._integer(mantissa41, 0, MANTISSA_MASK, "mantissa41")
        count = self._integer(shift, 0, SHIFT_MASK, "shift")
        outputs = self.shift_circuit.evaluate({
            **bus_inputs("m", MANTISSA_BITS, mantissa),
            **bus_inputs("shift", SHIFT_BITS, count),
        })
        return Alignment(
            shifted41=bus_value(outputs, "shifted", MANTISSA_BITS),
            shift_count6=bus_value(outputs, "shift_count", SHIFT_BITS),
            too_large=_bit(outputs, "too_large"),
        )

    def resources(self):
        """Per-circuit and total gate/package/depth resources."""
        parts = {
            "exponent_compare": self.compare_circuit.resources(),
            "mantissa_flags": self.flags_circuit.resources(),
            "barrel_shifter": self.shift_circuit.resources(),
        }
        total_gates = sum(part["nand_gates"] for part in parts.values())
        total_packages = sum(part["quad_nand_packages"] for part in parts.values())
        return {
            **parts,
            "nand_gates": total_gates,
            "quad_nand_packages": total_packages,
            "unused_nand_sections":
                sum(part["unused_nand_sections"] for part in parts.values()),
            "max_logic_depth": max(part["max_logic_depth"]
                                   for part in parts.values()),
            "scope": "three separate zero-delay NAND circuits; "
                     "no pinout, timing or electrical BOM",
        }

    def verify(self, vectors=64):
        """Cross-check circuits against integer references and floating.ME.

        Exponent order, sign, denormal and zero are compared with
        ``floating.ME``.  For non-negative mantissas the shifter is compared
        with the plain ``m >> shift`` formula.  A small ``alu_add`` family with
        one-bit mantissas confirms the ``|e_a - e_b|`` alignment rule.  This is
        not a claim that the module is a complete ALU.
        """
        if type(vectors) is not int or vectors < 0:
            raise ValueError("vectors must be a non-negative integer")
        rng = random.Random(0x584)

        edges = (0, 1, 2, 63, 64, 125, 126, MAX_EXPONENT)
        exponent_pairs = [(a, b) for a in edges for b in edges]
        exponent_pairs += [(rng.randrange(MAX_EXPONENT + 1),
                            rng.randrange(MAX_EXPONENT + 1))
                           for _ in range(vectors)]
        for ea, eb in exponent_pairs:
            result = self.compare((ea, eb))
            assert result.eq == int(ea == eb), (ea, eb)
            assert result.a_gt_b == int(ea > eb), (ea, eb)
            assert result.b_gt_a == int(ea < eb), (ea, eb)
            assert result.diff == abs(ea - eb), (ea, eb)
            assert result.max_exp == max(ea, eb), (ea, eb)

        flag_values = [
            0, 1, -1, LOW40_MASK, MANTISSA_SIGN, MANTISSA_SIGN + 1,
            -MANTISSA_SIGN, -MANTISSA_SIGN - 1,
            (1 << 41) - 1, -(1 << 41),
        ]
        flag_values += [rng.randrange(-(1 << 41), 1 << 41)
                        for _ in range(vectors)]
        for value in flag_values:
            result = self.flags(value)
            assert result.negative == (value >> 40) & 1, value
            assert result.denormal == ((value >> 40) ^ (value >> 41)) & 1, value
            assert result.zero == int((value & LOW40_MASK) == 0), value

        shift_values = [0, 1, 2, 31, 32, 39, 40, 41, 42, SHIFT_MASK]
        shift_values += [rng.randrange(SHIFT_MASK + 1) for _ in range(vectors)]
        mantissa_values = [0, 1, 2, (1 << 39), MANTISSA_MASK,
                           MANTISSA_MASK - 1]
        mantissa_values += [rng.getrandbits(MANTISSA_BITS)
                            for _ in range(vectors)]
        for mantissa in mantissa_values:
            for count in shift_values:
                result = self.align(mantissa, count)
                expected_count = min(count, MAX_SHIFT)
                assert result.shifted41 == mantissa >> expected_count, (
                    mantissa, count)
                assert result.shift_count6 == expected_count, (mantissa, count)
                assert result.too_large == int(count > MAX_SHIFT), (
                    mantissa, count)

        # floating.ME cross-check on complete 48-bit words.
        words = [0, 1, MANTISSA_SIGN, (1 << 41) | 1,
                 (MAX_EXPONENT << 41) | MANTISSA_SIGN,
                 (MAX_EXPONENT << 41) | 1]
        words += [rng.getrandbits(48) for _ in range(vectors)]
        for word in words:
            me = ME(word)
            flags = self.flags(me.mantissa)
            assert flags.negative == int(me.is_negative()), word
            assert flags.denormal == int(me.is_denormal()), word
            assert flags.zero == int((me.mantissa & LOW40_MASK) == 0), word
        for first in words:
            for second in words[:8]:
                ea, eb = ME(first).exponent, ME(second).exponent
                result = self.compare((ea, eb))
                assert result.diff == abs(ea - eb), (first, second)
                assert result.max_exp == max(ea, eb), (first, second)

        # alu_add aligns a one-bit non-negative mantissa by |e_a - e_b|.
        # The normalized sum is 2^39 + 2^(39-d), or 2^39 for d == 40.
        alu_cases = 0
        for d in range(1, MAX_SHIFT + 1):
            high = (64 << 41) | 1
            low = ((64 - d) << 41) | 1
            comparison = self.compare((64, 64 - d))
            assert comparison.diff == d and comparison.a_gt_b == 1
            shifted = self.align(1, d)
            assert shifted.shifted41 == 0 and shifted.shift_count6 == d
            accumulator, _, _, _ = alu_add(high, low, False, False, 0, 0)
            me = ME(accumulator)
            expected_mantissa = (1 << 39) | (
                (1 << (39 - d)) if d < MAX_SHIFT else 0)
            assert me.mantissa == expected_mantissa, (d, me.mantissa)
            assert me.exponent == 64 - 39, (d, me.exponent)
            alu_cases += 1

        resources = self.resources()
        return {
            "exponent_vectors": len(exponent_pairs),
            "flag_vectors": len(flag_values),
            "align_vectors": len(mantissa_values) * len(shift_values),
            "alu_add_alignment_cases": alu_cases,
            "vectors": (len(exponent_pairs) + len(flag_values)
                        + len(mantissa_values) * len(shift_values) + alu_cases),
            "nand_gates": resources["nand_gates"],
            "quad_nand_packages": resources["quad_nand_packages"],
            "max_logic_depth": resources["max_logic_depth"],
            "timing": "zero-delay-topological",
            "scope": "exponent compare, mantissa flags and barrel alignment "
                     "only; not a complete ALU",
            "verified": True,
        }
