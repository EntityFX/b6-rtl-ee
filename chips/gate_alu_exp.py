"""Explicit NAND networks for the BESM-6 exponent/shift opcodes.

Scope: the five arithmetic opcodes that only touch the exponent field or the
whole-word shift amount, built as zero-delay NAND networks:

* ``e+x`` / ``e-x`` add or subtract the operand word exponent
  (``mem[41:48]``) from the accumulator exponent (``A[41:48]``);
* ``e+n`` / ``e-n`` add or subtract the effective-address low seven bits
  (``eff[0:7]``);
* ``asx`` shifts the 48-bit ``(A, Y)`` pair by ``mem[41:48] - 64`` using the
  same 96-bit barrel-shifter structure as ``gate_shift.build_asn_shift``.

The reference behaviour is ``floating.alu_add_exponent`` /
``floating.alu_shift`` as driven by ``harness.besm6_core`` (``r = 0``:
normalization on, rounding on, overflow saturation on).  Those Python
functions are used only as an external test oracle; they are never imported
or called by the gate graph.

What the graph does, in gate logic only:

* exponent operand selection and a 16-bit two's-complement add/subtract.  The
  low 16 bits are sufficient because the reference keeps the exponent in a
  32-bit word and later tests only bit 7 (overflow), bit 15 (negative exponent)
  and bits 0..6 (the stored exponent field);
* BESM denormal normalization of the 41-bit mantissa field when its two top
  bits are ``00`` (shift left) or ``11`` (complement-shift), together with the
  leading-zero count subtracted from the exponent.  The mantissa ``-1`` special
  case (``exponent -= 40``) and the zero mantissa case are explicit;
* the ``_zero(prev_y)`` result of the reference: ``A = 0`` and
  ``Y = prev_y & 0xFF0000000000`` (only prev_y bits 40..47 survive);
* the reference overflow result: ``A = SATURATE`` with the incoming ``Y``
  preserved (``harness.besm6_core.apply``);
* ``asx`` through the existing barrel shifter, which already exposes the
  ``(A', Y')`` pair of ``alu_shift``; like the reference, the shift result
  depends only on A, so the incoming Y is not part of that path.

Not modelled here: R/mode writeback (the opcodes need none), instruction
decode (the caller supplies one-hot ``op_hits`` wires), memory addressing and
the effective-address adder, check bits 48/49, gate delays, fan-out and
electrical levels.  The module is a combinational NAND graph with four-state
propagation, not an electrically qualified chip implementation.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from gate_shift import build_asn_shift  # noqa: E402
from netlist import Circuit, adder, and2, mux2, not1, or2  # noqa: E402

BITS = 48
MANT_BITS = 41
EXP_BITS = 7
MANT_LOW_BITS = 40
EXP_SUM_BITS = 16
EA_BITS = 15
MODE_BITS = 6

EXP_OPS = ("e+x", "e-x", "e+n", "e-n")
OP_NAMES = EXP_OPS + ("asx",)

# floating.BITS40 / floating.SATURATE, repeated as constants of the netlist.
BITS40 = (1 << 40) - 1
SATURATE = 0xFEFFFFFFFFFF

# R flags used by normalize_evaluate / the core overflow path.
R_NORM_DISABLE = 0x01
R_OVF_DISABLE = 0x20

ASSUMPTIONS = (
    "The gate graph evaluates the R=0 mode: denormal normalization and "
    "overflow saturation are enabled.  An optional 6-bit mode bus may be "
    "supplied to exercise R_NORM_DISABLE (bit 0) and R_OVF_DISABLE (bit 5); "
    "R_ROUND_DISABLE is irrelevant because exponent ops never set round_flag.",
    "The operand exponent is mem[41:48] for e+x/e-x and eff[0:7] for e+n/e-n, "
    "matching the reference read(eff) and addr&0x7F; check bits mem[48:49] "
    "are outside the network.",
    "The exponent adder is 16 bits wide.  The reference wraps a 32-bit word, "
    "but only bits 0..7 and 15 are observed, so the low 16 bits are exact.",
    "A/Y results are the register write data only.  Mode/R writeback, the "
    "instruction decoder and the effective-address/apply-C adder stay "
    "outside.",
    "One-hot op_hits are assumed in build_exp_opcode; a later entry in "
    "OP_NAMES wins if the caller ever presents more than one hit.",
    "Zero-delay topological NAND evaluation: no setup/hold, delays, fan-out, "
    "package BOM or electrical qualification is implied.",
)

UNMODELLED = (
    "Gate delays, fan-out limits, pinout, power and package placement.",
    "R/mode update, opcode fetch/decode and memory read/write paths.",
    "The other arithmetic/floating opcodes (a+x, a*x, avx, yta, ...).",
    "Guest OS execution, I/O, interrupts and check-bit handling.",
)


def _const_bits(c, value, width):
    return tuple(c.one if (value >> bit) & 1 else c.zero
                 for bit in range(width))


def _and_tree(c, wires):
    current = list(wires)
    if not current:
        return c.one
    while len(current) > 1:
        current = [and2(c, current[index], current[index + 1])
                   for index in range(0, len(current) - 1, 2)] + (
                       [current[-1]] if len(current) % 2 else [])
    return current[0]


def _or_tree(c, wires):
    current = list(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        current = [or2(c, current[index], current[index + 1])
                   for index in range(0, len(current) - 1, 2)] + (
                       [current[-1]] if len(current) % 2 else [])
    return current[0]


def _check_bus(name, bus, minimum):
    if len(bus) < minimum:
        raise ValueError(f"{name} bus must have at least {minimum} bits, "
                         f"got {len(bus)}")


def _zero_extend(c, bus, width):
    return tuple(bus) + tuple(c.zero for _ in range(width - len(bus)))


def _negate(c, bus):
    """Two's-complement negation of a little-endian bus (``~x + 1``)."""
    complemented = tuple(not1(c, wire) for wire in bus)
    increment = tuple(c.one if bit == 0 else c.zero for bit in range(len(bus)))
    result, _carry = adder(c, complemented, increment)
    return result


