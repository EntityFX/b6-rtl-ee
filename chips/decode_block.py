"""Instruction decode block: NAND field extraction plus an opcode table.

Boundary: the fetch unit supplies one 24-bit half-word; this block owns the
RK/RR/PR/VR cells from the single register registry and only decodes. Execution
stays in MachineCore. The opcode table is microcode data, not a Python
executor; the physical ROM type is not selected, so its package count is
reported as unknown rather than zero.

This is a logical block with explicit gates, not a verified chip twin. It has
no gate delays, pin numbers or certified electrical properties.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))
from address_unit import IntCell  # noqa: E402
from decoder import all_opcodes, decode, kind_of, BLOCK_SUPPORTED, EXTERNAL  # noqa: E402
from frontend import PackageNetlist  # noqa: E402
from netlist import Circuit, and2, bus_inputs, bus_value, mux2, not1  # noqa: E402
from register_map import RegisterBank  # noqa: E402

SHORT_COUNT = 64
LONG_COUNT = 16
OPCODE_COUNT = SHORT_COUNT + LONG_COUNT
MASK24 = (1 << 24) - 1
MASK48 = (1 << 48) - 1


@dataclass(frozen=True)
class DecodedCommand:
    half: int
    name: str
    addr: int
    reg: int
    is_long: bool
    kind: str
    index: int
    block_supported: bool

    @property
    def external(self) -> bool:
        return self.name in EXTERNAL


class OpcodeTable:
    """Microcode contents: index -> mnemonic, kind and support metadata."""

    def __init__(self):
        names = tuple(all_opcodes())
        if len(names) != OPCODE_COUNT or len(set(names)) != OPCODE_COUNT:
            raise ValueError("Opcode table must contain 80 unique mnemonics")
        self.names = names
        self._by_name = {name: index for index, name in enumerate(names)}
        self._kinds = tuple(kind_of(name) for name in names)
        self._supported = tuple(name in BLOCK_SUPPORTED for name in names)
        self._external = tuple(name in EXTERNAL for name in names)

    def select(self, index):
        if type(index) is not int or not 0 <= index < OPCODE_COUNT:
            raise IndexError("Opcode index out of range")
        return {
            "name": self.names[index],
            "kind": self._kinds[index],
            "block_supported": self._supported[index],
            "external": self._external[index],
        }

    def index_of(self, name):
        try:
            return self._by_name[name]
        except KeyError:
            raise KeyError(f"Unknown opcode mnemonic: {name!r}") from None

    def report(self):
        return {
            "entries": OPCODE_COUNT,
            "short": SHORT_COUNT,
            "long": LONG_COUNT,
            "storage": "microcode ROM; type, width and depth not selected",
            "packages": None,
        }


def build_decode_circuit():
    """Explicit NAND network for register/address/opcode field extraction."""
    circuit = Circuit("besm6-instruction-decode")
    h = circuit.input_bus("h", 24)
    is_long = h[19]
    long_bar = not1(circuit, is_long)

    # Bits 20..23 select M0..M15; bit 19 switches short/long encoding.
    reg = tuple(h[20 + bit] for bit in range(4))
    # Short: address = h[0..11] plus 0x7000 when bit 18 is set.
    # Long:  address = h[0..14] directly.
    addr = list(h[:12])
    for bit in range(3):
        addr.append(mux2(circuit, is_long, h[18], h[12 + bit]))
    # Combined opcode index: 0..63 short, 64..79 long.
    op = [mux2(circuit, is_long, h[12 + bit], h[15 + bit]) for bit in range(4)]
    op.append(and2(circuit, h[16], long_bar))
    op.append(and2(circuit, h[17], long_bar))
    op.append(is_long)

    circuit.output_bus("reg", reg)
    circuit.output_bus("addr", tuple(addr))
    circuit.output_bus("op", tuple(op))
    circuit.output("long", is_long)
    return circuit


class DecodeBlock:
    """Owns decode registers and the combinational decode netlist."""

    def __init__(self, bank=None):
        self.registers = bank or RegisterBank(IntCell)
        self._rk = self.registers.register("RK")
        self._rr = self.registers.register("RR")
        self._pr = self.registers.register("PR")
        self._vr = self.registers.register("VR")
        self.circuit = build_decode_circuit()
        self.table = OpcodeTable()
        self.packages = PackageNetlist(self.circuit)
        self.clear()

    def load_word(self, word):
        if type(word) is not int or not 0 <= word <= MASK48:
            raise ValueError("Instruction word must fit 48 bits")
        self._rk.clock(word)
        return self._rk.value

    @property
    def vr(self):
        """Current 48-bit VR input word; observation only, not a decoder."""
        return self._vr.value

    @property
    def input_word(self):
        return self._vr.value

    def load_input(self, word):
        """Latch one 48-bit word into VR without touching RK/RR/PR."""
        if type(word) is not int or not 0 <= word <= MASK48:
            raise ValueError("Input word must fit 48 bits")
        self._vr.clock(word)
        return self._vr.value

    def clear_input(self):
        self._vr.clock(0)
        return self._vr.value

    def select_half(self, right=False):
        if type(right) is not bool:
            raise TypeError("right must be bool")
        word = self._rk.value
        half = word & MASK24 if right else (word >> 24) & MASK24
        self._rr.clock(half)
        return half

    def decode(self, half=None, latch=False):
        if half is None:
            half = self._rr.value
        if type(half) is not int or not 0 <= half <= MASK24:
            raise ValueError("Half-word must fit 24 bits")
        outputs = self.circuit.evaluate(bus_inputs("h", 24, half))
        index = bus_value(outputs, "op", 7)
        entry = self.table.select(index)
        command = DecodedCommand(
            half=half,
            name=entry["name"],
            addr=bus_value(outputs, "addr", 15),
            reg=bus_value(outputs, "reg", 4),
            # op6 is the same wire as `long`; bit 6 of the combined index
            # is the explicit four-state check without Python truthiness.
            is_long=bool(index & 0x40),
            kind=entry["kind"],
            index=index,
            block_supported=entry["block_supported"],
        )
        if latch:
            self._pr.clock(half)
        return command

    def strobe(self):
        """Fix the decoded half in PR; no timing model is implied."""
        self._pr.clock(self._rr.value)
        return self._pr.value

    def clear(self):
        self._rr.clock(0)
        self._pr.clock(0)
        self._vr.clock(0)

    def resources(self):
        circuit = self.circuit.resources()
        packages = self.packages.report()
        return {
            "nand_gates": circuit["nand_gates"],
            "max_logic_depth": circuit["max_logic_depth"],
            "packages": packages["packages"],
            "part": packages["part"],
            "unused_nand_sections": packages["unused_sections"],
            "microcode": self.table.report(),
            "scope": "logical decode only; no pinout, delays or electrical BOM",
        }

    def export_netlist(self, path):
        """Write a new netlist file; never overwrite an existing result."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(self.circuit.export(), indent=2) + "\n")
        return path

    def verify_against_isa(self, samples=4096):
        """Compare the NAND path and the opcode table with decoder.decode."""
        checked = 0
        halves = []
        for name in self.table.names:
            if name in _SHORT_NAMES:
                base = _SHORT_NAMES.index(name) << 12
            else:
                base = ((_LONG_NAMES.index(name) << 3) << 12) | (1 << 19)
            halves.append(base)
            for reg in range(16):
                halves.append(base | (reg << 20))
            halves.extend((base | 0xFFF, base | 0x7FFF, base | (1 << 18)))
        rng = random.Random(0x5A5A)
        halves.extend(rng.getrandbits(24) for _ in range(samples))
        for half in halves:
            half &= MASK24
            command = self.decode(half)
            reference = decode(half)
            actual = (command.name, command.addr, command.reg, command.is_long,
                      command.kind, command.block_supported)
            expected = (reference.name, reference.addr, reference.reg,
                        reference.is_long, reference.kind, reference.block_supported)
            if actual != expected:
                raise AssertionError(
                    f"decode mismatch for {half:06o}: {actual} != {expected}")
            checked += 1
        return {"checked": checked, "first_opcode": len(self.table.names)}


_SHORT_NAMES = tuple(all_opcodes())[:SHORT_COUNT]
_LONG_NAMES = tuple(all_opcodes())[SHORT_COUNT:]


def main():
    block = DecodeBlock()
    report = {"resources": block.resources(),
              "verification": block.verify_against_isa(samples=512)}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
