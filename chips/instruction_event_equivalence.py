"""Compare the instruction-event step with the serial executor, narrowly.

This is an equivalence *harness*, not a second instruction interpreter.  It
runs :class:`instruction_event.InstructionEventUnit.step` and the existing
serial executor (:class:`machine_core.BlockMachine` with ``floating_add=False``)
on the same architecturally visible state, and compares only the observable
fields that the combinational event step claims to model:

* decoded fields (``decoder.decode`` plus the opcode index from the decode ROM),
* address field and effective address (the serial ``AddressUnit``),
* operand, ALU operation/result/carry (the serial integer ALU path),
* next K/H (the serial fetch unit),
* proposed writes (event ``Write`` records versus the serial state delta).

Only the six explicit simple operations are accepted; every other mnemonic is
recorded as ``UnsupportedInstruction``.  X/Z operands are checked as unknown
values and are never replaced by zero for a serial comparison.  Every bank
supplied by a caller is snapshotted and restored, and the private serial bank
is restored too, so both executors observe state without owning it.

``report()`` deliberately says ``timing_status="unknown"``: equivalence of
logic is not a timing claim, and no nanosecond value is invented here.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))

import besm6tape as bt  # noqa: E402
import instruction_event as ie  # noqa: E402
from address_unit import AddressUnit  # noqa: E402
from decode_block import DecodeBlock  # noqa: E402
from decoder import decode as isa_decode  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from machine_core import STACK_LOAD_OPS as SERIAL_STACK_LOAD_OPS  # noqa: E402
from netlist import Logic  # noqa: E402
from register_map import RegisterBank  # noqa: E402
from vcore import ADD, SUB  # noqa: E402

SCHEMA = "besm6-instruction-event-equivalence-v1"

MASK6 = 0x3F
MASK15 = 0x7FFF
MASK24 = 0xFFFFFF
MASK48 = (1 << 48) - 1

SUPPORTED_OPS = tuple(ie.SUPPORTED_OPS)
OPERAND_OPS = frozenset({"xta", "a+x", "a-x", "xtr"})
ALU_OPS = {"a+x": "add", "a-x": "sub"}
PASS_OPS = frozenset({"xta", "ita"})
TIMING_STATUS = "unknown"

DECODE_FIELDS = ("name", "addr", "reg", "is_long", "kind", "op_index")
STATE_FIELDS = ("address_field", "ea", "operand", "alu_op", "alu_result",
                "alu_carry", "jump", "next_k", "next_h", "writes")

# Fetch/decode latches and the consumed modifier are serial bookkeeping, not
# proposed writes of the combinational event step.  R is compared explicitly
# for xtr; arithmetic mode changes are listed under UNMODELLED instead.
NON_EVENT_WRITES = frozenset({
    "K", "H", "C", "ApplyC", "M0", "R", "Y",
    "RK", "RR", "PR", "VR", "UCOMMAND",
})

ASSUMPTIONS = tuple(ie.ASSUMPTIONS) + (
    "The oracle is the existing serial BlockMachine with floating_add=False: "
    "a+x/a-x use its integer ALU, not floating arithmetic.",
    "The serial AddressUnit owns the address field and effective address; "
    "the event NAND address circuit must produce the same values.",
    "A known operand is supplied at the event boundary from the memory word "
    "the serial executor reads; at EA=0 the serial zero operand 0 is supplied.",
    "Decoded fields are compared with decoder.decode and the decode ROM index; "
    "the event NAND decode circuit must agree with both.",
    "Serial mode changes other than xtr, fetch/decode latches and ApplyC "
    "consumption are not proposed writes of the combinational event step.",
    "X/Z operands are checked only for four-state preservation; no serial "
    "integer value is substituted for an unknown operand.",
    "Caller banks and the private serial bank are snapshotted and restored; "
    "the event writes are proposals and are never committed here.",
    "Equivalence of logic says nothing about gate delays: timing_status is "
    "always 'unknown' and no nanosecond value is reported.",
)

UNMODELLED = tuple(ie.UNMODELLED) + (
    "stack-pop forms of any serial load, including xtr with addr=0/reg=15",
    "serial arithmetic/transfer mode (R) changes outside xtr",
    "memory allocation, protection, BRZ buffering and operand fetch timing",
    "serial fetch instruction fetch sequencing beyond the next K/H pair",
    "floating execution for a+x/a-x; the integer serial path is the oracle",
    "timing, hazards, clocking and electrical behaviour",
)


def encode_half(name, addr=0, reg=0):
    """Encode one 24-bit half-word for the six supported mnemonics."""
    addr &= MASK15
    reg &= 0xF
    if name in bt.SHORT:
        op = bt.SHORT.index(name)
        half = (reg << 20) | (op << 12) | (addr & 0xFFF)
        if addr & 0x7000:
            half |= 1 << 18
        return half & MASK24
    if name in bt.LONG:
        op = (bt.LONG.index(name) << 3) << 12
        return ((reg << 20) | (1 << 19) | op | addr) & MASK24
    raise KeyError(name)


def _is_unknown_operand(value):
    return (value is None or value is Logic.X or value is Logic.Z
            or (isinstance(value, str) and value in ("X", "Z")))


def _known_operand(value):
    if isinstance(value, Logic):
        if value is Logic.ZERO:
            return 0
        if value is Logic.ONE:
            return 1
        raise ValueError("unknown Logic operand cannot drive a serial compare")
    if type(value) is not int or not 0 <= value <= MASK48:
        raise ValueError("Operand must fit 48 bits")
    return value


def _jsonable(value):
    if isinstance(value, Logic):
        return value.name
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return value


def _restore_bank(bank, snapshot):
    bank.clock({
        (name, index): value
        for name, cells in snapshot.items()
        for index, value in enumerate(cells)
    })


@dataclass(frozen=True)
class Mismatch:
    """One field where the event step and the serial oracle disagree."""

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
class ReferenceObservation:
    """The serial executor's observable result for one supported half-word."""

    name: str
    addr: int
    reg: int
    is_long: bool
    kind: str
    op_index: int
    address_field: int
    ea: int
    operand: int | None
    alu_op: str | None
    alu_result: int | None
    alu_carry: int | None
    r_next: int | None
    jump: int | None
    next_k: int
    next_h: int
    writes: tuple[tuple[str, int, int], ...] = ()


