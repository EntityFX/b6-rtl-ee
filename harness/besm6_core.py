#!/usr/bin/env python3
"""Точный порт функционального ядра БЭСМ-6 из C#-эталона besm6.net.

Источник (не из сканов):
  src/Besm6.Architecture/Numerics/MantissaExponent.cs
  src/Besm6.Architecture/Machine/ArchitectureConstants.cs
  src/Besm6.Architecture/State/RFlags.cs
  src/Besm6.Processor/Arithmetic/{AdditiveOperations,MultiplicativeOperations,
      ShiftOperations,LogicalArithmeticOperations,NormalizationAndRounding,
      ProcessorBitOperations}.cs
  src/Besm6.Processor/Execution/{MemoryInstructionExecutor.*,
      IndexInstructionExecutor,ControlInstructionExecutor,ExtracodeInstructionExecutor}.cs

Модуль реализует полный набор команд (000–077 + длинные) и АЛУ с мантиссой
41 бит и порядком, нормализацией и округлением. Используется как семантическое
ядро чиповой модели (k584.ChipCPU) и функциональной ISA (harness.execute).

Отличие от C#: переполнение не бросает исключение, а насыщает слово и
выставляет флаг (как в текущем стенде, чтобы работал ifovfl-пример).
"""
from __future__ import annotations

MASK48 = (1 << 48) - 1
BIT40 = 1 << 39
BIT41 = 1 << 40
BIT42 = 1 << 41
BIT48 = 1 << 47
BITS40 = (1 << 40) - 1
BITS41 = (1 << 41) - 1
BITS42 = (1 << 42) - 1
BITS48 = (1 << 48) - 1
SATURATE = 0xFEFFFFFFFFFF

# RFlags
R_NORM_DISABLE = 0x01
R_ROUND_DISABLE = 0x02
R_LOG = 0x04
R_MULT = 0x08
R_ADD = 0x10
R_OVF_DISABLE = 0x20


def _sign_extend(v: int, bits: int) -> int:
    v &= (1 << bits) - 1
    if v & (1 << (bits - 1)):
        v -= 1 << bits
    return v


def _highest_bit(value: int) -> int:
    return value.bit_length() - 1 if value else -1


class ME:
    """MantissaExponent (порт). Mantissa — знаковое 41-битное расширение."""
    __slots__ = ("exponent", "mantissa")

    def __init__(self, word: int = 0):
        word &= MASK48
        self.exponent = (word >> 41) & 0x7F
        self.mantissa = _sign_extend(word & BITS41, 41)

    def negate(self):
        self.mantissa = -self.mantissa

    def is_negative(self) -> bool:
        return bool(self.mantissa & BIT42)

    def is_denormal(self) -> bool:
        return (((self.mantissa >> 40) ^ (self.mantissa >> 41)) & 1) != 0

    def normalize_right(self):
        self.mantissa >>= 1
        self.exponent += 1

    def multiply(self, x: int) -> int:
        """Умножение мантиссы на знаковое 41-битное x; возвращает младшие 40 бит."""
        negative = 0
        if self.mantissa < 0:
            self.mantissa = -self.mantissa
            negative ^= 1
        if x < 0:
            x = -x
            negative ^= 1
        a = x >> 20
        b = x & 0xFFFFF
        mr = self.mantissa * b
        self.mantissa *= a
        mr += (self.mantissa & 0xFFFFF) << 20
        self.mantissa >>= 20
        self.mantissa += mr >> 40
        mr &= BITS40
        if negative:
            self.mantissa = ~self.mantissa
            mr ^= BITS40
            mr += 1
            self.mantissa += mr >> 40
            mr &= BITS40
        return mr


