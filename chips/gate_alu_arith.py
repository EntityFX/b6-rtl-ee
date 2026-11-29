"""Explicit NAND networks for the BESM-6 arithmetic/logical-with-sign opcodes.

Target opcodes: ``a+x``, ``a-x``, ``x-a``, ``amx``, ``arx``, ``avx``, ``apx``,
``aux``, ``acx``, ``anx``.  Every output is produced by an acyclic four-state
NAND graph built from :mod:`netlist` primitives only; no Python integer,
``harness.besm6_core`` or ``floating`` call exists on the evaluated path.

Word and mode assumptions (documented, not passport data):

* A 48-bit word is a 7-bit exponent in bits 41..47 and a 41-bit two's
  complement mantissa in bits 0..40.  This is exactly the ``ME`` decomposition
  used by the reference core and by ``chips/floating.py``.
* ``a+x``, ``a-x``, ``x-a``, ``amx`` are the additive (mantissa/exponent)
  operations ``alu_add(a, x, negate_a, negate_x, r, prev_y)``:

  ========  =========  =========
  opcode    negate_a   negate_x
  ========  =========  =========
  ``a+x``   0          0
  ``a-x``   0          1
  ``x-a``   1          0
  ``amx``   sign(A)    not sign(X)
  ========  =========  =========

  ``amx`` is the "add with opposite signs" form: the accumulator mantissa is
  negated when it is negative, and the memory mantissa is negated when it is
  not negative.  Exponents are never negated.  The smaller-exponent operand is
  aligned by an arithmetic right shift with sign fill; the shifted-out bits
  form the 40-bit Y fraction; the integer parts are added and the result is
  normalised/rounded per ``normalize_evaluate``.
* ``avx`` is ``alu_change_sign``: X bit 40 selects mantissa negation followed
  by an optional denormal right shift, then the same ``normalize_evaluate``
  step.
* ``arx`` is the cyclic (end-around carry) 48-bit add ``cyclic_add(A, X)``.
* ``acx`` is ``cyclic_add(count_ones(A), X)``.
* ``anx`` is ``cyclic_add(48 - highest_bit(A), X)`` with Y receiving the
  normalising shift of A (``alu_shift``).  For A = 0 the reference core leaves
  Y = 0 and adds X unchanged.
* ``apx`` is ``pack(A, X)`` and ``aux`` is ``unpack(A, X)`` exactly as written
  in ``chips/floating.py`` (X is the mask, A the value).
* Y is a 48-bit register.  For the additive ops and ``avx`` a zero result
  writes ``prev_y & ~0xFFFFFFFFFF`` (the high 8 bits of the previous Y) back to
  Y, matching ``normalize_evaluate``'s ``_zero`` helper.  ``arx``, ``acx``,
  ``apx``, ``aux``, ``anx`` force Y = 0.
* Mode bits used: ``R_NORM_DISABLE`` (0x01) disables the leading-zero
  normalisation, ``R_OVF_DISABLE`` (0x20) suppresses the raw overflow flag.
  ``R_ROUND_DISABLE`` (0x02) has no observable effect on A/Y in the reference
  path (rounding only feeds a redundant zero test and the ignored
  ``roundOnOutput`` result), so it is accepted but not modelled as a data path.
* Flags returned are raw block flags.  ``overflow`` is the raw additive
  overflow; the executor's saturation to ``0xFEFFFFFFFFFF`` is *not* part of
  this ALU.  ``zero`` is ``A_out == 0`` and ``negative`` is A bit 40 (the
  mantissa sign the additive branch test uses).

Not modelled: gate delays, fan-out, package pinout, power, BOM quality,
executor writeback/mode update, saturation and guest instruction sequencing.
The netlist is a functional four-state graph, not an electrically qualified
circuit.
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
EXP_BITS = 7
EXP_START = 41
MANT_BITS = 41
MANT42_BITS = 42       # 41-bit signed mantissa sign-extended by one bit
ADD_BITS = 44          # exact intermediate width of the mantissa sum
EXP9_BITS = 9          # signed exponent range used by normalisation
MODE_BITS = 6

R_NORM_DISABLE = 0x01
R_ROUND_DISABLE = 0x02
R_LOG = 0x04
R_MULT = 0x08
R_ADD = 0x10
R_OVF_DISABLE = 0x20

ARITH_OPS = ("a+x", "a-x", "x-a", "amx", "arx", "avx",
             "apx", "aux", "acx", "anx")
ADDITIVE_OPS = ("a+x", "a-x", "x-a", "amx")
FLAG_ORDER = ("overflow", "zero", "negative")

ASSUMPTIONS = (
    "Word = 7-bit exponent (bits 41..47) plus 41-bit two's complement "
    "mantissa (bits 0..40), matching floating.ME.",
    "a+x/a-x/x-a/amx are floating alu_add variants with negate_a/negate_x "
    "selected from the opcode and, for amx, from the mantissa sign bits.",
    "R_NORM_DISABLE and R_OVF_DISABLE are modelled; R_ROUND_DISABLE has no "
    "observable A/Y effect in the reference path and is not a data path.",
    "Zero results restore the high 8 bits of the previous Y, as the reference "
    "_zero helper does.",
    "Flags are raw ALU flags; saturation and mode update belong to the "
    "executor, not to this block.",
)
UNMODELLED = (
    "gate delays, fan-out, pinout, power and package qualification",
    "executor writeback, mode update, saturation and instruction sequencing",
    "multiply/divide (a*x, a/x) and exponent-only (e+x ..) operations",
    "guest OS boot and any physical media",
)


# ── small NAND helpers ────────────────────────────────────────────────────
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


def _shift_right_signed(c, bus, amount, sign):
    """Barrel arithmetic right shifter; out-of-range positions take ``sign``."""
    width = len(bus)
    current = list(bus)
    for stage, select in enumerate(amount):
        step = 1 << stage
        nxt = []
        for bit in range(width):
            source = bit + step
            nxt.append(mux2(c, select, current[bit],
                            current[source] if source < width else sign))
        current = nxt
    return tuple(current)


def _shift_left_zero(c, bus, amount):
    width = len(bus)
    current = list(bus)
    for stage, select in enumerate(amount):
        step = 1 << stage
        nxt = []
        for bit in range(width):
            source = bit - step
            nxt.append(mux2(c, select, current[bit],
                            current[source] if source >= 0 else c.zero))
        current = nxt
    return tuple(current)


def _leading_zeros(c, bus):
    """Return ``(cnt, nonzero)`` for a zero- or positive-valued bus.

    ``cnt`` is the number of leading zero bits of ``bus`` (``len(bus)`` when
    the value is zero) and is wide enough for every non-zero case.
    """
    width = len(bus)
    higher = [c.zero] * width
    above = c.zero
    for bit in range(width - 1, -1, -1):
        higher[bit] = above
        above = or2(c, above, bus[bit])
    nonzero = above
    selects = [and2(c, bus[bit], not1(c, higher[bit]))
               for bit in range(width)]
    cnt_width = (width - 1).bit_length()
    cnt = []
    for bit in range(cnt_width):
        terms = [selects[index] for index in range(width)
                 if ((width - 1 - index) >> bit) & 1]
        cnt.append(_or_tree(c, terms))
    return tuple(cnt), nonzero


def _all_zero(c, bus):
    return not1(c, _or_tree(c, bus))


# ── additive datapath (a+x, a-x, x-a, amx, avx normalisation) ─────────────
def _normalize(c, mant, y40, exp_base, r, prev_y):
    """Gate port of ``floating.normalize_evaluate``.

    ``mant`` is an exact two's complement ``ADD_BITS``-wide mantissa (already
    denormal-corrected), ``y40`` the 40-bit fraction, ``exp_base`` a 9-bit
    signed exponent after the denormal increment.  Returns
    ``(a_out, y_out, overflow, zero, negative)``.
    """
    i0 = and2(c, not1(c, mant[39]), not1(c, mant[40]))
    i3 = and2(c, mant[39], mant[40])
    norm_enabled = not1(c, r[0])
    zero_bits = tuple(c.zero for _ in range(40))

    nb0 = tuple(mant[bit] for bit in range(40))
    nb3 = tuple(not1(c, wire) for wire in nb0)
    nb3y = tuple(not1(c, wire) for wire in y40)
    cnt0, nz0 = _leading_zeros(c, nb0)
    cnt_y, nz_y = _leading_zeros(c, y40)
    cnt3, nz3 = _leading_zeros(c, nb3)
    cnt3y, nz3y = _leading_zeros(c, nb3y)

    nz0_bar, nz_y_bar = not1(c, nz0), not1(c, nz_y)
    nz3_bar, nz3y_bar = not1(c, nz3), not1(c, nz3y)

    code1 = and2(c, norm_enabled,
                 or2(c, and2(c, i0, nz0), and2(c, i3, nz3)))
    code2 = and2(c, norm_enabled, or2(
        c,
        and2(c, and2(c, i0, nz0_bar), nz_y),
        and2(c, and2(c, i3, nz3_bar), nz3y),
    ))
    code3 = and2(c, norm_enabled,
                 and2(c, and2(c, i3, nz3_bar), nz3y_bar))
    code0 = not1(c, _or_tree(c, (code1, code2, code3)))
    zero_c = and2(c, norm_enabled,
                  and2(c, and2(c, i0, nz0_bar), nz_y_bar))

    # Count for the selected normalisation branch.
    cnt_a = tuple(mux2(c, i0, cnt3[bit], cnt0[bit])
                  for bit in range(len(cnt0)))
    cnt_b = tuple(mux2(c, i0, cnt3y[bit], cnt_y[bit])
                  for bit in range(len(cnt0)))
    pick_b = tuple(mux2(c, code2, c.zero, cnt_b[bit])
                   for bit in range(len(cnt0)))
    cnt_sel = tuple(mux2(c, code1, pick_b[bit], cnt_a[bit])
                    for bit in range(len(cnt0)))

    # Both i==0 and i==3 branch A shift the low 40 mantissa bits left by
    # ``cnt``; branch B shifts the low Y bits into the mantissa instead.
    high = []
    low = []
    for bit in range(40):
        high.append(mux2(c, code1, mux2(c, code2, c.zero, y40[bit]),
                         nb0[bit]))
        low.append(mux2(c, code1, c.zero, y40[bit]))
    shifted = _shift_left_zero(c, tuple(low) + tuple(high), cnt_sel)
    mant_low = shifted[40:80]
    next_y_low = shifted[0:40]

    sign_bit = or2(c, and2(c, i3, or2(c, code1, code2)), code3)
    mant_norm = tuple(mant_low) + (sign_bit, c.zero, c.zero, c.zero)
    mant_not_c = _mux_bus(c, code3, mant_norm,
                          zero_bits + (c.one,) + (c.zero,) * 3)
    mant_final = _mux_bus(c, code0, mant_not_c, mant)

    # Exponent: exp_base - (branch dependent count).
    cnt_plus_40, _carry = adder(c, cnt_sel + (c.zero,), _const(c, 40, 7))
    cnt9 = tuple(cnt_sel) + (c.zero, c.zero, c.zero)
    forty9 = tuple(cnt_plus_40) + (c.zero, c.zero)
    sub = tuple(c.zero for _ in range(EXP9_BITS))
    sub = tuple(mux2(c, code2, sub[bit], forty9[bit])
                for bit in range(EXP9_BITS))
    sub = tuple(mux2(c, code1, sub[bit], cnt9[bit])
                for bit in range(EXP9_BITS))
    sub = tuple(mux2(c, code3, sub[bit],
                     c.one if bit in (4, 6) else c.zero)
                for bit in range(EXP9_BITS))
    exp9, _carry = adder(c, exp_base, tuple(not1(c, wire) for wire in sub),
                         c.one)

    zero_result = or2(c, zero_c, exp9[8])
    overflow_raw = and2(c, not1(c, exp9[8]), exp9[7])
    overflow = and2(c, overflow_raw, not1(c, r[5]))
    overflow = and2(c, overflow, not1(c, zero_result))

    value = tuple(exp9[bit - EXP_START] if bit >= EXP_START else mant_final[bit]
                  for bit in range(WORD_BITS))
    a_out = tuple(mux2(c, zero_result, value[bit], c.zero)
                  for bit in range(WORD_BITS))

    zero_bar = or2(c, code2, code3)
    y_sel = tuple(mux2(c, code0, mux2(c, zero_bar, next_y_low[bit], c.zero),
                       y40[bit])
                  for bit in range(40))
    y_out = tuple(mux2(c, zero_result, y_sel[bit], c.zero)
                  for bit in range(40))
    y_out += tuple(mux2(c, zero_result, c.zero, prev_y[40 + bit])
                   for bit in range(8))

    zero_flag = _all_zero(c, a_out)
    negative = a_out[40]
    return a_out, y_out, overflow, zero_flag, negative


def _additive_pipeline(c, a, b, r, prev_y, negate_a, negate_b):
    """Shared ``alu_add`` network for one (negate_a, negate_b) selection."""
    exp_a = tuple(a[EXP_START + bit] for bit in range(EXP_BITS))
    exp_b = tuple(b[EXP_START + bit] for bit in range(EXP_BITS))
    mant_a = tuple(a[bit] for bit in range(MANT_BITS)) + (a[40],)
    mant_b = tuple(b[bit] for bit in range(MANT_BITS)) + (b[40],)

    neg_mant_a = _negate(c, mant_a)
    neg_mant_b = _negate(c, mant_b)
    ma = _mux_bus(c, negate_a, mant_a, neg_mant_a)
    mb = _mux_bus(c, negate_b, mant_b, neg_mant_b)

    # ea - eb in 8-bit two's complement; the sign selects the swap.
    diff8, _carry = adder(c,
                          exp_a + (c.zero,),
                          tuple(not1(c, wire) for wire in exp_b) + (c.one,),
                          c.one)
    swap = diff8[7]
    mag8 = _mux_bus(c, swap, diff8, _negate(c, diff8))
    magnitude = mag8[:7]

    a1 = _mux_bus(c, swap, mb, ma)     # smaller exponent operand
    a2 = _mux_bus(c, swap, ma, mb)
    exp2 = _mux_bus(c, swap, exp_a, exp_b)

    sign = a1[41]
    extended = _sign_extend(a1, 82)
    # Concatenate 40 zero bits below the sign-extended mantissa so that a
    # single arithmetic right shift yields both the aligned mantissa and the
    # 40-bit fraction the reference calls Y.
    concatenated = (c.zero,) * 40 + extended
    shifted = _shift_right_signed(c, concatenated, magnitude, sign)
    aligned = shifted[40:82]
    y_align = shifted[:40]

    total, _carry = adder(c, _sign_extend(aligned, ADD_BITS),
                          _sign_extend(a2, ADD_BITS))
    denormal = xor2(c, total[40], total[41])
    shifted_total = tuple(total[bit + 1] for bit in range(ADD_BITS - 1)) \
        + (total[-1],)
    mant = _mux_bus(c, denormal, total, shifted_total)
    shifted_y = tuple(y_align[bit + 1] for bit in range(39)) + (total[0],)
    fraction = _mux_bus(c, denormal, y_align, shifted_y)

    exp_base, _carry = adder(c, exp2 + (c.zero, c.zero),
                             (denormal,) + tuple(c.zero for _ in range(8)))
    return _normalize(c, mant, fraction, exp_base, r, prev_y)


def _change_sign(c, a, b, r, prev_y):
    """``alu_change_sign``: negate the mantissa when X bit 40 is set."""
    exp_a = tuple(a[EXP_START + bit] for bit in range(EXP_BITS))
    mant_a = tuple(a[bit] for bit in range(MANT_BITS)) + (a[40],)
    mant = _mux_bus(c, b[40], mant_a, _negate(c, mant_a))
    denormal = xor2(c, mant[40], mant[41])
    shifted = tuple(mant[bit + 1] for bit in range(MANT42_BITS - 1)) \
        + (mant[-1],)
    corrected = _mux_bus(c, denormal, mant, shifted)
    exp_base, _carry = adder(c, exp_a + (c.zero, c.zero),
                             (denormal,) + tuple(c.zero for _ in range(8)))
    return _normalize(c, _sign_extend(corrected, ADD_BITS),
                      tuple(c.zero for _ in range(40)), exp_base, r, prev_y)


# ── cyclic-add and logical families ───────────────────────────────────────
def _cyclic_add(c, left, right):
    """48-bit add with an end-around carry (one feedback step, not a loop)."""
    total, carry = adder(c, left, right)
    unit = (carry,) + tuple(c.zero for _ in range(WORD_BITS - 1))
    result, _carry = adder(c, total, unit)
    return result


def _popcount(c, bits):
    """Sum of 48 one-bit values as an adder tree (0..48, six bits)."""
    level = [(bit,) for bit in bits]
    while len(level) > 1:
        following = []
        for index in range(0, len(level) - 1, 2):
            left, right = level[index], level[index + 1]
            width = max(len(left), len(right))
            left = left + (c.zero,) * (width - len(left))
            right = right + (c.zero,) * (width - len(right))
            total, carry = adder(c, left, right)
            following.append(tuple(total) + (carry,))
        if len(level) % 2:
            following.append(level[-1])
        level = following
    return level[0]


def _highest_index(c, bus):
    """One-hot select of the most significant set bit plus a nonzero flag."""
    width = len(bus)
    higher = [c.zero] * width
    above = c.zero
    for bit in range(width - 1, -1, -1):
        higher[bit] = above
        above = or2(c, above, bus[bit])
    selects = [and2(c, bus[bit], not1(c, higher[bit]))
               for bit in range(width)]
    index_width = (width - 1).bit_length()
    index = []
    for bit in range(index_width):
        terms = [selects[position] for position in range(width)
                 if (position >> bit) & 1]
        index.append(_or_tree(c, terms))
    return tuple(index), above


def _pack(c, value, mask):
    """``floating.pack`` as a 48-stage shift/insert network."""
    result = [c.zero] * WORD_BITS
    for bit in range(WORD_BITS):
        shifted = result[1:] + [value[bit]]
        result = [mux2(c, mask[bit], result[index], shifted[index])
                  for index in range(WORD_BITS)]
    return tuple(result)


def _unpack(c, value, mask):
    """``floating.unpack`` as a 48-stage shift/insert network."""
    result = [c.zero] * WORD_BITS
    current = list(value)
    for step in range(WORD_BITS):
        select = mask[WORD_BITS - 1 - step]
        insert = and2(c, select, current[WORD_BITS - 1])
        result = [insert] + result[:WORD_BITS - 1]
        current = [mux2(c, select, current[index],
                        current[index - 1] if index else c.zero)
                   for index in range(WORD_BITS)]
    return tuple(result)


def _anx(c, a, b):
    index, nonzero = _highest_index(c, a)
    # s = 48 - index (mod 64); a==0 leaves s unused because the addend is 0.
    neg_index = _negate(c, index)
    shift, _carry = adder(c, neg_index, _const(c, 48, len(index)))
    shifted = _shift_left_zero(c, a, shift)
    addend = tuple(mux2(c, nonzero, c.zero, shift[bit])
                   for bit in range(len(shift)))
    addend = addend + (c.zero,) * (WORD_BITS - len(addend))
    return _cyclic_add(c, addend, b), shifted


def _arx(c, a, b):
    return _cyclic_add(c, a, b), tuple(c.zero for _ in range(WORD_BITS))


def _acx(c, a, b):
    count = _popcount(c, a)
    if len(count) > WORD_BITS:
        raise AssertionError("Popcount bus exceeds the word width")
    padded = tuple(count) + (c.zero,) * (WORD_BITS - len(count))
    return _cyclic_add(c, padded, b), tuple(c.zero for _ in range(WORD_BITS))


def _apx(c, a, b):
    return _pack(c, a, b), tuple(c.zero for _ in range(WORD_BITS))


def _aux(c, a, b):
    return _unpack(c, a, b), tuple(c.zero for _ in range(WORD_BITS))


# ── public API ────────────────────────────────────────────────────────────
def _entry(a_out, y_out, overflow, zero, negative):
    return {
        "a_out": tuple(a_out),
        "y_out": tuple(y_out),
        "flags": {"overflow": overflow, "zero": zero, "negative": negative},
    }


def build_arith_ops(c, a, b, r, y, names=None):
    """Build every requested arithmetic opcode network on one circuit.

    ``a``, ``b``, ``y`` are 48-bit input buses (LSB first); ``r`` is the 6-bit
    mode bus.  Returns ``{opcode: {"a_out", "y_out", "flags"}}``.  Each opcode
    owns an independent datapath; use :func:`build_arith_opcode` when a single
    shared datapath selected by decoded opcode hits is wanted.
    """
    if len(a) != WORD_BITS or len(b) != WORD_BITS or len(y) != WORD_BITS:
        raise ValueError("a, b and y must be 48-bit buses")
    if len(r) != MODE_BITS:
        raise ValueError("r must be a 6-bit mode bus")
    selected = ARITH_OPS if names is None else tuple(names)
    unknown = [name for name in selected if name not in ARITH_OPS]
    if unknown:
        raise ValueError(f"Unsupported opcode(s): {unknown}")

    result = {}
    sign_a, sign_b = a[40], b[40]
    sign_b_bar = not1(c, sign_b) if "amx" in selected else None
    negate_a = {"a+x": c.zero, "a-x": c.zero, "x-a": c.one}
    negate_b = {"a+x": c.zero, "a-x": c.one, "x-a": c.zero}
    for name in ADDITIVE_OPS:
        if name not in selected:
            continue
        if name == "amx":
            result[name] = _entry(*_additive_pipeline(
                c, a, b, r, y, sign_a, sign_b_bar))
        else:
            result[name] = _entry(*_additive_pipeline(
                c, a, b, r, y, negate_a[name], negate_b[name]))
    if "avx" in selected:
        result["avx"] = _entry(*_change_sign(c, a, b, r, y))
    logical = {
        "arx": _arx,
        "acx": _acx,
        "anx": _anx,
        "apx": _apx,
        "aux": _aux,
    }
    for name, builder in logical.items():
        if name in selected:
            a_bus, y_bus = builder(c, a, b)
            result[name] = _entry(a_bus, y_bus, c.zero,
                                  _all_zero(c, a_bus), a_bus[40])
    return result


def build_arith_opcode(c, op_hits, a, b, r, y):
    """One shared datapath selected by decoded one-hot opcode hit wires.

    Returns ``(a_out, y_out, flags)`` with ``flags`` a dict of the raw
    ``overflow``/``zero``/``negative`` wires.  ``op_hits`` must contain a hit
    wire for every name in :data:`ARITH_OPS`; the caller guarantees at most one
    of them is high for a real instruction.  If none is high the result buses
    are all zero.
    """
    if len(a) != WORD_BITS or len(b) != WORD_BITS or len(y) != WORD_BITS:
        raise ValueError("a, b and y must be 48-bit buses")
    if len(r) != MODE_BITS:
        raise ValueError("r must be a 6-bit mode bus")
    missing = [name for name in ARITH_OPS if name not in op_hits]
    if missing:
        raise ValueError(f"Missing opcode hit wires: {missing}")
    hits = op_hits
    selects = tuple(hits[name] for name in ARITH_OPS)

    sign_a, sign_b = a[40], b[40]
    negate_a = or2(c, hits["x-a"], and2(c, hits["amx"], sign_a))
    negate_b = or2(c, hits["a-x"],
                   and2(c, hits["amx"], not1(c, sign_b)))

    additive = _additive_pipeline(c, a, b, r, y, negate_a, negate_b)
    change_sign = _change_sign(c, a, b, r, y)
    arx = _arx(c, a, b)
    acx = _acx(c, a, b)
    anx = _anx(c, a, b)
    apx = _apx(c, a, b)
    aux = _aux(c, a, b)

    a_buses = (additive[0], additive[0], additive[0], additive[0],
               arx[0], change_sign[0], apx[0], aux[0], acx[0], anx[0])
    y_buses = (additive[1], additive[1], additive[1], additive[1],
               arx[1], change_sign[1], apx[1], aux[1], acx[1], anx[1])
    overflows = (additive[2], additive[2], additive[2], additive[2],
                 c.zero, change_sign[2], c.zero, c.zero, c.zero, c.zero)

    a_out = _onehot_mux_bus(c, selects, a_buses)
    y_out = _onehot_mux_bus(c, selects, y_buses)
    overflow = _onehot_or_mux(c, selects, overflows)
    flags = {
        "overflow": overflow,
        "zero": _all_zero(c, a_out),
        "negative": a_out[40],
    }
    return a_out, y_out, flags


def build_arith_circuit(names=None):
    """Convenience circuit with named A/Y/flag outputs for inspection/tests."""
    circuit = Circuit("besm6-arith-ops")
    a = circuit.input_bus("a", WORD_BITS)
    b = circuit.input_bus("b", WORD_BITS)
    r = circuit.input_bus("r", MODE_BITS)
    y = circuit.input_bus("y", WORD_BITS)
    ops = build_arith_ops(circuit, a, b, r, y, names=names)
    for index, name in enumerate(ARITH_OPS):
        if name not in ops:
            continue
        circuit.output_bus(f"op{index}_a", ops[name]["a_out"])
        circuit.output_bus(f"op{index}_y", ops[name]["y_out"])
        for flag in FLAG_ORDER:
            circuit.output(f"op{index}_{flag}", ops[name]["flags"][flag])
    return circuit, ops


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true",
                        help="print the full gate/package/depth summary")
    parser.add_argument("--opcode", action="store_true",
                        help="report the shared opcode-selected network instead")
    args = parser.parse_args()
    if args.opcode:
        circuit = Circuit("besm6-arith-opcode")
        a = circuit.input_bus("a", WORD_BITS)
        b = circuit.input_bus("b", WORD_BITS)
        r = circuit.input_bus("r", MODE_BITS)
        y = circuit.input_bus("y", WORD_BITS)
        hits = {name: circuit.input(f"hit{index}")
                for index, name in enumerate(ARITH_OPS)}
        a_out, y_out, flags = build_arith_opcode(circuit, hits, a, b, r, y)
        circuit.output_bus("a_out", a_out)
        circuit.output_bus("y_out", y_out)
        for flag, wire in flags.items():
            circuit.output(f"flag_{flag}", wire)
    else:
        circuit, _ops = build_arith_circuit()
    resources = circuit.resources()
    summary = {name: value for name, value in resources.items()
               if name != "loads"}
    summary["opcodes"] = list(ARITH_OPS)
    summary["assumptions"] = list(ASSUMPTIONS)
    summary["unmodelled"] = list(UNMODELLED)
    print(json.dumps(summary, indent=2) if args.json else json.dumps(
        {name: summary[name] for name in
         ("nand_gates", "quad_nand_packages", "max_logic_depth",
          "unused_nand_sections")}, indent=2))


if __name__ == "__main__":
    main()
