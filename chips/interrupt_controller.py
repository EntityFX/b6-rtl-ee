"""Logical interrupt arbiter for main, peripheral and external requests.

Source contract:

* ``../besm6.net/src/Besm6.Runtime/Devices/SupervisorIoController.cs:21-42``
  — external cause bits, wired masks, peripheral fold-in (bit 36) and the
  acknowledge rules of registers 30/31 and ports 030/034.
* ``../besm6.net/src/Besm6.Processor/Supervisor/SupervisorControl.cs:173-203``
  — external entry vector 0x141, internal entry vector 0x140, GRP latching and
  the shared stop policy.
* ``../besm6.net/src/Besm6.Processor/Execution/InstructionExecutor.Supervisor.cs:19-21``
  — pending external requests are observed at the instruction boundary and
  gated by ``ExternalInterruptsBlocked`` (0x400).
* ``register_netlist.py`` / ``supervisor_block.py`` — ``IRQ_MASK`` is a
  canonical 48-bit masked *view*; it does not gate supervisor acceptance.

Boundary: this is a logical arbiter. It does not drive devices, does not run a
guest handler, does not perform supervisor entry or memory access, and makes
no timing/netlist/electrical claim. ``UvuBlock``/``SupervisorBlock``/``BlockMachine``
remain the owners of their own behaviour; the controller shares their canonical
register bank and only calls the public stop/notify paths when attached.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from error_control import KNOWN_CONTROL_MASK, arithmetic_stop_decision  # noqa: E402
from register_map import RegisterBank  # noqa: E402

MASK24 = (1 << 24) - 1
MASK48 = (1 << 48) - 1

MAIN = "main"
PERIPHERAL = "peripheral"
EXTERNAL = "external"
SOURCES = (MAIN, PERIPHERAL, EXTERNAL)

# SupervisorControl.EnterInternal / EnterExternal.
MAIN_VECTOR = 0x140
EXTERNAL_VECTOR = 0x141
# A peripheral request is folded into external bit 36, so it enters at 0x141.
PERIPHERAL_VECTOR = EXTERNAL_VECTOR

# SupervisorIoController.cs:21-42. These are the only named external bits used
# by the arbiter; other in-range bits remain opaque external requests.
CHANNEL3_FREE = 1 << 28
CHANNEL4_FREE = 1 << 27
TIMER_INTERRUPT = 1 << 39
SLOW_CLOCK_INTERRUPT = 1 << 9
PERIPHERAL_INTERRUPT = 1 << 36
DRUM1_FREE = 1 << 45
DRUM2_FREE = 1 << 44
SERIAL_INTERRUPT = 1 << 18

WIRED_INTERRUPTS = (3 << 44) | (15 << 32) | (31 << 24)
WIRED_PERIPHERAL = (3 << 20) | (15 << 14)

# ControlUnitStatus.ExternalInterruptsBlocked (M17 bit 0x400).
EXTERNAL_INTERRUPTS_BLOCKED = 0x400

SOURCE_BITS = {
    "Channel3Free": CHANNEL3_FREE,
    "Channel4Free": CHANNEL4_FREE,
    "TimerInterrupt": TIMER_INTERRUPT,
    "SlowClockInterrupt": SLOW_CLOCK_INTERRUPT,
    "PeripheralInterrupt": PERIPHERAL_INTERRUPT,
    "Drum1Free": DRUM1_FREE,
    "Drum2Free": DRUM2_FREE,
    "SerialInterrupt": SERIAL_INTERRUPT,
}

# C# has no numeric cross-source priority. This default is an explicit model
# assumption: the dedicated GRP trap latch first, then the peripheral aggregate
# bit, then individual external bits.
DEFAULT_PRIORITY = (MAIN, PERIPHERAL, EXTERNAL)

RESET_STATUS = 0x40F


class InterruptControllerError(RuntimeError):
    """Invalid arbitration state or an unsupported operation."""


def _require_int(name, value, high):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value <= high:
        raise ValueError(f"{name} must be in 0..{high:#x}")
    return value


def _require_bool(name, value):
    if type(value) is not bool:
        raise TypeError(f"{name} must be bool")
    return value


@dataclass(frozen=True)
class InterruptRequest:
    """One pending candidate selected by ``peek``/``next_vector``."""

    source: str
    vector: int
    bits: int
    stop: bool = False
    masked_bits: int | None = None
    timing_status: str = "unknown"


@dataclass(frozen=True)
class InterruptDelivery:
    """Result of ``take``; a stopped main request is not acknowledged."""

    source: str
    vector: int
    bits: int
    stop: bool
    acknowledged: bool
    timing_status: str = "unknown"


class InterruptController:
    """Pending/mask/priority arbiter over three interrupt source classes.

    The canonical cells ``GRP``/``IRQ_MASK`` (48 bits) and
    ``PRP``/``PRP_MASK`` (24 bits) are always taken from the shared
    :class:`RegisterBank`; they are never re-created here. External causes have
    no canonical ``RegisterSpec``: when a ``UvuBlock`` is attached its public
    methods own the mutations, otherwise the controller owns those two logical
    cells explicitly (marked in :meth:`report`).

    ``supervisor`` is used only for the public stop-decision callback and the
    current status/arithmetic-blocked context. The arbiter does not call
    ``enter_internal``/``enter_external`` and does not replace supervisor
    entry, return or memory state.

    The default status is the C# ``ResetCpu`` value 0x40F, which includes
    ``ExternalInterruptsBlocked`` (0x400). External and peripheral delivery is
    therefore suppressed after reset until the guest clears that bit; pass
    ``status=0`` for an explicitly unblocked standalone run.
    """

    def __init__(self, bank=None, *, supervisor=None, uvu=None,
                 priority=DEFAULT_PRIORITY, main_mask_gates=False,
                 status=RESET_STATUS, arithmetic_stop_blocked=True):
        if bank is None:
            attached = [
                obj for obj in (supervisor, uvu)
                if obj is not None and getattr(obj, "registers", None) is not None
            ]
            banks = {id(obj.registers) for obj in attached}
            if len(banks) > 1:
                raise ValueError("supervisor and uvu must share one register bank")
            bank = attached[0].registers if attached else RegisterBank(IntCell)
        self.registers = bank
        for name, obj in (("supervisor", supervisor), ("uvu", uvu)):
            if obj is not None and getattr(obj, "registers", None) is not bank:
                raise ValueError(f"{name} must share the controller register bank")

        # Canonical shared cells; one storage owner per bank.
        self._grp = self.registers.register("GRP")
        self._irq_mask = self.registers.register("IRQ_MASK")
        self._prp = self.registers.register("PRP")
        self._prp_mask = self.registers.register("PRP_MASK")

        self.supervisor = supervisor
        self.uvu = uvu
        self._priority = self._validate_priority(priority)
        self.main_mask_gates = _require_bool("main_mask_gates", main_mask_gates)
        self._status = _require_int("status", status, 0x7FFF)
        if self._status & ~KNOWN_CONTROL_MASK:
            raise ValueError("status contains unknown control flags")
        self._arithmetic_stop_blocked = _require_bool(
            "arithmetic_stop_blocked", arithmetic_stop_blocked)

        # Own external logical cells, used only when no UvuBlock is attached.
        self._external = 0
        self._external_mask = 0
        self._last_vector = None
        self._last_source = None
        self._peeks = 0
        self._counts = {
            source: {"raised": 0, "taken": 0, "acked": 0, "stopped": 0}
            for source in SOURCES
        }

    # --------------------------------------------------------------- context
    @property
    def status(self):
        if self.supervisor is not None:
            return self.supervisor.status
        return self._status

    @status.setter
    def status(self, value):
        if self.supervisor is not None:
            raise InterruptControllerError(
                "status is owned by the attached SupervisorBlock")
        _require_int("status", value, 0x7FFF)
        if value & ~KNOWN_CONTROL_MASK:
            raise ValueError("status contains unknown control flags")
        self._status = value

    @property
    def arithmetic_stop_blocked(self):
        if self.supervisor is not None:
            return self.supervisor.arithmetic_stop_blocked
        return self._arithmetic_stop_blocked

    @arithmetic_stop_blocked.setter
    def arithmetic_stop_blocked(self, value):
        if self.supervisor is not None:
            raise InterruptControllerError(
                "arithmetic_stop_blocked is owned by the attached SupervisorBlock")
        self._arithmetic_stop_blocked = _require_bool(
            "arithmetic_stop_blocked", value)

    @property
    def priority(self):
        return self._priority

    @property
    def external_blocked(self):
        """M17 ``ExternalInterruptsBlocked`` (0x400) as seen by the arbiter."""
        return bool(self.status & EXTERNAL_INTERRUPTS_BLOCKED)

    # ---------------------------------------------------------------- state
    @property
    def irq_mask(self):
        return self._irq_mask.value

    @property
    def peripheral_mask(self):
        return self._prp_mask.value

    @property
    def external_mask(self):
        return self._get_external_mask()

    def main_pending(self):
        """Raw GRP causes; ``IRQ_MASK`` is a view, not an acceptance gate."""
        return self._grp.value

    def main_pending_masked(self):
        """The canonical ``GRP & IRQ_MASK`` masked view."""
        return self._grp.value & self._irq_mask.value

    def peripheral_pending(self):
        """``PRP & PRP_MASK`` — the C# ``_peripheral & _peripheralMask``."""
        return self._prp.value & self._prp_mask.value

    def pending_external(self):
        """C# ``PendingExternalInterrupts``: raw external AND external mask."""
        return self._get_external() & self._get_external_mask()

    def pending(self, source=None):
        if source is None:
            return {
                MAIN: self.main_pending(),
                PERIPHERAL: self.peripheral_pending(),
                EXTERNAL: self.pending_external(),
            }
        self._validate_source(source)
        if source == MAIN:
            return self.main_pending()
        if source == PERIPHERAL:
            return self.peripheral_pending()
        return self.pending_external()

    def _main_candidate(self):
        if self.main_mask_gates:
            return self._grp.value & self._irq_mask.value
        return self._grp.value

    def _external_candidate(self):
        """External view used for arbitration.

        The pending register itself is not cleared by
        ``ExternalInterruptsBlocked``; only delivery is suppressed. When a
        peripheral request is pending, its aggregate bit 36 is accounted for by
        the peripheral source and is not returned a second time as an
        individual external request.
        """
        if self.external_blocked:
            return 0
        pending = self.pending_external()
        if self.peripheral_pending():
            pending &= ~PERIPHERAL_INTERRUPT & MASK48
        return pending

    def _peripheral_candidate(self):
        """Peripheral delivery through the C# external register series gate.

        ``NotifyInterrupts`` sets bit 36 from ``PRP & PRP_MASK``, but the CPU
        only observes ``_interrupts & ExternalInterruptMask``. Both gates are
        therefore required here; ``peripheral_pending`` remains the raw
        ``PRP & PRP_MASK`` state for reporting.
        """
        if self.external_blocked:
            return 0
        if not (self.pending_external() & PERIPHERAL_INTERRUPT):
            return 0
        return self.peripheral_pending()

    def _candidate(self, source):
        if source == MAIN:
            return self._main_candidate()
        if source == PERIPHERAL:
            return self._peripheral_candidate()
        return self._external_candidate()

    # ------------------------------------------------------------- selection
    def stop_decision(self, signal=None):
        """Shared УУ classification; never halts or enters supervisor state."""
        if signal is None:
            signal = self._main_candidate()
        _require_int("signal", signal, MASK48)
        if self.supervisor is not None:
            decision = self.supervisor.stop_decision(signal)
            return {
                "arithmetic": bool(decision["arithmetic"]),
                "control": bool(decision["control"]),
                "halt": bool(decision["halt"]),
            }
        decision = arithmetic_stop_decision(
            signal, self.status, self.arithmetic_stop_blocked)
        return {
            "arithmetic": bool(decision["arithmetic"]),
            "control": bool(decision["control"]),
            "halt": bool(decision["stop"]),
        }

    def _select(self):
        for source in self._priority:
            bits = self._candidate(source)
            if not bits:
                continue
            if source == MAIN:
                return InterruptRequest(
                    source=MAIN,
                    vector=MAIN_VECTOR,
                    bits=bits,
                    stop=self.stop_decision(bits)["halt"],
                    masked_bits=self._grp.value & self._irq_mask.value,
                )
            if source == PERIPHERAL:
                return InterruptRequest(PERIPHERAL, PERIPHERAL_VECTOR, bits)
            return InterruptRequest(EXTERNAL, EXTERNAL_VECTOR, bits)
        return None

    def peek(self):
        """Return the highest-priority pending request without changing state."""
        self._peeks += 1
        return self._select()

    def next_vector(self):
        """Vector of the highest-priority pending request, or ``None``."""
        request = self._select()
        return None if request is None else request.vector

    # -------------------------------------------------------------- delivery
    def take(self, acknowledge=True):
        """Select and (by default) acknowledge the delivered source bits.

        C# leaves the actual acknowledgment to guest register 31 / port 030.
        ``acknowledge=False`` therefore mirrors the C# entry path exactly: the
        request is returned but all causes stay latched. A main request whose
        stop policy fires is returned with ``stop=True`` and is never
        acknowledged; the caller owns the halt decision.
        """
        _require_bool("acknowledge", acknowledge)
        request = self._select()
        if request is None:
            return None
        self._counts[request.source]["taken"] += 1
        if request.stop:
            self._counts[request.source]["stopped"] += 1
            return InterruptDelivery(
                source=request.source,
                vector=request.vector,
                bits=request.bits,
                stop=True,
                acknowledged=False,
            )
        if acknowledge:
            self._ack_bits(request.source, request.bits)
            self._counts[request.source]["acked"] += 1
        self._last_vector = request.vector
        self._last_source = request.source
        return InterruptDelivery(
            source=request.source,
            vector=request.vector,
            bits=request.bits,
            stop=False,
            acknowledged=acknowledge,
        )

    # ------------------------------------------------------------------ raise
    def raise_interrupt(self, source, bits):
        """Raise bits on one source.

        ``raise`` is a Python keyword, so the public name is
        ``raise_interrupt``; the specific ``raise_main``/``raise_peripheral``/
        ``raise_external`` helpers are also provided.
        """
        self._validate_source(source)
        high = MASK24 if source == PERIPHERAL else MASK48
        _require_int("bits", bits, high)
        if source == MAIN:
            self._grp.clock(self._grp.value | bits)
        elif source == PERIPHERAL:
            self._prp.clock(self._prp.value | bits)
            self._notify()
        else:
            self._raise_external(bits)
            self._notify()
        self._counts[source]["raised"] += 1
        return bits

    def raise_main(self, bits):
        return self.raise_interrupt(MAIN, bits)

    def raise_peripheral(self, bits):
        return self.raise_interrupt(PERIPHERAL, bits)

    def raise_external(self, bits):
        return self.raise_interrupt(EXTERNAL, bits)

    # ------------------------------------------------------------------ masks
    def set_mask(self, source, mask):
        """Load a source mask; peripheral/external loads also refresh bit 36."""
        self._validate_source(source)
        high = MASK24 if source == PERIPHERAL else MASK48
        _require_int("mask", mask, high)
        if source == MAIN:
            self._irq_mask.clock(mask)
        elif source == PERIPHERAL:
            self._prp_mask.clock(mask)
            self._notify()
        else:
            self._set_external_mask(mask)
            self._notify()
        return mask

    def set_irq_mask(self, mask):
        return self.set_mask(MAIN, mask)

    def set_peripheral_mask(self, mask):
        return self.set_mask(PERIPHERAL, mask)

    def set_external_mask(self, mask):
        return self.set_mask(EXTERNAL, mask)

    # -------------------------------------------------------------------- ack
    def ack(self, source, retain_mask=0):
        """Apply a C#-style acknowledge/retain mask.

        ``retain_mask`` names the bits that survive, exactly as register 31 and
        port 030 do; wired bits survive regardless. Use :meth:`clear` for the
        inverse "clear these bits" spelling.
        """
        self._validate_source(source)
        high = MASK24 if source == PERIPHERAL else MASK48
        _require_int("retain_mask", retain_mask, high)
        if source == MAIN:
            self._grp.clock(self._grp.value & retain_mask)
        elif source == PERIPHERAL:
            self._prp.clock(
                (self._prp.value & (retain_mask | WIRED_PERIPHERAL)) & MASK24)
            self._notify()
        else:
            self._ack_external(retain_mask)
            self._notify()
        self._counts[source]["acked"] += 1
        return retain_mask

    def clear(self, source, bits):
        """Clear the selected cause bits (inverse of the C# retain mask)."""
        self._validate_source(source)
        high = MASK24 if source == PERIPHERAL else MASK48
        _require_int("bits", bits, high)
        return self.ack(source, ~bits & high)

    def _ack_bits(self, source, bits):
        if source == MAIN:
            self._grp.clock(self._grp.value & (~bits & MASK48))
        elif source == PERIPHERAL:
            self._prp.clock(
                (self._prp.value & ((~bits & MASK24) | WIRED_PERIPHERAL))
                & MASK24)
            self._notify()
        else:
            self._ack_external(~bits & MASK48)
            self._notify()

    # -------------------------------------------------------------- external
    def _get_external(self):
        if self.uvu is not None:
            # Read-only observation of the source-owned rank; mutations below
            # go through UvuBlock public methods only.
            return int(getattr(self.uvu, "_external", 0)) & MASK48
        return self._external & MASK48

    def _raise_external(self, bits):
        if self.uvu is not None:
            self.uvu.raise_external(bits)
        else:
            self._external = (self._external | bits) & MASK48

    def _ack_external(self, retain_mask):
        if self.uvu is not None:
            self.uvu.ack_external(retain_mask)
        else:
            self._external = (
                self._external & (retain_mask | WIRED_INTERRUPTS) & MASK48)

    def _get_external_mask(self):
        if self.uvu is not None:
            return int(getattr(self.uvu, "_external_mask", 0)) & MASK48
        return self._external_mask & MASK48

    def _set_external_mask(self, value):
        value &= MASK48
        if self.uvu is not None:
            self.uvu.set_external_mask(value)
        else:
            self._external_mask = value

    def _notify(self):
        if self.uvu is not None:
            self.uvu.notify()
            return
        if self._prp.value & self._prp_mask.value:
            self._external |= PERIPHERAL_INTERRUPT
        else:
            self._external &= ~PERIPHERAL_INTERRUPT & MASK48

    # ---------------------------------------------------------------- resets
    def reset(self):
        """Clear the arbiter's canonical cells and external logical state."""
        self._grp.clock(0)
        self._irq_mask.clock(0)
        self._prp.clock(0)
        self._prp_mask.clock(0)
        if self.uvu is not None:
            self.uvu.reset()
        else:
            self._external = 0
            self._external_mask = 0
        if self.supervisor is None:
            self._status = RESET_STATUS
            self._arithmetic_stop_blocked = True
        self._last_vector = None
        self._last_source = None
        self._peeks = 0
        for source in SOURCES:
            for key in self._counts[source]:
                self._counts[source][key] = 0
        return self

    # --------------------------------------------------------------- report
    def report(self):
        external = self._get_external()
        external_mask = self._get_external_mask()
        return {
            "block": "interrupt controller (logical arbitration)",
            "timing_status": "unknown",
            "priority": list(self._priority),
            "main_mask_gates": self.main_mask_gates,
            "external_blocked": self.external_blocked,
            "pending": {
                "main": self.main_pending(),
                "main_masked_view": self.main_pending_masked(),
                "peripheral": self.peripheral_pending(),
                "peripheral_arbitration_view": self._peripheral_candidate(),
                "external": external & external_mask,
                "external_arbitration_view": self._external_candidate(),
            },
            "masks": {
                "main": self._irq_mask.value,
                "peripheral": self._prp_mask.value,
                "external": external_mask,
            },
            "vectors": {
                "main": MAIN_VECTOR,
                "peripheral": PERIPHERAL_VECTOR,
                "external": EXTERNAL_VECTOR,
            },
            "last_vector": self._last_vector,
            "last_source": self._last_source,
            "counts": {
                source: dict(self._counts[source]) for source in SOURCES
            },
            "peeks": self._peeks,
            "source_bits": dict(SOURCE_BITS),
            "wired": {
                "external": WIRED_INTERRUPTS,
                "peripheral": WIRED_PERIPHERAL,
            },
            "external_state": (
                "UvuBlock public methods + read-only observation"
                if self.uvu is not None else
                "controller logical state (no canonical RegisterSpec)"
            ),
            "supervisor_context": (
                "SupervisorBlock stop_decision/status"
                if self.supervisor is not None else
                "controller logical status (no canonical M17 shadow)"
            ),
            "assumptions": [
                "C# defines no numeric cross-source priority; the default "
                "main > peripheral > external order is a model assumption",
                "IRQ_MASK is a view only and does not gate acceptance by "
                "default (SupervisorControl has no main mask); set "
                "main_mask_gates=True for the explicit gated variant",
                "peripheral PRP is folded into external bit 36 exactly as "
                "SupervisorIoController.NotifyInterrupts does; delivery also "
                "requires external mask bit 36 because C# observes "
                "PendingExternalInterrupts as _interrupts & ExternalInterruptMask",
                "external/peripheral delivery is suppressed while M17 bit "
                "0x400 (ExternalInterruptsBlocked) is set; pending registers "
                "are not cleared by the block",
                "take() acknowledges delivered bits by default; C# leaves the "
                "ack to guest register 31 / port 030 (use acknowledge=False)",
                "external causes have no canonical RegisterSpec; the "
                "standalone controller owns them as explicit logical state",
                "bit order inside one source is a set, not a serial priority "
                "chain; wired bits survive acknowledge as in C#",
                "stop policy is classified, not executed; the caller owns the "
                "halt and the SupervisorBlock entry",
            ],
            "unmodelled": [
                "electrical timing, request skew and the instruction-boundary "
                "sample instant",
                "device I/O, data transfer and guest handler execution",
                "historical priority chain between individual external bits",
                "serial framing/clock event scheduling",
                "netlist, pinout and electrical BOM",
            ],
            "scope": ("logical pending/mask/priority/ack only; no device I/O, "
                      "netlist or timing claim"),
        }

    # -------------------------------------------------------------- internal
    @staticmethod
    def _validate_priority(priority):
        try:
            items = tuple(priority)
        except TypeError as error:
            raise TypeError("priority must be an iterable of source names") from error
        if len(items) != len(SOURCES) or set(items) != set(SOURCES):
            raise ValueError(
                "priority must be a permutation of main, peripheral, external")
        return items

    @staticmethod
    def _validate_source(source):
        if source not in SOURCES:
            raise ValueError(f"unknown interrupt source: {source!r}")
        return source


__all__ = [
    "CHANNEL3_FREE",
    "CHANNEL4_FREE",
    "DEFAULT_PRIORITY",
    "DRUM1_FREE",
    "DRUM2_FREE",
    "EXTERNAL",
    "EXTERNAL_INTERRUPTS_BLOCKED",
    "EXTERNAL_VECTOR",
    "InterruptController",
    "InterruptControllerError",
    "InterruptDelivery",
    "InterruptRequest",
    "MAIN",
    "MAIN_VECTOR",
    "MASK24",
    "MASK48",
    "PERIPHERAL",
    "PERIPHERAL_INTERRUPT",
    "PERIPHERAL_VECTOR",
    "SERIAL_INTERRUPT",
    "SLOW_CLOCK_INTERRUPT",
    "SOURCE_BITS",
    "SOURCES",
    "TIMER_INTERRUPT",
    "WIRED_INTERRUPTS",
    "WIRED_PERIPHERAL",
]