def normalize_evaluate(a: ME, y: int, round_flag: bool, r: int, prev_y: int):
    """Порт NormalizationAndRounding.Evaluate. Возвращает (A, Y, roundOnOutput, overflow)."""
    y &= BITS48
    rr = 0
    if not (r & R_NORM_DISABLE):
        i = (a.mantissa >> 39) & 3
        if i == 0:
            nb = a.mantissa & BITS40
            if nb != 0:
                cnt = 39 - _highest_bit(nb)
                nb <<= cnt
                rr = (y >> (40 - cnt)) & BITS40
                a.mantissa = nb | rr
                y = (y << cnt) & BITS48
                a.exponent -= cnt
            else:
                nb = y & BITS40
                if nb != 0:
                    cnt = 39 - _highest_bit(nb)
                    rr = y
                    nb <<= cnt
                    a.mantissa = nb
                    y = 0
                    a.exponent -= 40 + cnt
                else:
                    return _zero(prev_y)
        elif i == 3:
            nb = ~a.mantissa & BITS40
            if nb != 0:
                cnt = 39 - _highest_bit(nb)
                nb = (nb << cnt) | ((1 << cnt) - 1)
                rr = (y >> (40 - cnt)) & BITS40
                a.mantissa = BIT41 | (~nb & BITS40) | rr
                y = (y << cnt) & BITS48
                a.exponent -= cnt
            else:
                nb = ~y & BITS40
                if nb != 0:
                    cnt = 39 - _highest_bit(nb)
                    rr = y
                    nb = (nb << cnt) | ((1 << cnt) - 1)
                    a.mantissa = BIT41 | (~nb & BITS40)
                    y = 0
                    a.exponent -= 40 + cnt
                else:
                    rr = 1
                    a.mantissa = BIT41
                    y = 0
                    a.exponent -= 80
        if rr != 0:
            round_flag = False

    if (a.exponent & 0x8000) != 0:
        return _zero(prev_y)

    round_on_output = (r & R_ROUND_DISABLE) == 0 and round_flag
    unrounded = a.mantissa
    if round_on_output:
        a.mantissa |= 1
    if a.mantissa == 0 and (r & R_NORM_DISABLE) == 0:
        return _zero(prev_y)

    A = (((a.exponent & 0x7F) << 41) | (unrounded & BITS41)) & MASK48
    Y = y & BITS40
    overflow = (a.exponent & 0x80) != 0 and (r & R_OVF_DISABLE) == 0
    return A, Y, round_on_output, overflow


def _zero(prev_y: int):
    return 0, (prev_y & ~BITS40) & MASK48, False, False


def alu_add(acc: int, val: int, negate_a: bool, negate_val: bool, r: int, prev_y: int):
    a = ME(acc)
    word = ME(val)
    if not negate_a:
        if negate_val:
            word.negate()
    else:
        if not negate_val:
            a.negate()
        else:
            if a.is_negative():
                a.negate()
            if not word.is_negative():
                word.negate()
    diff = a.exponent - word.exponent
    if diff < 0:
        diff = -diff
        a1, a2 = a, word
    else:
        a1, a2 = word, a
    y = 0
    neg = a1.is_negative()
    round_flag = False
    if diff == 0:
        pass
    elif diff <= 40:
        y = ((a1.mantissa << (40 - diff)) & BITS40) & MASK48
        round_flag = y != 0
        a1.mantissa = ((a1.mantissa >> diff) | ((-1 << (40 - diff)) if neg else 0)) & BITS42
    elif diff <= 80:
        d2 = diff - 40
        round_flag = a1.mantissa != 0
        y = (((a1.mantissa >> d2) | ((-1 << (40 - d2)) if neg else 0)) & BITS40) & MASK48
        a1.mantissa = BITS42 if neg else 0
    else:
        round_flag = a1.mantissa != 0
        if neg:
            y = BITS40
            a1.mantissa = BITS42
        else:
            y = 0
            a1.mantissa = 0
    a.exponent = a2.exponent
    a.mantissa = a1.mantissa + a2.mantissa
    if a.is_denormal():
        round_flag |= (a.mantissa & 1) != 0
        y = (y >> 1) | ((a.mantissa & 1) << 39)
        a.normalize_right()
    return normalize_evaluate(a, y, round_flag, r, prev_y)


def alu_add_exponent(acc: int, val: int, r: int, prev_y: int):
    a = ME(acc)
    a.exponent = (a.exponent + val) & 0xFFFFFFFF
    return normalize_evaluate(a, 0, False, r, prev_y)


def alu_change_sign(acc: int, negate_a: bool, r: int, prev_y: int):
    a = ME(acc)
    if negate_a:
        a.negate()
        if a.is_denormal():
            a.normalize_right()
    return normalize_evaluate(a, 0, False, r, prev_y)


def alu_multiply(acc: int, val: int, r: int, prev_y: int):
    if acc == 0 or val == 0:
        return 0, (prev_y & ~BITS40) & MASK48, False, False
    a = ME(acc)
    word = ME(val)
    y = a.multiply(word.mantissa)
    a.exponent = (a.exponent + word.exponent - 64) & 0xFFFFFFFF
    if a.is_denormal():
        a.normalize_right()
    return normalize_evaluate(a, y, y != 0, r, prev_y)


