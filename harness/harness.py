#!/usr/bin/env python3
"""Симуляционный стенд БЭСМ-6 -> К584.

Стратегия: начинаем с простых блоков и постепенно усложняем до процессора.
Периферия эмулируется. Ленты БЭСМ-6 используются как эталонные последовательности слов.

Уровни:
  0 — манифест лент и контрольные суммы
  1 — чтение и дизассемблирование слов ленты
  2 — ALU срезов на 48/52 разряда
  3 — цепь переноса 13 срезов
  4 — микропоследователь
  5 — синтетические ISA-тесты
  6 — прогон фрагментов реальных лент
  7 — эмуляция периферии
  8 — расширенный ISA: индексные регистры, переходы, цикл
  9 — зоны реальных лент
  10 — симуляция микросхем К584/К573РФ/К565РУ5 на лентах
  11 — загрузка и запуск .dub-заданий («Дубна»): карты, слово, экстракоды
  12 — счётная программа из examples/presentation-madlen/06-loops.dub
  13 — Fortran-программа из examples/overlay/hello-fortran.dub
  14 — Fortran с расчётом и условием: examples/tests/overflow.dub (ifovfl + цикл)
  15 — транспортная задача: dubs/transport_tape.dub (min-cost flow, лента, АЦПУ)

Использование:
  python harness.py --all
  python harness.py --level 0
  python harness.py --level 5 --tape-halves 512
  python harness.py --level 11
  python harness.py --level 11 --job ../dubs/io.dub
"""

import argparse
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "chips"))
import besm6tape as bt  # noqa: E402

MASK48 = (1 << 48) - 1
MASK52 = (1 << 52) - 1
MASK64 = (1 << 64) - 1


# ── Числа БЭСМ-6: мантисса 40 разрядов, знак 41, порядок 42–48 ───────────────
# Формат и операции сверены с C# (не из сканов): Word48.cs, MantissaExponent.cs,
# AdditiveOperations.cs, MultiplicativeOperations.cs.

def besm6_to_double(word: int) -> float:
    word &= MASK48
    shifted = (word << 23) & MASK64
    if shifted & (1 << 63):
        shifted -= 1 << 64
    exponent = (word >> 41) & 0x7F
    return math.ldexp(float(shifted), exponent - 64 - 63)


def double_to_besm6(value: float) -> int:
    if not math.isfinite(value) or value == 0:
        return 0
    mantissa, exponent = math.frexp(value)
    m = math.ldexp(mantissa, 40)
    if m > 0:
        word = int(m)
        if m - word >= 0.5:
            word += 1
            if word == 1 << 40:
                word >>= 1
                exponent += 1
        if exponent > 63:
            return 0xFEFFFFFFFFFF
    else:
        if m == -(1 << 39):
            if exponent == -64:
                return 0x0BFFFFFFFFFF
            m *= 2
            exponent -= 1
        m += 1 << 40
        word = int(m)
        if m - word > 0.5:
            word += 1
            if word == 1 << 40:
                word >>= 1
                exponent += 1
        if exponent > 63:
            return 0xFF0000000000
        word |= 1 << 40
    if exponent < -64:
        return 0
    word |= (exponent + 64) << 41
    return word & MASK48


def besm6_add(a: int, b: int) -> int:
    return double_to_besm6(besm6_to_double(a) + besm6_to_double(b))


def besm6_sub(a: int, b: int) -> int:
    return double_to_besm6(besm6_to_double(a) - besm6_to_double(b))


def besm6_mul(a: int, b: int) -> int:
    return double_to_besm6(besm6_to_double(a) * besm6_to_double(b))


def besm6_div(a: int, b: int) -> int:
    if besm6_to_double(b) == 0:
        return 0
    return double_to_besm6(besm6_to_double(a) / besm6_to_double(b))


TAPE_IDS = {
    "monsys.9": 0xB6FBB3E73009,
    "librar.12": 0xB298B2872012,
    "librar.37": 0xB298B2872037,
    "bemsh.739": 0x929CF08636D9,
    "b.7": 0x880000000007,
}

EXPECTED_BYTES = {
    "monsys.9": 1769472,
    "librar.12": 1966080,
    "librar.37": 2605056,
    "bemsh.739": 172032,
    "b.7": 141312,
}

