"""Fetch/front-end and package-level netlist blocks.

The fetch unit has no instruction cache: BESM self-modification requires reading
the actual half-word. The issue stage connects a decoded command to the BAK.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from netlist import (  # noqa: E402
    FUNCTIONAL_PART, Circuit, Logic, adder, bus_inputs, bus_value, mux2, not1,
)
from sequential import ArithmeticCommandBuffer, ArithmeticPipeline  # noqa: E402

MASK15 = (1 << 15) - 1
MASK24 = (1 << 24) - 1
MASK48 = (1 << 48) - 1


def build_halfword_circuit():
    """NAND network selecting the upper (half=0) or lower (half=1) half-word.

    ``word`` is a 48-bit bus. Every output bit is a ``mux2``; the inverted
    select is shared. An unknown select propagates X unless both candidate
    data bits are zero, in which case the NAND network still resolves to zero.
    """
    c = Circuit("besm6-fetch-halfword")
    word = c.input_bus("word", 48)
    half = c.input("half")
    half_bar = not1(c, half)
    selected = tuple(
        mux2(c, half, word[24 + i], word[i], select_bar=half_bar)
        for i in range(24))
    c.output_bus("half", selected)
    return c


def build_kh_circuit():
    """NAND network for the K/H increment and branch decision.

    ``k`` is a 15-bit bus, ``branch_addr`` is a 15-bit bus. The increment is an
    ordinary ``adder`` with the constant one; the dropped final carry is the
    modulo-2**15 wrap. A branch has priority: it loads ``branch_addr`` and
    clears H. Otherwise H=1 toggles to zero together with the increment, and
    H=0 becomes one with K unchanged.
    """
    c = Circuit("besm6-fetch-kh")
    k = c.input_bus("k", 15)
    h = c.input("h")
    branch = c.input("branch")
    branch_addr = c.input_bus("branch_addr", 15)

    increment = (c.one,) + (c.zero,) * 14
    incremented, _ = adder(c, k, increment)
    branch_bar = not1(c, branch)
    h_bar = not1(c, h)
    # branch=1 -> branch_addr; branch=0 -> h=1 ? k+1 : k.
    advanced = tuple(
        mux2(c, h, k[i], incremented[i], select_bar=h_bar)
        for i in range(15))
    next_k = tuple(
        mux2(c, branch, advanced[i], branch_addr[i],
             select_bar=branch_bar)
        for i in range(15))
    # branch=1 -> 0; branch=0 -> not h.
    next_h = mux2(c, branch, h_bar, c.zero, select_bar=branch_bar)
    c.output_bus("k_next", next_k)
    c.output("h_next", next_h)
    return c


def _single_level(level, name):
    if level not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"{name} is unknown/high-impedance: {level!r}")
    return 1 if level is Logic.ONE else 0


class FetchUnit:
    def __init__(self, bank=None):
        # K/H are canonical registers when a shared bank is supplied.  The
        # standalone constructor keeps plain integer fields for old tests.
        self.registers = bank
        self._k_cell = bank.register("K") if bank is not None else None
        self._h_cell = bank.register("H") if bank is not None else None
        self._k = 0
        self._half = 0
        self.halted = False
        self.circuit = build_halfword_circuit()
        self.kh_circuit = build_kh_circuit()
        self.packages = PackageNetlist(self.circuit)
        self.kh_packages = PackageNetlist(self.kh_circuit)

    @property
    def k(self):
        return self._k_cell.value if self._k_cell is not None else self._k

    @k.setter
    def k(self, value):
        if self._k_cell is not None:
            self._k_cell.clock(value & MASK15)
        else:
            self._k = value

    @property
    def half(self):
        return self._h_cell.value if self._h_cell is not None else self._half

    @half.setter
    def half(self, value):
        if self._h_cell is not None:
            self._h_cell.clock(int(bool(value)))
        else:
            self._half = value

    def fetch(self, read):
        if self.halted:
            return None
        if not 0 <= self.k <= MASK15:
            raise ValueError("K must fit 15 bits")
        word = read(self.k)
        if type(word) is not int or not 0 <= word < (1 << 48):
            raise ValueError("Memory must return a 48-bit word")
        return (word >> 24) & 0xFFFFFF if self.half == 0 else word & 0xFFFFFF

    def advance(self):
        if self.half == 0:
            self.half = 1
        else:
            self.half = 0
            self.k = (self.k + 1) & MASK15

    def branch(self, address):
        if not 0 <= address <= MASK15:
            raise ValueError("Branch address must fit 15 bits")
        self.k = address
        self.half = 0

    def start_at(self, address):
        self.branch(address)

    def stop(self):
        self.halted = True

    def step(self, read):
        half = self.fetch(read)
        if half is not None:
            self.advance()
        return half

    def fetch_gate(self, word):
        """Observe half-word selection through the NAND network.

        The real ``self.half`` drives the select input; no copy of it is kept.
        A halted unit has no fetched half-word, so this returns ``None`` like
        :meth:`fetch`. Unknown or high-impedance outputs raise instead of
        being reported as zero.
        """
        if self.halted:
            return None
        if not 0 <= self.k <= MASK15:
            raise ValueError("K must fit 15 bits")
        if type(word) is not int or not 0 <= word <= MASK48:
            raise ValueError("Memory must return a 48-bit word")
        inputs = bus_inputs("word", 48, word)
        inputs["half"] = self.half
        return bus_value(self.circuit.evaluate(inputs), "half", 24)

    def next_state_gate(self, branch=False, branch_address=0):
        """Observe the next K/H through the NAND network.

        Reads the current ``self.k`` and ``self.half`` and does not change
        them. Returns ``(k_next, h_next)`` as integers; X/Z outputs raise.
        """
        if not 0 <= self.k <= MASK15:
            raise ValueError("K must fit 15 bits")
        if type(branch_address) is not int or not 0 <= branch_address <= MASK15:
            raise ValueError("Branch address must fit 15 bits")
        inputs = bus_inputs("k", 15, self.k)
        inputs["h"] = self.half
        inputs["branch"] = 1 if branch else 0
        inputs.update(bus_inputs("branch_addr", 15, branch_address))
        outputs = self.kh_circuit.evaluate(inputs)
        next_k = bus_value(outputs, "k_next", 15)
        next_h = _single_level(outputs["h_next"], "h_next")
        return next_k, next_h

    def resources(self):
        halfword = self.circuit.resources()
        next_state = self.kh_circuit.resources()
        halfword_packages = self.packages.report()
        next_state_packages = self.kh_packages.report()
        return {
            "nand_gates": halfword["nand_gates"] + next_state["nand_gates"],
            "packages": halfword_packages["packages"] + next_state_packages["packages"],
            "part": halfword_packages["part"],
            "unused_nand_sections":
                halfword_packages["unused_sections"] + next_state_packages["unused_sections"],
            "max_logic_depth": max(halfword["max_logic_depth"],
                                   next_state["max_logic_depth"]),
            "max_internal_input_loads": max(halfword["max_internal_input_loads"],
                                            next_state["max_internal_input_loads"]),
            "halfword": {
                "nand_gates": halfword["nand_gates"],
                "packages": halfword_packages["packages"],
                "max_logic_depth": halfword["max_logic_depth"],
            },
            "next_state": {
                "nand_gates": next_state["nand_gates"],
                "packages": next_state_packages["packages"],
                "max_logic_depth": next_state["max_logic_depth"],
            },
            "scope": "logical zero-delay NAND model; no pinout, delays or electrical BOM",
        }

    def verify(self, samples=256):
        """Cross-check both networks against the fast integer methods.

        Boundary K values (0 and 32767 included), both half-words, branch with
        both H values and pseudo-random vectors are compared. The real K/H
        state is saved and restored, because verification is an observation.
        """
        saved = (self.k, self.half, self.halted)
        checked = 0
        vectors = 0
        try:
            self.halted = False

            def compare_fetch(position, half, word):
                nonlocal checked, vectors
                self.k, self.half = position, half
                expected = self.fetch(lambda _: word)
                actual = self.fetch_gate(word)
                if actual != expected:
                    raise AssertionError(
                        f"half-word mismatch: {actual!r} != {expected!r} "
                        f"K={position} H={half} word={word:012X}")
                checked += 1
                vectors += 1

            def compare_next(branch, address):
                nonlocal checked, vectors
                before = (self.k, self.half)
                actual = self.next_state_gate(branch, address)
                if branch:
                    self.branch(address)
                else:
                    self.advance()
                expected = (self.k, self.half)
                self.k, self.half = before
                if actual != expected:
                    raise AssertionError(
                        f"K/H mismatch: {actual!r} != {expected!r} "
                        f"K={before[0]} H={before[1]} branch={int(branch)} "
                        f"addr={address}")
                checked += 1
                vectors += 1

            left = (0, 1, 0x800000, MASK24, 0x123456)
            right = (0, 1, 0x800000, MASK24, 0xABCDEF)
            words = (0, MASK48) + tuple(
                (high << 24) | low for high, low in zip(left, right))
            for position in (0, 1, 2, 0x3FFE, 0x3FFF, 0x7FFE, MASK15):
                for half in (0, 1):
                    for word in words:
                        compare_fetch(position, half, word)

            rng = random.Random(0xF37C4)
            for _ in range(samples):
                compare_fetch(rng.getrandbits(15), rng.getrandbits(1),
                              rng.getrandbits(48))

            for position in (0, 1, 0x3FFE, 0x7FFE, MASK15):
                for half in (0, 1):
                    self.k, self.half = position, half
                    for branch, address in ((False, 0), (True, 0), (True, 1),
                                            (True, 0x7FFE), (True, MASK15)):
                        compare_next(branch, address)
            for _ in range(samples):
                self.k, self.half = rng.getrandbits(15), rng.getrandbits(1)
                compare_next(bool(rng.getrandbits(1)), rng.getrandbits(15))

            return {
                "checked": checked,
                "vectors": vectors,
                "halfword_gates": len(self.circuit.gates),
                "next_state_gates": len(self.kh_circuit.gates),
            }
        finally:
            self.k, self.half, self.halted = saved


@dataclass
class Latch:
    payload: object = None
    valid: bool = False

    def offer(self, payload):
        if self.valid:
            raise RuntimeError("Pipeline latch already occupied")
        self.payload = payload
        self.valid = True

    def take(self):
        if not self.valid:
            raise RuntimeError("Pipeline latch is empty")
        payload = self.payload
        self.payload = None
        self.valid = False
        return payload

    def clear(self):
        self.payload = None
        self.valid = False


class IssueStage:
    def __init__(self, pipeline=None):
        self.pipeline = pipeline or ArithmeticPipeline()

    @property
    def bak(self):
        return self.pipeline.commands

    def accept(self, command):
        return self.bak.try_receive(command)

    def prepare(self, operand_ready):
        return self.pipeline.try_accept_operand(operand_ready)

    def start(self):
        return self.pipeline.try_start()

    def retire(self):
        return self.pipeline.complete()


@dataclass
class PackageInstance:
    refdes: str
    part: str
    sections: int
    gates: list = field(default_factory=list)

    def add_gate(self, gate_index):
        if len(self.gates) >= self.sections:
            raise RuntimeError(f"{self.refdes}: no free package section")
        self.gates.append(gate_index)


class PackageNetlist:
    """Assign explicit NAND gates to physical package sections."""

    def __init__(self, circuit, part=FUNCTIONAL_PART, sections_per_package=4):
        if not isinstance(circuit, Circuit):
            raise TypeError("PackageNetlist requires netlist.Circuit")
        if type(sections_per_package) is not int or sections_per_package < 1:
            raise ValueError("Invalid package capacity")
        self.circuit = circuit
        self.part = part
        self.sections_per_package = sections_per_package
        self.instances = []
        for gate_index in range(len(circuit.gates)):
            if gate_index % sections_per_package == 0:
                self.instances.append(PackageInstance(
                    f"U{len(self.instances) + 1}", part, sections_per_package))
            self.instances[-1].add_gate(gate_index)

    def gate_location(self, gate_index):
        if not 0 <= gate_index < len(self.circuit.gates):
            raise IndexError(gate_index)
        package, section = divmod(gate_index, self.sections_per_package)
        return self.instances[package].refdes, section + 1

    def report(self):
        return {
            "circuit": self.circuit.name,
            "part": self.part,
            "gates": len(self.circuit.gates),
            "packages": len(self.instances),
            "sections_per_package": self.sections_per_package,
            "unused_sections": len(self.instances) * self.sections_per_package - len(self.circuit.gates),
            "instances": [
                {"refdes": item.refdes, "part": item.part, "used": len(item.gates),
                 "sections": item.sections}
                for item in self.instances
            ],
            "scope": "functional package assignment; not electrical qualification",
        }
