"""Explicit NAND classification of the hosted hardware-extracode boundary.

This module is a standalone reference/observe netlist.  It does not install
itself in ``BlockMachine``, does not call ``block_io``/``dubna``/``drum`` and
never opens a host file.  The only executor contracts cross-checked here are
:mod:`hardware_io_path`, :mod:`hardware_io_profile` and :mod:`uvu_block`.

The network classifies one extracode name plus the E70 control word that the
hardware path would read through the machine's raw memory callbacks:

* ``*70`` routes to ``disk`` for E70 units 24..39 and to ``drum`` for units
  0..1.  Every other unit, and the C# ``physIo``/``MapDrumToDisk`` policy,
  is an explicit unsupported route rather than a silent skip.
* ``*74`` is the ABI halt signal; no device or host service is involved.
* ``*64``, ``*50``, ``*61``, ``*51``..``*56``, ``*63``, ``*65``, ``*67``,
  ``*71``..``*73``, ``*75`` and ``*76`` are explicitly unsupported, as is any
  other name that is not ``*70``/``*74``.

The E70 control word is selected inside the netlist from ``eff`` (the ABI
effective address, written to M14 by the processor; C# calls the same cell
M16): ``eff == 0`` selects accumulator A, otherwise the 48-bit word is read
raw from M[eff].  The observed M14 cell is a separate input; a divergence from
the ABI argument is recorded as a mismatch and is never silently resolved.

Resource counts come from the real ``netlist.Circuit``.  There is no timing
claim: ``timing_status`` is ``unknown`` and ``verified`` is ``False``.
"""
from __future__ import annotations

import copy
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import hardware_io_path as PATH  # noqa: E402
import hardware_io_profile as PROFILE  # noqa: E402
import uvu_block as UVU  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, bus_value, mux2, not1, or2, xor2,
)

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1
MASK50 = (1 << 50) - 1

OP_BITS = 6
EFF_BITS = 15
CTRL_BITS = 48

# UvuBlock.DRUM_UNITS is the source-backed drum/host split (unit 24), and the
# profile has sixteen attached disk images: E70 units 24..39.
DISK_BASE = UVU.DRUM_UNITS
DISK_LIMIT = DISK_BASE + 16
DRUM_CONTROLLERS = (0, 1)
MAPPED_DRUM_UNIT = UVU.MAPPED_DRUM_UNIT

SCHEMA = "besm6-extracode-decode-netlist-v1"
BLOCK = "extracode.decode.hardware"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"
HOST_SERVICES = (
    "none: BlockIo/DubnaIO, host files, mounts and tape are not imported "
    "or called"
)

SUPPORTED_NAMES = ("*70", "*74")

ASSUMPTIONS = (
    "Observe-only reference: the netlist classifies the hardware-extracode "
    "boundary but does not execute a transfer, halt the machine or replace "
    "the canonical HardwareIoPath/BlockMachine path.",
    "The extracode name is a 6-bit octal opcode; an out-of-range name is an "
    "explicit argument error, never a silent unsupported success.",
    "The *70 control word address is the ABI eff argument written to M14 "
    "(C# M16 == register 14); eff == 0 selects A and a nonzero eff selects "
    "the raw 48-bit word at M[eff].",
    "The observed M14 cell is a separate netlist input.  A cell that differs "
    "from the ABI eff is recorded as an m14_abi mismatch; the ABI value "
    "remains the authority for control-word selection.",
    "Disk units 24..39 map to engine units 0..15 and only drum units 0 and 1 "
    "are attached; this is adapter/profile policy, not a hardware passport.",
    "physIo with unit >= 17 is the C# MapDrumToDisk policy and is rejected "
    "explicitly rather than treated as a disk or drum route.",
    "Unsupported hosted math/print/terminal/system services keep their "
    "canonical refusal reason; no console, printer, tape or host computation "
    "is substituted for them.",
    "All gates are zero-delay NAND2 sections; only functional four-NAND "
    "package allocation is reported.",
)

UNMODELLED = (
    "BlockIo, DubnaIO, S7 boot integration and the hosted service table",
    "host disk/tape files, volume mounts and guest device drivers",
    "guest OS extracode/interrupt handler and vector entry",
    "hosted math, print, terminal, panel-switch and OS-query results",
    "tape images, E57 protocol and physical media geometry",
    "disk head seek (E70 bit 40), DMA/memory arbitration and refresh",
    "disk units 40..55, drum units 2..23 and unattached media",
    "asynchronous completion delay, interrupt latency and electrical timing",
    "pinout, power, fan-out limits and board-qualified BOM",
)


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