@dataclass(frozen=True)
class ComparisonResult:
    """One comparison, including its mismatch records."""

    halfword: int
    name: str
    compared: int
    mismatches: tuple[Mismatch, ...]
    supported: bool
    unsupported: tuple[str, ...] = ()
    detail: str = ""
    observed: dict | None = None

    def report(self):
        return {
            "schema": SCHEMA,
            "halfword": self.halfword,
            "name": self.name,
            "compared": self.compared,
            "mismatches": [mismatch.as_dict() for mismatch in self.mismatches],
            "mismatch_count": len(self.mismatches),
            "supported": [self.name] if self.supported else [],
            "unsupported": list(self.unsupported),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "detail": self.detail,
            "observed": _jsonable(self.observed or {}),
        }


@dataclass(frozen=True)
class Scenario:
    """One directed vector: half-word, boundary operand and initial cells."""

    halfword: int
    operand: object = None
    state: tuple[tuple[tuple[str, int], int], ...] = ()
    label: str = ""


def _normalise_state(state):
    """Accept either one (name, index, value) cell or a tuple of cells."""
    cells = tuple(state)
    if not cells:
        return ()
    if (isinstance(cells[0], str)
            or (len(cells) == 2 and isinstance(cells[0], tuple)
                and type(cells[1]) is int)):
        return (cells,)
    return cells


def _scenario(label, name, addr=0, reg=0, operand=None, state=()):
    return Scenario(encode_half(name, addr, reg), operand,
                    _normalise_state(state), label)


