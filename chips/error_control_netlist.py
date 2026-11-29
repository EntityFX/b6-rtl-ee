"""Explicit NAND observe/reference network for АУ arithmetic error control.

The canonical :class:`chips.error_control.ArithmeticErrorControl` remains the
only owner of signal, permission, hold, release and delivery state.  This module
builds a fresh acyclic zero-delay circuit that evaluates **one logical step**:
it takes an explicit snapshot of that state plus one caller-supplied event and
produces the next-state bits, the stable interruption sample/cause and the
shared supervisor stop classification.  Every comparison drives private
canonical instances; no caller object, register bank or guest handler is
touched.

Covered contract:

* four arithmetic error signals (interruption, positive overflow, invalid
  divisor, input control) with version-tagged latch and queued release;
* four completion policies (stop, continue-and-report, continue-arithmetic-
  errors, input-control-only) and the independent input-control stop setting;
* SPOP input-control permission, odd operand parity, IZOP completion hold,
  single-operation release, queued release, request discard and general clear;
* cause encoding (bit 20 interruption, bit 21 positive overflow, bit 22 invalid
  divisor, bits 0..3 input source) and StopOnInternalInterrupt /
  StopOnControlInterrupt classification;
* directed, boundary and deterministic pseudorandom cross-checks with explicit
  mismatch recording.

Timing, pinout, electrical parameters and guest handler execution are out of
scope.  ``verified`` stays False and ``timing_status`` is ``"unknown"``.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from error_control import (  # noqa: E402
    INPUT_SOURCE_MASK, KNOWN_CONTROL_MASK, MASK50, STOP_ON_CONTROL_INTERRUPT,
    STOP_ON_INTERNAL_INTERRUPT, ArithmeticErrorControl,
    ArithmeticErrorControlError, ArithmeticErrorMode, ArithmeticErrorPolicy,
    ArithmeticInterruptionSample, arithmetic_stop_decision, encode_interruption,
)
from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, mux2, not1, or2,
    xor2, xor_reduce,
)

SCHEMA = "besm6-error-control-netlist-v1"
BLOCK = "arithmetic error control (АУ) explicit NAND observe/reference network"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

WORD_BITS = 50
SOURCE_BITS = 4
SIGNAL_COUNT = 4
VERSION_BITS = 4           # version counters 0..15; larger states are refused
RECEIVED_BITS = 4          # delivered-sample counter 0..15
CAUSE_WIDTH = 23           # bits 0..3 source, 20/21/22 arithmetic causes
STATUS_BITS = 4            # only M17 bits 2 and 3 are wired to the graph
MODE_BITS = 2
EVENT_BITS = 4

SIG_INTERRUPTION = 0
SIG_POSITIVE_OVERFLOW = 1
SIG_INVALID_DIVISOR = 2
SIG_INPUT_CONTROL = 3
SIGNAL_NAMES = (
    "interruption", "positive_overflow", "invalid_divisor", "input_control",
)

EVENT_CODES = {
    "begin": 0,
    "check": 1,
    "udo": 2,
    "complete": 3,
    "release_queued": 4,
    "release_single": 5,
    "discard": 6,
    "clear": 7,
    "take": 8,
}
CODE_EVENTS = {code: name for name, code in EVENT_CODES.items()}

MODE_CODES = {
    ArithmeticErrorMode.STOP: 0,
    ArithmeticErrorMode.CONTINUE_AND_REPORT: 1,
    ArithmeticErrorMode.CONTINUE_ARITHMETIC_ERRORS: 2,
    ArithmeticErrorMode.INPUT_CONTROL_ONLY: 3,
}
CODE_MODES = {code: mode for mode, code in MODE_CODES.items()}

COMPARE_FIELDS = (
    "signal_next", "version_next", "op_active_next", "permission_next",
    "held_next", "mismatch_next", "input_checked_next", "input_source_next",
    "latched_source_next", "release_valid_next", "release_version_next",
    "cause_next", "received_next", "delivery_valid", "delivery_signals",
    "delivery_source", "delivery_cause", "supervisor_cause",
    "supervisor_calls", "blocks_next", "unsupported_event", "parity",
    "mismatch_new",
)
STOP_FIELDS = (
    "arithmetic", "control", "stop_internal", "stop_control",
    "stop_flags", "halt",
)

ASSUMPTIONS = (
    "The circuit is a combinational one-step transition: current canonical "
    "state is supplied as input bits and no circuit node stores state; it is "
    "not a second executor of ArithmeticErrorControl.",
    "The C# scheduled +2-cycle permission, +1-cycle release and eight-cycle "
    "general clear are collapsed into explicit caller events, as in the "
    "canonical untimed block.",
    "Version counters are 4 bits wide and at most one queued release is "
    "represented; a snapshot outside those bounds is refused explicitly "
    "rather than truncated or silently skipped.",
    "Only arithmetic causes (bits 0..3 and 20..22) are carried by the cause "
    "bus; other interrupt-controller causes stay with their own owner.",
    "Only M17 bits 2 (StopOnInternalInterrupt) and 3 "
    "(StopOnControlInterrupt) are wired; other known control flags are "
    "validated by the canonical comparator but do not change this graph.",
    "Operand control is odd parity over a stable 50-bit word supplied by the "
    "caller; folding-bus waveforms are not modelled.",
    "The receiving interruption register, last sample and all timing are "
    "external; supervisor_cause is a value strobe recorded by a private "
    "supervisor double, not a second GRP latch.",
    "KR1554LA3 is a functional four-section NAND package allocation from the "
    "real Circuit; no pinout, propagation delay, setup/hold or fan-out is "
    "claimed.",
)

UNMODELLED = (
    "guest handler execution, supervisor entry, K/H/ApplyC commit and "
    "instruction fetch",
    "electrical latch behaviour, clock cycles, gate delays, fan-out, power, "
    "pinout and routing",
    "the eight-cycle general-clear microsequence and all C# callback timing",
    "overlapped arithmetic units and simultaneous-source bus arbitration",
    "the physical register receiving the delivered cause and last-sample "
    "history after release",
    "cause bits above 22 and M17 flags other than 0x004/0x008",
)


class UnsupportedErrorControlCase(RuntimeError):
    """Explicit refusal of a case, event, state or vector outside the model."""


# ------------------------------------------------------------------- helpers
def _and_reduce(c, wires):
    current = list(wires)
    if not current:
        return c.one
    while len(current) > 1:
        following = [and2(c, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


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


def _decode(c, code, wires):
    terms = [wire if (code >> index) & 1 else not1(c, wire)
             for index, wire in enumerate(wires)]
    return _and_reduce(c, terms)


def _increment(c, bits):
    result, _carry = adder(
        c, tuple(bits), (c.one,) + (c.zero,) * (len(bits) - 1), c.zero)
    return result


def _equal_bits(c, left, right):
    return _and_reduce(c, [not1(c, xor2(c, a, b))
                           for a, b in zip(left, right)])


# ------------------------------------------------------------------ netlist
def build_circuit():
    """Build a fresh acyclic NAND network for one logical error-control step."""
    c = Circuit("besm6-error-control")
    event = c.input_bus("event", EVENT_BITS)
    mode_bits = c.input_bus("mode", MODE_BITS)
    stop_input = c.input("stop_on_input")
    positive_overflow = c.input("positive_overflow")
    enabled = c.input("enabled")
    word = c.input_bus("word", WORD_BITS)
    source = c.input_bus("source", SOURCE_BITS)
    status = c.input_bus("status", STATUS_BITS)
    arith_blocked = c.input("arith_blocked")

    sig = c.input_bus("signal", SIGNAL_COUNT)
    versions = tuple(c.input_bus(f"ver{i}", VERSION_BITS)
                     for i in range(SIGNAL_COUNT))
    op_active = c.input("op_active")
    permission = c.input("permission")
    held = c.input("held")
    mismatch = c.input("mismatch")
    input_checked = c.input("input_checked")
    input_source = c.input_bus("input_source", SOURCE_BITS)
    latched_source = c.input_bus("latched_source", SOURCE_BITS)
    release_valid = c.input("release_valid")
    queued_versions = tuple(c.input_bus(f"release_ver{i}", VERSION_BITS)
                            for i in range(SIGNAL_COUNT))
    cause = c.input_bus("cause", CAUSE_WIDTH)
    received = c.input_bus("received", RECEIVED_BITS)

    events = {name: _decode(c, code, event)
              for name, code in EVENT_CODES.items()}
    event_valid = _or_reduce(c, tuple(events.values()))

    mode_stop = and2(c, not1(c, mode_bits[1]), not1(c, mode_bits[0]))
    mode_report = and2(c, not1(c, mode_bits[1]), mode_bits[0])
    mode_arith = and2(c, mode_bits[1], not1(c, mode_bits[0]))
    mode_input = and2(c, mode_bits[1], mode_bits[0])
    mode_not_input = not1(c, mode_input)

    # Odd parity over the whole stable word; mismatch is its negation.
    parity = xor_reduce(c, word)
    mismatch_new = and2(c, enabled, not1(c, parity))
    # mux2(select, a, b) yields a at select=0 and b at select=1.
    src_stage = tuple(mux2(c, events["check"], input_source[i], source[i])
                      for i in range(SOURCE_BITS))
    mis_stage = mux2(c, events["check"], mismatch, mismatch_new)

    # Input-control indication: SPOP rechecks the stored mismatch, IZOP-side
    # check_input rechecks the freshly sampled word under granted permission.
    ind_begin = and2(c, events["begin"], mismatch)
    ind_check = and2(c, and2(c, events["check"], permission), mismatch_new)
    indication = or2(c, ind_begin, ind_check)

    new_overflow = and2(
        c, events["complete"],
        and2(c, positive_overflow, not1(c, sig[SIG_INPUT_CONTROL])))
    late_interrupt = and2(c, events["udo"], mode_not_input)
    late_overflow = and2(c, new_overflow, mode_not_input)

    # Per-signal raise strobes; versions advance on every raise of that signal,
    # including a repeated raise of an already latched indication.
    raise_bits = (
        or2(c, indication, or2(c, late_interrupt, late_overflow)),
        or2(c, events["udo"], new_overflow),
        events["udo"],
        indication,
    )
    version_next = []
    for index in range(SIGNAL_COUNT):
        incremented = _increment(c, versions[index])
        version_next.append(tuple(
            mux2(c, raise_bits[index], versions[index][bit], incremented[bit])
            for bit in range(VERSION_BITS)))

    raised = tuple(or2(c, sig[index], raise_bits[index])
                   for index in range(SIGNAL_COUNT))

    # Completion hold: STOP always holds an interrupted operation; the other
    # policies hold only the selected arithmetic/input-control classes.
    overflow_signal = or2(c, new_overflow, sig[SIG_POSITIVE_OVERFLOW])
    interrupted = or2(c, held, sig[SIG_INTERRUPTION])
    interrupted_complete = or2(
        c, interrupted, and2(c, new_overflow, mode_not_input))
    hold_arith = and2(
        c, and2(c, mode_arith, not1(c, overflow_signal)), stop_input)
    hold_input = and2(
        c, and2(c, mode_input, sig[SIG_INPUT_CONTROL]), stop_input)
    hold_any = or2(c, mode_stop, or2(c, hold_arith, hold_input))
    hold = and2(c, events["complete"],
                and2(c, interrupted_complete, hold_any))

    # A non-held completion queues one release and clears UDO at IZOP.
    nonzero_signals = _or_reduce(c, raised)
    queue_release = and2(c, events["complete"],
                         and2(c, not1(c, hold), nonzero_signals))
    clear_udo = and2(c, events["complete"], not1(c, hold))
    after_udo = tuple(
        mux2(c, clear_udo, raised[index], c.zero)
        if index == SIG_INVALID_DIVISOR else raised[index]
        for index in range(SIGNAL_COUNT))
    equal_versions = tuple(_equal_bits(c, versions[index], queued_versions[index])
                           for index in range(SIGNAL_COUNT))
    queued_clear = tuple(
        and2(c, and2(c, release_valid, events["release_queued"]),
             equal_versions[index]) for index in range(SIGNAL_COUNT))
    after_release = tuple(
        mux2(c, queued_clear[index], after_udo[index], c.zero)
        for index in range(SIGNAL_COUNT))
    zero_signals = or2(c, events["release_single"], events["clear"])
    signal_next = tuple(and2(c, not1(c, zero_signals), after_release[index])
                        for index in range(SIGNAL_COUNT))

    consume_release = or2(c, events["release_queued"], events["clear"])
    release_valid_next = mux2(
        c, queue_release,
        mux2(c, consume_release, release_valid, c.zero),
        c.one)
    queued_version_next = tuple(
        tuple(mux2(
            c, queue_release,
            mux2(c, consume_release, queued_versions[index][bit], c.zero),
            version_next[index][bit])
            for bit in range(VERSION_BITS)) for index in range(SIGNAL_COUNT))

    end_operation = or2(c, or2(c, events["complete"], events["discard"]),
                        events["clear"])
    op_active_next = and2(c, not1(c, end_operation),
                          or2(c, events["begin"], op_active))
    permission_next = and2(c, not1(c, end_operation),
                           or2(c, events["begin"], permission))
    held_next = mux2(
        c, events["complete"],
        and2(c, not1(c, or2(c, events["release_single"], events["clear"])),
             held),
        hold)
    checked_next = and2(c, not1(c, events["clear"]),
                        or2(c, events["check"], input_checked))
    mismatch_next = and2(c, not1(c, events["clear"]),
                         mux2(c, events["discard"], mis_stage, c.zero))
    source_next = tuple(
        and2(c, not1(c, events["clear"]),
             mux2(c, events["discard"], src_stage[index], c.zero))
        for index in range(SOURCE_BITS))

    latch_source = and2(c, indication, not1(c, sig[SIG_INPUT_CONTROL]))
    discard_source = and2(c, events["discard"],
                          not1(c, sig[SIG_INPUT_CONTROL]))
    latched_next = tuple(
        mux2(c, events["clear"],
             mux2(c, discard_source,
                  mux2(c, latch_source, latched_source[index],
                       src_stage[index]),
                  c.zero),
             c.zero)
        for index in range(SOURCE_BITS))

    # Stable interruption sample and its encoded cause on IZOP.
    outgoing = tuple(
        mux2(c, mode_input, raised[index], c.zero)
        if index in (SIG_POSITIVE_OVERFLOW, SIG_INVALID_DIVISOR)
        else raised[index] for index in range(SIGNAL_COUNT))
    delivery_valid = and2(c, events["complete"],
                          raised[SIG_INTERRUPTION])
    sample_source = tuple(
        mux2(c, raised[SIG_INPUT_CONTROL], source_next[index],
             latched_next[index]) for index in range(SOURCE_BITS))
    cause_bits = [c.zero] * CAUSE_WIDTH
    cause_bits[20] = delivery_valid
    cause_bits[21] = and2(c, delivery_valid, outgoing[SIG_POSITIVE_OVERFLOW])
    cause_bits[22] = and2(c, delivery_valid, outgoing[SIG_INVALID_DIVISOR])
    for index in range(SOURCE_BITS):
        cause_bits[index] = and2(
            c, delivery_valid,
            and2(c, outgoing[SIG_INPUT_CONTROL], sample_source[index]))
    cause_next = tuple(
        or2(c, mux2(c, events["take"], cause[index], c.zero), cause_bits[index])
        for index in range(CAUSE_WIDTH))
    received_next, _received_carry = adder(
        c, received, tuple([delivery_valid]
                           + [c.zero] * (RECEIVED_BITS - 1)), c.zero)

    # Shared supervisor stop classification of the supplied cause.
    arithmetic = or2(c, cause[21], cause[22])
    control = or2(c, cause[20], cause[14])
    stop_internal, stop_control = status[2], status[3]
    arithmetic_stop = or2(c, stop_internal, stop_control)
    halt_arithmetic = and2(c, arithmetic_stop, not1(c, arith_blocked))
    halt_control = and2(c, control, stop_control)
    halt_non_arithmetic = mux2(c, control, stop_internal, halt_control)
    halt = mux2(c, arithmetic, halt_non_arithmetic, halt_arithmetic)
    other_internal = mux2(c, control, c.one, c.zero)
    other_control = mux2(c, control, c.zero, c.one)
    flag_internal = mux2(c, arithmetic, other_internal, c.one)
    flag_control = mux2(c, arithmetic, other_control, c.one)

    blocks_next = or2(c, held, sig[SIG_INTERRUPTION])
    unsupported_event = not1(c, event_valid)

    c.output_bus("signal_next", signal_next)
    c.output_bus("version_next",
                 tuple(bit for group in version_next for bit in group))
    c.output("op_active_next", op_active_next)
    c.output("permission_next", permission_next)
    c.output("held_next", held_next)
    c.output("mismatch_next", mismatch_next)
    c.output("input_checked_next", checked_next)
    c.output_bus("input_source_next", source_next)
    c.output_bus("latched_source_next", latched_next)
    c.output("release_valid_next", release_valid_next)
    c.output_bus("release_version_next",
                 tuple(bit for group in queued_version_next for bit in group))
    c.output_bus("cause_next", cause_next)
    c.output_bus("received_next", received_next)
    c.output("delivery_valid", delivery_valid)
    c.output_bus("delivery_signals", tuple(
        and2(c, delivery_valid, bit) for bit in outgoing))
    c.output_bus("delivery_source", tuple(
        and2(c, delivery_valid, bit) for bit in sample_source))
    c.output_bus("delivery_cause", tuple(cause_bits))
    c.output("blocks_next", blocks_next)
    c.output("arithmetic", arithmetic)
    c.output("control", control)
    c.output("stop_internal", stop_internal)
    c.output("stop_control", stop_control)
    c.output_bus("stop_flags", (flag_internal, flag_control))
    c.output("halt", halt)
    c.output("unsupported_event", unsupported_event)
    c.output("parity", parity)
    c.output("mismatch_new", mismatch_new)
    return c


def resources(circuit=None):
    """Measure a real Circuit; KR1554LA3 sections are four per package."""
    c = build_circuit() if circuit is None else circuit
    if not isinstance(c, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    measured = c.resources()
    return {
        "nand_gates": measured["nand_gates"],
        "packages": measured["quad_nand_packages"],
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "part": PART,
        "unused_nand_sections": measured["unused_nand_sections"],
        "depth": measured["max_logic_depth"],
        "max_internal_input_loads": measured["max_internal_input_loads"],
        "scope": ("functional four-NAND package allocation from the explicit "
                  "Circuit; not an electrically qualified BOM"),
    }


# -------------------------------------------------------------------- cases
@dataclass(frozen=True)
class Step:
    """One explicit logical event with all of its caller-supplied operands."""

    event: str
    word: int = 0
    source: int = 0
    enabled: bool = True
    positive_overflow: bool = False

    def __post_init__(self):
        if self.event not in EVENT_CODES:
            raise ValueError(f"unsupported error-control event: {self.event!r}")
        if type(self.word) is not int or not 0 <= self.word <= MASK50:
            raise ValueError("word must be an integer in 0..MASK50")
        if type(self.source) is not int or not 0 <= self.source <= INPUT_SOURCE_MASK:
            raise ValueError("source must be an integer in 0..15")
        for name in ("enabled", "positive_overflow"):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be bool")


@dataclass(frozen=True)
class Case:
    """A named sequence applied to a private canonical instance."""

    name: str
    mode: ArithmeticErrorMode
    steps: tuple
    stop_on_input: bool = True
    status: int = 0
    arith_blocked: bool = False
    family: str = "directed"

    def __post_init__(self):
        if not isinstance(self.mode, ArithmeticErrorMode):
            raise TypeError("mode must be an ArithmeticErrorMode")
        if not self.steps or any(not isinstance(step, Step) for step in self.steps):
            raise ValueError("steps must be a non-empty tuple of Step objects")
        if type(self.stop_on_input) is not bool or type(self.arith_blocked) is not bool:
            raise TypeError("stop_on_input and arith_blocked must be bool")
        if type(self.status) is not int or not 0 <= self.status <= 0xFFFFFFFF:
            raise ValueError("status must be a 32-bit unsigned integer")
        if self.status & ~KNOWN_CONTROL_MASK:
            raise ValueError("status contains unknown control flags")
        if self.family not in ("directed", "boundary", "random"):
            raise ValueError(f"unsupported case family: {self.family!r}")


class _CauseRecorder:
    """Private supervisor double; records value strobes, executes no handler."""

    def __init__(self):
        self.causes = []

    def latch_internal_cause(self, cause):
        if type(cause) is not int or not 0 <= cause <= (1 << 48) - 1:
            raise ValueError("latched cause must fit 48 bits")
        self.causes.append(cause)


# ------------------------------------------------------------------ harness
class ErrorControlNetlist:
    """Compare the explicit NAND graph with private canonical error controls."""

    def __init__(self, *, seed=0x45524354, random_cases=24):
        if type(seed) is not int or seed < 0:
            raise ValueError("seed must be a non-negative integer")
        if type(random_cases) is not int or not 0 <= random_cases <= 512:
            raise ValueError("random_cases must be an integer in 0..512")
        self.circuit = build_circuit()
        self.seed = seed
        self.random_cases = random_cases
        self.reset()

    def reset(self):
        """Clear observations only; keep the same built circuit."""
        self.cases = 0
        self.compared = 0
        self.mismatches = []
        self._outcomes = {"applied": 0, "refused": 0}
        self._families = {"directed": 0, "boundary": 0, "random": 0}
        self._fast_report = None
        return self

    def resources(self):
        return resources(self.circuit)

    # ------------------------------------------------------------ snapshots
    @staticmethod
    def snapshot(unit):
        """Read a canonical unit without mutating it; refuse out-of-model state."""
        if not isinstance(unit, ArithmeticErrorControl):
            raise TypeError("unit must be ArithmeticErrorControl")
        versions = tuple(unit._signal_versions)
        if (len(versions) != SIGNAL_COUNT
                or any(type(v) is not int or not 0 <= v < (1 << VERSION_BITS)
                       for v in versions)):
            raise UnsupportedErrorControlCase("signal version does not fit 4 bits")
        pending = tuple(unit._pending_releases)
        if len(pending) > 1:
            raise UnsupportedErrorControlCase("more than one queued release")
        if pending and any(
                type(v) is not int or not 0 <= v < (1 << VERSION_BITS)
                for v in pending[0]):
            raise UnsupportedErrorControlCase("queued version does not fit 4 bits")
        cause = unit.pending_cause
        if type(cause) is not int or not 0 <= cause < (1 << CAUSE_WIDTH):
            raise UnsupportedErrorControlCase("cause outside bits 0..22")
        received = unit.received_samples
        if type(received) is not int or not 0 <= received < (1 << RECEIVED_BITS):
            raise UnsupportedErrorControlCase("received sample counter overflow")
        for name in ("input_source", "latched_input_source"):
            value = getattr(unit, name)
            if type(value) is not int or not 0 <= value <= INPUT_SOURCE_MASK:
                raise UnsupportedErrorControlCase(f"{name} outside 0..15")
        signals = int(unit.signals)
        if not 0 <= signals < (1 << SIGNAL_COUNT):
            raise UnsupportedErrorControlCase("unknown arithmetic error signal")
        return {
            "signals": signals,
            "versions": versions,
            "op_active": unit.operation_active,
            "permission": unit.input_control_permission,
            "held": unit.completion_held,
            "mismatch": unit._input_mismatch,
            "input_checked": unit.input_checked,
            "input_source": unit.input_source,
            "latched_source": unit.latched_input_source,
            "release_valid": bool(pending),
            "release_versions": pending[0] if pending else (0,) * SIGNAL_COUNT,
            "cause": cause,
            "received": received,
        }

    @staticmethod
    def _flat_versions(versions):
        return sum(value << (VERSION_BITS * index)
                   for index, value in enumerate(versions))

    @staticmethod
    def make_inputs(state, step, *, mode, stop_on_input, status=0,
                    arith_blocked=False):
        """Complete input map for ``Circuit.evaluate`` (strictly binary)."""
        if not isinstance(step, Step):
            raise TypeError("step must be a Step")
        try:
            mode_code = MODE_CODES[mode]
        except (KeyError, TypeError) as error:
            raise UnsupportedErrorControlCase(
                f"unsupported error-control policy: {mode!r}") from error
        values = {}
        values.update(bus_inputs("event", EVENT_BITS, EVENT_CODES[step.event]))
        values.update(bus_inputs("mode", MODE_BITS, mode_code))
        values["stop_on_input"] = int(stop_on_input)
        values["positive_overflow"] = int(
            step.positive_overflow if step.event == "complete" else False)
        values["enabled"] = int(step.enabled if step.event == "check" else False)
        values.update(bus_inputs(
            "word", WORD_BITS, step.word if step.event == "check" else 0))
        values.update(bus_inputs(
            "source", SOURCE_BITS, step.source if step.event == "check" else 0))
        values.update(bus_inputs("status", STATUS_BITS, status & 0xF))
        values["arith_blocked"] = int(arith_blocked)
        values.update(bus_inputs("signal", SIGNAL_COUNT, state["signals"]))
        for index in range(SIGNAL_COUNT):
            values.update(bus_inputs(
                f"ver{index}", VERSION_BITS, state["versions"][index]))
        for name in ("op_active", "permission", "held", "mismatch",
                     "input_checked", "release_valid"):
            values[name] = int(state[name])
        values.update(bus_inputs("input_source", SOURCE_BITS,
                                 state["input_source"]))
        values.update(bus_inputs("latched_source", SOURCE_BITS,
                                 state["latched_source"]))
        for index in range(SIGNAL_COUNT):
            values.update(bus_inputs(
                f"release_ver{index}", VERSION_BITS,
                state["release_versions"][index]))
        values.update(bus_inputs("cause", CAUSE_WIDTH, state["cause"]))
        values.update(bus_inputs("received", RECEIVED_BITS, state["received"]))
        return values

    # --------------------------------------------------------------- probe
    @staticmethod
    def _bit(outputs, name):
        level = outputs[name]
        if level not in (Logic.ZERO, Logic.ONE):
            raise ValueError(f"Output {name} is not deterministic: {level!r}")
        return int(level is Logic.ONE)

    def probe(self, inputs, circuit=None):
        """Evaluate one step; strict about X/Z in every returned field."""
        circuit = self.circuit if circuit is None else circuit
        if not isinstance(circuit, Circuit):
            raise TypeError("circuit must be a netlist.Circuit")
        outputs = circuit.evaluate(inputs)
        return {
            "signal_next": bus_value(outputs, "signal_next", SIGNAL_COUNT),
            "version_next": bus_value(
                outputs, "version_next", SIGNAL_COUNT * VERSION_BITS),
            "op_active_next": self._bit(outputs, "op_active_next"),
            "permission_next": self._bit(outputs, "permission_next"),
            "held_next": self._bit(outputs, "held_next"),
            "mismatch_next": self._bit(outputs, "mismatch_next"),
            "input_checked_next": self._bit(outputs, "input_checked_next"),
            "input_source_next": bus_value(
                outputs, "input_source_next", SOURCE_BITS),
            "latched_source_next": bus_value(
                outputs, "latched_source_next", SOURCE_BITS),
            "release_valid_next": self._bit(outputs, "release_valid_next"),
            "release_version_next": bus_value(
                outputs, "release_version_next", SIGNAL_COUNT * VERSION_BITS),
            "cause_next": bus_value(outputs, "cause_next", CAUSE_WIDTH),
            "received_next": bus_value(outputs, "received_next", RECEIVED_BITS),
            "delivery_valid": self._bit(outputs, "delivery_valid"),
            "delivery_signals": bus_value(
                outputs, "delivery_signals", SIGNAL_COUNT),
            "delivery_source": bus_value(outputs, "delivery_source", SOURCE_BITS),
            "delivery_cause": bus_value(outputs, "delivery_cause", CAUSE_WIDTH),
            "blocks_next": self._bit(outputs, "blocks_next"),
            "arithmetic": self._bit(outputs, "arithmetic"),
            "control": self._bit(outputs, "control"),
            "stop_internal": self._bit(outputs, "stop_internal"),
            "stop_control": self._bit(outputs, "stop_control"),
            "stop_flags": bus_value(outputs, "stop_flags", 2),
            "halt": self._bit(outputs, "halt"),
            "unsupported_event": self._bit(outputs, "unsupported_event"),
            "parity": self._bit(outputs, "parity"),
            "mismatch_new": self._bit(outputs, "mismatch_new"),
        }

    # ---------------------------------------------------------- comparison
    def _compare(self, case, index, field, expected, observed):
        self.compared += 1
        if expected != observed:
            self.mismatches.append({
                "case": case.name, "family": case.family, "step": index,
                "event": case.steps[index].event, "field": field,
                "expected": expected, "observed": observed,
            })

    @staticmethod
    def _apply(unit, step):
        if step.event == "begin":
            return unit.begin_operation()
        if step.event == "check":
            return unit.check_input(step.word, step.source, step.enabled)
        if step.event == "udo":
            return unit.indicate_invalid_divisor()
        if step.event == "complete":
            return unit.complete_operation(step.positive_overflow)
        if step.event == "release_queued":
            return unit.apply_release_signal()
        if step.event == "release_single":
            return unit.release()
        if step.event == "discard":
            return unit.discard_logical_request()
        if step.event == "clear":
            return unit.apply_general_clear_signal()
        return unit.take_interruption()

    def compare_step(self, unit, recorder, case, index):
        step = case.steps[index]
        before = self.snapshot(unit)
        inputs = self.make_inputs(
            before, step, mode=case.mode, stop_on_input=case.stop_on_input,
            status=case.status, arith_blocked=case.arith_blocked)
        observed = dict(self.probe(inputs))
        blocks_next = int(unit.blocks_next_operation)
        unsupported_event = 0
        supplied_word = step.word if step.event == "check" else 0
        parity_expected = int((supplied_word.bit_count() & 1) == 1)
        mismatch_new = int(step.event == "check" and step.enabled
                           and not parity_expected)
        self._compare(case, index, "blocks_next", blocks_next,
                      observed["blocks_next"])
        self._compare(case, index, "unsupported_event", unsupported_event,
                      observed["unsupported_event"])
        self._compare(case, index, "parity", parity_expected,
                      observed["parity"])
        self._compare(case, index, "mismatch_new", mismatch_new,
                      observed["mismatch_new"])

        try:
            sample = self._apply(unit, step)
        except ArithmeticErrorControlError as error:
            # An invalid sequence is an explicit mismatch, never a silent skip.
            self._outcomes["refused"] += 1
            self.mismatches.append({
                "case": case.name, "family": case.family, "step": index,
                "event": step.event, "field": "canonical_action",
                "expected": "applied", "observed": f"refused: {error}",
            })
            return observed
        self._outcomes["applied"] += 1
        after = self.snapshot(unit)
        observed["supervisor_cause"] = recorder.causes[-1] if recorder.causes else 0
        observed["supervisor_calls"] = len(recorder.causes)
        sample_obj = (sample if isinstance(sample, ArithmeticInterruptionSample)
                      else None)
        expected = {
            "signal_next": after["signals"],
            "version_next": self._flat_versions(after["versions"]),
            "op_active_next": int(after["op_active"]),
            "permission_next": int(after["permission"]),
            "held_next": int(after["held"]),
            "mismatch_next": int(after["mismatch"]),
            "input_checked_next": int(after["input_checked"]),
            "input_source_next": after["input_source"],
            "latched_source_next": after["latched_source"],
            "blocks_next": blocks_next,
            "unsupported_event": unsupported_event,
            "parity": parity_expected,
            "mismatch_new": mismatch_new,
            "release_valid_next": int(after["release_valid"]),
            "release_version_next": self._flat_versions(
                after["release_versions"]),
            "cause_next": after["cause"],
            "received_next": after["received"],
            "delivery_valid": int(sample_obj is not None),
            "delivery_signals": int(sample_obj.signals) if sample_obj else 0,
            "delivery_source": sample_obj.input_source if sample_obj else 0,
            "delivery_cause": encode_interruption(sample_obj) if sample_obj else 0,
            "supervisor_cause": recorder.causes[-1] if recorder.causes else 0,
            "supervisor_calls": len(recorder.causes),
        }
        for field in COMPARE_FIELDS:
            self._compare(case, index, field, expected[field], observed[field])

        # Stop classification is a separate observation of the cause that is
        # actually pending after this step.
        stop_inputs = dict(inputs)
        stop_inputs.update(bus_inputs("cause", CAUSE_WIDTH, after["cause"]))
        stop_observed = self.probe(stop_inputs)
        decision = arithmetic_stop_decision(
            after["cause"], case.status, case.arith_blocked)
        flags = ((1 if decision["stop_flags"] & STOP_ON_INTERNAL_INTERRUPT else 0)
                 | (2 if decision["stop_flags"] & STOP_ON_CONTROL_INTERRUPT else 0))
        stop_expected = {
            "arithmetic": int(decision["arithmetic"]),
            "control": int(decision["control"]),
            "stop_internal": int((case.status & STOP_ON_INTERNAL_INTERRUPT) != 0),
            "stop_control": int((case.status & STOP_ON_CONTROL_INTERRUPT) != 0),
            "stop_flags": flags,
            "halt": int(decision["stop"]),
        }
        for field in STOP_FIELDS:
            self._compare(case, index, f"stop.{field}", stop_expected[field],
                          stop_observed[field])
        return observed

    def compare_case(self, case):
        """Apply one private canonical sequence and compare every step."""
        if not isinstance(case, Case):
            raise TypeError("case must be a Case")
        recorder = _CauseRecorder()
        unit = ArithmeticErrorControl(
            ArithmeticErrorPolicy(case.mode, case.stop_on_input),
            supervisor=recorder)
        for index in range(len(case.steps)):
            self.compare_step(unit, recorder, case, index)
        return self.snapshot(unit)

    def run(self, cases=None):
        selected = list(self.build_cases() if cases is None else cases)
        if any(not isinstance(case, Case) for case in selected):
            raise TypeError("all cases must be Case objects")
        self.reset()
        for case in selected:
            self.compare_case(case)
            self.cases += 1
            self._families[case.family] += 1
        self._fast_report = {
            "block": "chips.error_control.ArithmeticErrorControl",
            "cases": self.cases,
            "compared": self.compared,
            "mismatches": len(self.mismatches),
            "coverage": dict(self._families),
        }
        return self.report()

    # --------------------------------------------------------- case builders
    @staticmethod
    def _cleanup(steps, mode, stop_on_input):
        """Append the release legal for the resulting completion state."""
        unit = ArithmeticErrorControl(
            ArithmeticErrorPolicy(mode, stop_on_input))
        for step in steps:
            ErrorControlNetlist._apply(unit, step)
        completed = list(steps)
        if unit.completion_held:
            completed.append(Step("release_single"))
        elif unit.pending_release_count:
            completed.append(Step("release_queued"))
        return tuple(completed)

    def build_directed_cases(self):
        cases = []

        def add(name, steps, mode, stop=True):
            cases.append(Case(
                name=name, mode=mode,
                steps=self._cleanup(steps, mode, stop),
                stop_on_input=stop, family="directed"))

        for mode in ArithmeticErrorMode:
            add(f"{mode.value}:overflow",
                (Step("begin"), Step("complete", positive_overflow=True)), mode)
            add(f"{mode.value}:udo",
                (Step("begin"), Step("udo"), Step("complete")), mode)

        add("input:before_spop",
            (Step("check", word=0, source=11), Step("begin"),
             Step("complete")), ArithmeticErrorMode.STOP)
        add("input:after_spop",
            (Step("begin"), Step("check", word=0, source=6),
             Step("check", word=1, source=7), Step("complete")),
            ArithmeticErrorMode.STOP)
        add("input:enabled_inhibited",
            (Step("check", word=0, source=9, enabled=False), Step("begin"),
             Step("complete")), ArithmeticErrorMode.CONTINUE_AND_REPORT)
        add("simultaneous:causes",
            (Step("check", word=0, source=15), Step("begin"), Step("udo"),
             Step("complete", positive_overflow=True)), ArithmeticErrorMode.STOP)
        add("simultaneous:input_only",
            (Step("check", word=0, source=3), Step("begin"), Step("udo"),
             Step("complete", positive_overflow=True)),
            ArithmeticErrorMode.INPUT_CONTROL_ONLY, stop=False)
        add("simultaneous:continue_arith",
            (Step("check", word=0, source=8), Step("begin"), Step("udo"),
             Step("complete", positive_overflow=True)),
            ArithmeticErrorMode.CONTINUE_ARITHMETIC_ERRORS)
        cases.append(Case(
            name="release:version_race", mode=ArithmeticErrorMode.INPUT_CONTROL_ONLY,
            steps=(Step("begin"), Step("complete", positive_overflow=True),
                   Step("begin"), Step("udo"), Step("release_queued"),
                   Step("complete"), Step("release_queued"), Step("take")),
            stop_on_input=True, family="directed"))
        cases.append(Case(
            name="clear:cancels_release", mode=ArithmeticErrorMode.CONTINUE_AND_REPORT,
            steps=(Step("begin"), Step("complete", positive_overflow=True),
                   Step("check", word=0, source=5), Step("clear"),
                   Step("begin"), Step("complete"), Step("take")),
            family="directed"))
        cases.append(Case(
            name="discard:keeps_latch", mode=ArithmeticErrorMode.STOP,
            steps=(Step("begin"), Step("check", word=0, source=4),
                   Step("discard"), Step("clear"), Step("begin"),
                   Step("complete"), Step("take")), family="directed"))
        cases.append(Case(
            name="hold:stop_then_restart", mode=ArithmeticErrorMode.STOP,
            steps=(Step("begin"), Step("complete", positive_overflow=True),
                   Step("release_single"), Step("begin"), Step("complete"),
                   Step("take")), family="directed"))
        cases.append(Case(
            name="input:recheck_after_release", mode=ArithmeticErrorMode.STOP,
            steps=(Step("check", word=0, source=4), Step("begin"),
                   Step("complete"), Step("release_single"), Step("begin"),
                   Step("complete"), Step("clear"), Step("begin"),
                   Step("complete")), family="directed"))
        return cases

    def build_boundary_cases(self):
        cases = []
        words = (0, 1, 3, MASK50, MASK50 - 1, (1 << 49) | (1 << 48) | 1)
        for mode in ArithmeticErrorMode:
            for word in words:
                for enabled, source in ((True, 0), (True, INPUT_SOURCE_MASK),
                                        (False, INPUT_SOURCE_MASK)):
                    steps = self._cleanup(
                        (Step("begin"), Step("check", word=word, source=source,
                                             enabled=enabled),
                         Step("complete", positive_overflow=True)), mode,
                        stop_on_input=True)
                    cases.append(Case(
                        name=f"boundary:{mode.value}:{word:x}:{int(enabled)}:{source}",
                        mode=mode, steps=steps, family="boundary"))
        causes = {
            "overflow": (Step("begin"), Step("complete", positive_overflow=True)),
            "udo": (Step("begin"), Step("udo"), Step("complete")),
            "input": (Step("check", word=0, source=7), Step("begin"),
                      Step("complete")),
            "all": (Step("check", word=0, source=15), Step("begin"),
                    Step("udo"), Step("complete", positive_overflow=True)),
        }
        for cause_name, steps in causes.items():
            for status in (0x000, 0x004, 0x008, 0x00C, 0x40F):
                for blocked in (False, True):
                    cases.append(Case(
                        name=f"stop:{cause_name}:{status:03X}:{int(blocked)}",
                        mode=ArithmeticErrorMode.STOP,
                        steps=steps, status=status,
                        arith_blocked=blocked, family="boundary"))
        return cases

    def build_random_cases(self, count=None, seed=None):
        count = self.random_cases if count is None else count
        if type(count) is not int or not 0 <= count <= 512:
            raise ValueError("count must be an integer in 0..512")
        rng = random.Random(self.seed if seed is None else seed)
        cases = []
        for number in range(count):
            mode = rng.choice(tuple(ArithmeticErrorMode))
            stop_on_input = bool(rng.getrandbits(1))
            status = rng.choice((0x000, 0x004, 0x008, 0x00C, 0x40F))
            blocked = bool(rng.getrandbits(1))
            unit = ArithmeticErrorControl(
                ArithmeticErrorPolicy(mode, stop_on_input))
            steps = []
            for _ in range(rng.randint(3, 7)):
                choices = ["take", "clear"]
                if not unit.operation_active and not unit.blocks_next_operation:
                    choices.append("begin")
                if unit.operation_active:
                    choices.extend(("check", "udo", "complete", "discard"))
                if unit.completion_held:
                    choices.append("release_single")
                elif unit.pending_release_count:
                    choices.append("release_queued")
                event = rng.choice(choices)
                step = Step(
                    event=event,
                    word=rng.choice((0, 1, MASK50, rng.getrandbits(WORD_BITS))),
                    source=rng.randrange(INPUT_SOURCE_MASK + 1),
                    enabled=bool(rng.getrandbits(1)),
                    positive_overflow=bool(rng.getrandbits(1)))
                steps.append(step)
                self._apply(unit, step)
            cases.append(Case(
                name=f"random:{number:03d}", mode=mode, steps=tuple(steps),
                stop_on_input=stop_on_input, status=status,
                arith_blocked=blocked, family="random"))
        return cases

    def build_cases(self):
        return (self.build_directed_cases() + self.build_boundary_cases()
                + self.build_random_cases())

    # --------------------------------------------------------------- report
    def report(self):
        fast = self._fast_report or {}
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self.compared,
            "mismatches": list(self.mismatches),
            "mismatch_count": len(self.mismatches),
            "cases": self.cases,
            "coverage": dict(self._families),
            "outcomes": dict(self._outcomes),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "oracle": fast.get("block", "chips.error_control.ArithmeticErrorControl"),
            "guest_handler": "not executed",
            "state_owner": "chips.error_control.ArithmeticErrorControl",
            "scope": ("observe/reference NAND transition graph; canonical block "
                      "remains the only error-control state owner"),
        }

    def export_netlist(self, path):
        """Create-only export of the raw Circuit; an existing file is refused."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(self.circuit.export(), indent=2) + "\n")
        return path


__all__ = [
    "ASSUMPTIONS", "BLOCK", "CAUSE_WIDTH", "CODE_EVENTS", "CODE_MODES",
    "COMPARE_FIELDS", "EVENT_BITS", "EVENT_CODES", "MODE_CODES", "PART",
    "SCHEMA", "SECTIONS_PER_PACKAGE", "SIGNAL_COUNT", "STOP_FIELDS",
    "TIMING_STATUS", "UNMODELLED", "VERSION_BITS", "WORD_BITS", "Case",
    "ErrorControlNetlist", "Step", "UnsupportedErrorControlCase",
    "build_circuit", "resources",
]
