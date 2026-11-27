"""Shadow equivalence checks for the one-bank memory subsystem.

This module observes a :class:`memory_subsystem.MemorySubsystem` and compares
its observable behaviour with the fast path of the *same*
:class:`memory_block.MemoryBlock`.  No second storage array, no second
``MemoryBlock`` and no second ``PageMap``/register bank is created: the shadow
is a set of read-only observations plus expectation records.

The fast path is never used to replace a subsystem result.  Reads are observed
through ``MemoryBlock.read_math``/``read_raw`` and compared with what the
subsystem returns.  Writes are never re-issued: a deferred write is checked by
reading its frozen physical target before and after its single grant.

Only logical arbitration ticks are counted.  Overflow and protected accesses
are explicit refusals; a refused request is left with the caller instead of
being queued or retried.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from memory_block import (  # noqa: E402
    MASK15, MASK50, PAGE_WORDS, PAGES, MappingError, MemoryBlock,
)
from memory_refresh import (  # noqa: E402
    READ, REFRESH, WRITE, TIMING_STATUS,
)
from memory_subsystem import (  # noqa: E402
    CPU, DMA, SOURCES, PROTECTED, QUEUE_FULL, STORE_FULL, STATUS_OK,
    UNMODELLED, MemorySubsystem, MemorySubsystemError,
)

EQUIVALENCE_UNMODELLED = UNMODELLED + (
    "A second MemoryBlock or PageMap golden model (deliberately absent)",
    "Write re-execution by the equivalence layer to manufacture a value",
    "Physical-time measurement fields or device passport data",
)


@dataclass(frozen=True)
class _Expectation:
    """What a granted request must do, recorded when it is admitted."""

    request_id: int
    kind: str
    source: str
    address: int
    physical: int
    operand: bool
    raw: int | None


class MemorySubsystemEquivalence:
    """Compare one `MemorySubsystem` with the fast block it already owns.

    Parameters
    ----------
    subsystem:
        An existing subsystem to observe.  When supplied, ``bank`` and
        ``config`` must be omitted: this class never rebinds or replaces memory.
    bank, config, lanes, store_capacity:
        Forwarded to a newly created `MemorySubsystem` when ``subsystem`` is
        omitted.
    """

    def __init__(self, subsystem=None, *, bank=None, config=None, lanes=32,
                 store_capacity=8):
        if subsystem is not None:
            if bank is not None or config is not None:
                raise ValueError(
                    "Pass either subsystem or construction arguments, not both")
            if not isinstance(subsystem, MemorySubsystem):
                raise TypeError("subsystem must be a MemorySubsystem or None")
            self.subsystem = subsystem
        else:
            self.subsystem = MemorySubsystem(
                bank=bank, config=config, lanes=lanes,
                store_capacity=store_capacity)
        self.memory = self.subsystem.memory
        self.mapping = self.subsystem.mapping
        self.registers = self.subsystem.registers
        if not (isinstance(self.memory, MemoryBlock) and
                self.memory.mapping is self.mapping and
                self.memory.registers is self.registers and
                self.mapping.registers is self.registers):
            raise MemorySubsystemError(
                "Memory subsystem must own one MemoryBlock and one bank")

        self._operations = 0
        self._compared = 0
        self._mismatches = []
        self._expectations = {}
        self._completed_ids = set()
        self._published_ids = set()

    # --- read-only fast-path observation hooks -------------------------------
    def _observe_translate(self, address):
        return self.mapping.translate(address)

    def _observe_read_math(self, address, operand=True):
        return self.memory.read_math(address, operand=operand)

    def _observe_read_raw(self, physical_address):
        return self.memory.read_raw(physical_address)

    def _observe_protected(self, page):
        return self.mapping.is_protected(page)

    @staticmethod
    def _outcome_of(call):
        """Return ``(outcome, exception)`` without leaking the exception."""
        try:
            return ("ok", call()), None
        except Exception as exc:  # noqa: BLE001 - refusals are observable data
            return (type(exc).__name__, None), exc

    def _fast_read_outcome(self, address, operand=True):
        return self._outcome_of(
            lambda: self._observe_read_math(address, operand))[0]

    def _fast_write_outcome(self, address, raw):
        def expected():
            self._validate_address(address)
            self._validate_raw(raw)
            if self._observe_protected(address // PAGE_WORDS):
                raise MappingError("Protected page")
            return None

        return self._outcome_of(expected)[0]

    def _fast_write_raw_outcome(self, physical_address, raw):
        def expected():
            self._validate_address(physical_address)
            self._validate_raw(raw)
            return None

        return self._outcome_of(expected)[0]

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

    @staticmethod
    def _validate_operand(operand):
        if type(operand) is not bool:
            raise TypeError("operand must be bool")

    # --- comparison plumbing -------------------------------------------------
    def _begin(self, operation):
        self._operations += 1
        return operation

    @staticmethod
    def _plain(value):
        if isinstance(value, dict):
            return {str(key): MemorySubsystemEquivalence._plain(item)
                    for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [MemorySubsystemEquivalence._plain(item) for item in value]
        if value is None or isinstance(value, (bool, int, str)):
            return value
        if hasattr(value, "__dataclass_fields__"):
            return MemorySubsystemEquivalence._plain(asdict(value))
        return repr(value)

    def _record_mismatch(self, label, expected, actual, **context):
        record = {"operation": label,
                  "tick": self.subsystem.arbiter.now}
        record.update({key: self._plain(value)
                       for key, value in context.items()})
        record["expected"] = self._plain(expected)
        record["actual"] = self._plain(actual)
        record["index"] = len(self._mismatches)
        self._mismatches.append(record)

    def _compare(self, label, expected, actual, **context):
        self._compared += 1
        if expected == actual:
            return True
        self._record_mismatch(label, expected, actual, **context)
        return False

    def _queue_snapshot(self):
        return {
            "pending_requests": self.subsystem.pending_requests,
            "pending_stores": self.subsystem.pending_stores,
            "arbiter_pending": self.subsystem.arbiter.pending_cpu,
        }

    def _compare_pending(self, label, before, request_delta=0,
                         store_delta=0):
        self._compare(label + ".pending_requests",
                      before["pending_requests"] + request_delta,
                      self.subsystem.pending_requests)
        self._compare(label + ".pending_stores",
                      before["pending_stores"] + store_delta,
                      self.subsystem.pending_stores)
        self._compare(label + ".arbiter_pending",
                      before["arbiter_pending"] + request_delta,
                      self.subsystem.arbiter.pending_cpu)

    def _pending_write_values(self):
        return {
            request_id: (expectation.physical,
                         self._observe_read_raw(expectation.physical))
            for request_id, expectation in self._expectations.items()
            if expectation.kind == WRITE
        }

    def _compare_deferred_unchanged(self, label, before):
        for request_id, (physical, old_raw) in before.items():
            self._compare(label, old_raw,
                          self._observe_read_raw(physical),
                          request_id=request_id, physical=physical)

    # --- synchronous CPU-side data path -------------------------------------
    def read(self, address, operand=True):
        """Return the subsystem read result, after comparing it with the block."""
        self._begin("read")
        expected = self._fast_read_outcome(address, operand)
        actual, error = self._outcome_of(
            lambda: self.subsystem.read(address, operand))
        self._compare("read", expected, actual, address=address,
                      operand=operand)
        if error is not None:
            raise error
        return actual[1]

    def write(self, address, raw):
        """Delegate one direct write; publication happens only once."""
        self._begin("write")
        expected = self._fast_write_outcome(address, raw)
        physical = None
        try:
            self._validate_address(address)
            self._validate_raw(raw)
            physical = self._observe_translate(address)
        except Exception:  # noqa: BLE001 - validation is compared below
            physical = None
        actual, error = self._outcome_of(
            lambda: self.subsystem.write(address, raw))
        self._compare("write", expected, actual, address=address, raw=raw)
        if error is not None:
            raise error
        if physical is not None:
            self._compare("write.published", raw,
                          self._observe_read_raw(physical),
                          address=address, physical=physical)

    def read_raw(self, physical_address):
        self._begin("read_raw")
        expected = self._outcome_of(
            lambda: self._observe_read_raw(physical_address))[0]
        actual, error = self._outcome_of(
            lambda: self.subsystem.read_raw(physical_address))
        self._compare("read_raw", expected, actual,
                      physical=physical_address)
        if error is not None:
            raise error
        return actual[1]

    def write_raw(self, physical_address, raw):
        self._begin("write_raw")
        expected = self._fast_write_raw_outcome(physical_address, raw)
        actual, error = self._outcome_of(
            lambda: self.subsystem.write_raw(physical_address, raw))
        self._compare("write_raw", expected, actual,
                      physical=physical_address, raw=raw)
        if error is not None:
            raise error
        self._compare("write_raw.published", raw,
                      self._observe_read_raw(physical_address),
                      physical=physical_address)

    # --- mapping and protection ---------------------------------------------
    def set_page(self, mathematical_page, physical_page):
        self._begin("set_page")
        self.subsystem.set_page(mathematical_page, physical_page)
        address = mathematical_page * PAGE_WORDS
        translated = physical_page * PAGE_WORDS
        self._compare("set_page.translate", translated,
                      self._observe_translate(address),
                      page=mathematical_page, physical=physical_page)
        self._compare("set_page.cell", physical_page,
                      self.registers.register("RP", mathematical_page).value,
                      page=mathematical_page)
        self._compare("set_page.data",
                      self._observe_read_math(address, operand=False),
                      self._observe_read_raw(translated),
                      page=mathematical_page, physical=physical_page)

    def set_protected(self, page, protected=True):
        self._begin("set_protected")
        self.subsystem.set_protected(page, protected)
        expected = bool(protected)
        self._compare("set_protected.mask", expected,
                      self._observe_protected(page), page=page)
        bit = (self.registers.register("RZ").value >> page) & 1
        self._compare("set_protected.cell", int(expected), bit, page=page)
        address = page * PAGE_WORDS
        if expected:
            fast = self._fast_read_outcome(address, True)
            wanted = ("MappingError", None)
        else:
            fast = ("ok", self._observe_read_math(address, True))
            wanted = ("ok", self._observe_read_raw(
                self._observe_translate(address)))
        self._compare("set_protected.fast_read", wanted, fast, page=page)

    # --- request admission ---------------------------------------------------
    def _refusal_reason(self, address, operand, raw, is_write, source=CPU):
        """Derive the refusal using the same fast state as the subsystem."""
        self._validate_address(address)
        self._validate_source(source)
        if is_write:
            self._validate_raw(raw)
        else:
            self._validate_operand(operand)
        if self._observe_protected(address // PAGE_WORDS) and (
                is_write or operand):
            return PROTECTED
        if (self.subsystem.arbiter.pending_cpu >=
                self.subsystem.arbiter.config.queue_capacity):
            return QUEUE_FULL
        if (is_write and self.subsystem.store_buffer.pending >=
                self.subsystem.store_buffer.capacity):
            return STORE_FULL
        return None

    def enqueue_read(self, address, operand=True, source=CPU):
        self._begin("enqueue_read")
        return self._enqueue_read(address, operand, source)

    def _enqueue_read(self, address, operand=True, source=CPU):
        before = self._queue_snapshot()
        reason = None
        error_type = None
        try:
            self._validate_address(address)
            self._validate_operand(operand)
            self._validate_source(source)
            reason = self._refusal_reason(address, operand, None, False,
                                          source)
        except Exception as exc:  # noqa: BLE001 - compared with the subsystem
            error_type = type(exc).__name__
        outcome, error = self._outcome_of(
            lambda: self.subsystem.enqueue_read(address, operand, source))
        request_id = outcome[1]
        if error is not None:
            self._compare("enqueue_read.input", error_type,
                          type(error).__name__, address=address, source=source)
            raise error
        if reason is not None:
            self._compare("enqueue_read.refusal", None, request_id,
                          address=address, source=source, reason=reason)
            refusal = self.subsystem.last_refusal
            self._compare("enqueue_read.refusal_reason", reason,
                          None if refusal is None else refusal["reason"],
                          address=address, source=source)
            self._compare_pending("enqueue_read.refusal", before)
            return None
        self._compare("enqueue_read.accepted", True, request_id is not None,
                      address=address, source=source)
        self._compare_pending("enqueue_read.accepted", before,
                              request_delta=1)
        if request_id is not None:
            physical = self._observe_translate(address)
            self._expectations[request_id] = _Expectation(
                request_id, READ, source, address, physical, operand, None)
        return request_id

    def enqueue_write(self, address, raw, source=CPU):
        self._begin("enqueue_write")
        return self._enqueue_write(address, raw, source)

    def _enqueue_write(self, address, raw, source=CPU):
        before = self._queue_snapshot()
        reason = None
        error_type = None
        physical = None
        old_raw = None
        try:
            self._validate_address(address)
            self._validate_raw(raw)
            self._validate_source(source)
            physical = self._observe_translate(address)
            old_raw = self._observe_read_raw(physical)
            reason = self._refusal_reason(address, True, raw, True, source)
        except Exception as exc:  # noqa: BLE001 - compared with the subsystem
            error_type = type(exc).__name__
        outcome, error = self._outcome_of(
            lambda: self.subsystem.enqueue_write(address, raw, source))
        request_id = outcome[1]
        if error is not None:
            self._compare("enqueue_write.input", error_type,
                          type(error).__name__, address=address, source=source)
            raise error
        if physical is not None:
            self._compare("enqueue_write.deferred", old_raw,
                          self._observe_read_raw(physical),
                          address=address, physical=physical, reason=reason)
        if reason is not None:
            self._compare("enqueue_write.refusal", None, request_id,
                          address=address, source=source, reason=reason)
            refusal = self.subsystem.last_refusal
            self._compare("enqueue_write.refusal_reason", reason,
                          None if refusal is None else refusal["reason"],
                          address=address, source=source)
            self._compare_pending("enqueue_write.refusal", before)
            return None
        self._compare("enqueue_write.accepted", True, request_id is not None,
                      address=address, source=source)
        self._compare_pending("enqueue_write.accepted", before,
                              request_delta=1, store_delta=1)
        if request_id is not None:
            self._expectations[request_id] = _Expectation(
                request_id, WRITE, source, address, physical, True, raw)
        return request_id

    def dma_read(self, address, operand=True):
        self._begin("dma_read")
        return self._enqueue_read(address, operand, DMA)

    def dma_write(self, address, raw):
        self._begin("dma_write")
        return self._enqueue_write(address, raw, DMA)

    # --- logical time -------------------------------------------------------
    def tick(self):
        return self._tick_once()

    def _tick_once(self):
        self._begin("tick")
        before = self.subsystem.report()
        before_grant = self.subsystem.arbiter.last_grant
        before_writes = self._pending_write_values()
        outcome, error = self._outcome_of(self.subsystem.tick)
        completion = outcome[1]
        if error is not None:
            self._record_mismatch("tick.error", "ok",
                                  type(error).__name__)
            raise error
        after = self.subsystem.report()
        after_grant = self.subsystem.arbiter.last_grant

        if completion is not None:
            grant_kind = completion.kind
        elif (after_grant is not before_grant and after_grant is not None and
              after_grant.kind == REFRESH):
            grant_kind = REFRESH
        else:
            grant_kind = None

        self._compare("tick.now", before["now_tick"] + 1, after["now_tick"])
        self._compare("tick.grants",
                      before["grants"] + (1 if grant_kind else 0),
                      after["grants"])
        self._compare("tick.cpu_grants",
                      before["cpu_grants"] + (1 if completion is not None else 0),
                      after["cpu_grants"])
        self._compare("tick.refresh_grants",
                      before["refresh_grants"] + (1 if grant_kind == REFRESH else 0),
                      after["refresh_grants"])
        waiting = (before["pending_requests"] > 0 or
                   before["pending_refresh"])
        stall_delta = int((before["busy"] and waiting) or
                          (grant_kind == REFRESH and
                           before["pending_requests"] > 0))
        self._compare("tick.stalls", before["stalls"] + stall_delta,
                      after["stalls"])
        self._compare("tick.pending_requests",
                      before["pending_requests"] -
                      (1 if completion is not None else 0),
                      after["pending_requests"])
        self._compare("tick.pending_stores",
                      before["pending_stores"] -
                      (1 if completion is not None and
                       completion.kind == WRITE else 0),
                      after["pending_stores"])

        granted_expectation = None
        if completion is not None:
            granted_expectation = self._expectations.pop(
                completion.request_id, None)
            self._completed_ids.add(completion.request_id)
            self._compare("tick.completion.kind",
                          None if granted_expectation is None
                          else granted_expectation.kind,
                          completion.kind, request_id=completion.request_id)
            self._compare("tick.completion.source",
                          None if granted_expectation is None
                          else granted_expectation.source,
                          completion.source, request_id=completion.request_id)
            self._compare("tick.completion.address",
                          None if granted_expectation is None
                          else granted_expectation.address,
                          completion.address, request_id=completion.request_id)
            if granted_expectation is None:
                self._record_mismatch("tick.unknown_completion",
                                      "tracked request", completion.request_id)
            elif granted_expectation.kind == READ:
                expected = self._fast_read_outcome(
                    granted_expectation.address, granted_expectation.operand)
                actual = (("ok", completion.raw)
                          if completion.status == STATUS_OK
                          else ("MappingError", None))
                self._compare("tick.read.outcome", expected, actual,
                              request_id=completion.request_id,
                              address=granted_expectation.address)
                self._compare("tick.read.physical",
                              self._observe_translate(
                                  granted_expectation.address),
                              completion.physical,
                              request_id=completion.request_id)
            else:
                self._compare("tick.write.physical",
                              granted_expectation.physical,
                              completion.physical,
                              request_id=completion.request_id)
                self._compare("tick.write.raw", granted_expectation.raw,
                              completion.raw,
                              request_id=completion.request_id)
                self._compare("tick.write.status", STATUS_OK,
                              completion.status,
                              request_id=completion.request_id)
                if completion.request_id in self._published_ids:
                    self._record_mismatch("tick.write.duplicate",
                                          "first publication",
                                          completion.request_id)
                self._published_ids.add(completion.request_id)
                self._compare("tick.write.published",
                              granted_expectation.raw,
                              self._observe_read_raw(
                                  granted_expectation.physical),
                              request_id=completion.request_id,
                              physical=granted_expectation.physical)

        for request_id, (physical, old_raw) in before_writes.items():
            if (granted_expectation is not None and
                    granted_expectation.kind == WRITE and
                    physical == granted_expectation.physical):
                # Any grant publishes its raw to this physical address. Other
                # pending writes to the same address remain deferred until their
                # own grant, but memory now legitimately holds the granted value.
                expected_after = granted_expectation.raw
            else:
                expected_after = old_raw
            self._compare("tick.deferred", expected_after,
                          self._observe_read_raw(physical),
                          request_id=request_id, physical=physical)

        self._compare("tick.completed_ids", len(self._completed_ids),
                      after["cpu_grants"])
        self._compare("tick.published_ids", len(self._published_ids),
                      after["completed_writes"])
        return completion

    def advance(self, ticks=1):
        self._begin("advance")
        if type(ticks) is not int:
            raise TypeError("ticks must be an integer")
        if ticks < 0:
            raise ValueError("ticks must be non-negative")
        results = []
        for _ in range(ticks):
            completion = self._tick_once()
            if completion is not None:
                results.append(completion)
        return results

    def drain(self, max_ticks=100_000):
        self._begin("drain")
        if type(max_ticks) is not int:
            raise TypeError("max_ticks must be an integer")
        if max_ticks < 0:
            raise ValueError("max_ticks must be non-negative")
        results = []
        executed = 0
        while self.subsystem.pending_requests or self.subsystem.arbiter.busy:
            if executed >= max_ticks:
                raise RuntimeError("Equivalence tick limit exceeded")
            completion = self._tick_once()
            executed += 1
            if completion is not None:
                results.append(completion)
        self._compare("drain.expectations", 0, len(self._expectations))
        return results

    def request_refresh(self):
        self._begin("request_refresh")
        before = self.subsystem.report()
        before_writes = self._pending_write_values()
        expected_new = not self.subsystem.arbiter.refresh.manual_request
        result = self.subsystem.request_refresh()
        after = self.subsystem.report()
        self._compare("request_refresh.result", expected_new, result)
        self._compare("request_refresh.pending", True,
                      after["pending_refresh"])
        self._compare("request_refresh.pending_requests",
                      before["pending_requests"], after["pending_requests"])
        self._compare_deferred_unchanged("request_refresh.deferred",
                                         before_writes)
        return result

    # --- reset --------------------------------------------------------------
    def reset(self):
        self._begin("reset")
        pages = [self._observe_translate(page * PAGE_WORDS)
                 for page in range(PAGES)]
        values = [self._observe_read_raw(address) for address in pages]
        protection = self.mapping.protection
        self.subsystem.reset()
        self._compare("reset.pages", pages,
                      [self._observe_translate(page * PAGE_WORDS)
                       for page in range(PAGES)])
        self._compare("reset.storage", values,
                      [self._observe_read_raw(address) for address in pages])
        self._compare("reset.protection", protection, self.mapping.protection)
        self._compare("reset.pending_requests", 0,
                      self.subsystem.pending_requests)
        self._compare("reset.pending_stores", 0,
                      self.subsystem.pending_stores)
        self._compare("reset.grants", 0, self.subsystem.arbiter.grants)
        self._compare("reset.stalls", 0, self.subsystem.arbiter.stalls)
        self._compare("reset.completions", 0,
                      len(self.subsystem.completions))
        self._expectations.clear()
        self._completed_ids.clear()
        self._published_ids.clear()

    # --- reporting ----------------------------------------------------------
    def assumptions(self):
        return [
            "Exactly one MemorySubsystem, one MemoryBlock and one "
            "RegisterBank are used; no shadow memory or second PageMap exists.",
            "Shadow observations call the same block's fast read/translate/"
            "protection path; the equivalence layer never re-issues a write.",
            "Only logical arbitration ticks are counted; no physical-time or "
            "passport quantity is asserted.",
            "Read results and completions are returned from the subsystem; "
            "the fast-path observation is only compared, never substituted.",
            "CPU and DMA share one FIFO. A full queue, a full store buffer "
            "and a protected access are explicit refusals that leave the "
            "request with the caller.",
            "Deferred writes freeze their physical target at admission and "
            "are published once, on their single grant.",
            "Refresh priority, stalls and grant accounting are compared on "
            "every logical tick against the one arbiter.",
            "Reset clears controller state but retains storage and RZ/RP "
            "cells.",
        ] + list(self.subsystem.assumptions())

    def report(self):
        """JSON-ready counters and every recorded mismatch."""
        base = self.subsystem.report()
        return {
            "scope": ("one MemorySubsystem shadow-compared with the fast "
                      "MemoryBlock it already owns; no second instance"),
            "timing_status": TIMING_STATUS,
            "operations": self._operations,
            "compared": self._compared,
            "grants": base["grants"],
            "cpu_grants": base["cpu_grants"],
            "refresh_grants": base["refresh_grants"],
            "stalls": base["stalls"],
            "mismatches": [dict(record) for record in self._mismatches],
            "mismatch_count": len(self._mismatches),
            "completions": len(self._completed_ids),
            "published_writes": len(self._published_ids),
            "pending_requests": base["pending_requests"],
            "pending_stores": base["pending_stores"],
            "single_memory_instance": self.memory is self.subsystem.memory,
            "single_register_bank": self.registers is self.memory.registers,
            "page_map_shared": self.mapping is self.memory.mapping,
            "assumptions": self.assumptions(),
            "unmodelled": list(EQUIVALENCE_UNMODELLED),
        }


__all__ = ["EQUIVALENCE_UNMODELLED", "MemorySubsystemEquivalence"]
