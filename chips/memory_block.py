"""Memory block: 32K×50 storage, page mapping/protection and store buffer.

Storage geometry is the experimental 32-lane RU5 model. RAS/CAS/refresh and
electrical timing remain unimplemented; this is a logical block.
"""
from __future__ import annotations

from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from candidate_models import FoldedRU5Memory  # noqa: E402
from frontend import PackageNetlist  # noqa: E402
from netlist import Circuit, Logic, bus_inputs, bus_value, mux2, not1  # noqa: E402
from register_map import RegisterBank  # noqa: E402

PAGE_WORDS = 1024
PAGES = 32
PAGE_BITS = 5
OFFSET_BITS = 10
MASK15 = (1 << 15) - 1
MASK50 = (1 << 50) - 1


def build_mapping_circuit():
    """Explicit NAND page map and protection selection.

    Address bits 0..9 are the offset and bits 10..14 are the mathematical page
    number. Two 32:1 mux trees share the five select bits: a five-bit tree picks
    the physical page field from `p0..p31`, a one-bit tree picks the matching
    protection bit from the 32-bit `prot32` mask. The selected page is wired
    above the untouched offset. No wrap, DRAM timing or pinout is implied.
    """
    c = Circuit("besm6-memory-mapping")
    address = c.input_bus("addr15", 15)
    pages = tuple(c.input_bus(f"p{page}", PAGE_BITS) for page in range(PAGES))
    protection = c.input_bus("prot32", PAGES)
    select = address[OFFSET_BITS:OFFSET_BITS + PAGE_BITS]
    select_bar = tuple(not1(c, bit) for bit in select)

    def mux32(data):
        layer = list(data)
        for level in range(PAGE_BITS):
            layer = [mux2(c, select[level], layer[i], layer[i + 1],
                          select_bar[level])
                     for i in range(0, len(layer), 2)]
        return layer[0]

    physical_page = tuple(
        mux32([pages[page][bit] for page in range(PAGES)])
        for bit in range(PAGE_BITS))
    protected = mux32(protection)
    c.output_bus("physical15", address[:OFFSET_BITS] + physical_page)
    c.output("protected", protected)
    return c


def mapping_inputs(address, pages, protection):
    """Build the full input vector for `build_mapping_circuit` from real state."""
    if type(address) is not int or not 0 <= address <= MASK15:
        raise ValueError("Address must fit 15 bits")
    if len(pages) != PAGES:
        raise ValueError("Page map must contain exactly 32 entries")
    inputs = bus_inputs("addr15", 15, address)
    for page, physical in enumerate(pages):
        if type(physical) is not int or not 0 <= physical < PAGES:
            raise ValueError(f"Physical page {page} must fit 5 bits")
        inputs.update(bus_inputs(f"p{page}", PAGE_BITS, physical))
    if type(protection) is not int or not 0 <= protection < (1 << PAGES):
        raise ValueError("Protection mask must fit 32 bits")
    inputs.update(bus_inputs("prot32", PAGES, protection))
    return inputs


class MappingError(ValueError):
    pass


class _PagesView(list):
    """A list snapshot of the RP cells whose item writes update those cells.

    ``PageMap.pages`` returns a fresh view on every access.  Reading behaves as
    a plain list.  ``view[index] = value`` and slice assignment write through to
    the canonical RP cells, so existing code that mutates the returned list does
    not silently diverge from the register bank.  Structural mutations
    (``append``/``extend``/``pop``) only change this snapshot and are not a page
    assignment; use ``set_page`` or assign the whole ``PageMap.pages`` property.
    """

    def __init__(self, cells):
        super().__init__(cell.value for cell in cells)
        self._cells = cells

    def _write_cell(self, index, value):
        if type(index) is not int or not 0 <= index < PAGES:
            raise IndexError(index)
        if type(value) is not int or not 0 <= value < PAGES:
            raise ValueError("Physical page must fit 5 bits")
        self._cells[index].clock(value)

    def __setitem__(self, index, value):
        if isinstance(index, slice):
            values = list(value)
            targets = range(*index.indices(PAGES))
            if len(values) != len(targets):
                raise ValueError("Slice assignment size mismatch")
            for target, physical in zip(targets, values):
                self._write_cell(target, physical)
            super().__setitem__(index, values)
            return
        self._write_cell(index, value)
        super().__setitem__(index, value)


