"""Standalone gate-level 52-bit ALU slice (logical, not electrically qualified).

This slice is deliberately separate from the small v2 runner slices in
``cpu_internal_netlist`` and is not integrated into a CPU.  All 165 state bits
are owned by DFF records of one ``SliceSpec``:

    52 A latches + 52 B latches + 52 result latches + 3 op latches
    + 6 raw flags (carry, zero, negative, busy, ready, unsupported).

The combinational graph is explicit and acyclic NAND logic:

* ``operand`` (block 0) mirrors B for SUB, A for REVSUB with ``not1`` gates and
  selects the adder operands with NAND muxes; SUB/REVSUB force ``carry_in=1``,
  ADD uses the external ``io.carry_in``.
* ``alu`` (block 1) is the existing ``build_alu_circuit(52)`` netlist, extended
  in place with the PASS_A/PASS_B/AND/OR/XOR result mux and explicit NAND flag
  detectors.  No second arithmetic executor is introduced.
* ``control`` (block 2) decodes the 3-bit op with NAND one-hot logic and gates
  every DFF load; an undefined code raises the ``unsupported`` flag and
  suppresses capture instead of silently storing zero.
* ``io`` (block 3) is a pure pass-through whose input ports are the external
  ``io.*`` wires.

Link phases follow ``cpu_internal_netlist._evaluate_linked``.  ``operand`` is
block 0, so its A/B/op/carry inputs arrive through ``pre`` links (captured
state and external ``io.*`` levels are both readable at that point).  ``mid``
links carry the block-0 operand/carry outputs into the ``alu`` inputs; no
later block depends on a gate output from another later block.  ``post``
links drive every DFF D wire exactly once.  Link targets are circuit inputs
or D wires only, so the v2 exporter sees one driver per wire.

These flags are RAW block flags.  BESM mantissa/exponent handling,
normalization and rounding belong to a separate floating block and are absent.
No gate delays, fan-out limits, package pinout, power, BOM, guest execution or
OS boot is implied.
"""
from __future__ import annotations

from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from alu_block import build_alu_circuit  # noqa: E402
from cpu_internal_netlist import (  # noqa: E402
    MEMORY_SELECT_BITS, MEMORY_WORD_BITS, MEMORY_WORDS,
    SliceSpec, _evaluate_linked,
)
from netlist import Circuit, Logic, and2, mux2, not1, or2, xor2  # noqa: E402
from vcore import (  # noqa: E402
    ADD, AND, OR, PASS_A, PASS_B, REVSUB, SUB, XOR,
)

SLICE_KIND = "alu52"
SLICE_WIDTH = 52
OP_BITS = 3
FLAG_NAMES = ("carry", "zero", "negative", "busy", "ready", "unsupported")
FLAG_COUNT = len(FLAG_NAMES)  # 6
DFF_COUNT = SLICE_WIDTH * 3 + OP_BITS + FLAG_COUNT  # 165
MASK52 = (1 << SLICE_WIDTH) - 1
MIX = 0x2545F4914F6CDD1D
ALU_CORE_GATE_COUNT = len(build_alu_circuit(SLICE_WIDTH).gates)
INITIAL_LEVELS = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}

EDGE_OPERANDS = (
    (0, 0),
    (MASK52, 0),
    (0, MASK52),
    (MASK52, MASK52),
    (1 << 51, 0),
    (0, 1 << 51),
    (1, 0),
    (0, 1),
    (1 << 51, 1),
    ((1 << 51) - 1, 1),
    (MASK52, 1),
    (1, MASK52),
)

ASSUMPTIONS = (
    "Zero-delay topological NAND evaluation; no setup, hold or propagation times.",
    "Single-cycle combinational ALU: start drives a one-step busy/ready status pulse.",
    "ADD uses external carry_in; SUB/REVSUB force carry_in=1 through not1/mux gates.",
    "Logical ops ignore carry_in and force the raw carry flag to zero.",
    "Every 3-bit code 0..7 is defined; other logic levels propagate X and set unsupported.",
    "The composite operand variant selects B from eight 50-bit memory-word "
    "DFFs through a NAND 8:1 mux driven by the latched physical-address bits; "
    "this is a project wiring assumption, not a reconstructed hardware path.",
)
UNMODELLED = (
    "Mantissa/exponent arithmetic, normalization and rounding (floating block).",
    "Pinout, electrical timing, fan-out, package BOM and physical placement.",
    "Guest instruction execution, OS boot, memory, I/O devices and interrupts.",
)


