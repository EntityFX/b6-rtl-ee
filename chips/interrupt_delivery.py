"""Interrupt delivery: internal supervisor entry, not a guest handler.

This block is the explicit boundary between an arbitration/fault *decision* and
``SupervisorBlock.accept_internal_interrupt(signal, return_word, saved_flags)``.
It does not run the guest handler, does not fetch an instruction, does not touch
memory or devices and does not claim any timing or netlist property.

Source contract:

* ``../besm6.net/src/Besm6.Processor/Supervisor/SupervisorControl.cs:173-203``
  -- ``EnterExternal`` uses vector ``0x141`` and saves ``K`` in M27;
  ``AcceptInternalInterrupt`` classifies the stop policy with the shared UU
  rule and either halts or calls ``EnterInternal`` (vector ``0x140``, cause
  latched into GRP, M23/M27 written).
* ``../besm6.net/src/Besm6.Processor/Execution/InstructionExecutor.Supervisor.cs:16-103``
  -- external requests are observed at the instruction boundary and entered
  with ``EnterExternal``; guest failures are described as a signal/return
  word/flags triple and delivered by ``AcceptInternalInterrupt``.
* ``chips/supervisor_block.py`` -- the Python owner of the same public path.
* ``chips/interrupt_controller.py`` -- arbitration, masks and acknowledge;
  vector ``0x141`` is used by both peripheral (bit 36 fold-in) and external.
* ``chips/protection.py`` -- source-shaped ``ProtectionFault`` descriptors.

The only vector expressible through ``accept_internal_interrupt`` is ``0x140``.
A peripheral or external decision at ``0x141`` is **not** relabelled as an
internal interrupt: :class:`UnsupportedDelivery` is raised before any take,
acknowledge or supervisor entry.  This is a deliberate refusal, not a silent
skip.  The C# ``EnterExternal`` path is reported as unmodelled here.

``timing_status`` is always ``"unknown"``: instruction-boundary sampling,
overlap and electrical delays are outside this contract.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from error_control import ARITHMETIC_CAUSE_MASK, CONTROL_CAUSE_MASK  # noqa: E402
from interrupt_controller import (  # noqa: E402
    EXTERNAL_VECTOR, MAIN, PERIPHERAL, InterruptController,
    InterruptDelivery as ControllerDelivery,
)
from protection import (  # noqa: E402
    CAUSE_ILLEGAL_INSTRUCTION, CAUSE_INSTRUCTION_PROTECTION,
    CAUSE_OPERAND_PROTECTION, ProtectionFault,
)
from supervisor_block import (  # noqa: E402
    CpuTransfer, INTERNAL_VECTOR, SupervisorBlock, SupervisorHalt,
)

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1
TIMING_STATUS = "unknown"

SOURCE_INTERNAL = "internal"
SOURCE_WATCH = "watch"

# Single-bit/field encodings from SupervisorControl.cs,
# InstructionExecutor.Supervisor.cs and error_control.py.  Names are a *set* of
# matching encodings: composite signals match several names at once.
CAUSE_ENCODINGS = (
    ("hardware_watch_command", 1 << 11),
    ("illegal_instruction", CAUSE_ILLEGAL_INSTRUCTION),
    ("instruction_protection", CAUSE_INSTRUCTION_PROTECTION),
    ("memory_control_command", 1 << 14),
    ("interruption", 1 << 20),
    ("positive_overflow", 1 << 21),
    ("invalid_divisor", 1 << 22),
    ("hardware_watch_operand_read", 1 << 15),
    ("hardware_watch_operand_write", 1 << 16),
    ("operand_protection", CAUSE_OPERAND_PROTECTION),
)

COMPOSITE_CAUSES = (
    ("arithmetic_overflow", 3 << 20),
    ("division_by_zero", 7 << 20),
    ("operand_protection_page", CAUSE_OPERAND_PROTECTION | (31 << 4)),
)

VECTORS = {
    SOURCE_INTERNAL: INTERNAL_VECTOR,
    MAIN: INTERNAL_VECTOR,
    PERIPHERAL: EXTERNAL_VECTOR,
    "external": EXTERNAL_VECTOR,
    SOURCE_WATCH: INTERNAL_VECTOR,
}

ASSUMPTIONS = (
    "Only vector 0x140 is expressible through the existing "
    "SupervisorBlock.accept_internal_interrupt entry; a 0x141 peripheral or "
    "external decision raises UnsupportedDelivery and is never silently "
    "delivered as 0x140.",
    "Cross-source priority is inherited from InterruptController "
    "(main > peripheral > external by default). C# defines no numeric "
    "cross-source priority; this order is an explicit model assumption.",
    "Simultaneous sources are serialized by one peek/take per delivery; bits "
    "inside one source are a set, not a serial priority chain.",
    "deliver_interrupt calls InterruptController.take exactly once, with the "
    "caller's acknowledge flag; the controller's acknowledge/retain and "
    "wired-bit semantics are not reimplemented or bypassed.",
    "A stop-classified main request is not acknowledged by take(); "
    "SupervisorHalt is recorded and re-raised, never swallowed as success.",
    "Fault delivery does not acknowledge controller requests. "
    "accept_internal_interrupt latches the fault cause into GRP; other "
    "pending causes are left untouched.",
    "Return word and saved flags are caller-supplied in-flight snapshots "
    "(K/H/ApplyC); ProtectionFault supplies its own. No hardware default is "
    "invented for a GRP interrupt.",
    "External/peripheral requests suppressed by M17.ExternalInterruptsBlocked "
    "(0x400) are not selected by the controller and therefore produce no "
    "delivery decision here.",
    "No guest handler runs: the CpuTransfer returned by the supervisor is the "
    "caller's to apply; K, H and ApplyC are not written by this block.",
    "reset() clears observation counters only; canonical GRP/M17/M23/M27 "
    "cells and controller masks stay with their owners.",
)

UNMODELLED = (
    "external entry vector 0x141 (SupervisorControl.EnterExternal) and "
    "peripheral bit-36 entry",
    "guest interrupt/fault handler execution and instruction fetch",
    "device I/O, PRP/PRP_MASK mutation and UvuBlock channel state",
    "instruction-boundary sample instant, request skew and overlap",
    "gate delays, clock cycles and electrical timing",
    "netlist, pinout and BOM",
)


class InterruptDeliveryError(RuntimeError):
    """Base class for a delivery that cannot be admitted."""


class UnsupportedDelivery(InterruptDeliveryError):
    """A decision cannot be expressed by ``accept_internal_interrupt``.

    The refusal carries the vector and source so a caller cannot mistake it
    for a fault or for a delivered internal interrupt.  No supervisor entry is
    attempted and no acknowledgement is performed by this block.
    """

    def __init__(self, vector, source=None, reason=None):
        self.vector = vector
        self.source = source
        self.reason = reason or (
            "vector is not expressible through "
            "SupervisorBlock.accept_internal_interrupt (0x140 only)")
        origin = "" if source is None else f" from {source}"
        super().__init__(f"unsupported delivery vector 0x{vector:03X}{origin}: "
                         f"{self.reason}")


@dataclass(frozen=True)
class DeliveryResult:
    """One admitted internal entry; the caller still owns the CpuTransfer."""

    source: str
    vector: int
    signal: int
    return_word: int
    saved_flags: int
    transfer: CpuTransfer
    acknowledged: bool
    cause_names: tuple[str, ...] = ()
    status: str = "delivered"
    timing_status: str = TIMING_STATUS

    @property
    def halted(self):
        return self.status == "halted"


def cause_names(signal):
    """Return all cause encodings fully contained in ``signal``."""
    if type(signal) is not int or not 0 <= signal <= MASK48:
        raise ValueError("signal must be an integer in 0..0xFFFFFFFFFFFF")
    names = [name for name, mask in CAUSE_ENCODINGS if signal & mask == mask]
    names.extend(name for name, mask in COMPOSITE_CAUSES
                 if signal & mask == mask)
    return tuple(names)


def _require_int(name, value, high):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value <= high:
        raise ValueError(f"{name} must be in 0..{high:#x}")
    return value


class InterruptDelivery:
    """Deliver one internal interrupt/fault decision to the supervisor.

    ``supervisor`` and ``controller`` may be supplied explicitly; when the
    controller is omitted it is created over the supervisor's register bank so
    GRP/IRQ_MASK remain one canonical cell per bank.  ``acknowledge`` is the
    default for :meth:`deliver_interrupt` and mirrors the controller default.
    """

    def __init__(self, supervisor=None, controller=None, *, acknowledge=True):
        if supervisor is None:
            supervisor = SupervisorBlock()
        if not callable(getattr(supervisor, "accept_internal_interrupt", None)):
            raise TypeError(
                "supervisor must provide accept_internal_interrupt(signal, "
                "return_word, saved_flags)")
        if controller is None:
            controller = InterruptController(
                bank=getattr(supervisor, "registers", None),
                supervisor=supervisor)
        if not callable(getattr(controller, "peek", None)) or not callable(
                getattr(controller, "take", None)):
            raise TypeError("controller must provide peek() and take()")
        sup_bank = getattr(supervisor, "registers", None)
        ctl_bank = getattr(controller, "registers", None)
        if sup_bank is not None and ctl_bank is not None and sup_bank is not ctl_bank:
            raise ValueError("supervisor and controller must share one register bank")
        if type(acknowledge) is not bool:
            raise TypeError("acknowledge must be bool")
        self.supervisor = supervisor
        self.controller = controller
        self.acknowledge = acknowledge
        self._delivered = 0
        self._halted = 0
        self._unsupported = {}
        self._causes = {}
        self._last_signal = None
        self._last = None

    # ----------------------------------------------------------- arbitration
    def _refuse(self, vector, source):
        key = f"{source}:0x{vector:03X}"
        self._unsupported[key] = self._unsupported.get(key, 0) + 1
        raise UnsupportedDelivery(vector, source)

    def _check_vector(self, source, vector):
        if type(vector) is not int:
            raise TypeError("vector must be an integer")
        if vector != INTERNAL_VECTOR:
            self._refuse(vector, source)
        return vector

    def _record_cause(self, signal):
        self._last_signal = signal
        for name in cause_names(signal):
            self._causes[name] = self._causes.get(name, 0) + 1

    # ------------------------------------------------------------- delivery
    def deliver(self, decision=None, *, return_word=None, saved_flags=None,
                acknowledge=None):
        """Dispatch one decision: controller take result, fault, or pending.

        ``None`` delegates to :meth:`deliver_interrupt`; a
        ``ProtectionFault`` supplies its own return word and saved flags.
        """
        if decision is None:
            if return_word is None or saved_flags is None:
                raise TypeError(
                    "return_word and saved_flags are required for a pending "
                    "controller request")
            return self.deliver_interrupt(
                return_word=return_word, saved_flags=saved_flags,
                acknowledge=acknowledge)
        if isinstance(decision, ProtectionFault):
            if return_word is not None or saved_flags is not None:
                raise ValueError(
                    "a ProtectionFault supplies its own return word and flags")
            return self.deliver_fault(decision)
        if isinstance(decision, ControllerDelivery):
            if return_word is None or saved_flags is None:
                raise TypeError(
                    "return_word and saved_flags are required for a "
                    "controller decision")
            return self.deliver_decision(
                decision, return_word=return_word, saved_flags=saved_flags)
        raise TypeError(
            "decision must be a ProtectionFault, an InterruptController "
            "delivery, or None")

    def deliver_interrupt(self, *, return_word, saved_flags, acknowledge=None):
        """Deliver the controller's highest-priority request, if any.

        The vector is checked with ``peek`` *before* ``take`` so a refused
        0x141 request is neither acknowledged nor lost.  ``None`` means the
        controller had no selected request; a stop-classified request raises
        ``SupervisorHalt`` after being counted.
        """
        flag = self.acknowledge if acknowledge is None else acknowledge
        if type(flag) is not bool:
            raise TypeError("acknowledge must be bool")
        request = self.controller.peek()
        if request is None:
            return None
        self._check_vector(request.source, request.vector)
        decision = self.controller.take(acknowledge=flag)
        if decision is None:
            raise InterruptDeliveryError(
                "request disappeared between peek and take")
        return self.deliver_decision(
            decision, return_word=return_word, saved_flags=saved_flags)

    def deliver_decision(self, decision, *, return_word, saved_flags):
        """Deliver an already selected ``InterruptController.take()`` result.

        Prefer :meth:`deliver_interrupt` when the controller has not taken a
        request yet: once ``take(acknowledge=True)`` has run, a refusal cannot
        restore the acknowledged cause.  The controller owns that sequencing.
        """
        if not isinstance(decision, ControllerDelivery):
            raise TypeError("decision must be an InterruptController delivery")
        self._check_vector(decision.source, decision.vector)
        return self._accept(
            decision.source, decision.bits, return_word, saved_flags,
            acknowledged=decision.acknowledged)

    def deliver_fault(self, fault):
        """Deliver a source-shaped ``ProtectionFault`` descriptor."""
        if not isinstance(fault, ProtectionFault):
            raise TypeError("fault must be a ProtectionFault")
        return self.deliver_signal(
            fault.cause, fault.return_word, fault.saved_flags,
            vector=fault.vector, source=fault.reason)

    def deliver_signal(self, signal, return_word, saved_flags, *,
                       vector=INTERNAL_VECTOR, source=SOURCE_INTERNAL):
        """Deliver an explicit signal/return/flags triple at vector 0x140."""
        self._check_vector(source, vector)
        return self._accept(source, signal, return_word, saved_flags,
                            acknowledged=False)

    def _accept(self, source, signal, return_word, saved_flags, *, acknowledged):
        signal = _require_int("signal", signal, MASK48)
        return_word = _require_int("return_word", return_word, MASK15)
        saved_flags = _require_int("saved_flags", saved_flags, MASK15)
        self._record_cause(signal)
        try:
            transfer = self.supervisor.accept_internal_interrupt(
                signal, return_word, saved_flags)
        except SupervisorHalt:
            self._halted += 1
            self._last = {
                "status": "halted", "source": source, "vector": INTERNAL_VECTOR,
                "signal": signal, "acknowledged": acknowledged,
            }
            raise
        if not isinstance(transfer, CpuTransfer):
            raise InterruptDeliveryError(
                "supervisor did not return a CpuTransfer")
        self._delivered += 1
        result = DeliveryResult(
            source=source,
            vector=INTERNAL_VECTOR,
            signal=signal,
            return_word=return_word,
            saved_flags=saved_flags,
            transfer=transfer,
            acknowledged=acknowledged,
            cause_names=cause_names(signal),
        )
        self._last = {
            "status": result.status, "source": source, "vector": INTERNAL_VECTOR,
            "signal": signal, "acknowledged": acknowledged,
        }
        return result

    # ---------------------------------------------------------- observation
    def reset(self):
        """Clear observation counters only; canonical state stays owned."""
        self._delivered = 0
        self._halted = 0
        self._unsupported.clear()
        self._causes.clear()
        self._last_signal = None
        self._last = None
        return self

    def report(self):
        priority = getattr(self.controller, "priority", None)
        return {
            "block": "interrupt delivery (internal supervisor entry)",
            "source": [
                "SupervisorControl.cs",
                "InstructionExecutor.Supervisor.cs",
                "interrupt_controller.py",
                "protection.py",
                "supervisor_block.py",
            ],
            "timing_status": TIMING_STATUS,
            "delivered": self._delivered,
            "halted": self._halted,
            "unsupported": dict(self._unsupported),
            "unsupported_total": sum(self._unsupported.values()),
            "causes": {
                "encodings": {name: f"0x{mask:X}"
                              for name, mask in CAUSE_ENCODINGS},
                "composite": {name: f"0x{mask:X}"
                              for name, mask in COMPOSITE_CAUSES},
                "observed": dict(self._causes),
                "last_signal": self._last_signal,
            },
            "vectors": {
                "internal": INTERNAL_VECTOR,
                "external": EXTERNAL_VECTOR,
                "delivered": INTERNAL_VECTOR,
                "main": VECTORS[MAIN],
                "peripheral": VECTORS[PERIPHERAL],
            },
            "last": None if self._last is None else dict(self._last),
            "stop_policy": {
                "arithmetic_causes": f"0x{ARITHMETIC_CAUSE_MASK:X}",
                "control_causes": f"0x{CONTROL_CAUSE_MASK:X}",
                "flags": {
                    "StopOnInternalInterrupt": "0x004",
                    "StopOnControlInterrupt": "0x008",
                },
                "owner": "SupervisorBlock.accept_internal_interrupt",
            },
            "priority": None if priority is None else list(priority),
            "acknowledge_default": self.acknowledge,
            "guest_handler": "not executed",
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "scope": ("logical delivery contract only; no guest handler, "
                      "device I/O, netlist or timing claim"),
        }


__all__ = [
    "ASSUMPTIONS",
    "CAUSE_ENCODINGS",
    "COMPOSITE_CAUSES",
    "EXTERNAL_VECTOR",
    "INTERNAL_VECTOR",
    "MASK15",
    "MASK48",
    "TIMING_STATUS",
    "UNMODELLED",
    "VECTORS",
    "DeliveryResult",
    "InterruptDelivery",
    "InterruptDeliveryError",
    "UnsupportedDelivery",
    "cause_names",
]
