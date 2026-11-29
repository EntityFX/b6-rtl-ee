"""Explicit NAND observe/reference network for the BESM-6 gate-level core.

The canonical :class:`chips.vcore.GateCore` and the canonical 52-bit
``au.datapath`` remain the only owners of state and execution.  This module
builds one fresh acyclic ``Circuit`` that *proposes*:

* the bit primitives used by ``GateCore`` (NAND/NOT/AND/OR/XOR/MUX/full adder);
* all eight project ALU operations (PASS_A, PASS_B, ADD, SUB, REVSUB, AND, OR,
  XOR) over two 52-bit operand buses;
* load/hold next-state bits for the A/Y/K/M/H/R registers implemented by
  canonical :class:`chips.vcore.VRegister` cells, plus hardwired M0;
* an explicit reset proposal that clears every modelled register next state.

All comparisons run against **private** canonical instances created here; an
object supplied by a caller is only read, never clocked or written.  Every
mismatch is recorded explicitly.  X/Z levels stay unknown in the NAND graph:
they are never silently converted to zero, and a binary comparison with an
unknown output is an explicit refusal.

This is not a second executor and does not replace the ALU options in
``vcore``/``candidate_models``.  No gate delay, clock period, frequency,
electrical pinout or certified part datum is asserted; ``verified`` stays
False and ``timing_status`` is ``"unknown"``.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import (  # noqa: E402
    Circuit, Logic, and2, bus_inputs, bus_value, full_adder, mux2, not1,
    or2, xor2,
)
from vcore import (  # noqa: E402
    ADD, AND, MASK15, MASK48, MASK52, OR, PASS_A, PASS_B, REVSUB, SUB, XOR,
    GateCore, FULL_ADD as VCORE_FULL_ADD, NAND as VCORE_NAND,
    NOT as VCORE_NOT, AND2 as VCORE_AND2, OR2 as VCORE_OR2,
    MUX2 as VCORE_MUX2, XOR2 as VCORE_XOR2,
)

SCHEMA = "besm6-vcore-netlist-v1"
BLOCK = "vcore: GateCore/VRegister primitives and 52-bit ALU operations"
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"

WORD_BITS = 52
OP_BITS = 4                       # 3 op bits + explicit room for refusal
M_INDEX_BITS = 4                  # indexes M0..M15 explicitly

# Canonical project op codes from chips.vcore (not K584 passport mnemonics).
OP_ORDER = (PASS_A, PASS_B, ADD, SUB, REVSUB, AND, OR, XOR)
OP_NAMES = ("PASS_A", "PASS_B", "ADD", "SUB", "REVSUB", "AND", "OR", "XOR")
OPS_BY_NAME = dict(zip(OP_NAMES, OP_ORDER))
NAMES_BY_OP = dict(zip(OP_ORDER, OP_NAMES))

ARITHMETIC_OPS = frozenset((ADD, SUB, REVSUB))
REG_WIDTHS = {"A": 48, "Y": 48, "K": 15, "M": 15, "H": 1, "R": 6}
REG_PREFIX = {"A": "regA", "Y": "regY", "K": "regK", "M": "regM",
              "H": "regH", "R": "regR"}
M_SLOTS = 16

ASSUMPTIONS = (
    "GateCore, its RegisterBank/VRegister cells and the canonical 52-bit "
    "au.datapath remain the only state and execution owners; this NAND graph "
    "is an observe/reference proposal, not a second executor.",
    "The ALU op code is a project code from chips.vcore (PASS_A, PASS_B, ADD, "
    "SUB, REVSUB, AND, OR, XOR); K584/K155 microcode and ALU options in "
    "candidate_models are neither decoded nor replaced here.",
    "Arithmetic uses a 52-bit ripple network of canonical netlist.full_adder "
    "nodes; SUB inverts B with carry-in one and REVSUB swaps operands while "
    "inverting the original A, exactly as chips.vcore.alu52 does.",
    "The arithmetic carry expectation is recomputed from the canonical "
    "vcore.FULL_ADD primitive by the harness; it is not taken from this graph "
    "as an independent executor.",
    "Register next-state bits model VRegister load/hold at logical bit level: "
    "load=0 holds Q, load=1 takes the already-masked D bus; M0 stays hardwired "
    "zero and canonical setm() also clears it.",
    "A/Y are 48-bit, K/M are 15-bit, H is 1-bit and R is 6-bit cells; "
    "operand buses are 52 bits wide, so width boundaries are represented "
    "explicitly instead of being truncated by the circuit.",
    "GateCore has no reset method.  The reset proposal zeroes every modelled "
    "register next-state bit; the canonical comparison performs the equivalent "
    "property/setm writes on a private core only.",
    "X/Z levels propagate through NAND nodes as Logic.X where the value is "
    "not determined; a binary comparison meeting X/Z is refused, never read "
    "as zero.",
    "KR1554LA3 is a functional four-section NAND package allocation measured "
    "from a fresh Circuit; no pinout, propagation delay, setup/hold, fan-out "
    "or voltage is claimed.",
)

UNMODELLED = (
    "instruction decoding, step_half/run, memory and guest program execution",
    "the folded ALU option path (candidate_models.FoldedALU52) and all ALU "
    "timing/cycle counts",
    "physical register cells, clock distribution, latch enable waveforms and "
    "real DFF implementations",
    "gate delays, setup/hold, skew, fan-out, output loading, routing and power",
    "certified part data, physical pinout, an electrical BOM and a frequency "
    "claim",
    "S7 attachment, extracodes, interrupts and any host/BlockIo service",
    "a second register bank, a second ALU controller or a second core",
)


class UnsupportedVCoreCase(RuntimeError):
    """Explicit refusal of an op, signal, case or comparison outside the model."""


def operation_code(operation):
    """Return the canonical 0..7 op code, or refuse explicitly."""
    if type(operation) is str:
        try:
            return OPS_BY_NAME[operation]
        except KeyError as error:
            raise UnsupportedVCoreCase(
                f"unknown ALU operation: {operation!r}") from error
    if type(operation) is int and 0 <= operation < len(OP_ORDER):
        return operation
    raise UnsupportedVCoreCase(f"unknown ALU operation code: {operation!r}")


# ------------------------------------------------------------------- helpers
def _and_reduce(c, wires):
    current = tuple(wires)
    if not current:
        return c.one
    while len(current) > 1:
        current = tuple(
            and2(c, current[i], current[i + 1])
            if i + 1 < len(current) else current[i]
            for i in range(0, len(current), 2)
        )
    return current[0]


def _or_reduce(c, wires):
    current = tuple(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        current = tuple(
            or2(c, current[i], current[i + 1])
            if i + 1 < len(current) else current[i]
            for i in range(0, len(current), 2)
        )
    return current[0]


def _decode_equal(c, bits, code):
    """One-hot term for ``code`` on an LSB-first binary bus."""
    if type(code) is not int or not 0 <= code < (1 << len(bits)):
        raise ValueError("op code does not fit the input bus")
    terms = [bit if (code >> index) & 1 else not1(c, bit)
             for index, bit in enumerate(bits)]
    return _and_reduce(c, terms)


def _select8(c, terms, candidates):
    """Pick one of eight one-hot-gated candidates with a NAND mux chain."""
    if len(terms) != 8 or len(candidates) != 8:
        raise ValueError("eight op terms and eight candidates are required")
    value = candidates[0]
    for select, candidate in zip(terms[1:], candidates[1:]):
        value = mux2(c, select, value, candidate)
    return value


def _register_bus(c, prefix, width, reset, force_zero=None):
    """Load/hold register slice with an explicit reset-to-zero proposal."""
    d = c.input_bus(f"{prefix}_d", width)
    q = c.input_bus(f"{prefix}_q", width)
    load = c.input(f"{prefix}_load")
    held_or_loaded = tuple(mux2(c, load, q[i], d[i]) for i in range(width))
    cleared = tuple(mux2(c, reset, held_or_loaded[i], c.zero)
                    for i in range(width))
    if force_zero is None:
        next_bits = cleared
    else:
        # M0 is wiring in the canonical RegisterBank, not a flip-flop.
        next_bits = tuple(mux2(c, force_zero, cleared[i], c.zero)
                          for i in range(width))
    c.output_bus(f"{prefix}_next", next_bits)


# ------------------------------------------------------------------ netlist
def build_circuit():
    """Build one fresh acyclic NAND network for primitives, ALU and registers."""
    c = Circuit("besm6-vcore-netlist")

    # ── GateCore bit primitives ─────────────────────────────────────────────
    bit_a = c.input("bit_a")
    bit_b = c.input("bit_b")
    bit_cin = c.input("bit_cin")
    bit_sel = c.input("bit_sel")
    prim_sum, prim_carry = full_adder(c, bit_a, bit_b, bit_cin)
    c.output("primitive_nand", c.nand(bit_a, bit_b))
    c.output("primitive_not", not1(c, bit_a))
    c.output("primitive_and", and2(c, bit_a, bit_b))
    c.output("primitive_or", or2(c, bit_a, bit_b))
    c.output("primitive_xor", xor2(c, bit_a, bit_b))
    c.output("primitive_mux", mux2(c, bit_sel, bit_a, bit_b))
    c.output("primitive_sum", prim_sum)
    c.output("primitive_carry", prim_carry)

    # ── op decode ───────────────────────────────────────────────────────────
    op = c.input_bus("op", OP_BITS)
    terms = tuple(_decode_equal(c, op, code) for code in OP_ORDER)
    c.output("unsupported_op", not1(c, _or_reduce(c, terms)))

    a_bus = c.input_bus("a", WORD_BITS)
    b_bus = c.input_bus("b", WORD_BITS)
    revsub = terms[OP_ORDER.index(REVSUB)]
    invert_b = or2(c, terms[OP_ORDER.index(SUB)], revsub)
    arithmetic = or2(c, terms[OP_ORDER.index(ADD)],
                     or2(c, terms[OP_ORDER.index(SUB)], revsub))
    carry = or2(c, terms[OP_ORDER.index(SUB)], revsub)

    # ── 52-bit arithmetic path ──────────────────────────────────────────────
    sums = []
    for index in range(WORD_BITS):
        left = mux2(c, revsub, a_bus[index], b_bus[index])
        b_or_not = mux2(c, invert_b, b_bus[index], not1(c, b_bus[index]))
        right = mux2(c, revsub, b_or_not, not1(c, a_bus[index]))
        bit_sum, carry = full_adder(c, left, right, carry)
        sums.append(bit_sum)
    c.output("alu_carry", and2(c, arithmetic, carry))

    # ── per-bit logical/pass path and op selection ─────────────────────────
    result = []
    for index in range(WORD_BITS):
        av, bv = a_bus[index], b_bus[index]
        candidates = (
            av, bv, sums[index], sums[index], sums[index],
            and2(c, av, bv), or2(c, av, bv), xor2(c, av, bv),
        )
        result.append(_select8(c, terms, candidates))
    c.output_bus("result", result)

    # ── VRegister load/hold slices and reset proposal ──────────────────────
    reset = c.input("reset")
    c.output("reset_clear", and2(c, reset, c.one))
    m_index = c.input_bus("m_index", M_INDEX_BITS)
    m0_selected = _decode_equal(c, m_index, 0)
    for name, width in REG_WIDTHS.items():
        _register_bus(c, REG_PREFIX[name], width, reset,
                      force_zero=m0_selected if name == "M" else None)
    c.output("m0_next", c.zero)
    return c


def resources(circuit=None):
    """Measure a fresh Circuit and add canonical package/depth aliases."""
    c = build_circuit() if circuit is None else circuit
    if not isinstance(c, Circuit):
        raise TypeError("circuit must be a netlist.Circuit")
    measured = c.resources()
    return {
        **measured,
        "packages": measured["quad_nand_packages"],
        "depth": measured["max_logic_depth"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
    }


# -------------------------------------------------------------------- cases
@dataclass(frozen=True)
class OperationCase:
    """One directed/boundary/random ALU comparison on a private core."""

    name: str
    op: object
    a: int
    b: int
    family: str = "directed"

    def __post_init__(self):
        operation_code(self.op)
        if type(self.a) is not int or not 0 <= self.a < (1 << WORD_BITS):
            raise ValueError(f"operand A out of 52-bit range: {self.a!r}")
        if type(self.b) is not int or not 0 <= self.b < (1 << WORD_BITS):
            raise ValueError(f"operand B out of 52-bit range: {self.b!r}")
        if self.family not in ("directed", "boundary", "random"):
            raise ValueError(f"unsupported case family: {self.family!r}")


@dataclass(frozen=True)
class RegisterWrite:
    """One canonical register write/hold step with its NAND input bus."""

    name: str
    value: int = 0
    index: int = 0
    load: int = 1

    def __post_init__(self):
        if self.name not in REG_WIDTHS:
            raise ValueError(f"unknown register: {self.name!r}")
        if type(self.value) is not int or self.value < 0:
            raise ValueError("register value must be a non-negative integer")
        if type(self.index) is not int or not 0 <= self.index < M_SLOTS:
            raise ValueError("M index must be in 0..15")
        if type(self.load) is not int or self.load not in (0, 1):
            raise ValueError("load must be 0 or 1")


@dataclass(frozen=True)
class RegisterCase:
    """A named sequence applied to a private canonical core."""

    name: str
    steps: tuple
    family: str = "directed"

    def __post_init__(self):
        if not self.steps or any(not isinstance(step, RegisterWrite)
                                 for step in self.steps):
            raise ValueError("steps must be a non-empty tuple of RegisterWrite")
        if self.family not in ("directed", "boundary", "random"):
            raise ValueError(f"unsupported case family: {self.family!r}")


@dataclass(frozen=True)
class ResetCase:
    """Zeroing proposal compared with canonical property/setm writes."""

    name: str = "reset"


def zero_snapshot():
    return {"a": 0, "y": 0, "k": 0, "h": 0, "r": 0,
            "m": (0,) * M_SLOTS, "alu_ticks": 0}


def snapshot(core):
    """Read a canonical GateCore without mutating it."""
    if not isinstance(core, GateCore):
        raise TypeError("core must be a chips.vcore.GateCore")
    return {
        "a": core.a, "y": core.y, "k": core.k,
        "h": core.half, "r": core.mode,
        "m": tuple(core.getm(index) for index in range(M_SLOTS)),
        "alu_ticks": core.alu_ticks,
    }


def require_binary(field, expected, actual):
    if expected not in (0, 1) or actual not in (0, 1):
        raise UnsupportedVCoreCase(
            f"non-binary comparison in {field}: expected={expected!r}, "
            f"actual={actual!r}")


def _level(value):
    if value is Logic.ONE:
        return 1
    if value is Logic.ZERO:
        return 0
    if isinstance(value, Logic):
        return value.name
    raise UnsupportedVCoreCase(f"not a four-state NAND output: {value!r}")


def _canonical_carry(a, b, op):
    """Reference carry from canonical vcore.FULL_ADD; no state is involved."""
    if op not in ARITHMETIC_OPS:
        return 0
    left, right, carry = a, b, 0
    if op == SUB:
        right = (~b) & MASK52
        carry = 1
    elif op == REVSUB:
        left, right, carry = b, (~a) & MASK52, 1
    for index in range(WORD_BITS):
        _sum, carry = VCORE_FULL_ADD((left >> index) & 1,
                                     (right >> index) & 1, carry)
    return carry


# ------------------------------------------------------------------ harness
class VCoreNetlist:
    """Compare the NAND proposals with private canonical vcore instances."""

    def __init__(self, *, seed=0x56434F52, reference=None):
        if type(seed) is not int or seed < 0:
            raise ValueError("seed must be a non-negative integer")
        if reference is not None and not callable(reference):
            raise TypeError("reference must be callable or None")
        self.seed = seed
        self.reference = reference
        self.circuit = build_circuit()
        self.core = GateCore([0] * 32)
        self.reset_observations()

    def reset_observations(self):
        self.cases = 0
        self._compared = 0
        self.mismatches = []
        self._families = {"directed": 0, "boundary": 0, "random": 0}
        self._operations = {name: 0 for name in OP_NAMES}
        self._outcomes = {"applied": 0, "refused": 0}
        return self

    @property
    def compared(self):
        return self._compared

    def resources(self):
        return resources(self.circuit)

    def _compare(self, case, field, expected, actual):
        self._compared += 1
        if expected != actual:
            self.mismatches.append({
                "case": case, "field": field,
                "expected": expected, "observed": actual,
                "index": len(self.mismatches),
            })
            return False
        return True

    # ------------------------------------------------------------ input maps
    @staticmethod
    def make_inputs(state=None, *, op=PASS_A, a=0, b=0,
                    bit_a=0, bit_b=0, bit_cin=0, bit_sel=0, reset=0,
                    write=None):
        """Complete binary input map for ``Circuit.evaluate``."""
        state = zero_snapshot() if state is None else dict(state)
        code = operation_code(op)
        if type(a) is not int or not 0 <= a < (1 << WORD_BITS):
            raise ValueError("operand A does not fit the 52-bit input bus")
        if type(b) is not int or not 0 <= b < (1 << WORD_BITS):
            raise ValueError("operand B does not fit the 52-bit input bus")
        for name, value in (("bit_a", bit_a), ("bit_b", bit_b),
                            ("bit_cin", bit_cin), ("bit_sel", bit_sel),
                            ("reset", reset)):
            if type(value) is not int or value not in (0, 1):
                raise ValueError(f"{name} must be 0 or 1")
        if write is not None and not isinstance(write, RegisterWrite):
            raise TypeError("write must be a RegisterWrite or None")

        values = {}
        values.update(bus_inputs("op", OP_BITS, code))
        values.update(bus_inputs("a", WORD_BITS, a))
        values.update(bus_inputs("b", WORD_BITS, b))
        values["bit_a"] = bit_a
        values["bit_b"] = bit_b
        values["bit_cin"] = bit_cin
        values["bit_sel"] = bit_sel
        values["reset"] = reset
        m_index = write.index if write is not None and write.name == "M" else 0
        values.update(bus_inputs("m_index", M_INDEX_BITS, m_index))

        for name, width in REG_WIDTHS.items():
            prefix = REG_PREFIX[name]
            if name == "M" and write is not None and write.name == "M":
                q = state["m"][write.index]
            elif name == "M":
                q = state["m"][0]
            else:
                q = state[name.lower()]
            d, load = 0, 0
            if write is not None and write.name == name:
                d = write.value & ((1 << width) - 1)
                load = write.load
            values.update(bus_inputs(f"{prefix}_q", width, q))
            values.update(bus_inputs(f"{prefix}_d", width, d))
            values[f"{prefix}_load"] = load
        return values

    # ----------------------------------------------------------------- probe
    def probe(self, inputs, circuit=None):
        """Evaluate strictly binary inputs; refuse X/Z and unknown op codes."""
        circuit = self.circuit if circuit is None else circuit
        if not isinstance(circuit, Circuit):
            raise TypeError("circuit must be a netlist.Circuit")
        outputs = circuit.evaluate(inputs)
        if outputs["unsupported_op"] is not Logic.ZERO:
            raise UnsupportedVCoreCase(
                "unknown ALU operation code reached the circuit")
        return {
            "unsupported_op": self._bit(outputs, "unsupported_op"),
            "result": self._bus(outputs, "result", WORD_BITS),
            "alu_carry": self._bit(outputs, "alu_carry"),
            "primitive_nand": self._bit(outputs, "primitive_nand"),
            "primitive_not": self._bit(outputs, "primitive_not"),
            "primitive_and": self._bit(outputs, "primitive_and"),
            "primitive_or": self._bit(outputs, "primitive_or"),
            "primitive_xor": self._bit(outputs, "primitive_xor"),
            "primitive_mux": self._bit(outputs, "primitive_mux"),
            "primitive_sum": self._bit(outputs, "primitive_sum"),
            "primitive_carry": self._bit(outputs, "primitive_carry"),
            "regA_next": self._bus(outputs, "regA_next", REG_WIDTHS["A"]),
            "regY_next": self._bus(outputs, "regY_next", REG_WIDTHS["Y"]),
            "regK_next": self._bus(outputs, "regK_next", REG_WIDTHS["K"]),
            "regM_next": self._bus(outputs, "regM_next", REG_WIDTHS["M"]),
            "regH_next": self._bus(outputs, "regH_next", REG_WIDTHS["H"]),
            "regR_next": self._bus(outputs, "regR_next", REG_WIDTHS["R"]),
            "m0_next": self._bit(outputs, "m0_next"),
            "reset_clear": self._bit(outputs, "reset_clear"),
        }

    @staticmethod
    def _bit(outputs, name):
        level = outputs[name]
        if level not in (Logic.ZERO, Logic.ONE):
            raise UnsupportedVCoreCase(
                f"output {name} is not binary: {_level(level)!r}")
        return int(level is Logic.ONE)

    @classmethod
    def _bus(cls, outputs, name, width):
        try:
            return bus_value(outputs, name, width)
        except ValueError as error:
            raise UnsupportedVCoreCase(
                f"output bus {name} is not binary: {error}") from error

    # ------------------------------------------------------------ comparisons
    def compare_primitives(self):
        """Exhaustive binary cross-check against canonical vcore primitives."""
        for av in (0, 1):
            for bv in (0, 1):
                for cin in (0, 1):
                    for sel in (0, 1):
                        inputs = self.make_inputs(
                            bit_a=av, bit_b=bv, bit_cin=cin, bit_sel=sel)
                        got = self.probe(inputs)
                        expected_sum, expected_carry = VCORE_FULL_ADD(av, bv, cin)
                        expected = {
                            "primitive_nand": VCORE_NAND(av, bv),
                            "primitive_not": VCORE_NOT(av),
                            "primitive_and": VCORE_AND2(av, bv),
                            "primitive_or": VCORE_OR2(av, bv),
                            "primitive_xor": VCORE_XOR2(av, bv),
                            "primitive_mux": VCORE_MUX2(sel, av, bv),
                            "primitive_sum": expected_sum,
                            "primitive_carry": expected_carry,
                        }
                        for field, value in expected.items():
                            self._compare("primitives", field, value,
                                          got[field])
        self._families["directed"] += 1
        return self

    def compare_operation(self, case):
        """Delegate execution to a private GateCore and compare the proposal."""
        if not isinstance(case, OperationCase):
            raise TypeError("case must be an OperationCase")
        code = operation_code(case.op)
        inputs = self.make_inputs(op=code, a=case.a, b=case.b)
        got = self.probe(inputs)
        expected = (self.core.compute(case.a, case.b, code)
                    if self.reference is None
                    else self.reference(self.core, case.a, case.b, code))
        if type(expected) is not int or not 0 <= expected < (1 << WORD_BITS):
            raise TypeError("ALU reference must return a 52-bit integer")
        self._compare(case.name, "result", expected, got["result"])
        self._compare(case.name, "alu_carry", _canonical_carry(
            case.a, case.b, code), got["alu_carry"])
        self._compare(case.name, "unsupported_op", 0,
                      got["unsupported_op"])
        self._operations[NAMES_BY_OP[code]] += 1
        self._families[case.family] += 1
        self._outcomes["applied"] += 1
        return self

    @staticmethod
    def _apply_register_write(core, write):
        """Apply one canonical write/hold step to a private core only."""
        width = REG_WIDTHS[write.name]
        value = write.value & ((1 << width) - 1)
        if write.name == "M":
            if write.load:
                core.setm(write.index, value)
            else:
                core.registers.register(f"M{write.index}").clock(
                    value, load=0)
            return
        core.registers.register(write.name).clock(value, load=write.load)

    def compare_register_case(self, case):
        """Compare every proposed register next state with a private core."""
        if not isinstance(case, RegisterCase):
            raise TypeError("case must be a RegisterCase")
        core = GateCore([0] * 32)
        for step in case.steps:
            before = snapshot(core)
            inputs = self.make_inputs(before, write=step)
            got = self.probe(inputs)
            self._apply_register_write(core, step)
            after = snapshot(core)
            index = step.index if step.name == "M" else 0
            expected = {
                "regA_next": after["a"],
                "regY_next": after["y"],
                "regK_next": after["k"],
                "regM_next": after["m"][index],
                "regH_next": after["h"],
                "regR_next": after["r"],
                "m0_next": after["m"][0],
                "reset_clear": 0,
                "unsupported_op": 0,
            }
            for field, value in expected.items():
                self._compare(case.name, field, value, got[field])
            self._outcomes["applied"] += 1
        self._families[case.family] += 1
        return self

    def compare_reset(self):
        """Compare the reset proposal with canonical zero writes on a private core."""
        core = GateCore([0] * 32)
        core.a = 0x123456789ABC
        core.y = MASK48
        core.k = MASK15
        core.setm(7, MASK15)
        core.half = 1
        core.mode = MASK15
        before = snapshot(core)
        got = self.probe(self.make_inputs(before, reset=1))
        core.a = 0
        core.y = 0
        core.k = 0
        core.half = 0
        core.mode = 0
        for index in range(M_SLOTS):
            core.setm(index, 0)
        after = snapshot(core)
        expected = {
            "regA_next": after["a"], "regY_next": after["y"],
            "regK_next": after["k"], "regM_next": after["m"][0],
            "regH_next": after["h"], "regR_next": after["r"],
            "m0_next": after["m"][0], "reset_clear": 1,
            "unsupported_op": 0,
        }
        for field, value in expected.items():
            self._compare("reset", field, value, got[field])
        self._families["directed"] += 1
        self._outcomes["applied"] += 1
        return self

    # ---------------------------------------------------------------- reporting
    def run(self, cases=None):
        selected = list(self.build_cases() if cases is None else cases)
        self.reset_observations()
        self.compare_primitives()
        for case in selected:
            if isinstance(case, OperationCase):
                self.compare_operation(case)
            elif isinstance(case, RegisterCase):
                self.compare_register_case(case)
            elif isinstance(case, ResetCase):
                self.compare_reset()
            else:
                raise TypeError(f"unsupported case object: {case!r}")
            self.cases += 1
        return self.report()

    def report(self):
        return {
            "schema": SCHEMA,
            "block": BLOCK,
            "compared": self.compared,
            "mismatches": [dict(item) for item in self.mismatches],
            "mismatch_count": len(self.mismatches),
            "cases": self.cases,
            "coverage": dict(self._families),
            "operations": dict(self._operations),
            "outcomes": dict(self._outcomes),
            "resources": self.resources(),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "verified": False,
            "state_owner": "chips.vcore.GateCore / chips.register_map.RegisterBank",
            "scope": ("observe/reference NAND proposals; canonical core, "
                      "VRegister cells and 52-bit au.datapath are unchanged"),
        }

    # ---------------------------------------------------------- case builders
    @staticmethod
    def build_operation_cases():
        directed, boundary = [], []
        pairs = ((10, 20), (20, 30), (0, MASK52), (MASK52, 1),
                 (1 << 51, 1 << 51), (0xF0F0, 0x0FF0))
        for code, name in zip(OP_ORDER, OP_NAMES):
            for number, (a, b) in enumerate(pairs):
                directed.append(OperationCase(
                    f"directed:{name}:{number}", code, a, b, "directed"))
            for number, value in enumerate((0, 1, MASK48, MASK48 + 1,
                                            1 << 51, MASK52 - 1, MASK52)):
                boundary.append(OperationCase(
                    f"boundary:{name}:lo{number}", code, value, 0, "boundary"))
                boundary.append(OperationCase(
                    f"boundary:{name}:hi{number}", code, 0, value, "boundary"))
        return directed, boundary

    @staticmethod
    def build_register_cases():
        directed = [
            RegisterCase("reg:a_write", (
                RegisterWrite("A", 0x123456789ABC),
                RegisterWrite("A", MASK52, load=0),
                RegisterWrite("A", MASK48),
            )),
            RegisterCase("reg:y_write", (
                RegisterWrite("Y", 0xFEDCBA987654),
                RegisterWrite("Y", 0, load=0),
            )),
            RegisterCase("reg:k_write", (
                RegisterWrite("K", MASK52),
                RegisterWrite("K", 7, load=0),
            )),
            RegisterCase("reg:m_slots", (
                RegisterWrite("M", 0x7FFF, index=1),
                RegisterWrite("M", MASK52, index=1, load=0),
                RegisterWrite("M", 321, index=15),
                RegisterWrite("M", 999, index=0),
            )),
            RegisterCase("reg:h_r", (
                RegisterWrite("H", 1),
                RegisterWrite("H", 0xFF, load=0),
                RegisterWrite("R", MASK52),
                RegisterWrite("R", 0x2A, load=0),
            )),
        ]
        boundary = [
            RegisterCase(f"reg:boundary:{name}:{value:x}", (
                RegisterWrite(name, value, index=15 if name == "M" else 0),
            ), "boundary")
            for name, width in REG_WIDTHS.items()
            for value in (0, 1, (1 << width) - 1, 1 << width, MASK52)
        ]
        rng = random.Random(0x56434352)
        random_cases = []
        for number in range(12):
            steps = []
            for _ in range(rng.randint(2, 5)):
                name = rng.choice(tuple(REG_WIDTHS))
                steps.append(RegisterWrite(
                    name=name,
                    value=rng.choice((0, 1, MASK52, rng.getrandbits(52))),
                    index=rng.randrange(M_SLOTS),
                    load=rng.randrange(2),
                ))
            random_cases.append(RegisterCase(
                f"random:reg:{number:02d}", tuple(steps), "random"))
        return directed, boundary, random_cases

    def build_cases(self):
        directed_ops, boundary_ops = self.build_operation_cases()
        directed_regs, boundary_regs, random_regs = self.build_register_cases()
        rng = random.Random(self.seed)
        random_ops = []
        for number in range(32):
            random_ops.append(OperationCase(
                f"random:alu:{number:02d}",
                rng.choice(OP_ORDER), rng.getrandbits(WORD_BITS),
                rng.getrandbits(WORD_BITS), "random"))
        return (tuple(directed_ops) + tuple(directed_regs)
                + tuple(boundary_ops) + tuple(boundary_regs)
                + tuple(random_ops) + tuple(random_regs) + (ResetCase(),))


def check_equivalence(reference=None):
    """Run deterministic directed/boundary/pseudorandom private comparisons."""
    return VCoreNetlist(reference=reference).run()


def report(reference=None):
    """Deterministic aggregate observe-only report."""
    return check_equivalence(reference=reference)


def export_json(path, *, reference=None):
    """Deterministic create-only JSON export; never overwrites an existing file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema": SCHEMA, "report": report(reference=reference)}
    text = json.dumps(payload, ensure_ascii=False, indent=2,
                      sort_keys=True) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    return path


__all__ = (
    "ASSUMPTIONS", "ARITHMETIC_OPS", "BLOCK", "M_INDEX_BITS", "NAMES_BY_OP", "OP_BITS",
    "OP_NAMES", "OP_ORDER", "OPS_BY_NAME", "PART", "SCHEMA",
    "SECTIONS_PER_PACKAGE", "TIMING_STATUS", "UNMODELLED", "WORD_BITS",
    "OperationCase", "RegisterCase", "RegisterWrite", "ResetCase",
    "UnsupportedVCoreCase", "VCoreNetlist", "build_circuit",
    "check_equivalence", "export_json", "operation_code", "report",
    "require_binary", "resources", "snapshot", "zero_snapshot",
)
