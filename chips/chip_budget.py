#!/usr/bin/env python3
"""Вентильная смета машины БЭСМ-6 на микросхемах К-серии.

Периферия не учитывается. Всё считается «в вентилях»: блоки строятся из
проверенных вентильных примитивов (2И-НЕ, XOR, полный сумматор, D-триггер),
затем вентили упаковываются в корпуса К-серии.

GE (gate equivalent) = один 2И-НЕ. Это инженерная оценка проекта, не из сканов;
базовые числа взяты из книги-эталона (book/02-architecture.md, §2.4.1):
  2И-НЕ   = 1 вентиль
  RS-триггер = 2 × 2И-НЕ
  D-триггер  = 6 × 2И-НЕ
Полный сумматор (9 × 2И-НЕ) и XOR (4 × 2И-НЕ) проверяются перебором.

Запуск:
  python chip_budget.py --verify      # проверка вентильных примитивов
  python chip_budget.py               # смета (кратко)
  python chip_budget.py --verbose     # смета с разбивкой
"""
from __future__ import annotations

import argparse
import math

from register_map import BLOCKS, REGISTERS

# ── Вентильные примитивы (каждый возвращает число 2И-НЕ) ─────────────────────
GE_NAND = 1
GE_INV = 1          # NAND(a,a)
GE_AND2 = 2         # NAND + INV
GE_OR2 = 3          # 3 NAND
GE_XOR2 = 4         # 4 NAND (проверяется)
GE_MUX2 = 4         # 2:1 MUX: инвертор select + 3 NAND, как в vcore.MUX2
GE_FA = 9           # полный сумматор на 9 NAND (проверяется)
GE_DFF = 6          # D-триггер (книга: 6 × 2И-НЕ)


def nand(a, b):
    return 0 if (a and b) else 1


def xor2_gates(a, b):
    n1 = nand(a, b)
    n2 = nand(a, n1)
    n3 = nand(b, n1)
    return nand(n2, n3)


def full_adder_gates(a, b, cin):
    n1 = nand(a, b)          # ~(a&b)
    n2 = nand(a, n1)
    n3 = nand(b, n1)
    s1 = nand(n2, n3)        # a^b
    n4 = nand(s1, cin)
    n5 = nand(s1, n4)
    n6 = nand(cin, n4)
    s = nand(n5, n6)         # a^b^cin
    cout = nand(n1, n4)      # (a&b)|(cin&(a^b))
    return s, cout


def verify_primitives() -> None:
    for a in (0, 1):
        for b in (0, 1):
            assert xor2_gates(a, b) == (a ^ b), f"XOR {a}{b}"
            assert nand(a, b) == (0 if a and b else 1)
    for a in (0, 1):
        for b in (0, 1):
            for cin in (0, 1):
                s, cout = full_adder_gates(a, b, cin)
                assert s == ((a + b + cin) & 1), f"sum {a}{b}{cin}"
                assert cout == ((a + b + cin) >> 1), f"cout {a}{b}{cin}"
    print("OK  вентильные примитивы: XOR(4 NAND), полный сумматор(9 NAND) "
          "проверены перебором; D-триггер(6 NAND) — по книге-эталону")


# ── Конструкции блоков (возвращают (GE_логики, бит_триггеров)) ──────────────
def register(bits: int) -> tuple[int, int]:
    """Регистр: на каждый бит D-триггер (оценка 6) + входной MUX (4)."""
    return bits * GE_MUX2, bits


def shift_register(bits: int) -> tuple[int, int]:
    return bits * GE_MUX2, bits


def adder(bits: int) -> tuple[int, int]:
    """Сумматор с параллельным переносом: bits × FA + ускоренный перенос."""
    return bits * GE_FA + bits * 2, 0


def comparator(bits: int) -> tuple[int, int]:
    """Компаратор равенства (XNOR по битам + свёртка)."""
    return bits * (GE_XOR2 + GE_INV) + bits * GE_OR2, 0


