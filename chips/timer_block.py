"""Timer / slow clock: logical periodic interrupt scheduling.

Source contract:

* ``../besm6.net/src/Besm6.Runtime/Devices/SupervisorIoController.Timer.cs``
  — ``StartTimer(periodTicks, includeSlowClock)`` rejects a zero period,
  cancels an existing timer, schedules a functional-tick callback and re-arms
  with the same period after every expiry. ``StopTimer`` cancels the token and
  clears period, slow-clock selection and the pulse counter.
* ``../besm6.net/src/Besm6.Runtime/Devices/SupervisorIoController.cs:23-24``
  — ``TimerInterrupt = 1UL << 39`` and ``SlowClockInterrupt = 1UL << 9``.
* ``SupervisorIoController.Timer.cs:47`` — the slow clock is raised when
  ``(++_timerPulses & 3) == 0``, i.e. on every fourth pulse while enabled.
* ``SupervisorIoController.Calendar.cs:76-102`` — a tick period is a functional
  scheduling delay; hardware timing is a separate configured timeline.

Boundary: this block owns only the timer's logical schedule, its pulse counter,
the two interrupt bits and an observation latch. It does not select hardware
timing, run a host scheduler, touch the supervisor register, change
``UvuBlock``/``machine_core`` state, or run a guest interrupt handler. Callers
forward the raised bits (for example to ``UvuBlock.raise_external``) at their
own boundary.

All periods and advances are integer *logical ticks*. No nanosecond, hertz,
crystal or wall-clock value is invented here. Time only moves when the caller
invokes :meth:`TimerBlock.advance`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

# SupervisorIoController.cs:23-24.
TIMER_INTERRUPT = 1 << 39
SLOW_CLOCK_INTERRUPT = 1 << 9

# SupervisorIoController.Timer.cs:47, `(++_timerPulses & 3) == 0`.
SLOW_CLOCK_DIVISOR = 4

# C# `uint _timerPulses`; the model keeps the same width but reports overflow.
PULSE_COUNTER_BITS = 32

# Model guard: one advance() must not silently emit an unbounded pulse train.
DEFAULT_MAX_PULSES_PER_ADVANCE = 1_000_000

TIMING_STATUS = "unknown"  # no hardware period/frequency is asserted
TIMING_UNIT = "logical ticks"

UNMODELLED = (
    "nanosecond/hardware timer period and crystal frequency",
    "hardware timeline selection (Calendar.cs UseHardwareTiming)",
    "interrupt mask, acknowledge and guest dispatch (UvuBlock/supervisor)",
    "instruction-level interrupt entry and the guest OS handler",
    "host scheduling delays and wall-clock time",
    "pinout and electrical BOM",
)


class TimerBlockError(RuntimeError):
    """Invalid timer use is reported, never silently ignored."""


class TimerCounterOverflow(TimerBlockError):
    """The pulse counter would pass its declared width.

    C# uses a wrapping ``uint``. This model raises instead so a long logical
    run cannot silently wrap the counter and the slow-clock phase with it.
    """


class TimerAdvanceOverflow(TimerBlockError):
    """One ``advance`` call would emit more pulses than its explicit guard."""


def _require_ticks(name, value):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer number of logical ticks")
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


def _require_bool(name, value):
    if type(value) is not bool:
        raise TypeError(f"{name} must be bool")
    return value


@dataclass(frozen=True)
class TimerPulse:
    """One timer expiry; ``interrupt_bits`` are for the caller to forward."""

    index: int
    tick: int
    period_ticks: int
    interrupt_bits: int
    slow_clock: bool


class TimerBlock:
    """Periodic timer state machine over caller-supplied logical ticks.

    State mirrors the C# partial class: ``start`` cancels and replaces an
    existing timer, ``stop`` clears period/slow-clock/pulse counter, and each
    expiry raises ``TimerInterrupt`` plus ``SlowClockInterrupt`` every fourth
    pulse when the slow clock is enabled.
    """

    def __init__(self, *, on_pulse=None, on_interrupt=None,
                 counter_bits=PULSE_COUNTER_BITS,
                 max_pulses_per_advance=DEFAULT_MAX_PULSES_PER_ADVANCE):
        if on_pulse is not None and not callable(on_pulse):
            raise TypeError("on_pulse must be callable or None")
        if on_interrupt is not None and not callable(on_interrupt):
            raise TypeError("on_interrupt must be callable or None")
        if type(counter_bits) is not int:
            raise TypeError("counter_bits must be an integer")
        if not 1 <= counter_bits <= 64:
            raise ValueError("counter_bits must be in 1..64")
        if type(max_pulses_per_advance) is not int:
            raise TypeError("max_pulses_per_advance must be an integer")
        if max_pulses_per_advance < 1:
            raise ValueError("max_pulses_per_advance must be positive")
        self._on_pulse = on_pulse
        self._on_interrupt = on_interrupt
        self.counter_bits = counter_bits
        self.pulse_counter_max = (1 << counter_bits) - 1
        self.max_pulses_per_advance = max_pulses_per_advance
        self._in_callback = False
        self.reset()

    # ---- state -----------------------------------------------------------
    @property
    def running(self):
        return self._running

    @property
    def next_pulse_tick(self):
        return self._next_tick

    @property
    def pending_interrupts(self):
        return self.pending

    def reset(self):
        """Clear all timer, counter and observation state; keep callbacks."""
        if self._in_callback:
            raise TimerBlockError("reset is not allowed inside a pulse callback")
        self.now = 0
        self.period_ticks = 0        # C# `_timerPeriod` uses 0 when stopped.
        self.include_slow_clock = False
        self._next_tick = None
        self._running = False
        self.pulses = 0              # per-run counter, reset by start/stop.
        self.total_pulses = 0        # lifetime observation counter.
        self.pending = 0
        self.last_pulse = None
        self.pulse_log = []
        self.starts = 0
        self.stops = 0
        self.restarts = 0

    def _cancel(self):
        """C# ``StopTimer`` body: drop the token and per-run state."""
        self._running = False
        self.period_ticks = 0
        self.include_slow_clock = False
        self._next_tick = None
        self.pulses = 0

    def start(self, period_ticks, include_slow_clock=False):
        """Start or replace the timer; the first pulse is one period away."""
        if self._in_callback:
            raise TimerBlockError("start is not allowed inside a pulse callback")
        period = _require_ticks("period_ticks", period_ticks)
        include = _require_bool("include_slow_clock", include_slow_clock)
        if self._running:
            self.restarts += 1
        self._cancel()               # C# StartTimerCore calls StopTimer first.
        self.period_ticks = period
        self.include_slow_clock = include
        self._next_tick = self.now + period
        self._running = True
        self.starts += 1

    def stop(self):
        """Cancel the timer; raised interrupt bits are not the timer's to clear."""
        if self._in_callback:
            raise TimerBlockError("stop is not allowed inside a pulse callback")
        was_running = self._running
        self._cancel()
        if was_running:
            self.stops += 1

    def take_interrupts(self):
        """Return and clear the accumulated interrupt bits."""
        bits = self.pending
        self.pending = 0
        return bits

    # ---- deterministic logical time --------------------------------------
    def tick(self):
        """Advance exactly one logical tick."""
        return self.advance(1)

    def advance(self, ticks):
        """Advance logical time and return the pulses emitted on the way.

        The call is atomic on validation failure: neither ``now`` nor the
        counters move if a period/counter guard rejects the run.
        """
        if self._in_callback:
            raise TimerBlockError("advance is not allowed inside a pulse callback")
        if type(ticks) is not int:
            raise TypeError("ticks must be an integer number of logical ticks")
        if ticks < 0:
            raise ValueError("ticks must be non-negative")
        target = self.now + ticks
        if not self._running:
            self.now = target
            return []
        if self._next_tick > target:
            self.now = target
            return []

        period = self.period_ticks
        due = (target - self._next_tick) // period + 1
        if due > self.max_pulses_per_advance:
            raise TimerAdvanceOverflow(
                f"advance would emit {due} pulses, guard is "
                f"{self.max_pulses_per_advance}")
        if self.pulses + due > self.pulse_counter_max:
            raise TimerCounterOverflow(
                f"pulse counter would exceed {self.counter_bits} bits: "
                f"{self.pulses} + {due} > {self.pulse_counter_max}")

        emitted = []
        tick_at = self._next_tick
        for _ in range(due):
            self.now = tick_at
            emitted.append(self._emit(tick_at))
            tick_at += period
        self.now = target
        return emitted

    def _emit(self, tick_at):
        self.pulses += 1
        slow = (self.include_slow_clock and
                (self.pulses % SLOW_CLOCK_DIVISOR) == 0)
        bits = TIMER_INTERRUPT
        if slow:
            bits |= SLOW_CLOCK_INTERRUPT
        pulse = TimerPulse(
            index=self.pulses,
            tick=tick_at,
            period_ticks=self.period_ticks,
            interrupt_bits=bits,
            slow_clock=slow,
        )
        self.pending |= bits
        self.total_pulses += 1
        self.last_pulse = pulse
        self.pulse_log.append(pulse)
        # Commit the next deadline before callbacks: a raising callback must
        # not cause the same pulse to be emitted twice on a later advance.
        self._next_tick = tick_at + self.period_ticks
        if self._on_pulse is not None or self._on_interrupt is not None:
            self._in_callback = True
            try:
                if self._on_pulse is not None:
                    self._on_pulse(pulse)
                if self._on_interrupt is not None:
                    self._on_interrupt(bits)
            finally:
                self._in_callback = False
        return pulse

    # ---- reporting -------------------------------------------------------
    def _assumptions(self):
        return [
            "period_ticks and advance() are integer logical ticks, not "
            "nanoseconds, hertz or wall-clock time.",
            "Each expiry re-arms at tick + period with no drift; there is no "
            "host delay or background thread.",
            "The pulse counter increments on every pulse and is reset by "
            "start/stop like C# _timerPulses. C# increments it only while the "
            "slow clock is enabled; that changes no observable interrupt bit.",
            f"The pulse counter has {self.counter_bits} bits like C# uint; "
            "exceeding it raises TimerCounterOverflow instead of wrapping.",
            "Callbacks are observational: start/stop/advance/reset inside a "
            "pulse callback raise TimerBlockError.",
            "Raised bits accumulate in pending_interrupts until "
            "take_interrupts(); no supervisor or UvuBlock state is changed.",
            "max_pulses_per_advance is a model guard against accidental "
            "unbounded pulse trains, not a hardware limit.",
        ]

    def report(self):
        return {
            "scope": ("logical timer period, pulse counter and interrupt "
                      "bits; no device data, host delay or supervisor dispatch"),
            "timing_status": TIMING_STATUS,
            "timing_unit": TIMING_UNIT,
            "period_ticks": self.period_ticks,
            "running": self._running,
            "include_slow_clock": self.include_slow_clock,
            "slow_clock_divisor": SLOW_CLOCK_DIVISOR,
            "now_tick": self.now,
            "next_pulse_tick": self._next_tick,
            "pulses": self.pulses,
            "total_pulses": self.total_pulses,
            "starts": self.starts,
            "stops": self.stops,
            "restarts": self.restarts,
            "pending_interrupts": self.pending,
            "timer_interrupt_bit": TIMER_INTERRUPT,
            "slow_clock_interrupt_bit": SLOW_CLOCK_INTERRUPT,
            "counter": {
                "bits": self.counter_bits,
                "max": self.pulse_counter_max,
                "overflow": ("TimerCounterOverflow raised; C# uint would "
                             "wrap silently"),
            },
            "max_pulses_per_advance": self.max_pulses_per_advance,
            "last_pulse": (None if self.last_pulse is None
                           else asdict(self.last_pulse)),
            "control": {
                "period": ("source-backed: SupervisorIoController.Timer.cs:"
                           "13-32 functional ticks"),
                "timer_interrupt": ("source-backed: SupervisorIoController.cs:"
                                    "23 (1<<39)"),
                "slow_clock": ("source-backed: Timer.cs:47 "
                               "(every 4th) and SupervisorIoController.cs:24 "
                               "(1<<9)"),
                "stop": ("source-backed: Timer.cs:34-41 (cancel and clear "
                         "period, selection, pulse counter)"),
                "advance": ("assumption: caller-driven logical tick pump; "
                            "no host scheduler"),
            },
            "assumptions": self._assumptions(),
            "unmodelled": list(UNMODELLED),
        }
