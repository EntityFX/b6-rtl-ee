"""Explicit NAND observe/reference network for refresh and request grants.

This module adds a zero-delay, four-state NAND decision graph around the
canonical `memory_refresh.MemoryArbiter`:

* an 8-bit refresh counter is compared against the configured interval in NAND
  logic (the default interval is 64 logical ticks);
* the 9-bit round-robin refresh index is explicitly split into 3 bank bits and
  6 row bits (8 banks x 64 rows = 512 refresh rows);
* refresh wins over every queued request, and a DMA-labelled head wins over a
  CPU-labelled head in the NAND grant network;
* a grant is only a logical tick permission. No word, data-ready event or
  RAS/CAS pulse is produced here.

`MemoryBlock` remains the single owner of all data. This module creates no
memory block, no register bank and no second copy of a word: even the DMA
information is only a source label attached to a request that the canonical
FIFO has already accepted. All comparisons run against a private canonical
arbiter; a caller's instance, register bank and configuration are never
mutated.

All intervals and durations are logical arbitration ticks. No nanosecond
value, pinout or K565RU5 passport datum is asserted; `timing_status` is
``"unknown"`` and `verified` is always ``False``.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from memory_refresh import (  # noqa: E402
    DEFAULT_BANKS, DEFAULT_CPU_DURATION_TICKS, DEFAULT_QUEUE_CAPACITY,
    DEFAULT_REFRESH_DURATION_TICKS, DEFAULT_REFRESH_INTERVAL_TICKS,
    DEFAULT_ROWS_PER_BANK, READ, REFRESH, TIMING_STATUS, WORDS, WRITE,
    MemoryArbiter, MemoryArbiterConfig,
)
from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, logic, mux2, not1, or2, xor2,
)

SCHEMA = "besm6-memory-refresh-netlist-v1"
BLOCK = "memory refresh and request arbitration"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4

CPU = "cpu"
DMA = "dma"
SOURCES = (CPU, DMA)

COUNTER_BITS = 8
BANK_BITS = 3
ROW_BITS = 6
INDEX_BITS = BANK_BITS + ROW_BITS
MAX_COUNTER = (1 << COUNTER_BITS) - 1

CONTROL_BITS = (
    "manual_request", "busy", "requests_waiting",
    "head_is_write", "head_is_dma",
)
DECISION_BITS = (
    "refresh_due", "interval_reached", "grant_refresh", "grant_request",
    "grant_cpu", "grant_dma", "grant_read", "grant_write",
    "stall", "stall_cpu", "stall_refresh", "idle",
)
OUTPUT_BITS = (
    DECISION_BITS
    + tuple(f"grant_bank{i}" for i in range(BANK_BITS))
    + tuple(f"grant_row{i}" for i in range(ROW_BITS))
    + tuple(f"next_bank{i}" for i in range(BANK_BITS))
    + tuple(f"next_row{i}" for i in range(ROW_BITS))
)

ASSUMPTIONS = (
    "Logical geometry is 8 banks x 64 refresh rows = 512 rows of 64 words; "
    "it is a project assumption of MemoryArbiterConfig, not a chip passport.",
    "Refresh is due every 64 logical ticks and occupies the whole grant port "
    "for 2 ticks; one CPU read or write occupies 1 logical tick.",
    "A refresh counter of at least the configured interval makes refresh due. "
    "The circuit compares an 8-bit observed counter with an 8-bit interval; "
    "larger intervals are an explicit unsupported vector, never silently "
    "truncated.",
    "Refresh has priority over every request. Among requests the NAND graph "
    "selects a DMA-labelled head before a CPU-labelled head.",
    "The canonical MemoryArbiter has one FIFO and no DMA port, so DMA is only "
    "a source label on the canonical head. A later DMA request cannot overtake "
    "an earlier CPU request; neither kind nor address is copied into a second "
    "queue.",
    "The public grant is only permission to start at a logical tick. It "
    "carries no word, data-ready latency, RAS/CAS sequence or electrical "
    "event.",
    "MemoryBlock remains the single owner of data. This observer creates no "
    "memory block, no register bank and no second word copy.",
    "Before each tick the NAND inputs are read-only observations of a private "
    "canonical arbiter, including the counter increment that tick() performs.",
    "Expected grant/stall outputs are derived from canonical counter deltas "
    "after the same tick; mismatches are recorded, never patched away.",
    "Source labels are checked against canonical FIFO head kind/address. A "
    "divergence raises instead of guessing a label.",
    "Reset clears the private arbiter and its source labels; audit counters "
    "and recorded mismatches are retained for inspection.",
    "KR1554LA3 is the functional four-section NAND package used for the count; "
    "no pinout, gate delay, setup/hold or fan-out is claimed.",
)

UNMODELLED = (
    "RAS/CAS/WE and row/column address multiplexing of K565RU5",
    "K565RU5 passport data, nanosecond intervals and temperature limits",
    "gate delays, setup/hold, skew, fan-out limits and output loading",
    "physical pinout, routing, power and an electrically qualified BOM",
    "DMA bus ownership, bursts and DMA priority over an earlier FIFO entry",
    "bank overlap, row-buffer policy and multi-port concurrency",
    "50-bit data path transfer and data-ready signalling",
    "ECC/parity/control-bit handling",
    "anti-starvation policy when the refresh interval is <= its duration",
    "unused NAND section tie-offs",
    "a second memory array, register bank, page map or store buffer",
)


def _at_least(c, left, right):
    """NAND comparison ``left >= right`` for equal-width wire tuples."""
    if len(left) != len(right) or not left:
        raise ValueError("Comparison buses must have equal positive width")
    less = c.zero
    equal_prefix = c.one
    for left_bit, right_bit in reversed(tuple(zip(left, right))):
        bit_less = and2(c, not1(c, left_bit), right_bit)
        less = or2(c, less, and2(c, equal_prefix, bit_less))
        xor = xor2(c, left_bit, right_bit)
        equal_prefix = and2(c, equal_prefix, not1(c, xor))
    return not1(c, less)


def build_circuit():
    """Build a fresh acyclic NAND decision graph for one logical tick.

    Every gate reads only circuit inputs or an earlier gate output, so
    combinational feedback cannot be expressed through the construction API.
    Bank/row buses are gated by the grant decision; no storage element is
    present.
    """
    c = Circuit("besm6-memory-refresh-grants")
    manual_request = c.input("manual_request")
    busy = c.input("busy")
    waiting = c.input("requests_waiting")
    head_write = c.input("head_is_write")
    head_dma = c.input("head_is_dma")
    counter = c.input_bus("refresh_counter", COUNTER_BITS)
    interval = c.input_bus("interval", COUNTER_BITS)
    refresh_index = c.input_bus("refresh_index", INDEX_BITS)
    head_bank = c.input_bus("head_bank", BANK_BITS)
    head_row = c.input_bus("head_row", ROW_BITS)

    interval_reached = _at_least(c, counter, interval)
    refresh_due = or2(c, manual_request, interval_reached)

    not_busy = not1(c, busy)
    not_due = not1(c, refresh_due)
    # Refresh suppresses every request; a DMA head suppresses a CPU grant.
    grant_refresh = and2(c, refresh_due, not_busy)
    request_free = and2(c, not_busy, not_due)
    grant_request = and2(c, waiting, request_free)
    not_dma = not1(c, head_dma)
    grant_dma = and2(c, grant_request, head_dma)
    grant_cpu = and2(c, grant_request, not_dma)
    not_write = not1(c, head_write)
    grant_read = and2(c, grant_request, not_write)
    grant_write = and2(c, grant_request, head_write)

    stall_cpu = or2(c, and2(c, busy, waiting), and2(c, refresh_due, waiting))
    stall_refresh = and2(c, busy, refresh_due)
    stall = or2(c, stall_cpu, stall_refresh)
    idle = not1(c, or2(c, or2(c, grant_refresh, grant_request), stall))

    # Index layout: bits 0..5 are the row, bits 6..8 are the bank.
    refresh_bank = refresh_index[ROW_BITS:INDEX_BITS]
    refresh_row = refresh_index[:ROW_BITS]
    # mux2(select, a, b) selects b when select=1 and a when select=0.
    selected_bank = tuple(
        mux2(c, grant_refresh, c.zero, bank) for bank in refresh_bank)
    selected_row = tuple(
        mux2(c, grant_refresh, c.zero, row) for row in refresh_row)
    target_bank = tuple(
        mux2(c, grant_request, selected, head)
        for head, selected in zip(head_bank, selected_bank))
    target_row = tuple(
        mux2(c, grant_request, selected, head)
        for head, selected in zip(head_row, selected_row))

    c.output("refresh_due", refresh_due)
    c.output("interval_reached", interval_reached)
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
    c.output_bus("grant_bank", target_bank)
    c.output_bus("grant_row", target_row)
    c.output_bus("next_bank", refresh_bank)
    c.output_bus("next_row", refresh_row)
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
    if isinstance(value, Logic) and value in (Logic.ZERO, Logic.ONE):
        return int(logic(value).value)
    if type(value) in (int, bool) and value in (0, 1):
        return int(value)
    if type(value) is str and value in ("0", "1"):
        return int(value)
    raise ValueError(f"{name} must be a binary 0/1 level")


def _bus(value, prefix, width, name):
    if type(value) is not int or not 0 <= value < (1 << width):
        raise ValueError(f"{name} must fit {width} bits")
    return bus_inputs(prefix, width, value)


def control_inputs(manual_request=0, busy=0, requests_waiting=0,
                   head_is_write=0, head_is_dma=0, refresh_counter=0,
                   interval=DEFAULT_REFRESH_INTERVAL_TICKS, refresh_index=0,
                   head_bank=0, head_row=0, x_level=None, z_level=None):
    """Build a complete input vector for :func:`build_circuit`.

    ``x_level``/``z_level`` name at most one control input to drive with X/Z;
    they exist so unknown levels can be probed without weakening validation of
    the ordinary binary domain.
    """
    values = {
        "manual_request": manual_request,
        "busy": busy,
        "requests_waiting": requests_waiting,
        "head_is_write": head_is_write,
        "head_is_dma": head_is_dma,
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
    values.update(_bus(refresh_counter, "refresh_counter", COUNTER_BITS,
                       "refresh_counter"))
    values.update(_bus(interval, "interval", COUNTER_BITS, "interval"))
    values.update(_bus(refresh_index, "refresh_index", INDEX_BITS,
                       "refresh_index"))
    values.update(_bus(head_bank, "head_bank", BANK_BITS, "head_bank"))
    values.update(_bus(head_row, "head_row", ROW_BITS, "head_row"))
    return values


def evaluate_control(**kwargs):
    """Evaluate a fresh circuit on one control/bus vector."""
    return build_circuit().evaluate(control_inputs(**kwargs))


def reference_control(manual_request=0, busy=0, requests_waiting=0,
                      head_is_write=0, head_is_dma=0, refresh_counter=0,
                      interval=DEFAULT_REFRESH_INTERVAL_TICKS, refresh_index=0,
                      head_bank=0, head_row=0):
    """Pure Python statement of the same grant decision, for vector checking."""
    values = control_inputs(
        manual_request=manual_request, busy=busy,
        requests_waiting=requests_waiting, head_is_write=head_is_write,
        head_is_dma=head_is_dma, refresh_counter=refresh_counter,
        interval=interval, refresh_index=refresh_index,
        head_bank=head_bank, head_row=head_row)
    r = values["manual_request"] or refresh_counter >= interval
    b = values["busy"]
    q = values["requests_waiting"]
    w = values["head_is_write"]
    dma = values["head_is_dma"]
    grant_refresh = int(bool(r and not b))
    grant_request = int(bool(q and not b and not r))
    stall_cpu = int(bool(q and (b or r)))
    stall_refresh = int(bool(b and r))
    stall = int(bool(stall_cpu or stall_refresh))
    expected = {
        "refresh_due": int(r),
        "interval_reached": int(refresh_counter >= interval),
        "grant_refresh": grant_refresh,
        "grant_request": grant_request,
        "grant_cpu": int(bool(grant_request and not dma)),
        "grant_dma": int(bool(grant_request and dma)),
        "grant_read": int(bool(grant_request and not w)),
        "grant_write": int(bool(grant_request and w)),
        "stall": stall,
        "stall_cpu": stall_cpu,
        "stall_refresh": stall_refresh,
        "idle": int(not (grant_refresh or grant_request or stall)),
    }
    target = (None if not (grant_refresh or grant_request)
              else _SelectedTarget(refresh_index, head_bank, head_row,
                                   bool(grant_refresh)))
    for i in range(BANK_BITS):
        expected[f"grant_bank{i}"] = ((target.bank >> i) & 1) if target else 0
    for i in range(ROW_BITS):
        expected[f"grant_row{i}"] = ((target.row >> i) & 1) if target else 0
    for i in range(BANK_BITS):
        expected[f"next_bank{i}"] = (refresh_index >> (ROW_BITS + i)) & 1
    for i in range(ROW_BITS):
        expected[f"next_row{i}"] = (refresh_index >> i) & 1
    return expected


@dataclass(frozen=True)
class _SelectedTarget:
    """Bank/row selected by the grant network for a pure Python vector."""

    refresh_index: int
    head_bank: int
    head_row: int
    is_refresh: bool

    @property
    def bank(self):
        return ((self.refresh_index >> ROW_BITS) if self.is_refresh
                else self.head_bank)

    @property
    def row(self):
        return ((self.refresh_index & ((1 << ROW_BITS) - 1))
                if self.is_refresh else self.head_row)


def _level(value):
    if value is Logic.ONE:
        return 1
    if value is Logic.ZERO:
        return 0
    return value.name if isinstance(value, Logic) else repr(value)


@dataclass(frozen=True)
class _SourceTag:
    """Metadata only: kind/address/source of a canonical FIFO entry."""

    kind: str
    address: int
    source: str


class MemoryRefreshNetlist:
    """Observe a private canonical arbiter through the NAND grant graph.

    No external arbiter, bank or memory block is borrowed. Every tick is
    delegated to one private `MemoryArbiter`; the circuit output is compared
    with the counter deltas of that same tick.
    """

    def __init__(self, config=None):
        if config is None:
            config = MemoryArbiterConfig()
        elif not isinstance(config, MemoryArbiterConfig):
            raise TypeError("config must be MemoryArbiterConfig or None")
        if config.refresh_interval_ticks > MAX_COUNTER:
            raise ValueError("refresh_interval_ticks exceeds the 8-bit circuit")
        if (config.banks, config.rows_per_bank) != (DEFAULT_BANKS,
                                                   DEFAULT_ROWS_PER_BANK):
            raise ValueError("the circuit is wired for 8 banks x 64 rows")
        self.config = config
        # Private canonical instance: the caller owns no part of this state.
        self.arbiter = MemoryArbiter(config)
        self.circuit = build_circuit()
        self._sources = deque()
        self._compared = 0
        self._mismatches = []
        self._ticks = 0
        self._grants = 0
        self.last_inputs = None
        self.last_outputs = None
        self.last_expected = None
        self._counter = 0

    # --- admission through the canonical FIFO only ---------------------------
    def enqueue(self, kind, address, source=CPU):
        if source not in SOURCES:
            raise ValueError(f"Unknown request source: {source!r}")
        accepted = self.arbiter.enqueue(kind, address)
        if accepted:
            self._sources.append(_SourceTag(kind, address, source))
        return accepted

    def enqueue_read(self, address, source=CPU):
        return self.enqueue(READ, address, source=source)

    def enqueue_write(self, address, source=CPU):
        return self.enqueue(WRITE, address, source=source)

    def request_refresh(self):
        return self.arbiter.request_refresh()

    def locate(self, address):
        return self.arbiter.locate(address)

    def reset(self):
        """Reset the private arbiter and its labels; retain audit records."""
        self.arbiter.reset()
        self._sources.clear()

    def resources(self):
        return _resource_map(self.circuit)

    # --- observation and comparison -----------------------------------------
    def _check_source_tags(self, pending):
        if len(self._sources) != pending:
            raise RuntimeError(
                "source labels diverged from the canonical FIFO: "
                f"{len(self._sources)} labels vs {pending} requests")
        if not pending:
            return None
        kind, address = self.arbiter._queue[0]  # read-only FIFO head
        tag = self._sources[0]
        if (tag.kind, tag.address) != (kind, address):
            raise RuntimeError("source label does not match the FIFO head")
        return tag

    def _before_inputs(self):
        """Read-only observations at the tick boundary, before canonical tick."""
        report = self.arbiter.report()
        pending = report["pending_cpu"]
        tag = self._check_source_tags(pending)
        head = self.arbiter._queue[0] if pending else None  # read-only
        counter = report["refresh"]["counter_ticks"] + 1
        if counter > MAX_COUNTER:
            raise RuntimeError("observed refresh counter exceeds the circuit")
        head_bank, head_row = (self.arbiter.locate(head[1]) if head
                               else (0, 0))
        self._counter = counter  # observed post-increment value, not stored state
        inputs = control_inputs(
            manual_request=int(bool(self.arbiter.refresh.manual_request)),
            busy=int(report["busy"]),
            requests_waiting=int(pending > 0),
            head_is_write=int(head is not None and head[0] == WRITE),
            head_is_dma=int(tag is not None and tag.source == DMA),
            refresh_counter=counter,
            interval=self.config.refresh_interval_ticks,
            refresh_index=report["refresh_index"],
            head_bank=head_bank, head_row=head_row)
        return inputs, report, tag

    @staticmethod
    def _expected_outputs(before, after, tag, inputs, counter, interval):
        refresh_delta = after["refresh_grants"] - before["refresh_grants"]
        cpu_delta = after["cpu_grants"] - before["cpu_grants"]
        grant_refresh = int(refresh_delta == 1)
        grant_request = int(cpu_delta == 1)
        stall = int(after["stalls"] - before["stalls"] > 0)
        stall_cpu = int(after["cpu_stalls"] - before["cpu_stalls"] > 0)
        stall_refresh = int(
            after["refresh_stalls"] - before["refresh_stalls"] > 0)
        granted = bool(grant_refresh or grant_request)
        grant = after["last_grant"] if granted else None
        expected = {
            "refresh_due": int(
                bool(inputs["manual_request"] or counter >= interval)),
            "interval_reached": int(counter >= interval),
            "grant_refresh": grant_refresh,
            "grant_request": grant_request,
            "grant_cpu": int(bool(cpu_delta and tag is not None and
                                  tag.source == CPU)),
            "grant_dma": int(bool(cpu_delta and tag is not None and
                                  tag.source == DMA)),
            "grant_read": int(after["read_grants"] - before["read_grants"] == 1),
            "grant_write": int(after["write_grants"] -
                               before["write_grants"] == 1),
            "stall": stall,
            "stall_cpu": stall_cpu,
            "stall_refresh": stall_refresh,
            "idle": int(not (grant_refresh or grant_request or stall)),
        }
        bank = grant["bank"] if grant is not None else 0
        row = grant["row"] if grant is not None else 0
        for i in range(BANK_BITS):
            expected[f"grant_bank{i}"] = (bank >> i) & 1
        for i in range(ROW_BITS):
            expected[f"grant_row{i}"] = (row >> i) & 1
        for i in range(BANK_BITS):
            expected[f"next_bank{i}"] = (before["refresh"]["next_bank"] >> i) & 1
        for i in range(ROW_BITS):
            expected[f"next_row{i}"] = (before["refresh"]["next_row"] >> i) & 1
        return expected

    @staticmethod
    def _compare(label, expected, actual, tick, inputs, mismatches):
        if expected == actual:
            return True
        mismatches.append({
            "operation": label,
            "source": "nand",
            "tick": tick,
            "field": label.split(".", 1)[-1],
            "inputs": _view_inputs(inputs),
            "expected": expected,
            "actual": actual,
            "index": len(mismatches),
        })
        return False

    def tick(self):
        """Delegate one logical tick and compare every NAND output."""
        inputs, before, tag = self._before_inputs()
        outputs = self.circuit.evaluate(inputs)
        grant = self.arbiter.tick()  # the only state-changing operation
        after = self.arbiter.report()
        expected = self._expected_outputs(
            before, after, tag, inputs, self._counter, self.config.refresh_interval_ticks)

        self.last_inputs = _view_inputs(inputs)
        self.last_outputs = {name: _level(outputs[name]) for name in OUTPUT_BITS}
        self.last_expected = dict(expected)
        tick = before["now_tick"]
        for name in OUTPUT_BITS:
            self._compared += 1
            self._compare("tick." + name, expected[name],
                          self.last_outputs[name], tick, inputs,
                          self._mismatches)
        if after["cpu_grants"] - before["cpu_grants"] == 1:
            self._sources.popleft()  # label of the consumed FIFO head only
        self._ticks += 1
        self._grants += int(grant is not None)
        return grant

    def step(self):
        return self.tick()

    def advance(self, ticks=1):
        if type(ticks) is not int:
            raise TypeError("ticks must be an integer")
        if ticks < 0:
            raise ValueError("ticks must be non-negative")
        return [grant for _ in range(ticks)
                if (grant := self.tick()) is not None]

    def drain(self, max_ticks=100_000):
        """Tick until the CPU queue is empty and the grant port is free."""
        if type(max_ticks) is not int:
            raise TypeError("max_ticks must be an integer")
        if max_ticks < 0:
            raise ValueError("max_ticks must be non-negative")
        grants = []
        executed = 0
        while self.arbiter._queue or self.arbiter.busy:
            if executed >= max_ticks:
                raise RuntimeError("Netlist tick limit exceeded")
            grant = self.tick()
            executed += 1
            if grant is not None:
                grants.append(grant)
        return grants

    # --- reporting -----------------------------------------------------------
    def report(self):
        report = {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self._compared,
            "mismatches": [dict(item) for item in self._mismatches],
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "parameters": {
                "banks": self.config.banks,
                "rows_per_bank": self.config.rows_per_bank,
                "refresh_rows": self.config.refresh_rows,
                "row_words": self.config.row_words,
                "refresh_interval_ticks": self.config.refresh_interval_ticks,
                "refresh_duration_ticks": self.config.refresh_duration_ticks,
                "cpu_duration_ticks": self.config.cpu_duration_ticks,
                "queue_capacity": self.config.queue_capacity,
            },
            "ticks": self._ticks,
            "grants": self._grants,
            "pending_cpu": self.arbiter.pending_cpu,
            "source_labels": len(self._sources),
            "refresh_pending": self.arbiter.refresh_pending,
            "refresh_index": self.arbiter.refresh_index,
            "last_inputs": (None if self.last_inputs is None
                            else dict(self.last_inputs)),
            "last_outputs": (None if self.last_outputs is None
                             else dict(self.last_outputs)),
            "last_expected": (None if self.last_expected is None
                              else dict(self.last_expected)),
            "single_data_owner": "MemoryBlock (not instantiated here)",
            "no_register_bank": True,
            "no_second_memory": True,
            "scope": ("observe/reference NAND grant graph; the private "
                      "MemoryArbiter remains the only scheduler state"),
        }
        return report

    def export_json(self, path):
        """Create a deterministic JSON dump; never overwrite an existing file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": SCHEMA, "report": self.report()}
        text = json.dumps(payload, ensure_ascii=False, indent=2,
                          sort_keys=True) + "\n"
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
        return path