class PageMap:
    """Page assignment and protection backed by the canonical RZ/RP cells.

    RZ (32 bits) is the protection mask and RP[0..31] (5 bits each) are the
    mathematical-page fields.  When a bank is supplied those bank cells are the
    only storage; otherwise a private ``RegisterBank(IntCell)`` is created so
    the block still owns the canonical registers.  ``pages`` and ``protection``
    are adapters over those cells, not separate state.
    """

    def __init__(self, bank=None):
        self.registers = bank or RegisterBank(IntCell)
        self._rz = self.registers.register("RZ")
        self._rp = tuple(self.registers.register("RP", page) for page in range(PAGES))
        # Defaults match the historical wiring: identity map, no protection.
        self.pages = list(range(PAGES))
        self.protection = 0
        self.circuit = build_mapping_circuit()
        self.packages = PackageNetlist(self.circuit)

    @property
    def pages(self):
        return _PagesView(self._rp)

    @pages.setter
    def pages(self, values):
        values = list(values)
        if len(values) != PAGES:
            raise ValueError("Page map must contain exactly 32 entries")
        for physical in values:
            if type(physical) is not int or not 0 <= physical < PAGES:
                raise ValueError("Physical page must fit 5 bits")
        for cell, physical in zip(self._rp, values):
            cell.clock(physical)

    @property
    def protection(self):
        return self._rz.value

    @protection.setter
    def protection(self, mask):
        if type(mask) is not int or not 0 <= mask < (1 << PAGES):
            raise ValueError("Protection mask must fit 32 bits")
        self._rz.clock(mask)

    def set_page(self, mathematical_page, physical_page):
        if not 0 <= mathematical_page < PAGES or not 0 <= physical_page < PAGES:
            raise IndexError("Page out of range")
        self._rp[mathematical_page].clock(physical_page)

    def translate(self, address):
        if not 0 <= address <= MASK15:
            raise ValueError("Address must fit 15 bits")
        page = address // PAGE_WORDS
        return self._rp[page].value * PAGE_WORDS + address % PAGE_WORDS

    def set_protected(self, page, protected=True):
        if not 0 <= page < PAGES:
            raise IndexError(page)
        mask = 1 << page
        current = self._rz.value
        self.protection = (current | mask) if protected else (current & ~mask)

    def is_protected(self, page):
        return bool(self._rz.value & (1 << page))

    def _evaluate(self, address):
        inputs = mapping_inputs(address, [cell.value for cell in self._rp],
                                self._rz.value)
        return self.circuit.evaluate(inputs)

    def evaluate_translate(self, address):
        """Observe the NAND page mux; the RP cells are the only mapping state."""
        return bus_value(self._evaluate(address), "physical15", 15)

    def evaluate_protected(self, address_or_page, address_form=True):
        """Observe the NAND protection mux; the RZ cell is the only mask state."""
        if type(address_form) is not bool:
            raise TypeError("address_form must be bool")
        if type(address_or_page) is not int:
            raise ValueError("address_or_page must be an integer")
        if address_form:
            address = address_or_page
            if not 0 <= address <= MASK15:
                raise ValueError("Address must fit 15 bits")
            page = address // PAGE_WORDS
        else:
            page = address_or_page
            if not 0 <= page < PAGES:
                raise IndexError("Page must be 0..31")
            address = page * PAGE_WORDS
        level = self._evaluate(address)["protected"]
        if level not in (Logic.ZERO, Logic.ONE):
            raise ValueError(f"protected output is not deterministic: {level}")
        return level is Logic.ONE

    def resources(self):
        gates = self.circuit.resources()
        packages = self.packages.report()
        return {
            "nand_gates": gates["nand_gates"],
            "max_logic_depth": gates["max_logic_depth"],
            "max_internal_input_loads": gates["max_internal_input_loads"],
            "packages": packages["packages"],
            "part": packages["part"],
            "unused_nand_sections": packages["unused_sections"],
            "pages": PAGES,
            "page_bits": PAGE_BITS,
            "offset_bits": OFFSET_BITS,
            "unmodelled": ["DRAM RAS/CAS/refresh", "gate delays", "fan-out",
                           "pinout", "electrical BOM"],
            "scope": "logical translation and protection only; no timing",
        }

    def verify(self):
        """Cross-check the NAND muxes against `translate`/`is_protected`.

        The fast Python path stays authoritative; this method only observes and
        compares, using the current RZ/RP cell contents.
        """
        rng = random.Random(0x4D4150)  # 'MAP'
        offsets = (0, 1, PAGE_WORDS // 2 - 1, PAGE_WORDS // 2,
                   PAGE_WORDS - 2, PAGE_WORDS - 1)
        checked = 0
        for page in range(PAGES):
            for offset in offsets:
                address = page * PAGE_WORDS + offset
                actual = self.evaluate_translate(address)
                expected = self.translate(address)
                if actual != expected:
                    raise AssertionError(
                        f"translate mismatch at {address:#06x}: {actual} != {expected}")
                if self.evaluate_protected(address) != self.is_protected(page):
                    raise AssertionError(
                        f"protection mismatch at {address:#06x}")
                checked += 2
        random_addresses = [rng.randrange(1 << 15) for _ in range(256)]
        for address in random_addresses:
            page = address // PAGE_WORDS
            if self.evaluate_translate(address) != self.translate(address):
                raise AssertionError(f"translate mismatch at {address:#06x}")
            if self.evaluate_protected(address) != self.is_protected(page):
                raise AssertionError(f"protection mismatch at {address:#06x}")
            checked += 2
        for page in range(PAGES):
            if self.evaluate_protected(page, address_form=False) != self.is_protected(page):
                raise AssertionError(f"page-form protection mismatch at page {page}")
            checked += 1
        saved = self.protection
        try:
            for bit in (0, PAGES - 1):
                self.protection = 1 << bit
                for page in range(PAGES):
                    expected = page == bit
                    for address in (page * PAGE_WORDS,
                                    page * PAGE_WORDS + PAGE_WORDS - 1):
                        if self.evaluate_protected(address) != expected:
                            raise AssertionError(
                                f"protection bit {bit} mismatch at {address:#06x}")
                        if self.is_protected(page) != expected:
                            raise AssertionError(
                                f"fast protection bit {bit} mismatch at page {page}")
                        checked += 2
                    if self.evaluate_protected(page, address_form=False) != expected:
                        raise AssertionError(
                            f"protection bit {bit} page mismatch at page {page}")
                    checked += 1
        finally:
            self.protection = saved
        return {
            "checked": checked,
            "pages": PAGES,
            "boundary_offsets": list(offsets),
            "random_addresses": len(random_addresses),
            "protection_bits": [0, PAGES - 1],
            "passed": True,
        }


