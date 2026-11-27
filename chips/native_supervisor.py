"""Opt-in native supervisor entry adapter (W1/W2).

This module does **not** implement another processor, another register file or a
guest handler.  It is a thin, explicit adapter over the existing
:class:`supervisor_block.SupervisorBlock` and the single register bank owned by
``cu.supervisor``.  Every entry method returns a
:class:`supervisor_block.CpuTransfer` subclass; the caller (the opt-in native
profile) commits ``K/H/ApplyC`` and the extracode argument to the canonical
cells.

Source contract: ``../besm6.net/src/Besm6.Processor/Supervisor/SupervisorControl.cs:157-215,271-281``
and ``InstructionExecutor.Supervisor.cs:19-21,43-103`` and
``InstructionExecutor.Preparation.cs:124-165``.  In particular:

* extracode entry uses ``0x140+opcode`` for opcodes ``0x28..0x3F``, ``0x170`` for
  ``0x80`` and ``0x171`` for ``0x88``; ``M26`` gets ``K + H`` and ``M14`` gets
  the effective address;
* external entry uses vector ``0x141`` and ``M27=K``.  The M17 ``0x400`` gate
  belongs to the interrupt delivery decision (C#
  ``InstructionExecutor.Supervisor.cs:19-21``), not to this ABI entry;
* internal entry uses vector ``0x140``, latches the cause into ``GRP`` and
  applies the shared stop policy;
* ``ij 2``/``ij 3`` return through the existing ``return_from_interrupt`` path;
* faults are described on both the serial and the preparation boundary and set
  ``last_step_completed=false`` as in C# ``InterruptFailedStep``.

Guest-vector handoff is data-only.  A map from agent 1 is validated by
:func:`load_guest_map`; extracted words are explicitly **not installable**, so
native dispatch requires a separately supplied entry with
``guest_words_installed=True``.  No hosted service, Python callback or C#
handler is ever invoked.  ``hardwareOsBootProven`` stays ``false`` and
``timing_status = unknown``.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from supervisor_block import (  # noqa: E402
    ADDRESS_CONTROL_MASK,
    CpuTransfer,
    EXTERNAL_VECTOR,
    EXTRACODE,
    INTERRUPT,
    INTERNAL_VECTOR,
    SupervisorBlock,
    SupervisorHalt,
    SAVED_RIGHT_HALF,
)

MASK15 = (1 << 15) - 1
MASK48 = (1 << 48) - 1
EXTERNAL_INTERRUPTS_BLOCKED = 0x400
PROFILE = "w1-native-supervisor"
TIMING_STATUS = "unknown"

GUEST_MAP_SCHEMA = "besm6-monsys-guest-handler-map-v1"
GUEST_MAP_STATUS_EXTRACTED = "extracted"
GUEST_MAP_STATUS_BLOCKED = "blocked"
GUEST_MAP_CONTROL_BITS_ABSENT = "absent-in-functional-memory-do-not-invent"
GUEST_ENTRY_STATUS_EXTRACTED = "extracted_not_installable"
GUEST_ENTRY_STATUS_INSTALLED = "installed_guest_words"

SUPPORTED = (
    "extracode_entry_0x140_opcode",
    "extracode_entry_0x170_0x171",
    "external_entry_0x141",
    "internal_entry_0x140",
    "ij_2_ij_3_return",
    "one_owner_m14_commit",
    "guest_map_schema_v1_extraction_only",
    "guest_dispatch_requires_installed_words",
    "guest_return_ij_validation",
    "fault_descriptors_serial_and_preparation_boundaries",
    "last_step_completed_fault_policy",
)

UNSUPPORTED = (
    "guest_handler_execution",
    "hosted_extracode_or_service_callback",
    "host_free_os_boot",
    "device_completion_timing_and_arbitration",
    "gate_delays_pinout_and_bom",
    "installed_guest_words_from_extraction_map",
    "physical_50_bit_control_bits_in_functional_dump",
)


class NativeSupervisorError(RuntimeError):
    """Base class for a native entry the adapter must refuse."""


class UnsupportedVector(NativeSupervisorError):
    """An opcode/vector has no source-backed native entry."""

    def __init__(self, vector, reason=None):
        self.vector = vector
        super().__init__(
            f"unsupported native vector 0x{vector:03X}"
            + (f": {reason}" if reason else ""))


class GuestExecutionRefused(NativeSupervisorError):
    """Guest code and host services are outside the supervisor adapter."""


class TransferOwnerConflict(NativeSupervisorError):
    """A CpuTransfer cannot be committed by the requested owner."""


class GuestMapRefused(NativeSupervisorError):
    """The supplied guest map is not a valid, source-backed data artifact."""


class GuestVectorRefused(GuestMapRefused):
    """A vector entry is callable, conflicted or structurally invalid."""


class GuestVectorUnavailable(GuestMapRefused):
    """No dispatch is allowed because installed guest words are absent."""


class GuestReturnMismatch(NativeSupervisorError):
    """The IJ selector does not match the active dispatch ABI contract."""


@dataclass(frozen=True)
class GuestVectorEntry:
    """Data-only guest word entry; never a callable or a handler."""

    vector: int
    opcode: int | None
    entry: int
    words: tuple[int, ...]
    sha256: str
    return_ij: int
    status: str
    evidence: str
    guest_words_installed: bool = False
    tape_offsets: tuple[int, ...] = ()
    role_unverified: bool = False
    dedupe_key: int | None = None


@dataclass(frozen=True)
class GuestDispatch:
    """Permission to let machine fetch own the guest word at ``vector``."""

    vector: int
    entry: GuestVectorEntry
    executor: str = "machine.fetch"
    host_callback: bool = False


@dataclass(frozen=True)
class GuestFault:
    """Data-only fault from one execution boundary.

    ``start``/``right`` are captured at the boundary, not at the point where a
    latched preparation failure is finally observed.  Integrator-owned fields
    ``physicalAddress``/``registerRead``/``buffered``/``operandBufferIndex``
    are accepted by :meth:`from_machine_data` without creating exceptions here.
    """

    kind: str
    boundary: str
    start: int
    right: bool
    access_kind: str | None = None
    mathematical_page: int | None = None
    physical_address: int | None = None
    register_read: bool = False
    buffered: bool = False
    operand_buffer_index: int | None = None
    message: str | None = None

    @classmethod
    def from_machine_data(cls, data):
        if callable(data) or not isinstance(data, Mapping):
            raise TypeError("fault data must be a mapping")
        start = data.get("start", data.get("Start"))
        right = data.get("right", data.get("Right"))
        if type(start) is not int or not 0 <= start <= MASK15:
            raise ValueError("fault start must fit 15 bits")
        if not isinstance(right, bool):
            raise TypeError("fault right must be bool")

        def fence(value, error):
            if value is not None and type(value) is not int:
                raise ValueError(error)
            return value

        return cls(
            kind=data["kind"],
            boundary=data["boundary"],
            start=start,
            right=right,
            access_kind=data.get("access_kind", data.get("accessKind")),
            mathematical_page=fence(
                data.get("mathematical_page", data.get("mathematicalPage")),
                "mathematical page must be an integer or None"),
            physical_address=fence(
                data.get("physical_address", data.get("physicalAddress")),
                "physical address must be an integer or None"),
            register_read=bool(data.get("register_read",
                                        data.get("registerRead", False))),
            buffered=bool(data.get("buffered", False)),
            operand_buffer_index=fence(
                data.get("operand_buffer_index",
                         data.get("operandBufferIndex")),
                "operand buffer index must be an integer or None"),
            message=data.get("message", data.get("Message")),
        )


@dataclass(frozen=True)
class GuestFaultDescription:
    signal: int
    return_word: int
    saved_flags: int


@dataclass(frozen=True)
class NativeTransfer(CpuTransfer):
    guest_dispatch: GuestDispatch | None = None
    fault: GuestFaultDescription | None = None


@dataclass(frozen=True)
class NativeSupervisorSnapshot:
    k: int
    right: bool
    apply_c: bool
    m14: int
    m17: int
    m23: int
    m26: int
    m27: int
    mode: int
    grp: int
    last_step_completed: bool = True
    guest_dispatch_depth: int = 0

    def as_dict(self):
        return {
            "k": self.k, "right": self.right, "apply_c": self.apply_c,
            "m14": self.m14, "m17": self.m17, "m23": self.m23,
            "m26": self.m26, "m27": self.m27, "mode": self.mode,
            "grp": self.grp,
            "last_step_completed": self.last_step_completed,
            "guest_dispatch_depth": self.guest_dispatch_depth,
        }


def native_extracode_vector(opcode):
    """Independent vector check, run before the supervisor mutates any cell."""
    if type(opcode) is not int:
        raise TypeError("opcode must be an integer")
    if 0x28 <= opcode <= 0x3F:
        return 0x140 + opcode
    if opcode == 0x80:
        return 0x170
    if opcode == 0x88:
        return 0x171
    raise UnsupportedVector(0x140 + opcode, f"opcode {opcode:#x}")


def _parse_json_int(value, name):
    if isinstance(value, bool):
        raise GuestMapRefused(f"{name} must be an integer, not bool")
    if type(value) is int:
        return value
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError as error:
            raise GuestMapRefused(f"bad {name}: {value!r}") from error
    raise GuestMapRefused(f"bad {name}: {value!r}")


def _require_data(value, name):
    if callable(value) or not isinstance(value, Mapping):
        raise GuestMapRefused(f"{name} must be a data mapping, not a callback")
    return value


def _word48(value):
    if (not isinstance(value, str) or len(value) != 12
            or value.lower() != value
            or any(char not in "0123456789abcdef" for char in value)):
        raise GuestMapRefused(f"bad word48 value: {value!r}")
    word = int(value, 16)
    if word > MASK48:
        raise GuestMapRefused("word48 exceeds 48 bits")
    return word


def _digest_for_words(words):
    return sha256(b"".join(word.to_bytes(6, "big") for word in words)).hexdigest()


def _check_words_sha256(words, digest, *, reason):
    words = tuple(words)
    if not words or any(type(word) is not int or not 0 <= word <= MASK48
                        for word in words):
        raise GuestMapRefused(f"{reason}: words must be non-empty 48-bit ints")
    if not isinstance(digest, str) or len(digest) != 64:
        raise GuestMapRefused(f"{reason}: bad sha256 field")
    if any(char not in "0123456789abcdef" for char in digest):
        raise GuestMapRefused(f"{reason}: bad sha256 field")
    if _digest_for_words(words) != digest:
        raise GuestMapRefused(f"{reason}: sha256 mismatch")
    return words


def _canonical_opcode(vector):
    """ABI-preferred opcode for a vector; duplicate extraction rows collapse to it."""
    if vector == 0x170:
        return 0x80
    if vector == 0x171:
        return 0x88
    if 0x168 <= vector <= 0x17F:
        return vector - 0x140
    return None


def _expected_return_ij(vector):
    return 3 if vector in (INTERNAL_VECTOR, EXTERNAL_VECTOR) else 2


def load_guest_map(json_obj):
    """Validate agent 1's extracted map without touching files or guest code.

    The artifact describes real functional 48-bit words at ``stop_completed``.
    It is explicitly not installable: physical 50-bit control bits are absent,
    so every returned entry has ``status="extracted_not_installable"`` and
    ``guest_words_installed=False``.  ``blocked`` records are rejected.  Rows
    duplicated for ``0x170``/``0x171`` are collapsed by vector when their words
    and sha256 agree; the ABI opcode (``0x80``/``0x88``) wins deterministically.
    """
    data = _require_data(json_obj, "guest map")
    if data.get("schema") != GUEST_MAP_SCHEMA:
        raise GuestMapRefused("unsupported guest map schema")
    if data.get("verified") is not False or data.get("installable") is not False:
        raise GuestMapRefused("extraction map must not claim verified/installable")
    if data.get("control_bits") != GUEST_MAP_CONTROL_BITS_ABSENT:
        raise GuestMapRefused("physical control bits are absent, not invented")
    if data.get("word_encoding", "hex48-lowercase") != "hex48-lowercase":
        raise GuestMapRefused("unsupported guest word encoding")
    if data.get("byte_format", "word48-be6") != "word48-be6":
        raise GuestMapRefused("unsupported guest byte format")

    vocab = data.get("status_vocab", [GUEST_MAP_STATUS_EXTRACTED,
                                      GUEST_MAP_STATUS_BLOCKED])
    if (not isinstance(vocab, (list, tuple))
            or set(vocab) != {GUEST_MAP_STATUS_EXTRACTED,
                              GUEST_MAP_STATUS_BLOCKED}):
        raise GuestMapRefused("unsupported guest map status vocabulary")

    vectors = data.get("vectors")
    if not isinstance(vectors, (list, tuple)):
        raise GuestMapRefused("vectors must be a list")
    staged = {}
    for raw in vectors:
        row = _require_data(raw, "vector record")
        status = row.get("status")
        if status not in (GUEST_MAP_STATUS_EXTRACTED, GUEST_MAP_STATUS_BLOCKED):
            raise GuestMapRefused(f"unknown vector status: {status!r}")
        if status == GUEST_MAP_STATUS_BLOCKED:
            # Evidence only: blocked rows never become dispatchable entries.
            continue

        vector = _parse_json_int(row.get("vector"), "vector")
        if not (vector == INTERNAL_VECTOR or vector == EXTERNAL_VECTOR
                or 0x168 <= vector <= 0x17F):
            raise GuestMapRefused(f"vector outside supervisor map: {vector:#x}")
        opcode = row.get("opcode")
        if opcode is not None:
            opcode = _parse_json_int(opcode, "opcode")
            try:
                if native_extracode_vector(opcode) != vector:
                    raise GuestMapRefused("opcode/vector mismatch")
            except UnsupportedVector as error:
                raise GuestMapRefused("opcode has no supervisor vector") from error
        elif vector not in (INTERNAL_VECTOR, EXTERNAL_VECTOR):
            raise GuestMapRefused("extracted extracode row needs an opcode")

        entry_address = _parse_json_int(row.get("entry"), "entry")
        if entry_address != vector:
            raise GuestMapRefused("entry must equal the supervisor vector")

        words_raw = row.get("words")
        if not isinstance(words_raw, (list, tuple)):
            raise GuestMapRefused("words must be a list")
        words = tuple(_word48(word) for word in words_raw)
        digest = row.get("sha256")
        words = _check_words_sha256(
            words, digest, reason=f"vector {vector:#x}")

        return_ij = row.get("return_ij")
        if type(return_ij) is not int or return_ij != _expected_return_ij(vector):
            raise GuestMapRefused("return_ij must be the ABI selector")
        evidence = row.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip():
            raise GuestMapRefused("evidence is required")

        tape_offsets = row.get("tape_offsets", ())
        if not isinstance(tape_offsets, (list, tuple)):
            raise GuestMapRefused("tape_offsets must be a list")
        tape_offsets = tuple(_parse_json_int(offset, "tape offset")
                             for offset in tape_offsets)
        dedupe_key = row.get("dedupe_key")
        if dedupe_key is not None:
            dedupe_key = _parse_json_int(dedupe_key, "dedupe_key")

        candidate = GuestVectorEntry(
            vector=vector,
            opcode=opcode,
            entry=entry_address,
            words=words,
            sha256=digest,
            return_ij=return_ij,
            status=GUEST_ENTRY_STATUS_EXTRACTED,
            evidence=evidence,
            guest_words_installed=False,
            tape_offsets=tape_offsets,
            role_unverified=bool(row.get("role_unverified", False)),
            dedupe_key=dedupe_key,
        )
        prior = staged.get(vector)
        if prior is None:
            staged[vector] = candidate
            continue
        if prior.words != candidate.words or prior.sha256 != candidate.sha256:
            raise GuestMapRefused(f"conflicting duplicate rows for {vector:#x}")
        preferred = _canonical_opcode(vector)
        if candidate.opcode == preferred and prior.opcode != preferred:
            staged[vector] = candidate
    return dict(sorted(staged.items()))


def describe_guest_fault(fault):
    """C# ``DescribeSupervisorFailure`` as a pure data formula."""
    if not isinstance(fault, GuestFault):
        raise TypeError("fault must be a GuestFault")
    if fault.boundary not in ("serial", "preparation"):
        raise ValueError("fault boundary must be serial or preparation")
    if type(fault.start) is not int or not 0 <= fault.start <= MASK15:
        raise ValueError("fault start must fit 15 bits")
    if not isinstance(fault.right, bool):
        raise TypeError("fault right must be bool")
    start = fault.start
    right = fault.right
    advanced = (start + 1) & MASK15
    kind = fault.kind

    if kind == "watch_command":
        signal = 1 << 11
        return_word = advanced if right else start
        flags = 0x200 if right else 0x300
    elif kind in ("watch_read", "watch_write"):
        signal = 1 << (15 if kind == "watch_read" else 16)
        return_word = advanced if right else start
        flags = 0x300 if right else 0x200
    elif kind == "protection_command":
        signal = 1 << 13
        return_word = advanced if right else start
        flags = 0x200 if right else 0x300
    elif kind == "protection_operand":
        page = fault.mathematical_page
        if type(page) is not int or not 0 <= page <= 31:
            raise ValueError("protection operand fault needs a 5-bit page")
        signal = (1 << 19) | (page << 4)
        return_word = advanced if right else start
        flags = 0x300 if right else 0x200
    elif kind == "control_command":
        signal = 1 << 14
        return_word = advanced if right else start
        flags = 0 if right else 0x100
    elif kind == "control_operand":
        if fault.register_read:
            if fault.physical_address is None:
                raise ValueError("register-read fault needs a physical address")
            detail = fault.physical_address & 7
        elif fault.buffered:
            index = fault.operand_buffer_index
            if type(index) is not int or not 0 <= index <= 7:
                raise ValueError("buffered fault needs a 3-bit buffer index")
            detail = index
        else:
            if fault.physical_address is None:
                raise ValueError("control operand fault needs a physical address")
            detail = 8 | (fault.physical_address & 7)
        signal = (1 << 20) | detail
        return_word = advanced if right else start
        flags = 0 if right else 0x100
    elif kind in ("processor_illegal", "processor_division",
                  "processor_overflow"):
        signal = {
            "processor_illegal": 1 << 12,
            "processor_division": 7 << 20,
            "processor_overflow": 3 << 20,
        }[kind]
        return_word = advanced if right else start
        flags = 0 if right else 0x100
    else:
        raise ValueError(f"unsupported fault kind: {kind}")
    return GuestFaultDescription(signal, return_word, flags)


