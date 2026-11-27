"""Event-driven timing over explicit NAND circuits (S2).

Zero-delay is the fallback only when a datasheet delay is unknown. A timed run
models inertial gate delay, cancellation of short pulses, 0/1/X/Z levels, fanout
loads and a deterministic event trace. It is not an electrical analog model.
"""
from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from netlist import Circuit, Logic, logic, nand_level  # noqa: E402


@dataclass(frozen=True)
class GateTiming:
    delay_ns: float = 0.0
    delay_min_ns: float | None = None
    delay_max_ns: float | None = None
    source: str = "unspecified"


@dataclass(frozen=True)
class Event:
    time: float
    delta: int
    sequence: int
    wire: int
    value: Logic
    token: int
    gate: int | None


class TimedCircuit:
    def __init__(self, circuit: Circuit, default_delay_ns=0.0,
                 gate_timing=None, max_fanout=None, max_events=200_000):
        if not isinstance(circuit, Circuit):
            raise TypeError("TimedCircuit requires netlist.Circuit")
        if default_delay_ns < 0 or not math.isfinite(default_delay_ns):
            raise ValueError("Invalid default delay")
        self.circuit = circuit
        self.default_delay_ns = float(default_delay_ns)
        self.gate_timing = list(gate_timing or [GateTiming(default_delay_ns)
                                                for _ in circuit.gates])
        if len(self.gate_timing) != len(circuit.gates):
            raise ValueError("One timing entry is required per gate")
        for timing in self.gate_timing:
            if timing.delay_ns < 0 or not math.isfinite(timing.delay_ns):
                raise ValueError("Invalid gate delay")
        if max_fanout is not None and (type(max_fanout) is not int or max_fanout < 1):
            raise ValueError("max_fanout must be a positive integer or None")
        self.max_fanout = max_fanout
        self.max_events = max_events
        self._values = [Logic.X] * len(circuit._names)
        self._values[circuit.zero.index] = Logic.ZERO
        self._values[circuit.one.index] = Logic.ONE
        self._loads = [0] * len(circuit._names)
        self._driver_gates = [[] for _ in circuit._names]
        for index, gate in enumerate(circuit.gates):
            self._loads[gate.a.index] += 1
            self._loads[gate.b.index] += 1
            self._driver_gates[gate.a.index].append(index)
            self._driver_gates[gate.b.index].append(index)
        self._events = []
        self._sequence = 0
        self._tokens = [0] * len(circuit.gates)
        self.trace = []
        self.now = 0.0
        self._max_observed = 0.0

    @property
    def values(self):
        return dict(zip(self.circuit._names, self._values))

    def _value(self, wire):
        return self._values[wire.index]

    def _schedule(self, time, delta, wire, value, token, gate):
        self._sequence += 1
        event = Event(float(time), int(delta), self._sequence, wire.index,
                      logic(value), token, gate)
        heapq.heappush(self._events, (event.time, event.delta, event.sequence, event))
        self._max_observed = max(self._max_observed, event.time)

    def schedule_input(self, name, value, time_ns=0.0):
        if name not in self.circuit.inputs:
            raise ValueError(f"Unknown input: {name}")
        if time_ns < 0 or not math.isfinite(time_ns):
            raise ValueError("Input time must be finite and non-negative")
        if time_ns < self.now:
            raise ValueError("Cannot schedule input in the past")
        self._schedule(time_ns, 0, self.circuit.inputs[name], value, 0, None)

    def _gate_value(self, gate):
        return nand_level(self._values[gate.a.index], self._values[gate.b.index])

    def _invalidate_and_schedule(self, gate_index, delta):
        gate = self.circuit.gates[gate_index]
        self._tokens[gate_index] += 1
        timing = self.gate_timing[gate_index]
        delay = timing.delay_ns
        self._schedule(self.now + delay, delta + (1 if delay == 0 else 0),
                       gate.y, self._gate_value(gate), self._tokens[gate_index], gate_index)

    def settle(self, inputs=None, max_time_ns=None):
        """Initialize inputs and run the event queue to quiescence."""
        if inputs:
            for name, value in inputs.items():
                # First call is time 0; later calls apply at the current horizon.
                self.schedule_input(name, value, self.now)
        executed = 0
        while self._events:
            time, delta, sequence, event = heapq.heappop(self._events)
            if max_time_ns is not None and time > max_time_ns:
                # Put back and stop at the requested horizon.
                heapq.heappush(self._events, (time, delta, sequence, event))
                break
            executed += 1
            if executed > self.max_events:
                raise RuntimeError("Timed circuit event limit exceeded")
            if event.gate is not None and event.token != self._tokens[event.gate]:
                continue
            if event.gate is None and event.value is not self._values[event.wire]:
                # Input event still participates in load propagation.
                pass
            old = self._values[event.wire]
            self.now = time
            if old is event.value:
                continue
            self._values[event.wire] = event.value
            self.trace.append((time, self.circuit._names[event.wire], old, event.value,
                               "input" if event.gate is None else f"G{event.gate}"))
            for gate_index in self._driver_gates[event.wire]:
                self._invalidate_and_schedule(gate_index, delta)
        return self.outputs()

    def outputs(self):
        return {name: self._values[wire.index]
                for name, wire in self.circuit.outputs.items()}

    def path_delay_ns(self):
        """Longest combinational path from an input/constant to each output."""
        arrival = [0.0] * len(self.circuit._names)
        # Circuit construction is acyclic and gates are in topological order.
        for index, gate in enumerate(self.circuit.gates):
            delay = self.gate_timing[index].delay_ns
            arrival[gate.y.index] = max(arrival[gate.a.index],
                                        arrival[gate.b.index]) + delay
        return max((arrival[wire.index] for wire in self.circuit.outputs.values()),
                   default=0.0)

    def fanout_violations(self):
        if self.max_fanout is None:
            return []
        return [
            {"wire": self.circuit._names[index], "loads": loads,
             "max": self.max_fanout}
            for index, loads in enumerate(self._loads)
            if loads > self.max_fanout
        ]

    def report(self):
        return {
            "circuit": self.circuit.name,
            "gates": len(self.circuit.gates),
            "worst_path_ns": self.path_delay_ns(),
            "event_horizon_ns": self.now,
            "fanout_violations": self.fanout_violations(),
            "max_input_loads": max(self._loads, default=0),
            "trace_events": len(self.trace),
            "timing_source": "supplied gate delays; zero/unknown must be marked",
        }
