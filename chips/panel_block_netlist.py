"""Explicit NAND observe/reference network for the logical panel block.

The graph in this module observes the *logical* contract of
``chips.panel_block.PanelBlock``: five debounced controls, stable contact
levels, a queue of informational START/STOP/RESET/STEP/LOAD requests, register
address/data validation, and display latches for K/H/A/Y/M0..M15 lamps.  One
circuit evaluation observes one logical panel operation (one scan for a tick).

This is an acyclic, zero-delay reference circuit.  It has no second panel
state owner: every operation is executed on a private ``PanelBlock`` instance
and the circuit is evaluated only from read-only snapshots taken before that
operation.  Outputs are compared with the canonical post-operation state;
mismatches are recorded, never patched away, and a caller's panel is never
executed or mutated.

Debounce is an explicit one-hot count of abstract panel scans; RC networks,
contact wetting, electrical lamp drive, real switch geometry, nanoseconds and
pinout are unmodelled.  Undefined X/Z snapshot levels and unsupported operation
descriptions are refused explicitly, never coerced to zero.  All resource
counts are functional KR1554LA3 four-section NAND allocations only.
``timing_status`` is ``"unknown"`` and ``verified`` is always ``False``.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import random
import sys
from collections.abc import Mapping

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, logic, mux2, not1, or2, xor2,
)
from panel_block import (  # noqa: E402
    ASSUMPTIONS as CANONICAL_ASSUMPTIONS,
    BUTTONS, CONTROL_KINDS, CONTROLS, PANEL_REGISTER_BITS,
    PANEL_REGISTER_ORDER, SWITCHES, TIMING_STATUS,
    UNMODELLED as CANONICAL_UNMODELLED,
    ControlKindError, PanelBlock, PanelError, ReadOnlyRegister, UnknownControl,
    UnknownRegister,
)

SCHEMA = "besm6-panel-block-netlist-v1"
BLOCK = "PANEL (logical controls, request queue, register address/data, lamps)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
MAX_DEBOUNCE = 4  # one-hot threshold/pending buses represent 0..4 panel scans
VALUE_WIDTH = 48
LAMP_OBSERVE_BITS = 8  # explicit low-bit window of one observed lamp row

OPS = (
    "press", "release", "set_control", "toggle", "set_switch", "tick",
    "read", "write", "latch", "clear", "read_display", "take_commands",
    "reset_panel",
)
OP_INDEX = {name: index for index, name in enumerate(OPS)}
CONTROL_OPS = frozenset(OPS[:5])
NAMES_OPS = frozenset(("latch", "clear"))
REGISTER_OPS = frozenset(("read", "write", "latch", "clear", "read_display"))

# Error codes are one-hot circuit outputs.  Priority follows the canonical
# validation order: control identity, control kind, level type; register
# identity, index, name-set type, read-only cell, value type, value range.
ERROR_CODES = (
    "unknown_control", "control_kind", "bad_level", "unknown_register",
    "bad_index", "read_only", "bad_value", "value_range", "bad_names",
)
ERROR_INDEX = {name: index for index, name in enumerate(ERROR_CODES)}

COMPARE_FIELDS = (
    "contact_levels", "control_levels", "pending_ticks", "commit", "commands",
    "command_tick_delta", "queue_cleared", "tick_advanced", "tick_cleared",
    "display_latched", "display_low", "data_low", "write_accepted",
    "address_valid", "address_index", "errors",
)

ASSUMPTIONS = (
    "The five control names, their button/switch split and M0 hardwired zero "
    "are project choices read from the canonical panel_block module.",
    "One tick is one abstract panel scan. Debounce is a one-hot hold count of "
    "whole scans; zero commits immediately and never models RC filtering.",
    "Momentary buttons emit only a stable 0->1 request; toggle switches emit "
    "a request on every stable position change, including a switch-off.",
    "All five contacts are observed simultaneously on every scan; several "
    "pending controls may commit in the same logical tick in contact order.",
    "Commands are informational outputs. The circuit neither starts nor halts "
    "the CPU and RESET is only a request, never a machine clear.",
    "Register address is a one-hot panel-register bus; data is checked against "
    "the canonical cell width (H=1, K/M=15, A/Y=48) before a write is accepted.",
    "The lamp window observes the low eight bits of one selected row; the "
    "full lamp tuple, dark rows and visual ordering stay in the canonical panel.",
    "The circuit observes a private PanelBlock from read-only snapshots; it "
    "stores no contact, counter, queue, register value or lamp latch of its own.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no pinout, propagation delay, fan-out or electrical BOM is claimed.",
)

UNMODELLED = (
    "physical switches, contact bounce waveforms, wetting and pull-up/down "
    "networks",
    "RC filters, voltages, currents, lamp drive and real lamp brightness",
    "panel scan matrix, multiplexing and persistence of vision",
    "nanoseconds, gate delays, sampling phase and metastability",
    "pin numbers, package wiring and an electrically qualified BOM",
    "supervisor halt/START policy, RUN/STOP state and S7 bootstrap",
    "clock frequency, period and gate-equivalent estimates",
    "a second panel instance, register bank, command queue or state cache",
)


class UnsupportedSequence(RuntimeError):
    """Explicit refusal of an operation the network cannot observe."""

    def __init__(self, reason, spec=None, detail=None):
        self.reason = reason
        self.spec = spec
        self.detail = detail
        text = f"unsupported panel operation: {reason}"
        if spec is not None:
            text += f" (op={spec.get('op') if isinstance(spec, Mapping) else spec!r})"
        if detail is not None:
            text += f" [{detail}]"
        super().__init__(text)


def _bit(value, name):
    level = logic(value)
    if level is Logic.X or level is Logic.Z:
        raise ValueError(f"{name} must be binary; X/Z is not accepted here")
    return 1 if level is Logic.ONE else 0


def _index(value, width, name):
    if value is Logic.X or value is Logic.Z or value in ("X", "Z"):
        raise ValueError(f"{name} must be binary; X/Z is not accepted here")
    if type(value) is not int or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer index")
    if not 0 <= value < width:
        raise ValueError(f"{name} index out of range: {value}")
    return value


def _output_bit(outputs, name):
    level = outputs[name]
    if level is Logic.ONE:
        return 1
    if level is Logic.ZERO:
        return 0
    raise ValueError(f"Output {name} is not deterministic: {level!r}")


def _output_bus(outputs, prefix, width):
    value = 0
    for i in range(width):
        if _output_bit(outputs, f"{prefix}{i}"):
            value |= 1 << i
    return value


def _onehot_index(outputs, prefix, width):
    ones = [i for i in range(width)
            if _output_bit(outputs, f"{prefix}{i}") == 1]
    if len(ones) != 1:
        raise ValueError(f"Output bus {prefix} is not one-hot: {ones}")
    return ones[0]


def _first_high_index(outputs, prefix, width):
    for i in range(width):
        if _output_bit(outputs, f"{prefix}{i}") == 1:
            return i
    return 0


def _or_reduce(c, wires):
    current = list(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        following = [or2(c, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _key_of(name, index):
    """Resolve a panel register operand without touching a panel instance."""
    if type(name) is not str:
        return None, "bad_index"
    if name == "M":
        if type(index) is not int or isinstance(index, bool):
            return None, "bad_index"
        if not 0 <= index < 16:
            return None, "bad_index"
        return f"M{index}", None
    if name not in PANEL_REGISTER_BITS:
        return None, "unknown_register"
    if index is not None and index != 0:
        return None, "bad_index"
    return name, None


def _register_keys(spec):
    """Return the selected canonical keys and a validation error name."""
    op = spec["op"]
    if op in NAMES_OPS:
        names = spec.get("names")
        if names is None:
            return PANEL_REGISTER_ORDER, None
        if isinstance(names, str):
            items = (names,)
        else:
            try:
                items = tuple(names)
            except TypeError:
                return (), "bad_names"
        keys = []
        for item in items:
            key, error = _key_of(item, None)
            if key is None:
                return (), error
            keys.append(key)
        return tuple(keys), None
    key, error = _key_of(spec.get("register"), spec.get("index"))
    return ((key,) if key is not None else ()), error


def _observed_key(keys):
    """First selected key in canonical display order, not caller order."""
    if not keys:
        return None
    return min(keys, key=PANEL_REGISTER_ORDER.index)


def _level_from_spec(spec, before):
    """Level presented by an operation, derived from a read-only snapshot."""
    op = spec["op"]
    if op == "press":
        return 1
    if op == "release":
        return 0
    if op == "toggle":
        name = spec.get("control")
        if type(name) is str and name in CONTROLS:
            return 0 if before["controls"][name]["contact"] else 1
        return 0
    if op in ("set_control", "set_switch"):
        field = "level" if op == "set_control" else "on"
        return 1 if spec.get(field) is True else 0
    return 0


def _classify(spec, before):
    """Flags used as circuit inputs; canonical execution is the oracle."""
    flags = {name: 0 for name in ERROR_CODES}
    op = spec["op"]
    if op in CONTROL_OPS:
        name = spec.get("control")
        if type(name) is not str or name not in CONTROL_KINDS:
            flags["unknown_control"] = 1
        else:
            if op in ("toggle", "set_switch") and CONTROL_KINDS[name] != "switch":
                flags["control_kind"] = 1
            if op in ("set_control", "set_switch"):
                field = "level" if op == "set_control" else "on"
                if type(spec.get(field)) is not bool:
                    flags["bad_level"] = 1
    if op in REGISTER_OPS:
        keys, error = _register_keys(spec)
        if error is not None:
            flags[error] = 1
        if op == "write":
            if keys and keys[0] == "M0":
                flags["read_only"] = 1
            value = spec.get("value")
            if type(value) is not int or not 0 <= value < (1 << VALUE_WIDTH):
                flags["bad_value"] = 1
            elif keys:
                width = PANEL_REGISTER_BITS[keys[0]]
                if value >= (1 << width):
                    flags["value_range"] = 1
    return flags


def build_circuit():
    """Build a fresh acyclic NAND network for one observed panel operation."""
    c = Circuit("besm6-panel-block")
    op = c.input_bus("op", len(OPS))
    control = c.input_bus("control", len(CONTROLS))
    switch_kind = c.input_bus("switch_kind", len(CONTROLS))
    contact = tuple(c.input(f"contact{i}") for i in range(len(CONTROLS)))
    stable = tuple(c.input(f"stable{i}") for i in range(len(CONTROLS)))
    pending = tuple(c.input_bus(f"pending{i}_", MAX_DEBOUNCE + 1)
                    for i in range(len(CONTROLS)))
    threshold = c.input_bus("threshold", MAX_DEBOUNCE + 1)
    level = c.input("level")

    register = c.input_bus("register", len(PANEL_REGISTER_ORDER))
    width = c.input_bus("width", 3)  # 1-bit, 15-bit, 48-bit cells
    value = c.input_bus("value", VALUE_WIDTH)
    bank_low = c.input_bus("bank_low", LAMP_OBSERVE_BITS)
    display_low = c.input_bus("display_low", LAMP_OBSERVE_BITS)
    display_latched = c.input_bus("display_latched", len(PANEL_REGISTER_ORDER))

    flag_unknown_control = c.input("unknown_control")
    flag_control_kind = c.input("control_kind")
    flag_bad_level = c.input("bad_level")
    flag_unknown_register = c.input("unknown_register")
    flag_bad_index = c.input("bad_index")
    flag_readonly = c.input("read_only")
    flag_bad_value = c.input("bad_value")
    flag_bad_names = c.input("bad_names")

    op_press = op[OP_INDEX["press"]]
    op_release = op[OP_INDEX["release"]]
    op_set_control = op[OP_INDEX["set_control"]]
    op_toggle = op[OP_INDEX["toggle"]]
    op_set_switch = op[OP_INDEX["set_switch"]]
    op_tick = op[OP_INDEX["tick"]]
    op_read = op[OP_INDEX["read"]]
    op_write = op[OP_INDEX["write"]]
    op_latch = op[OP_INDEX["latch"]]
    op_clear = op[OP_INDEX["clear"]]
    op_read_display = op[OP_INDEX["read_display"]]
    op_take = op[OP_INDEX["take_commands"]]
    op_reset = op[OP_INDEX["reset_panel"]]

    op_control = _or_reduce(c, (op_press, op_release, op_set_control,
                                op_toggle, op_set_switch))
    op_names = or2(c, op_latch, op_clear)
    op_register = _or_reduce(c, (op_read, op_write, op_latch, op_clear,
                                 op_read_display))
    op_kind = or2(c, op_toggle, op_set_switch)
    op_level = or2(c, op_set_control, op_set_switch)

    # Error bus with explicit canonical validation priority; one error at most.
    e_unknown_control = and2(c, op_control, flag_unknown_control)
    prior = e_unknown_control
    e_kind = and2(c, and2(c, op_kind, flag_control_kind), not1(c, prior))
    prior = or2(c, prior, e_kind)
    e_level = and2(c, and2(c, op_level, flag_bad_level), not1(c, prior))
    prior = or2(c, prior, e_level)

    e_unknown_register = and2(c, op_register, flag_unknown_register)
    prior = or2(c, prior, e_unknown_register)
    e_bad_index = and2(c, and2(c, op_register, flag_bad_index),
                       not1(c, prior))
    prior = or2(c, prior, e_bad_index)
    e_bad_names = and2(c, and2(c, op_names, flag_bad_names), not1(c, prior))
    prior = or2(c, prior, e_bad_names)
    e_readonly = and2(c, and2(c, op_write, flag_readonly), not1(c, prior))
    prior = or2(c, prior, e_readonly)
    e_bad_value = and2(c, and2(c, op_write, flag_bad_value), not1(c, prior))
    prior = or2(c, prior, e_bad_value)

    high_one = _or_reduce(c, value[1:])
    high_fifteen = _or_reduce(c, value[15:])
    range_raw = or2(c, and2(c, width[0], high_one),
                    and2(c, width[1], high_fifteen))
    e_range = and2(c, and2(c, op_write, range_raw), not1(c, prior))

    error_bits = (e_unknown_control, e_kind, e_level, e_unknown_register,
                  e_bad_index, e_readonly, e_bad_value, e_range, e_bad_names)
    valid = not1(c, _or_reduce(c, error_bits))
    threshold_zero = threshold[0]
    panel_clear = and2(c, op_reset, valid)

    contact_next = []
    stable_next = []
    commit = []
    commands = []
    pending_next = []
    settle = []
    changed = []
    for i in range(len(CONTROLS)):
        selected = and2(c, and2(c, control[i], op_control), valid)
        not_selected = not1(c, selected)
        effective = mux2(c, selected, contact[i], level, not_selected)
        difference = xor2(c, effective, stable[i])

        pairs = [and2(c, pending[i][p], threshold[t])
                 for p in range(MAX_DEBOUNCE + 1)
                 for t in range(1, min(p + 1, MAX_DEBOUNCE) + 1)]
        held = and2(c, difference, _or_reduce(c, pairs))
        settle.append(held)
        changed.append(difference)

        immediate = and2(c, selected,
                         and2(c, difference, threshold_zero))
        on_scan = and2(c, op_tick, held)
        committed = and2(c, valid, or2(c, immediate, on_scan))
        commit.append(committed)

        settled = mux2(c, committed, stable[i], effective, not1(c, committed))
        contact_next.append(mux2(c, panel_clear, effective, c.zero,
                                 not1(c, panel_clear)))
        stable_next.append(mux2(c, panel_clear, settled, c.zero,
                                not1(c, panel_clear)))
        commands.append(and2(c, committed,
                             or2(c, switch_kind[i], effective)))

        advance = and2(c, and2(c, op_tick, valid),
                       and2(c, difference, not1(c, held)))
        not_advance = not1(c, advance)
        # A commit, an explicit contact write and a panel clear all reset the
        # pending counter to count zero; only an unfinished scan advances it.
        reset_pending = or2(c, panel_clear, committed)
        not_reset_pending = not1(c, reset_pending)
        row = []
        for k in range(MAX_DEBOUNCE + 1):
            # Count zero is one-hot bit 0, never an all-zero bus.
            zero_bit = c.one if k == 0 else c.zero
            cleared = mux2(c, selected, pending[i][k], zero_bit, not_selected)
            shifted = pending[i][k - 1] if k >= 1 else c.zero
            stepped = mux2(c, advance, cleared, shifted, not_advance)
            row.append(mux2(c, reset_pending, stepped, zero_bit,
                            not_reset_pending))
        pending_next.append(tuple(row))

    command_any = _or_reduce(c, commands)
    command_tick_delta = and2(c, op_tick, command_any)
    queue_cleared = and2(c, valid, or2(c, op_take, op_reset))
    tick_advanced = and2(c, valid, op_tick)
    tick_cleared = and2(c, valid, op_reset)

    write_accepted = and2(c, valid, op_write)
    reg_any = _or_reduce(c, register)
    address_active = and2(c, valid, op_register)
    address_valid = and2(c, address_active, reg_any)
    address = tuple(and2(c, address_active, wire) for wire in register)

    use_value = write_accepted
    use_bank = and2(c, and2(c, valid, reg_any), or2(c, op_read, op_latch))
    use_display = and2(c, and2(c, valid, reg_any), op_read_display)
    data_low = tuple(or2(c, and2(c, use_value, value[k]),
                         or2(c, and2(c, use_bank, bank_low[k]),
                             and2(c, use_display, display_low[k])))
                     for k in range(LAMP_OBSERVE_BITS))

    latch_any = and2(c, and2(c, valid, op_latch), reg_any)
    clear_any = and2(c, valid,
                     or2(c, op_reset, and2(c, op_clear, reg_any)))
    not_latch_any = not1(c, latch_any)
    display_low_next = tuple(
        and2(c, not1(c, clear_any),
             mux2(c, latch_any, display_low[k], bank_low[k], not_latch_any))
        for k in range(LAMP_OBSERVE_BITS))

    display_latched_next = []
    for i, wire in enumerate(display_latched):
        latch_i = and2(c, latch_any, register[i])
        clear_i = and2(c, valid,
                       or2(c, op_reset, and2(c, op_clear, register[i])))
        base = mux2(c, latch_i, wire, c.one, not1(c, latch_i))
        display_latched_next.append(
            mux2(c, clear_i, base, c.zero, not1(c, clear_i)))

    c.output_bus("contact_next", contact_next)
    c.output_bus("stable_next", stable_next)
    c.output_bus("commit", commit)
    c.output_bus("command", commands)
    c.output("command_tick_delta", command_tick_delta)
    c.output("queue_cleared", queue_cleared)
    c.output("tick_advanced", tick_advanced)
    c.output("tick_cleared", tick_cleared)
    for i, row in enumerate(pending_next):
        c.output_bus(f"pending_next{i}_", row)
    c.output_bus("display_latched_next", display_latched_next)
    c.output_bus("display_low_next", display_low_next)
    c.output_bus("data_low", data_low)
    c.output("write_accepted", write_accepted)
    c.output_bus("address", address)
    c.output("address_valid", address_valid)
    c.output_bus("error", error_bits)
    return c


def resources():
    """Functional resource counts of a freshly built circuit."""
    result = dict(build_circuit().resources())
    result.setdefault("packages", result["quad_nand_packages"])
    result.setdefault("depth", result["max_logic_depth"])
    result.setdefault("part", "KR1554LA3")
    result.setdefault("sections_per_package", 4)
    return result


def make_inputs(snap, spec):
    """Build a complete binary input map for :func:`build_circuit`.

    X/Z snapshot levels, invalid indices and unsupported operation
    descriptions are refused explicitly.  Canonical-invalid operands (unknown
    control, wrong kind, bad level, unknown register, read-only cell, oversized
    value) are represented by flag inputs so the NAND error bus can show them.
    """
    if not isinstance(snap, Mapping):
        raise TypeError("snapshot must be a mapping")
    if not isinstance(spec, Mapping):
        raise TypeError("spec must be a mapping")
    spec = dict(spec)
    op = spec.get("op")
    if op not in OP_INDEX:
        raise UnsupportedSequence(f"unknown operation {op!r}", spec)
    if op == "tick":
        scans = spec.get("scans", 1)
        if type(scans) is not int or isinstance(scans, bool) or scans != 1:
            raise UnsupportedSequence(
                "the circuit observes exactly one panel scan; decompose "
                "multi-scan ticks into single scans", spec, f"scans={scans!r}")
        spec["scans"] = 1

    inputs = {}
    inputs.update(bus_inputs("op", len(OPS), 1 << OP_INDEX[op]))

    name = spec.get("control")
    control_index = (CONTROLS.index(name)
                     if type(name) is str and name in CONTROLS else None)
    inputs.update(bus_inputs(
        "control", len(CONTROLS),
        1 << control_index if control_index is not None else 0))
    switch_mask = sum(1 << i for i, control_name in enumerate(CONTROLS)
                      if CONTROL_KINDS[control_name] == "switch")
    inputs.update(bus_inputs("switch_kind", len(CONTROLS), switch_mask))

    for i, control_name in enumerate(CONTROLS):
        row = snap["controls"][control_name]
        inputs[f"contact{i}"] = _bit(row["contact"], f"contact[{control_name}]")
        inputs[f"stable{i}"] = _bit(row["active"], f"active[{control_name}]")
        count = _index(row["pending"], MAX_DEBOUNCE + 1,
                       f"pending[{control_name}]")
        inputs.update(bus_inputs(f"pending{i}_", MAX_DEBOUNCE + 1, 1 << count))

    debounce = snap["debounce_ticks"]
    if (debounce is Logic.X or debounce is Logic.Z
            or debounce in ("X", "Z")):
        raise ValueError("debounce_ticks must be binary; X/Z is not accepted")
    if type(debounce) is not int or isinstance(debounce, bool):
        raise TypeError("debounce_ticks must be an integer")
    if not 0 <= debounce <= MAX_DEBOUNCE:
        raise UnsupportedSequence(
            f"debounce {debounce} exceeds the {MAX_DEBOUNCE}-scan threshold bus",
            spec, f"debounce_ticks={debounce}")
    inputs.update(bus_inputs("threshold", MAX_DEBOUNCE + 1, 1 << debounce))
    inputs["level"] = _level_from_spec(spec, snap)

    keys, error = _register_keys(spec)
    flags = _classify(spec, snap)
    for code in ERROR_CODES:
        if code != "value_range":  # derived inside the NAND graph, not an input
            inputs[code] = int(flags[code])

    inputs.update(bus_inputs(
        "register", len(PANEL_REGISTER_ORDER),
        sum(1 << PANEL_REGISTER_ORDER.index(key) for key in keys)))
    first = _observed_key(keys)
    width = PANEL_REGISTER_BITS[first] if first is not None else 0
    width_index = {1: 0, 15: 1, 48: 2}.get(width)
    inputs.update(bus_inputs(
        "width", 3, 1 << width_index if width_index is not None else 0))

    raw_value = spec.get("value")
    value = raw_value if type(raw_value) is int and 0 <= raw_value < (1 << VALUE_WIDTH) else 0
    inputs.update(bus_inputs("value", VALUE_WIDTH, value))

    bank_value = snap["registers"][first] if first is not None else 0
    display_value = snap["display_values"][first] if first is not None else None
    inputs.update(bus_inputs("bank_low", LAMP_OBSERVE_BITS,
                             int(bank_value) & ((1 << LAMP_OBSERVE_BITS) - 1)))
    inputs.update(bus_inputs(
        "display_low", LAMP_OBSERVE_BITS,
        (int(display_value) if display_value is not None else 0)
        & ((1 << LAMP_OBSERVE_BITS) - 1)))
    inputs.update(bus_inputs(
        "display_latched", len(PANEL_REGISTER_ORDER),
        sum(1 << i for i, latched in enumerate(snap["display_latched"])
            if _bit(latched, f"display_latched[{PANEL_REGISTER_ORDER[i]}]"))))
    return inputs


def _decode(outputs):
    pending = tuple(
        _onehot_index(outputs, f"pending_next{i}_", MAX_DEBOUNCE + 1)
        for i in range(len(CONTROLS)))
    return {
        "contact_levels": tuple(_output_bit(outputs, f"contact_next{i}")
                                for i in range(len(CONTROLS))),
        "control_levels": tuple(_output_bit(outputs, f"stable_next{i}")
                                for i in range(len(CONTROLS))),
        "pending_ticks": pending,
        "commit": tuple(_output_bit(outputs, f"commit{i}")
                        for i in range(len(CONTROLS))),
        "commands": tuple(_output_bit(outputs, f"command{i}")
                          for i in range(len(CONTROLS))),
        "command_tick_delta": _output_bit(outputs, "command_tick_delta"),
        "queue_cleared": _output_bit(outputs, "queue_cleared"),
        "tick_advanced": _output_bit(outputs, "tick_advanced"),
        "tick_cleared": _output_bit(outputs, "tick_cleared"),
        "display_latched": tuple(_output_bit(outputs, f"display_latched_next{i}")
                                 for i in range(len(PANEL_REGISTER_ORDER))),
        "display_low": _output_bus(outputs, "display_low_next",
                                   LAMP_OBSERVE_BITS),
        "data_low": _output_bus(outputs, "data_low", LAMP_OBSERVE_BITS),
        "write_accepted": _output_bit(outputs, "write_accepted"),
        "address_valid": _output_bit(outputs, "address_valid"),
        "address_index": (_first_high_index(outputs, "address",
                                            len(PANEL_REGISTER_ORDER))
                          if _output_bit(outputs, "address_valid") else 0),
        "errors": tuple(_output_bit(outputs, f"error{i}")
                        for i in range(len(ERROR_CODES))),
        "timing_status": TIMING_STATUS,
    }


def probe(inputs, circuit=None):
    """Evaluate a complete input map and decode deterministic outputs."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    return _decode(circuit.evaluate(inputs))


