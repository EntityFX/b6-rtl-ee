"""Explicit NAND decoder/ROM reference for the project control store.

This module builds a real :class:`netlist.Circuit`: a 9-bit address decoder
selects one of 320 rows and a NAND OR-plane emits the 48-bit control word.
Everything is read-only with respect to :class:`control_store.ControlStore`;
the circuit is a separate observe/reference model, not a second executor, not
an integrated ROM and not a historical microprogram.

Honesty boundaries:

* the RPK -> SPOP -> IZOP -> retire transition, general clear and the bit
  layout are explicit project assumptions; no historical microprogram and no
  K573 device/geometry/access time is claimed;
* addresses 320..511 are reported by a separate ``unsupported`` output instead
  of being silently decoded to zero;
* X/Z address bits propagate as X on the word outputs and on ``unsupported``;
* ``timing_status`` is ``unknown`` and ``verified`` is always False: zero-delay
  NAND topology is not a timing or electrical verification.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from control_store import (  # noqa: E402
    ADDRESS_BITS, CAPACITY, MASK48, OPCODE_COUNT, STAGE_COUNT, ControlStore,
)
from microcode_block import (  # noqa: E402
    CONTROL_NAMES, decode_control_word, encode_control_word,
)
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, bus_value, mux2, not1,
)

SCHEMA = "besm6-control-store-decoder-netlist-v1"
BLOCK = "cu.control_store_decoder_netlist"
WORD_BITS = 48
PACKAGE_PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4

# Independent restatement of the project stage contract: deliberately not
# imported from control_store.STAGE_STROBES/NEXT_STAGE so that drift is
# reported instead of silently agreed with.
STAGE_TRANSITIONS = (
    ("rpk", 1),
    ("spop", 2),
    ("izop", 3),
    ("retire", 0),
)

ASSUMPTIONS = (
    "RPK -> SPOP -> IZOP -> retire is an explicit project stage transition, "
    "not a reconstructed historical microprogram.",
    "General clear is source-backed as a signal; the project stage sequence, "
    "retire/hold and all bit positions are design assumptions inherited from "
    "the shared 48-bit UCOMMAND codec.",
    "address = opcode_index * 4 + stage is a linear 9-bit project convention; "
    "320 of 512 possible addresses are programmed, the rest are unsupported.",
    "The ROM plane is a functional NAND graph with zero-delay four-state "
    "logic; packages are KR1554LA3 four-section allocations, not a BOM.",
    "The decoder/ROM is observe/reference only and does not replace the "
    "ControlStore table or execute guest instructions.",
)

UNMODELLED = (
    "historical BESM-6 microprogram and per-opcode microinstructions",
    "K573 ROM part, depth/width/CE/OE/access time and pinout",
    "gate delays, clock edges, ns timing, fan-out and electrical BOM",
    "address counter, reset/jump sequencing and UCOMMAND latching",
    "guest instruction execution and datapath/pipeline control",
)

SOURCE_TEXT = (
    "explicit NAND decoder/ROM reference for the project control store; "
    "project design assumptions only; not a historical microprogram and not "
    "a timing or physical verification"
)


def _and_tree(circuit, wires):
    """Balanced AND tree built only from real NAND2 gates."""
    current = list(wires)
    if not current:
        return circuit.one
    while len(current) > 1:
        following = [and2(circuit, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def canonical_words():
    """Fresh tuple of the 320 canonical 48-bit ROM words."""
    return tuple(entry.word for entry in ControlStore())


def validate_words(words):
    """Validate one ROM programming vector without copying hidden state."""
    if isinstance(words, (str, bytes)):
        raise TypeError("ROM words must be a sequence of integers")
    words = tuple(words)
    if len(words) != CAPACITY:
        raise ValueError(f"ROM needs exactly {CAPACITY} words")
    for address, word in enumerate(words):
        if type(word) is not int or not 0 <= word <= MASK48:
            raise ValueError(f"ROM word {address} must fit 48 bits")
    return words


def build_circuit(words=None):
    """Return a fresh acyclic NAND circuit for one 320 x 48 ROM programming.

    ``words`` is an explicit programming vector; ``None`` uses a fresh canonical
    :class:`ControlStore`.  No module-level circuit or state is cached.
    """
    words = canonical_words() if words is None else validate_words(words)
    c = Circuit("besm6-control-store-decoder-rom")
    address = c.input_bus("a", ADDRESS_BITS)
    if len(address) != ADDRESS_BITS:
        raise AssertionError("Address bus width mismatch")
    abar = tuple(not1(c, wire) for wire in address)

    # One active-high row per programmed address.  Literal polarity follows
    # the address bits; all gates read only already-created wires.
    rows = []
    for value in range(CAPACITY):
        literals = tuple(abar[i] if not value & (1 << i) else address[i]
                         for i in range(ADDRESS_BITS))
        rows.append(_and_tree(c, literals))

    # A valid 0/1 bit makes NAND(bit, NOT bit) == 1; X/Z makes it X.
    bit_valid = tuple(c.nand(address[i], abar[i]) for i in range(ADDRESS_BITS))
    address_valid = _and_tree(c, bit_valid)
    address_invalid = not1(c, address_valid)

    # in_range is the OR of all row selects; supported combines it with the
    # four-state validity detector.  Out-of-range vectors assert unsupported,
    # X/Z vectors propagate X instead of a silent valid word.
    in_range = not1(c, _and_tree(c, tuple(not1(c, row) for row in rows)))
    supported = and2(c, address_valid, in_range)
    unsupported = not1(c, supported)
    c.output("supported", supported)
    c.output("unsupported", unsupported)

    # NAND OR-plane: for each output bit, OR the row selects whose programmed
    # bit is one.  Muxing by address_valid keeps X/Z out of the binary plane.
    for bit in range(WORD_BITS):
        ones = tuple(not1(c, rows[i]) for i in range(CAPACITY)
                     if words[i] & (1 << bit))
        selected = not1(c, _and_tree(c, ones)) if ones else c.zero
        # `c.one` is the unused branch for binary addresses; it keeps the
        # mux from masking X (NAND(1, X) is X, while NAND(0, X) is 1).
        gated = mux2(c, address_valid, c.one, selected,
                     select_bar=address_invalid)
        c.output(f"word{bit}", gated)
    return c


def resources(circuit=None):
    """Measure a fresh (or supplied) circuit; no estimates and no ns."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("resources() expects a Circuit")
    raw = circuit.resources()
    return {
        "nand_gates": raw["nand_gates"],
        "packages": raw["quad_nand_packages"],
        "depth": raw["max_logic_depth"],
        "unused_nand_sections": raw["unused_nand_sections"],
        "package_part": PACKAGE_PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "scope": "functional NAND allocation only; not an electrical BOM",
    }


