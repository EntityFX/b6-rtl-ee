"""Explicit NAND grant network for the one-bank memory subsystem.

This module adds a zero-delay, four-state NAND decision graph for CPU/DMA,
refresh and store-buffer publication.  It is an observe/reference twin: the
single canonical `MemorySubsystemEquivalence` (and therefore the single
`MemoryBlock`, `PageMap` and `RegisterBank`) remains the only executor and the
only source of data state.  Every logical tick is evaluated once from the
canonical pre-tick state and compared with the counter deltas produced by that
same tick.  Nothing here publishes a word or substitutes a read result.

All durations are logical arbitration ticks.  No nanosecond value, pinout,
electrical load or chip passport datum is asserted; `timing_status` is
``"unknown"`` and `verified` is always ``False``.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from memory_refresh import READ, REFRESH, TIMING_STATUS, WRITE  # noqa: E402
from memory_subsystem import CPU, DMA  # noqa: E402
from memory_subsystem_equivalence import (  # noqa: E402
    EQUIVALENCE_UNMODELLED, MemorySubsystemEquivalence,
)
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, logic, not1, or2, xor2,
)

SCHEMA = "besm6-memory-arbiter-netlist-v1"
BLOCK = "memory-arbiter"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
PHYSICAL_BITS = 15
RAW_BITS = 50

CONTROL_BITS = (
    "refresh_due", "busy", "requests_waiting", "head_is_write",
    "head_is_dma", "store_pending",
)

OUTPUT_BITS = (
    "grant_refresh", "grant_request", "grant_cpu", "grant_dma",
    "grant_read", "grant_write", "stall", "stall_cpu", "stall_refresh",
    "idle", "store_match", "publish_store",
)

UNMODELLED = (
    "gate delays, setup/hold, skew, fan-out limits and output loading",
    "physical pinout, routing, power and an electrically qualified KR1554LA3 BOM",
    "RAS/CAS/WE, row/column multiplexing and real DRAM refresh circuitry",
    "nanosecond intervals, K565RU5 passport data and temperature limits",
    "bank overlap, row-buffer policy and multi-port concurrency",
    "50-bit data transfer latency and data-ready signalling",
    "DMA bus-ownership handshake, cache coherence and burst protocol",
    "ECC/parity/control-bit handling",
    "anti-starvation policy when the refresh interval is <= its duration",
    "guest handlers, peripheral devices and host-side BlockIo",
    "unused NAND section tie-offs",
    "a second memory array, page map or register bank (deliberately absent)",
)


def build_circuit():
    """Build a fresh acyclic NAND decision graph.

    Inputs are sampled observations of the canonical subsystem at one tick
    boundary.  ``store_addr``/``req_addr`` and ``store_raw``/``req_raw`` feed an
    explicit bitwise NAND equality network; the result gates publication.  No
    input is wired from a gate output of the same graph, so combinational
    feedback cannot be expressed through the construction API.
    """
    c = Circuit("besm6-memory-arbiter-grants")
    refresh_due = c.input("refresh_due")
    busy = c.input("busy")
    waiting = c.input("requests_waiting")
    head_write = c.input("head_is_write")
    head_dma = c.input("head_is_dma")
    store_pending = c.input("store_pending")
    store_addr = c.input_bus("store_addr", PHYSICAL_BITS)
    req_addr = c.input_bus("req_addr", PHYSICAL_BITS)
    store_raw = c.input_bus("store_raw", RAW_BITS)
    req_raw = c.input_bus("req_raw", RAW_BITS)

    not_busy = not1(c, busy)
    not_refresh = not1(c, refresh_due)
    not_dma = not1(c, head_dma)
    not_write = not1(c, head_write)

    # Refresh wins whenever it is due and the single grant port is free.
    grant_refresh = and2(c, refresh_due, not_busy)
    # A CPU/DMA request is granted only when neither busy nor refresh blocks it.
    request_free = and2(c, not_busy, not_refresh)
    grant_request = and2(c, waiting, request_free)
    grant_cpu = and2(c, grant_request, not_dma)
    grant_dma = and2(c, grant_request, head_dma)
    grant_read = and2(c, grant_request, not_write)
    grant_write = and2(c, grant_request, head_write)

    stall_cpu = or2(c, and2(c, busy, waiting), and2(c, refresh_due, waiting))
    stall_refresh = and2(c, busy, refresh_due)
    stall = or2(c, stall_cpu, stall_refresh)
    # An idle tick has neither a grant nor a stall; a stalled tick is not idle.
    idle = not1(c, or2(c, or2(c, grant_refresh, grant_request), stall))

    # Explicit NAND equality of the frozen store entry and the granted write.
    equal = c.one
    for left, right in tuple(zip(store_addr, req_addr)) + tuple(
            zip(store_raw, req_raw)):
        xor = xor2(c, left, right)
        bit_equal = not1(c, xor)
        equal = and2(c, equal, bit_equal)
    store_match = equal

    publish_store = and2(c, and2(c, grant_write, store_pending), store_match)

    c.output("grant_refresh", grant_refresh)
    c.output("grant_request", grant_request)
    c.output("grant_cpu", grant_cpu)
    c.output("grant_dma", grant_dma)
    c.output("grant_read", grant_read)
    c.output("grant_write", grant_write)
    c.output("stall", stall)
    c.output("stall_cpu", stall_cpu)
    c.output("stall_refresh", stall_refresh)
    c.output("idle", idle)
    c.output("store_match", store_match)
    c.output("publish_store", publish_store)
    return c


def _resource_map(circuit):
    raw = circuit.resources()
    return {
        "nand_gates": raw["nand_gates"],
        "packages": raw["quad_nand_packages"],
        "quad_nand_packages": raw["quad_nand_packages"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "unused_nand_sections": raw["unused_nand_sections"],
        "depth": raw["max_logic_depth"],
        "max_logic_depth": raw["max_logic_depth"],
        "max_internal_input_loads": raw["max_internal_input_loads"],
        "scope": ("functional four-NAND package allocation, not an "
                  "electrically qualified BOM"),
    }


def resources():
    """Resource report from a freshly built circuit (KR1554LA3, four sections)."""
    return _resource_map(build_circuit())


def _bit(value, name):
    if value in (0, 1, "0", "1", Logic.ZERO, Logic.ONE):
        return int(logic(value).value)
    raise ValueError(f"{name} must be a binary level")


def control_inputs(refresh_due=0, busy=0, requests_waiting=0,
                   head_is_write=0, head_is_dma=0, store_pending=0,
                   store_physical=0, request_physical=0, store_raw=0,
                   request_raw=0, x_level=None, z_level=None):
    """Build a complete input vector for :func:`build_circuit`.

    ``x_level``/``z_level`` name at most one control input to drive with X/Z;
    they exist so unknown levels can be probed without weakening validation of
    the ordinary binary domain.
    """
    values = {
        "refresh_due": refresh_due,
        "busy": busy,
        "requests_waiting": requests_waiting,
        "head_is_write": head_is_write,
        "head_is_dma": head_is_dma,
        "store_pending": store_pending,
    }
    if x_level is not None and z_level is not None:
        raise ValueError("Use either x_level or z_level, not both")
    if x_level is not None:
        if x_level not in CONTROL_BITS:
            raise ValueError(f"Unknown control input: {x_level!r}")
        values[x_level] = "X"
    if z_level is not None:
        if z_level not in CONTROL_BITS:
            raise ValueError(f"Unknown control input: {z_level!r}")
        values[z_level] = "Z"
    for name in CONTROL_BITS:
        if name not in (x_level, z_level):
            values[name] = _bit(values[name], name)
    values.update(bus_inputs("store_addr", PHYSICAL_BITS, store_physical))
    values.update(bus_inputs("req_addr", PHYSICAL_BITS, request_physical))
    values.update(bus_inputs("store_raw", RAW_BITS, store_raw))
    values.update(bus_inputs("req_raw", RAW_BITS, request_raw))
    return values


def evaluate_control(**kwargs):
    """Evaluate a fresh circuit on one control/bus vector."""
    return build_circuit().evaluate(control_inputs(**kwargs))


def reference_control(refresh_due=0, busy=0, requests_waiting=0,
                      head_is_write=0, head_is_dma=0, store_pending=0,
                      store_physical=0, request_physical=0, store_raw=0,
                      request_raw=0):
    """Pure Python statement of the same grant decision, for vector checking."""
    r = int(refresh_due)
    b = int(busy)
    q = int(requests_waiting)
    w = int(head_is_write)
    d = int(head_is_dma)
    s = int(store_pending)
    match = int(store_physical == request_physical and store_raw == request_raw)
    grant_refresh = int(bool(r and not b))
    grant_request = int(bool(q and not b and not r))
    grant_cpu = grant_request and not d
    grant_dma = grant_request and d
    grant_read = grant_request and not w
    grant_write = grant_request and w
    stall_cpu = int(bool(q and (b or r)))
    stall_refresh = int(bool(b and r))
    return {
        "grant_refresh": grant_refresh,
        "grant_request": grant_request,
        "grant_cpu": int(grant_cpu),
        "grant_dma": int(grant_dma),
        "grant_read": int(grant_read),
        "grant_write": int(grant_write),
        "stall": int(bool(stall_cpu or stall_refresh)),
        "stall_cpu": stall_cpu,
        "stall_refresh": stall_refresh,
        "idle": int(not (grant_refresh or grant_request or
                         stall_cpu or stall_refresh)),
        "store_match": match,
        "publish_store": int(bool(grant_write and s and match)),
    }


def _level(value):
    if value is Logic.ONE:
        return 1
    if value is Logic.ZERO:
        return 0
    return value.name if isinstance(value, Logic) else repr(value)


def _control_view(inputs):
    # Control inputs are already plain ints or "X"/"Z" strings.
    return {name: inputs[name] for name in CONTROL_BITS}


class MemoryArbiterNetlist:
    """Observe one `MemorySubsystemEquivalence` through the NAND grant graph.

    The observer never builds a second memory.  An existing equivalence may be
    injected; otherwise one is created with a single `MemoryBlock`.  Every tick
    is delegated to that equivalence and the NAND outputs are compared with the
    canonical counter deltas afterwards.
    """

    def __init__(self, equivalence=None, *, bank=None, config=None, lanes=32,
                 store_capacity=8):
        if equivalence is not None:
            if not isinstance(equivalence, MemorySubsystemEquivalence):
                raise TypeError("equivalence must be a MemorySubsystemEquivalence")
            if bank is not None or config is not None or lanes != 32 or store_capacity != 8:
                raise ValueError("Pass either equivalence or construction arguments")
            self.eq = equivalence
        else:
            self.eq = MemorySubsystemEquivalence(
                bank=bank, config=config, lanes=lanes,
                store_capacity=store_capacity)
        self.circuit = build_circuit()
        # Aliases only: these objects are owned by the one equivalence/subsystem.
        self.memory = self.eq.memory
        self.mapping = self.eq.mapping
        self.registers = self.eq.registers
        self._compared = 0
        self._mismatches = []
        self.last_inputs = None
        self.last_outputs = None
        self.last_expected = None

    @property
    def subsystem(self):
        return self.eq.subsystem

    @property
    def arbiter(self):
        return self.eq.subsystem.arbiter

    def resources(self):
        return _resource_map(self.circuit)

    # --- read-only state observation ----------------------------------------
    def _before_inputs(self):
        subsystem = self.eq.subsystem
        report = subsystem.report()
        counter = report["refresh"]["counter_ticks"]
        interval = report["refresh"]["interval_ticks"]
        manual = bool(subsystem.arbiter.refresh.manual_request)
        # `MemoryArbiter.tick` advances the refresh counter before deciding.
        refresh_due = int(manual or counter + 1 >= interval)
        busy = int(report["busy"])
        pending = report["pending_requests"]
        # Read-only view of the canonical FIFO head; no shadow queue is kept.
        head = subsystem._meta[0] if pending else None
        store_pending = int(subsystem.pending_stores > 0)
        store_physical, store_raw = (
            subsystem.store_buffer.entries[0] if store_pending else (0, 0))
        request_physical = head.physical if head is not None else 0
        request_raw = head.raw if head is not None and head.kind == WRITE else 0
        inputs = control_inputs(
            refresh_due=refresh_due, busy=busy,
            requests_waiting=int(pending > 0),
            head_is_write=int(head is not None and head.kind == WRITE),
            head_is_dma=int(head is not None and head.source == DMA),
            store_pending=store_pending,
            store_physical=store_physical, request_physical=request_physical,
            store_raw=store_raw, request_raw=request_raw)
        match = int(store_physical == request_physical and
                    store_raw == request_raw)
        return inputs, report, match

    def _record_mismatch(self, label, expected, actual, tick, inputs):
        record = {
            "operation": label,
            "source": "nand",
            "tick": tick,
            "inputs": _control_view(inputs),
            "expected": _level(expected) if isinstance(expected, Logic) else expected,
            "actual": actual,
            "index": len(self._mismatches),
        }
        self._mismatches.append(record)

    def _compare(self, label, expected, actual, tick, inputs):
        self._compared += 1
        if expected == actual:
            return True
        self._record_mismatch(label, expected, actual, tick, inputs)
        return False

    @staticmethod
    def _expected_outputs(before, after, completion, match):
        refresh_delta = after["refresh_grants"] - before["refresh_grants"]
        request_delta = (after["grants"] - before["grants"] -
                         refresh_delta)
        grant_refresh = int(refresh_delta == 1)
        grant_request = int(request_delta == 1)
        stall = int(after["stalls"] - before["stalls"] > 0)
        stall_cpu = int(after["cpu_stalls"] - before["cpu_stalls"] > 0)
        stall_refresh = int(
            after["refresh_stalls"] - before["refresh_stalls"] > 0)
        return {
            "grant_refresh": grant_refresh,
            "grant_request": grant_request,
            "grant_cpu": int(completion is not None and completion.source == CPU),
            "grant_dma": int(completion is not None and completion.source == DMA),
            "grant_read": int(completion is not None and completion.kind == READ),
            "grant_write": int(completion is not None and completion.kind == WRITE),
            "stall": stall,
            "stall_cpu": stall_cpu,
            "stall_refresh": stall_refresh,
            "idle": int(not (grant_refresh or grant_request or stall)),
            "store_match": match,
            "publish_store": int(after["completed_writes"] -
                                 before["completed_writes"] == 1),
        }

    # --- delegated canonical operations -------------------------------------
    def read(self, address, operand=True):
        return self.eq.read(address, operand)

    def write(self, address, raw):
        return self.eq.write(address, raw)

    def read_raw(self, physical_address):
        return self.eq.read_raw(physical_address)

    def write_raw(self, physical_address, raw):
        return self.eq.write_raw(physical_address, raw)

    def set_page(self, mathematical_page, physical_page):
        return self.eq.set_page(mathematical_page, physical_page)

    def set_protected(self, page, protected=True):
        return self.eq.set_protected(page, protected)

    def enqueue_read(self, address, operand=True, source=CPU):
        return self.eq.enqueue_read(address, operand=operand, source=source)

    def enqueue_write(self, address, raw, source=CPU):
        return self.eq.enqueue_write(address, raw, source=source)

    def dma_read(self, address, operand=True):
        return self.eq.dma_read(address, operand=operand)

    def dma_write(self, address, raw):
        return self.eq.dma_write(address, raw)

    def request_refresh(self):
        return self.eq.request_refresh()

    def reset(self):
        return self.eq.reset()

    # --- instrumented logical time ------------------------------------------
    def tick(self):
        inputs, before, match = self._before_inputs()
        outputs = self.circuit.evaluate(inputs)
        completion = self.eq.tick()
        after = self.eq.subsystem.report()
        expected = self._expected_outputs(before, after, completion, match)
        self.last_inputs = inputs
        self.last_outputs = outputs
        self.last_expected = expected
        tick = before["now_tick"]
        for name in OUTPUT_BITS:
            self._compare("tick." + name, expected[name],
                          _level(outputs[name]), tick, inputs)
        return completion

    def step(self):
        return self.tick()

    def advance(self, ticks=1):
        if type(ticks) is not int:
            raise TypeError("ticks must be an integer")
        if ticks < 0:
            raise ValueError("ticks must be non-negative")
        return [completion for _ in range(ticks)
                if (completion := self.tick()) is not None]

    def drain(self, max_ticks=100_000):
        if type(max_ticks) is not int:
            raise TypeError("max_ticks must be an integer")
        if max_ticks < 0:
            raise ValueError("max_ticks must be non-negative")
        results = []
        executed = 0
        while self.eq.subsystem.pending_requests or self.eq.subsystem.arbiter.busy:
            if executed >= max_ticks:
                raise RuntimeError("Netlist tick limit exceeded")
            completion = self.tick()
            executed += 1
            if completion is not None:
                results.append(completion)
        return results

    # --- reporting -----------------------------------------------------------
    def report(self):
        eq_report = self.eq.report()
        mismatches = [dict(record) for record in self._mismatches]
        for item in eq_report["mismatches"]:
            record = dict(item)
            record["equivalence_index"] = record.get("index")
            record["operation"] = "equivalence." + str(record["operation"])
            record["source"] = "equivalence"
            record["index"] = len(mismatches)
            mismatches.append(record)
        assumptions = [
            "Exactly one MemorySubsystemEquivalence, one MemorySubsystem, one "
            "MemoryBlock, one PageMap and one RegisterBank exist; this netlist "
            "is observe/reference only.",
            "Inputs are read-only observations at a tick boundary; the refresh "
            "due input includes the canonical counter increment made by tick().",
            "CPU and DMA share one FIFO; the head source/kind and the frozen "
            "store entry are observed from the canonical containers, never copied.",
            "Publication requires a write grant, a pending store and NAND "
            "equality of the frozen physical address and raw word with the head request.",
            "Only logical arbitration ticks are compared; no physical-time or "
            "passport quantity is asserted.",
            "Direct reads/writes/remap/protection/refusal/reset comparisons come "
            "from MemorySubsystemEquivalence; this module adds grant, stall and "
            "publication comparisons on every tick.",
            "Reset clears controller state but retains storage and RZ/RP cells; "
            "audit counters and recorded mismatches are retained.",
        ] + [str(item) for item in self.eq.assumptions()]
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "timing_status": TIMING_STATUS,
            "verified": False,
            "compared": self._compared + eq_report["compared"],
            "nand_compared": self._compared,
            "equivalence_compared": eq_report["compared"],
            "mismatches": mismatches,
            "mismatch_count": len(mismatches),
            "nand_mismatch_count": len(self._mismatches),
            "resources": self.resources(),
            "assumptions": assumptions,
            "unmodelled": list(UNMODELLED) + list(eq_report["unmodelled"]),
            "operations": eq_report["operations"],
            "grants": eq_report["grants"],
            "stalls": eq_report["stalls"],
            "published_writes": eq_report["published_writes"],
            "pending_requests": eq_report["pending_requests"],
            "pending_stores": eq_report["pending_stores"],
            "single_memory_instance": (
                self.memory is self.eq.subsystem.memory and
                not hasattr(self, "shadow_memory")),
            "single_register_bank": (
                self.registers is self.memory.registers is
                self.mapping.registers),
            "page_map_shared": self.mapping is self.memory.mapping,
        }


__all__ = [
    "SCHEMA", "BLOCK", "PART", "SECTIONS_PER_PACKAGE", "CONTROL_BITS",
    "OUTPUT_BITS", "UNMODELLED", "build_circuit", "resources",
    "control_inputs", "evaluate_control", "reference_control",
    "MemoryArbiterNetlist",
]