def _decode_op(circuit, op):
    """Eight one-hot NAND decode terms for a 3-bit op bus."""
    if len(op) != OP_BITS:
        raise ValueError("op bus must be 3 bits wide")
    bars = tuple(not1(circuit, wire) for wire in op)
    selected = []
    for code in range(1 << OP_BITS):
        terms = tuple(bars[index] if not (code >> index) & 1 else op[index]
                      for index in range(OP_BITS))
        selected.append(and2(circuit, and2(circuit, terms[0], terms[1]),
                             terms[2]))
    return tuple(selected)


def _or_tree(circuit, wires):
    """NAND/NOT OR reduction over an arbitrary non-empty wire tuple."""
    level = list(wires)
    if not level:
        return circuit.zero
    while len(level) > 1:
        following = [or2(circuit, level[index], level[index + 1])
                     for index in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            following.append(level[-1])
        level = following
    return level[0]


def _onehot_mux(circuit, selects, values):
    """NAND mux tree over one-hot selects; no select gives a zero output."""
    if len(selects) != len(values) or not values:
        raise ValueError("selects and values must have the same non-empty length")
    level = list(values)
    sels = list(selects)
    while len(level) > 1:
        following = []
        next_sels = []
        for index in range(0, len(level) - 1, 2):
            following.append(or2(
                circuit,
                and2(circuit, sels[index], level[index]),
                and2(circuit, sels[index + 1], level[index + 1]),
            ))
            next_sels.append(or2(circuit, sels[index], sels[index + 1]))
        if len(level) % 2:
            following.append(and2(circuit, sels[-1], level[-1]))
            next_sels.append(sels[-1])
        level, sels = following, next_sels
    return level[0]


def _build_operand_logic(circuit, a, b, op, carry_in):
    """Complement/mux network feeding the existing 52-bit NAND adder."""
    selected = _decode_op(circuit, op)
    is_sub, is_rev = selected[SUB], selected[REVSUB]
    is_arith = _or_tree(circuit, (selected[ADD], is_sub, is_rev))
    not_a = tuple(not1(circuit, wire) for wire in a)
    not_b = tuple(not1(circuit, wire) for wire in b)

    alu_a = []
    alu_b = []
    for index in range(SLICE_WIDTH):
        # REVSUB swaps the operands; SUB complements B before the adder.
        alu_a.append(mux2(circuit, is_rev, a[index], b[index]))
        sub_b = mux2(circuit, is_sub, b[index], not_b[index])
        alu_b.append(mux2(circuit, is_rev, sub_b, not_a[index]))

    sub_or_rev = or2(circuit, is_sub, is_rev)
    arithmetic_carry = mux2(circuit, sub_or_rev, carry_in, circuit.one)
    return alu_a, alu_b, and2(circuit, is_arith, arithmetic_carry)


def _build_operand():
    """Standalone operand block with an externally supplied 52-bit B."""
    circuit = Circuit("alu52-operand")
    a = circuit.input_bus("a", SLICE_WIDTH)
    b = circuit.input_bus("b", SLICE_WIDTH)
    op = circuit.input_bus("op", OP_BITS)
    carry_in = circuit.input("carry_in")
    alu_a, alu_b, cin = _build_operand_logic(circuit, a, b, op, carry_in)
    circuit.output_bus("alu_a", alu_a)
    circuit.output_bus("alu_b", alu_b)
    circuit.output("cin", cin)
    return circuit


def build_composite_operand_circuit():
    """Front operand block whose B is selected from the memory-word DFFs.

    The v2 runner has only pre/mid/post links: a separate front mux could not
    feed another front block in the same phase, and a back mux would be too
    late for the ALU's own mid links.  The 8:1 mux is therefore fused into the
    operand block itself.  All selection inputs are DFF Q wires driven through
    pre links; the raw selected word is also exposed as ``b`` so the composite
    can drive the pass-through ALU B latch after the front phase.  This is a
    structural wiring choice, not a second executor or a Python operand path.
    """
    circuit = Circuit("alu52-composite-operand")
    a = circuit.input_bus("a", SLICE_WIDTH)
    op = circuit.input_bus("op", OP_BITS)
    carry_in = circuit.input("carry_in")
    select = circuit.input_bus("sel", MEMORY_SELECT_BITS)
    words = tuple(circuit.input_bus(f"w{word}", MEMORY_WORD_BITS)
                  for word in range(MEMORY_WORDS))
    select_bar = tuple(not1(circuit, bit) for bit in select)

    b = []
    for index in range(SLICE_WIDTH):
        if index >= MEMORY_WORD_BITS:
            b.append(circuit.zero)
            continue
        layer = [words[word][index] for word in range(MEMORY_WORDS)]
        for level in range(MEMORY_SELECT_BITS):
            layer = [
                mux2(circuit, select[level], layer[offset], layer[offset + 1],
                     select_bar[level])
                for offset in range(0, len(layer), 2)
            ]
        b.append(layer[0])

    circuit.output_bus("b", tuple(b))
    alu_a, alu_b, cin = _build_operand_logic(circuit, a, tuple(b), op, carry_in)
    circuit.output_bus("alu_a", alu_a)
    circuit.output_bus("alu_b", alu_b)
    circuit.output("cin", cin)
    return circuit


def _build_alu_core():
    """Extend ``build_alu_circuit(52)`` with result selection and flag detectors."""
    core = build_alu_circuit(SLICE_WIDTH)
    base_gates = len(core.gates)
    op = core.input_bus("op", OP_BITS)
    selected = _decode_op(core, op)

    a_bits = tuple(core.inputs[f"a{SLICE_WIDTH}{index}"]
                   for index in range(SLICE_WIDTH))
    b_bits = tuple(core.inputs[f"b{SLICE_WIDTH}{index}"]
                   for index in range(SLICE_WIDTH))
    sums = tuple(core.outputs[f"sum{SLICE_WIDTH}{index}"]
                 for index in range(SLICE_WIDTH))
    carry_out = core.outputs["carry_out"]

    results = []
    for index in range(SLICE_WIDTH):
        # For logical codes the operand mux passes A/B through unchanged, so
        # the adder's own input wires are the raw logical operands here.
        and_bit = and2(core, a_bits[index], b_bits[index])
        or_bit = or2(core, a_bits[index], b_bits[index])
        xor_bit = xor2(core, a_bits[index], b_bits[index])
        results.append(_onehot_mux(core, selected, (
            a_bits[index],        # PASS_A
            b_bits[index],        # PASS_B
            sums[index],          # ADD
            sums[index],          # SUB
            sums[index],          # REVSUB
            and_bit,              # AND
            or_bit,               # OR
            xor_bit,              # XOR
        )))
    core.output_bus("result", results)

    is_arith = _or_tree(core, (selected[ADD], selected[SUB], selected[REVSUB]))
    core.output("flag_carry", and2(core, carry_out, is_arith))
    core.output("flag_zero", not1(core, _or_tree(core, results)))
    core.output("flag_negative", not1(core, not1(core, results[-1])))
    core.output("unsupported", not1(core, _or_tree(core, selected)))
    return core, base_gates


def _build_control():
    """One-hot op validity, gated DFF load and busy/ready status pulses."""
    circuit = Circuit("alu52-control")
    op = circuit.input_bus("op", OP_BITS)
    load = circuit.input("load")
    start = circuit.input("start")

    selected = _decode_op(circuit, op)
    unsupported = not1(circuit, _or_tree(circuit, selected))
    circuit.output("unsupported", unsupported)
    circuit.output("load_data", and2(circuit, load, not1(circuit, unsupported)))
    circuit.output("busy", start)
    circuit.output("ready", not1(circuit, start))
    return circuit


def _build_io():
    """Pure pass-through block whose input ports are the external io.* wires."""
    circuit = Circuit("alu52-io")
    names = ([f"a{index}" for index in range(SLICE_WIDTH)]
             + [f"b{index}" for index in range(SLICE_WIDTH)]
             + [f"op{index}" for index in range(OP_BITS)]
             + ["carry_in", "load", "clear", "start"])
    for name in names:
        wire = circuit.input(name)
        circuit.output(name, wire)
    return circuit


def build_alu52_slice() -> SliceSpec:
    """Build the standalone 165-DFF, 52-bit ALU slice with explicit links."""
    operand = _build_operand()
    alu, base_gates = _build_alu_core()
    control = _build_control()
    io = _build_io()
    if base_gates != ALU_CORE_GATE_COUNT or len(alu.gates) <= base_gates:
        raise AssertionError("The 52-bit adder core was not extended in place")
    if DFF_COUNT != 165 or FLAG_COUNT != 6:
        raise AssertionError(f"Unexpected ALU slice width: {DFF_COUNT}")

    links = []
    # Pre: operand is block 0, so captured A/B and all external io.* levels
    # must already be present before its gates evaluate.
    for index in range(SLICE_WIDTH):
        links.append(("pre", f"a{index}", f"operand.a{index}"))
        links.append(("pre", f"b{index}", f"operand.b{index}"))
    for index in range(OP_BITS):
        links.append(("pre", f"io.op{index}", f"operand.op{index}"))
        links.append(("pre", f"io.op{index}", f"alu.op{index}"))
        links.append(("pre", f"io.op{index}", f"control.op{index}"))
    links.append(("pre", "io.carry_in", "operand.carry_in"))
    links.append(("pre", "io.load", "control.load"))
    links.append(("pre", "io.start", "control.start"))

    # Mid: only block-0 gate outputs feed the adder inputs.  All later blocks
    # read either their own pre-driven inputs or the already evaluated alu
    # circuit (result/flags are generated inside that one circuit).
    for index in range(SLICE_WIDTH):
        links.append(("mid", f"operand.alu_a{index}",
                      f"alu.a{SLICE_WIDTH}{index}"))
        links.append(("mid", f"operand.alu_b{index}",
                      f"alu.b{SLICE_WIDTH}{index}"))
    links.append(("mid", "operand.cin", "alu.carry_in"))

    dff = []

    def capture(name, d, load="control.load_data"):
        dff.append({
            "name": name,
            "d": d,
            "q": name,
            "load": load,
            "hold": "io.$zero",
            "clear": "io.clear",
            "initial": 0,
        })

    for index in range(SLICE_WIDTH):
        links.append(("post", f"io.a{index}", f"da{index}"))
        capture(f"a{index}", f"da{index}")
    for index in range(SLICE_WIDTH):
        links.append(("post", f"io.b{index}", f"db{index}"))
        capture(f"b{index}", f"db{index}")
    for index in range(SLICE_WIDTH):
        links.append(("post", f"alu.result{index}", f"dr{index}"))
        capture(f"r{index}", f"dr{index}")
    for index in range(OP_BITS):
        links.append(("post", f"io.op{index}", f"dop{index}"))
        capture(f"op{index}", f"dop{index}")
    flag_sources = {
        "carry": "alu.flag_carry",
        "zero": "alu.flag_zero",
        "negative": "alu.flag_negative",
        "busy": "control.busy",
        "ready": "control.ready",
        "unsupported": "alu.unsupported",
    }
    for flag in FLAG_NAMES:
        name = f"flag_{flag}"
        links.append(("post", flag_sources[flag], f"d{name}"))
        capture(name, f"d{name}")

    if len(dff) != DFF_COUNT:
        raise AssertionError(f"DFF record count mismatch: {len(dff)}")

    external = tuple(
        [f"io.a{index}" for index in range(SLICE_WIDTH)]
        + [f"io.b{index}" for index in range(SLICE_WIDTH)]
        + [f"io.op{index}" for index in range(OP_BITS)]
        + ["io.carry_in", "io.load", "io.clear", "io.start"]
    )
    return SliceSpec(
        width=DFF_COUNT,
        circuits=(("operand", operand), ("alu", alu),
                  ("control", control), ("io", io)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind=SLICE_KIND,
    )


def alu52_initial_state(spec: SliceSpec):
    """Decode the DFF ``initial`` records into four-state levels."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    return tuple(INITIAL_LEVELS[record["initial"]] for record in spec.dff)


def alu52_inputs(step: int) -> dict:
    """Deterministic boundary + pseudorandom driver for every external port."""
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    if step < len(EDGE_OPERANDS):
        a, b = EDGE_OPERANDS[step]
    else:
        a = ((step * MIX) ^ ((step >> 3) * 0x9E3779B97F4A7C15)) & MASK52
        b = (((step + 1) * 0x5851F42D4C957F2D) ^ (step << 17)) & MASK52
    op = step % 8
    result = {}
    for index in range(SLICE_WIDTH):
        result[f"io.a{index}"] = (
            Logic.ONE if (a >> index) & 1 else Logic.ZERO)
        result[f"io.b{index}"] = (
            Logic.ONE if (b >> index) & 1 else Logic.ZERO)
    for index in range(OP_BITS):
        result[f"io.op{index}"] = (
            Logic.ONE if (op >> index) & 1 else Logic.ZERO)
    result["io.carry_in"] = Logic.ONE if (step // 8) & 1 else Logic.ZERO
    result["io.load"] = Logic.ONE
    result["io.clear"] = Logic.ZERO
    result["io.start"] = Logic.ZERO if step % 3 == 0 else Logic.ONE
    return result


def alu52_reference(spec: SliceSpec, inputs: dict, q=None) -> tuple:
    """One DFF edge through the declared links; only ``_evaluate_linked``."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    if q is None:
        q = alu52_initial_state(spec)
    return _evaluate_linked(spec, spec.circuit_map(), inputs, q)


if __name__ == "__main__":
    spec = build_alu52_slice()
    print(json.dumps({
        "kind": spec.kind,
        "width": spec.width,
        "dff_count": len(spec.dff),
        "op_bits": OP_BITS,
        "flag_count": FLAG_COUNT,
        "flag_names": FLAG_NAMES,
        "external_inputs": len(spec.external_inputs),
        "links": len(spec.links),
        "nand_core_gates": ALU_CORE_GATE_COUNT,
        "nand_gates": {
            name: circuit.resources()["nand_gates"]
            for name, circuit in spec.circuits
        },
        "assumptions": ASSUMPTIONS,
        "unmodelled": UNMODELLED,
    }, indent=2))
