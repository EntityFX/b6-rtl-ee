"""Explicit NAND execution glue for the Dhrystone-critical opcode subset.

The small slices in ``gate_composite.py`` already own all state.  This module
only adds NAND networks that select between existing gate-owned buses and drive
that state: A/Y/R/M writeback, K/H branch capture, stack memory addressing and
halt/trap latches.  No Python arithmetic is performed on runtime operands and
no ISA executor is called.

Every output is derived from the captured ``fd_op`` latch in the same composite
front phase.  This is a project pipeline assumption: the fetched half-word is
decoded one edge before the write strobes, so a command testbench must seed
``fd_op`` consistently with ``fd_w`` and ``hw``.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from decoder import all_opcodes  # noqa: E402
from gate_opcode_control import (  # noqa: E402
    A_FROM_A_NAMES, A_FROM_Y_NAMES, A_SOURCE_BITS, BRANCH_NAMES, BRANCH_SOURCE,
    BRANCH_SOURCE_BITS, EXTRACODE_NAMES, HALT_NAMES, LOAD_A_FROM_M_NAMES,
    LOAD_A_FROM_MEMORY_NAMES, LOGICAL_NAMES, M_SOURCE, M_SOURCE_BITS,
    M_TARGET_FROM_EFF_NAMES, M_WRITE_NAMES, MEMORY_WRITE_NAMES,
    PC_WRITE_NAMES, STACK_POP_NAMES, STACK_PUSH_NAMES, STACK_BITS,
    WRITE_A_NAMES, WRITE_R_NAMES, WRITE_Y_NAMES, Y_FROM_A_NAMES,
)
from gate_shift import build_asn_shift  # noqa: E402
from netlist import Circuit, adder, and2, mux2, not1, or2  # noqa: E402

A_BITS = 48
M_BITS = 15
M_COUNT = 15
EA_BITS = 15
Y_BITS = 48
R_BITS = 6
OPCODE_BITS = 7
PC_BITS = 15

ASSUMPTIONS = (
    "All selection data comes from DFF Q wires; a testbench may only seed "
    "those DFFs before the first edge.",
    "The branch decision is latched on RETIRE and cleared on the next RPK, so "
    "K/H consumes exactly one branch pulse.",
    "A stack pop reads M15-1 and a push writes the old M15; M15 writeback is "
    "performed by the same gate m-write network.",
    "Complex arithmetic/floating and guest extracodes are explicit gate traps; "
    "they do not call a host service.",
)


def _and_tree(c, wires):
    current = list(wires)
    if not current:
        return c.one
    while len(current) > 1:
        current = [and2(c, current[i], current[i + 1])
                   for i in range(0, len(current) - 1, 2)] + (
                       [current[-1]] if len(current) % 2 else [])
    return current[0]


def _or_tree(c, wires):
    current = list(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        current = [or2(c, current[i], current[i + 1])
                   for i in range(0, len(current) - 1, 2)] + (
                       [current[-1]] if len(current) % 2 else [])
    return current[0]


def _hits(c, op):
    names = tuple(all_opcodes())
    if len(names) != 80:
        raise AssertionError("Expected 80 project opcodes")
    bar = tuple(not1(c, wire) for wire in op)
    result = {}
    for code, name in enumerate(names):
        literals = tuple(op[bit] if (code >> bit) & 1 else bar[bit]
                         for bit in range(OPCODE_BITS))
        result[name] = _and_tree(c, literals)
    return result


def _group(c, hits, names):
    return _or_tree(c, [hits[name] for name in names])


def _encode(c, hits, mapping, width):
    wires = []
    for bit in range(width):
        wires.append(_or_tree(c, [hits[name] for name, value in mapping.items()
                                  if (value >> bit) & 1]))
    return tuple(wires)


def _mux_bus(c, buses, select, width, select_bar=None):
    if select_bar is None:
        select_bar = tuple(not1(c, wire) for wire in select)
    outputs = []
    for bit in range(width):
        layer = [bus[bit] for bus in buses]
        for level in range(len(select)):
            pairs = [mux2(c, select[level], layer[i], layer[i + 1],
                          select_bar=select_bar[level])
                     for i in range(0, len(layer) - 1, 2)]
            if len(layer) % 2:
                pairs.append(layer[-1])
            layer = pairs
        outputs.append(layer[0])
    return tuple(outputs)


def _m_inputs(c, prefix="m"):
    return [tuple(c.zero for _ in range(M_BITS))] + [
        c.input_bus(f"{prefix}{index}b", M_BITS) for index in range(1, M_COUNT + 1)
    ]


def _reg_inputs(c, prefix="reg"):
    return c.input_bus(prefix, 4)


def _sub15(c, a, b):
    bar = tuple(not1(c, wire) for wire in b)
    result, _carry = adder(c, a, bar, c.one)
    return result[:M_BITS]


def _zero_detect(c, wires):
    return not1(c, _or_tree(c, wires))


def _nz_detect(c, wires):
    return _or_tree(c, wires)


def _effective_bus(c, addr, selected, c_bus, applyc):
    """``(addr + selected + (ApplyC ? C : 0)) mod 2**15`` as NAND adders."""
    applied = tuple(and2(c, bit, applyc) for bit in c_bus)
    with_modifier, _carry = adder(c, addr, selected)
    effective, _carry2 = adder(c, with_modifier, applied)
    return effective[:EA_BITS]


def build_source_glue() -> Circuit:
    """A/Y/R write data and write strobes for the fully wired subset."""
    c = Circuit("execution-source")
    op = c.input_bus("op", OPCODE_BITS)
    reg = _reg_inputs(c)
    addr = c.input_bus("addr", EA_BITS)
    c_bus = c.input_bus("c", M_BITS)
    applyc = c.input("applyc")
    a = c.input_bus("a", A_BITS)
    y = c.input_bus("y", Y_BITS)
    r = c.input_bus("r", R_BITS)
    mem = c.input_bus("mem", 50)
    alu = c.input_bus("alu", A_BITS)
    m_buses = _m_inputs(c)
    hits = _hits(c, op)

    # ita/its/sti address the modifier file by the effective-address low four
    # bits, not by the register field; keep that selector explicit in NAND.
    selected_reg = _mux_bus(c, m_buses, reg, M_BITS)
    eff = _effective_bus(c, addr, selected_reg, c_bus, applyc)
    selected_m_eff = _mux_bus(
        c, m_buses, tuple(eff[bit] for bit in range(4)), M_BITS)
    logical = _group(c, hits, LOGICAL_NAMES + LOAD_A_FROM_MEMORY_NAMES
                     + LOAD_A_FROM_M_NAMES + ("asn",))
    r_log = []
    for bit in range(R_BITS):
        if bit == 2:
            r_log.append(mux2(c, logical, r[bit], c.one))
        elif bit in (4, 5):
            r_log.append(mux2(c, logical, r[bit], c.zero))
        else:
            r_log.append(r[bit])
    r_exponent = tuple(mem[41 + bit] for bit in range(6))
    r_addr = tuple(addr[bit] for bit in range(6))
    r_delayed = tuple(r[bit] for bit in range(6))
    r_sources = (tuple(r_delayed), tuple(r_log), r_exponent, r_addr)
    r_sel = _encode(c, hits, {"xtr": 2, "ntr": 3, "asn": 1}
                    | {name: 1 for name in LOAD_A_FROM_MEMORY_NAMES}
                    | {name: 1 for name in LOAD_A_FROM_M_NAMES}, 2)
    r_bus = _mux_bus(c, r_sources, r_sel, R_BITS)

    a_sources = {
        0: tuple(alu[bit] for bit in range(A_BITS)),
        1: tuple(mem[bit] for bit in range(A_BITS)),
        2: tuple((selected_m_eff + tuple(c.zero for _ in range(A_BITS - M_BITS)))[bit]
                 for bit in range(A_BITS)),
        3: tuple(y[bit] for bit in range(A_BITS)),
    }
    # rte places R&addr[6:0] into exponent bits 41..47.
    a_sources[4] = tuple(
        and2(c, r[bit - 41], addr[bit - 41]) if 41 <= bit < 47 else c.zero
        for bit in range(A_BITS))
    a_sources[5] = tuple(a[bit] for bit in range(A_BITS))
    a_sources[6], asn_y = build_asn_shift(c, eff, a)
    a_map = {name: 0 for name in LOGICAL_NAMES}
    a_map.update({name: 1 for name in LOAD_A_FROM_MEMORY_NAMES})
    a_map.update({name: 2 for name in LOAD_A_FROM_M_NAMES})
    a_map.update({name: 3 for name in A_FROM_Y_NAMES})
    a_map.update({name: 5 for name in A_FROM_A_NAMES})
    a_map["rte"] = 4
    a_map["asn"] = 6
    a_sel = _encode(c, hits, a_map, A_SOURCE_BITS)
    a_bus = _mux_bus(c, [a_sources[index] for index in range(7)],
                     a_sel, A_BITS)

    y_from_a = _group(c, hits, Y_FROM_A_NAMES)
    y_bus = tuple(mux2(c, y_from_a, c.zero, a[bit]) for bit in range(Y_BITS))
    asn_hit = hits["asn"]
    y_bus = tuple(mux2(c, asn_hit, y_bus[bit], asn_y[bit])
                  for bit in range(Y_BITS))

    retire = c.input("retire")
    c.output_bus("w_a", a_bus)
    c.output_bus("w_y", y_bus)
    c.output_bus("w_r", r_bus)
    c.output("load_a", and2(c, retire, _group(c, hits, WRITE_A_NAMES)))
    c.output("load_y", and2(c, retire, _group(c, hits, WRITE_Y_NAMES)))
    c.output("load_r", and2(c, retire, _group(c, hits, WRITE_R_NAMES)))
    return c


def build_m_write_glue() -> Circuit:
    """Gate-owned M1..M15 writeback for the wired index/control subset."""
    c = Circuit("execution-m-write")
    op = c.input_bus("op", OPCODE_BITS)
    reg = _reg_inputs(c)
    addr = c.input_bus("addr", EA_BITS)
    c_bus = c.input_bus("c", M_BITS)
    applyc = c.input("applyc")
    a = c.input_bus("a", A_BITS)
    pc = c.input_bus("pc", PC_BITS)
    retire = c.input("retire")
    m_buses = _m_inputs(c)
    hits = _hits(c, op)

    selected_reg = _mux_bus(c, m_buses, reg, M_BITS)
    eff = _effective_bus(c, addr, selected_reg, c_bus, applyc)
    target_from_eff = _group(c, hits, M_TARGET_FROM_EFF_NAMES)
    target_sel = tuple(mux2(c, target_from_eff, reg[bit], eff[bit])
                       for bit in range(4))
    selected_target = _mux_bus(c, m_buses, target_sel, M_BITS)
    target_plus_reg, _carry = adder(c, selected_target, selected_reg, c.zero)
    target_minus_one = _sub15(c, selected_target,
                              tuple(c.one if bit == 0 else c.zero
                                    for bit in range(M_BITS)))
    reg_plus_one, _carry2 = adder(c, selected_reg,
                                  tuple(c.one if bit == 0 else c.zero
                                        for bit in range(M_BITS)), c.zero)

    sources = (
        addr, eff, tuple(a[bit] for bit in range(M_BITS)),
        selected_target, selected_reg, target_plus_reg[:M_BITS],
        pc, reg_plus_one[:M_BITS],
    )
    m_sel = _encode(c, hits, M_SOURCE, M_SOURCE_BITS)
    source_bus = _mux_bus(c, sources, m_sel, M_BITS)

    active = _group(c, hits, M_WRITE_NAMES)
    reg_bar = tuple(not1(c, wire) for wire in target_sel)
    hits_by_target = {}
    for index in range(1, 16):
        literals = tuple(target_sel[bit] if (index >> bit) & 1 else reg_bar[bit]
                         for bit in range(4))
        hits_by_target[index] = and2(c, active, _and_tree(c, literals))
    c.output("load", and2(c, retire,
                          _or_tree(c, list(hits_by_target.values()))))
    for index in range(1, 16):
        hit = hits_by_target[index]
        for bit in range(M_BITS):
            c.output(f"w_m{index}b{bit}",
                     mux2(c, hit, m_buses[index][bit], source_bus[bit]))
    return c


def build_mem_addr_glue() -> Circuit:
    """EA or M15-1/M15 drives the eight-word diagnostic memory slice."""
    c = Circuit("execution-mem-addr")
    op = c.input_bus("op", OPCODE_BITS)
    addr = c.input_bus("addr", EA_BITS)
    c_bus = c.input_bus("c", M_BITS)
    applyc = c.input("applyc")
    m15 = c.input_bus("m15", M_BITS)
    reg = _reg_inputs(c)
    m_buses = _m_inputs(c)
    hits = _hits(c, op)
    pop = _group(c, hits, STACK_POP_NAMES)
    push = _group(c, hits, STACK_PUSH_NAMES)
    stack = or2(c, pop, push)
    minus_one = _sub15(c, m15,
                       tuple(c.one if bit == 0 else c.zero
                             for bit in range(M_BITS)))
    source = tuple(mux2(c, pop, minus_one[bit], m15[bit])
                   for bit in range(M_BITS))
    selected_reg = _mux_bus(c, m_buses, reg, M_BITS)
    eff = _effective_bus(c, addr, selected_reg, c_bus, applyc)
    c.output_bus("mem_addr", tuple(mux2(c, stack, eff[bit], source[bit])
                               for bit in range(M_BITS)))
    c.output("write", _group(c, hits, MEMORY_WRITE_NAMES))
    return c


def build_branch_glue() -> Circuit:
    """Next K/H address for the fully wired control subset."""
    c = Circuit("execution-branch")
    op = c.input_bus("op", OPCODE_BITS)
    addr = c.input_bus("addr", EA_BITS)
    c_bus = c.input_bus("c", M_BITS)
    applyc = c.input("applyc")
    a = c.input_bus("a", A_BITS)
    r = c.input_bus("r", R_BITS)
    mem = c.input_bus("mem", 50)
    pc = c.input_bus("pc", PC_BITS)
    m_buses = _m_inputs(c)
    reg = _reg_inputs(c)
    hits = _hits(c, op)
    selected_reg = _mux_bus(c, m_buses, reg, M_BITS)
    eff = _effective_bus(c, addr, selected_reg, c_bus, applyc)
    selected_m = _mux_bus(c, m_buses, eff[:4], M_BITS)

    add_zero = not1(c, a[41])
    mult_zero = a[47]
    logical_zero = _zero_detect(c, a)
    add_one = a[41]
    mult_one = not1(c, a[47])
    logical_one = _nz_detect(c, a)
    candidate_zero = mux2(c, r[2], mux2(c, r[3], mult_zero, logical_zero),
                          add_zero)
    candidate_one = mux2(c, r[2], mux2(c, r[3], mult_one, logical_one),
                         add_one)
    m_zero = _zero_detect(c, selected_m)
    m_nonzero = not1(c, m_zero)

    condition = {
        "utc": c.one, "uj": c.one, "wtc": c.one, "vjm": c.one,
        "uza": candidate_zero, "u1a": candidate_one,
        "vzm": m_zero, "v1m": m_nonzero, "*36": m_zero, "vlm": m_nonzero,
    }
    take = _or_tree(c, [and2(c, hits[name], wire)
                        for name, wire in condition.items()])
    sources = (eff, addr, tuple(mem[bit] for bit in range(M_BITS)))
    source_sel = _encode(c, hits, BRANCH_SOURCE, BRANCH_SOURCE_BITS)
    branch_addr = _mux_bus(c, sources, source_sel, M_BITS)
    # A long opcode or an extracode consumes the whole word.  If it also has a
    # branch condition, that explicit target wins; otherwise K advances to the
    # next word with H=0 instead of executing the second half.
    extracode = _group(c, hits, EXTRACODE_NAMES)
    pc_plus_one, _carry = adder(c, pc,
                                tuple(c.one if bit == 0 else c.zero
                                      for bit in range(PC_BITS)))
    branch_addr = tuple(
        mux2(c, take, pc_plus_one[bit], branch_addr[bit])
        for bit in range(M_BITS))
    c.output("take", or2(c, take, extracode))
    c.output_bus("branch_addr", branch_addr)
    return c


def build_halt_glue() -> Circuit:
    """Explicit halt/trap verdict for stop, privileged and unmapped opcodes."""
    c = Circuit("execution-halt")
    op = c.input_bus("op", OPCODE_BITS)
    hits = _hits(c, op)
    names = tuple(all_opcodes())
    implemented = set(
        LOGICAL_NAMES + MEMORY_WRITE_NAMES + LOAD_A_FROM_MEMORY_NAMES
        + LOAD_A_FROM_M_NAMES + A_FROM_Y_NAMES + M_WRITE_NAMES
        + BRANCH_NAMES + HALT_NAMES + ("xtr", "ntr", "rte", "asn")
    )
    trap_names = tuple(name for name in names if name not in implemented)
    c.output("halt", _group(c, hits, HALT_NAMES))
    c.output("trap", _group(c, hits, trap_names))
    return c


def build_stack_glue() -> Circuit:
    """M15 decrement/increment control for pop/push forms."""
    c = Circuit("execution-stack")
    op = c.input_bus("op", OPCODE_BITS)
    hits = _hits(c, op)
    pop = _group(c, hits, STACK_POP_NAMES)
    push = _group(c, hits, STACK_PUSH_NAMES)
    for bit, wire in enumerate(_encode(
            c, hits,
            {name: 1 for name in STACK_POP_NAMES}
            | {name: 2 for name in STACK_PUSH_NAMES}, STACK_BITS)):
        c.output(f"stack_op{bit}", wire)
    c.output("m15_write", or2(c, pop, push))
    # vjm writes the current PC into M[reg] through the m-write network.
    c.output("pc_write", _group(c, hits, PC_WRITE_NAMES))
    return c