def probe_step(snap, spec, circuit=None):
    """Observe one operation from a canonical snapshot without mutating it."""
    return probe(make_inputs(snap, spec), circuit=circuit)


def snapshot(block):
    """Read-only snapshot of a canonical panel; no private object is exposed."""
    if not isinstance(block, PanelBlock):
        raise TypeError("block must be a PanelBlock")
    report = block.report()
    return {
        "tick": report["state"]["tick"],
        "debounce_ticks": block.debounce_ticks,
        "controls": {
            name: {
                "contact": report["buttons"][name]["contact"],
                "active": report["buttons"][name]["active"],
                "pending": report["buttons"][name]["pending_ticks"],
            }
            for name in CONTROLS
        },
        "commands": tuple((command.control, command.kind, command.value,
                           command.tick)
                          for command in block.pending_commands),
        "display_latched": tuple(report["lamps"][name]["latched"]
                                 for name in PANEL_REGISTER_ORDER),
        "display_values": {name: report["lamps"][name]["value"]
                           for name in PANEL_REGISTER_ORDER},
        "registers": {name: block.read_register(name)
                      for name in PANEL_REGISTER_ORDER},
    }


def _names_have_bad_index(names):
    """Whether a latch/clear name set contains the unindexed ``M`` name."""
    if names is None:
        return False
    if isinstance(names, str):
        return names == "M"
    try:
        items = tuple(names)
    except TypeError:
        return False
    return any(item == "M" for item in items)


