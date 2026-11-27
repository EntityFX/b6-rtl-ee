"""Logical clock phases, clock enable and reset sequencing for the CLK block.

This is a *logical* sequence, not a hardware clock generator. It owns no
quartz, no divider ratio, no nanoseconds, no edge rate and no electrical clock
tree. ``tick()`` advances one abstract phase step; a full pass through the
phase tuple is one logical clock cycle.

Source-backed boundaries (``C:\\projects\\besm6.net``):

* ``HardwareTimeline`` is deterministic: equal-time callbacks keep registration
  order, time cannot move backwards and scheduling in the past raises. This
  module keeps the same spirit: a phase order is fixed and validated, and a
  reset hold that cannot be satisfied immediately stays pending.
* ``SupervisorControl.ResetCpu`` and ``MachineCore.ResetCpu`` define a logical
  CPU reset that leaves memory, time, queued events and devices alone. Here the
  reset signal is likewise a control input; it does not rewind the clock
  counters or clear a machine.

Project assumptions, not source facts:

* four phases named ``P1``..``P4``;
* one tick is one phase step and one cycle is one full phase sequence;
* ``reset(cycles)`` holds the reset signal for at least that many logical
  cycles, aligned to the first phase;
* deassertion happens only at ``release_phase`` and only after both the hold
  count reached zero and ``release_reset()`` was requested.

The C# reference has no phase generator, so its phase naming, hold arithmetic
and release phase are assumptions. ``timing_status`` is ``"unknown"``; no
frequency, period, skew or electrical property is claimed.
"""
from __future__ import annotations

from dataclasses import dataclass

TIMING_STATUS = "unknown"

DEFAULT_PHASES = ("P1", "P2", "P3", "P4")

RESET_ASSERTED = "asserted"
RESET_RELEASING = "releasing"
RESET_RELEASED = "released"
RESET_STATES = (RESET_ASSERTED, RESET_RELEASING, RESET_RELEASED)

UNMODELLED = (
    "quartz oscillator, divider ratio, real frequency and period",
    "electrical clock tree, fanout, skew, rise/fall time and termination",
    "nanoseconds, gate delays, setup/hold/recovery/removal and metastability",
    "phase overlap/non-overlap, dead time and minimum pulse width",
    "power-on reset, anti-bounce filtering and asynchronous reset recovery",
    "gate-level clock gating and glitch-free clock multiplexing",
    "pin numbers, package sections, board wiring and electrical BOM",
)

ASSUMPTIONS = (
    "A phase order is a project choice (default P1..P4), not a C# fact.",
    "One tick is one phase step; one cycle is one full phase sequence.",
    "reset(cycles) is a minimum hold in whole logical cycles and realigns "
    "the phase sequence to the first phase.",
    "Deassertion is synchronized to release_phase and requires both an "
    "expired hold counter and an explicit release_reset() request.",
    "Clock enable and stop gate logical ticks; they produce no edge and do "
    "not advance the phase, counters or reset hold.",
    "No frequency, period, skew or other physical value is modelled.",
)


@dataclass(frozen=True)
class ClockPhases:
    """Ordered, unique phase names with explicit validation.

    The tuple is only an order. Two adjacent names carry no delay relationship
    and no overlap or dead time. Unknown names raise ``ValueError``; non-string
    names raise ``TypeError``.
    """

    names: tuple[str, ...] = DEFAULT_PHASES

    def __post_init__(self):
        names = self.names
        if isinstance(names, str) or not isinstance(names, (tuple, list)):
            raise TypeError("phases must be a tuple or list of phase names")
        names = tuple(names)
        if not names:
            raise ValueError("At least one clock phase is required")
        if any(type(name) is not str for name in names):
            raise TypeError("Phase names must be strings")
        if any(not name.strip() for name in names):
            raise ValueError("Phase names must be non-empty")
        if len(set(names)) != len(names):
            raise ValueError("Phase names must be unique")
        object.__setattr__(self, "names", names)

    def __len__(self):
        return len(self.names)

    def __iter__(self):
        return iter(self.names)

    def __contains__(self, name):
        return type(name) is str and name in self.names

    def index(self, name):
        """Return the position of ``name``; an unknown phase is an error."""
        if type(name) is not str:
            raise TypeError("Phase name must be a string")
        try:
            return self.names.index(name)
        except ValueError:
            raise ValueError(f"Unknown clock phase: {name!r}") from None

    def name(self, index):
        """Return the phase at ``index``; bool and out-of-range are rejected."""
        if type(index) is not int:
            raise TypeError("Phase index must be an integer")
        if not 0 <= index < len(self.names):
            raise ValueError(f"Phase index out of range: {index}")
        return self.names[index]

    def next(self, name):
        """Return the following phase, wrapping after the last one."""
        return self.names[(self.index(name) + 1) % len(self.names)]

    def as_list(self):
        return list(self.names)