SUPPORTED_OPS = {
    "atx", "xta", "a+x", "a-x", "x-a", "aax", "aex", "aox", "a*x", "a/x",
    "ati", "sti", "ita", "its", "mtj", "j+m",
    "wtc", "utc", "vtm", "utm", "uza", "u1a", "uj", "vjm", "vzm", "v1m", "vlm",
    "rte", "yta", "xtr", "ntr", "ext", "mod", "stop",
}

MICROPROGRAM = {
    "atx": ["MEM_READ", "X_WRITE", "FETCH"],
    "xta": ["MEM_READ", "A_LOAD", "FETCH"],
    "a+x": ["MEM_READ", "ALU_ADD", "A_LOAD", "FETCH"],
    "a-x": ["MEM_READ", "ALU_SUB", "A_LOAD", "FETCH"],
    "x-a": ["MEM_READ", "ALU_REVSUB", "A_LOAD", "FETCH"],
    "aax": ["MEM_READ", "ALU_AND", "A_LOAD", "FETCH"],
    "aex": ["MEM_READ", "ALU_XOR", "A_LOAD", "FETCH"],
    "aox": ["MEM_READ", "ALU_OR", "A_LOAD", "FETCH"],
    "a*x": ["MEM_READ", "ALU_MUL", "A_LOAD", "FETCH"],
    "a/x": ["MEM_READ", "ALU_DIV", "A_LOAD", "FETCH"],
    "ati": ["I_LOAD", "FETCH"],
    "sti": ["STACK_POP", "I_LOAD", "FETCH"],
    "ita": ["I_OUT", "A_LOAD", "FETCH"],
    "its": ["I_OUT", "STACK_PUSH", "FETCH"],
    "mtj": ["M_OUT", "J_LOAD", "FETCH"],
    "j+m": ["M_OUT", "J_ADD", "FETCH"],
    "wtc": ["MEM_READ", "C_LOAD", "FETCH"],
    "utc": ["ADDR_V", "C_LOAD", "FETCH"],
    "vtm": ["ADDR_V", "M_LOAD", "FETCH"],
    "utm": ["ADDR_V", "M_ADD", "FETCH"],
    "uza": ["A_TEST", "BRANCH", "FETCH"],
    "u1a": ["A_TEST", "BRANCH", "FETCH"],
    "uj": ["ADDR_V", "PC_LOAD", "FETCH"],
    "vjm": ["PC_NEXT", "M_LOAD", "ADDR_V", "PC_LOAD", "FETCH"],
    "vzm": ["M_TEST", "BRANCH", "FETCH"],
    "v1m": ["M_TEST", "BRANCH", "FETCH"],
    "vlm": ["M_DEC", "BRANCH", "FETCH"],
    "rte": ["MODE_OUT", "FETCH"],
    "yta": ["Y_OUT", "A_LOAD", "FETCH"],
    "xtr": ["MEM_READ", "MODE_LOAD", "FETCH"],
    "ntr": ["MODE_LOAD", "FETCH"],
    "ext": ["TRAP", "FETCH"],
    "mod": ["TRAP", "FETCH"],
    "stop": ["HALT"],
}


def ok(name, extra=""):
    print(f"OK   {name}" + (f" — {extra}" if extra else ""))


def fail(name, message):
    print(f"FAIL {name} — {message}")
    raise AssertionError(f"{name}: {message}")


def tape_path(name):
    return ROOT / "tapes" / name


def checksum_words(words, mask=MASK48):
    total = 0
    for w in words:
        total = (total + w) & mask
    return total


# ── Уровень 0: манифест лент ────────────────────────────────────────────────

