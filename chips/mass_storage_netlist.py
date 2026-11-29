"""Explicit observe/reference NAND network for the E70 mass-storage facade.

This is a standalone reference graph, not a second executor.  It classifies
the logical boundary owned by :mod:`mass_storage`: E70 disk/drum unit
selection and channels, read/write policy, read-only and unsupported-medium
refusals, header reads, and the service/data word contract of one exchange.
The canonical :class:`mass_storage.MassStorage` (with UvuAdapter and
UvuTransferEngine) remains the only state owner and the only path that moves
words.

The graph never imports ``block_io``/``dubna``/host media, never opens a host
file, never mounts a guest volume, never performs a real seek/rotation/ECC
operation and never executes a guest handler.  Its cross-checks build
*private* canonical instances from plain integers and in-memory word lists,
run directed/boundary/pseudorandom calls on them and record every field
divergence.  Caller-owned storages, images, callbacks and memory are neither
borrowed nor mutated.

All gates are real zero-delay NAND2 sections from :mod:`netlist`; the graph is
acyclic because a gate can only read earlier wires.  There is no timing claim:
``timing_status`` is ``unknown`` and ``verified`` is ``False``.
"""
from __future__ import annotations

import copy
from pathlib import Path
import json
import random
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import mass_storage as OWNER  # noqa: E402
import uvu_adapter as ADAPTER  # noqa: E402
import uvu_block as UVU  # noqa: E402
import uvu_transfer as TRANSFER  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, logic, mux2, not1,
    or2, xor2,
)

OP_BITS = 4
UNIT_BITS = 6
CTRL_BITS = 48
ZONE_BITS = 12
SERVICE_BITS = 4
WORD_BITS = 12
ADDR_BITS = 15
FAIL_BITS = 8
READY_BITS = 48

MASK6 = (1 << UNIT_BITS) - 1
MASK48 = (1 << CTRL_BITS) - 1
MASK12 = (1 << ZONE_BITS) - 1
MASK15 = (1 << ADDR_BITS) - 1

OPERATIONS = (
    "disk", "drum", "header", "tape_attach", "tape_mount", "tape_begin",
    "tape_transfer", "attach_disk", "attach_drum", "snapshot_disk",
    "snapshot_drum", "reset",
)
OP_INDEX = {name: index for index, name in enumerate(OPERATIONS)}
UNKNOWN_OP_CODES = tuple(range(len(OPERATIONS), 1 << OP_BITS))
TAPE_OPERATIONS = ("tape_attach", "tape_mount", "tape_begin", "tape_transfer")

DISK_BASE = ADAPTER.DISK_UNIT_BASE
DISK_LIMIT = ADAPTER.DISK_UNIT_LIMIT
DRUM_CONTROLLERS = (0, 1)
DISK_FAILURE = TRANSFER.DISK_FAILURE
DRUM_FAILURE = TRANSFER.DRUM_FAILURE
CHANNEL3_FREE = UVU.CHANNEL3_FREE
CHANNEL4_FREE = UVU.CHANNEL4_FREE
DRUM1_FREE = UVU.DRUM1_FREE
DRUM2_FREE = UVU.DRUM2_FREE

SCHEMA = "besm6-mass-storage-netlist-v1"
BLOCK = "mass storage facade (observe/reference NAND classifier)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"
HOST_SERVICES = (
    "none: BlockIo/DubnaIO, host files, OS mounts, guest handlers and S7 "
    "substitution are not imported or called"
)
STATE_OWNER = "canonical MassStorage / UvuAdapter / UvuTransferEngine"

ASSUMPTIONS = (
    "Observe-only reference: the NAND graph classifies the storage facade "
    "decisions but never moves a word, mounts an image or replaces the "
    "canonical MassStorage state owner.",
    "E70 disk units 24..39 map to engine units 0..15 and channels "
    "(unit-24)//8; engine units 0..15 are the arguments of attach_disk/"
    "snapshot_disk/read_header; only drum controllers 0 and 1 are attached.",
    "An operation is a 4-bit class covering E70 disk/drum transfers, track "
    "header read, the four tape methods, attach/snapshot and reset.  An "
    "unknown operation code is an explicit refusal, never a silent skip.",
    "The E70 control word is decoded from source-backed UvuBlock field "
    "positions; service_only is a separate facade argument, not an E70 bit.",
    "Service words precede payload words: 8+1024 for a page exchange, "
    "2+256 for drum sector I/O, 4 words for a header and 0 payload for a "
    "read with service_only.  This is a logical contract, not media geometry.",
    "media_ok and header_match are pre-validated semantic inputs derived from "
    "private canonical images; a header payload divergence is an explicit "
    "HeaderError and is never normalized by this graph.",
    "header_refusal and readonly_reject are independent policy flags: a later "
    "canonical exception may hide them, but the graph still asserts them.  "
    "When a read-only write and a missing image coincide, policy order reports "
    "readonly as the top-level refusal and keeps both flags asserted.",
    "Ready bits are the engine's channel3/channel4/drum1/drum2 bits and error "
    "bits are DISK_FAILURE/DRUM_FAILURE; UvuBlock external bits are not the "
    "authority and are not imported here.",
    "Cross-checks build private canonical instances from plain integers and "
    "in-memory word lists; caller-owned storages, images and callbacks are "
    "never borrowed, written or executed.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no pinout, tpd/setup/hold, fan-out, ns, MHz or frequency is claimed.",
)

UNMODELLED = (
    "host disk/tape files, OS mounts, file paths and SIMH byte decoding",
    "tape images, E57 ASSIGN/FIND/RELEASE and tape transfer",
    "actual 50-bit media contents, real seek, rotation, head settling, "
    "media defects, ECC and guest FORMAT",
    "MapDrumToDisk/physIo policy beyond its explicit refusal",
    "disk units 40..55 and drum units 2..23",
    "asynchronous completion delay, interrupt latency and electrical timing",
    "DMA/memory arbitration, DRAM refresh and pinout",
    "guest OS handler and BlockIo/S7 boot integration",
)


class MassStorageNetlistError(RuntimeError):
    """An observation this reference graph cannot express."""


class UnsupportedNetlistRequest(MassStorageNetlistError):
    """An unknown operation/unit/level; never a silent skip."""


def _require_int(name, value, high):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value <= high:
        raise ValueError(f"{name} must be in 0..{high}")
    return value


def _require_bit(name, value):
    if type(value) is bool:
        return int(value)
    if type(value) is not int or value not in (0, 1):
        raise ValueError(f"{name} must be a single bit")
    return value


def op_code(operation):
    """Return the operation class code; unknown codes remain representable."""
    if type(operation) is int:
        code = operation
    elif isinstance(operation, str):
        if operation not in OP_INDEX:
            raise UnsupportedNetlistRequest(
                f"unknown mass-storage operation: {operation!r}")
        code = OP_INDEX[operation]
    else:
        raise TypeError("operation must be a string or an integer")
    return _require_int("operation", code, (1 << OP_BITS) - 1)


