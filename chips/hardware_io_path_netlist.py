"""Explicit observe/reference NAND network for the hardware I/O path.

This is a standalone reference graph, not a second executor.  It classifies
the ABI boundary owned by :mod:`hardware_io_path`: ``*70`` E70 disk/drum
routing, ``*74`` ABI halt, supported/unsupported extracodes, unit limits,
physIo/MapDrumToDisk refusal, the eff/M14 control-word fixation and the raw
``read_math``/``write_math`` callback contract.  The canonical
:class:`hardware_io_path.HardwareIoPath` (with UvuAdapter/UvuTransferEngine)
remains the only state owner and the only path that moves data.

The graph never imports ``block_io``/``dubna``/host media, never opens a host
file, never executes guest code and never replaces the default S7 path.  Its
cross-checks build *private* canonical instances from plain integers, run
directed/boundary/pseudorandom calls on them and record every field divergence.
Caller-owned machines, paths, banks and media are neither borrowed nor mutated.

All gates are real zero-delay NAND2 sections from :mod:`netlist`; the graph is
acyclic because a gate can only read earlier wires.  There is no timing claim:
``timing_status`` is ``unknown`` and ``verified`` is ``False``.
"""
from __future__ import annotations

import copy
from functools import lru_cache
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import hardware_io_path as PATH  # noqa: E402
import hardware_io_profile as PROFILE  # noqa: E402
import uvu_adapter as ADAPTER  # noqa: E402
import uvu_block as UVU  # noqa: E402
from uvu_adapter import UvuAdapterError  # noqa: E402
from uvu_transfer import ZONE_WORDS  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, bus_value, logic, mux2, not1, or2, xor2,
)

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1
MASK50 = (1 << 50) - 1

OP_BITS = 6
EFF_BITS = 15
CTRL_BITS = 48
RAW_BITS = 50
UNIT_BITS = 6
DMA_BITS = 15
ZONE_BITS = 12
SECTOR_BITS = 2
WORD_BITS = 12

DISK_BASE = UVU.DRUM_UNITS
DISK_LIMIT = ADAPTER.DISK_UNIT_LIMIT
DRUM_CONTROLLERS = (0, 1)
MAPPED_DRUM_UNIT = UVU.MAPPED_DRUM_UNIT
ADAPTER_CH3 = UVU.CHANNEL3_FREE
ADAPTER_CH4 = UVU.CHANNEL4_FREE

SCHEMA = "besm6-hardware-io-path-netlist-v1"
BLOCK = "hardware I/O path (observe/reference NAND classifier)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"
HOST_SERVICES = (
    "none: BlockIo/DubnaIO, host files, mounts and tape are not imported "
    "or called"
)

SUPPORTED_NAMES = ("*70", "*74")

ASSUMPTIONS = (
    "Observe-only reference: the graph classifies the hardware-extracode "
    "boundary but does not execute a transfer, halt a machine or replace the "
    "canonical HardwareIoPath/BlockMachine path.",
    "The extracode name is a 6-bit octal opcode; an unknown or out-of-range "
    "name is refused explicitly, never classified as a silent success.",
    "The *70 control word address is the ABI eff argument written to M14 "
    "(C# M16 == register 14); eff == 0 selects A and a nonzero eff selects "
    "the raw 48-bit word at M[eff].",
    "The observed M14 cell is a separate input; a difference from the ABI eff "
    "is recorded as an m14_abi mismatch and is never silently resolved.",
    "E70 units 24..39 map to engine units 0..15 (channel (unit-24)//8) and "
    "only drum units 0 and 1 are attached; this is adapter/profile policy, "
    "not a hardware passport.",
    "physIo with unit >= 17, disk seek (bit 40) and disk zone >= 1024 are "
    "explicit refusals, not substituted routes.",
    "Raw-memory callbacks use 15-bit mathematical addresses and 50-bit "
    "words; address 0 is a real DMA target, not the zero operand.",
    "For a read transfer the engine writes service and payload words through "
    "write_math; for a write transfer it reads them through read_math.  The "
    "direct control-word read at M[eff] is an ABI read, not a DMA callback.",
    "Ready bits are the engine's channel3/channel4/drum1/drum2 bits; the "
    "graph reports the planned bit and completion separately.",
    "Cross-checks use private HardwareIoPath/HardwareIoProfile instances and "
    "private minimal machines built from plain integers; caller-owned "
    "machines, paths and media are never touched.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no pinout, tpd/setup/hold, fan-out, ns, MHz or frequency is claimed.",
)

UNMODELLED = (
    "BlockIo, DubnaIO, S7 boot integration and the hosted service table",
    "host disk/tape files, volume mounts, guest device drivers and handlers",
    "hosted math, print, terminal, panel and OS-query results",
    "actual disk/drum word contents and host file geometry",
    "asynchronous completion delay, interrupt latency and electrical timing",
    "DMA/memory arbitration, DRAM refresh and pinout",
    "disk units 40..55, drum units 2..23 and unattached media",
    "the complete service-word content and physical media state",
)


class HardwareIoPathNetlistError(RuntimeError):
    """An input or observation the reference graph cannot express."""


class UnsupportedNetlistRequest(HardwareIoPathNetlistError):
    """An unknown extracode, pin, unit or operation; never a silent skip."""


def opcode(name):
    """Return the 6-bit octal opcode of ``*NN``/``NN``/integer ``name``."""
    if type(name) is int:
        value = name
    elif isinstance(name, str):
        text = name.strip().lower()
        if text.startswith("*"):
            text = text[1:]
        if not text:
            raise ValueError("Extracode name must not be empty")
        try:
            value = int(text, 8)
        except ValueError:
            raise ValueError(f"Not an octal extracode name: {name!r}") from None
    else:
        raise TypeError("Extracode name must be a string or an integer")
    if not 0 <= value < (1 << OP_BITS):
        raise ValueError(f"Extracode opcode does not fit {OP_BITS} bits: {name!r}")
    return value


def canonical_name(name):
    return f"*{opcode(name):02o}"


UNSUPPORTED_NAMES = tuple(sorted(
    (name for name in set(PATH.UNSUPPORTED) & set(PROFILE.UNSUPPORTED)
     if isinstance(name, str) and name.startswith("*")
     and int(name[1:], 8) < (1 << OP_BITS)),
    key=opcode,
))
ALL_NAMES = tuple(sorted((*SUPPORTED_NAMES, *UNSUPPORTED_NAMES), key=opcode))


