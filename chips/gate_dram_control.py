"""Standalone gate-level DRAM control/arbitration FSM slice.

This is a *separate, not integrated* slice of the RAS/CAS/refresh/arbitration
control path.  It is not a 32Kx50 DRAM array, not an electrical model and not a
passport-grade DRAM controller.  All state is owned by the 148 DFF records of
the returned ``SliceSpec``; the NAND graphs contain no combinational feedback
and all storage is captured simultaneously through explicit links.

Only two circuits are present:

``control`` (block 0)
    NAND address decode (one-hot row/column wordline *select* signals),
    RAS/CAS/WE strobes, refresh counter increment, CPU/DMA/refresh priority
    arbiter and conflict/unsupported diagnostics.  Keeping all of this in the
    first block is deliberate: ``_evaluate_linked`` applies mid links only once,
    after block 0, so every later block can consume these results without a
    second executor.

``io`` (block 1)
    Pure external port block: its input ports *are* the ``io.*`` endpoints, so
    the v2 exporter can resolve every external driver without an alias.  No
    gates and no outputs are introduced.

``datapath`` (block 2)
    NAND muxes between the held write/read data latches and ``io.data``.  The
    mux selects are qualified by the control grants; the DFFs themselves supply
    the hold behaviour, so a refresh grant cannot disturb either data latch.

External inputs are real ``io.*`` ports.  Link targets are only circuit inputs
and DFF D wires, with exactly one driver per target; no Python container owns
state.  Timing stays unknown: there are no nanoseconds, pin numbers, capacitor
charge or specific Soviet chip part numbers here.

ASSUMPTIONS and UNMODELLED below are engineering assumptions, not datasheet
facts.  Nothing in this module is a verified DRAM implementation.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cpu_internal_netlist import SliceSpec, _evaluate_linked  # noqa: E402
from memory_block import (  # noqa: E402
    MASK50, OFFSET_BITS, PAGES, PAGE_BITS, PAGE_WORDS,
)
from netlist import Circuit, Logic, adder, and2, mux2, not1  # noqa: E402

SLICE_KIND = "dram_control"
ADDRESS_BITS = 15
DATA_BITS = 50
PAGE_SELECT_BITS = PAGE_BITS
SUBROW_BITS = 3
ROW_BITS = PAGE_SELECT_BITS + SUBROW_BITS
COL_GROUP_BITS = 3
COL_LOW_BITS = 4
COL_BITS = COL_GROUP_BITS + COL_LOW_BITS
REFRESH_BITS = ROW_BITS

ROWS = 1 << ROW_BITS
COLS = 1 << COL_BITS
MEMORY_WORDS = PAGES * PAGE_WORDS
SLICE_WIDTH = (
    ADDRESS_BITS + 2 * DATA_BITS + 3 + ROW_BITS + COL_BITS
    + REFRESH_BITS + 3 + 4
)
INITIAL_LEVELS = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}

# 工程设计 допущения (engineering assumptions, NOT a manufacturer passport).
ASSUMPTIONS = {
    "geometry": (
        "工程设计 assumption: 256 rows x 128 columns x 50 bits covers "
        "32768 x 50; row = addr[7..14], col = addr[0..6], so "
        "row*128+col == the 15-bit address and page boundaries stay at "
        "addr[10..14] (1024 words)."
    ),
    "arbitration_priority": (
        "工程设计 assumption: refresh > CPU > DMA.  Simultaneous requests are "
        "never silently dropped: the pairwise conflict latch is asserted and a "
        "triple request is additionally flagged unsupported."
    ),
    "refresh_cadence": (
        "工程设计 assumption: one row is refreshed per granted refresh request "
        "and an 8-bit counter walks 0..255; a full sweep takes 256 grants.  No "
        "tREF, tRAS, tCAS or self-refresh interval is claimed."
    ),
    "unsupported": (
        "工程设计 assumption: a write granted to DMA or refresh is unsupported "
        "(only CPU writes are modelled); RAS is issued for every grant, CAS "
        "only for CPU/DMA grants, refresh is RAS-only."
    ),
}

UNMODELLED = (
    "RAS/CAS electrical timing, pulse widths, setup/hold and ns budgets",
    "physical pinout, package choice and pin polarities",
    "the actual 32768 x 50 DRAM cell array or capacitor charge",
    "BOM, fan-out, board routing and power",
    "guest I/O, OS boot, instruction execution and C# interaction",
)


def check_geometry():
    """Confirm the assumed row/col geometry really covers 32K x 50."""
    if PAGE_SELECT_BITS != 5 or SUBROW_BITS != 3 or COL_LOW_BITS != 4:
        raise AssertionError("Unexpected row/column split")
    if OFFSET_BITS != COL_BITS + SUBROW_BITS:
        raise AssertionError("Row/column split disagrees with memory_block")
    if ROWS * COLS != MEMORY_WORDS:
        raise AssertionError("row x column coverage is not 32768 words")
    if ROWS * COLS * DATA_BITS != MEMORY_WORDS * DATA_BITS:
        raise AssertionError("row x column x 50 coverage is not 32K x 50")


def _or_many(circuit, wires):
    """NOT-AND-NOT OR reduction built from NAND2 gates only."""
    current = list(wires)
    if not current:
        return circuit.zero
    while len(current) > 1:
        following = [
            circuit.nand(not1(circuit, current[i]),
                         not1(circuit, current[i + 1]))
            for i in range(0, len(current) - 1, 2)
        ]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _build_control():
    """Block 0: all control/arbitration decode in one acyclic NAND graph."""
    c = Circuit("dram-control")
    addr = c.input_bus("addr", ADDRESS_BITS)
    req_cpu = c.input("cpu_req")
    req_dma = c.input("dma_req")
    req_refresh = c.input("refresh_req")
    we = c.input("we")
    load = c.input("load")
    busy_prev = c.input("busy_prev")
    prev = c.input_bus("prev", REFRESH_BITS)

    # Explicit literal network: one inverted wire per address bit, reused by
    # every one-hot product term instead of inventing implicit complements.
    false = tuple(not1(c, wire) for wire in addr)

    def term(bits, value):
        items = [addr[bit] if (value >> position) & 1 else false[bit]
                 for position, bit in enumerate(bits)]
        result = items[0]
        for item in items[1:]:
            result = and2(c, result, item)
        return result

    # addr[10..14] selects a 1024-word page, addr[7..9] a row inside that page.
    # addr[4..6] and addr[0..3] split the 128 columns into 8 x 16.
    page_sel = tuple(term(range(OFFSET_BITS, ADDRESS_BITS), page)
                     for page in range(PAGES))
    sub_sel = tuple(term(range(OFFSET_BITS - SUBROW_BITS, OFFSET_BITS), row)
                    for row in range(1 << SUBROW_BITS))
    row_sel = tuple(
        and2(c, page_sel[row >> SUBROW_BITS],
             sub_sel[row & ((1 << SUBROW_BITS) - 1)])
        for row in range(ROWS)
    )
    group_sel = tuple(term(range(COL_LOW_BITS, COL_BITS), group)
                      for group in range(1 << COL_GROUP_BITS))
    low_sel = tuple(term(range(COL_LOW_BITS), low)
                    for low in range(1 << COL_LOW_BITS))
    col_sel = tuple(
        and2(c, group_sel[col >> COL_LOW_BITS],
             low_sel[col & ((1 << COL_LOW_BITS) - 1)])
        for col in range(COLS)
    )
    row_valid = _or_many(c, row_sel)
    col_valid = _or_many(c, col_sel)

    def buffered(wire):
        return not1(c, not1(c, wire))

    row_bits = tuple(buffered(addr[OFFSET_BITS - SUBROW_BITS + bit])
                     for bit in range(ROW_BITS))
    col_bits = tuple(buffered(addr[bit]) for bit in range(COL_BITS))

    refresh_grant = buffered(req_refresh)
    cpu_grant = and2(c, not1(c, req_refresh), req_cpu)
    dma_grant = and2(
        c, and2(c, not1(c, req_refresh), not1(c, req_cpu)), req_dma)
    cpu_or_dma = _or_many(c, (cpu_grant, dma_grant))
    any_grant = _or_many(c, (refresh_grant, cpu_grant, dma_grant))

    conflict = _or_many(c, (
        and2(c, req_refresh, req_cpu),
        and2(c, req_refresh, req_dma),
        and2(c, req_cpu, req_dma),
    ))
    triple = and2(c, and2(c, req_refresh, req_cpu), req_dma)
    unsupported = _or_many(c, (triple, and2(c, we, cpu_or_dma)))

    ras = and2(c, any_grant, row_valid)
    cas = and2(c, cpu_or_dma, col_valid)
    we_gated = and2(c, we, cpu_grant)
    capture_read = and2(c, cpu_or_dma, not1(c, we))
    ack = and2(c, any_grant, not1(c, busy_prev))
    refresh_load = and2(c, req_refresh, load)
    increment, overflow = adder(
        c, prev, tuple(c.zero for _ in range(REFRESH_BITS)), req_refresh)

    c.output_bus("rowb", row_bits)
    c.output_bus("colb", col_bits)
    for row, wire in enumerate(row_sel):
        c.output(f"rs{row}", wire)
    for col, wire in enumerate(col_sel):
        c.output(f"cs{col}", wire)
    c.output("ras", ras)
    c.output("cas", cas)
    c.output("we_gated", we_gated)
    c.output("capture_wdata", we_gated)
    c.output("capture_rdata", capture_read)
    c.output("cpu_grant", cpu_grant)
    c.output("dma_grant", dma_grant)
    c.output("refresh_grant", refresh_grant)
    c.output("ack", ack)
    c.output("busy", any_grant)
    c.output("conflict", conflict)
    c.output("unsupported", unsupported)
    c.output("refresh_load", refresh_load)
    c.output_bus("refresh_next", increment)
    c.output("refresh_overflow", overflow)
    return c


def _build_datapath():
    """Block 1: NAND muxes from held data latches to ``io.data``."""
    c = Circuit("dram-datapath")
    data = c.input_bus("data", DATA_BITS)
    wold = c.input_bus("wold", DATA_BITS)
    rold = c.input_bus("rold", DATA_BITS)
    capture_w = c.input("capture_w")
    capture_r = c.input("capture_r")
    cw_bar = not1(c, capture_w)
    cr_bar = not1(c, capture_r)
    wnext = tuple(mux2(c, capture_w, wold[bit], data[bit], cw_bar)
                  for bit in range(DATA_BITS))
    rnext = tuple(mux2(c, capture_r, rold[bit], data[bit], cr_bar)
                  for bit in range(DATA_BITS))
    c.output_bus("wd", wnext)
    c.output_bus("rd", rnext)
    return c


def build_dram_control_slice() -> SliceSpec:
    """Build the standalone DRAM control/arbitration slice.

    The address decode observes the *captured* address latch, while the data
    muxes observe the current ``io.data`` and grant-qualified selects.  All DFFs
    are captured on the same edge; ``io.clear`` dominates every other signal.
    """
    check_geometry()
    if SLICE_WIDTH != 148:
        raise AssertionError(f"Unexpected DRAM control width: {SLICE_WIDTH}")

    control = _build_control()
    io = Circuit("dram-io")
    io.input_bus("addr", ADDRESS_BITS)
    io.input_bus("data", DATA_BITS)
    for port in ("we", "cpu_req", "dma_req", "refresh_req", "load", "clear"):
        io.input(port)
    datapath = _build_datapath()
    links = []
    dff = []

    def capture(name, d, load="io.load"):
        dff.append({
            "name": name,
            "d": d,
            "q": name,
            "load": load,
            "hold": "control.$zero",
            "clear": "io.clear",
            "initial": 0,
        })

    # Pre links: captured state and real io ports feed circuit inputs.  Block 0
    # decodes the address that was valid at the start of the step.
    for bit in range(ADDRESS_BITS):
        links.append(("pre", f"addr_latch{bit}", f"control.addr{bit}"))
    for name in ("cpu_req", "dma_req", "refresh_req", "we", "load"):
        links.append(("pre", f"io.{name}", f"control.{name}"))
    links.append(("pre", "busy", "control.busy_prev"))
    for bit in range(REFRESH_BITS):
        links.append(("pre", f"refresh{bit}", f"control.prev{bit}"))
    for bit in range(DATA_BITS):
        links.append(("pre", f"io.data{bit}", f"datapath.data{bit}"))
        links.append(("pre", f"wdata{bit}", f"datapath.wold{bit}"))
        links.append(("pre", f"rdata{bit}", f"datapath.rold{bit}"))

    # Mid links: block 1 consumes the already evaluated control outputs.
    links.append(("mid", "control.capture_wdata", "datapath.capture_w"))
    links.append(("mid", "control.capture_rdata", "datapath.capture_r"))

    for bit in range(ADDRESS_BITS):
        capture(f"addr_latch{bit}", f"d_addr_latch{bit}")
    for bit in range(DATA_BITS):
        capture(f"wdata{bit}", f"d_wdata{bit}")
    for bit in range(DATA_BITS):
        capture(f"rdata{bit}", f"d_rdata{bit}")
    for name, source in (
        ("ras", "control.ras"),
        ("cas", "control.cas"),
        ("we_latch", "control.we_gated"),
    ):
        capture(name, f"d_{name}")
        links.append(("post", source, f"d_{name}"))
    for bit in range(ROW_BITS):
        capture(f"row{bit}", f"d_row{bit}")
        links.append(("post", f"control.rowb{bit}", f"d_row{bit}"))
    for bit in range(COL_BITS):
        capture(f"col{bit}", f"d_col{bit}")
        links.append(("post", f"control.colb{bit}", f"d_col{bit}"))
    for bit in range(REFRESH_BITS):
        capture(f"refresh{bit}", f"d_refresh{bit}",
                load="control.refresh_load")
        links.append(("post", f"control.refresh_next{bit}",
                      f"d_refresh{bit}"))
    for name, source in (
        ("arb_cpu", "control.cpu_grant"),
        ("arb_dma", "control.dma_grant"),
        ("arb_refresh", "control.refresh_grant"),
        ("ack", "control.ack"),
        ("busy", "control.busy"),
        ("conflict", "control.conflict"),
        ("unsupported", "control.unsupported"),
    ):
        capture(name, f"d_{name}")
        links.append(("post", source, f"d_{name}"))

    for bit in range(ADDRESS_BITS):
        links.append(("post", f"io.addr{bit}", f"d_addr_latch{bit}"))
    for bit in range(DATA_BITS):
        links.append(("post", f"datapath.wd{bit}", f"d_wdata{bit}"))
        links.append(("post", f"datapath.rd{bit}", f"d_rdata{bit}"))

    external = tuple(
        [f"io.addr{bit}" for bit in range(ADDRESS_BITS)]
        + [f"io.data{bit}" for bit in range(DATA_BITS)]
        + ["io.we", "io.cpu_req", "io.dma_req", "io.refresh_req",
           "io.load", "io.clear"]
    )
    if len(dff) != SLICE_WIDTH:
        raise AssertionError(f"DFF count {len(dff)} != SLICE_WIDTH {SLICE_WIDTH}")
    return SliceSpec(
        width=SLICE_WIDTH,
        circuits=(("control", control), ("io", io), ("datapath", datapath)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind=SLICE_KIND,
    )


def initial_state(spec: SliceSpec):
    """Decode the DFF ``initial`` records into four-state logic levels."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    return tuple(INITIAL_LEVELS[record["initial"]] for record in spec.dff)


