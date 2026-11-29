"""Explicit NAND observe/reference network for the logical timer block.

The graph models one timer decision at a logical tick boundary: start/stop/reset
commands, zero-period refusal, deadline hit, re-arm, the two-bit pulse phase and
the two interrupt bits.  It is a fresh acyclic zero-delay circuit built from
``chips/netlist.py`` primitives; it never stores timer state and never executes
a callback or a guest interrupt handler.

The canonical ``TimerBlock`` remains the single owner of time, period, pulse
counter and pending bits.  Every comparison below builds its own private
``TimerBlock``; a caller-owned block may be read by :func:`probe_timer` but is
never mutated.  Differences are recorded, never patched away.

All quantities are integer logical ticks.  No physical period, clock rate,
external time source, calendar time, electrical parameter or package wiring is
asserted; ``timing_status`` is ``"unknown"`` and ``verified`` is always
``False``.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, full_adder, mux2,
    not1, or2, xor2,
)
from timer_block import (  # noqa: E402
    SLOW_CLOCK_DIVISOR, SLOW_CLOCK_INTERRUPT, TIMER_INTERRUPT, TimerBlock,
)

SCHEMA = "besm6-timer-block-netlist-v1"
BLOCK = "timer block (logical ticks, pulse phase and interrupt bits)"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

# Buses are explicit input domains, not physical register widths.  Values
# outside them are refused instead of being truncated or silently skipped.
PERIOD_BITS = 12
TIME_BITS = 12
PHASE_BITS = 2
MAX_PERIOD = (1 << PERIOD_BITS) - 1
MAX_TIME = (1 << TIME_BITS) - 1
MAX_ADVANCE_TICKS = 4096

TIMER_IRQ_BIT = TIMER_INTERRUPT.bit_length() - 1
SLOW_IRQ_BIT = SLOW_CLOCK_INTERRUPT.bit_length() - 1
IRQ_BITS = max(TIMER_IRQ_BIT, SLOW_IRQ_BIT) + 1
PHASE_MASK = (1 << PHASE_BITS) - 1
SLOW_PHASE = SLOW_CLOCK_DIVISOR - 1
if SLOW_CLOCK_DIVISOR != (1 << PHASE_BITS) or TIMER_IRQ_BIT != 39 or SLOW_IRQ_BIT != 9:
    raise RuntimeError("timer interrupt constants do not match the graph")

CONTROL_INPUTS = ("start", "stop", "reset")
STATE_INPUTS = ("running", "slow_enable", "request_slow")
BUS_INPUTS = (
    ("period", PERIOD_BITS),
    ("request_period", PERIOD_BITS),
    ("now", TIME_BITS),
    ("deadline", TIME_BITS),
    ("phase", PHASE_BITS),
)

SCALAR_OUTPUTS = (
    "zero_period",
    "start_accepted",
    "zero_period_rejected",
    "cancel_previous",
    "clear_period",
    "clear_slow_clock",
    "clear_pulse_counter",
    "clear_pending",
    "expiry",
    "timer_interrupt",
    "slow_clock_interrupt",
    "next_running",
    "next_slow_enable",
)
BUS_OUTPUTS = (
    ("next_period", PERIOD_BITS),
    ("next_deadline", TIME_BITS),
    ("next_phase", PHASE_BITS),
    ("irq_bits", IRQ_BITS),
)
COMPARE_FIELDS = SCALAR_OUTPUTS + tuple(name for name, _ in BUS_OUTPUTS)

ASSUMPTIONS = (
    "One probe is one logical tick boundary or one control command; commands "
    "and tick expiry are mutually exclusive inputs.",
    "period/now/deadline are integer logical ticks inside explicit 12-bit "
    "input domains; larger values are refused, never truncated.",
    "request_period/request_slow are the StartTimer arguments; period and "
    "slow_enable describe the current timer.  A zero request_period is "
    "refused by the graph and by canonical start(), leaving the previous "
    "timer, including its slow-clock selection, untouched.",
    "StartTimer cancels the previous schedule, clears the pulse phase and "
    "arms the next expiry at now + request_period; later expiries re-arm at "
    "deadline + period without drift.",
    "StopTimer clears period, slow-clock selection and the pulse phase; "
    "reset also clears the pending-bit observation.  Stop leaves raised bits "
    "pending, exactly as the canonical block does.",
    "The circuit carries only the low two bits of the pulse counter.  The "
    "full counter and all lifetime counters stay in TimerBlock and are "
    "compared through canonical state deltas.",
    "slow_clock_interrupt is raised when expiry coincides with phase 3 and "
    "slow-clock selection is enabled; timer_interrupt is raised on every "
    "expiry.  Bit positions come from the canonical constants.",
    "irq_bits is a 40-bit value network with only the timer and slow-clock "
    "bits driven; it is not a second interrupt pending register.",
    "All cross-checks build private TimerBlock instances.  probe_timer only "
    "reads a caller-owned block; no canonical object is mutated by a compare.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no electrical qualification is implied.",
)

UNMODELLED = (
    "host schedulers, background threads and callback execution",
    "calendar time and any external time source",
    "hardware-timeline selection and device timing configuration",
    "interrupt mask, acknowledge and guest handler dispatch",
    "supervisor, UVU and machine-core state",
    "full-width pulse counter storage (only its low phase is in the graph)",
    "gate delays, load limits, package wiring and electrical qualification",
    "unused NAND section tie-offs",
)


class TimerNetlistError(RuntimeError):
    """An input or operation the timer graph cannot honestly express."""


class UnsupportedTimerVector(TimerNetlistError):
    """Explicit refusal of an unsupported input vector."""


class UnsupportedTimerPeriod(UnsupportedTimerVector):
    """A period outside the declared logical-tick input domain."""


def check_period(value, name="period_ticks"):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer number of logical ticks")
    if not 0 <= value <= MAX_PERIOD:
        raise UnsupportedTimerPeriod(
            f"{name} must be in 0..{MAX_PERIOD}: {value!r}")
    return value


def check_tick(value, name="ticks"):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer number of logical ticks")
    if not 0 <= value <= MAX_TIME:
        raise UnsupportedTimerVector(
            f"{name} must be in 0..{MAX_TIME}: {value!r}")
    return value


def check_bit(name, value):
    if type(value) not in (int, bool) or value not in (0, 1):
        raise UnsupportedTimerVector(f"{name} must be a single bit")
    return int(value)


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


def build_circuit():
    """Build a fresh acyclic NAND graph; gates only read older wires."""
    c = Circuit("besm6-timer-block")
    start = c.input("start")
    stop = c.input("stop")
    reset = c.input("reset")
    running = c.input("running")
    slow_enable = c.input("slow_enable")
    request_slow = c.input("request_slow")
    period = c.input_bus("period", PERIOD_BITS)
    request = c.input_bus("request_period", PERIOD_BITS)
    now = c.input_bus("now", TIME_BITS)
    deadline = c.input_bus("deadline", TIME_BITS)
    phase = c.input_bus("phase", PHASE_BITS)

    # Commands are exclusive at the input boundary.  No tick expiry is
    # evaluated on a command cycle, so a rejected start cannot move time.
    command = or2(c, or2(c, start, stop), reset)
    active = not1(c, command)
    zero_period = not1(c, _or_reduce(c, request))
    start_accepted = and2(c, start, not1(c, zero_period))
    zero_rejected = and2(c, start, zero_period)
    clear = or2(c, stop, reset)
    cancel = start_accepted
    start_or_clear = or2(c, start_accepted, clear)

    # Deadline hit: now + 1 == next_pulse_tick, using a real ripple adder.
    one_tick = (c.one,) + (c.zero,) * (TIME_BITS - 1)
    now_plus_one, _ = adder(c, now, one_tick, c.zero)
    differences = [xor2(c, left, right)
                   for left, right in zip(now_plus_one, deadline)]
    deadline_hit = not1(c, _or_reduce(c, differences))
    expiry = and2(c, and2(c, running, deadline_hit), active)

    phase_is_last = and2(c, phase[0], phase[1])
    slow_irq = and2(c, and2(c, expiry, slow_enable), phase_is_last)
    timer_irq = expiry

    irq_bits = [c.zero] * IRQ_BITS
    irq_bits[TIMER_IRQ_BIT] = and2(c, timer_irq, c.one)
    irq_bits[SLOW_IRQ_BIT] = and2(c, slow_irq, c.one)

    # Pulse phase increments only on expiry; two bits wrap modulo 4.
    carry = expiry
    phase_next = []
    for bit in phase:
        total, carry = full_adder(c, bit, c.zero, carry)
        phase_next.append(total)
    # netlist.mux2(select, a, b) yields a at select=0 and b at select=1.
    next_phase = [mux2(c, start_or_clear, bit, c.zero) for bit in phase_next]

    # Re-arm with the current period, or start from the requested period.
    rearm, _ = adder(c, deadline, period, c.zero)
    start_deadline, _ = adder(c, now, request, c.zero)
    next_deadline = []
    for current, rearmed, started in zip(deadline, rearm, start_deadline):
        kept = mux2(c, expiry, current, rearmed)
        next_deadline.append(mux2(c, start_accepted, kept, started))

    running_after_start = mux2(c, start_accepted, running, c.one)
    next_running = mux2(c, clear, running_after_start, c.zero)
    next_period = []
    for current, requested in zip(period, request):
        selected = mux2(c, start_accepted, current, requested)
        next_period.append(mux2(c, clear, selected, c.zero))
    selected_slow = mux2(c, start_accepted, slow_enable, request_slow)
    next_slow_enable = mux2(c, clear, selected_slow, c.zero)

    c.output("zero_period", zero_period)
    c.output("start_accepted", start_accepted)
    c.output("zero_period_rejected", zero_rejected)
    c.output("cancel_previous", cancel)
    c.output("clear_period", clear)
    c.output("clear_slow_clock", clear)
    c.output("clear_pulse_counter", clear)
    c.output("clear_pending", reset)
    c.output("expiry", expiry)
    c.output("timer_interrupt", timer_irq)
    c.output("slow_clock_interrupt", slow_irq)
    c.output("next_running", next_running)
    c.output("next_slow_enable", next_slow_enable)
    c.output_bus("next_period", next_period)
    c.output_bus("next_deadline", next_deadline)
    c.output_bus("next_phase", next_phase)
    c.output_bus("irq_bits", irq_bits)
    return c


def resources(circuit=None):
    """Resource view of a fresh circuit (or a supplied one), in KR1554LA3 units."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    raw = circuit.resources()
    return {
        "nand_gates": raw["nand_gates"],
        "packages": raw["quad_nand_packages"],
        "quad_nand_packages": raw["quad_nand_packages"],
        "depth": raw["max_logic_depth"],
        "unused_nand_sections": raw["unused_nand_sections"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "max_internal_input_loads": raw["max_internal_input_loads"],
        "scope": ("functional four-NAND package allocation, not an "
                  "electrically qualified inventory"),
    }


def make_inputs(period=0, request_period=None, now=0, deadline=0, phase=0,
                running=0, slow_enable=0, request_slow=None, start=0, stop=0,
                reset=0, *, x_level=None, z_level=None):
    """Complete, validated input map, including optional X/Z injection."""
    period = check_period(period, "period")
    if request_period is None:
        request_period = period
    request_period = check_period(request_period, "request_period")
    if request_slow is None:
        request_slow = slow_enable
    request_slow = check_bit("request_slow", request_slow)
    now = check_tick(now, "now")
    deadline = check_tick(deadline, "deadline")
    if type(phase) is not int or not 0 <= phase <= PHASE_MASK:
        raise UnsupportedTimerVector(f"phase must be in 0..{PHASE_MASK}")

    bits = {
        "start": check_bit("start", start),
        "stop": check_bit("stop", stop),
        "reset": check_bit("reset", reset),
        "running": check_bit("running", running),
        "slow_enable": check_bit("slow_enable", slow_enable),
        "request_slow": request_slow,
    }
    if bits["start"] + bits["stop"] + bits["reset"] > 1:
        raise UnsupportedTimerVector(
            "start, stop and reset are exclusive control inputs")

    inputs = {}
    inputs.update(bus_inputs("period", PERIOD_BITS, period))
    inputs.update(bus_inputs("request_period", PERIOD_BITS, request_period))
    inputs.update(bus_inputs("now", TIME_BITS, now))
    inputs.update(bus_inputs("deadline", TIME_BITS, deadline))
    inputs.update(bus_inputs("phase", PHASE_BITS, phase))
    inputs.update(bits)

    if x_level is not None and z_level is not None:
        raise UnsupportedTimerVector("use either x_level or z_level")
    for name, level in (("x_level", "X"), ("z_level", "Z")):
        target = x_level if name == "x_level" else z_level
        if target is None:
            continue
        if not isinstance(target, str) or target not in inputs:
            raise UnsupportedTimerVector(f"unknown input to drive: {target!r}")
        inputs[target] = level
    return inputs


def _snapshot(outputs):
    snapshot = {}
    for name in SCALAR_OUTPUTS:
        level = outputs[name]
        if level is Logic.ONE:
            snapshot[name] = 1
        elif level is Logic.ZERO:
            snapshot[name] = 0
        else:
            raise UnsupportedTimerVector(
                f"output {name} is not binary: {level!r}")
    for name, width in BUS_OUTPUTS:
        try:
            snapshot[name] = bus_value(outputs, name, width)
        except ValueError as error:
            raise UnsupportedTimerVector(str(error)) from error
    return snapshot


def probe(circuit=None, **inputs):
    """Evaluate one vector; X/Z outputs cause an explicit refusal."""
    return probe_raw(make_inputs(**inputs), circuit=circuit)


def probe_raw(inputs, circuit=None):
    """Evaluate a complete input map, including deliberately injected X/Z."""
    circuit = build_circuit() if circuit is None else circuit
    if not isinstance(circuit, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    if set(inputs) != set(make_inputs()):
        raise UnsupportedTimerVector("input map does not match the circuit")
    return _snapshot(circuit.evaluate(inputs))


def _view_of(timer):
    """Read-only input view of a canonical timer at a stable boundary."""
    if not isinstance(timer, TimerBlock):
        raise TypeError("timer must be a TimerBlock")
    next_tick = timer.next_pulse_tick
    view = {
        "period": check_period(timer.period_ticks, "period"),
        "now": check_tick(timer.now, "now"),
        "deadline": check_tick(
            timer.now if next_tick is None else next_tick, "deadline"),
        "running": int(timer.running),
        "slow_enable": int(timer.include_slow_clock),
        "phase": timer.pulses & PHASE_MASK,
        "start": 0,
        "stop": 0,
        "reset": 0,
    }
    view["request_period"] = view["period"]
    view["request_slow"] = view["slow_enable"]
    return view


def probe_timer(timer, circuit=None):
    """Read a caller-owned timer without mutating it or its callbacks."""
    return probe(circuit=circuit, **_view_of(timer))


def _command_expected(inputs):
    zero = int(inputs["request_period"] == 0)
    start = inputs["start"]
    clear = inputs["stop"] or inputs["reset"]
    accepted = start and not zero
    return {
        "zero_period": zero,
        "start_accepted": int(accepted),
        "zero_period_rejected": int(start and zero),
        "cancel_previous": int(accepted),
        "clear_period": int(clear),
        "clear_slow_clock": int(clear),
        "clear_pulse_counter": int(clear),
        "clear_pending": int(inputs["reset"]),
    }


def _next_expected(timer, deadline=True):
    expected = {
        "next_period": timer.period_ticks,
        "next_phase": timer.pulses & PHASE_MASK,
        "next_slow_enable": int(timer.include_slow_clock),
        "next_running": int(timer.running),
    }
    if deadline:
        expected["next_deadline"] = (timer.now if timer.next_pulse_tick is None
                                     else timer.next_pulse_tick)
    return expected


def _pulse_view(pulse):
    return {
        "index": pulse.index,
        "tick": pulse.tick,
        "period_ticks": pulse.period_ticks,
        "interrupt_bits": pulse.interrupt_bits,
        "slow_clock": int(pulse.slow_clock),
    }


class TimerBlockNetlist:
    """Observe-only comparison of the NAND graph with a private TimerBlock."""

    def __init__(self):
        self.circuit = build_circuit()
        self._timer = TimerBlock()
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self.last_inputs = None
        self.last_outputs = None

    # --------------------------------------------------------------- helpers
    def reset(self):
        """Clear observations and the private canonical timer."""
        self._timer.reset()
        self._compared = 0
        self._mismatches = []
        self._cases = []
        self.last_inputs = None
        self.last_outputs = None
        return self

    def state(self):
        """Read-only view of the private canonical timer."""
        timer = self._timer
        return {
            "now": timer.now,
            "running": timer.running,
            "period_ticks": timer.period_ticks,
            "include_slow_clock": timer.include_slow_clock,
            "next_pulse_tick": timer.next_pulse_tick,
            "pulses": timer.pulses,
            "total_pulses": timer.total_pulses,
            "pending_interrupts": timer.pending_interrupts,
            "starts": timer.starts,
            "stops": timer.stops,
            "restarts": timer.restarts,
        }

    def probe(self):
        return probe_timer(self._timer, circuit=self.circuit)

    def resources(self):
        if isinstance(self.circuit, Circuit):
            return resources(self.circuit)
        return resources()

    def _compare_values(self, case, operation, expected, observed,
                        outcome="compared"):
        fields = {}
        for field in expected:
            want, got = expected[field], observed[field]
            fields[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "index": len(self._mismatches),
                    "case": case,
                    "operation": operation,
                    "outcome": outcome,
                    "field": field,
                    "expected": want,
                    "observed": got,
                })
        record = {
            "index": len(self._cases),
            "case": case,
            "operation": operation,
            "outcome": outcome,
            "fields": fields,
            "observed_state": dict(observed),
        }
        self._cases.append(record)
        return record

    def _record(self, case, operation, outcome, inputs, expected, extra=None):
        raw = self.circuit.evaluate(make_inputs(**inputs))
        self.last_inputs = inputs
        self.last_outputs = raw
        observed = _snapshot(raw)
        fields = {}
        for field in COMPARE_FIELDS:
            if field not in expected:
                continue
            want, got = expected[field], observed[field]
            fields[field] = {"expected": want, "observed": got}
            self._compared += 1
            if want != got:
                self._mismatches.append({
                    "index": len(self._mismatches),
                    "case": case,
                    "operation": operation,
                    "outcome": outcome,
                    "field": field,
                    "expected": want,
                    "observed": got,
                })
        record = {
            "index": len(self._cases),
            "case": case,
            "operation": operation,
            "outcome": outcome,
            "inputs": inputs,
            "fields": fields,
        }
        if extra:
            record.update(extra)
        self._cases.append(record)
        return record

    # ------------------------------------------------------------- commands
    def start(self, period, include_slow_clock=False):
        period = check_period(period, "period_ticks")
        if type(include_slow_clock) is not bool:
            raise TypeError("include_slow_clock must be bool")
        before = self.state()
        inputs = _view_of(self._timer)
        inputs.update(request_period=period,
                      request_slow=int(include_slow_clock), start=1)
        try:
            self._timer.start(period, include_slow_clock)
        except ValueError as error:
            outcome = "rejected_zero_period"
            reason = str(error)
        else:
            outcome = "accepted"
            reason = None
        expected = _command_expected(inputs)
        expected.update(_next_expected(self._timer))
        extra = {
            "period_ticks": period,
            "include_slow_clock": include_slow_clock,
            "state_before": before,
            "state_after": self.state(),
        }
        if reason is not None:
            extra["canonical_refusal"] = reason
        return self._record(
            f"start:{period}:{int(include_slow_clock)}", "start", outcome,
            inputs, expected, extra)

    def stop(self):
        before = self.state()
        inputs = _view_of(self._timer)
        inputs["stop"] = 1
        self._timer.stop()
        expected = _command_expected(inputs)
        expected.update(_next_expected(self._timer, deadline=False))
        return self._record("stop", "stop", "cleared", inputs, expected, {
            "state_before": before,
            "state_after": self.state(),
        })

    def apply_reset(self):
        before = self.state()
        inputs = _view_of(self._timer)
        inputs["reset"] = 1
        self._timer.reset()
        expected = _command_expected(inputs)
        expected.update(_next_expected(self._timer, deadline=False))
        return self._record("reset", "reset", "cleared", inputs, expected, {
            "state_before": before,
            "state_after": self.state(),
        })

    def take_interrupts(self):
        """Acknowledgement stays with the canonical block, not the graph."""
        return self._timer.take_interrupts()

    # ---------------------------------------------------------- logical time
    def tick(self):
        inputs = _view_of(self._timer)
        pulses = self._timer.tick()
        expected = _command_expected(inputs)
        expected["expiry"] = int(bool(pulses))
        expected["timer_interrupt"] = int(bool(pulses))
        bits = pulses[0].interrupt_bits if pulses else 0
        expected["slow_clock_interrupt"] = int(
            bool(bits & SLOW_CLOCK_INTERRUPT))
        expected["irq_bits"] = bits
        expected.update(_next_expected(self._timer))
        return self._record("tick", "tick", "expiry" if pulses else "idle",
                            inputs, expected,
                            {"canonical_pulses": [_pulse_view(p)
                                                  for p in pulses]})

    def advance(self, ticks):
        if type(ticks) is not int:
            raise TypeError("ticks must be an integer number of logical ticks")
        if ticks < 0:
            raise ValueError("ticks must be non-negative")
        if ticks > MAX_ADVANCE_TICKS:
            raise UnsupportedTimerVector(
                f"advance above {MAX_ADVANCE_TICKS} ticks is refused")
        initial = _view_of(self._timer)
        target = initial["now"] + ticks
        if target > MAX_TIME:
            raise UnsupportedTimerVector(
                f"advance target {target} exceeds the logical time domain")
        running = initial["running"]
        period = initial["period"]
        deadline = initial["deadline"]
        due = 0
        if running and target >= deadline and period:
            due = (target - deadline) // period + 1
        if due > self._timer.max_pulses_per_advance:
            raise UnsupportedTimerVector(
                f"advance would emit {due} pulses above the model guard")
        if self._timer.pulses + due > self._timer.pulse_counter_max:
            raise UnsupportedTimerVector(
                "advance would overflow the canonical pulse counter")

        before = self.state()
        pending_before = self._timer.pending
        pulses = self._timer.advance(ticks)
        after = self.state()

        # Reconstruct one boundary at a time from the pre-advance snapshot,
        # then compare every boundary with the NAND graph and the canonical
        # pulse list.  Several pulses in one advance are explicit, not merged.
        phase_count = before["pulses"]
        aggregate = 0
        reconstructed = []
        now = initial["now"]
        for tick in range(now + 1, target + 1):
            expired = int(bool(running and tick >= deadline))
            slow_irq = int(bool(expired and initial["slow_enable"]
                                and phase_count % SLOW_CLOCK_DIVISOR
                                == SLOW_PHASE))
            bits = (TIMER_INTERRUPT | SLOW_CLOCK_INTERRUPT) if slow_irq else (
                TIMER_INTERRUPT if expired else 0)
            inputs = dict(initial)
            inputs.update(now=tick - 1, deadline=deadline, phase=phase_count
                          & PHASE_MASK)
            expected = _command_expected(inputs)
            expected.update({
                "expiry": expired,
                "timer_interrupt": expired,
                "slow_clock_interrupt": slow_irq,
                "irq_bits": bits,
                "next_period": period,
                "next_slow_enable": initial["slow_enable"],
                "next_running": running,
            })
            if expired:
                deadline += period
                phase_count += 1
                aggregate |= bits
            expected["next_phase"] = phase_count & PHASE_MASK
            expected["next_deadline"] = deadline
            if expired:
                reconstructed.append({
                    "index": phase_count,
                    "tick": tick,
                    "period_ticks": period,
                    "interrupt_bits": bits,
                    "slow_clock": slow_irq,
                })
            outcome = "expiry" if expired else "idle"
            self._record(f"advance:{ticks}:tick:{tick}", "advance.tick",
                         outcome, inputs, expected,
                         {"advance_ticks": ticks, "tick": tick})

        canonical_pulses = [_pulse_view(p) for p in pulses]
        for index in range(max(len(reconstructed), len(canonical_pulses))):
            want = reconstructed[index] if index < len(reconstructed) else None
            got = (canonical_pulses[index]
                   if index < len(canonical_pulses) else None)
            self._compare_values(
                f"advance:{ticks}:pulse:{index}", "advance.pulse",
                {name: want[name] if want is not None else None
                 for name in ("index", "tick", "period_ticks",
                              "interrupt_bits", "slow_clock")},
                got, outcome="expiry" if want is not None else "absent")

        final_expected = {
            "final_now": target,
            "final_running": bool(running),
            "final_period": period if running else 0,
            "final_deadline": deadline if running else None,
            "final_slow_enable": bool(initial["slow_enable"]),
            "final_pulses": phase_count,
            "final_total_pulses": before["total_pulses"] + len(canonical_pulses),
            "final_pending": pending_before | aggregate,
            "final_slow_pulses": sum(1 for p in reconstructed
                                     if p["slow_clock"]),
        }
        final_observed = {
            "final_now": after["now"],
            "final_running": after["running"],
            "final_period": after["period_ticks"],
            "final_deadline": after["next_pulse_tick"],
            "final_slow_enable": after["include_slow_clock"],
            "final_pulses": after["pulses"],
            "final_total_pulses": after["total_pulses"],
            "final_pending": after["pending_interrupts"],
            "final_slow_pulses": sum(p["slow_clock"]
                                     for p in canonical_pulses),
        }
        record = self._compare_values(
            f"advance:{ticks}:final", "advance.final",
            final_expected, final_observed, outcome="final")
        record["canonical_pulses"] = canonical_pulses
        record["nand_pulses"] = reconstructed
        return record

    # ------------------------------------------------------------- sequence
    def run(self, operations):
        """Run a deterministic script of comparisons on the private timer."""
        if isinstance(operations, (str, bytes)):
            raise TypeError("operations must be a sequence of tuples")
        for operation in operations:
            if not isinstance(operation, (tuple, list)) or not operation:
                raise UnsupportedTimerVector("invalid operation tuple")
            name = operation[0]
            if name == "start":
                self.start(*operation[1:])
            elif name == "zero":
                self.start(0, *(operation[1:]))
            elif name == "stop":
                self.stop()
            elif name == "reset":
                self.apply_reset()
            elif name == "tick":
                self.tick()
            elif name == "advance":
                self.advance(operation[1])
            elif name == "take":
                self.take_interrupts()
            else:
                raise UnsupportedTimerVector(f"unknown operation: {name!r}")
        return list(self._cases)

    # --------------------------------------------------------------- report
    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": list(self._mismatches),
            "cases": len(self._cases),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "tick_domain": "logical ticks",
            "interrupt_bits": {
                "timer": TIMER_INTERRUPT,
                "slow_clock": SLOW_CLOCK_INTERRUPT,
            },
            "slow_clock_divisor": SLOW_CLOCK_DIVISOR,
            "phase_bits": PHASE_BITS,
            "input_domains": {
                "period_bits": PERIOD_BITS,
                "time_bits": TIME_BITS,
                "max_advance_ticks": MAX_ADVANCE_TICKS,
            },
            "state_owner": "TimerBlock (private instance per netlist object)",
            "caller_blocks": "read-only probe, never mutated",
            "network": {
                "deadline": "NAND ripple adder now+1 compared with next pulse",
                "start": "request_period zero-detect, cancel and re-arm",
                "stop_reset": "explicit clear flags for period, phase and bits",
                "slow_clock": "expiry & selection & phase==3",
                "irq_bits": "only constant-backed bit positions are driven",
                "timing": "zero-delay topological, no physical quantity",
            },
            "scope": ("observe/reference NAND graph; canonical TimerBlock "
                      "remains the only state owner"),
            "sources": [
                "chips/timer_block.py",
                "chips/netlist.py",
            ],
        }

    def export(self, path):
        """Write a deterministic report once; an existing file is refused."""
        path = Path(path)
        payload = self.report()
        payload["netlist"] = self.circuit.export()
        text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
        return path


__all__ = [
    "ASSUMPTIONS", "BLOCK", "BUS_OUTPUTS", "COMPARE_FIELDS", "IRQ_BITS",
    "MAX_ADVANCE_TICKS", "PART", "PERIOD_BITS", "PHASE_BITS", "SCHEMA",
    "SCALAR_OUTPUTS", "SECTIONS_PER_PACKAGE", "SLOW_IRQ_BIT", "TIME_BITS",
    "TIMER_IRQ_BIT", "TIMING_STATUS", "UNMODELLED", "TimerBlockNetlist",
    "TimerNetlistError", "UnsupportedTimerPeriod", "UnsupportedTimerVector",
    "build_circuit", "check_bit", "check_period", "check_tick",
    "make_inputs", "probe", "probe_raw", "probe_timer", "resources",
]