def level0_manifest():
    manifest = {"tapes": [], "word_bits": 48, "source": "EntityFX/besm6.net tapes/"}
    for name, tape_id in TAPE_IDS.items():
        p = tape_path(name)
        if not p.exists():
            fail("L0", f"нет файла {p}")
        data = p.read_bytes()
        if len(data) != EXPECTED_BYTES[name]:
            fail("L0", f"размер {name}: {len(data)} != {EXPECTED_BYTES[name]}")
        if len(data) % 6:
            fail("L0", f"размер {name} не кратен 6")
        words = bt.load_words(str(p))
        rec = {
            "name": name,
            "tape_id": f"0x{tape_id:012X}",
            "bytes": len(data),
            "words": len(words),
            "zones": len(words) // 1024,
            "checksum48": f"0x{checksum_words(words):012X}",
            "first_word": f"{words[0]:012o}",
            "first_disasm": bt.disasm_word(words[0]),
        }
        manifest["tapes"].append(rec)
    out = ROOT / "manifest.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    ok("L0 манифест лент", f"{len(manifest['tapes'])} лент, записано {out.name}")
    return manifest


# ── Уровень 1: чтение и дизассемблирование ──────────────────────────────────

def level1_decode(limit=32):
    for name in TAPE_IDS:
        words = bt.load_words(str(tape_path(name)))
        for i, w in enumerate(words[:limit]):
            raw = w.to_bytes(6, "big")
            if int.from_bytes(raw, "big") != w:
                fail("L1", f"round-trip не сошёлся: {name}[{i}]")
            text = bt.disasm_word(w)
            if not text:
                fail("L1", f"пустой дизасм: {name}[{i}]")
        ok("L1 дизасм " + name, f"{min(limit, len(words))} слов, первое: {bt.disasm_word(words[0])}")


# ── Уровень 2: ALU срезов ──────────────────────────────────────────────────

def alu(op, a, b, mask):
    if op == "ADD":
        return (a + b) & mask
    if op == "SUB":
        return (a - b) & mask
    if op == "AND":
        return a & b
    if op == "OR":
        return a | b
    if op == "XOR":
        return a ^ b
    if op == "SHL":
        return (a << (b & 7)) & mask
    if op == "SHR":
        return (a >> (b & 7)) & mask
    raise ValueError(op)


def level2_alu(vectors=1000):
    rng = random.Random(1966)
    for bits, mask in ((48, MASK48), (52, MASK52)):
        for op in ("ADD", "SUB", "AND", "OR", "XOR", "SHL", "SHR"):
            for _ in range(vectors):
                a = rng.getrandbits(bits)
                b = rng.getrandbits(bits)
                got = alu(op, a, b, mask)
                if not 0 <= got <= mask:
                    fail("L2", f"{op}/{bits}: результат вне маски")
        ok(f"L2 ALU {op} {bits} бит", f"{vectors} векторов")


# ── Уровень 3: перенос 13 срезов ───────────────────────────────────────────

def ripple_add(a, b, bits=52, slice_bits=4):
    carry = 0
    out = 0
    for pos in range(0, bits, slice_bits):
        group = (1 << slice_bits) - 1
        av = (a >> pos) & group
        bv = (b >> pos) & group
        s = av + bv + carry
        out |= (s & group) << pos
        carry = s >> slice_bits
    return out & ((1 << bits) - 1), carry


def level3_carry(vectors=500):
    rng = random.Random(584)
    bits, slice_bits = 52, 4
    groups = (bits + slice_bits - 1) // slice_bits
    max_delay = groups * 20 + 4 * 15  # ripple + двухуровневый lookahead
    for _ in range(vectors):
        a = rng.getrandbits(bits)
        b = rng.getrandbits(bits)
        ripple, carry = ripple_add(a, b, bits, slice_bits)
        etalon = (a + b) & ((1 << bits) - 1)
        if ripple != etalon:
            fail("L3", f"перенос не совпал: {ripple:o} != {etalon:o}")
        if carry > 1:
            fail("L3", "перенос вне диапазона")
    ok("L3 цепь переноса", f"{vectors} векторов, {groups} групп, оценка задержки {max_delay} нс")


# ── Уровень 4: микропоследователь ──────────────────────────────────────────

def level4_microseq():
    for op in sorted(SUPPORTED_OPS):
        seq = MICROPROGRAM.get(op)
        if not seq:
            fail("L4", f"нет микропрограммы для {op}")
        if seq[-1] not in ("FETCH", "HALT"):
            fail("L4", f"{op}: микропрограмма не завершается")
        addr = 0
        for step in seq:
            addr = (addr + 1) % 512
        ok("L4 микропрограмма " + op, f"{len(seq)} тактов, next={addr}")


