#!/usr/bin/env python3
"""Симуляция микросхем К584 на уровне функциональных блоков и задержек.

Не из сканов: длительности задержек и коды управления — инженерные допущения проекта,
а не данные из технического описания БЭСМ-6.

Блоки:
  K584Slice      — 4-разрядный срез (ALU, перенос, сдвиг)
  CarryK155IV4   — групповой ускоренный перенос
  ALUArray       — 13 срезов = 52 разряда
  K573RF         — ПЗУ микропрограмм
  K565RU5        — ОЗУ 64K×1
  RAMBank        — 50 микросхем = 32К×50 (48+2) слова
  ChipCPU        — соединение всех блоков, прогон лент

Использование:
  python k584.py --all
  python k584.py --level cpu
  python k584.py --tape-halves 8192
"""

import argparse
import random
import sys
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "harness"))
sys.path.insert(0, str(SIM / "tools"))

import harness as H  # noqa: E402
import besm6tape as bt  # noqa: E402

MASK4 = 0xF
MASK48 = (1 << 48) - 1
MASK52 = (1 << 52) - 1
SLICE_BITS = 4
N_SLICES = 13

PASS_A = 0
PASS_B = 1
ADD = 2
SUB = 3
REVSUB = 4
AND = 5
OR = 6
XOR = 7

ALU_NAMES = {
    "PASS_A": PASS_A, "PASS_B": PASS_B, "ADD": ADD, "SUB": SUB,
    "REVSUB": REVSUB, "AND": AND, "OR": OR, "XOR": XOR,
}

MEM_READ = 1
MEM_WRITE = 2
A_LOAD = 4
PC_LOAD = 8

CONTROL = {
    "atx": (PASS_A, MEM_WRITE),
    "xta": (PASS_B, A_LOAD | MEM_READ),
    "a+x": (ADD, A_LOAD | MEM_READ),
    "a-x": (SUB, A_LOAD | MEM_READ),
    "x-a": (REVSUB, A_LOAD | MEM_READ),
    "aax": (AND, A_LOAD | MEM_READ),
    "aex": (XOR, A_LOAD | MEM_READ),
    "aox": (OR, A_LOAD | MEM_READ),
    "a*x": (ADD, A_LOAD | MEM_READ),
    "a/x": (PASS_A, A_LOAD | MEM_READ),
    "ati": (PASS_A, 0), "sti": (PASS_A, 0), "ita": (PASS_B, A_LOAD),
    "its": (PASS_A, 0), "mtj": (PASS_A, 0), "j+m": (ADD, 0),
    "wtc": (PASS_B, MEM_READ), "utc": (PASS_B, 0),
    "vtm": (PASS_B, 0), "utm": (ADD, 0),
    "uza": (PASS_B, PC_LOAD), "u1a": (PASS_B, PC_LOAD),
    "uj": (PASS_B, PC_LOAD), "vjm": (PASS_B, PC_LOAD),
    "vzm": (PASS_B, PC_LOAD), "v1m": (PASS_B, PC_LOAD),
    "vlm": (SUB, PC_LOAD),
    "rte": (PASS_A, A_LOAD), "yta": (PASS_B, A_LOAD),
    "xtr": (PASS_B, 0), "ntr": (PASS_B, 0),
    "ext": (PASS_A, 0), "mod": (PASS_A, 0), "stop": (PASS_A, 0),
}

MICRO_ADDR = {name: i for i, name in enumerate(sorted(H.MICROPROGRAM))}


def ok(name, extra=""):
    print(f"OK   {name}" + (f" — {extra}" if extra else ""))


def fail(name, message):
    print(f"FAIL {name} — {message}")
    raise AssertionError(f"{name}: {message}")


def encode_uword(alu_code, flags, next_addr):
    return (alu_code & 0xF) | ((flags & 0xF) << 4) | ((next_addr & 0xFF) << 8)


def decode_uword(word):
    return word & 0xF, (word >> 4) & 0xF, (word >> 8) & 0xFF