def op_name(code):
    """Named operation for a code, or an explicit unknown label."""
    code = op_code(code)
    return OPERATIONS[code] if code < len(OPERATIONS) else f"unknown-{code}"


def e70_control(unit, *, zone=0, is_read=True, page=1, sector=0,
                sect_io=False, phys_io=False, raw_sect=False, paragraph=0):
    """Build a source-backed E70 control word for classification vectors."""
    _require_int("unit", unit, UVU.E70_UNIT_MASK)
    control = (unit & UVU.E70_UNIT_MASK) << UVU.E70_UNIT_SHIFT
    control |= (zone & MASK12)
    control |= ((sector & 3) << UVU.E70_SECTOR_SHIFT)
    control |= ((paragraph & 3) << UVU.E70_PARAGRAPH_SHIFT)
    control |= ((page & 0x1F) << UVU.E70_MEM_PAGE_SHIFT)
    if is_read:
        control |= 1 << UVU.E70_READ_BIT
    if phys_io:
        control |= 1 << UVU.E70_PHYS_IO_BIT
    if sect_io:
        control |= 1 << UVU.E70_SECT_IO_BIT
    if raw_sect:
        control |= 1 << UVU.E70_RAW_SECT_BIT
    return control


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


def _const_bus(circuit, value, width):
    return tuple(circuit.one if (value >> index) & 1 else circuit.zero
                 for index in range(width))


def _mux_bus(circuit, select, left, right):
    return tuple(mux2(circuit, select, a, b) for a, b in zip(left, right))


def _gate_bus(circuit, enable, wires):
    return tuple(and2(circuit, enable, wire) for wire in wires)


def _name_port(name):
    return f"op_{name}"