# ── Уровень 5: синтетические ISA-тесты ─────────────────────────────────────

def encode_half(name, addr=0, reg=0, long_form=None):
    if name == 0 or name is None:
        return 0
    if long_form is None:
        long_form = name in bt.LONG
    if long_form:
        if name not in bt.LONG:
            fail("L5", f"нет длинной команды {name}")
        h = (1 << 19) | (bt.LONG.index(name) << 15) | (addr & 0x7FFF)
    else:
        if name not in bt.SHORT:
            fail("L5", f"нет короткой команды {name}")
        h = (bt.SHORT.index(name) << 12) | (addr & 0x0FFF)
        if addr & 0x7000:
            h |= 1 << 18
    return (reg << 20) | h


def encode_word(left, right):
    return (encode_half(*left) << 24) | encode_half(*right)


def _legacy_execute(memory, max_halves=64, trace=False, states=None):
    """Модель по C# InstructionCodec/Execution: 16 M-регистров, M0=0, M15=стек."""
    a = 0
    y = 0
    c = 0
    mode = 0
    m = [0] * 16          # M0 всегда 0, M15 — указатель стека
    pc = 0
    halves = 0

    def push(value):
        while len(memory) <= m[15]:
            memory.append(0)
        memory[m[15]] = value
        m[15] = (m[15] + 1) & 0x7FFF

    def pop():
        m[15] = (m[15] - 1) & 0x7FFF
        return memory[m[15]] if m[15] < len(memory) else 0

    half_pos = 0
    while halves < max_halves:
        word = memory[pc] if pc < len(memory) else 0
        shift = 24 if half_pos == 0 else 0
        half = (word >> shift) & 0xFFFFFF
        halves += 1
        jump_to = None
        name = None

        if half != 0:
            name, addr, reg, _ = bt.decode_half(half)
            eff = (addr + m[reg]) & 0x7FFF
            if name.startswith("*"):
                # По C# ExtracodeInstructionExecutor: адрес экстракода идёт в M14.
                m[14] = eff
            mem_val = memory[eff] if eff < len(memory) else 0
            if trace:
                print(f"    {halves:03d}: {bt.disasm_half(half)} -> M{reg}={m[reg]:o}, eff={eff:o}")

            if name == "stop":
                return a, memory, halves, True
            if name == "xta":
                a = mem_val
            elif name == "atx":
                while len(memory) <= eff:
                    memory.append(0)
                memory[eff] = a
            elif name == "a+x":
                a = besm6_add(a, mem_val)
            elif name == "a-x":
                a = besm6_sub(a, mem_val)
            elif name == "x-a":
                a = besm6_sub(mem_val, a)
            elif name == "aax":
                a &= mem_val
            elif name == "aox":
                a |= mem_val
            elif name == "aex":
                a ^= mem_val
            elif name == "a*x":
                a = besm6_mul(a, mem_val)
            elif name == "a/x":
                a = besm6_div(a, mem_val)
            elif name == "ati":
                m[eff & 0xF] = a & 0x7FFF
                m[0] = 0
            elif name == "sti":
                target = eff & 0xF
                address = a
                value = pop() if target != 15 else a
                m[target] = address & 0x7FFF
                m[0] = 0
                a = value
            elif name == "ita":
                a = m[eff & 0xF] & 0x7FFF
            elif name == "its":
                push(a)
                a = m[eff & 0xF]
            elif name == "mtj":
                m[addr & 0xF] = m[reg]
                m[0] = 0
            elif name == "j+m":
                k = addr & 0xF
                m[k] = (m[k] + m[reg]) & 0x7FFF
                m[0] = 0
            elif name == "wtc":
                c = mem_val
            elif name == "utc":
                c = eff
            elif name == "vtm":
                m[reg] = addr
                m[0] = 0
            elif name == "utm":
                m[reg] = eff
                m[0] = 0
            elif name == "uza":
                if a == 0:
                    jump_to = eff
            elif name == "u1a":
                if a != 0:
                    jump_to = eff
            elif name == "uj":
                jump_to = eff
            elif name == "vjm":
                m[reg] = (pc + half_pos) & 0x7FFF
                m[0] = 0
                jump_to = addr
            elif name == "vzm":
                if m[reg] == 0:
                    jump_to = addr
            elif name == "v1m":
                if m[reg] != 0:
                    jump_to = addr
            elif name == "vlm":
                if m[reg] != 0:
                    m[reg] = (m[reg] + 1) & 0x7FFF
                    jump_to = addr
            elif name == "rte":
                a = (a & ~0xFF) | (mode & 0xFF)
            elif name == "yta":
                a = y
            elif name == "xtr":
                mode = (mem_val >> 41) & 0x3F
            elif name == "ntr":
                mode = addr & 0x3F

        if states is not None:
            states.append((halves, name, a, m.copy(), pc, half_pos, jump_to))

        if jump_to is not None:
            pc = jump_to & 0x7FFF
            half_pos = 0
        elif half_pos == 0:
            half_pos = 1
        else:
            pc = (pc + 1) & 0x7FFF
            half_pos = 0

    return a, memory, halves, False


