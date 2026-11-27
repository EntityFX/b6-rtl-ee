"""Single logical register-file view over one shared ``RegisterBank``.

This block is only an access layer. It stores references to cells that already
belong to one bank, resolves canonical names and registry aliases through that
bank, and enforces the widths from ``chips/register_map.py``. It never
allocates a second copy of register state and does not implement read/write
ports, address decoding or clock timing.

``report`` describes the registry owner and certainty of every register. That
is an allocation inventory, not a claim that the owning blocks are implemented
or that every allocated register is actually driven at run time.

Source contract: ``chips/register_map.py``. Logical storage only: no pinout,
delays or electrical BOM are claimed.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from register_map import BLOCKS, REGISTERS, RegisterBank  # noqa: E402


class RegisterFile:
    """Read/write view of canonical registers in a single shared bank.

    ``bank`` is used as-is when supplied; otherwise a new ``RegisterBank`` is
    built from ``cell_factory``. In both cases the bank owns the cells and this
    object keeps only references to them. M0 remains the bank's hardwired zero
    and ignores every write after validation.
    """

    def __init__(self, bank=None, cell_factory=IntCell):
        self.bank = RegisterBank(cell_factory) if bank is None else bank
        self.registers = self.bank
        self.blocks = self.bank.blocks
        self._specs = {spec.id: spec for spec in REGISTERS}
        self._aliases = {
            name: spec.id
            for spec in REGISTERS
            for name in (spec.id, *spec.aliases)
        }
        self._cells = {
            spec.id: tuple(self.bank.register(spec.id, index)
                           for index in range(spec.count))
            for spec in REGISTERS
        }

    # --- validation --------------------------------------------------------
    def _spec(self, name):
        if not isinstance(name, str) or name not in self._aliases:
            raise KeyError(f"Unknown register: {name!r}")
        return self._specs[self._aliases[name]]

    @staticmethod
    def _index(spec, index):
        if type(index) is not int:
            raise TypeError(f"Register index must be an integer: {index!r}")
        if not 0 <= index < spec.count:
            raise IndexError(
                f"{spec.id} index out of range: 0..{spec.count - 1}, got {index}")
        return index

    @staticmethod
    def _value(spec, value):
        if type(value) is not int:
            raise TypeError(f"{spec.id} value must be an integer: {value!r}")
        limit = (1 << spec.bits) - 1
        if not 0 <= value <= limit:
            raise ValueError(
                f"{spec.id} value must fit {spec.bits} bits: 0..{limit}, got {value}")
        return value

    def _group(self, spec, values):
        if isinstance(values, (str, bytes, bytearray)):
            raise TypeError(f"{spec.id} group must be an integer sequence")
        try:
            items = tuple(values)
        except TypeError:
            raise TypeError(
                f"{spec.id} group must be an integer sequence") from None
        if len(items) != spec.count:
            raise ValueError(
                f"{spec.id} needs {spec.count} values, got {len(items)}")
        for value in items:
            self._value(spec, value)
        return items

    # --- scalar access -----------------------------------------------------
    def read(self, name, index=0):
        spec = self._spec(name)
        index = self._index(spec, index)
        return self.bank.register(name, index).value

    def write(self, name, value, index=0):
        spec = self._spec(name)
        index = self._index(spec, index)
        value = self._value(spec, value)
        if spec.hardwired:
            return
        self.bank.register(name, index).clock(value)

    # --- group access ------------------------------------------------------
    def read_group(self, name):
        spec = self._spec(name)
        return tuple(cell.value for cell in self._cells[spec.id])

    def write_group(self, name, values):
        spec = self._spec(name)
        items = self._group(spec, values)
        if spec.hardwired:
            return
        for cell, value in zip(self._cells[spec.id], items):
            cell.clock(value)

    # --- state -------------------------------------------------------------
    def snapshot(self):
        """Canonical-name snapshot only; aliases never add keys."""
        return {
            spec.id: tuple(cell.value for cell in self._cells[spec.id])
            for spec in REGISTERS
        }

    def clear(self, names=None):
        """Zero the selected groups, or every group when ``names`` is None.

        All names are resolved before any cell is touched, so an unknown name
        leaves the file unchanged. M0 writes are ignored by its wired-zero cell.
        """
        if names is None:
            specs = tuple(self._specs.values())
        else:
            if isinstance(names, str):
                requested = (names,)
            else:
                try:
                    requested = tuple(names)
                except TypeError:
                    raise TypeError(
                        "names must be a register name or an iterable of names"
                    ) from None
            specs = []
            seen = set()
            for name in requested:
                spec = self._spec(name)
                if spec.id not in seen:
                    seen.add(spec.id)
                    specs.append(spec)
        for spec in specs:
            if spec.hardwired:
                continue
            for cell in self._cells[spec.id]:
                cell.clock(0)

    def report(self):
        """Registry inventory and observed contents; no implementation claim."""
        specs = tuple(REGISTERS)
        return {
            "owners": {
                block: sorted(spec.id for spec in specs if spec.block == block)
                for block in BLOCKS
            },
            "status": {spec.id: spec.certainty for spec in specs},
            "registers": {
                spec.id: {
                    "title": spec.title,
                    "bits": spec.bits,
                    "count": spec.count,
                    "owner": spec.block,
                    "status": spec.certainty,
                    "source": spec.source,
                    "aliases": list(spec.aliases),
                    "hardwired": spec.hardwired,
                }
                for spec in specs
            },
            "allocated_storage_bits": sum(spec.storage_bits for spec in specs),
            "contents": self.snapshot(),
            "unmodelled": [
                "read/write ports, address decoding and write-enable strobes",
                "load/hold/capture timing and clock distribution",
                "simultaneous access, conflict and bypass policy",
                "which owning blocks actually drive each allocated register",
                "parity, protection and diagnostic control bits",
                "gate-level implementation, pinout, delays and electrical BOM",
            ],
            "scope": ("single logical access view over a shared RegisterBank; "
                      "allocation only, not a read/write-port or block "
                      "implementation claim"),
        }


if __name__ == "__main__":
    import json

    print(json.dumps(RegisterFile().report(), indent=2, sort_keys=True))
