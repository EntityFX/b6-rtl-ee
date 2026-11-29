"""Explicit NAND networks for the BESM-6 multiplicative opcodes ``a*x`` and
``a/x``.

The evaluated graph is built exclusively from :mod:`netlist` primitives
(``nand``/``and2``/``or2``/``xor2``/``not1``/``mux2``/``adder``).  No Python
integer arithmetic, no ``chips/floating`` call and no ``harness.besm6_core``
call exists on the evaluated path; Python integers appear only while the
netlist is being *built* (loop indices, constants, widths).

Semantics reproduced (bit for bit) from ``chips/floating.py``:

* ``alu_multiply(acc, val, r, prev_y)``:

  1. ``acc == 0 or val == 0`` (whole 48-bit word) returns ``A = 0``,
     ``Y = prev_y & ~BITS40`` and no flags;
  2. ``|ma| * |mb|`` is an unsigned 41x41 product; its 82-bit two's
     complement value is negated when the mantissa signs differ.  Bits 0..39
     are the returned ``y_low``; bits 40..81 are the high part ``H`` (42 bits,
     so ``H == +2**40`` is representable and its ``is_denormal`` correction is
     reproduced);
  3. ``exp = ea + eb - 64`` (plus one if ``H`` was denormal and shifted right);
  4. the shared ``normalize_evaluate(exp, unrounded mantissa)`` port.

* ``alu_divide(acc, val, r, prev_y)``:

  1. the divisor check is ``val[40] == val[39]`` (denormal divisor), not a
     literal zero test; it returns ``A = 0``, ``Y = 0`` and is exported as
     ``divisor_invalid``;
  2. the unreachable ``d.mantissa == +2**40`` special case of ``nr_div`` can
     never fire for a 41-bit signed mantissa (its range is
     ``-2**40 .. 2**40-1``) and is therefore not built;
  3. the 41 non-restoring signed steps of ``nr_div``, including the unsigned
     64-bit view of ``remainder + 2**40 - 1`` and the early ``remainder == 0``
     stop (the unrolled form produces the same result because ``0`` stays
     ``0`` and the remaining quotient bits stay clear);
  4. the remainder is discarded by the oracle, so it only needs enough
     precision to keep the branch decisions exact.  It is kept in a 44-bit
     register that saturates at ``+-2**41`` once ``|remainder| >= 2**41``;
     from then on the oracle's remainder can only grow, never return below
     ``2**41``, and the three branches depend only on the sign, so the
     saturated representative is decision-equivalent.  The test file validates
     that equivalence by differential comparison against the oracle on
     small-divisor and boundary vectors;
  5. the shared ``normalize_evaluate`` port with ``y = 0`` and
     ``round_flag = False``.

Cost and honesty: this is a *combinational* reference block.  It is not a
practical single-cycle design for the prototype (see the measured resources
reported by :func:`measure_resources`); it exists so the multiplicative
opcodes are executed by an explicit acyclic NAND graph instead of a Python
integer.  No gate delay, clock period, fan-out, pinout or electrical
qualification is claimed.  Integration into ``gate_composite`` is **not**
part of this module.
"""
from __future__ import annotations

from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import Circuit, adder, and2, mux2, not1, or2, xor2  # noqa: E402

WORD_BITS = 48
MANT_BITS = 41
MAG_BITS = 40
EXP_BITS = 7
EXP_START = 41
MODE_BITS = 6
HI_BITS = 42
REM_BITS = 44
QUOT_BITS = 41
EXP9_BITS = 9
COUNT_BITS = 7
DIV_STEPS = 40
DIV_SMALL_BITS = 39       # oracle's BIT40: |remainder| < 2**39
DIV_SAT_BITS = 41         # remainder register saturates at |r| >= 2**41

R_NORM_DISABLE = 0x01
R_ROUND_DISABLE = 0x02
R_OVF_DISABLE = 0x20

