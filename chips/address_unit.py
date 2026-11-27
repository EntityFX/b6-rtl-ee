"""Address path block: M0–M15, C/ApplyC and effective address.

Uses the single register registry. All values are explicit; M0 is wiring, C and
M16 are one cell. The effective address is available both as a fast integer
formula and as an explicit zero-delay NAND network built from the same cells.
This is a logical block, not a verified chip twin: no pin numbers, gate delays
or electrical properties are claimed.
"""
from __future__ import annotations

from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from frontend import PackageNetlist  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, adder, and2, bus_inputs, bus_value,
)
from register_map import RegisterBank  # noqa: E402

MASK15 = (1 << 15) - 1


class IntCell:
    def __init__(self, bits, value=0):
        self.bits = bits
        self.mask = (1 << bits) - 1
        self.value = value & self.mask

    def clock(self, value):
        if type(value) is not int:
            raise TypeError("Register value must be an integer")
        self.value = value & self.mask


def build_address_circuit():
    """Explicit NAND network for ``(addr + m + apply_c * c) mod 2**15``.

    ``addr``, ``m`` and ``c`` are 15-bit buses. C is qualified by ``and2`` with
    ``apply_c`` and both additions are ordinary ripple-carry adders; the final
    carry is intentionally dropped, which is the 15-bit wrap.
    """
    c = Circuit("besm6-address")
    address = c.input_bus("addr", 15)
    modifier = c.input_bus("m", 15)
    applied = c.input("apply_c")
    modifier_c = c.input_bus("c", 15)

    applied_c = tuple(and2(c, bit, applied) for bit in modifier_c)
    with_modifier, _ = adder(c, address, modifier)
    effective, _ = adder(c, with_modifier, applied_c)
    c.output_bus("ea", effective)
    return c