def _name_port(name):
    return f"op_{canonical_name(name)[1:]}"


def _require_int(name, value, high):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value <= high:
        raise ValueError(f"{name} must be in 0..{high:#x}")
    return value


def _require_bit(name, value):
    if type(value) is bool:
        return int(value)
    if type(value) is not int or value not in (0, 1):
        raise ValueError(f"{name} must be a single bit")
    return value


def _and_tree(circuit, wires):
    level = list(wires)
    if not level:
        return circuit.one
    while len(level) > 1:
        level = [
            and2(circuit, level[index], level[index + 1])
            if index + 1 < len(level) else level[index]
            for index in range(0, len(level), 2)
        ]
    return level[0]


def _or_tree(circuit, wires):
    if not wires:
        return circuit.zero
    return not1(circuit, _and_tree(circuit, [not1(circuit, wire) for wire in wires]))


def _bit_equal(circuit, left, right):
    return not1(circuit, xor2(circuit, left, right))


def _const(circuit, value):
    return circuit.one if value else circuit.zero


def _constant_bus(circuit, value, width):
    return tuple(_const(circuit, (value >> index) & 1)
                 for index in range(width))


def _check_name(name):
    """Known names classify; unknown names are refused explicitly."""
    canonical = canonical_name(name)
    if canonical not in ALL_NAMES:
        raise UnsupportedNetlistRequest(
            f"unknown hardware I/O path extracode: {name!r}")
    return canonical


def e70_control(unit, *, zone=0, is_read=True, phys_io=False, sect_io=False,
                raw_sect=False, sector=0, paragraph=0, page=0):
    """Build a source-backed E70 control word for classification vectors."""
    _require_int("unit", unit, UVU.E70_UNIT_MASK)
    control = ((unit & UVU.E70_UNIT_MASK) << UVU.E70_UNIT_SHIFT)
    control |= (zone & 0xFFF)
    control |= ((page & 0x1F) << UVU.E70_MEM_PAGE_SHIFT)
    control |= ((sector & 3) << UVU.E70_SECTOR_SHIFT)
    control |= ((paragraph & 3) << UVU.E70_PARAGRAPH_SHIFT)
    if is_read:
        control |= 1 << UVU.E70_READ_BIT
    if phys_io:
        control |= 1 << UVU.E70_PHYS_IO_BIT
    if sect_io:
        control |= 1 << UVU.E70_SECT_IO_BIT
    if raw_sect:
        control |= 1 << UVU.E70_RAW_SECT_BIT
    return control


def expected_route(name, control):
    """Route implied by the canonical decoder and adapter unit policy."""
    canonical = canonical_name(name)
    if canonical == "*74":
        return "halt"
    if canonical != "*70":
        return "unsupported"
    transfer = UVU.decode_e70(control)
    if transfer.mapped_disk:
        return "unsupported"
    if DISK_BASE <= transfer.unit < DISK_LIMIT:
        if control & ADAPTER.E70_SEEK_BIT:
            return "unsupported"
        if (control & 0xFFF) >= ADAPTER.DISK_ZONE_LIMIT:
            return "unsupported"
        return "disk"
    if transfer.unit in DRUM_CONTROLLERS:
        return "drum"
    return "unsupported"


