"""Logical operand/instruction protection and privileged-mode faults.

Source contract:

* ``../besm6.net/src/Besm6.Processor/Memory/PageAssignment.cs`` —
  ``ResolveInstruction`` and ``ResolveOperand``: the zero-assignment closure
  for commands, the RZ check for operands, the zero operand, the supervisor
  panel exemption, the direct (assignment-blocked) path and the 15-bit address
  validation.
* ``../besm6.net/src/Besm6.Processor/Memory/HardwareMemoryExceptions.cs`` —
  ``MemoryAccessKind`` and ``MemoryProtectionException``.
* ``../besm6.net/src/Besm6.Processor/Execution/InstructionExecutor.Supervisor.cs``
  — the serial fault descriptor: instruction cause ``1<<13``, operand cause
  ``(1<<19) | (page << 4)``, illegal-instruction cause ``1<<12``, internal
  entry vector ``0x140``, return word and saved flags.
* ``../besm6.net/src/Besm6.Architecture/State/ControlUnitStatus.cs`` —
  M17 ``AssignmentBlocked`` (0x001) and ``ProtectionBlocked`` (0x002).
* ``../besm6.net/src/Besm6.Architecture/Supervisor/SupervisorMode.cs`` —
  mathematical mode 0 is not a supervisor mode.
* ``../besm6.net/src/Besm6.Processor/Supervisor/SupervisorControl.cs`` —
  ``IsSupervisor``, ``Mode``, ``SavedRightHalf`` and ``SavedNextInstruction``.

The block owns no state other than observation counters.  RZ (32 bits),
RP[0..31] (5 bits each), M17, GRP, K and H are read from the canonical
``RegisterBank`` cells on every check.  An optional ``PageMap`` is accepted
only as a read-only view onto the same cells.  The block never writes RZ, RP,
M17 or GRP, never enters the supervisor, never latches a cause and never
touches a device.  Its job is to return a decision or a source-shaped
exception that the caller may hand to ``SupervisorBlock``.

``timing_status`` is ``"unknown"``: this is an untimed logical block, not a
gate-delay, prefetch-overlap or electrical model.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from error_control import arithmetic_stop_decision  # noqa: E402
from register_map import RegisterBank  # noqa: E402

MASK15 = 0x7FFF
MASK48 = (1 << 48) - 1
PAGE_WORDS = 1024
PAGES = 32
OFFSET_BITS = 10
PAGE_MASK = PAGE_WORDS - 1

# ControlUnitStatus.cs / TO-8 §7.7.
ASSIGNMENT_BLOCKED = 0x001
PROTECTION_BLOCKED = 0x002
STOP_ON_INTERNAL_INTERRUPT = 0x004

# SupervisorMode.cs.
MATHEMATICAL = 0
EXTRACODE = 1
INTERRUPT = 2
SUPERVISOR_MODES = (MATHEMATICAL, EXTRACODE, INTERRUPT)

# SupervisorControl.EnterInternal; the source has no separate protection vector.
INTERNAL_VECTOR = 0x140

# InstructionExecutor.Supervisor.DescribeSupervisorFailure.
CAUSE_ILLEGAL_INSTRUCTION = 1 << 12
CAUSE_INSTRUCTION_PROTECTION = 1 << 13
CAUSE_OPERAND_PROTECTION = 1 << 19
CAUSE_OPERAND_PAGE_SHIFT = 4

# SupervisorControl.SavedRightHalf / SavedNextInstruction.
SAVED_RIGHT_HALF = 0x100
SAVED_NEXT_INSTRUCTION = 0x200

REASON_OPERAND = "operand_protection"
REASON_INSTRUCTION = "instruction_zero_assignment"
REASON_PRIVILEGE = "privileged_instruction"
CAUSE_NAMES = (REASON_OPERAND, REASON_INSTRUCTION, REASON_PRIVILEGE)
TIMING_STATUS = "unknown"


class ProtectionError(RuntimeError):
    """Base class for protection decisions that cannot admit an access."""


class AddressBoundsError(ValueError):
    """Host-level address validation, not a guest memory-protection fault.

    ``PageAssignment.ValidateAddress`` raises ``ArgumentOutOfRangeException``
    before any guest fault is described; therefore this error carries no
    cause, vector or return word.
    """


class ProtectionFault(ProtectionError):
    """A source-shaped memory-protection or privilege exception.

    The caller owns delivery.  Passing ``cause``, ``return_word`` and
    ``saved_flags`` to ``SupervisorBlock.accept_internal_interrupt`` is enough
    for the existing supervisor entry path; this block never performs it.
    """

    reason = "protection"

    def __init__(self, *, address, page, access, cause, vector,
                 return_word, saved_flags, detail=""):
        self.address = address
        self.page = page
        self.access = access
        self.cause = cause
        self.vector = vector
        self.return_word = return_word
        self.saved_flags = saved_flags
        self.detail = detail
        self.timing_status = TIMING_STATUS
        location = "no address" if address is None else f"address {address:04X}"
        access_name = "none" if access is None else access.name
        super().__init__(
            f"{self.reason} at {location}, access {access_name}, "
            f"cause {cause:06X}, vector {vector:03X}, "
            f"return {return_word:04X}, flags {saved_flags:03X}"
            + (f" ({detail})" if detail else ""))

    def as_dict(self):
        return {
            "reason": self.reason,
            "address": self.address,
            "page": self.page,
            "access": None if self.access is None else self.access.name,
            "cause": self.cause,
            "cause_hex": f"0x{self.cause:06X}",
            "vector": self.vector,
            "return_word": self.return_word,
            "saved_flags": self.saved_flags,
            "detail": self.detail,
            "timing_status": self.timing_status,
        }


class OperandProtectionFault(ProtectionFault):
    reason = REASON_OPERAND


class InstructionProtectionFault(ProtectionFault):
    reason = REASON_INSTRUCTION


class PrivilegeFault(ProtectionFault):
    reason = REASON_PRIVILEGE


class AccessKind(IntEnum):
    """Besm6.Processor.Memory.MemoryAccessKind, same numeric values."""

    INSTRUCTION_LEFT = 0
    INSTRUCTION_RIGHT = 1
    OPERAND_READ = 2
    OPERAND_WRITE = 3

    @property
    def is_instruction(self):
        return self in (AccessKind.INSTRUCTION_LEFT,
                        AccessKind.INSTRUCTION_RIGHT)


@dataclass(frozen=True)
class ProtectionResult:
    """The decision for one operand or instruction request.

    On denial ``physical_address`` is ``None`` and ``fault`` is the exception
    that ``check_*`` raises.  ``evaluate_*`` never substitutes a fallback
    address for a denied request.
    """

    access: AccessKind
    address: int
    page: int
    supervisor: bool
    allowed: bool
    physical_address: int | None
    zero_operand: bool
    panel_register: bool
    assignment_blocked: bool
    protection_blocked: bool
    rz_protected: bool
    page_assigned: bool
    reason: str | None
    cause: int
    vector: int | None
    return_word: int | None
    saved_flags: int | None
    fault: ProtectionFault | None = None
    timing_status: str = TIMING_STATUS


@dataclass(frozen=True)
class PrivilegeResult:
    """The decision for one privileged-instruction check."""

    privileged: bool
    supervisor: bool
    allowed: bool
    cause: int
    vector: int | None
    return_word: int | None
    saved_flags: int | None
    fault: PrivilegeFault | None = None
    timing_status: str = TIMING_STATUS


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


def _require_address(address):
    if type(address) is not int:
        raise TypeError("address must be an integer")
    if not 0 <= address <= MASK15:
        raise AddressBoundsError(
            f"address must be in 0..{MASK15:#x}; this is a host validation "
            "error, not a guest protection fault")
    return address


def protection_stop_decision(cause, control_status,
                             arithmetic_stop_blocked=False):
    """Classify the stop policy for one protection/privilege cause.

    ``SupervisorControl.AcceptInternalInterrupt`` treats bits 21/22 as
    arithmetic and bits 20/14 as control.  Protection causes (12, 13 and
    ``0x80000 | page<<4``) are neither, so they use
    ``StopOnInternalInterrupt``.  This function only classifies; it never
    halts the machine or enters the supervisor.
    """
    _require_int("cause", cause, MASK48)
    return arithmetic_stop_decision(
        cause, control_status, _require_bool("arithmetic_stop_blocked",
                                             arithmetic_stop_blocked))


class ProtectionBlock:
    """Operand/instruction admission over canonical RZ/RP/M17 cells.

    ``bank`` supplies the single storage owner.  When it is omitted the block
    creates its own ``RegisterBank(IntCell)``; that private bank starts with
    identity RP, RZ = 0 and M17 = 0 (assignment mapping on, RZ enforcement
    on).  This is a standalone default, not a hardware cold-reset claim:
    attaching the block to a machine bank means the supervisor's M17 value
    governs.

    ``page_map`` is optional and read-only.  If supplied, its ``registers``
    must be the same bank; the block reads the RZ/RP cells directly and never
    calls a PageMap setter.

    ``supervisor`` is an optional live mode source (``SupervisorBlock`` or any
    object exposing ``is_supervisor`` or ``mode``).  The flag is sampled on
    each check; it is never cached as shadow state.  ``default_supervisor`` is
    used only when no source and no per-call argument are given; its ``True``
    default mirrors ``MappedMemoryBackend.Supervisor``'s software bootstrap.
    """

    def __init__(self, bank=None, page_map=None, supervisor=None,
                 default_supervisor=True):
        if page_map is not None:
            page_bank = getattr(page_map, "registers", None)
            if page_bank is None:
                raise TypeError("page_map must expose a canonical registers bank")
            if bank is not None and page_bank is not bank:
                raise ValueError(
                    "page_map and bank must share one canonical RegisterBank")
            bank = page_bank if bank is None else bank
        own_bank = bank is None
        self.registers = bank or RegisterBank(IntCell)
        self.page_map = page_map
        _require_bool("default_supervisor", default_supervisor)
        self.default_supervisor = default_supervisor
        self.supervisor = supervisor

        # Canonical cells only.  No local copies of RZ/RP/M17/GRP/K/H.
        self._rz = self.registers.register("RZ")
        self._rp = tuple(self.registers.register("RP", page)
                         for page in range(PAGES))
        self._m17 = self.registers.register("M17")
        self._grp = self.registers.register("GRP")
        self._k = self.registers.register("K")
        self._h = self.registers.register("H")

        if own_bank:
            # Standalone defaults mirror PageMap: identity page assignment and
            # no operand protection.  A supplied bank is never initialized.
            for page, cell in enumerate(self._rp):
                cell.clock(page)
            self._rz.clock(0)

        self.reset()

    # --------------------------------------------------------------- inputs
    def _supervisor_flag(self, supervisor):
        source = self.supervisor if supervisor is None else supervisor
        if source is None:
            return self.default_supervisor
        if type(source) is bool:
            return source
        if type(source) is int:
            return self._mode_is_supervisor(source)
        flag = getattr(source, "is_supervisor", None)
        if flag is not None:
            return _require_bool("supervisor.is_supervisor", flag)
        mode = getattr(source, "mode", None)
        if mode is None:
            raise TypeError(
                "supervisor must be bool, a SupervisorMode value, or expose "
                "is_supervisor/mode")
        return self._mode_is_supervisor(mode)

    @staticmethod
    def _mode_is_supervisor(mode):
        if type(mode) is not int:
            raise TypeError("supervisor mode must be an integer")
        if mode not in SUPERVISOR_MODES:
            raise ValueError(f"unknown supervisor mode: {mode!r}")
        return mode != MATHEMATICAL

    def _start_word(self, start_k):
        if start_k is None:
            return self._k.value
        return _require_int("start_k", start_k, MASK15)

    def _right_half(self, right):
        if right is None:
            return bool(self._h.value)
        return _require_bool("right", right)

    # -------------------------------------------------------------- records
    def _record(self, kind, denied, reason=None):
        self._checked_total += 1
        self._checked_by_kind[kind] += 1
        if denied:
            self._denied_total += 1
            self._denied_by_kind[kind] += 1
            self._causes[reason] += 1

    @staticmethod
    def _operand_fault(access, address, page, start_k, right):
        cause = CAUSE_OPERAND_PROTECTION | (page << CAUSE_OPERAND_PAGE_SHIFT)
        return OperandProtectionFault(
            address=address,
            page=page,
            access=access,
            cause=cause,
            vector=INTERNAL_VECTOR,
            return_word=(start_k + 1) & MASK15,
            saved_flags=(0x300 if right else 0x200),
            detail=f"RZ bit {page} protects mathematical page {page}",
        )

    @staticmethod
    def _instruction_fault(access, address, page, start_k, right):
        return InstructionProtectionFault(
            address=address,
            page=page,
            access=access,
            cause=CAUSE_INSTRUCTION_PROTECTION,
            vector=INTERNAL_VECTOR,
            return_word=start_k if not right else (start_k + 1) & MASK15,
            saved_flags=(0x200 if right else 0x300),
            detail=f"RP[{page}] is zero; commands are closed on that page",
        )

    @staticmethod
    def _privilege_fault(start_k, right):
        return PrivilegeFault(
            address=None,
            page=None,
            access=None,
            cause=CAUSE_ILLEGAL_INSTRUCTION,
            vector=INTERNAL_VECTOR,
            return_word=(start_k + 1) & MASK15 if right else start_k,
            saved_flags=(0x000 if right else SAVED_RIGHT_HALF),
            detail="privileged command in mathematical mode",
        )

    # -------------------------------------------------------------- operand
    def evaluate_operand(self, address, write=False, *, supervisor=None,
                         start_k=None, right=None):
        """Describe one operand request without raising on a page fault.

        The result always carries ``allowed``; a denied result has no
        ``physical_address``.  Use :meth:`check_operand` for the admitting API.
        """
        _require_address(address)
        _require_bool("write", write)
        supervisor_flag = self._supervisor_flag(supervisor)
        page = address >> OFFSET_BITS
        rz = self._rz.value
        physical_page = self._rp[page].value
        m17 = self._m17.value
        assignment_blocked = bool(m17 & ASSIGNMENT_BLOCKED)
        protection_blocked = bool(m17 & PROTECTION_BLOCKED)
        rz_protected = bool(rz & (1 << page))
        access = (AccessKind.OPERAND_WRITE if write
                  else AccessKind.OPERAND_READ)
        zero_operand = address == 0
        # PageAssignment.ResolveOperand: supervisor addresses 0..7 (zero is
        # already the zero operand) are exempt from the RZ check, but still
        # follow the assignment path unless AssignmentBlocked is set.
        panel_exemption = supervisor_flag and address <= 7
        denied = (not zero_operand and not protection_blocked
                  and not panel_exemption and rz_protected)

        if denied:
            start = self._start_word(start_k)
            half = self._right_half(right)
            fault = self._operand_fault(access, address, page, start, half)
            self._last_fault = fault
            self._record("operand", True, REASON_OPERAND)
            return ProtectionResult(
                access=access, address=address, page=page,
                supervisor=supervisor_flag, allowed=False,
                physical_address=None, zero_operand=False,
                panel_register=False, assignment_blocked=assignment_blocked,
                protection_blocked=protection_blocked,
                rz_protected=rz_protected, page_assigned=physical_page != 0,
                reason=REASON_OPERAND, cause=fault.cause,
                vector=fault.vector, return_word=fault.return_word,
                saved_flags=fault.saved_flags, fault=fault)

        panel_register = False
        physical_address = None
        if zero_operand:
            physical_address = None
        elif assignment_blocked:
            # ResolveDirect: panel registers 1..7; all others are physical.
            if 1 <= address <= 7:
                panel_register = True
            else:
                physical_address = address
        else:
            physical_address = physical_page * PAGE_WORDS + (
                address & PAGE_MASK)

        self._record("operand", False)
        return ProtectionResult(
            access=access, address=address, page=page,
            supervisor=supervisor_flag, allowed=True,
            physical_address=physical_address, zero_operand=zero_operand,
            panel_register=panel_register,
            assignment_blocked=assignment_blocked,
            protection_blocked=protection_blocked,
            rz_protected=rz_protected, page_assigned=physical_page != 0,
            reason=None, cause=0, vector=None, return_word=None,
            saved_flags=None)

    def check_operand(self, address, write=False, *, supervisor=None,
                      start_k=None, right=None):
        """Admit one operand request or raise ``OperandProtectionFault``."""
        result = self.evaluate_operand(
            address, write, supervisor=supervisor, start_k=start_k,
            right=right)
        if result.fault is not None:
            raise result.fault
        return result

    # ---------------------------------------------------------- instruction
    def evaluate_instruction(self, address, right_half=False, *,
                             supervisor=None, start_k=None):
        """Describe one instruction fetch without raising on a page closure.

        ``right_half`` is the fetched half.  Instruction protection is only
        the zero-assignment rule; RZ does not gate command fetch in
        ``PageAssignment.ResolveInstruction``.
        """
        _require_address(address)
        _require_bool("right_half", right_half)
        supervisor_flag = self._supervisor_flag(supervisor)
        page = address >> OFFSET_BITS
        physical_page = self._rp[page].value
        m17 = self._m17.value
        access = (AccessKind.INSTRUCTION_RIGHT if right_half
                  else AccessKind.INSTRUCTION_LEFT)
        rz_protected = bool(self._rz.value & (1 << page))
        zero_assignment = physical_page == 0
        denied = not supervisor_flag and zero_assignment

        if denied:
            start = self._start_word(start_k)
            fault = self._instruction_fault(
                access, address, page, start, right_half)
            self._last_fault = fault
            self._record("instruction", True, REASON_INSTRUCTION)
            return ProtectionResult(
                access=access, address=address, page=page,
                supervisor=False, allowed=False, physical_address=None,
                zero_operand=False, panel_register=False,
                assignment_blocked=bool(m17 & ASSIGNMENT_BLOCKED),
                protection_blocked=bool(m17 & PROTECTION_BLOCKED),
                rz_protected=rz_protected, page_assigned=False,
                reason=REASON_INSTRUCTION, cause=fault.cause,
                vector=fault.vector, return_word=fault.return_word,
                saved_flags=fault.saved_flags, fault=fault)

        panel_register = False
        if supervisor_flag and 1 <= address <= 7:
            # ResolveInstruction -> ResolveDirect.
            physical_address = None
            panel_register = True
        elif supervisor_flag:
            physical_address = address
        else:
            physical_address = physical_page * PAGE_WORDS + (
                address & PAGE_MASK)

        self._record("instruction", False)
        return ProtectionResult(
            access=access, address=address, page=page,
            supervisor=supervisor_flag, allowed=True,
            physical_address=physical_address, zero_operand=False,
            panel_register=panel_register,
            assignment_blocked=bool(m17 & ASSIGNMENT_BLOCKED),
            protection_blocked=bool(m17 & PROTECTION_BLOCKED),
            rz_protected=rz_protected,
            page_assigned=physical_page != 0,
            reason=None, cause=0, vector=None, return_word=None,
            saved_flags=None)

    def check_instruction(self, address, right_half=False, *,
                          supervisor=None, start_k=None):
        """Admit one instruction fetch or raise ``InstructionProtectionFault``."""
        result = self.evaluate_instruction(
            address, right_half, supervisor=supervisor, start_k=start_k)
        if result.fault is not None:
            raise result.fault
        return result

    # ------------------------------------------------------------ privilege
    def evaluate_privilege(self, privileged, *, supervisor=None,
                           start_k=None, right=None):
        """Describe a privileged-command check without raising.

        C# raises ``ProcessorException("Illegal instruction: supervisor
        command in mathematical mode")``; the serial supervisor dispatcher
        encodes that as cause ``1<<12``.  Other privileged commands use the
        same classification.
        """
        _require_bool("privileged", privileged)
        supervisor_flag = self._supervisor_flag(supervisor)
        if not privileged or supervisor_flag:
            self._record("privilege", False)
            return PrivilegeResult(
                privileged=privileged, supervisor=supervisor_flag,
                allowed=True, cause=0, vector=None, return_word=None,
                saved_flags=None)

        start = self._start_word(start_k)
        half = self._right_half(right)
        fault = self._privilege_fault(start, half)
        self._last_fault = fault
        self._record("privilege", True, REASON_PRIVILEGE)
        return PrivilegeResult(
            privileged=True, supervisor=False, allowed=False,
            cause=fault.cause, vector=fault.vector,
            return_word=fault.return_word, saved_flags=fault.saved_flags,
            fault=fault)

    def check_privilege(self, privileged, *, supervisor=None,
                        start_k=None, right=None):
        """Reject a privileged command in mathematical mode."""
        result = self.evaluate_privilege(
            privileged, supervisor=supervisor, start_k=start_k, right=right)
        if result.fault is not None:
            raise result.fault
        return result

    # ----------------------------------------------------------------- stop
    def stop_decision(self, fault=None, status=None):
        """Classify (never execute) the stop policy for a delivered cause."""
        if fault is None:
            cause = 0
        elif isinstance(fault, ProtectionFault):
            cause = fault.cause
        elif type(fault) is int:
            cause = fault
        else:
            raise TypeError("fault must be a ProtectionFault or cause integer")
        if status is None:
            status = self._m17.value
        return protection_stop_decision(cause, status)

    # --------------------------------------------------------------- resets
    def reset(self):
        """Reset observation counters only; canonical cells are untouched."""
        self._checked_total = 0
        self._denied_total = 0
        self._checked_by_kind = {
            "operand": 0, "instruction": 0, "privilege": 0}
        self._denied_by_kind = {
            "operand": 0, "instruction": 0, "privilege": 0}
        self._causes = {name: 0 for name in CAUSE_NAMES}
        self._last_fault = None
        return self

    # ---------------------------------------------------------------- report
    def report(self):
        """Observation counts, canonical state, assumptions and unknowns."""
        m17 = self._m17.value
        if self.supervisor is None:
            supervisor_flag = self.default_supervisor
            supervisor_mode = None
        else:
            supervisor_flag = self._supervisor_flag(None)
            supervisor_mode = getattr(self.supervisor, "mode", None)
        return {
            "block": "memory protection and privileged-mode checks (БРУС/УУ)",
            "source": [
                "PageAssignment.cs",
                "HardwareMemoryExceptions.cs",
                "InstructionExecutor.Supervisor.cs",
                "ControlUnitStatus.cs",
                "SupervisorMode.cs",
                "SupervisorControl.cs",
            ],
            "timing_status": TIMING_STATUS,
            "checked": self._checked_total,
            "denied": self._denied_total,
            "checked_by_kind": dict(self._checked_by_kind),
            "denied_by_kind": dict(self._denied_by_kind),
            "causes": dict(self._causes),
            "cause_encodings": {
                "operand_protection": "0x80000 | (mathematical_page << 4)",
                "instruction_zero_assignment": "0x2000",
                "privileged_instruction": "0x1000",
            },
            "last_fault": (None if self._last_fault is None
                           else self._last_fault.as_dict()),
            "canonical_state": {
                "rz": self._rz.value,
                "rp": [cell.value for cell in self._rp],
                "m17": m17,
                "grp": self._grp.value,
                "k": self._k.value,
                "h": self._h.value,
                "assignment_blocked": bool(m17 & ASSIGNMENT_BLOCKED),
                "protection_blocked": bool(m17 & PROTECTION_BLOCKED),
                "supervisor": supervisor_flag,
                "supervisor_mode": supervisor_mode,
            },
            "confirmed": {
                "instruction_rule": (
                    "mathematical mode: RP[page] == 0 denies the command; "
                    "RZ is not consulted; supervisor mode resolves directly"),
                "operand_rule": (
                    "address 0 is the zero operand; RZ bit page denies the "
                    "operand unless M17.ProtectionBlocked is set, the access "
                    "is a supervisor address 1..7, or the address is 0"),
                "operand_bypass": (
                    "M17.AssignmentBlocked selects direct resolution "
                    "(panel registers 1..7, otherwise the same physical "
                    "address); it does not bypass RZ"),
                "vector": INTERNAL_VECTOR,
                "return_word_rule": (
                    "instruction: start (left) or start+1 (right); operand: "
                    "start+1; privileged: start (left) or start+1 (right)"),
                "saved_flags_rule": (
                    "instruction: 0x300 left / 0x200 right; operand: 0x200 "
                    "left / 0x300 right; privileged: 0x100 left / 0 right"),
                "stop_policy": (
                    "cause bits 12/13/19 are neither arithmetic nor control, "
                    "so StopOnInternalInterrupt (0x004) classifies the stop"),
            },
            "assumptions": [
                "the source resolves one request at a time; no priority "
                "between simultaneous operand/instruction faults is defined, "
                "so the caller serializes checks",
                "default_supervisor=True mirrors MappedMemoryBackend's "
                "software bootstrap default, not a hardware cold reset",
                "a private bank starts with identity RP, RZ=0 and M17=0; "
                "attaching a SupervisorBlock bank uses that block's 0x40F "
                "software-bootstrap value",
                "the return word uses canonical K/H unless the caller passes "
                "an explicit in-flight start_k/right snapshot",
                "address bounds failures are host validation errors, not guest "
                "protection faults",
                "the block only classifies the stop policy; SupervisorBlock or "
                "the caller performs the halt and supervisor entry",
                "cause latching/GRP delivery is not performed here; the fault "
                "fields are ready for SupervisorBlock.accept_internal_interrupt",
                "an optional PageMap is read-only and must share this bank",
            ],
            "unmodelled": [
                "guest interrupt handler execution, supervisor entry and "
                "M23/M27 writes",
                "device I/O, panel-register data and peripheral protection",
                "overlapped RK/RR prefetch timing and the exact fault sample "
                "instant inside an instruction",
                "priority between simultaneous faults",
                "SIMH 512K expanded RP encoding and 64K assignment bits",
                "hardware cold-reset state of M17/RZ/RP",
                "BRZ/BRS buffers, store publication and delayed-write timing",
                "netlist, pinout, gate delays and electrical BOM",
            ],
            "scope": (
                "logical operand/instruction admission, privilege and fault "
                "descriptor only; no guest handler, device I/O or timing"),
        }


__all__ = [
    "ASSIGNMENT_BLOCKED",
    "AccessKind",
    "AddressBoundsError",
    "CAUSE_ILLEGAL_INSTRUCTION",
    "CAUSE_INSTRUCTION_PROTECTION",
    "CAUSE_OPERAND_PAGE_SHIFT",
    "CAUSE_OPERAND_PROTECTION",
    "EXTRACODE",
    "INTERNAL_VECTOR",
    "INTERRUPT",
    "InstructionProtectionFault",
    "MATHEMATICAL",
    "OperandProtectionFault",
    "PROTECTION_BLOCKED",
    "PrivilegeFault",
    "PrivilegeResult",
    "ProtectionBlock",
    "ProtectionError",
    "ProtectionFault",
    "ProtectionResult",
    "REASON_INSTRUCTION",
    "REASON_OPERAND",
    "REASON_PRIVILEGE",
    "STOP_ON_INTERNAL_INTERRUPT",
    "SUPERVISOR_MODES",
    "TIMING_STATUS",
    "protection_stop_decision",
]