class ClockReset:
    """Deterministic logical phases with enable, stop and a held reset.

    ``tick()`` returns True when a phase step happened and False when the
    clock is gated by ``clock_enable`` or ``stop()``. ``tick_count`` counts
    phase steps and ``clock_cycles`` counts completed phase sequences; neither
    is rewound by the logical reset signal.

    Reset lifecycle::

        reset(cycles)        -> asserted, hold counter = cycles, phase = P1
        release_reset()      -> request deassertion (may stay pending)
        tick() at release_phase with hold == 0 -> released

    The hold counter decreases only when the phase sequence wraps to the first
    phase. Therefore ``reset(2)`` stays asserted for at least two full logical
    cycles. If the caller never requests release, reset stays asserted after
    the hold expires; an expired counter is not an implicit deassertion.
    """

    def __init__(self, phases=None, clock_enable=True, release_phase=None):
        if phases is None:
            phases = ClockPhases()
        elif isinstance(phases, ClockPhases):
            pass
        elif isinstance(phases, (tuple, list)):
            phases = ClockPhases(tuple(phases))
        else:
            raise TypeError(
                "phases must be ClockPhases or a tuple/list of phase names")
        if type(clock_enable) is not bool:
            raise TypeError("clock_enable must be bool")
        if release_phase is None:
            release_phase = phases.names[0]
        else:
            phases.index(release_phase)

        self._phases = phases
        self._release_phase = release_phase
        self._enabled = clock_enable
        self._stopped = False
        self._phase_index = 0
        self._reset_asserted = False
        self._reset_hold_remaining = 0
        self._release_requested = False

        self.tick_count = 0
        self.clock_cycles = 0
        self.reset_assertions = 0
        self.reset_releases = 0

    @property
    def phases(self):
        return self._phases

    @property
    def phase(self):
        return self._phases.names[self._phase_index]

    @phase.setter
    def phase(self, value):
        """Align to a named phase without counting a tick.

        The setter is an explicit alignment hook, not a clock edge.
        """
        self._phase_index = self._phases.index(value)

    @property
    def phase_index(self):
        return self._phase_index

    @property
    def release_phase(self):
        return self._release_phase

    @property
    def clock_enable(self):
        return self._enabled

    @clock_enable.setter
    def clock_enable(self, value):
        if type(value) is not bool:
            raise TypeError("clock_enable must be bool")
        self._enabled = value

    @property
    def is_running(self):
        """True only when the clock is enabled and not explicitly stopped."""
        return self._enabled and not self._stopped

    def start(self):
        """Allow ticks again after ``stop()``; no phase step is produced."""
        self._stopped = False

    def stop(self):
        """Gate future ticks; state and counters are preserved."""
        self._stopped = True

    @property
    def reset_asserted(self):
        return self._reset_asserted

    @property
    def reset_hold_remaining(self):
        return self._reset_hold_remaining

    @property
    def release_requested(self):
        return self._release_requested

    @property
    def reset_state(self):
        """One of ``asserted``, ``releasing`` or ``released``.

        ``releasing`` means the hold counter is zero and a release was
        requested, but the clock has not yet reached ``release_phase``.
        """
        if not self._reset_asserted:
            return RESET_RELEASED
        if self._release_requested and self._reset_hold_remaining == 0:
            return RESET_RELEASING
        return RESET_ASSERTED

    def reset(self, cycles):
        """Assert reset for at least ``cycles`` whole logical clock cycles.

        ``cycles`` must be a positive integer (bool and float are rejected).
        A second assertion restarts the hold and clears any pending release.
        """
        if type(cycles) is not int:
            raise TypeError("reset cycles must be an integer")
        if cycles < 1:
            raise ValueError("reset cycles must be positive")
        self._reset_asserted = True
        self._reset_hold_remaining = cycles
        self._release_requested = False
        self._phase_index = 0
        self.reset_assertions += 1

    def release_reset(self):
        """Request deassertion; return True only if the reset is now released.

        A request made before the hold expires or away from ``release_phase``
        stays pending (returns False) and is serviced by a later ``tick()``.
        """
        if not self._reset_asserted:
            raise RuntimeError("Cannot release reset: reset is not asserted")
        self._release_requested = True
        return self._try_release()

    def _try_release(self):
        if not self._reset_asserted or not self._release_requested:
            return False
        if self._reset_hold_remaining > 0:
            return False
        if self.phase != self._release_phase:
            return False
        self._reset_asserted = False
        self._release_requested = False
        self.reset_releases += 1
        return True

    def tick(self):
        """Advance one phase step; return False when the clock is gated.

        While reset is asserted the phase sequence still runs. Only the hold
        counter and the release condition observe it, so the oscillator is not
        conflated with reset.
        """
        if not self.is_running:
            return False
        self.tick_count += 1
        self._phase_index = (self._phase_index + 1) % len(self._phases)
        if self._phase_index == 0:
            self.clock_cycles += 1
            if self._reset_asserted and self._reset_hold_remaining > 0:
                self._reset_hold_remaining -= 1
        self._try_release()
        return True

    def report(self):
        return {
            "block": "CLK",
            "scope": "logical clock phases, enable, stop and reset sequencing; "
                     "no oscillator or electrical clock tree",
            "timing_status": TIMING_STATUS,
            "phases": self._phases.as_list(),
            "phase": self.phase,
            "phase_index": self._phase_index,
            "release_phase": self._release_phase,
            "clock_enable": self._enabled,
            "stopped": self._stopped,
            "is_running": self.is_running,
            "tick_count": self.tick_count,
            "clock_cycles": self.clock_cycles,
            "reset_state": self.reset_state,
            "reset_asserted": self._reset_asserted,
            "reset_hold_remaining": self._reset_hold_remaining,
            "release_requested": self._release_requested,
            "reset_assertions": self.reset_assertions,
            "reset_releases": self.reset_releases,
            "frequency_hz": None,
            "clock_period": None,
            "clock_skew": None,
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
        }