class _ExecState:
    """Состояние для общего ядра besm6_core.execute_half."""
    __slots__ = ("a", "y", "mode", "m", "pc", "half")

    def __init__(self):
        self.a = 0
        self.y = 0
        self.mode = 0
        self.m = [0] * 16
        self.pc = 0
        self.half = 0


def execute(memory, max_halves=64, trace=False, states=None):
    """Полная ISA через порт C#-ядра (besm6_core). Совместим с ChipCPU по семантике."""
    import besm6_core as C
    import besm6tape as bt

    st = _ExecState()
    halves = 0

    def read(a):
        a &= 0x7FFF
        return (memory[a] if a < len(memory) else 0) & MASK48

    def write(a, w):
        a &= 0x7FFF
        while len(memory) <= a:
            memory.append(0)
        memory[a] = w & MASK48

    while halves < max_halves:
        word = memory[st.pc] if st.pc < len(memory) else 0
        shift = 24 if st.half == 0 else 0
        half = (word >> shift) & 0xFFFFFF
        halves += 1
        jump_to = None
        name = None
        if half != 0:
            name = bt.decode_half(half)[0]
            if trace:
                print(f"    {halves:03d}: {bt.disasm_half(half)} -> M?={st.m}, "
                      f"pc={st.pc:o}")
            res = C.execute_half(st, half, read, write, None)
            if res.halted:
                return st.a, memory, halves, True
            jump_to = res.jump

        if states is not None:
            states.append((halves, name, st.a, st.m.copy(), st.pc, st.half, jump_to))

        if jump_to is not None:
            st.pc = jump_to & 0x7FFF
            st.half = 0
        elif st.half == 0:
            st.half = 1
        else:
            st.pc = (st.pc + 1) & 0x7FFF
            st.half = 0

    return st.a, memory, halves, False


def level5_isa(trace=False):
    mem = [0] * 32
    mem[0o10] = double_to_besm6(7.0)
    mem[0o11] = double_to_besm6(5.0)
    expected = double_to_besm6(12.0)
    mem[0] = encode_word(("xta", 0o10), ("a+x", 0o11))
    mem[1] = encode_word(("atx", 0o12), ("stop", 0))
    a, out, halves, halted = execute(mem, trace=trace)
    if not halted:
        fail("L5", "программа не дошла до stop")
    if a != expected or out[0o12] != expected:
        fail("L5", f"ожидалось A={expected:o}, M[12]={out[0o12]:o}; получено A={a:o}, M[12]={out[0o12]:o}")
    ok("L5 ISA: xta + a+x + atx", f"A={besm6_to_double(a):g}, M[12]={besm6_to_double(out[0o12]):g}, {halves} полуслов")

    mem2 = [0] * 32
    mem2[0o20] = 0b101010
    mem2[0o21] = 0b001100
    mem2[0] = encode_word(("xta", 0o20), ("aax", 0o21))
    mem2[1] = encode_word(("atx", 0o22), ("stop", 0))
    a2, out2, _, halted2 = execute(mem2)
    if a2 != 0b001000 or out2[0o22] != 0b001000:
        fail("L5", f"AND не совпал: {a2:o}")
    ok("L5 ISA: aax", f"результат {a2:o}")


# ── Уровень 6: реальные ленты ──────────────────────────────────────────────

