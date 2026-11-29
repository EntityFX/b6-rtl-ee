"""Explicit NAND observe/reference network for the canonical event loop.

The graph in this module observes the *logical* contract of
:class:`event_loop.EventLoop`: deterministic order of equal-time events,
monotonic time, explicit refusal of a scheduling request in the past, delta
steps for zero-delay propagation, an empty queue and a fresh-instance reset.
It is one fresh acyclic ``Circuit`` built from the real ``netlist`` primitives;
it stores no event, no time, no sequence counter and no pending queue.

The canonical ``EventLoop``/``TimedCircuit`` pair remains the only owner of the
event heap and of the current time.  Every comparison below executes on a
private ``EventLoop``; a caller-owned loop may be read by :func:`probe_loop`
but is never stepped or mutated.  Differences are recorded, never patched.

All time inputs are small integer *event ranks* derived from the canonical
trace, not physical nanoseconds or wall-clock values.  Declared gate timings
are used only as abstract integer-valued units so canonical time stays
integral; no timing value is exported by this module.  ``timing_status`` is
``unknown`` and ``verified`` is always ``False``.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
import json
import math
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from event_loop import EventLoop, EventLoopError  # noqa: E402
from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, mux2, not1, or2,
    xor2,
)
from timing import GateTiming  # noqa: E402

SCHEMA = "besm6-event-loop-netlist-v1"
BLOCK = "event loop (order, monotonic time, past refusal, delta steps)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

# Input domains.  These are ordinal ranks, not durations or frequencies.
TIME_BITS = 8
DELTA_BITS = 4
SEQ_BITS = 4
MAX_TIME = (1 << TIME_BITS) - 1
MAX_DELTA = (1 << DELTA_BITS) - 1
MAX_SEQ = (1 << SEQ_BITS) - 1
PROBE_DEPTH = 2
DECLARED_DELAY_UNITS = 2  # abstract declared unit; never reported as ns

SCALAR_OUTPUTS = (
    "past_reject", "accept", "reject_no_timing", "monotonic_ok",
    "time_unchanged", "queue_empty", "queue_empty_next", "empty_step_ok",
    "delta_overflow", "delta_zero", "reset_clears",
    "tie_first_a", "tie_first_b", "tie_time_lt", "tie_time_eq",
    "tie_delta_lt", "tie_delta_eq", "tie_seq_lt",
)
BUS_OUTPUTS = (("time_next", TIME_BITS), ("delta_next", DELTA_BITS))
COMPARE_FIELDS = SCALAR_OUTPUTS + tuple(name for name, _ in BUS_OUTPUTS)
EXTRA_FIELDS = ("wire",)  # canonical wire order, not a NAND graph output

ASSUMPTIONS = (
    "One canonical EventLoop/TimedCircuit instance owns the event heap, the "
    "current time, cancellation tokens and the insertion sequence; this graph "
    "only decides and compares, it is not a second scheduler.",
    "Time inputs are small integer event ranks taken from the canonical "
    "trace. They are not nanoseconds, calendar time or elapsed wall time.",
    "Declared GateTiming entries carry one abstract integer-valued unit so "
    "the canonical time stays integral; no duration is claimed or exported.",
    "The observed heap key is (time, delta, sequence): a lower time wins; at "
    "equal time a lower delta wins; at equal time and delta the earlier "
    "insertion sequence wins.",
    "Delta counts zero-delay propagation slots in the canonical trace. No "
    "gate delay, pin-to-pin delay, frequency or clock period is modelled.",
    "A scheduling request whose rank precedes the current rank, or one made "
    "without declared timing, is refused explicitly; it is never clipped to "
    "the current rank and never silently skipped.",
    "Reset means a fresh canonical EventLoop instance plus cleared "
    "observations; the canonical loop has no time rewind and this graph never "
    "rewrites its state.",
    "All comparisons run on private EventLoop instances. A caller's loop is "
    "read-only through probe_loop() and is never stepped or mutated.",
    "Four-state values are preserved: X/Z are never turned into zero; probe() "
    "refuses to decode a non-binary output.",
    "KR1554LA3 is the functional four-section NAND package used for counts "
    "only; no pinout, electrical qualification or BOM is claimed.",
)

UNMODELLED = (
    "wall-clock time, host timers, background threads and OS schedulers",
    "calendar time, external time sources and real-time callbacks",
    "nanoseconds, datasheet delays, setup/hold and gate electrical delay",
    "clock rate, frequency, period, skew, fanout-dependent delay and jitter",
    "pin numbers, package wiring, unused-section tie-offs and a physical BOM",
    "the event heap itself: this graph never stores or schedules an event",
    "instruction semantics, guest handlers, device I/O and machine state",
    "temperature, supply corners, crosstalk and board measurements",
)


class EventLoopNetlistError(RuntimeError):
    """A vector or operation the observe network cannot honestly express."""


class UnsupportedEvent(EventLoopNetlistError):
    """Explicit refusal of an unknown/out-of-domain event or operation."""


def _int_field(value, width, name):
    if isinstance(value, bool) or type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value < (1 << width):
        raise UnsupportedEvent(
            f"{name} must be in 0..{(1 << width) - 1}: {value!r}")
    return value


def _bit(value, name):
    if isinstance(value, bool):
        value = int(value)
    if type(value) is not int or value not in (0, 1):
        raise UnsupportedEvent(f"{name} must be a single bit")
    return value


def _rank(value, name="time_rank"):
    """Convert a canonical integral time value to an abstract event rank."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a real number")
    number = float(value)
    if not math.isfinite(number) or number < 0 or number != int(number):
        raise UnsupportedEvent(f"{name} must be a finite non-negative integer")
    return _int_field(int(number), TIME_BITS, name)


