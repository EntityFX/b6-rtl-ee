#!/usr/bin/env python3
"""Вентильное (chip-logic) ядро процессора БЭСМ-6.

Текущий демонстрационный тракт (не полная машина):
  * host-сервисы экстракодов есть в соседнем функциональном стенде, но не
    являются целевой аппаратной реализацией; в GateCore они не поддержаны;
  * целевой процессор (регистры, АЛУ, тракт адреса, управление) — из вентильной
    логики: 2И-НЕ, D-триггеры, полные сумматоры, мультиплексоры. АЛУ строится
    из проектных 4-битных срезов (не паспортная схема К584), сумматор — из 9-вентильных полных
    сумматоров, перенос — из вентилей. DFF пока моделирует фиксацию
    поведенчески, без внутренней схемы конкретного корпуса.

Точность проверяется исчерпывающим перебором:
  * XOR (4×2И-НЕ) и полный сумматор (9×2И-НЕ) — по таблице истинности;
  * 4-битный срез АЛУ — против эталонного `k584.K584Slice` на всех входах;
  * 52-битное АЛУ — против эталонных операций (сложение/вычитание/логика).

Запуск:
  python vcore.py --verify      # проверки вентилей/АЛУ
  python vcore.py --demo        # целочисленная программа (10+20+30) на ядре
"""
from __future__ import annotations

import sys
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "tools"))
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "chips"))

from register_map import RegisterBank

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1
MASK52 = (1 << 52) - 1

# Проектные коды АЛУ (как в модуле k584, не паспортная микрокоманда К584).
PASS_A, PASS_B, ADD, SUB, REVSUB, AND, OR, XOR = range(8)


# ── Вентильная библиотека (2И-НЕ — базовый элемент) ─────────────────────────
def NAND(a: int, b: int) -> int:
    return 0 if (a and b) else 1


def NOT(a: int) -> int:
    return NAND(a, a)


def AND2(a: int, b: int) -> int:
    return NOT(NAND(a, b))


def OR2(a: int, b: int) -> int:
    return NAND(NOT(a), NOT(b))


def XOR2(a: int, b: int) -> int:
    """4 × 2И-НЕ."""
    n1 = NAND(a, b)
    n2 = NAND(a, n1)
    n3 = NAND(b, n1)
    return NAND(n2, n3)


def MUX2(s: int, a: int, b: int) -> int:
    """2:1 мультиплексор на 4 NAND: s=0 -> a, s=1 -> b."""
    return NAND(NAND(NOT(s), a), NAND(s, b))


def FULL_ADD(a: int, b: int, cin: int):
    """Полный сумматор на 9 × 2И-НЕ. Возвращает (sum, cout)."""
    n1 = NAND(a, b)
    n2 = NAND(a, n1)
    n3 = NAND(b, n1)
    s1 = NAND(n2, n3)          # a^b
    n4 = NAND(s1, cin)
    n5 = NAND(s1, n4)
    n6 = NAND(cin, n4)
    s = NAND(n5, n6)           # a^b^cin
    cout = NAND(n1, n4)        # (a&b)|(cin&(a^b))
    return s, cout


class DFF:
    """Поведенческая модель фиксации D; NAND-netlist ещё не реализован.

    Число 6 NAND в смете — оценка, не структура этого Python-класса.
    """
    __slots__ = ("q",)

    def __init__(self, q: int = 0):
        self.q = q & 1

    def clock(self, d: int) -> int:
        # Модель защёлкивания по фронту: q <- d.
        self.q = d & 1
        return self.q


class VRegister:
    """Регистр из D-триггеров + входной мультиплексор (load/hold)."""
    __slots__ = ("n", "ff")

    def __init__(self, n: int, value: int = 0):
        self.n = n
        self.ff = [DFF((value >> i) & 1) for i in range(n)]

    @property
    def value(self) -> int:
        v = 0
        for i, f in enumerate(self.ff):
            v |= f.q << i
        return v

    def clock(self, d: int, load: int = 1) -> None:
        for i, f in enumerate(self.ff):
            f.clock(MUX2(load, f.q, (d >> i) & 1))