def _mode_wires(c, mode):
    if mode is None:
        return c.zero, c.zero
    _check_bus("mode", mode, MODE_BITS)
    return mode[0], mode[5]


def _normalize_mantissa(c, mantissa, norm_disable):
    """BESM denormal normalization of the 41-bit mantissa field.

    Returns ``(mantissa_out, count, zero)`` where ``count`` is the 6-bit
    leading-zero count shifted out of the exponent (0..40) and ``zero`` is the
    "all 41 bits are 0" result selector.

    The two top bits ``i = (m[40] << 1) | m[39]`` select the reference paths:
    ``i == 0`` shifts the 40-bit low field left; ``i == 3`` shifts the
    complement left with a low-bit fill of ones, then complements back.  A
    40-bit binary normalizer (zero-detect + barrel stage per bit of the count)
    produces the aligned field and the count simultaneously.  ``i == 1/2`` is
    already normal and keeps both the field and a zero count.
    """
    m40, m39 = mantissa[40], mantissa[39]
    i3 = and2(c, m40, m39)
    i0 = and2(c, not1(c, m40), not1(c, m39))
    active = or2(c, i3, i0)

    low = tuple(mantissa[bit] for bit in range(MANT_LOW_BITS))
    not_low = tuple(not1(c, wire) for wire in low)
    value = [mux2(c, i3, low[bit], not_low[bit])
             for bit in range(MANT_LOW_BITS)]

    # Six barrel stages; filling shifted-in bits with i3 gives the reference's
    # "complement of the filled shift" without a separate sticky mask.
    stage_select = {}
    for amount in (32, 16, 8, 4, 2, 1):
        top_zero = not1(c, _or_tree(c, value[MANT_LOW_BITS - amount:]))
        shifted = []
        for bit in range(MANT_LOW_BITS):
            if bit < amount:
                shifted.append(mux2(c, top_zero, value[bit], i3))
            else:
                shifted.append(
                    mux2(c, top_zero, value[bit], value[bit - amount]))
        value = shifted
        stage_select[amount] = top_zero

    # The stage selects are exactly the bits of the leading-zero count.
    raw_count = tuple(stage_select[1 << bit] for bit in range(6))
    count = tuple(and2(c, active, wire) for wire in raw_count)

    not_value = tuple(not1(c, wire) for wire in value)
    aligned = tuple(mux2(c, i3, value[bit], not_value[bit])
                    for bit in range(MANT_LOW_BITS))
    normalized_low = tuple(mux2(c, active, low[bit], aligned[bit])
                           for bit in range(MANT_LOW_BITS))
    normalized_top = mux2(c, active, mantissa[40], i3)

    # mantissa == -1 (all 41 bits one): the reference subtracts 40 from the
    # exponent and leaves only bit 40 set, regardless of the barrel output.
    minus_one = and2(c, i3, _and_tree(c, low))
    forty = _const_bits(c, 40, 6)
    count = tuple(mux2(c, minus_one, count[bit], forty[bit])
                  for bit in range(6))
    one_hot = _const_bits(c, 1 << 40, MANT_BITS)
    normalized = tuple(
        mux2(c, minus_one,
             (normalized_top if bit == 40 else normalized_low[bit]),
             one_hot[bit])
        for bit in range(MANT_BITS))

    # R_NORM_DISABLE keeps the raw mantissa and a zero count.
    disabled = tuple(mux2(c, norm_disable, normalized[bit], mantissa[bit])
                     for bit in range(MANT_BITS))
    count_disabled = tuple(mux2(c, norm_disable, count[bit], c.zero)
                           for bit in range(6))

    zero = not1(c, _or_tree(c, mantissa))
    return disabled, count_disabled, zero


