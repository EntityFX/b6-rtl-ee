"""One logical machine step over the existing explicit NAND circuits.

The loop is deliberately thin: it feeds a mapping of wire levels into
:class:`timing.TimedCircuit`, drains the event queue to quiescence, and returns
the resulting outputs, a delta-aware trace and the list of unknown outputs.  It
contains no instruction decoder, opcode table or command interpreter; the
decode/ALU/pipeline/UVU circuits remain the only source of behaviour.

Timing policy
-------------
Only ``timing.GateTiming`` objects supplied by the caller may produce a
nanosecond result.  If no timing is supplied (or a source label is a
placeholder such as ``"unspecified"``) the circuit is still simulated with the
zero-delay fallback required for logic, but ``timing_status`` is ``"unknown"``
(or ``"partial"``) and every nanosecond field is ``None``.  Four-state levels
are preserved: ``X`` and ``Z`` propagate through the NAND network and ``X`` is
never coerced to zero.

Supported circuits
------------------
``decode``, ``alu``, ``pipeline`` and ``uvu`` are wired to the builders that
already live in ``chips/``.  Any other *named* block is rejected with
:class:`Unsupported`; it is not silently replaced by an empty or guessed
netlist.  A caller may also pass a ``netlist.Circuit`` explicitly, which is the
connection point for tests or future blocks.
"""
from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from alu_block import ALU_WIDTH, build_alu_circuit  # noqa: E402
from decode_block import build_decode_circuit  # noqa: E402
from netlist import Circuit, Logic, logic  # noqa: E402
from pipeline_block import build_pipeline_circuit  # noqa: E402
from timing import GateTiming, TimedCircuit  # noqa: E402
from timing_paths import PLACEHOLDER_SOURCES  # noqa: E402
from uvu_block import build_uvu_circuit  # noqa: E402


SCHEMA = "besm6-event-loop-v1"

# The four block builders that already exist in the repository.  A named block
# outside this map is not connected to this event step.
_BLOCK_BUILDERS = {
    "decode": build_decode_circuit,
    "alu": lambda: build_alu_circuit(ALU_WIDTH),
    "pipeline": build_pipeline_circuit,
    "uvu": build_uvu_circuit,
}

# Stable circuit names are used when a prepared Circuit is passed directly.
_CIRCUIT_BLOCKS = {
    "besm6-instruction-decode": "decode",
    f"alu{ALU_WIDTH}": "alu",
    "besm6-bak-brz": "pipeline",
    "besm6-io-uvu": "uvu",
}

_BLOCK_ALIASES = {
    "decode": "decode",
    "instruction-decode": "decode",
    "alu": "alu",
    f"alu{ALU_WIDTH}": "alu",
    "pipeline": "pipeline",
    "bak-brz": "pipeline",
    "bak_brz": "pipeline",
    "uvu": "uvu",
    "io-uvu": "uvu",
    "io_uvu": "uvu",
}

ASSUMPTIONS = (
    "One logical step applies the supplied input levels at the current event "
    "time and then drains the TimedCircuit queue to quiescence, or to an "
    "explicitly supplied horizon.",
    "Only caller-supplied timing.GateTiming objects are used for nanosecond "
    "results; a missing or placeholder source makes timing_status 'unknown' "
    "(or 'partial') and every ns field is None.",
    "The zero-delay simulation fallback is a logic aid only; it is not a "
    "datasheet delay and is never reported as nanoseconds.",
    "Four-state logic is preserved: X and Z propagate through NAND, and X is "
    "never turned into 0.",
    "Inputs that are not named in a step keep their previous level; all wires "
    "start at X, so an omitted input is unknown rather than zero.",
    "The netlist is an acyclic single-driver NAND circuit; no instruction "
    "decoder, opcode table or command interpreter runs inside this module.",
)

UNMODELLED = (
    "interconnect and wire delay",
    "fan-out-dependent gate delay and drive strength",
    "clock-tree distribution, jitter and sequential register state",
    "instruction/command semantics, microcode and block state updates",
    "external device I/O, memory timing and DRAM refresh",
    "temperature/voltage corners beyond supplied min/max fields",
    "crosstalk, power delivery and board qualification",
)


class EventLoopError(RuntimeError):
    """A logical step could not be completed."""


class Unsupported(RuntimeError):
    """The requested block/circuit is not connected to this event step."""