class NativeSupervisor:
    """One-owner supervisor entry; all state stays with the existing block."""

    def __init__(self, supervisor: SupervisorBlock, machine=None):
        required = ("enter_extracode", "enter_external",
                    "accept_internal_interrupt", "return_from_interrupt",
                    "registers")
        if any(not hasattr(supervisor, name) for name in required):
            raise TypeError("supervisor must be a SupervisorBlock-compatible owner")
        if machine is not None and getattr(machine, "supervisor_block", None) is not supervisor:
            raise TransferOwnerConflict(
                "machine.supervisor_block is not the supplied supervisor")
        self.supervisor = supervisor
        self.machine = machine
        self.events = []
        self._last_step_completed = True
        self._active_dispatches = []

    # ------------------------------------------------------------- observation
    def _record(self, event, **fields):
        record = {"event": event, **fields}
        self.events.append(record)
        return record

    @property
    def status(self):
        return self.supervisor.status

    @property
    def mode(self):
        return self.supervisor.mode

    @property
    def last_step_completed(self):
        return self._last_step_completed

    def snapshot(self):
        reg = self.supervisor.registers
        fetch = getattr(self.machine, "fetch", None)
        address = getattr(self.machine, "address", None)
        return NativeSupervisorSnapshot(
            k=fetch.k if fetch is not None else 0,
            right=bool(fetch.half) if fetch is not None else False,
            apply_c=bool(address.apply_c) if address is not None else False,
            m14=address.get_m(14) if address is not None
            else reg.register("M14", 0).value,
            m17=self.status,
            m23=reg.register("M23", 0).value,
            m26=reg.register("M26", 0).value,
            m27=reg.register("M27", 0).value,
            mode=self.mode,
            grp=self.supervisor.internal_interrupts,
            last_step_completed=self._last_step_completed,
            guest_dispatch_depth=len(self._active_dispatches),
        )

    # ---------------------------------------------------------- guest dispatch
    def _prepare_dispatch(self, vector, guest_map):
        """Validate a data-only map entry before any supervisor mutation."""
        if guest_map is None:
            return None
        if callable(guest_map) or not isinstance(guest_map, Mapping):
            raise GuestVectorRefused("guest_map must be a data mapping")
        raw = guest_map.get(vector)
        if raw is None:
            raise GuestVectorUnavailable(
                f"no guest map entry for vector 0x{vector:03X}")
        if callable(raw) or not isinstance(raw, GuestVectorEntry):
            raise GuestVectorRefused("guest map entries must be data, not callbacks")
        if raw.status != GUEST_ENTRY_STATUS_INSTALLED:
            raise GuestVectorUnavailable(
                f"vector 0x{vector:03X} has status {raw.status!r}")
        if raw.guest_words_installed is not True:
            raise GuestVectorUnavailable(
                f"vector 0x{vector:03X} has no installed guest words")
        if raw.vector != vector or raw.entry != vector:
            raise GuestVectorRefused("guest entry must equal the vector")
        opcode = raw.opcode
        if vector in (INTERNAL_VECTOR, EXTERNAL_VECTOR):
            if opcode not in (None, 0):
                raise GuestVectorRefused("interrupt vector has no opcode")
        else:
            if type(opcode) is not int:
                raise GuestVectorRefused("extracode entry needs an opcode")
            try:
                if native_extracode_vector(opcode) != vector:
                    raise GuestVectorRefused("opcode/vector mismatch")
            except UnsupportedVector as error:
                raise GuestVectorRefused("opcode has no supervisor vector") from error
        words = _check_words_sha256(
            raw.words, raw.sha256,
            reason=f"installed vector 0x{vector:03X}")
        if raw.return_ij != _expected_return_ij(vector):
            raise GuestVectorRefused("return_ij is not the ABI selector")
        if not isinstance(raw.evidence, str) or not raw.evidence.strip():
            raise GuestVectorRefused("guest entry needs evidence")
        installed = GuestVectorEntry(
            vector=vector,
            opcode=opcode,
            entry=vector,
            words=words,
            sha256=raw.sha256,
            return_ij=raw.return_ij,
            status=GUEST_ENTRY_STATUS_INSTALLED,
            evidence=raw.evidence,
            guest_words_installed=True,
            tape_offsets=tuple(raw.tape_offsets or ()),
            role_unverified=bool(raw.role_unverified),
            dedupe_key=raw.dedupe_key,
        )
        return GuestDispatch(vector=vector, entry=installed)

    def _push_dispatch(self, dispatch):
        if dispatch is None:
            return
        self._active_dispatches.append(dispatch)
        self._record(
            "guest_dispatch", vector=dispatch.vector,
            entry=dispatch.entry.entry, return_ij=dispatch.entry.return_ij,
            sha256=dispatch.entry.sha256, guest_words_installed=True,
            executor=dispatch.executor, host_callback=dispatch.host_callback)

    # ------------------------------------------------------------------ entry
    def enter_extracode(self, opcode, effective_address, return_word, *,
                        guest_map=None):
        """Extracode entry; the effective address is committed only on apply."""
        expected_vector = native_extracode_vector(opcode)
        dispatch = self._prepare_dispatch(expected_vector, guest_map)
        transfer = self.supervisor.enter_extracode(
            opcode, effective_address, return_word)
        if transfer.k != expected_vector:
            raise NativeSupervisorError(
                f"supervisor returned vector {transfer.k:#x}, expected "
                f"{expected_vector:#x}")
        self._push_dispatch(dispatch)
        self._record(
            "enter_extracode", opcode=opcode & 0xFF, vector=transfer.k,
            effective_address=effective_address & MASK15,
            return_word=return_word & MASK15,
            guest_dispatch=None if dispatch is None else dispatch.vector)
        return NativeTransfer(
            transfer.k, transfer.right, transfer.apply_c,
            transfer.extracode_address, guest_dispatch=dispatch)

    def enter_external(self, current_k, *, guest_map=None):
        """C#-compatible external entry at ``0x141``.

        M17.0x400 is evaluated by the native delivery profile, not here: C#
        ``EnterExternal`` has no status gate.
        """
        if type(current_k) is not int or not 0 <= current_k <= MASK15:
            raise ValueError("current K must fit 15 bits")
        dispatch = self._prepare_dispatch(EXTERNAL_VECTOR, guest_map)
        transfer = self.supervisor.enter_external(current_k)
        if transfer.k != EXTERNAL_VECTOR:
            raise NativeSupervisorError(
                f"external entry returned vector {transfer.k:#x}")
        self._push_dispatch(dispatch)
        self._record("enter_external", vector=EXTERNAL_VECTOR, k=current_k,
                     guest_dispatch=None if dispatch is None else dispatch.vector)
        return NativeTransfer(
            transfer.k, transfer.right, transfer.apply_c,
            transfer.extracode_address, guest_dispatch=dispatch)

    def _do_enter_internal(self, signal, return_word, saved_flags, dispatch):
        try:
            transfer = self.supervisor.accept_internal_interrupt(
                signal, return_word, saved_flags)
        except SupervisorHalt:
            self._record("internal_halt", signal=signal,
                         return_word=return_word, saved_flags=saved_flags)
            raise
        if transfer.k != INTERNAL_VECTOR:
            raise NativeSupervisorError(
                f"internal entry returned vector {transfer.k:#x}")
        self._push_dispatch(dispatch)
        self._record(
            "enter_internal", vector=INTERNAL_VECTOR, signal=signal,
            return_word=return_word, saved_flags=saved_flags,
            guest_dispatch=None if dispatch is None else dispatch.vector)
        return NativeTransfer(
            transfer.k, transfer.right, transfer.apply_c,
            transfer.extracode_address, guest_dispatch=dispatch)

    def enter_internal(self, signal, return_word, saved_flags, *,
                       guest_map=None):
        """Internal fault/interrupt entry at ``0x140`` with stop policy."""
        dispatch = self._prepare_dispatch(INTERNAL_VECTOR, guest_map)
        return self._do_enter_internal(signal, return_word, saved_flags,
                                       dispatch)

    def interrupt_failed_step(self, fault, *, guest_map=None):
        """C# ``InterruptFailedStep``: cancel, mark false, enter ``0x140``."""
        description = describe_guest_fault(fault)
        dispatch = self._prepare_dispatch(INTERNAL_VECTOR, guest_map)
        self._last_step_completed = False
        self._record(
            "cancel_instruction_trace", boundary=fault.boundary,
            last_step_completed=False)
        try:
            transfer = self._do_enter_internal(
                description.signal, description.return_word,
                description.saved_flags, dispatch)
        except SupervisorHalt:
            self._record(
                "fault_halt", kind=fault.kind, boundary=fault.boundary,
                signal=description.signal, last_step_completed=False)
            raise
        result = NativeTransfer(
            transfer.k, transfer.right, transfer.apply_c,
            transfer.extracode_address, guest_dispatch=transfer.guest_dispatch,
            fault=description)
        self._record(
            "interrupt_failed_step", kind=fault.kind, boundary=fault.boundary,
            signal=description.signal, return_word=description.return_word,
            saved_flags=description.saved_flags, vector=transfer.k,
            last_step_completed=False)
        return result

    def cancel_instruction(self):
        """C# ``CancelInstruction`` without a supervisor entry."""
        self._last_step_completed = False
        self._record("cancel_instruction", last_step_completed=False)

    def return_from_interrupt(self, instruction_register, *, guest_map=None):
        """Return through the existing selector rule with IJ ABI validation."""
        selector = instruction_register & 7
        if self._active_dispatches:
            expected = self._active_dispatches[-1].entry.return_ij
            if selector != expected:
                raise GuestReturnMismatch(
                    f"IJ selector {selector} does not match dispatch return_ij "
                    f"{expected}")
        transfer = self.supervisor.return_from_interrupt(instruction_register)
        if self._active_dispatches:
            self._active_dispatches.pop()
        self._record(
            "return_from_interrupt", selector=selector,
            k=transfer.k, right=transfer.right, apply_c=transfer.apply_c)
        return NativeTransfer(transfer.k, transfer.right, transfer.apply_c,
                              transfer.extracode_address)

    # --------------------------------------------------------------- applying
    def commit_extracode_address(self, transfer):
        """Commit M14 only; fetch state stays with the caller/machine."""
        if not isinstance(transfer, CpuTransfer):
            raise TypeError("transfer must be a CpuTransfer")
        ea = transfer.extracode_address
        if ea is None:
            raise TransferOwnerConflict(
                "commit_extracode_address requires an extracode transfer")
        if self.mode != EXTRACODE:
            raise TransferOwnerConflict(
                f"extracode_address is invalid in mode {self.mode}")
        if self.machine is not None:
            self.machine.address.set_m(14, ea & MASK15)
        self._record("commit_m14", m14=ea & MASK15)
        return ea & MASK15

    def apply_transfer(self, transfer, *, commit_fetch=True):
        """Apply one transfer to canonical fetch/address cells.

        M14 is written only when the transfer actually carries an extracode
        address.  C# external/internal entry leaves M14 untouched; clearing a
        stale value here would be an invented side effect.
        """
        if not isinstance(transfer, CpuTransfer):
            raise TypeError("transfer must be a CpuTransfer")
        ea = transfer.extracode_address
        if ea is not None:
            self.commit_extracode_address(transfer)
        if commit_fetch and self.machine is not None:
            self.machine.fetch.k = transfer.k & MASK15
            self.machine.fetch.half = 1 if transfer.right else 0
            self.machine.address.apply_c = bool(transfer.apply_c)
        self._record(
            "apply_transfer", k=transfer.k & MASK15,
            right=bool(transfer.right), apply_c=bool(transfer.apply_c),
            m14_committed=None if ea is None else ea & MASK15,
            commit_fetch=bool(commit_fetch))
        return transfer

    # --------------------------------------------------------------- refusals
    def execute_guest(self, *args, **kwargs):
        raise GuestExecutionRefused(
            "native supervisor does not execute guest code; the machine fetch "
            "path must execute the vector")

    def call_host_service(self, *args, **kwargs):
        raise GuestExecutionRefused(
            "native supervisor never calls a hosted extracode/service callback")

    # ----------------------------------------------------------------- report
    def report(self):
        return {
            "profile": PROFILE,
            "supported": list(SUPPORTED),
            "unsupported": list(UNSUPPORTED),
            "timing_status": TIMING_STATUS,
            "hardwareOsBootProven": False,
            "guest_map_schema": GUEST_MAP_SCHEMA,
            "guest_dispatch_requires_installed_words": True,
            "extracted_words_are_installable": False,
            "last_step_completed": self._last_step_completed,
            "guest_dispatch_depth": len(self._active_dispatches),
            "events": [dict(event) for event in self.events],
        }
