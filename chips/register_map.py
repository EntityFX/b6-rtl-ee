"""Logical register ownership; rack placement is reference metadata only.

This is an explicit design inventory, not a claim of implemented circuitry.
Widths marked 'estimate' must be resolved before producing a netlist.
Source paths are relative to the reference repository ../besm6.net.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BlockSpec:
    id: str
    unit: str
    title: str
    role: str


BLOCKS = {
    b.id: b for b in (
        BlockSpec("cu.fetch", "УУ", "Выборка команд", "адрес и полуслово следующей команды"),
        BlockSpec("cu.address", "УУ", "Адресная модификация", "индексы и отложенная модификация"),
        BlockSpec("cu.decode", "УУ", "Декодирование и выдача", "РК/РР/ПР и передача команды в АУ"),
        BlockSpec("cu.supervisor", "УУ", "Управление и перехваты", "режим, возвраты, сравнение адресов"),
        BlockSpec("cu.microcode", "УУ", "Микропоследователь", "проектное управление, не историческая раскладка"),
        BlockSpec("memory.operand", "БРУС", "Буферы операндов", "БРЧ и передача числа в АУ"),
        BlockSpec("memory.instruction", "БРУС", "Буферы командных слов", "БРС и адресные теги"),
        BlockSpec("memory.store", "БРУС", "Отложенная запись", "БРЗ и сохранённая цель записи"),
        BlockSpec("memory.mapping", "БРУС", "Приписка и защита", "преобразование и проверка адреса"),
        BlockSpec("interrupt.main", "БРУС", "Главные прерывания", "главный регистр и маска"),
        BlockSpec("au.queue", "АУ", "Очередь арифметических команд", "БАК; слот освобождается по ПВР"),
        BlockSpec("au.datapath", "АУ", "Арифметический тракт", "СМ/РМР, арифметика и публикация результата"),
        BlockSpec("io.interrupt", "УВУ", "Прерывания периферии", "регистр и маска периферии"),
    )
}


@dataclass(frozen=True)
class RegisterSpec:
    id: str
    title: str
    bits: int
    count: int
    block: str
    rack: str
    source: str
    certainty: str = "reference"
    aliases: tuple[str, ...] = ()
    hardwired: bool = False

    @property
    def storage_bits(self) -> int:
        return 0 if self.hardwired else self.bits * self.count


CPU = "src/Besm6.Runtime/Machine/MachineCore.Inspection.Registers.cs"
MEM = "src/Besm6.Processor/Memory/PageAssignment.cs"
PANEL = "docs/lamp-panel.md"
BAK = "src/Besm6.Runtime/Timing/Arithmetic/ArithmeticCommandBuffer.cs"
OLD_BUDGET = "sim/chips/chip_budget.py (previous engineering estimate)"

# Canonical names are stable API identifiers. Aliases NEVER allocate storage.
REGISTERS = (
    RegisterSpec("A", "СМ, сумматор", 48, 1, "au.datapath", "АУ", CPU, aliases=("СМ",)),
    RegisterSpec("Y", "РМР", 48, 1, "au.datapath", "АУ", CPU, aliases=("РМР",)),
    RegisterSpec("K", "СчАК", 15, 1, "cu.fetch", "УУ", CPU),
    RegisterSpec("H", "Правое полуслово", 1, 1, "cu.fetch", "УУ", CPU),
    RegisterSpec("C", "Отложенный модификатор", 15, 1, "cu.address", "УУ", CPU, aliases=("M16",)),
    RegisterSpec("ApplyC", "Применить C", 1, 1, "cu.address", "УУ", CPU),
    RegisterSpec("M0", "Нулевой индекс", 15, 1, "cu.address", "УУ", CPU, hardwired=True),
    *(RegisterSpec(f"M{i}", f"Индекс {i}", 15, 1, "cu.address", "УУ", CPU)
      for i in range(1, 16)),
    RegisterSpec("R", "Режим арифметики", 6, 1, "cu.supervisor", "УУ", CPU),
    RegisterSpec("M17", "Флаги управления", 15, 1, "cu.supervisor", "УУ", CPU,
                 aliases=("controlFlags",)),
    RegisterSpec("M23", "Сохранённые флаги и режим", 15, 1, "cu.supervisor", "УУ", CPU),
    RegisterSpec("M26", "Возврат из экстракода", 15, 1, "cu.supervisor", "УУ", CPU),
    RegisterSpec("M27", "Возврат из прерывания", 15, 1, "cu.supervisor", "УУ", CPU),
    RegisterSpec("M28", "Сравнение адреса команды", 16, 1, "cu.supervisor", "УУ", CPU),
    RegisterSpec("M29", "Сравнение адреса операнда", 16, 1, "cu.supervisor", "УУ", CPU),
    RegisterSpec("RK", "РК", 48, 1, "cu.decode", "УУ", OLD_BUDGET, "estimate"),
    RegisterSpec("RR", "РР", 24, 1, "cu.decode", "УУ", OLD_BUDGET, "estimate"),
    RegisterSpec("PR", "ПР", 24, 1, "cu.decode", "УУ", OLD_BUDGET, "estimate"),
    RegisterSpec("VR", "ВР, входной регистр", 48, 1, "cu.decode", "УУ", OLD_BUDGET, "estimate"),
    RegisterSpec("BAK", "БАК", 17, 4, "au.queue", "АУ", BAK),
    RegisterSpec("BRCH", "БРЧ", 50, 4, "memory.operand", "БРУС", PANEL),
    RegisterSpec("BRS", "БРС", 50, 4, "memory.instruction", "БРУС", PANEL),
    RegisterSpec("BAS", "Адреса БРС", 15, 4, "memory.instruction", "БРУС", PANEL),
    RegisterSpec("BRZ", "БРЗ", 50, 8, "memory.store", "БРУС", PANEL),
    RegisterSpec("BAZ", "Адреса БРЗ", 15, 8, "memory.store", "БРУС", OLD_BUDGET, "estimate"),
    RegisterSpec("RZ", "Защита операндов", 32, 1, "memory.mapping", "БРУС", MEM),
    RegisterSpec("RP", "Поля приписки страниц (32К)", 5, 32, "memory.mapping", "БРУС", MEM),
    RegisterSpec("GRP", "Главный регистр прерываний", 48, 1, "interrupt.main", "БРУС", CPU),
    RegisterSpec("IRQ_MASK", "Маска главных прерываний", 48, 1, "interrupt.main", "БРУС", CPU),
    RegisterSpec("PRP", "Регистр прерываний периферии", 24, 1, "io.interrupt", "УВУ", CPU),
    RegisterSpec("PRP_MASK", "Маска прерываний периферии", 24, 1, "io.interrupt", "УВУ", CPU),
    RegisterSpec("UCOMMAND", "Проектный регистр микрокоманды", 48, 1,
                 "cu.microcode", "УУ", OLD_BUDGET, "estimate"),
)


def validate_register_map(registers=REGISTERS) -> None:
    names = set()
    for spec in registers:
        if spec.block not in BLOCKS:
            raise ValueError(f"Unknown owner: {spec.id}: {spec.block}")
        if spec.bits <= 0 or spec.count <= 0:
            raise ValueError(f"Invalid size: {spec.id}")
        for name in (spec.id, *spec.aliases):
            if name in names:
                raise ValueError(f"Duplicate register/alias: {name}")
            names.add(name)


validate_register_map()


class ConstantZero:
    """M0 is wiring, not fifteen flip-flops."""
    def __init__(self, n):
        self.n = n
        self.value = 0

    def clock(self, value):
        pass


class RegisterBank:
    """Single storage owner per register; concrete cells supplied by the caller.

    Allocation does not imply that the CPU drives every listed register.
    clock() commits already calculated next-state values, not combinational logic.
    """
    def __init__(self, factory):
        self.blocks = {name: {} for name in BLOCKS}
        self._entries = {}
        self._canonical = {}
        for spec in REGISTERS:
            make = ConstantZero if spec.hardwired else factory
            cells = tuple(make(spec.bits) for _ in range(spec.count))
            self.blocks[spec.block][spec.id] = cells
            self._entries[spec.id] = cells
            for name in (spec.id, *spec.aliases):
                self._canonical[name] = spec.id

    def register(self, name, index=0):
        cells = self._entries[self._canonical[name]]
        if not 0 <= index < len(cells):
            raise IndexError(index)
        return cells[index]

    def snapshot(self):
        return {name: tuple(cell.value for cell in cells)
                for name, cells in self._entries.items()}

    def clock(self, updates):
        """Commit {(name, index): value}; reject ambiguous alias writes atomically."""
        pending = {}
        for (name, index), value in updates.items():
            canonical = self._canonical[name]
            cell = self.register(name, index)
            key = canonical, index
            if key in pending:
                raise ValueError(f"Multiple writes to {canonical}[{index}]")
            if not isinstance(value, int):
                raise TypeError(f"Not an integer: {canonical}[{index}]")
            pending[key] = cell, value
        for cell, value in pending.values():
            cell.clock(value)
