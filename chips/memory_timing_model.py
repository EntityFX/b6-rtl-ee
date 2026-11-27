"""Checkable RAS/CAS/refresh/arbitration phase contract for 32K x 50 memory.

This is a phase-level contract layer, not a second data owner and not a
replacement for `memory_refresh.MemoryArbiter`.  The canonical arbiter owns the
request FIFO, the refresh counter and grant priority.  This module owns only
the phase state of the transaction that has just been granted:

    idle -> ras -> cas -> data -> precharge -> idle

Refresh uses the explicitly tagged RAS-only variant:

    idle -> ras -> precharge -> idle

A grant is permission to start a phase sequence; it publishes no word, performs
no page translation and touches no RP/RZ/BRZ/BRS cell.  A caller may inject the
canonical arbiter so the layer observes the real scheduler; without injection a
private arbiter is created for standalone contract tests.

All intervals are logical grant ticks or phase-edge ordinals.  Every
nanosecond field is ``None`` until a primary K565RU5 passport is available;
secondary/user-accepted AC fragments are never imported here.
`timing_status` is therefore ``"unknown"`` and `verified` is always ``False``.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from memory_refresh import (  # noqa: E402
    READ, REFRESH, WRITE, MemoryArbiter, MemoryArbiterConfig,
)

SCHEMA = "besm6-memory-timing-contract-v1"
TIMING_STATUS = "unknown"
VERIFIED = False

WORDS = 32768
WORD_BITS = 50
MASK15 = WORDS - 1
BANKS = 8
ROWS_PER_BANK = 64
ROW_WORDS = 64

PHASES = ("idle", "ras", "cas", "data", "precharge")
ACCESS_SEQUENCE = ("ras", "cas", "data", "precharge")
REFRESH_SEQUENCE = ("ras", "precharge")
SOURCES = ("cpu", "dma")
KINDS = (READ, WRITE)
ADDRESS_DOMAINS = ("physical",)

NS_FIELDS = (
    "tras_ns", "trp_ns", "trcd_ns", "tcas_ns", "trc_ns", "trac_ns",
    "tasr_ns", "trah_ns", "tasc_ns", "tcah_ns", "twr_ns",
    "clock_period_ns", "refresh_period_ns",
)

EVENTS = (
    "request", "refresh_request", "grant", "refresh_grant", "ras", "cas",
    "data", "precharge", "complete", "refresh_complete", "stall",
    "refresh_stall", "idle", "queue_full", "domain_conflict",
    "arbitration_conflict", "setup_conflict", "hold_conflict",
    "data_window_conflict", "phase_conflict", "overlap_conflict",
    "address_update", "data_driven", "reset_abort",
)

ASSUMPTIONS = (
    "Logical geometry is 8 banks x 64 refresh rows x 64 words = 32768 words. "
    "It matches the C# GetBank=address&7 rule and MemoryArbiterConfig; it is "
    "not a K565RU5 passport row geometry.",
    "The 128-vs-256 refresh-row conflict is not resolved here; refresh row "
    "numbers are scheduler tags, not chip row addresses.",
    "Grant ticks are arbiter boundaries. Phase edges are ordinal steps. "
    "Neither is a nanosecond interval or a clock frequency.",
    "Refresh is RAS-only at this layer. Full RAS/CAS AC, WE pulse, page mode "
    "and temperature limits are absent.",
    "Setup/hold checks are ordering-only: changes inside ras->cas or "
    "cas->data windows are conflicts; numeric setup_ns/hold_ns remain None.",
    "CPU and DMA share the canonical FIFO. DMA carries a physical address and "
    "a source label; this layer does no RP/RZ translation and no buffer bypass.",
    "A conflict event and an explicit diagnostic replace silent no-ops. "
    "Capability refusals are recorded as events and returned to the caller.",
    "The injected arbiter, when present, is the only request/refresh owner; "
    "this module never reads or writes a memory word.",
)

UNMODELLED = (
    "full RAS/CAS/WE passport AC and per-speed-grade electrical limits",
    "numeric setup/hold/recovery/removal and pin capacitance or fan-out",
    "K565RU5 row-count conflict resolution and RU5-specific page mode",
    "clock frequency, gate delays and electrical timing closure",
    "physical pinout, board routing and an electrically qualified BOM",
    "50-bit data transfer, parity/control-bit policy and data-ready latency",
    "BRZ/BRS publication, RP/RZ translation and guest handler semantics",
    "DMA bus ownership, burst protocol and multi-port bank overlap",
    "differential comparison with C# MramReadTiming numeric intervals",
)

BLOCKERS = (
    "primary K565RU5 passport/TU with table 2.13 RU5 columns and citations",
    "resolution of 128 vs 256 refresh rows from a primary source",
    "primary setup/hold/recovery/removal values and test conditions",
    "verified RAS/CAS/WE polarity, pinout and operating grade selection",
    "verified K155LA3/K155TM2 delays and fanout for electrical closure",
    "hardware boot proof and guest-side memory handler execution",
)


class MemoryTimingDiagnostic(RuntimeError):
    """An unsupported or conflicting phase/arbitration action."""

    def __init__(self, event):
        self.event = event
        super().__init__(f"{event.name}: {event.detail}")


@dataclass(frozen=True)
class MemoryTimingConfig:
    """Explicit assumptions; every nanosecond field must stay ``None``."""
    banks: int = BANKS
    rows_per_bank: int = ROWS_PER_BANK
    row_words: int = ROW_WORDS
    refresh_interval_ticks: int = 64
    queue_capacity: int = 16
    tras_ns: object = None
    trp_ns: object = None
    trcd_ns: object = None
    tcas_ns: object = None
    trc_ns: object = None
    trac_ns: object = None
    tasr_ns: object = None
    trah_ns: object = None
    tasc_ns: object = None
    tcah_ns: object = None
    twr_ns: object = None
    clock_period_ns: object = None
    refresh_period_ns: object = None

    def __post_init__(self):
        for name in ("banks", "rows_per_bank", "row_words",
                     "refresh_interval_ticks", "queue_capacity"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if (self.banks, self.rows_per_bank, self.row_words) != (
                BANKS, ROWS_PER_BANK, ROW_WORDS):
            raise ValueError("phase contract is wired for 8 x 64 x 64")
        if self.banks * self.rows_per_bank * self.row_words != WORDS:
            raise ValueError("geometry must cover exactly 32768 words")
        for name in NS_FIELDS:
            if getattr(self, name) is not None:
                raise ValueError(
                    f"{name} needs a primary passport; secondary values are refused")

    def arbiter_config(self):
        """Canonical logical arbiter config; durations are grant ticks."""
        return MemoryArbiterConfig(
            banks=self.banks,
            rows_per_bank=self.rows_per_bank,
            refresh_interval_ticks=self.refresh_interval_ticks,
            refresh_duration_ticks=1,
            cpu_duration_ticks=1,
            queue_capacity=self.queue_capacity,
        )

    def passport_values(self):
        return {name: None for name in NS_FIELDS}


@dataclass(frozen=True)
class TimingEvent:
    seq: int
    step: int
    name: str
    phase: str
    source: str | None
    kind: str | None
    request_id: int | None
    bank: int | None
    row: int | None
    address: int | None
    detail: str


@dataclass(frozen=True)
class _SourceTag:
    request_id: int
    kind: str
    address: int
    source: str


@dataclass
class _Transaction:
    request_id: int | None
    source: str
    kind: str
    address: int | None
    bank: int
    row: int
    sequence: tuple[str, ...]
    phase: str = "idle"
    cursor: int = 0
    row_frozen: bool = False
    column_frozen: bool = False


def bank_of(physical_address):
    """C#-compatible bank decode; no wrap and no passport claim."""
    if type(physical_address) is not int or not 0 <= physical_address <= MASK15:
        raise ValueError("Physical address must fit 15 bits")
    return physical_address & (BANKS - 1)