def _json_value(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in sorted(value.items())}
    return value


def _level_name(level):
    """JSON-safe name of a four-state netlist level."""
    if level is Logic.ZERO:
        return 0
    if level is Logic.ONE:
        return 1
    if level is Logic.X or level is Logic.Z:
        return level.value
    raise TypeError(f"Unexpected netlist level: {level!r}")


def expected_word(stage, opcode_index):
    """Independent codec word for one project stage/opcode pair."""
    if type(stage) is not int or not 0 <= stage < STAGE_COUNT:
        raise IndexError("Stage out of range")
    if type(opcode_index) is not int or not 0 <= opcode_index < OPCODE_COUNT:
        raise IndexError("Opcode index out of range")
    strobe, next_stage = STAGE_TRANSITIONS[stage]
    return encode_control_word(stage, next_stage, frozenset((strobe,)),
                               opcode_index)


class ControlStoreDecoderNetlist:
    """Read-only comparison of the NAND ROM plane with the control store.

    ``store`` is only read through ``entries``, ``names`` and ``__len__``; the
    supplied store is never clocked, reset or edited.  ``words`` optionally
    overrides the *circuit programming* so injected drift is reported rather
    than hidden.
    """

    def __init__(self, store=None, words=None):
        self.store = store if store is not None else ControlStore()
        self.words = canonical_words() if words is None else validate_words(words)
        self._compared = 0
        self._mismatches = []

    def _check(self, field, expected, actual, *, address=None, opcode=None,
               stage=None, bit=None, vector=None, label=None):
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
                "bit": bit,
                "vector": vector,
                "label": label,
            })

    def _check_contract(self, circuit):
        self._check("address_bits", ADDRESS_BITS, 9, vector="contract")
        self._check("capacity", CAPACITY, 320, vector="contract")
        self._check("word_bits", WORD_BITS, MASK48.bit_length(),
                    vector="contract")
        self._check("opcode_count", OPCODE_COUNT, 80, vector="contract")
        self._check("stage_count", STAGE_COUNT, 4, vector="contract")
        self._check("control_names", tuple(CONTROL_NAMES),
                    ("rpk", "pvr", "spop", "izop", "retire", "hold", "clear"),
                    vector="contract")
        self._check("circuit_name", circuit.name,
                    "besm6-control-store-decoder-rom", vector="contract")
        self._check("circuit_inputs", sorted(circuit.inputs),
                    [f"a{i}" for i in range(ADDRESS_BITS)], vector="contract")
        expected_outputs = [f"word{i}" for i in range(WORD_BITS)]
        expected_outputs += ["supported", "unsupported"]
        self._check("circuit_outputs", sorted(circuit.outputs),
                    sorted(expected_outputs), vector="contract")
        self._check("programmed_words", len(self.words), CAPACITY,
                    vector="contract")
        self._check("store_entries", len(self.store), CAPACITY,
                    vector="contract")

    def _check_entry(self, address, word, outputs):
        index, stage = divmod(address, STAGE_COUNT)
        entry = self.store.entries[address]
        strobe, next_stage = STAGE_TRANSITIONS[stage]
        encoded = expected_word(stage, index)
        name = entry.opcode
        decimals = {
            "label": "entry",
            "address": address,
            "opcode": name,
            "stage": stage,
            "vector": "entry",
        }

        self._check("entry_address", address, entry.address, **decimals)
        self._check("entry_opcode_index", index, entry.opcode_index, **decimals)
        self._check("entry_stage", stage, entry.stage, **decimals)
        self._check("entry_strobes", frozenset((strobe,)), entry.strobes,
                    **decimals)
        self._check("entry_next_stage", next_stage, entry.next_stage, **decimals)
        self._check("entry_word", encoded, entry.word, **decimals)
        self._check("encoded_word", encoded, word, **decimals)
        self._check("programmed_word", self.words[address], word, **decimals)

        # Every one of the 48 physical output wires is compared individually.
        for bit in range(WORD_BITS):
            expected_bit = (encoded >> bit) & 1
            actual_bit = (word >> bit) & 1
            bit_context = dict(decimals, label="word_bit", bit=bit)
            self._check("word_bit", expected_bit, actual_bit, **bit_context)
            self._check("entry_word_bit", (entry.word >> bit) & 1,
                        actual_bit, **bit_context)

        decoded = decode_control_word(word)
        self._check("decoded_stage", stage, decoded["stage"], **decimals)
        self._check("decoded_next_stage", next_stage, decoded["next_stage"],
                    **decimals)
        self._check("decoded_opcode_index", index, decoded["opcode_index"],
                    **decimals)
        self._check("decoded_strobes", frozenset((strobe,)),
                    decoded["strobes"], **decimals)
        self._check("decoded_reserved", 0, decoded["reserved"], **decimals)
        reencoded = encode_control_word(decoded["stage"],
                                        decoded["next_stage"],
                                        decoded["strobes"],
                                        decoded["opcode_index"])
        self._check("encode_decode_round_trip", word, reencoded, **decimals)
        self._check("unsupported_in_range", 0,
                    _level_name(outputs["unsupported"]), **decimals)
        self._check("supported_in_range", 1,
                    _level_name(outputs["supported"]), **decimals)
        return {
            "label": "entry",
            "address": address,
            "opcode_index": index,
            "opcode": name,
            "stage": stage,
            "strobe": strobe,
            "next_stage": next_stage,
            "word": word,
            "word_hex": f"0x{word:012x}",
            "expected_word": encoded,
            "entry_word": entry.word,
            "decoded": {
                "stage": decoded["stage"],
                "next_stage": decoded["next_stage"],
                "opcode_index": decoded["opcode_index"],
                "strobes": sorted(decoded["strobes"]),
                "reserved": decoded["reserved"],
            },
        }

    def _check_unsupported_range(self, circuit):
        vectors = []
        for address in range(CAPACITY, 1 << ADDRESS_BITS):
            outputs = circuit.evaluate(bus_inputs("a", ADDRESS_BITS, address))
            context = {"address": address, "vector": "unsupported"}
            self._check("unsupported_out_of_range", 1,
                        _level_name(outputs["unsupported"]), **context)
            self._check("supported_out_of_range", 0,
                        _level_name(outputs["supported"]), **context)
            try:
                word = bus_value(outputs, "word", WORD_BITS)
            except ValueError:
                word = None
            vectors.append({
                "label": "unsupported",
                "address": address,
                "unsupported": _level_name(outputs["unsupported"]),
                "supported": _level_name(outputs["supported"]),
                "word": word,
            })
        return vectors

    def _check_unknown_addresses(self, circuit):
        vectors = []
        for level in ("X", "Z"):
            for bit in range(ADDRESS_BITS):
                inputs = bus_inputs("a", ADDRESS_BITS, 0)
                inputs[f"a{bit}"] = level
                outputs = circuit.evaluate(inputs)
                context = {"address": None, "bit": bit,
                           "vector": f"unknown_address_{level}"}
                self._check("unsupported_unknown_address", "X",
                            _level_name(outputs["unsupported"]), **context)
                word_levels = []
                for word_bit in range(WORD_BITS):
                    actual = _level_name(outputs[f"word{word_bit}"])
                    word_levels.append(actual)
                    self._check("word_bit_unknown_address", "X", actual,
                                address=None, bit=word_bit,
                                vector=f"unknown_address_{level}")
                vectors.append({
                    "label": "unknown_address",
                    "level": level,
                    "bit": bit,
                    "unsupported": _level_name(outputs["unsupported"]),
                    "word_levels": word_levels,
                })
        return vectors

    def compare(self):
        """Run a fresh read-only comparison and return a JSON-safe report."""
        self._compared = 0
        self._mismatches = []
        circuit = build_circuit(self.words)
        self._check_contract(circuit)
        vectors = []
        for address in range(CAPACITY):
            outputs = circuit.evaluate(bus_inputs("a", ADDRESS_BITS, address))
            try:
                word = bus_value(outputs, "word", WORD_BITS)
            except ValueError:
                word = None
                self._check("word_is_binary", True, False, address=address,
                            vector="entry")
            if word is not None:
                vectors.append(self._check_entry(address, word, outputs))
        vectors.extend(self._check_unsupported_range(circuit))
        vectors.extend(self._check_unknown_addresses(circuit))
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": deepcopy(self._mismatches),
            "mismatch_count": len(self._mismatches),
            "vectors": vectors,
            "vector_count": len(vectors),
            "capacity": CAPACITY,
            "address_bits": ADDRESS_BITS,
            "word_bits": WORD_BITS,
            "resources": resources(circuit),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": "unknown",
            "verified": False,
            "confidence": "assumption",
            "historical_microprogram": False,
            "scope": (
                "explicit NAND decoder/ROM reference and read-only "
                "cross-check of the project control store only"
            ),
            "source": SOURCE_TEXT,
        }

    def report(self):
        """Alias for :meth:`compare` with an honest unknown timing status."""
        return self.compare()

    def export_json(self, path):
        """Create a deterministic JSON dump; never overwrite an existing file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": SCHEMA, "report": self.report()}
        text = json.dumps(payload, ensure_ascii=False, indent=2,
                          sort_keys=True) + "\n"
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
        return path


def main():
    print(json.dumps(ControlStoreDecoderNetlist().report(), ensure_ascii=False,
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
