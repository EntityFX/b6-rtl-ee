"""One instruction step expressed as events over the existing NAND circuits.

This module is deliberately *not* a second full interpreter. It connects one
24-bit half-word to the circuits that already exist:

* ``decode_block.build_decode_circuit`` extracts the register, address and
  opcode fields;
* ``address_unit.build_address_circuit`` forms
  ``(addr + M[reg] + C*ApplyC) mod 2**15``;
* ``alu_block.build_alu_circuit`` evaluates the simple integer add/sub path;
* ``frontend.build_kh_circuit`` derives the next K/H from the branch decision.

Only an explicit, small set of operations is executed (``SUPPORTED_OPS``).
Every other mnemonic raises :class:`UnsupportedInstruction`. The step reads the
shared :class:`register_map.RegisterBank` and never writes it: state changes are
returned as :class:`Write` records for a caller to commit. X and Z on the
operand boundary are propagated as unknown, never coerced to zero.

Timing policy matches ``event_loop``: only caller-supplied
``timing.GateTiming`` objects may produce nanoseconds. With no timing (or with
placeholder sources) ``timing_status`` is ``"unknown"``/``"partial"`` and every
nanosecond field is ``None``. The zero-delay simulation fallback is used for
logic only.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))

from address_unit import MASK15, IntCell, build_address_circuit  # noqa: E402
from alu_block import ALU_WIDTH, build_alu_circuit  # noqa: E402
from decode_block import OpcodeTable, build_decode_circuit  # noqa: E402
from event_loop import EventLoop  # noqa: E402
from frontend import build_kh_circuit  # noqa: E402
from machine_core import UnsupportedInstruction  # noqa: E402
from netlist import Logic, bus_inputs  # noqa: E402
from register_map import RegisterBank  # noqa: E402
from timing import GateTiming  # noqa: E402

SCHEMA = "besm6-instruction-event-v1"

MASK24 = (1 << 24) - 1
MASK48 = (1 << 48) - 1
MASK52 = (1 << ALU_WIDTH) - 1
MASK6 = 0x3F

# Stages whose circuits are wired to this step, in evaluation order.
STAGES = ("decode", "address", "alu", "kh")

# Explicitly supported guest operations.  Everything else raises.
#   vjm  : M[reg] <- K+1, jump to the C-modified address field
#   xtr  : R <- (operand >> 41) & 0x3F
#   xta  : A <- operand (transferred value; memory read supplied by caller)
#   a+x  : A <- (A + operand) mod 2**48 through the 52-bit NAND adder
#   a-x  : A <- (A - operand) mod 2**48 through the same adder
#   ita  : A <- M[EA & 0xF] (index-register transfer, no memory access)
SUPPORTED_OPS = ("a+x", "a-x", "ita", "vjm", "xta", "xtr")

ALU_OPS = {"a+x": "add", "a-x": "sub"}

# MachineCore decrements M15 before forming the operand address for these
# loads when the C-modified address field is zero and reg is 15.  That stack
# protocol is stateful and outside this combinational step, so it is rejected
# rather than computed with a different EA.
STACK_LOAD_OPS = {"a+x", "a-x", "xta"}

ASSUMPTIONS = (
    "One step is combinational: the circuits are evaluated from the supplied "
    "half-word and the current shared register bank; no register is clocked.",
    "The effective address is (addr + M[reg] + C*ApplyC) mod 2**15, matching "
    "the address-unit NAND network and the block-machine step order.",
    "C/ApplyC is consumed by the step; apply_c_after is 0 and the bank still "
    "holds the old flag until the caller commits the returned writes.",
    "Register updates are returned as Write records; the caller owns commit.",
    "Only explicit simple operations are executed; all other mnemonics raise "
    "UnsupportedInstruction instead of being guessed.",
    "Four-state levels are preserved: an X or Z operand makes the ALU result "
    "unknown, not zero.",
    "Only caller-supplied GateTiming objects produce nanoseconds; otherwise "
    "timing_status is unknown/partial and every ns field is None.",
)

UNMODELLED = (
    "memory, БРУС operand fetch and store buffers",
    "zero-operand shortcut and the addr=0/reg=15 stack-pop protocol",
    "floating arithmetic, exponent fields, mode-dependent BESM flags",
    "multiply, divide, shift, pack and other complex arithmetic",
    "extracodes, interrupts, protection checks and supervisor state",
    "multi-half-word instructions and instruction fetch sequencing",
    "register clocking, hazards and sequential state updates",
    "gate delays, fan-out, wire delay and electrical behaviour",
)


@dataclass(frozen=True)
class Write:
    """A next-state value the step would commit; never applied here."""

    register: str
    index: int
    value: int

    def as_tuple(self):
        return (self.register, self.index, self.value)

    def __iter__(self):
        return iter(self.as_tuple())

    def __len__(self):
        return 3

    def __getitem__(self, item):
        return self.as_tuple()[item]


@dataclass(frozen=True)
class TraceEntry:
    """One circuit value change, tagged with the stage that produced it."""

    stage: str
    time: float
    time_ns: float | None
    delta: int
    wire: str
    old: Logic
    new: Logic
    source: str

    def as_tuple(self):
        return (self.stage, self.time, self.wire, self.old, self.new,
                self.source, self.delta)

    def __iter__(self):
        return iter(self.as_tuple())

    def __len__(self):
        return 7

    def __getitem__(self, item):
        return self.as_tuple()[item]


@dataclass(frozen=True)
class StageTiming:
    """Reported status for one evaluated circuit."""

    stage: str
    gates: int
    timing_status: str
    horizon_ns: float | None

    def as_dict(self):
        return {
            "stage": self.stage,
            "gates": self.gates,
            "timing_status": self.timing_status,
            "horizon_ns": self.horizon_ns,
        }


@dataclass(frozen=True)
class InstructionEvent:
    """The observable result of one instruction step.

    ``writes`` is the proposed next state, not a mutation: the shared
    RegisterBank is only read.  ``unknown`` names every operand and circuit
    output that is X or Z.
    """

    halfword: int
    name: str
    addr: int
    reg: int
    is_long: bool
    kind: str
    op_index: int
    supported: bool
    ea: int | None
    address_field: int | None
    operand: int | None
    alu_op: str | None
    alu_result: int | None
    alu_carry: int | None
    r_in: int
    r_next: int | None
    jump: int | None
    next_k: int | None
    next_h: int | None
    writes: tuple[Write, ...]
    apply_c_in: bool
    apply_c_after: int
    trace: tuple[TraceEntry, ...]
    unknown: tuple[str, ...]
    timing_status: str
    timing_ns: float | None
    stages: tuple[StageTiming, ...]

    @classmethod
    def run(cls, bank, halfword, *, operand=None, gate_timing=None,
            max_events=200_000):
        """Convenience entry point; see :class:`InstructionEventUnit`."""
        unit = InstructionEventUnit(
            bank, gate_timing=gate_timing, max_events=max_events)
        return unit.step(halfword, operand=operand)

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
            "supported": self.supported,
            "ea": self.ea,
            "address_field": self.address_field,
            "operand": self.operand,
            "alu": {
                "op": self.alu_op,
                "result": self.alu_result,
                "carry": self.alu_carry,
                "width": 48,
            },
            "mode": {"r_in": self.r_in, "r_next": self.r_next},
            "jump": self.jump,
            "next": {"k": self.next_k, "h": self.next_h},
            "writes": [
                {"register": write.register, "index": write.index,
                 "value": write.value}
                for write in self.writes
            ],
            "apply_c": {
                "in": int(self.apply_c_in),
                "after": self.apply_c_after,
                "consumed": self.apply_c_in,
            },
            "trace": [
                {
                    "stage": entry.stage,
                    "time": entry.time,
                    "time_ns": entry.time_ns,
                    "delta": entry.delta,
                    "wire": entry.wire,
                    "old": entry.old.name,
                    "new": entry.new.name,
                    "source": entry.source,
                }
                for entry in self.trace
            ],
            "unknown": list(self.unknown),
            "timing": {
                "status": self.timing_status,
                "ns": self.timing_ns,
                "stages": [stage.as_dict() for stage in self.stages],
            },
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
        }


def supported_operations():
    """Mnemonics this step executes without raising UnsupportedInstruction."""
    return SUPPORTED_OPS


def register_bank():
    """Create the one shared bank this module reads (convenience for callers)."""
    return RegisterBank(IntCell)


def _check_halfword(halfword):
    if type(halfword) is not int or not 0 <= halfword <= MASK24:
        raise ValueError("Half-word must fit 24 bits")
    return halfword


def _normalize_operand(value):
    """Return ``(integer_or_None, is_unknown)`` without turning X/Z into 0."""
    if value is None:
        return None, True
    if isinstance(value, Logic):
        if value is Logic.ZERO:
            return 0, False
        if value is Logic.ONE:
            return 1, False
        return None, True
    if type(value) is int:
        if not 0 <= value <= MASK48:
            raise ValueError("Operand must fit 48 bits")
        return value, False
    if type(value) is str and value in ("X", "Z"):
        return None, True
    raise TypeError(
        "operand must be None, a 48-bit integer, Logic, or 'X'/'Z'")


def _bus_value(outputs, prefix, width):
    """Decode a bus without hiding unknown/high-impedance levels."""
    value = 0
    unknown = []
    for bit in range(width):
        level = outputs[f"{prefix}{bit}"]
        if level is Logic.ONE:
            value |= 1 << bit
        elif level is Logic.ZERO:
            continue
        else:
            unknown.append(f"{prefix}{bit}")
    return (None if unknown else value), tuple(unknown)


def _level_int(level):
    if level is Logic.ONE:
        return 1
    if level is Logic.ZERO:
        return 0
    return None


class InstructionEventUnit:
    """Connect a shared RegisterBank to the existing NAND circuits.

    ``gate_timing`` is an optional mapping ``stage -> sequence of GateTiming``,
    one entry per gate of that stage's circuit (``decode``, ``address``,
    ``alu``, ``kh``).  A missing stage, a missing mapping or a placeholder
    source yields no nanoseconds.  Nothing here invents a datasheet delay.
    """

    def __init__(self, bank, *, gate_timing=None, max_events=200_000):
        if not isinstance(bank, RegisterBank):
            raise TypeError("bank must be register_map.RegisterBank")
        if type(max_events) is not int or max_events < 1:
            raise ValueError("max_events must be a positive integer")
        self.bank = bank
        self.max_events = max_events
        self._table = OpcodeTable()
        self._circuits = {
            "decode": build_decode_circuit(),
            "address": build_address_circuit(),
            "alu": build_alu_circuit(ALU_WIDTH),
            "kh": build_kh_circuit(),
        }
        self._timing = self._check_timing(gate_timing)

    def _check_timing(self, gate_timing):
        if gate_timing is None:
            return {}
        if not isinstance(gate_timing, dict):
            raise TypeError(
                "gate_timing must be a mapping stage -> sequence of GateTiming")
        supplied = {}
        for stage, entries in gate_timing.items():
            if stage not in self._circuits:
                raise ValueError(
                    f"Unknown timing stage {stage!r}; expected one of "
                    f"{', '.join(STAGES)}")
            if entries is None:
                continue
            if isinstance(entries, (str, bytes, bytearray)):
                raise TypeError(
                    f"gate_timing[{stage!r}] must be a sequence of GateTiming")
            try:
                sequence = tuple(entries)
            except TypeError as exc:
                raise TypeError(
                    f"gate_timing[{stage!r}] must be a sequence of "
                    "GateTiming") from exc
            expected = len(self._circuits[stage].gates)
            if len(sequence) != expected:
                raise ValueError(
                    f"gate_timing[{stage!r}] has {len(sequence)} entries for "
                    f"{expected} gates; one entry per gate is required")
            for index, timing in enumerate(sequence):
                if not isinstance(timing, GateTiming):
                    raise TypeError(
                        f"gate_timing[{stage!r}][{index}] is not "
                        "timing.GateTiming")
            supplied[stage] = sequence
        return supplied

    def _run_stage(self, stage, inputs):
        loop = EventLoop(
            self._circuits[stage],
            gate_timing=self._timing.get(stage),
            max_events=self.max_events,
        )
        return loop.step(inputs)

    def step(self, halfword, *, operand=None):
        """Evaluate one half-word; return :class:`InstructionEvent`."""
        halfword = _check_halfword(halfword)
        operand_value, operand_unknown = _normalize_operand(operand)

        runs = []

        decode_step = self._run_stage(
            "decode", bus_inputs("h", 24, halfword))
        runs.append(("decode", decode_step))
        reg = self._decode_field(decode_step, "reg", 4)
        addr = self._decode_field(decode_step, "addr", 15)
        op_index = self._decode_field(decode_step, "op", 7)
        if not 0 <= op_index < len(self._table.names):
            raise UnsupportedInstruction(
                f"Decoded opcode index {op_index} is outside the table")
        entry = self._table.select(op_index)
        name = entry["name"]
        if name not in SUPPORTED_OPS:
            raise UnsupportedInstruction(
                f"{name}: not supported by the instruction-event step "
                f"(supported: {', '.join(SUPPORTED_OPS)})")

        # Read-only snapshot of the one shared bank.
        m_value = self.bank.register(f"M{reg}").value & MASK15
        c_value = self.bank.register("C").value & MASK15
        apply_c = int(self.bank.register("ApplyC").value) & 1
        k_value = int(self.bank.register("K").value) & MASK15
        h_value = int(self.bank.register("H").value) & 1
        r_in = int(self.bank.register("R").value) & MASK6
        a_value = int(self.bank.register("A").value) & MASK48

        address_inputs = {}
        address_inputs.update(bus_inputs("addr", 15, addr))
        address_inputs.update(bus_inputs("m", 15, m_value))
        address_inputs.update(bus_inputs("c", 15, c_value))
        address_inputs["apply_c"] = apply_c
        address_step = self._run_stage("address", address_inputs)
        runs.append(("address", address_step))
        ea, _ea_unknown = _bus_value(address_step.outputs, "ea", 15)
        # addr + C*ApplyC is the same 15-bit sum with M[reg] removed.  M is a
        # known integer cell, so this is exact and does not need a second
        # evaluation of the address network.
        address_field = (None if ea is None
                         else (ea - m_value) & MASK15)

        if (name in STACK_LOAD_OPS and reg == 15
                and address_field == 0):
            raise UnsupportedInstruction(
                f"{name}: stack-pop form (addr=0, reg=15) is not modelled "
                "by the combinational instruction-event step")

        writes = []
        unknown = set()
        if operand_unknown:
            unknown.add("operand")
        alu_op = None
        alu_result = None
        alu_carry = None
        r_next = r_in
        jump = None

        if name in ALU_OPS:
            alu_op = ALU_OPS[name]
            a_inputs = bus_inputs(f"a{ALU_WIDTH}", ALU_WIDTH, a_value)
            carry_in = 0 if alu_op == "add" else 1
            if operand_value is not None:
                if alu_op == "add":
                    b_value = operand_value
                else:
                    b_value = (~operand_value) & MASK52
                a_inputs.update(
                    bus_inputs(f"b{ALU_WIDTH}", ALU_WIDTH, b_value))
            a_inputs["carry_in"] = carry_in
            alu_step = self._run_stage("alu", a_inputs)
            runs.append(("alu", alu_step))
            raw_result, _bits = _bus_value(
                alu_step.outputs, f"sum{ALU_WIDTH}", ALU_WIDTH)
            alu_carry = _level_int(alu_step.outputs["carry_out"])
            alu_result = (None if raw_result is None
                          else raw_result & MASK48)
            if alu_result is not None:
                writes.append(Write("A", 0, alu_result))
            else:
                unknown.add("alu_result")
            unknown.update(
                f"alu.{wire}" for wire in alu_step.unknown_outputs)
        elif name == "xta":
            alu_op = "pass"
            if operand_value is None:
                unknown.add("alu_result")
            else:
                alu_result = operand_value & MASK48
                writes.append(Write("A", 0, alu_result))
        elif name == "ita":
            alu_op = "pass"
            if ea is None:
                unknown.add("alu_result")
            else:
                index = ea & 0xF
                alu_result = (
                    int(self.bank.register(f"M{index}").value) & MASK48)
                writes.append(Write("A", 0, alu_result))
        elif name == "vjm":
            return_point = (k_value + 1) & MASK15
            if reg:
                # M0 is wiring, not a writable index cell.
                writes.append(Write("M", reg, return_point))
            jump = address_field
        elif name == "xtr":
            if operand_value is None:
                r_next = None
                unknown.add("r_next")
            else:
                r_next = (operand_value >> 41) & MASK6
                writes.append(Write("R", 0, r_next))

        branch = jump is not None
        branch_address = jump if branch else 0
        kh_inputs = bus_inputs("k", 15, k_value)
        kh_inputs["h"] = h_value
        kh_inputs["branch"] = 1 if branch else 0
        kh_inputs.update(bus_inputs("branch_addr", 15, branch_address))
        kh_step = self._run_stage("kh", kh_inputs)
        runs.append(("kh", kh_step))
        next_k, _k_bits = _bus_value(kh_step.outputs, "k_next", 15)
        next_h = _level_int(kh_step.outputs["h_next"])
        unknown.update(
            f"kh.{wire}" for wire in kh_step.unknown_outputs)

        for stage, step in runs:
            unknown.update(
                f"{stage}.{wire}" for wire in step.unknown_outputs)

        statuses = [step.timing_status for _stage, step in runs]
        if all(status == "known" for status in statuses):
            timing_status = "known"
        elif all(status == "unknown" for status in statuses):
            timing_status = "unknown"
        else:
            timing_status = "partial"
        timing_ns = None
        if timing_status == "known":
            timing_ns = sum(
                float(step.horizon_ns or 0.0) for _stage, step in runs)

        stages = tuple(
            StageTiming(
                stage=stage,
                gates=len(self._circuits[stage].gates),
                timing_status=step.timing_status,
                horizon_ns=step.horizon_ns,
            )
            for stage, step in runs
        )

        trace = []
        base_ns = 0.0
        for stage, step in runs:
            for event in step.trace:
                trace.append(TraceEntry(
                    stage=stage,
                    time=base_ns + event.time,
                    time_ns=(base_ns + event.time_ns
                             if timing_status == "known"
                             and event.time_ns is not None else None),
                    delta=event.delta,
                    wire=f"{stage}.{event.wire}",
                    old=event.old,
                    new=event.new,
                    source=event.source,
                ))
            if timing_status == "known":
                base_ns += float(step.horizon_ns or 0.0)

        return InstructionEvent(
            halfword=halfword,
            name=name,
            addr=addr,
            reg=reg,
            is_long=bool(op_index & 0x40),
            kind=entry["kind"],
            op_index=op_index,
            supported=True,
            ea=ea,
            address_field=address_field,
            operand=operand_value,
            alu_op=alu_op,
            alu_result=alu_result,
            alu_carry=alu_carry,
            r_in=r_in,
            r_next=r_next,
            jump=jump,
            next_k=next_k,
            next_h=next_h,
            writes=tuple(writes),
            apply_c_in=bool(apply_c),
            apply_c_after=0,
            trace=tuple(trace),
            unknown=tuple(sorted(unknown)),
            timing_status=timing_status,
            timing_ns=timing_ns,
            stages=stages,
        )

    @staticmethod
    def _decode_field(step, prefix, width):
        value, unknown = _bus_value(step.outputs, prefix, width)
        if value is None:
            raise UnsupportedInstruction(
                f"Decoded field {prefix!r} contains X/Z: "
                f"{', '.join(unknown)}")
        return value


def step_instruction(bank, halfword, *, operand=None, gate_timing=None,
                     max_events=200_000):
    """Evaluate one half-word over a fresh unit and return InstructionEvent."""
    return InstructionEvent.run(
        bank, halfword, operand=operand, gate_timing=gate_timing,
        max_events=max_events)


__all__ = (
    "ALU_OPS",
    "ASSUMPTIONS",
    "InstructionEvent",
    "InstructionEventUnit",
    "SCHEMA",
    "STAGES",
    "SUPPORTED_OPS",
    "StageTiming",
    "TraceEntry",
    "UNMODELLED",
    "UnsupportedInstruction",
    "Write",
    "register_bank",
    "step_instruction",
    "supported_operations",
)
