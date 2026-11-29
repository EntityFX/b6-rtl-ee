"""Explicit NAND verdict block for the extracode / supervisor-request boundary.

Until this block the composite classified ``*NN`` through one shared
trap/halt table: a guest-handler request, a privileged supervisor command and
an architectural stop could all end as the same ``trap`` or ``halt`` verdict.
Those are three physically different machine events:

* the CPU issued a request that a guest handler or the job supervisor must
  service and that the CPU must not compute itself (``*20``, ``*21``,
  ``*50``..``*77``);
* the CPU issued a privileged supervisor command that the gate CPU has no
  state to complete (``mod``, ``ext``, ``*33``, ``*46``, ``*47``, ``ij``);
* the instruction is genuinely illegal, or it stops the machine (``stop``).

This block is a pure combinational classifier.  It reads the 7-bit project
opcode index, the 15-bit effective address and the current privilege mode.
It contains no ISA executor, no host callback and no register write.  The only
write it *describes* is the M14 effective-address fixation of a guest
extracode; the actual clocking belongs to the register file.

Primary verdicts are one-hot over the whole 128-code space::

    ordinary            47   CPU-owned instruction (includes the *36 branch)
    extracode_request   26   guest-handler request, M14 <- eff
    supervisor_request   6   privileged supervisor handoff
    halt                 1   stop
    unsupported         48   opcode index 80..127, outside the project table

``extracode_branch``, ``extracode_table``, ``external_request``, ``trap``,
``m14_write``, ``m14`` and ``extracode_code`` are qualifier/data outputs, not
part of the one-hot set.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from decoder import all_opcodes  # noqa: E402
from netlist import Circuit, Logic, and2, bus_inputs, bus_value, not1, or2  # noqa: E402

OPCODE_BITS = 7
EFF_BITS = 15
CODE_BITS = 7
OPCODE_COUNT = 80
PART = "KR1554LA3"
SECTIONS_PER_PACKAGE = 4

# Guest-handler extracodes: the exact C# `ExtracodeInstructionExecutor.CanExecute`
# set (0x28..0x3F plus the long 0x80/0x88), i.e. 24 short + 2 long names.
LONG_EXTRACODE_NAMES = ("*20", "*21")
SHORT_EXTRACODE_NAMES = tuple(f"*{value:02o}" for value in range(0o50, 0o100))
EXTRACODE_REQUEST_NAMES = LONG_EXTRACODE_NAMES + SHORT_EXTRACODE_NAMES

# *36 is a registered *NN name but the C# processor executes Opcode.Op36
# (0xF0) as a "branch if M[reg] == 0", so the CPU branch unit owns it.
EXTRACODE_BRANCH_NAMES = ("*36",)

# Privileged supervisor commands.  C# `InstructionExecutor.Supervisor` refuses
# all six outside privileged mode; in privileged mode the supervisor block,
# not the mathematical CPU, performs the operation.
SUPERVISOR_STAR_NAMES = ("*33", "*46", "*47")
SUPERVISOR_NAMES = ("mod", "ext") + SUPERVISOR_STAR_NAMES + ("ij",)

# Architectural stop, not an illegal instruction.
HALT_NAMES = ("stop",)

# Every *NN mnemonic in the shared registry, including the privileged three.
EXTRACODE_TABLE_NAMES = tuple(sorted(
    EXTRACODE_REQUEST_NAMES + EXTRACODE_BRANCH_NAMES + SUPERVISOR_STAR_NAMES,
    key=lambda name: all_opcodes().index(name),
))

ASSUMPTIONS = (
    "The 7-bit opcode index is the same captured `fd_op` value the composite "
    "already carries: 0..63 are short-format codes, 64..79 are the long-format "
    "entries of the shared table.  No decoder call happens during evaluation.",
    "*20/*21/*50..*77 are the 26 extracodes of the C# oracle "
    "(ExtracodeInstructionExecutor.CanExecute: 0x28..0x3F, 0x80, 0x88).  The "
    "CPU only raises the request, fixes M14 = eff and never executes the "
    "handler; *74 is the ABI finish-job request, not a CPU trap.",
    "*77 is a request even though the C# host handler returns false: the "
    "refusal belongs to the service layer and is never reported as CPU success.",
    "*36 is a registry *NN mnemonic, but C# Opcode.Op36 executes as a "
    "conditional branch, so it is CPU-owned (`extracode_branch`) and does not "
    "write M14 or raise a request.",
    "*33/*46/*47 are not extracodes in the C# oracle: *33 is a full-width "
    "device read, *46/*47 are privileged special/index operations.  They are "
    "reported as `supervisor_request`, never as a guest extracode and never as "
    "a generic CPU trap.",
    "mod/ext/ij are the same privileged-supervisor class as *33/*46/*47.  In "
    "mathematical mode the C# processor throws for all six, so `trap` is "
    "asserted exactly when `supervisor_request` is present and the privilege "
    "input is low; in privileged mode they are a supervisor handoff.",
    "The `privileged` input is the supervisor-mode bit owned by the supervisor "
    "block, not by this classifier.  Until that latch exists in gates the "
    "composite must drive it from the supervisor mode cell.",
    "The harness `harness.besm6_core.execute_half` sends every *NN, including "
    "*33/*46/*47/*36, through its `startswith('*')` extracode branch and writes "
    "m[14]; that is a functional-oracle shortcut, not the C# decode.  The "
    "deliberate divergences are listed in docs/gate-extracode-control.md.",
    "extracode_code is the 7-bit project opcode index.  For the 24 short "
    "extracodes it equals the octal/C# code (40..63); for *20/*21/*36 it is "
    "64/65/78 and csharp_opcode() performs the exact 0x80|field translation.",
    "All gates are zero-delay NAND2 sections; only functional four-NAND KR1554LA3 "
    "package allocation is reported.  No timing, pinout or fan-out claim.",
)

UNMODELLED = (
    "guest OS extracode handlers, vector entry, job finish and service refusal",
    "supervisor register file, device controller and interrupt-return state",
    "M14 register file clocking and the retire strobe that qualifies the write",
    "instruction fetch, K/H sequencing, right-half advance and interrupt entry",
    "host math/print/terminal services and media transfers",
    "gate delays, fan-out limits, pinout, power and board-qualified BOM",
)


def _and_tree(circuit: Circuit, wires):
    level = list(wires)
    if not level:
        return circuit.one
    while len(level) > 1:
        level = [and2(circuit, level[index], level[index + 1])
                 if index + 1 < len(level) else level[index]
                 for index in range(0, len(level), 2)]
    return level[0]


def _or_tree(circuit: Circuit, wires):
    level = list(wires)
    if not level:
        return circuit.zero
    while len(level) > 1:
        level = [or2(circuit, level[index], level[index + 1])
                 if index + 1 < len(level) else level[index]
                 for index in range(0, len(level), 2)]
    return level[0]


def opcode_index(name: str) -> int:
    """7-bit project index of a mnemonic from the shared registry."""
    return all_opcodes().index(name)


def csharp_opcode(name: str) -> int:
    """Exact ``Besm6.Architecture.Isa.Opcode`` value for a registry mnemonic.

    Short names use the 6-bit code directly; long names use ``0x80 | field``
    with ``field = long_index * 8``, reproducing the C# enum (0x90, 0x98, ...).
    """
    value = opcode_index(name)
    if value < 64:
        return value
    return 0x80 | ((value - 64) << 3)


def _policy(names) -> dict:
    """Validate the policy against the registry and return the name sets."""
    known = set(names)
    if len(names) != OPCODE_COUNT or len(known) != OPCODE_COUNT:
        raise AssertionError("Expected 80 unique project opcode mnemonics")
    request = set(EXTRACODE_REQUEST_NAMES)
    branch = set(EXTRACODE_BRANCH_NAMES)
    supervisor = set(SUPERVISOR_NAMES)
    halt = set(HALT_NAMES)
    if len(request) != 26:
        raise AssertionError("Expected 26 guest extracodes")
    if len(branch) != 1 or len(supervisor) != 6 or len(halt) != 1:
        raise AssertionError("Extracode policy counts changed")
    special = request | branch | supervisor | halt
    if not special <= known:
        raise AssertionError(f"Unknown policy names: {sorted(special - known)}")
    if (request & supervisor) or (request & halt) or (supervisor & halt):
        raise AssertionError("Policy classes must not overlap")
    if branch & (request | supervisor | halt):
        raise AssertionError("*36 must stay in a single class")
    stars = {name for name in names if name.startswith("*")}
    expected_stars = request | branch | set(SUPERVISOR_STAR_NAMES)
    if stars != expected_stars:
        difference = sorted(stars ^ expected_stars)
        raise AssertionError(f"Every *NN must be request/branch/privileged: {difference}")
    return {
        "names": tuple(names),
        "request": request,
        "branch": branch,
        "supervisor": supervisor,
        "halt": halt,
        "special": special,
        "stars": stars,
    }


def add_extracode_control(circuit: Circuit, op, eff, privileged):
    """Add the stateless extracode/supervisor verdict gates to ``circuit``.

    ``op``, ``eff`` and ``privileged`` are existing wires.  This entry point is
    used by the composite so it can compute the effective address in the ALU
    early phase without creating a second circuit/phase.
    """
    op_bar = tuple(not1(circuit, wire) for wire in op)

    policy = _policy(all_opcodes())
    names = policy["names"]
    index = {name: code for code, name in enumerate(names)}
    decoded = sorted(
        policy["special"] | policy["stars"] | set(EXTRACODE_TABLE_NAMES),
        key=lambda name: index[name],
    )
    hits = {}
    for name in decoded:
        value = index[name]
        hits[name] = _and_tree(circuit, tuple(
            op[bit] if (value >> bit) & 1 else op_bar[bit]
            for bit in range(OPCODE_BITS)))

    extracode_request = _or_tree(
        circuit, [hits[name] for name in EXTRACODE_REQUEST_NAMES])
    supervisor_request = _or_tree(
        circuit, [hits[name] for name in SUPERVISOR_NAMES])
    halt = _or_tree(circuit, [hits[name] for name in HALT_NAMES])
    extracode_branch = hits["*36"]
    extracode_table = _or_tree(
        circuit, [hits[name] for name in EXTRACODE_TABLE_NAMES])
    external_request = or2(circuit, extracode_request, supervisor_request)

    # A code >= 80 is outside the 80-entry project table.  This is the same
    # predicate as gate_microsequence's `unsupported` (bit 6 and bit 5 or 4).
    unsupported = and2(circuit, op[6], or2(circuit, op[5], op[4]))
    valid = not1(circuit, unsupported)
    ordinary = and2(circuit, valid, not1(circuit, _or_tree(
        circuit, [extracode_request, supervisor_request, halt])))

    # Privileged commands are legal only in supervisor mode; the C# processor
    # throws for all six in mathematical mode.
    trap = and2(circuit, supervisor_request, not1(circuit, privileged))

    # 7-bit code = project opcode index, gated to *NN mnemonics only.
    code = []
    for bit in range(CODE_BITS):
        sources = [hits[name] for name in EXTRACODE_TABLE_NAMES
                   if (index[name] >> bit) & 1]
        code.append(and2(circuit, _or_tree(circuit, sources), extracode_table))

    # M14 receives the ABI effective address on a guest extracode only.
    m14 = tuple(and2(circuit, eff[bit], extracode_request)
                for bit in range(EFF_BITS))

    circuit.output("valid", valid)
    circuit.output("unsupported", unsupported)
    circuit.output("ordinary", ordinary)
    circuit.output("extracode_request", extracode_request)
    circuit.output("supervisor_request", supervisor_request)
    circuit.output("external_request", external_request)
    circuit.output("halt", halt)
    circuit.output("trap", trap)
    circuit.output("extracode_branch", extracode_branch)
    circuit.output("extracode_table", extracode_table)
    circuit.output("m14_write", extracode_request)
    circuit.output_bus("m14", m14)
    circuit.output_bus("extracode_code", code)
    return {
        "valid": valid,
        "unsupported": unsupported,
        "ordinary": ordinary,
        "extracode_request": extracode_request,
        "supervisor_request": supervisor_request,
        "external_request": external_request,
        "halt": halt,
        "trap": trap,
        "extracode_branch": extracode_branch,
        "extracode_table": extracode_table,
        "m14_write": extracode_request,
        "m14": m14,
        "extracode_code": code,
    }


def build_extracode_control_circuit() -> Circuit:
    """Return the standalone extracode/supervisor verdict NAND network."""
    circuit = Circuit("extracode-control")
    op = circuit.input_bus("op", OPCODE_BITS)
    eff = circuit.input_bus("eff", EFF_BITS)
    privileged = circuit.input("privileged")
    add_extracode_control(circuit, op, eff, privileged)
    return circuit


def inputs_for(opcode: int, eff: int = 0, privileged: int = 0) -> dict:
    """Complete raw input map for one evaluation."""
    if type(opcode) is not int or not 0 <= opcode < (1 << OPCODE_BITS):
        raise ValueError("Opcode index must fit seven bits")
    if type(eff) is not int or not 0 <= eff < (1 << EFF_BITS):
        raise ValueError("Effective address must fit fifteen bits")
    inputs = {}
    inputs.update(bus_inputs("op", OPCODE_BITS, opcode))
    inputs.update(bus_inputs("eff", EFF_BITS, eff))
    inputs["privileged"] = Logic.ONE if privileged else Logic.ZERO
    return inputs


def _bit(outputs, name) -> int:
    value = outputs[name]
    if value not in (Logic.ZERO, Logic.ONE):
        raise ValueError(f"Output {name} is not deterministic: {value!r}")
    return 1 if value is Logic.ONE else 0


def classify(circuit: Circuit, opcode: int, eff: int = 0,
             privileged: int = 0) -> dict:
    """Evaluate one vector and return a JSON-friendly record (no execution)."""
    outputs = circuit.evaluate(inputs_for(opcode, eff, privileged))
    names = all_opcodes()
    name = names[opcode] if opcode < len(names) else None
    verdicts = ("ordinary", "extracode_request", "supervisor_request",
                "halt", "unsupported")
    asserted = [verdict for verdict in verdicts if _bit(outputs, verdict)]
    if len(asserted) != 1:
        raise ValueError(f"Not one-hot for opcode {opcode}: {asserted}")
    return {
        "opcode": opcode,
        "name": name,
        "privileged": privileged,
        "eff": eff,
        "verdict": asserted[0],
        "extracode_request": _bit(outputs, "extracode_request"),
        "supervisor_request": _bit(outputs, "supervisor_request"),
        "external_request": _bit(outputs, "external_request"),
        "halt": _bit(outputs, "halt"),
        "trap": _bit(outputs, "trap"),
        "extracode_branch": _bit(outputs, "extracode_branch"),
        "extracode_table": _bit(outputs, "extracode_table"),
        "m14_write": _bit(outputs, "m14_write"),
        "m14": bus_value(outputs, "m14", EFF_BITS),
        "extracode_code": bus_value(outputs, "extracode_code", CODE_BITS),
    }


def resources(circuit=None) -> dict:
    """Exact KR1554LA3 package allocation from a real ``Circuit``."""
    circuit = build_extracode_control_circuit() if circuit is None else circuit
    raw = circuit.resources()
    return {
        "nand_gates": raw["nand_gates"],
        "packages": raw["quad_nand_packages"],
        "quad_nand_packages": raw["quad_nand_packages"],
        "part": PART,
        "sections_per_package": SECTIONS_PER_PACKAGE,
        "depth": raw["max_logic_depth"],
        "max_logic_depth": raw["max_logic_depth"],
        "unused_nand_sections": raw["unused_nand_sections"],
        "max_internal_input_loads": raw["max_internal_input_loads"],
        "scope": raw["scope"],
    }


def contract() -> dict:
    """Static description of the policy; no circuit evaluation."""
    return {
        "schema": "besm6-gate-extracode-control-v1",
        "block": "extracode.control",
        "opcode_count": OPCODE_COUNT,
        "opcode_space": 1 << OPCODE_BITS,
        "verdicts": {
            "ordinary": 47,
            "extracode_request": 26,
            "supervisor_request": 6,
            "halt": 1,
            "unsupported": 48,
        },
        "extracode_request": [
            {"name": name, "opcode": opcode_index(name),
             "csharp_opcode": csharp_opcode(name)}
            for name in EXTRACODE_REQUEST_NAMES],
        "extracode_branch": [
            {"name": name, "opcode": opcode_index(name),
             "csharp_opcode": csharp_opcode(name)}
            for name in EXTRACODE_BRANCH_NAMES],
        "extracode_table": [name for name in EXTRACODE_TABLE_NAMES],
        "supervisor": [
            {"name": name, "opcode": opcode_index(name),
             "csharp_opcode": csharp_opcode(name)}
            for name in SUPERVISOR_NAMES],
        "halt": list(HALT_NAMES),
        "trap_rule": "supervisor_request and not privileged",
        "m14_rule": "write eff on extracode_request only",
        "code_rule": ("7-bit project opcode index, gated to *NN; short codes "
                      "equal the octal/C# value"),
        "assumptions": list(ASSUMPTIONS),
        "unmodelled": list(UNMODELLED),
        "timing_status": "unknown",
        "verified": False,
    }


def report() -> dict:
    circuit = build_extracode_control_circuit()
    return {
        **contract(),
        "inputs": sorted(circuit.inputs),
        "outputs": sorted(circuit.outputs),
        "resources": resources(circuit),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true",
                        help="print the full contract and resource report")
    args = parser.parse_args()
    print(json.dumps(report() if args.json else resources(), indent=2))


if __name__ == "__main__":
    main()