def nr_div(n: ME, d: ME) -> ME:
    quot = ME(0)
    if d.mantissa == BIT40:
        quot.mantissa = n.mantissa
        quot.exponent = (n.exponent - d.exponent + 64 + 1) & 0xFFFFFFFF
        return quot
    n.mantissa <<= 1
    d.mantissa <<= 1
    if abs(n.mantissa) >= abs(d.mantissa):
        n.normalize_right()
    quot.exponent = (n.exponent - d.exponent + 64) & 0xFFFFFFFF
    remainder = n.mantissa
    divisor = d.mantissa
    quotient = 0
    bitmask = BIT40
    while bitmask > 0:
        if remainder == 0:
            break
        if ((remainder + BIT40 - 1) & 0xFFFFFFFFFFFFFFFF) < (2 * BIT40 - 1):
            remainder *= 2
        elif (remainder ^ divisor) >= 0:
            quotient += bitmask
            remainder = remainder * 2 - divisor
        else:
            quotient -= bitmask
            remainder = remainder * 2 + divisor
        bitmask >>= 1
    quot.mantissa = quotient
    return quot


def alu_divide(acc: int, val: int, r: int, prev_y: int):
    if ((val ^ (val << 1)) & BIT41) == 0:
        # деление на ноль — вернуть ноль (без исключения)
        return 0, 0, False, False
    dividend = ME(acc)
    divisor = ME(val)
    a = nr_div(dividend, divisor)
    return normalize_evaluate(a, 0, False, r, prev_y)


def alu_shift(acc: int, y_reg: int, nbits: int):
    """Порт ShiftOperations.Shift. Возвращает (A, Y)."""
    y = 0
    if nbits > 0:
        if nbits < 48:
            y = (acc << (48 - nbits)) & BITS48
            acc = acc >> nbits
        else:
            y = acc >> (nbits - 48)
            acc = 0
    elif nbits < 0:
        n = -nbits
        if n < 48:
            y = acc >> (48 - n)
            acc = (acc << n) & BITS48
        else:
            y = (acc << (n - 48)) & BITS48
            acc = 0
    else:
        y = 0
    return acc & BITS48, y & BITS48


def besm6_highest_bit(val: int) -> int:
    """Match C# ProcessorBitOperations.Besm6HighestBit (BESM bit numbering)."""
    val &= BITS48
    return 48 if val == 0 else 49 - val.bit_length()


def besm6_count_ones(word: int) -> int:
    return bin(word & BITS48).count("1")


def pack(val: int, mask: int) -> int:
    result = 0
    while mask != 0:
        if mask & 1:
            result >>= 1
            if val & 1:
                result |= BIT48
        mask >>= 1
        val >>= 1
    return result & BITS48


def unpack(val: int, mask: int) -> int:
    result = 0
    for _ in range(48):
        result <<= 1
        if mask & BIT48:
            if val & BIT48:
                result |= 1
            val <<= 1
        mask <<= 1
    return result & BITS48


def cyclic_add(a: int, b: int) -> int:
    result = (a + b) & 0xFFFFFFFFFFFFFFFF
    if result & (1 << 48):
        result = (result + 1) & BITS48
    return result & BITS48


def is_additive(r: int) -> bool:
    return (r & R_ADD) != 0


def is_multiplicative(r: int) -> bool:
    return (r & R_MULT) != 0


def is_logical(r: int) -> bool:
    return (r & R_LOG) != 0


def set_mode(r: int, bit: int) -> int:
    return (r & ~(R_LOG | R_MULT | R_ADD)) | bit


def branch_zero(r: int, a: int) -> bool:
    """УЗА: переход «по нулю» с учётом режима (порт ControlInstructionExecutor)."""
    if is_additive(r):
        return (a & BIT41) == 0
    if is_multiplicative(r):
        return (a & BIT48) != 0
    if is_logical(r):
        return a == 0
    return False


def branch_one(r: int, a: int) -> bool:
    """У1А."""
    if is_additive(r):
        return (a & BIT41) != 0
    if is_multiplicative(r):
        return (a & BIT48) == 0
    if is_logical(r):
        return a != 0
    return False