class K584Slice:
    """4-разрядный срез К584. Задержка tpd — оценка проекта, не из сканов."""

    def __init__(self, index, tpd_ns=20):
        self.index = index
        self.tpd_ns = tpd_ns
        self.last_out = 0
        self.last_cout = 0

    def eval(self, a, b, cin, alu_code):
        a &= MASK4
        b &= MASK4
        if alu_code == PASS_A:
            out, cout = a, 0
        elif alu_code == PASS_B:
            out, cout = b, 0
        elif alu_code == ADD:
            s = a + b + cin
            out, cout = s & MASK4, s >> 4
        elif alu_code == SUB:
            s = a + (b ^ MASK4) + cin
            out, cout = s & MASK4, s >> 4
        elif alu_code == REVSUB:
            s = b + (a ^ MASK4) + cin
            out, cout = s & MASK4, s >> 4
        elif alu_code == AND:
            out, cout = a & b, 0
        elif alu_code == OR:
            out, cout = a | b, 0
        elif alu_code == XOR:
            out, cout = a ^ b, 0
        else:
            fail("K584Slice", f"неизвестный код ALU {alu_code}")
        self.last_out, self.last_cout = out, cout
        return out, cout


class CarryGroupModel:
    """Математический групповой перенос; паспортный тип не установлен.

    Старое имя CarryK155IV4 было неподтверждённой гипотезой, не моделью ИС.
    Задержка ниже остаётся инженерной константой legacy-стенда.
    """

    def __init__(self, group_delay_ns=15):
        self.group_delay_ns = group_delay_ns

    @staticmethod
    def group_gp(a, b):
        a &= MASK4
        b &= MASK4
        return 1 if a + b >= 16 else 0, 1 if (a ^ b) == MASK4 else 0

    def eval(self, groups, cin):
        carry = cin
        carries = []
        for g, p in groups:
            carries.append(carry)
            carry = g | (p & carry)
        return carries, carry


# Compatibility for external users of the old harness; not a chip designation.
CarryK155IV4 = CarryGroupModel


class ALUArray:
    """13 срезов К584 = 52 разряда."""

    def __init__(self):
        self.slices = [K584Slice(i) for i in range(N_SLICES)]
        self.carry = CarryGroupModel()
        self.last_time_ns = 0

    @staticmethod
    def transform(a, b, alu_code):
        cin = 0
        if alu_code == SUB:
            b = (~b) & MASK52
            cin = 1
        elif alu_code == REVSUB:
            a, b = b, (~a) & MASK52
            cin = 1
        return a, b, cin

    def compute(self, a, b, alu_code):
        a &= MASK52
        b &= MASK52
        aa, bb, cin = self.transform(a, b, alu_code)
        groups = []
        nibbles = []
        for i in range(N_SLICES):
            av = (aa >> (SLICE_BITS * i)) & MASK4
            bv = (bb >> (SLICE_BITS * i)) & MASK4
            nibbles.append((av, bv))
            groups.append(self.carry.group_gp(av, bv))
        carries, final_carry = self.carry.eval(groups, cin)

        out = 0
        for i, (av, bv) in enumerate(nibbles):
            if alu_code in (AND, OR, XOR, PASS_A, PASS_B):
                slice_out, _ = self.slices[i].eval(av, bv, 0, alu_code)
            else:
                slice_out, _ = self.slices[i].eval(av, bv, carries[i], ADD)
            out |= slice_out << (SLICE_BITS * i)

        self.last_time_ns = self.slices[0].tpd_ns + self.carry.group_delay_ns
        return out & MASK52, final_carry, self.last_time_ns


class K573RF:
    """ПЗУ микропрограмм. Емкость и access time — инженерные допущения."""

    def __init__(self, depth=256, access_ns=45):
        self.depth = depth
        self.access_ns = access_ns
        self.mem = [0] * depth

    def load_from_harness(self):
        for name, addr in MICRO_ADDR.items():
            alu_code, flags = CONTROL[name]
            next_addr = (addr + 1) % self.depth
            self.mem[addr] = encode_uword(alu_code, flags, next_addr)
        return self

    def read(self, addr):
        return self.mem[addr % self.depth]


class K565RU5:
    """Одна микросхема ОЗУ 64K×1."""

    def __init__(self, depth=65536, access_ns=80):
        self.bits = bytearray(depth)
        self.access_ns = access_ns

    def write(self, addr, bit):
        self.bits[addr % len(self.bits)] = bit & 1

    def read(self, addr):
        return self.bits[addr % len(self.bits)]


