"""Read-only equivalence check for the project control store.

This module compares every :class:`control_store.ControlStore` entry against
the shared 48-bit ``UCOMMAND`` codec used by :class:`microcode_block.MicrocodeBlock`:
:func:`microcode_block.encode_control_word` and
:func:`microcode_block.decode_control_word`.

Scope and honesty:

* 80 decoder opcodes x 4 stages = 320 entries; address =
  ``opcode_index * 4 + stage``, a 9-bit project counter address.
* The RPK -> SPOP -> IZOP -> retire sequence, general clear behaviour and the
  bit layout are *explicit project design assumptions*, not a reconstructed
  historical BESM-6 microprogram.
* The comparison reads state only.  It never clocks UCOMMAND, advances a
  counter, calls ``tick()``/``reset()``/``jump()`` on a supplied object, or
  edits a register bank.  Differences are collected in ``report()`` and are
  never repaired silently.
* No timing, hardware part, pinout, gate delay or execution claim is made.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from control_store import (  # noqa: E402
    ADDRESS_BITS, ASSUMED_SIGNALS, CAPACITY, MASK48, OPCODE_COUNT,
    SOURCE_BACKED, STAGE_COUNT, STAGE_NAMES, TRANSITIONS, ControlStore,
)
from decoder import all_opcodes, kind_of  # noqa: E402
from microcode_block import (  # noqa: E402
    CONTROL_NAMES, KINDS, MicrocodeRom, decode_control_word,
    encode_control_word,
)

SCHEMA = "besm6-control-store-equivalence-v1"
BLOCK = "cu.control_store_equivalence"

# Independent restatement of the project transition contract.  It deliberately
# does not import STAGE_STROBES/NEXT_STAGE, so drift in the control store is
# reported rather than silently agreed with.
STAGE_TRANSITIONS = (
    ("rpk", 1),
    ("spop", 2),
    ("izop", 3),
    ("retire", 0),
)
EXPECTED_CONTROL_NAMES = ("rpk", "pvr", "spop", "izop", "retire", "hold", "clear")
EXPECTED_ROM_NAMES = ("IDLE", "PREPARED", "ACTIVE", "COMPLETE")

# Deterministic counter vectors.  They are derived from the documented project
# counter contract (sequential modulo CAPACITY, absolute jump, reset to 0) and
# are replayed by tests on a *fresh* ControlStore, never on a supplied store.
COUNTER_VECTORS = (
    {"label": "counter", "action": "reset", "argument": None, "address": 0},
    {"label": "counter", "action": "next", "argument": None, "address": 1},
    {"label": "counter", "action": "jump", "argument": 137, "address": 137},
    {"label": "counter", "action": "next", "argument": None, "address": 138},
    {"label": "counter", "action": "jump", "argument": 319, "address": 319},
    {"label": "counter", "action": "next", "argument": None, "address": 0},
    {"label": "counter", "action": "jump", "argument": 0, "address": 0},
)

ASSUMPTIONS = (
    "RPK -> SPOP -> IZOP -> retire is an explicit project stage transition, "
    "not a reconstructed historical microsequence.",
    "General clear forces the project stage and next-stage fields to IDLE; "
    "PVR is conditional and is not stored as an unconditional stage strobe.",
    "retire/hold and every bit position outside RPK/PVR/SPOP/IZOP/clear are "
    "project layout assumptions inherited from the shared UCOMMAND codec.",
    "address = opcode_index * 4 + stage and the 9-bit counter are a linear "
    "project ROM convention, not a selected K573 device geometry.",
    "Comparison uses only encode_control_word/decode_control_word; it does not "
    "clock UCOMMAND, evaluate the NAND sequencer or execute guest code.",
)

UNMODELLED = (
    "historical BESM-6 microprogram and per-opcode microinstructions",
    "K573 ROM part, depth/width/CE/OE/access time and pinout",
    "gate-level address decoder, NAND netlist and clock edges",
    "gate delays, ns timing and electrical BOM",
    "guest instruction execution and datapath/pipeline control",
    "fault/completion_held blocking policy inside MicrocodeBlock.tick()",
)

SOURCE_TEXT = (
    "logical equivalence of the project control-store table against the "
    "shared 48-bit UCOMMAND codec; design assumptions only; not a historical "
    "microprogram and not a timing verification"
)


def _json_value(value):
    """Normalise comparison operands into JSON-safe values."""
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in sorted(value.items())}
    return value


def expected_strobe(stage):
    """Project-only strobe for a stage; no historical claim is implied."""
    if type(stage) is not int or not 0 <= stage < STAGE_COUNT:
        raise IndexError("Stage out of range")
    return STAGE_TRANSITIONS[stage][0]


def expected_next_stage(stage):
    if type(stage) is not int or not 0 <= stage < STAGE_COUNT:
        raise IndexError("Stage out of range")
    return STAGE_TRANSITIONS[stage][1]


def control_word_for(stage, opcode_index):
    """Canonical encoded word for one project stage/opcode pair."""
    if type(opcode_index) is not int or not 0 <= opcode_index < OPCODE_COUNT:
        raise IndexError("Opcode index out of range")
    strobe = expected_strobe(stage)
    return encode_control_word(stage, expected_next_stage(stage),
                               frozenset((strobe,)), opcode_index)


def counter_vectors():
    """Fresh deterministic copy of the counter vectors."""
    return deepcopy(COUNTER_VECTORS)


class ControlStoreEquivalence:
    """Compare a control store with the shared UCOMMAND codec, read-only.

    ``store`` needs only ``names``, ``entries``, ``__len__``/``__iter__`` and
    ``address_for``; none of those operations mutate it.  No MicrocodeBlock or
    RegisterBank is constructed, so no second state owner is created.
    """

    def __init__(self, store=None, rom=None):
        self.store = store if store is not None else ControlStore()
        self.rom = rom if rom is not None else MicrocodeRom()
        self._compared = 0
        self._mismatches = []

    def _check(self, field, expected, actual, *, address=None, opcode=None,
               stage=None, vector=None):
        self._compared += 1
        expected = _json_value(expected)
        actual = _json_value(actual)
        if expected != actual:
            self._mismatches.append({
                "field": field,
                "expected": expected,
                "actual": actual,
                "address": address,
                "opcode": opcode,
                "stage": stage,
                "vector": vector,
            })

    def _check_contract(self):
        names = tuple(self.store.names)
        decoders = tuple(all_opcodes())
        self._check("opcode_count", OPCODE_COUNT, 80, vector="contract")
        self._check("stage_count", STAGE_COUNT, 4, vector="contract")
        self._check("capacity", CAPACITY, 320, vector="contract")
        self._check("address_bits", ADDRESS_BITS, 9, vector="contract")
        self._check("word_bits", MASK48.bit_length(), 48, vector="contract")
        self._check("entry_count", len(self.store), CAPACITY, vector="contract")
        self._check("entries_tuple", len(self.store.entries), CAPACITY,
                    vector="contract")
        self._check("opcode_names", names, decoders, vector="contract")
        self._check("unique_opcodes", len(set(names)), 80, vector="contract")
        self._check("control_names", tuple(CONTROL_NAMES),
                    EXPECTED_CONTROL_NAMES, vector="contract")
        self._check("stage_names", tuple(STAGE_NAMES), EXPECTED_ROM_NAMES,
                    vector="contract")
        self._check("assumed_signals", tuple(sorted(ASSUMED_SIGNALS)),
                    ("hold", "retire"), vector="contract")
        self._check("source_backed_signals", tuple(sorted(SOURCE_BACKED)),
                    ("clear", "izop", "pvr", "rpk", "spop"), vector="contract")
        for stage, (strobe, next_stage) in enumerate(STAGE_TRANSITIONS):
            self._check("transition_strobe", strobe,
                        TRANSITIONS[stage][1],
                        stage=stage, vector="transition")
            self._check("transition_next_stage", next_stage,
                        TRANSITIONS[stage][2],
                        stage=stage, vector="transition")

    def _check_entry(self, entry, index, names, stage):
        address = index * STAGE_COUNT + stage
        strobe = expected_strobe(entry.stage)
        next_stage = expected_next_stage(entry.stage)
        expected_word = control_word_for(entry.stage, index)
        decoded = decode_control_word(entry.word)

        self._check("entry_address", address, entry.address,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("lookup_address", address,
                    self.store.address_for(entry.opcode, entry.stage),
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("address_is_9_bit", True,
                    0 <= entry.address < (1 << ADDRESS_BITS),
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("word_is_48_bit", True, 0 <= entry.word <= MASK48,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("opcode_index", index, entry.opcode_index,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("opcode_name", names[index], entry.opcode,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("opcode_kind", kind_of(entry.opcode), entry.kind,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("stage_code", entry.stage, stage,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("stage_name", STAGE_NAMES[entry.stage], entry.stage_name,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("strobe", frozenset((strobe,)), entry.strobes,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("next_stage", next_stage, entry.next_stage,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("next_stage_name", STAGE_NAMES[next_stage],
                    entry.next_stage_name,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("next_address", index * STAGE_COUNT + next_stage,
                    entry.next_address,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("source_backed", frozenset((strobe,)) & SOURCE_BACKED,
                    entry.source_backed,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("assumed", frozenset((strobe,)) - SOURCE_BACKED,
                    entry.assumed,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("encoded_word", expected_word, entry.word,
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("decoded_stage", entry.stage, decoded["stage"],
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("decoded_next_stage", next_stage, decoded["next_stage"],
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("decoded_opcode_index", index, decoded["opcode_index"],
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("decoded_strobes", frozenset((strobe,)),
                    decoded["strobes"],
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("decoded_reserved", 0, decoded["reserved"],
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        self._check("encode_decode_round_trip", entry.word,
                    encode_control_word(decoded["stage"],
                                        decoded["next_stage"],
                                        decoded["strobes"],
                                        decoded["opcode_index"]),
                    address=address, opcode=entry.opcode, stage=entry.stage,
                    vector="entry")
        return {
            "label": "entry",
            "address": address,
            "opcode_index": index,
            "opcode": entry.opcode,
            "kind": entry.kind,
            "stage": entry.stage,
            "stage_name": STAGE_NAMES[entry.stage],
            "next_stage": next_stage,
            "strobe": strobe,
            "word": entry.word,
            "word_hex": f"0x{entry.word:012x}",
            "encoded_word": expected_word,
            "decoded": {
                "stage": decoded["stage"],
                "next_stage": decoded["next_stage"],
                "opcode_index": decoded["opcode_index"],
                "strobes": sorted(decoded["strobes"]),
                "reserved": decoded["reserved"],
            },
        }

    def _check_rom(self):
        vectors = []
        for kind in KINDS:
            for stage, (strobe, next_stage) in enumerate(STAGE_TRANSITIONS):
                microinstruction = self.rom.select(stage, kind)
                self._check("rom_strobe", strobe, microinstruction.strobe,
                            stage=stage, vector="rom")
                self._check("rom_next_stage", next_stage,
                            microinstruction.next_stage,
                            stage=stage, vector="rom")
                vectors.append({
                    "label": "rom",
                    "kind": kind,
                    "stage": stage,
                    "strobe": microinstruction.strobe,
                    "next_stage": microinstruction.next_stage,
                })
        return vectors

    def _check_clear(self):
        vectors = []
        for label, strobes in (("general_clear", frozenset(("clear",))),
                               ("reset", frozenset())):
            word = encode_control_word(0, 0, strobes, 0)
            decoded = decode_control_word(word)
            self._check(f"{label}_word_bits", True, 0 <= word <= MASK48,
                        address=0, stage=0, vector=label)
            self._check(f"{label}_stage", 0, decoded["stage"],
                        address=0, stage=0, vector=label)
            self._check(f"{label}_next_stage", 0, decoded["next_stage"],
                        address=0, stage=0, vector=label)
            self._check(f"{label}_opcode_index", 0, decoded["opcode_index"],
                        address=0, stage=0, vector=label)
            self._check(f"{label}_strobes", strobes, decoded["strobes"],
                        address=0, stage=0, vector=label)
            self._check(f"{label}_reserved", 0, decoded["reserved"],
                        address=0, stage=0, vector=label)
            self._check(f"{label}_round_trip", word,
                        encode_control_word(decoded["stage"],
                                            decoded["next_stage"],
                                            decoded["strobes"],
                                            decoded["opcode_index"]),
                        address=0, stage=0, vector=label)
            self._check(f"{label}_address_is_9_bit", True,
                        0 <= 0 < (1 << ADDRESS_BITS),
                        address=0, stage=0, vector=label)
            vectors.append({
                "label": label,
                "address": 0,
                "word": word,
                "word_hex": f"0x{word:012x}",
                "stage": decoded["stage"],
                "next_stage": decoded["next_stage"],
                "opcode_index": decoded["opcode_index"],
                "strobes": sorted(decoded["strobes"]),
                "source_backed": label == "general_clear",
                "historical": False,
            })
        return vectors

    def compare(self):
        """Run the read-only comparison; return a fresh JSON-safe summary."""
        self._compared = 0
        self._mismatches = []
        names = tuple(self.store.names)
        vectors = []

        self._check_contract()
        for index in range(OPCODE_COUNT):
            for stage in range(STAGE_COUNT):
                address = index * STAGE_COUNT + stage
                entry = self.store.entries[address]
                vectors.append(self._check_entry(entry, index, names, stage))
        vectors.extend(self._check_rom())
        vectors.extend(self._check_clear())
        for vector in COUNTER_VECTORS:
            self._check("counter_address_is_9_bit", True,
                        0 <= vector["address"] < (1 << ADDRESS_BITS),
                        address=vector["address"], vector="counter")
            self._check("counter_address_in_rom", True,
                        0 <= vector["address"] < CAPACITY,
                        address=vector["address"], vector="counter")
            vectors.append(deepcopy(vector))

        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": deepcopy(self._mismatches),
            "mismatch_count": len(self._mismatches),
            "entries": len(self.store.entries),
            "stages": list(STAGE_NAMES),
            "vectors": vectors,
            "vector_count": len(vectors),
            "address_bits": ADDRESS_BITS,
            "word_bits": MASK48.bit_length(),
            "capacity": CAPACITY,
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": "unknown",
            "verified": False,
            "confidence": "assumption",
            "historical_microprogram": False,
            "scope": (
                "logical read-only equivalence of the project control-store "
                "table and the shared 48-bit UCOMMAND codec only"
            ),
            "source": SOURCE_TEXT,
        }

    def report(self):
        """JSON-serialisable comparison result with honest unknown status."""
        return self.compare()

    def export_json(self, path):
        """Create a deterministic JSON dump; never overwrite an existing file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": SCHEMA, "report": self.report()}
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2,
                                    sort_keys=True) + "\n")
        return path


def main():
    print(json.dumps(ControlStoreEquivalence().report(), ensure_ascii=False,
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
