"""Gate-level opcode → execution-control decode for the BESM-6 composite.

This is still a small explicit NAND matrix, not a Python executor.  The shared
opcode table is used only at build time to emit one-hot minterms; after
construction every control output is resolved by the NAND graph.

The matrix now recognises every one of the 80 project opcodes.  Recognition is
not the same claim as full execution:

* the Dhrystone-relevant logical, index, control and memory-transfer subset is
  fully wired into the composite datapath;
* privileged/interrupt and complex arithmetic/floating/extracode cases assert a
  gate-owned ``trap`` verdict on RETIRE instead of silently doing nothing;
* opcodes 80..127 remain outside the 7-bit project table.

No host callback, ISA executor or Python register write is part of this module.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from decoder import all_opcodes  # noqa: E402
from netlist import Circuit, and2, mux2, not1, or2  # noqa: E402
from vcore import AND, OR, XOR  # noqa: E402

OPCODE_BITS = 7
R_BITS = 6
A_BITS = 48
ALU_OP_BITS = 3
A_SOURCE_BITS = 3
M_SOURCE_BITS = 3
BRANCH_SOURCE_BITS = 2
STACK_BITS = 2
R_SOURCE_BITS = 2
R_LOG = 0x04
R_LOG_BITS = (2,)

# Logical ALU subset, preserved byte-for-byte from the original gate path.
OPCODE_ALU_MAP = {
    "aax": AND,
    "aex": XOR,
    "aox": OR,
}
Y_FROM_A_NAMES = ("aex", "uza", "u1a")
LOGICAL_NAMES = tuple(OPCODE_ALU_MAP)

# Fully wired Dhrystone-critical subset.
STORE_NAMES = ("atx", "stx", "xts")
LOAD_A_FROM_MEMORY_NAMES = ("xta", "stx", "its", "sti")
LOAD_A_FROM_M_NAMES = ("ita", "its", "sti")
A_FROM_Y_NAMES = ("yta",)
A_FROM_A_NAMES = ("uza", "u1a")  # Y=old A; A is held, never loaded from Y.
A_SOURCE = {name: 0 for name in LOGICAL_NAMES}
A_SOURCE.update({name: 1 for name in LOAD_A_FROM_MEMORY_NAMES})
A_SOURCE.update({name: 2 for name in LOAD_A_FROM_M_NAMES})
A_SOURCE.update({name: 3 for name in A_FROM_Y_NAMES})
A_SOURCE["rte"] = 4
A_SOURCE.update({name: 5 for name in A_FROM_A_NAMES})
A_SOURCE["asn"] = 6
WRITE_A_NAMES = (LOGICAL_NAMES + LOAD_A_FROM_MEMORY_NAMES
                 + LOAD_A_FROM_M_NAMES + A_FROM_Y_NAMES
                  + A_FROM_A_NAMES + ("rte", "asn"))
WRITE_Y_NAMES = LOGICAL_NAMES + A_FROM_A_NAMES + ("asn",)
WRITE_R_NAMES = (LOAD_A_FROM_MEMORY_NAMES + LOAD_A_FROM_M_NAMES
                 + ("xtr", "ntr", "rte", "asn"))
MEMORY_WRITE_NAMES = STORE_NAMES

M_WRITE_NAMES = (
    "vtm", "utm", "ati", "ita", "its", "sti", "mtj", "j+m",
    "vjm", "vlm", "vzm", "v1m", "*36", "atx",
)
M_SOURCE = {
    "vtm": 0,       # raw 15-bit address field
    "utm": 1,       # effective address
    "ati": 2,       # A[14:0]
    "ita": 3,       # selected M word
    "its": 3,
    "sti": 3,
    "mtj": 4,       # M[reg]
    "j+m": 5,       # M[target] + M[reg]
    "vjm": 6,       # current PC
    "vlm": 7,       # M[reg] + 1
    "vzm": 3,
    "v1m": 3,
    "*36": 3,
    "atx": 3,       # addr=0,reg=15 stack increment after store
}
M_TARGET_FROM_EFF_NAMES = ("ati", "its", "sti", "j+m")
PC_WRITE_NAMES = ("vjm",)
BRANCH_NAMES = ("utc", "wtc", "uj", "uza", "u1a", "vjm", "vzm",
                "v1m", "*36", "vlm")
BRANCH_SOURCE = {
    "utc": 0, "uj": 0, "uza": 0, "u1a": 0,       # effective address
    "wtc": 2,                                    # memory word low 15 bits
    "vjm": 1, "vzm": 1, "v1m": 1, "*36": 1, "vlm": 1,  # raw address
}
STACK_POP_NAMES = ("stx", "its", "sti")
STACK_PUSH_NAMES = ("xts",)
M15_FROM_STACK_NAMES = STACK_POP_NAMES + STACK_PUSH_NAMES
R_SOURCE = {"xtr": 2, "ntr": 3}
R_SOURCE.update({name: 1 for name in LOAD_A_FROM_MEMORY_NAMES})
R_SOURCE.update({name: 1 for name in LOAD_A_FROM_M_NAMES})
R_SOURCE["asn"] = 1
STACK_SOURCE = {name: 1 for name in STACK_POP_NAMES}
STACK_SOURCE.update({name: 2 for name in STACK_PUSH_NAMES})
HALT_NAMES = ("stop", "mod", "ext", "ij")
EXTRACODE_NAMES = tuple(name for name in all_opcodes() if name.startswith("*"))
GATE_IMPLEMENTED_NAMES = tuple(dict.fromkeys(
    LOGICAL_NAMES + STORE_NAMES + LOAD_A_FROM_MEMORY_NAMES
    + LOAD_A_FROM_M_NAMES + A_FROM_Y_NAMES
    + ("xtr", "ntr", "rte", "asn", "utc", "wtc", "uj", "uza", "u1a",
       "vjm", "vzm", "v1m", "*36", "vlm", "stop", "mod", "ext", "ij")
    + M_WRITE_NAMES
))
# Stable, explicit order: the exporter must not depend on string hash order.
GATE_IMPLEMENTED_NAMES = tuple(name for name in all_opcodes()
                               if name in set(GATE_IMPLEMENTED_NAMES))

ASSUMPTIONS = (
    "The shared SHORT/LONG opcode index is used only at build time to emit "
    "NAND minterms; no decoder call happens during evaluation.",
    "All 80 project opcodes are recognised.  The gate-implemented subset drives "
    "the composite datapath; every other recognised opcode asserts `trap` "
    "on RETIRE instead of being treated as a supported NOP.",
    "Complex arithmetic/floating, privileged and extracode guest handlers are "
    "explicit gate traps.  A trap is a diagnostic verdict, not guest execution.",
    "The R_LOG mode update is set_mode(R, R_LOG): bits 2/4/5 are rewritten, "
    "other R bits are held.",
    "For aex/uza/u1a, Y captures the A value that was present before the write "
    "edge; this is an explicit project pipeline assumption.",
    "M0 is wired zero outside this matrix; an M write targeting register 0 is "
    "suppressed by the composite m-write glue.",
)
UNMODELLED = (
    "Floating and complex arithmetic result semantics",
    "Guest extracode handlers, media and interrupt vector return",
    "Historical control-store fields, pinout, timing and electrical BOM",
)


def _and_tree(circuit: Circuit, wires):
    current = list(wires)
    if not current:
        return circuit.one
    while len(current) > 1:
        current = [and2(circuit, current[index], current[index + 1])
                   for index in range(0, len(current) - 1, 2)] + (
                        [current[-1]] if len(current) % 2 else [])
    return current[0]


def _or_tree(circuit: Circuit, wires):
    current = list(wires)
    if not current:
        return circuit.zero
    while len(current) > 1:
        current = [or2(circuit, current[index], current[index + 1])
                   for index in range(0, len(current) - 1, 2)] + (
                        [current[-1]] if len(current) % 2 else [])
    return current[0]


def _encode(circuit: Circuit, hits: dict, mapping: dict, width: int):
    """Binary-encode a mnemonic→value map as one NAND OR-plane."""
    result = []
    for bit in range(width):
        sources = [hits[name] for name, value in mapping.items()
                   if (value >> bit) & 1]
        result.append(_or_tree(circuit, sources))
    return tuple(result)


def build_opcode_control_circuit() -> Circuit:
    """Return the stateless opcode/control NAND network."""
    circuit = Circuit("opcode-control")
    op = circuit.input_bus("op", OPCODE_BITS)
    r = circuit.input_bus("r", R_BITS)
    a = circuit.input_bus("a", A_BITS)
    op_bar = tuple(not1(circuit, wire) for wire in op)

    names = tuple(all_opcodes())
    if len(names) != 80 or len(set(names)) != 80:
        raise AssertionError("Expected 80 unique project opcode mnemonics")
    hits = {}
    for value, name in enumerate(names):
        literals = tuple(op[bit] if (value >> bit) & 1 else op_bar[bit]
                         for bit in range(OPCODE_BITS))
        hits[name] = _and_tree(circuit, literals)

    implemented = set(GATE_IMPLEMENTED_NAMES)
    if not implemented.issubset(names):
        raise AssertionError("Gate implementation names must come from the registry")
    valid = _or_tree(circuit, [hits[name] for name in names])
    circuit.output("valid", valid)
    circuit.output("unsupported", not1(circuit, valid))
    circuit.output("trap", _or_tree(circuit, [hits[name] for name in names
                                              if name not in implemented]))

    for bit in range(ALU_OP_BITS):
        sources = [hits[name] for name, code in OPCODE_ALU_MAP.items()
                   if (code >> bit) & 1]
        circuit.output(f"aluop{bit}", _or_tree(circuit, sources))

    def flag(name: str, selected) -> None:
        circuit.output(name, _or_tree(circuit, [hits[item] for item in selected]))

    flag("write_memory", MEMORY_WRITE_NAMES)
    flag("write_a", WRITE_A_NAMES)
    flag("write_y", WRITE_Y_NAMES)
    flag("write_r", WRITE_R_NAMES)
    flag("m_write", M_WRITE_NAMES)
    flag("branch", BRANCH_NAMES)
    flag("halt", HALT_NAMES)
    flag("m15_stack", M15_FROM_STACK_NAMES)

    logical = _or_tree(circuit, [hits[name] for name in LOGICAL_NAMES])

    # set_mode(r, R_LOG): clear bits 2/4/5, set bit 2, hold the remaining bits.
    r_mode = []
    for bit in range(R_BITS):
        if bit == 2:
            r_mode.append(mux2(circuit, logical, r[bit], circuit.one))
        elif bit in (4, 5):
            r_mode.append(mux2(circuit, logical, r[bit], circuit.zero))
        else:
            r_mode.append(r[bit])
    circuit.output_bus("rmode", tuple(r_mode))

    y_from_a = _or_tree(circuit, [hits[name] for name in Y_FROM_A_NAMES])
    circuit.output_bus("wy", tuple(
        mux2(circuit, y_from_a, circuit.zero, a[bit]) for bit in range(A_BITS)))
    circuit.output("y_from_a", y_from_a)

    for bit, wire in enumerate(_encode(circuit, hits, A_SOURCE, A_SOURCE_BITS)):
        circuit.output(f"a_source{bit}", wire)

    y_source = {name: 1 for name in Y_FROM_A_NAMES}
    circuit.output("y_source", _or_tree(circuit, [hits[name] for name in y_source]))

    for bit, wire in enumerate(_encode(circuit, hits, M_SOURCE, M_SOURCE_BITS)):
        circuit.output(f"m_source{bit}", wire)
    flag("m_target_from_eff", M_TARGET_FROM_EFF_NAMES)
    flag("pc_write", PC_WRITE_NAMES)

    for bit, wire in enumerate(_encode(circuit, hits, BRANCH_SOURCE,
                                       BRANCH_SOURCE_BITS)):
        circuit.output(f"branch_source{bit}", wire)

    for bit, wire in enumerate(_encode(circuit, hits, STACK_SOURCE, STACK_BITS)):
        circuit.output(f"stack_op{bit}", wire)

    for bit, wire in enumerate(_encode(circuit, hits, R_SOURCE, R_SOURCE_BITS)):
        circuit.output(f"r_source{bit}", wire)
    return circuit