def _or_reduce(circuit, wires):
    current = list(wires)
    if not current:
        return circuit.zero
    while len(current) > 1:
        current = [
            or2(circuit, current[i], current[i + 1])
            if i + 1 < len(current) else current[i]
            for i in range(0, len(current), 2)
        ]
    return current[0]


def _compare(circuit, left, right):
    """Return ``(lt, eq)`` for two equal-width buses, compared MSB-first."""
    left, right = tuple(left), tuple(right)
    if not left or len(left) != len(right):
        raise ValueError("Comparison buses must have equal positive width")
    lt, eq = circuit.zero, circuit.one
    for a, b in reversed(tuple(zip(left, right))):
        bit_lt = and2(circuit, not1(circuit, a), b)
        bit_eq = not1(circuit, xor2(circuit, a, b))
        lt = or2(circuit, lt, and2(circuit, eq, bit_lt))
        eq = and2(circuit, eq, bit_eq)
    return lt, eq


def build_circuit():
    """Build a fresh acyclic NAND network for one observed event decision."""
    c = Circuit("besm6-event-loop-netlist")
    now = c.input_bus("now", TIME_BITS)
    candidate = c.input_bus("candidate", TIME_BITS)
    time_a = c.input_bus("time_a", TIME_BITS)
    time_b = c.input_bus("time_b", TIME_BITS)
    delta_a = c.input_bus("delta_a", DELTA_BITS)
    delta_b = c.input_bus("delta_b", DELTA_BITS)
    seq_a = c.input_bus("seq_a", SEQ_BITS)
    seq_b = c.input_bus("seq_b", SEQ_BITS)
    schedule = c.input("schedule")
    horizon_request = c.input("horizon_request")
    declared = c.input("declared_timing")
    have_pending = c.input("have_pending")
    zero_delay = c.input("zero_delay")
    quiescent = c.input("quiescent")
    reset = c.input("reset")

    # Admission at the current rank: earlier is a past scheduling request.
    past, equal = _compare(c, candidate, now)
    later = not1(c, or2(c, past, equal))
    monotonic_ok = or2(c, later, equal)
    past_reject = and2(c, schedule, past)
    reject_no_timing = and2(c, horizon_request, not1(c, declared))
    accept = and2(
        c, and2(c, schedule, monotonic_ok),
        or2(c, not1(c, horizon_request), declared))

    # Equal-time priority: (time, delta, sequence), lower key first.
    tie_time_lt, tie_time_eq = _compare(c, time_a, time_b)
    tie_time_gt = not1(c, or2(c, tie_time_lt, tie_time_eq))
    tie_delta_lt, tie_delta_eq = _compare(c, delta_a, delta_b)
    tie_delta_gt = not1(c, or2(c, tie_delta_lt, tie_delta_eq))
    tie_seq_lt, tie_seq_eq = _compare(c, seq_a, seq_b)
    tie_seq_gt = not1(c, or2(c, tie_seq_lt, tie_seq_eq))
    tie_first_a = or2(
        c, tie_time_lt,
        and2(c, tie_time_eq,
             or2(c, tie_delta_lt,
                 and2(c, tie_delta_eq, tie_seq_lt))))
    tie_first_b = or2(
        c, tie_time_gt,
        and2(c, tie_time_eq,
             or2(c, tie_delta_gt, and2(c, tie_delta_eq, tie_seq_gt))))

    # One zero-delay propagation slot increments the delta by exactly one.
    delta_next, delta_overflow = adder(
        c, delta_a, (c.zero,) * DELTA_BITS, zero_delay)
    delta_zero = not1(c, _or_reduce(c, delta_a))

    # Value network for the rank after the observed step; it never clocks.
    take = and2(c, accept, not1(c, reset))
    take_bar = not1(c, take)
    held = tuple(
        mux2(c, take, now[i], candidate[i], select_bar=take_bar)
        for i in range(TIME_BITS)
    )
    reset_bar = not1(c, reset)
    time_next = tuple(
        mux2(c, reset, held[i], c.zero, select_bar=reset_bar)
        for i in range(TIME_BITS)
    )

    queue_empty = not1(c, have_pending)
    queue_empty_next = or2(c, quiescent, reset)
    empty_step_ok = and2(
        c, and2(c, queue_empty, not1(c, schedule)), not1(c, zero_delay))
    reset_clears = and2(
        c, reset, and2(c, not1(c, _or_reduce(c, time_next)),
                       queue_empty_next))

    c.output("past_reject", past_reject)
    c.output("accept", accept)
    c.output("reject_no_timing", reject_no_timing)
    c.output("monotonic_ok", monotonic_ok)
    c.output("time_unchanged", equal)
    c.output("queue_empty", queue_empty)
    c.output("queue_empty_next", queue_empty_next)
    c.output("empty_step_ok", empty_step_ok)
    c.output("delta_overflow", delta_overflow)
    c.output("delta_zero", delta_zero)
    c.output("reset_clears", reset_clears)
    c.output("tie_first_a", tie_first_a)
    c.output("tie_first_b", tie_first_b)
    c.output("tie_time_lt", tie_time_lt)
    c.output("tie_time_eq", tie_time_eq)
    c.output("tie_delta_lt", tie_delta_lt)
    c.output("tie_delta_eq", tie_delta_eq)
    c.output("tie_seq_lt", tie_seq_lt)
    c.output_bus("time_next", time_next)
    c.output_bus("delta_next", delta_next)
    return c


