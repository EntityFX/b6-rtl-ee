"""Explicit NAND decision network for operand/instruction/privilege protection.

This module is an observe/reference netlist, not a second protection executor.
The canonical ``RegisterBank`` cells remain the only storage owner: the harness
snapshots each decision case into those cells, feeds the resulting bit values
into a fresh ``Circuit`` and compares the NAND outputs with the existing
``ProtectionEquivalence`` oracle and with ``MemoryBlock.mapping``.  Both the
bank and the equivalence object are borrowed, never modified permanently.

The network has no sequential state and no combinational feedback.  It decides
one request at a time:

* zero operand (address 0) is admitted without any physical address;
* operand RZ denial unless M17.ProtectionBlocked or a supervisor address 1..7;
* M17.AssignmentBlocked selects direct resolution (panel registers 1..7,
  otherwise the mathematical address) instead of the RP page mapping;
* instruction fetch denial only for RP[page] == 0 in mathematical mode;
* privilege denial for a privileged request in mathematical mode;
* serial fault descriptor fields: reason, cause, vector 0x140, return word and
  saved flags, encoded on buses with ``fault_valid`` distinguishing no fault.

Panel/device I/O data, peripheral protection and any guest handler execution
are explicitly unmodelled.  Timing is unknown: no gate delay, pinout or
electrical claim is made.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from netlist import (  # noqa: E402
    Circuit, Logic, adder, and2, bus_inputs, bus_value, mux2, not1, or2,
)
from protection import (  # noqa: E402
    ASSIGNMENT_BLOCKED, CAUSE_ILLEGAL_INSTRUCTION,
    CAUSE_INSTRUCTION_PROTECTION, CAUSE_OPERAND_PAGE_SHIFT,
    CAUSE_OPERAND_PROTECTION, INTERNAL_VECTOR, MASK15, OFFSET_BITS, PAGES,
    PROTECTION_BLOCKED, REASON_INSTRUCTION, REASON_OPERAND,
    REASON_PRIVILEGE, SAVED_NEXT_INSTRUCTION, SAVED_RIGHT_HALF, AccessKind,
)
from protection_equivalence import (  # noqa: E402
    ProtectionEquivalence, _supervisor_flag,
)

SCHEMA = "besm6-protection-decision-netlist-v1"
PACKAGE_PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4
TIMING_STATUS = "unknown"
PAGE_BITS = 5

# Two-bit request encoding; 0b11 is reserved and never silently substituted.
KIND_PRIVILEGE = 0b00
KIND_OPERAND = 0b01
KIND_INSTRUCTION = 0b10
KIND_UNSUPPORTED = 0b11
KIND_CODES = {
    "privilege": KIND_PRIVILEGE,
    "operand": KIND_OPERAND,
    "instruction": KIND_INSTRUCTION,
}
REASON_CODES = {
    None: 0,
    REASON_OPERAND: 1,
    REASON_INSTRUCTION: 2,
    REASON_PRIVILEGE: 3,
}
CODE_REASONS = {code: reason for reason, code in REASON_CODES.items()}

CAUSE_WIDTH = 20
VECTOR_WIDTH = 9
RETURN_WIDTH = 15
FLAGS_WIDTH = 10
ACCESS_WIDTH = 2

ASSUMPTIONS = (
    "Classical32K geometry: 15-bit addresses, RP[0..31] as 5-bit physical "
    "pages and a 32-bit RZ mask; SIMH expanded assignment encoding is out of "
    "scope.",
    "Every circuit input is sampled from the canonical RZ/RP/M17/K/H cells "
    "plus an explicit request snapshot; the netlist owns no register and no "
    "second copy of those cells.",
    "Only M17 bit 0 (AssignmentBlocked) and bit 1 (ProtectionBlocked) affect "
    "admission; other M17 bits are carried as inputs but are not decoded here.",
    "A supervisor request is one pre-resolved flag: bool or SupervisorMode "
    "0/1/2, where mode 0 is mathematical and modes 1/2 are supervisor. The "
    "netlist does not infer a bootstrap default.",
    "The request kind is a one-hot 0/1/2 code; 3 drives the explicit "
    "unsupported output and is refused by the harness rather than skipped.",
    "start15/right are an in-flight K/H snapshot from the caller; when absent "
    "the canonical K/H cells are used, matching DescribeSupervisorFailure.",
    "Fault buses encode absence as zero; `fault_valid` is the authoritative "
    "present/absent signal, so a zero bus is never silently read as a fault "
    "or as a physical address.",
    "The return word wraps modulo 2**15; the carry out of the incrementer is "
    "not a fault signal.",
    "Each case is clocked into a borrowed bank and the exact snapshot is "
    "restored and verified after the run; mismatches are recorded, never "
    "patched in the blocks under test.",
    "The comparison is purely logical and untimed; packages are functional "
    "KR1554LA3 quad-NAND allocations, not a qualified BOM.",
)

UNMODELLED = (
    "panel register data values and guest panel reads/writes; only address "
    "classification is compared",
    "device I/O, peripheral protection, PRP and all attached peripherals",
    "guest interrupt handler execution, supervisor entry and M23/M26/M27 "
    "writes; only fault descriptors are produced",
    "cause latching, GRP delivery and the halt/entry policy performed by "
    "SupervisorBlock",
    "priority between simultaneous operand/instruction faults; requests are "
    "serialized by the caller",
    "overlapped RK/RR prefetch, the fault sampling instant, store publication "
    "and delayed-write behaviour",
    "SIMH 512K expanded RP encoding and 64K assignment bits",
    "hardware cold-reset values of RZ/RP/M17/K/H",
    "gate delays, pinout, fan-out, power, routing and electrical BOM",
)

UNSUPPORTED = (
    "panel register data values",
    "device I/O and peripheral protection",
    "guest handler execution",
    "request kind 0b11 (explicit unsupported output)",
    "address outside 0..0x7FFF (host validation error, not a guest fault)",
)


# ------------------------------------------------------------------ helpers
def _or_reduce(c, wires):
    current = list(wires)
    if not current:
        return c.zero
    while len(current) > 1:
        following = [or2(c, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _bit(outputs, name):
    level = outputs[name]
    if level not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"{name} is not deterministic: {level}")
    return level is Logic.ONE


def _same(expected, observed):
    if isinstance(expected, bool) or isinstance(observed, bool):
        return type(expected) is type(observed) and expected == observed
    return expected == observed


# ------------------------------------------------------------------ netlist
def build_circuit():
    """Build a fresh acyclic NAND network; no circuit object is cached."""
    c = Circuit("besm6-protection-decision")
    address = c.input_bus("addr15", 15)
    pages = tuple(c.input_bus(f"p{page}", PAGE_BITS) for page in range(PAGES))
    protection = c.input_bus("prot32", PAGES)
    m17 = c.input_bus("m17", MASK15.bit_length())
    supervisor = c.input("supervisor")
    write = c.input("write")
    right = c.input("right")
    privileged = c.input("privileged")
    kind = c.input_bus("kind", 2)
    start = c.input_bus("start15", RETURN_WIDTH)

    assign_blocked = m17[0]
    protect_blocked = m17[1]

    kind_not0 = not1(c, kind[0])
    kind_not1 = not1(c, kind[1])
    kind_operand = and2(c, kind_not1, kind[0])
    kind_instruction = and2(c, kind[1], kind_not0)
    kind_privilege = and2(c, kind_not1, kind_not0)
    unsupported = and2(c, kind[1], kind[0])
    request = or2(c, or2(c, kind_operand, kind_instruction), kind_privilege)

    # RZ/RP selection: two 32:1 mux trees share the mathematical page bits.
    select = address[OFFSET_BITS:OFFSET_BITS + PAGE_BITS]
    select_bar = tuple(not1(c, bit) for bit in select)

    def mux32(data):
        layer = list(data)
        for level in range(PAGE_BITS):
            layer = [mux2(c, select[level], layer[i], layer[i + 1],
                           select_bar[level])
                     for i in range(0, len(layer), 2)]
        return layer[0]

    physical_page = tuple(
        mux32([pages[page][bit] for page in range(PAGES)])
        for bit in range(PAGE_BITS))
    rz_protected = mux32(protection)
    mapped15 = address[:OFFSET_BITS] + physical_page
    page_assigned = _or_reduce(c, physical_page)

    # Address 0 is the zero operand; 1..7 are the direct panel addresses.
    addr_zero = not1(c, _or_reduce(c, address))
    low_nonzero = _or_reduce(c, address[:3])
    high_zero = not1(c, _or_reduce(c, address[3:]))
    panel_addr = and2(c, low_nonzero, high_zero)
    panel_exemption = and2(c, supervisor, panel_addr)
    zero_operand = and2(c, kind_operand, addr_zero)

    operand_denied = and2(
        c, kind_operand,
        and2(c, rz_protected,
             and2(c, not1(c, addr_zero),
                  and2(c, not1(c, protect_blocked),
                       not1(c, panel_exemption)))))
    instruction_denied = and2(
        c, kind_instruction,
        and2(c, not1(c, supervisor), not1(c, page_assigned)))
    privilege_denied = and2(
        c, kind_privilege, and2(c, privileged, not1(c, supervisor)))

    fault_valid = or2(c, or2(c, operand_denied, instruction_denied),
                      privilege_denied)
    allowed = not1(c, fault_valid)

    reason0 = or2(c, operand_denied, privilege_denied)
    reason1 = or2(c, instruction_denied, privilege_denied)

    # Causes are disjoint for one serialized request, so they can be ORed.
    cause = [c.zero] * CAUSE_WIDTH
    cause[CAUSE_OPERAND_PROTECTION.bit_length() - 1] = operand_denied
    cause[CAUSE_INSTRUCTION_PROTECTION.bit_length() - 1] = instruction_denied
    cause[CAUSE_ILLEGAL_INSTRUCTION.bit_length() - 1] = privilege_denied
    for bit in range(PAGE_BITS):
        cause[CAUSE_OPERAND_PAGE_SHIFT + bit] = and2(
            c, operand_denied, address[OFFSET_BITS + bit])

    vector_bits = ((INTERNAL_VECTOR >> i) & 1 for i in range(VECTOR_WIDTH))
    vector = [and2(c, fault_valid, c.one if bit else c.zero)
              for bit in vector_bits]

    incremented, _carry = adder(
        c, start, (c.one,) + (c.zero,) * (RETURN_WIDTH - 1), c.zero)
    use_increment = or2(
        c, operand_denied,
        and2(c, right, or2(c, instruction_denied, privilege_denied)))
    return_word = [and2(c, fault_valid,
                       mux2(c, use_increment, start[i], incremented[i]))
                   for i in range(RETURN_WIDTH)]

    saved_flags = [c.zero] * FLAGS_WIDTH
    saved_flags[SAVED_NEXT_INSTRUCTION.bit_length() - 1] = or2(
        c, operand_denied, instruction_denied)
    saved_flags[SAVED_RIGHT_HALF.bit_length() - 1] = or2(
        c, and2(c, operand_denied, right),
        and2(c, not1(c, right),
             or2(c, instruction_denied, privilege_denied)))

    access_valid = or2(c, kind_operand, kind_instruction)
    access_code = (
        or2(c, and2(c, kind_instruction, right), and2(c, kind_operand, write)),
        kind_operand,
    )

    direct_operand = and2(c, kind_operand,
                          and2(c, assign_blocked, not1(c, operand_denied)))
    direct_instruction = and2(c, kind_instruction,
                              and2(c, supervisor, not1(c, instruction_denied)))
    panel_register = and2(c, panel_addr,
                          or2(c, direct_operand, direct_instruction))

    physical_valid = and2(
        c, and2(c, allowed, access_valid),
        and2(c, not1(c, panel_register), not1(c, zero_operand)))
    use_mapping = or2(c, and2(c, kind_operand, not1(c, assign_blocked)),
                      and2(c, kind_instruction, not1(c, supervisor)))
    physical_address = tuple(
        and2(c, physical_valid,
             mux2(c, use_mapping, address[i], mapped15[i]))
        for i in range(RETURN_WIDTH))

    c.output("zero_operand", zero_operand)
    c.output("panel_register", panel_register)
    c.output("assignment_blocked", assign_blocked)
    c.output("protection_blocked", protect_blocked)
    c.output("rz_protected", rz_protected)
    c.output("page_assigned", page_assigned)
    c.output("allowed", allowed)
    c.output("fault_valid", fault_valid)
    c.output("unsupported", unsupported)
    c.output("access_valid", access_valid)
    c.output("physical_valid", physical_valid)
    c.output_bus("reason_code", (reason0, reason1))
    c.output_bus("cause", cause)
    c.output_bus("vector", vector)
    c.output_bus("return_word", return_word)
    c.output_bus("saved_flags", saved_flags)
    c.output_bus("access_code", access_code)
    c.output_bus("physical_address", physical_address)
    c.output_bus("mapped15", mapped15)
    return c


def resources(circuit=None):
    """Measure a real ``Circuit``; KR1554LA3 sections are four per package."""
    c = build_circuit() if circuit is None else circuit
    measured = c.resources()
    return {
        "nand_gates": measured["nand_gates"],
        "packages": measured["quad_nand_packages"],
        "part": PACKAGE_PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "unused_nand_sections": measured["unused_nand_sections"],
        "depth": measured["max_logic_depth"],
        "max_internal_input_loads": measured["max_internal_input_loads"],
        "scope": ("functional four-NAND package allocation from the explicit "
                  "Circuit; not an electrically qualified BOM"),
    }


# ------------------------------------------------------------------- inputs
def decision_inputs(*, address, pages, protection, m17, supervisor, kind,
                    write=False, right=False, privileged=False, start_k=0):
    """Build the complete input vector from a canonical-state snapshot."""
    if type(address) is not int or not 0 <= address <= MASK15:
        raise ValueError("address must fit 15 bits")
    if len(pages) != PAGES or any(
            type(page) is not int or not 0 <= page < PAGES for page in pages):
        raise ValueError(f"RP must contain {PAGES} five-bit pages")
    if type(protection) is not int or not 0 <= protection < (1 << PAGES):
        raise ValueError("RZ mask must fit 32 bits")
    if type(m17) is not int or not 0 <= m17 <= MASK15:
        raise ValueError("M17 must fit 15 bits")
    if type(start_k) is not int or not 0 <= start_k <= MASK15:
        raise ValueError("start word must fit 15 bits")
    if kind not in (KIND_PRIVILEGE, KIND_OPERAND, KIND_INSTRUCTION,
                    KIND_UNSUPPORTED):
        raise ValueError(f"unsupported request kind: {kind!r}")
    for name, value in (("write", write), ("right", right),
                        ("privileged", privileged)):
        if type(value) is not bool:
            raise TypeError(f"{name} must be bool")
    supervisor_flag = _supervisor_flag(supervisor)

    inputs = bus_inputs("addr15", RETURN_WIDTH, address)
    inputs.update(bus_inputs("start15", RETURN_WIDTH, start_k))
    inputs.update(bus_inputs("m17", MASK15.bit_length(), m17))
    inputs.update(bus_inputs("kind", 2, kind))
    for page, physical in enumerate(pages):
        inputs.update(bus_inputs(f"p{page}", PAGE_BITS, physical))
    inputs.update(bus_inputs("prot32", PAGES, protection))
    inputs.update({
        "supervisor": int(supervisor_flag),
        "write": int(write),
        "right": int(right),
        "privileged": int(privileged),
    })
    return inputs


# ------------------------------------------------------------------ harness
class ProtectionDecisionNetlist:
    """Compare the explicit NAND network with the canonical decision paths."""

    def __init__(self, bank=None, *, seed=0x44454349, random_cases=160):
        self.equivalence = ProtectionEquivalence(
            bank=bank, seed=seed, random_cases=random_cases)
        self.bank = self.equivalence.bank
        self.circuit = build_circuit()
        self.seed = seed
        self.random_cases = random_cases
        self.reset()

    def reset(self):
        self.cases = 0
        self.compared = 0
        self.mismatches = []
        self._fast_report = None
        self._restore_checks = []
        return self

    def resources(self):
        return resources(self.circuit)

    def build_cases(self):
        return self.equivalence.build_cases()

    def build_directed_cases(self):
        return self.equivalence.build_directed_cases()

    def build_random_cases(self, count=None, seed=None):
        return self.equivalence.build_random_cases(count, seed)

    def _compare(self, case, field, expected, observed):
        self.compared += 1
        if not _same(expected, observed):
            self.mismatches.append({
                "case": case.name, "kind": case.kind, "field": field,
                "expected": expected, "observed": observed,
                "address": case.address,
            })

    def _oracle(self, case):
        if case.kind == "operand":
            return self.equivalence._operand_expectation(case)
        if case.kind == "instruction":
            return self.equivalence._instruction_expectation(case)
        return self.equivalence._privilege_expectation(case)

    @staticmethod
    def _right_input(case):
        if case.kind == "instruction":
            return bool(case.right_half)
        return bool(case.state.h) if case.right is None else bool(case.right)

    def _run_case(self, case):
        kind = case.kind
        if kind not in KIND_CODES:
            raise ValueError(f"unsupported case kind: {kind!r}")
        probe_address = 0 if case.address is None else case.address
        if type(probe_address) is not int or not 0 <= probe_address <= MASK15:
            raise ValueError("address must fit 15 bits")
        state = case.state
        start = state.k if case.start_k is None else case.start_k
        inputs = decision_inputs(
            address=probe_address, pages=state.rp, protection=state.rz,
            m17=state.m17, supervisor=case.supervisor,
            kind=KIND_CODES[kind], write=case.write,
            right=self._right_input(case), privileged=case.privileged,
            start_k=start)
        outputs = self.circuit.evaluate(inputs)
        oracle = self._oracle(case)
        page = probe_address >> OFFSET_BITS
        fault = oracle["reason"] is not None

        self._compare(case, "zero_operand",
                      bool(oracle.get("zero_operand", False)),
                      _bit(outputs, "zero_operand"))
        self._compare(case, "panel_register",
                      bool(oracle.get("panel_register", False)),
                      _bit(outputs, "panel_register"))
        self._compare(case, "assignment_blocked",
                      bool(state.m17 & ASSIGNMENT_BLOCKED),
                      _bit(outputs, "assignment_blocked"))
        self._compare(case, "protection_blocked",
                      bool(state.m17 & PROTECTION_BLOCKED),
                      _bit(outputs, "protection_blocked"))
        self._compare(case, "rz_protected",
                      bool(state.rz & (1 << page)),
                      _bit(outputs, "rz_protected"))
        self._compare(case, "page_assigned", state.rp[page] != 0,
                      _bit(outputs, "page_assigned"))
        self._compare(case, "allowed", oracle["allowed"],
                      _bit(outputs, "allowed"))
        self._compare(case, "fault_valid", fault,
                      _bit(outputs, "fault_valid"))
        self._compare(case, "unsupported", False,
                      _bit(outputs, "unsupported"))
        self._compare(case, "reason", oracle["reason"],
                      CODE_REASONS[bus_value(outputs, "reason_code", 2)])
        self._compare(case, "cause", oracle["cause"],
                      bus_value(outputs, "cause", CAUSE_WIDTH))
        self._compare(case, "vector",
                      oracle["vector"] if fault else 0,
                      bus_value(outputs, "vector", VECTOR_WIDTH))
        self._compare(case, "return_word",
                      oracle["return_word"] if fault else 0,
                      bus_value(outputs, "return_word", RETURN_WIDTH))
        self._compare(case, "saved_flags",
                      oracle["saved_flags"] if fault else 0,
                      bus_value(outputs, "saved_flags", FLAGS_WIDTH))

        access = oracle.get("access")
        self._compare(case, "access_valid", access is not None,
                      _bit(outputs, "access_valid"))
        self._compare(case, "access_code",
                      0 if access is None else AccessKind[access].value,
                      bus_value(outputs, "access_code", ACCESS_WIDTH))
        physical = oracle.get("physical_address")
        self._compare(case, "physical_valid", physical is not None,
                      _bit(outputs, "physical_valid"))
        self._compare(case, "physical_address",
                      0 if physical is None else physical,
                      bus_value(outputs, "physical_address", RETURN_WIDTH))

        # Independent observation of the existing MemoryBlock page mapping,
        # clocked from the same canonical cells as the NAND inputs.
        self._compare(case, "mapping.translate",
                      self.equivalence.memory.mapping.translate(probe_address),
                      bus_value(outputs, "mapped15", RETURN_WIDTH))
        self._compare(case, "mapping.is_protected",
                      self.equivalence.memory.mapping.is_protected(page),
                      _bit(outputs, "rz_protected"))
        for field in ("assignment_blocked", "protection_blocked",
                      "rz_protected", "page_assigned"):
            if field in oracle:
                self._compare(case, f"oracle.{field}", oracle[field],
                              _bit(outputs, field))

    def run(self, cases=None):
        selected = list(self.build_cases() if cases is None else cases)
        for case in selected:
            if case.kind not in KIND_CODES:
                raise ValueError(f"unsupported case kind: {case.kind!r}")
            address = 0 if case.address is None else case.address
            if type(address) is not int or not 0 <= address <= MASK15:
                raise ValueError("address outside 0..0x7FFF is unsupported")
        self.reset()
        fast = self.equivalence.run(selected)
        self._fast_report = fast
        snapshot = self.bank.snapshot()
        try:
            for case in selected:
                self.equivalence._apply_state(case.state)
                self._run_case(case)
                self.cases += 1
        finally:
            record = self.equivalence._restore_bank(snapshot, "decision_run")
            self._restore_checks.append(record)
            if not record["ok"]:
                self.mismatches.append({
                    "case": "bank_restore", "kind": "restore",
                    "field": "bank_restore:decision_run",
                    "expected": "restored canonical bank",
                    "observed": f"differences={record['differences']}",
                    "address": None,
                })
        return self.report()

    def report(self):
        fast = self._fast_report or {}
        fast_mismatches = list(fast.get("mismatches", ()))
        mismatches = fast_mismatches + list(self.mismatches)
        return {
            "schema": SCHEMA,
            "block": "explicit NAND protection decision network (observe/reference)",
            "verified": False,
            "timing_status": TIMING_STATUS,
            "cases": self.cases,
            "compared": self.compared + fast.get("compared", 0),
            "mismatches": mismatches,
            "mismatch_count": len(mismatches),
            "resources": self.resources(),
            "equivalence": {
                "block": fast.get("block"),
                "cases": fast.get("cases", 0),
                "compared": fast.get("compared", 0),
                "mismatches": len(fast_mismatches),
                "coverage": dict(fast.get("coverage", {})),
            },
            "bank_source": ("caller_supplied" if self.equivalence._external_bank
                            else "private_test_harness"),
            "restore_checks": [dict(record) for record in self._restore_checks],
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "unsupported": list(UNSUPPORTED),
            "scope": ("logical operand/instruction/privilege decisions and "
                      "fault descriptor fields only; no guest handler, no "
                      "device data and no timing"),
        }


__all__ = [
    "ASSUMPTIONS", "CODE_REASONS", "KIND_CODES", "KIND_INSTRUCTION",
    "KIND_OPERAND", "KIND_PRIVILEGE", "KIND_UNSUPPORTED", "PACKAGE_PART",
    "SCHEMA", "SECTIONS_PER_PACKAGE", "TIMING_STATUS", "UNMODELLED",
    "UNSUPPORTED", "ProtectionDecisionNetlist", "build_circuit",
    "decision_inputs", "resources",
]