def _exp_result(c, mantissa, exponent, zero, y, ovf_disable):
    """Turn an adjusted 16-bit exponent into the reference ``(A, Y)`` pair."""
    sign = exponent[15]
    # _zero(prev_y): A=0, Y keeps only prev_y bits 40..47.  The zero-mantissa
    # case is only a zero result while normalization is enabled.
    zero_result = or2(c, zero, sign)
    keep = not1(c, zero_result)

    a_out = [and2(c, mantissa[bit], keep) for bit in range(MANT_BITS)]
    a_out += [and2(c, exponent[bit], keep) for bit in range(EXP_BITS)]

    y_out = [c.zero for _ in range(MANT_LOW_BITS)]
    y_out += [and2(c, y[bit], zero_result)
              for bit in range(MANT_LOW_BITS, BITS)]

    # Overflow: exponent bit 7 with a non-negative exponent.  The reference
    # saturates A and keeps the incoming Y (besm6_core.apply).
    overflow = and2(c, exponent[7],
                    and2(c, keep, not1(c, ovf_disable)))
    saturate = _const_bits(c, SATURATE, BITS)
    a_out = tuple(mux2(c, overflow, a_out[bit], saturate[bit])
                  for bit in range(BITS))
    y_out = tuple(mux2(c, overflow, y_out[bit], y[bit])
                  for bit in range(BITS))
    return a_out, y_out


def _asx_shift(c, a, mem):
    """``asx``: the asn barrel shifter driven by ``mem[41:48] - 64``."""
    exponent = tuple(mem[41 + bit] for bit in range(EXP_BITS))
    asn_effective = exponent + tuple(c.zero for _ in range(EA_BITS - EXP_BITS))
    return build_asn_shift(c, asn_effective, a)