def alu_additive(bits: int) -> tuple[int, int]:
    """Аддитивное АУ: сложение/вычитание + логические операции (8 функций)."""
    a = adder(bits)[0]
    a += bits * GE_XOR2          # инверсия B для вычитания
    a += bits * GE_MUX2          # выбор функции (AND/OR/XOR/PASS)
    a += bits * GE_OR2           # логика ИЛИ/И
    a += 80                       # флаги Z/N/C/V
    return a, 0


def alu_multiplicative(bits: int) -> tuple[int, int]:
    """Мультипликативное АУ: последовательные умножение/деление и сдвиги."""
    ge = adder(bits)[0]                   # общий сумматор
    sh_ge, sh_ff = shift_register(2 * bits)  # два сдвиговых регистра
    ge += sh_ge
    ge += 400                             # управление/счётчики/сдвиг
    return ge, sh_ff


def control_unit(opcode_bits: int) -> tuple[int, int]:
    """УУ: дешифратор команд, счётчик микрокоманд, регистр управления, флаги."""
    ge = (1 << opcode_bits) * 2           # дешифратор опкода
    ge += 8 * GE_FA                      # инкремент счётчика микрокоманд
    ge += 48 * GE_MUX2                    # мультиплексор условий/полей
    # Регистр микрокоманды учтён один раз в REGISTERS (cu.microcode).
    ge += 300                             # логика управления/синхронизации
    return ge, 8                         # только счётчик микрокоманд


def address_path(bits: int) -> tuple[int, int]:
    """Формирование адреса: индекс+база, граница защиты, регистр адреса."""
    ge = adder(bits)[0]                   # адресный сумматор
    ge += comparator(bits)[0]             # сравнение с границей
    ge += bits * GE_MUX2                  # выбор источника адреса
    # GE здесь — только комбинационная логика; FF упаковываются отдельно.
    return ge, bits


def associative_cache(sets: int, data_bits: int, tag_bits: int) -> tuple[int, int]:
    """Ассоциативная память (L2): данные + теги + компараторы тегов."""
    ge = sets * (data_bits * GE_MUX2) + sets * (tag_bits * GE_MUX2)
    ge += sets * (tag_bits * (GE_XOR2 + GE_INV))   # сравнение тегов
    ge += sets * GE_OR2 + 100
    ff = sets * (data_bits + tag_bits)
    return ge, ff


# ── Упаковка в корпуса К-серии ──────────────────────────────────────────────
GE_PER_LOGIC_CHIP = 3        # КР1554ЛА3 = 4×2И-НЕ (исторически К155ЛА3), ~75 % заполнения
FF_PER_CHIP = 2              # К155ТМ2 = 2 D-триггера
ALU_SLICE_BITS = 4           # К584 — 4-разрядный срез
CARRY_PER_4_SLICES = 1       # условный групповой блок; конкретный тип не выбран
RAM_BITS_PER_CHIP = 1        # К565РУ5 = 64К×1
ROM_CELLS_PER_CHIP = 16384   # К573РФ, ~16К бит


def pack(logic_ge: int, ff_bits: int, alu_bits: int = 0,
         ram_words: int = 0, ram_bits: int = 0, rom_cells: int = 0):
    chips = {
        "логика (2И-НЕ и пр.)": math.ceil(logic_ge / GE_PER_LOGIC_CHIP),
        "K155ТМ2 (D-триггеры)": math.ceil(ff_bits / FF_PER_CHIP),
        "К584 (АЛУ-срезы)": math.ceil(alu_bits / ALU_SLICE_BITS) if alu_bits else 0,
        "перенос (тип не выбран)": math.ceil(math.ceil(alu_bits / ALU_SLICE_BITS) / 4) if alu_bits else 0,
        "К565РУ5 (ОЗУ)": math.ceil(ram_words / 65536) * ram_bits if ram_words else 0,
        "К573РФ (ПЗУ)": math.ceil(rom_cells / ROM_CELLS_PER_CHIP) if rom_cells else 0,
    }
    return chips


# Совместимое представление для потребителей старой сметы. Единственный
# источник состава и владельцев — register_map.py; алиасы не считают дважды.
REGISTER_SET = [
    (f"{r.id} ({r.title})", r.bits, r.count, r.certainty)
    for r in REGISTERS if not r.hardwired
]


