"""Explicit NAND observe/reference network for BESM-6 floating arithmetic.

The canonical :class:`chips.floating.FloatingAlu` remains the only owner of the
floating result word, the low register, rounding/overflow flags and operand
arithmetic.  The three existing aligner circuits in ``chips.floating_block``
are left untouched: this module never rebuilds the exponent comparator, the
mantissa flag decoder or the barrel shifter.  A private
:class:`~chips.floating_block.FloatingAligner` supplies their observed facts,
and the graph below turns those facts into explicit ordering, alignment,
normalization, flag and comparison decisions.

One probe is one zero-delay observation of a canonical operation.  Operands,
mode bits, canonical result fields and aligner facts are supplied as input
bits; the NAND graph derives decisions from them and the comparison harness
checks every decision against a private canonical instance.  No caller-owned
object is mutated, no mismatch is silently repaired, and X/Z inputs are
refused instead of being converted to zero.

No gate delays, clock rates, package wiring or electrical qualification are
claimed.  ``verified`` is always False and ``timing_status`` is ``"unknown"``.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from floating import (  # noqa: E402
    BITS40, BITS41, BITS42, MASK48, R_ADD, R_LOG, R_MULT, R_NORM_DISABLE,
    R_OVF_DISABLE, R_ROUND_DISABLE, FloatingAlu, ME,
)
from floating_block import EXT_MASK, FloatingAligner  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, mux2, not1, or2,
    xor2,
)

SCHEMA = "besm6-floating-arithmetic-netlist-v1"
BLOCK = ("floating arithmetic (exponent/mantissa order, normalization, "
         "flags and comparisons)")
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

EXP_BITS = 7
MANT_BITS = 41
EXT_BITS = 42
WORD_BITS = 48
Y_BITS = 48
R_BITS = 6
OP_BITS = 4
SHIFT_BITS = 6
SHIFT_MASK = (1 << SHIFT_BITS) - 1
TOP_BITS = 2

MAX_EXPONENT = (1 << EXP_BITS) - 1
MANT_MASK = (1 << MANT_BITS) - 1
EXT_SIGNED_LIMIT = 1 << (EXT_BITS - 1)
BIAS = 64
MAX_SHIFT = 40
SIGN_BIT = 1 << 41
HIGH_BIT = 1 << 47

OP_CODES = {
    "reset": 0,
    "add": 1,
    "sub": 2,
    "revsub": 3,
    "multiply": 4,
    "divide": 5,
    "add_exponent": 6,
    "change_sign": 7,
    "compare": 8,
}
CODE_OPS = {code: name for name, code in OP_CODES.items()}
OP_NAMES = tuple(OP_CODES)

FAMILIES = ("directed", "boundary", "random")
MODE_VALUES = (0, R_NORM_DISABLE, R_ROUND_DISABLE, R_OVF_DISABLE,
               R_NORM_DISABLE | R_ROUND_DISABLE,
               R_ROUND_DISABLE | R_OVF_DISABLE,
               R_NORM_DISABLE | R_ROUND_DISABLE | R_OVF_DISABLE,
               R_ADD, R_MULT, R_LOG, R_ADD | R_OVF_DISABLE)

SCALAR_OUTPUTS = (
    "is_reset", "unsupported_op",
    "exp_a_gt_b", "exp_b_gt_a", "exp_equal",
    "mant_a_gt_b", "mant_b_gt_a", "mant_equal",
    "order_a_first", "order_b_first", "order_equal",
    "exp_diff_zero", "exp_diff_le_40", "exp_diff_gt_40",
    "exp_diff_le_80", "exp_diff_gt_80",
    "exp_a_at_bias", "exp_b_at_bias",
    "shift_zero", "shift_ge_40", "shift_saturate", "align_round",
    "norm_disabled", "round_disabled", "ovf_disabled",
    "norm_needed", "norm_zero",
    "a_negative", "a_denormal", "a_zero",
    "b_negative", "b_denormal", "b_zero",
    "mid_negative", "mid_denormal", "mid_zero",
    "result_negative", "result_denormal", "result_zero",
    "result_word_zero", "result_round", "result_overflow",
    "overflow_enabled", "branch_zero", "branch_one",
)
BUS_OUTPUTS = (
    ("mant_diff", EXT_BITS),
    ("lower_mantissa", EXT_BITS),
    ("exp_diff_out", EXP_BITS),
    ("shift_count_gate", SHIFT_BITS),
    ("result_word", WORD_BITS),
)
COMPARE_FIELDS = SCALAR_OUTPUTS + tuple(name for name, _ in BUS_OUTPUTS)

ASSUMPTIONS = (
    "The graph is a combinational observe/decision network, not a second "
    "floating executor; FloatingAlu keeps the result word, low register and "
    "all arithmetic state.",
    "The three existing aligner circuits are not instantiated again: private "
    "FloatingAligner calls supply exponent order/difference, operand flags "
    "and clamped alignment counts as observed input facts.",
    "Mantissas are signed two's-complement 41-bit fields with an explicit "
    "42nd extension bit; exponents are unsigned 7-bit fields and the multiply "
    "/divide bias is the explicit value 64.",
    "Branch zero/one follows the canonical mode priority additive, then "
    "multiplicative, then logical; an unrecognised mode leaves both branches "
    "clear.",
    "Normalization decisions use the supplied intermediate mantissa top two "
    "bits, mode bits and the observed low register; no intermediate ALU "
    "state is reconstructed or stored by the graph.",
    "Alignment facts are requested with a six-bit shift input: exponent gaps "
    "above 63 are observed as 63, which the canonical aligner saturates to "
    "the same count 40 and too_large flag as every gap above 40.",
    "Overflow/underflow decisions are observations of canonical result flags "
    "and alignment regions, not electrical or microsequence claims.",
    "Every comparison builds its own private FloatingAlu and FloatingAligner; "
    "a caller-owned instance is never mutated by a comparison.",
    "KR1554LA3 is a functional four-section NAND allocation from the real "
    "Circuit; no propagation delay, fan-out or package wiring is asserted.",
)

UNMODELLED = (
    "guest instruction execution and register-file commit",
    "physical register transfer timing and microsequence control",
    "clocking, reset distribution and electrical behaviour",
    "unused NAND section tie-offs, fan-out, power and package wiring",
    "the three existing aligner circuits and their gate-level internals",
    "rounding modes beyond the six supplied canonical r bits",
)


class UnsupportedFloatingCase(RuntimeError):
    """Explicit refusal of an input, vector or operation outside the model."""


# ------------------------------------------------------------------- helpers
def _or_reduce(c, wires):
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


def _and_reduce(c, wires):
    current = list(wires)
    if not current:
        return c.one
    while len(current) > 1:
        following = [and2(c, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _decode(c, code, wires):
    terms = [wire if (code >> index) & 1 else not1(c, wire)
             for index, wire in enumerate(wires)]
    return _and_reduce(c, terms)


def _ge_constant(c, wires, value):
    """Carry of wires + (2^n - 1 - value) + 1, i.e. wires >= value."""
    complement = tuple(c.one if not (value >> i) & 1 else c.zero
                       for i in range(len(wires)))
    _, carry = adder(c, wires, complement, c.one)
    return carry


def _difference(c, left, right):
    """left - right modulo 2^n plus the unsigned borrow-free carry."""
    return adder(c, left, tuple(not1(c, bit) for bit in right), c.one)


def _require_int(value, low, high, name):
    if type(value) is not int or not low <= value <= high:
        raise UnsupportedFloatingCase(
            f"{name} must be an integer in {low}..{high}: {value!r}")
    return value


def _require_bit(value, name):
    if type(value) not in (int, bool) or value not in (0, 1):
        raise UnsupportedFloatingCase(f"{name} must be a single bit")
    return int(value)


def build_circuit():
    """Build a fresh acyclic NAND decision graph; gates only read older wires."""
    c = Circuit("besm6-floating-arithmetic")
    op = c.input_bus("op", OP_BITS)
    mode = c.input_bus("r", R_BITS)
    exp_a = c.input_bus("exp_a", EXP_BITS)
    exp_b = c.input_bus("exp_b", EXP_BITS)
    mant_a = c.input_bus("mant_a", EXT_BITS)
    mant_b = c.input_bus("mant_b", EXT_BITS)

    # Facts supplied by a private FloatingAligner; no aligner circuit is
    # duplicated here.
    a_gt_in = c.input("a_gt_b")
    b_gt_in = c.input("b_gt_a")
    exp_eq_in = c.input("exp_eq")
    diff_bus = c.input_bus("exp_diff", EXP_BITS)
    shift_bus = c.input_bus("shift_count", SHIFT_BITS)
    too_large_in = c.input("too_large")

    a_neg_in = c.input("a_negative")
    a_den_in = c.input("a_denormal")
    a_zero_in = c.input("a_zero")
    b_neg_in = c.input("b_negative")
    b_den_in = c.input("b_denormal")
    b_zero_in = c.input("b_zero")
    mid_neg_in = c.input("mid_negative")
    mid_den_in = c.input("mid_denormal")
    mid_zero_in = c.input("mid_zero")
    mid_top = c.input_bus("mid_top", TOP_BITS)
    mid_all_ones = c.input("mid_all_ones")

    result_a = c.input_bus("result_a", WORD_BITS)
    result_y = c.input_bus("result_y", Y_BITS)
    result_round_in = c.input("result_round")
    result_overflow_in = c.input("result_overflow")

    operations = {name: _decode(c, code, op) for name, code in OP_CODES.items()}
    op_valid = _or_reduce(c, tuple(operations.values()))
    is_reset = operations["reset"]
    unsupported_op = not1(c, op_valid)
    active = not1(c, is_reset)

    # Signed 42-bit mantissa comparison is new logic: neither the 7-bit
    # exponent comparator nor the barrel shifter is rebuilt.
    mant_diff, _mant_carry = _difference(c, mant_a, mant_b)
    sign_a, sign_b = mant_a[EXT_BITS - 1], mant_b[EXT_BITS - 1]
    mixed_sign_lt = and2(c, sign_a, not1(c, sign_b))
    same_sign = not1(c, xor2(c, sign_a, sign_b))
    mant_lt = or2(c, mixed_sign_lt, and2(c, same_sign, mant_diff[-1]))
    mant_eq = not1(c, _or_reduce(c, mant_diff))
    mant_gt = and2(c, not1(c, mant_lt), not1(c, mant_eq))

    exp_a_gt_b = and2(c, active, a_gt_in)
    exp_b_gt_a = and2(c, active, b_gt_in)
    exp_equal = and2(c, active, exp_eq_in)
    mant_a_gt_b = and2(c, active, mant_gt)
    mant_b_gt_a = and2(c, active, mant_lt)
    mant_equal = and2(c, active, mant_eq)
    order_a_first = and2(c, active, or2(c, a_gt_in,
                                        and2(c, exp_eq_in, mant_gt)))
    order_b_first = and2(c, active, or2(c, b_gt_in,
                                        and2(c, exp_eq_in, mant_lt)))
    order_equal = and2(c, active, and2(c, exp_eq_in, mant_eq))

    # Alignment regions of the canonical add algorithm: 0, 1..40, 41..80,
    # 81..127.  The comparisons are real ripple adders over observed bits.
    diff_ge_41 = _ge_constant(c, diff_bus, 41)
    diff_ge_81 = _ge_constant(c, diff_bus, 81)
    diff_zero = not1(c, _or_reduce(c, diff_bus))
    exp_diff_zero = and2(c, active, diff_zero)
    exp_diff_le_40 = and2(c, active, not1(c, diff_ge_41))
    exp_diff_gt_40 = and2(c, active, diff_ge_41)
    exp_diff_le_80 = and2(c, active, not1(c, diff_ge_81))
    exp_diff_gt_80 = and2(c, active, diff_ge_81)
    exp_a_at_bias = and2(c, active, _decode(c, BIAS, exp_a))
    exp_b_at_bias = and2(c, active, _decode(c, BIAS, exp_b))

    # Select the lower-exponent mantissa, then detect the bits that would be
    # shifted out.  This is a round decision, not a shifter: no shifted data
    # bus is produced.
    lower = tuple(mux2(c, order_b_first, mant_b[i], mant_a[i])
                  for i in range(EXT_BITS))
    lower_nonzero = _or_reduce(c, lower)
    prefix = [lower[0]]
    for bit in lower[1:MAX_SHIFT]:
        prefix.append(or2(c, prefix[-1], bit))
    round_terms = [and2(c, _decode(c, count, shift_bus),
                       prefix[count - 1])
                   for count in range(1, MAX_SHIFT + 1)]
    round_terms.append(and2(c, too_large_in, lower_nonzero))
    align_round = and2(c, active, _or_reduce(c, round_terms))
    shift_zero = and2(c, active, not1(c, _or_reduce(c, shift_bus)))
    shift_ge_40 = and2(c, active, _ge_constant(c, shift_bus, MAX_SHIFT))
    shift_saturate = and2(c, active, too_large_in)

    # Normalization decision from an explicitly supplied intermediate
    # mantissa observation and the supplied low register bits.
    norm_disabled = and2(c, active, mode[0])
    round_disabled = and2(c, active, mode[1])
    ovf_disabled = and2(c, active, mode[5])
    top_hi, top_lo = mid_top[1], mid_top[0]
    class_zero = and2(c, not1(c, top_hi), not1(c, top_lo))
    class_ones = and2(c, top_hi, top_lo)
    norm_needed = and2(c, active, and2(c, not1(c, mode[0]),
                                       or2(c, class_zero, class_ones)))
    y_low_ones = _and_reduce(c, result_y[:40])
    zero_from_mantissa = and2(c, class_zero, mid_zero_in)
    zero_from_low = and2(c, class_ones,
                         and2(c, mid_all_ones, y_low_ones))
    norm_zero = and2(c, norm_needed,
                     or2(c, zero_from_mantissa, zero_from_low))

    # Flag observations are gated, not recomputed.
    a_negative = and2(c, active, a_neg_in)
    a_denormal = and2(c, active, a_den_in)
    a_zero = and2(c, active, a_zero_in)
    b_negative = and2(c, active, b_neg_in)
    b_denormal = and2(c, active, b_den_in)
    b_zero = and2(c, active, b_zero_in)
    mid_negative = and2(c, active, mid_neg_in)
    mid_denormal = and2(c, active, mid_den_in)
    mid_zero = and2(c, active, mid_zero_in)
    r_neg_in = c.input("result_negative")
    r_den_in = c.input("result_denormal")
    r_zero_in = c.input("result_zero")
    result_negative = and2(c, active, r_neg_in)
    result_denormal = and2(c, active, r_den_in)
    result_zero = and2(c, active, r_zero_in)

    word_zero_wire = not1(c, _or_reduce(c, result_a))
    word_nonzero = not1(c, word_zero_wire)
    result_word_zero = and2(c, active, word_zero_wire)
    result_round = and2(c, active, result_round_in)
    result_overflow = and2(c, active, result_overflow_in)
    overflow_enabled = and2(c, active, not1(c, mode[5]))

    # Canonical mode priority: additive, multiplicative, logical.
    add_on = mode[4]
    mult_on = and2(c, not1(c, add_on), mode[3])
    log_on = and2(c, not1(c, add_on), and2(c, not1(c, mode[3]), mode[2]))
    any_mode = or2(c, add_on, or2(c, mult_on, log_on))
    # Canonical BIT41 is bit index 40 (the mantissa sign bit).
    bz_add, bo_add = not1(c, result_a[40]), result_a[40]
    bz_mult, bo_mult = result_a[47], not1(c, result_a[47])
    bz_log, bo_log = word_zero_wire, word_nonzero
    bz = mux2(c, mult_on, bz_add, bz_mult)
    bz = mux2(c, log_on, bz, bz_log)
    bo = mux2(c, mult_on, bo_add, bo_mult)
    bo = mux2(c, log_on, bo, bo_log)
    branch_zero = and2(c, active, and2(c, any_mode, bz))
    branch_one = and2(c, active, and2(c, any_mode, bo))

    c.output("is_reset", is_reset)
    c.output("unsupported_op", unsupported_op)
    c.output("exp_a_gt_b", exp_a_gt_b)
    c.output("exp_b_gt_a", exp_b_gt_a)
    c.output("exp_equal", exp_equal)
    c.output("mant_a_gt_b", mant_a_gt_b)
    c.output("mant_b_gt_a", mant_b_gt_a)
    c.output("mant_equal", mant_equal)
    c.output("order_a_first", order_a_first)
    c.output("order_b_first", order_b_first)
    c.output("order_equal", order_equal)
    c.output("exp_diff_zero", exp_diff_zero)
    c.output("exp_diff_le_40", exp_diff_le_40)
    c.output("exp_diff_gt_40", exp_diff_gt_40)
    c.output("exp_diff_le_80", exp_diff_le_80)
    c.output("exp_diff_gt_80", exp_diff_gt_80)
    c.output("exp_a_at_bias", exp_a_at_bias)
    c.output("exp_b_at_bias", exp_b_at_bias)
    c.output("shift_zero", shift_zero)
    c.output("shift_ge_40", shift_ge_40)
    c.output("shift_saturate", shift_saturate)
    c.output("align_round", align_round)
    c.output("norm_disabled", norm_disabled)
    c.output("round_disabled", round_disabled)
    c.output("ovf_disabled", ovf_disabled)
    c.output("norm_needed", norm_needed)
    c.output("norm_zero", norm_zero)
    c.output("a_negative", a_negative)
    c.output("a_denormal", a_denormal)
    c.output("a_zero", a_zero)
    c.output("b_negative", b_negative)
    c.output("b_denormal", b_denormal)
    c.output("b_zero", b_zero)
    c.output("mid_negative", mid_negative)
    c.output("mid_denormal", mid_denormal)
    c.output("mid_zero", mid_zero)
    c.output("result_negative", result_negative)
    c.output("result_denormal", result_denormal)
    c.output("result_zero", result_zero)
    c.output("result_word_zero", result_word_zero)
    c.output("result_round", result_round)
    c.output("result_overflow", result_overflow)
    c.output("overflow_enabled", overflow_enabled)
    c.output("branch_zero", branch_zero)
    c.output("branch_one", branch_one)
    c.output_bus("mant_diff", tuple(and2(c, active, bit) for bit in mant_diff))
    c.output_bus("lower_mantissa",
                 tuple(and2(c, active, bit) for bit in lower))
    c.output_bus("exp_diff_out", tuple(and2(c, active, bit) for bit in diff_bus))
    c.output_bus("shift_count_gate",
                 tuple(and2(c, active, bit) for bit in shift_bus))
    c.output_bus("result_word", tuple(and2(c, active, bit) for bit in result_a))
    return c


def resources(circuit=None):
    """Measure a real Circuit; expose aliases used by the registry and BOM."""
    c = build_circuit() if circuit is None else circuit
    if not isinstance(c, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    measured = c.resources()
    return {
        "nand_gates": measured["nand_gates"],
        "quad_nand_packages": measured["quad_nand_packages"],
        "packages": measured["quad_nand_packages"],
        "depth": measured["max_logic_depth"],
        "max_logic_depth": measured["max_logic_depth"],
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "part": PART,
        "unused_nand_sections": measured["unused_nand_sections"],
        "max_internal_input_loads": measured["max_internal_input_loads"],
        "scope": ("functional four-NAND package allocation from the explicit "
                  "Circuit; not an electrically qualified BOM"),
    }


# -------------------------------------------------------------------- cases
@dataclass(frozen=True)
class Vector:
    """One explicit floating observation with caller-supplied facts."""

    acc: int
    val: int
    mid_m: int
    r: int = 0
    prev_y: int = 0
    negate_a: bool = False
    negate_val: bool = False

    def __post_init__(self):
        _require_int(self.acc, 0, MASK48, "acc")
        _require_int(self.val, 0, MASK48, "val")
        _require_int(self.prev_y, 0, MASK48, "prev_y")
        _require_int(self.r, 0, (1 << R_BITS) - 1, "r")
        if type(self.mid_m) is not int or not -EXT_SIGNED_LIMIT <= self.mid_m < EXT_SIGNED_LIMIT:
            raise UnsupportedFloatingCase("mid_m must be a signed 42-bit integer")
        for name in ("negate_a", "negate_val"):
            if type(getattr(self, name)) is not bool:
                raise UnsupportedFloatingCase(f"{name} must be bool")


@dataclass(frozen=True)
class Case:
    """A named operation with one or more private-canonical vectors."""

    name: str
    op: str
    vectors: tuple
    family: str = "directed"

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("case name must be a non-empty string")
        if self.op not in OP_CODES:
            raise UnsupportedFloatingCase(f"unsupported floating operation: {self.op!r}")
        if not isinstance(self.vectors, tuple) or not self.vectors \
                or any(not isinstance(vector, Vector) for vector in self.vectors):
            raise ValueError("vectors must be a non-empty tuple of Vector objects")
        if self.family not in FAMILIES:
            raise ValueError(f"unsupported case family: {self.family!r}")


def _word(exponent, mantissa41):
    """Pack a canonical 48-bit word from a 7-bit exponent and 41-bit mantissa."""
    return (((exponent & MAX_EXPONENT) << MANT_BITS) | (mantissa41 & BITS41))


# ------------------------------------------------------------------ harness
class FloatingArithmeticNetlist:
    """Compare the explicit NAND decisions with private canonical instances."""

    def __init__(self, *, seed=0x464C4F41, random_vectors=24):
        if type(seed) is not int or seed < 0:
            raise ValueError("seed must be a non-negative integer")
        if type(random_vectors) is not int or not 0 <= random_vectors <= 256:
            raise ValueError("random_vectors must be an integer in 0..256")
        self.circuit = build_circuit()
        self.seed = seed
        self.random_vectors = random_vectors
        self.reset()

    def reset(self):
        """Clear observations only; the built Circuit is kept unchanged."""
        self.cases = 0
        self.vectors = 0
        self.compared = 0
        self.mismatches = []
        self._families = {name: 0 for name in FAMILIES}
        self._operations = {name: 0 for name in OP_NAMES}
        self._outcomes = {"applied": 0, "refused": 0}
        return self

    def resources(self):
        return resources(self.circuit)

    @staticmethod
    def apply(alu, vector, op):
        """Apply one canonical operation to a private FloatingAlu."""
        if not isinstance(alu, FloatingAlu):
            raise TypeError("alu must be a private FloatingAlu instance")
        if not isinstance(vector, Vector):
            raise TypeError("vector must be a Vector")
        if op == "add":
            return alu.add(vector.acc, vector.val, vector.negate_a,
                           vector.negate_val, vector.r, vector.prev_y)
        if op == "sub":
            return alu.sub(vector.acc, vector.val, vector.r, vector.prev_y)
        if op == "revsub":
            return alu.revsub(vector.acc, vector.val, vector.r, vector.prev_y)
        if op == "multiply":
            return alu.multiply(vector.acc, vector.val, vector.r, vector.prev_y)
        if op == "divide":
            return alu.divide(vector.acc, vector.val, vector.r, vector.prev_y)
        if op == "add_exponent":
            return alu.add_exponent(vector.acc, vector.val, vector.r,
                                    vector.prev_y)
        if op == "change_sign":
            return alu.change_sign(vector.acc, vector.negate_a, vector.r,
                                   vector.prev_y)
        if op in ("compare", "reset"):
            # Pure observation: the canonical zero path, never a new executor.
            return alu.add(0, 0, r=0, prev_y=vector.prev_y)
        raise UnsupportedFloatingCase(f"unsupported floating operation: {op!r}")

    @staticmethod
    def facts_for(vector, op, result, aligner):
        """Read observed facts through a private FloatingAligner."""
        if not isinstance(aligner, FloatingAligner):
            raise TypeError("aligner must be a private FloatingAligner instance")
        me_a, me_b = ME(vector.acc), ME(vector.val)
        flags_a = aligner.flags(me_a.mantissa)
        flags_b = aligner.flags(me_b.mantissa)
        comparison = aligner.compare((me_a.exponent, me_b.exponent))
        if comparison.a_gt_b:
            lower = me_b
        elif comparison.b_gt_a:
            lower = me_a
        else:
            lower = me_b
        # The aligner's shift input is six bits wide.  Gaps above 63 share
        # the same saturated behaviour, so the observation uses 63 rather
        # than silently dropping the vector.
        alignment = aligner.align(lower.mantissa & MANT_MASK,
                                  min(comparison.diff, SHIFT_MASK))
        flags_mid = aligner.flags(vector.mid_m)
        flags_result = aligner.flags(ME(result.a).mantissa)
        return {
            "exp_a": me_a.exponent,
            "exp_b": me_b.exponent,
            "mant_a": me_a.mantissa,
            "mant_b": me_b.mantissa,
            "a_gt_b": comparison.a_gt_b,
            "b_gt_a": comparison.b_gt_a,
            "exp_eq": comparison.eq,
            "exp_diff": comparison.diff,
            "shift_count": alignment.shift_count6,
            "too_large": alignment.too_large,
            "a_negative": flags_a.negative,
            "a_denormal": flags_a.denormal,
            "a_zero": flags_a.zero,
            "b_negative": flags_b.negative,
            "b_denormal": flags_b.denormal,
            "b_zero": flags_b.zero,
            "mid_negative": flags_mid.negative,
            "mid_denormal": flags_mid.denormal,
            "mid_zero": flags_mid.zero,
            "mid_top": (vector.mid_m >> 39) & 3,
            "mid_all_ones": int((vector.mid_m & BITS40) == BITS40),
            "result_negative": flags_result.negative,
            "result_denormal": flags_result.denormal,
            "result_zero": flags_result.zero,
            "result_a": result.a,
            "result_y": result.y,
            "result_round": int(result.round_on_output),
            "result_overflow": int(result.overflow),
        }

    @staticmethod
    def make_inputs(vector, op, facts):
        """Complete strictly binary input map for Circuit.evaluate()."""
        if not isinstance(vector, Vector):
            raise TypeError("vector must be a Vector")
        if op not in OP_CODES:
            raise UnsupportedFloatingCase(f"unsupported floating operation: {op!r}")
        values = {}
        values.update(bus_inputs("op", OP_BITS, OP_CODES[op]))
        values.update(bus_inputs("r", R_BITS, vector.r))
        values.update(bus_inputs("exp_a", EXP_BITS, facts["exp_a"]))
        values.update(bus_inputs("exp_b", EXP_BITS, facts["exp_b"]))
        values.update(bus_inputs("mant_a", EXT_BITS,
                                 facts["mant_a"] & EXT_MASK))
        values.update(bus_inputs("mant_b", EXT_BITS,
                                 facts["mant_b"] & EXT_MASK))
        for name in ("a_gt_b", "b_gt_a", "exp_eq", "too_large",
                     "a_negative", "a_denormal", "a_zero",
                     "b_negative", "b_denormal", "b_zero",
                     "mid_negative", "mid_denormal", "mid_zero",
                     "mid_all_ones", "result_round", "result_overflow",
                     "result_negative", "result_denormal", "result_zero"):
            values[name] = _require_bit(facts[name], name)
        values.update(bus_inputs("exp_diff", EXP_BITS, facts["exp_diff"]))
        values.update(bus_inputs("shift_count", SHIFT_BITS,
                                 facts["shift_count"]))
        values.update(bus_inputs("mid_top", TOP_BITS, facts["mid_top"]))
        values.update(bus_inputs("result_a", WORD_BITS, facts["result_a"]))
        values.update(bus_inputs("result_y", Y_BITS, facts["result_y"]))
        return values


    # ---------------------------------------------------------------- probe
    @staticmethod
    def _bit(outputs, name):
        level = outputs[name]
        if level not in (Logic.ZERO, Logic.ONE):
            raise ValueError(f"Output {name!r} is not deterministic: {level!r}")
        return int(level is Logic.ONE)

    def probe(self, inputs, circuit=None):
        """Evaluate once; refuse X/Z in every returned field."""
        circuit = self.circuit if circuit is None else circuit
        if not isinstance(circuit, Circuit):
            raise TypeError("circuit must be a netlist.Circuit")
        outputs = circuit.evaluate(inputs)
        result = {name: self._bit(outputs, name) for name in SCALAR_OUTPUTS}
        for name, width in BUS_OUTPUTS:
            result[name] = bus_value(outputs, name, width)
        return result

    @staticmethod
    def expected(vector, op, facts, result, alu):
        """Oracle derived from canonical results and supplied observations."""
        reset = op == "reset"

        def gate(value):
            return 0 if reset else int(value)

        exp_a, exp_b = facts["exp_a"], facts["exp_b"]
        mant_a, mant_b = facts["mant_a"], facts["mant_b"]
        order_a = int((exp_a, mant_a) > (exp_b, mant_b))
        order_b = int((exp_a, mant_a) < (exp_b, mant_b))
        order_equal = int((exp_a, mant_a) == (exp_b, mant_b))
        lower = mant_b if order_a else mant_a
        diff = facts["exp_diff"]
        shift = facts["shift_count"]
        lower_bits = lower & EXT_MASK
        if facts["too_large"]:
            round_from_shift = int(lower_bits != 0)
        elif shift == 0:
            round_from_shift = 0
        else:
            round_from_shift = int((lower_bits & BITS40
                                    & ((1 << shift) - 1)) != 0)

        mid_top = (vector.mid_m >> 39) & 3
        mode_needed = (vector.r & R_NORM_DISABLE) == 0
        norm_needed = bool(mode_needed and mid_top in (0, 3))
        norm_to_zero = bool(
            norm_needed
            and ((mid_top == 0 and facts["mid_zero"] == 1)
                 or (mid_top == 3 and facts["mid_all_ones"] == 1
                     and (result.y & BITS40) == BITS40)))

        return {
            "is_reset": int(reset),
            "unsupported_op": 0,
            "exp_a_gt_b": gate(facts["a_gt_b"]),
            "exp_b_gt_a": gate(facts["b_gt_a"]),
            "exp_equal": gate(facts["exp_eq"]),
            "mant_a_gt_b": gate(int(mant_a > mant_b)),
            "mant_b_gt_a": gate(int(mant_a < mant_b)),
            "mant_equal": gate(int(mant_a == mant_b)),
            "order_a_first": gate(order_a),
            "order_b_first": gate(order_b),
            "order_equal": gate(order_equal),
            "exp_diff_zero": gate(int(diff == 0)),
            "exp_diff_le_40": gate(int(diff <= 40)),
            "exp_diff_gt_40": gate(int(diff > 40)),
            "exp_diff_le_80": gate(int(diff <= 80)),
            "exp_diff_gt_80": gate(int(diff > 80)),
            "exp_a_at_bias": gate(int(exp_a == BIAS)),
            "exp_b_at_bias": gate(int(exp_b == BIAS)),
            "shift_zero": gate(int(shift == 0)),
            "shift_ge_40": gate(int(shift >= MAX_SHIFT)),
            "shift_saturate": gate(facts["too_large"]),
            "align_round": gate(round_from_shift),
            "norm_disabled": gate(int(bool(vector.r & R_NORM_DISABLE))),
            "round_disabled": gate(int(bool(vector.r & R_ROUND_DISABLE))),
            "ovf_disabled": gate(int(bool(vector.r & R_OVF_DISABLE))),
            "norm_needed": gate(int(norm_needed)),
            "norm_zero": gate(int(norm_to_zero)),
            "a_negative": gate(facts["a_negative"]),
            "a_denormal": gate(facts["a_denormal"]),
            "a_zero": gate(facts["a_zero"]),
            "b_negative": gate(facts["b_negative"]),
            "b_denormal": gate(facts["b_denormal"]),
            "b_zero": gate(facts["b_zero"]),
            "mid_negative": gate(facts["mid_negative"]),
            "mid_denormal": gate(facts["mid_denormal"]),
            "mid_zero": gate(facts["mid_zero"]),
            "result_negative": gate(facts["result_negative"]),
            "result_denormal": gate(facts["result_denormal"]),
            "result_zero": gate(facts["result_zero"]),
            "result_word_zero": gate(int(result.a == 0)),
            "result_round": gate(facts["result_round"]),
            "result_overflow": gate(facts["result_overflow"]),
            "overflow_enabled": gate(int((vector.r & R_OVF_DISABLE) == 0)),
            "branch_zero": gate(int(alu.branch_zero(vector.r, result.a))),
            "branch_one": gate(int(alu.branch_one(vector.r, result.a))),
            "mant_diff": gate((mant_a - mant_b) & EXT_MASK),
            "lower_mantissa": gate(lower_bits),
            "exp_diff_out": gate(diff),
            "shift_count_gate": gate(shift),
            "result_word": gate(result.a),
        }

    # ---------------------------------------------------------- comparison
    def _compare(self, case, index, vector, field, expected, observed):
        self.compared += 1
        if expected != observed:
            self.mismatches.append({
                "case": case.name, "family": case.family, "op": case.op,
                "vector": index, "acc": vector.acc, "val": vector.val,
                "field": field, "expected": expected, "observed": observed,
            })

    def compare_vector(self, case, index, vector):
        if not isinstance(vector, Vector):
            raise TypeError("vector must be a Vector")
        alu, aligner = FloatingAlu(), FloatingAligner()
        try:
            result = self.apply(alu, vector, case.op)
            facts = self.facts_for(vector, case.op, result, aligner)
            inputs = self.make_inputs(vector, case.op, facts)
            observed = self.probe(inputs)
            expected = self.expected(vector, case.op, facts, result, alu)
        except (UnsupportedFloatingCase, ValueError, TypeError) as error:
            self._outcomes["refused"] += 1
            self.mismatches.append({
                "case": case.name, "family": case.family, "op": case.op,
                "vector": index, "field": "canonical_action",
                "expected": "applied", "observed": f"refused: {error}",
            })
            return None
        for field in COMPARE_FIELDS:
            self._compare(case, index, vector, field,
                          expected[field], observed[field])
        self._outcomes["applied"] += 1
        self.vectors += 1
        return observed

    def compare_case(self, case):
        if not isinstance(case, Case):
            raise TypeError("case must be a Case")
        for index, vector in enumerate(case.vectors):
            self.compare_vector(case, index, vector)
        return case

    def run(self, cases=None):
        selected = list(self.build_cases() if cases is None else cases)
        if any(not isinstance(case, Case) for case in selected):
            raise TypeError("all cases must be Case objects")
        self.reset()
        for case in selected:
            self.compare_case(case)
            self.cases += 1
            self._families[case.family] += 1
            self._operations[case.op] += 1
        return self.report()


    # --------------------------------------------------------- case builders
    def build_directed_cases(self):
        V, w = Vector, _word
        bit39, bit40 = 1 << 39, 1 << 40
        cases = []

        def add(name, op, vectors, family="directed"):
            cases.append(Case(name=name, op=op, vectors=tuple(vectors),
                              family=family))

        add("reset:zero", "reset", (
            V(0, 0, 0, r=0, prev_y=0xA5A5A5A5A5A5),))
        add("reset:with_operands", "reset", (
            V(w(10, 1), w(3, 2), -(1 << 41),
              r=R_ADD | R_OVF_DISABLE, prev_y=MASK48),))
        add("compare:equal_exponents", "compare", (
            V(w(64, 1), w(64, 2), 1, r=R_ADD),))
        add("compare:exponent_order", "compare", (
            V(w(64, 1), w(63, 1), 0, r=0),))
        add("compare:negative_mantissas", "compare", (
            V(w(64, BITS41), w(64, 1), -1, r=R_LOG),))
        add("add:bias_equal", "add", (
            V(w(64, 1), w(64, 1), 1, r=0),))
        for distance in (1, 40, 41, 80, 81):
            add(f"add:bias_diff_{distance}", "add", (
                V(w(64, 1), w(64 - distance, 1), bit39, r=0),))
        add("sub:signs", "sub", (
            V(w(64, bit39), w(64, bit39), -1, r=0),))
        add("revsub:signs", "revsub", (
            V(w(64, 1), w(64, bit40 | 1), bit40, r=R_ROUND_DISABLE),))
        add("multiply:bias", "multiply", (
            V(w(64, 1), w(64, 1), 0, r=0),))
        add("multiply:mixed_bias", "multiply", (
            V(w(70, 1), w(58, 1), 1, r=R_ROUND_DISABLE),))
        add("divide:normal", "divide", (
            V(w(64, bit39), w(64, bit39), 1, r=0),))
        add("divide:zero_divisor", "divide", (
            V(w(64, bit39), 0, 0, r=0),))
        add("add_exponent:overflow", "add_exponent", (
            V(w(100, 1), 100, 0, r=0),))
        add("add_exponent:overflow_disabled", "add_exponent", (
            V(w(100, 1), 100, 0, r=R_OVF_DISABLE),))
        add("add:underflow", "add", (
            V(w(0, 1), 0, 3, r=0),))
        add("change_sign:denormal", "change_sign", (
            V(w(64, bit40 | 1), 0, bit40, r=0, negate_a=True),))
        add("norm:zero_from_mantissa", "add", (
            V(w(64, 0), 0, 0, r=0),))
        add("norm:zero_from_low", "add", (
            V(w(64, 0), 0, -1, r=0),))
        add("norm:disabled", "add", (
            V(w(64, 0), 0, -1, r=R_NORM_DISABLE),))
        add("flags:denormal_operand", "compare", (
            V(w(64, bit40), w(64, 1), bit40, r=R_LOG),))
        return cases

    def build_boundary_cases(self):
        cases = []
        exponents = (0, 1, 63, BIAS, 65, 126, MAX_EXPONENT)
        mantissas = (0, 1, 1 << 39, (1 << 40) | 1, BITS41)
        modes = (0, R_NORM_DISABLE, R_OVF_DISABLE)
        for op in ("add", "compare"):
            for exponent in exponents:
                for mantissa in mantissas:
                    for r in modes:
                        vector = Vector(
                            _word(exponent, mantissa), _word(BIAS, 1),
                            mantissa, r=r)
                        name = (f"boundary:{op}:{exponent}:{mantissa:x}"
                                f":{r:x}")
                        cases.append(Case(
                            name=name, op=op, vectors=(vector,),
                            family="boundary"))
        return cases

    def build_random_cases(self, count=None, seed=None):
        count = self.random_vectors if count is None else count
        if type(count) is not int or not 0 <= count <= 256:
            raise ValueError("count must be an integer in 0..256")
        rng = random.Random(self.seed if seed is None else seed)
        cases = []
        for number in range(count):
            vector = Vector(
                acc=rng.getrandbits(WORD_BITS),
                val=rng.getrandbits(WORD_BITS),
                mid_m=rng.randrange(-EXT_SIGNED_LIMIT, EXT_SIGNED_LIMIT),
                r=rng.choice(MODE_VALUES),
                prev_y=rng.getrandbits(Y_BITS),
                negate_a=bool(rng.getrandbits(1)),
                negate_val=bool(rng.getrandbits(1)))
            cases.append(Case(
                name=f"random:{number:03d}", op=rng.choice(OP_NAMES),
                vectors=(vector,), family="random"))
        return cases

    def build_cases(self):
        return (self.build_directed_cases() + self.build_boundary_cases()
                + self.build_random_cases())

    # --------------------------------------------------------------- report
    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self.compared,
            "mismatches": list(self.mismatches),
            "mismatch_count": len(self.mismatches),
            "cases": self.cases,
            "vectors": self.vectors,
            "coverage": dict(self._families),
            "operations": dict(self._operations),
            "outcomes": dict(self._outcomes),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "state_owner": "chips.floating.FloatingAlu",
            "aligner_owner": "chips.floating_block.FloatingAligner",
            "scope": ("observe/reference NAND decision graph; the canonical "
                      "FloatingAlu remains the only floating executor"),
        }

    def export_netlist(self, path):
        """Create-only export of the raw Circuit; existing files are refused."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(self.circuit.export(), indent=2) + "\n")
        return path


__all__ = [
    "ASSUMPTIONS", "BIAS", "BLOCK", "BUS_OUTPUTS", "CODE_OPS",
    "COMPARE_FIELDS", "EXT_BITS", "EXP_BITS", "FAMILIES", "OP_BITS",
    "OP_CODES", "OP_NAMES", "PART", "R_BITS", "SCALAR_OUTPUTS", "SCHEMA",
    "SECTIONS_PER_PACKAGE", "SHIFT_BITS", "TIMING_STATUS", "UNMODELLED",
    "WORD_BITS", "Case", "FloatingArithmeticNetlist",
    "UnsupportedFloatingCase", "Vector", "build_circuit", "resources",
]
