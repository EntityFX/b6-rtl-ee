"""АУ: logical arithmetic-error control and interruption cause delivery.

Source contract:

* ``../besm6.net/src/Besm6.Runtime/Timing/Arithmetic/ArithmeticErrorControl.cs``
  — signals, four completion policies, input-control permission, latching,
  completion hold, single-operation release and general clear.
* ``../besm6.net/src/Besm6.Runtime/Timing/Arithmetic/ArithmeticInterruptionPort.cs``
  — cause encoding: bit 20 = interruption, bit 21 = positive overflow,
  bit 22 = invalid divisor, bits 0..3 = input source.
* ``../besm6.net/src/Besm6.Architecture/State/ControlUnitStatus.cs`` and
  ``../besm6.net/src/Besm6.Processor/Supervisor/SupervisorControl.cs`` —
  ``StopOnInternalInterrupt`` / ``StopOnControlInterrupt`` and the shared
  arithmetic/control stop classification.
* ``../besm6.net/src/Besm6.Runtime/Timing/Arithmetic/ArithmeticUnitStages.cs``
  — caller-supplied SPOP/IZOP boundaries and the instruction-control parity
  source ``MemoryWord50.HasValidOperandControl``.

This is an untimed logical block. The C# class schedules three internal
callbacks (input folding, input-control permission and one release). Their
cycle counts are not reimplemented here. Instead the caller supplies the same
boundaries explicitly:

* ``check_input`` is the stable input sample;
* ``begin_operation`` grants input-control permission for the whole operation
  (the scheduled +2-cycle permission is collapsed into the operation start);
* ``apply_release_signal`` applies one queued C# release event.

These collapses are recorded as assumptions in :meth:`report`. The block owns
only logical cause/signal state. It does not own the supervisor register, the
CPU start-up decision, memory, or electrical timing.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntFlag
from typing import Optional

MASK15 = 0x7FFF
MASK48 = (1 << 48) - 1
MASK50 = (1 << 50) - 1
INPUT_SOURCE_MASK = 0x0F
KNOWN_SIGNAL_MASK = 0x0F
KNOWN_CONTROL_MASK = 0xC1F

# ControlUnitStatus.cs / TO-8 §7.7.
STOP_ON_INTERNAL_INTERRUPT = 0x004
STOP_ON_CONTROL_INTERRUPT = 0x008

# ArithmeticInterruptionPort.cs / TO-8 §6.12.
CAUSE_INTERRUPTION_BIT = 20
CAUSE_POSITIVE_OVERFLOW_BIT = 21
CAUSE_INVALID_DIVISOR_BIT = 22
ARITHMETIC_CAUSE_MASK = (1 << 21) | (1 << 22)
CONTROL_CAUSE_MASK = (1 << 20) | (1 << 14)


class ArithmeticErrorControlError(RuntimeError):
    """Invalid sequencing or an unsupported mode; never a silent skip."""


class ArithmeticErrorSignal(IntFlag):
    """Logical АУ error indications (ArithmeticErrorSignals)."""

    NONE = 0
    INTERRUPTION = 1  # УПр — interruption of the arithmetic unit.
    POSITIVE_OVERFLOW = 2  # АВП — emergency overflow.
    INVALID_DIVISOR = 4  # УДО — non-normalized divisor.
    INPUT_CONTROL = 8  # Input operand control mismatch.


# Source-mirroring aliases so callers can use the C# names directly.
Interruption = ArithmeticErrorSignal.INTERRUPTION
PositiveOverflow = ArithmeticErrorSignal.POSITIVE_OVERFLOW
InvalidDivisor = ArithmeticErrorSignal.INVALID_DIVISOR
InputControl = ArithmeticErrorSignal.INPUT_CONTROL
NONE_SIGNALS = ArithmeticErrorSignal.NONE


class ArithmeticErrorMode(str, Enum):
    """The four completion policies of TO-3 §3.28."""

    STOP = "stop"
    CONTINUE_AND_REPORT = "continue_and_report"
    CONTINUE_ARITHMETIC_ERRORS = "continue_arithmetic_errors"
    INPUT_CONTROL_ONLY = "input_control_only"


# Source-mirroring policy aliases.
Stop = ArithmeticErrorMode.STOP
ContinueAndReport = ArithmeticErrorMode.CONTINUE_AND_REPORT
ContinueArithmeticErrors = ArithmeticErrorMode.CONTINUE_ARITHMETIC_ERRORS
InputControlOnly = ArithmeticErrorMode.INPUT_CONTROL_ONLY


def _validate_bool(name: str, value: object) -> bool:
    if type(value) is not bool:
        raise TypeError(f"{name} must be bool")
    return value


def _validate_int(name: str, value: object, low: int, high: int) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not low <= value <= high:
        raise ValueError(f"{name} must be in {low}..{high}")
    return value


@dataclass(frozen=True)
class ArithmeticErrorPolicy:
    """Mode plus the independent input-control stop setting."""

    mode: ArithmeticErrorMode = ArithmeticErrorMode.STOP
    stop_on_input_control: bool = True

    def __post_init__(self):
        mode = self.mode
        if not isinstance(mode, ArithmeticErrorMode):
            try:
                mode = ArithmeticErrorMode(mode)
            except (TypeError, ValueError) as error:
                raise ValueError(f"Unknown arithmetic error policy: {mode!r}") from error
            object.__setattr__(self, "mode", mode)
        _validate_bool("stop_on_input_control", self.stop_on_input_control)


@dataclass(frozen=True)
class ArithmeticInterruptionSample:
    """Stable IZOP cause delivered to the interruption register.

    ``input_source`` is meaningful only together with ``INPUT_CONTROL``;
    the encoder still validates its 4-bit range for every sample.
    """

    signals: ArithmeticErrorSignal
    input_source: int = 0

    def __post_init__(self):
        signals = self.signals
        if not isinstance(signals, ArithmeticErrorSignal):
            try:
                signals = ArithmeticErrorSignal(signals)
            except (TypeError, ValueError) as error:
                raise ValueError(f"Unknown arithmetic error signal: {signals!r}") from error
            object.__setattr__(self, "signals", signals)
        if int(signals) & ~KNOWN_SIGNAL_MASK:
            raise ValueError(f"Unknown arithmetic error signal: {signals!r}")
        _validate_int("input_source", self.input_source, 0, INPUT_SOURCE_MASK)


def has_valid_operand_control(raw_word: int) -> bool:
    """MemoryWord50.HasValidOperandControl: odd parity over all 50 bits."""
    _validate_int("raw_word", raw_word, 0, MASK50)
    return (raw_word.bit_count() & 1) == 1


def encode_interruption(sample: ArithmeticInterruptionSample) -> int:
    """ArithmeticInterruptionPort.Encode, without a timeline."""
    if not isinstance(sample, ArithmeticInterruptionSample):
        raise TypeError("sample must be ArithmeticInterruptionSample")
    signals = sample.signals
    if int(signals) & ~KNOWN_SIGNAL_MASK:
        raise ValueError(f"Unknown arithmetic error signal: {signals!r}")
    if (signals & ArithmeticErrorSignal.INTERRUPTION) == 0:
        return 0
    cause = 1 << CAUSE_INTERRUPTION_BIT
    if signals & ArithmeticErrorSignal.POSITIVE_OVERFLOW:
        cause |= 1 << CAUSE_POSITIVE_OVERFLOW_BIT
    if signals & ArithmeticErrorSignal.INVALID_DIVISOR:
        cause |= 1 << CAUSE_INVALID_DIVISOR_BIT
    if signals & ArithmeticErrorSignal.INPUT_CONTROL:
        cause |= sample.input_source & INPUT_SOURCE_MASK
    return cause


def arithmetic_stop_decision(cause: int, control_status: int,
                             arithmetic_stop_blocked: bool = False) -> dict:
    """SupervisorControl.AcceptInternalInterrupt classification.

    Arithmetic causes (bits 21/22) are gated by either stop flag
    (``StopOnInternalInterrupt`` or ``StopOnControlInterrupt``); other control
    causes require ``StopOnControlInterrupt``; the remaining causes require
    ``StopOnInternalInterrupt``. Arithmetic stop is additionally gated by the
    guest's ``ArithmeticStopBlocked`` bit.
    """
    _validate_int("cause", cause, 0, MASK48)
    _validate_int("control_status", control_status, 0, 0xFFFFFFFF)
    if control_status & ~KNOWN_CONTROL_MASK:
        raise ValueError("control_status contains unknown control flags")
    _validate_bool("arithmetic_stop_blocked", arithmetic_stop_blocked)
    arithmetic = (cause & ARITHMETIC_CAUSE_MASK) != 0
    control = (cause & CONTROL_CAUSE_MASK) != 0
    if arithmetic:
        stop_flags = STOP_ON_INTERNAL_INTERRUPT | STOP_ON_CONTROL_INTERRUPT
    elif control:
        stop_flags = STOP_ON_CONTROL_INTERRUPT
    else:
        stop_flags = STOP_ON_INTERNAL_INTERRUPT
    stop = ((not arithmetic or not arithmetic_stop_blocked)
            and (control_status & stop_flags) != 0)
    return {
        "arithmetic": arithmetic,
        "control": control,
        "stop_flags": stop_flags,
        "stop": bool(stop),
    }


class ArithmeticErrorControl:
    """Latched АУ error indications, completion policy and cause delivery.

    The class never invents timestamps. A caller drives the explicit logical
    boundaries ``begin_operation``, ``indicate_invalid_divisor``,
    ``complete_operation``, ``apply_release_signal``, ``release`` and
    ``apply_general_clear_signal``.
    """

    def __init__(self, policy: Optional[ArithmeticErrorPolicy] = None, *,
                 supervisor=None):
        if policy is None:
            policy = ArithmeticErrorPolicy()
        if not isinstance(policy, ArithmeticErrorPolicy):
            raise TypeError("policy must be ArithmeticErrorPolicy")
        if supervisor is not None:
            latch = getattr(supervisor, "latch_internal_cause", None)
            if not callable(latch):
                raise TypeError(
                    "supervisor must provide latch_internal_cause(cause)")
        self._policy = policy
        self._supervisor = supervisor
        self._signals = ArithmeticErrorSignal.NONE
        self._signal_versions = [0, 0, 0, 0]
        self._operation_active = False
        self._input_control_permission = False
        self._completion_held = False
        self._input_mismatch = False
        self._input_source = 0
        self._latched_input_source = 0
        self._input_checked = False
        self._pending_releases: list[tuple[int, int, int, int]] = []
        self._pending_cause = 0
        self._received_samples = 0
        self._last_sample: Optional[ArithmeticInterruptionSample] = None

    # ------------------------------------------------------------------ state
    @property
    def policy(self) -> ArithmeticErrorPolicy:
        return self._policy

    @property
    def signals(self) -> ArithmeticErrorSignal:
        return self._signals

    @property
    def operation_active(self) -> bool:
        return self._operation_active

    @property
    def input_control_permission(self) -> bool:
        return self._input_control_permission

    @property
    def completion_held(self) -> bool:
        return self._completion_held

    @property
    def blocks_next_operation(self) -> bool:
        return (self._completion_held
                or bool(self._signals & ArithmeticErrorSignal.INTERRUPTION))

    # Short alias used by the C# tests and by supervisors.
    @property
    def BlocksNextOperation(self) -> bool:  # noqa: N802 - source mirror
        return self.blocks_next_operation

    @property
    def input_checked(self) -> bool:
        return self._input_checked

    @property
    def input_source(self) -> int:
        return self._input_source

    @property
    def latched_input_source(self) -> int:
        return self._latched_input_source

    @property
    def pending_release_count(self) -> int:
        return len(self._pending_releases)

    @property
    def pending_cause(self) -> int:
        return self._pending_cause

    @property
    def received_samples(self) -> int:
        return self._received_samples

    @property
    def last_sample(self) -> Optional[ArithmeticInterruptionSample]:
        return self._last_sample

    # --------------------------------------------------------------- internal
    def _raise(self, signals: ArithmeticErrorSignal) -> None:
        for index in range(4):
            if signals & ArithmeticErrorSignal(1 << index):
                self._signal_versions[index] += 1
        self._signals |= signals

    def _indicate_input_control_if_permitted(self) -> None:
        if not self._input_control_permission or not self._input_mismatch:
            return
        if not (self._signals & ArithmeticErrorSignal.INPUT_CONTROL):
            self._latched_input_source = self._input_source
        self._raise(ArithmeticErrorSignal.INPUT_CONTROL
                    | ArithmeticErrorSignal.INTERRUPTION)

    def _receive(self, sample: ArithmeticInterruptionSample) -> None:
        cause = encode_interruption(sample)
        if cause == 0:
            return
        if self._supervisor is not None:
            self._supervisor.latch_internal_cause(cause)
        self._pending_cause |= cause
        self._last_sample = sample
        self._received_samples += 1

    # ------------------------------------------------------------- operations
    def begin_operation(self) -> None:
        """SPOP boundary; grants input-control permission for this operation.

        Assumption: the C# +2-cycle permission event is collapsed to this
        boundary. A mismatch sampled before SPOP is indicated here, exactly as
        the scheduled C# permission callback re-checks the stored mismatch.
        """
        if self._operation_active or self.blocks_next_operation:
            raise ArithmeticErrorControlError(
                "SPOP is blocked by arithmetic error control")
        self._operation_active = True
        self._input_control_permission = True
        self._indicate_input_control_if_permitted()

    def check_input(self, raw_word: int, source: int,
                    enabled: bool = True) -> None:
        """Stable input sample; parity is ``MemoryWord50`` odd control parity."""
        _validate_int("raw_word", raw_word, 0, MASK50)
        _validate_int("source", source, 0, INPUT_SOURCE_MASK)
        _validate_bool("enabled", enabled)
        self._input_mismatch = enabled and not has_valid_operand_control(raw_word)
        self._input_source = source
        self._input_checked = True
        self._indicate_input_control_if_permitted()

    def indicate_invalid_divisor(self) -> None:
        """The caller has reached the UDO indication of an active operation."""
        if not self._operation_active:
            raise ArithmeticErrorControlError(
                "UDO indication requires an active operation")
        signals = (ArithmeticErrorSignal.INVALID_DIVISOR
                   | ArithmeticErrorSignal.POSITIVE_OVERFLOW)
        if self._policy.mode is not ArithmeticErrorMode.INPUT_CONTROL_ONLY:
            signals |= ArithmeticErrorSignal.INTERRUPTION
        self._raise(signals)

    def complete_operation(
            self, positive_overflow: bool) -> Optional[ArithmeticInterruptionSample]:
        """IZOP boundary; returns the stable interruption sample, if any."""
        _validate_bool("positive_overflow", positive_overflow)
        if not self._operation_active:
            raise ArithmeticErrorControlError(
                "IZOP requires an active operation")
        input_error = bool(
            self._signals & ArithmeticErrorSignal.INPUT_CONTROL)
        new_overflow = positive_overflow and not input_error
        interrupted = (
            self.blocks_next_operation
            or (new_overflow
                and self._policy.mode is not ArithmeticErrorMode.INPUT_CONTROL_ONLY))
        overflow_signal = (new_overflow
                           or bool(self._signals
                                   & ArithmeticErrorSignal.POSITIVE_OVERFLOW))
        mode = self._policy.mode
        hold = interrupted and (
            mode is ArithmeticErrorMode.STOP
            or (mode is ArithmeticErrorMode.CONTINUE_ARITHMETIC_ERRORS
                and not overflow_signal
                and self._policy.stop_on_input_control)
            or (mode is ArithmeticErrorMode.INPUT_CONTROL_ONLY
                and input_error
                and self._policy.stop_on_input_control)
        )

        if new_overflow:
            signals = ArithmeticErrorSignal.POSITIVE_OVERFLOW
            if mode is not ArithmeticErrorMode.INPUT_CONTROL_ONLY:
                signals |= ArithmeticErrorSignal.INTERRUPTION
            self._raise(signals)

        # C# schedules this event one supplied cycle after IZOP and protects it
        # with per-signal versions. Here it is an explicit queued boundary.
        if not hold and self._signals != ArithmeticErrorSignal.NONE:
            self._pending_releases.append(tuple(self._signal_versions))

        sample = None
        if self._signals & ArithmeticErrorSignal.INTERRUPTION:
            outgoing = self._signals
            if mode is ArithmeticErrorMode.INPUT_CONTROL_ONLY:
                outgoing &= ~(ArithmeticErrorSignal.POSITIVE_OVERFLOW
                              | ArithmeticErrorSignal.INVALID_DIVISOR)
            source = (self._latched_input_source
                      if self._signals & ArithmeticErrorSignal.INPUT_CONTROL
                      else self._input_source)
            sample = ArithmeticInterruptionSample(outgoing, source)
            self._receive(sample)

        self._input_control_permission = False
        self._operation_active = False
        self._completion_held = hold
        if not hold:
            # UDO ends at IZOP; other indications stay until their release.
            self._signals &= ~ArithmeticErrorSignal.INVALID_DIVISOR
        return sample

    def apply_release_signal(self) -> None:
        """Apply one queued C# release event (``+1 cycle`` in the reference).

        A previous completion cannot erase a newer indication: only signals
        whose version still equals the captured version are cleared.
        """
        if not self._pending_releases:
            raise ArithmeticErrorControlError("No release event is pending")
        versions = self._pending_releases.pop(0)
        for index, version in enumerate(versions):
            if self._signal_versions[index] == version:
                self._signals &= ~ArithmeticErrorSignal(1 << index)

    def release(self) -> None:
        """PSb/UOZ: release a held interruption/overflow after IZOP."""
        self.release_single_operation()

    def release_single_operation(self) -> None:
        if self._operation_active or not self._completion_held:
            raise ArithmeticErrorControlError(
                "PSb requires a held completed operation")
        self._signals = ArithmeticErrorSignal.NONE
        self._completion_held = False
        # A pending delivery and the last sample belong to the external register.

    def discard_logical_request(self) -> None:
        """Abandon a host-owned request; latched indications survive."""
        self._operation_active = False
        self._input_control_permission = False
        self._input_mismatch = False
        self._input_source = 0
        if not (self._signals & ArithmeticErrorSignal.INPUT_CONTROL):
            self._latched_input_source = 0
        # Signals, completion hold, releases and the received cause survive.

    def apply_general_clear_signal(self) -> None:
        """Actual general-clear pulse; no eight-cycle sequence is inferred."""
        self._pending_releases.clear()
        self._signals = ArithmeticErrorSignal.NONE
        self._operation_active = False
        self._input_control_permission = False
        self._completion_held = False
        self._input_mismatch = False
        self._input_source = 0
        self._latched_input_source = 0
        self._input_checked = False
        # The receiving register is external: pending cause and last sample
        # survive, as in the reference comment.

    # ------------------------------------------------------------- delivery
    def take_interruption(self) -> int:
        """Acknowledge the delivery boundary and return the pending cause."""
        cause = self._pending_cause
        self._pending_cause = 0
        return cause

    def stop_decision(self, control_status: int,
                      arithmetic_stop_blocked: bool = False,
                      cause: Optional[int] = None) -> dict:
        """Stop classification for the pending/last arithmetic cause."""
        if cause is None:
            cause = self._pending_cause
        return arithmetic_stop_decision(
            cause, control_status, arithmetic_stop_blocked)

    # ---------------------------------------------------------------- report
    def report(self) -> dict:
        """Confirmed source facts, explicit assumptions, and open unknowns."""
        return {
            "block": "arithmetic error control (АУ)",
            "source": [
                "ArithmeticErrorControl.cs",
                "ArithmeticInterruptionPort.cs",
                "ArithmeticUnitStages.cs",
                "ControlUnitStatus.cs",
                "SupervisorControl.cs",
            ],
            "confirmed": {
                "signals": {
                    "Interruption": int(ArithmeticErrorSignal.INTERRUPTION),
                    "PositiveOverflow": int(ArithmeticErrorSignal.POSITIVE_OVERFLOW),
                    "InvalidDivisor": int(ArithmeticErrorSignal.INVALID_DIVISOR),
                    "InputControl": int(ArithmeticErrorSignal.INPUT_CONTROL),
                },
                "cause_bits": {
                    "interruption": CAUSE_INTERRUPTION_BIT,
                    "positive_overflow": CAUSE_POSITIVE_OVERFLOW_BIT,
                    "invalid_divisor": CAUSE_INVALID_DIVISOR_BIT,
                    "input_source_bits": "0..3",
                    "input_source_mask": INPUT_SOURCE_MASK,
                    "arithmetic_cause_mask": ARITHMETIC_CAUSE_MASK,
                    "control_cause_mask": CONTROL_CAUSE_MASK,
                    "no_interruption_cause": 0,
                },
                "policies": [mode.value for mode in ArithmeticErrorMode],
                "stop_flags": {
                    "StopOnInternalInterrupt": STOP_ON_INTERNAL_INTERRUPT,
                    "StopOnControlInterrupt": STOP_ON_CONTROL_INTERRUPT,
                },
                "stop_rule": {
                    "arithmetic": "either StopOnInternalInterrupt or "
                                  "StopOnControlInterrupt, gated by "
                                  "ArithmeticStopBlocked",
                    "control": "StopOnControlInterrupt",
                    "other": "StopOnInternalInterrupt",
                },
                "input_control": "odd parity of the supplied 50-bit word",
                "general_clear_preserves_external_cause": True,
                "single_operation_release_preserves_last_sample": True,
            },
            "assumptions": [
                "untimed logical block: C# cycle counts are not reproduced",
                "input-control permission is granted for the whole active operation",
                "one queued release event represents the C# one-cycle release",
                "check_input receives a stable word, not a folding-bus waveform",
            ],
            "unknown": [
                "electrical setup/hold and gate delays",
                "simultaneous-source bus priority in an overlapped UU model",
                "physical location of the register receiving the cause",
                "exact eight-cycle general-clear microsequence",
            ],
            "scope": "logical signals/policy/cause only; no netlist or BOM claim",
        }


__all__ = [
    "ARITHMETIC_CAUSE_MASK",
    "CAUSE_INTERRUPTION_BIT",
    "CAUSE_INVALID_DIVISOR_BIT",
    "CAUSE_POSITIVE_OVERFLOW_BIT",
    "CONTROL_CAUSE_MASK",
    "ContinueAndReport",
    "ContinueArithmeticErrors",
    "InputControl",
    "InputControlOnly",
    "Interruption",
    "InvalidDivisor",
    "KNOWN_CONTROL_MASK",
    "KNOWN_SIGNAL_MASK",
    "MASK50",
    "PositiveOverflow",
    "STOP_ON_CONTROL_INTERRUPT",
    "STOP_ON_INTERNAL_INTERRUPT",
    "Stop",
    "ArithmeticErrorControl",
    "ArithmeticErrorControlError",
    "ArithmeticErrorMode",
    "ArithmeticErrorPolicy",
    "ArithmeticErrorSignal",
    "ArithmeticInterruptionSample",
    "arithmetic_stop_decision",
    "encode_interruption",
    "has_valid_operand_control",
]