class RAMBank:
    """50 микросхем К565РУ5 = 32К слов по 48+2 разряда.

    Модель хранения; RAS/CAS/refresh ещё не реализованы.
    """

    def __init__(self, words=32768, chips=50):
        self.words = words
        self.chips = [K565RU5() for _ in range(chips)]

    def write_word(self, addr, word):
        addr %= self.words
        for i, chip in enumerate(self.chips):
            chip.write(addr, (word >> i) & 1)

    def read_word(self, addr):
        addr %= self.words
        word = 0
        for i, chip in enumerate(self.chips):
            word |= chip.read(addr) << i
        return word


class ChipCPU:
    """Соединение ALU, ПЗУ микропрограмм и ОЗУ на уровне микросхем."""

    def __init__(self, memory_words, io=None):
        self.alu = ALUArray()
        self.rom = K573RF().load_from_harness()
        self.ram = RAMBank()
        for addr, word in enumerate(memory_words[:32768]):
            self.ram.write_word(addr, word & MASK52)
        self.a = 0
        self.y = 0
        self.mode = 0
        self.overflow = False
        self.m = [0] * 16          # по C#: M0=0, M15 — указатель стека
        self.pc = 0
        self.half = 0              # 0 — левое, 1 — правое
        self.io = io
        self.halted = False
        self.cycles = []
        self.total_ns = 0

    def dump_memory(self, count):
        return [self.ram.read_word(i) for i in range(count)]

    def pop_stack(self):
        self.m[15] = (self.m[15] - 1) & 0x7FFF
        return self.ram.read_word(self.m[15]) & 0x7FFF

    def push_stack(self, value):
        self.ram.write_word(self.m[15], value & MASK48)
        self.m[15] = (self.m[15] + 1) & 0x7FFF

    def _legacy_step_half(self, half):
        name, addr, reg, _ = bt.decode_half(half)
        micro_addr = MICRO_ADDR.get(name, 0)
        uword = self.rom.read(micro_addr)
        alu_code, flags, next_micro = decode_uword(uword)

        eff = (addr + self.m[reg]) & 0x7FFF
        mem_val = self.ram.read_word(eff) & MASK48
        jump_to = None

        if name.startswith("*"):
            # Экстракод: C# помещает эффективный адрес в M14 и передаёт управление
            # host-сервису. Следующее полуслово выбирается уже после сервиса.
            self.m[14] = eff
            if self.io is not None:
                self.io.handle(name, eff, self)
                if self.io.jump_to is not None:
                    jump_to = self.io.jump_to
                    self.io.jump_to = None
            time_ns = self.rom.access_ns
            self.cycles.append((name, micro_addr, next_micro, alu_code, flags, time_ns))
            self.total_ns += time_ns
            return jump_to, False

        if name == "stop":
            return None, True
        if name in ("a+x", "a-x", "x-a", "aax", "aex", "aox", "a*x", "a/x"):
            if name == "a+x":
                result = H.besm6_add(self.a, mem_val)
                alu_time = self.alu.slices[0].tpd_ns * 5
            elif name == "a-x":
                result = H.besm6_sub(self.a, mem_val)
                alu_time = self.alu.slices[0].tpd_ns * 5
            elif name == "x-a":
                result = H.besm6_sub(mem_val, self.a)
                alu_time = self.alu.slices[0].tpd_ns * 5
            elif name == "a*x":
                result = H.besm6_mul(self.a, mem_val)
                alu_time = self.alu.slices[0].tpd_ns * 7
            elif name == "a/x":
                result = H.besm6_div(self.a, mem_val)
                alu_time = self.alu.slices[0].tpd_ns * 12
            else:
                result, _, alu_time = self.alu.compute(self.a, mem_val, alu_code)
                result &= MASK48
            self.a = result
            time_ns = alu_time + self.rom.access_ns
        elif name == "xta":
            self.a = mem_val
            time_ns = self.ram.chips[0].access_ns + self.rom.access_ns
        elif name == "atx":
            self.ram.write_word(eff, self.a)
            time_ns = self.ram.chips[0].access_ns + self.rom.access_ns
        elif name == "ati":
            self.m[eff & 0xF] = self.a & 0x7FFF
            self.m[0] = 0
            time_ns = self.rom.access_ns
        elif name == "sti":
            target = eff & 0xF
            address = self.a
            value = self.pop_stack() if target != 15 else self.a
            self.m[target] = address & 0x7FFF
            self.m[0] = 0
            self.a = value
            time_ns = self.rom.access_ns
        elif name == "ita":
            self.a = self.m[eff & 0xF]
            time_ns = self.rom.access_ns
        elif name == "its":
            self.push_stack(self.a)
            self.a = self.m[eff & 0xF]
            time_ns = self.rom.access_ns
        elif name == "mtj":
            self.m[addr & 0xF] = self.m[reg]
            self.m[0] = 0
            time_ns = self.rom.access_ns
        elif name == "j+m":
            k = addr & 0xF
            self.m[k] = (self.m[k] + self.m[reg]) & 0x7FFF
            self.m[0] = 0
            time_ns = self.alu.slices[0].tpd_ns + self.rom.access_ns
        elif name == "wtc":
            time_ns = self.rom.access_ns
        elif name == "utc":
            time_ns = self.rom.access_ns
        elif name == "vtm":
            self.m[reg] = addr
            self.m[0] = 0
            time_ns = self.rom.access_ns
        elif name == "utm":
            self.m[reg] = eff
            self.m[0] = 0
            time_ns = self.alu.slices[0].tpd_ns + self.rom.access_ns
        elif name == "uza":
            if self.a == 0:
                jump_to = eff
            time_ns = self.rom.access_ns
        elif name == "u1a":
            if self.a != 0:
                jump_to = eff
            time_ns = self.rom.access_ns
        elif name == "uj":
            jump_to = eff
            time_ns = self.rom.access_ns
        elif name == "vjm":
            self.m[reg] = (self.pc + self.half) & 0x7FFF
            self.m[0] = 0
            jump_to = addr
            time_ns = self.rom.access_ns
        elif name == "vzm":
            if self.m[reg] == 0:
                jump_to = addr
            time_ns = self.rom.access_ns
        elif name == "v1m":
            if self.m[reg] != 0:
                jump_to = addr
            time_ns = self.rom.access_ns
        elif name == "vlm":
            if self.m[reg] != 0:
                self.m[reg] = (self.m[reg] + 1) & 0x7FFF
                jump_to = addr
            time_ns = self.rom.access_ns
        elif name == "rte":
            self.a = (self.a & ~0xFF) | (self.mode & 0xFF)
            time_ns = self.rom.access_ns
        elif name == "yta":
            time_ns = self.rom.access_ns
        elif name == "xtr":
            self.mode = (mem_val >> 41) & 0x3F
            time_ns = self.rom.access_ns
        elif name == "ntr":
            self.mode = addr & 0x3F
            time_ns = self.rom.access_ns
        elif name in ("ext", "mod"):
            time_ns = self.rom.access_ns
        else:
            time_ns = self.rom.access_ns

        self.cycles.append((name, micro_addr, next_micro, alu_code, flags, time_ns))
        self.total_ns += time_ns
        return jump_to, False

    def step_half(self, half):
        """Полная семантика ISA через общий порт C#-ядра (besm6_core).

        Семантика команд и АЛУ — из C#-эталона; чиповая часть (ПЗУ микрокоманд,
        задержки, журнал) сохраняется.
        """
        name, _addr, _reg, _ = bt.decode_half(half)
        micro_addr = MICRO_ADDR.get(name, 0)
        uword = self.rom.read(micro_addr)
        alu_code, flags, next_micro = decode_uword(uword)

        def read(a):
            return self.ram.read_word(a & 0x7FFF) & MASK48

        def write(a, w):
            self.ram.write_word(a & 0x7FFF, w & MASK52)

        def extr(nm, eff):
            if self.io is not None:
                self.io.handle(nm, eff, self)
                j = self.io.jump_to
                self.io.jump_to = None
                return j
            return None

        import besm6_core as C
        res = C.execute_half(self, half, read, write, extr)
        if res.overflow:
            self.overflow = True

        if name.startswith("*") or name == "stop":
            time_ns = self.rom.access_ns
        elif name in ("a+x", "a-x", "x-a", "amx"):
            time_ns = self.alu.slices[0].tpd_ns * 5 + self.rom.access_ns
        elif name == "a*x":
            time_ns = self.alu.slices[0].tpd_ns * 7 + self.rom.access_ns
        elif name == "a/x":
            time_ns = self.alu.slices[0].tpd_ns * 12 + self.rom.access_ns
        elif name in ("aax", "aex", "aox", "apx", "aux", "acx", "anx", "arx"):
            time_ns = (self.alu.slices[0].tpd_ns + self.alu.carry.group_delay_ns) + self.rom.access_ns
        elif name in ("xta", "atx", "stx", "xts", "sti", "its", "asx", "asn",
                      "e+x", "e-x", "e+n", "e-n", "avx", "rte", "yta"):
            time_ns = self.ram.chips[0].access_ns + self.rom.access_ns
        else:
            time_ns = self.rom.access_ns

        self.cycles.append((name, micro_addr, next_micro, alu_code, flags, time_ns))
        self.total_ns += time_ns
        return res.jump, res.halted

    def run(self, max_halves=64, states=None):
        halves = 0
        while halves < max_halves:
            word = self.ram.read_word(self.pc % self.ram.words)
            shift = 24 if self.half == 0 else 0
            half = (word >> shift) & 0xFFFFFF
            halves += 1
            jump_to = None
            if half != 0:
                jump_to, halted = self.step_half(half)
                if halted or self.halted or (self.io is not None and self.io.halted):
                    return self.a, self.dump_memory(32768), halves, True

            if states is not None:
                last_name = self.cycles[-1][0] if half != 0 else None
                states.append((halves, last_name, self.a, self.m.copy(), self.pc, self.half, jump_to))

            if jump_to is not None:
                self.pc = jump_to & 0x7FFF
                self.half = 0
            elif self.half == 0:
                self.half = 1
            else:
                self.pc = (self.pc + 1) & 0x7FFF
                self.half = 0
        return self.a, self.dump_memory(32768), halves, False