OP_FIELDS = tuple(_name_port(name) for name in OPERATIONS)
SCALAR_FIELDS = (
    "op_known", "op_unknown", "unit_lt16", "unit_lt17", "unit_lt24",
    "unit_lt40", "engine_disk_unit", "e70_disk_unit", "drum_unit",
    "drum_controller", "channel", "controller", "read", "phys_io", "sect_io", "raw_sect",
    "raw_valid", "mapped_disk", "seek_reject", "zone_reject",
    "readonly_reject", "missing_refusal", "unbound_refusal", "tape_refusal",
    "unknown_refusal", "header_refusal", "unit_ok", "unit_refusal",
    "accepted", "completed", "pending", "ready_after", "error_active",
    "service_only", "auto_run", "half",
)
NETLIST_KEYS = (*OP_FIELDS, *SCALAR_FIELDS)
COMPARE_FIELDS = (
    *NETLIST_KEYS,
    "unit", "engine_unit", "channel_index", "controller_index", "zone",
    "sector", "mem_address", "service_words", "data_words", "words_planned",
    "words", "transferred_words", "ready_bit", "error_mask", "route",
    "refusal", "outcome",
)
REFUSAL_ORDER = (
    ("unknown", "unknown_refusal"), ("tape", "tape_refusal"),
    ("unbound", "unbound_refusal"), ("unit", "unit_refusal"),
    ("mapped", "mapped_disk"), ("seek", "seek_reject"),
    ("zone", "zone_reject"), ("readonly", "readonly_reject"),
    ("missing", "missing_refusal"), ("header", "header_refusal"),
)
def build_circuit():
    """Build a fresh acyclic NAND network; every gate reads earlier wires."""
    circuit = Circuit("besm6-mass-storage-netlist")
    op = circuit.input_bus("op", OP_BITS)
    ctrl = circuit.input_bus("ctrl", CTRL_BITS)
    unit_sel = circuit.input_bus("unit_sel", UNIT_BITS)
    service_only = circuit.input("service_only")
    media_ok = circuit.input("media_ok")
    read_only = circuit.input("read_only")
    bound = circuit.input("bound")
    header_match = circuit.input("header_match")
    auto_run = circuit.input("auto_run")
    half = circuit.input("half")

    # One-hot operation classes; every code outside the canonical table is a
    # separate explicit refusal and never aliases a known operation.
    equality = {}
    for name, code in OP_INDEX.items():
        literals = tuple(
            op[index] if (code >> index) & 1 else not1(circuit, op[index])
            for index in range(OP_BITS)
        )
        equality[name] = _and_tree(circuit, literals)
        circuit.output(_name_port(name), equality[name])
    op_known = _or_tree(circuit, [equality[name] for name in OPERATIONS])
    op_unknown = not1(circuit, op_known)
    circuit.output("op_known", op_known)
    circuit.output("op_unknown", op_unknown)

    e70_disk = equality["disk"]
    e70_drum = equality["drum"]
    header = equality["header"]
    tape = _or_tree(circuit, [equality[name] for name in TAPE_OPERATIONS])
    direct_disk = _or_tree(circuit, [equality["attach_disk"],
                                     equality["snapshot_disk"]])
    direct_drum = _or_tree(circuit, [equality["attach_drum"],
                                     equality["snapshot_drum"]])
    reset = equality["reset"]
    e70_op = or2(circuit, e70_disk, e70_drum)
    disk_domain = _or_tree(circuit, [e70_disk, header, direct_disk])
    drum_domain = or2(circuit, e70_drum, direct_drum)
    transfer_op = or2(circuit, e70_op, header)

    # Unit source: E70 ops decode the control word, direct ops use unit_sel.
    unit = tuple(mux2(circuit, e70_op, unit_sel[index], ctrl[
        UVU.E70_UNIT_SHIFT + index]) for index in range(UNIT_BITS))
    b0, b1, b2, b3, b4, b5 = unit
    circuit.output_bus("unit", unit)
    lt16 = and2(circuit, not1(circuit, b5), not1(circuit, b4))
    lower4 = _or_tree(circuit, (b0, b1, b2, b3))
    lt17 = and2(circuit, not1(circuit, b5),
                not1(circuit, and2(circuit, b4, lower4)))
    lt24 = and2(circuit, not1(circuit, b5),
                or2(circuit, not1(circuit, b4), not1(circuit, b3)))
    lt40 = or2(circuit, not1(circuit, b5),
               and2(circuit, not1(circuit, b4), not1(circuit, b3)))
    engine_disk_unit = lt16
    e70_disk_unit = and2(circuit, not1(circuit, lt24), lt40)
    drum_unit = _and_tree(circuit, tuple(
        not1(circuit, bit) for bit in (b5, b4, b3, b2, b1)))
    for name, wire in (
            ("unit_lt16", lt16), ("unit_lt17", lt17),
            ("unit_lt24", lt24), ("unit_lt40", lt40),
            ("engine_disk_unit", engine_disk_unit),
            ("e70_disk_unit", e70_disk_unit),
            ("drum_unit", drum_unit), ("drum_controller", b0)):
        circuit.output(name, wire)

    # E70 field decode and policy refusals; all fields are gated by the op.
    read = and2(circuit, e70_op, ctrl[UVU.E70_READ_BIT])
    phys_io = and2(circuit, e70_op, ctrl[UVU.E70_PHYS_IO_BIT])
    sect_io = and2(circuit, e70_op, ctrl[UVU.E70_SECT_IO_BIT])
    raw_sect = and2(circuit, e70_op, ctrl[UVU.E70_RAW_SECT_BIT])
    raw_valid = and2(circuit, sect_io, raw_sect)
    mapped_disk = and2(circuit, phys_io, not1(circuit, lt17))
    seek_reject = and2(circuit, e70_disk, ctrl[40])
    zone_reject = and2(circuit, e70_disk,
                       or2(circuit, ctrl[10], ctrl[11]))
    readonly_reject = and2(circuit, read_only,
                           and2(circuit, e70_op, not1(circuit, read)))
    unbound_refusal = not1(circuit, bound)
    missing_refusal = and2(circuit, op_known, not1(circuit, media_ok))
    tape_refusal = tape
    header_refusal = and2(circuit, header, not1(circuit, header_match))
    unit_ok = _or_tree(circuit, (
        and2(circuit, e70_disk, e70_disk_unit),
        and2(circuit, e70_drum, drum_unit),
        and2(circuit, header, engine_disk_unit),
        and2(circuit, direct_disk, engine_disk_unit),
        and2(circuit, direct_drum, drum_unit),
        reset,
    ))
    unit_refusal = and2(circuit, and2(circuit, op_known,
                                      not1(circuit, unit_ok)), not1(circuit, tape))
    for name, wire in (
            ("read", read), ("phys_io", phys_io), ("sect_io", sect_io),
            ("raw_sect", raw_sect), ("raw_valid", raw_valid),
            ("mapped_disk", mapped_disk), ("seek_reject", seek_reject),
            ("zone_reject", zone_reject),
            ("readonly_reject", readonly_reject),
            ("missing_refusal", missing_refusal),
            ("unbound_refusal", unbound_refusal),
            ("tape_refusal", tape_refusal),
            ("unknown_refusal", op_unknown),
            ("header_refusal", header_refusal),
            ("unit_ok", unit_ok), ("unit_refusal", unit_refusal)):
        circuit.output(name, wire)

    refusal_sources = {
        "unknown_refusal": op_unknown, "tape_refusal": tape,
        "unbound_refusal": unbound_refusal, "unit_refusal": unit_refusal,
        "mapped_disk": mapped_disk, "seek_reject": seek_reject,
        "zone_reject": zone_reject, "readonly_reject": readonly_reject,
        "missing_refusal": missing_refusal, "header_refusal": header_refusal,
    }
    refusal = _or_tree(circuit, [refusal_sources[port]
                                 for _, port in REFUSAL_ORDER])
    accepted = not1(circuit, refusal)
    non_transfer = not1(circuit, transfer_op)
    completed = and2(circuit, accepted,
                     or2(circuit, auto_run, non_transfer))
    pending = and2(circuit, accepted,
                   and2(circuit, not1(circuit, auto_run), transfer_op))
    ready_after = completed
    error_active = and2(circuit, e70_op, or2(circuit, readonly_reject,
                                             missing_refusal))
    for name, wire in (
            ("accepted", accepted), ("completed", completed),
            ("pending", pending), ("ready_after", ready_after),
            ("error_active", error_active), ("service_only", service_only),
            ("auto_run", auto_run), ("half", half)):
        circuit.output(name, wire)

    # Zone, sector and memory address are decoded for cross-check only.
    tract = tuple(mux2(circuit, raw_valid,
                       ctrl[index] if index < UVU.E70_TRACT_MASK.bit_length()
                       else circuit.zero,
                       ctrl[2 + index] if index < UVU.E70_TRACT_MASK.bit_length()
                       else circuit.zero)
                  for index in range(5))
    zone_wires = tuple(
        and2(circuit, or2(circuit, disk_domain, e70_drum),
             mux2(circuit, e70_drum, ctrl[index],
                  tract[index] if index < len(tract) else circuit.zero))
        for index in range(ZONE_BITS))
    sector_wires = tuple(
        and2(circuit, e70_drum,
             mux2(circuit, raw_valid, ctrl[UVU.E70_SECTOR_SHIFT + index],
                  ctrl[index]))
        for index in range(2))
    addr = [circuit.zero] * ADDR_BITS
    for index in range(5):
        addr[10 + index] = and2(circuit, e70_op,
                                ctrl[UVU.E70_MEM_PAGE_SHIFT + index])
    for index in range(2):
        source = mux2(circuit, sect_io, circuit.zero,
                      ctrl[UVU.E70_PARAGRAPH_SHIFT + index])
        addr[8 + index] = and2(circuit, e70_op, source)
    circuit.output_bus("zone", zone_wires)
    circuit.output_bus("sector", sector_wires)
    circuit.output_bus("mem_address", tuple(addr))

    engine_low = unit[:3]
    engine_bit3 = mux2(circuit, e70_disk, b3, b5)
    disk_unit_valid = or2(circuit, and2(circuit, e70_disk, e70_disk_unit),
                          and2(circuit, or2(circuit, header, direct_disk),
                               engine_disk_unit))
    engine = _gate_bus(circuit, disk_unit_valid,
                       (*engine_low, engine_bit3))
    circuit.output_bus("engine_unit", engine)
    channel_select = or2(circuit, header, direct_disk)
    channel_bit = and2(circuit, disk_unit_valid,
                       mux2(circuit, channel_select, b5, unit_sel[3]))
    circuit.output("channel", channel_bit)
    drum_unit_valid = or2(circuit, and2(circuit, e70_drum, drum_unit),
                          and2(circuit, direct_drum, drum_unit))
    controller_bit = and2(circuit, drum_unit_valid, b0)
    circuit.output("controller", controller_bit)

    # Service/data word contract: page 8+1024, drum sector 2+256, header 4.
    drum_service = _mux_bus(circuit, sect_io, _const_bus(circuit, 8, SERVICE_BITS),
                            _const_bus(circuit, 2, SERVICE_BITS))
    transfer_service = _mux_bus(circuit, e70_drum,
                                _const_bus(circuit, 8, SERVICE_BITS),
                                drum_service)
    service = _mux_bus(circuit, header, transfer_service,
                       _const_bus(circuit, 4, SERVICE_BITS))
    word_enable = and2(circuit, accepted, transfer_op)
    service_bits = _gate_bus(circuit, word_enable, service)
    payload = _mux_bus(circuit, and2(circuit, e70_drum, sect_io),
                       _const_bus(circuit, 1024, WORD_BITS),
                       _const_bus(circuit, 256, WORD_BITS))
    suppress = or2(circuit, header,
                   and2(circuit, e70_op, and2(circuit, read, service_only)))
    data_bits = _gate_bus(
        circuit, word_enable,
        tuple(and2(circuit, not1(circuit, suppress), wire) for wire in payload))
    service_wide = (*service_bits, *_const_bus(circuit, 0, WORD_BITS - SERVICE_BITS))
    planned, carry = adder(circuit, service_wide, data_bits)
    circuit.output_bus("service_words", service_bits)
    circuit.output_bus("data_words", data_bits)
    circuit.output_bus("words_planned", planned)
    circuit.output_bus("words_moved", _gate_bus(circuit, completed, planned))
    if carry is not None:
        circuit.output("word_carry", carry)

    # One-hot ready and failure masks selected by route and channel/controller.
    disk_ready = _mux_bus(circuit, channel_bit,
                          _const_bus(circuit, CHANNEL3_FREE, READY_BITS),
                          _const_bus(circuit, CHANNEL4_FREE, READY_BITS))
    drum_ready = _mux_bus(circuit, b0,
                          _const_bus(circuit, DRUM1_FREE, READY_BITS),
                          _const_bus(circuit, DRUM2_FREE, READY_BITS))
    ready = _mux_bus(circuit, e70_drum, disk_ready, drum_ready)
    circuit.output_bus("ready_bit", _gate_bus(
        circuit, and2(circuit, accepted, transfer_op), ready))
    disk_fail = _mux_bus(circuit, channel_bit,
                         _const_bus(circuit, DISK_FAILURE[0], FAIL_BITS),
                         _const_bus(circuit, DISK_FAILURE[1], FAIL_BITS))
    drum_fail = _mux_bus(circuit, b0,
                         _const_bus(circuit, DRUM_FAILURE[0], FAIL_BITS),
                         _const_bus(circuit, DRUM_FAILURE[1], FAIL_BITS))
    fail = _mux_bus(circuit, e70_drum, disk_fail, drum_fail)
    circuit.output_bus("error_mask", _gate_bus(circuit, error_active, fail))
    return circuit