def _error_code(exc, spec):
    """Map a canonical exception to the one-hot error bus code."""
    op = spec["op"]
    if isinstance(exc, UnknownControl):
        return "unknown_control"
    if isinstance(exc, ControlKindError):
        return "control_kind"
    if isinstance(exc, ReadOnlyRegister):
        return "read_only"
    if isinstance(exc, UnknownRegister):
        return "unknown_register"
    if op in CONTROL_OPS:
        name = spec.get("control")
        if type(name) is not str or name not in CONTROL_KINDS:
            return "unknown_control"
        return "bad_level"
    if op in NAMES_OPS:
        if _names_have_bad_index(spec.get("names")) or isinstance(exc, ValueError):
            return "bad_index"
        return "bad_names"
    if op in REGISTER_OPS:
        if (spec.get("register") == "M"
                or spec.get("index") not in (None, 0)):
            return "bad_index"
        if op == "write":
            value = spec.get("value")
            if (isinstance(exc, ValueError) and type(value) is int
                    and 0 <= value < (1 << VALUE_WIDTH)):
                return "value_range"
            return "bad_value"
        return "bad_index"
    return "none"


def _expected_commit(before, spec, error_code):
    """Pure commit expectation from a pre-operation snapshot."""
    bits = [0] * len(CONTROLS)
    if error_code != "none":
        return tuple(bits)
    op = spec["op"]
    threshold = before["debounce_ticks"]
    if op == "tick":
        for i, name in enumerate(CONTROLS):
            row = before["controls"][name]
            if (row["contact"] != row["active"] and threshold > 0
                    and row["pending"] + 1 >= threshold):
                bits[i] = 1
        return tuple(bits)
    if op in CONTROL_OPS:
        name = spec.get("control")
        if type(name) is str and name in CONTROLS:
            i = CONTROLS.index(name)
            level = _level_from_spec(spec, before)
            if threshold == 0 and level != before["controls"][name]["active"]:
                bits[i] = 1
    return tuple(bits)