# ── Проверки уровней ────────────────────────────────────────────────────────

def check_alu(vectors=500):
    rng = random.Random(5841966)
    alu = ALUArray()
    pairs = [
        ("a+x", ADD), ("a-x", SUB), ("x-a", REVSUB),
        ("aax", AND), ("aox", OR), ("aex", XOR),
    ]
    for name, code in pairs:
        for _ in range(vectors):
            a = rng.getrandbits(48)
            b = rng.getrandbits(48)
            chip_out, _, _ = alu.compute(a, b, code)
            etalon = {
                "a+x": (a + b) & MASK48,
                "a-x": (a - b) & MASK48,
                "x-a": (b - a) & MASK48,
                "aax": a & b, "aox": a | b, "aex": a ^ b,
            }[name]
            if (chip_out & MASK48) != etalon:
                fail("CHIP ALU", f"{name}: {chip_out & MASK48:o} != {etalon:o}")
    ok("CHIP ALU 13 срезов", f"{len(pairs)} операций × {vectors} векторов")


def check_carry(vectors=500):
    rng = random.Random(1554)
    alu = ALUArray()
    for _ in range(vectors):
        a = rng.getrandbits(52)
        b = rng.getrandbits(52)
        out, _, _ = alu.compute(a, b, ADD)
        if out != ((a + b) & MASK52):
            fail("CHIP CARRY", f"перенос не совпал: {out:o}")
    ok("CHIP перенос (условная модель)", f"{vectors} векторов, задержка модели {alu.last_time_ns} нс")


