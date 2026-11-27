"""`cu.control_store`: a project control-store / microcode-ROM table.

This block is deliberately *not* a reconstruction of the historical BESM-6
microprogram.  It provides the missing logical control store for the project:

* 80 opcode mnemonics from :mod:`decoder` x 4 stages = 320 entries;
* one 48-bit control word per entry;
* a 9-bit address counter with sequential advance, absolute jump and reset;
* an explicit stage-transition table and an explicit word layout.

The only source-backed signal names are RPK/PVR/SPOP/IZOP and general clear
(the ``clear`` bit in the shared word layout).  ``retire`` and ``hold`` are
already project assumptions in :mod:`microcode_block`; every other bit and
every transition below is a design assumption.  The word layout itself is
reused from :mod:`microcode_block` so there is exactly one 48-bit `UCOMMAND`
encoding in the project.

This is a logical table/fixture.  It does not execute guest instructions, does
not model pulses, gate delays, a K573 part, CE/OE, access time or pinout.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from decoder import all_opcodes, kind_of  # noqa: E402
from microcode_block import (  # noqa: E402
    CONTROL_NAMES,
    STAGE_SHIFT,
    OPCODE_SHIFT,
    CONTROL_SHIFT,
    encode_control_word,
)

SCHEMA = "besm6-control-store-v1"
OPCODE_COUNT = 80
STAGE_COUNT = 4
ADDRESS_BITS = 9
CAPACITY = OPCODE_COUNT * STAGE_COUNT
WORD_BITS = 48
MASK48 = (1 << WORD_BITS) - 1

IDLE, PREPARED, ACTIVE, COMPLETE = range(STAGE_COUNT)
STAGE_NAMES = ("IDLE", "PREPARED", "ACTIVE", "COMPLETE")

# Source-backed signal names from TO-3 §3.2.  ``clear`` is general clear.
# ``retire``/``hold`` are project assumptions inherited from microcode_block.
SOURCE_BACKED = frozenset(("rpk", "pvr", "spop", "izop", "clear"))
ASSUMED_SIGNALS = frozenset(CONTROL_NAMES) - SOURCE_BACKED

# Project stage transitions, not a historical microsequence.  Only the named
# signals are source-backed; the sequence itself is an explicit assumption.
TRANSITIONS = (
    (IDLE, "rpk", PREPARED),
    (PREPARED, "spop", ACTIVE),
    (ACTIVE, "izop", COMPLETE),
    (COMPLETE, "retire", IDLE),
)
STAGE_STROBES = {stage: strobe for stage, strobe, _ in TRANSITIONS}
NEXT_STAGE = {stage: next_stage for stage, _, next_stage in TRANSITIONS}

# Explicit 48-bit project layout.  It mirrors microcode_block.encode_control_word
# exactly; bits not listed here are the zero reserved field.
CONTROL_WORD_LAYOUT = {
    "next_stage": {
        "lsb": 0,
        "bits": 2,
        "confidence": "assumption",
        "meaning": "project stage transition code",
    },
    "signals": {
        "lsb": CONTROL_SHIFT,
        "bits": len(CONTROL_NAMES),
        "fields": list(CONTROL_NAMES),
        "source_backed": ["rpk", "pvr", "spop", "izop", "clear"],
        "assumed": ["retire", "hold"],
    },
    "opcode_index": {
        "lsb": OPCODE_SHIFT,
        "bits": 8,
        "used_values": OPCODE_COUNT,
    },
    "stage": {
        "lsb": STAGE_SHIFT,
        "bits": 2,
    },
    "reserved": {
        "lsb": STAGE_SHIFT + 2,
        "bits": WORD_BITS - (STAGE_SHIFT + 2),
        "value": 0,
    },
}

CONDITIONAL_SIGNALS = {
    "pvr": (
        "source-backed; conditional on a queued command and operand readiness; "
        "not stored as an unconditional stage strobe"
    ),
    "clear": (
        "general clear; reset() returns the address counter to 0, but this is "
        "not a reconstructed historical clear microinstruction"
    ),
}

UNMODELLED = [
    "historical BESM-6 microprogram",
    "K573 ROM part, depth/width/CE/OE/access time",
    "gate-level address decoder and NAND netlist",
    "microinstruction pulse timing and clocking",
    "pinout and electrical BOM",
    "per-opcode datapath control beyond the project stage pattern",
]

SOURCE_TEXT = (
    "project control-store table; layout and stage transitions are design "
    "assumptions; only RPK/PVR/SPOP/IZOP/general clear are source-backed; "
    "not a reconstructed historical microprogram"
)


@dataclass(frozen=True)
class ControlWord:
    """One ROM entry: identity, 48-bit word and explicit provenance."""

    address: int
    opcode_index: int
    opcode: str
    kind: str
    stage: int
    stage_name: str
    next_stage: int
    next_stage_name: str
    next_address: int
    word: int
    strobes: frozenset
    source_backed: frozenset
    assumed: frozenset
    confidence: str = "assumption"
    timing_status: str = "unknown"
    source: str = SOURCE_TEXT

    def __post_init__(self):
        if type(self.address) is not int or not 0 <= self.address < CAPACITY:
            raise ValueError("ControlWord address out of range")
        if type(self.word) is not int or not 0 <= self.word <= MASK48:
            raise ValueError("ControlWord must fit 48 bits")
        if self.strobes - set(CONTROL_NAMES):
            raise ValueError("ControlWord contains unknown control signals")

    def as_dict(self):
        return {
            "address": self.address,
            "opcode_index": self.opcode_index,
            "opcode": self.opcode,
            "kind": self.kind,
            "stage": self.stage,
            "stage_name": self.stage_name,
            "next_stage": self.next_stage,
            "next_stage_name": self.next_stage_name,
            "next_address": self.next_address,
            "word": self.word,
            "word_hex": f"0x{self.word:012x}",
            "strobes": sorted(self.strobes),
            "source_backed": sorted(self.source_backed),
            "assumed": sorted(self.assumed),
            "confidence": self.confidence,
            "timing_status": self.timing_status,
            "source": self.source,
        }


class ControlStore:
    """80 x 4 project control store with a 9-bit address counter.

    The table is read-only.  ``lookup`` and ``address_for`` validate both the
    opcode and stage; there is no silent fallback entry.  ``next_address``
    advances the counter or jumps absolutely; ``reset`` returns it to 0.
    """

    def __init__(self):
        names = tuple(all_opcodes())
        if len(names) != OPCODE_COUNT or len(set(names)) != OPCODE_COUNT:
            raise ValueError("Control store requires 80 unique opcode mnemonics")
        self.names = names
        self._by_name = {name: index for index, name in enumerate(names)}
        self._kinds = tuple(kind_of(name) for name in names)

        entries = []
        for index, name in enumerate(names):
            for stage in range(STAGE_COUNT):
                strobe = STAGE_STROBES[stage]
                next_stage = NEXT_STAGE[stage]
                strobes = frozenset((strobe,))
                address = index * STAGE_COUNT + stage
                entries.append(ControlWord(
                    address=address,
                    opcode_index=index,
                    opcode=name,
                    kind=self._kinds[index],
                    stage=stage,
                    stage_name=STAGE_NAMES[stage],
                    next_stage=next_stage,
                    next_stage_name=STAGE_NAMES[next_stage],
                    next_address=index * STAGE_COUNT + next_stage,
                    word=encode_control_word(stage, next_stage, strobes, index),
                    strobes=strobes,
                    source_backed=strobes & SOURCE_BACKED,
                    assumed=strobes - SOURCE_BACKED,
                ))
        self.entries = tuple(entries)
        self._address = 0

    def __len__(self):
        return len(self.entries)

    def __iter__(self):
        return iter(self.entries)

    @property
    def address(self):
        """Current address counter value."""
        return self._address

    @property
    def current_address(self):
        """Alias for :attr:`address`."""
        return self._address

    def _opcode_index(self, opcode):
        if isinstance(opcode, bool):
            raise TypeError("opcode must be an int index or str mnemonic")
        if type(opcode) is int:
            if not 0 <= opcode < OPCODE_COUNT:
                raise IndexError("Opcode index out of range")
            return opcode
        if isinstance(opcode, str):
            try:
                return self._by_name[opcode]
            except KeyError:
                raise KeyError(f"Unknown opcode mnemonic: {opcode!r}") from None
        raise TypeError("opcode must be an int index or str mnemonic")

    @staticmethod
    def _stage_index(stage):
        if type(stage) is not int:
            raise TypeError("stage must be an int")
        if not 0 <= stage < STAGE_COUNT:
            raise IndexError("Stage out of range")
        return stage

    def address_for(self, opcode, stage):
        """Return the linear ROM address ``opcode_index * 4 + stage``."""
        return self._opcode_index(opcode) * STAGE_COUNT + self._stage_index(stage)

    def lookup(self, opcode, stage):
        """Return the :class:`ControlWord` for a validated opcode and stage."""
        address = self.address_for(opcode, stage)
        return self.entries[address]

    def next_address(self, target=None):
        """Advance the address counter, or jump to an absolute target.

        With no argument the counter increments modulo 320.  With an integer
        target the counter is set to that validated ROM address.  The return
        value is always the new counter value.
        """
        if target is None:
            self._address = (self._address + 1) % CAPACITY
            return self._address
        if type(target) is not int:
            raise TypeError("target address must be an int")
        if not 0 <= target < CAPACITY:
            raise IndexError("Target address out of range")
        self._address = target
        return self._address

    def jump(self, target):
        """Absolute jump; requires a target."""
        if target is None:
            raise TypeError("jump() requires an absolute target")
        return self.next_address(target)

    def reset(self):
        """Return the address counter to ROM address 0; returns that address."""
        self._address = 0
        return self._address

    def report(self):
        """JSON-serialisable description with explicit unknown status."""
        transitions = []
        for stage, strobe, next_stage in TRANSITIONS:
            transitions.append({
                "stage": STAGE_NAMES[stage],
                "stage_code": stage,
                "strobe": strobe,
                "next_stage": STAGE_NAMES[next_stage],
                "next_stage_code": next_stage,
                "address_delta": next_stage - stage,
                "confidence": "assumption",
            })
        return {
            "schema": SCHEMA,
            "block": "cu.control_store",
            "entries": len(self.entries),
            "opcodes": OPCODE_COUNT,
            "stages": list(STAGE_NAMES),
            "capacity": CAPACITY,
            "address_bits": ADDRESS_BITS,
            "word_bits": WORD_BITS,
            "opcode_names": list(self.names),
            "control_word_layout": deepcopy(CONTROL_WORD_LAYOUT),
            "source_backed_signals": ["rpk", "pvr", "spop", "izop", "clear"],
            "source_backed_labels": {"clear": "general clear"},
            "assumed_signals": sorted(ASSUMED_SIGNALS),
            "conditional_signals": deepcopy(CONDITIONAL_SIGNALS),
            "transitions": transitions,
            "confidence": "assumption",
            "verified": False,
            "timing_status": "unknown",
            "historical_microprogram": False,
            "storage": {
                "kind": "control store / microcode ROM",
                "depth": CAPACITY,
                "width": WORD_BITS,
                "bits": CAPACITY * WORD_BITS,
                "address_bits": ADDRESS_BITS,
                "part": None,
                "packages": None,
                "package_formula": "ceil(depth/ROM_depth) * ceil(width/ROM_width)",
                "rom_type": "unknown",
                "access_time": None,
                "ce_oe": None,
            },
            "nand_gates": None,
            "packages": None,
            "unmodelled": list(UNMODELLED),
            "scope": (
                "logical control-store table and address counter only; no "
                "instruction execution, timing, pinout or electrical model"
            ),
            "source": SOURCE_TEXT,
        }

    def export_json(self, path):
        """Write a new JSON dump; never overwrite an existing file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": SCHEMA,
            "report": self.report(),
            "entries": [entry.as_dict() for entry in self.entries],
        }
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2,
                                    sort_keys=True) + "\n")
        return path


def main():
    store = ControlStore()
    print(json.dumps(store.report(), ensure_ascii=False, indent=2,
                     sort_keys=True))


if __name__ == "__main__":
    main()