@dataclass(frozen=True)
class TraceEvent:
    """One value change with the delta cycle that produced it.

    Iteration yields the long-standing ``TimedCircuit.trace`` shape first
    ``(time, wire, old, new, source)`` followed by ``delta``, so callers that
    only need the value history can index a step trace like the timing trace.
    """

    time: float
    time_ns: float | None
    delta: int
    wire: str
    old: Logic
    new: Logic
    source: str

    def as_tuple(self):
        return (self.time, self.wire, self.old, self.new, self.source,
                self.delta)

    def __iter__(self):
        return iter(self.as_tuple())

    def __len__(self):
        return 6

    def __getitem__(self, index):
        return self.as_tuple()[index]


@dataclass(frozen=True)
class EventStep:
    """Result of feeding one input vector into a TimedCircuit."""

    block: str
    circuit: str
    inputs: dict
    outputs: dict
    trace: tuple[TraceEvent, ...]
    unknown_inputs: tuple[str, ...]
    unknown_outputs: tuple[str, ...]
    events: int
    delta: int
    horizon_ns: float | None
    quiescent: bool
    pending_events: int
    timing_status: str

    @property
    def unknown(self):
        return self.unknown_outputs

    @property
    def unknowns(self):
        return self.unknown_outputs

    def report(self):
        return {
            "schema": SCHEMA,
            "block": self.block,
            "circuit": self.circuit,
            "inputs": dict(self.inputs),
            "outputs": dict(self.outputs),
            "unknown_inputs": list(self.unknown_inputs),
            "unknown_outputs": list(self.unknown_outputs),
            "events": self.events,
            "delta": self.delta,
            "horizon": self.horizon_ns,
            "horizon_ns": self.horizon_ns,
            "quiescent": self.quiescent,
            "pending_events": self.pending_events,
            "timing_status": self.timing_status,
            "trace": [
                {
                    "time": event.time,
                    "time_ns": event.time_ns,
                    "delta": event.delta,
                    "wire": event.wire,
                    "old": event.old,
                    "new": event.new,
                    "source": event.source,
                }
                for event in self.trace
            ],
        }


class _DeltaTimedCircuit(TimedCircuit):
    """TimedCircuit that keeps the delta cycle of each recorded change.

    ``TimedCircuit.trace`` stores value changes without their delta cycle.  The
    settle loop below mirrors ``TimedCircuit.settle`` exactly, except that it
    appends the popped event delta to the trace.  Scheduling, token
    cancellation, loads and the event heap are still the ones owned by
    :class:`timing.TimedCircuit`.
    """

    def settle_step(self, inputs=None, max_time_ns=None):
        if inputs:
            for name, value in inputs.items():
                self.schedule_input(name, value, self.now)
        step_trace = []
        executed = 0
        while self._events:
            time, delta, sequence, event = heapq.heappop(self._events)
            if max_time_ns is not None and time > max_time_ns:
                heapq.heappush(self._events, (time, delta, sequence, event))
                break
            executed += 1
            if executed > self.max_events:
                raise RuntimeError("Timed circuit event limit exceeded")
            if event.gate is not None and event.token != self._tokens[event.gate]:
                continue
            old = self._values[event.wire]
            self.now = time
            if old is event.value:
                continue
            self._values[event.wire] = event.value
            source = "input" if event.gate is None else f"G{event.gate}"
            self.trace.append((time, self.circuit._names[event.wire], old,
                               event.value, source))
            step_trace.append((time, delta, event.wire, old, event.value,
                               source))
            for gate_index in self._driver_gates[event.wire]:
                self._invalidate_and_schedule(gate_index, delta)
        return step_trace, executed


def supported_blocks():
    """Names of the block circuits this module can build."""
    return tuple(_BLOCK_BUILDERS)


def build_block(name):
    """Build one supported block circuit or raise :class:`Unsupported`."""
    if not isinstance(name, str):
        raise TypeError("block name must be a string")
    key = _BLOCK_ALIASES.get(name.strip().lower())
    if key is None:
        raise Unsupported(
            f"Block {name!r} is not connected to the event loop; "
            f"supported blocks: {', '.join(supported_blocks())}")
    return key, _BLOCK_BUILDERS[key]()