DEFAULT_SCENARIOS = (
    _scenario("vjm with C modification", "vjm", 0o2000, 3,
              state=(
                  (("K", 0), 0o1000),
                  (("H", 0), 0),
                  (("M3", 0), 0o40),
                  (("C", 0), 7),
                  (("ApplyC", 0), 1),
              )),
    _scenario("vjm with K wrap", "vjm", 0o2000, 1,
              state=(("K", 0), MASK15),
              ),
    _scenario("xtr mode field", "xtr", 0o100, 2,
              operand=(0x2A << 41) | 0o12345,
              state=(("R", 0), 0o7),
              ),
    _scenario("xtr zero mode", "xtr", 0o100, 2, operand=0),
    _scenario("a+x simple", "a+x", 0o300, 2, operand=7,
              state=(("A", 0), 100),
              ),
    _scenario("a+x 48-bit wrap, no 52-bit carry", "a+x", 0o10, 0,
              operand=1, state=(("A", 0), MASK48),
              ),
    _scenario("a-x simple", "a-x", 0o300, 2, operand=7,
              state=(("A", 0), 100),
              ),
    _scenario("a-x borrow", "a-x", 0o10, 0, operand=1),
    _scenario("a-x carry across the word", "a-x", 0o10, 0, operand=3,
              state=(("A", 0), 5),
              ),
    _scenario("xta transfer", "xta", 0o500, 1, operand=0o123456),
    _scenario("ita index transfer", "ita", 0o5, 0,
              state=(("M5", 0), 0o321),
              ),
    _scenario("unknown X operand", "a+x", 0o20, 0, operand="X",
              state=(("A", 0), 5),
              ),
    _scenario("unknown Z operand", "xta", 0o20, 0, operand="Z"),
    _scenario("unsupported opcode", "uj", 0o100, 1),
)


class _SerialProbe(BlockMachine):
    """Private serial executor that exposes the integer ALU result/carry."""

    def __init__(self):
        super().__init__(hardware_blocks=False, floating_add=False)
        self.arithmetic = None

    def _arith(self, op, operand):
        result = super()._arith(op, operand)
        self.arithmetic = (op, result.value & MASK48, int(result.carry))
        return result

    def _float(self, method, operand, **kwargs):
        raise AssertionError(
            "the equivalence oracle must stay on the integer ALU path")