def _low8(value):
    return int(value) & ((1 << LAMP_OBSERVE_BITS) - 1) if isinstance(value, int) else 0


def _expected(before, after, spec, result, exception):
    error_code = _error_code(exception, spec) if exception is not None else "none"
    new_commands = after["commands"][len(before["commands"]):]
    command_bits = tuple(int(any(command[0] == name for command in new_commands))
                         for name in CONTROLS)
    keys, _ = _register_keys(spec)
    first = _observed_key(keys)
    display = after["display_values"].get(first) if first is not None else None

    op = spec["op"]
    if exception is not None:
        data_low = 0
    elif op == "write":
        data_low = _low8(result)
    elif op in ("read", "read_display"):
        data_low = _low8(result)
    elif op == "latch" and isinstance(result, Mapping) and first is not None:
        data_low = _low8(result.get(first))
    else:
        data_low = 0

    return {
        "contact_levels": tuple(int(after["controls"][name]["contact"])
                                for name in CONTROLS),
        "control_levels": tuple(int(after["controls"][name]["active"])
                                for name in CONTROLS),
        "pending_ticks": tuple(after["controls"][name]["pending"]
                               for name in CONTROLS),
        "commit": _expected_commit(before, spec, error_code),
        "commands": command_bits,
        "command_tick_delta": int(bool(new_commands)
                                  and new_commands[0][3] == before["tick"] + 1),
        "queue_cleared": int(error_code == "none"
                             and op in ("take_commands", "reset_panel")),
        "tick_advanced": int(after["tick"] == before["tick"] + 1),
        "tick_cleared": int(error_code == "none" and op == "reset_panel"),
        "display_latched": tuple(int(value) for value in
                                 after["display_latched"]),
        "display_low": _low8(display),
        "data_low": data_low,
        "write_accepted": int(error_code == "none" and op == "write"),
        "address_valid": int(error_code == "none" and first is not None),
        "address_index": (PANEL_REGISTER_ORDER.index(first)
                          if error_code == "none" and first is not None else 0),
        "errors": tuple(int(name == error_code) for name in ERROR_CODES),
        "exception": error_code,
    }