def build_exp_ops(c, a, y, eff, mem, mode=None):
    """Return ``{op: (a_out, y_out)}`` for all five exponent/shift opcodes.

    ``a`` and ``y`` are 48-bit buses, ``eff`` is the 15-bit effective address,
    ``mem`` is the operand word (50-bit project bus; bits 41..47 are used).
    ``mode`` optionally supplies the 6-bit R register; the default is R=0.
    """
    a = tuple(a)
    y = tuple(y)
    eff = tuple(eff)
    mem = tuple(mem)
    _check_bus("a", a, BITS)
    _check_bus("y", y, BITS)
    _check_bus("eff", eff, EA_BITS)
    _check_bus("mem", mem, BITS)

    norm_disable, ovf_disable = _mode_wires(c, mode)

    mantissa = tuple(a[bit] for bit in range(MANT_BITS))
    normalized, count, zero = _normalize_mantissa(c, mantissa, norm_disable)
    zero = and2(c, zero, not1(c, norm_disable))

    exponent_a = tuple(a[41 + bit] for bit in range(EXP_BITS))
    exponent_a16 = _zero_extend(c, exponent_a, EXP_SUM_BITS)

    operand_x = _zero_extend(
        c, tuple(mem[41 + bit] for bit in range(EXP_BITS)), EXP_SUM_BITS)
    operand_n = _zero_extend(
        c, tuple(eff[bit] for bit in range(EXP_BITS)), EXP_SUM_BITS)

    # e0 - count, shared by the four exponent ops; the operand delta is added
    # in per-op 16-bit adders.
    count16 = _zero_extend(c, count, EXP_SUM_BITS)
    neg_count16 = tuple(not1(c, wire) for wire in count16)
    base, _carry = adder(c, exponent_a16, neg_count16, c.one)

    results = {}
    for name, delta in (("e+x", operand_x),
                        ("e-x", _negate(c, operand_x)),
                        ("e+n", operand_n),
                        ("e-n", _negate(c, operand_n))):
        exponent, _carry = adder(c, base, delta)
        results[name] = _exp_result(
            c, normalized, exponent, zero, y, ovf_disable)

    results["asx"] = _asx_shift(c, a, mem)
    return results


def build_exp_opcode(c, op_hits, a, y, eff, mem, mode=None):
    """Select one opcode result from one-hot ``op_hits`` wires.

    ``op_hits`` maps each of ``OP_NAMES`` to a select wire.  With no hit the
    incoming ``(A, Y)`` pass through unchanged, which keeps the caller free to
    enable the opcode group explicitly.
    """
    missing = [name for name in OP_NAMES if name not in op_hits]
    if missing:
        raise ValueError(f"op_hits is missing {missing}")

    a = tuple(a)
    y = tuple(y)
    results = build_exp_ops(c, a, y, eff, mem, mode=mode)

    a_sel = a
    y_sel = y
    for name in OP_NAMES:
        select = op_hits[name]
        a_sel = tuple(mux2(c, select, a_sel[bit], results[name][0][bit])
                      for bit in range(BITS))
        y_sel = tuple(mux2(c, select, y_sel[bit], results[name][1][bit])
                      for bit in range(BITS))
    return a_sel, y_sel


def build_exp_ops_circuit(name="exp-ops"):
    """Self-contained circuit with ``a/y/eff/mem`` inputs and five outputs."""
    c = Circuit(name)
    a = c.input_bus("a", BITS)
    y = c.input_bus("y", BITS)
    eff = c.input_bus("eff", EA_BITS)
    mem = c.input_bus("mem", 50)
    results = build_exp_ops(c, a, y, eff, mem)
    for op in OP_NAMES:
        a_out, y_out = results[op]
        c.output_bus(f"{op.replace('+', '_p').replace('-', '_m')}_a", a_out)
        c.output_bus(f"{op.replace('+', '_p').replace('-', '_m')}_y", y_out)
    return c


if __name__ == "__main__":
    circuit = build_exp_ops_circuit()
    resources = circuit.resources()
    print(f"exp-ops: {resources['nand_gates']} NAND gates, "
          f"{resources['quad_nand_packages']} quad packages, "
          f"depth {resources['max_logic_depth']}")
    print(f"unmodelled: {UNMODELLED}")