class InstructionEventEquivalence:
    """Compare event steps with the serial executor on identical state.

    ``bank``, when supplied, is only read: its full snapshot is restored after
    every comparison.  With no bank, the private serial bank is used and is
    likewise restored, so successive comparisons are independent.
    """

    def __init__(self, bank=None, *, reference=None):
        if bank is not None and not isinstance(bank, RegisterBank):
            raise TypeError("bank must be register_map.RegisterBank")
        self._machine = _SerialProbe()
        self.bank = bank if bank is not None else self._machine.address.registers
        self._address = AddressUnit(bank=self.bank)
        self._unit = ie.InstructionEventUnit(self.bank)
        self._decode = DecodeBlock(bank=self._machine.address.registers)
        self.reference = reference if reference is not None else self.serial_reference
        self._results = []

    # ── serial oracle ────────────────────────────────────────────────────────
    @staticmethod
    def _write_delta(before, after):
        writes = []
        for name in sorted(after):
            if name in NON_EVENT_WRITES:
                continue
            for index, (old, new) in enumerate(zip(before[name], after[name])):
                if old != new:
                    # The event proposes index cells as ("M", index), not
                    # canonical M3/M15 cell names.
                    if name.startswith("M") and name[1:].isdigit():
                        writes.append(("M", int(name[1:]), new))
                    else:
                        writes.append((name, index, new))
        return tuple(writes)

    def serial_reference(self, halfword, operand=None):
        """Run one serial step and return its :class:`ReferenceObservation`.

        This method is self-contained: it snapshots the observed bank, copies
        that state into the private serial machine, restores the memory word
        used as the operand, and restores both banks in a ``finally`` block.
        """
        isa = isa_decode(halfword)
        if isa.name not in SUPPORTED_OPS:
            raise ie.UnsupportedInstruction(
                f"{isa.name}: not supported by the instruction-event "
                "equivalence harness")
        op_index = self._decode.decode(halfword).index
        address_field = self._address.effective(isa.addr, 0)
        ea = self._address.effective(isa.addr, isa.reg)
        if (isa.name in SERIAL_STACK_LOAD_OPS and address_field == 0
                and isa.reg == 15):
            raise ie.UnsupportedInstruction(
                f"{isa.name}: stack-pop form is outside the combinational "
                "instruction-event step")

        requires_operand = isa.name in OPERAND_OPS
        if requires_operand:
            if _is_unknown_operand(operand):
                raise ValueError(
                    "serial oracle needs a known operand, not X/Z/None")
            effective_operand = 0 if ea == 0 else _known_operand(operand)
        else:
            effective_operand = None

        bank_snapshot = self.bank.snapshot()
        machine_snapshot = self._machine.address.registers.snapshot()
        saved_mode = self._machine._mode
        saved_trace = list(self._machine.trace)
        saved_halted = self._machine.halted
        saved_arithmetic = self._machine.arithmetic
        old_word = None
        try:
            _restore_bank(self._machine.address.registers, bank_snapshot)
            base = self._machine.address.registers.snapshot()
            self._machine._mode = self.bank.register("R").value & MASK6
            self._machine.trace = []
            self._machine.halted = False
            self._machine.arithmetic = None
            if requires_operand and ea != 0:
                old_word = self._machine.memory.read_math(ea)
                self._machine.memory.write_math(ea, effective_operand)

            k_before = self._machine.fetch.k
            result = self._machine.step(halfword)
            writes = list(self._write_delta(
                base, self._machine.address.registers.snapshot()))

            alu_op = alu_result = alu_carry = None
            probe = self._machine.arithmetic
            if isa.name in ALU_OPS:
                if probe is None:
                    raise RuntimeError("serial integer ALU did not run")
                code, value, carry = probe
                alu_op = "add" if code == ADD else "sub"
                alu_result = value & MASK48
                alu_carry = int(carry)
            elif isa.name in PASS_OPS:
                alu_op = "pass"
                alu_result = self._machine.a.value & MASK48
            if alu_result is not None:
                # A clock of the same value is still a proposed write.
                writes.append(("A", 0, alu_result))
            if isa.name == "vjm" and isa.reg:
                writes.append(("M", isa.reg, (k_before + 1) & MASK15))
            if isa.name == "xtr":
                writes.append(("R", 0, self._machine.mode & MASK6))
            writes = tuple(sorted(
                (name, index, value)
                for (name, index), value in {
                    (name, index): value for name, index, value in writes
                }.items()
            ))

            return ReferenceObservation(
                name=isa.name,
                addr=isa.addr,
                reg=isa.reg,
                is_long=bool(isa.is_long),
                kind=isa.kind,
                op_index=op_index,
                address_field=address_field,
                ea=result.eff,
                operand=effective_operand,
                alu_op=alu_op,
                alu_result=alu_result,
                alu_carry=alu_carry,
                r_next=(self._machine.mode & MASK6
                        if isa.name == "xtr" else None),
                jump=result.jump,
                next_k=self._machine.fetch.k,
                next_h=self._machine.fetch.half,
                writes=writes,
            )
        finally:
            _restore_bank(self.bank, bank_snapshot)
            _restore_bank(self._machine.address.registers, machine_snapshot)
            if old_word is not None:
                self._machine.memory.write_math(ea, old_word)
            self._machine._mode = saved_mode
            self._machine.trace = saved_trace
            self._machine.halted = saved_halted
            self._machine.arithmetic = saved_arithmetic

    # ── comparisons ──────────────────────────────────────────────────────────
    @staticmethod
    def _decode_expectation(isa, decoded):
        return {
            "name": isa.name,
            "addr": isa.addr,
            "reg": isa.reg,
            "is_long": bool(isa.is_long),
            "kind": isa.kind,
            "op_index": decoded.index,
        }

    def _compare_known(self, isa, decoded, event, ref):
        expected = self._decode_expectation(isa, decoded)
        expected.update({
            "address_field": ref.address_field,
            "ea": ref.ea,
            "operand": ref.operand,
            "alu_op": ref.alu_op,
            "alu_result": ref.alu_result,
            "alu_carry": ref.alu_carry,
            "jump": ref.jump,
            "next_k": ref.next_k,
            "next_h": ref.next_h,
            "writes": ref.writes,
        })
        actual = {
            "name": event.name,
            "addr": event.addr,
            "reg": event.reg,
            "is_long": event.is_long,
            "kind": event.kind,
            "op_index": event.op_index,
            "address_field": event.address_field,
            "ea": event.ea,
            "operand": event.operand,
            "alu_op": event.alu_op,
            "alu_result": event.alu_result,
            "alu_carry": event.alu_carry,
            "jump": event.jump,
            "next_k": event.next_k,
            "next_h": event.next_h,
            "writes": tuple(write.as_tuple() for write in event.writes),
        }
        fields = DECODE_FIELDS + STATE_FIELDS
        if isa.name == "xtr":
            expected["r_next"] = ref.r_next
            actual["r_next"] = event.r_next
            fields += ("r_next",)
        mismatches = tuple(
            Mismatch(field, expected[field], actual[field], isa.name)
            for field in fields if expected[field] != actual[field]
        )
        return len(fields), mismatches

    def _compare_unknown(self, isa, decoded, event):
        expected = self._decode_expectation(isa, decoded)
        expected.update({
            "address_field": self._address.effective(isa.addr, 0),
            "ea": self._address.effective(isa.addr, isa.reg),
            "operand": None,
        })
        actual = {
            "name": event.name,
            "addr": event.addr,
            "reg": event.reg,
            "is_long": event.is_long,
            "kind": event.kind,
            "op_index": event.op_index,
            "address_field": event.address_field,
            "ea": event.ea,
            "operand": event.operand,
        }
        fields = DECODE_FIELDS + ("address_field", "ea", "operand")
        mismatches = tuple(
            Mismatch(field, expected[field], actual[field], isa.name)
            for field in fields if expected[field] != actual[field]
        )

        def check(field, want, got):
            nonlocal mismatches
            if want != got:
                mismatches += (Mismatch(field, want, got, isa.name),)

        check("unknown.operand", True, "operand" in event.unknown)
        if isa.name in ("a+x", "a-x", "xta"):
            check("alu_result", None, event.alu_result)
            check("unknown.alu_result", True,
                  "alu_result" in event.unknown)
        if isa.name == "xtr":
            check("r_next", None, event.r_next)
            check("unknown.r_next", True, "r_next" in event.unknown)
        if isa.name in ("a+x", "a-x", "xta", "xtr"):
            check("writes.unknown", (), tuple(event.writes))
        return len(fields) + 2, mismatches

    def compare(self, halfword, operand=None, *, state=(), reference=None):
        """Compare one half-word; return a :class:`ComparisonResult`."""
        if type(halfword) is not int or not 0 <= halfword <= MASK24:
            raise ValueError("Half-word must fit 24 bits")
        before = self.bank.snapshot()
        try:
            cells = _normalise_state(state)
            if cells:
                self.bank.clock(dict(cells))
            isa = isa_decode(halfword)
            decoded = self._decode.decode(halfword)
            name = decoded.name

            unsupported = ()
            detail = ""
            if name not in SUPPORTED_OPS or isa.name not in SUPPORTED_OPS:
                unsupported = (name,)
                detail = "not supported by the instruction-event step"
                try:
                    self._unit.step(halfword)
                except ie.UnsupportedInstruction:
                    pass
                except Exception as exc:  # pragma: no cover - defensive
                    detail += f" (unexpected {type(exc).__name__})"
                else:
                    return self._finish(
                        halfword, name, 1,
                        (Mismatch("unsupported", True, False, detail),),
                        False, unsupported, detail, {})
                return self._finish(
                    halfword, name, 1, (), False, unsupported, detail, {})

            address_field = self._address.effective(isa.addr, 0)
            if (name in SERIAL_STACK_LOAD_OPS and address_field == 0
                    and isa.reg == 15):
                probe_operand = 1 if _is_unknown_operand(operand) else operand
                detail = "stack-pop form is not modelled"
                try:
                    self._unit.step(halfword, operand=probe_operand)
                except ie.UnsupportedInstruction:
                    pass
                else:
                    return self._finish(
                        halfword, name, 1,
                        (Mismatch("stack_pop", True, False, detail),),
                        False, (name,), detail, {})
                return self._finish(
                    halfword, name, 1, (), False, (name,), detail, {})

            if _is_unknown_operand(operand) and name in OPERAND_OPS:
                event = self._unit.step(halfword, operand=operand)
                compared, mismatches = self._compare_unknown(
                    isa, decoded, event)
                observed = {
                    "event": event.report(),
                    "serial": None,
                }
            else:
                use_reference = reference or self.reference
                ref = use_reference(halfword, operand)
                event_operand = (ref.operand if name in OPERAND_OPS
                                 else operand)
                event = self._unit.step(halfword, operand=event_operand)
                compared, mismatches = self._compare_known(
                    isa, decoded, event, ref)
                observed = {
                    "event": event.report(),
                    "serial": ref.__dict__,
                }
            return self._finish(
                halfword, name, compared, mismatches, True, (), detail,
                observed)
        finally:
            _restore_bank(self.bank, before)

    def _finish(self, halfword, name, compared, mismatches, supported,
                unsupported, detail, observed):
        result = ComparisonResult(
            halfword=halfword,
            name=name,
            compared=compared,
            mismatches=tuple(mismatches),
            supported=supported,
            unsupported=unsupported,
            detail=detail,
            observed=observed,
        )
        self._results.append(result)
        return result

    def check_scenario(self, scenario, *, reference=None):
        """Compare one :class:`Scenario` (directed vector)."""
        return self.compare(scenario.halfword, scenario.operand,
                            state=scenario.state, reference=reference)

    def run_scenarios(self, scenarios=None):
        """Run directed scenarios and return the aggregate report."""
        if scenarios is None:
            scenarios = DEFAULT_SCENARIOS
        for scenario in scenarios:
            self.check_scenario(scenario)
        return self.report()

    def reset(self):
        """Forget previous comparison results."""
        self._results = []

    def report(self):
        """Aggregate comparison counts, mismatch records and model scope."""
        mismatches = [
            mismatch.as_dict()
            for result in self._results
            for mismatch in result.mismatches
        ]
        supported = sorted({result.name for result in self._results
                            if result.supported})
        unsupported = sorted({name for result in self._results
                              for name in result.unsupported})
        return {
            "schema": SCHEMA,
            "compared": sum(result.compared for result in self._results),
            "mismatches": mismatches,
            "mismatch_count": len(mismatches),
            "supported": supported,
            "unsupported": unsupported,
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "timing_status": TIMING_STATUS,
            "vectors": len(self._results),
        }


__all__ = (
    "ASSUMPTIONS",
    "ComparisonResult",
    "DEFAULT_SCENARIOS",
    "InstructionEventEquivalence",
    "Mismatch",
    "ReferenceObservation",
    "SCHEMA",
    "SUPPORTED_OPS",
    "Scenario",
    "UNMODELLED",
    "encode_half",
)