# ── Полный диспетчер команд ────────────────────────────────────────────────
def _import_bt():
    import sys
    from pathlib import Path
    tools = Path(__file__).resolve().parents[1] / "tools"
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    import besm6tape as bt
    return bt


class StepResult:
    __slots__ = ("jump", "halted", "overflow")

    def __init__(self, jump=None, halted=False, overflow=False):
        self.jump = jump
        self.halted = halted
        self.overflow = overflow


def execute_half(state, half, read, write, extracode=None) -> StepResult:
    """Исполнить полуслово с семантикой C#-эталона.

    state: объект с изменяемыми полями a, y, mode(R), m[16].
    read(addr)->word, write(addr,word) — доступ к памяти.
    extracode(name, eff)->None|jump — host-сервис экстракодов.
    Устанавливает state.a/y/mode (m — списком на месте), возвращает StepResult.
    """
    bt = _import_bt()
    name, addr, reg, _ = bt.decode_half(half & 0xFFFFFF)
    m = state.m
    a = state.a & MASK48
    y = state.y & MASK48
    r = state.mode & 0x3F
    eff = (addr + m[reg]) & 0x7FFF
    jump = None
    halted = False
    ovf = False

    def pop():
        m[15] = (m[15] - 1) & 0x7FFF
        return read(m[15])

    def push(v):
        write(m[15], v & MASK48)
        m[15] = (m[15] + 1) & 0x7FFF

    def apply(arith):
        nonlocal a, y, ovf
        A, Y, _rd, o = arith
        if o:
            a = SATURATE
            ovf = True
        else:
            a, y = A, Y

    if name.startswith("*"):
        m[14] = eff
        if extracode is not None:
            jump = extracode(name, eff)
        # host-сервис мог изменить A/Y/R — перечитываем, чтобы не затереть.
        a = getattr(state, "a", a) & MASK48
        y = getattr(state, "y", y) & MASK48
        r = getattr(state, "mode", r) & 0x3F
    elif name == "stop":
        halted = True
    elif name in ("atx",):
        write(eff, a)
        if addr == 0 and reg == 15:
            m[15] = (m[15] + 1) & 0x7FFF
    elif name == "stx":
        write(eff, a)
        a = pop()
        r = set_mode(r, R_LOG)
    elif name == "xts":
        o15 = m[15]
        write(o15, a)
        m[15] = (m[15] + 1) & 0x7FFF
        a = read((addr + m[reg]) & 0x7FFF)
        r = set_mode(r, R_LOG)
    elif name == "xta":
        a = read(eff); r = set_mode(r, R_LOG)
    elif name == "a+x":
        apply(alu_add(a, read(eff), False, False, r, y)); r = set_mode(r, R_ADD)
    elif name == "a-x":
        apply(alu_add(a, read(eff), False, True, r, y)); r = set_mode(r, R_ADD)
    elif name == "x-a":
        apply(alu_add(a, read(eff), True, False, r, y)); r = set_mode(r, R_ADD)
    elif name == "amx":
        apply(alu_add(a, read(eff), True, True, r, y)); r = set_mode(r, R_ADD)
    elif name == "a*x":
        apply(alu_multiply(a, read(eff), r, y)); r = set_mode(r, R_MULT)
    elif name == "a/x":
        apply(alu_divide(a, read(eff), r, y)); r = set_mode(r, R_MULT)
    elif name == "avx":
        apply(alu_change_sign(a, (read(eff) >> 40) & 1, r, y)); r = set_mode(r, R_ADD)
    elif name == "aax":
        a &= read(eff); y = 0; r = set_mode(r, R_LOG)
    elif name == "aex":
        y = a; a ^= read(eff); r = set_mode(r, R_LOG)
    elif name == "aox":
        a |= read(eff); y = 0; r = set_mode(r, R_LOG)
    elif name == "arx":
        a = cyclic_add(a, read(eff)); y = 0; r = set_mode(r, R_MULT)
    elif name == "apx":
        a = pack(a, read(eff)); y = 0; r = set_mode(r, R_LOG)
    elif name == "aux":
        a = unpack(a, read(eff)); y = 0; r = set_mode(r, R_LOG)
    elif name == "acx":
        a = cyclic_add(besm6_count_ones(a), read(eff)); y = 0; r = set_mode(r, R_LOG)
    elif name == "anx":
        w = read(eff)
        if a != 0:
            bit = besm6_highest_bit(a)
            a, y = alu_shift(a, y, 48 - bit)
            a = bit
        else:
            y = 0
        a = cyclic_add(a, w); r = set_mode(r, R_LOG)
    elif name == "e+x":
        apply(alu_add_exponent(a, (read(eff) >> 41) & 0x7F, r, y))
    elif name == "e-x":
        apply(alu_add_exponent(a, -((read(eff) >> 41) & 0x7F), r, y))
    elif name == "e+n":
        apply(alu_add_exponent(a, addr & 0x7F, r, y))
    elif name == "e-n":
        apply(alu_add_exponent(a, -(addr & 0x7F), r, y))
    elif name == "asx":
        a, y = alu_shift(a, y, ((read(eff) >> 41) & 0x7F) - 64); r = set_mode(r, R_LOG)
    elif name == "asn":
        a, y = alu_shift(a, y, (eff & 0x7F) - 64); r = set_mode(r, R_LOG)
    elif name == "xtr":
        r = (read(eff) >> 41) & 0x3F
    elif name == "ntr":
        r = addr & 0x3F
    elif name == "rte":
        a = ((r & eff & 0x7F) << 41) & MASK48; r = set_mode(r, R_LOG)
    elif name == "yta":
        if is_logical(r):
            a = y
        else:
            saved_y = y
            a = (a & ~BITS41) | (y & BITS40)
            A, Y, _rd, o = alu_add_exponent(a, (eff & 0x7F) - 64, r, y)
            a = SATURATE if o else A
            y = saved_y
    elif name == "wtc":
        jump = read(eff) & 0x7FFF
    elif name == "utc":
        jump = eff
    elif name == "vtm":
        m[reg] = addr; m[0] = 0
    elif name == "utm":
        m[reg] = eff; m[0] = 0
    elif name == "uza":
        y = a
        if branch_zero(r, a):
            jump = eff
    elif name == "u1a":
        y = a
        if branch_one(r, a):
            jump = eff
    elif name == "uj":
        jump = eff
    elif name == "vjm":
        m[reg] = (state.pc + (1 if state.half else 0)) & 0x7FFF; m[0] = 0
        jump = addr
    elif name == "vzm":
        if m[reg] == 0:
            jump = addr
    elif name == "v1m":
        if m[reg] != 0:
            jump = addr
    elif name == "*36":
        if m[reg] == 0:
            jump = addr
    elif name == "vlm":
        if m[reg] != 0:
            m[reg] = (m[reg] + 1) & 0x7FFF
            jump = addr
    elif name == "ati":
        m[eff & 0xF] = a & 0x7FFF; m[0] = 0
    elif name == "ita":
        a = m[eff & 0xF]; r = set_mode(r, R_LOG)
    elif name == "its":
        push(a); a = m[eff & 0xF]; r = set_mode(r, R_LOG)
    elif name == "sti":
        target = eff & 0xF
        address = pop() if target != 15 else a
        word = read(address & 0x7FFF)
        a = word
        m[target] = address & 0x7FFF; m[0] = 0
        r = set_mode(r, R_LOG)
    elif name == "mtj":
        m[addr & 0xF] = m[reg]; m[0] = 0
    elif name == "j+m":
        k = addr & 0xF
        m[k] = (m[k] + m[reg]) & 0x7FFF; m[0] = 0
    elif name in ("mod", "ext", "*33", "*46", "*47", "ij"):
        halted = True  # нелегальные команды в C# бросают исключение
    else:
        pass  # неизвестная — игнор

    state.a = a & MASK48
    state.y = y & MASK48
    state.mode = r & 0x3F
    return StepResult(jump, halted, ovf)


# Опкоды, реализованные явными ветвями (остальные «*NN» — экстракоды через host).
HANDLED_OPS = {
    "atx", "stx", "xts", "xta", "a+x", "a-x", "x-a", "amx", "a*x", "a/x", "avx",
    "aax", "aex", "aox", "arx", "apx", "aux", "acx", "anx",
    "e+x", "e-x", "e+n", "e-n", "asx", "asn", "xtr", "ntr", "rte", "yta",
    "wtc", "utc", "vtm", "utm", "uza", "u1a", "uj", "vjm", "vzm", "v1m",
    "*36", "vlm", "ati", "ita", "its", "sti", "mtj", "j+m",
    "mod", "ext", "*33", "*46", "*47", "ij", "stop",
}
