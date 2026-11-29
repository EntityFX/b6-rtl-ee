"""Explicit NAND observe/reference network for logical CLK phases and reset.

The graph in this module observes the *logical* contract of
``chips.clock_reset.ClockReset``: an ordered phase tuple, ``tick()`` as one
abstract phase step, a full pass as one logical cycle, deterministic ordering
of the actions inside a step, clock-enable/stop gating and the reset hold with
a pending, phase-synchronised release.  ``reset(cycles)`` is the general clear:
it asserts reset, loads the hold, realigns the phase to the first phase and
cancels a pending release.  It does not rewind tick/cycle counters or clear any
machine state.

This is an acyclic, zero-delay reference circuit.  It has no second scheduler,
no oscillator, no divider, no nanoseconds, no edge rate and no electrical clock
tree.  The only source of executed state is a private ``ClockReset`` instance;
the circuit is evaluated from read-only snapshots and every output is compared
with the canonical post-operation state.  Mismatches are recorded, never
patched away, and comparisons never touch a caller's clock instance.

All resource counts are functional KR1554LA3 four-section NAND allocations only.
``timing_status`` is ``unknown`` and ``verified`` is always ``False``.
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

from clock_reset import (  # noqa: E402
    ASSUMPTIONS as CANONICAL_ASSUMPTIONS,
    DEFAULT_PHASES, RESET_ASSERTED, RESET_RELEASING, RESET_RELEASED,
    RESET_STATES, TIMING_STATUS, UNMODELLED as CANONICAL_UNMODELLED,
    ClockPhases, ClockReset,
)
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, logic, mux2, not1, or2,
)

SCHEMA = "besm6-clock-reset-netlist-v1"
BLOCK = "CLK (logical phases, enable, general clear, reset sequencing)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
MAX_PHASES = 8
MAX_HOLD = 8  # one-hot hold bus represents 0..8 whole logical cycles

COMMANDS = ("none", "tick", "reset", "release", "stop", "start",
            "enable", "disable", "align")
COMMAND_INDEX = {name: index for index, name in enumerate(COMMANDS)}

COMPARE_FIELDS = (
    "step_taken", "gated", "cycle_done", "hold_decrement", "hold_expired",
    "at_release_phase", "release_done", "pending_release", "asserted_next",
    "enabled_next", "stopped_next", "is_running_next", "general_clear",
    "phase_aligned", "pending_cleared", "reset_state", "phase_next_index",
    "hold_next_index",
)

ASSUMPTIONS = (
    "The phase order is a project choice (default P1..P4), fixed and validated "
    "by ClockPhases; it is not a C# hardware fact.",
    "One tick is one abstract phase step and a full pass through the phase "
    "tuple is one logical cycle; no duration is attached to either.",
    "Step priority is fixed: a new reset command overrides align and tick; "
    "a tick advances and decrements the hold at the wrap phase before the "
    "release condition is checked; a gated tick performs no action at all.",
    "The hold bus is one-hot with values 0..8 cycles. A larger hold or a "
    "release that cannot finish inside an explicit tick budget is refused, "
    "never silently clipped or deferred.",
    "Deassertion needs an asserted reset, an expired hold, an explicit release "
    "request and the current phase equal to release_phase; release at the "
    "wrap phase therefore happens in the same tick as the decrement.",
    "Clock enable and stop gate logical ticks only; they do not advance the "
    "phase, counters or reset hold and do not create an edge.",
    "The circuit observes one private ClockReset instance from read-only "
    "snapshots; it stores no phase, hold, pending request or counter of its own.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no pinout, propagation delay, fan-out or electrical BOM is claimed.",
)

UNMODELLED = (
    "quartz oscillator, divider ratio, real frequency, period and edge rate",
    "electrical clock tree, fanout, skew, termination and glitch-free gating",
    "nanoseconds, gate delays, setup/hold/recovery/removal and metastability",
    "phase overlap, non-overlap, dead time and minimum pulse width",
    "power-on reset, anti-bounce filtering and asynchronous reset recovery",
    "second event scheduler, equal-time callback queues and elapsed wall time",
    "pin numbers, package wiring and an electrically qualified BOM",
    "a second clock, reset owner or machine state cache",
)


class UnsupportedSequence(RuntimeError):
    """Explicit refusal of a command/state the network cannot express."""

    def __init__(self, reason, command=None, detail=None):
        self.reason = reason
        self.command = command
        self.detail = detail
        text = f"unsupported clock/reset sequence: {reason}"
        if command is not None:
            text += f" (command={command!r})"
        if detail is not None:
            text += f" [{detail}]"
        super().__init__(text)


class UnsatisfiableHold(UnsupportedSequence):
    """A hold cannot expire within the given budget or clock configuration."""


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


def _overlap(c, left, right):
    """One-hot match of two buses as a NAND OR of bitwise NAND ANDs."""
    return _or_reduce(c, [and2(c, a, b) for a, b in zip(left, right)])


def build_circuit():
    """Build a fresh acyclic NAND network for one observed clock step."""
    c = Circuit("besm6-clock-reset")
    phase = c.input_bus("phase", MAX_PHASES)
    release_phase = c.input_bus("release_phase", MAX_PHASES)
    wrap_phase = c.input_bus("wrap_phase", MAX_PHASES)
    first_phase = c.input_bus("first_phase", MAX_PHASES)
    align_phase = c.input_bus("align_phase", MAX_PHASES)
    hold = c.input_bus("hold", MAX_HOLD + 1)
    hold_load = c.input_bus("hold_load", MAX_HOLD + 1)
    cmd = c.input_bus("cmd", len(COMMANDS))
    reset_asserted = c.input("reset_asserted")
    release_requested = c.input("release_requested")
    enabled = c.input("enabled")
    stopped = c.input("stopped")

    cmd_tick = cmd[COMMAND_INDEX["tick"]]
    cmd_reset = cmd[COMMAND_INDEX["reset"]]
    cmd_release = cmd[COMMAND_INDEX["release"]]
    cmd_stop = cmd[COMMAND_INDEX["stop"]]
    cmd_start = cmd[COMMAND_INDEX["start"]]
    cmd_enable = cmd[COMMAND_INDEX["enable"]]
    cmd_disable = cmd[COMMAND_INDEX["disable"]]
    cmd_align = cmd[COMMAND_INDEX["align"]]

    not_stopped = not1(c, stopped)
    running = and2(c, enabled, not_stopped)
    do_step = and2(c, cmd_tick, running)
    not_step = not1(c, do_step)
    not_reset = not1(c, cmd_reset)
    not_align = not1(c, cmd_align)

    # A wrap is observed from the current phase against an explicit one-hot
    # wrap marker; it is not a second counter of elapsed ticks.
    wrap_match = _overlap(c, phase, wrap_phase)
    hold_expired_before = hold[0]
    hold_decrement = and2(
        c, and2(c, do_step, wrap_match),
        and2(c, reset_asserted, not1(c, hold_expired_before)))

    not_decrement = not1(c, hold_decrement)
    shifted_hold = [
        mux2(c, hold_decrement, hold[i],
             hold[i + 1] if i < MAX_HOLD else c.zero, not_decrement)
        for i in range(MAX_HOLD + 1)
    ]
    # General clear loads the requested hold; otherwise a wrap decrements it.
    hold_next = [
        mux2(c, cmd_reset, wire, hold_load[i], not_reset)
        for i, wire in enumerate(shifted_hold)
    ]

    # The wrap marker closes the ring at the canonical phase count, not at the
    # width of the physical bus; unused high phase wires stay at zero.
    not_wrap = not1(c, wrap_match)
    wrapped_phase = []
    for i in range(MAX_PHASES):
        previous = and2(c, phase[i - 1], not_wrap) if i else c.zero
        wrapped_phase.append(
            or2(c, previous, and2(c, wrap_match, first_phase[i])))
    stepped_phase = [
        mux2(c, do_step, phase[i], wrapped_phase[i], not_step)
        for i in range(MAX_PHASES)
    ]
    aligned_phase = [
        mux2(c, cmd_align, stepped_phase[i], align_phase[i], not_align)
        for i in range(MAX_PHASES)
    ]
    phase_next = [
        mux2(c, cmd_reset, aligned_phase[i], first_phase[i], not_reset)
        for i in range(MAX_PHASES)
    ]

    at_release_phase = _overlap(c, phase_next, release_phase)
    hold_expired_next = hold_next[0]
    # The release condition is sampled after the phase step/hold decrement.
    try_release = or2(c, cmd_release, do_step)
    request_present = or2(c, release_requested, cmd_release)
    release_now = and2(
        c, and2(c, reset_asserted, request_present),
        and2(c, and2(c, hold_expired_next, at_release_phase), try_release))

    requested_next = and2(
        c, and2(c, request_present, not1(c, cmd_reset)),
        not1(c, release_now))
    asserted_next = or2(
        c, cmd_reset, and2(c, reset_asserted, not1(c, release_now)))
    enabled_next = or2(c, and2(c, enabled, not1(c, cmd_disable)), cmd_enable)
    stopped_next = or2(c, and2(c, stopped, not1(c, cmd_start)), cmd_stop)
    running_next = and2(c, enabled_next, not1(c, stopped_next))

    released = not1(c, asserted_next)
    releasing = and2(
        c, asserted_next,
        and2(c, requested_next,
             and2(c, hold_expired_next, not1(c, at_release_phase))))
    asserted = and2(
        c, asserted_next,
        not1(c, and2(c, requested_next, hold_expired_next)))

    gated = and2(c, cmd_tick, not1(c, running))
    cycle_done = and2(c, do_step, wrap_match)
    phase_aligned = or2(c, cmd_reset, cmd_align)
    pending_cleared = and2(c, cmd_reset, release_requested)

    c.output("step_taken", do_step)
    c.output("gated", gated)
    c.output("cycle_done", cycle_done)
    c.output("hold_decrement", hold_decrement)
    c.output("hold_expired", hold_expired_next)
    c.output("at_release_phase", at_release_phase)
    c.output("release_done", release_now)
    c.output("pending_release", requested_next)
    c.output("asserted_next", asserted_next)
    c.output("enabled_next", enabled_next)
    c.output("stopped_next", stopped_next)
    c.output("is_running_next", running_next)
    c.output("general_clear", cmd_reset)
    c.output("phase_aligned", phase_aligned)
    c.output("pending_cleared", pending_cleared)
    c.output_bus("reset_state", (asserted, releasing, released))
    c.output_bus("phase_next", phase_next)
    c.output_bus("hold_next", hold_next)
    return c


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


def _onehot_index(outputs, prefix, width):
    ones = [i for i in range(width)
            if _output_bit(outputs, f"{prefix}{i}") == 1]
    if len(ones) != 1:
        raise ValueError(
            f"Output bus {prefix} is not a deterministic one-hot value: {ones}")
    return ones[0]


def make_inputs(snapshot, command, *, cycles=None, target_phase=None):
    """Build a complete binary input map for :func:`build_circuit`.

    X/Z snapshot levels are rejected explicitly: the comparator never coerces
    an unknown level to zero.  Direct circuit evaluation with raw X/Z inputs is
    allowed and propagates X, as tested separately.
    """
    if not isinstance(snapshot, Mapping):
        raise TypeError("snapshot must be a mapping")
    if command not in COMMAND_INDEX:
        raise UnsupportedSequence(f"unknown command {command!r}", command)
    phases = ClockPhases(tuple(snapshot.get("phases", DEFAULT_PHASES)))
    if len(phases) > MAX_PHASES:
        raise UnsupportedSequence(
            f"phase count {len(phases)} exceeds the {MAX_PHASES}-phase bus",
            command, f"phases={phases.as_list()}")

    phase_index = _index(snapshot["phase_index"], len(phases), "phase_index")
    release_index = phases.index(snapshot["release_phase"])
    hold = _index(snapshot["hold"], MAX_HOLD + 1, "reset_hold_remaining")
    target_index = 0
    if target_phase is not None:
        target_index = phases.index(target_phase)
    if command == "align" and target_phase is None:
        raise UnsupportedSequence("align requires target_phase", command)

    load = 0
    if command == "reset":
        if type(cycles) is not int or isinstance(cycles, bool):
            raise TypeError("reset cycles must be an integer")
        if not 1 <= cycles <= MAX_HOLD:
            raise UnsupportedSequence(
                f"hold {cycles!r} is outside 1..{MAX_HOLD} whole cycles",
                command)
        load = 1 << cycles
    elif cycles is not None:
        raise UnsupportedSequence("cycles are only valid for reset", command)

    inputs = {}
    inputs.update(bus_inputs("cmd", len(COMMANDS),
                             1 << COMMAND_INDEX[command]))
    inputs.update(bus_inputs("phase", MAX_PHASES, 1 << phase_index))
    inputs.update(bus_inputs("release_phase", MAX_PHASES, 1 << release_index))
    inputs.update(bus_inputs("wrap_phase", MAX_PHASES,
                             1 << (len(phases) - 1)))
    inputs.update(bus_inputs("first_phase", MAX_PHASES, 1))
    inputs.update(bus_inputs("align_phase", MAX_PHASES, 1 << target_index))
    inputs.update(bus_inputs("hold", MAX_HOLD + 1, 1 << hold))
    inputs.update(bus_inputs("hold_load", MAX_HOLD + 1, load))
    inputs["reset_asserted"] = _bit(snapshot["reset_asserted"],
                                    "reset_asserted")
    inputs["release_requested"] = _bit(snapshot["release_requested"],
                                       "release_requested")
    inputs["enabled"] = _bit(snapshot["clock_enable"], "clock_enable")
    inputs["stopped"] = _bit(snapshot["stopped"], "stopped")
    return inputs


def _decode(outputs):
    states = tuple(_output_bit(outputs, f"reset_state{i}")
                   for i in range(len(RESET_STATES)))
    if states not in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
        raise ValueError(f"reset_state is not deterministic one-hot: {states}")
    state = RESET_STATES[states.index(1)]
    return {
        "step_taken": _output_bit(outputs, "step_taken"),
        "gated": _output_bit(outputs, "gated"),
        "cycle_done": _output_bit(outputs, "cycle_done"),
        "hold_decrement": _output_bit(outputs, "hold_decrement"),
        "hold_expired": _output_bit(outputs, "hold_expired"),
        "at_release_phase": _output_bit(outputs, "at_release_phase"),
        "release_done": _output_bit(outputs, "release_done"),
        "pending_release": _output_bit(outputs, "pending_release"),
        "asserted_next": _output_bit(outputs, "asserted_next"),
        "enabled_next": _output_bit(outputs, "enabled_next"),
        "stopped_next": _output_bit(outputs, "stopped_next"),
        "is_running_next": _output_bit(outputs, "is_running_next"),
        "general_clear": _output_bit(outputs, "general_clear"),
        "phase_aligned": _output_bit(outputs, "phase_aligned"),
        "pending_cleared": _output_bit(outputs, "pending_cleared"),
        "reset_state": state,
        "phase_next_index": _onehot_index(outputs, "phase_next", MAX_PHASES),
        "hold_next_index": _onehot_index(outputs, "hold_next", MAX_HOLD + 1),
        "timing_status": TIMING_STATUS,
    }


def probe(inputs, circuit=None):
    """Evaluate a complete input map and decode deterministic outputs."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    return _decode(circuit.evaluate(inputs))