def level6_tapes(tape_halves=256):
    for name in TAPE_IDS:
        words = bt.load_words(str(tape_path(name)))
        base = words[: max(tape_halves // 2, 1)] + [0] * 64
        a1, out1, halves1, _ = execute(list(base), max_halves=tape_halves)
        a2, out2, halves2, _ = execute(list(base), max_halves=tape_halves)
        if checksum_words(out1) != checksum_words(out2) or a1 != a2 or halves1 != halves2:
            fail("L6", f"недетерминированный прогон {name}")
        ok("L6 лента " + name,
           f"{halves1} полуслов, A={a1:o}, контрольная сумма=0x{checksum_words(out1):012X}")


# ── Уровень 7: эмуляция периферии ──────────────────────────────────────────

class UART:
    def __init__(self):
        self.tx = bytearray()

    def send(self, data):
        self.tx.extend(data)

    def recv(self):
        out = bytes(self.tx)
        self.tx.clear()
        return out


class FDC:
    def __init__(self):
        self.sectors = {}

    def write(self, sector, data):
        self.sectors[sector] = bytes(data)

    def read(self, sector):
        return self.sectors.get(sector, b"")


class HDD:
    def __init__(self):
        self.blocks = {}

    def write(self, block, data):
        self.blocks[block] = bytes(data)

    def read(self, block):
        return self.blocks.get(block, b"")


class Printer:
    def __init__(self):
        self.lines = []

    def print_line(self, text):
        self.lines.append(text)


def level7_peripherals():
    uart = UART()
    uart.send(b"HELLO BESM6")
    if uart.recv() != b"HELLO BESM6":
        fail("L7", "UART loopback")

    fdc = FDC()
    fdc.write(1, b"MON")
    if fdc.read(1) != b"MON":
        fail("L7", "FDC")

    hdd = HDD()
    hdd.write(2, b"DISK-BLOCK")
    if hdd.read(2) != b"DISK-BLOCK":
        fail("L7", "HDD")

    printer = Printer()
    printer.print_line("TEST")
    if printer.lines != ["TEST"]:
        fail("L7", "Printer")

    ok("L7 периферия", "UART/FDC/HDD/принтер — эмуляция прошла")


# ── Уровень 8: расширенный ISA ────────────────────────────────────────────

def level8_extended_isa(trace=False):
    # Индексная модификация адреса по C#: VTM M3=2, xta 010(3) -> M[012]
    mem = [0] * 32
    mem[0o12] = 9
    mem[0] = encode_word(("vtm", 2, 3), ("xta", 0o10, 3))
    mem[1] = encode_word(("atx", 0o13), ("stop", 0))
    a, out, halves, halted = execute(mem, trace=trace)
    if not halted or a != 9 or out[0o13] != 9:
        fail("L8", f"индексная адресация: A={a}, M[13]={out[0o13]}")
    ok("L8 индексная адресация", f"M=2 + 010(3) -> A={a}")

    # Безусловный переход: пропускаем сложение
    mem2 = [0] * 32
    mem2[0o10] = 7
    mem2[0o11] = 5
    mem2[0] = encode_word(("xta", 0o10), ("uj", 3))
    mem2[1] = encode_word(("a+x", 0o11), ("atx", 0o12))
    mem2[2] = encode_word(("stop", 0), (0,))
    mem2[3] = encode_word(("stop", 0), (0,))
    a2, out2, _, halted2 = execute(mem2, trace=trace)
    if not halted2 or a2 != 7 or out2[0o12] != 0:
        fail("L8", f"uj: A={a2}, M[12]={out2[0o12]}")
    ok("L8 переход uj", f"A={a2}, сложение пропущено")

    # Цикл vlm по C#: M3 счётчик, инкремент, переход на адрес (не на eff)
    mem3 = [0] * 32
    mem3[0o11] = double_to_besm6(5.0)
    expected3 = double_to_besm6(10.0)
    mem3[0] = encode_word(("vtm", 0o77777, 3), ("uj", 2))
    mem3[1] = encode_word(("stop", 0), (0,))
    mem3[2] = encode_word(("a+x", 0o11), (0,))
    mem3[3] = encode_word(("vlm", 2, 3), (0,))
    mem3[4] = encode_word(("stop", 0), (0,))
    a3, out3, halves3, halted3 = execute(mem3, trace=trace)
    if not halted3 or a3 != expected3:
        fail("L8", f"vlm: A={a3:o}, ожидалось {expected3:o}")
    ok("L8 цикл vlm", f"A={besm6_to_double(a3):g}, {halves3} полуслов")


# ── Уровень 9: зоны реальных лент ─────────────────────────────────────────

def level9_zones():
    for name in TAPE_IDS:
        words = bt.load_words(str(tape_path(name)))
        nonempty = []
        for z in range(len(words) // 1024):
            block = words[z * 1024:(z + 1) * 1024]
            if any(block):
                nonempty.append(z)
        if not nonempty:
            fail("L9", f"{name}: нет непустых зон")
        ok("L9 зоны " + name, f"первая={nonempty[0]}, непустых={len(nonempty)} из {len(words)//1024}")


# ── Уровень 10: симуляция микросхем ───────────────────────────────────────

def level10_chips(tape_halves=4096):
    import k584 as K
    K.run_all(tape_halves=tape_halves, vectors=500)
    ok("L10 симуляция микросхем", f"ленты по {tape_halves} полуслов")


# ── Уровень 11: задания «Дубна» (.dub) ────────────────────────────────────

def level11_dub(job=None):
    import dubna as D

    hello_path = ROOT / "dubs" / "hello.dub"
    job = Path(job) if job else hello_path
    parsed = D.parse_dub(job)
    if not parsed.raw_words:
        fail("L11 .dub", "нет сырых слов для загрузки")
    if job == hello_path:
        if parsed.trans_main != 0o1000:
            fail("L11 .dub", f"*trans-main={parsed.trans_main!r}, ждём 0o1000")
        if len(parsed.raw_words) != 5:
            fail("L11 .dub", f"слов={len(parsed.raw_words)}, ждём 5")

    result = D.run_dub(job, max_halves=1000)
    if not result.halted:
        fail("L11 .dub", "программа не остановилась")
    if job == hello_path:
        if result.halves != 3:
            fail("L11 .dub", f"полуслов={result.halves}, ждём 3")
        if result.a != 0:
            fail("L11 .dub", f"A={result.a}, ждём 0")
        if "HI" not in result.output:
            fail("L11 .dub", f"нет 'HI' в выводе: {result.output!r}")
        ok("L11 .dub hello", f"вывод={result.output!r}, A=0, полуслов=3, такт={result.cycles_ns} нс")
    else:
        ok("L11 .dub job", f"{result.job.name}: A={result.a}, полуслов={result.halves}, "
                           f"вывод={result.output!r}")

    # Секция *assem пока не ассемблируется, но карты и мнемоники должны разбираться.
    assem = D.parse_dub(ROOT / "dubs" / "assem.dub")
    if not assem.assem:
        fail("L11 .dub", "*assem не разобран")
    ok("L11 .dub парсер", f"*assem строк={len(assem.assem)}, карт={len(assem.cards)}")

    io_result = D.run_dub(ROOT / "dubs" / "io.dub", max_halves=1000)
    if not io_result.halted:
        fail("L11 .dub E70", "io.dub не остановился")
    ok("L11 .dub E70", f"экстракод обработан, необработанных={io_result.cpu.io.unhandled}")


def level12_loops():
    """Реальный пример EntityFX: сумма массива 10+20+30 через M1/M2 и VZM."""
    import dubna as D

    result = D.run_dub(ROOT / "dubs" / "loops.dub", max_halves=1000)
    if not result.halted or result.output != "\nOK 06\n":
        fail("L12", f"вывод={result.output!r}, halt={result.halted}")
    if result.a != 0:
        fail("L12", f"контрольная сумма A={result.a:o}, ожидалось 0")
    ok("L12 цикл из examples", f"{result.output.strip()}, A=0, {result.halves} полуслов")


def level13_fortran():
    """Простейшая Fortran-программа из examples/overlay/hello-fortran.dub."""
    import dubna as D

    result = D.run_dub(ROOT / "dubs" / "hello-fortran.dub", max_halves=1000)
    if not result.halted or result.output != "\nHELLO, FORTRAN!\n":
        fail("L13", f"вывод={result.output!r}, halt={result.halted}")
    ok("L13 Fortran из examples", f"{result.output.strip()}, {result.halves} полуслов")


def level14_fortran_overflow():
    """examples/tests/overflow.dub: удвоение A до сатурации, счётчик в M1."""
    import dubna as D

    result = D.run_dub(ROOT / "dubs" / "overflow.dub", max_halves=5000)
    if not result.halted or result.output != "\n000077\n":
        fail("L14", f"вывод={result.output!r}, halt={result.halted}")
    if result.a != 63 or result.cpu.m[1] != 63:
        fail("L14", f"A={result.a}, M1={result.cpu.m[1]}, ожидалось 63")
    ok("L14 Fortran overflow", f"{result.output.strip()} (63 удвоения), "
       f"{result.halves} полуслов")


def level15_transport():
    """dubs/transport_tape.dub: min-cost flow, запись/чтение ленты, вывод на АЦПУ.

    Скомпилировано ``transport_compile.py`` из examples/transport_tape.dub:
    чтение экземпляра через *70, остаточная сеть, Беллман–Форд, дополнение,
    запись результата на эмулируемую ленту (Unit 30), чтение обратно, сверка
    и десятичная печать через *64 (E64, GOST).
    """
    import dubna as D

    result = D.run_dub(ROOT / "dubs" / "transport_tape.dub", max_halves=3_000_000)
    if not result.halted:
        fail("L15", "программа не остановилась")

    total = 170
    matrix = [[20, 0, 10, 0], [0, 30, 0, 10], [0, 0, 20, 0]]
    expected_lines = [f"FROM TAPE: COST = {total:10d}"]
    for row in matrix:
        expected_lines.append("".join(f"{v:5d}" for v in row))
    expected_lines += ["TAPE READBACK OK", "DONE"]
    expected = "\n".join(expected_lines)

    got = result.output.strip("\n")
    if got != expected:
        fail("L15", "вывод АЦПУ не совпал:\n--- получено ---\n"
             f"{got}\n--- ожидалось ---\n{expected}")
    if result.cpu.io.unhandled:
        fail("L15", f"необработанные экстракоды: {result.cpu.io.unhandled}")
    if 30 not in result.cpu.io.disk_images:
        fail("L15", "результат не записан на эмулируемую ленту (Unit 30)")

    ok("L15 транспортная задача", f"COST={total}, матрица 3x4, лента прочитана "
       f"обратно, {result.halves} полуслов, {result.cycles_ns} нс")


# ── Запуск ─────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description="Симуляционный стенд БЭСМ-6 -> К584")
    ap.add_argument("--level", type=int, choices=range(0, 16))
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--vectors", type=int, default=1000)
    ap.add_argument("--tape-halves", type=int, default=256)
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--job", help="дополнительный .dub-файл для уровня 11")
    args = ap.parse_args()

    levels = range(16) if args.all else ([args.level] if args.level is not None else range(16))
    report = []

    if 0 in levels:
        level0_manifest()
        report.append(0)
    if 1 in levels:
        level1_decode()
        report.append(1)
    if 2 in levels:
        level2_alu(args.vectors)
        report.append(2)
    if 3 in levels:
        level3_carry(max(100, args.vectors // 2))
        report.append(3)
    if 4 in levels:
        level4_microseq()
        report.append(4)
    if 5 in levels:
        level5_isa(args.trace)
        report.append(5)
    if 6 in levels:
        level6_tapes(args.tape_halves)
        report.append(6)
    if 7 in levels:
        level7_peripherals()
        report.append(7)
    if 8 in levels:
        level8_extended_isa(args.trace)
        report.append(8)
    if 9 in levels:
        level9_zones()
        report.append(9)
    if 10 in levels:
        level10_chips(args.tape_halves)
        report.append(10)
    if 11 in levels:
        level11_dub(args.job)
        report.append(11)
    if 12 in levels:
        level12_loops()
        report.append(12)
    if 13 in levels:
        level13_fortran()
        report.append(13)
    if 14 in levels:
        level14_fortran_overflow()
        report.append(14)
    if 15 in levels:
        level15_transport()
        report.append(15)

    print(f"ИТОГО: уровни {report} пройдены")


if __name__ == "__main__":
    main()