class AddressUnit:
    def __init__(self, bank=None):
        self.registers = bank or RegisterBank(IntCell)
        self._m = [self.registers.register(f"M{i}") for i in range(16)]
        self.circuit = build_address_circuit()
        self.packages = PackageNetlist(self.circuit)

    def get_m(self, index):
        if not 0 <= index < 16:
            raise IndexError(index)
        return self._m[index].value

    def set_m(self, index, value):
        if not 0 <= index < 16:
            raise IndexError(index)
        if index == 0:
            # M0 is a wired zero; a write is ignored after validation.
            if type(value) is not int:
                raise TypeError("M0 value must be an integer")
            return
        self.registers.clock({(f"M{index}", 0): value & MASK15})

    @property
    def c(self):
        return self.registers.register("C").value

    @c.setter
    def c(self, value):
        self.registers.clock({("C", 0): value & MASK15})

    @property
    def apply_c(self):
        return bool(self.registers.register("ApplyC").value)

    @apply_c.setter
    def apply_c(self, value):
        self.registers.clock({("ApplyC", 0): int(bool(value))})

    def effective(self, address, index=0, apply_c=None):
        if not 0 <= address <= MASK15:
            raise ValueError("Address must fit 15 bits")
        if not 0 <= index < 16:
            raise IndexError(index)
        use_c = self.apply_c if apply_c is None else bool(apply_c)
        value = address + self.get_m(index) + (self.c if use_c else 0)
        return value & MASK15

    def evaluate_effective(self, address, index=0, apply_c=None):
        """Observe the NAND network driven by the real M/C/ApplyC cells.

        This is a read-only cross-check, not another state owner: the cells are
        only read here, and ``apply_c`` overrides just the ApplyC input of this
        observation. The fast path remains :meth:`effective`.
        """
        if not 0 <= address <= MASK15:
            raise ValueError("Address must fit 15 bits")
        if not 0 <= index < 16:
            raise IndexError(index)
        use_c = self.apply_c if apply_c is None else bool(apply_c)
        inputs = {}
        inputs.update(bus_inputs("addr", 15, address))
        inputs.update(bus_inputs("m", 15, self.get_m(index)))
        inputs.update(bus_inputs("c", 15, self.c))
        inputs["apply_c"] = int(use_c)
        return bus_value(self.circuit.evaluate(inputs), "ea", 15)

    def page(self, address):
        if not 0 <= address <= MASK15:
            raise ValueError("Address must fit 15 bits")
        return address >> 10

    def clear(self):
        for index in range(16):
            self.set_m(index, 0)
        self.c = 0
        self.apply_c = False

    def resources(self):
        gates = self.circuit.resources()
        packages = self.packages.report()
        return {
            "nand_gates": gates["nand_gates"],
            "packages": packages["packages"],
            "part": packages["part"],
            "unused_nand_sections": packages["unused_sections"],
            "max_logic_depth": gates["max_logic_depth"],
            "max_internal_input_loads": gates["max_internal_input_loads"],
            "owners": {"cu.address": sorted(self.registers.blocks["cu.address"])},
            "scope": "logical address modification; no pinout, delays or electrical BOM",
        }

    def verify(self, samples=256):
        """Cross-check the NAND result against ``effective`` on real cells.

        Boundary vectors cover every M index, both ApplyC values and all-zero /
        all-one operands; pseudo-random vectors follow. M0, both ApplyC states
        and 15-bit overflow are checked explicitly. Register cells are restored
        afterwards, because verification is an observation.
        """
        saved_m = [self._m[i].value for i in range(16)]
        saved_c = self.c
        saved_apply = self.apply_c
        checked = 0
        vectors = 0
        try:
            def compare(address, index, expected_index=None):
                nonlocal checked, vectors
                actual = self.evaluate_effective(
                    address, index, None if expected_index is None else expected_index)
                expected = self.effective(
                    address, index, None if expected_index is None else expected_index)
                if actual != expected:
                    raise AssertionError(
                        f"effective address mismatch: {actual:04X} != {expected:04X} "
                        f"addr={address:04X} M{index}={self.get_m(index):04X} "
                        f"C={self.c:04X} ApplyC={int(self.apply_c)}")
                checked += 1
                vectors += 1

            # M0 is wiring: a write of all ones cannot change its contribution.
            self.set_m(0, MASK15)
            if self.get_m(0) != 0:
                raise AssertionError("M0 is not wired to zero")
            self.c = MASK15
            for flag in (False, True):
                self.apply_c = flag
                compare(0, 0)
                compare(MASK15, 0)

            # 15-bit overflow: all operands at maximum, with and without C.
            self.registers.clock({("M1", 0): MASK15, ("C", 0): MASK15})
            for flag in (False, True):
                self.apply_c = flag
                compare(MASK15, 1)

            boundaries = (0, 1, 2, 0x3FFF, 0x4000, 0x7FFE, 0x7FFF)
            operands = (0, 1, 0x7FFE, 0x7FFF)
            for position, address in enumerate(boundaries):
                for index in range(16):
                    modifier = 0 if index == 0 else operands[(position + index) % 4]
                    self._m[index].clock(modifier)
                    for c_value in operands:
                        self.c = c_value
                        for flag in (False, True):
                            self.apply_c = flag
                            compare(address, index)

            rng = random.Random(0xAD15)
            for _ in range(samples):
                index = rng.randrange(16)
                if index:
                    self._m[index].clock(rng.getrandbits(15))
                self.c = rng.getrandbits(15)
                self.apply_c = bool(rng.getrandbits(1))
                address = rng.getrandbits(15)
                compare(address, index)
                # Also override ApplyC explicitly, independent of the cell.
                compare(address, index, not self.apply_c)

            return {
                "checked": checked,
                "vectors": vectors,
                "gates": len(self.circuit.gates),
            }
        finally:
            for index in range(16):
                self._m[index].clock(saved_m[index])
            self.c = saved_c
            self.apply_c = saved_apply