def _view_inputs(inputs):
    """JSON-safe view of one circuit input vector."""
    return {name: (int(logic(inputs[name]).value)
                   if isinstance(inputs[name], Logic)
                   else inputs[name])
            for name in CONTROL_BITS} | {
        "refresh_counter": _bus_value(inputs, "refresh_counter", COUNTER_BITS),
        "interval": _bus_value(inputs, "interval", COUNTER_BITS),
        "refresh_index": _bus_value(inputs, "refresh_index", INDEX_BITS),
        "head_bank": _bus_value(inputs, "head_bank", BANK_BITS),
        "head_row": _bus_value(inputs, "head_row", ROW_BITS),
    }


def _bus_value(inputs, prefix, width):
    value = 0
    for i in range(width):
        level = logic(inputs[f"{prefix}{i}"])
        if level is Logic.ONE:
            value |= 1 << i
        elif level is not Logic.ZERO:
            return level.name
    return value


__all__ = [
    "ASSUMPTIONS", "BANK_BITS", "BLOCK", "CONTROL_BITS", "CPU", "DMA",
    "DECISION_BITS", "INDEX_BITS", "OUTPUT_BITS", "PART", "ROW_BITS",
    "SCHEMA", "SECTIONS_PER_PACKAGE", "SOURCES", "TIMING_STATUS",
    "UNMODELLED", "MemoryRefreshNetlist", "build_circuit",
    "control_inputs", "evaluate_control", "reference_control", "resources",
]