def _input_view(inputs):
    """Compact deterministic view of inputs stored with a comparison."""
    return {
        "op": OPS[next(i for i in range(len(OPS)) if inputs[f"op{i}"] == 1)],
        "control": CONTROLS[next(i for i in range(len(CONTROLS))
                                 if inputs[f"control{i}"] == 1)]
        if any(inputs[f"control{i}"] == 1 for i in range(len(CONTROLS))) else None,
        "level": inputs["level"],
        "debounce": next(i for i in range(MAX_DEBOUNCE + 1)
                         if inputs[f"threshold{i}"] == 1),
        "register": next((PANEL_REGISTER_ORDER[i]
                          for i in range(len(PANEL_REGISTER_ORDER))
                          if inputs[f"register{i}"] == 1), None),
        "value": sum((1 << i) for i in range(VALUE_WIDTH)
                     if inputs[f"value{i}"] == 1),
        "errors": {name: inputs[name] for name in ERROR_CODES
                   if inputs.get(name)},
    }


class PanelBlockNetlist:
    """Observe-only cross-check of the logical panel NAND graph.

    Every operation is executed on a private ``PanelBlock`` instance.  The
    caller's panel, if any, is only read through :meth:`snapshot`; it is never
    accepted for execution or mutation.
    """

    def __init__(self, debounce_ticks=0):
        self.canonical = PanelBlock(debounce_ticks=debounce_ticks)
        self.circuit = build_circuit()
        self.reset_observations()

    def snapshot(self, block=None):
        return snapshot(self.canonical if block is None else block)

    def reset_observations(self):
        """Clear observations only; keep the private panel and circuit intact."""
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._ops = Counter()
        self._refusals = []
        return self

    def resources(self):
        raw = build_circuit().resources()
        return {
            "nand_gates": raw["nand_gates"],
            "packages": raw["quad_nand_packages"],
            "quad_nand_packages": raw["quad_nand_packages"],
            "depth": raw["max_logic_depth"],
            "max_logic_depth": raw["max_logic_depth"],
            "unused_nand_sections": raw["unused_nand_sections"],
            "part": PART,
            "sections_per_package": SECTIONS_PER_PACKAGE,
            "max_internal_input_loads": raw["max_internal_input_loads"],
            "scope": ("functional four-NAND package allocation, not an "
                      "electrically qualified BOM"),
        }

    def probe(self, inputs):
        return probe(inputs, circuit=self.circuit)

    def probe_step(self, snap, spec):
        return probe_step(snap, spec, circuit=self.circuit)

    def _refuse(self, reason, spec=None, detail=None, error=UnsupportedSequence):
        record = {"reason": reason,
                  "spec": dict(spec) if isinstance(spec, Mapping) else spec,
                  "detail": detail, "error": error.__name__}
        self._refusals.append(record)
        return error(reason, spec, detail)

    def _apply(self, spec):
        block = self.canonical
        op = spec["op"]
        if op in ("press", "release"):
            return getattr(block, op)(spec.get("control"))
        if op == "set_control":
            return block.set_control(spec.get("control"), spec.get("level"))
        if op == "toggle":
            return block.toggle(spec.get("control"))
        if op == "set_switch":
            return block.set_switch(spec.get("control"), spec.get("on"))
        if op == "tick":
            return block.tick(spec.get("scans", 1))
        if op == "read":
            return block.read_register(spec.get("register"), spec.get("index"))
        if op == "write":
            return block.write_register(spec.get("register"), spec.get("value"),
                                        spec.get("index"))
        if op == "latch":
            return block.latch(spec.get("names"))
        if op == "clear":
            return block.clear(spec.get("names"))
        if op == "read_display":
            return block.read_display(spec.get("register"), spec.get("index"))
        if op == "take_commands":
            return block.take_commands()
        if op == "reset_panel":
            return block.reset_panel()
        raise UnsupportedSequence(f"unknown operation {op!r}", spec)

    def step(self, spec, overrides=None):
        """Compare one panel operation; overrides only perturb expectations."""
        if not isinstance(spec, Mapping):
            raise TypeError("spec must be a mapping")
        if overrides is not None and not isinstance(overrides, Mapping):
            raise TypeError("overrides must be a mapping or None")
        spec = dict(spec)
        before = self.snapshot()
        inputs = make_inputs(before, spec)
        observed = self.probe(inputs)
        result, exception = None, None
        try:
            result = self._apply(spec)
        except (PanelError, TypeError, ValueError) as exc:
            exception = exc
        after = self.snapshot()
        expected = _expected(before, after, spec, result, exception)
        if overrides:
            unknown = set(overrides) - set(COMPARE_FIELDS)
            if unknown:
                raise UnsupportedSequence(
                    f"unknown comparison fields: {sorted(unknown)}", spec)
            expected.update(dict(overrides))
        return self._record(spec, before, after, inputs, expected, observed,
                            exception)

    def _record(self, spec, before, after, inputs, expected, observed,
                exception):
        compared = {}
        for field in COMPARE_FIELDS:
            want, got = expected[field], observed[field]
            compared[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "index": len(self._mismatches),
                    "case": len(self._cases),
                    "spec": dict(spec),
                    "field": field,
                    "expected": want,
                    "observed": got,
                    "before": before,
                    "after": after,
                    "inputs": _input_view(inputs),
                })
        record = {
            "case": len(self._cases),
            "spec": dict(spec),
            "before": before,
            "after": after,
            "inputs": _input_view(inputs),
            "exception": type(exception).__name__ if exception else None,
            "fields": compared,
        }
        self._cases.append(record)
        self._ops[spec["op"]] += 1
        return record

    def _merge(self, other):
        if not isinstance(other, PanelBlockNetlist):
            raise TypeError("other must be a PanelBlockNetlist")
        self._compared += other._compared
        self._cases.extend(dict(case) for case in other._cases)
        self._ops.update(other._ops)
        self._mismatches.extend(dict(item) for item in other._mismatches)
        self._refusals.extend(dict(item) for item in other._refusals)
        for index, item in enumerate(self._mismatches):
            item["index"] = index
        return self

    def compare_transitions(self):
        """Button press/release edges and switch positions in both directions."""
        net = type(self)()
        for spec in (
                {"op": "press", "control": "START"},
                {"op": "press", "control": "START"},  # held, no repeat
                {"op": "release", "control": "START"},  # no request
                {"op": "press", "control": "START"},
                {"op": "set_switch", "control": "STOP", "on": True},
                {"op": "toggle", "control": "STOP"},
                {"op": "toggle", "control": "STOP"},
                {"op": "set_switch", "control": "LOAD", "on": True},
                {"op": "set_switch", "control": "LOAD", "on": True},
                {"op": "take_commands"},
        ):
            net.step(spec)
        net.step({"op": "press", "control": "RESET"})
        net.step({"op": "release", "control": "RESET"})
        self._merge(net)
        return self

    def compare_directed(self):
        """Debounce boundaries, register address/data and lamp transitions."""
        net = type(self)()
        net.compare_transitions()
        for spec in (
                {"op": "write", "register": "K", "value": 0o1234},
                {"op": "write", "register": "H", "value": 1},
                {"op": "write", "register": "A", "value": (1 << 47) + 5},
                {"op": "write", "register": "Y", "value": 0x1234_5678_9ABC},
                {"op": "write", "register": "M", "index": 3, "value": 0o777},
                {"op": "read", "register": "M", "index": 3},
                {"op": "latch", "names": None},
                {"op": "write", "register": "K", "value": 0b101},
                {"op": "read_display", "register": "K"},
                {"op": "clear", "names": ("K",)},
                {"op": "read_display", "register": "K"},
                {"op": "latch", "names": ("K", "H", "M0")},
                {"op": "clear", "names": None},
        ):
            net.step(spec)
        self._merge(net)

        debounced = type(self)(debounce_ticks=2)
        debounced.verify([
            {"op": "press", "control": "STEP"},
            {"op": "tick"},
            {"op": "tick"},
            {"op": "release", "control": "STEP"},
            {"op": "tick"},
            {"op": "press", "control": "STEP"},
            {"op": "tick"},
            {"op": "take_commands"},
        ])
        self._merge(debounced)
        return self

    def compare_boundary(self):
        """Width edges, debounce edges, latch/clear sets and register limits."""
        net = type(self)(debounce_ticks=MAX_DEBOUNCE)
        for spec in (
                {"op": "write", "register": "H", "value": 1},
                {"op": "write", "register": "K", "value": (1 << 15) - 1},
                {"op": "write", "register": "A", "value": (1 << 48) - 1},
                {"op": "latch", "names": None},
                {"op": "press", "control": "START"},
                {"op": "tick"},
                {"op": "tick"},
                {"op": "tick"},
                {"op": "tick"},
                {"op": "tick"},
                {"op": "take_commands"},
                {"op": "clear", "names": ("K", "H", "A", "Y", "M0")},
        ):
            net.step(spec)
        self._merge(net)
        zero = type(self)(debounce_ticks=0)
        zero.verify([
            {"op": "press", "control": "RESET"},
            {"op": "tick"},
            {"op": "take_commands"},
        ])
        self._merge(zero)
        return self

    def compare_simultaneous(self):
        """Several pending controls settle in the same logical scan."""
        net = type(self)(debounce_ticks=3)
        net.verify([
            {"op": "press", "control": "START"},
            {"op": "press", "control": "RESET"},
            {"op": "press", "control": "STEP"},
            {"op": "set_switch", "control": "STOP", "on": True},
            {"op": "set_switch", "control": "LOAD", "on": True},
            {"op": "tick"},
            {"op": "tick"},
            {"op": "tick"},
            {"op": "take_commands"},
        ])
        net.verify([
            {"op": "release", "control": "START"},
            {"op": "set_switch", "control": "STOP", "on": False},
            {"op": "tick"},
            {"op": "tick"},
            {"op": "tick"},
            {"op": "take_commands"},
        ])
        net.verify([
            {"op": "press", "control": "STEP"},
            {"op": "tick"},
            {"op": "tick"},  # a short bounce is abandoned
            {"op": "release", "control": "STEP"},
            {"op": "tick"},
            {"op": "tick"},
            {"op": "tick"},
        ])
        self._merge(net)
        return self

    def compare_reset(self):
        """reset_panel clears panel state but never the canonical registers."""
        net = type(self)(debounce_ticks=1)
        net.verify([
            {"op": "write", "register": "A", "value": 0x1234},
            {"op": "set_switch", "control": "STOP", "on": True},
            {"op": "press", "control": "START"},
            {"op": "tick"},
            {"op": "tick"},
            {"op": "latch", "names": None},
            {"op": "reset_panel"},
            {"op": "read", "register": "A"},
            {"op": "read_display", "register": "A"},
            {"op": "take_commands"},
        ])
        self._merge(net)
        return self

    def compare_invalid_inputs(self):
        """Undefined operands produce explicit error outputs, not silent zero."""
        net = type(self)()
        for spec in (
                {"op": "press", "control": "RUN"},
                {"op": "press", "control": 1},
                {"op": "set_control", "control": "START", "level": 1},
                {"op": "toggle", "control": "START"},
                {"op": "set_switch", "control": "RESET", "on": True},
                {"op": "write", "register": "R", "value": 1},
                {"op": "write", "register": "M", "index": 16, "value": 1},
                {"op": "write", "register": "M0", "value": 0},
                {"op": "write", "register": "K", "value": 1 << 15},
                {"op": "write", "register": "H", "value": -1},
                {"op": "read", "register": "M3", "index": 1},
                {"op": "latch", "names": ("K", "R")},
                {"op": "clear", "names": 123},
        ):
            snap = net.snapshot()
            net.step(spec)
            self.assertEqualSnapshot(snap, net.snapshot())
        self._merge(net)
        return self

    @staticmethod
    def assertEqualSnapshot(before, after):
        if before != after:
            raise AssertionError("invalid operand mutated the canonical panel")

    def verify(self, specs):
        """Run a directed sequence of operation mappings."""
        return [self.step(spec) for spec in specs]

    def compare_pseudorandom(self, seed=20261127, steps=240):
        """Deterministic pseudorandom operation stream over private state."""
        if type(seed) is not int or isinstance(seed, bool):
            raise TypeError("seed must be an integer")
        if type(steps) is not int or isinstance(steps, bool) or steps < 0:
            raise ValueError("steps must be a non-negative integer")
        rng = random.Random(seed)
        writable = tuple(name for name in PANEL_REGISTER_ORDER
                         if name != "M0")
        for _ in range(steps):
            choice = rng.randrange(12)
            if choice == 0:
                spec = {"op": "press", "control": rng.choice(BUTTONS)}
            elif choice == 1:
                spec = {"op": "release", "control": rng.choice(BUTTONS)}
            elif choice == 2:
                spec = {"op": "set_switch", "control": rng.choice(SWITCHES),
                        "on": bool(rng.getrandbits(1))}
            elif choice == 3:
                spec = {"op": "toggle", "control": rng.choice(SWITCHES)}
            elif choice in (4, 5):
                spec = {"op": "tick"}
            elif choice == 6:
                name = rng.choice(writable)
                width = PANEL_REGISTER_BITS[name]
                spec = {"op": "write", "register": name,
                        "value": rng.randrange(1 << width)}
            elif choice == 7:
                spec = {"op": "read", "register": rng.choice(PANEL_REGISTER_ORDER)}
            elif choice == 8:
                names = rng.sample(PANEL_REGISTER_ORDER, rng.randrange(1, 4))
                spec = {"op": "latch", "names": tuple(names)}
            elif choice == 9:
                spec = {"op": "clear", "names": rng.choice(
                    (None, ("K",), ("A", "Y")))}
            elif choice == 10:
                spec = {"op": "take_commands"}
            else:
                spec = {"op": "reset_panel"}
            self.step(spec)
        return steps

    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": [dict(item) for item in self._mismatches],
            "mismatch_count": len(self._mismatches),
            "cases": len(self._cases),
            "operations": dict(sorted(self._ops.items())),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS) + list(CANONICAL_ASSUMPTIONS),
            "unmodelled": list(UNMODELLED) + list(CANONICAL_UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "refusals": list(self._refusals),
            "compare_fields": list(COMPARE_FIELDS),
            "error_codes": list(ERROR_CODES),
            "max_debounce": MAX_DEBOUNCE,
            "value_width": VALUE_WIDTH,
            "lamp_observe_bits": LAMP_OBSERVE_BITS,
            "network": {
                "controls": "five contacts observed in one logical scan",
                "debounce": "one-hot pending/threshold, commit at pending+1 >= threshold",
                "commands": "button rising edges and switch position changes",
                "register": "one-hot address with width-checked data bus",
                "lamps": "per-row latch/clear with an eight-bit observed window",
                "errors": "one-hot validation code with canonical priority",
                "timing": "zero-delay topological, no ns claim",
            },
            "scope": ("observe/reference NAND graph; the private PanelBlock "
                      "is the only panel state owner and executor"),
            "state_owner": "chips.panel_block.PanelBlock (private instance)",
            "sources": [
                "chips/panel_block.py",
                "chips/netlist.py",
                "docs/archive/parallel-waves.md",
            ],
        }

    def export(self, path):
        """Write a report to a new file only; an existing file is an error."""
        path = Path(path)
        text = json.dumps(self.report(), indent=2, sort_keys=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
        return path


__all__ = [
    "ASSUMPTIONS", "BLOCK", "COMPARE_FIELDS", "CONTROL_OPS", "ERROR_CODES",
    "LAMP_OBSERVE_BITS", "MAX_DEBOUNCE", "OPS", "PART", "REGISTER_OPS",
    "SCHEMA", "SECTIONS_PER_PACKAGE", "TIMING_STATUS", "UNMODELLED",
    "VALUE_WIDTH", "PanelBlockNetlist", "UnsupportedSequence", "build_circuit",
    "make_inputs", "probe", "probe_step", "resources", "snapshot",
]