def probe_step(snapshot, command, *, cycles=None, target_phase=None,
               circuit=None):
    """Observe one step from a canonical snapshot without mutating anything."""
    return probe(
        make_inputs(snapshot, command, cycles=cycles,
                    target_phase=target_phase), circuit=circuit)


def snapshot(clock):
    """Read-only snapshot of a canonical clock; no private object is exposed."""
    if not isinstance(clock, ClockReset):
        raise TypeError("clock must be a ClockReset")
    report = clock.report()
    return {
        "phases": tuple(clock.phases.names),
        "phase_index": clock.phase_index,
        "phase": clock.phase,
        "release_phase": clock.release_phase,
        "clock_enable": clock.clock_enable,
        "stopped": report["stopped"],
        "is_running": report["is_running"],
        "reset_asserted": clock.reset_asserted,
        "hold": clock.reset_hold_remaining,
        "release_requested": clock.release_requested,
        "reset_state": clock.reset_state,
        "tick_count": clock.tick_count,
        "clock_cycles": clock.clock_cycles,
        "reset_assertions": clock.reset_assertions,
        "reset_releases": clock.reset_releases,
    }


def _input_view(inputs):
    """Compact deterministic view of the inputs stored with a comparison."""
    return {
        "command": next(COMMANDS[i] for i in range(len(COMMANDS))
                        if inputs[f"cmd{i}"] == 1),
        "phase": next(i for i in range(MAX_PHASES)
                      if inputs[f"phase{i}"] == 1),
        "release_phase": next(i for i in range(MAX_PHASES)
                              if inputs[f"release_phase{i}"] == 1),
        "wrap_phase": next(i for i in range(MAX_PHASES)
                           if inputs[f"wrap_phase{i}"] == 1),
        "hold": next(i for i in range(MAX_HOLD + 1)
                     if inputs[f"hold{i}"] == 1),
        "hold_load": next((i for i in range(MAX_HOLD + 1)
                           if inputs[f"hold_load{i}"] == 1), None),
        "reset_asserted": inputs["reset_asserted"],
        "release_requested": inputs["release_requested"],
        "enabled": inputs["enabled"],
        "stopped": inputs["stopped"],
    }