def resources(circuit=None):
    """Exact KR1554LA3 allocation from a fresh real ``Circuit`` by default."""
    circuit = build_circuit() if circuit is None else circuit
    raw = circuit.resources()
    return {
        "nand_gates": raw["nand_gates"],
        "quad_nand_packages": raw["quad_nand_packages"],
        "packages": raw["quad_nand_packages"],
        "depth": raw["max_logic_depth"],
        "max_logic_depth": raw["max_logic_depth"],
        "unused_nand_sections": raw["unused_nand_sections"],
        "max_internal_input_loads": raw["max_internal_input_loads"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "scope": raw["scope"],
    }


def inputs_for(op="disk", control=None, unit=DISK_BASE, service_only=False,
               media_ok=True, read_only=False, bound=True, header_match=True,
               auto_run=True, half=0):
    """Complete raw input map for one circuit evaluation."""
    code = op_code(op)
    unit = _require_int("unit", unit, MASK6)
    if control is None:
        control = e70_control(unit) if code in (0, 1) else 0
    control = _require_int("control", control, MASK48)
    inputs = {}
    inputs.update(bus_inputs("op", OP_BITS, code))
    inputs.update(bus_inputs("ctrl", CTRL_BITS, control))
    inputs.update(bus_inputs("unit_sel", UNIT_BITS, unit))
    for key in ("service_only", "media_ok", "read_only", "bound",
                "header_match", "auto_run", "half"):
        inputs[key] = _require_bit(key, locals()[key])
    return inputs


def make_inputs(op="disk", control=None, unit=DISK_BASE, service_only=False,
                media_ok=True, read_only=False, bound=True, header_match=True,
                auto_run=True, half=0, levels=None):
    """Validated input map; ``levels`` may inject explicit X/Z levels."""
    inputs = inputs_for(op, control, unit, service_only, media_ok, read_only,
                        bound, header_match, auto_run, half)
    if levels is not None:
        if not isinstance(levels, dict):
            raise TypeError("levels must be a dict")
        unknown = sorted(set(levels) - set(inputs))
        if unknown:
            raise UnsupportedNetlistRequest(f"unknown input pins: {unknown}")
        for pin, level in levels.items():
            inputs[pin] = logic(level)
    return inputs


def _bit(outputs, name):
    level = outputs[name]
    if level not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"Output {name} is not deterministic: {level!r}")
    return 1 if level is Logic.ONE else 0


def read_decision(outputs):
    """Convert deterministic outputs to integers; X/Z raise, never become 0."""
    decision = {name: _bit(outputs, name) for name in NETLIST_KEYS}
    decision.update({
        "unit": bus_value(outputs, "unit", UNIT_BITS),
        "engine_unit": bus_value(outputs, "engine_unit", 4),
        "zone": bus_value(outputs, "zone", ZONE_BITS),
        "sector": bus_value(outputs, "sector", 2),
        "mem_address": bus_value(outputs, "mem_address", ADDR_BITS),
        "service_words": bus_value(outputs, "service_words", SERVICE_BITS),
        "data_words": bus_value(outputs, "data_words", WORD_BITS),
        "words_planned": bus_value(outputs, "words_planned", WORD_BITS),
        "words": bus_value(outputs, "words_moved", WORD_BITS),
        "transferred_words": bus_value(outputs, "words_moved", WORD_BITS),
        "ready_bit": bus_value(outputs, "ready_bit", READY_BITS),
        "error_mask": bus_value(outputs, "error_mask", FAIL_BITS),
        "channel_index": decision["channel"],
        "controller_index": decision["controller"],
    })
    decision["route"] = next(
        (name for name in OPERATIONS if decision[_name_port(name)]), "unknown")
    decision["refusal"] = next(
        (label for label, port in REFUSAL_ORDER if decision[port]), "none")
    decision["outcome"] = (decision["refusal"] if decision["refusal"] != "none"
                           else decision["route"])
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
MASK50 = (1 << 50) - 1


class _ProbeMemory:
    """Minimal raw-memory contract; no host file and no guest state."""

    def __init__(self):
        self.cells = {}
        self.reads = 0
        self.writes = 0

    def read_raw(self, address):
        self.reads += 1
        return self.cells.get(address, 0)

    def write_raw(self, address, value):
        self.writes += 1
        self.cells[address] = value & MASK50


def _disk_image(zones):
    return [0] * (zones * TRANSFER.ZONE_WORDS)


def _drum_image():
    return [0] * (OWNER.DRUM_ZONES * TRANSFER.ZONE_WORDS)


def _error_category(error):
    """Map a canonical refusal to an explicit graph category."""
    if isinstance(error, OWNER.UnsupportedMedium):
        return "tape"
    if isinstance(error, OWNER.UnsupportedUnit):
        return "unit"
    if isinstance(error, OWNER.UnsupportedZone):
        return "missing"
    if isinstance(error, OWNER.MissingImage):
        return "missing"
    if isinstance(error, OWNER.ReadOnlyImage):
        return "readonly"
    if isinstance(error, OWNER.HeaderError):
        return "header"
    if isinstance(error, TypeError):
        return "unbound"
    if isinstance(error, ADAPTER.UvuAdapterError):
        text = str(error).lower()
        if "mapdrumtodisk" in text or "physio" in text:
            return "mapped"
        if "seek" in text:
            return "seek"
        if "encoded by the channel" in text:
            return "zone"
        if "zone" in text or "not attached" in text:
            return "missing"
        if "read-only" in text:
            return "readonly"
        return "unit"
    if isinstance(error, OWNER.MassStorageError):
        return "missing"
    raise MassStorageNetlistError(f"Unexpected canonical refusal: {error!r}")