def make_inputs(now=0, candidate=None, time_a=0, time_b=0, delta_a=0,
                delta_b=0, seq_a=0, seq_b=0, *, schedule=0,
                horizon_request=0, declared_timing=1, have_pending=0,
                zero_delay=0, quiescent=1, reset=0, x_level=None,
                z_level=None):
    """Build a complete validated input map; X/Z may be injected explicitly."""
    if candidate is None:
        candidate = now
    widths = (
        ("now", TIME_BITS, now), ("candidate", TIME_BITS, candidate),
        ("time_a", TIME_BITS, time_a), ("time_b", TIME_BITS, time_b),
        ("delta_a", DELTA_BITS, delta_a), ("delta_b", DELTA_BITS, delta_b),
        ("seq_a", SEQ_BITS, seq_a), ("seq_b", SEQ_BITS, seq_b),
    )
    inputs = {}
    for name, width, value in widths:
        inputs.update(bus_inputs(name, width, _int_field(value, width, name)))
    inputs.update({
        "schedule": _bit(schedule, "schedule"),
        "horizon_request": _bit(horizon_request, "horizon_request"),
        "declared_timing": _bit(declared_timing, "declared_timing"),
        "have_pending": _bit(have_pending, "have_pending"),
        "zero_delay": _bit(zero_delay, "zero_delay"),
        "quiescent": _bit(quiescent, "quiescent"),
        "reset": _bit(reset, "reset"),
    })
    if x_level is not None and z_level is not None:
        raise UnsupportedEvent("use either x_level or z_level")
    for name, target in (("x_level", x_level), ("z_level", z_level)):
        if target is None:
            continue
        if not isinstance(target, str) or target not in inputs:
            raise UnsupportedEvent(f"unknown input to drive: {target!r}")
        inputs[target] = "X" if name == "x_level" else "Z"
    return inputs


def _snapshot(outputs):
    decoded = {}
    for name in SCALAR_OUTPUTS:
        level = outputs[name]
        if level is Logic.ONE:
            decoded[name] = 1
        elif level is Logic.ZERO:
            decoded[name] = 0
        else:
            raise UnsupportedEvent(
                f"output {name} is not binary: {level!r}")
    for name, width in BUS_OUTPUTS:
        try:
            decoded[name] = bus_value(outputs, name, width)
        except ValueError as exc:
            raise UnsupportedEvent(str(exc)) from exc
    return decoded


