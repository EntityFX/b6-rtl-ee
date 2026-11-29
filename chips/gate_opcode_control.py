"""Gate-level opcode → ALU-operation decode for the composite machine.

This is a small explicit NAND network, not a Python execution path.  The build
uses the shared opcode table only as a compile-time oracle to emit minterms;
after construction the circuit is evaluated solely through the v2 gate runner.

Only the three logical accumulator instructions whose architecture-level
behaviour is already modelled end-to-end are mapped to the ALU:

* ``aax`` → AND, A = A & M[ea], Y = 0, mode = R_LOG;
* ``aex`` → XOR, A = A ^ M[ea], Y = old A, mode = R_LOG;
* ``aox`` → OR,  A = A | M[ea], Y = 0, mode = R_LOG.

``atx``/``stx`` assert only the memory-write permit; they do not select an ALU
operation or an architectural register write.  Every other opcode is explicitly
invalid here.  That is a deliberate refusal, not a silent zero result: the
composite must not claim to execute the remaining opcodes.  Arithmetic/floating,
index, control, extraction and extracode paths stay blockers.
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
R_LOG = 0x04
R_LOG_BITS = (2,)

OPCODE_ALU_MAP = {
    "aax": AND,
    "aex": XOR,
    "aox": OR,
}
# Ordered tuples, not sets: the exported binary must be reproducible across
# processes with different string-hash seeds.
Y_FROM_A_NAMES = ("aex",)
LOGICAL_NAMES = tuple(OPCODE_ALU_MAP)
# Only the explicit diagnostic store subset is allowed to assert a memory
# write.  Every other opcode keeps the write strobe gated off.
MEMORY_WRITE_NAMES = ("atx", "stx")
SUPPORTED_NAMES = LOGICAL_NAMES + MEMORY_WRITE_NAMES

ASSUMPTIONS = (
    "The shared SHORT/LONG opcode index is used only at build time to emit "
    "NAND minterms; no decoder call happens during evaluation.",
    "Only aax/aex/aox select an ALU operation.  atx/stx only permit a memory "
    "write; every other opcode asserts invalid and gates writes off.",
    "The R_LOG mode update is set_mode(R, R_LOG): bits 2/4/5 are rewritten, "
    "other R bits are held.",
    "For aex, Y captures the A value that was present before the write edge; "
    "this is an explicit project pipeline assumption.",
)
UNMODELLED = (
    "Arithmetic/floating result semantics and rounding",
    "Index, control, memory-transfer and extracode execution",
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


def build_opcode_control_circuit() -> Circuit:
    """Return the stateless opcode/ALU/register-control NAND network."""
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

    mapped = {}
    for name, code in OPCODE_ALU_MAP.items():
        if name not in hits:
            raise KeyError(f"Unknown opcode mnemonic: {name}")
        mapped.setdefault(code, []).append(hits[name])

    valid = _or_tree(circuit, [hits[name] for name in SUPPORTED_NAMES])
    circuit.output("valid", valid)
    circuit.output("unsupported", not1(circuit, valid))

    for bit in range(ALU_OP_BITS):
        sources = [hits[name] for name, code in OPCODE_ALU_MAP.items()
                   if (code >> bit) & 1]
        # Distinct from the `op{bit}` input port: the exporter resolves a
        # same-named input first, which would wire the stale opcode back in.
        circuit.output(f"aluop{bit}", _or_tree(circuit, sources))

    logical = _or_tree(circuit, [hits[name] for name in LOGICAL_NAMES])
    write_memory = _or_tree(circuit, [hits[name] for name in MEMORY_WRITE_NAMES])
    circuit.output("write_memory", write_memory)
    y_from_a = _or_tree(circuit, [hits[name] for name in Y_FROM_A_NAMES])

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

    wy = [mux2(circuit, y_from_a, circuit.zero, a[bit]) for bit in range(A_BITS)]
    circuit.output_bus("wy", tuple(wy))
    for name, wire in (("write_a", logical), ("write_y", logical),
                       ("write_r", logical), ("y_from_a", y_from_a)):
        circuit.output(name, wire)
    return circuit