def row_of(physical_address):
    """Logical 64-word row tag; explicitly not a chip row address."""
    if type(physical_address) is not int or not 0 <= physical_address <= MASK15:
        raise ValueError("Physical address must fit 15 bits")
    return physical_address // (BANKS * ROW_WORDS)


class MemoryTimingModel:
    """Phase contract over one canonical CPU/DMA/refresh grant port."""

    def __init__(self, config=None, arbiter=None):
        if arbiter is not None and not isinstance(arbiter, MemoryArbiter):
            raise TypeError("arbiter must be a memory_refresh.MemoryArbiter")
        if arbiter is not None and config is None:
            config = MemoryTimingConfig(
                refresh_interval_ticks=arbiter.config.refresh_interval_ticks,
                queue_capacity=arbiter.config.queue_capacity)
        if config is None:
            config = MemoryTimingConfig()
        if not isinstance(config, MemoryTimingConfig):
            raise TypeError("config must be a MemoryTimingConfig")
        if arbiter is None:
            arbiter = MemoryArbiter(config.arbiter_config())
        elif (arbiter.config.banks, arbiter.config.rows_per_bank,
              arbiter.config.refresh_interval_ticks,
              arbiter.config.queue_capacity) != (
                  config.banks, config.rows_per_bank,
                  config.refresh_interval_ticks, config.queue_capacity):
            raise ValueError("arbiter configuration does not match the contract")
        self.config = config
        self.arbiter = arbiter
        self.events = []
        self._tags = deque()
        self._completed = set()
        self._next_request = 0
        self._seq = 0
        self.phase_step = 0
        self.active = None
        self.cpu_grants = 0
        self.refresh_grants = 0

    # --------------------------------------------------------------- events
    def _emit(self, name, *, phase="idle", source=None, kind=None,
              request_id=None, bank=None, row=None, address=None, detail=""):
        if name not in EVENTS:
            raise ValueError(f"Unknown event: {name!r}")
        self._seq += 1
        event = TimingEvent(
            seq=self._seq, step=self.phase_step, name=name, phase=phase,
            source=source, kind=kind, request_id=request_id, bank=bank,
            row=row, address=address, detail=detail)
        self.events.append(event)
        return event

    def _diagnose(self, name, *, detail, **fields):
        return MemoryTimingDiagnostic(
            self._emit(name, detail=detail, **fields))

    # ------------------------------------------------------------ admission
    def submit(self, source, kind, address, *, address_domain="physical"):
        """Accept a CPU/DMA request into the canonical FIFO."""
        if source not in SOURCES:
            raise ValueError(f"Unknown source: {source!r}")
        if kind not in KINDS:
            raise ValueError(f"Unknown request kind: {kind!r}")
        if address_domain not in ADDRESS_DOMAINS:
            raise self._diagnose(
                "domain_conflict", detail=f"unsupported domain {address_domain!r}")
        if type(address) is not int or not 0 <= address <= MASK15:
            raise self._diagnose(
                "domain_conflict", detail="address outside the 15-bit physical domain")
        accepted = self.arbiter.enqueue(kind, address)
        if not accepted:
            self._emit("queue_full", source=source, kind=kind, address=address,
                       detail="canonical FIFO refused the request")
            return None
        self._next_request += 1
        request_id = self._next_request
        self._tags.append(_SourceTag(request_id, kind, address, source))
        self._emit("request", source=source, kind=kind, request_id=request_id,
                   address=address, bank=bank_of(address), row=row_of(address),
                   detail="address_domain=physical")
        if self.active is not None:
            self._emit("overlap_conflict", source=source, kind=kind,
                       request_id=request_id, address=address,
                       detail="queued; no grant until the active phase completes")
        return request_id

    def request_refresh(self):
        """Make a refresh due now; coalesced requests are recorded."""
        newly = self.arbiter.request_refresh()
        self._emit("refresh_request", source="refresh", kind=REFRESH,
                   detail="accepted" if newly else "coalesced")
        return newly

    def probe_grant(self, source):
        """Grant probe: no scheduler mutation, explicit audit diagnostics."""
        if source not in SOURCES + ("refresh",):
            raise ValueError(f"Unknown source: {source!r}")
        if self.active is not None:
            name = "refresh_stall" if source == "refresh" else "overlap_conflict"
            self._emit(name, source=source, phase=self.active.phase,
                       detail="active phase blocks a new grant")
            return False
        due = self.arbiter.refresh.due
        if source != "refresh" and due:
            self._emit("arbitration_conflict", source=source,
                       detail="refresh is due; CPU/DMA grant is refused")
            return False
        if source == "refresh":
            return bool(due and not self.arbiter.busy)
        return bool(not self.arbiter.busy and self.arbiter.pending_cpu)

    # ------------------------------------------------------------ phase time
    def step(self):
        """Advance one arbiter grant tick or one phase edge."""
        self.phase_step += 1
        if self.active is not None:
            return self._advance_phase()
        before = self.arbiter.report()
        grant = self.arbiter.tick()
        after = self.arbiter.report()
        if grant is None:
            if after["refresh_stalls"] > before["refresh_stalls"]:
                name = "refresh_stall"
                detail = "refresh due while the grant port is busy"
            elif after["cpu_stalls"] > before["cpu_stalls"]:
                name = "stall"
                detail = "request waiting while the grant port is busy"
            else:
                name = "idle"
                detail = "grant tick without a request"
            return self._emit(name, detail=detail)
        if grant.kind == REFRESH:
            self.active = _Transaction(
                request_id=None, source="refresh", kind=REFRESH,
                address=None, bank=grant.bank, row=grant.row,
                sequence=REFRESH_SEQUENCE)
            self.refresh_grants += 1
            return self._emit(
                "refresh_grant", source="refresh", kind=REFRESH,
                bank=grant.bank, row=grant.row,
                detail="ras-only; no cas or data phase")
        if not self._tags:
            raise self._diagnose(
                "arbitration_conflict", detail="canonical grant has no source label")
        tag = self._tags[0]
        if (tag.kind, tag.address) != (grant.kind, grant.address):
            raise self._diagnose(
                "arbitration_conflict", detail="source label diverged from FIFO head")
        self._tags.popleft()
        self.active = _Transaction(
            request_id=tag.request_id, source=tag.source, kind=grant.kind,
            address=grant.address, bank=bank_of(grant.address),
            row=row_of(grant.address), sequence=ACCESS_SEQUENCE)
        self.cpu_grants += 1
        return self._emit(
            "grant", source=tag.source, kind=grant.kind,
            request_id=tag.request_id, address=grant.address,
            bank=self.active.bank, row=self.active.row,
            detail=f"source={tag.source};address_domain=physical")

    def _advance_phase(self):
        transaction = self.active
        if transaction.cursor == len(transaction.sequence):
            done = ("refresh_complete" if transaction.kind == REFRESH
                    else "complete")
            if transaction.request_id is not None:
                self._completed.add(transaction.request_id)
            event = self._emit(
                done, phase="idle", source=transaction.source,
                kind=transaction.kind, request_id=transaction.request_id,
                bank=transaction.bank, row=transaction.row,
                address=transaction.address, detail="phase sequence finished")
            self.active = None
            return event
        phase = transaction.sequence[transaction.cursor]
        transaction.cursor += 1
        transaction.phase = phase
        if phase == "ras":
            transaction.row_frozen = True
        elif phase == "cas":
            transaction.column_frozen = True
        return self._emit(
            phase, phase=phase, source=transaction.source,
            kind=transaction.kind, request_id=transaction.request_id,
            bank=transaction.bank, row=transaction.row,
            address=transaction.address, detail="ordering-only; no ns asserted")

    def advance(self, steps=1):
        """Return every event emitted by ``steps`` calls to :meth:`step`."""
        if type(steps) is not int or steps < 0:
            raise ValueError("steps must be a non-negative integer")
        result = []
        for _ in range(steps):
            before = len(self.events)
            self.step()
            result.extend(self.events[before:])
        return result

    # -------------------------------------------------- explicit diagnostics
    def set_address(self, request_id, address, *, field):
        """Change a latched address field with ordering-only checks."""
        if field not in ("row", "column", "full"):
            raise ValueError("field must be row, column or full")
        if self.active is None or self.active.request_id != request_id:
            raise self._diagnose(
                "overlap_conflict", request_id=request_id,
                detail="no matching active transaction")
        if type(address) is not int or not 0 <= address <= MASK15:
            raise self._diagnose(
                "domain_conflict", request_id=request_id,
                detail="address outside the 15-bit physical domain")
        transaction = self.active
        row_held = field in ("row", "full") and transaction.row_frozen
        column_held = field in ("column", "full") and transaction.column_frozen
        if row_held or column_held:
            held = "row" if row_held else "column"
            raise self._diagnose(
                "hold_conflict", phase=transaction.phase,
                source=transaction.source, kind=transaction.kind,
                request_id=request_id, bank=transaction.bank,
                row=transaction.row, address=address,
                detail=f"{held} address changed after its strobe; hold_ns=None")
        transaction.address = address
        return self._emit(
            "address_update", phase=transaction.phase,
            source=transaction.source, kind=transaction.kind,
            request_id=request_id, address=address,
            detail=f"{field};ordering-only;setup_ns=None,hold_ns=None")

    def force_phase(self, request_id, phase):
        """Diagnostic probe: a mismatched phase request is a conflict."""
        if phase not in PHASES:
            raise ValueError(f"Unknown phase: {phase!r}")
        if self.active is None:
            expected = "idle"
        elif self.active.cursor < len(self.active.sequence):
            expected = self.active.sequence[self.active.cursor]
        else:
            expected = "idle"
        if self.active is None or self.active.request_id != request_id:
            raise self._diagnose(
                "overlap_conflict", request_id=request_id, phase=phase,
                detail="no matching active transaction")
        if phase != expected:
            raise self._diagnose(
                "phase_conflict", phase=phase, request_id=request_id,
                source=self.active.source, kind=self.active.kind,
                detail=f"expected {expected}, got {phase}")
        return self.step()

    def drive_data(self, request_id):
        """Mark the data window; no value is stored in this layer."""
        if (self.active is None or self.active.request_id != request_id
                or self.active.phase != "data"
                or self.active.kind != WRITE):
            phase = "idle" if self.active is None else self.active.phase
            raise self._diagnose(
                "data_window_conflict", phase=phase, request_id=request_id,
                detail="data may only be driven in a write data phase")
        return self._emit(
            "data_driven", phase="data", source=self.active.source,
            kind=WRITE, request_id=request_id, bank=self.active.bank,
            row=self.active.row, address=self.active.address,
            detail="window marker only; word not stored")

    # ---------------------------------------------------------- observation
    def snapshot(self):
        """Model-only DataReady/BankAvailable view; no C# ns comparison."""
        active = self.active
        phase = "idle" if active is None else active.phase
        return {
            "phase_step": self.phase_step,
            "phase": phase,
            "data_ready": bool(active is not None and phase == "data"),
            "bank_available": active is None,
            "kind": None if active is None else active.kind,
            "source": None if active is None else active.source,
            "reference": "model-only; C# ns values not compared",
        }

    def can_publish(self, request_id):
        """Write publication gate opens only after full precharge completion."""
        return self.active is None and request_id in self._completed

    def reset(self):
        """Abort an active phase, clear scheduler state, retain the audit."""
        if self.active is not None:
            self._emit(
                "reset_abort", phase=self.active.phase,
                source=self.active.source, kind=self.active.kind,
                request_id=self.active.request_id, bank=self.active.bank,
                row=self.active.row, address=self.active.address,
                detail="active phase aborted before completion")
        self.arbiter.reset()
        self._tags.clear()
        self._completed.clear()
        self.active = None
        self.cpu_grants = 0
        self.refresh_grants = 0

    def report(self):
        arbiter = self.arbiter.report()
        active = None if self.active is None else {
            "request_id": self.active.request_id,
            "source": self.active.source,
            "kind": self.active.kind,
            "address": self.active.address,
            "bank": self.active.bank,
            "row": self.active.row,
            "phase": self.active.phase,
            "next_phase": (
                None if self.active.cursor >= len(self.active.sequence)
                else self.active.sequence[self.active.cursor]),
        }
        return {
            "schema": SCHEMA,
            "block": "memory RAS/CAS/refresh timing contract",
            "timing_status": TIMING_STATUS,
            "verified": VERIFIED,
            "passport_values": self.config.passport_values(),
            "clock_period_ns": None,
            "refresh_period_ns": None,
            "pinout_status": "not-asserted",
            "phase_sequences": {
                "access": list(ACCESS_SEQUENCE),
                "refresh_ras_only": list(REFRESH_SEQUENCE),
            },
            "geometry": {
                "banks": self.config.banks,
                "rows_per_bank": self.config.rows_per_bank,
                "row_words": self.config.row_words,
                "words": WORDS,
                "word_bits": WORD_BITS,
            },
            "checks": {
                "setup_hold": "ordering-only; numeric values unknown",
                "electrical": "not asserted",
                "data_owner": "external; this layer stores no word",
            },
            "state": {
                "phase_step": self.phase_step,
                "active": active,
                "pending_cpu": len(self._tags),
                "cpu_grants": self.cpu_grants,
                "refresh_grants": self.refresh_grants,
                "completed_requests": sorted(self._completed),
                "event_count": len(self.events),
            },
            "arbiter": arbiter,
            "events": [asdict(event) for event in self.events],
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "blockers": list(BLOCKERS),
        }


__all__ = [
    "SCHEMA", "TIMING_STATUS", "VERIFIED", "PHASES", "ACCESS_SEQUENCE",
    "REFRESH_SEQUENCE", "NS_FIELDS", "EVENTS", "ASSUMPTIONS", "UNMODELLED",
    "BLOCKERS", "MemoryTimingConfig", "TimingEvent", "MemoryTimingDiagnostic",
    "MemoryTimingModel", "bank_of", "row_of",
]
