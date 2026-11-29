"""Explicit NAND barrel shifter for the ``asn`` gate command.

The shifter is built from the same four-state NAND mux/adder primitives as the
rest of the composite.  It consumes the effective address low seven bits,
computes ``n = (eff & 0x7F) - 64``, and produces the two 48-bit results of the
BESM-6 ``asn`` shift.  No Python integer is used on runtime operands.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import adder, mux2, not1  # noqa: E402

BITS = 48
PAIR = 2 * BITS


def _const_bits(c, value, width):
    return tuple(c.one if (value >> bit) & 1 else c.zero
                 for bit in range(width))


def _shift_stage(c, wires, amount, right):
    """One 96-bit barrel stage for a fixed power-of-two shift."""
    result = []
    for bit in range(PAIR):
        source = bit + amount if right else bit - amount
        source_wire = wires[source] if 0 <= source < PAIR else c.zero
        result.append(source_wire)
    return result


def build_asn_shift(c, eff, a):
    """Return ``(a_out, y_out)`` for ``asn`` from EA low bits and A.

    Positive ``n`` shifts A right; negative ``n`` shifts it left.  The 96-bit
    pair uses A in the high half for right shifts and A in the low half for left
    shifts, which gives the BESM pair ``(A', Y')`` after the final mux.
    """
    # n8 = (eff & 0x7F) - 64, computed as x + 0xC0 with 8-bit wrap.
    x8 = tuple(eff[bit] for bit in range(7)) + (c.zero,)
    n8, _carry = adder(c, x8, _const_bits(c, 0xC0, 8))
    sign = n8[7]
    low7 = n8[:7]
    bar7 = tuple(not1(c, wire) for wire in low7)
    neg7, _carry2 = adder(c, bar7, (c.one,) + tuple(c.zero for _ in range(6)))
    magnitude = tuple(mux2(c, sign, low7[bit], neg7[bit])
                      for bit in range(7))

    # Right shift uses A in the high half; left shift uses A in the low half.
    right = tuple(c.zero for _ in range(BITS)) + tuple(a[bit] for bit in range(BITS))
    left = tuple(a[bit] for bit in range(BITS)) + tuple(c.zero for _ in range(BITS))
    for stage in range(7):
        amount = 1 << stage
        right_next = _shift_stage(c, right, amount, right=True)
        left_next = _shift_stage(c, left, amount, right=False)
        right = tuple(mux2(c, magnitude[stage], right[bit], right_next[bit])
                      for bit in range(PAIR))
        left = tuple(mux2(c, magnitude[stage], left[bit], left_next[bit])
                     for bit in range(PAIR))

    # Right: (A',Y') = high/low; left: (A',Y') = low/high.
    right_a = right[BITS:]
    right_y = right[:BITS]
    left_a = left[:BITS]
    left_y = left[BITS:]
    a_out = tuple(mux2(c, sign, right_a[bit], left_a[bit]) for bit in range(BITS))
    y_out = tuple(mux2(c, sign, right_y[bit], left_y[bit]) for bit in range(BITS))
    return a_out, y_out