MULDIV_OPS = ("a*x", "a/x")
FLAG_ORDER = ("overflow", "zero", "negative", "round_output",
              "divisor_invalid")

SCHEMA = "besm6-gate-alu-muldiv-v1"


def _or_tree(c, wires):
    level = list(wires)
    if not level:
        return c.zero
    while len(level) > 1:
        following = [or2(c, level[i], level[i + 1])
                     for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            following.append(level[-1])
        level = following
    return level[0]


def _all_zero(c, bus):
    return not1(c, _or_tree(c, bus))


def _and_tree(c, wires):
    level = list(wires)
    if not level:
        return c.one
    while len(level) > 1:
        following = [and2(c, level[i], level[i + 1])
                     for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            following.append(level[-1])
        level = following
    return level[0]


def _const(c, value, width):
    if type(value) is not int or not 0 <= value < (1 << width):
        raise ValueError("Constant does not fit the requested width")
    return tuple(c.one if (value >> bit) & 1 else c.zero
                 for bit in range(width))


def _sign_extend(bus, width):
    if width < len(bus):
        raise ValueError("Cannot sign-extend to a narrower bus")
    return tuple(bus) + (bus[-1],) * (width - len(bus))


def _negate(c, bus):
    """Two's complement in the same width."""
    inverted = tuple(not1(c, wire) for wire in bus)
    unit = (c.one,) + tuple(c.zero for _ in range(len(bus) - 1))
    result, _carry = adder(c, inverted, unit)
    return result


def _mux_bus(c, select, if_zero, if_one, select_bar=None):
    return tuple(mux2(c, select, if_zero[bit], if_one[bit],
                      select_bar=select_bar)
                 for bit in range(len(if_zero)))


def _onehot_or_mux(c, selects, values):
    """NAND OR/AND tree over one-hot selects; no select gives zero."""
    if len(selects) != len(values) or not values:
        raise ValueError("selects and values must have the same non-empty length")
    level = list(values)
    sels = list(selects)
    while len(level) > 1:
        following = []
        next_sels = []
        for index in range(0, len(level) - 1, 2):
            following.append(or2(
                c,
                and2(c, sels[index], level[index]),
                and2(c, sels[index + 1], level[index + 1]),
            ))
            next_sels.append(or2(c, sels[index], sels[index + 1]))
        if len(level) % 2:
            following.append(and2(c, sels[-1], level[-1]))
            next_sels.append(sels[-1])
        level, sels = following, next_sels
    return level[0]


def _onehot_mux_bus(c, selects, buses):
    width = len(buses[0])
    if any(len(bus) != width for bus in buses):
        raise ValueError("All bus inputs must have the same width")
    return tuple(_onehot_or_mux(c, selects, [bus[bit] for bus in buses])
                 for bit in range(width))


def _shift_left_zero(c, bus, amount):
    """Left barrel shifter, zero fill; ``amount`` is LSB first."""
    current = list(bus)
    for stage, select in enumerate(amount):
        step = 1 << stage
        following = []
        for bit in range(len(bus)):
            source = bit - step
            following.append(mux2(
                c, select, current[bit],
                current[source] if source >= 0 else c.zero))
        current = following
    return tuple(current)


def _leading_zeros(c, bus):
    """Number of leading zero bits and a nonzero flag for a 40-bit bus."""
    width = len(bus)
    higher = [c.zero] * width
    above = c.zero
    for bit in range(width - 1, -1, -1):
        higher[bit] = above
        above = or2(c, above, bus[bit])
    selects = [and2(c, bus[bit], not1(c, higher[bit]))
               for bit in range(width)]
    cnt_width = (width - 1).bit_length()
    count = []
    for bit in range(cnt_width):
        terms = [selects[index] for index in range(width)
                 if ((width - 1 - index) >> bit) & 1]
        count.append(_or_tree(c, terms))
    return tuple(count), above


def _fill_mask(c, amount, width=MAG_BITS):
    """``(1 << amount) - 1`` as a ``width``-bit bus."""
    ones = (c.one,) * width
    shifted = _shift_left_zero(c, ones, amount)
    return tuple(not1(c, wire) for wire in shifted)


# ── normalize_evaluate port ──────────────────────────────────────────────
def _normalize_evaluate(c, mant, y40, exp_in, round_in, r, prev_y):
    """Gate port of ``floating.normalize_evaluate``.

    ``mant`` 44-bit two's complement, ``y40`` 40-bit fraction, ``exp_in``
    9-bit signed exponent, ``round_in`` single round flag.  Returns
    ``(a_out, y_out, round_out, overflow, zero, negative)``.
    """
    if len(mant) != 44 or len(y40) != MAG_BITS or len(exp_in) != EXP9_BITS:
        raise ValueError("normalize_evaluate bus width mismatch")

    norm_en = not1(c, r[0])
    i0 = and2(c, not1(c, mant[39]), not1(c, mant[40]))
    i3 = and2(c, mant[39], mant[40])
    i03 = or2(c, i0, i3)

    nb0 = tuple(mant[bit] for bit in range(MAG_BITS))
    nb3 = tuple(not1(c, wire) for wire in nb0)
    # i3 complements the fraction before it is shifted into the mantissa.
    frac = tuple(xor2(c, y40[bit], i3) for bit in range(MAG_BITS))
    source = tuple(mux2(c, i3, nb0[bit], nb3[bit])
                   for bit in range(MAG_BITS))

    nonzero_s = _or_tree(c, source)
    nonzero_f = _or_tree(c, frac)
    nonzero_s_bar = not1(c, nonzero_s)
    nonzero_f_bar = not1(c, nonzero_f)
    cnt_s, _flag_s = _leading_zeros(c, source)
    cnt_f, _flag_f = _leading_zeros(c, frac)

    code_a = and2(c, norm_en, and2(c, i03, nonzero_s))
    code_b = and2(c, norm_en,
                  and2(c, i03, and2(c, nonzero_s_bar, nonzero_f)))
    code_c = and2(c, norm_en,
                  and2(c, i3, and2(c, nonzero_s_bar, nonzero_f_bar)))
    zero_both = and2(c, norm_en,
                     and2(c, i0, and2(c, nonzero_s_bar, nonzero_f_bar)))
    no_branch = not1(c, _or_tree(c, (code_a, code_b, code_c, zero_both)))

    # ``source`` occupies the high half, the fraction the low half, so one
    # left shift yields both the normalised mantissa bits and the new Y.
    shifted = _shift_left_zero(c, tuple(y40) + tuple(source), cnt_s)
    high_a = shifted[MAG_BITS:]
    low_a = shifted[:MAG_BITS]
    shifted_b = _shift_left_zero(c, frac, cnt_f)
    fill_a = _fill_mask(c, cnt_s)
    fill_b = _fill_mask(c, cnt_f)
    fill_a_bar = tuple(not1(c, wire) for wire in fill_a)
    fill_b_bar = tuple(not1(c, wire) for wire in fill_b)
    source_shifted = tuple(and2(c, high_a[bit], fill_a_bar[bit])
                           for bit in range(MAG_BITS))
    rr_a = tuple(and2(c, high_a[bit], fill_a[bit])
                 for bit in range(MAG_BITS))
    # i3 branch A: BIT41 | (~((nb<<cnt)|fill) & BITS40) | rr
    res_a3 = tuple(or2(c, rr_a[bit],
                       and2(c, fill_a_bar[bit],
                            not1(c, source_shifted[bit])))
                   for bit in range(MAG_BITS))
    # i3 branch B: BIT41 | (~((nb<<cnt)|fill) & BITS40)
    res_b3 = tuple(and2(c, not1(c, shifted_b[bit]), fill_b_bar[bit])
                   for bit in range(MAG_BITS))

    low = []
    for bit in range(MAG_BITS):
        inner_a = mux2(c, code_b, mant[bit], shifted_b[bit])
        inner_a = mux2(c, code_a, inner_a, high_a[bit])
        inner_3 = mux2(c, code_b, mant[bit], res_b3[bit])
        inner_3 = mux2(c, code_a, inner_3, res_a3[bit])
        inner_3 = and2(c, not1(c, code_c), inner_3)
        low.append(mux2(c, i3, inner_a, inner_3))
    bit40 = or2(c, i3, and2(c, no_branch, mant[40]))
    high = tuple(and2(c, no_branch, mant[41 + bit]) for bit in range(3))
    mant_final = tuple(low) + (bit40,) + high

    # Branch dependent normalisation count.
    cnt_s7 = tuple(cnt_s) + (c.zero,)
    cnt_f_plus, _carry = adder(c, tuple(cnt_f) + (c.zero,),
                               tuple(_const(c, 40, COUNT_BITS)))
    count_zero = tuple(c.zero for _ in range(COUNT_BITS))
    count_80 = _const(c, 80, COUNT_BITS)
    count = tuple(mux2(c, code_c,
                       mux2(c, code_b, count_zero[j], cnt_f_plus[j]),
                       count_80[j])
                  for j in range(COUNT_BITS))
    count = tuple(mux2(c, code_a, count[j], cnt_s7[j])
                  for j in range(COUNT_BITS))
    sub9 = tuple(count) + (c.zero, c.zero)
    exp_out, _carry = adder(c, exp_in,
                            tuple(not1(c, wire) for wire in sub9), c.one)

    inner = tuple(mux2(c, code_a, c.zero, low_a[bit])
                  for bit in range(MAG_BITS))
    y_next = tuple(mux2(c, no_branch, inner[bit], y40[bit])
                   for bit in range(MAG_BITS))

    rr_any = _or_tree(c, rr_a)
    rr_nonzero = or2(c, and2(c, code_a, rr_any), or2(c, code_b, code_c))
    round_after = and2(c, round_in, not1(c, rr_nonzero))

    exp_negative = exp_out[8]
    mant_low_rounded = or2(c, mant_final[0],
                           and2(c, not1(c, r[1]), round_after))
    mant_zero = and2(c, _all_zero(c, mant_final[1:]),
                     not1(c, mant_low_rounded))
    # The oracle's ``i == 0`` all-zero branch returns ``_zero`` immediately,
    # before the round flag can make the stored mantissa non-zero.
    zero_result = or2(c, exp_negative,
                      or2(c, zero_both, and2(c, norm_en, mant_zero)))
    # ``_zero`` returns round_on_output=False, so mask the raw round flag.
    round_out = and2(c, not1(c, zero_result),
                     and2(c, not1(c, r[1]), round_after))

    value = tuple(mant_final[bit] if bit < MANT_BITS
                  else exp_out[bit - EXP_START] for bit in range(WORD_BITS))
    a_out = tuple(mux2(c, zero_result, value[bit], c.zero)
                  for bit in range(WORD_BITS))

    y_out = [mux2(c, zero_result, y_next[bit], c.zero)
             for bit in range(MAG_BITS)]
    y_out += [mux2(c, zero_result, c.zero, prev_y[MAG_BITS + bit])
              for bit in range(WORD_BITS - MAG_BITS)]
    y_out = tuple(y_out)

    overflow = and2(c, and2(c, exp_out[7], not1(c, exp_out[8])),
                    and2(c, not1(c, r[5]), not1(c, zero_result)))
    return (a_out, y_out, round_out, overflow,
            _all_zero(c, a_out), a_out[40])


# ── a*x ───────────────────────────────────────────────────────────────────
def _unsigned_product(c, left, right):
    """``len(left) x len(right)`` unsigned array multiplier."""
    width = len(left)
    if len(right) != width:
        raise ValueError("Multiplier operands must have equal width")
    total = 2 * width
    accumulator = [c.zero] * total
    for row in range(width):
        partial = [and2(c, left[bit], right[row]) for bit in range(width)]
        block, carry = adder(c, accumulator[row:row + width], partial, c.zero)
        accumulator[row:row + width] = list(block)
        if row + width < total:
            accumulator[row + width] = carry
    return tuple(accumulator)


def _abs41(c, mant):
    """Magnitude of a 41-bit two's complement mantissa (41 unsigned bits)."""
    return _mux_bus(c, mant[40], mant, _negate(c, mant))


def _exponent_add(c, left7, right7, subtract, constant, extra):
    """``left -/+ right + constant + extra`` in a 9-bit signed accumulator."""
    left9 = tuple(left7) + (c.zero, c.zero)
    right9 = tuple(right7) + (c.zero, c.zero)
    if subtract:
        right9 = tuple(not1(c, wire) for wire in right9)
        carry = c.one
    else:
        carry = c.zero
    total, _carry = adder(c, left9, right9, carry)
    bias9 = list(_const(c, constant, EXP9_BITS))
    bias9[0] = or2(c, bias9[0], extra)
    total, _carry = adder(c, total, tuple(bias9))
    return total


def _multiply(c, a, b, r, prev_y):
    """Gate network for ``alu_multiply``."""
    mag_a = _abs41(c, tuple(a[bit] for bit in range(MANT_BITS)))
    mag_b = _abs41(c, tuple(b[bit] for bit in range(MANT_BITS)))
    product = _unsigned_product(c, mag_a, mag_b)
    negative = xor2(c, a[40], b[40])
    negated = _negate(c, product)
    signed = _mux_bus(c, negative, product, negated)
    y_low = tuple(signed[bit] for bit in range(MAG_BITS))
    high = tuple(signed[MAG_BITS + bit] for bit in range(HI_BITS))

    denormal = xor2(c, high[40], high[41])
    shifted = tuple(high[bit + 1] for bit in range(HI_BITS - 1)) \
        + (high[-1],)
    mant42 = _mux_bus(c, denormal, high, shifted)
    mant44 = _sign_extend(mant42, 44)

    exp_in = _exponent_add(c, tuple(a[EXP_START + bit]
                                    for bit in range(EXP_BITS)),
                           tuple(b[EXP_START + bit]
                                 for bit in range(EXP_BITS)),
                           False, 448, denormal)

    round_in = _or_tree(c, y_low)
    full = _normalize_evaluate(c, mant44, y_low, exp_in, round_in, r, prev_y)

    zero_short = or2(c, _all_zero(c, a), _all_zero(c, b))
    zeros = tuple(c.zero for _ in range(WORD_BITS))
    a_out = _mux_bus(c, zero_short, full[0], zeros)
    y_short = tuple(c.zero for _ in range(MAG_BITS)) \
        + tuple(prev_y[MAG_BITS + bit] for bit in range(WORD_BITS - MAG_BITS))
    y_out = _mux_bus(c, zero_short, full[1], y_short)
    round_out = and2(c, not1(c, zero_short), full[2])
    overflow = and2(c, not1(c, zero_short), full[3])
    flags = {
        "overflow": overflow,
        "zero": _all_zero(c, a_out),
        "negative": a_out[40],
        "round_output": round_out,
        "divisor_invalid": c.zero,
    }
    return a_out, y_out, flags


# ── a/x ───────────────────────────────────────────────────────────────────
def _quotient_step(c, q, r_reg, divisor, same_sign, step):
    """One non-restoring step; returns ``(q_next, r_next)``.

    ``step`` is the bit position of the current ``bitmask`` (39 down to 0).
    ``same_sign`` selects the ``2r - divisor`` / ``q + bitmask`` branch.
    """
    width = len(r_reg)
    sign = r_reg[-1]
    # First oracle branch: |r| < 2**39.  For a positive value that is "no bit
    # at or above 39"; for a negative value the high five bits are all ones
    # down to -2**39, so the boundary case needs the low bits to be non-zero.
    positive_small = not1(c, _or_tree(c, r_reg[DIV_SMALL_BITS:]))
    negative_small = and2(
        c, _and_tree(c, r_reg[DIV_SMALL_BITS:]),
        not1(c, _all_zero(c, r_reg[:DIV_SMALL_BITS])))
    small = mux2(c, sign, positive_small, negative_small)
    twice = (c.zero,) + tuple(r_reg[:width - 1])

    addend = tuple(xor2(c, divisor[bit], same_sign)
                   for bit in range(width))
    combined, _carry = adder(c, twice, addend, same_sign)

    # The oracle only discards the remainder, so a |r| >= 2**41 value may be
    # replaced by +-2**41: that sign and the "not small" verdict are all the
    # remaining steps read, and such a remainder can never shrink below
    # 2**41 again (2*2**41 - 2**41 = 2**41).
    saturated = or2(c, xor2(c, combined[DIV_SAT_BITS], combined[-1]),
                    xor2(c, combined[DIV_SAT_BITS + 1], combined[-1]))
    saturation_value = ((c.zero,) * DIV_SAT_BITS + (c.one,)
                        + (combined[-1],) * (width - DIV_SAT_BITS - 1))
    core = _mux_bus(c, saturated, combined, saturation_value)
    r_next = _mux_bus(c, small, core, twice)

    # Quotient update: flip the ``step`` bit and propagate the add/borrow.
    flipped = not1(c, q[step])
    carry = not1(c, xor2(c, q[step], same_sign))
    updated = list(q)
    updated[step] = flipped
    for bit in range(step + 1, len(q)):
        updated[bit] = xor2(c, q[bit], carry)
        propagate = not1(c, xor2(c, q[bit], same_sign))
        carry = and2(c, propagate, carry)
    q_next = tuple(mux2(c, small, updated[bit], q[bit])
                   for bit in range(len(q)))
    return q_next, r_next


def _divide(c, a, b, r, prev_y):
    """Gate network for ``alu_divide``."""
    ma = tuple(a[bit] for bit in range(MANT_BITS))
    md = tuple(b[bit] for bit in range(MANT_BITS))
    ma44 = _sign_extend(ma, REM_BITS)
    md44 = _sign_extend(md, REM_BITS)
    divisor = (c.zero,) + tuple(md44[:REM_BITS - 1])       # 2 * d.mantissa

    mag_n = _mux_bus(c, ma44[-1], ma44, _negate(c, ma44))
    mag_d = _mux_bus(c, md44[-1], md44, _negate(c, md44))
    _difference, carry = adder(c, mag_n,
                               tuple(not1(c, wire) for wire in mag_d), c.one)
    renormalised = carry                     # |n| >= |d|

    twice_ma = (c.zero,) + tuple(ma44[:REM_BITS - 1])
    remainder = _mux_bus(c, renormalised, twice_ma, ma44)
    quotient = tuple(c.zero for _ in range(QUOT_BITS))

    # nr_div's first branch: d.mantissa == BIT40 (+2**39) keeps the dividend
    # mantissa unchanged and adds one to the exponent.
    special = and2(c, md[DIV_SMALL_BITS], _all_zero(c, [
        md[bit] for bit in range(MANT_BITS) if bit != DIV_SMALL_BITS]))
    extra = or2(c, special, and2(c, not1(c, special), renormalised))
    exp_base = _exponent_add(c, tuple(a[EXP_START + bit]
                                      for bit in range(EXP_BITS)),
                             tuple(b[EXP_START + bit]
                                   for bit in range(EXP_BITS)),
                             True, 64, extra)

    for stage in range(DIV_STEPS):
        same_sign = not1(c, xor2(c, remainder[-1], divisor[-1]))
        quotient, remainder = _quotient_step(
            c, quotient, remainder, divisor, same_sign,
            DIV_STEPS - 1 - stage)

    signed_quotient = _sign_extend(quotient, REM_BITS)
    mant44 = _mux_bus(c, special, signed_quotient, ma44)
    zeros = tuple(c.zero for _ in range(MAG_BITS))
    full = _normalize_evaluate(c, mant44, zeros, exp_base, c.zero, r, prev_y)

    # ``val[40] == val[39]`` is the oracle's denormal-divisor test.
    invalid = not1(c, xor2(c, b[40], b[39]))
    zeros48 = tuple(c.zero for _ in range(WORD_BITS))
    a_out = _mux_bus(c, invalid, full[0], zeros48)
    y_out = _mux_bus(c, invalid, full[1], zeros48)
    round_out = and2(c, not1(c, invalid), full[2])
    overflow = and2(c, not1(c, invalid), full[3])
    flags = {
        "overflow": overflow,
        "zero": _all_zero(c, a_out),
        "negative": a_out[40],
        "round_output": round_out,
        "divisor_invalid": invalid,
    }
    return a_out, y_out, flags


# ── public builders ──────────────────────────────────────────────────────
def _check_word_buses(a, b, r, prev_y):
    if len(a) != WORD_BITS or len(b) != WORD_BITS or len(prev_y) != WORD_BITS:
        raise ValueError("a, b and y must be 48-bit buses")
    if len(r) != MODE_BITS:
        raise ValueError("r must be a 6-bit mode bus")


def build_multiply(c, a, b, r, prev_y):
    """Add the ``a*x`` network to ``c``; returns ``(a_out, y_out, flags)``."""
    _check_word_buses(a, b, r, prev_y)
    return _multiply(c, a, b, r, prev_y)


def build_divide(c, a, b, r, prev_y):
    """Add the ``a/x`` network to ``c``; returns ``(a_out, y_out, flags)``."""
    _check_word_buses(a, b, r, prev_y)
    return _divide(c, a, b, r, prev_y)


def _network(name, builder):
    circuit = Circuit(name)
    a = circuit.input_bus("a", WORD_BITS)
    b = circuit.input_bus("b", WORD_BITS)
    r = circuit.input_bus("r", MODE_BITS)
    y = circuit.input_bus("y", WORD_BITS)
    a_out, y_out, flags = builder(circuit, a, b, r, y)
    circuit.output_bus("a_out", a_out)
    circuit.output_bus("y_out", y_out)
    for flag in FLAG_ORDER:
        circuit.output(f"flag_{flag}", flags[flag])
    return circuit


def build_multiply_network():
    """Standalone ``a*x`` circuit: inputs ``a,b,r,y``; outputs ``a_out``,
    ``y_out`` and the five raw flags."""
    return _network("besm6-alu-multiply", build_multiply)


def build_divide_network():
    """Standalone ``a/x`` circuit: inputs ``a,b,r,y``; outputs ``a_out``,
    ``y_out`` and the five raw flags."""
    return _network("besm6-alu-divide", build_divide)


def build_normalize_network():
    """Standalone normalise/round block shared by both opcodes.

    Inputs ``mant`` (44-bit two's complement), ``y40`` (40 bits), ``exp``
    (9-bit signed), ``round`` and ``r``/``y``; the outputs are the packed
    ``a_out``/``y_out`` words and the four raw flags.  It exists so the shared
    ``normalize_evaluate`` port can be exercised on its own edge cases.
    """
    circuit = Circuit("besm6-alu-normalize")
    mant = circuit.input_bus("mant", 44)
    y40 = circuit.input_bus("y40", MAG_BITS)
    exp = circuit.input_bus("exp", EXP9_BITS)
    round_in = circuit.input("round")
    r = circuit.input_bus("r", MODE_BITS)
    prev_y = circuit.input_bus("y", WORD_BITS)
    a_out, y_out, round_out, overflow, zero, negative = _normalize_evaluate(
        circuit, mant, y40, exp, round_in, r, prev_y)
    circuit.output_bus("a_out", a_out)
    circuit.output_bus("y_out", y_out)
    circuit.output("flag_round_output", round_out)
    circuit.output("flag_overflow", overflow)
    circuit.output("flag_zero", zero)
    circuit.output("flag_negative", negative)
    return circuit


def build_muldiv_opcode(c, op_hits, a, b, r, prev_y):
    """One shared multiplicative block selected by one-hot opcode hits.

    ``op_hits`` must hold a hit wire for ``"a*x"`` and ``"a/x"``; at most one
    may be high for a real instruction.  Returns ``(a_out, y_out, flags)``;
    with no hit asserted every bus and flag is low.
    """
    _check_word_buses(a, b, r, prev_y)
    missing = [name for name in MULDIV_OPS if name not in op_hits]
    if missing:
        raise ValueError(f"Missing opcode hit wires: {missing}")
    multiply = _multiply(c, a, b, r, prev_y)
    divide = _divide(c, a, b, r, prev_y)
    selects = tuple(op_hits[name] for name in MULDIV_OPS)
    a_out = _onehot_mux_bus(c, selects, (multiply[0], divide[0]))
    y_out = _onehot_mux_bus(c, selects, (multiply[1], divide[1]))
    flags = {
        name: _onehot_or_mux(c, selects,
                             (multiply[2][name], divide[2][name]))
        for name in FLAG_ORDER
    }
    return a_out, y_out, flags


def build_muldiv_circuit(names=None):
    """Convenience circuit with ``hit0``/``hit1`` opcode selects."""
    selected = MULDIV_OPS if names is None else tuple(names)
    unknown = [name for name in selected if name not in MULDIV_OPS]
    if unknown:
        raise ValueError(f"Unsupported opcode(s): {unknown}")
    circuit = Circuit("besm6-alu-muldiv")
    a = circuit.input_bus("a", WORD_BITS)
    b = circuit.input_bus("b", WORD_BITS)
    r = circuit.input_bus("r", MODE_BITS)
    y = circuit.input_bus("y", WORD_BITS)
    hits = {name: circuit.input(f"hit{index}")
            for index, name in enumerate(MULDIV_OPS)}
    a_out, y_out, flags = build_muldiv_opcode(circuit, hits, a, b, r, y)
    circuit.output_bus("a_out", a_out)
    circuit.output_bus("y_out", y_out)
    for name, wire in flags.items():
        circuit.output(f"flag_{name}", wire)
    return circuit, hits


def _resources(circuit):
    measured = circuit.resources()
    return {
        "nand_gates": measured["nand_gates"],
        "quad_nand_packages": measured["quad_nand_packages"],
        "max_logic_depth": measured["max_logic_depth"],
        "unused_nand_sections": measured["unused_nand_sections"],
        "max_internal_input_loads": measured["max_internal_input_loads"],
    }


_MEASURED = {}


def measure_resources():
    """Build each network once and return its measured structural resources."""
    if not _MEASURED:
        for name, builder in (("multiply", build_multiply_network),
                              ("divide", build_divide_network),
                              ("normalize", build_normalize_network)):
            _MEASURED[name] = _resources(builder())
        wrapper, _hits = build_muldiv_circuit()
        _MEASURED["opcode_wrapper"] = _resources(wrapper)
        _MEASURED["note"] = (
            "structural NAND/package/depth count of the built circuits; "
            "no gate delay, clock period or electrical qualification")
    return json.loads(json.dumps(_MEASURED))


def main():
    print(json.dumps({"schema": SCHEMA,
                      "ops": list(MULDIV_OPS),
                      "measured": measure_resources()}, indent=2))


if __name__ == "__main__":
    main()
