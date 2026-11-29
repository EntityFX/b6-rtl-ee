"""Explicit observe/reference NAND graph for extracode dispatch classification.

The graph is a fresh, acyclic, zero-delay translation of the observable table
contract of :mod:`chips.extracode_dispatch`.  It classifies one octal extracode
opcode, its supervisor vector, the ABI effective address/M14 cell, the E70
control word and one explicit callback-registration bit:

* ``*70`` and ``*74`` are the hardware-path supported classes; the E70 unit
  field admits only drum units 0/1 and disk units 24..39, and rejects the
  physIo/MapDrumToDisk policy explicitly.
* ``*64``, ``*50``, ``*61``, ``*51``..``*56``, ``*63``, ``*65``, ``*67``,
  ``*71``..``*73``, ``*75`` and ``*76`` are explicitly refused by the hardware
  slice.  Names outside the canonical dispatch table are refused as unknown
  rather than silently skipped.
* Registration rights come from the canonical kind: hardware/hosted rows may
  opt in through an explicitly registered callback; halt/unsupported/unknown
  rows may not.  With no callback every non-halt row is an explicit refusal.
* The supervisor vector is compared with the canonical ``0x140 + opcode``
  entry.  A wrong vector is a recorded refusal, never a substituted entry.

Boundary: the canonical :class:`ExtracodeDispatch` remains the only decision
owner and is used on private instances for cross-checks.  This graph stores no
state, executes no guest handler, calls no host service, and does not replace
``BlockIo``, ``HardwareIoPath``, ``BlockMachine`` or the S7 path.  Resource
counts come from a real ``netlist.Circuit``; there is no timing claim,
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

import extracode_dispatch as OWNER  # noqa: E402
import hardware_io_path as PATH  # noqa: E402
import hardware_io_profile as PROFILE  # noqa: E402
import uvu_block as UVU  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, bus_value, logic, mux2, not1, or2, xor2,
)
from supervisor_block import extracode_vector  # noqa: E402

SCHEMA = "besm6-extracode-dispatch-netlist-v1"
BLOCK = "extracode dispatch table (observe/reference NAND graph)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"
HOST_SERVICES = (
    "none: BlockIo/DubnaIO, host files, guest handlers and S7 substitution "
    "are not imported or called"
)

OP_BITS = 6  # short extracode opcode field; long extracodes (*200/*210) are outside this 6-bit graph
EFF_BITS = 15
CTRL_BITS = 48
VECTOR_BITS = 9
VECTOR_LIMIT = (1 << VECTOR_BITS) - 1
MASK15 = (1 << EFF_BITS) - 1
MASK48 = (1 << CTRL_BITS) - 1

DISK_BASE = UVU.DRUM_UNITS
DISK_LIMIT = DISK_BASE + 16
DRUM_CONTROLLERS = (0, 1)
MAPPED_DRUM_UNIT = UVU.MAPPED_DRUM_UNIT

TABLE_NAMES = tuple(sorted(
    (name for name in OWNER.DISPATCH_TABLE if OWNER.DISPATCH_TABLE[name].opcode < (1 << OP_BITS)),
    key=lambda item: int(item[1:], 8)))
HARDWARE_SUPPORTED_NAMES = tuple(sorted(
    (set(PATH.SUPPORTED) & set(PROFILE.SUPPORTED)),
    key=lambda item: int(item[1:], 8)))
EXPLICIT_UNSUPPORTED_NAMES = tuple(sorted(
    (name for name in set(PATH.UNSUPPORTED) & set(PROFILE.UNSUPPORTED)
     if isinstance(name, str) and name.startswith("*")
     and int(name[1:], 8) < (1 << OP_BITS)),
    key=lambda item: int(item[1:], 8)))
ALL_NAMES = tuple(sorted(
    set(TABLE_NAMES) | set(EXPLICIT_UNSUPPORTED_NAMES),
    key=lambda item: int(item[1:], 8)))
KIND_BY_NAME = {name: OWNER.DISPATCH_TABLE[name].kind for name in TABLE_NAMES}
VECTOR_BY_NAME = {name: OWNER.DISPATCH_TABLE[name].vector for name in TABLE_NAMES}
REGISTRABLE_KINDS = (OWNER.HARDWARE, OWNER.HOSTED)

ASSUMPTIONS = (
    "Observe-only reference: the NAND graph classifies the dispatch table and "
    "its boundaries but never becomes a second executor.  The canonical "
    "ExtracodeDispatch keeps the decision and the state ownership.",
    "An extracode is a 6-bit octal opcode.  A syntactically valid but unknown "
    "opcode is an explicit unknown refusal, not an empty or skipped case.",
    "Table membership, hardware-path support and registration rights are "
    "separate classes: hosted/hardware rows may be opted in only by an "
    "explicit callback, while *74 and unsupported rows may not be registered.",
    "With no callback registered for a known non-halt row the refusals for "
    "*64, *50, *61, *51..*56, *63, *65, *67, *71..*73, *75 and *76 are "
    "explicit; no hosted service or device effect is substituted.",
    "The control-word selector follows the ABI: eff == 0 selects A and a "
    "nonzero eff selects the raw 48-bit word at M[eff].  The observed M14 cell "
    "is a separate input and a divergence from eff is recorded, not resolved.",
    "The supervisor vector is the canonical 0x140 + opcode entry for the "
    "selected table row; a vector that does not match that row is refused.",
    "E70 unit 0/1 is drum, units 24..39 are disk, and physIo with unit >= 17 "
    "is refused by the MapDrumToDisk policy.  Other units are refused "
    "explicitly rather than mapped to a device by analogy.",
    "Cross-checks build private canonical dispatchers with inert callbacks "
    "from plain integers; caller-owned machines, callbacks and registers are "
    "never borrowed, written or executed.",
    "All gates are zero-delay NAND2 sections; KR1554LA3 is a functional "
    "four-section package allocation only, not an electrical qualification.",
)

UNMODELLED = (
    "guest OS extracode/interrupt handler, vector entry and return path",
    "hosted math, print, terminal, panel-switch and OS-query results",
    "actual hardware callbacks, device transfers and completion interrupts",
    "disk/drum media, channel handshakes and transfer timing",
    "S7 boot integration and any substitution of BlockMachine.extracode",
    "clock cycles, gate delays, request skew and asynchronous completion",
    "physical package data, certified limits and board-level qualification",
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


def _name_port(name):
    return f"op_{canonical_name(name)[1:]}"


OP_FIELDS = tuple(_name_port(name) for name in ALL_NAMES)
SCALAR_FIELDS = (
    "name_known", "name_unknown", "class_supported", "class_refused",
    "table_only", "kind_hardware", "kind_hosted", "kind_halt",
    "kind_unsupported", "registration_right", "registration_denied",
    "rights_violation", "callback_registered", "control_from_a",
    "control_from_mem", "m14_match", "vector_match", "vector_refusal",
    "unit_lt_24", "unit_lt_17", "unit_lt_40", "disk_unit", "drum_unit",
    "drum_controller", "phys_io", "mapped_disk", "unit_ok", "unit_refusal",
    "route_halt", "route_callback", "route_refused", "route_unknown",
)
NETLIST_KEYS = (*OP_FIELDS, *SCALAR_FIELDS)
COMPARE_FIELDS = (*NETLIST_KEYS, "control", "route")


class DispatchNetlistError(RuntimeError):
    """Invalid netlist observation; never a silent skip."""


class UnsupportedNetlistRequest(DispatchNetlistError):
    """A request the two-state reference graph cannot express."""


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


def _require_word(name, value):
    return _require_int(name, value, MASK48)


def e70_control(unit, *, is_read=True, phys_io=False, sect_io=False,
                raw_sect=False, page=0):
    """Build a source-backed E70 control word for boundary vectors."""
    _require_int("unit", unit, UVU.E70_UNIT_MASK)
    control = (unit & UVU.E70_UNIT_MASK) << UVU.E70_UNIT_SHIFT
    control |= (page & 0x1F) << UVU.E70_MEM_PAGE_SHIFT
    if is_read:
        control |= 1 << UVU.E70_READ_BIT
    if phys_io:
        control |= 1 << UVU.E70_PHYS_IO_BIT
    if sect_io:
        control |= 1 << UVU.E70_SECT_IO_BIT
    if raw_sect:
        control |= 1 << UVU.E70_RAW_SECT_BIT
    return control & MASK48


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


def build_circuit():
    """Build a fresh acyclic NAND network; all reads precede their writes."""
    circuit = Circuit("besm6-extracode-dispatch-netlist")
    op = circuit.input_bus("op", OP_BITS)
    eff = circuit.input_bus("eff", EFF_BITS)
    m14 = circuit.input_bus("m14", EFF_BITS)
    a = circuit.input_bus("a", CTRL_BITS)
    mem = circuit.input_bus("mem", CTRL_BITS)
    vector = circuit.input_bus("vector", VECTOR_BITS)
    callback = circuit.input("callback_registered")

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
    circuit.output("m14_match", _and_tree(circuit, tuple(
        _bit_equal(circuit, eff[index], m14[index]) for index in range(EFF_BITS))))

    # Explicit one-hot equality for every table row and every name refused by
    # the hardware slice, including names that are not in the dispatch table.
    equality = {}
    for name in ALL_NAMES:
        value = opcode(name)
        literals = tuple(
            op[index] if (value >> index) & 1 else not1(circuit, op[index])
            for index in range(OP_BITS)
        )
        equality[name] = _and_tree(circuit, literals)
        circuit.output(_name_port(name), equality[name])

    name_known = _or_tree(circuit, [equality[name] for name in TABLE_NAMES])
    circuit.output("name_known", name_known)
    circuit.output("name_unknown", not1(circuit, name_known))

    def kind_net(kind):
        return _or_tree(circuit, [equality[name] for name in TABLE_NAMES
                                  if KIND_BY_NAME[name] == kind])

    kind_hardware, kind_hosted = kind_net(OWNER.HARDWARE), kind_net(OWNER.HOSTED)
    kind_halt, kind_unsupported = kind_net(OWNER.HALT), kind_net(OWNER.UNSUPPORTED)
    for name, wire in (
            ("kind_hardware", kind_hardware), ("kind_hosted", kind_hosted),
            ("kind_halt", kind_halt), ("kind_unsupported", kind_unsupported)):
        circuit.output(name, wire)

    class_supported = _or_tree(
        circuit, [equality[name] for name in HARDWARE_SUPPORTED_NAMES])
    class_refused = _or_tree(circuit, [
        *[equality[name] for name in EXPLICIT_UNSUPPORTED_NAMES],
        not1(circuit, name_known),
    ])
    circuit.output("class_supported", class_supported)
    circuit.output("class_refused", class_refused)
    circuit.output("table_only", and2(circuit, name_known,
                                      not1(circuit, class_supported)))

    registration_right = or2(circuit, kind_hardware, kind_hosted)
    circuit.output("registration_right", registration_right)
    circuit.output("registration_denied", not1(circuit, registration_right))
    circuit.output("rights_violation", and2(
        circuit, callback, not1(circuit, registration_right)))
    circuit.output("callback_registered", callback)

    # Expected vector is reconstructed only from canonical table rows; a wrong
    # vector is a refusal for a known name and is never silently corrected.
    expected_vector = []
    for bit in range(VECTOR_BITS):
        sources = [equality[name] for name in TABLE_NAMES
                   if (VECTOR_BY_NAME[name] >> bit) & 1]
        expected_vector.append(_or_tree(circuit, sources))
    vector_match = and2(circuit, name_known, not1(circuit, _or_tree(circuit, [
        xor2(circuit, vector[bit], expected_vector[bit])
        for bit in range(VECTOR_BITS)
    ])))
    circuit.output("vector_match", vector_match)
    circuit.output("vector_refusal", and2(circuit, name_known,
                                          not1(circuit, vector_match)))

    # E70 unit field (source-backed shift/mask from UvuBlock).
    unit = tuple(control[UVU.E70_UNIT_SHIFT + index]
                 for index in range(UVU.E70_UNIT_MASK.bit_length()))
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
        not1(circuit, bit) for bit in (b5, b4, b3, b2, b1)))
    phys_io = control[UVU.E70_PHYS_IO_BIT]
    mapped_disk = and2(circuit, phys_io, not1(circuit, lt17))
    unit_ok = and2(circuit, or2(circuit, disk_unit, drum_unit),
                   not1(circuit, mapped_disk))
    for name, wire in (
            ("unit_lt_24", lt24), ("unit_lt_17", lt17), ("unit_lt_40", lt40),
            ("disk_unit", disk_unit), ("drum_unit", drum_unit),
            ("drum_controller", b0), ("phys_io", phys_io),
            ("mapped_disk", mapped_disk), ("unit_ok", unit_ok),
            ("unit_refusal", not1(circuit, unit_ok))):
        circuit.output(name, wire)

    # One-hot dispatch outcome.  The halt row is independent of a callback;
    # a legal callback is the only way a non-halt row can complete.
    halt_bar = not1(circuit, kind_halt)
    legal_callback = and2(circuit, callback, registration_right)
    circuit.output("route_halt", kind_halt)
    circuit.output("route_callback", and2(circuit, legal_callback, halt_bar))
    circuit.output("route_refused", and2(
        circuit, name_known, and2(circuit, halt_bar, not1(circuit, legal_callback))))
    circuit.output("route_unknown", not1(circuit, name_known))
    return circuit


def resources(circuit=None):
    """Exact functional KR1554LA3 allocation from a real ``Circuit``."""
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


def inputs_for(name, *, eff=0, vector=None, a=0, memory_word=0, m14=None,
               callback_registered=0):
    """Complete raw input map for one circuit evaluation."""
    code = opcode(name)
    canonical = f"*{code:02o}"
    if vector is None:
        vector = VECTOR_BY_NAME.get(canonical, 0x140 + code)
    if m14 is None:
        m14 = eff
    inputs = {}
    inputs.update(bus_inputs("op", OP_BITS, code))
    inputs.update(bus_inputs("eff", EFF_BITS, _require_int("eff", eff, MASK15)))
    inputs.update(bus_inputs("m14", EFF_BITS, _require_int("m14", m14, MASK15)))
    inputs.update(bus_inputs("a", CTRL_BITS, _require_word("a", a)))
    inputs.update(bus_inputs("mem", CTRL_BITS, _require_word("memory_word", memory_word)))
    inputs.update(bus_inputs("vector", VECTOR_BITS, _require_int("vector", vector, VECTOR_LIMIT)))
    inputs["callback_registered"] = _require_bit("callback_registered", callback_registered)
    return inputs


def make_inputs(name="*70", *, eff=0, vector=None, a=0, memory_word=0,
                m14=None, callback_registered=0, levels=None):
    """Validated input map; ``levels`` may inject explicit X/Z levels."""
    inputs = inputs_for(name, eff=eff, vector=vector, a=a,
                        memory_word=memory_word, m14=m14,
                        callback_registered=callback_registered)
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
    """Convert deterministic outputs to integers; X/Z raises, never 0."""
    decision = {name: _bit(outputs, name) for name in NETLIST_KEYS}
    decision["control"] = bus_value(outputs, "control", CTRL_BITS)
    decision["route"] = next((route for route, port in (
        ("halt", "route_halt"), ("callback", "route_callback"),
        ("refused", "route_refused"), ("unknown", "route_unknown"),
    ) if decision[port] == 1), "none")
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


def _inert_callback(entry, arguments, machine):
    """A private, side-effect-free stand-in for a registered hardware callback."""
    return entry.name


class ExtracodeDispatchNetlist:
    """Observe-only cross-check of the dispatch-table NAND graph."""

    def __init__(self, circuit=None):
        self.circuit = build_circuit() if circuit is None else circuit
        self.contract = self._contract()
        self.reset()

    @staticmethod
    def _contract():
        contract = {
            "schema": SCHEMA,
            "table": list(TABLE_NAMES),
            "supported": list(HARDWARE_SUPPORTED_NAMES),
            "explicit_refused": list(EXPLICIT_UNSUPPORTED_NAMES),
            "vectors": dict(VECTOR_BY_NAME),
            "vectors_explicit": [extracode_vector(opcode(name))
                                 for name in TABLE_NAMES],
            "kinds": dict(KIND_BY_NAME),
            "timing_status": TIMING_STATUS,
            "path_timing_status": PATH.TIMING_STATUS,
            "profile_timing_status": PROFILE.TIMING_STATUS,
            "host_services": HOST_SERVICES,
        }
        for name in TABLE_NAMES:
            entry = OWNER.DISPATCH_TABLE[name]
            if entry.kind not in OWNER.ALLOWED_KINDS:
                raise DispatchNetlistError(f"{name}: unknown canonical kind")
            if entry.vector != extracode_vector(entry.opcode):
                raise DispatchNetlistError(f"{name}: vector diverged from supervisor")
            if not 0 <= entry.vector <= VECTOR_LIMIT:
                raise DispatchNetlistError(f"{name}: vector outside graph width")
        for name in HARDWARE_SUPPORTED_NAMES:
            if name not in PATH.SUPPORTED or name not in PROFILE.SUPPORTED:
                raise DispatchNetlistError(f"{name}: not canonically supported")
        for name in EXPLICIT_UNSUPPORTED_NAMES:
            if name not in PATH.UNSUPPORTED or name not in PROFILE.UNSUPPORTED:
                raise DispatchNetlistError(f"{name}: not canonically refused")
        if (PATH.TIMING_STATUS != TIMING_STATUS
                or PROFILE.TIMING_STATUS != TIMING_STATUS):
            raise DispatchNetlistError("A canonical timing status is no longer unknown")
        if DISK_BASE != 24 or DISK_LIMIT != 40 or MAPPED_DRUM_UNIT != 17:
            raise DispatchNetlistError("E70 unit split diverged from the source contract")
        if not PROFILE.UNSUPPORTED.get("disk_units_40_55") or not PROFILE.UNSUPPORTED.get(
                "drum_units_2_23"):
            raise DispatchNetlistError("Profile unit limits are missing")
        return contract

    def reset(self):
        """Clear observations only; neither the graph nor a caller is changed."""
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._outcomes = {route: 0 for route in (
            "halt", "callback", "refused", "unknown", "error", "none")}
        self._memory_reads = []
        return self

    @property
    def mismatches(self):
        return list(self._mismatches)

    @property
    def comparisons(self):
        return list(self._cases)

    def resources(self):
        return resources(self.circuit)

    def probe(self, **kwargs):
        return probe(circuit=self.circuit, **kwargs)

    @staticmethod
    def _rights_probe(name):
        """Probe registration permission on a private dispatcher."""
        dispatcher = OWNER.ExtracodeDispatch()
        try:
            dispatcher.register(name, _inert_callback)
        except OWNER.ExtracodeDispatchError as error:
            return error
        return None

    @staticmethod
    def _dispatch_outcome(name, args, callback_registered):
        register_error = ExtracodeDispatchNetlist._rights_probe(name)
        dispatcher = OWNER.ExtracodeDispatch()
        if callback_registered and register_error is None:
            dispatcher.register(name, _inert_callback)
        result = None
        try:
            result = dispatcher.dispatch(name, args, None)
        except OWNER.ExtracodeDispatchError as error:
            return None, error, register_error
        return result, None, register_error

    @staticmethod
    def _machine_fields(eff, a, memory_word, m14, machine):
        reads = []
        if eff is None:
            if machine is None:
                eff = 0
            else:
                getter = getattr(getattr(machine, "address", None), "get_m", None)
                if not callable(getter):
                    raise TypeError("machine.address.get_m(14) is required")
                eff = getter(14)
        eff = _require_int("eff", eff, MASK15)
        if m14 is None:
            if machine is None:
                m14 = eff
            else:
                getter = getattr(getattr(machine, "address", None), "get_m", None)
                if not callable(getter):
                    raise TypeError("machine.address.get_m(14) is required")
                m14 = getter(14)
        m14 = _require_int("m14", m14, MASK15)
        if a is None:
            if machine is None:
                a = 0
            else:
                accumulator = getattr(machine, "a", None)
                a = getattr(accumulator, "value", accumulator)
        a = _require_word("a", a)
        if memory_word is None:
            if eff != 0 and machine is not None:
                reader = getattr(getattr(machine, "memory", None), "read_math", None)
                if not callable(reader):
                    raise TypeError("machine.memory.read_math is required")
                memory_word = reader(eff)
                reads.append({"address": eff, "callback": "machine.memory.read_math"})
            else:
                memory_word = 0
        memory_word = _require_word("memory_word", memory_word)
        return eff, a, memory_word, m14, reads

    def _record(self, case, outcome, kind, expected, observed, fields):
        self._outcomes[outcome] = self._outcomes.get(outcome, 0) + 1
        compared = {}
        for field in fields:
            want, got = expected[field], observed[field]
            compared[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "case": case, "outcome": outcome, "kind": kind,
                    "field": field, "expected": want, "observed": got,
                })
        record = {"case": case, "outcome": outcome, "kind": kind,
                  "fields": compared}
        self._cases.append(record)
        return record

    def compare(self, name, *, eff=None, vector=None, a=None, memory_word=None,
                m14=None, callback_registered=0, machine=None, case=None,
                levels=None):
        """Cross-check one dispatch decision with a private canonical instance."""
        if levels:
            raise UnsupportedNetlistRequest(
                "X/Z levels cannot be compared with the two-state canonical oracle")
        cb = _require_bit("callback_registered", callback_registered)
        canonical = canonical_name(name)
        code = opcode(name)
        eff, a, word, m14, reads = self._machine_fields(
            eff, a, memory_word, m14, machine)
        self._memory_reads.extend(reads)
        if vector is None:
            vector = VECTOR_BY_NAME.get(canonical, 0x140 + code)
        vector = _require_int("vector", vector, VECTOR_LIMIT)
        control = a if eff == 0 else word
        observed = self.probe(
            name=canonical, eff=eff, vector=vector, a=a, memory_word=word,
            m14=m14, callback_registered=cb)

        args = {"eff": eff, "a": a, "control_word": control}
        result, dispatch_error, register_error = self._dispatch_outcome(
            canonical, args, cb)
        if isinstance(dispatch_error, OWNER.UnknownExtracode):
            route = "unknown"
        elif isinstance(dispatch_error, OWNER.UnsupportedExtracode):
            route = "refused"
        elif result is not None and result.status == "halt":
            route = "halt"
        elif result is not None and result.status == "completed":
            route = "callback"
        else:
            route = "error"
        registration_right = register_error is None
        entry = OWNER.DISPATCH_TABLE.get(canonical)
        known = entry is not None
        class_supported = int(canonical in PATH.SUPPORTED
                              and canonical in PROFILE.SUPPORTED)
        transfer = UVU.decode_e70(control)
        unit = transfer.unit
        disk_unit = DISK_BASE <= unit < DISK_LIMIT
        drum_unit = unit in DRUM_CONTROLLERS
        mapped_disk = bool(transfer.mapped_disk)
        unit_ok = (disk_unit or drum_unit) and not mapped_disk
        expected = {
            "name_known": int(known),
            "name_unknown": int(not known),
            "class_supported": class_supported,
            "class_refused": int(canonical in EXPLICIT_UNSUPPORTED_NAMES
                                 or not known),
            "table_only": int(known and not class_supported),
            "kind_hardware": int(known and entry.kind == OWNER.HARDWARE),
            "kind_hosted": int(known and entry.kind == OWNER.HOSTED),
            "kind_halt": int(known and entry.kind == OWNER.HALT),
            "kind_unsupported": int(known and entry.kind == OWNER.UNSUPPORTED),
            "registration_right": int(registration_right),
            "registration_denied": int(not registration_right),
            "rights_violation": int(bool(cb) and not registration_right),
            "callback_registered": cb,
            "control_from_a": int(eff == 0),
            "control_from_mem": int(eff != 0),
            "m14_match": int(m14 == eff),
            "vector_match": int(known and vector == entry.vector),
            "vector_refusal": int(known and vector != entry.vector),
            "unit_lt_24": int(unit < DISK_BASE),
            "unit_lt_17": int(unit < MAPPED_DRUM_UNIT),
            "unit_lt_40": int(unit < DISK_LIMIT),
            "disk_unit": int(disk_unit),
            "drum_unit": int(drum_unit),
            "drum_controller": unit & 1,
            "phys_io": int(bool(transfer.phys_io)),
            "mapped_disk": int(mapped_disk),
            "unit_ok": int(unit_ok),
            "unit_refusal": int(not unit_ok),
            "route_halt": int(route == "halt"),
            "route_callback": int(route == "callback"),
            "route_refused": int(route == "refused"),
            "route_unknown": int(route == "unknown"),
            "control": control,
            "route": route,
        }
        for name_port in OP_FIELDS:
            expected[name_port] = int(name_port == _name_port(canonical))
        record = self._record(case or canonical, observed["route"], "dispatch",
                              expected, observed, COMPARE_FIELDS)
        record["name"] = canonical
        record["opcode"] = code
        record["canonical"] = {
            "entry_kind": entry.kind if known else None,
            "vector": entry.vector if known else None,
            "required_arguments": list(entry.required_arguments) if known else [],
            "status": result.status if result is not None else None,
            "error": type(dispatch_error).__name__ if dispatch_error else None,
            "registration_error": (type(register_error).__name__
                                   if register_error else None),
            "callback": result.callback if result is not None else None,
        }
        if m14 != eff:
            self._mismatches.append({
                "case": case or canonical, "outcome": observed["route"],
                "kind": "m14_abi", "field": "m14", "expected": eff,
                "observed": m14,
                "reason": "observed M14 cell differs from the ABI eff argument",
            })
        return record

    def compare_directed(self):
        """Source-backed names, rights, vectors and explicit refusals."""
        cases = [
            dict(case="halt", name="*74"),
            dict(case="halt-with-callback", name="*74", callback_registered=1),
            dict(case="e70-no-callback", name="*70", a=e70_control(DISK_BASE)),
            dict(case="e70-with-callback", name="*70", callback_registered=1,
                 a=e70_control(DISK_BASE)),
            dict(case="hosted-opt-in", name="*50", callback_registered=1,
                 eff=0, a=1),
            dict(case="unknown-with-callback", name="*77", callback_registered=1),
        ]
        for name in EXPLICIT_UNSUPPORTED_NAMES:
            cases.append(dict(case=f"refused-{name[1:]}", name=name, eff=0, a=0))
        for name in ("*71", "*73", "*77"):
            cases.append(dict(case=f"unknown-{name[1:]}", name=name, eff=0, a=0))
        for vector in (0x000, 0x140, 0x17F, VECTOR_LIMIT):
            cases.append(dict(case=f"vector-{vector:03x}", name="*70", vector=vector,
                              a=e70_control(DISK_BASE)))
            cases.append(dict(case=f"halt-vector-{vector:03x}", name="*74",
                              vector=vector))
        for unit in (0, 1, 2, 17, 23, 24, 39, 40, 55, 63):
            cases.append(dict(case=f"unit-{unit}", name="*70",
                              a=e70_control(unit)))
        for unit in (17, 24):
            cases.append(dict(case=f"mapped-unit-{unit}", name="*70",
                              a=e70_control(unit, phys_io=True)))
        return [self.compare(**case) for case in cases]

    def compare_boundaries(self):
        """All opcodes, all E70 units and ABI/vector boundary values."""
        records = []
        for code in range(1 << OP_BITS):
            name = f"*{code:02o}"
            records.append(self.compare(name, case=f"opcode-{code}",
                                        eff=0, vector=0x140 + code, a=0))
        for unit in range(UVU.E70_UNIT_MASK + 1):
            records.append(self.compare("*70", case=f"unit-{unit}",
                                        a=e70_control(unit)))
        for eff in (0, 1, MASK15):
            records.append(self.compare("*70", case=f"eff-{eff}", eff=eff,
                                        a=e70_control(DISK_BASE),
                                        memory_word=e70_control(DISK_BASE)))
        for a in (0, 1, MASK48, 1 << 47):
            records.append(self.compare("*74", case=f"a-{a}", a=a))
        for vector in (0, 0x140, VECTOR_LIMIT):
            records.append(self.compare("*70", case=f"vector-edge-{vector}",
                                        vector=vector, a=e70_control(DISK_BASE)))
        return records

    def compare_pseudorandom(self, samples=64, seed=0x5A17):
        """Deterministic pseudorandom vectors over every observed input."""
        _require_int("samples", samples, 100000)
        rng = random.Random(seed)
        records = []
        for index in range(samples):
            code = rng.getrandbits(OP_BITS)
            eff = rng.choice((0, rng.getrandbits(EFF_BITS)))
            a = rng.getrandbits(CTRL_BITS)
            word = rng.getrandbits(CTRL_BITS)
            m14 = eff
            records.append(self.compare(
                f"*{code:02o}", case=f"random-{index}", eff=eff, a=a,
                memory_word=word, m14=m14,
                vector=rng.getrandbits(VECTOR_BITS),
                callback_registered=rng.getrandbits(1)))
        return records

    def verify(self):
        """Run directed, boundary and pseudorandom sweeps."""
        self.compare_directed()
        self.compare_boundaries()
        self.compare_pseudorandom()
        return self.report()

    def report(self):
        """JSON-friendly observe report with exact circuit resources."""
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
            "table": {name: {
                "kind": KIND_BY_NAME[name],
                "vector": VECTOR_BY_NAME[name],
                "registration_right": int(KIND_BY_NAME[name] in REGISTRABLE_KINDS),
            } for name in TABLE_NAMES},
            "supported": list(HARDWARE_SUPPORTED_NAMES),
            "explicit_refused": list(EXPLICIT_UNSUPPORTED_NAMES),
            "vectors": {
                "base": 0x140,
                "by_name": dict(VECTOR_BY_NAME),
                "wrong_vector": "explicit refusal",
            },
            "units": {
                "drum": list(DRUM_CONTROLLERS),
                "disk": [DISK_BASE, DISK_LIMIT - 1],
                "mapped_disk_threshold": MAPPED_DRUM_UNIT,
                "other": "explicit refusal",
            },
            "control_word": {
                "eff_zero": "A",
                "eff_nonzero": "raw M[eff]",
                "m14": "observed separately; divergence recorded",
            },
            "state_owner": "canonical ExtracodeDispatch",
            "guest_handler": "not executed",
            "host_services": HOST_SERVICES,
            "scope": ("observe/reference NAND graph; no executor substitution, "
                      "no machine mutation and no S7 change"),
            "sources": [
                "chips/extracode_dispatch.py",
                "chips/supervisor_block.py::extracode_vector",
                "chips/hardware_io_path.py (supported/refused constants only)",
                "chips/hardware_io_profile.py (supported/refused constants only)",
                "chips/uvu_block.py (E70 field and unit constants)",
                "chips/netlist.py (real NAND2 Circuit and resources)",
            ],
            "contract": copy.deepcopy(self.contract),
            "comparisons": copy.deepcopy(self._cases),
            "memory_reads": copy.deepcopy(self._memory_reads),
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
        text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
        return path


def report():
    return ExtracodeDispatchNetlist().report()


def verify():
    netlist = ExtracodeDispatchNetlist()
    result = netlist.verify()
    return {
        "checked": result["compared"],
        "cases": result["cases"],
        "mismatches": result["mismatches"],
        "resources": result["resources"],
    }


def main():
    print(json.dumps(verify(), indent=2, sort_keys=True))


__all__ = [
    "ASSUMPTIONS", "BLOCK", "COMPARE_FIELDS", "DISK_BASE", "DISK_LIMIT",
    "DRUM_CONTROLLERS", "EXPLICIT_UNSUPPORTED_NAMES", "HARDWARE_SUPPORTED_NAMES",
    "MAPPED_DRUM_UNIT", "NETLIST_KEYS", "PART", "SCHEMA",
    "SECTIONS_PER_PACKAGE", "TABLE_NAMES", "TIMING_STATUS", "UNMODELLED",
    "DispatchNetlistError", "ExtracodeDispatchNetlist",
    "UnsupportedNetlistRequest", "build_circuit", "canonical_name",
    "e70_control", "inputs_for", "make_inputs", "opcode", "probe",
    "read_decision", "report", "resources", "verify",
]