def probe_raw(inputs, circuit=None):
    """Evaluate one complete input map, refusing non-binary decoded outputs."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    if set(inputs) != set(make_inputs()):
        raise UnsupportedEvent("input map does not match the circuit")
    return _snapshot(circuit.evaluate(inputs))


def probe(circuit=None, **inputs):
    """Evaluate one validated vector through the observe network."""
    return probe_raw(make_inputs(**inputs), circuit=circuit)


def resources(circuit=None):
    """Counts taken from a fresh :func:`build_circuit` (or a supplied one)."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    raw = circuit.resources()
    packages = raw["quad_nand_packages"]
    return {
        "nand_gates": raw["nand_gates"],
        "packages": packages,
        "quad_nand_packages": packages,
        "depth": raw["max_logic_depth"],
        "max_logic_depth": raw["max_logic_depth"],
        "unused_nand_sections": raw["unused_nand_sections"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "max_internal_input_loads": raw["max_internal_input_loads"],
        "scope": "functional four-NAND package allocation, not an electrical BOM",
    }


def build_probe_circuit(depth=PROBE_DEPTH):
    """Tiny acyclic chain fed to the canonical loop; it is not a scheduler."""
    depth = _int_field(depth, DELTA_BITS + 1, "depth")
    if depth < 1:
        raise UnsupportedEvent("depth must be positive")
    c = Circuit("besm6-event-loop-probe")
    a, b = c.input("a"), c.input("b")
    wire = a
    for _ in range(depth):
        wire = c.nand(wire, wire)
    c.output("y", wire)
    c.output("b_level", b)
    return c


def snapshot(loop):
    """Read-only, integer-ranked view of a canonical EventLoop."""
    if not isinstance(loop, EventLoop):
        raise TypeError("loop must be an event_loop.EventLoop")
    report = loop.report()
    last = loop.steps[-1] if loop.steps else None
    return {
        "now_rank": _rank(loop.now),
        "timing_status": loop.timing_status,
        "timeline_known": loop.timeline_known,
        "steps": len(loop.steps),
        "pending_events": report["pending_events"],
        "quiescent": report["quiescent"],
        "events_last": report["events_last_step"],
        "delta_last": _int_field(last.delta if last else 0, DELTA_BITS,
                                 "delta"),
        "trace": tuple(
            (_rank(event.time, "trace_rank"),
             _int_field(event.delta, DELTA_BITS, "trace_delta"),
             event.wire, event.source)
            for event in (last.trace if last else ())
        ),
    }


def probe_loop(loop, circuit=None):
    """Read a caller-owned canonical loop without stepping or changing it."""
    return snapshot(loop)


class EventLoopNetlist:
    """Observe-only cross-check of the NAND graph with a private EventLoop."""

    def __init__(self, *, depth=PROBE_DEPTH, declared=True, max_events=200_000,
                 label="event-loop-netlist"):
        self.circuit = build_circuit()
        self.depth = depth
        self.declared = bool(declared)
        self.max_events = max_events
        self.label = label
        self.canonical = self._new_loop()
        self._reset_observations()

    def _new_loop(self):
        timings = None
        if self.declared:
            timings = tuple(
                GateTiming(DECLARED_DELAY_UNITS, source="logical-unit")
                for _ in range(self.depth)
            )
        return EventLoop(
            build_probe_circuit(self.depth), gate_timing=timings,
            max_events=self.max_events, label=self.label)

    # --------------------------------------------------------------- helpers
    def _reset_observations(self):
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self._refusals = []
        self._operations = Counter()
        return self

    def reset(self):
        """Fresh private canonical loop and cleared observations only."""
        self.canonical = self._new_loop()
        self._reset_observations()
        return self

    def resources(self):
        return resources(self.circuit)

    def probe(self, **inputs):
        return probe(circuit=self.circuit, **inputs)

    def probe_raw(self, inputs):
        return probe_raw(inputs, circuit=self.circuit)

    def _refuse(self, reason, operation, detail=None, error=UnsupportedEvent):
        record = {"reason": reason, "operation": operation,
                  "detail": detail, "error": error.__name__}
        self._refusals.append(record)
        return error(reason)

    def _record(self, case, operation, expected, observed, *, extra=None):
        if not isinstance(expected, Mapping) or not isinstance(observed, Mapping):
            raise TypeError("expected and observed must be mappings")
        allowed = set(COMPARE_FIELDS) | set(EXTRA_FIELDS)
        unknown = set(expected) - allowed
        if unknown:
            raise self._refuse(
                f"unknown comparison fields: {sorted(unknown)}", operation)
        fields = {}
        for field in sorted(expected):
            want, got = expected[field], observed[field]
            fields[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "index": len(self._mismatches),
                    "case": case,
                    "operation": operation,
                    "field": field,
                    "expected": want,
                    "observed": got,
                })
        record = {
            "case": case,
            "operation": operation,
            "fields": fields,
        }
        if extra:
            record.update(extra)
        self._cases.append(record)
        self._operations[operation] += 1
        return record

    def _compare_wires(self, case, expected, observed, operation="order"):
        for index, (want, got) in enumerate(zip(expected, observed)):
            self._record(f"{case}:{index}", operation,
                         {"wire": want}, {"wire": got})
        for index in range(len(observed), len(expected)):
            self._record(f"{case}:{index}", operation,
                         {"wire": expected[index]}, {"wire": "<missing>"})
        for index in range(len(expected), len(observed)):
            self._record(f"{case}:{index}", operation,
                         {"wire": "<absent>"}, {"wire": observed[index]})

    def _merge(self, other):
        if not isinstance(other, EventLoopNetlist):
            raise TypeError("other must be an EventLoopNetlist")
        self._compared += other._compared
        self._cases.extend(dict(record) for record in other._cases)
        self._mismatches.extend(dict(item) for item in other._mismatches)
        self._refusals.extend(dict(item) for item in other._refusals)
        self._operations.update(other._operations)
        for index, item in enumerate(self._mismatches):
            item["index"] = index
        return self

    def _base_inputs(self, snap, **changes):
        values = {
            "now": snap["now_rank"],
            "candidate": snap["now_rank"],
            "time_a": 0,
            "time_b": 0,
            "delta_a": 0,
            "delta_b": 0,
            "seq_a": 0,
            "seq_b": 0,
            "schedule": 0,
            "horizon_request": 0,
            "declared_timing": int(snap["timeline_known"]),
            "have_pending": int(snap["pending_events"] > 0),
            "zero_delay": 0,
            "quiescent": int(snap["quiescent"]),
            "reset": 0,
        }
        values.update(changes)
        return make_inputs(**values)

    def _record_trace_order(self, case, events):
        """Cross-check network priority against one canonical event stream."""
        for index in range(len(events) - 1):
            first, second = events[index], events[index + 1]
            time_a, time_b = _rank(first.time), _rank(second.time)
            delta_a, delta_b = first.delta, second.delta
            seq_a, seq_b = index + 1, index + 2
            observed = self.probe(
                now=0, candidate=0, time_a=time_a, time_b=time_b,
                delta_a=delta_a, delta_b=delta_b, seq_a=seq_a, seq_b=seq_b)
            first_wins = (
                time_a < time_b
                or (time_a == time_b and (
                    delta_a < delta_b
                    or (delta_a == delta_b and seq_a < seq_b))))
            expected = {
                "tie_time_lt": int(time_a < time_b),
                "tie_time_eq": int(time_a == time_b),
                "tie_delta_lt": int(delta_a < delta_b),
                "tie_delta_eq": int(delta_a == delta_b),
                "tie_seq_lt": int(seq_a < seq_b),
                "tie_first_a": int(first_wins),
                "tie_first_b": int(not first_wins),
            }
            self._record(f"{case}:{index}", "trace.order", expected, observed,
                         extra={"wires": [first.wire, second.wire],
                                "deltas": [delta_a, delta_b]})

    # ------------------------------------------------------------ operations
    def step(self, inputs=None, *, horizon=None, overrides=None, strict=False):
        """Compare one canonical step with the observed decision network."""
        if overrides is not None and not isinstance(overrides, Mapping):
            raise TypeError("overrides must be a mapping or None")
        if inputs is not None:
            if not isinstance(inputs, Mapping):
                raise TypeError("inputs must be a mapping")
            unknown = set(inputs) - set(self.canonical.circuit.inputs)
            if unknown:
                raise self._refuse(
                    f"unknown event input: {sorted(unknown)}", "step")
        requested = None if horizon is None else _rank(horizon, "horizon")

        before = snapshot(self.canonical)
        candidate = before["now_rank"] if requested is None else requested
        scheduled = int(bool(inputs) or requested is not None)
        horizon_request = int(requested is not None)
        pre_inputs = self._base_inputs(
            before, candidate=candidate, schedule=scheduled,
            horizon_request=horizon_request)
        pre = self.probe_raw(pre_inputs)
        past = bool(horizon_request) and requested < before["now_rank"]
        no_timing = bool(horizon_request) and not before["timeline_known"]
        expected_pre = {
            "past_reject": int(past),
            "accept": int(scheduled and not past and not no_timing),
            "reject_no_timing": int(no_timing),
            "monotonic_ok": int(not past),
            "time_unchanged": int(not horizon_request
                                  or requested == before["now_rank"]),
            "queue_empty": int(before["pending_events"] == 0),
        }

        error = None
        try:
            canonical_step = self.canonical.step(
                inputs, horizon_ns=None if requested is None else float(requested))
        except (ValueError, EventLoopError) as exc:
            error = exc
        after = snapshot(self.canonical)
        case = f"step:{before['steps']}:{requested}"
        self._record(case + ":decision", "step.decision", expected_pre, pre,
                     extra={"before": before, "canonical_error": (
                         None if error is None else str(error))})
        if isinstance(error, EventLoopError):
            self._refusals.append({
                "reason": str(error), "operation": "step",
                "detail": "canonical event limit",
                "error": type(error).__name__,
            })
        elif (past or no_timing) != (error is not None):
            self._mismatches.append({
                "index": len(self._mismatches),
                "case": case + ":refusal",
                "operation": "step.refusal",
                "field": "canonical_refused",
                "expected": int(past or no_timing),
                "observed": int(error is not None),
            })

        if error is None:
            post_inputs = self._base_inputs(
                before, candidate=after["now_rank"], schedule=scheduled,
                horizon_request=horizon_request,
                quiescent=int(after["quiescent"]),
                delta_a=after["delta_last"])
            post = self.probe_raw(post_inputs)
            expected_post = {
                "time_next": after["now_rank"],
                "queue_empty_next": int(after["quiescent"]),
                "empty_step_ok": int(
                    not scheduled and after["events_last"] == 0
                    and after["delta_last"] == 0
                    and before["pending_events"] == 0),
                "delta_zero": int(after["delta_last"] == 0),
            }
            if overrides:
                unknown_fields = set(overrides) - set(COMPARE_FIELDS)
                if unknown_fields:
                    raise self._refuse(
                        f"unknown comparison fields: {sorted(unknown_fields)}",
                        "step")
                expected_post.update(dict(overrides))
            self._record(case + ":result", "step.result", expected_post, post,
                         extra={"after": after, "events": canonical_step.events,
                                "delta": canonical_step.delta})

        if error is not None and strict:
            raise self._refuse(str(error), "step", error=UnsupportedEvent)
        return {
            "case": case,
            "before": before,
            "after": after,
            "error": None if error is None else str(error),
        }

    def compare_tie_breaking(self):
        """Sequence, delta and time priority against canonical trace order."""
        declared_net = type(self)(declared=True)
        stream = declared_net.canonical.step({"b": 1, "a": 0})
        input_keys = tuple(stream.inputs)
        canonical_inputs = [event.wire for event in stream.trace
                            if event.source == "input"]
        declared_net._compare_wires("tie.insertion", input_keys,
                                    canonical_inputs, operation="tie.trace")
        declared_net._record_trace_order("tie.equal-time", stream.trace)
        later_rank = _rank(declared_net.canonical.now)
        observed = declared_net.probe(
            now=0, candidate=0, time_a=0, time_b=later_rank,
            delta_a=MAX_DELTA, delta_b=0, seq_a=MAX_SEQ, seq_b=1)
        declared_net._record("tie.time-priority", "tie.time", {
            "tie_time_lt": 1, "tie_time_eq": 0,
            "tie_first_a": 1, "tie_first_b": 0,
        }, observed)

        delta_net = type(self)(declared=False)
        delta_stream = delta_net.canonical.step({"a": 1, "b": 0})
        delta_net._record_trace_order("tie.delta", delta_stream.trace)
        self._merge(declared_net)
        self._merge(delta_net)
        return self

    def compare_past_rejection(self):
        """Past ranks and undeclared timing are refused, never clipped."""
        declared_net = type(self)(declared=True)
        declared_net.step({"a": 1, "b": 0})
        now_rank = snapshot(declared_net.canonical)["now_rank"]
        if now_rank < 1:
            raise EventLoopNetlistError("declared step did not advance time")
        try:
            declared_net.step(horizon=now_rank - 1, strict=True)
        except UnsupportedEvent:
            pass
        else:
            raise EventLoopNetlistError("past rank was not refused")
        accepted = declared_net.step(horizon=now_rank)
        if accepted["error"] is not None:
            raise EventLoopNetlistError("current rank should be admissible")

        undeclared_net = type(self)(declared=False)
        try:
            undeclared_net.step(horizon=0, strict=True)
        except UnsupportedEvent:
            pass
        else:
            raise EventLoopNetlistError("undeclared timing was not refused")
        self._merge(declared_net)
        self._merge(undeclared_net)
        return self

    def compare_delta_steps(self):
        """Delta increments follow the canonical zero-delay trace."""
        for declared in (True, False):
            net = type(self)(declared=declared)
            stream = net.canonical.step({"a": 1, "b": 0})
            events = stream.trace
            for index in range(len(events) - 1):
                first, second = events[index], events[index + 1]
                increment = int(second.delta == first.delta + 1)
                observed = net.probe(
                    now=0, candidate=0, time_a=0, time_b=0,
                    delta_a=first.delta, delta_b=second.delta,
                    seq_a=index + 1, seq_b=index + 2,
                    zero_delay=increment)
                expected = {
                    "delta_next": first.delta + increment,
                    "delta_overflow": int(
                        first.delta + increment > MAX_DELTA),
                    "tie_delta_lt": int(second.delta > first.delta),
                    "tie_delta_eq": int(second.delta == first.delta),
                    "tie_first_a": 1,
                }
                net._record(f"delta:{int(declared)}:{index}", "delta.step",
                            expected, observed,
                            extra={"sources": [first.source, second.source]})
            self._merge(net)
        return self

    def compare_empty_queue(self):
        """A quiet boundary has no event, no delta and an unchanged rank."""
        net = type(self)()
        initial = snapshot(net.canonical)
        net.step()
        observed = net.probe(
            now=initial["now_rank"], candidate=initial["now_rank"],
            have_pending=0, quiescent=1, schedule=0, zero_delay=0)
        net._record("empty.initial", "empty.queue", {
            "queue_empty": 1, "empty_step_ok": 1, "queue_empty_next": 1,
            "time_next": initial["now_rank"], "delta_zero": 1,
        }, observed)

        net.step({"a": 1, "b": 0})
        settled = snapshot(net.canonical)
        net.step()
        quiet = snapshot(net.canonical)
        observed = net.probe(
            now=settled["now_rank"], candidate=quiet["now_rank"],
            have_pending=int(settled["pending_events"] > 0),
            quiescent=int(quiet["quiescent"]), schedule=0, zero_delay=0)
        net._record("empty.settled", "empty.queue", {
            "queue_empty": int(settled["pending_events"] == 0),
            "empty_step_ok": int(quiet["events_last"] == 0
                                 and quiet["delta_last"] == 0),
            "queue_empty_next": int(quiet["quiescent"]),
            "time_next": quiet["now_rank"],
            "monotonic_ok": int(quiet["now_rank"] >= settled["now_rank"]),
        }, observed)
        self._merge(net)
        return self

    def compare_boundary(self):
        """Domain edges, overflow, reset and the canonical event limit."""
        net = type(self)(declared=True)
        for rank in (0, MAX_TIME):
            observed = net.probe(now=rank, candidate=rank, schedule=1,
                                 declared_timing=1)
            net._record(f"boundary.rank:{rank}", "boundary.rank", {
                "monotonic_ok": 1, "past_reject": 0, "accept": 1,
                "time_unchanged": 1,
            }, observed)
        observed = net.probe(now=0, candidate=1, schedule=1,
                             declared_timing=1)
        net._record("boundary.future", "boundary.rank", {
            "past_reject": 0, "accept": 1, "monotonic_ok": 1,
        }, observed)
        observed = net.probe(now=MAX_TIME, candidate=MAX_TIME - 1,
                             schedule=1, declared_timing=1)
        net._record("boundary.past-edge", "boundary.rank", {
            "past_reject": 1, "accept": 0, "monotonic_ok": 0,
        }, observed)
        observed = net.probe(delta_a=MAX_DELTA, zero_delay=1)
        net._record("boundary.delta-overflow", "boundary.delta", {
            "delta_next": 0, "delta_overflow": 1,
        }, observed)
        observed = net.probe(time_a=0, time_b=0, delta_a=0, delta_b=0,
                             seq_a=MAX_SEQ, seq_b=1)
        net._record("boundary.sequence-max", "boundary.sequence", {
            "tie_seq_lt": 0, "tie_first_a": 0, "tie_first_b": 1,
        }, observed)
        for arguments in ({"candidate": MAX_TIME + 1},
                          {"delta_a": MAX_DELTA + 1},
                          {"seq_a": MAX_SEQ + 1},
                          {"schedule": 2}):
            try:
                net.probe(**arguments)
            except (TypeError, UnsupportedEvent):
                pass
            else:
                raise self._refuse(f"out-of-domain vector: {arguments}",
                                   "boundary")

        reset_net = type(self)()
        reset_net.step({"a": 1, "b": 0})
        reset_net.reset()
        observed = reset_net.probe(reset=1)
        reset_net._record("boundary.reset", "boundary.reset", {
            "reset_clears": 1, "time_next": 0, "queue_empty_next": 1,
            "accept": 0,
        }, observed)
        try:
            reset_net.step(horizon=MAX_TIME + 1, strict=True)
        except UnsupportedEvent:
            pass
        else:
            raise EventLoopNetlistError("out-of-domain rank was accepted")

        limit_net = type(self)(max_events=1)
        try:
            limit_net.step({"a": 1, "b": 0}, strict=True)
        except UnsupportedEvent:
            pass
        else:
            raise EventLoopNetlistError("event limit was not refused")
        self._merge(net)
        self._merge(reset_net)
        self._merge(limit_net)
        return self

    def compare_reset(self):
        """Reset builds a fresh canonical loop; a caller's loop is untouched."""
        caller_timing = tuple(
            GateTiming(DECLARED_DELAY_UNITS, source="logical-unit")
            for _ in range(PROBE_DEPTH))
        caller = EventLoop(build_probe_circuit(), gate_timing=caller_timing)
        caller.step({"a": 1, "b": 0})
        caller_before, caller_report = snapshot(caller), caller.report()

        net = type(self)()
        net.step({"a": 1, "b": 0})
        if snapshot(net.canonical)["now_rank"] <= 0:
            raise EventLoopNetlistError("expected an advanced private loop")
        net.reset()
        fresh = snapshot(net.canonical)
        if fresh["now_rank"] != 0 or fresh["steps"] != 0:
            raise EventLoopNetlistError("reset did not produce a fresh loop")
        if net.report()["compared"] or net.report()["cases"]:
            raise EventLoopNetlistError("reset did not clear observations")
        observed = net.probe(reset=1)
        net._record("reset.fresh", "reset", {
            "reset_clears": 1, "time_next": 0, "queue_empty_next": 1,
        }, observed)
        self._merge(net)
        if snapshot(caller) != caller_before or caller.report() != caller_report:
            raise EventLoopNetlistError("caller loop was mutated by reset")
        return self

    def compare_directed(self):
        """Fixed declared/zero-delay step walk plus every focused comparison."""
        declared = type(self)(declared=True)
        declared.step({"b": 1, "a": 0})
        declared.step({"a": 0, "b": 1})
        declared.step()
        declared.step(horizon=_rank(declared.canonical.now))
        undeclared = type(self)(declared=False)
        undeclared.step({"a": 1, "b": 0})
        undeclared.step()
        self._merge(declared)
        self._merge(undeclared)
        self.compare_tie_breaking()
        self.compare_past_rejection()
        self.compare_delta_steps()
        self.compare_empty_queue()
        self.compare_boundary()
        self.compare_reset()
        return self

    def compare_pseudorandom(self, seed=20261127, steps=180):
        """Deterministic pseudorandom walk over private canonical loops."""
        if isinstance(seed, bool) or type(seed) is not int:
            raise TypeError("seed must be an integer")
        if isinstance(steps, bool) or type(steps) is not int or steps < 0:
            raise ValueError("steps must be a non-negative integer")
        rng = random.Random(seed)
        net = type(self)(declared=bool(rng.getrandbits(1)))
        for index in range(steps):
            choice = rng.choice(("step", "step", "step", "empty", "order"))
            if choice in ("step", "empty"):
                vector = None if choice == "empty" else {
                    "a": rng.randint(0, 1), "b": rng.randint(0, 1)}
                net.step(vector)
            else:
                result = net.canonical.step({"a": rng.randint(0, 1)})
                net._record_trace_order(f"random.order:{index}", result.trace)
        self._merge(net)
        return self

    # --------------------------------------------------------------- report
    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": [dict(item) for item in self._mismatches],
            "mismatch_count": len(self._mismatches),
            "cases": len(self._cases),
            "operations": dict(sorted(self._operations.items())),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "refusals": [dict(item) for item in self._refusals],
            "state_owner": "event_loop.EventLoop (private instance)",
            "caller_loops": "read-only probe_loop(), never stepped or mutated",
            "scope": ("observe/reference NAND graph; the canonical EventLoop "
                      "is the only queue and time owner"),
            "sources": ["chips/event_loop.py", "chips/timing.py",
                        "chips/netlist.py", "docs/archive/parallel-waves.md"],
            "input_domains": {
                "time_bits": TIME_BITS,
                "delta_bits": DELTA_BITS,
                "sequence_bits": SEQ_BITS,
                "max_time_rank": MAX_TIME,
                "max_delta": MAX_DELTA,
                "max_sequence": MAX_SEQ,
                "probe_depth": self.depth,
            },
            "network": {
                "order_key": "(time, delta, sequence); lower key first",
                "past_refusal": "schedule & rank < now; no clipping to now",
                "timing_refusal": "schedule without declared timing is refused",
                "delta_step": "delta_next = delta + one zero-delay slot",
                "empty_queue": "quiescent boundary: no event, no delta, no move",
                "reset": "fresh canonical instance, no time rewind",
                "time": "integer event ranks only; no physical quantity",
            },
            "compare_fields": list(COMPARE_FIELDS),
        }

    def export(self, path):
        """Write a deterministic report to a new file only."""
        path = Path(path)
        text = json.dumps(self.report(), indent=2, sort_keys=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
        return path


__all__ = [
    "ASSUMPTIONS", "BLOCK", "BUS_OUTPUTS", "COMPARE_FIELDS",
    "DECLARED_DELAY_UNITS", "EXTRA_FIELDS", "MAX_DELTA", "MAX_SEQ",
    "MAX_TIME", "PART", "PROBE_DEPTH", "SCALAR_OUTPUTS",
    "SECTIONS_PER_PACKAGE", "SCHEMA", "TIMING_STATUS", "UNMODELLED",
    "EventLoopNetlist", "EventLoopNetlistError", "UnsupportedEvent",
    "build_circuit", "build_probe_circuit", "make_inputs", "probe",
    "probe_loop", "probe_raw", "resources", "snapshot",
]