def build_circuit():
    """Build a fresh, acyclic NAND circuit; every gate reads earlier wires."""
    circuit = Circuit("besm6-hardware-io-path-netlist")
    op = circuit.input_bus("op", OP_BITS)
    eff = circuit.input_bus("eff", EFF_BITS)
    m14 = circuit.input_bus("m14", EFF_BITS)
    a = circuit.input_bus("a", CTRL_BITS)
    mem = circuit.input_bus("mem", CTRL_BITS)
    raw_addr = circuit.input_bus("raw_addr", DMA_BITS)
    raw_value = circuit.input_bus("raw_value", RAW_BITS)
    bound = circuit.input("bound")
    media_ok = circuit.input("media_ok")
    auto_run = circuit.input("auto_run")
    e74_exception = circuit.input("e74_exception")

    # ABI fixation: eff == 0 selects A, otherwise raw M[eff] is used verbatim.
    from_a = _and_tree(circuit, tuple(not1(circuit, wire) for wire in eff))
    from_mem = not1(circuit, from_a)
    control = tuple(
        mux2(circuit, from_mem, a[index], mem[index], select_bar=from_a)
        for index in range(CTRL_BITS)
    )
    circuit.output_bus("control", control)
    circuit.output("control_from_a", from_a)
    circuit.output("control_from_mem", from_mem)
    m14_match = _and_tree(circuit, tuple(
        _bit_equal(circuit, eff[index], m14[index]) for index in range(EFF_BITS)
    ))
    circuit.output("m14_match", m14_match)

    equality = {}
    for name in ALL_NAMES:
        value = opcode(name)
        literals = tuple(
            op[index] if (value >> index) & 1 else not1(circuit, op[index])
            for index in range(OP_BITS)
        )
        equality[name] = _and_tree(circuit, literals)
        circuit.output(_name_port(name), equality[name])
    e70, e74 = equality["*70"], equality["*74"]
    op_supported = or2(circuit, e70, e74)
    op_unsupported = not1(circuit, op_supported)
    circuit.output("op_supported", op_supported)
    circuit.output("op_unsupported", op_unsupported)

    # E70 field decode (UvuBlock shifts/masks).  Drum 17+ with physIo is the
    # C# MapDrumToDisk policy and is refused, never silently rerouted.
    unit = tuple(control[UVU.E70_UNIT_SHIFT + index]
                 for index in range(UNIT_BITS))
    b0, b1, b2, b3, b4, b5 = unit
    lt24 = and2(circuit, not1(circuit, b5),
                 or2(circuit, not1(circuit, b4), not1(circuit, b3)))
    lower4 = or2(circuit, or2(circuit, b3, b2), or2(circuit, b1, b0))
    lt17 = and2(circuit, not1(circuit, b5),
                 not1(circuit, and2(circuit, b4, lower4)))
    lt40 = or2(circuit, not1(circuit, b5),
                and2(circuit, not1(circuit, b4), not1(circuit, b3)))
    disk_unit = and2(circuit, not1(circuit, lt24), lt40)
    drum_unit = _and_tree(circuit, tuple(
        not1(circuit, bit) for bit in (b5, b4, b3, b2, b1)
    ))
    read = control[UVU.E70_READ_BIT]
    phys_io = control[UVU.E70_PHYS_IO_BIT]
    sect_io = control[UVU.E70_SECT_IO_BIT]
    raw_sect = control[UVU.E70_RAW_SECT_BIT]
    raw_valid = and2(circuit, raw_sect, sect_io)
    mapped_disk = and2(circuit, phys_io, not1(circuit, lt17))
    disk_ok = and2(circuit, disk_unit, not1(circuit, mapped_disk))
    drum_ok = and2(circuit, drum_unit, not1(circuit, mapped_disk))
    unit_ok = or2(circuit, disk_ok, drum_ok)
    unit_unsupported = not1(circuit, unit_ok)
    seek_reject = and2(circuit, disk_unit, control[40])
    zone_reject = and2(circuit, disk_unit,
                        or2(circuit, control[10], control[11]))
    disk_served = and2(circuit, disk_ok,
                        not1(circuit, or2(circuit, seek_reject, zone_reject)))
    e70_served = or2(circuit, disk_served, drum_ok)

    route_disk = and2(circuit, e70, disk_served)
    route_drum = and2(circuit, e70, drum_ok)
    route_halt = e74
    route_unsupported = or2(circuit, and2(circuit, e70, not1(circuit, e70_served)),
                             op_unsupported)
    accepted_route = or2(circuit, route_disk, route_drum)
    accepted = and2(circuit, and2(circuit, bound, media_ok), accepted_route)
    completed = and2(circuit, accepted, auto_run)
    pending = and2(circuit, accepted, not1(circuit, auto_run))
    ready_after = completed
    halted = route_halt
    rejected = op_unsupported
    halt_exception = and2(circuit, route_halt, e74_exception)

    # Raw DMA address: page << 10 plus paragraph << 8 in sector mode, always
    # expressed on a 15-bit bus.  Raw sector overrides tract/sector fields.
    tract = tuple(
        mux2(circuit, raw_valid, control[index], control[2 + index])
        for index in range(UVU.E70_TRACT_MASK.bit_length())
    )
    sector = tuple(
        and2(circuit, not1(circuit, disk_unit),
             mux2(circuit, raw_valid,
                  control[UVU.E70_SECTOR_SHIFT + index], control[index]))
        for index in range(SECTOR_BITS)
    )
    zone = []
    for index in range(ZONE_BITS):
        if index < len(tract):
            drum_zone = tract[index]
        else:
            drum_zone = circuit.zero
        zone.append(mux2(circuit, disk_unit, drum_zone, control[index]))
    dma_addr = [circuit.zero] * DMA_BITS
    for index in range(5):
        dma_addr[10 + index] = control[UVU.E70_MEM_PAGE_SHIFT + index]
    for index in range(2):
        dma_addr[8 + index] = mux2(circuit, sect_io, circuit.zero,
                                   control[UVU.E70_PARAGRAPH_SHIFT + index])
    dma_addr = tuple(dma_addr)
    dma_zero = _and_tree(circuit, tuple(not1(circuit, wire) for wire in dma_addr))

    # Service words + payload: 1032 for disk/paged drum, 258 for sector I/O.
    words_planned = []
    for index in range(WORD_BITS):
        page_word = _const(circuit, (1032 >> index) & 1)
        drum_word = mux2(circuit, sect_io, page_word,
                         _const(circuit, (258 >> index) & 1))
        routed = mux2(circuit, route_drum, page_word, drum_word)
        words_planned.append(and2(circuit, routed, accepted))
    words_moved = tuple(
        mux2(circuit, completed, circuit.zero, wire) for wire in words_planned
    )

    # One-hot ready bit selected by route; channel index is unit bit 5.
    disk_ready = tuple(
        mux2(circuit, b5,
             _const(circuit, (ADAPTER_CH3 if (ADAPTER_CH3 >> index) & 1 else 0)),
             _const(circuit, (ADAPTER_CH4 if (ADAPTER_CH4 >> index) & 1 else 0)))
        for index in range(CTRL_BITS)
    )
    drum_ready = tuple(
        mux2(circuit, b0,
             _const(circuit, (UVU.DRUM1_FREE if (UVU.DRUM1_FREE >> index) & 1 else 0)),
             _const(circuit, (UVU.DRUM2_FREE if (UVU.DRUM2_FREE >> index) & 1 else 0)))
        for index in range(CTRL_BITS)
    )
    ready_bit = tuple(
        and2(circuit, accepted,
             mux2(circuit, route_drum, disk_ready[index], drum_ready[index]))
        for index in range(CTRL_BITS)
    )

    write_callback = and2(circuit, completed, read)
    read_callback = and2(circuit, completed, not1(circuit, read))

    circuit.output_bus("unit", unit)
    circuit.output_bus("zone", tuple(zone))
    circuit.output_bus("sector", sector)
    circuit.output_bus("dma_addr", dma_addr)
    circuit.output_bus("words_planned", tuple(words_planned))
    circuit.output_bus("words_moved", words_moved)
    circuit.output_bus("ready_bit", ready_bit)
    circuit.output_bus("raw_addr_echo", raw_addr)
    circuit.output_bus("raw_value_echo", raw_value)
    for name, wire in (
            ("unit_lt_17", lt17), ("unit_lt_24", lt24),
            ("unit_lt_40", lt40), ("disk_unit", disk_unit),
            ("drum_unit", drum_unit), ("drum_controller", b0),
            ("mapped_disk", mapped_disk), ("disk_ok", disk_ok),
            ("drum_ok", drum_ok), ("unit_ok", unit_ok),
            ("unit_unsupported", unit_unsupported),
            ("read", read), ("phys_io", phys_io), ("sect_io", sect_io),
            ("raw_sect", raw_sect), ("raw_valid", raw_valid),
            ("seek_reject", seek_reject), ("zone_reject", zone_reject),
            ("route_disk", route_disk), ("route_drum", route_drum),
            ("route_halt", route_halt), ("route_unsupported", route_unsupported),
            ("dma_zero", dma_zero), ("accepted", accepted),
            ("completed", completed), ("pending", pending),
            ("ready_after", ready_after), ("halted", halted),
            ("rejected", rejected), ("halt_exception", halt_exception),
            ("memory_read_callback", read_callback),
            ("memory_write_callback", write_callback)):
        circuit.output(name, wire)
    return circuit


