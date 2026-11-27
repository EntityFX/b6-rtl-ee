"""One logical 32K x 50 memory subsystem: storage, mapping, arbitration, DMA.

This module composes existing owners instead of duplicating them:

* `memory_block.MemoryBlock` is the single data store;
* `memory_block.PageMap` (its RZ/RP cells) is the only mapping/protection
  state, and those cells live in the one `RegisterBank` supplied or owned by
  `MemoryBlock`;
* `memory_block.StoreBuffer` holds deferred writes and freezes their physical
  target at admission;
* `memory_refresh.MemoryArbiter` supplies the logical tick clock, the shared
  request FIFO and periodic/manual refresh with refresh priority.

No second memory array and no second page map are created.  CPU and DMA
requests share the arbiter FIFO, so a grant cannot silently reorder or drop a
request.  Queue overflow, deferred-store overflow and protected access are
explicit refusals: a refused request is not inserted into any queue.

Reads are translated and protection-checked when they are granted.  Writes are
translated at admission and their physical target is frozen in the store
buffer, so a later RP/RZ change can neither redirect nor cancel an accepted
write.  All intervals are logical arbitration ticks, never nanoseconds;
`timing_status` is therefore ``"unknown"``.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from memory_block import (  # noqa: E402
    MASK15, MASK50, PAGE_WORDS, PAGES, MappingError, MemoryBlock, StoreBuffer,
)
from memory_refresh import (  # noqa: E402
    READ, REFRESH, TIMING_STATUS, WORDS, WORD_BITS, WRITE,
    MemoryArbiter,
)

CPU = "cpu"
DMA = "dma"
SOURCES = (CPU, DMA)

STATUS_OK = "ok"
STATUS_PROTECTED = "protected"

QUEUE_FULL = "queue_full"
STORE_FULL = "store_full"
PROTECTED = "protected"

UNMODELLED = (
    "RAS/CAS/WE and row/column address multiplexing",
    "nanosecond/electrical timing and K565RU5 passport values",
    "datasheet refresh row count, interval and temperature limits",
    "bank-level overlap, row-buffer policy and multi-port concurrency",
    "50-bit data path transfer latency and data-ready signalling",
    "DMA burst protocol, bus-ownership handshake and cache coherence",
    "ECC/parity/control-bit handling",
    "pinout and electrical BOM",
    "anti-starvation policy when refresh interval <= refresh duration",
)


class MemorySubsystemError(RuntimeError):
    """Internal inconsistency between the arbiter queue and subsystem metadata."""


@dataclass(frozen=True)
class MemoryRequest:
    """A request accepted into the unified CPU/DMA FIFO."""
    request_id: int
    kind: str
    source: str
    address: int
    physical: int
    operand: bool
    raw: int | None


@dataclass(frozen=True)
class Completion:
    """Data result of one read or write grant."""
    request_id: int
    kind: str
    source: str
    address: int
    physical: int
    status: str
    raw: int | None
    start_tick: int
    done_tick: int


class MemorySubsystem:
    """Shared storage, page map, store buffer and CPU/DMA/refresh arbitration.

    Parameters
    ----------
    memory:
        Existing `MemoryBlock` to use.  When supplied, `bank` must be omitted:
        the subsystem never rebinds a memory block to another register bank.
    bank:
        `RegisterBank` for a newly created `MemoryBlock`.  RZ/RP cells are
        allocated there exactly once by that block.
    lanes:
        Data-lane geometry of a newly created `MemoryBlock`.
    config:
        `MemoryArbiterConfig` with logical-tick assumptions.
    store_capacity:
        Capacity of the deferred-write store buffer.
    """

    def __init__(self, memory=None, bank=None, lanes=32, config=None,
                 store_capacity=8):
        if memory is not None and bank is not None:
            raise ValueError("Pass either memory or bank, not both")
        if memory is not None:
            if not isinstance(memory, MemoryBlock):
                raise TypeError("memory must be a MemoryBlock or None")
            self.memory = memory
        else:
            if type(lanes) is not int:
                raise TypeError("lanes must be an integer")
            self.memory = MemoryBlock(lanes=lanes, bank=bank)
        self.mapping = self.memory.mapping
        self.registers = self.memory.registers
        if self.mapping.registers is not self.registers:
            raise MemorySubsystemError("PageMap does not share the memory bank")
        self.arbiter = MemoryArbiter(config)
        if type(store_capacity) is not int:
            raise TypeError("store_capacity must be an integer")
        self.store_buffer = StoreBuffer(capacity=store_capacity)

        self._meta = []
        self._next_id = 0
        self._completions = []
        self._by_id = {}
        self._last_completion = None
        self._last_refusal = None

        self.accepted = 0
        self.completed = 0
        self.completed_reads = 0
        self.completed_writes = 0
        self.completed_cpu = 0
        self.completed_dma = 0
        self.refused = {QUEUE_FULL: 0, STORE_FULL: 0, PROTECTED: 0}
        self.refused_protected_reads = 0
        self.refused_protected_writes = 0
        self.late_protected_reads = 0

    # --- identification / convenience views --------------------------------
    @property
    def registers_shared(self):
        return self.registers is self.mapping.registers

    @property
    def pending_requests(self):
        return len(self._meta)

    @property
    def pending_stores(self):
        return self.store_buffer.pending

    @property
    def last_completion(self):
        return self._last_completion

    @property
    def last_refusal(self):
        return None if self._last_refusal is None else dict(self._last_refusal)

    @property
    def completions(self):
        return tuple(self._completions)

    # --- page map access ----------------------------------------------------
    @property
    def pages(self):
        return self.mapping.pages

    @property
    def protection(self):
        return self.mapping.protection

    def set_page(self, mathematical_page, physical_page):
        self.mapping.set_page(mathematical_page, physical_page)

    def set_protected(self, page, protected=True):
        self.mapping.set_protected(page, protected)

    # --- synchronous CPU-side data path ------------------------------------
    def read(self, address, operand=True):
        """Read through the current page map; raise `MappingError` if protected."""
        self._validate_address(address)
        if type(operand) is not bool:
            raise TypeError("operand must be bool")
        return self.memory.read_math(address, operand=operand)

    def write(self, address, raw):
        """Write through the current page map; raise `MappingError` if protected."""
        self._validate_address(address)
        self._validate_raw(raw)
        self.memory.write_math(address, raw)

    def read_raw(self, physical_address):
        self._validate_address(physical_address)
        return self.memory.read_raw(physical_address)

    def write_raw(self, physical_address, raw):
        self._validate_address(physical_address)
        self._validate_raw(raw)
        self.memory.write_raw(physical_address, raw)

    # --- admission of CPU/DMA requests -------------------------------------
    def enqueue_read(self, address, operand=True, source=CPU):
        """Queue a CPU or DMA read; return its id or ``None`` on refusal.

        Protected operand reads and a full FIFO are refused without inserting
        anything.  Instruction fetches may set ``operand=False`` to bypass RZ.
        """
        self._validate_address(address)
        self._validate_source(source)
        if type(operand) is not bool:
            raise TypeError("operand must be bool")
        page = address // PAGE_WORDS
        if operand and self.mapping.is_protected(page):
            return self._refuse(READ, address, source, PROTECTED)
        if self._queue_is_full():
            return self._refuse(READ, address, source, QUEUE_FULL)
        if not self.arbiter.enqueue_read(address):
            return self._refuse(READ, address, source, QUEUE_FULL)
        request = self._accept(READ, source, address, operand, None)
        return request.request_id

    def enqueue_write(self, address, raw, source=CPU):
        """Queue a deferred CPU or DMA write; return its id or ``None``.

        The physical target is frozen now.  Protection is checked now, so an
        accepted write is later published even if RZ/RP changes while it waits.
        """
        self._validate_address(address)
        self._validate_raw(raw)
        self._validate_source(source)
        page = address // PAGE_WORDS
        if self.mapping.is_protected(page):
            return self._refuse(WRITE, address, source, PROTECTED)
        if self._queue_is_full():
            return self._refuse(WRITE, address, source, QUEUE_FULL)
        if self.store_buffer.pending >= self.store_buffer.capacity:
            return self._refuse(WRITE, address, source, STORE_FULL)
        physical = self.mapping.translate(address)
        if not self.store_buffer.enqueue(physical, raw):
            return self._refuse(WRITE, address, source, STORE_FULL)
        if not self.arbiter.enqueue_write(address):
            # Defensive rollback: no accepted write may remain without a grant.
            self.store_buffer.entries.pop()
            return self._refuse(WRITE, address, source, QUEUE_FULL)
        request = self._accept(WRITE, source, address, True, raw, physical)
        return request.request_id

    def dma_read(self, address, operand=True):
        return self.enqueue_read(address, operand=operand, source=DMA)

    def dma_write(self, address, raw):
        return self.enqueue_write(address, raw, source=DMA)

    # --- logical time -------------------------------------------------------
    def tick(self):
        """Advance one logical tick.

        Returns a `Completion` for a CPU/DMA grant, or ``None`` when the tick
        was idle or granted to refresh.  Refresh priority is that of the
        underlying `MemoryArbiter`: refresh wins whenever it is due.
        """
        grant = self.arbiter.tick()
        if grant is None or grant.kind == REFRESH:
            return None
        if not self._meta:
            raise MemorySubsystemError(
                "arbiter granted a request with no subsystem metadata")
        request = self._meta[0]
        if request.kind != grant.kind or request.address != grant.address:
            raise MemorySubsystemError(
                "arbiter grant does not match the recorded request")
        self._meta.pop(0)
        if request.kind == READ:
            completion = self._complete_read(request, grant)
        else:
            completion = self._complete_write(request, grant)
        self._record(completion)
        return completion

    def step(self):
        return self.tick()

    def advance(self, ticks=1):
        """Run `ticks` logical ticks and return the completions seen."""
        if type(ticks) is not int:
            raise TypeError("ticks must be an integer")
        if ticks < 0:
            raise ValueError("ticks must be non-negative")
        results = []
        for _ in range(ticks):
            completion = self.tick()
            if completion is not None:
                results.append(completion)
        return results

    def drain(self, max_ticks=100_000):
        """Tick until no request is queued and no grant remains busy.

        A refresh that merely becomes due at the end is left pending, matching
        `MemoryArbiter.drain`.
        """
        if type(max_ticks) is not int:
            raise TypeError("max_ticks must be an integer")
        if max_ticks < 0:
            raise ValueError("max_ticks must be non-negative")
        results = []
        executed = 0
        while self._meta or self.arbiter.busy:
            if executed >= max_ticks:
                raise RuntimeError("Memory subsystem tick limit exceeded")
            completion = self.tick()
            executed += 1
            if completion is not None:
                results.append(completion)
        return results

    def completion(self, request_id):
        """Return the recorded completion for an id, or ``None``."""
        if type(request_id) is not int:
            raise TypeError("request_id must be an integer")
        return self._by_id.get(request_id)

    def request_refresh(self):
        """Force a logical refresh request; False if one was already pending."""
        return self.arbiter.request_refresh()

    # --- reset --------------------------------------------------------------
    def reset(self):
        """Clear queues, buffer, completions and counters.

        Storage contents and RZ/RP mapping are retained: this is a controller
        reset, not a destructive memory clear.
        """
        self.arbiter.reset()
        self.store_buffer.clear()
        del self._meta[:]
        self._completions.clear()
        self._by_id.clear()
        self._next_id = 0
        self._last_completion = None
        self._last_refusal = None
        self.accepted = 0
        self.completed = 0
        self.completed_reads = 0
        self.completed_writes = 0
        self.completed_cpu = 0
        self.completed_dma = 0
        self.refused = {QUEUE_FULL: 0, STORE_FULL: 0, PROTECTED: 0}
        self.refused_protected_reads = 0
        self.refused_protected_writes = 0
        self.late_protected_reads = 0

    # --- reporting ----------------------------------------------------------
    def assumptions(self):
        return [
            "All intervals and durations are logical arbitration ticks, not "
            "nanoseconds; no K565RU5 passport timing is asserted.",
            "There is exactly one MemoryBlock storage instance and exactly one "
            "RegisterBank holding RZ and RP[0..31].",
            "Page translation and protection use PageMap; this subsystem keeps "
            "no second copy of the page assignment or protection mask.",
            "CPU and DMA requests share one FIFO. Within that FIFO order is "
            "preserved; refresh is granted before either master when due.",
            "Reads are translated and protection-checked at grant time.",
            "Writes are translated, protection-checked and stored in the "
            "deferred store buffer at admission; the physical target is frozen "
            "and published only when the write is granted.",
            "A full request FIFO, a full store buffer and a protected access "
            "are explicit refusals. A refused request is never partially "
            "queued, so the caller keeps ownership of it.",
            "Addresses accepted here are 15-bit mathematical addresses; no "
            "modulo wrap or invented word width is applied.",
            "Reset clears controller state but retains storage contents and "
            "the RZ/RP mapping.",
        ] + list(self.arbiter.config.assumptions())

    def report(self):
        """JSON-ready state, counters, protection view and explicit limits."""
        arb = self.arbiter.report()
        pending_cpu = sum(1 for request in self._meta if request.source == CPU)
        pending_dma = sum(1 for request in self._meta if request.source == DMA)
        pending_reads = sum(1 for request in self._meta if request.kind == READ)
        pending_writes = sum(1 for request in self._meta if request.kind == WRITE)
        protected_pages = [page for page in range(PAGES)
                           if self.mapping.is_protected(page)]
        geometry = self.memory.storage.geometry
        return {
            "scope": ("one logical 32Kx50 memory: storage, page map, store "
                      "buffer and CPU/DMA/refresh arbitration; no timing"),
            "timing_status": TIMING_STATUS,
            "memory": {
                "class": type(self.memory).__name__,
                "words": WORDS,
                "word_bits": WORD_BITS,
                "lanes": geometry.lanes,
                "single_instance": True,
                "registers_shared_with_page_map": self.registers_shared,
            },
            "parameters": arb["parameters"],
            "now_tick": arb["now_tick"],
            "busy": arb["busy"],
            "busy_until_tick": arb["busy_until_tick"],
            "pending": arb["pending"],
            "pending_requests": len(self._meta),
            "pending_cpu": pending_cpu,
            "pending_dma": pending_dma,
            "pending_reads": pending_reads,
            "pending_writes": pending_writes,
            "pending_refresh": arb["refresh_pending"],
            "pending_stores": self.store_buffer.pending,
            "grants": arb["grants"],
            "cpu_grants": arb["cpu_grants"],
            "dma_grants": self.completed_dma,
            "read_grants": arb["read_grants"],
            "write_grants": arb["write_grants"],
            "refresh_grants": arb["refresh_grants"],
            "accepted": self.accepted,
            "completed": self.completed,
            "completed_reads": self.completed_reads,
            "completed_writes": self.completed_writes,
            "completed_cpu": self.completed_cpu,
            "completed_dma": self.completed_dma,
            "stalls": arb["stalls"],
            "cpu_stalls": arb["cpu_stalls"],
            "refresh_stalls": arb["refresh_stalls"],
            "refused": dict(self.refused),
            "protection": {
                "mask": self.mapping.protection,
                "protected_pages": protected_pages,
                "refused_reads": self.refused_protected_reads,
                "refused_writes": self.refused_protected_writes,
                "refused_total": self.refused[PROTECTED],
                "late_protected_reads": self.late_protected_reads,
                "policy": ("operand reads are checked at admission and at "
                           "grant; writes are checked at admission and freeze "
                           "their physical target"),
            },
            "refresh": arb["refresh"],
            "last_grant": arb["last_grant"],
            "last_completion": (None if self._last_completion is None
                                else asdict(self._last_completion)),
            "last_refusal": self.last_refusal,
            "assumptions": self.assumptions(),
            "unmodelled": list(UNMODELLED),
        }

    # --- internals ----------------------------------------------------------
    @staticmethod
    def _validate_address(address):
        if type(address) is not int:
            raise TypeError("Address must be an integer")
        if not 0 <= address <= MASK15:
            raise ValueError(f"Address must be in 0..{MASK15}")

    @staticmethod
    def _validate_raw(raw):
        if type(raw) is not int:
            raise TypeError("Raw word must be an integer")
        if not 0 <= raw <= MASK50:
            raise ValueError("Raw word must fit 50 bits")

    @staticmethod
    def _validate_source(source):
        if source not in SOURCES:
            raise ValueError(f"Unknown request source: {source!r}")

    def _queue_is_full(self):
        return self.arbiter.pending_cpu >= self.arbiter.config.queue_capacity

    def _refuse(self, kind, address, source, reason):
        self.refused[reason] += 1
        if reason == PROTECTED:
            if kind == READ:
                self.refused_protected_reads += 1
            else:
                self.refused_protected_writes += 1
        self._last_refusal = {
            "kind": kind,
            "address": address,
            "source": source,
            "reason": reason,
            "tick": self.arbiter.now,
        }
        return None

    def _accept(self, kind, source, address, operand, raw, physical=None):
        self._next_id += 1
        if physical is None:
            physical = self.mapping.translate(address)
        request = MemoryRequest(self._next_id, kind, source, address,
                                physical, operand, raw)
        self._meta.append(request)
        self.accepted += 1
        return request

    def _complete_read(self, request, grant):
        page = request.address // PAGE_WORDS
        physical = self.mapping.translate(request.address)
        if request.operand and self.mapping.is_protected(page):
            self.late_protected_reads += 1
            status, raw = STATUS_PROTECTED, None
        else:
            status, raw = STATUS_OK, self.memory.read_raw(physical)
        return Completion(request.request_id, request.kind, request.source,
                          request.address, physical, status, raw,
                          grant.start_tick, grant.done_tick)

    def _complete_write(self, request, grant):
        committed = self.store_buffer.commit_next(self.memory)
        if committed is None:
            raise MemorySubsystemError(
                "write grant without a deferred store")
        physical, raw = committed
        if physical != request.physical or raw != request.raw:
            raise MemorySubsystemError(
                "deferred store does not match the granted request")
        return Completion(request.request_id, request.kind, request.source,
                          request.address, physical, STATUS_OK, raw,
                          grant.start_tick, grant.done_tick)

    def _record(self, completion):
        self._completions.append(completion)
        self._by_id[completion.request_id] = completion
        self._last_completion = completion
        self.completed += 1
        if completion.kind == READ:
            self.completed_reads += 1
        else:
            self.completed_writes += 1
        if completion.source == CPU:
            self.completed_cpu += 1
        else:
            self.completed_dma += 1


__all__ = [
    "CPU", "DMA", "SOURCES", "STATUS_OK", "STATUS_PROTECTED",
    "QUEUE_FULL", "STORE_FULL", "PROTECTED", "UNMODELLED",
    "MemorySubsystemError", "MemoryRequest", "Completion", "MemorySubsystem",
]