def _bit(value, index):
    return Logic.ONE if (value >> index) & 1 else Logic.ZERO


def dram_control_inputs(step: int) -> dict:
    """Deterministic driver covering 32 pages, 1024-word edges and conflicts."""
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")

    page = (step // 8) % PAGES
    phase = step % 8
    if phase == 0:
        offset = 0
    elif phase == 7:
        offset = PAGE_WORDS - 1
    else:
        offset = (step * 137 + 3) & (PAGE_WORDS - 1)
    address = page * PAGE_WORDS + offset
    data = (step * 0x2545F4914F6CDD1D + 0x123456789ABC) & MASK50

    cycle = step % 32
    if cycle == 0:
        cpu = dma = refresh = we = 0
        load, clear = 0, 1
    elif cycle == 1:
        cpu = dma = refresh = we = 1       # triple conflict + unsupported
        load, clear = 1, 0
    elif cycle == 2:
        cpu, dma, refresh, we = 0, 1, 0, 1  # unsupported DMA write
        load, clear = 1, 0
    elif cycle == 3:
        cpu, dma, refresh, we = 0, 0, 1, 0  # refresh, RAS only
        load, clear = 1, 0
    elif cycle == 4:
        cpu, dma, refresh, we = 1, 0, 0, 1  # CPU write
        load, clear = 1, 0
    elif cycle == 5:
        cpu, dma, refresh, we = 1, 1, 0, 0  # CPU wins over DMA
        load, clear = 1, 0
    elif cycle == 6:
        cpu, dma, refresh, we = 0, 1, 0, 0  # DMA read
        load, clear = 1, 0
    elif cycle == 7:
        cpu, dma, refresh, we = 1, 0, 1, 0  # refresh wins over CPU
        load, clear = 1, 0
    else:
        cpu = 1 if cycle % 2 else 0
        dma = 1 if cycle % 3 == 0 else 0
        refresh = 1 if cycle % 5 == 0 else 0
        we = 1 if cycle % 4 in (1, 2) else 0
        load, clear = 1, 0

    result = {}
    for bit in range(ADDRESS_BITS):
        result[f"io.addr{bit}"] = _bit(address, bit)
    for bit in range(DATA_BITS):
        result[f"io.data{bit}"] = _bit(data, bit)
    result["io.we"] = Logic.ONE if we else Logic.ZERO
    result["io.cpu_req"] = Logic.ONE if cpu else Logic.ZERO
    result["io.dma_req"] = Logic.ONE if dma else Logic.ZERO
    result["io.refresh_req"] = Logic.ONE if refresh else Logic.ZERO
    result["io.load"] = Logic.ONE if load else Logic.ZERO
    result["io.clear"] = Logic.ONE if clear else Logic.ZERO
    return result


def dram_control_reference(spec: SliceSpec, inputs: dict, q=None) -> tuple:
    """One edge through the declared links; no second logic executor."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    if q is None:
        q = initial_state(spec)
    return _evaluate_linked(spec, spec.circuit_map(), inputs, q)