NETLIST_KEYS = (
    "control_from_a", "control_from_mem", "m14_match",
    *(_name_port(name) for name in ALL_NAMES),
    "op_supported", "op_unsupported",
    "unit_lt_24", "unit_lt_17", "unit_lt_40",
    "disk_unit", "drum_unit", "drum_controller",
    "mapped_disk", "disk_ok", "drum_ok", "unit_ok", "unit_unsupported",
    "read", "phys_io", "sect_io", "raw_sect", "raw_valid",
    "route_disk", "route_drum", "route_halt", "route_unsupported",
)

# UvuBlock output -> this netlist's output.  ``disk_path`` is UvuBlock's name
# for the physIo/MapDrumToDisk rejection, called ``mapped_disk`` here.
UVU_TO_NETLIST = {
    "unit_lt_24": "unit_lt_24",
    "unit_lt_17": "unit_lt_17",
    "disk_path": "mapped_disk",
    "read": "read",
    "phys_io": "phys_io",
    "sect_io": "sect_io",
    "raw_sect": "raw_sect",
    "raw_valid": "raw_valid",
}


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
    level = list(wires)
    if not level:
        return circuit.zero
    while len(level) > 1:
        level = [
            or2(circuit, level[index], level[index + 1])
            if index + 1 < len(level) else level[index]
            for index in range(0, len(level), 2)
        ]
    return level[0]


def _bit_equal(circuit, left, right):
    return not1(circuit, xor2(circuit, left, right))


def build_circuit():
    """Build a fresh, acyclic NAND circuit for extracode classification."""
    circuit = Circuit("besm6-extracode-decode")
    op = circuit.input_bus("op", OP_BITS)
    eff = circuit.input_bus("eff", EFF_BITS)
    m14 = circuit.input_bus("m14", EFF_BITS)
    a = circuit.input_bus("a", CTRL_BITS)
    mem = circuit.input_bus("mem", CTRL_BITS)

    # ABI control-word fixation: eff == 0 -> A, otherwise raw M[eff].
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
        _bit_equal(circuit, eff[index], m14[index])
        for index in range(EFF_BITS)
    ))
    circuit.output("m14_match", m14_match)

    # Explicit equality nets for every supported and explicitly unsupported
    # extracode.  Any other opcode is caught by the aggregate refusal.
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

    # E70 unit field (source-backed shift/mask from UvuBlock).
    unit = tuple(
        control[UVU.E70_UNIT_SHIFT + index]
        for index in range(UVU.E70_UNIT_MASK.bit_length())
    )
    b0, b1, b2, b3, b4, b5 = unit
    lt24 = and2(circuit, not1(circuit, b5),
                or2(circuit, not1(circuit, b4), not1(circuit, b3)))
    lower4 = or2(circuit, or2(circuit, b3, b2), or2(circuit, b1, b0))
    lt17 = and2(
        circuit, not1(circuit, b5),
        not1(circuit, and2(circuit, b4, lower4)),
    )
    lt40 = or2(circuit, not1(circuit, b5),
               and2(circuit, not1(circuit, b4), not1(circuit, b3)))
    disk_unit = and2(circuit, not1(circuit, lt24), lt40)
    drum_unit = _and_tree(circuit, tuple(
        not1(circuit, bit) for bit in (b5, b4, b3, b2, b1)
    ))
    phys_io = control[UVU.E70_PHYS_IO_BIT]
    mapped_disk = and2(circuit, phys_io, not1(circuit, lt17))
    disk_ok = and2(circuit, disk_unit, not1(circuit, mapped_disk))
    drum_ok = and2(circuit, drum_unit, not1(circuit, mapped_disk))
    unit_ok = or2(circuit, disk_ok, drum_ok)
    unit_unsupported = not1(circuit, unit_ok)

    read = control[UVU.E70_READ_BIT]
    sect_io = control[UVU.E70_SECT_IO_BIT]
    raw_sect = control[UVU.E70_RAW_SECT_BIT]
    raw_valid = and2(circuit, raw_sect, sect_io)
    for name, wire in (
        ("unit_lt_24", lt24), ("unit_lt_17", lt17), ("unit_lt_40", lt40),
        ("disk_unit", disk_unit), ("drum_unit", drum_unit),
        ("drum_controller", b0), ("mapped_disk", mapped_disk),
        ("disk_ok", disk_ok), ("drum_ok", drum_ok), ("unit_ok", unit_ok),
        ("unit_unsupported", unit_unsupported),
        ("read", read), ("phys_io", phys_io), ("sect_io", sect_io),
        ("raw_sect", raw_sect), ("raw_valid", raw_valid),
    ):
        circuit.output(name, wire)

    # One-hot route signals; unsupported includes unknown opcodes and every
    # E70 word the canonical path refuses before a transfer can be scheduled.
    circuit.output("route_disk", and2(circuit, e70, disk_ok))
    circuit.output("route_drum", and2(circuit, e70, drum_ok))
    circuit.output("route_halt", e74)
    circuit.output("route_unsupported", or2(
        circuit, and2(circuit, e70, unit_unsupported), op_unsupported))
    return circuit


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