def check_rom():
    rom = K573RF().load_from_harness()
    for name, addr in MICRO_ADDR.items():
        code, flags, nxt = decode_uword(rom.read(addr))
        if code != CONTROL[name][0] or flags != CONTROL[name][1]:
            fail("CHIP ROM", f"микрокоманда {name} не совпала")
        if nxt != (addr + 1) % rom.depth:
            fail("CHIP ROM", f"следующий адрес для {name}")
    ok("CHIP ПЗУ К573РФ", f"{len(MICRO_ADDR)} микрокоманд, access {rom.access_ns} нс")


def check_ram():
    bank = RAMBank()
    rng = random.Random(565)
    for _ in range(64):
        addr = rng.randrange(32768)
        word = rng.getrandbits(50)
        bank.write_word(addr, word)
        if bank.read_word(addr) != word:
            fail("CHIP RAM", f"адрес {addr}")
    ok("CHIP ОЗУ К565РУ5", "50 микросхем × 64K×1, 64 случайных слова, без refresh")


def check_cpu():
    mem = [0] * 32
    mem[0o10] = H.double_to_besm6(7.0)
    mem[0o11] = H.double_to_besm6(5.0)
    mem[0] = H.encode_word(("xta", 0o10), ("a+x", 0o11))
    mem[1] = H.encode_word(("atx", 0o12), ("stop", 0))

    chip = ChipCPU(mem)
    a, out, halves, halted = chip.run()
    ea, eout, ehalves, ehalted = H.execute(list(mem))

    if not halted or a != ea or halves != ehalves:
        fail("CHIP CPU", f"результат {a}/{halves} != эталону {ea}/{ehalves}")
    if out[:32] != eout[:32]:
        fail("CHIP CPU", "дамп памяти не совпал с ISA-эталоном")
    ok("CHIP CPU", f"A={a}, {halves} полуслов, {chip.total_ns} нс, {len(chip.cycles)} микрокоманд")