# ── Проектный 4-битный срез АЛУ (арифметика на вентилях) ────────────────────
def alu_slice(a4: int, b4: int, cin: int, op: int):
    a4 &= 0xF
    b4 &= 0xF
    if op in (ADD, SUB, REVSUB):
        if op == SUB:
            b4 = (~b4) & 0xF
            cin = 1
        elif op == REVSUB:
            a4, b4 = b4, (~a4) & 0xF
            cin = 1
        out = 0
        c = cin
        for i in range(4):
            s, c = FULL_ADD((a4 >> i) & 1, (b4 >> i) & 1, c)
            out |= s << i
        return out & 0xF, c
    if op == PASS_A:
        return a4, 0
    if op == PASS_B:
        return b4, 0
    out = 0
    for i in range(4):
        x = (a4 >> i) & 1
        y = (b4 >> i) & 1
        if op == AND:
            bit = AND2(x, y)
        elif op == OR:
            bit = OR2(x, y)
        elif op == XOR:
            bit = XOR2(x, y)
        else:
            bit = 0
        out |= bit << i
    return out, 0


# ── 52-разрядное АЛУ из 13 срезов (перенос по вентилям) ─────────────────────
N_SLICES = 13


def alu52(a: int, b: int, op: int) -> int:
    a &= MASK52
    b &= MASK52
    if op in (ADD, SUB, REVSUB):
        cin = 0
        if op == SUB:
            b = (~b) & MASK52
            cin = 1
        elif op == REVSUB:
            a, b = b, (~a) & MASK52
            cin = 1
        out = 0
        c = cin
        for i in range(N_SLICES):
            s, c = alu_slice((a >> (4 * i)) & 0xF, (b >> (4 * i)) & 0xF, c, ADD)
            out |= s << (4 * i)
        return out & MASK52
    out = 0
    for i in range(N_SLICES):
        s, _ = alu_slice((a >> (4 * i)) & 0xF, (b >> (4 * i)) & 0xF, 0, op)
        out |= s << (4 * i)
    return out & MASK52