def machine_blocks(include_assoc: bool, ram_words: int):
    """Блоки машины: (имя, GE, FF, АЛУ-бит, ОЗУ-слова, ОЗУ-бит, ПЗУ-ячейки)."""
    b = []
    # все регистры из полного набора
    for name, bits, cnt, note in REGISTER_SET:
        g, f = register(bits * cnt)
        b.append((f"{name} [{bits}×{cnt}]", g, f, 0, 0, 0, 0))
    # АЛУ-А (52 бита) + АЛУ-М
    g, _ = alu_additive(52)
    b.append(("АЛУ-А аддитивное (52 бита)", g, 0, 52, 0, 0, 0))
    g, f = alu_multiplicative(48)
    b.append(("АЛУ-М умножение/деление", g, f, 0, 0, 0, 0))
    # УУ + микрокод
    g, f = control_unit(6)
    b.append(("УУ (дешифратор/счётчик/флаги)", g, f, 0, 0, 0, 0))
    b.append(("микрокод (ПЗУ 512×64)", 0, 0, 0, 0, 0, 512 * 64))
    # тракт адреса/защита
    g, f = address_path(15)
    b.append(("тракт адреса (индекс+граница)", g, f, 0, 0, 0, 0))
    # Основное ОЗУ: 48 информационных + ДВА контрольных разряда.
    b.append(("ОЗУ 32К×50 (48+2)", 300, 0, 0, ram_words, 50, 0))
    # ассоциативная память (опционально)
    if include_assoc:
        g, f = associative_cache(16, 48, 15)
        b.append(("ассоциативная память (16×48)", g, f, 0, 0, 0, 0))
    # буферы/драйверы/прочее (~15 % логики)
    logic = sum(x[1] for x in b)
    ffs = sum(x[2] for x in b)
    b.append(("буферы/драйверы/синхро (15 %)", int(logic * 0.15), int(ffs * 0.05), 0, 0, 0, 0))
    return b


def logical_blocks():
    """Логический владелец -> (имя, GE, FF, АЛУ-бит, ПЗУ-бит, RAM-чипы).

    Это оценка ресурсов, не полный netlist. РП — 32 поля по 5 бит,
    а не ошибочная отдельная память УВУ 512×11.
    """
    U = {name: [] for name in BLOCKS}
    for r in REGISTERS:
        g, f = register(r.storage_bits)
        label = f"{r.id} ({r.title}) [{r.bits}×{r.count}]"
        if r.certainty == "estimate":
            label += " [оценка]"
        U[r.block].append((label, g, f, 0, 0, 0))
    rf = sum(r.storage_bits for r in REGISTERS if r.block.startswith("memory."))
    U["memory.operand"].append(("связь/шины/мультиплексоры (оценка)", rf * 2, 0, 0, 0, 0))
    g, f = control_unit(6)
    U["cu.microcode"].append(("дешифратор/счётчик/флаги", g, f, 0, 0, 0))
    U["cu.microcode"].append(("ПЗУ микрокода (512×64, оценка)", 0, 0, 0, 512 * 64, 0))
    U["cu.supervisor"].append(("логика управления (оценка)", 200, 0, 0, 0, 0))
    g, _ = alu_additive(52)
    U["au.datapath"].append(("АУ-А аддитивное (52 бита)", g, 0, 52, 0, 0))
    g, f = alu_multiplicative(48)
    U["au.datapath"].append(("АУ-М умножение/деление (внутренние FF — оценка)", g, f, 0, 0, 0))
    g, f = address_path(15)
    U["cu.address"].append(("тракт исполнительного адреса", g, f, 0, 0, 0))
    U["memory.store"].append(("управление буферами (оценка)", 300, 0, 0, 0, 0))
    return U


def unit_blocks():
    """Агрегация по логическим устройствам, НЕ по физическим стойкам."""
    units = {k: [] for k in ("БРУС", "УУ", "АУ", "УВУ")}
    for block, rows in logical_blocks().items():
        units[BLOCKS[block].unit].extend(rows)
    return units