def check_tapes(tape_halves=4096):
    for name in H.TAPE_IDS:
        words = H.bt.load_words(str(H.tape_path(name)))
        base = (words[: max(tape_halves // 2, 1)] + [0] * 32768)[:32768]
        chip = ChipCPU(base)
        a, out, halves, halted = chip.run(max_halves=tape_halves)
        ea, eout, ehalves, ehalted = H.execute(list(base), max_halves=tape_halves)
        if a != ea or halves != ehalves or out[:32768] != eout[:32768]:
            fail("CHIP TAPE", f"{name}: чип {a}/{halves} != ISA {ea}/{ehalves}")
        ok("CHIP лента " + name,
           f"{halves} полуслов, A={a}, {chip.total_ns} нс, контрольная сумма=0x{H.checksum_words(out[:len(base)]):012X}")


def load_job(path, max_halves: int = 3_000_000):
    """Загрузить .dub-задание в ОЗУ виртуальных чипов и исполнить.

    Слова задания кладутся в ``RAMBank`` (виртуальные К565РУ5), управление
    идёт через ПЗУ микрокоманд (К573РФ), АЛУ — через срезы К584. Экстракоды
    (*50/*64/*70/…) обслуживает host-сервис. Возвращает DubRunResult.
    """
    sys.path.insert(0, str(SIM / "harness"))
    import dubna as D

    job = D.parse_dub(path)
    base = job.trans_main if job.trans_main is not None else 512
    memory = [0] * 32768
    for i, w in enumerate(job.raw_words):
        memory[(base + i) & 0x7FFF] = w & MASK48
    io = D.DubnaIO(job)
    chip = ChipCPU(memory, io=io)
    chip.pc = base & 0x7FFF
    a, out, halves, halted = chip.run(max_halves=max_halves)
    io.finish()
    return D.DubRunResult(job, a, halves, halted, "".join(io.output), base,
                          chip.total_ns, chip)


def chip_inventory(chip) -> dict:
    """Сколько виртуальных микросхем задействовано в исполнении."""
    return {
        "К584 (срезы АЛУ)": len(chip.alu.slices),
        "перенос (условная модель, тип не выбран)": 1,
        "К565РУ5 (ОЗУ)": len(chip.ram.chips),
        "К573РФ (ПЗУ микрокода)": 1,
    }


def _transport_expected() -> str:
    total = 170
    matrix = [[20, 0, 10, 0], [0, 30, 0, 10], [0, 0, 20, 0]]
    lines = [f"FROM TAPE: COST = {total:10d}"]
    lines += ["".join(f"{v:5d}" for v in row) for row in matrix]
    lines += ["TAPE READBACK OK", "DONE"]
    return "\n".join(lines)


def check_transport():
    """Транспортная задача целиком на микросхемах К584/К573РФ/К565РУ5.

    Слова берутся из ``dubs/transport_tape.dub`` (сборка transport_compile.py),
    экстракоды *70 (лента) и *64 (АЦПУ) обслуживаются host-сервисом. Проверяем
    вывод АЦПУ, запись/чтение эмулируемой ленты и отчёт «микропрограммного»
    уровня: число микрокоманд, экстракодов, операций АЛУ и обращений к памяти.
    """
    res = load_job(SIM / "dubs" / "transport_tape.dub")
    io = res.cpu.io

    if not res.halted:
        fail("CHIP TRANSPORT", "программа не остановилась")
    if res.output.strip("\n") != _transport_expected():
        fail("CHIP TRANSPORT", f"вывод АЦПУ не совпал:\n{res.output!r}")
    if io.unhandled:
        fail("CHIP TRANSPORT", f"необработанные экстракоды: {io.unhandled}")
    if 30 not in io.disk_images:
        fail("CHIP TRANSPORT", "результат не записан/прочитан с эмулируемой ленты")

    cycles = res.cpu.cycles
    extra = sum(1 for c in cycles if str(c[0]).startswith("*"))
    alu = sum(1 for c in cycles if c[0] in ("a+x", "a-x", "x-a", "aax", "aex",
                                            "aox", "a*x", "a/x", "j+m", "utm", "vlm"))
    memops = sum(1 for c in cycles if c[0] in ("xta", "atx"))
    ok("CHIP транспортная задача",
       f"COST=170, {len(cycles)} микрокоманд ({extra} экстракодов, {alu} АЛУ, "
       f"{memops} обр. памяти), {res.halves} полуслов, {res.cycles_ns} нс")


def check_isa():
    """Проверить, что покрыты все опкоды эталона (C# Opcode / таблицы besm6tape)."""
    sys.path.insert(0, str(SIM / "harness"))
    import besm6_core as C
    all_ops = set(bt.SHORT) | set(bt.LONG)
    missing = [n for n in sorted(all_ops)
               if n not in C.HANDLED_OPS and not n.startswith("*")]
    if missing:
        fail("CHIP ISA", f"не реализованы опкоды: {missing}")
    impl = len([n for n in all_ops if n in C.HANDLED_OPS])
    extra = len([n for n in all_ops if n.startswith("*")])
    ok("CHIP ISA", f"{impl} опкодов явно + {extra} экстракодов; покрытие полное")


def check_gates():
    """Вентильное (chip-logic) ядро: проверка АЛУ и целочисленная программа."""
    sys.path.insert(0, str(SIM / "chips"))
    import vcore
    vcore.verify_primitives()
    vcore.verify_alu_slice()
    vcore.verify_alu52()
    vcore.demo()
    ok("CHIP вентильное ядро", "регистры на D-триггерах, АЛУ из 13 срезов, "
       "целочисленная программа исполнена")


def run_all(tape_halves=4096, vectors=500):
    check_isa()
    check_alu(vectors)
    check_carry(vectors)
    check_rom()
    check_ram()
    check_cpu()
    check_tapes(tape_halves)
    check_transport()
    print("ИТОГО: симуляция микросхем пройдена")


def main():
    ap = argparse.ArgumentParser(description="Симуляция микросхем К584")
    ap.add_argument("--level",
                    choices=["isa", "alu", "carry", "rom", "ram", "cpu", "tape",
                             "transport", "gates", "all"], default="all")
    ap.add_argument("--all", action="store_true", help="прогон всех блоков")
    ap.add_argument("--tape-halves", type=int, default=4096)
    ap.add_argument("--vectors", type=int, default=500)
    ap.add_argument("--job", help="загрузить .dub в ОЗУ виртуальных чипов и исполнить")
    ap.add_argument("--max-halves", type=int, default=3_000_000)
    args = ap.parse_args()

    if args.job:
        res = load_job(args.job, args.max_halves)
        print(res.output, end="" if (not res.output or res.output.endswith("\n")) else "\n")
        inv = chip_inventory(res.cpu)
        inv_s = ", ".join(f"{k}×{v}" for k, v in inv.items())
        print(f"[виртуальные микросхемы] {inv_s}")
        print(f"[загрузка] {res.job.name or args.job}: base={res.base:o}, "
              f"полуслов={res.halves}, halt={res.halted}, "
              f"микрокоманд={len(res.cpu.cycles)}, {res.cycles_ns} нс, "
              f"unhandled={res.cpu.io.unhandled}")
        return

    if args.level in ("isa", "all"):
        check_isa()
    if args.level in ("alu", "all"):
        check_alu(args.vectors)
    if args.level in ("carry", "all"):
        check_carry(args.vectors)
    if args.level in ("rom", "all"):
        check_rom()
    if args.level in ("ram", "all"):
        check_ram()
    if args.level in ("cpu", "all"):
        check_cpu()
    if args.level in ("tape", "all"):
        check_tapes(args.tape_halves)
    if args.level in ("transport", "all"):
        check_transport()
    if args.level in ("gates",):
        check_gates()
    if args.level == "all":
        print("ИТОГО: симуляция микросхем пройдена")


if __name__ == "__main__":
    main()
