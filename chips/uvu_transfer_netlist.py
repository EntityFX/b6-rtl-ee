"""Explicit observe/reference NAND network for УВУ channel transfers.

This is a standalone reference graph, not a second transfer executor.  The
canonical :class:`uvu_transfer.UvuTransferEngine` remains the only owner of
disk/drum channels, pending plans, media words and the actual movement of
50-bit words through caller supplied ``read_raw``/``write_raw`` callbacks.
The graph classifies one logical request: format, channel, unit/channel
boundary, page/sector shape, service-before-data plan, ready bit and the raw
memory callback contract.  Cross-checks build *private* canonical engines from
plain integers and record every divergence; caller-owned engines, memory and
media are neither borrowed nor mutated.

The hosted S7 boundary is unchanged: no guest handler, host device, host file,
``BlockIo``/``DubnaIO`` call or ``BlockMachine`` substitution is performed.
All gates are real zero-delay NAND2 sections from :mod:`netlist`; a gate can
only read earlier wires, so no combinational feedback can be introduced.
There is no timing claim: ``timing_status`` is ``unknown`` and ``verified`` is
``False``.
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

import uvu_transfer as ENGINE  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, logic, mux2, not1,
    or2, xor2,
)

MASK15 = (1 << 15) - 1
MASK20 = (1 << 20) - 1
MASK48 = (1 << 48) - 1
MASK50 = (1 << 50) - 1

FMT_BITS = 2
CHAN_BITS = 2
UNIT_BITS = 4
SECTOR_BITS = 2
MEM_BITS = 15
MEDIA_BITS = 20
RAW_BITS = 50
COUNT_BITS = 12
WORD_COUNT_BITS = 13
SERVICE_BITS = 8

ZONE_WORDS = ENGINE.ZONE_WORDS
CHANNEL3_FREE = ENGINE.CHANNEL3_FREE
CHANNEL4_FREE = ENGINE.CHANNEL4_FREE
DRUM1_FREE = ENGINE.DRUM1_FREE
DRUM2_FREE = ENGINE.DRUM2_FREE

FORMATS = ("disk", "drum", "header")
FORMAT_CODES = {name: index for index, name in enumerate(FORMATS)}
CHANNELS = (0, 1)
DISK_UNITS = tuple(range(16))
DRUM_CONTROLLERS = (0, 1)
KINDS = ("disk", "header", "drum")
SCHEMA = "besm6-uvu-transfer-netlist-v1"
BLOCK = "uvu_transfer"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"
HOST_SERVICES = (
    "none: no BlockIo/DubnaIO, host device, guest handler, mount or file "
    "is imported or called"
)

ASSUMPTIONS = (
    "Observe-only reference: the NAND graph classifies one УВУ request, but "
    "only the canonical UvuTransferEngine owns channels, pending plans, media "
    "words and data movement.",
    "The default S7 hosted boundary is unchanged; no guest code is executed, "
    "no host device is substituted and no BlockMachine path is installed.",
    "Format codes are disk=0, drum=1, header=2; code 3 and any uncatalogued "
    "format name are explicit refusals, never a silent unsupported success.",
    "The channel index is 0 or 1; 2 and 3 are unknown channel refusals.  A "
    "disk/header unit 0..15 must have its high bit equal to the channel index "
    "and a drum unit must be exactly the controller index.",
    "Service words precede data words.  service_only suppresses the data "
    "part only for a read; a write always carries service words and payload.",
    "The media base is the caller's zone*1032 index; the engine remains the "
    "owner of the attached media contents and the plan word list.",
    "Raw-memory callbacks use 15-bit mathematical addresses and 50-bit "
    "words; address 0 is a real DMA target, not a null selector.",
    "Cross-checks use private engines, media and callback records built from "
    "plain integers; caller-owned engines, memory, media and plans are never "
    "touched.",
    "KR1554LA3 is a functional four-section NAND package for the count only; "
    "no pinout, tpd, setup/hold, ns, MHz, frequency or gate-equivalent claim "
    "is made.",
)

UNMODELLED = (
    "S7 boot integration and the hosted extracode service table",
    "BlockIo, DubnaIO, host disk/tape files, mounts and guest handlers",
    "actual media geometry beyond the attached disk/drum zones",
    "disk seek, DMA/memory arbitration, DRAM refresh and interrupt latency",
    "asynchronous completion delay, electrical timing and pinout",
    "power, fan-out limits, board-qualified BOM and physical qualification",
    "disk units 40..55, drum units 2..23 and MapDrumToDisk/physIo policy",
)


class UvuTransferNetlistError(RuntimeError):
    """An input or observation this reference graph cannot express."""


class UnsupportedNetlistRequest(UvuTransferNetlistError):
    """An unknown channel/format/unit; always an explicit refusal."""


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


def format_code(value):
    """Return the encoded format; unknown names are refused explicitly."""
    if isinstance(value, str):
        text = value.strip().lower()
        if text not in FORMAT_CODES:
            raise UnsupportedNetlistRequest(
                f"unknown transfer format: {value!r}")
        return FORMAT_CODES[text]
    if type(value) is int:
        return _require_int("format", value, (1 << FMT_BITS) - 1)
    raise TypeError("format must be a name or an integer code")


def format_name(value):
    code = format_code(value)
    return FORMATS[code] if code < len(FORMATS) else "unknown"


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
    return not1(circuit, _and_tree(circuit, [not1(circuit, wire)
                                            for wire in wires]))


def _xnor(circuit, left, right):
    return not1(circuit, xor2(circuit, left, right))


def _const(circuit, value):
    return circuit.one if value else circuit.zero


def _constant_bus(circuit, value, width):
    return tuple(_const(circuit, (value >> index) & 1)
                 for index in range(width))


def _mux_bus(circuit, select, when_zero, when_one, select_bar):
    return tuple(mux2(circuit, select, zero_bit, one_bit, select_bar)
                 for zero_bit, one_bit in zip(when_zero, when_one))


def _gated(circuit, enable, wires):
    return tuple(and2(circuit, enable, wire) for wire in wires)


def build_circuit():
    """Build a fresh, acyclic NAND circuit for one УВУ transfer request."""
    circuit = Circuit("besm6-uvu-transfer-netlist")
    fmt = circuit.input_bus("fmt", FMT_BITS)
    chan = circuit.input_bus("chan", CHAN_BITS)
    unit = circuit.input_bus("unit", UNIT_BITS)
    sector = circuit.input_bus("sector", SECTOR_BITS)
    mem_addr = circuit.input_bus("mem_addr", MEM_BITS)
    media_base = circuit.input_bus("media_base", MEDIA_BITS)
    raw_addr = circuit.input_bus("raw_addr", MEM_BITS)
    raw_value = circuit.input_bus("raw_value", RAW_BITS)
    raw_media = circuit.input_bus("raw_media", MEDIA_BITS)
    page = circuit.input("page")
    read = circuit.input("read")
    service_only = circuit.input("service_only")
    half = circuit.input("half")
    media_ok = circuit.input("media_ok")
    pending_in = circuit.input("pending_in")
    auto_run = circuit.input("auto_run")

    # Format and channel boundaries.  Encoded format 3 and channel 2/3 have
    # no canonical transfer kind/controller and are refused, not skipped.
    f0, f1 = fmt
    f0_bar, f1_bar = not1(circuit, f0), not1(circuit, f1)
    fmt_disk = and2(circuit, f1_bar, f0_bar)
    fmt_drum = and2(circuit, f1_bar, f0)
    fmt_header = and2(circuit, f1, f0_bar)
    format_unknown = and2(circuit, f1, f0)
    chan0, chan1 = chan
    chan0_bar = not1(circuit, chan0)
    channel_ok = not1(circuit, chan1)
    channel_unknown = chan1

    # Disk unit high bit belongs to the channel; drum unit must equal the
    # controller index.  A mismatch is never silently rerouted.
    disk_unit_ok = and2(circuit, channel_ok, _xnor(circuit, unit[3], chan0))
    drum_unit_ok = and2(circuit, channel_ok, _and_tree(circuit, (
        not1(circuit, unit[3]), not1(circuit, unit[2]),
        not1(circuit, unit[1]), _xnor(circuit, unit[0], chan0))))
    fmt_hdr_bar = not1(circuit, fmt_header)
    fmt_drum_bar = not1(circuit, fmt_drum)
    unit_ok = or2(circuit, or2(circuit,
                              and2(circuit, fmt_disk, disk_unit_ok),
                              and2(circuit, fmt_header, disk_unit_ok)),
                  and2(circuit, fmt_drum, drum_unit_ok))
    unit_unknown = not1(circuit, unit_ok)

    route_disk = and2(circuit, fmt_disk, unit_ok)
    route_drum = and2(circuit, fmt_drum, unit_ok)
    route_header = and2(circuit, fmt_header, unit_ok)
    route_unsupported = or2(circuit, format_unknown, or2(
        circuit, channel_unknown, unit_unknown))
    accepted = and2(circuit, and2(circuit, or2(circuit, or2(
        circuit, route_disk, route_drum), route_header), media_ok),
        not1(circuit, pending_in))
    refused = not1(circuit, accepted)
    media_refusal = not1(circuit, media_ok)
    busy_refusal = pending_in
    page_bar = not1(circuit, page)
    no_data = and2(circuit, read, service_only)
    no_data_bar = not1(circuit, no_data)

    # Service and data lengths are selected by format and page/sector mode.
    disk_service = _mux_bus(circuit, page,
                            _constant_bus(circuit, 4, COUNT_BITS),
                            _constant_bus(circuit, 8, COUNT_BITS), page_bar)
    drum_service = _mux_bus(circuit, page,
                            _constant_bus(circuit, 2, COUNT_BITS),
                            _constant_bus(circuit, 8, COUNT_BITS), page_bar)
    header_service = _constant_bus(circuit, 4, COUNT_BITS)
    disk_data = _mux_bus(circuit, page,
                         _constant_bus(circuit, 512, COUNT_BITS),
                         _constant_bus(circuit, 1024, COUNT_BITS), page_bar)
    drum_data = _mux_bus(circuit, page,
                         _constant_bus(circuit, 256, COUNT_BITS),
                         _constant_bus(circuit, 1024, COUNT_BITS), page_bar)
    header_data = _constant_bus(circuit, 0, COUNT_BITS)
    service_base = _mux_bus(circuit, fmt_header,
                            _mux_bus(circuit, fmt_drum, disk_service,
                                     drum_service, fmt_drum_bar),
                            header_service, fmt_hdr_bar)
    data_base = _mux_bus(circuit, fmt_header,
                         _mux_bus(circuit, fmt_drum, disk_data,
                                  drum_data, fmt_drum_bar),
                         header_data, fmt_hdr_bar)
    zero_data = _constant_bus(circuit, 0, COUNT_BITS)
    service_count = _gated(circuit, accepted, service_base)
    data_count = _gated(circuit, accepted, _mux_bus(
        circuit, no_data, data_base, zero_data, no_data_bar))
    planned, planned_carry = adder(circuit, service_count, data_count)
    words_planned = planned + (planned_carry,)

    # Service address and media offsets: page mode discards half/sector,
    # sector mode adds half*4 (disk/header) or sector*2 (drum).
    disk_addr_base = _mux_bus(circuit, chan0,
                              _constant_bus(circuit, 24, SERVICE_BITS),
                              _constant_bus(circuit, 32, SERVICE_BITS),
                              chan0_bar)
    drum_addr_base = _mux_bus(circuit, chan0,
                              _constant_bus(circuit, 8, SERVICE_BITS),
                              _constant_bus(circuit, 16, SERVICE_BITS),
                              chan0_bar)
    addr_base = _mux_bus(circuit, fmt_drum, disk_addr_base, drum_addr_base,
                         fmt_drum_bar)
    disk_delta8 = tuple(bit if index == 2 else circuit.zero
                        for index, bit in enumerate(
                            (circuit.zero, circuit.zero, half, circuit.zero,
                             circuit.zero, circuit.zero, circuit.zero,
                             circuit.zero)))
    drum_delta8 = tuple(bit if index in (1, 2) else circuit.zero
                        for index, bit in enumerate(
                            (circuit.zero, sector[0], sector[1],
                             circuit.zero, circuit.zero, circuit.zero,
                             circuit.zero, circuit.zero)))
    # Header service words use the half offset in every page mode; disk/drum
    # use it only in sector mode.
    delta8_enable = or2(circuit, fmt_header, page_bar)
    delta8 = _gated(circuit, delta8_enable, _mux_bus(
        circuit, fmt_drum, disk_delta8, drum_delta8, fmt_drum_bar))
    svc_addr_sum, _ = adder(circuit, addr_base, delta8)
    service_address = _gated(circuit, accepted, svc_addr_sum)

    disk_delta20 = tuple(half if index == 2 else circuit.zero
                         for index in range(MEDIA_BITS))
    drum_delta20 = tuple(sector[index - 1] if index in (1, 2)
                         else circuit.zero for index in range(MEDIA_BITS))
    # Sector-mode media offsets are gated off in page mode for disk/drum.
    delta20 = _gated(circuit, page_bar, _mux_bus(
        circuit, fmt_drum, disk_delta20, drum_delta20, fmt_drum_bar))
    # Header service indices start at zero and do not use the half offset.
    svc_media_sum, _ = adder(circuit, media_base,
                             _gated(circuit, fmt_hdr_bar, delta20))
    service_media = _gated(circuit, accepted, svc_media_sum)

    disk_page_delta = _constant_bus(circuit, 8, MEDIA_BITS)
    disk_sector_delta = tuple(circuit.one if index == 3 else
                              half if index == 9 else circuit.zero
                              for index in range(MEDIA_BITS))
    drum_page_delta = _constant_bus(circuit, 8, MEDIA_BITS)
    drum_sector_delta = tuple(
        circuit.one if index == 3 else
        sector[index - 8] if index in (8, 9) else circuit.zero
        for index in range(MEDIA_BITS))
    data_delta = _mux_bus(circuit, fmt_drum,
                          _mux_bus(circuit, page, disk_sector_delta,
                                   disk_page_delta, page_bar),
                          _mux_bus(circuit, page, drum_sector_delta,
                                   drum_page_delta, page_bar), fmt_drum_bar)
    data_media_sum, _ = adder(circuit, media_base, data_delta)
    data_active = and2(circuit, accepted,
                       and2(circuit, no_data_bar, fmt_hdr_bar))
    data_media = _gated(circuit, data_active, data_media_sum)
    data_address = _gated(circuit, data_active, mem_addr)

    # Ready bit is raised only after a completed plan, never while pending.
    disk_ready = _mux_bus(circuit, chan0,
                          _constant_bus(circuit, CHANNEL3_FREE, MASK48.bit_length()),
                          _constant_bus(circuit, CHANNEL4_FREE, MASK48.bit_length()),
                          chan0_bar)
    drum_ready = _mux_bus(circuit, chan0,
                          _constant_bus(circuit, DRUM1_FREE, MASK48.bit_length()),
                          _constant_bus(circuit, DRUM2_FREE, MASK48.bit_length()),
                          chan0_bar)
    selected_ready = _mux_bus(circuit, fmt_drum, disk_ready, drum_ready,
                              fmt_drum_bar)
    pending = and2(circuit, accepted, not1(circuit, auto_run))
    completed = and2(circuit, accepted, auto_run)
    ready_after = completed
    ready_bit = _gated(circuit, ready_after, selected_ready)
    memory_write_callback = and2(circuit, accepted, read)
    memory_read_callback = and2(circuit, accepted, not1(circuit, read))

    circuit.output_bus("unit_index", unit[:3])
    circuit.output("channel_index", chan0)
    circuit.output_bus("service_count", service_count)
    circuit.output_bus("data_count", data_count)
    circuit.output_bus("words_planned", words_planned)
    circuit.output_bus("service_address", service_address)
    circuit.output_bus("data_address", data_address)
    circuit.output_bus("service_media", service_media)
    circuit.output_bus("data_media", data_media)
    circuit.output_bus("ready_bit", ready_bit)
    circuit.output_bus("raw_addr_echo", raw_addr)
    circuit.output_bus("raw_value_echo", raw_value)
    circuit.output_bus("raw_media_echo", raw_media)
    for name, wire in (
            ("fmt_disk", fmt_disk), ("fmt_drum", fmt_drum),
            ("fmt_header", fmt_header), ("format_unknown", format_unknown),
            ("channel_ok", channel_ok), ("channel_unknown", channel_unknown),
            ("disk_unit_ok", disk_unit_ok), ("drum_unit_ok", drum_unit_ok),
            ("unit_ok", unit_ok), ("unit_unknown", unit_unknown),
            ("route_disk", route_disk), ("route_drum", route_drum),
            ("route_header", route_header),
            ("route_unsupported", route_unsupported),
            ("accepted", accepted), ("refused", refused),
            ("media_refusal", media_refusal), ("busy_refusal", busy_refusal),
            ("read", read), ("service_only", service_only), ("page", page),
            ("half", half), ("pending", pending), ("completed", completed),
            ("ready_after", ready_after),
            ("memory_read_callback", memory_read_callback),
            ("memory_write_callback", memory_write_callback)):
        circuit.output(name, wire)
    return circuit


def resources(circuit=None):
    """Exact KR1554LA3 package allocation from a real fresh ``Circuit``."""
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


SCALAR_OUTPUTS = (
    "fmt_disk", "fmt_drum", "fmt_header", "format_unknown",
    "channel_ok", "channel_unknown", "disk_unit_ok", "drum_unit_ok",
    "unit_ok", "unit_unknown", "route_disk", "route_drum", "route_header",
    "route_unsupported", "accepted", "refused", "media_refusal",
    "busy_refusal", "read", "service_only", "page", "half", "pending",
    "completed", "ready_after", "memory_read_callback",
    "memory_write_callback", "channel_index",
)

BUS_OUTPUTS = (
    ("service_count", COUNT_BITS), ("data_count", COUNT_BITS),
    ("words_planned", WORD_COUNT_BITS), ("service_address", SERVICE_BITS),
    ("data_address", MEM_BITS), ("service_media", MEDIA_BITS),
    ("data_media", MEDIA_BITS), ("ready_bit", MASK48.bit_length()),
    ("raw_addr", MEM_BITS), ("raw_value", RAW_BITS),
    ("raw_media", MEDIA_BITS), ("unit_index", UNIT_BITS - 1),
)

CALL_FIELDS = (
    "refusal", "route", "format", "channel", "unit", "unit_index",
    "channel_index", "is_read", "service_count", "data_count",
    "words", "service_address", "data_address", "service_media",
    "data_media", "ready_bit", "pending", "completed", "ready_after",
    "memory_read_callback", "memory_write_callback", "raw_addr",
    "raw_value", "raw_media", "order",
)


def make_inputs(format="disk", channel=0, unit=0, page=True, is_read=True,
                service_only=False, half=0, sector=0, mem_addr=0,
                media_base=0, raw_addr=None, raw_value=0, raw_media=None,
                media_ok=True, pending_in=False, auto_run=True, levels=None):
    """Complete validated input map; ``levels`` may inject X/Z explicitly."""
    code = format_code(format)
    channel = _require_int("channel", channel, (1 << CHAN_BITS) - 1)
    unit = _require_int("unit", unit, (1 << UNIT_BITS) - 1)
    sector = _require_int("sector", sector, (1 << SECTOR_BITS) - 1)
    mem_addr = _require_int("mem_addr", mem_addr, MASK15)
    media_base = _require_int("media_base", media_base, MASK20)
    if raw_addr is None:
        raw_addr = mem_addr
    if raw_media is None:
        raw_media = media_base
    raw_addr = _require_int("raw_addr", raw_addr, MASK15)
    raw_value = _require_int("raw_value", raw_value, MASK50)
    raw_media = _require_int("raw_media", raw_media, MASK20)
    inputs = {}
    inputs.update(bus_inputs("fmt", FMT_BITS, code))
    inputs.update(bus_inputs("chan", CHAN_BITS, channel))
    inputs.update(bus_inputs("unit", UNIT_BITS, unit))
    inputs.update(bus_inputs("sector", SECTOR_BITS, sector))
    inputs.update(bus_inputs("mem_addr", MEM_BITS, mem_addr))
    inputs.update(bus_inputs("media_base", MEDIA_BITS, media_base))
    inputs.update(bus_inputs("raw_addr", MEM_BITS, raw_addr))
    inputs.update(bus_inputs("raw_value", RAW_BITS, raw_value))
    inputs.update(bus_inputs("raw_media", MEDIA_BITS, raw_media))
    for key, value in (
            ("page", page), ("read", is_read), ("service_only", service_only),
            ("half", half), ("media_ok", media_ok),
            ("pending_in", pending_in), ("auto_run", auto_run)):
        inputs[key] = _require_bit(key, value)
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
    """Convert deterministic outputs; X/Z raises instead of becoming 0."""
    decision = {key: _bit(outputs, key) for key in SCALAR_OUTPUTS}
    for key, width in BUS_OUTPUTS:
        port = key + "_echo" if key.startswith("raw_") else key
        decision[key] = bus_value(outputs, port, width)
    decision["format"] = format_name(
        decision["fmt_disk"] * 0 + decision["fmt_drum"] * 1
        + decision["fmt_header"] * 2 + decision["format_unknown"] * 3)
    decision["channel"] = decision["channel_index"]
    decision["unit"] = (decision["channel_index"]
                        if decision["format"] == "drum"
                        else decision["channel_index"] * 8
                        + decision["unit_index"])
    decision["route"] = next((kind for kind, key in (
        ("disk", "route_disk"), ("drum", "route_drum"),
        ("header", "route_header"),
        ("unsupported", "route_unsupported")) if decision[key]), "none")
    decision["refusal"] = next((kind for kind, key in (
        ("format_unknown", "format_unknown"),
        ("channel_unknown", "channel_unknown"),
        ("unit_unknown", "unit_unknown"),
        ("media_refusal", "media_refusal"),
        ("busy_refusal", "busy_refusal")) if decision[key]), "none")
    decision["is_read"] = decision["read"]
    decision["words"] = decision["words_planned"]
    decision["memory_address"] = decision["data_address"]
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


def _word(index):
    return ((index * 0x9E3779B1) ^ 0x5A5A) & MASK50


def _memory_word(address):
    return _word(address ^ 0x1234)


@lru_cache(maxsize=1)
def _disk_media():
    return tuple(_word(index) for index in range(2 * ZONE_WORDS))


@lru_cache(maxsize=1)
def _drum_media():
    return (0,) * (256 * ZONE_WORDS)


class _Ram:
    """Minimal raw-memory contract; records calls without host state."""

    def __init__(self):
        self.words = {}
        self.reads = []
        self.writes = []

    def read_raw(self, address):
        value = self.words.get(address, 0)
        self.reads.append((address, value))
        return value

    def write_raw(self, address, value):
        self.writes.append((address, value))
        self.words[address] = value


def expected_plan(format, channel, unit, page, is_read, service_only,
                  half, sector, zone, mem_addr):
    """Independent service/data plan from the source-backed channel formulas."""
    code = format_code(format)
    media_base = 0 if code == 2 else zone * ZONE_WORDS
    if code == 2:
        service_count = 4
        data_count = 0
        service_delta = 0
        data_delta = 0
        service_address = (24 if channel == 0 else 32) + half * 4
        ready_bit = CHANNEL3_FREE if channel == 0 else CHANNEL4_FREE
    elif code == 0:
        service_count = 8 if page else 4
        data_count = (1024 if page else 512) if not (is_read and service_only) else 0
        service_delta = 0 if page else half * 4
        data_delta = 8 if page else 8 + half * 512
        service_address = (24 if channel == 0 else 32) + (0 if page else half * 4)
        ready_bit = CHANNEL3_FREE if channel == 0 else CHANNEL4_FREE
    elif code == 1:
        service_count = 8 if page else 2
        data_count = (1024 if page else 256) if not (is_read and service_only) else 0
        service_delta = 0 if page else sector * 2
        data_delta = 8 if page else 8 + sector * 256
        service_address = ((8 if channel == 0 else 16)
                           + (0 if page else sector * 2))
        ready_bit = DRUM1_FREE if channel == 0 else DRUM2_FREE
    else:
        raise UnsupportedNetlistRequest("unknown transfer format")
    data_address = mem_addr if data_count else 0
    service_media = media_base + service_delta if service_count else 0
    data_media = media_base + data_delta if data_count else 0
    words = ([(service_address + index, service_media + index)
              for index in range(service_count)]
             + [(data_address + index, data_media + index)
                for index in range(data_count)])
    return {
        "format": FORMATS[code], "media_base": media_base,
        "service_count": service_count, "data_count": data_count,
        "words_planned": service_count + data_count,
        "service_address": service_address, "data_address": data_address,
        "service_media": service_media, "data_media": data_media,
        "ready_bit": ready_bit, "words": words,
    }


def _disk_setup_command(mem_addr, page, is_read, service_only):
    command = ENGINE.PAGE_MODE if page else 0
    if is_read:
        command |= ENGINE.READ_OPERATION
    if service_only:
        command |= ENGINE.SYSTEM_DATA_ONLY
    command |= ((mem_addr >> (10 if page else 9)) & 0x1F) << (12 if page else 11)
    command |= ((mem_addr >> 15) & 0xF) << 23
    return command


def _drum_command(zone, sector, page, is_read, service_only, mem_addr):
    command = ENGINE.PAGE_MODE if page else 0
    if is_read:
        command |= ENGINE.READ_OPERATION
    if service_only:
        command |= ENGINE.SYSTEM_DATA_ONLY
    command |= (zone & 0x3FF) << 2
    if page:
        command |= ((mem_addr >> 10) & 0x1F) << 12
    else:
        command |= sector & 3
        command |= ((mem_addr >> 8) & 0x7F) << 10
    command |= ((mem_addr >> 15) & 0xF) << 23
    return command


class UvuTransferNetlist:
    """Observe-only cross-check of the УВУ transfer decision network."""

    def __init__(self, circuit=None):
        self.circuit = build_circuit() if circuit is None else circuit
        self._contract = self._contract_view()
        self.reset()

    @staticmethod
    def _contract_view():
        engine = ENGINE.UvuTransferEngine()
        contract = {
            "schema": SCHEMA,
            "block": BLOCK,
            "engine": "uvu_transfer.UvuTransferEngine",
            "formats": list(FORMATS),
            "engine_kinds": list(KINDS),
            "channels": list(CHANNELS),
            "disk_units": [DISK_UNITS[0], DISK_UNITS[-1]],
            "drum_controllers": list(DRUM_CONTROLLERS),
            "zone_words": ZONE_WORDS,
            "memory_address_bits": MEM_BITS,
            "memory_value_bits": RAW_BITS,
            "ready_bits": {
                "channel3": CHANNEL3_FREE, "channel4": CHANNEL4_FREE,
                "drum1": DRUM1_FREE, "drum2": DRUM2_FREE,
            },
            "timing_status": TIMING_STATUS,
            "host_services": HOST_SERVICES,
            "state_owner": "canonical UvuTransferEngine",
            "fresh_pending": engine.pending,
            "fresh_status": engine.status(),
        }
        if ZONE_WORDS != 1032 or MEM_BITS != 15 or RAW_BITS != 50:
            raise AssertionError("Canonical word/address contract diverged")
        if engine.pending != 0 or engine.interrupt_bits != 0:
            raise AssertionError("Fresh engine is not quiet")
        if set(FORMATS) != {"disk", "drum", "header"}:
            raise AssertionError("Transfer format set diverged")
        return contract

    def reset(self):
        """Clear observations only; the graph and canonical state stay put."""
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._outcomes = {key: 0 for key in (
            "disk", "drum", "header", "unsupported", "refusal")}
        self._callbacks = []
        return self

    def resources(self):
        return resources(self.circuit)

    def probe(self, **kwargs):
        """Evaluate this instance's graph; cross-checks can bias the result."""
        return probe(circuit=self.circuit, **kwargs)

    def _record(self, case, kind, expected, observed, fields=CALL_FIELDS):
        route = observed.get("route", "none")
        self._outcomes[route] = self._outcomes.get(route, 0) + 1
        if observed.get("refusal", "none") != "none":
            self._outcomes["refusal"] += 1
        compared = {}
        matched = True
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
            "case": case, "kind": kind, "route": route,
            "refusal": observed.get("refusal", "none"),
            "fields": compared, "matched": matched,
        }
        self._cases.append(record)
        return record

    def compare_transfer(self, case=None, format="disk", channel=0, unit=0,
                         page=True, is_read=True, service_only=False,
                         half=0, sector=0, zone=0, mem_addr=0,
                         media="attached", read_only=None, auto_run=True,
                         pending_in=False):
        """Run one private canonical transfer and compare its decision."""
        code = format_code(format)
        if code >= len(FORMATS):
            raise UnsupportedNetlistRequest("unknown transfer format")
        channel = _require_int("channel", channel, 1)
        unit = _require_int("unit", unit, 15)
        sector = _require_int("sector", sector, 3)
        zone = _require_int("zone", zone, 0x3FF)
        mem_addr = _require_int("mem_addr", mem_addr, MASK15)
        page = _require_bit("page", page)
        is_read = _require_bit("read", is_read)
        # A track-header read is always to memory, whatever the caller's
        # read/write flag says; the canonical read_track_header ignores it.
        effective_read = 1 if code == 2 else is_read
        service_only = _require_bit("service_only", service_only)
        half = _require_bit("half", half)
        auto_run = _require_bit("auto_run", auto_run)
        pending_in = _require_bit("pending_in", pending_in)
        if media not in ("attached", "missing"):
            raise UnsupportedNetlistRequest(f"unknown media target: {media!r}")
        if code in (0, 2) and unit >> 3 != channel:
            raise UnsupportedNetlistRequest(
                f"disk unit {unit} is not on channel {channel}")
        if code == 1 and unit != channel:
            raise UnsupportedNetlistRequest(
                f"drum unit {unit} is not controller {channel}")
        if read_only is None:
            read_only = not is_read
        read_only = _require_bit("read_only", read_only)
        if code == 2:
            # The header plan always uses media indices 0..3.
            zone = 0
        plan = expected_plan(code, channel, unit, page, effective_read,
                             service_only, half, sector, zone, mem_addr)
        attached = media == "attached"
        zone_ok = (zone < 256) if code == 1 else (zone < 2)
        media_ok = int(attached and zone_ok
                       and (effective_read or not read_only))

        ram = _Ram()
        engine = ENGINE.UvuTransferEngine(read_memory=ram.read_raw,
                                          write_memory=ram.write_raw)
        source = None
        if attached:
            if code == 1:
                source = list(_drum_media())
            elif code == 2:
                source = list(_disk_media())
            else:
                source = list(_disk_media())
            if media_ok and effective_read:
                for _, media_index in plan["words"]:
                    source[media_index] = _word(media_index)
            else:
                for memory_address, _ in plan["words"]:
                    ram.words[memory_address] = _memory_word(memory_address)

        error = "none"
        if code == 0:
            if attached:
                engine.attach_disk(unit, source, read_only=bool(read_only))
            setup = _disk_setup_command(mem_addr, page, is_read, service_only)
            begin = 0x800 | (zone << 1) | half
            if pending_in:
                engine.setup_disk(channel, setup)
                engine.control_disk(channel, 0x400 | (1 << (unit % 8)))
                engine.control_disk(channel, begin)
                error = "busy_refusal"
                try:
                    engine.setup_disk(channel, setup)
                except ENGINE.TransferError:
                    pass
                else:
                    raise AssertionError("busy disk channel was not refused")
            else:
                engine.setup_disk(channel, setup)
                engine.control_disk(channel, 0x400 | (1 << (unit % 8)))
                if not engine.control_disk(channel, begin):
                    error = "media_refusal"
        elif code == 1:
            command = _drum_command(zone, sector, page, is_read,
                                    service_only, mem_addr)
            if attached:
                engine.attach_drum(channel, source, read_only=bool(read_only))
            if pending_in:
                engine.transfer_drum(channel, command)
                error = "busy_refusal"
                try:
                    engine.transfer_drum(channel, command)
                except ENGINE.TransferError:
                    pass
                else:
                    raise AssertionError("busy drum controller was not refused")
            elif not engine.transfer_drum(channel, command):
                error = "media_refusal"
        else:
            if attached:
                engine.attach_disk(unit, source, read_only=True)
            engine.control_disk(channel, 0x400 | (1 << (unit % 8)))
            engine.channels[channel].zone = zone
            engine.channels[channel].half = half
            if pending_in:
                engine.read_track_header(channel)
                error = "busy_refusal"
                try:
                    engine.control_disk(channel, 7)
                except ENGINE.TransferError:
                    pass
                else:
                    raise AssertionError("busy header channel was not refused")
            elif not engine.read_track_header(channel):
                error = "media_refusal"

        steps = []
        if error == "none":
            limit = plan["words_planned"] + 1
            for _ in range(limit if auto_run else 1):
                step = engine.step()
                if step is None:
                    break
                steps.append(step)
            if auto_run and len(steps) != plan["words_planned"]:
                raise AssertionError("canonical plan length diverged")
        observed_steps = [(step.memory_address, step.media_index)
                          for step in steps]
        order_ok = int(error == "none" and observed_steps == plan["words"])
        for address, value in ram.reads:
            self._callbacks.append({"case": case or FORMATS[code],
                                    "kind": "read", "address": address,
                                    "value": value})
        for address, value in ram.writes:
            self._callbacks.append({"case": case or FORMATS[code],
                                    "kind": "write", "address": address,
                                    "value": value})
        first = steps[0] if steps else None
        raw_addr = first.memory_address if first else 0
        raw_media = first.media_index if first else 0
        if first is None:
            raw_value = 0
        elif effective_read:
            raw_value = ram.writes[0][1]
        else:
            raw_value = ram.reads[0][1]
        raw_addr = _require_int("raw_addr", raw_addr, MASK15)
        raw_media = _require_int("raw_media", raw_media, MASK20)
        raw_value = _require_int("raw_value", raw_value, MASK50)

        decision = self.probe(
            format=code, channel=channel, unit=unit, page=page,
            is_read=effective_read, service_only=service_only, half=half,
            sector=sector, mem_addr=mem_addr, media_base=plan["media_base"],
            raw_addr=raw_addr, raw_value=raw_value, raw_media=raw_media,
            media_ok=media_ok, pending_in=pending_in, auto_run=auto_run)
        if error == "none":
            accepted = 1
            status = engine.status()
            completed = int(auto_run)
            ready_bit = plan["ready_bit"] if completed else 0
            pending = status["pending"]
        else:
            accepted = 0
            ready_bit = 0
            pending = 0
            completed = 0
        expected = {
            "refusal": error, "route": FORMATS[code], "format": FORMATS[code],
            "channel": channel, "unit": unit, "unit_index": unit % 8,
            "channel_index": channel, "is_read": effective_read,
            "service_count": plan["service_count"] if accepted else 0,
            "data_count": plan["data_count"] if accepted else 0,
            "words": plan["words_planned"] if accepted else 0,
            "service_address": plan["service_address"] if accepted else 0,
            "data_address": plan["data_address"] if accepted else 0,
            "service_media": plan["service_media"] if accepted else 0,
            "data_media": plan["data_media"] if accepted else 0,
            "ready_bit": ready_bit, "pending": pending,
            "completed": completed, "ready_after": completed,
            "memory_read_callback": int(accepted and not effective_read),
            "memory_write_callback": int(accepted and effective_read),
            "raw_addr": raw_addr, "raw_value": raw_value,
            "raw_media": raw_media, "order": order_ok,
        }
        observed = dict(decision, order=order_ok)
        case = case or f"{FORMATS[code]}:{channel}:{unit}:{zone}"
        result = self._record(case, "transfer", expected, observed)
        result.update({
            "format": FORMATS[code], "channel": channel, "unit": unit,
            "zone": zone, "mem_addr": mem_addr, "page": page,
            "is_read": bool(effective_read), "service_only": bool(service_only),
            "auto_run": bool(auto_run),
            "expected": copy.deepcopy(expected),
            "observed_steps": list(observed_steps),
            "error": error,
        })
        return result

    def compare_unknown_format(self, name):
        """An uncatalogued format is refused by the graph, not skipped."""
        try:
            code = format_code(name)
        except (TypeError, ValueError, UnsupportedNetlistRequest) as exc:
            netlist_refusal = type(exc).__name__
        else:
            netlist_refusal = "none" if code < len(FORMATS) else "format_unknown"
        matched = netlist_refusal != "none"
        self._compared += 1
        self._outcomes["refusal"] += 1
        if not matched:
            self._mismatches.append({
                "case": f"format:{name}", "kind": "explicit-refusal",
                "field": "refusal", "expected": "refusal",
                "observed": netlist_refusal,
            })
        record = {
            "case": f"format:{name}", "kind": "explicit-refusal",
            "name": name, "netlist_refusal": netlist_refusal,
            "canonical_kinds": list(KINDS), "matched": matched,
        }
        self._cases.append(record)
        return record

    def compare_unknown_channel(self, channel):
        """Channel 2/3 has no controller in the canonical engine."""
        channel = _require_int("channel", channel, 3)
        decision = self.probe(channel=channel)
        netlist_refusal = decision["refusal"]
        engine = ENGINE.UvuTransferEngine()
        canonical_refusal = "none"
        if channel not in CHANNELS:
            try:
                engine.transfer_drum(channel, 0)
            except IndexError as exc:
                canonical_refusal = type(exc).__name__
        expected = {"refusal": "channel_unknown", "accepted": 0,
                    "channel": channel if channel in CHANNELS else channel & 1}
        observed = {"refusal": netlist_refusal,
                    "accepted": decision["accepted"],
                    "channel": decision["channel_index"]}
        record = self._record(f"channel:{channel}", "explicit-refusal",
                              expected, observed,
                              ("refusal", "accepted", "channel"))
        record.update({"canonical_refusal": canonical_refusal,
                       "matched": record["matched"] and canonical_refusal == "IndexError"})
        if not record["matched"]:
            self._mismatches.append({
                "case": f"channel:{channel}", "kind": "explicit-refusal",
                "field": "canonical_refusal", "expected": "IndexError",
                "observed": canonical_refusal,
            })
        return record

    def compare_unknown_unit(self, unit, channel=0, format="disk"):
        """Unknown or unaddressable units are refused on both sides."""
        code = format_code(format)
        # Allow out-of-range units here: the refusals themselves are the test.
        unit = _require_int("unit", unit, 0xFF)
        try:
            decision = self.probe(format=code, channel=channel, unit=unit)
            netlist_refusal = decision["refusal"]
        except (TypeError, ValueError, UnsupportedNetlistRequest) as exc:
            decision = None
            netlist_refusal = type(exc).__name__
        engine = ENGINE.UvuTransferEngine()
        if unit >= 16:
            canonical_refusal = "none"
            try:
                engine.attach_disk(unit, _disk_media())
            except IndexError as exc:
                canonical_refusal = type(exc).__name__
            expected_refusal = "ValueError"
        elif code in (0, 2) and unit >> 3 != channel:
            engine.control_disk(channel, 0x400 | (1 << (unit % 8)))
            selected = engine.channels[channel].unit
            canonical_refusal = "unaddressable-unit"
            if selected == unit:
                canonical_refusal = "none"
            expected_refusal = "unit_unknown"
        elif code == 1 and unit not in DRUM_CONTROLLERS:
            canonical_refusal = "unaddressable-unit"
            expected_refusal = "unit_unknown"
        else:
            canonical_refusal = "none"
            expected_refusal = "unit_unknown"
        matched = (netlist_refusal == expected_refusal
                   and canonical_refusal != "none")
        self._compared += 1
        self._outcomes["refusal"] += 1
        if not matched:
            self._mismatches.append({
                "case": f"unit:{unit}", "kind": "explicit-refusal",
                "field": "refusal", "expected": expected_refusal,
                "observed": f"{netlist_refusal}/{canonical_refusal}",
            })
        record = {
            "case": f"unit:{unit}", "kind": "explicit-refusal",
            "format": FORMATS[code] if code < len(FORMATS) else "unknown",
            "channel": channel, "unit": unit,
            "netlist_refusal": netlist_refusal,
            "canonical_refusal": canonical_refusal,
            "matched": matched,
        }
        self._cases.append(record)
        return record

    def compare_reset(self):
        """Fresh canonical state and a refused netlist request agree at reset."""
        engine = ENGINE.UvuTransferEngine()
        status = engine.status()
        decision = self.probe(media_ok=0, auto_run=False)
        expected = {
            "refusal": "media_refusal", "accepted": 0, "pending": 0,
            "completed": 0, "ready_bit": 0, "words": 0,
            "canonical_pending": status["pending"],
            "canonical_ready": engine.interrupt_bits,
            "canonical_disk_transfers": status["completed_transfers"],
            "canonical_drum_transfers": status["completed_drum_transfers"],
            "canonical_header_reads": status["completed_header_reads"],
        }
        observed = {
            "refusal": decision["refusal"], "accepted": decision["accepted"],
            "pending": decision["pending"], "completed": decision["completed"],
            "ready_bit": decision["ready_bit"], "words": decision["words"],
            "canonical_pending": status["pending"],
            "canonical_ready": engine.interrupt_bits,
            "canonical_disk_transfers": status["completed_transfers"],
            "canonical_drum_transfers": status["completed_drum_transfers"],
            "canonical_header_reads": status["completed_header_reads"],
        }
        record = self._record("reset", "reset", expected, observed,
                              tuple(expected))
        return record

    def compare_directed(self):
        """Source-backed directed transfers, boundaries and refusals."""
        cases = (
            dict(case="disk-page-read", format="disk", channel=0, unit=0,
                 page=True, zone=1, mem_addr=1024),
            dict(case="disk-page-write", format="disk", channel=1, unit=15,
                 page=True, is_read=False, read_only=False, zone=0,
                 mem_addr=2048),
            dict(case="disk-sector-read-half", format="disk", channel=0,
                 unit=3, page=False, half=1, zone=1, mem_addr=1024),
            dict(case="disk-sector-write", format="disk", channel=1, unit=8,
                 page=False, is_read=False, read_only=False, zone=0,
                 mem_addr=2048),
            dict(case="disk-service-only", format="disk", channel=0, unit=0,
                 page=True, service_only=True, zone=0, mem_addr=0),
            dict(case="disk-boundary-address", format="disk", channel=0,
                 unit=7, page=True, zone=0, mem_addr=31744),
            dict(case="drum-page-read", format="drum", channel=0, unit=0,
                 page=True, zone=2, mem_addr=1024),
            dict(case="drum-page-write", format="drum", channel=1, unit=1,
                 page=True, is_read=False, read_only=False, zone=0,
                 mem_addr=4096),
            dict(case="drum-sector-read", format="drum", channel=0, unit=0,
                 page=False, sector=2, zone=1, mem_addr=1024),
            dict(case="drum-sector-write", format="drum", channel=1, unit=1,
                 page=False, sector=3, is_read=False, read_only=False, zone=3,
                 mem_addr=2048),
            dict(case="drum-service-only", format="drum", channel=0, unit=0,
                 page=False, sector=1, service_only=True, zone=1, mem_addr=0),
            dict(case="drum-boundary-zone", format="drum", channel=1, unit=1,
                 page=True, zone=255, mem_addr=1024),
            dict(case="header-half", format="header", channel=0, unit=0,
                 half=1),
            dict(case="header-channel-one", format="header", channel=1,
                 unit=8, half=0),
            dict(case="pending-disk", format="disk", channel=0, unit=0,
                 page=True, zone=1, mem_addr=1024, auto_run=False),
            dict(case="pending-drum", format="drum", channel=1, unit=1,
                 page=False, sector=1, zone=1, mem_addr=0, auto_run=False),
            dict(case="busy-disk", format="disk", channel=0, unit=0,
                 page=True, zone=1, mem_addr=1024, pending_in=True),
            dict(case="busy-drum", format="drum", channel=1, unit=1,
                 page=True, zone=1, mem_addr=1024, pending_in=True),
            dict(case="missing-disk", format="disk", channel=0, unit=0,
                 page=True, zone=0, mem_addr=0, media="missing"),
            dict(case="missing-drum", format="drum", channel=0, unit=0,
                 page=True, zone=0, mem_addr=0, media="missing"),
            dict(case="read-only-disk-write", format="disk", channel=1,
                 unit=8, page=True, is_read=False, zone=0, mem_addr=1024,
                 read_only=True),
            dict(case="read-only-drum-write", format="drum", channel=0,
                 unit=0, page=True, is_read=False, zone=0, mem_addr=1024,
                 read_only=True),
            dict(case="disk-zone-out-of-range", format="disk", channel=0,
                 unit=0, page=True, zone=2, mem_addr=0),
        )
        records = [self.compare_transfer(**case) for case in cases]
        records.extend((
            self.compare_unknown_format("tape"),
            self.compare_unknown_format("host"),
            self.compare_unknown_channel(2),
            self.compare_unknown_channel(3),
            self.compare_unknown_unit(16),
            self.compare_unknown_unit(15, channel=0, format="disk"),
            self.compare_unknown_unit(2, channel=1, format="drum"),
        ))
        return records

    def compare_boundaries(self):
        """Unit/channel splits, sector/page switches and address edges."""
        records = []
        for channel in CHANNELS:
            for half_unit in (0, 7):
                unit = channel * 8 + half_unit
                records.append(self.compare_transfer(
                    case=f"disk-unit-{unit}", format="disk",
                    channel=channel, unit=unit, page=True, zone=0,
                    mem_addr=1024))
        for channel in DRUM_CONTROLLERS:
            for page in (0, 1):
                for sector in ((0, 3) if not page else (0,)):
                    records.append(self.compare_transfer(
                        case=f"drum-{channel}-{page}-{sector}",
                        format="drum", channel=channel, unit=channel,
                        page=bool(page), sector=sector, zone=1,
                        mem_addr=1024))
        for mem_addr in (0, 512, 1024, 31744):
            records.append(self.compare_transfer(
                case=f"address-{mem_addr}", format="disk", channel=0,
                unit=0, page=mem_addr in (0, 1024, 31744), zone=0,
                mem_addr=mem_addr))
        for is_read in (0, 1):
            for service_only in (0, 1):
                records.append(self.compare_transfer(
                    case=f"direction-{is_read}-{service_only}",
                    format="drum", channel=0, unit=0, page=False,
                    sector=1, zone=1, mem_addr=1024,
                    is_read=bool(is_read), service_only=bool(service_only)))
        return records

    def compare_pseudorandom(self, samples=20, seed=0x55550):
        """Deterministic pseudorandom requests on private canonical engines."""
        rng = random.Random(seed)
        records = []
        for index in range(samples):
            channel = rng.choice(CHANNELS)
            code = rng.randrange(len(FORMATS))
            page = bool(rng.getrandbits(1))
            is_read = bool(rng.getrandbits(1))
            service_only = bool(rng.getrandbits(1))
            half = rng.randrange(2)
            sector = rng.randrange(4)
            zone = rng.choice((0, 1, 2, 255))
            mem_addr = rng.choice((0, 512, 1024, 2048, 31744))
            if code == 2:
                zone, sector, page = 0, 0, True
                mem_addr = 0
            elif code == 1:
                zone = rng.choice((0, 1, 2, 255))
            else:
                zone = rng.randrange(2)
            unit = channel if code == 1 else channel * 8 + rng.randrange(8)
            records.append(self.compare_transfer(
                case=f"random-{index}", format=FORMATS[code],
                channel=channel, unit=unit, page=page, is_read=is_read,
                service_only=service_only, half=half, sector=sector,
                zone=zone, mem_addr=mem_addr,
                auto_run=bool(rng.getrandbits(1))))
        return records

    def verify(self):
        """Run directed, boundary, pseudorandom and reset sweeps."""
        self.compare_directed()
        self.compare_boundaries()
        self.compare_pseudorandom()
        self.compare_reset()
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
            "state_owner": "canonical UvuTransferEngine",
            "guest_handler": "not executed",
            "host_services": HOST_SERVICES,
            "scope": ("observe/reference NAND network of УВУ service/data "
                      "word planning; no second executor"),
            "callback_contract": {
                "address_bits": MEM_BITS,
                "value_bits": RAW_BITS,
                "observed_calls": len(self._callbacks),
                "addresses_in_range": all(
                    0 <= item["address"] <= MASK15 for item in self._callbacks),
                "values_in_range": all(
                    0 <= item["value"] <= MASK50 for item in self._callbacks),
            },
            "cross_check": copy.deepcopy(self._contract),
            "sources": [
                "chips/uvu_transfer.py (canonical engine and channel plans)",
                "chips/uvu_block.py (ready/free bit contract)",
                "chips/netlist.py (real NAND2 Circuit and resources)",
            ],
        }

    def export(self, path):
        """Deterministic, create-only JSON export; never overwrites."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {"schema": SCHEMA, "report": self.report(),
                    "netlist": self.circuit.export()}
        text = json.dumps(document, ensure_ascii=False, indent=2,
                          sort_keys=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
        return path


def report():
    return UvuTransferNetlist().report()


def verify():
    return UvuTransferNetlist().verify()


def export(path):
    return UvuTransferNetlist().export(path)


def main():
    print(json.dumps(verify(), indent=2, sort_keys=True))


__all__ = [
    "ASSUMPTIONS", "BLOCK", "CALL_FIELDS", "CHANNEL3_FREE", "CHANNEL4_FREE",
    "CHANNELS", "DISK_UNITS", "DRUM1_FREE", "DRUM2_FREE", "DRUM_CONTROLLERS",
    "FORMATS", "HOST_SERVICES", "MASK15", "MASK48", "MASK50", "PART",
    "SCHEMA", "SECTIONS_PER_PACKAGE", "TIMING_STATUS", "UNMODELLED",
    "UvuTransferNetlist", "UvuTransferNetlistError",
    "UnsupportedNetlistRequest", "build_circuit", "expected_plan",
    "export", "format_code", "format_name", "make_inputs", "probe",
    "read_decision", "report", "resources", "verify",
]


if __name__ == "__main__":
    main()