SCALAR_OUTPUTS = (
    "control_from_a", "control_from_mem", "m14_match", "op_supported",
    "op_unsupported", "unit_lt_17", "unit_lt_24", "unit_lt_40",
    "disk_unit", "drum_unit", "drum_controller", "mapped_disk", "disk_ok",
    "drum_ok", "unit_ok", "unit_unsupported", "read", "phys_io", "sect_io",
    "raw_sect", "raw_valid", "seek_reject", "zone_reject", "route_disk",
    "route_drum", "route_halt", "route_unsupported", "dma_zero", "accepted",
    "completed", "pending", "ready_after", "halted", "rejected",
    "halt_exception", "memory_read_callback", "memory_write_callback",
)

CALL_FIELDS = (
    "route", "refusal", "accepted", "unit", "engine_unit", "channel",
    "controller", "is_read", "zone", "sector", "memory_address",
    "words_planned", "words", "transferred_words", "ready_bit", "completed",
    "ready_after", "pending", "halted", "rejected", "control",
    "control_source", "m14_match", "memory_read_callback",
    "memory_write_callback", "raw_addr", "raw_value",
)


def make_inputs(name="*70", eff=0, a=0, memory_word=0, m14=None,
                 raw_addr=0, raw_value=0, bound=True, media_ok=True,
                 auto_run=True, e74_exception=False, levels=None):
    """Complete validated input map; ``levels`` may inject X/Z explicitly."""
    canonical = _check_name(name)
    eff = _require_int("eff", eff, MASK15)
    if m14 is None:
        m14 = eff
    inputs = {}
    inputs.update(bus_inputs("op", OP_BITS, opcode(canonical)))
    inputs.update(bus_inputs("eff", EFF_BITS, eff))
    inputs.update(bus_inputs("m14", EFF_BITS, _require_int("m14", m14, MASK15)))
    inputs.update(bus_inputs("a", CTRL_BITS, _require_int("a", a, MASK48)))
    inputs.update(bus_inputs("mem", CTRL_BITS,
                             _require_int("memory_word", memory_word, MASK48)))
    inputs.update(bus_inputs("raw_addr", DMA_BITS,
                             _require_int("raw_addr", raw_addr, MASK15)))
    inputs.update(bus_inputs("raw_value", RAW_BITS,
                             _require_int("raw_value", raw_value, MASK50)))
    for key in ("bound", "media_ok", "auto_run", "e74_exception"):
        inputs[key] = _require_bit(key, locals()[key])
    if levels is not None:
        if not isinstance(levels, dict):
            raise TypeError("levels must be a dict")
        unknown = sorted(set(levels) - set(inputs))
        if unknown:
            raise UnsupportedNetlistRequest(f"unknown input pins: {unknown}")
        for key, level in levels.items():
            inputs[key] = logic(level)
    return inputs


def _bit(outputs, key):
    level = outputs[key]
    if level not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"Output {key} is not deterministic: {level!r}")
    return 1 if level is Logic.ONE else 0


def read_decision(outputs):
    """Convert deterministic outputs to integers; X/Z raises, never becomes 0."""
    decision = {key: _bit(outputs, key) for key in SCALAR_OUTPUTS}
    decision["control"] = bus_value(outputs, "control", CTRL_BITS)
    decision["unit"] = bus_value(outputs, "unit", UNIT_BITS)
    decision["zone"] = bus_value(outputs, "zone", ZONE_BITS)
    decision["sector"] = bus_value(outputs, "sector", SECTOR_BITS)
    decision["dma_addr"] = bus_value(outputs, "dma_addr", DMA_BITS)
    decision["words_planned"] = bus_value(outputs, "words_planned", WORD_BITS)
    decision["words"] = bus_value(outputs, "words_moved", WORD_BITS)
    decision["ready_bit"] = bus_value(outputs, "ready_bit", CTRL_BITS)
    decision["raw_addr"] = bus_value(outputs, "raw_addr_echo", DMA_BITS)
    decision["raw_value"] = bus_value(outputs, "raw_value_echo", RAW_BITS)
    decision["transferred_words"] = decision["words"]
    decision["is_read"] = decision["read"]
    decision["memory_address"] = decision["dma_addr"]
    decision["control_source"] = "A" if decision["control_from_a"] else "memory"
    unit_value = decision["unit"]
    if DISK_BASE <= unit_value < DISK_LIMIT:
        decision["engine_unit"] = unit_value - DISK_BASE
        decision["channel"] = (unit_value - DISK_BASE) // 8
    else:
        decision["engine_unit"] = 0
        decision["channel"] = 0
    decision["controller"] = unit_value if unit_value in DRUM_CONTROLLERS else 0
    decision["route"] = next((kind for kind, key in (
        ("halt", "route_halt"), ("disk", "route_disk"),
        ("drum", "route_drum"), ("unsupported", "route_unsupported"),
    ) if decision[key]), "none")
    decision["timing_status"] = TIMING_STATUS
    return decision


