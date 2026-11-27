"""Executable geometry/datapath hypotheses, NOT certified device netlists.

See specs/*.md for the boundary between known functions and assumptions.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import argparse
import json
import math
import random
from pathlib import Path

from vcore import ADD, SUB, REVSUB, PASS_A, PASS_B, AND, OR, XOR, FULL_ADD, AND2, OR2, XOR2

MASK52 = (1 << 52) - 1


class FoldedALU52:
    """Reuse a narrow gate arithmetic path over a 52-bit transaction.

    Python sequences the experiment. It does not yet implement the sequencer,
    instruction decoder or a particular K584VM1 control encoding.
    """
    def __init__(self, width=4):
        if width not in (1, 2, 4, 8, 16, 52):
            raise ValueError("Unsupported experiment width")
        self.width = width
        self.busy = False
        self.result = 0
        self.cycles = 0

    def start(self, a, b, op):
        if self.busy:
            raise RuntimeError("ALU busy: transaction must not be overwritten")
        if op not in range(8):
            raise ValueError("Unknown ALU function")
        a, b = a & MASK52, b & MASK52
        if op == REVSUB:
            a, b = b, a
        self.a, self.b, self.op = a, b, op
        self.carry = int(op in (SUB, REVSUB))
        self.offset = self.result = self.cycles = 0
        self.busy = True

    def tick(self):
        if not self.busy:
            return False
        # Each tick reuses the same width-bit path; carry crosses tick boundaries.
        for i in range(self.offset, min(self.offset + self.width, 52)):
            a, b = (self.a >> i) & 1, (self.b >> i) & 1
            if self.op in (ADD, SUB, REVSUB):
                bit, self.carry = FULL_ADD(a, b ^ int(self.op != ADD), self.carry)
            elif self.op == PASS_A:
                bit = a
            elif self.op == PASS_B:
                bit = b
            elif self.op == AND:
                bit = AND2(a, b)
            elif self.op == OR:
                bit = OR2(a, b)
            else:
                bit = XOR2(a, b)
            self.result |= bit << i
        self.offset += self.width
        self.cycles += 1
        self.busy = self.offset < 52
        return not self.busy

    def compute(self, a, b, op):
        self.start(a, b, op)
        while self.busy:
            self.tick()
        return self.result


@dataclass(frozen=True)
class MemoryGeometry:
    lanes: int = 50
    words: int = 32768
    word_bits: int = 50
    chip_depth: int = 65536

    def __post_init__(self):
        if self.lanes not in (1, 2, 4, 8, 16, 32, 50):
            raise ValueError("Unsupported data lane count")
        if self.words != 32768 or self.word_bits != 50 or self.chip_depth != 65536:
            raise ValueError("Only the explicit 32Kx50 / RU5 geometry is tested")

    @property
    def beats(self):
        return math.ceil(self.word_bits / self.lanes)

    @property
    def stride(self):
        # Power-of-two slot count makes address wiring a concatenation.
        return 1 << (self.beats - 1).bit_length()

    @property
    def banks(self):
        return math.ceil(self.words * self.stride / self.chip_depth)

    @property
    def packages(self):
        return self.banks * self.lanes

    def locate(self, word, bit):
        if not 0 <= word < self.words or not 0 <= bit < self.word_bits:
            raise IndexError((word, bit))
        linear = word * self.stride + bit // self.lanes
        bank, cell = divmod(linear, self.chip_depth)
        return bank * self.lanes + bit % self.lanes, cell


class FoldedRU5Memory:
    """Bank/address wiring experiment for 64Kx1 chips; preserves all 50 bits.

    Not a DRAM controller: RAS/CAS, refresh and electrical timing are not
    implemented. No modulo-address wrap or invented 49-bit word is allowed.
    """
    def __init__(self, lanes=16):
        self.geometry = MemoryGeometry(lanes)
        self.chips = [bytearray(self.geometry.chip_depth)
                      for _ in range(self.geometry.packages)]
        self.transfers = 0

    def read_raw(self, address):
        value = 0
        for bit in range(50):
            chip, cell = self.geometry.locate(address, bit)
            value |= self.chips[chip][cell] << bit
        self.transfers += self.geometry.beats
        return value

    def write_raw(self, address, value):
        if not isinstance(value, int) or not 0 <= value < (1 << 50):
            raise ValueError("Memory word must contain exactly 50 or fewer bits")
        # Validate before changing any chip.
        self.geometry.locate(address, 0)
        for bit in range(50):
            chip, cell = self.geometry.locate(address, bit)
            self.chips[chip][cell] = (value >> bit) & 1
        self.transfers += self.geometry.beats


def sweep():
    return {
        "scope": "component geometry only; not a minimum-chip complete machine",
        "alu": [{"width": width, "four_bit_sections": math.ceil(width / 4),
                 "ticks_per_52bit_operation": math.ceil(52 / width),
                 "status": "gate arithmetic experiment, not K584VM1 pin model"}
                for width in (4, 8, 16, 52)],
        "memory": [{**asdict(g), "packages": g.packages, "banks": g.banks,
                    "beats_per_word": g.beats, "address_stride": g.stride}
                   for g in (MemoryGeometry(lanes) for lanes in (1, 2, 4, 8, 16, 32, 50))],
        "excluded": ["DRAM refresh/controller", "bank output multiplexers", "bus latches",
                     "ALU state and sequencer", "pipeline control", "I/O", "electrical buffers"],
        "conclusion": "16 lanes uses 32 RU5 storage packages and 4 transfers/word; "
                      "50 lanes uses 50 RU5 packages and 1 transfer/word. "
                      "Neither is yet a proven system-level optimum.",
    }


def verify(vectors=100):
    rng = random.Random(1989)
    checked = 0
    edges = [(0, 0), (MASK52, 1), (0, 1), (1, MASK52), (MASK52, MASK52),
             (0xFFFFFFFFFFFF, 1), (1 << 51, 1 << 51)]
    for width in (1, 2, 4, 8, 16, 52):
        alu = FoldedALU52(width)
        for a, b in edges + [(rng.getrandbits(52), rng.getrandbits(52)) for _ in range(vectors)]:
            expected = (a, b, a + b, a - b, b - a, a & b, a | b, a ^ b)
            for op, result in enumerate(expected):
                assert alu.compute(a, b, op) == result & MASK52
                assert alu.cycles == math.ceil(52 / width)
                checked += 1
    for lanes in (1, 2, 4, 8, 16, 32, 50):
        memory = FoldedRU5Memory(lanes)
        g = memory.geometry
        # Cover both ends of every chip-bank boundary and control-bit positions.
        addresses = {0, 1, 32766, 32767}
        words_per_bank = g.chip_depth // g.stride
        for boundary in range(words_per_bank, g.words, words_per_bank):
            addresses.update((boundary - 1, boundary))
        addresses.update(rng.randrange(g.words) for _ in range(vectors))
        expected = {address: rng.getrandbits(50) for address in addresses}
        for address, word in expected.items():
            memory.write_raw(address, word)
        for address, word in expected.items():
            assert memory.read_raw(address) == word
    return {"alu_vectors": checked, "memory_geometries": 7, "passed": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--output", help="write a new JSON experiment report")
    args = parser.parse_args()
    report = sweep()
    if args.verify:
        report["verification"] = verify()
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        path = Path(args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
