"""Test-only equivalence harness for operand/instruction protection.

This module does not model new hardware.  It compares two existing Python
read paths on identical canonical register contents:

* ``ProtectionBlock.evaluate_operand`` / ``evaluate_instruction`` /
  ``evaluate_privilege`` (decision plus serial fault descriptor);
* ``MemoryBlock.mapping.translate`` / ``is_protected`` (RP/RZ mapping);
* an independent oracle transcribed from the C# sources:
  ``PageAssignment.ResolveOperand`` / ``ResolveInstruction``,
  ``HardwareMemoryExceptions.MemoryAccessKind``,
  ``InstructionExecutor.Supervisor.DescribeSupervisorFailure``,
  ``SupervisorControl`` saved-flag constants and ``SupervisorMode``.

No guest handler, supervisor entry, device I/O, panel-register data value or
memory word is executed or read.  Differences are appended to ``mismatches``;
this harness never edits protection.py, memory_block.py or the bank to hide a
discrepancy.  ``timing_status`` is ``"unknown"`` because all checks are logical
and untimed.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from memory_block import MASK15, PAGES, PAGE_WORDS, MemoryBlock  # noqa: E402
from protection import ProtectionBlock  # noqa: E402
from register_map import RegisterBank  # noqa: E402

# Constants transcribed from the C# reference, not imported from the Python
# block under test.  Classical32K configuration only (RP: 32 x 5 bits, RZ: 32
# bits); SIMH 512K assignment encoding is out of scope.
SOURCE_FILES = (
    "../besm6.net/src/Besm6.Processor/Memory/PageAssignment.cs:130-175",
    "../besm6.net/src/Besm6.Processor/Memory/HardwareMemoryExceptions.cs:3-37",
    "../besm6.net/src/Besm6.Processor/Execution/"
    "InstructionExecutor.Supervisor.cs:43-93",
    "../besm6.net/src/Besm6.Architecture/State/ControlUnitStatus.cs:5-29",
    "../besm6.net/src/Besm6.Architecture/Supervisor/SupervisorMode.cs",
    "../besm6.net/src/Besm6.Processor/Supervisor/SupervisorControl.cs:19-21",
    "../besm6.net/src/Besm6.Processor/Execution/InstructionExecutor.cs:80-120",
)
CS_PAGE_SIZE = 1024
CS_PAGE_COUNT = 32
CS_OFFSET_BITS = 10
CS_ASSIGNMENT_BLOCKED = 0x001
CS_PROTECTION_BLOCKED = 0x002
CS_INTERNAL_VECTOR = 0x140
CS_CAUSE_ILLEGAL_INSTRUCTION = 1 << 12
CS_CAUSE_INSTRUCTION_PROTECTION = 1 << 13
CS_CAUSE_OPERAND_PROTECTION = 1 << 19
CS_OPERAND_PAGE_SHIFT = 4
CS_SAVED_RIGHT_HALF = 0x100
CS_SAVED_NEXT_INSTRUCTION = 0x200

REASON_OPERAND = "operand_protection"
REASON_INSTRUCTION = "instruction_zero_assignment"
REASON_PRIVILEGE = "privileged_instruction"
TIMING_STATUS = "unknown"

IDENTITY_RP = tuple(range(CS_PAGE_COUNT))
BOUNDARY_ADDRESSES = (
    0, 1, 2, 7, 8,
    CS_PAGE_SIZE - 1, CS_PAGE_SIZE, CS_PAGE_SIZE + 1,
    2 * CS_PAGE_SIZE - 1, 2 * CS_PAGE_SIZE,
    15 * CS_PAGE_SIZE + CS_PAGE_SIZE - 1,
)
COVERAGE_KEYS = (
    "zero_operand", "operand_panel_register", "instruction_panel_register",
    "operand_denied", "instruction_denied", "privilege_denied",
    "operand_rz_protection", "instruction_zero_assignment",
    "supervisor_addresses_1_7", "supervisor_panel_exemption",
    "assignment_blocked", "protection_blocked", "operand_cause",
    "instruction_cause", "privilege_cause",
)
OPERAND_FIELDS = (
    "access", "address", "page", "supervisor", "allowed",
    "physical_address", "zero_operand", "panel_register",
    "assignment_blocked", "protection_blocked", "rz_protected",
    "page_assigned", "reason", "cause", "vector", "return_word",
    "saved_flags", "timing_status",
)
INSTRUCTION_FIELDS = tuple(
    name for name in OPERAND_FIELDS if name != "zero_operand")
PRIVILEGE_FIELDS = (
    "privileged", "supervisor", "allowed", "cause", "vector",
    "return_word", "saved_flags", "timing_status",
)
FAULT_FIELDS = (
    "reason", "address", "page", "access", "cause", "vector",
    "return_word", "saved_flags", "timing_status",
)
ASSUMPTIONS = (
    "Classical32K geometry: 15-bit addresses, RP[0..31] as 5-bit physical "
    "pages and a 32-bit RZ mask; SIMH expanded RP/RZ encoding is not compared.",
    "Instruction fetch half is the start-of-instruction right flag, as in "
    "InstructionExecutor.FetchInstruction(K, IsRightHalf); the harness keeps "
    "H consistent with right_half for instruction cases.",
    "start K and right may be passed explicitly as an in-flight snapshot; "
    "otherwise canonical K/H cells are used, matching DescribeSupervisorFailure.",
    "Supervisor mode 0 (mathematical) is not a supervisor mode; modes 1/2 and "
    "boolean True are. Every case passes an explicit supervisor argument, so "
    "no software-bootstrap default is implied.",
    "Only the classical M17 bits AssignmentBlocked (0x001) and "
    "ProtectionBlocked (0x002) affect admission; other status bits are "
    "ignored by PageAssignment.ResolveOperand.",
    "A supplied bank is borrowed: the harness snapshots and restores every "
    "canonical cell and verifies the restoration. A private bank is a test "
    "harness container only, not a claim about hardware reset state.",
    "MemoryBlock.mapping.translate/is_protected are read-only observations of "
    "the same canonical cells; no memory data word, buffer or store is touched.",
    "Address bounds violations are host validation errors, not guest faults, "
    "so all generated addresses fit 15 bits.",
    "Zero instruction address is compared at the PageAssignment protection "
    "layer only; the separate CPU 'jump to zero' rule is not in scope.",
)
UNMODELLED = (
    "panel register data values and guest panel reads/writes; only "
    "MemoryAddressKind.PanelRegister classification is compared",
    "device I/O, peripheral protection, PRP and all attached peripherals",
    "guest interrupt handler execution, supervisor entry and M23/M26/M27 "
    "writes; only fault descriptors are compared",
    "overlapped RK/RR prefetch, fault sampling instant, store publication "
    "and delayed-write timing",
    "priority between simultaneous operand/instruction faults",
    "SIMH 512K expanded RP encoding and 64K assignment bits",
    "hardware cold-reset values of RZ/RP/M17/K/H",
    "netlist, pinout, gate delays and electrical BOM",
)


def _same(expected, observed):
    """Compare without treating bool and int as interchangeable."""
    if isinstance(expected, bool) or isinstance(observed, bool):
        return type(expected) is type(observed) and expected == observed
    return expected == observed


def _supervisor_flag(value):
    if type(value) is bool:
        return value
    if type(value) is int:
        if value not in (0, 1, 2):
            raise ValueError(f"unknown supervisor mode: {value!r}")
        return value != 0
    raise TypeError("supervisor must be bool or SupervisorMode value")


def _start_word(case):
    return case.state.k if case.start_k is None else case.start_k


def _right_flag(case):
    return bool(case.state.h) if case.right is None else case.right


def _fault_descriptor(reason, address, page, start, right):
    """Serial supervisor descriptor from InstructionExecutor.Supervisor.cs."""
    if reason == REASON_OPERAND:
        cause = CS_CAUSE_OPERAND_PROTECTION | (page << CS_OPERAND_PAGE_SHIFT)
        return_word = (start + 1) & MASK15
        saved_flags = (CS_SAVED_NEXT_INSTRUCTION | CS_SAVED_RIGHT_HALF
                       if right else CS_SAVED_NEXT_INSTRUCTION)
        access = None  # callers supply the request-specific MemoryAccessKind
    elif reason == REASON_INSTRUCTION:
        cause = CS_CAUSE_INSTRUCTION_PROTECTION
        return_word = ((start + 1) & MASK15) if right else start
        saved_flags = (CS_SAVED_NEXT_INSTRUCTION if right
                       else CS_SAVED_NEXT_INSTRUCTION | CS_SAVED_RIGHT_HALF)
        access = None
    elif reason == REASON_PRIVILEGE:
        cause = CS_CAUSE_ILLEGAL_INSTRUCTION
        return_word = ((start + 1) & MASK15) if right else start
        saved_flags = 0 if right else CS_SAVED_RIGHT_HALF
        access = None
    else:
        raise ValueError(f"unknown fault reason: {reason}")
    return {
        "reason": reason,
        "address": address,
        "page": page,
        "access": access,
        "cause": cause,
        "vector": CS_INTERNAL_VECTOR,
        "return_word": return_word,
        "saved_flags": saved_flags,
        "timing_status": TIMING_STATUS,
    }


def _clear_result(**fields):
    base = {
        "reason": None, "cause": 0, "vector": None, "return_word": None,
        "saved_flags": None, "fault": None, "timing_status": TIMING_STATUS,
    }
    base.update(fields)
    return base


@dataclass(frozen=True)
class RegisterState:
    """Canonical cell contents installed before one comparison."""

    rz: int = 0
    rp: tuple[int, ...] = IDENTITY_RP
    m17: int = 0
    k: int = 0
    h: int = 0


@dataclass(frozen=True)
class EquivalenceCase:
    """One source-backed request and the state in which to issue it."""

    name: str
    kind: str
    address: int | None
    state: RegisterState = field(default_factory=RegisterState)
    write: bool = False
    supervisor: bool | int = False
    right_half: bool = False
    privileged: bool = True
    start_k: int | None = None
    right: bool | None = None


class ProtectionEquivalence:
    """Compare the Python protection decision paths on identical state.

    ``bank`` is optional.  When supplied it is borrowed, never owned: the
    constructor and every ``run`` take a full ``RegisterBank.snapshot()`` and
    restore/verify it in a ``finally`` block.  Without ``bank`` a private bank
    is built and explicitly reported as a test harness, not hardware state.
    """

    def __init__(self, bank=None, *, seed=0x50524556, random_cases=160):
        if type(seed) is not int or type(random_cases) is not int:
            raise TypeError("seed and random_cases must be integers")
        if random_cases < 0:
            raise ValueError("random_cases must not be negative")
        self.seed = seed
        self.random_cases = random_cases
        self._external_bank = bank is not None
        self.bank = bank if bank is not None else RegisterBank(IntCell)
        self._construction_restore = None
        self._construction_mismatches = []

        if not self._external_bank:
            self._initialise_private_bank()

        snapshot = self.bank.snapshot() if self._external_bank else None
        # ProtectionBlock binds cells but does not write them.  MemoryBlock's
        # PageMap constructor installs identity RP and RZ=0, so a borrowed bank
        # must be restored immediately after construction as well.
        self.protection = ProtectionBlock(bank=self.bank,
                                          default_supervisor=False)
        self.memory = MemoryBlock(bank=self.bank)
        if snapshot is not None:
            record = self._restore_bank(snapshot, "construction")
            self._construction_restore = record
            if not record["ok"]:
                self._construction_mismatches.append(
                    self._restore_mismatch(record))
        self.reset()

    # ------------------------------------------------------------- bank care
    def _initialise_private_bank(self):
        for page in range(PAGES):
            self.bank.register("RP", page).clock(page)
        for name, value in (("RZ", 0), ("M17", 0), ("K", 0), ("H", 0)):
            self.bank.register(name).clock(value)

    def _restore_bank(self, snapshot, when):
        # RegisterBank.snapshot() is keyed by canonical register name with a
        # tuple of cell values; RegisterBank.clock() needs (name, index) keys.
        updates = {}
        for name, values in snapshot.items():
            for index, value in enumerate(values):
                updates[(name, index)] = value
        self.bank.clock(updates)
        after = self.bank.snapshot()
        differences = []
        for name in sorted(set(snapshot) | set(after)):
            before_values = snapshot.get(name, ())
            after_values = after.get(name, ())
            for index in range(max(len(before_values), len(after_values))):
                before = (before_values[index]
                          if index < len(before_values) else None)
                current = (after_values[index]
                           if index < len(after_values) else None)
                if before != current:
                    differences.append(f"{name}[{index}]")
        return {"when": when, "ok": not differences,
                "differences": differences}

    def _restore_mismatch(self, record):
        return {
            "case": "bank_restore",
            "kind": "restore",
            "field": f"bank_restore:{record['when']}",
            "expected": "restored canonical bank",
            "observed": f"differences={record['differences']}",
            "address": None,
        }

    def _apply_state(self, state):
        if type(state.rz) is not int or not 0 <= state.rz < (1 << PAGES):
            raise ValueError("RZ mask must fit 32 bits")
        if len(state.rp) != PAGES or any(
                type(page) is not int or not 0 <= page < PAGES
                for page in state.rp):
            raise ValueError(f"RP must contain {PAGES} 5-bit pages")
        if type(state.m17) is not int or not 0 <= state.m17 <= MASK15:
            raise ValueError("M17 must fit 15 bits")
        if type(state.k) is not int or not 0 <= state.k <= MASK15:
            raise ValueError("K must fit 15 bits")
        if type(state.h) is not int or state.h not in (0, 1):
            raise ValueError("H must be 0 or 1")
        updates = {("RZ", 0): state.rz, ("M17", 0): state.m17,
                   ("K", 0): state.k, ("H", 0): state.h}
        updates.update((("RP", page), physical)
                       for page, physical in enumerate(state.rp))
        self.bank.clock(updates)

    # ----------------------------------------------------------- case streams
    @staticmethod
    def _case(name, kind, address, state=None, **kwargs):
        if state is None:
            state = RegisterState()
        return EquivalenceCase(name=name, kind=kind, address=address,
                               state=state, **kwargs)

    def build_directed_cases(self):
        """Hand-picked vectors for every required equivalence boundary."""
        identity = RegisterState()
        cases = [
            self._case("zero_operand_rz_page0", "operand", 0,
                       replace(identity, rz=1), supervisor=False, right=True),
            self._case("zero_operand_all_m17", "operand", 0,
                       replace(identity, rz=1, m17=3), supervisor=True,
                       write=True),
        ]
        for address in BOUNDARY_ADDRESSES:
            page = address >> CS_OFFSET_BITS
            state = replace(identity, rz=1 << page)
            for supervisor in (False, True):
                cases.append(self._case(
                    f"operand_boundary_{address:04X}_sup{int(supervisor)}",
                    "operand", address, state, supervisor=supervisor,
                    write=bool(address & 1), start_k=0x7FFF,
                    right=bool(address & 2)))
                cases.append(self._case(
                    f"instruction_boundary_{address:04X}_sup{int(supervisor)}",
                    "instruction", address, state, supervisor=supervisor,
                    right_half=bool(address & 1), start_k=0x7FFF))

        # Supervisor addresses 1..7: RZ exemption and direct panel routing
        # are separate decisions; both are exercised.
        remapped = replace(identity, rz=1, rp=(17,) + IDENTITY_RP[1:])
        for address in range(1, 8):
            cases.append(self._case(
                f"operand_supervisor_address_{address}_mapped", "operand",
                address, remapped, supervisor=True, write=address % 2 == 0))
            cases.append(self._case(
                f"operand_supervisor_address_{address}_panel", "operand",
                address, replace(remapped, m17=CS_ASSIGNMENT_BLOCKED),
                supervisor=True))
            cases.append(self._case(
                f"operand_mathematical_address_{address}_rz", "operand",
                address, remapped, supervisor=False))
            cases.append(self._case(
                f"instruction_supervisor_address_{address}", "instruction",
                address, replace(identity, rp=(0,) + IDENTITY_RP[1:]),
                supervisor=True, right_half=address % 2 == 1))
            cases.append(self._case(
                f"instruction_supervisor_address_{address}_m17",
                "instruction", address,
                replace(identity, rp=(0,) + IDENTITY_RP[1:],
                        m17=CS_ASSIGNMENT_BLOCKED), supervisor=True))

        for m17 in (0, CS_ASSIGNMENT_BLOCKED, CS_PROTECTION_BLOCKED,
                    CS_ASSIGNMENT_BLOCKED | CS_PROTECTION_BLOCKED,
                    0x004, 0x40F):
            state = replace(remapped, m17=m17)
            cases.append(self._case(f"operand_m17_{m17:03X}", "operand", 5,
                                    state, supervisor=False, start_k=0o1000,
                                    right=False))
            cases.append(self._case(f"instruction_m17_{m17:03X}",
                                    "instruction", 5, state,
                                    supervisor=False, right_half=True))

        permuted = tuple((page * 7 + 3) % PAGES for page in range(PAGES))
        for page, offset in ((0, 0), (1, CS_PAGE_SIZE - 1), (15, 9),
                             (27, 0), (31, CS_PAGE_SIZE - 1)):
            address = page * CS_PAGE_SIZE + offset
            cases.append(self._case(
                f"operand_rp_remap_page_{page}", "operand", address,
                replace(identity, rp=permuted), supervisor=False,
                write=True))
            cases.append(self._case(
                f"instruction_rp_remap_page_{page}", "instruction", address,
                replace(identity, rp=permuted, rz=1 << page),
                supervisor=False))

        closed = replace(identity, rz=1 << 2,
                         rp=IDENTITY_RP[:2] + (0,) + IDENTITY_RP[3:])
        for right_half in (False, True):
            cases.append(self._case(
                f"instruction_zero_assignment_right{int(right_half)}",
                "instruction", 2 * CS_PAGE_SIZE + 9, closed,
                supervisor=False, right_half=right_half, start_k=0o1000))
        cases.append(self._case(
            "instruction_zero_assignment_wrap", "instruction",
            2 * CS_PAGE_SIZE, closed, supervisor=False, start_k=MASK15,
            right_half=True))
        cases.append(self._case(
            "instruction_supervisor_zero_assignment_direct", "instruction",
            2 * CS_PAGE_SIZE + 9, closed, supervisor=True, right_half=False))

        cases.append(self._case(
            "operand_cause_wrap", "operand", 31 * CS_PAGE_SIZE + 1023,
            replace(identity, rz=1 << 31), supervisor=False,
            start_k=MASK15, right=True))
        cases.append(self._case(
            "operand_assignment_blocked_no_rz_bypass", "operand", 5,
            replace(remapped, m17=CS_ASSIGNMENT_BLOCKED), supervisor=False))

        for mode in (False, 0, 1, 2, True):
            for right in (False, True):
                cases.append(self._case(
                    f"privilege_mode_{mode}_right{int(right)}", "privilege",
                    None, identity, supervisor=mode, privileged=True,
                    right=right, start_k=MASK15 if right else 0o1000))
            cases.append(self._case(f"privilege_unprivileged_mode_{mode}",
                                    "privilege", None, identity,
                                    supervisor=mode, privileged=False,
                                    start_k=0o1000))
        return cases

    def build_random_cases(self, count=None, seed=None):
        """Deterministic pseudorandom stream over state and request fields."""
        count = self.random_cases if count is None else count
        seed = self.seed if seed is None else seed
        rng = random.Random(seed)
        cases = []
        for index in range(count):
            rp = (tuple((page * 11 + 7) % PAGES for page in range(PAGES))
                  if index % 5 == 0
                  else tuple(rng.randrange(PAGES) for _ in range(PAGES)))
            m17 = rng.choice((0, CS_ASSIGNMENT_BLOCKED, CS_PROTECTION_BLOCKED,
                              CS_ASSIGNMENT_BLOCKED | CS_PROTECTION_BLOCKED,
                              0x004, 0x40F, rng.randrange(1 << 15)))
            state = RegisterState(
                rz=rng.getrandbits(PAGES), rp=rp, m17=m17,
                k=rng.randrange(1 << 15), h=0)
            supervisor = rng.choice((False, True, 0, 1, 2))
            address = (BOUNDARY_ADDRESSES[index % len(BOUNDARY_ADDRESSES)]
                       if index % 4 == 0 else rng.randrange(1 << 15))
            kind = rng.choice(("operand", "operand", "instruction",
                               "instruction", "privilege"))
            start_k = (None if index % 3 == 0 else rng.randrange(1 << 15))
            right_half = bool(rng.getrandbits(1))
            state = replace(state, h=int(right_half))
            cases.append(self._case(
                f"random_{seed:08X}_{index:04d}", kind,
                None if kind == "privilege" else address, state,
                write=bool(rng.getrandbits(1)), supervisor=supervisor,
                right_half=right_half, privileged=bool(rng.getrandbits(1)),
                start_k=start_k,
                right=None if kind == "instruction" else bool(rng.getrandbits(1))))
        return cases

    def build_cases(self):
        return self.build_directed_cases() + self.build_random_cases()

    # --------------------------------------------------------------- oracle
    def _operand_expectation(self, case):
        state, address = case.state, case.address
        page = address >> CS_OFFSET_BITS
        supervisor = _supervisor_flag(case.supervisor)
        physical_page = state.rp[page]
        mapping_translation = physical_page * CS_PAGE_SIZE + address % CS_PAGE_SIZE
        assignment_blocked = bool(state.m17 & CS_ASSIGNMENT_BLOCKED)
        protection_blocked = bool(state.m17 & CS_PROTECTION_BLOCKED)
        rz_protected = bool(state.rz & (1 << page))
        zero_operand = address == 0
        panel_exemption = supervisor and address <= 7
        expected = {
            "access": "OPERAND_WRITE" if case.write else "OPERAND_READ",
            "address": address,
            "page": page,
            "supervisor": supervisor,
            "assignment_blocked": assignment_blocked,
            "protection_blocked": protection_blocked,
            "rz_protected": rz_protected,
            "page_assigned": physical_page != 0,
            "mapping_translation": mapping_translation,
            "uses_assignment": False,
            "zero_operand": zero_operand,
        }
        if zero_operand:
            expected.update(_clear_result(
                allowed=True, physical_address=None, panel_register=False))
            return expected
        if not protection_blocked and not panel_exemption and rz_protected:
            fault = _fault_descriptor(
                REASON_OPERAND, address, page, _start_word(case),
                _right_flag(case))
            fault["access"] = expected["access"]
            expected.update(_clear_result(
                allowed=False, physical_address=None, panel_register=False,
                reason=REASON_OPERAND, cause=fault["cause"],
                vector=fault["vector"], return_word=fault["return_word"],
                saved_flags=fault["saved_flags"], fault=fault))
            return expected
        if assignment_blocked:
            # PageAssignment.ResolveDirect: panel registers 1..7, otherwise
            # the mathematical address is already the physical address.
            panel_register = 1 <= address <= 7
            expected.update(_clear_result(
                allowed=True,
                physical_address=None if panel_register else address,
                panel_register=panel_register))
            return expected
        expected.update(_clear_result(
            allowed=True, physical_address=mapping_translation,
            panel_register=False, uses_assignment=True))
        return expected

    def _instruction_expectation(self, case):
        state, address = case.state, case.address
        page = address >> CS_OFFSET_BITS
        supervisor = _supervisor_flag(case.supervisor)
        physical_page = state.rp[page]
        mapping_translation = physical_page * CS_PAGE_SIZE + address % CS_PAGE_SIZE
        right = case.right_half  # FetchInstruction(K, IsRightHalf)
        expected = {
            "access": "INSTRUCTION_RIGHT" if right else "INSTRUCTION_LEFT",
            "address": address,
            "page": page,
            "supervisor": supervisor,
            "assignment_blocked": bool(state.m17 & CS_ASSIGNMENT_BLOCKED),
            "protection_blocked": bool(state.m17 & CS_PROTECTION_BLOCKED),
            "rz_protected": bool(state.rz & (1 << page)),
            "page_assigned": physical_page != 0,
            "mapping_translation": mapping_translation,
            "uses_assignment": False,
        }
        if not supervisor and physical_page == 0:
            fault = _fault_descriptor(REASON_INSTRUCTION, address, page,
                                      _start_word(case), right)
            fault["access"] = expected["access"]
            expected.update(_clear_result(
                allowed=False, physical_address=None, panel_register=False,
                reason=REASON_INSTRUCTION, cause=fault["cause"],
                vector=fault["vector"], return_word=fault["return_word"],
                saved_flags=fault["saved_flags"], fault=fault))
            return expected
        if supervisor and 1 <= address <= 7:
            expected.update(_clear_result(
                allowed=True, physical_address=None, panel_register=True))
            return expected
        if supervisor:
            expected.update(_clear_result(
                allowed=True, physical_address=address,
                panel_register=False))
            return expected
        expected.update(_clear_result(
            allowed=True, physical_address=mapping_translation,
            panel_register=False, uses_assignment=True))
        return expected

    def _privilege_expectation(self, case):
        supervisor = _supervisor_flag(case.supervisor)
        allowed = not case.privileged or supervisor
        expected = {
            "privileged": case.privileged,
            "supervisor": supervisor,
            "allowed": allowed,
        }
        if allowed:
            expected.update(_clear_result())
            return expected
        fault = _fault_descriptor(REASON_PRIVILEGE, None, None,
                                  _start_word(case), _right_flag(case))
        expected.update(_clear_result(
            reason=REASON_PRIVILEGE, cause=fault["cause"],
            vector=fault["vector"], return_word=fault["return_word"],
            saved_flags=fault["saved_flags"], fault=fault))
        return expected

    # ----------------------------------------------------------- comparison
    def _compare(self, case, name, expected, observed):
        self.compared += 1
        if not _same(expected, observed):
            self.mismatches.append({
                "case": case.name,
                "kind": case.kind,
                "field": name,
                "expected": expected,
                "observed": observed,
                "address": case.address,
            })

    def _update_coverage(self, case, expected):
        if expected.get("zero_operand"):
            self._coverage["zero_operand"] += 1
        if expected.get("panel_register"):
            key = ("operand_panel_register" if case.kind == "operand"
                   else "instruction_panel_register")
            self._coverage[key] += 1
        if expected.get("allowed") is False:
            self._coverage[f"{case.kind}_denied"] += 1
        if case.kind == "operand":
            if expected["rz_protected"]:
                self._coverage["operand_rz_protection"] += 1
            if expected["assignment_blocked"]:
                self._coverage["assignment_blocked"] += 1
            if expected["protection_blocked"]:
                self._coverage["protection_blocked"] += 1
            if (expected["supervisor"] and 1 <= case.address <= 7
                    and expected["rz_protected"]):
                self._coverage["supervisor_panel_exemption"] += 1
        elif case.kind == "instruction":
            if not expected["supervisor"] and not expected["page_assigned"]:
                self._coverage["instruction_zero_assignment"] += 1
        if expected["cause"]:
            key = {"operand": "operand_cause",
                   "instruction": "instruction_cause",
                   "privilege": "privilege_cause"}[case.kind]
            self._coverage[key] += 1
        if case.address is not None and 1 <= case.address <= 7:
            self._coverage["supervisor_addresses_1_7"] += 1

    def _run_case(self, case):
        self._apply_state(case.state)
        if case.kind == "operand":
            observed = self.protection.evaluate_operand(
                case.address, case.write, supervisor=case.supervisor,
                start_k=case.start_k, right=case.right)
            expected = self._operand_expectation(case)
            fields = OPERAND_FIELDS
        elif case.kind == "instruction":
            observed = self.protection.evaluate_instruction(
                case.address, case.right_half, supervisor=case.supervisor,
                start_k=case.start_k)
            expected = self._instruction_expectation(case)
            fields = INSTRUCTION_FIELDS
        elif case.kind == "privilege":
            observed = self.protection.evaluate_privilege(
                case.privileged, supervisor=case.supervisor,
                start_k=case.start_k, right=case.right)
            expected = self._privilege_expectation(case)
            fields = PRIVILEGE_FIELDS
        else:
            raise ValueError(f"unknown case kind: {case.kind!r}")

        self.cases += 1
        for name in fields:
            value = getattr(observed, name)
            if name == "access" and value is not None:
                value = value.name
            self._compare(case, name, expected.get(name), value)
        observed_fault = (None if observed.fault is None
                          else observed.fault.as_dict())
        expected_fault = expected.get("fault")
        for name in FAULT_FIELDS:
            self._compare(
                case, f"fault.{name}",
                None if expected_fault is None else expected_fault[name],
                None if observed_fault is None else observed_fault[name])

        if case.address is not None:
            page = case.address >> CS_OFFSET_BITS
            translation = self.memory.mapping.translate(case.address)
            protected = self.memory.mapping.is_protected(page)
            self._compare(case, "mapping.translate",
                          expected["mapping_translation"], translation)
            self._compare(case, "mapping.is_protected",
                          expected["rz_protected"], protected)
            if expected.get("uses_assignment"):
                self._compare(case, "mapping.physical_address", translation,
                              observed.physical_address)
        self._update_coverage(case, expected)

    # ------------------------------------------------------------ public API
    def reset(self):
        """Clear observation counters only; canonical cells are untouched."""
        self.cases = 0
        self.compared = 0
        self.mismatches = list(self._construction_mismatches)
        self._restore_checks = ([self._construction_restore]
                                if self._construction_restore is not None
                                else [])
        self._coverage = {name: 0 for name in COVERAGE_KEYS}
        self.protection.reset()
        return self

    def run(self, cases=None):
        self.reset()
        snapshot = self.bank.snapshot() if self._external_bank else None
        try:
            selected = self.build_cases() if cases is None else cases
            for case in selected:
                self._run_case(case)
        finally:
            if snapshot is not None:
                record = self._restore_bank(snapshot, "run")
                self._restore_checks.append(record)
                if not record["ok"]:
                    self.mismatches.append(self._restore_mismatch(record))
        return self.report()

    def report(self):
        return {
            "block": "protection equivalence (test harness, not hardware)",
            "source": list(SOURCE_FILES),
            "timing_status": TIMING_STATUS,
            "cases": self.cases,
            "compared": self.compared,
            "mismatches": list(self.mismatches),
            "mismatch_count": len(self.mismatches),
            "coverage": dict(self._coverage),
            "bank_source": ("caller_supplied" if self._external_bank
                            else "private_test_harness"),
            "bank_state": ("borrowed and restored; canonical cells are the "
                           "caller's state" if self._external_bank else
                           "test harness container only; not hardware state"),
            "restore_checks": [dict(record) for record in self._restore_checks],
            "restores_verified": sum(1 for record in self._restore_checks
                                     if record["ok"]),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "unsupported": [
                "panel register data values",
                "device I/O and peripheral protection",
                "guest handler execution",
            ],
            "scope": ("logical operand/instruction/privilege decisions and "
                      "fault descriptors only; mismatches are recorded, never "
                      "fixed in the blocks under test"),
        }


__all__ = [
    "ASSUMPTIONS", "BOUNDARY_ADDRESSES", "COVERAGE_KEYS", "IDENTITY_RP",
    "ProtectionEquivalence", "RegisterState", "EquivalenceCase",
    "SOURCE_FILES", "TIMING_STATUS", "UNMODELLED",
]