def probe(circuit=None, **kwargs):
    """Evaluate one decision; ``circuit`` may be a caller-built fresh graph."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    inputs = make_inputs(**kwargs)
    if set(inputs) != set(circuit.inputs):
        raise AssertionError("probe input set diverged from the circuit")
    return read_decision(circuit.evaluate(inputs))


class _ProbeMemory:
    """Minimal raw-memory contract; records every call without host state."""

    def __init__(self, words=None):
        self.words = dict(words or {})
        self.reads = []
        self.writes = []

    def read_math(self, address, *args):
        self.reads.append(address)
        return self.words.get(address, 0)

    def write_math(self, address, value, *args):
        self.writes.append((address, value))
        self.words[address] = value


class _ProbeAddress:
    def __init__(self, value):
        self.value = value

    def get_m(self, index):
        return self.value


class _ProbeMachine:
    """Only the ABI fields the canonical path uses; no instruction executor."""

    def __init__(self, a=0, m14=0, words=None):
        self.a = type("ProbeA", (), {"value": a})()
        self.address = _ProbeAddress(m14)
        self.memory = _ProbeMemory(words)
        self.halted = False
        self.read_calls = []

    def read(self, address):
        self.read_calls.append(address)
        raise AssertionError("operand-zero read must not resolve a control word")


@lru_cache(maxsize=1)
def _disk_media():
    return (0,) * (2 * ZONE_WORDS)


@lru_cache(maxsize=1)
def _large_media():
    return (0,) * (256 * ZONE_WORDS)


def resources(circuit=None):
    """Exact KR1554LA3 package allocation from a real ``Circuit``."""
    circuit = build_circuit() if circuit is None else circuit
    raw = circuit.resources()
    return {
        "nand_gates": raw["nand_gates"],
        "packages": raw["quad_nand_packages"],
        "quad_nand_packages": raw["quad_nand_packages"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "depth": raw["max_logic_depth"],
        "max_logic_depth": raw["max_logic_depth"],
        "unused_nand_sections": raw["unused_nand_sections"],
        "max_internal_input_loads": raw["max_internal_input_loads"],
        "scope": raw["scope"],
    }


class HardwareIoPathNetlist:
    """Observe-only cross-check of the explicit hardware path NAND graph."""

    def __init__(self, circuit=None):
        self.circuit = build_circuit() if circuit is None else circuit
        self._contract = self._contract_view()
        self.reset()

    def reset(self):
        """Clear observations only; the graph and canonical state stay put."""
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._outcomes = {key: 0 for key in (
            "disk", "drum", "halt", "unsupported", "refusal")}
        self._callbacks = []
        return self

    @staticmethod
    def _contract_view():
        contract = {
            "schema": SCHEMA,
            "path_supported": sorted(PATH.SUPPORTED),
            "profile_supported": sorted(key for key in PROFILE.SUPPORTED
                                        if key.startswith("*")),
            "unsupported_names": list(UNSUPPORTED_NAMES),
            "disk_units": [DISK_BASE, DISK_LIMIT - 1],
            "drum_units": list(DRUM_CONTROLLERS),
            "mapped_disk_threshold": MAPPED_DRUM_UNIT,
            "timing_status": TIMING_STATUS,
            "path_timing_status": PATH.TIMING_STATUS,
            "profile_timing_status": PROFILE.TIMING_STATUS,
            "host_services": HOST_SERVICES,
            "profile_routes": sorted(PROFILE.ROUTES),
        }
        for name in SUPPORTED_NAMES:
            if name not in PATH.SUPPORTED or name not in PROFILE.SUPPORTED:
                raise AssertionError(f"{name} is not canonical supported")
        for name in UNSUPPORTED_NAMES:
            if name not in PATH.UNSUPPORTED or name not in PROFILE.UNSUPPORTED:
                raise AssertionError(f"{name} is not canonical unsupported")
        if (UVU.DRUM_UNITS != DISK_BASE or DISK_LIMIT != ADAPTER.DISK_UNIT_LIMIT
                or UVU.MAPPED_DRUM_UNIT != MAPPED_DRUM_UNIT):
            raise AssertionError("Canonical unit boundaries diverged")
        if PATH.TIMING_STATUS != TIMING_STATUS or PROFILE.TIMING_STATUS != TIMING_STATUS:
            raise AssertionError("A canonical timing status is no longer unknown")
        if not PROFILE.UNSUPPORTED.get("disk_units_40_55") or not PROFILE.UNSUPPORTED.get(
                "drum_units_2_23"):
            raise AssertionError("Profile unit limits are missing")
        path_report = PATH.HardwareIoPath().report()
        if "none" not in PROFILE.HOST_SERVICES or "none" not in path_report["host_services"]:
            raise AssertionError("A host service entered the canonical path")
        return contract

    def resources(self):
        return resources(self.circuit)

    def probe(self, **kwargs):
        return probe(circuit=self.circuit, **kwargs)

    def _record(self, case, kind, expected, observed, fields):
        compared = {}
        matched = True
        self._outcomes[observed["route"]] = self._outcomes.get(
            observed["route"], 0) + 1
        if observed["refusal"] != "none":
            self._outcomes["refusal"] += 1
        for key in fields:
            want, got = expected.get(key), observed.get(key)
            if want is None:
                continue
            self._compared += 1
            compared[key] = {"expected": want, "observed": got}
            if want != got:
                matched = False
                self._mismatches.append({
                    "case": case, "kind": kind, "field": key,
                    "expected": want, "observed": got,
                })
        record = {
            "case": case, "kind": kind, "route": observed["route"],
            "refusal": observed["refusal"], "fields": compared,
            "matched": matched,
        }
        self._cases.append(record)
        return record

    @staticmethod
    def _new_path(*, eff=0, a=0, memory_word=0, m14=None, media="auto",
                  read_only=None, auto_run=True, e74_exception=False,
                  name="*70"):
        """Private canonical instances; never accepts a caller-owned object."""
        eff = _require_int("eff", eff, MASK15)
        a = _require_int("a", a, MASK48)
        memory_word = _require_int("memory_word", memory_word, MASK48)
        control = a if eff == 0 else memory_word
        route = expected_route(name, control)
        if m14 is None:
            m14 = eff
        words = {0: 0o777777}
        if eff:
            words[eff] = memory_word
        machine = _ProbeMachine(a=a, m14=m14, words=words)
        path = PATH.HardwareIoPath(
            machine, auto_run=auto_run, e74_exception=e74_exception)
        if media == "auto":
            media = route if route in ("disk", "drum") else None
        if media == "disk":
            transfer = UVU.decode_e70(control)
            unit = transfer.unit - DISK_BASE
            if unit in range(16):
                path.attach_disk(unit, _disk_media(),
                                 read_only=bool(read_only))
        elif media == "drum":
            transfer = UVU.decode_e70(control)
            if transfer.unit in DRUM_CONTROLLERS:
                path.attach_drum(transfer.unit, _large_media(),
                                 read_only=bool(read_only))
        elif media is not None:
            raise UnsupportedNetlistRequest(f"unknown media target: {media!r}")

        calls = []
        engine = path.adapter.engine
        original_read = engine.read_memory
        original_write = engine.write_memory

        def read_hook(address, *args):
            value = original_read(address, *args)
            calls.append(("read", address, value & MASK50))
            return value

        def write_hook(address, value, *args):
            result = original_write(address, value, *args)
            calls.append(("write", address, value & MASK50))
            return result

        engine.read_memory = read_hook
        engine.write_memory = write_hook
        return path, machine, calls

    def compare_call(self, name, eff=0, a=0, memory_word=0, m14=None,
                     media="auto", read_only=None, auto_run=True,
                     e74_exception=False, case=None, levels=None):
        """Run one private canonical call and compare its observable decision."""
        canonical = _check_name(name)
        eff = _require_int("eff", eff, MASK15)
        a = _require_int("a", a, MASK48)
        memory_word = _require_int("memory_word", memory_word, MASK48)
        if m14 is None:
            m14 = eff
        else:
            _require_int("m14", m14, MASK15)
        if levels:
            raise UnsupportedNetlistRequest(
                "X/Z levels cannot be compared with the two-state path oracle")
        control = a if eff == 0 else memory_word
        canonical_id = canonical_name(canonical)
        route = expected_route(canonical_id, control)
        transfer = UVU.decode_e70(control) if canonical_id == "*70" else None
        is_read = int(bool(transfer.is_read)) if transfer else 0
        if read_only is None:
            read_only = not is_read
        else:
            _require_bit("read_only", read_only)
        media_ok = int(media is not None
                       and not (read_only and not is_read))

        path, machine, calls = self._new_path(
            eff=eff, a=a, memory_word=memory_word, m14=m14, media=media,
            read_only=read_only, auto_run=auto_run,
            e74_exception=e74_exception, name=canonical_id)
        error = "none"
        try:
            path(canonical_id, eff, machine)
        except Exception as exc:  # only the three declared path refusals
            if isinstance(exc, (PATH.UnsupportedExtracode, UvuAdapterError,
                                PATH.HardwareHalt)):
                error = type(exc).__name__
            else:
                raise

        for kind, address, value in calls:
            self._callbacks.append({
                "case": case or canonical_id, "kind": kind,
                "address": address, "value": value,
            })
        first = calls[0] if calls else ("", 0, 0)
        raw_addr = _require_int("callback address", first[1], MASK15)
        raw_value = _require_int("callback value", first[2], MASK50)

        decision = self.probe(
            name=canonical_id, eff=eff, a=a, memory_word=memory_word,
            m14=m14, raw_addr=raw_addr, raw_value=raw_value,
            bound=1, media_ok=media_ok, auto_run=auto_run,
            e74_exception=e74_exception)
        if canonical_id == "*70" and not decision["accepted"]:
            refusal = "UvuAdapterError"
        elif decision["halt_exception"]:
            refusal = "HardwareHalt"
        elif decision["op_unsupported"]:
            refusal = "UnsupportedExtracode"
        else:
            refusal = "none"
        observed = dict(decision, refusal=refusal)
        report = path.report()
        record = report["transfers"][0] if report["transfers"] else None
        fixation = report["control_words"][0] if report["control_words"] else None

        expected = {
            "route": route,
            "refusal": error,
            "accepted": int(record is not None),
            "pending": int(bool(report["pending"])),
            "halted": int(bool(report["halted"])),
            "rejected": int(bool(report["rejected_calls"])),
            "words": 0 if record is None else record["words"],
            "transferred_words": report["transferred_words"],
            "raw_addr": raw_addr,
            "raw_value": raw_value,
        }
        if canonical_id == "*70":
            expected.update({
                "unit": transfer.unit,
                "engine_unit": ((transfer.unit - DISK_BASE)
                                if DISK_BASE <= transfer.unit < DISK_LIMIT
                                else 0),
                "channel": (((transfer.unit - DISK_BASE) // 8)
                            if DISK_BASE <= transfer.unit < DISK_LIMIT
                            else 0),
                "controller": (transfer.unit
                               if transfer.unit in DRUM_CONTROLLERS else 0),
                "is_read": int(transfer.is_read),
                "zone": ((control & 0xFFF)
                         if DISK_BASE <= transfer.unit < DISK_LIMIT
                         else transfer.tract),
                "sector": (transfer.sector
                           if transfer.unit < DISK_BASE else 0),
                "memory_address": transfer.mem_address,
                "words_planned": (0 if record is None else record["words_planned"]),
                "ready_bit": (0 if record is None else record["ready_bit"]),
                "completed": 0 if record is None else int(record["completed"]),
                "ready_after": (0 if record is None or record["ready_after"] is None
                                else int(record["ready_after"])),
                "memory_read_callback": int(any(item[0] == "read" for item in calls)),
                "memory_write_callback": int(any(item[0] == "write" for item in calls)),
            })
            if fixation is not None:
                expected["control"] = fixation["value"]
                expected["control_source"] = (
                    "A" if fixation["source"].startswith("A") else "memory")
                expected["m14_match"] = (
                    None if fixation["m14_matches_abi"] is None
                    else int(fixation["m14_matches_abi"]))
        else:
            for key in ("unit", "engine_unit", "channel", "controller",
                        "is_read", "zone", "sector", "memory_address",
                        "words_planned", "ready_bit", "completed",
                        "ready_after", "memory_read_callback",
                        "memory_write_callback", "control", "control_source",
                        "m14_match"):
                expected[key] = None

        case = case or f"{canonical_id}:{eff:#o}"
        result = self._record(case, "path-call", expected, observed, CALL_FIELDS)
        result.update({
            "name": canonical_id, "eff": eff, "control": control,
            "expected": copy.deepcopy(expected),
            "m14_divergence": int(m14 != eff),
            "callbacks": list(calls),
            "matched": result["matched"] and m14 == eff,
        })
        if m14 != eff:
            self._mismatches.append({
                "case": case, "kind": "m14_abi", "field": "m14",
                "expected": eff, "observed": m14,
            })
        return result

    def compare_unknown(self, name):
        """An uncatalogued call is refused by both graph and canonical path."""
        try:
            canonical = canonical_name(name)
        except (TypeError, ValueError):
            netlist_refusal = "ValueError"
        else:
            if canonical in ALL_NAMES:
                raise UnsupportedNetlistRequest(
                    f"{name!r} is a known extracode; use compare_call")
            netlist_refusal = "UnsupportedNetlistRequest"
        machine = _ProbeMachine()
        path = PATH.HardwareIoPath(machine)
        try:
            path(name, 0, machine)
        except Exception as exc:
            canonical_refusal = type(exc).__name__
        else:
            canonical_refusal = "none"
        self._compared += 1
        self._outcomes["refusal"] += 1
        matched = (netlist_refusal in ("ValueError", "UnsupportedNetlistRequest")
                   and canonical_refusal == "UnsupportedExtracode")
        if not matched:
            self._mismatches.append({
                "case": f"unknown:{name}", "kind": "explicit-refusal",
                "field": "refusal", "expected": "ValueError/UnsupportedExtracode",
                "observed": f"{netlist_refusal}/{canonical_refusal}",
            })
        record = {
            "case": f"unknown:{name}", "kind": "explicit-refusal",
            "name": name, "netlist_refusal": netlist_refusal,
            "canonical_refusal": canonical_refusal, "matched": matched,
        }
        self._cases.append(record)
        return record

    def compare_reset(self, case="reset"):
        """Fresh unbound canonical instance and observation-only reset."""
        path = PATH.HardwareIoPath()
        ready = path.ready()
        status = path.status()
        decision = self.probe(
            name="*70", a=e70_control(DISK_BASE), bound=0, media_ok=0)
        expected = {
            "accepted": 0, "words": 0, "pending": status["pending"],
            "ready_bit": 0, "completed": 0, "halted": int(status["halted"]),
            "rejected": 0, "ready": int(not any(ready[key] for key in (
                "channel3_free", "channel4_free", "drum1_free", "drum2_free"))),
            "bound": int(status["bound"]),  # unbound path reports False
        }
        observed = {
            "accepted": decision["accepted"], "words": decision["words"],
            "pending": decision["pending"], "ready_bit": decision["ready_bit"],
            "completed": decision["completed"], "halted": decision["halted"],
            "rejected": decision["rejected"], "ready": int(not any((
                decision["ready_bit"] & UVU.CHANNEL3_FREE,
                decision["ready_bit"] & UVU.CHANNEL4_FREE,
                decision["ready_bit"] & UVU.DRUM1_FREE,
                decision["ready_bit"] & UVU.DRUM2_FREE))),
            "bound": 0, "route": "none", "refusal": "none",
        }
        halt_machine = _ProbeMachine()
        halt_path = PATH.HardwareIoPath(halt_machine)
        halt_path("*74", 0, halt_machine)
        fresh = PATH.HardwareIoPath(_ProbeMachine())
        expected["fresh_halts"] = 0
        observed["fresh_halts"] = len(fresh.report()["halts"])
        expected["halt_recorded"] = 1
        observed["halt_recorded"] = len(halt_path.report()["halts"])
        return self._record(case, "reset", expected, observed, tuple(expected))

    def compare_profile_contract(self, case="profile"):
        """Private opt-in profile: raw callbacks, shared engine, no S7 change."""
        unattached = PROFILE.HardwareIoProfile()
        machine = _ProbeMachine()
        before = machine.memory.reads[:], machine.memory.writes[:]
        profile = PROFILE.HardwareIoProfile(machine)
        info = profile.report()
        callbacks = info["callbacks"]
        expected = {
            "attached": 1,
            "read_raw": "machine.memory.read_math",
            "write_raw": "machine.memory.write_math",
            "read_callable": 1,
            "write_callable": 1,
            "shared_adapter": 1,
            "extracode_is_path": 1,
            "unattached_untouched": 1,
            "profile_timing": "unknown",
            "host_services": "none",
            "caller_memory_untouched": 1,
        }
        observed = {
            "attached": int(bool(info["attached"])),
            "read_raw": callbacks["read_raw"],
            "write_raw": callbacks["write_raw"],
            "read_callable": int(bool(callbacks["read_callable"])),
            "write_callable": int(bool(callbacks["write_callable"])),
            "shared_adapter": int(bool(callbacks["shared_adapter"])),
            "extracode_is_path": int(machine.extracode is profile.path),
            "unattached_untouched": int(
                unattached.machine is None and not unattached.attached
                and unattached.path is None),
            "profile_timing": info["timing_status"],
            "host_services": "none" if "none" in info["host_services"] else "host",
            "caller_memory_untouched": int(
                (machine.memory.reads, machine.memory.writes) == before),
            "route": "none", "refusal": "none",
        }
        return self._record(case, "profile", expected, observed, tuple(expected))

    def compare_directed(self):
        """Source-backed directed calls: routes, units, ABI, refusals, halt."""
        disk_read = e70_control(24, zone=1, is_read=True, page=1)
        disk_write = e70_control(24, zone=0, is_read=False, page=2)
        drum_read = e70_control(0, zone=5, is_read=True, page=1)
        drum_write = e70_control(1, zone=3, is_read=False, page=2)
        drum_sector = e70_control(0, zone=4, is_read=True, page=1,
                                  sect_io=True, sector=1)
        cases = [
            dict(case="disk-read", name="*70", a=disk_read),
            dict(case="disk-write", name="*70", a=disk_write),
            dict(case="disk-page-zero", name="*70",
                 a=e70_control(24, zone=1, is_read=True, page=0)),
            dict(case="control-from-memory", name="*70", eff=0o500,
                 memory_word=disk_read, a=0o777777, m14=0o500),
            dict(case="drum-read", name="*70", a=drum_read),
            dict(case="drum-write", name="*70", a=drum_write),
            dict(case="drum-sector", name="*70", a=drum_sector),
            dict(case="drum-raw-sector", name="*70",
                 a=e70_control(0, zone=1, is_read=True, sect_io=True,
                               raw_sect=True, sector=3)),
            dict(case="pending", name="*70", a=drum_read, auto_run=False),
            dict(case="halt", name="*74", eff=0o123),
            dict(case="halt-exception", name="*74", eff=0o123,
                 e74_exception=True),
            dict(case="unsupported-e64", name="*64", a=0o123456),
            dict(case="unsupported-math", name="*50", a=0o123456),
            dict(case="unsupported-terminal", name="*61", a=0o123456),
            dict(case="missing-media", name="*70",
                 a=e70_control(24, is_read=True), media=None),
            dict(case="read-only-write", name="*70",
                 a=e70_control(24, is_read=False), read_only=True),
            dict(case="unit-2", name="*70", a=e70_control(2)),
            dict(case="unit-23", name="*70", a=e70_control(23)),
            dict(case="unit-40", name="*70", a=e70_control(40)),
            dict(case="unit-63", name="*70", a=e70_control(63)),
            dict(case="mapped-disk", name="*70",
                 a=e70_control(24, phys_io=True)),
            dict(case="disk-seek", name="*70",
                 a=e70_control(24) | (1 << 40)),
            dict(case="disk-zone-too-large", name="*70",
                 a=e70_control(24, zone=0x400)),
        ]
        return [self.compare_call(**case) for case in cases]

    def compare_boundaries(self):
        """Unit, page, eff and segment boundaries of the hardware path."""
        cases = []
        for unit in (0, 1, 2, 3, 16, 17, 23, 24, 25, 31, 32, 39, 40, 55,
                     56, UVU.E70_UNIT_MASK):
            cases.append(dict(
                case=f"unit-{unit}", name="*70",
                a=e70_control(unit, zone=1, is_read=True, page=1)))
        for name in (*ALL_NAMES, "*77"):
            if name == "*77":
                continue
            cases.append(dict(case=f"name-{name}", name=name,
                              a=e70_control(24) if name == "*70" else 0))
        cases.extend((
            dict(case="eff-zero", name="*70", eff=0,
                 a=e70_control(24, zone=1), memory_word=0o777777, m14=0),
            dict(case="eff-max", name="*70", eff=MASK15,
                 memory_word=e70_control(24, zone=1), a=0o777777, m14=MASK15),
            dict(case="sector-boundary", name="*70",
                 a=e70_control(1, zone=0, sect_io=True, sector=3,
                               paragraph=3, page=1)),
            dict(case="sector-page-zero", name="*70",
                 a=e70_control(0, zone=0, sect_io=True, sector=0,
                               paragraph=0, page=0)),
        ))
        return [self.compare_call(**case) for case in cases]

    def compare_pseudorandom(self, samples=32, seed=0x70E70):
        """Deterministic pseudorandom calls on fresh private instances."""
        rng = random.Random(seed)
        units = (0, 1, 2, 17, 23, 24, 31, 39, 40, 55, 63)
        records = []
        for index in range(samples):
            unit = rng.choice(units)
            control = e70_control(
                unit,
                zone=rng.randrange(0, 2) if unit >= DISK_BASE
                else rng.randrange(0, 32),
                is_read=bool(rng.getrandbits(1)),
                sect_io=unit in DRUM_CONTROLLERS and bool(rng.getrandbits(1)),
                page=rng.randrange(0, 2),
            )
            eff = rng.choice((0, 0o500, 0o1000))
            records.append(self.compare_call(
                case=f"random-{index}",
                name=rng.choice(ALL_NAMES),
                eff=eff,
                a=control if eff == 0 else rng.getrandbits(CTRL_BITS),
                memory_word=control if eff else rng.getrandbits(CTRL_BITS),
                auto_run=bool(rng.getrandbits(1)),
            ))
        for name in ("*77", "*00", "*777", "EXTRA"):
            records.append(self.compare_unknown(name))
        return records

    def verify(self):
        """Run the directed, boundary, pseudorandom and contract sweeps."""
        self.compare_directed()
        self.compare_boundaries()
        self.compare_pseudorandom()
        self.compare_reset()
        self.compare_profile_contract()
        return {
            "checked": self._compared,
            "mismatches": copy.deepcopy(self._mismatches),
            "resources": self.resources(),
        }

    def report(self):
        """JSON-friendly observe report with exact circuit resources."""
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": copy.deepcopy(self._mismatches),
            "cases": len(self._cases),
            "outcomes": dict(self._outcomes),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "state_owner": "canonical HardwareIoPath / UvuAdapter / UvuTransferEngine",
            "guest_handler": "not executed",
            "host_services": HOST_SERVICES,
            "scope": ("observe/reference NAND classifier of the hardware "
                      "extracode path; no executor substitution"),
            "supported": {
                "*70": PATH.SUPPORTED["*70"],
                "*74": PATH.SUPPORTED["*74"],
            },
            "unsupported": dict(PROFILE.UNSUPPORTED),
            "unit_boundaries": {
                "disk": [DISK_BASE, DISK_LIMIT - 1],
                "drum": list(DRUM_CONTROLLERS),
                "mapped_disk_threshold": MAPPED_DRUM_UNIT,
            },
            "callback_contract": {
                "address_bits": DMA_BITS,
                "value_bits": RAW_BITS,
                "observed_calls": len(self._callbacks),
                "addresses_in_range": all(
                    0 <= item["address"] <= MASK15 for item in self._callbacks),
                "values_in_range": all(
                    0 <= item["value"] <= MASK50 for item in self._callbacks),
                "address_zero_seen": any(
                    item["address"] == 0 for item in self._callbacks),
            },
            "cross_check": copy.deepcopy(self._contract),
            "sources": [
                "chips/hardware_io_path.py",
                "chips/hardware_io_profile.py",
                "chips/uvu_adapter.py / chips/uvu_transfer.py",
                "chips/uvu_block.py",
                "chips/netlist.py",
            ],
        }

    def export(self, path):
        """Deterministic, create-only JSON export; never overwrites."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "schema": SCHEMA,
            "report": self.report(),
            "netlist": self.circuit.export(),
        }
        text = json.dumps(document, ensure_ascii=False, indent=2,
                          sort_keys=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
        return path


def report():
    return HardwareIoPathNetlist().report()


def verify():
    return HardwareIoPathNetlist().verify()


def main():
    print(json.dumps(verify(), indent=2, sort_keys=True))


__all__ = [
    "ALL_NAMES", "ASSUMPTIONS", "BLOCK", "CALL_FIELDS", "DISK_BASE",
    "DISK_LIMIT", "DRUM_CONTROLLERS", "HOST_SERVICES", "MASK15", "MASK48",
    "MASK50", "PART", "SCHEMA", "SCALAR_OUTPUTS", "SECTIONS_PER_PACKAGE",
    "SUPPORTED_NAMES", "TIMING_STATUS", "UNMODELLED", "UNSUPPORTED_NAMES",
    "HardwareIoPathNetlist", "HardwareIoPathNetlistError",
    "UnsupportedNetlistRequest", "build_circuit", "canonical_name",
    "e70_control", "expected_route", "make_inputs", "opcode", "probe",
    "read_decision", "report", "resources", "verify",
]


if __name__ == "__main__":
    main()