class MemoryBlock:
    def __init__(self, lanes=32, bank=None):
        self.storage = FoldedRU5Memory(lanes)
        self.mapping = PageMap(bank=bank)
        self.registers = self.mapping.registers

    def read_raw(self, physical_address):
        return self.storage.read_raw(physical_address)

    def write_raw(self, physical_address, raw):
        self.storage.write_raw(physical_address, raw)

    def read_math(self, mathematical_address, operand=True):
        page = mathematical_address // PAGE_WORDS
        if operand and self.mapping.is_protected(page):
            raise MappingError(f"Protected page {page}")
        return self.storage.read_raw(self.mapping.translate(mathematical_address))

    def write_math(self, mathematical_address, raw):
        page = mathematical_address // PAGE_WORDS
        if self.mapping.is_protected(page):
            raise MappingError(f"Protected page {page}")
        self.storage.write_raw(self.mapping.translate(mathematical_address), raw)


class StoreBuffer:
    """Deferred writes remember the physical target accepted at enqueue time."""

    def __init__(self, capacity=8):
        if capacity < 1:
            raise ValueError("Capacity must be positive")
        self.capacity = capacity
        self.entries = []

    def enqueue(self, physical_address, raw):
        if not 0 <= physical_address <= MASK15:
            raise ValueError("Physical address must fit 15 bits")
        if type(raw) is not int or not 0 <= raw <= MASK50:
            raise ValueError("Raw word must fit 50 bits")
        if len(self.entries) >= self.capacity:
            return False
        self.entries.append((physical_address, raw))
        return True

    def commit_next(self, memory):
        if not self.entries:
            return None
        address, raw = self.entries.pop(0)
        memory.write_raw(address, raw)
        return address, raw

    @property
    def pending(self):
        return len(self.entries)

    def clear(self):
        self.entries.clear()