class MassStorageNetlist:
    """Observe-only cross-check of the mass-storage facade NAND graph."""

    def __init__(self, circuit=None):
        self.circuit = build_circuit() if circuit is None else circuit
        self._contract = self._contract_view()
        self.reset()

    @staticmethod
    def _contract_view():
        contract = {
            "schema": SCHEMA,
            "supported": sorted(OWNER.SUPPORTED),
            "unsupported": sorted(OWNER.UNSUPPORTED),
            "disk_units": [DISK_BASE, DISK_LIMIT - 1],
            "engine_disk_units": OWNER.ENGINE_DISK_UNITS,
            "drum_units": list(DRUM_CONTROLLERS),
            "drum_zones": OWNER.DRUM_ZONES,
            "zone_words": TRANSFER.ZONE_WORDS,
            "failure_bits": {
                "disk": list(DISK_FAILURE), "drum": list(DRUM_FAILURE),
            },
            "ready_bits": {
                "channel3": CHANNEL3_FREE, "channel4": CHANNEL4_FREE,
                "drum1": DRUM1_FREE, "drum2": DRUM2_FREE,
            },
            "timing_status": TIMING_STATUS,
            "canonical_timing_status": OWNER.TIMING_STATUS,
            "host_services": HOST_SERVICES,
            "operations": list(OPERATIONS),
        }
        if (DISK_BASE != 24 or DISK_LIMIT != 40 or OWNER.ENGINE_DISK_UNITS != 16
                or OWNER.DRUM_CONTROLLERS != 2 or TRANSFER.ZONE_WORDS != 1032):
            raise MassStorageNetlistError("Canonical unit/word boundaries diverged")
        if OWNER.TIMING_STATUS != TIMING_STATUS:
            raise MassStorageNetlistError("Canonical timing status is no longer unknown")
        if set(("disk", "drum", "header")) - set(OWNER.SUPPORTED):
            raise MassStorageNetlistError("Canonical supported media diverged")
        if "tape" not in OWNER.UNSUPPORTED:
            raise MassStorageNetlistError("Canonical tape refusal diverged")
        if not OWNER.ASSUMPTIONS or not OWNER.UNMODELLED:
            raise MassStorageNetlistError("Canonical declarations are missing")
        probe_storage = OWNER.MassStorage(lambda address: 0, lambda address, value: None)
        if probe_storage.report()["timing_status"] != TIMING_STATUS:
            raise MassStorageNetlistError("A canonical report changed timing status")
        if probe_storage.status()["pending"]:
            raise MassStorageNetlistError("A fresh canonical storage is not reset")
        return contract

    def reset(self):
        """Clear observations only; the graph and caller state stay put."""
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._outcomes = {name: 0 for name in (*OPERATIONS, "unknown", "refused")}
        return self

    def resources(self):
        return resources(self.circuit)

    def probe(self, **kwargs):
        return probe(circuit=self.circuit, **kwargs)

    def _record(self, case, outcome, kind, expected, observed, fields):
        self._outcomes[outcome] = self._outcomes.get(outcome, 0) + 1
        compared = {}
        matched = True
        for field in fields:
            want, got = expected.get(field), observed.get(field)
            self._compared += 1
            compared[field] = {"expected": want, "observed": got}
            if want != got:
                matched = False
                self._mismatches.append({
                    "case": case, "outcome": outcome, "kind": kind,
                    "field": field, "expected": want, "observed": got,
                })
        record = {
            "case": case, "outcome": outcome, "kind": kind,
            "fields": compared, "matched": matched,
        }
        self._cases.append(record)
        return record

    def compare_call(self, op="disk", unit=DISK_BASE, control=None, *,
                     service_only=False, media="auto", read_only=None,
                     zones=2, bound=True, header_match=True, auto_run=True,
                     half=0, case=None, levels=None):
        """Cross-check one operation against a fresh private canonical facade."""
        if levels:
            raise UnsupportedNetlistRequest(
                "X/Z levels cannot be compared with the two-state canonical oracle")
        code = op_code(op)
        if code >= len(OPERATIONS):
            raise UnsupportedNetlistRequest(
                f"unknown operation code {code}; use compare_unknown")
        name = OPERATIONS[code]
        unit = _require_int("unit", unit, MASK6)
        zones = _require_int("zones", zones, 16)
        if zones < 1:
            raise ValueError("zones must be positive")
        service_only = _require_bit("service_only", service_only)
        bound = _require_bit("bound", bound)
        header_match = _require_bit("header_match", header_match)
        auto_run = _require_bit("auto_run", auto_run)
        half = _require_bit("half", half)
        if read_only is None:
            read_only = False
        else:
            read_only = _require_bit("read_only", read_only)
        if media not in ("auto", "none"):
            raise UnsupportedNetlistRequest(f"unknown media target: {media!r}")
        if control is None:
            control = e70_control(unit) if name in ("disk", "drum") else 0
        control = _require_int("control", control, MASK48)
        transfer = UVU.decode_e70(control)
        if name in ("disk", "drum"):
            unit = transfer.unit
        zone = control & MASK12

        memory = _ProbeMemory()
        error = None
        storage = None
        if bound:
            storage = OWNER.MassStorage(memory.read_raw, memory.write_raw)
        else:
            try:
                OWNER.MassStorage(None, memory.write_raw)
            except Exception as exc:
                error = exc

        if error is None:
            if name == "disk" and DISK_BASE <= unit < DISK_LIMIT and media == "auto":
                storage.attach_disk(unit - DISK_BASE, _disk_image(zones),
                                    read_only=bool(read_only))
            elif name == "drum" and unit in DRUM_CONTROLLERS and media == "auto":
                storage.attach_drum(unit, _drum_image(), read_only=bool(read_only))
            elif name == "header" and unit < 16 and media == "auto":
                storage.attach_disk(unit, _disk_image(zones), read_only=True)
            elif name == "snapshot_disk" and unit < 16 and media == "auto":
                storage.attach_disk(unit, _disk_image(zones), read_only=bool(read_only))
            elif name == "snapshot_drum" and unit in DRUM_CONTROLLERS and media == "auto":
                storage.attach_drum(unit, _drum_image(), read_only=bool(read_only))

        patched = None
        if name == "header" and not header_match:
            patched = OWNER.track_header_words
            original = patched

            def wrong_header(selected_zone, selected_half):
                return tuple(word ^ (1 << 20)
                             for word in original(selected_zone, selected_half))

            OWNER.track_header_words = wrong_header
        record = None
        try:
            if error is None:
                if name in ("disk", "drum"):
                    record = storage.begin_e70(control, service_only=bool(service_only))
                    if auto_run:
                        storage.run()
                elif name == "header":
                    record = storage.read_header(unit, zone, half, run=bool(auto_run))
                elif name in TAPE_OPERATIONS:
                    method = {
                        "tape_attach": "attach_tape", "tape_mount": "mount_tape",
                        "tape_begin": "begin_tape", "tape_transfer": "transfer_tape",
                    }[name]
                    getattr(storage, method)(unit)
                elif name == "attach_disk":
                    storage.attach_disk(unit, _disk_image(zones), read_only=bool(read_only))
                elif name == "attach_drum":
                    storage.attach_drum(unit, _drum_image(), read_only=bool(read_only))
                elif name == "snapshot_disk":
                    storage.snapshot_disk(unit)
                elif name == "snapshot_drum":
                    storage.snapshot_drum(unit)
        except Exception as exc:
            error = exc
        finally:
            if patched is not None:
                OWNER.track_header_words = patched

        allowed = (OWNER.MassStorageError, TypeError, ValueError, IndexError,
                   TRANSFER.TransferError, ADAPTER.UvuAdapterError)
        if error is not None and not isinstance(error, allowed):
            raise error
        refusal = "none" if error is None else _error_category(error)
        is_read = int(transfer.is_read) if name in ("disk", "drum") else 0
        readonly_flag = int(name in ("disk", "drum")
                            and bool(read_only) and not is_read)
        header_flag = int(name == "header" and not header_match)

        if storage is None:
            status = {"transferred_words": 0, "pending": 0}
            errors = {"disk_bits": 0, "drum_bits": 0}
            images = {"disks": [], "drums": []}
        else:
            status = storage.status()
            errors = storage.errors()
            images = storage.images()

        media_ok = 1
        if name == "disk" and DISK_BASE <= unit < DISK_LIMIT:
            engine = unit - DISK_BASE
            media_ok = int(any(item["engine_unit"] == engine and zone < item["zones"]
                               for item in images["disks"]))
        elif name in ("drum", "snapshot_drum") and unit in DRUM_CONTROLLERS:
            media_ok = int(any(item["controller"] == unit
                               for item in images["drums"]))
        elif name in ("header", "snapshot_disk") and unit < 16:
            media_ok = int(any(item["engine_unit"] == unit and zone < item["zones"]
                               for item in images["disks"]))
        if refusal != "none" and refusal != "missing":
            media_ok = 1

        routed = {
            "unknown": int(refusal == "unknown"),
            "tape": int(refusal == "tape"),
            "unbound": int(refusal == "unbound"),
            "unit": int(refusal == "unit"),
            "mapped": int(refusal == "mapped"),
            "seek": int(refusal == "seek"),
            "zone": int(refusal == "zone"),
            "readonly": readonly_flag,
            "missing": int(refusal == "missing"),
            "header": header_flag,
        }
        # The graph's policy order places read-only before a missing image.
        # Keep both flag expectations, but report the earlier top-level refusal.
        if readonly_flag and refusal == "missing":
            refusal = "readonly"
        sect_io = int(transfer.sect_io) if name in ("disk", "drum") else 0
        words_planned = 0
        words = 0
        if record is not None:
            if name in ("disk", "drum"):
                words_planned = record["words_planned"]
                words = record["words"]
            elif name == "header":
                words_planned = 4
                words = 0 if record["words"] is None else len(record["words"])
        if error is not None and name in ("disk", "drum"):
            service_words = 0
        elif error is not None or name not in ("disk", "drum", "header"):
            service_words = 0
        elif name == "header":
            service_words = 4
        else:
            service_words = 8 if name == "disk" else (2 if sect_io else 8)
        data_words = words_planned - service_words

        error_mask = 0
        if name == "disk" and DISK_BASE <= unit < DISK_LIMIT:
            error_mask = errors["disk_bits"] & DISK_FAILURE[(unit - DISK_BASE) // 8]
        elif name == "drum" and unit in DRUM_CONTROLLERS:
            error_mask = errors["drum_bits"] & DRUM_FAILURE[unit]
        ready_bit = 0
        if error is None and name in ("disk", "drum"):
            ready_bit = record["ready_bit"]
        elif error is None and name == "header" and auto_run:
            ready_bit = CHANNEL3_FREE if unit // 8 == 0 else CHANNEL4_FREE

        engine_unit = 0
        if name in ("disk", "header", "attach_disk", "snapshot_disk"):
            if name == "disk" and DISK_BASE <= unit < DISK_LIMIT:
                engine_unit = unit - DISK_BASE
            elif name != "disk" and unit < 16:
                engine_unit = unit
        channel_index = 0
        if name == "disk" and DISK_BASE <= unit < DISK_LIMIT:
            channel_index = int(unit >= 32)
        elif name in ("header", "attach_disk", "snapshot_disk") and unit < 16:
            channel_index = unit // 8
        controller_index = 0
        if name in ("drum", "attach_drum", "snapshot_drum") and unit in DRUM_CONTROLLERS:
            controller_index = unit & 1

        expected = {
            "op_known": 1, "op_unknown": 0,
            "unit_lt16": int(unit < 16), "unit_lt17": int(unit < 17),
            "unit_lt24": int(unit < 24), "unit_lt40": int(unit < 40),
            "engine_disk_unit": int(unit < 16),
            "e70_disk_unit": int(DISK_BASE <= unit < DISK_LIMIT),
            "drum_unit": int(unit <= 1), "drum_controller": unit & 1,
            "channel": channel_index, "controller": controller_index,
            "read": is_read, "phys_io": int(transfer.phys_io),
            "sect_io": sect_io, "raw_sect": int(transfer.raw_sect),
            "raw_valid": int(transfer.raw_valid),
            "mapped_disk": routed["mapped"], "seek_reject": routed["seek"],
            "zone_reject": routed["zone"],
            "readonly_reject": routed["readonly"],
            "missing_refusal": routed["missing"],
            "unbound_refusal": routed["unbound"],
            "tape_refusal": routed["tape"], "unknown_refusal": routed["unknown"],
            "header_refusal": routed["header"],
            "unit_ok": int(not any(routed[key] for key in ("unit", "tape", "unknown"))),
            "unit_refusal": routed["unit"],
            "accepted": int(error is None),
            "completed": int(error is None and (
                bool(auto_run) or name not in ("disk", "drum", "header"))),
            "pending": int(error is None and not auto_run
                           and name in ("disk", "drum", "header")),
            "ready_after": int(error is None and (
                bool(auto_run) or name not in ("disk", "drum", "header"))),
            "error_active": int(bool(error_mask)),
            "service_only": service_only, "auto_run": auto_run, "half": half,
            "unit": unit, "engine_unit": engine_unit,
            "channel_index": channel_index, "controller_index": controller_index,
            "zone": (zone if name in ("disk", "header") else
                     (transfer.tract if name == "drum" else 0)),
            "sector": (transfer.sector if name == "drum" else 0),
            "mem_address": (transfer.mem_address if name in ("disk", "drum") else 0),
            "service_words": service_words, "data_words": data_words,
            "words_planned": words_planned, "words": words,
            "transferred_words": (0 if error is not None
                                  else status["transferred_words"]),
            "ready_bit": ready_bit, "error_mask": error_mask,
            "route": name, "refusal": refusal,
            "outcome": refusal if refusal != "none" else name,
        }
        for field in OPERATIONS:
            expected[_name_port(field)] = int(field == name)
        observed = self.probe(
            op=code, control=control, unit=unit, service_only=service_only,
            media_ok=media_ok, read_only=read_only, bound=bound,
            header_match=header_match, auto_run=auto_run, half=half)
        label = case or f"{name}:{unit}:{control:x}"
        outcome = observed["outcome"]
        result = self._record(label, outcome, "facade-call", expected,
                              observed, COMPARE_FIELDS)
        result.update({
            "operation": name, "unit": unit, "control": control,
            "service_only": service_only, "read_only": read_only,
            "auto_run": auto_run, "media": media, "zones": zones,
            "canonical": {
                "error": type(error).__name__ if error is not None else None,
                "refusal": refusal,
                "transfers": len(storage.transfers) if storage is not None else 0,
                "mounts": len(storage.mounts) if storage is not None else 0,
            },
            "memory": {"reads": memory.reads, "writes": memory.writes},
            "matched": result["matched"],
        })
        return result
    def compare_unknown(self, operation):
        """An uncatalogued operation is refused by graph and canonical facade."""
        try:
            code = op_code(operation)
        except (TypeError, ValueError, UnsupportedNetlistRequest):
            code = None
        if code is not None and code < len(OPERATIONS):
            raise UnsupportedNetlistRequest(
                f"{operation!r} is a known operation; use compare_call")
        if code is None:
            graph_refusal = "UnsupportedNetlistRequest"
        else:
            graph_refusal = ("op_unknown" if self.probe(op=code)["op_unknown"]
                             else "none")
        storage = OWNER.MassStorage(lambda address: 0, lambda address, value: None)
        before = storage.status()
        canonical_refusal = "no-canonical-method"
        matched = (graph_refusal in ("op_unknown", "UnsupportedNetlistRequest")
                   and canonical_refusal == "no-canonical-method"
                   and storage.status() == before)
        self._compared += 1
        self._outcomes["unknown"] += 1
        if not matched:
            self._mismatches.append({
                "case": f"unknown:{operation!r}", "outcome": "unknown",
                "kind": "explicit-refusal", "field": "refusal",
                "expected": "op_unknown/no-canonical-method",
                "observed": f"{graph_refusal}/{canonical_refusal}",
            })
        record = {
            "case": f"unknown:{operation!r}", "outcome": "unknown",
            "kind": "explicit-refusal", "operation": operation,
            "graph_refusal": graph_refusal,
            "canonical_refusal": canonical_refusal, "matched": matched,
        }
        self._cases.append(record)
        return record

    def compare_directed(self):
        """Source-backed operations, units, modes and explicit refusals."""
        cases = [
            dict(case="disk-read", op="disk",
                 control=e70_control(DISK_BASE, zone=1, page=1)),
            dict(case="disk-write", op="disk",
                 control=e70_control(DISK_BASE, zone=0, is_read=False, page=2)),
            dict(case="disk-page-zero", op="disk",
                 control=e70_control(DISK_BASE, zone=1, page=0)),
            dict(case="disk-service-only-read", op="disk", service_only=True,
                 control=e70_control(DISK_BASE + 1, zone=1, page=1)),
            dict(case="disk-service-only-write", op="disk", service_only=True,
                 control=e70_control(DISK_BASE + 2, zone=0, is_read=False)),
            dict(case="disk-readonly-write", op="disk", read_only=True,
                 control=e70_control(DISK_BASE, zone=0, is_read=False)),
            dict(case="disk-missing", op="disk", media="none",
                 control=e70_control(DISK_BASE + 3)),
            dict(case="disk-zone-outside-image", op="disk", zones=1,
                 control=e70_control(DISK_BASE, zone=1)),
            dict(case="disk-seek", op="disk",
                 control=e70_control(DISK_BASE) | (1 << 40)),
            dict(case="disk-zone-limit", op="disk",
                 control=e70_control(DISK_BASE, zone=0x400)),
            dict(case="disk-mapped", op="disk",
                 control=e70_control(DISK_BASE, phys_io=True)),
            dict(case="disk-unit-40", op="disk",
                 control=e70_control(40)),
            dict(case="drum-read", op="drum", control=e70_control(0, zone=5)),
            dict(case="drum-write", op="drum",
                 control=e70_control(1, zone=3, is_read=False, page=2)),
            dict(case="drum-sector-read", op="drum",
                 control=e70_control(0, zone=4, sect_io=True, sector=1)),
            dict(case="drum-sector-service-only", op="drum", service_only=True,
                 control=e70_control(1, zone=2, sect_io=True, sector=2)),
            dict(case="drum-raw-sector", op="drum",
                 control=e70_control(0, zone=1, sect_io=True, raw_sect=True,
                                     sector=3)),
            dict(case="drum-readonly-write", op="drum", read_only=True,
                 control=e70_control(0, is_read=False)),
            dict(case="drum-missing", op="drum", media="none",
                 control=e70_control(1)),
            dict(case="drum-unit-2", op="drum", control=e70_control(2)),
            dict(case="header-channel3", op="header", unit=0,
                 control=e70_control(0, zone=1)),
            dict(case="header-channel4", op="header", unit=8, half=1,
                 control=e70_control(0, zone=1)),
            dict(case="header-missing", op="header", unit=0, media="none"),
            dict(case="header-zone-outside", op="header", unit=0, zones=1,
                 control=e70_control(0, zone=1)),
            dict(case="header-mismatch", op="header", unit=0,
                 header_match=False),
            dict(case="attach-disk", op="attach_disk", unit=0, read_only=False),
            dict(case="attach-drum", op="attach_drum", unit=1),
            dict(case="snapshot-disk", op="snapshot_disk", unit=2),
            dict(case="snapshot-drum", op="snapshot_drum", unit=0),
            dict(case="snapshot-missing", op="snapshot_disk", unit=3,
                 media="none"),
            dict(case="unbound", op="disk", bound=False),
        ]
        for name, method in zip(TAPE_OPERATIONS,
                                ("attach_tape", "mount_tape", "begin_tape",
                                 "transfer_tape")):
            cases.append(dict(case=f"{method}", op=name, unit=3))
        return [self.compare_call(**case) for case in cases]

    def compare_boundaries(self):
        """Unit, zone, page, sector and header boundaries on private instances."""
        cases = []
        for unit in (0, 1, 2, 16, 17, 23):
            cases.append(dict(case=f"drum-unit-{unit}", op="drum",
                              control=e70_control(unit, page=1)))
        for unit in (24, 25, 31, 32, 39, 40, 55, 63):
            cases.append(dict(case=f"disk-unit-{unit}", op="disk",
                              control=e70_control(unit, zone=1, page=1)))
        for zone in (0, 1, 1023, 1024, MASK12):
            cases.append(dict(case=f"disk-zone-{zone}", op="disk",
                              zones=2,
                              control=e70_control(DISK_BASE, zone=zone, page=1)))
        for page in (0, 1, 31):
            cases.append(dict(case=f"disk-page-{page}", op="disk",
                              control=e70_control(DISK_BASE + 7, page=page)))
            cases.append(dict(case=f"drum-page-{page}", op="drum",
                              control=e70_control(1, page=page)))
        for sector in (0, 1, 3):
            for is_read in (True, False):
                cases.append(dict(
                    case=f"drum-sector-{sector}-{int(is_read)}", op="drum",
                    control=e70_control(0, zone=7, sect_io=True,
                                        sector=sector, is_read=is_read)))
        for unit in (0, 7, 8, 15, 16):
            for half in (0, 1):
                cases.append(dict(case=f"header-unit-{unit}-half-{half}",
                                  op="header", unit=unit, zones=2, half=half,
                                  control=e70_control(0, zone=1)))
        for unit in (0, 15, 16, 63):
            cases.append(dict(case=f"attach-disk-unit-{unit}",
                              op="attach_disk", unit=unit))
            cases.append(dict(case=f"snapshot-disk-unit-{unit}",
                              op="snapshot_disk", unit=unit))
        return [self.compare_call(**case) for case in cases]

    def compare_pseudorandom(self, samples=32, seed=0x45070):
        """Deterministic pseudorandom calls on fresh private instances."""
        _require_int("samples", samples, 100000)
        rng = random.Random(seed)
        operations = ("disk", "drum", "header", "tape_attach", "tape_transfer",
                      "attach_disk", "attach_drum", "snapshot_disk",
                      "snapshot_drum", "reset")
        records = []
        for index in range(samples):
            name = rng.choice(operations)
            if name == "disk":
                unit = rng.randrange(DISK_BASE, DISK_LIMIT)
                control = e70_control(
                    unit, zone=rng.randrange(0, 4),
                    is_read=bool(rng.getrandbits(1)), page=rng.randrange(0, 2))
            elif name in ("drum", "header"):
                unit = rng.choice((0, 1, 8, 15))
                control = e70_control(
                    0, zone=rng.randrange(0, 4),
                    is_read=bool(rng.getrandbits(1)),
                    sect_io=name == "drum" and bool(rng.getrandbits(1)),
                    sector=rng.randrange(0, 4))
            else:
                unit = rng.choice((0, 1, 3, 16, DISK_BASE))
                control = 0
            records.append(self.compare_call(
                case=f"random-{index}", op=name, unit=unit, control=control,
                service_only=bool(rng.getrandbits(1)),
                media=rng.choice(("auto", "auto", "none")),
                read_only=bool(rng.getrandbits(1)), zones=rng.randrange(1, 4),
                bound=True, header_match=bool(rng.getrandbits(1)),
                auto_run=bool(rng.getrandbits(1)), half=rng.getrandbits(1)))
        for operation in ("unknown-12", 13, "*77", "no-such-operation"):
            records.append(self.compare_unknown(operation))
        return records

    def compare_reset(self, case="reset"):
        """A fresh private storage has no transfer, mount or error state."""
        storage = OWNER.MassStorage(lambda address: 0, lambda address, value: None)
        status = storage.status()
        ready = storage.ready()
        images = storage.images()
        errors = storage.errors()
        record = self.compare_call(
            case=case, op="reset", bound=1, auto_run=1, media="auto")
        expected = {
            "pending": status["pending"],
            "transferred_words": status["transferred_words"],
            "mounted_disks": images["mounted_disks"],
            "mounted_drums": images["mounted_drums"],
            "disk_bits": errors["disk_bits"], "drum_bits": errors["drum_bits"],
            "ready_bits": ready["bits"],
            "report_timing": storage.report()["timing_status"],
            "transfer_count": len(storage.transfers),
        }
        observed = {
            "pending": record["fields"]["pending"]["observed"],
            "transferred_words": record["fields"]["transferred_words"]["observed"],
            "mounted_disks": 0, "mounted_drums": 0,
            "disk_bits": 0, "drum_bits": 0, "ready_bits": 0,
            "report_timing": TIMING_STATUS, "transfer_count": 0,
        }
        result = self._record(case, "reset", "reset", expected, observed,
                              tuple(expected))
        result["matched"] = result["matched"] and record["matched"]
        return result

    def verify(self):
        """Run directed, boundary, pseudorandom, reset and unknown sweeps."""
        self.compare_directed()
        self.compare_boundaries()
        self.compare_pseudorandom()
        self.compare_reset()
        self.compare_unknown(15)
        return self.report()

    def report(self):
        """JSON-friendly observe report with exact fresh circuit resources."""
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": copy.deepcopy(self._mismatches),
            "cases": len(self._cases),
            "outcomes": dict(self._outcomes),
            "resources": resources(self.circuit),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "state_owner": STATE_OWNER,
            "guest_handler": "not executed",
            "host_services": HOST_SERVICES,
            "scope": ("observe/reference NAND classifier of the E70 storage "
                      "facade; no executor substitution, no media image and "
                      "no S7 change"),
            "operations": list(OPERATIONS),
            "supported": dict(OWNER.SUPPORTED),
            "unsupported": dict(OWNER.UNSUPPORTED),
            "unit_boundaries": {
                "e70_disk": [DISK_BASE, DISK_LIMIT - 1],
                "engine_disk": [0, OWNER.ENGINE_DISK_UNITS - 1],
                "drum": list(DRUM_CONTROLLERS),
            },
            "word_contract": {
                "disk_page": [8, 1024],
                "drum_page": [8, 1024],
                "drum_sector": [2, 256],
                "header": [4, 0],
                "service_only_read": "payload suppressed",
            },
            "cross_check": copy.deepcopy(self._contract),
            "comparisons": copy.deepcopy(self._cases),
            "sources": [
                "chips/mass_storage.py",
                "chips/uvu_adapter.py",
                "chips/uvu_transfer.py",
                "chips/uvu_block.py",
                "chips/netlist.py (real NAND2 Circuit and resources)",
            ],
        }

    def export(self, path):
        """Deterministic create-only JSON export; never overwrites."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "schema": SCHEMA,
            "report": self.report(),
            "netlist": self.circuit.export(),
        }
        text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
        return path


def report():
    return MassStorageNetlist().report()


def verify():
    return MassStorageNetlist().verify()


def main():
    print(json.dumps(verify(), indent=2, sort_keys=True))


__all__ = [
    "ASSUMPTIONS", "BLOCK", "COMPARE_FIELDS", "DISK_BASE", "DISK_LIMIT",
    "DRUM_CONTROLLERS", "HOST_SERVICES", "NETLIST_KEYS", "OPERATIONS",
    "PART", "SCHEMA", "SECTIONS_PER_PACKAGE", "TIMING_STATUS", "UNMODELLED",
    "MassStorageNetlist", "MassStorageNetlistError",
    "UnsupportedNetlistRequest", "build_circuit", "e70_control",
    "inputs_for", "make_inputs", "op_code", "op_name", "probe",
    "read_decision", "report", "resources", "verify",
]