def inputs_for(name, eff=0, a=0, memory_word=0, m14=None):
    """Build the complete raw input map for one circuit evaluation."""
    if m14 is None:
        m14 = eff
    inputs = {}
    inputs.update(bus_inputs("op", OP_BITS, opcode(name)))
    inputs.update(bus_inputs("eff", EFF_BITS, eff))
    inputs.update(bus_inputs("m14", EFF_BITS, m14))
    inputs.update(bus_inputs("a", CTRL_BITS, a))
    inputs.update(bus_inputs("mem", CTRL_BITS, memory_word))
    return inputs


def e70_control(unit, *, zone=0, is_read=True, phys_io=False, sect_io=False,
                page=0):
    """Build a source-backed E70 control word for classification vectors."""
    if not 0 <= unit <= UVU.E70_UNIT_MASK:
        raise ValueError("E70 unit must fit six bits")
    control = ((unit & UVU.E70_UNIT_MASK) << UVU.E70_UNIT_SHIFT)
    control |= (zone & 0xFFF)
    control |= ((page & 0x1F) << UVU.E70_MEM_PAGE_SHIFT)
    if is_read:
        control |= 1 << UVU.E70_READ_BIT
    if phys_io:
        control |= 1 << UVU.E70_PHYS_IO_BIT
    if sect_io:
        control |= 1 << UVU.E70_SECT_IO_BIT
    return control


def _bit(outputs, name):
    value = outputs[name]
    if value not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"Output {name} is not deterministic: {value!r}")
    return 1 if value is Logic.ONE else 0


def _field(value, bits, label):
    if type(value) is not int or not 0 <= value < (1 << bits):
        raise ValueError(f"{label} must fit {bits} bits: {value!r}")
    return value


def _control_word(value, label):
    if type(value) is not int or not 0 <= value <= MASK50:
        raise ValueError(f"{label} must be a 48/50-bit word: {value!r}")
    return value & MASK48


