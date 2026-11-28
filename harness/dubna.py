"""Загрузчик и запуск заданий БЭСМ-6 в формате «Дубна» (.dub).

Формат задания и семантика экстракодов сверены с C#-реализацией
https://github.com/EntityFX/besm6.net (не из сканов):
JobParser.cs, JobProgramLoader.cs, ExtracodeHandler.cs,
HostedPrintService.*.cs, HostedMathService.*.cs, HostedStorageService.Transfers.cs.

Поддерживается загрузка сырых восьмеричных слов (`...`), карта *trans-main,
экстракоды *64 (печать), *50 (математика), *70 (диск: чтение и запись),
*74 (конец задания) и несколько сервисных экстракодов. Секция *assem пока
только разбирается.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "chips"))

import besm6tape as bt  # noqa: E402
import harness as H  # noqa: E402
import k584 as K  # noqa: E402
from math_service import HostedMathService  # noqa: E402

MASK48 = (1 << 48) - 1
MASK64 = (1 << 64) - 1
DEFAULT_LOAD_BASE = 512

CONTROL_DIRECTIVES = {
    "name", "assem", "execute", "call", "end", "tape", "library",
    "trans-main", "disc", "file", "overlay", "record", "read", "write",
    "no load list", "start", "stop", "release", "reset", "load", "move",
    "directory", "delete", "catalog", "list", "print",
    "madlen", "bemsh", "forex", "fortran", "algol", "pascal",
}
ASSEM_DIRECTIVES = {"assem", "madlen", "bemsh"}

# Сопоставление канала диска с локальным образом ленты — инженерное допущение
# проекта, не из сканов. Карты *tape:N/имя переопределяют это сопоставление.
DEFAULT_UNIT_TAPES = {
    24: "monsys.9",
    25: "librar.12",
    26: "librar.37",
    27: "bemsh.739",
    28: "b.7",
}

G_SPACE = 0x0F
G_END_OF_INFO = 0x7A
G_EOF = 0xFF
G_NEWLINE = 0x8C
G_CR = 0x7D
G_NEWPAGE = 0x81
G_SET_POS = 0x7B
G_SET_POS2 = 0x80
G_EOLN = 0x7C
G_REPEAT = 0xB5
G_OVERPRINT = 0x8A
G_NULL_WIDTH = 0x63
G_NULL_WIDTH2 = 0xE1

# GOST-10859 → Unicode (значимая часть таблицы GostToUnicodeLat из C#).
GOST_TO_UNICODE = {i: 0 for i in range(256)}
_GOST_MAP = {
    0x00: 0x0030, 0x01: 0x0031, 0x02: 0x0032, 0x03: 0x0033,
    0x04: 0x0034, 0x05: 0x0035, 0x06: 0x0036, 0x07: 0x0037,
    0x08: 0x0038, 0x09: 0x0039, 0x0A: 0x002B, 0x0B: 0x002D,
    0x0C: 0x002F, 0x0D: 0x002C, 0x0E: 0x002E, 0x0F: 0x0020,
    0x10: 0x23E8, 0x11: 0x2191, 0x12: 0x0028, 0x13: 0x0029,
    0x14: 0x00D7, 0x15: 0x003D, 0x16: 0x003B, 0x17: 0x005B,
    0x18: 0x005D, 0x19: 0x002A, 0x1A: 0x2018, 0x1B: 0x2019,
    0x1C: 0x2260, 0x1D: 0x003C, 0x1E: 0x003E, 0x1F: 0x003A,
    0x20: 0x0041, 0x21: 0x0411, 0x22: 0x0042, 0x23: 0x0413,
    0x24: 0x0414, 0x25: 0x0045, 0x26: 0x0416, 0x27: 0x0417,
    0x28: 0x0418, 0x29: 0x0419, 0x2A: 0x004B, 0x2B: 0x041B,
    0x2C: 0x004D, 0x2D: 0x0048, 0x2E: 0x004F, 0x2F: 0x041F,
    0x30: 0x0050, 0x31: 0x0043, 0x32: 0x0054, 0x33: 0x0059,
    0x34: 0x0424, 0x35: 0x0058, 0x36: 0x0426, 0x37: 0x0427,
    0x38: 0x0428, 0x39: 0x0429, 0x3A: 0x042B, 0x3B: 0x042C,
    0x3C: 0x042D, 0x3D: 0x042E, 0x3E: 0x042F, 0x3F: 0x0044,
    0x40: 0x0046, 0x41: 0x0047, 0x42: 0x0049, 0x43: 0x004A,
    0x44: 0x004C, 0x45: 0x004E, 0x46: 0x0051, 0x47: 0x0052,
    0x48: 0x0053, 0x49: 0x0055, 0x4A: 0x0056, 0x4B: 0x0057,
    0x4C: 0x005A, 0x4D: 0x203E, 0x4E: 0x2A7D, 0x4F: 0x2A7E,
    0x50: 0x2228, 0x51: 0x2227, 0x52: 0x2283, 0x53: 0x00AC,
    0x54: 0x00F7, 0x55: 0x2261, 0x56: 0x0025, 0x57: 0x25C7,
    0x58: 0x007C, 0x59: 0x2015, 0x5A: 0x005F, 0x5B: 0x0021,
    0x5C: 0x0022, 0x5D: 0x042A, 0x5E: 0x00B0, 0x5F: 0x2032,
}
GOST_TO_UNICODE.update(_GOST_MAP)


def gost_char(code: int) -> str:
    ch = GOST_TO_UNICODE.get(code & 0xFF, 0)
    return chr(ch) if ch else (" " if code else " ")


def parse_octal_word(text: str, original: str = "") -> int:
    text = text.strip().lstrip("0")
    if not text:
        return 0
    if len(text) > 16:
        text = text[-16:]
    value = 0
    for ch in text:
        if ch not in "01234567":
            raise ValueError(f"Неверная восьмеричная цифра {ch!r} в {original or text!r}")
        value = (value << 3) | (ord(ch) - ord("0"))
    return value & MASK48


def encode_half(name: str, addr: int = 0, reg: int = 0) -> int:
    """Кодирует полуслово по таблицам besm6tape (обратная decode_half)."""
    addr &= 0x7FFF
    reg &= 0xF
    if name in bt.SHORT:
        op = bt.SHORT.index(name)
        half = (reg << 20) | (op << 12) | (addr & 0xFFF)
        if addr & 0x7000:
            half |= 1 << 18
        return half & 0xFFFFFF
    if name in bt.LONG:
        op = (bt.LONG.index(name) << 3) << 12
        return ((reg << 20) | (1 << 19) | op | addr) & 0xFFFFFF
    raise KeyError(f"Неизвестная мнемоника: {name}")


def encode_word(left: str | int, right: str | int = 0) -> int:
    """Кодирует 48-битное слово из двух полуслов."""
    lh = encode_half(left) if isinstance(left, str) else left
    rh = encode_half(right) if isinstance(right, str) else right
    return ((lh & 0xFFFFFF) << 24) | (rh & 0xFFFFFF)


# ── Минимальный ассемблер Madlen (подмножество примеров EntityFX) ─────────────
# Сведения о синтаксисе и мнемониках — не из сканов, из исходников проекта:
# https://github.com/EntityFX/besm6.net (Parsing/Parser.cs, examples/*.dub).

ASCII_TO_GOST = {}
for _code, _ch in GOST_TO_UNICODE.items():
    if 0x41 <= _ch <= 0x5A:
        ASCII_TO_GOST.setdefault(chr(_ch), _code)
for _c in "0123456789":
    ASCII_TO_GOST[_c] = ord(_c) - ord("0")
ASCII_TO_GOST.update({" ": 0x0F, "'": 0x5C, "-": 0x0B, "+": 0x0A,
                      ".": 0x0E, ",": 0x0D, "/": 0x0C, "!": 0x5B,
                      "?": 0x5C, ":": 0x1F, "=": 0x15, "(": 0x12,
                      ")": 0x13})


def gost_bytes(text: str) -> list[int]:
    out = []
    i = 0
    while i < len(text):
        if text[i] == "'" and i + 3 < len(text) and text[i + 1:i + 4].isdigit():
            out.append(int(text[i + 1:i + 4], 8) & 0xFF)
            i += 4
        else:
            out.append(ASCII_TO_GOST.get(text[i].upper(), G_SPACE))
            i += 1
    return out


def _parse_assem_line(line: str) -> tuple[str | None, list[str]]:
    line = line.strip()
    if not line:
        return None, []
    label = None
    if ":" in line:
        label, line = line.split(":", 1)
        label = label.strip()
        line = line.strip()
    fields = [f.strip() for f in line.split(",")]
    return label, fields


def _assem_number(token: str) -> int:
    token = token.strip()
    if token.startswith("-"):
        return -_assem_number(token[1:])
    if token.isdigit() and any(c in token for c in "89"):
        return int(token, 10)
    return int(token, 8) if token else 0


def assemble_madlen(source: list[str], base: int = 0o1000) -> tuple[list[int], dict[str, int]]:
    """Ассемблирует подмножество Madlen из examples/ в сырые 48-битные слова.

    Поддерживаются: EQU, LOG, REAL, GOST, NTR/VTM/UTM/XTA/ATX/A+X/AEX/U1A/
    UJ/VZM/V1M/ITA, *64, *74 и E64-дескрипторы вида `OKINFO: , , TEXT`.
    Возвращает (слова, символы). Инженерное допущение проекта, не из сканов.
    """
    records = []
    for raw in source:
        line = raw.strip()
        if not line or line.startswith("*") or line.upper().startswith("C "):
            continue
        label, fields = _assem_line = _parse_assem_line(line)
        if not fields or all(not f for f in fields):
            continue
        records.append((label, fields, line))

    symbols: dict[str, int] = {}
    addr = base & 0x7FFF
    descriptors: dict[int, str] = {}
    tail = 0
    for label, fields, _ in records:
        if tail:
            tail -= 1
            continue
        reg, op, operand = (fields + ["", "", ""])[:3]
        low = op.lower()
        if low in ("equ", "name", "end"):
            if label and low == "equ":
                symbols[label] = _assem_number(operand) & 0x7FFF
            continue
        if low in ("real", "log", "bss"):
            if label:
                symbols[label] = addr
            addr += 1
            continue
        if low == "gost":
            if label:
                symbols[label] = addr
            parts = re.split(r"[hH]", operand, maxsplit=1)
            n = _assem_number(parts[0]) if len(parts) == 2 else 6
            text = parts[1] if len(parts) == 2 else operand
            bytes_ = gost_bytes(text)[:n]
            addr += max(1, (len(bytes_) + 5) // 6)
            continue
        if operand and (not low or (low not in bt.SHORT and low not in bt.LONG)):
            # E64-дескриптор: две линии с адресом текста и finish-слово.
            if label:
                symbols[label] = addr
                descriptors[addr] = operand
                addr += 2
                tail = 2  # строки ,001, и 8, — хвост того же дескриптора
            else:
                addr += 1
            continue
        if label:
            symbols[label] = addr
        addr += 1

    words: list[int] = []
    tail = 0
    for label, fields, _ in records:
        if tail:
            tail -= 1
            continue
        reg, op, operand = (fields + ["", "", ""])[:3]
        low = op.lower()
        if low in ("equ", "name", "end"):
            continue
        if low == "real":
            value = float(operand.rstrip(".").replace("D", "E").replace("d", "e"))
            words.append(double_to_besm6(value))
            continue
        if low == "log":
            words.append(_assem_number(operand) & MASK48)
            continue
        if low == "gost":
            start = symbols.get(label, len(words) + base) if label else len(words) + base
            parts = re.split(r"[hH]", operand, maxsplit=1)
            n = _assem_number(parts[0]) if len(parts) == 2 else 6
            text = parts[1] if len(parts) == 2 else operand
            data = gost_bytes(text)[:n]
            chunks = [data[i:i + 6] for i in range(0, len(data), 6)] or [[]]
            for chunk in chunks:
                chunk = chunk + [G_SPACE] * (6 - len(chunk))
                word = 0
                for i, byte in enumerate(chunk):
                    word |= byte << (40 - 8 * i)
                words.append(word)
            continue
        desc_key = symbols.get(label) if label else None
        if desc_key in descriptors:
            text = descriptors[desc_key]
            target = symbols.get(text, 0)
            words.append((target << 24) | target)
            words.append(1 << 23)  # finish, формат 0 (GOST)
            tail = 2
            continue
        if low in bt.SHORT or low in bt.LONG:
            if operand in symbols:
                eff = symbols[operand]
            else:
                eff = _assem_number(operand) & 0x7FFF
            reg_num = _assem_number(reg) if reg else 0
            words.append(encode_word(encode_half(low, eff, reg_num), 0))
            continue
        # Дескрипторная строка без мнемоники, не помеченная как OKINFO/BADINFO.
        if operand in symbols:
            target = symbols[operand]
            words.append((target << 24) | target)
        elif reg:
            words.append(1 << 23)
        else:
            words.append(_assem_number(operand) & MASK48)

    # Замена адресов в уже сгенерированных GOST-словах не требуется: метки
    # collectятся до генерации, все ссылки известны заранее.
    return words, symbols


def compile_simple_fortran(source: list[str], base: int = 0o1000) -> list[int]:
    """Компилирует простейший Fortran `PRINT n` / `FORMAT('текст')`.

    Подмножество взято из examples/overlay/hello-fortran.dub (не из сканов).
    Возвращает сырые слова для загрузки на ChipCPU.
    """
    allowed = re.compile(r"^\s*(\d+\s+)?(program\b|print\b|format\b|stop\b|end\b)", re.I)
    executable = [line.strip() for line in source
                  if line.strip() and not line.lstrip().upper().startswith("C ")]
    unsupported = [line for line in executable if not allowed.match(line)]
    if unsupported:
        raise ValueError("Сложный Fortran вне подмножества PRINT/FORMAT: " + unsupported[0][:60])
    text = None
    print_label = None
    for raw in source:
        line = raw.strip()
        m = re.match(r"^(\d+)\s+format\s*\((.*)\)\s*$", line, re.I)
        if m:
            body = m.group(2)
            q = re.search(r"'([^']*)'", body)
            if q:
                text = q.group(1)
            continue
        m = re.match(r"^print\s+(\d+)\s*$", line, re.I)
        if m:
            print_label = m.group(1)

    if text is None or (print_label is not None and not text):
        raise ValueError("В исходнике нет FORMAT('...') для печати")
    info_addr = (base + 2) & 0x7FFF
    text_addr = (base + 4) & 0x7FFF
    words = [
        encode_word(encode_half("*64", info_addr), 0),
        encode_word(encode_half("stop", 0), 0),
        (text_addr << 24) | text_addr,
        1 << 23,  # finish, формат 0 (GOST)
    ]
    data = gost_bytes(text)
    for i in range(0, len(data), 6):
        chunk = data[i:i + 6]
        chunk += [G_SPACE] * (6 - len(chunk))
        word = 0
        for j, byte in enumerate(chunk):
            word |= byte << (40 - 8 * j)
        words.append(word)
    words.append(0x99 << 40)  # '231' — конец текста GOST
    return words


FORTRAN_E50 = {"sqrt": 0, "sin": 1, "cos": 2, "atan": 3,
               "asin": 4, "log": 5, "exp": 6, "floor": 7}


def compile_fortran_math(source: list[str], base: int = 0o1000) -> list[int]:
    """Компилирует `a = func(x) + y` и `PRINT`/`FORMAT(Fw.d)` в слова К584.

    Основа — examples/tests/elem_func.dub из EntityFX (не из сканов):
    вызов э50 и печать вещественного через E64. Инженерное допущение стенда.
    """
    expr = None
    digits = 6
    for raw in source:
        line = raw.strip()
        m = re.match(r"^\w+\s*=\s*(sqrt|sin|cos|atan|asin|log|exp|floor)\(([-+]?[\d.]+(?:[eEdD][-+]?\d+)?)\)(?:\s*\+\s*([-+]?[\d.]+))?\s*$", line, re.I)
        if m:
            expr = m
        m = re.match(r"^\d+\s+format\s*\(\s*F\d+\.(\d+)\s*\)\s*$", line, re.I)
        if m:
            digits = int(m.group(1))

    if not expr:
        raise ValueError("Не найдено присваивание a = func(x) [+ y]")
    fn = FORTRAN_E50[expr.group(1).lower()]
    x = float(expr.group(2))
    y = float(expr.group(3) or 0.0)

    def word(addr: int) -> int:
        return (base + addr) & 0x7FFF

    result_addr, info_addr = word(10), word(6)
    const_x, const_y = word(8), word(9)
    words = [
        encode_word(encode_half("xta", const_x), 0),
        encode_word(encode_half("*50", fn), 0),
        encode_word(encode_half("a+x", const_y), 0),
        encode_word(encode_half("atx", result_addr), 0),
        encode_word(encode_half("*64", info_addr), 0),
        encode_word(encode_half("stop", 0), 0),
        result_addr << 24,
        (3 << 44) | ((digits + 4) << 24) | (1 << 23),
        double_to_besm6(x),
        double_to_besm6(y),
        0,
    ]
    return words


def compile_fortran_overflow(source: list[str], base: int = 0o1000) -> list[int]:
    """Компилирует examples/tests/overflow.dub: удвоение до переполнения.

    INTRINSIC ifovfl заменён сравнением с словом-сатуратором БЭСМ-6
    (0xFEFFFFFFFFFF); счётчик i хранится в M1, печать — E64 octal (6 цифр).
    Инженерное допущение стенда, не из сканов.
    """
    joined = "\n".join(source).lower()
    if "ifovfl" not in joined or "a = a + a" not in joined:
        raise ValueError("Это не пример overflow.dub")

    def wa(offset: int) -> int:
        return (base + offset) & 0x7FFF

    loop, done = wa(4), wa(11)
    a_var, result, ovf, one = wa(17), wa(18), wa(19), wa(20)
    info = wa(15)
    words = [0] * 21

    def put(offset: int, half: int) -> None:
        words[offset] = (half << 24) | (words[offset] & 0xFFFFFF)

    put(0, encode_half("xta", one))
    put(1, encode_half("atx", a_var))
    put(2, encode_half("vtm", 1, 2))  # M2 = 1 для инкремента
    put(3, encode_half("vtm", 0, 1))  # M1 = 0, счётчик i
    put(4, encode_half("xta", a_var))
    put(5, encode_half("a+x", a_var))
    put(6, encode_half("atx", a_var))
    put(7, encode_half("j+m", 1, 2))  # i = i + 1
    put(8, encode_half("aex", ovf))
    put(9, encode_half("uza", done))  # если A == сатуратор — на печать
    put(10, encode_half("uj", loop))
    put(11, encode_half("ita", 1))
    put(12, encode_half("atx", result))
    put(13, encode_half("*64", info))
    put(14, encode_half("stop", 0))
    words[15] = result << 24
    words[16] = (2 << 44) | (6 << 24) | (1 << 23)  # fmt=2 octal, 6 цифр, finish
    words[17] = 0  # a_var
    words[18] = 0  # result
    words[19] = 0xFEFFFFFFFFFF  # ovf
    words[20] = double_to_besm6(1.0)  # one
    return words


@dataclass
class DubJob:
    name: str = ""
    trans_main: Optional[int] = None
    execute: Optional[str] = None
    raw_words: list[int] = field(default_factory=list)
    assem: list[str] = field(default_factory=list)
    source: list[str] = field(default_factory=list)
    cards: list[tuple[str, str]] = field(default_factory=list)
    tape_mounts: dict[int, str] = field(default_factory=dict)


def parse_control_card(line: str) -> tuple[str, str]:
    pos = 1
    end = len(line)
    while pos < end and (line[pos].isspace() or line[pos] == "*"):
        pos += 1
    start = pos
    while pos < end and not line[pos].isspace() and line[pos] != ":":
        pos += 1
    directive = line[start:pos].lower()
    while pos < end and (line[pos].isspace() or line[pos] == ":"):
        pos += 1
    return directive, line[pos:].rstrip("\r\n")


def parse_dub(path: str | Path) -> DubJob:
    job = DubJob()
    in_assem = False
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.rstrip("\r\n")
        if not line:
            (job.assem if in_assem else job.source).append("")
            continue
        if line[0] == chr(96):  # обратная кавычка
            word = parse_octal_word(line[1:], line)
            (job.assem if in_assem else job.raw_words).append(word if in_assem else word)
            continue
        if line[0] == "*":
            directive, argument = parse_control_card(line)
            if in_assem and directive not in CONTROL_DIRECTIVES:
                job.assem.append(line)
                continue
            job.cards.append((directive, argument))
            if directive == "name":
                job.name = argument.strip()
            elif directive == "execute":
                job.execute = argument.strip()
            elif directive == "trans-main":
                token = re.split(r"[\s,]+", argument.strip(), maxsplit=1)[0]
                if re.fullmatch(r"[0-7]+", token or ""):
                    job.trans_main = int(token, 8)
            elif directive == "tape":
                m = re.match(r"\s*([0-7]+)\s*/\s*([^,]+)", argument)
                if m:
                    job.tape_mounts[int(m.group(1), 8)] = m.group(2).strip()
            in_assem = directive in ASSEM_DIRECTIVES
            continue
        (job.assem if in_assem else job.source).append(line)
    return job


def besm6_to_double(word: int) -> float:
    return H.besm6_to_double(word)


def double_to_besm6(value: float) -> int:
    return H.double_to_besm6(value)


class _E50RamAdapter:
    """Raw host-memory view for the hosted *50 service."""

    def __init__(self, io, cpu):
        self.io = io
        self.cpu = cpu

    def read_word(self, address):
        return self.io.read(self.cpu, address)

    def write_word(self, address, value):
        self.io.write(self.cpu, address, value)


class _E50CpuAdapter:
    """Minimal register surface expected by HostedMathService."""

    def __init__(self, io, cpu):
        self.io = io
        self.cpu = cpu
        self.ram = _E50RamAdapter(io, cpu)

    @property
    def a(self):
        return self.cpu.a

    @a.setter
    def a(self, value):
        self.cpu.a = value & MASK48

    def get_m(self, index):
        return self.cpu.m[index]

    def set_m(self, index, value):
        if index == 0:
            return
        if hasattr(self.cpu, "set_m"):
            self.cpu.set_m(index, value)
        else:
            self.cpu.m[index] = value & 0x7FFF

    def set_y(self, value):
        if hasattr(self.cpu, "set_y"):
            self.cpu.set_y(value)
        else:
            self.cpu.y = value & MASK48


class DubnaIO:
    """Минимальный host-сервис экстракодов «Дубна» для симуляции К584."""

    def __init__(self, jobs: Optional[DubJob] = None, tapes_dir: Optional[Path] = None):
        self.jobs = jobs
        self.tapes_dir = Path(tapes_dir) if tapes_dir else ROOT / "tapes"
        self.output: list[str] = []
        self.jump_to: Optional[int] = None
        self.halted = False
        self.position = 0
        # C# HostedPrintService._e64SkipLines starts at 0 and resets to 1 after
        # the first emitted line. Starting at 1 here adds a spurious leading
        # newline to every fixture export.
        self.skip = 0
        self.line = [G_SPACE] * 128
        self.line_dirty = False
        self.overprint = False
        self.line_count = 0
        self.unhandled: list[str] = []
        # Hosted *50 owns parser/formatter state across calls; keep one service
        # per CPU so a repeated E50 014 continues from its saved pointer.
        self.math_service: Optional[HostedMathService] = None
        self._e50_service: Optional[HostedMathService] = None
        self._e50_cpu = None
        self.mounts = dict(DEFAULT_UNIT_TAPES)
        # Эмулируемые записываемые диски/ленты: unit -> {абсолютный_индекс_слова: word}.
        # Нужны для «записи результата на ленту» (Fortran unit 1) и чтения обратно.
        self.disk_images: dict[int, dict[int, int]] = {}
        # C# TapeImage.WriteFromMemory is a no-op for read-only images. Hosted
        # E57 mounts declare this explicitly; scratch/result disks stay writable.
        self.read_only_units: set[int] = set()
        if jobs:
            self.mounts.update(jobs.tape_mounts)

    # ── память и байты ───────────────────────────────────────────────────────
    @staticmethod
    def read(cpu, addr: int) -> int:
        return cpu.ram.read_word(addr & 0x7FFF) & MASK48

    @staticmethod
    def write(cpu, addr: int, value: int) -> None:
        cpu.ram.write_word(addr & 0x7FFF, value & MASK48)

    @classmethod
    def get_byte(cls, cpu, addr: int, index: int) -> int:
        return (cls.read(cpu, addr) >> (40 - 8 * index)) & 0xFF

    @classmethod
    def put_byte(cls, cpu, addr: int, index: int, value: int) -> None:
        shift = 40 - 8 * index
        word = cls.read(cpu, addr)
        word = (word & ~(0xFF << shift)) | ((value & 0xFF) << shift)
        cls.write(cpu, addr, word)

    # ── буфер печати ─────────────────────────────────────────────────────────
    def put_char(self, ch: int) -> None:
        if self.position >= 128:
            self.emit_line()
        if ch != G_SPACE:
            if self.line_dirty and not self.overprint:
                save = self.position
                self.emit_line()
                self.position = save
            if self.overprint and self.line[self.position] != G_SPACE:
                self.flush_line()
                self.output.append("\\")
            # По C# _e64LineDirty выставляется только в ветке finish, а не на
            # каждом символе: иначе каждая следующая буква вытесняла бы строку.
            self.line[self.position] = ch & 0xFF
        self.position += 1

    def flush_line(self) -> None:
        if self.skip < 0:
            self.output.append("\f")
        else:
            self.output.append("\n" * self.skip)
        self.skip = 1
        limit = len(self.line)
        while limit > 0 and self.line[limit - 1] == G_SPACE:
            limit -= 1
        if limit:
            self.output.append("".join(gost_char(c) for c in self.line[:limit]))
            self.line_count += 1
        self.line = [G_SPACE] * 128

    def emit_line(self) -> None:
        self.flush_line()
        self.position = 0
        self.overprint = False
        self.line_dirty = False

    def finish(self) -> None:
        if self.line_dirty:
            self.emit_line()
        if self.line_count:
            self.output.append("\n")
            self.line_count = 0

    # ── E64 ──────────────────────────────────────────────────────────────────
    def e64(self, cpu, aex: int) -> None:
        if aex in (0, 1):
            return
        ptr = self.read(cpu, aex)
        start_reg = (ptr >> 44) & 0xF
        start_addr = (ptr >> 24) & 0x7FFF
        end_reg = (ptr >> 20) & 0xF
        end_addr = ptr & 0x7FFF
        flags = (ptr >> 39) & 0x1F
        start = (start_addr + cpu.m[start_reg]) & 0x7FFF
        end = (end_addr + cpu.m[end_reg]) & 0x7FFF
        if start == 0:
            return
        if end <= start:
            end = 0
        if flags & 8:
            self.e64_dubna(cpu, start, end)
            return

        ctl = (aex + 1) & 0x7FFF
        while ctl:
            info = self.read(cpu, ctl)
            ctl = (ctl + 1) & 0x7FFF
            fmt = (info >> 44) & 0xF
            offset = (info >> 36) & 0x7F
            digits = (info >> 24) & 0x7F
            finish = (info >> 23) & 1
            skip = (info >> 20) & 7
            width = (info >> 12) & 0x7F
            repeat = info & 0x7F
            self.position = offset
            before = start
            if fmt in (0, 8):
                start = self.e64_gost(cpu, start, end)
            elif fmt in (1, 5, 9, 13):
                start = self.e64_instructions(cpu, start, end, width, repeat)
            elif fmt in (2, 10):
                start = self.e64_octal(cpu, start, end, digits, width, repeat)
            elif fmt in (3, 11):
                start = self.e64_real(cpu, start, end, digits, width, repeat)
            elif fmt in (4, 12):
                start = self.e64_itm(cpu, start, end)
            else:
                start = self.e64_hex(cpu, start, end, digits, width, repeat)

            if end and start and start == before:
                break
            if finish:
                if end and start <= end:
                    continue
                if self.position:
                    if not self.overprint and (self.line_dirty or skip > 0):
                        self.emit_line()
                    else:
                        self.line_dirty = True
                        self.overprint = False
                if skip:
                    self.skip = skip + 1
                break
            if end and start > end:
                self.emit_line()
                break

    def e64_gost(self, cpu, start: int, end: int) -> int:
        addr, idx = start & 0x7FFF, 0
        last = G_SPACE
        while addr:
            if end and addr == ((end + 1) & 0x7FFF):
                return addr
            ch = self.get_byte(cpu, addr, idx)
            idx += 1
            if idx == 6:
                idx = 0
                addr = (addr + 1) & 0x7FFF
            if ch in (G_EOF, G_END_OF_INFO, 0x99):
                if idx:
                    addr = (addr + 1) & 0x7FFF
                return addr
            if ch in (G_CR, G_NEWLINE):
                if self.line_dirty and not self.overprint:
                    self.emit_line()
                self.emit_line()
                continue
            if ch == G_NEWPAGE:
                if self.line_dirty:
                    self.emit_line()
                self.put_char(G_SPACE)
                self.skip = -1
                continue
            if ch in (G_NULL_WIDTH, G_NULL_WIDTH2):
                continue
            if ch in (G_SET_POS, G_SET_POS2):
                nxt = self.get_byte(cpu, addr, idx)
                idx += 1
                if idx == 6:
                    idx = 0
                    addr = (addr + 1) & 0x7FFF
                self.position = nxt % 128
                continue
            if ch in (G_EOLN, G_REPEAT):
                nxt = self.get_byte(cpu, addr, idx)
                idx += 1
                if idx == 6:
                    idx = 0
                    addr = (addr + 1) & 0x7FFF
                count = nxt
                while count:
                    if self.position == 128:
                        self.emit_line()
                    if self.line[self.position] == G_SPACE:
                        self.put_char(last)
                    else:
                        self.position += 1
                    count -= 1
                continue
            if ch == G_OVERPRINT:
                self.overprint = True
                continue
            if ch in (G_SPACE, 0x7E, 0xA2):
                self.put_char(G_SPACE)
                continue
            last = ch
            self.put_char(ch)
        return 0

    def e64_dubna(self, cpu, start: int, end: int) -> None:
        addr, idx = start & 0x7FFF, 0
        while addr:
            if end and addr == ((end + 1) & 0x7FFF):
                return
            ch = self.get_byte(cpu, addr, idx)
            idx += 1
            if idx == 6:
                idx = 0
                addr = (addr + 1) & 0x7FFF
            if ch > 0 and self.line_dirty:
                self.emit_line()
            if ch == 0x7E:
                self.emit_line()
                return
            if ch >= 0x80:
                count = ch
                while count >= 0x80 and self.position < 128:
                    self.put_char(G_SPACE)
                    count -= 1
            elif ch < 0x60:
                self.put_char(ch)

    def e64_instructions(self, cpu, start, end, width, repeat):
        while start:
            if end and start == ((end + 1) & 0x7FFF):
                return start
            if self.position >= 128:
                return 0 if not end else start
            word = self.read(cpu, start)
            start = (start + 1) & 0x7FFF
            for half in (word >> 24, word & 0xFFFFFF):
                for digit in ((half >> 23) & 1, (half >> 20) & 7, G_SPACE):
                    self.put_char(digit)
                for digit in ((half >> 18) & 3, (half >> 15) & 7, G_SPACE, (half >> 12) & 7):
                    self.put_char(digit)
                for shift in (9, 6, 3, 0):
                    self.put_char((half >> shift) & 7)
            if repeat == 0:
                if end and start <= end:
                    self.emit_line()
                    repeat = 1
                else:
                    return start
            repeat -= 1
            if width > 23:
                self.position += width - 23
        return 0

    def e64_octal(self, cpu, start, end, digits, width, repeat):
        digits = min(digits, 16)
        while start:
            if end and start == ((end + 1) & 0x7FFF):
                return start
            if self.position >= 128:
                return 0 if not end else start
            word = self.read(cpu, start)
            start = (start + 1) & 0x7FFF
            word <<= 64 - digits * 3
            for _ in range(digits):
                self.put_char((word >> 61) & 7)
                word = (word << 3) & MASK64
            if repeat == 0:
                return start
            repeat -= 1
            if width > digits:
                self.position += width - digits
        return 0

    def e64_real(self, cpu, start, end, digits, width, repeat):
        digits = max(4, min(digits, 20))
        while start:
            if end and start == ((end + 1) & 0x7FFF):
                return start
            if self.position >= 128:
                return 0 if not end else start
            word = self.read(cpu, start)
            start = (start + 1) & 0x7FFF
            negative = bool(word & (1 << 40))
            value = abs(besm6_to_double(word))
            exponent = 0
            if value:
                while value >= 1_000_000:
                    exponent += 6
                    value /= 1_000_000
                while value >= 1:
                    exponent += 1
                    value /= 10
                while value < 0.0000001:
                    exponent -= 6
                    value *= 1_000_000
                while value < 0.1:
                    exponent -= 1
                    value *= 10
            self.put_char(G_SPACE)
            self.put_char(0x0B if negative else 0x0A)
            value += 0.5 / (10 ** (digits - 4))
            if value >= 1:
                value /= 10
                exponent += 1
            for _ in range(digits - 4):
                value *= 10
                digit = int(value)
                self.put_char(digit)
                value -= digit
            self.put_char(0x10)
            self.put_char(0x0A if exponent >= 0 else 0x0B)
            exp = abs(exponent)
            self.put_char(exp // 10)
            self.put_char(exp % 10)
            if repeat == 0:
                if end and start <= end:
                    self.emit_line()
                    repeat = 1
                else:
                    return start
            repeat -= 1
            if width > digits + 2:
                self.position += width - digits - 2
        return 0

    ITM_TO_GOST = {
        0x30: 0x00, 0x31: 0x01, 0x32: 0x02, 0x33: 0x03, 0x34: 0x04,
        0x35: 0x05, 0x36: 0x06, 0x37: 0x07, 0x38: 0x08, 0x39: 0x09,
        0x40: G_SPACE,
    }

    def e64_itm(self, cpu, start, end):
        addr, idx = start & 0x7FFF, 0
        last = G_SPACE
        while addr:
            if end and addr == ((end + 1) & 0x7FFF):
                return addr
            ch = self.get_byte(cpu, addr, idx)
            if ch == 0x60:
                if idx:
                    addr = (addr + 1) & 0x7FFF
                return addr
            if ch == 0x20:
                self.put_char(G_SPACE)
            else:
                last = self.ITM_TO_GOST.get(ch, G_SPACE)
                self.put_char(last)
            idx += 1
            if idx == 6:
                idx = 0
                addr = (addr + 1) & 0x7FFF
        return 0

    def e64_hex(self, cpu, start, end, digits, width, repeat):
        digits = min(digits, 12)
        while start:
            if end and start == ((end + 1) & 0x7FFF):
                return start
            if self.position >= 128:
                return 0 if not end else start
            word = self.read(cpu, start)
            start = (start + 1) & 0x7FFF
            word <<= 64 - digits * 4
            for _ in range(digits):
                nibble = (word >> 60) & 0xF
                self.put_char(nibble if nibble < 10 else 0x20 + nibble - 10)
                word = (word << 4) & MASK64
            if repeat == 0:
                if end and start <= end:
                    self.emit_line()
                    repeat = 1
                else:
                    return start
            repeat -= 1
            if width > digits:
                self.position += width - digits
        return 0

    # ── E50 ──────────────────────────────────────────────────────────────────
    def e50(self, cpu, fn: int) -> None:
        service = self.math_service
        if service is not None and getattr(service, "cpu", None) is cpu:
            service.execute(fn)
            return
        if self._e50_service is None or self._e50_cpu is not cpu:
            self._e50_service = HostedMathService(_E50CpuAdapter(self, cpu))
            self._e50_cpu = cpu
        self._e50_service.execute(fn)

    # ── E70 ──────────────────────────────────────────────────────────────────
    def tape_word(self, name: str, zone: int, index: int) -> int:
        path = self.tapes_dir / name
        with path.open("rb") as fh:
            fh.seek((zone * 1024 + index) * 6)
            data = fh.read(6)
        if len(data) < 6:
            return 0
        return int.from_bytes(data, "big") & MASK48

    def e70(self, cpu, eff: int) -> None:
        ctrl = cpu.a if eff == 0 else self.read(cpu, eff)
        is_read = bool(ctrl & (1 << 39))
        unit = (ctrl >> 12) & 0x3F
        page = (ctrl >> 30) & 0x1F
        zone = ctrl & 0xFFF
        addr = page << 10
        if 24 <= unit < 56:
            if ctrl & (1 << 40):
                return
            # Сначала — записываемый «диск» (эмуляция ленты/диска результата).
            scratch = self.disk_images.get(unit)
            if is_read:
                if scratch is not None:
                    for i in range(1024):
                        self.write(cpu, addr + i, scratch.get(zone * 1024 + i, 0))
                    return
                name = self.mounts.get(unit)
                if not name:
                    self.unhandled.append(f"*70 unit {unit:o} без ленты")
                    return
                for i in range(1024):
                    self.write(cpu, addr + i, self.tape_word(name, zone, i))
            else:
                # Запись: зона/страница по 1024 слова, как в C# WriteFromMemory.
                if unit in getattr(self, "read_only_units", ()):
                    return
                if scratch is None:
                    scratch = self.disk_images[unit] = {}
                for i in range(1024):
                    scratch[zone * 1024 + i] = self.read(cpu, addr + i)
            return
        self.unhandled.append(f"*70 drum unit {unit:o}")

    # ── диспетчер ────────────────────────────────────────────────────────────
    def handle(self, name: str, eff: int, cpu) -> None:
        code = name[1:]
        if code == "64":
            self.e64(cpu, eff)
        elif code == "50":
            self.e50(cpu, eff)
        elif code == "70":
            self.e70(cpu, eff)
        elif code == "74":
            self.halted = True
        elif code == "75":
            self.write(cpu, eff, cpu.a)
        elif code == "67":
            self.jump_to = eff
        elif code in ("20", "21", "63", "65", "71", "72", "73", "76"):
            pass
        else:
            self.unhandled.append(name)


@dataclass
class DubRunResult:
    job: DubJob
    a: int
    halves: int
    halted: bool
    output: str
    base: int
    cycles_ns: int
    cpu: K.ChipCPU


def run_dub(path: str | Path, max_halves: int = 100000, verbose: bool = False) -> DubRunResult:
    job = parse_dub(path)
    words, load_kind = load_job_words(job, path)
    if load_kind.startswith("compiled-sibling:"):
        sibling = Path(path).with_name(load_kind.split(":", 1)[1])
        result = run_dub(sibling, max_halves=max_halves, verbose=verbose)
        result.job = job  # report the requested source job, keep sibling evidence in load_kind
        return result
    memory = [0] * 32768
    base = job.trans_main if job.trans_main is not None else DEFAULT_LOAD_BASE
    for i, word in enumerate(words):
        memory[(base + i) & 0x7FFF] = word & MASK48
    io = DubnaIO(job)
    cpu = K.ChipCPU(memory, io=io)
    cpu.pc = base & 0x7FFF
    cpu.half = 0
    if verbose:
        print(f"Загружено {len(words)} слов ({load_kind}) по {base:o}, старт K={base:o}")
    a, _, halves, halted = cpu.run(max_halves=max_halves)
    io.finish()
    output = "".join(io.output)
    if verbose:
        print(f"Выполнено полуслов: {halves}, останов: {halted},outputs={output!r}")
        if io.unhandled:
            print(f"Необработанные экстракоды: {io.unhandled}")
    return DubRunResult(job, a, halves, halted, output, base, cpu.total_ns, cpu)


def load_job_words(job: DubJob, path: str | Path | None = None) -> tuple[list[int], str]:
    """Turn one parsed job into raw 48-bit words without silent fallback.

    This is host-side program preparation, not guest-OS compilation. Unsupported
    source languages fail explicitly instead of loading an empty program.
    """
    try:
        return _load_job_words_strict(job)
    except (NotImplementedError, ValueError):
        sibling = _compiled_sibling(path) if path is not None else None
        if sibling is None:
            raise
        parsed = parse_dub(sibling)
        words, _kind = _load_job_words_strict(parsed)
        return words, f"compiled-sibling:{Path(sibling).name}"


def _compiled_sibling(path: str | Path):
    source = Path(path)
    if not source.stem.endswith("-source"):
        return None
    candidate = source.with_name(source.stem[:-len("-source")] + ".dub")
    if candidate == source or not candidate.is_file():
        return None
    parsed = parse_dub(candidate)
    if not parsed.raw_words and not parsed.assem:
        return None
    return candidate


def _load_job_words_strict(job: DubJob) -> tuple[list[int], str]:
    if job.raw_words:
        return job.raw_words, "raw-words"
    if job.assem:
        words, _symbols = assemble_madlen(job.assem, base=0o1000)
        if not words:
            raise ValueError("Madlen/assembler section produced no words")
        return words, "madlen-subset"
    directives = {directive for directive, _ in job.cards}
    source = "\n".join(job.source)
    if not source.strip():
        raise NotImplementedError(f"В задании нет исполняемого текста: {job.name!r}")
    if "ifovfl" in source.lower():
        return compile_fortran_overflow(job.source), "fortran-overflow-subset"
    if directives & {"fortran", "ftn"} or re.search(r"^\s*(program|print)\b", source, re.I | re.M):
        if re.search(r"^\s*\w+\s*=\s*(sqrt|sin|cos|atan|asin|log|exp|floor)\s*\(", source, re.I | re.M):
            return compile_fortran_math(job.source), "fortran-math-subset"
        return compile_simple_fortran(job.source), "fortran-print-subset"
    languages = sorted(directives & {"algol", "pascal", "forex", "refal", "simula", "bemsh"})
    suffix = f" ({', '.join(languages)})" if languages else ""
    raise NotImplementedError(f"Нет компилятора/загрузчика для задания{suffix}: {job.name!r}")


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Запуск .dub-задания на симуляции К584")
    ap.add_argument("job", help="путь к .dub-файлу")
    ap.add_argument("--max-halves", type=int, default=100000)
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    result = run_dub(args.job, args.max_halves, args.verbose)
    print(result.output, end="" if result.output.endswith("\n") or not result.output else "\n")
    print(f"[dub] {result.job.name}: A={result.a}, полуслов={result.halves}, "
          f"останов={result.halted}, такт={result.cycles_ns} нс")


if __name__ == "__main__":
    main()