def pack_unit(rows):
    ge = sum(r[1] for r in rows)
    ff = sum(r[2] for r in rows)
    alu = sum(r[3] for r in rows)
    rom = sum(r[4] for r in rows)
    pram = sum(r[5] for r in rows)
    chips = {}
    chips["логика"] = math.ceil(ge / GE_PER_LOGIC_CHIP)
    chips["К155ТМ2"] = math.ceil(ff / FF_PER_CHIP)
    if alu:
        slices = math.ceil(alu / ALU_SLICE_BITS)
        chips["К584"] = slices
        chips["перенос (тип не выбран)"] = math.ceil(slices / 4)
    if rom:
        chips["К573РФ"] = math.ceil(rom / ROM_CELLS_PER_CHIP)
    if pram:
        chips["К565РУ5 (РПА)"] = pram
    return ge, ff, chips


def report_units() -> None:
    units = unit_blocks()
    print(f"{'устройство':10s} {'вентилей':>9s} {'триггеров':>10s} {'корпусов':>9s}")
    print("-" * 46)
    total = 0
    for uname, rows in units.items():
        ge, ff, chips = pack_unit(rows)
        n = sum(chips.values())
        total += n
        detail = ", ".join(f"{k}×{v}" for k, v in chips.items() if v)
        print(f"{uname:10s} {ge:9d} {ff:10d} {n:9d}   {detail}")
    print("-" * 46)
    print(f"{'ИТОГО':10s} {'':>9s} {'':>10s} {total:9d}")
    print("Основное ОЗУ (32К×50), отдельно: 50 × К565РУ5 при параллельном слове")
    print("Предварительная смета; незавершённые узлы и электрические параметры не учтены полностью.")


def report_blocks() -> None:
    for name, rows in logical_blocks().items():
        spec = BLOCKS[name]
        ge, ff, _ = pack_unit(rows)
        print(f"{name} — {spec.title} ({spec.unit}): GE={ge}, FF={ff}")
        for label, *_ in rows:
            print(f"  {label}")
    print("Логические владельцы, не монтажная схема. [оценка] требует уточнения.")


def report(verbose: bool = False, include_assoc: bool = True) -> None:
    rows = machine_blocks(include_assoc=include_assoc, ram_words=32768)
    alu_bits = sum(x[3] for x in rows)
    ram_bits = sum(x[5] for x in rows)
    rom_cells = sum(x[6] for x in rows)
    logic = sum(x[1] for x in rows)
    ffs = sum(x[2] for x in rows)
    chips = pack(logic, ffs, alu_bits, 32768, ram_bits, rom_cells)
    total = sum(chips.values())

    if verbose:
        print(f"{'блок':38s} {'GE':>8s} {'FF':>6s}")
        print("-" * 56)
        for name, ge, ff, *_ in rows:
            print(f"{name:38s} {ge:8d} {ff:6d}")
        print("-" * 56)
    print(f"Логических вентилей (GE): {logic}")
    print(f"Триггерных бит:          {ffs}")
    print(f"АЛУ:                     {alu_bits} бит")
    print(f"ОЗУ:                     {32768} слов × {ram_bits} бит")
    print(f"ПЗУ микрокода:           {rom_cells} ячеек")
    print("Корпуса:")
    for k, v in chips.items():
        if v:
            print(f"  {k:26s} {v:6d}")
    print(f"ИТОГО корпусов: {total}")
    print("Предварительная GE-смета, не минимизированная BOM: см. chips/specs и candidate_models.py.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Вентильная смета БЭСМ-6 на К-серии")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--units", action="store_true", help="разбивка по БРУС/УУ/АУ/УВУ")
    ap.add_argument("--blocks", action="store_true", help="регистры по логическим блокам")
    ap.add_argument("--no-assoc", action="store_true", help="без ассоциативной памяти")
    args = ap.parse_args()
    if args.verify:
        verify_primitives()
        return
    if args.blocks:
        report_blocks()
        return
    if args.units:
        report_units()
        return
    report(args.verbose, include_assoc=not args.no_assoc)


if __name__ == "__main__":
    main()