def _check_real(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a real number")
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return result


def _timing_tuple(circuit, gate_timing):
    """Validate one GateTiming per gate; return None when not supplied."""
    if gate_timing is None:
        return None
    if isinstance(gate_timing, (str, bytes, bytearray)):
        raise TypeError("gate_timing must be an iterable of timing.GateTiming")
    try:
        timings = tuple(gate_timing)
    except TypeError as exc:
        raise TypeError(
            "gate_timing must be an iterable of timing.GateTiming") from exc
    if len(timings) != len(circuit.gates):
        raise ValueError(
            f"gate_timing has {len(timings)} entries for "
            f"{len(circuit.gates)} gates; one entry per gate is required")
    for index, timing in enumerate(timings):
        if not isinstance(timing, GateTiming):
            raise TypeError(f"gate_timing[{index}] is not timing.GateTiming")
        _check_real(timing.delay_ns, f"gate_timing[{index}].delay_ns")
        if timing.delay_min_ns is not None:
            _check_real(timing.delay_min_ns,
                        f"gate_timing[{index}].delay_min_ns")
        if timing.delay_max_ns is not None:
            _check_real(timing.delay_max_ns,
                        f"gate_timing[{index}].delay_max_ns")
        if (timing.delay_min_ns is not None
                and timing.delay_max_ns is not None
                and timing.delay_min_ns > timing.delay_max_ns):
            raise ValueError(
                f"gate_timing[{index}]: delay_min_ns exceeds delay_max_ns")
        if not isinstance(timing.source, str):
            raise TypeError(
                f"gate_timing[{index}].source must be a string")
    return timings


def _source_declared(source):
    return source.strip().lower() not in PLACEHOLDER_SOURCES


def _timing_status(circuit, timings):
    gates = len(circuit.gates)
    if gates == 0:
        return "known", (), {"<no gates>": 0}
    if timings is None:
        return "unknown", tuple(range(gates)), {"<not supplied>": gates}
    unknown = []
    sources = {}
    for index, timing in enumerate(timings):
        label = timing.source.strip() or "<empty>"
        sources[label] = sources.get(label, 0) + 1
        if not _source_declared(timing.source):
            unknown.append(index)
    if not unknown:
        return "known", (), sources
    status = "unknown" if len(unknown) == gates else "partial"
    return status, tuple(unknown), sources


def _unknown_names(values):
    return tuple(sorted(
        name for name, value in values.items()
        if value is Logic.X or value is Logic.Z))


class EventLoop:
    """Feed input vectors into one TimedCircuit and drain it to quiescence.

    ``EventLoop("decode")`` (or one of the other supported names) builds the
    existing block circuit.  Passing a prepared ``netlist.Circuit`` is an
    explicit connection and is accepted as-is; a *named* block that has no
    builder raises :class:`Unsupported`.
    """

    def __init__(self, circuit_or_block=None, *, block=None, circuit=None,
                 gate_timing=None, max_events=200_000, label=None):
        supplied = [item for item in (circuit_or_block, block, circuit)
                    if item is not None]
        if len(supplied) > 1:
            raise TypeError(
                "Pass either a block name or a Circuit, not several")
        if circuit_or_block is None:
            if block is not None:
                circuit_or_block = block
            elif circuit is not None:
                circuit_or_block = circuit
            else:
                raise TypeError(
                    "EventLoop requires a block name or netlist.Circuit")

        if isinstance(circuit_or_block, str):
            self.block, self.circuit = build_block(circuit_or_block)
        elif isinstance(circuit_or_block, Circuit):
            self.circuit = circuit_or_block
            if label is not None:
                if not isinstance(label, str) or not label:
                    raise ValueError("label must be a non-empty string")
                self.block = label
            else:
                self.block = _CIRCUIT_BLOCKS.get(
                    circuit_or_block.name, circuit_or_block.name)
        else:
            raise TypeError(
                "EventLoop requires a block name or netlist.Circuit")

        if type(max_events) is not int or max_events < 1:
            raise ValueError("max_events must be a positive integer")

        self._timings = _timing_tuple(self.circuit, gate_timing)
        self.timing_status, self.unknown_gate_indices, self.timing_sources = (
            _timing_status(self.circuit, self._timings))

        # TimedCircuit needs a delay entry for every gate.  When no declared
        # timing was supplied, the simulation gets explicit zero-delay entries
        # but the status above stays unknown, so no ns value is ever reported.
        simulation_timing = self._timings
        if simulation_timing is None:
            simulation_timing = tuple(
                GateTiming(0.0, source="<zero-fallback>")
                for _ in self.circuit.gates)

        self._timed = _DeltaTimedCircuit(
            self.circuit, gate_timing=simulation_timing,
            max_events=max_events)
        self._steps = []
        self._total_events = 0

    @property
    def now(self):
        return self._timed.now

    @property
    def steps(self):
        return tuple(self._steps)

    @property
    def timeline_known(self):
        return self.timing_status == "known"

    def _check_inputs(self, inputs):
        if inputs is None:
            return {}
        if not isinstance(inputs, dict):
            raise TypeError("inputs must be a mapping of input name to level")
        checked = {}
        for name, value in inputs.items():
            if name not in self.circuit.inputs:
                raise ValueError(f"Unknown input: {name!r}")
            checked[name] = logic(value)
        return checked

    def step(self, inputs=None, *, horizon_ns=None):
        """Apply inputs, run the queue, and return an :class:`EventStep`.

        ``horizon_ns`` is an optional event-time limit.  It is only accepted
        when declared gate timing makes nanosecond values meaningful; a
        zero/unknown fallback cannot masquerade as an ns horizon.  With no
        horizon the queue is drained to quiescence.
        """
        checked = self._check_inputs(inputs)
        horizon = None
        if horizon_ns is not None:
            if not self.timeline_known:
                raise ValueError(
                    "horizon_ns requires declared gate timing; "
                    "the current timing_status is "
                    f"{self.timing_status!r}")
            horizon = _check_real(horizon_ns, "horizon_ns")
            if horizon < self._timed.now:
                raise ValueError("horizon_ns is in the past")

        try:
            raw_trace, executed = self._timed.settle_step(
                checked, max_time_ns=horizon)
        except RuntimeError as exc:
            raise EventLoopError(str(exc)) from exc

        outputs = self._timed.outputs()
        trace = tuple(
            TraceEvent(
                time=float(time),
                time_ns=float(time) if self.timeline_known else None,
                delta=int(delta),
                wire=self.circuit._names[wire],
                old=old,
                new=new,
                source=source,
            )
            for time, delta, wire, old, new, source in raw_trace
        )
        delta = max((event.delta for event in trace), default=0)
        pending = len(self._timed._events)
        result = EventStep(
            block=self.block,
            circuit=self.circuit.name,
            inputs=checked,
            outputs=outputs,
            trace=trace,
            unknown_inputs=_unknown_names(checked),
            unknown_outputs=_unknown_names(outputs),
            events=executed,
            delta=delta,
            horizon_ns=float(self._timed.now) if self.timeline_known else None,
            quiescent=not pending,
            pending_events=pending,
            timing_status=self.timing_status,
        )
        self._steps.append(result)
        self._total_events += executed
        return result

    def report(self):
        """Circuit, event totals, horizon, unknown outputs and assumptions."""
        if self._steps:
            unknown_outputs = list(self._steps[-1].unknown_outputs)
            unknown_inputs = list(self._steps[-1].unknown_inputs)
        else:
            unknown_outputs = list(_unknown_names(self._timed.outputs()))
            unknown_inputs = []

        pending = len(self._timed._events)
        horizon_ns = (float(self._timed.now)
                      if self.timeline_known else None)

        assumptions = list(ASSUMPTIONS)
        if self.timing_status == "unknown":
            assumptions.append(
                "No complete set of declared gate timings: horizon_ns, trace "
                "time_ns and all other ns results are None, not zero.")
        elif self.timing_status == "partial":
            assumptions.append(
                f"{len(self.unknown_gate_indices)} of "
                f"{len(self.circuit.gates)} gates have placeholder timing "
                "sources: all ns results remain None.")
        else:
            assumptions.append(
                "timing_status='known' means every gate carried a "
                "non-placeholder source label; it is not an independent "
                "datasheet audit.")

        return {
            "schema": SCHEMA,
            "block": self.block,
            "circuit": self.circuit.name,
            "gates": len(self.circuit.gates),
            "steps": len(self._steps),
            "events": self._total_events,
            "events_last_step": (self._steps[-1].events
                                 if self._steps else 0),
            "trace_events": sum(len(step.trace) for step in self._steps),
            "horizon": horizon_ns,
            "horizon_ns": horizon_ns,
            "horizon_detail": {
                "ns": horizon_ns,
                "quiescent": pending == 0,
                "pending_events": pending,
            },
            "quiescent": pending == 0,
            "pending_events": pending,
            "timing_status": self.timing_status,
            "timing_sources": dict(self.timing_sources),
            "unknown_gate_indices": list(self.unknown_gate_indices),
            "unknown_inputs": unknown_inputs,
            "unknown_outputs": unknown_outputs,
            "assumptions": assumptions,
            "unmodelled": list(UNMODELLED),
        }