# ── Вентильное ядро: регистры на DFF, АЛУ, целочисленная ISA ────────────────
class GateCore:
    """Целочисленное ядро на вентильной логике (для демонстрации chip-logic).

    Полная мантиссно-порядковая арифметика БЭСМ-6 (выравнивание/нормализация)
    — следующий этап; здесь АЛУ 52-бит работает над целыми словами, что
    достаточно для целочисленных программ и проверки вентильного тракта.
    """

    def __init__(self, memory: list[int], alu_width: int = 52):
        if alu_width not in (1, 2, 4, 8, 16, 52):
            raise ValueError("Unsupported arithmetic path width")
        self.alu_width = alu_width
        self.alu_ticks = 0
        self.datapath = None
        if alu_width != 52:
            # Local import avoids a dependency cycle with the gate primitives.
            from candidate_models import FoldedALU52
            self.datapath = FoldedALU52(alu_width)
        self.registers = RegisterBank(VRegister)
        self.blocks = self.registers.blocks
        self.reg_a = self.registers.register("A")
        self.reg_y = self.registers.register("Y")
        self.reg_k = self.registers.register("K")
        self.reg_m = [self.registers.register(f"M{i}") for i in range(16)]
        self.mem = memory
        self.half = 0
        self.halted = False
        self.mode = 0

    @property
    def half(self):
        return self.registers.register("H").value

    @half.setter
    def half(self, value):
        self.registers.register("H").clock(value)

    @property
    def mode(self):
        return self.registers.register("R").value

    @mode.setter
    def mode(self, value):
        self.registers.register("R").clock(value)

    # A/Y/M/K как свойства
    @property
    def a(self):
        return self.reg_a.value

    @a.setter
    def a(self, v):
        self.reg_a.clock(v & MASK48)

    @property
    def y(self):
        return self.reg_y.value

    @y.setter
    def y(self, v):
        self.reg_y.clock(v & MASK48)

    @property
    def k(self):
        return self.reg_k.value

    @k.setter
    def k(self, v):
        self.reg_k.clock(v & MASK15)

    def getm(self, i):
        return self.reg_m[i].value

    def setm(self, i, v):
        self.reg_m[i].clock(v & MASK15)
        self.reg_m[0].clock(0)

    def read(self, addr):
        addr &= 0x7FFF
        return (self.mem[addr] if addr < len(self.mem) else 0) & MASK48

    def write(self, addr, w):
        addr &= 0x7FFF
        while len(self.mem) <= addr:
            self.mem.append(0)
        self.mem[addr] = w & MASK48

    def compute(self, a, b, op):
        if self.datapath is None:
            self.alu_ticks += 1
            return alu52(a, b, op)
        value = self.datapath.compute(a, b, op)
        self.alu_ticks += self.datapath.cycles
        return value

    def step_half(self, half_word: int):
        import besm6tape as bt
        name, addr, reg, _ = bt.decode_half(half_word)
        eff = (addr + self.getm(reg)) & 0x7FFF
        jump = None
        if name == "stop":
            self.halted = True
        elif name == "xta":
            self.a = self.read(eff)
        elif name == "atx":
            self.write(eff, self.a)
        elif name == "a+x":            # целочисленное сложение через АЛУ
            self.a = self.compute(self.a, self.read(eff), ADD)
        elif name == "a-x":
            self.a = self.compute(self.a, self.read(eff), SUB)
        elif name == "x-a":
            self.a = self.compute(self.a, self.read(eff), REVSUB)
        elif name == "aax":
            self.a = self.compute(self.a, self.read(eff), AND)
        elif name == "aex":
            self.a = self.compute(self.a, self.read(eff), XOR)
        elif name == "aox":
            self.a = self.compute(self.a, self.read(eff), OR)
        elif name == "ati":
            self.setm(eff & 0xF, self.a)
        elif name == "ita":
            self.a = self.getm(eff & 0xF)
        elif name == "j+m":
            k = addr & 0xF
            self.setm(k, self.getm(k) + self.getm(reg))
        elif name == "mtj":
            self.setm(addr & 0xF, self.getm(reg))
        elif name == "vtm":
            self.setm(reg, addr)
        elif name == "utm":
            self.setm(reg, eff)
        elif name == "uj":
            jump = eff
        elif name == "uza":
            if self.a == 0:
                jump = eff
        elif name == "u1a":
            if self.a != 0:
                jump = eff
        elif name == "vzm":
            if self.getm(reg) == 0:
                jump = addr
        elif name == "v1m":
            if self.getm(reg) != 0:
                jump = addr
        elif name == "vlm":
            if self.getm(reg) != 0:
                self.setm(reg, self.getm(reg) + 1)
                jump = addr
        else:
            raise NotImplementedError(f"GateCore: команда {name!r} ещё не реализована на вентилях")
        return jump

    def run(self, base=0, max_halves=100000):
        self.k = base
        self.half = 0
        halves = 0
        while halves < max_halves and not self.halted:
            word = self.read(self.k)
            shift = 24 if self.half == 0 else 0
            hw = (word >> shift) & 0xFFFFFF
            halves += 1
            jump = None
            if hw:
                jump = self.step_half(hw)
            if jump is not None:
                self.k = jump & 0x7FFF
                self.half = 0
            elif self.half == 0:
                self.half = 1
            else:
                self.k = (self.k + 1) & 0x7FFF
                self.half = 0
        return halves


# ── Проверки ────────────────────────────────────────────────────────────────
def verify_primitives():
    for a in (0, 1):
        for b in (0, 1):
            assert NAND(a, b) == (0 if a and b else 1)
            assert XOR2(a, b) == (a ^ b)
            assert AND2(a, b) == (a & b)
            assert OR2(a, b) == (a | b)
            assert MUX2(0, a, b) == a and MUX2(1, a, b) == b
    for a in (0, 1):
        for b in (0, 1):
            for cin in (0, 1):
                s, c = FULL_ADD(a, b, cin)
                assert s == ((a + b + cin) & 1)
                assert c == ((a + b + cin) >> 1)
    print("OK  вентили: 2И-НЕ, NOT, AND, OR, XOR(4), MUX(4), сумматор(9) — перебор")