class ExtracodeDecodeNetlist:
    """Compare the NAND classification with the canonical hardware contracts.

    The object owns no machine state.  It borrows the caller's accumulator,
    address cell and raw memory callbacks only for the duration of one
    :meth:`decode` or :meth:`compare` call, and records what it observed.
    """

    def __init__(self, circuit=None):
        self.circuit = build_circuit() if circuit is None else circuit
        self.uvu = UVU.UvuBlock()
        self.comparisons = []
        self.mismatches = []
        self.memory_reads = []
        self.contract = self._contract()

    @staticmethod
    def _contract():
        contract = {
            "schema": SCHEMA,
            "block": BLOCK,
            "path_supported": sorted(PATH.SUPPORTED),
            "profile_supported": sorted(PROFILE.SUPPORTED),
            "uvu_extracodes": list(UVU.EXTRACODES),
            "supported_names": list(SUPPORTED_NAMES),
            "unsupported_names": list(UNSUPPORTED_NAMES),
            "disk_units": [DISK_BASE, DISK_LIMIT - 1],
            "drum_units": list(DRUM_CONTROLLERS),
            "mapped_disk_threshold": MAPPED_DRUM_UNIT,
            "timing_status": TIMING_STATUS,
            "path_timing_status": PATH.TIMING_STATUS,
            "profile_timing_status": PROFILE.TIMING_STATUS,
            "host_services": HOST_SERVICES,
        }
        for name in SUPPORTED_NAMES:
            if name not in PATH.SUPPORTED or name not in PROFILE.SUPPORTED:
                raise AssertionError(f"{name} is not canonical supported")
        for name in UNSUPPORTED_NAMES:
            if name not in PATH.UNSUPPORTED or name not in PROFILE.UNSUPPORTED:
                raise AssertionError(f"{name} is not canonical unsupported")
        if UVU.DRUM_UNITS != DISK_BASE:
            raise AssertionError("UvuBlock unit split and disk base diverged")
        if UVU.MAPPED_DRUM_UNIT != MAPPED_DRUM_UNIT:
            raise AssertionError("UvuBlock MapDrumToDisk threshold diverged")
        if PATH.TIMING_STATUS != TIMING_STATUS or PROFILE.TIMING_STATUS != TIMING_STATUS:
            raise AssertionError("A canonical timing status is no longer unknown")
        if not PROFILE.UNSUPPORTED.get("disk_units_40_55") or not PROFILE.UNSUPPORTED.get(
                "drum_units_2_23"):
            raise AssertionError("Profile unit limits are missing")
        return contract

    @staticmethod
    def _m14_value(m14, eff, machine):
        if m14 is None:
            if machine is None:
                return eff
            getter = getattr(getattr(machine, "address", None), "get_m", None)
            if not callable(getter):
                raise TypeError("machine.address.get_m(14) is required")
            m14 = getter(14)
        return _field(m14, EFF_BITS, "m14")

    @staticmethod
    def _accumulator(a, machine):
        if a is None:
            if machine is None:
                raise ValueError("A or a machine with A is required")
            accumulator = getattr(machine, "a", None)
            a = getattr(accumulator, "value", accumulator)
        return _control_word(a, "A")

    def _memory_word(self, eff, memory_word, machine):
        if eff == 0:
            # Per ABI the control word is A; M[0] must not be read as a
            # substitute for the zero selector.
            if memory_word is None:
                return 0, "A (eff == 0, no raw read)"
            return _control_word(memory_word, "memory_word"), "caller (unused)"
        if memory_word is None:
            if machine is None:
                raise ValueError("raw M[eff] or a machine is required")
            reader = getattr(getattr(machine, "memory", None), "read_math", None)
            if not callable(reader):
                raise TypeError("machine.memory.read_math is required")
            memory_word = reader(eff)
            self.memory_reads.append({
                "address": eff,
                "callback": "machine.memory.read_math",
            })
            return _control_word(memory_word, "M[eff]"), "machine.memory.read_math"
        return _control_word(memory_word, "memory_word"), "caller"

    def decode(self, name, eff=0, m14=None, a=None, memory_word=None,
               machine=None):
        """Evaluate the netlist for one extracode issue; record raw reads."""
        eff = _field(eff, EFF_BITS, "eff")
        canonical = canonical_name(name)
        m14 = self._m14_value(m14, eff, machine)
        accumulator = self._accumulator(a, machine)
        word, memory_source = self._memory_word(eff, memory_word, machine)
        outputs = self.circuit.evaluate(
            inputs_for(canonical, eff, accumulator, word, m14))
        control = bus_value(outputs, "control", CTRL_BITS)
        route = next((kind for kind, port in (
            ("halt", "route_halt"), ("disk", "route_disk"),
            ("drum", "route_drum"), ("unsupported", "route_unsupported"),
        ) if _bit(outputs, port) == 1), "none")
        return {
            "name": canonical,
            "opcode": opcode(canonical),
            "eff": eff,
            "m14": m14,
            "a": accumulator,
            "memory_word": word,
            "memory_source": memory_source,
            "control": control,
            "control_source": "A" if _bit(outputs, "control_from_a") else "memory",
            "m14_match": _bit(outputs, "m14_match"),
            "route": route,
            "unit": (control >> UVU.E70_UNIT_SHIFT) & UVU.E70_UNIT_MASK,
            "netlist": {key: _bit(outputs, key) for key in NETLIST_KEYS},
        }

    def _expected(self, decoded):
        supported = set(PATH.SUPPORTED) & set(PROFILE.SUPPORTED)
        unsupported = set(PATH.UNSUPPORTED) & set(PROFILE.UNSUPPORTED)
        name = decoded["name"]
        control = decoded["control"]
        reason = ""
        if name in supported:
            if name == "*70":
                transfer = UVU.decode_e70(control)
                if transfer.mapped_disk:
                    route = "unsupported"
                    reason = PROFILE.UNSUPPORTED.get(
                        "physio_mapdrumtodisk",
                        "MapDrumToDisk/physIo policy is not modelled")
                elif DISK_BASE <= transfer.unit < DISK_LIMIT:
                    route = "disk"
                    reason = PROFILE.SUPPORTED["disk"]
                elif transfer.unit in DRUM_CONTROLLERS:
                    route = "drum"
                    reason = PROFILE.SUPPORTED["drum"]
                else:
                    route = "unsupported"
                    key = ("disk_units_40_55" if transfer.unit >= DISK_BASE
                           else "drum_units_2_23")
                    reason = PROFILE.UNSUPPORTED[key]
            elif name == "*74":
                route, reason = "halt", PROFILE.SUPPORTED["*74"]
            else:
                route = "supported-other"
                reason = "canonical supported name has no NAND route"
        elif name in unsupported:
            route, reason = "unsupported", PATH.UNSUPPORTED[name]
        else:
            route = "unsupported"
            reason = "no hardware service is modelled for this extracode"

        uvu = {}
        try:
            uvu_outputs = self.uvu.evaluate(control=control)
            uvu = {field: _bit(uvu_outputs, field) for field in UVU_TO_NETLIST}
        except ValueError as error:
            uvu = {field: None for field in UVU_TO_NETLIST}
            reason += f"; UvuBlock evaluation unavailable: {error}"
        return {
            "route": route,
            "reason": reason,
            "control": decoded["a"] if decoded["eff"] == 0 else decoded["memory_word"],
            "control_source": "A" if decoded["eff"] == 0 else "memory",
            "m14_match": int(decoded["m14"] == decoded["eff"]),
            "uvu": uvu,
        }

    def compare(self, name, eff=0, m14=None, a=None, memory_word=None,
                machine=None):
        """Cross-check one classification and append any mismatch records."""
        decoded = self.decode(name, eff=eff, m14=m14, a=a,
                              memory_word=memory_word, machine=machine)
        expected = self._expected(decoded)
        before = len(self.mismatches)

        def mismatch(kind, field, actual, wanted, reason=""):
            self.mismatches.append({
                "kind": kind,
                "name": decoded["name"],
                "field": field,
                "netlist": actual,
                "expected": wanted,
                "reason": reason,
            })

        for field in ("control", "control_source", "route"):
            if decoded[field] != expected[field]:
                mismatch("classification", field, decoded[field],
                         expected[field], expected["reason"])
        if decoded["m14"] != decoded["eff"]:
            mismatch("m14_abi", "m14", decoded["m14"], decoded["eff"],
                     "M14/C# M16 cell differs from the ABI eff argument")
        elif decoded["m14_match"] != expected["m14_match"]:
            mismatch("m14_abi", "m14_match", decoded["m14_match"],
                     expected["m14_match"],
                     "Netlist M14 equality disagrees with the ABI values")
        for field, port in UVU_TO_NETLIST.items():
            actual = decoded["netlist"][port]
            wanted = expected["uvu"][field]
            if wanted is not None and actual != wanted:
                mismatch("uvu_block", field, actual, wanted,
                         "UvuBlock decode of the same control word")
        record = {
            **decoded,
            "expected_route": expected["route"],
            "expected_reason": expected["reason"],
            "expected_control": expected["control"],
            "expected_control_source": expected["control_source"],
            "expected_m14_match": expected["m14_match"],
            "expected_uvu": expected["uvu"],
            "matched": len(self.mismatches) == before,
        }
        self.comparisons.append(record)
        return record

    def report(self):
        """JSON-friendly observe report with exact circuit resources."""
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": len(self.comparisons),
            "mismatches": copy.deepcopy(self.mismatches),
            "comparisons": copy.deepcopy(self.comparisons),
            "resources": resources(self.circuit),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "scope": ("observe-only NAND classification of the hosted "
                      "hardware-extracode boundary; no executor substitution"),
            "host_services": HOST_SERVICES,
            "supported": {
                "*70": PATH.SUPPORTED["*70"],
                "*74": PATH.SUPPORTED["*74"],
            },
            "unsupported": dict(PROFILE.UNSUPPORTED),
            "sources": [
                "hardware_io_path.py (supported/unsupported and control word)",
                "hardware_io_profile.py (routes, units and assumptions)",
                "uvu_block.py (E70 field decode and UvuBlock cross-check)",
                "netlist.py (real NAND2 Circuit and resources)",
            ],
            "cross_check": copy.deepcopy(self.contract),
            "memory_reads": copy.deepcopy(self.memory_reads),
        }


def report():
    return ExtracodeDecodeNetlist().report()


def verify():
    """Bounded self-check over names, unit boundaries and the ABI selector."""
    decoder = ExtracodeDecodeNetlist()
    for name in (*SUPPORTED_NAMES, *UNSUPPORTED_NAMES, "*77"):
        control = e70_control(DISK_BASE) if name == "*70" else 0
        decoder.compare(name, eff=0, a=control)
    for unit in (0, 1, 2, 23, 24, 25, 39, 40, 55, 56, UVU.E70_UNIT_MASK):
        decoder.compare("*70", eff=0, a=e70_control(unit))
    decoder.compare("*70", eff=0, a=e70_control(MAPPED_DRUM_UNIT, phys_io=True))
    result = decoder.report()
    return {
        "checked": result["compared"],
        "mismatches": result["mismatches"],
        "resources": result["resources"],
    }


def main():
    import json
    print(json.dumps(verify(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
