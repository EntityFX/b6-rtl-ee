"""Logical operand/instruction buffers: БРЧ, БРС and БАС.

Boundary: `BRCH` (4 x 50 bits), `BRS` (4 x 50 bits) and `BAS` (4 x 15 bits)
are cells of the shared `RegisterBank`; this block never allocates a second
copy. It stores and observes those cells only. Fetch admission, address-tag
search, recency/replacement, validity and access timing are not modelled here.
Deferred stores and the БРЗ ring remain owned by `pipeline_block.py`.

Source contract: `../besm6.net/src/Besm6.Processor/Memory/MappedMemoryBackend.cs`
(`AddressBuffer`, four instruction registers, 50-bit words) and
`chips/register_map.py`. Logical storage only: no pinout, delays or electrical
BOM are claimed.
"""
from __future__ import annotations

from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from register_map import RegisterBank  # noqa: E402

BRCH_CAPACITY = 4
BRS_CAPACITY = 4
BAS_CAPACITY = 4
BRCH_BITS = 50
BRS_BITS = 50
BAS_BITS = 15
MASK50 = (1 << 50) - 1
MASK15 = (1 << 15) - 1


class MemoryBuffers:
    """Owner view of БРЧ/БРС/БАС cells in one shared register bank."""

    def __init__(self, bank=None):
        self.registers = RegisterBank(IntCell) if bank is None else bank
        self._brch = tuple(self.registers.register("BRCH", slot)
                           for slot in range(BRCH_CAPACITY))
        self._brs = tuple(self.registers.register("BRS", slot)
                          for slot in range(BRS_CAPACITY))
        self._bas = tuple(self.registers.register("BAS", slot)
                          for slot in range(BAS_CAPACITY))

    @staticmethod
    def _slot(slot, capacity):
        if type(slot) is not int or not 0 <= slot < capacity:
            raise IndexError(f"Buffer slot must be 0..{capacity - 1}")
        return slot

    @staticmethod
    def _raw(raw):
        if type(raw) is not int or not 0 <= raw <= MASK50:
            raise ValueError("Buffer word must fit 50 bits")
        return raw

    @staticmethod
    def _address(address):
        if type(address) is not int or not 0 <= address <= MASK15:
            raise ValueError("Buffer address must fit 15 bits")
        return address

    # --- БРЧ: operand words ------------------------------------------------
    def write_brch(self, slot, raw):
        slot = self._slot(slot, BRCH_CAPACITY)
        self._brch[slot].clock(self._raw(raw))

    def read_brch(self, slot):
        return self._brch[self._slot(slot, BRCH_CAPACITY)].value

    # --- БРС/БАС: instruction word plus its address tag --------------------
    def write_brs(self, slot, raw, address):
        slot = self._slot(slot, BRS_CAPACITY)
        raw = self._raw(raw)
        address = self._address(address)
        # Both cells commit together after all validation; no partial update.
        self._brs[slot].clock(raw)
        self._bas[slot].clock(address)

    def read_brs(self, slot):
        return self._brs[self._slot(slot, BRS_CAPACITY)].value

    def read_bas(self, slot):
        return self._bas[self._slot(slot, BAS_CAPACITY)].value

    def clear(self):
        """Zero every owned cell; other bank registers are untouched."""
        for cell in (*self._brch, *self._brs, *self._bas):
            cell.clock(0)

    def report(self):
        """JSON-ready inventory and observed contents; no timing estimate."""
        return {
            "owners": {
                block: sorted(self.registers.blocks[block])
                for block in ("memory.operand", "memory.instruction")
            },
            "registers": {
                "BRCH": {"bits": BRCH_BITS, "count": BRCH_CAPACITY},
                "BRS": {"bits": BRS_BITS, "count": BRS_CAPACITY},
                "BAS": {"bits": BAS_BITS, "count": BAS_CAPACITY},
            },
            "storage_bits": (BRCH_BITS * BRCH_CAPACITY + BRS_BITS * BRS_CAPACITY
                             + BAS_BITS * BAS_CAPACITY),
            "contents": {
                "BRCH": [cell.value for cell in self._brch],
                "BRS": [cell.value for cell in self._brs],
                "BAS": [cell.value for cell in self._bas],
            },
            "unmodelled": [
                "MRAM fetch/admission and BRS refill",
                "BRS/BAS address-tag search, recency and replacement",
                "operand-buffer tag search and interaction with БРЗ",
                "valid/ready, hold, stall and flush signals",
                "memory control bits, parity and protection",
                "gate-level implementation, pinout, delays and electrical BOM",
            ],
            "scope": ("logical storage of memory.operand/memory.instruction; "
                      "no fetch, tag policy or timing"),
        }


def main():
    print(json.dumps(MemoryBuffers().report(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