def verify_alu_slice():
    import k584 as K
    ref = K.K584Slice(0)
    n = 0
    for op in range(8):
        for a in range(16):
            for b in range(16):
                for cin in (0, 1):
                    got = alu_slice(a, b, cin, op)
                    # k584 выполняет SUB/REVSUB через transform(инверсия + cin=1) и ADD
                    if op == SUB:
                        exp = ref.eval(a, (~b) & 0xF, 1, ADD)
                    elif op == REVSUB:
                        exp = ref.eval(b, (~a) & 0xF, 1, ADD)
                    else:
                        exp = ref.eval(a, b, cin, op)
                    if got != exp:
                        raise AssertionError(
                            f"ALU slice op={op} a={a} b={b} cin={cin}: {got} != {exp}")
                    n += 1
    print(f"OK  срез АЛУ 4 бита: {n} комбинаций сверены с k584.K584Slice")


def verify_alu52():
    import random
    rng = random.Random(584)
    for _ in range(2000):
        a = rng.getrandbits(48)
        b = rng.getrandbits(48)
        assert alu52(a, b, ADD) == ((a + b) & MASK52)
        assert alu52(a, b, SUB) == ((a - b) & MASK52)
        assert alu52(a, b, AND) == (a & b)
        assert alu52(a, b, OR) == (a | b)
        assert alu52(a, b, XOR) == (a ^ b)
    print("OK  АЛУ 52 бита: сложение/вычитание/AND/OR/XOR — 2000 векторов")


def demo(alu_width=52):
    """Целочисленная программа на вентильном ядре: 10+20+30 (через цикл)."""
    import transport_compile as TC
    p = TC.Prog()
    # 3 числа по 48-бит (целые), цикл с указателем M1 и счётчиком M2
    p.vtm(3, 2)                 # M2 = 3 (счётчик)
    p.vtm("ARR", 1)             # M1 = адрес массива
    p.xta("ZERO")
    p.label("LOOP")
    p.vzm("DONE", 2)
    p.aplus(0, 1)               # A += mem[M1]
    p.utm(1, 1)                 # M1 += 1
    p.utm(0o77777, 2)           # M2 -= 1
    p.uj("LOOP")
    p.label("DONE")
    p.atx("SUM")
    p.stop()
    p.data("ZERO", 0)
    p.data("SUM", 0)
    p.data_block("ARR", [10, 20, 30])
    words = p.assemble()
    mem = [0] * 32768
    for i, w in enumerate(words):
        mem[TC.BASE + i] = w
    core = GateCore(mem, alu_width=alu_width)
    halves = core.run(base=TC.BASE)
    print(f"демо на вентильном ядре: A={core.a & 0xFFFFFFFF} "
          f"(ожидается 60), SUM={core.read(p.labels['SUM']) & 0xFFFFFFFF}, "
          f"полуслов={halves}, ширина АЛУ={core.alu_width}, шагов АЛУ={core.alu_ticks}")
    assert (core.a & 0xFFFFFFFF) == 60
    assert (core.read(p.labels["SUM"]) & 0xFFFFFFFF) == 60
    print("OK  целочисленная программа исполнена на вентильном ядре (АЛУ из срезов)")


def main():
    import argparse
    ap = argparse.ArgumentParser(description="Вентильное ядро БЭСМ-6")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--alu-width", type=int, choices=(1, 2, 4, 8, 16, 52), default=52,
                    help="ширина переиспользуемого тракта; полный результат всегда 52 бита")
    args = ap.parse_args()
    if args.all or args.verify:
        verify_primitives()
        verify_alu_slice()
        verify_alu52()
    if args.all or args.demo:
        demo(args.alu_width)


if __name__ == "__main__":
    main()
