"""Explicit NAND netlist for the six simple instruction-event operations.

The circuit in :func:`build_circuit` is one fresh, acyclic ``Circuit`` that
covers exactly the combinational event slice for ``a+x``, ``a-x``, ``ita``,
``vjm``, ``xta`` and ``xtr``:

* half-word decode (register, address, combined opcode index and one-hot
  opcode/kind selects),
* effective address and the C-modified address field,
* the 52-bit integer adder used for add/sub and the pass/mode-field paths,
* next K/H and the proposed A/M/R writes.

Every other opcode (and the stateful addr=0/reg=15 stack-pop form) raises
:class:`instruction_event.UnsupportedInstruction`; nothing is silently
skipped.  X/Z operand levels stay unknown: they are never replaced by zero,
and an unknown result produces no proposed write.

This is an observe/reference netlist.  It reads one existing
:class:`register_map.RegisterBank`, never clocks it and never replaces the
serial executor.  :func:`check_equivalence` cross-checks the NAND outputs
against :class:`instruction_event_equivalence.InstructionEventEquivalence`,
which itself compares the event step with the integer serial
``BlockMachine``.  Timing is unknown: no gate delay, pinout or electrical
claim is made here.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _path in (HERE, ROOT / "tools"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from decoder import all_opcodes, kind_of  # noqa: E402
from instruction_event import (  # noqa: E402
    STACK_LOAD_OPS, SUPPORTED_OPS as EVENT_SUPPORTED_OPS,
    UnsupportedInstruction, register_bank,
)
from instruction_event_equivalence import (  # noqa: E402
    DEFAULT_SCENARIOS, InstructionEventEquivalence,
)
from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, mux2, not1, or2, xor2,
)
from register_map import RegisterBank  # noqa: E402

SCHEMA = "besm6-instruction-event-netlist-v1"

MASK6 = 0x3F
MASK15 = (1 << 15) - 1
MASK24 = (1 << 24) - 1
MASK48 = (1 << 48) - 1
ALU_WIDTH = 52
MASK52 = (1 << ALU_WIDTH) - 1

PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

SUPPORTED_OPS = tuple(EVENT_SUPPORTED_OPS)
_OP_NAMES = tuple(all_opcodes())
_OP_INDEX = {name: _OP_NAMES.index(name) for name in SUPPORTED_OPS}
_KIND_BY_OP = {name: kind_of(name) for name in SUPPORTED_OPS}
if len(_OP_INDEX) != 6 or len(set(_OP_NAMES)) != len(_OP_NAMES):
    raise AssertionError("Instruction opcode table is not a unique 80-entry table")

# One-hot kind wires: the order is fixed so a report can map them back.
KIND_WIRES = (
    ("arithmetic", "kind_arithmetic"),
    ("index", "kind_index"),
    ("control", "kind_control"),
    ("memory", "kind_memory"),
    ("unknown", "kind_unknown"),
)
_EXPECTED_KIND_WIRES = {
    "a+x": "kind_arithmetic", "a-x": "kind_arithmetic",
    "ita": "kind_index", "vjm": "kind_control",
    "xta": "kind_memory", "xtr": "kind_unknown",
}
if any(_EXPECTED_KIND_WIRES[name] != f"kind_{_KIND_BY_OP[name]}"
       for name in SUPPORTED_OPS):
    raise AssertionError("Instruction kind constants diverge from decoder.kind_of")

ASSUMPTIONS = (
    "One combinational event slice is observed for six explicit mnemonics: "
    "a+x, a-x, ita, vjm, xta and xtr; every other opcode is rejected.",
    "Half-word fields and the opcode index come from NAND mux/and gates that "
    "mirror decode_block.build_decode_circuit; the microcode table only "
    "labels the decoded index at the boundary.",
    "M[reg] and M[ea & 0xF] are selected by NAND mux trees from a read-only "
    "snapshot of the one canonical RegisterBank; no second memory or cache "
    "is allocated.",
    "The operand is supplied at the event boundary: a known 48-bit integer "
    "for the serial comparison, or the exact X/Z level for the unknown path.",
    "Subtraction is a + ~operand + 1 in the same 52-bit NAND adder; the low "
    "48 bits are the A result and the adder carry is reported separately.",
    "Effective address is (addr + M[reg] + C*ApplyC) mod 2**15 with the final "
    "carry dropped; the C-modified address field omits M[reg].",
    "Next K/H uses the NAND increment/branch network; vjm jumps to the "
    "C-modified address field and clears H, otherwise H toggles with K.",
    "A/M/R writes are proposals decoded from one-hot NAND selects; the "
    "four-state check is done by the evaluation boundary and never turns an "
    "unknown value into a zero write.",
    "The oracle is InstructionEventEquivalence against the integer serial "
    "BlockMachine (floating_add=False). No timing, pinout or electrical "
    "value is claimed; timing_status is always 'unknown'.",
)

UNMODELLED = (
    "memory fetch, operand store and the addr=0/reg=15 stack-pop protocol",
    "floating arithmetic, exponent handling and BESM mode-dependent flags",
    "multiply, divide, shift, pack and all other complex operations",
    "extracodes, interrupts, protection and supervisor state",
    "multi-half-word instructions and serial fetch sequencing beyond K/H",
    "register clocking, commit of proposed writes, hazards and stalls",
    "gate delays, fan-out limits, wire delay, pinout and physical BOM",
    "certified chip data, board measurements and temperature/power margins",
)


def _or_tree(circuit, wires):
    current = tuple(wires)
    if not current:
        return circuit.zero
    while len(current) > 1:
        current = tuple(
            or2(circuit, current[i], current[i + 1])
            if i + 1 < len(current) else current[i]
            for i in range(0, len(current), 2)
        )
    return current[0]


def _and_tree(circuit, wires):
    current = tuple(wires)
    if not current:
        return circuit.one
    while len(current) > 1:
        current = tuple(
            and2(circuit, current[i], current[i + 1])
            if i + 1 < len(current) else current[i]
            for i in range(0, len(current), 2)
        )
    return current[0]


def _op_equal(circuit, op_bits, index):
    differences = tuple(
        xor2(circuit, bit, circuit.one if (index >> i) & 1 else circuit.zero)
        for i, bit in enumerate(op_bits)
    )
    return not1(circuit, _or_tree(circuit, differences))


def _mux_bus_tree(circuit, select_bits, buses):
    """One hot-wire-free 2**n-to-1 mux of equal-width wire buses."""
    level = [tuple(bus) for bus in buses]
    select = tuple(select_bits)
    if not level or not select or len(level) != 1 << len(select):
        raise ValueError("Mux tree needs 2**select_bits buses")
    width = len(level[0])
    if any(len(bus) != width for bus in level):
        raise ValueError("Mux tree buses must have equal width")
    select_bar = tuple(not1(circuit, bit) for bit in select)
    level_select = 0
    while len(level) > 1:
        bit = select[level_select]
        bar = select_bar[level_select]
        level_select += 1
        flat = []
        for pair in range(0, len(level), 2):
            left, right = level[pair], level[pair + 1]
            flat.extend(
                mux2(circuit, bit, left[i], right[i], select_bar=bar)
                for i in range(width)
            )
        level = [tuple(flat[i:i + width]) for i in range(0, len(flat), width)]
    return level[0]


def build_circuit():
    """Return a fresh explicit NAND circuit for the six-event slice."""
    c = Circuit("besm6-instruction-event-netlist")

    # ── half-word decode (same field wiring as decode_block) ────────────────
    h = c.input_bus("h", 24)
    long_bit = h[19]
    long_bar = not1(c, long_bit)
    reg = tuple(h[20 + i] for i in range(4))
    addr = list(h[:12])
    addr.extend(
        mux2(c, long_bit, h[18], h[12 + i]) for i in range(3)
    )
    op = [
        mux2(c, long_bit, h[12 + i], h[15 + i]) for i in range(4)
    ]
    op.extend((and2(c, h[16], long_bar), and2(c, h[17], long_bar), long_bit))

    # ── bank boundary: one read-only M snapshot, two NAND-selected views ───
    m_buses = [tuple(c.zero for _ in range(15))]  # M0 is hardwired zero
    m_buses.extend(c.input_bus(f"m{i}_", 15) for i in range(1, 16))
    m_selected = _mux_bus_tree(c, reg, m_buses)

    c_bus = c.input_bus("c", 15)
    apply_c = c.input("apply_c")
    applied_c = tuple(and2(c, bit, apply_c) for bit in c_bus)

    with_m, _ = adder(c, addr, m_selected)
    ea, _ = adder(c, with_m, applied_c)
    address_field, _ = adder(c, addr, applied_c)

    # M[ea & 0xF] for ita: select 15 bits, then zero-extend to 48 bits.
    index_m = _mux_bus_tree(c, ea[:4], m_buses)
    index_value = index_m + (c.zero,) * (48 - 15)

    # ── one-hot opcode decode and explicit unsupported rejection ───────────
    selects = {
        name: _op_equal(c, op, _OP_INDEX[name]) for name in SUPPORTED_OPS
    }
    sel_add, sel_sub = selects["a+x"], selects["a-x"]
    sel_ita, sel_vjm = selects["ita"], selects["vjm"]
    sel_xta, sel_xtr = selects["xta"], selects["xtr"]
    supported = _or_tree(c, tuple(selects.values()))
    sel_pass = or2(c, sel_xta, sel_ita)
    alu_active = or2(c, sel_add, sel_sub)
    a_active = _or_tree(c, (sel_add, sel_sub, sel_ita, sel_xta))

    kind_wires = {
        "kind_arithmetic": alu_active,
        "kind_index": sel_ita,
        "kind_control": sel_vjm,
        "kind_memory": sel_xta,
        "kind_unknown": sel_xtr,
    }

    # addr=0/reg=15 loads are stateful stack pops outside this event slice.
    reg_is_15 = _and_tree(c, reg)
    af_is_zero = not1(c, _or_tree(c, address_field))
    stack_load = _or_tree(c, (sel_add, sel_sub, sel_xta))
    stack_pop = and2(c, and2(c, stack_load, reg_is_15), af_is_zero)

    # ── 52-bit NAND adder: A + B + carry_in; subtraction complements B ─────
    acc = c.input_bus("a", ALU_WIDTH)
    operand = c.input_bus("o", ALU_WIDTH)
    inverted = tuple(not1(c, bit) for bit in operand)
    b_bits = tuple(
        mux2(c, sel_sub, operand[i], inverted[i]) for i in range(ALU_WIDTH)
    )
    total, carry_gate = adder(c, acc, b_bits, sel_sub)
    sum48 = total[:48]
    carry = mux2(c, alu_active, c.zero, carry_gate)

    # ── pass paths and proposed A value ────────────────────────────────────
    from_ita = tuple(
        mux2(c, sel_ita, operand[i], index_value[i]) for i in range(48)
    )
    from_pass = tuple(
        mux2(c, alu_active, from_ita[i], sum48[i]) for i in range(48)
    )
    a_value = tuple(
        mux2(c, a_active, c.zero, from_pass[i]) for i in range(48)
    )

    # xtr mode field: operand bits 41..46.
    r_next = tuple(operand[41 + i] for i in range(MASK6.bit_length()))

    # ── next K/H; the same increment is the vjm return point ───────────────
    k = c.input_bus("k", 15)
    h_bit = c.input("kh")
    increment = (c.one,) + (c.zero,) * 14
    incremented, _ = adder(c, k, increment)
    branch_bar = not1(c, sel_vjm)
    h_bar = not1(c, h_bit)
    advanced = tuple(
        mux2(c, h_bit, k[i], incremented[i], select_bar=h_bar)
        for i in range(15)
    )
    next_k = tuple(
        mux2(c, sel_vjm, advanced[i], address_field[i],
             select_bar=branch_bar)
        for i in range(15)
    )
    next_h = mux2(c, sel_vjm, h_bar, c.zero, select_bar=branch_bar)

    # ── proposed M/R values, gated by NAND write enables ───────────────────
    reg_nonzero = _or_tree(c, reg)
    write_m = and2(c, sel_vjm, reg_nonzero)
    m_value = tuple(
        mux2(c, write_m, c.zero, incremented[i]) for i in range(15)
    )
    write_r = sel_xtr
    r_value = tuple(
        mux2(c, write_r, c.zero, r_next[i]) for i in range(MASK6.bit_length())
    )

    # ── outputs ────────────────────────────────────────────────────────────
    c.output_bus("reg", reg)
    c.output_bus("addr", tuple(addr))
    c.output_bus("op", op)
    c.output("long", long_bit)
    c.output("sel_add", sel_add)
    c.output("sel_sub", sel_sub)
    c.output("sel_ita", sel_ita)
    c.output("sel_vjm", sel_vjm)
    c.output("sel_xta", sel_xta)
    c.output("sel_xtr", sel_xtr)
    c.output("sel_pass", sel_pass)
    c.output("supported", supported)
    c.output("stack_pop", stack_pop)
    for name, wire in kind_wires.items():
        c.output(name, wire)

    c.output_bus("ea", ea)
    c.output_bus("af", address_field)
    c.output_bus("m_sel", m_selected)
    c.output_bus("index_value", index_value)
    c.output_bus("sum", sum48)
    c.output("carry", carry)
    c.output_bus("rnext", r_next)
    c.output_bus("return_point", incremented)
    c.output_bus("k_next", next_k)
    c.output("h_next", next_h)
    c.output("jump", sel_vjm)
    c.output("write_a_en", a_active)
    c.output("write_m_en", write_m)
    c.output("write_r_en", write_r)
    c.output_bus("a_value", a_value)
    c.output_bus("m_value", m_value)
    c.output_bus("r_value", r_value)
    return c


def _levels(outputs, prefix, width):
    return tuple(outputs[f"{prefix}{i}"] for i in range(width))


def _level_int(level):
    if level is Logic.ONE:
        return 1
    if level is Logic.ZERO:
        return 0
    return None


def _int_or_none(levels):
    value = 0
    for index, level in enumerate(levels):
        if level is Logic.ONE:
            value |= 1 << index
        elif level is not Logic.ZERO:
            return None
    return value


def _normalise_operand(value):
    """Return ``(integer_or_None, unknown, Logic_level_for_unknown)``."""
    if value is None:
        return None, True, Logic.X
    if isinstance(value, Logic):
        if value is Logic.ZERO:
            return 0, False, None
        if value is Logic.ONE:
            return 1, False, None
        return None, True, value
    if type(value) is str and value in ("X", "Z"):
        return None, True, Logic.X if value == "X" else Logic.Z
    if type(value) is int and 0 <= value <= MASK48:
        return value, False, None
    if type(value) is int:
        raise ValueError("Operand must fit 48 bits")
    raise TypeError("operand must be a 48-bit int, Logic, 'X'/'Z' or None")


def _check_halfword(halfword):
    if type(halfword) is not int or not 0 <= halfword <= MASK24:
        raise ValueError("Half-word must fit 24 bits")
    return halfword


@dataclass(frozen=True)
class NetlistEvent:
    """Observable result of one accepted step; writes are proposals only."""

    halfword: int
    name: str
    addr: int
    reg: int
    is_long: bool
    kind: str
    op_index: int
    ea: int
    address_field: int
    operand: int | None
    alu_op: str | None
    alu_result: int | None
    alu_carry: int | None
    r_next: int | None
    jump: int | None
    next_k: int
    next_h: int
    writes: tuple
    unknown: tuple

    def report(self):
        return {
            "schema": SCHEMA,
            "halfword": self.halfword,
            "fields": {
                "name": self.name,
                "addr": self.addr,
                "reg": self.reg,
                "is_long": self.is_long,
                "kind": self.kind,
                "index": self.op_index,
            },
            "ea": self.ea,
            "address_field": self.address_field,
            "operand": self.operand,
            "alu": {"op": self.alu_op, "result": self.alu_result,
                    "carry": self.alu_carry, "width": 48},
            "mode": {"r_next": self.r_next},
            "jump": self.jump,
            "next": {"k": self.next_k, "h": self.next_h},
            "writes": [
                {"register": name, "index": index, "value": value}
                for name, index, value in self.writes
            ],
            "unknown": list(self.unknown),
            "supported": True,
            "timing_status": TIMING_STATUS,
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
        }


def _event_from_outputs(halfword, operand_value, operand_unknown, outputs):
    op_index = bus_value(outputs, "op", 7)
    name = _OP_NAMES[op_index] if op_index < len(_OP_NAMES) else f"op{op_index}"
    supported = _level_int(outputs["supported"])
    if supported != 1 or name not in _OP_INDEX or _OP_INDEX[name] != op_index:
        raise UnsupportedInstruction(
            f"{name}: not supported by the instruction-event NAND netlist")
    if _level_int(outputs["stack_pop"]) == 1:
        raise UnsupportedInstruction(
            f"{name}: stack-pop form (addr=0, reg=15) is outside the "
            "combinational instruction-event netlist")

    reg = bus_value(outputs, "reg", 4)
    addr = bus_value(outputs, "addr", 15)
    is_long = _level_int(outputs["long"]) == 1
    kind = next(
        kind for kind, output in KIND_WIRES
        if _level_int(outputs[output]) == 1
    )
    ea = bus_value(outputs, "ea", 15)
    address_field = bus_value(outputs, "af", 15)
    next_k = bus_value(outputs, "k_next", 15)
    next_h = _level_int(outputs["h_next"])

    if _level_int(outputs["sel_add"]) == 1:
        alu_op = "add"
    elif _level_int(outputs["sel_sub"]) == 1:
        alu_op = "sub"
    elif _level_int(outputs["sel_pass"]) == 1:
        alu_op = "pass"
    else:
        alu_op = None

    unknown = set()
    if operand_unknown:
        unknown.add("operand")

    alu_result = alu_carry = None
    if alu_op is not None:
        alu_result = _int_or_none(_levels(outputs, "a_value", 48))
        if alu_result is None:
            unknown.add("alu_result")
        if alu_op != "pass":
            alu_carry = _level_int(outputs["carry"])

    r_next = None
    if _level_int(outputs["sel_xtr"]) == 1:
        r_next = _int_or_none(_levels(outputs, "rnext", MASK6.bit_length()))
        if r_next is None:
            unknown.add("r_next")

    jump = address_field if _level_int(outputs["sel_vjm"]) == 1 else None

    writes = []
    if alu_op is not None and alu_result is not None:
        if _level_int(outputs["write_a_en"]) == 1:
            writes.append(("A", 0, alu_result))
    if _level_int(outputs["write_m_en"]) == 1:
        m_value = _int_or_none(_levels(outputs, "m_value", 15))
        if m_value is not None:
            writes.append(("M", reg, m_value))
    if _level_int(outputs["write_r_en"]) == 1 and r_next is not None:
        writes.append(("R", 0, r_next))

    return NetlistEvent(
        halfword=halfword,
        name=name,
        addr=addr,
        reg=reg,
        is_long=is_long,
        kind=kind,
        op_index=op_index,
        ea=ea,
        address_field=address_field,
        operand=operand_value,
        alu_op=alu_op,
        alu_result=alu_result,
        alu_carry=alu_carry,
        r_next=r_next,
        jump=jump,
        next_k=next_k,
        next_h=next_h,
        writes=tuple(sorted(writes)),
        unknown=tuple(sorted(unknown)),
    )


def step(bank, halfword, *, operand=None):
    """Evaluate one half-word through a fresh circuit without clocking bank."""
    if not isinstance(bank, RegisterBank):
        raise TypeError("bank must be register_map.RegisterBank")
    halfword = _check_halfword(halfword)
    operand_value, operand_unknown, unknown_level = _normalise_operand(operand)

    circuit = build_circuit()
    inputs = {}
    inputs.update(bus_inputs("h", 24, halfword))
    for index in range(1, 16):
        inputs.update(bus_inputs(
            f"m{index}_", 15, int(bank.register(f"M{index}").value) & MASK15))
    inputs.update(bus_inputs(
        "c", 15, int(bank.register("C").value) & MASK15))
    inputs["apply_c"] = int(bank.register("ApplyC").value) & 1
    inputs.update(bus_inputs(
        "k", 15, int(bank.register("K").value) & MASK15))
    inputs["kh"] = int(bank.register("H").value) & 1
    inputs.update(bus_inputs(
        "a", ALU_WIDTH, int(bank.register("A").value) & MASK48))
    if operand_unknown:
        inputs.update({f"o{i}": unknown_level for i in range(ALU_WIDTH)})
    else:
        inputs.update(bus_inputs("o", ALU_WIDTH, operand_value & MASK48))

    outputs = circuit.evaluate(inputs)
    return _event_from_outputs(halfword, operand_value, operand_unknown,
                               outputs)


def _jsonable(value):
    if isinstance(value, Logic):
        return value.name
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class Mismatch:
    """One explicit disagreement with the equivalence/serial oracle."""

    field: str
    expected: object
    actual: object
    detail: str = ""

    def as_dict(self):
        return {
            "field": self.field,
            "expected": _jsonable(self.expected),
            "actual": _jsonable(self.actual),
            "detail": self.detail,
        }


@dataclass(frozen=True)
class EquivalenceCheck:
    """Aggregate of the directed 201-comparison equivalence run."""

    compared: int
    fields_checked: int
    mismatches: tuple
    vectors: int
    supported: tuple
    unsupported: tuple

    def report(self):
        return {
            "schema": SCHEMA,
            "block": "instruction_event",
            "compared": self.compared,
            "fields_checked": self.fields_checked,
            "mismatches": [mismatch.as_dict() for mismatch in self.mismatches],
            "mismatch_count": len(self.mismatches),
            "vectors": self.vectors,
            "supported": list(self.supported),
            "unsupported": list(self.unsupported),
            "resources": resource_summary(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
        }


def _restore_bank(bank, snapshot):
    bank.clock({
        (name, index): value
        for name, cells in snapshot.items()
        for index, value in enumerate(cells)
    })


def _report_writes(writes):
    return tuple(
        (entry["register"], entry["index"], entry["value"])
        for entry in writes
    )


def _base_fields(report):
    fields = report.get("fields", {})
    return {
        "name": fields.get("name"),
        "addr": fields.get("addr"),
        "reg": fields.get("reg"),
        "is_long": fields.get("is_long"),
        "kind": fields.get("kind"),
        "op_index": fields.get("index"),
        "address_field": report.get("address_field"),
        "ea": report.get("ea"),
        "operand": report.get("operand"),
    }


def _known_fields(report):
    alu = report.get("alu", {})
    nxt = report.get("next", {})
    data = _base_fields(report)
    data.update({
        "alu_op": alu.get("op"),
        "alu_result": alu.get("result"),
        "alu_carry": alu.get("carry"),
        "jump": report.get("jump"),
        "next_k": nxt.get("k"),
        "next_h": nxt.get("h"),
        "writes": _report_writes(report.get("writes", ())),
    })
    if data["name"] == "xtr":
        data["r_next"] = report.get("mode", {}).get("r_next")
    return data


def _unknown_fields(report):
    data = _base_fields(report)
    unknown = tuple(report.get("unknown", ()))
    data["unknown.operand"] = "operand" in unknown
    data["writes.unknown"] = _report_writes(report.get("writes", ()))
    if data["name"] in ("a+x", "a-x", "xta"):
        data["alu_result"] = report.get("alu", {}).get("result")
        data["unknown.alu_result"] = "alu_result" in unknown
    if data["name"] == "xtr":
        data["r_next"] = report.get("mode", {}).get("r_next")
        data["unknown.r_next"] = "r_next" in unknown
    return data


def _fields_for(report, unknown):
    return _unknown_fields(report) if unknown else _known_fields(report)


def check_equivalence(bank=None, scenarios=None, *, reference=None):
    """Cross-check the NAND slice against InstructionEventEquivalence.

    The harness compares its event step with the serial executor first; only
    after it reports zero mismatches are its observed fields compared with the
    fresh NAND circuit.  Caller state is snapshotted and restored.
    """
    if bank is not None and not isinstance(bank, RegisterBank):
        raise TypeError("bank must be register_map.RegisterBank")
    bank = bank if bank is not None else register_bank()
    harness = InstructionEventEquivalence(bank)
    scenarios = DEFAULT_SCENARIOS if scenarios is None else tuple(scenarios)

    compared = fields_checked = 0
    mismatches = []
    supported = set()
    unsupported = set()
    for scenario in scenarios:
        before = bank.snapshot()
        cells = dict(scenario.state)
        if cells:
            bank.clock(cells)
        try:
            result = harness.check_scenario(scenario, reference=reference)
            compared += result.compared
            for mismatch in result.mismatches:
                mismatches.append(Mismatch(
                    f"oracle.{mismatch.field}", mismatch.expected,
                    mismatch.actual, scenario.label or scenario.name))

            if not result.supported:
                unsupported.add(result.name)
                try:
                    step(bank, scenario.halfword, operand=scenario.operand)
                except UnsupportedInstruction:
                    pass
                else:
                    mismatches.append(Mismatch(
                        "unsupported", True, False,
                        scenario.label or scenario.name))
                continue

            event_report = result.observed["event"]
            unknown = result.observed["serial"] is None
            net_operand = (scenario.operand if unknown
                           else event_report["operand"])
            netlist_event = step(bank, scenario.halfword, operand=net_operand)
            supported.add(netlist_event.name)

            expected = _fields_for(event_report, unknown)
            actual = _fields_for(netlist_event.report(), unknown)
            for field in sorted(set(expected) | set(actual)):
                fields_checked += 1
                if expected.get(field) != actual.get(field):
                    mismatches.append(Mismatch(
                        field, expected.get(field), actual.get(field),
                        scenario.label or scenario.name))
        finally:
            _restore_bank(bank, before)

    return EquivalenceCheck(
        compared=compared,
        fields_checked=fields_checked,
        mismatches=tuple(mismatches),
        vectors=len(scenarios),
        supported=tuple(sorted(supported)),
        unsupported=tuple(sorted(unsupported)),
    )


def resource_summary():
    """NAND/package/depth totals taken directly from a fresh Circuit."""
    resources = build_circuit().resources()
    packages = resources["quad_nand_packages"]
    return {
        "nand_gates": resources["nand_gates"],
        "packages": packages,
        "quad_nand_packages": packages,
        "depth": resources["max_logic_depth"],
        "max_logic_depth": resources["max_logic_depth"],
        "unused_nand_sections": resources["unused_nand_sections"],
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "part": PART,
        "max_internal_input_loads": resources["max_internal_input_loads"],
        "scope": "functional four-NAND package allocation, not an electrical BOM",
    }


def report(bank=None, scenarios=None, *, reference=None):
    """Aggregate schema/report for the observe-only NAND event slice."""
    return check_equivalence(bank, scenarios, reference=reference).report()


__all__ = (
    "ASSUMPTIONS",
    "EquivalenceCheck",
    "Mismatch",
    "NetlistEvent",
    "SCHEMA",
    "SUPPORTED_OPS",
    "UNMODELLED",
    "build_circuit",
    "check_equivalence",
    "report",
    "resource_summary",
    "step",
)