class ClockResetNetlist:
    """Observe-only cross-check of the logical CLK/reset NAND graph.

    Every operation is executed on a private ``ClockReset`` instance.  The
    caller's clock, if any, is never accepted for execution or mutation; its
    snapshot can be read for comparison with :meth:`snapshot`.
    """

    def __init__(self, phases=None, release_phase=None, clock_enable=True):
        self.canonical = ClockReset(phases=phases, release_phase=release_phase,
                                    clock_enable=clock_enable)
        self.circuit = build_circuit()
        self.reset_observations()

    @property
    def phases(self):
        return self.canonical.phases

    def snapshot(self, clock=None):
        return snapshot(self.canonical if clock is None else clock)

    def reset_observations(self):
        """Clear observations only; keep the private clock and circuit intact."""
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._commands = Counter()
        self._refusals = []
        return self

    def resources(self):
        raw = self.circuit.resources()
        return {
            "nand_gates": raw["nand_gates"],
            "packages": raw["quad_nand_packages"],
            "depth": raw["max_logic_depth"],
            "unused_nand_sections": raw["unused_nand_sections"],
            "part": PART,
            "sections_per_package": SECTIONS_PER_PACKAGE,
            "max_internal_input_loads": raw["max_internal_input_loads"],
            "scope": ("functional four-NAND package allocation, not an "
                      "electrically qualified BOM"),
        }

    def probe(self, inputs):
        return probe(inputs, circuit=self.circuit)

    def probe_step(self, snap, command, *, cycles=None, target_phase=None):
        return probe_step(snap, command, cycles=cycles,
                          target_phase=target_phase, circuit=self.circuit)

    def _refuse(self, reason, command=None, detail=None, error=UnsupportedSequence):
        record = {"reason": reason, "command": command, "detail": detail,
                  "error": error.__name__}
        self._refusals.append(record)
        return error(reason, command, detail)

    def _apply(self, command, cycles, target_phase):
        clock = self.canonical
        if command == "tick":
            return clock.tick()
        if command == "reset":
            return clock.reset(cycles)
        if command == "release":
            return clock.release_reset()
        if command == "stop":
            return clock.stop()
        if command == "start":
            return clock.start()
        if command == "enable":
            clock.clock_enable = True
            return None
        if command == "disable":
            clock.clock_enable = False
            return None
        if command == "align":
            clock.phase = target_phase
            return None
        return None

    @staticmethod
    def _expected(before, after, command):
        ticks = after["tick_count"] - before["tick_count"]
        hold_before = before["hold"]
        return {
            "step_taken": int(ticks == 1),
            "gated": int(command == "tick" and ticks == 0),
            "cycle_done": int(after["clock_cycles"] - before["clock_cycles"] == 1),
            "hold_decrement": int(
                command == "tick" and hold_before > 0
                and after["hold"] == hold_before - 1),
            "hold_expired": int(after["hold"] == 0),
            "at_release_phase": int(after["phase"] == after["release_phase"]),
            "release_done": int(
                after["reset_releases"] - before["reset_releases"] == 1),
            "pending_release": int(after["release_requested"]),
            "asserted_next": int(after["reset_asserted"]),
            "enabled_next": int(after["clock_enable"]),
            "stopped_next": int(after["stopped"]),
            "is_running_next": int(after["is_running"]),
            "general_clear": int(command == "reset"),
            "phase_aligned": int(command in ("reset", "align")),
            "pending_cleared": int(command == "reset"
                                   and before["release_requested"]),
            "reset_state": after["reset_state"],
            "phase_next_index": after["phase_index"],
            "hold_next_index": after["hold"],
        }

    def _record(self, command, before, after, inputs, expected, observed):
        compared = {}
        for field in COMPARE_FIELDS:
            want, got = expected[field], observed[field]
            compared[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "index": len(self._mismatches),
                    "case": len(self._cases),
                    "command": command,
                    "field": field,
                    "expected": want,
                    "observed": got,
                    "before": before,
                    "after": after,
                    "inputs": _input_view(inputs),
                })
        record = {
            "case": len(self._cases),
            "command": command,
            "before": before,
            "after": after,
            "inputs": _input_view(inputs),
            "fields": compared,
        }
        self._cases.append(record)
        self._commands[command] += 1
        return record

    def step(self, command, *, cycles=None, target_phase=None, overrides=None):
        """Compare one operation; ``overrides`` only perturbs the expected
        record to exercise mismatch logging, never the canonical clock."""
        if overrides is not None and not isinstance(overrides, Mapping):
            raise TypeError("overrides must be a mapping or None")
        before = self.snapshot()
        if command == "release" and not before["reset_asserted"]:
            raise self._refuse("release requires an asserted reset", command)
        inputs = make_inputs(before, command, cycles=cycles,
                             target_phase=target_phase)
        observed = self.probe(inputs)
        self._apply(command, cycles, target_phase)
        after = self.snapshot()
        expected = self._expected(before, after, command)
        if overrides:
            unknown = set(overrides) - set(COMPARE_FIELDS)
            if unknown:
                raise UnsupportedSequence(
                    f"unknown comparison fields: {sorted(unknown)}", command)
            expected.update(dict(overrides))
        return self._record(command, before, after, inputs, expected, observed)

    def verify_sequence(self, sequence):
        """Run a directed sequence of ``'tick'``/``('reset', n)`` style steps."""
        records = []
        for item in sequence:
            if isinstance(item, str):
                command, cycles, target = item, None, None
            elif isinstance(item, (tuple, list)):
                if not item or not isinstance(item[0], str) or len(item) > 3:
                    raise UnsupportedSequence(f"invalid command item: {item!r}")
                command = item[0]
                cycles = item[1] if len(item) > 1 else None
                target = item[2] if len(item) > 2 else None
            elif isinstance(item, Mapping):
                command = item.get("op")
                if not isinstance(command, str):
                    raise UnsupportedSequence(f"invalid command item: {item!r}")
                cycles = item.get("cycles")
                target = item.get("target_phase")
                unknown = set(item) - {"op", "cycles", "target_phase"}
                if unknown:
                    raise UnsupportedSequence(
                        f"unknown command keys: {sorted(unknown)}", command)
            else:
                raise TypeError(f"invalid command item: {item!r}")
            records.append(self.step(command, cycles=cycles,
                                     target_phase=target))
        return records

    def _merge(self, other):
        if not isinstance(other, ClockResetNetlist):
            raise TypeError("other must be a ClockResetNetlist")
        self._compared += other._compared
        self._cases.extend(dict(record) for record in other._cases)
        self._commands.update(other._commands)
        self._mismatches.extend(dict(item) for item in other._mismatches)
        self._refusals.extend(dict(item) for item in other._refusals)
        for index, item in enumerate(self._mismatches):
            item["index"] = index
        return self

    def compare_directed(self):
        """Fixed phase walk, gating, hold/release and synchronized release."""
        self.verify_sequence([
            "tick", "tick", "tick", "tick", "tick", "tick", "tick", "tick",
            ("disable",), "tick", ("enable",), "tick",
            ("stop",), "tick", ("start",), "tick",
        ])
        sync = type(self)(release_phase="P3")
        sync.verify_sequence([
            ("reset", 1), ("release",),
        ] + ["tick"] * 6)
        self._merge(sync)
        single = type(self)(phases=("S",), release_phase="S")
        single.verify_sequence(["tick", "tick", ("reset", 1), ("release",)])
        self._merge(single)
        wide_phases = tuple(f"Q{i}" for i in range(MAX_PHASES))
        wide = type(self)(phases=wide_phases,
                          release_phase=wide_phases[-1])
        wide.verify_sequence([("reset", 1), ("release",)]
                             + ["tick"] * (2 * MAX_PHASES + 1))
        self._merge(wide)
        disabled = type(self)(clock_enable=False)
        disabled.verify_sequence([
            "tick", ("reset", 1), ("release",), "tick",
            ("enable",),
        ] + ["tick"] * 4)
        self._merge(disabled)
        return self

    def compare_boundary(self):
        """Phase-count edges, release-phase edges and hold boundaries."""
        layouts = (
            (("S",), "S"),
            (("A", "B"), "B"),
            (DEFAULT_PHASES, DEFAULT_PHASES[-1]),
            (tuple(f"Q{i}" for i in range(MAX_PHASES)), f"Q{MAX_PHASES - 1}"),
        )
        for phases, release_phase in layouts:
            count = len(phases)
            release_index = phases.index(release_phase)
            net = type(self)(phases=phases, release_phase=release_phase)
            net.verify_sequence(
                ["tick"] * (2 * count)
                + [("reset", 1), ("release",)]
                + ["tick"] * (2 * count + release_index))
            self._merge(net)
        for cycles in (1, MAX_HOLD):
            net = type(self)()
            net.verify_sequence([("reset", cycles)]
                                + ["tick"] * (cycles * len(self.phases))
                                + [("release",)])
            self._merge(net)
        return self

    def compare_repeated_reset(self):
        """A second assertion restarts the hold and clears a pending release."""
        self.verify_sequence([
            ("reset", 1), ("release",),
            "tick", "tick", "tick", "tick",
            ("reset", 3), ("release",), "tick",
            ("reset", 2),
            "tick", "tick", "tick", "tick",
            "tick", "tick", "tick", "tick",
            ("release",),
        ])
        return self

    def compare_hold_budget(self, cycles, budget, *, phases=None,
                            release_phase=None, clock_enable=True):
        """Compare a hold only if it can finish inside ``budget`` ticks."""
        if type(cycles) is not int or isinstance(cycles, bool):
            raise TypeError("cycles must be an integer")
        if type(budget) is not int or isinstance(budget, bool):
            raise TypeError("budget must be an integer")
        phases_obj = ClockPhases(tuple(DEFAULT_PHASES if phases is None
                                       else phases))
        if len(phases_obj) > MAX_PHASES:
            raise self._refuse(
                f"phase count {len(phases_obj)} exceeds {MAX_PHASES}",
                "reset", error=UnsupportedSequence)
        if not 1 <= cycles <= MAX_HOLD:
            raise self._refuse(
                f"hold {cycles} is outside 1..{MAX_HOLD} whole cycles",
                "reset", error=UnsupportedSequence)
        if not clock_enable:
            raise self._refuse(
                "clock is disabled, so the hold can never expire",
                "reset", error=UnsatisfiableHold)
        release_index = phases_obj.index(
            phases_obj.names[0] if release_phase is None else release_phase)
        needed = cycles * len(phases_obj) + release_index
        if budget < needed:
            raise self._refuse(
                f"hold {cycles} cycles needs {needed} ticks to release; "
                f"budget is {budget}", "release",
                f"phases={phases_obj.as_list()}", UnsatisfiableHold)
        net = type(self)(phases=phases_obj, release_phase=release_phase,
                         clock_enable=clock_enable)
        net.verify_sequence([("reset", cycles), ("release",)]
                            + ["tick"] * needed)
        self._merge(net)
        return needed

    def compare_impossible_hold(self):
        """Refuse infeasible holds explicitly and keep one feasible contrast."""
        try:
            self.compare_hold_budget(MAX_HOLD + 1, 64)
        except UnsupportedSequence:
            pass
        try:
            self.compare_hold_budget(2, 3)
        except UnsatisfiableHold:
            pass
        try:
            self.compare_hold_budget(1, 8, clock_enable=False)
        except UnsatisfiableHold:
            pass
        self.compare_hold_budget(1, 4)
        return list(self._refusals)

    def compare_pseudorandom(self, seed=20261127, steps=240):
        """Deterministic pseudorandom command stream over private state."""
        if type(seed) is not int or isinstance(seed, bool):
            raise TypeError("seed must be an integer")
        if type(steps) is not int or isinstance(steps, bool) or steps < 0:
            raise ValueError("steps must be a non-negative integer")
        rng = random.Random(seed)
        for _ in range(steps):
            before = self.snapshot()
            choices = ["tick", "tick", "tick", "align", "stop", "start",
                       "enable", "disable", "reset"]
            if before["reset_asserted"]:
                choices.append("release")
            command = rng.choice(choices)
            cycles = rng.randint(1, MAX_HOLD) if command == "reset" else None
            target = (rng.choice(self.phases.names)
                      if command == "align" else None)
            self.step(command, cycles=cycles, target_phase=target)
        return steps

    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": [dict(item) for item in self._mismatches],
            "mismatch_count": len(self._mismatches),
            "cases": len(self._cases),
            "commands": dict(sorted(self._commands.items())),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS) + list(CANONICAL_ASSUMPTIONS),
            "unmodelled": list(UNMODELLED) + list(CANONICAL_UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "refusals": list(self._refusals),
            "phases": list(self.phases.names),
            "release_phase": self.canonical.release_phase,
            "max_hold": MAX_HOLD,
            "max_phases": MAX_PHASES,
            "compare_fields": list(COMPARE_FIELDS),
            "network": {
                "phase_order": "one-hot phase bus with fixed one-hot wrap marker",
                "clock_enable": "step_gate = enable & ~stop, no edge modelled",
                "hold": "one-hot 0..8 cycle counter, decremented at wrap only",
                "general_clear": "reset asserts, loads hold, realigns, clears pending",
                "release": "request & expired hold & release_phase & try",
                "event_order": "reset > align > tick; decrement before release",
                "timing": "zero-delay topological, no ns claim",
            },
            "scope": ("observe/reference NAND graph; the private ClockReset "
                      "is the only state owner and executor"),
            "state_owner": "chips.clock_reset.ClockReset (private instance)",
            "sources": [
                "chips/clock_reset.py",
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
    "ASSUMPTIONS", "BLOCK", "COMMANDS", "COMPARE_FIELDS", "DEFAULT_PHASES",
    "MAX_HOLD", "MAX_PHASES", "PART", "RESET_ASSERTED", "RESET_RELEASING",
    "RESET_RELEASED", "RESET_STATES", "SCHEMA", "SECTIONS_PER_PACKAGE",
    "TIMING_STATUS", "UNMODELLED", "ClockResetNetlist", "UnsupportedSequence",
    "UnsatisfiableHold", "build_circuit", "make_inputs", "probe", "probe_step",
    "snapshot",
]
