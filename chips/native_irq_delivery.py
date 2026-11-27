"""Opt-in native interrupt delivery: one owner from completion to vector.

This block is the single delivery owner for the W1 native contour.  It does not
execute guest code, does not fetch an instruction, does not mutate memory and
does not replace the default Functional S7 path.  It only:

* peeks an IRQ descriptor through the bridge's ``pending_irq()``;
* applies the C# delivery decision gate ``M17 & 0x400``;
* calls the supervisor's ``enter_external``/``enter_internal`` exactly once;
* validates the returned :class:`supervisor_block.CpuTransfer`;
* consumes the bridge latch through ``take_pending_irq()`` on a passed
  external delivery, and records that a guest acknowledgement is still due.

Source contract: ``../besm6.net/src/Besm6.Processor/Execution/InstructionExecutor.Supervisor.cs:19-21``
and ``InstructionExecutor.Preparation.cs:58-60`` (gate at the delivery
decision), ``Supervisor/SupervisorControl.cs:173-178,196-215`` (vectors 0x141 /
0x140, M23/M26/M27, IJ selectors) and ``chips/supervisor_block.py``.

The blocked decision returns ``None`` with a ``gate(blocked)`` event and keeps
the latch.  A passed delivery returns exactly one transfer with ``K=0x141``;
the same descriptor cannot be delivered again until a guest acknowledgement.
Guest I/O port execution is explicitly unsupported: :meth:`guest_ack` raises
instead of silently reusing or re-entering an interrupt.

``0x171`` remains the extracode vector of ``*88``.  A cascade through that
vector requires ``IJ 2`` before ``IJ 3``; :meth:`validate_ij` refuses a direct
``IJ 3`` before any caller applies a transfer.  ``guest_instruction`` is never
synthesised here: that event can only come from the real machine fetch path.

``timing_status`` is ``unknown`` and ``hardwareOsBootProven`` stays ``false``.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from supervisor_block import (  # noqa: E402
    CpuTransfer,
    EXTRACODE,
    SupervisorHalt,
)

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1
KNOWN_STATUS = 0xC1F

EXTERNAL_VECTOR = 0x141
INTERNAL_VECTOR = 0x140
EXTRACODE_88_VECTOR = 0x171
EXTERNAL_INTERRUPTS_BLOCKED = 0x400

PROFILE = "w1-native-irq-delivery"
TIMING_STATUS = "unknown"

SUPPORTED = (
    "single_owner_external_delivery_0x141",
    "m17_0x400_gate_at_delivery_decision",
    "blocked_returns_none_without_latch_take",
    "one_transfer_per_passed_delivery",
    "guest_ack_missing_refusal_before_mutation",
    "internal_delivery_0x140_with_stop_policy",
    "extracode_0x171_ij2_then_ij3_rule",
    "trace_events_completion_latch_gate_vector_IJ",
)

UNSUPPORTED = (
    "guest_instruction_execution_or_synthesis",
    "guest_io_port_acknowledgement",
    "hosted_service_dispatch",
    "device_timing_bus_arbitration_and_ack_delay",
    "netlist_pinout_and_BOM",
    "hardware_os_boot",
)

ASSUMPTIONS = (
    "M17.ExternalInterruptsBlocked is evaluated by this delivery block before "
    "supervisor entry; SupervisorControl.EnterExternal itself has no gate.",
    "The IRQ descriptor is read only through io.pending_irq() and consumed "
    "only through io.take_pending_irq(); no other bridge mutation is used.",
    "On a blocked gate the descriptor stays latched and no supervisor entry "
    "or latch take happens.",
    "A passed delivery consumes the local latch once and sets "
    "ack_required=True; repeating the same descriptor raises GuestAckMissing "
    "before the gate, supervisor entry or latch take.",
    "Guest acknowledgement through a device port is not implemented; "
    "guest_ack() is an explicit refusal and never clears ack_required.",
    "0x171 is the *88 extracode vector, not an external vector; an IJ 3 while "
    "its return is pending is refused until IJ 2 has been observed.",
    "guest_instruction is not emitted by this block. Real guest fetch is the "
    "only legitimate source of that trace event.",
    "The caller applies the returned CpuTransfer to canonical K/H/ApplyC "
    "cells; this block never writes them by itself.",
)

UNMODELLED = (
    "guest ISR words and the real instruction fetch at vector 0x141",
    "guest device port writes that acknowledge an interrupt cause",
    "instruction-boundary sample instant, request skew and overlap",
    "gate delays, clock cycles, electrical timing and arbitration",
    "RAS/CAS/refresh and certified chip passports",
)


class NativeIrqDeliveryError(RuntimeError):
    """Base class for a delivery the native contour must refuse."""


class InvalidIrqDescriptor(NativeIrqDeliveryError):
    """A latched descriptor is not a well-formed 0x141 external request."""


class VectorMismatch(NativeIrqDeliveryError):
    """The supervisor returned a vector other than the delivery contract."""


class GuestAckMissing(NativeIrqDeliveryError):
    """The same descriptor was redelivered before a guest acknowledgement."""


class GuestIoPortUnsupported(NativeIrqDeliveryError):
    """Guest I/O port execution/acknowledgement is explicitly unsupported."""


class InvalidReturnSelector(NativeIrqDeliveryError):
    """An IJ selector conflicts with the currently pending entry vector."""


def _require_int(name, value, high):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not 0 <= value <= high:
        raise ValueError(f"{name} must be in 0..{high:#x}")
    return value


def _require_supervisor(supervisor):
    required = ("status", "enter_external", "enter_internal")
    missing = [name for name in required if not hasattr(supervisor, name)]
    if missing:
        raise TypeError(
            "supervisor must provide " + ", ".join(required)
            + f"; missing: {', '.join(missing)}")
    _require_int("supervisor.status", supervisor.status, 0x7FFF)
    if not callable(supervisor.enter_external) or not callable(
            supervisor.enter_internal):
        raise TypeError(
            "supervisor must provide callable enter_external and "
            "enter_internal")
    return supervisor


class NativeIrqDelivery:
    """Single owner of native external/internal interrupt delivery."""

    def __init__(self, io=None):
        self.io = io
        self.events = []
        self._external_entries = 0
        self._internal_entries = 0
        self._blocked = 0
        self._halted = 0
        self._guest_ack_missing = 0
        self._guest_ack_refused = 0
        self._ij_accepted = 0
        self._ij_refused = 0
        self._invalid_vectors = 0
        self._ack_required = False
        self._delivered_signature = None
        self._pending_extracode_return = False
        self._last_transfer = None

    # ------------------------------------------------------------- observation
    def _record(self, event, **fields):
        record = {"event": event, **fields}
        self.events.append(record)
        return record

    def snapshot(self):
        return {
            "ack_required": self._ack_required,
            "delivered_signature": None if self._delivered_signature is None
            else list(self._delivered_signature),
            "pending_extracode_return": self._pending_extracode_return,
            "external_entries": self._external_entries,
            "internal_entries": self._internal_entries,
            "blocked": self._blocked,
            "halted": self._halted,
            "guest_ack_missing": self._guest_ack_missing,
            "guest_ack_refused": self._guest_ack_refused,
            "ij_accepted": self._ij_accepted,
            "ij_refused": self._ij_refused,
            "invalid_vectors": self._invalid_vectors,
            "guest_io_port_status": "unsupported",
        }

    # ------------------------------------------------------------------- bridge
    def _require_io(self):
        if self.io is None:
            raise NativeIrqDeliveryError(
                "an io bridge with pending_irq() and take_pending_irq() is "
                "required for external delivery")
        for name in ("pending_irq", "take_pending_irq"):
            if not callable(getattr(self.io, name, None)):
                raise TypeError(f"io must provide callable {name}()")
        return self.io

    def _peek_irq(self):
        return self._require_io().pending_irq()

    def _take_irq(self):
        return self._require_io().take_pending_irq()

    def _descriptor_signature(self, irq):
        """Stable identity of one latched external descriptor."""
        if not isinstance(irq, dict):
            self._invalid_vectors += 1
            raise InvalidIrqDescriptor("IRQ descriptor must be a dict")
        vector = _require_int("irq.vector", irq.get("vector"), MASK48)
        if vector != EXTERNAL_VECTOR:
            self._invalid_vectors += 1
            raise InvalidIrqDescriptor(
                f"external latch vector 0x{vector:03X} cannot be remapped "
                f"to 0x140 or any other vector")
        source = irq.get("source")
        if source is not None and not isinstance(source, str):
            raise InvalidIrqDescriptor("irq.source must be a string or None")
        kind = irq.get("kind")
        if kind is not None and not isinstance(kind, str):
            raise InvalidIrqDescriptor("irq.kind must be a string or None")
        index = _require_int("irq.index", irq.get("index", 0), 0xFF)
        ready_bits = _require_int(
            "irq.ready_bits", irq.get("ready_bits", 0), MASK48)
        current_k = irq.get("current_k")
        if current_k is not None:
            current_k = _require_int("irq.current_k", current_k, MASK15)
        generation = irq.get("generation")
        if generation is not None:
            generation = _require_int("irq.generation", generation, MASK48)
        return (vector, source, kind, index, ready_bits, current_k, generation)

    @staticmethod
    def _validate_transfer(transfer, expected_vector):
        if not isinstance(transfer, CpuTransfer):
            raise TypeError("supervisor did not return a CpuTransfer")
        if transfer.k != expected_vector or transfer.right or transfer.apply_c \
                or transfer.extracode_address is not None:
            raise VectorMismatch(
                f"supervisor returned vector 0x{transfer.k:03X}, "
                f"right={transfer.right}, apply_c={transfer.apply_c}, "
                f"extracode_address={transfer.extracode_address}; expected "
                f"0x{expected_vector:03X}, right=False, apply_c=False, "
                "extracode_address=None")
        return transfer

    # ---------------------------------------------------------- external entry
    def deliver_external(self, supervisor, current_k):
        """Take one gated 0x141 delivery decision; return its CpuTransfer.

        ``None`` means no descriptor was latched or the M17 gate blocked the
        delivery.  A blocked descriptor is left in the bridge latch.  The
        caller applies the returned transfer; this block never writes K/H.
        """
        _require_supervisor(supervisor)
        current_k = _require_int("current_k", current_k, MASK15)
        irq = self._peek_irq()
        if irq is None:
            return None

        signature = self._descriptor_signature(irq)
        if self._ack_required and signature == self._delivered_signature:
            self._guest_ack_missing += 1
            self._record(
                "guest_ack", status="missing", vector=EXTERNAL_VECTOR,
                signature=list(signature),
                reason="same descriptor redelivered before guest ack")
            raise GuestAckMissing(
                "external descriptor was already delivered; guest I/O "
                "acknowledgement is required before another entry")

        self._record(
            "completion", vector=EXTERNAL_VECTOR,
            source=irq.get("source"), kind=irq.get("kind"),
            index=irq.get("index", 0), ready_bits=irq.get("ready_bits", 0))
        self._record(
            "latch", vector=EXTERNAL_VECTOR, source=irq.get("source"),
            ready_bits=irq.get("ready_bits", 0), signature=list(signature))

        status = supervisor.status
        if status & EXTERNAL_INTERRUPTS_BLOCKED:
            self._blocked += 1
            self._record(
                "gate", result="blocked", vector=EXTERNAL_VECTOR,
                status=status, mask=EXTERNAL_INTERRUPTS_BLOCKED,
                latch_retained=True)
            return None

        # Only this owner is allowed to call enter_external.  The latch is
        # consumed after a validated transfer, not before the supervisor entry.
        transfer = supervisor.enter_external(current_k)
        self._validate_transfer(transfer, EXTERNAL_VECTOR)
        taken = self._take_irq()
        if taken is None or self._descriptor_signature(taken) != signature:
            raise NativeIrqDeliveryError(
                "IRQ descriptor changed between peek and take; the supervisor "
                "entry already happened, so this is reported explicitly")

        self._delivered_signature = signature
        self._ack_required = True
        self._external_entries += 1
        self._last_transfer = transfer
        self._record(
            "gate", result="passed", vector=EXTERNAL_VECTOR, status=status,
            mask=EXTERNAL_INTERRUPTS_BLOCKED, latch_retained=False)
        self._record(
            "vector", vector=transfer.k, kind="external", k=current_k,
            right=False, apply_c=False, ack_required=True)
        return transfer

    # ---------------------------------------------------------- internal entry
    def deliver_internal(self, supervisor, signal, return_word, saved_flags):
        """Deliver one fault/interrupt at 0x140; never remap 0x141 here."""
        _require_supervisor(supervisor)
        signal = _require_int("signal", signal, MASK48)
        return_word = _require_int("return_word", return_word, MASK15)
        saved_flags = _require_int("saved_flags", saved_flags, MASK15)
        try:
            transfer = supervisor.enter_internal(
                signal, return_word, saved_flags)
        except SupervisorHalt:
            self._halted += 1
            self._record(
                "internal_halt", vector=INTERNAL_VECTOR, signal=signal,
                return_word=return_word, saved_flags=saved_flags)
            raise
        self._validate_transfer(transfer, INTERNAL_VECTOR)
        self._internal_entries += 1
        self._last_transfer = transfer
        self._record(
            "vector", vector=transfer.k, kind="internal", signal=signal,
            return_word=return_word, saved_flags=saved_flags)
        return transfer

    # ------------------------------------------------------------- guest ack/IJ
    def guest_ack(self, *, port=None, value=None):
        """Refuse guest I/O acknowledgement without changing delivery state."""
        self._guest_ack_refused += 1
        self._record(
            "guest_ack", status="unsupported", port=port, value=value,
            vector=EXTERNAL_VECTOR, ack_required=self._ack_required)
        raise GuestIoPortUnsupported(
            "guest I/O port execution is not supported in this native "
            "contour; ack_required remains set and no interrupt is re-entered")

    def note_extracode(self, vector):
        """Observe an extracode entry; 0x171 makes an IJ 2 mandatory."""
        vector = _require_int("vector", vector, MASK15)
        if vector == EXTRACODE_88_VECTOR:
            self._pending_extracode_return = True
        self._record(
            "vector", vector=vector, kind="extracode",
            ij2_required=vector == EXTRACODE_88_VECTOR)
        return vector

    def validate_ij(self, selector, *, supervisor=None):
        """Check an IJ selector against the pending entry vector."""
        selector = _require_int("selector", selector, 7)
        if selector not in (2, 3):
            self._ij_refused += 1
            self._record("IJ", selector=selector, status="refused",
                         reason="selector must be 2 or 3")
            raise InvalidReturnSelector(
                f"IJ selector {selector} is not an interrupt return")
        mode = getattr(supervisor, "mode", None)
        if selector == 3 and (self._pending_extracode_return
                              or mode == EXTRACODE):
            self._ij_refused += 1
            self._record(
                "IJ", selector=selector, status="refused", mode=mode,
                reason="0x171 requires IJ 2 before IJ 3")
            raise InvalidReturnSelector(
                "vector 0x171 (*88) entered EXTRACODE mode; IJ 2 is required "
                "before IJ 3")
        return selector

    def observe_ij(self, selector, *, supervisor=None, k=None):
        """Record an IJ observed by the real executor; never execute it."""
        selector = self.validate_ij(selector, supervisor=supervisor)
        if selector == 2 and self._pending_extracode_return:
            self._pending_extracode_return = False
        self._ij_accepted += 1
        self._record(
            "IJ", selector=selector, status="accepted", k=k,
            mode=getattr(supervisor, "mode", None))
        return selector

    # ------------------------------------------------------------------ report
    def report(self):
        snapshot = self.snapshot()
        return {
            "profile": PROFILE,
            "supported": list(SUPPORTED),
            "unsupported": list(UNSUPPORTED),
            "timing_status": TIMING_STATUS,
            "hardwareOsBootProven": False,
            "single_owner": "enter_external is called only by deliver_external",
            "vectors": {
                "external": EXTERNAL_VECTOR,
                "internal": INTERNAL_VECTOR,
                "extracode_88": EXTRACODE_88_VECTOR,
            },
            "gate": {
                "mask": f"0x{EXTERNAL_INTERRUPTS_BLOCKED:03X}",
                "owner": "NativeIrqDelivery.deliver_external",
                "blocked_result": "None with gate(blocked), latch retained",
            },
            "io_protocol": ("pending_irq() peek and take_pending_irq() take; "
                            "no other bridge mutation"),
            "guest_ack": {
                "required": snapshot["ack_required"],
                "port_execution": "unsupported",
                "last_signature": snapshot["delivered_signature"],
            },
            "counters": {name: snapshot[name] for name in (
                "external_entries", "internal_entries", "blocked", "halted",
                "guest_ack_missing", "guest_ack_refused", "ij_accepted",
                "ij_refused", "invalid_vectors")},
            "guest_instruction": "not synthesised; machine fetch is the only source",
            "events": [dict(event) for event in self.events],
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
        }


__all__ = [
    "EXTERNAL_VECTOR",
    "EXTERNAL_INTERRUPTS_BLOCKED",
    "EXTRACODE_88_VECTOR",
    "INTERNAL_VECTOR",
    "PROFILE",
    "TIMING_STATUS",
    "GuestAckMissing",
    "GuestIoPortUnsupported",
    "InvalidIrqDescriptor",
    "InvalidReturnSelector",
    "NativeIrqDelivery",
    "NativeIrqDeliveryError",
    "VectorMismatch",
]
