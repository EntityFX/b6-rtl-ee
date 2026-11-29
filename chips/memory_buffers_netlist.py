"""Explicit NAND observe/reference network for БРЧ/БРС/БАС decisions.

The canonical :class:`memory_buffers.MemoryBuffers` stays the single owner of
every BRCH/BRS/BAS cell.  This module builds a fresh acyclic zero-delay circuit
that decides **one logical request** from read-only observations of those cells
plus one caller-supplied event: valid tags, ready handshakes, one grant port,
15-bit tag search, recency/replacement, conflict refusal and protection/FAIL.
It never fetches, refills or writes a word itself; every accepted write is
delegated to the private canonical instance and compared afterwards.

``0x7FFF`` is reserved by this logical policy as the empty-tag marker.  A
request that uses it is refused explicitly; the canonical block can still
store it, but this observer never guesses a validity bit from an ambiguous
cell value.  The canonical block has no valid/ready/recency state, so ready and
recency are per-event observations, not a second buffer, queue or executor.

All intervals are logical steps only: no nanosecond value, frequency, gate
delay, package lead assignment, equivalence gate count or electrical claim is
made.  ``timing_status`` is ``"unknown"`` and `verified` is always ``False``.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from memory_buffers import BAS_BITS, MASK15, MASK50, MemoryBuffers  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, logic, mux2, not1, or2, xor2,
)

SCHEMA = "besm6-memory-buffers-netlist-v1"
BLOCK = "memory buffers (БРЧ/БРС/БАС) explicit NAND observe/reference network"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

INVALID_TAG = MASK15          # reserved policy marker, never a requested tag
SLOTS = 4
SLOT_BITS = 2
KIND_BITS = 2
AGE_BITS = 2
SEED = 0x42554646

KIND_BRCH_READ = 0
KIND_BRCH_WRITE = 1
KIND_BRS_READ = 2
KIND_BRS_WRITE = 3
KIND_NAMES = {
    "brch_read": KIND_BRCH_READ,
    "brch_write": KIND_BRCH_WRITE,
    "brs_read": KIND_BRS_READ,
    "brs_write": KIND_BRS_WRITE,
}
CODE_KINDS = {code: name for name, code in KIND_NAMES.items()}

DEFAULT_TAGS = (INVALID_TAG,) * SLOTS
DEFAULT_AGES = (0, 1, 2, 3)

SCALAR_BITS = (
    "grant", "hit", "miss", "valid_any", "ready_any", "protection_fault",
    "fail", "stall", "conflict", "grant_brch_read", "grant_brch_write",
    "grant_brs_read", "grant_brs_write", "replacement", "victim_valid",
)
BUS_WIDTHS = {
    "valid": SLOTS,
    "ready_out": SLOTS,
    "tag_match": SLOTS,
    "grant_slot": SLOTS,
    "victim_slot": SLOTS,
    "victim_age": AGE_BITS,
    "selected_tag": BAS_BITS,
}
OUTPUT_BITS = SCALAR_BITS + tuple(
    f"{prefix}{index}"
    for prefix, width in BUS_WIDTHS.items()
    for index in range(width)
)
OUTPUT_SET = frozenset(OUTPUT_BITS)
CELL_NAMES = ("BRCH", "BRS", "BAS")
CELL_FIELDS = tuple(
    f"{name}{index}" for name in CELL_NAMES for index in range(SLOTS)
)
RESULT_FIELDS = ("status", "slot", "raw", "tag")
COMPARE_FIELDS_PER_STEP = len(OUTPUT_BITS) + len(CELL_FIELDS) + len(RESULT_FIELDS)

ASSUMPTIONS = (
    "Exactly one private canonical MemoryBuffers instance owns all BRCH/BRS/BAS "
    "cells; this module creates no second buffer, cache, page map or executor.",
    "Validity is derived from the observed BAS tag only: 0x7FFF is the reserved "
    "empty marker and every other 15-bit value is a valid tag. A request with "
    "the reserved tag is refused explicitly, never reinterpreted as zero.",
    "Ready bits and recency codes are read-only observations supplied with one "
    "event; the canonical block has no handshake or recency cells of its own.",
    "Recency codes are two-bit ranks 0..3 (smaller is more recent). Equal ranks "
    "are resolved deterministically towards the higher slot index.",
    "A free slot has priority over a valid slot by receiving the maximum rank; "
    "replacement is a combinational decision, not a stored LRU queue.",
    "One grant port exists: at most one grant_slot bit may be asserted; two "
    "matching tags are a conflict and produce FAIL instead of two grants.",
    "Tag search is explicit NAND equality over 15 BAS/tag bits per slot; a miss "
    "never triggers fetch admission or a BRS refill here.",
    "FAIL is the logical refusal on protection, absent ready or tag conflict; "
    "protected requests are never performed by the canonical block.",
    "Accepted reads and writes are delegated to the canonical MemoryBuffers; "
    "the netlist observes and compares, and never publishes a word itself.",
    "reset() commits zero words and the reserved empty tag through the canonical "
    "write API; audit counters and recorded mismatches are retained.",
    "KR1554LA3 is a functional four-section package allocation from a real "
    "Circuit; no package lead assignment, delay, setup/hold or load is claimed.",
)

UNMODELLED = (
    "MRAM fetch/admission and BRS refill scheduling",
    "operand-buffer interaction with БРЗ and deferred stores",
    "memory control bits, parity and external protection tables",
    "real clocking, latch behaviour, gate delays, fan-out and output loading",
    "physical package lead assignment, routing, power and electrical BOM",
    "nanosecond intervals, frequencies and equivalence-gate estimates",
    "a second buffer, cache, register bank or independent executor",
)


class UnsupportedBufferCase(RuntimeError):
    """Explicit refusal of a state, vector or event outside the model."""


# ----------------------------------------------------------------- helpers
def _bit(value, name):
    level = logic(value)
    if level is Logic.ZERO:
        return 0
    if level is Logic.ONE:
        return 1
    raise ValueError(f"{name} must be a binary 0/1 level")


def _wire_int(values, name):
    level = logic(values[name])
    if level is Logic.ZERO:
        return 0
    if level is Logic.ONE:
        return 1
    raise UnsupportedBufferCase(f"unknown level on {name}: {level.name}")


def _bus_int(values, prefix, width):
    value = 0
    for index in range(width):
        name = f"{prefix}{index}"
        level = logic(values[name])
        if level is Logic.ONE:
            value |= 1 << index
        elif level is not Logic.ZERO:
            raise UnsupportedBufferCase(f"unknown level on {name}: {level.name}")
    return value


def _and_reduce(circuit, wires):
    current = list(wires)
    if not current:
        return circuit.one
    while len(current) > 1:
        current = [and2(circuit, current[i], current[i + 1])
                   for i in range(0, len(current) - 1, 2)]
    return current[0]


def _or_reduce(circuit, wires):
    current = list(wires)
    if not current:
        return circuit.zero
    while len(current) > 1:
        following = [or2(circuit, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _at_least2(circuit, left, right):
    """NAND comparison ``left >= right`` for two-bit buses."""
    if len(left) != AGE_BITS or len(right) != AGE_BITS:
        raise ValueError("Comparison buses must be two bits wide")
    high_greater = and2(circuit, left[1], not1(circuit, right[1]))
    high_equal = not1(circuit, xor2(circuit, left[1], right[1]))
    low_ge = or2(circuit, left[0], not1(circuit, right[0]))
    return or2(circuit, high_greater, and2(circuit, high_equal, low_ge))


# ------------------------------------------------------------------ netlist
def build_circuit():
    """Build a fresh acyclic NAND decision graph for one logical request.

    Every gate reads only circuit inputs or an earlier gate output, so
    combinational feedback cannot be expressed through the construction API.
    No node stores word data; all tag observations are inputs from the canonical
    cells.
    """
    c = Circuit("besm6-memory-buffers-decisions")
    request = c.input("request")
    protection = c.input("protection")
    kind = c.input_bus("kind", KIND_BITS)
    slot = c.input_bus("slot", SLOT_BITS)
    tag = c.input_bus("tag", BAS_BITS)
    cells = tuple(c.input_bus(f"bas{index}", BAS_BITS)
                  for index in range(SLOTS))
    ready = c.input_bus("ready", SLOTS)
    ages = tuple(c.input_bus(f"age{index}", AGE_BITS)
                 for index in range(SLOTS))

    not_protection = not1(c, protection)
    allowed = and2(c, request, not_protection)
    protection_fault = and2(c, request, protection)

    k0, k1 = kind
    nk0, nk1 = not1(c, k0), not1(c, k1)
    is_brch_read = and2(c, nk1, nk0)
    is_brch_write = and2(c, nk1, k0)
    is_brs_read = and2(c, k1, nk0)
    is_brs_write = and2(c, k1, k0)

    s0, s1 = slot
    ns0, ns1 = not1(c, s0), not1(c, s1)
    slot_onehot = (
        and2(c, ns1, ns0),
        and2(c, ns1, s0),
        and2(c, s1, ns0),
        and2(c, s1, s0),
    )

    # A reserved all-ones BAS tag means empty; anything else is valid.
    valid_bits = tuple(not1(c, _and_reduce(c, cell)) for cell in cells)
    valid_any = _or_reduce(c, valid_bits)
    ready_any = _or_reduce(c, ready)
    no_ready = and2(c, request, not1(c, ready_any))

    # Explicit bitwise NAND equality of the requested tag with each BAS tag.
    matches = []
    for cell, valid in zip(cells, valid_bits):
        equal = c.one
        for left, right in zip(tag, cell):
            equal = and2(c, equal, not1(c, xor2(c, left, right)))
        matches.append(and2(c, valid, equal))
    tag_match = tuple(matches)
    hit = _or_reduce(c, tag_match)
    conflict = c.zero
    for left in range(SLOTS):
        for right in range(left + 1, SLOTS):
            conflict = or2(c, conflict,
                           and2(c, tag_match[left], tag_match[right]))
    conflict_fail = and2(c, and2(c, request, is_brs_read), conflict)
    miss = and2(c, and2(c, allowed, is_brs_read), not1(c, hit))

    # Empty slots get rank 3, so they win before any valid slot. Ties go to the
    # higher index through the >= comparator below.
    ranks = tuple(
        tuple(mux2(c, valid_bits[index], c.one, age)
              for age in ages[index])
        for index in range(SLOTS)
    )
    seen = c.zero
    max_rank = (c.zero, c.zero)
    victim = [c.zero] * SLOTS
    for index in range(SLOTS):
        beat = or2(c, not1(c, seen), _at_least2(c, ranks[index], max_rank))
        candidate = and2(c, ready[index], beat)
        seen = or2(c, seen, ready[index])
        max_rank = tuple(mux2(c, candidate, max_rank[bit], ranks[index][bit])
                         for bit in range(AGE_BITS))
        victim = [mux2(c, candidate, victim[slot_index],
                       c.one if slot_index == index else c.zero)
                  for slot_index in range(SLOTS)]
    victim_slot = tuple(victim)

    no_conflict = not1(c, conflict)
    brch_read = and2(c, allowed, is_brch_read)
    brch_write = and2(c, allowed, is_brch_write)
    brs_read = and2(c, allowed, is_brs_read)
    brs_write = and2(c, allowed, is_brs_write)

    grant_brch_reads = tuple(
        and2(c, and2(c, brch_read, slot_onehot[index]), ready[index])
        for index in range(SLOTS)
    )
    grant_brch_writes = tuple(
        and2(c, and2(c, brch_write, slot_onehot[index]), ready[index])
        for index in range(SLOTS)
    )
    grant_brs_reads = tuple(
        and2(c, and2(c, and2(c, brs_read, tag_match[index]), ready[index]),
             no_conflict)
        for index in range(SLOTS)
    )
    grant_brs_writes = tuple(
        and2(c, brs_write, victim_slot[index]) for index in range(SLOTS)
    )
    grant_slot = tuple(
        or2(c, or2(c, grant_brch_reads[index], grant_brch_writes[index]),
            or2(c, grant_brs_reads[index], grant_brs_writes[index]))
        for index in range(SLOTS)
    )
    grant = _or_reduce(c, grant_slot)

    selected = cells[0]
    for index in range(1, SLOTS):
        selected = tuple(
            mux2(c, grant_slot[index], selected[bit], cells[index][bit])
            for bit in range(BAS_BITS)
        )

    stall = and2(c, request, not1(c, grant))
    fail = or2(c, or2(c, protection_fault, no_ready), conflict_fail)

    c.output("grant", grant)
    c.output("hit", hit)
    c.output("miss", miss)
    c.output("valid_any", valid_any)
    c.output("ready_any", ready_any)
    c.output("protection_fault", protection_fault)
    c.output("fail", fail)
    c.output("stall", stall)
    c.output("conflict", conflict)
    c.output("grant_brch_read", _or_reduce(c, grant_brch_reads))
    c.output("grant_brch_write", _or_reduce(c, grant_brch_writes))
    c.output("grant_brs_read", _or_reduce(c, grant_brs_reads))
    c.output("grant_brs_write", _or_reduce(c, grant_brs_writes))
    c.output("replacement", _or_reduce(c, grant_brs_writes))
    c.output("victim_valid", seen)
    c.output_bus("valid", valid_bits)
    c.output_bus("ready_out", ready)
    c.output_bus("tag_match", tag_match)
    c.output_bus("grant_slot", grant_slot)
    c.output_bus("victim_slot", victim_slot)
    c.output_bus("victim_age", max_rank)
    c.output_bus("selected_tag", selected)
    return c


def _resource_map(circuit):
    measured = circuit.resources()
    return {
        "nand_gates": measured["nand_gates"],
        "packages": measured["quad_nand_packages"],
        "quad_nand_packages": measured["quad_nand_packages"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "unused_nand_sections": measured["unused_nand_sections"],
        "depth": measured["max_logic_depth"],
        "max_logic_depth": measured["max_logic_depth"],
        "max_internal_input_loads": measured["max_internal_input_loads"],
        "scope": ("functional four-NAND package allocation from a real "
                  "Circuit, not an electrically qualified BOM"),
    }


def resources():
    """Resource report measured on a freshly built circuit."""
    return _resource_map(build_circuit())


def control_inputs(*, request=1, protection=0, kind=KIND_BRCH_READ, slot=0,
                   tag=0, bas=None, ready=0, ages=None,
                   x_level=None, z_level=None):
    """Build a complete binary input map for :func:`build_circuit`.

    ``x_level``/``z_level`` name one already-valid input wire to drive with
    X or Z; they exist so unknown levels can be probed without weakening
    validation of the ordinary binary domain.
    """
    bas = DEFAULT_TAGS if bas is None else bas
    ages = DEFAULT_AGES if ages is None else ages
    if type(kind) is not int or not 0 <= kind < 1 << KIND_BITS:
        raise ValueError("kind must fit two bits")
    if type(slot) is not int or not 0 <= slot < SLOTS:
        raise IndexError(f"slot must be 0..{SLOTS - 1}")
    if type(tag) is not int or not 0 <= tag <= MASK15:
        raise ValueError("tag must fit 15 bits")
    if len(bas) != SLOTS or any(
            type(value) is not int or not 0 <= value <= MASK15
            for value in bas):
        raise ValueError("bas must contain four 15-bit tags")
    if type(ready) is not int or not 0 <= ready < 1 << SLOTS:
        raise ValueError("ready must be a four-bit mask")
    if len(ages) != SLOTS or any(
            type(value) is not int or not 0 <= value < 1 << AGE_BITS
            for value in ages):
        raise ValueError("ages must contain four two-bit ranks")

    values = {
        "request": _bit(request, "request"),
        "protection": _bit(protection, "protection"),
    }
    values.update(bus_inputs("kind", KIND_BITS, kind))
    values.update(bus_inputs("slot", SLOT_BITS, slot))
    values.update(bus_inputs("tag", BAS_BITS, tag))
    for index, observed in enumerate(bas):
        values.update(bus_inputs(f"bas{index}", BAS_BITS, observed))
    values.update(bus_inputs("ready", SLOTS, ready))
    for index, age in enumerate(ages):
        values.update(bus_inputs(f"age{index}", AGE_BITS, age))
    if x_level is not None and z_level is not None:
        raise ValueError("Use either x_level or z_level, not both")
    for name, level in ((x_level, "X"), (z_level, "Z")):
        if name is None:
            continue
        if name not in values:
            raise ValueError(f"Unknown input wire: {name!r}")
        values[name] = level
    return values


def _decode_inputs(values):
    return {
        "request": _wire_int(values, "request"),
        "protection": _wire_int(values, "protection"),
        "kind": _bus_int(values, "kind", KIND_BITS),
        "slot": _bus_int(values, "slot", SLOT_BITS),
        "tag": _bus_int(values, "tag", BAS_BITS),
        "bas": tuple(_bus_int(values, f"bas{index}", BAS_BITS)
                     for index in range(SLOTS)),
        "ready": _bus_int(values, "ready", SLOTS),
        "ages": tuple(_bus_int(values, f"age{index}", AGE_BITS)
                      for index in range(SLOTS)),
    }


def _reference(decoded):
    """Pure Python statement of the same decision, for vector checking."""
    request = decoded["request"]
    protection = decoded["protection"]
    kind = decoded["kind"]
    slot = decoded["slot"]
    tag = decoded["tag"]
    bas = decoded["bas"]
    ready_mask = decoded["ready"]
    ages = decoded["ages"]
    allowed = int(bool(request and not protection))
    ready_bits = tuple((ready_mask >> index) & 1 for index in range(SLOTS))
    valid = tuple(int(value != INVALID_TAG) for value in bas)
    matches = tuple(int(bool(valid[index] and bas[index] == tag))
                    for index in range(SLOTS))
    hit = int(any(matches))
    conflict = int(sum(matches) >= 2)

    ranks = tuple(3 if not valid[index] else ages[index]
                  for index in range(SLOTS))
    seen = False
    max_rank = 0
    victim = [0] * SLOTS
    for index in range(SLOTS):
        candidate = bool(ready_bits[index] and (not seen or
                                                ranks[index] >= max_rank))
        seen = seen or bool(ready_bits[index])
        if candidate:
            max_rank = ranks[index]
            victim = [int(other == index) for other in range(SLOTS)]

    no_conflict = not conflict
    grant_brch_reads = tuple(
        int(bool(allowed and kind == KIND_BRCH_READ and slot == index
                 and ready_bits[index])) for index in range(SLOTS))
    grant_brch_writes = tuple(
        int(bool(allowed and kind == KIND_BRCH_WRITE and slot == index
                 and ready_bits[index])) for index in range(SLOTS))
    grant_brs_reads = tuple(
        int(bool(allowed and kind == KIND_BRS_READ and matches[index]
                 and ready_bits[index] and no_conflict))
        for index in range(SLOTS))
    grant_brs_writes = tuple(
        int(bool(allowed and kind == KIND_BRS_WRITE and victim[index]))
        for index in range(SLOTS))
    grant_slot = tuple(
        int(bool(grant_brch_reads[index] or grant_brch_writes[index]
                 or grant_brs_reads[index] or grant_brs_writes[index]))
        for index in range(SLOTS))
    grant = int(any(grant_slot))
    selected = bas[grant_slot.index(1)] if grant else bas[0]
    ready_any = int(any(ready_bits))
    expected = dict(zip(SCALAR_BITS, (
        grant, hit,
        int(bool(allowed and kind == KIND_BRS_READ and not hit)),
        int(any(valid)), ready_any,
        int(bool(request and protection)),
        int(bool(request and protection) or bool(request and not ready_any)
            or bool(request and kind == KIND_BRS_READ and conflict)),
        int(bool(request and not grant)), conflict,
        int(any(grant_brch_reads)), int(any(grant_brch_writes)),
        int(any(grant_brs_reads)), int(any(grant_brs_writes)),
        int(any(grant_brs_writes)), int(seen),
    )))
    for index in range(SLOTS):
        expected[f"valid{index}"] = valid[index]
        expected[f"ready_out{index}"] = ready_bits[index]
        expected[f"tag_match{index}"] = matches[index]
        expected[f"grant_slot{index}"] = grant_slot[index]
        expected[f"victim_slot{index}"] = victim[index]
    for index in range(AGE_BITS):
        expected[f"victim_age{index}"] = (max_rank >> index) & 1
    for index in range(BAS_BITS):
        expected[f"selected_tag{index}"] = (selected >> index) & 1
    if set(expected) != OUTPUT_SET:
        raise AssertionError("Reference outputs do not match OUTPUT_BITS")
    return expected


def reference_control(**kwargs):
    """Pure Python reference; X/Z inputs are refused, never treated as zero."""
    return _reference(_decode_inputs(control_inputs(**kwargs)))


def evaluate_control(**kwargs):
    """Evaluate a fresh circuit on one vector, preserving raw Logic levels."""
    return build_circuit().evaluate(control_inputs(**kwargs))


def probe(inputs, circuit=None):
    """Evaluate one vector with strict binary output decoding."""
    if circuit is None:
        circuit = build_circuit()
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    outputs = circuit.evaluate(inputs)
    result = {name: _wire_int(outputs, name) for name in SCALAR_BITS}
    for prefix, width in BUS_WIDTHS.items():
        for index in range(width):
            name = f"{prefix}{index}"
            result[name] = _wire_int(outputs, name)
    if set(result) != OUTPUT_SET:
        raise AssertionError("Probe outputs do not match OUTPUT_BITS")
    return result


# ------------------------------------------------------------------ events
@dataclass(frozen=True)
class Operation:
    """One logical request; no word data or cells are stored here."""

    kind: str
    slot: int = 0
    tag: int = 0
    raw: int = 0
    ready: int = (1 << SLOTS) - 1
    ages: tuple = DEFAULT_AGES
    protection: int = 0

    def __post_init__(self):
        if self.kind not in KIND_NAMES:
            raise ValueError(f"Unknown buffer operation: {self.kind!r}")
        if type(self.slot) is not int or not 0 <= self.slot < SLOTS:
            raise IndexError(f"slot must be 0..{SLOTS - 1}")
        if type(self.tag) is not int or not 0 <= self.tag <= MASK15:
            raise ValueError("tag must fit 15 bits")
        if self.tag == INVALID_TAG:
            raise UnsupportedBufferCase("reserved empty tag cannot be requested")
        if type(self.raw) is not int or not 0 <= self.raw <= MASK50:
            raise ValueError("raw word must fit 50 bits")
        if type(self.ready) is not int or not 0 <= self.ready < 1 << SLOTS:
            raise ValueError("ready must be a four-bit mask")
        if (len(self.ages) != SLOTS or any(
                type(value) is not int or not 0 <= value < 1 << AGE_BITS
                for value in self.ages)):
            raise ValueError("ages must contain four two-bit ranks")
        _bit(self.protection, "protection")


def directed_operations():
    """Directed hit, miss, eviction, conflict and refusal sequence."""
    return (
        Operation("brs_read", tag=0x1234),
        Operation("brs_write", tag=0x1234, raw=0xAA55, ready=0b0001),
        Operation("brs_read", tag=0x1234),
        Operation("brs_read", tag=0x5678),
        Operation("brs_write", tag=0x1111, raw=0x11, ready=0b0010),
        Operation("brs_write", tag=0x2222, raw=0x22, ready=0b0100),
        Operation("brs_write", tag=0x3333, raw=0x33, ready=0b1000),
        Operation("brs_write", tag=0x4444, raw=0x44, ready=0b1111,
                  ages=(3, 2, 1, 0)),
        Operation("brs_read", tag=0x1234),
        Operation("brs_read", tag=0x4444),
        Operation("brs_write", tag=0x4444, raw=0x55, ready=0b0010,
                  ages=(2, 3, 1, 0)),
        Operation("brs_read", tag=0x4444),
        Operation("brs_read", tag=0x4444, protection=1),
        Operation("brch_write", slot=2, raw=MASK50, ready=0),
        Operation("brch_write", slot=2, raw=MASK50, ready=0b0100),
        Operation("brch_read", slot=2, ready=0b0100),
    )


def boundary_operations():
    """Boundary tags, boundary words, empty/full ready and age ties."""
    return (
        Operation("brs_read", tag=0),
        Operation("brs_write", tag=0, raw=0, ready=0b0001),
        Operation("brs_read", tag=0, ready=0b0001),
        Operation("brs_read", tag=MASK15 - 1),
        Operation("brs_write", tag=MASK15 - 1, raw=MASK50, ready=0b0010),
        Operation("brs_read", tag=MASK15 - 1, ready=0b0010),
        Operation("brch_write", slot=0, raw=0, ready=0b0001),
        Operation("brch_read", slot=0, ready=0b0001),
        Operation("brch_write", slot=3, raw=MASK50, ready=0b1000),
        Operation("brch_read", slot=3, ready=0b1000),
        Operation("brs_read", tag=0x1234, ready=0),
        Operation("brs_read", tag=0x1234, protection=1),
        Operation("brs_write", tag=0x2222, raw=0x22, ready=0b0100),
        Operation("brs_write", tag=0x3333, raw=0x33, ready=0b1000),
        Operation("brs_write", tag=0x5555, raw=0x55, ready=0b1111,
                  ages=(1, 1, 1, 1)),
        Operation("brs_read", tag=0x5555),
    )


def pseudorandom_operations(seed=SEED, count=48):
    """Deterministic pseudorandom mixed sequences over the binary domain."""
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    if type(count) is not int or not 0 <= count <= 512:
        raise ValueError("count must be an integer in 0..512")
    rng = random.Random(seed)
    kinds = tuple(KIND_NAMES)
    tags = (0, 1, 0x1234, 0x2345, MASK15 - 1)
    operations = []
    for _ in range(count):
        ages = list(range(SLOTS))
        rng.shuffle(ages)
        operations.append(Operation(
            kinds[rng.randrange(len(kinds))],
            slot=rng.randrange(SLOTS),
            tag=tags[rng.randrange(len(tags))],
            raw=rng.randrange(1 << 50),
            ready=rng.randrange(1, 1 << SLOTS),
            ages=tuple(ages),
            protection=int(rng.randrange(8) == 0),
        ))
    return tuple(operations)


def _view_inputs(inputs):
    """JSON-safe view of one circuit input vector."""
    view = {}
    for name, raw in inputs.items():
        level = logic(raw)
        view[name] = level.name if level in (Logic.X, Logic.Z) else int(level.value)
    return view


# ------------------------------------------------------------------ harness
class MemoryBuffersNetlist:
    """Compare the NAND decisions with one private canonical MemoryBuffers.

    The observer owns one canonical instance; no caller instance, bank or cell
    is borrowed or changed. Every operation is evaluated from canonical cells
    before the canonical action, then all decisions, resulting cells and the
    delegated result are compared. Mismatches are recorded, never patched.
    """

    def __init__(self, *, seed=SEED, random_cases=48):
        if type(seed) is not int or seed < 0:
            raise ValueError("seed must be a non-negative integer")
        if type(random_cases) is not int or not 0 <= random_cases <= 512:
            raise ValueError("random_cases must be an integer in 0..512")
        self.seed = seed
        self.random_cases = random_cases
        self.buffers = MemoryBuffers()
        self.circuit = build_circuit()
        self._compared = 0
        self._mismatches = []
        self._operations = 0
        self._families = {"directed": 0, "boundary": 0, "random": 0}
        self.last_inputs = None
        self.last_outputs = None
        self.last_expected = None
        self.last_result = None
        self.reset()

    def resources(self):
        return _resource_map(self.circuit)

    def cells(self):
        """Read-only view of the canonical cells; never used as shadow state."""
        return {
            "BRCH": tuple(self.buffers.read_brch(i) for i in range(SLOTS)),
            "BRS": tuple(self.buffers.read_brs(i) for i in range(SLOTS)),
            "BAS": tuple(self.buffers.read_bas(i) for i in range(SLOTS)),
        }

    def reset(self):
        """Commit canonical reset writes; retain audit counters and mismatches."""
        for index in range(SLOTS):
            self.buffers.write_brch(index, 0)
            self.buffers.write_brs(index, 0, INVALID_TAG)
        return self

    def probe(self, inputs):
        return probe(inputs, self.circuit)

    def expected_decision(self, inputs):
        """Reference hook; subclasses may corrupt it to prove mismatch audit."""
        return _reference(_decode_inputs(inputs))

    def _operation_inputs(self, operation):
        bas = tuple(self.buffers.read_bas(index) for index in range(SLOTS))
        return control_inputs(
            request=1,
            protection=operation.protection,
            kind=KIND_NAMES[operation.kind],
            slot=operation.slot,
            tag=operation.tag,
            bas=bas,
            ready=operation.ready,
            ages=operation.ages,
        )

    def _compare(self, field, expected, observed, operation, family,
                 index, inputs):
        self._compared += 1
        if expected == observed:
            return True
        self._mismatches.append({
            "operation": operation.kind,
            "family": family,
            "step": index,
            "field": field,
            "expected": expected,
            "observed": observed,
            "inputs": _view_inputs(inputs),
            "index": len(self._mismatches),
        })
        return False

    @staticmethod
    def _grant_index(observed):
        for index in range(SLOTS):
            if observed[f"grant_slot{index}"]:
                return index
        return None

    @staticmethod
    def _refused(observed):
        return bool(observed["protection_fault"] or observed["fail"]
                    or not observed["grant"])

    def _delegate(self, operation, observed):
        """The only state-changing path; all writes go to canonical cells."""
        if self._refused(observed):
            return {"status": "refused", "slot": None, "raw": None,
                    "tag": None}
        if operation.kind == "brch_read":
            return {"status": "ok", "slot": operation.slot,
                    "raw": self.buffers.read_brch(operation.slot), "tag": None}
        if operation.kind == "brch_write":
            self.buffers.write_brch(operation.slot, operation.raw)
            return {"status": "ok", "slot": operation.slot,
                    "raw": operation.raw, "tag": None}
        slot = self._grant_index(observed)
        if operation.kind == "brs_read":
            return {"status": "ok", "slot": slot,
                    "raw": self.buffers.read_brs(slot),
                    "tag": self.buffers.read_bas(slot)}
        self.buffers.write_brs(slot, operation.raw, operation.tag)
        return {"status": "ok", "slot": slot,
                "raw": operation.raw, "tag": operation.tag}

    @staticmethod
    def _expected_result(operation, observed, before):
        if MemoryBuffersNetlist._refused(observed):
            return {"status": "refused", "slot": None, "raw": None,
                    "tag": None}
        if operation.kind == "brch_read":
            return {"status": "ok", "slot": operation.slot,
                    "raw": before["BRCH"][operation.slot], "tag": None}
        if operation.kind == "brch_write":
            return {"status": "ok", "slot": operation.slot,
                    "raw": operation.raw, "tag": None}
        slot = MemoryBuffersNetlist._grant_index(observed)
        if operation.kind == "brs_read":
            return {"status": "ok", "slot": slot,
                    "raw": before["BRS"][slot], "tag": before["BAS"][slot]}
        return {"status": "ok", "slot": slot,
                "raw": operation.raw, "tag": operation.tag}

    @staticmethod
    def _expected_cells(operation, observed, before, result):
        expected = {name: list(values) for name, values in before.items()}
        if result["status"] == "ok":
            if operation.kind == "brch_write":
                expected["BRCH"][operation.slot] = operation.raw
            elif operation.kind == "brs_write":
                slot = MemoryBuffersNetlist._grant_index(observed)
                expected["BRS"][slot] = operation.raw
                expected["BAS"][slot] = operation.tag
        return {name: tuple(values) for name, values in expected.items()}

    def step(self, operation, family="directed"):
        """Evaluate one request, delegate it and compare every observable."""
        if not isinstance(operation, Operation):
            raise TypeError("operation must be an Operation")
        if family not in self._families:
            raise ValueError(f"Unknown operation family: {family!r}")
        index = self._operations
        before = self.cells()
        inputs = self._operation_inputs(operation)
        observed = self.probe(inputs)
        expected = self.expected_decision(inputs)
        for name in OUTPUT_BITS:
            self._compare(name, expected[name], observed[name],
                          operation, family, index, inputs)

        result = self._delegate(operation, observed)
        expected_result = self._expected_result(operation, observed, before)
        expected_cells = self._expected_cells(operation, observed, before,
                                              result)
        after = self.cells()
        flat_after = {f"{name}{slot}": after[name][slot]
                      for name in CELL_NAMES for slot in range(SLOTS)}
        flat_expected = {f"{name}{slot}": expected_cells[name][slot]
                         for name in CELL_NAMES for slot in range(SLOTS)}
        for field in CELL_FIELDS:
            self._compare("cells." + field, flat_expected[field],
                          flat_after[field], operation, family, index, inputs)
        for field in RESULT_FIELDS:
            self._compare("result." + field, expected_result[field],
                          result[field], operation, family, index, inputs)

        self._operations += 1
        self._families[family] += 1
        self.last_inputs = _view_inputs(inputs)
        self.last_outputs = dict(observed)
        self.last_expected = dict(expected)
        self.last_result = dict(result)
        return result

    def run(self, operations, family="directed"):
        return [self.step(operation, family) for operation in operations]

    def verify(self, seed=None, random_cases=None):
        """Run directed, boundary and pseudorandom sequences on private cells."""
        seed = self.seed if seed is None else seed
        random_cases = (self.random_cases if random_cases is None
                        else random_cases)
        self.reset()
        self.run(directed_operations(), "directed")
        self.run(boundary_operations(), "boundary")
        self.run(pseudorandom_operations(seed, random_cases), "random")
        return self.report()

    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": [dict(item) for item in self._mismatches],
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "operations": self._operations,
            "families": dict(self._families),
            "single_cell_owner": True,
            "canonical_instance": "private chips.memory_buffers.MemoryBuffers",
            "no_second_buffer": True,
            "no_fetch_admission": True,
            "no_write_substitution": True,
            "reserved_empty_tag": INVALID_TAG,
            "cells": {name: list(values)
                      for name, values in self.cells().items()},
            "last_inputs": (None if self.last_inputs is None
                            else dict(self.last_inputs)),
            "last_outputs": (None if self.last_outputs is None
                             else dict(self.last_outputs)),
            "last_expected": (None if self.last_expected is None
                              else dict(self.last_expected)),
            "last_result": (None if self.last_result is None
                            else dict(self.last_result)),
        }

    def export_json(self, path):
        """Deterministic create-only JSON dump; never overwrite a file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": SCHEMA, "report": self.report()}
        text = json.dumps(payload, ensure_ascii=False, indent=2,
                          sort_keys=True) + "\n"
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
        return path


__all__ = [
    "ASSUMPTIONS", "BLOCK", "CELL_FIELDS", "COMPARE_FIELDS_PER_STEP",
    "DEFAULT_AGES", "DEFAULT_TAGS", "INVALID_TAG", "KIND_BITS",
    "KIND_BRCH_READ", "KIND_BRCH_WRITE", "KIND_BRS_READ", "KIND_BRS_WRITE",
    "OUTPUT_BITS", "PART", "RESULT_FIELDS", "SCHEMA",
    "SECTIONS_PER_PACKAGE", "SEED", "SLOTS", "TIMING_STATUS", "UNMODELLED",
    "MemoryBuffersNetlist", "Operation", "UnsupportedBufferCase",
    "boundary_operations", "build_circuit", "control_inputs",
    "directed_operations", "evaluate_control", "probe", "pseudorandom_operations",
    "reference_control", "resources",
]
