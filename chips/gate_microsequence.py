"""Standalone gate-level microsequencer / issue-control slice.

This is a NEW, NOT YET INTEGRATED slice for the v2 gate runner.  It is a real
NAND netlist with explicit DFF ownership and explicit ``pre``/``mid``/``post``
links; :func:`microsequence_reference` uses only
``cpu_internal_netlist._evaluate_linked`` and never a second logic executor.

State ownership (71 bits, the only storage in this slice):

* 2-bit stage, 7-bit opcode index, 3-bit kind;
* 7 strobes ``rpk/pvr/spop/izop/retire/hold/clear``;
* 4 flags ``valid/ready/busy/unsupported``;
* 48-bit ``UCOMMAND``.

``issue`` (block 0) is an explicit NAND minterm/OR-plane decoder for the 80
project opcodes.  Its ``unsupported`` output is a real verdict for 7-bit
indices 80..127; it is never silently decoded to zero.  ``microfront``
(block 1) contains the stage decode, the NAND microsequence with the explicit
``clear > retire > pvr > spop > izop > hold`` next-stage priority, and the
48-bit control-word assembly.  ``io`` (block 2) exists only to declare real
external ports; no virtual ``ctrl.*``/``bridge.*`` endpoints are used.

Block 0 is evaluated before mid links are applied.  It therefore reads only
``io.*`` ports through ``pre`` links and needs no duplicated input port; the
pre/mid split is documented in the links.  Every link target resolves through
the exporter's ``resolve()`` to a circuit input or a DFF D wire, and every D
wire has exactly one driver.

The project stage table and the 48-bit layout are explicit design assumptions,
not a reconstructed historical BESM-6 microprogram.  ``decoder.kind_of``,
``MicrocodeBlock``, ``ControlStore`` and ``encode_control_word`` are used as
oracles only; no guest instruction is executed here.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cpu_internal_netlist import SliceSpec, _evaluate_linked  # noqa: E402
from decoder import all_opcodes, kind_of  # noqa: E402
from microcode_block import CONTROL_NAMES, KINDS  # noqa: E402
from netlist import Circuit, Logic, and2, mux2, not1, or2  # noqa: E402

SLICE_KIND = "microsequence"

STAGE_BITS = 2
OPCODE_BITS = 7
KIND_BITS = 3
STROBE_NAMES = tuple(CONTROL_NAMES)  # rpk, pvr, spop, izop, retire, hold, clear
FLAG_NAMES = ("valid", "ready", "busy", "unsupported")
UCOMMAND_BITS = 48
SLICE_WIDTH = (
    STAGE_BITS + OPCODE_BITS + KIND_BITS + len(STROBE_NAMES)
    + len(FLAG_NAMES) + UCOMMAND_BITS
)  # 71

OPCODE_COUNT = 80
MASK_OPCODE = (1 << OPCODE_BITS) - 1
INITIAL_LEVELS = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X}

ASSUMPTIONS = (
    "The 48-bit UCOMMAND layout is the shared project codec: bits 0..1 "
    "next_stage, 2..8 rpk/pvr/spop/izop/retire/hold/clear, 9..16 opcode_index "
    "(bit 16 zero because only 7 index bits are issued), 17..18 stage, "
    "19..47 reserved zero.  It is a design assumption, not a passport field map.",
    "The four-stage transition RPK -> SPOP -> IZOP -> retire with general clear "
    "and hold is the project table from microcode_block/control_store; only "
    "RPK/PVR/SPOP/IZOP/clear are source-backed signal names.",
    "The 3-bit kind has no field in the shared UCOMMAND codec.  It is decoded "
    "as a 7-class index, selects the project ROM row and gates issue; it never "
    "invents a reserved control-word bit.",
    "An opcode index in 80..127 forces kind=unknown, clears the issue gate and "
    "gates the UCOMMAND strobe field off while asserting the unsupported flag. "
    "This is an explicit diagnostic project rule, not a historical microcode.",
    "The stage counter evolves by the next-stage priority; there is no implicit "
    "per-instruction forced reset to IDLE and no guest instruction execution.",
    "All gates are zero-delay four-state NAND networks; no package, pinout or "
    "electrical timing is claimed.",
)

UNMODELLED = (
    "historical BESM-6 microprogram and per-opcode microinstructions",
    "K573 (or any other) control-store ROM part, organisation, CE/OE and timing",
    "gate delays, setup/hold, fan-out, clock distribution and electrical BOM",
    "guest instruction execution, memory datapath, I/O, interrupts and OS boot",
    "integration into the v2 C# gate runner (this slice is standalone)",
)


def _and_tree(circuit: Circuit, wires):
    """Balanced AND tree built only from real NAND gates."""
    current = list(wires)
    if not current:
        return circuit.one
    while len(current) > 1:
        following = [and2(circuit, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _or_tree(circuit: Circuit, wires):
    """Balanced OR tree built only from real NAND gates."""
    current = list(wires)
    if not current:
        return circuit.zero
    while len(current) > 1:
        following = [or2(circuit, current[i], current[i + 1])
                     for i in range(0, len(current) - 1, 2)]
        if len(current) % 2:
            following.append(current[-1])
        current = following
    return current[0]


def _build_issue() -> Circuit:
    """NAND minterm/OR-plane for opcode range, kind and issue validity.

    The minterms are generated from ``decoder.all_opcodes``/``kind_of`` as a
    build-time oracle.  The resulting circuit is an explicit NAND graph; the
    decoder itself is never called during evaluation.
    """
    circuit = Circuit("ms-issue")
    op = circuit.input_bus("op", OPCODE_BITS)
    op_bar = tuple(not1(circuit, wire) for wire in op)

    names = tuple(all_opcodes())
    if len(names) != OPCODE_COUNT or len(set(names)) != OPCODE_COUNT:
        raise AssertionError("Expected 80 unique project opcode mnemonics")
    kind_index = tuple(KINDS.index(kind_of(name)) for name in names)
    minterms = []
    for value in range(OPCODE_COUNT):
        literals = tuple(op[bit] if (value >> bit) & 1 else op_bar[bit]
                         for bit in range(OPCODE_BITS))
        minterms.append(_and_tree(circuit, literals))

    hits = tuple(
        _or_tree(circuit, [minterms[value] for value in range(OPCODE_COUNT)
                           if kind_index[value] == kind])
        for kind in range(len(KINDS))
    )
    kind_valid = _or_tree(circuit, hits)

    # 80 = 0b1010000; 80..127 are exactly bit6 & (bit5 | bit4).
    unsupported = and2(circuit, op[6], or2(circuit, op[5], op[4]))
    in_range = not1(circuit, unsupported)

    unknown_kind = KINDS.index("unknown")
    kind_bits = []
    for bit in range(KIND_BITS):
        decoded = _or_tree(circuit, [hits[kind] for kind in range(len(KINDS))
                                     if (kind >> bit) & 1])
        forced = circuit.one if (unknown_kind >> bit) & 1 else circuit.zero
        # mux2(select, a, b) selects b when select=1 (netlist convention).
        kind_bits.append(mux2(circuit, unsupported, decoded, forced,
                              select_bar=in_range))

    circuit.output_bus("op", op)
    circuit.output_bus("kind", tuple(kind_bits))
    circuit.output("kind_valid", kind_valid)
    circuit.output("in_range", in_range)
    circuit.output("unsupported", unsupported)
    return circuit


def _build_microfront() -> Circuit:
    """Stage decode, microsequence priority and 48-bit control-word assembly."""
    c = Circuit("ms-microfront")
    stage0 = c.input("stage0")
    stage1 = c.input("stage1")
    in_range = c.input("in_range")
    kind_valid = c.input("kind_valid")
    unsupported = c.input("unsupported")
    kind = tuple(c.input_bus("kind", KIND_BITS))
    op = tuple(c.input_bus("op", OPCODE_BITS))
    valid = c.input("valid")
    operand_ready = c.input("operand_ready")
    fault = c.input("fault")
    completion_held = c.input("completion_held")
    general_clear = c.input("general_clear")

    ns0, ns1 = not1(c, stage0), not1(c, stage1)
    idle = and2(c, ns0, ns1)
    prepared = and2(c, stage0, ns1)
    active = and2(c, ns0, stage1)
    complete = and2(c, stage0, stage1)

    hold_effect = or2(c, fault, completion_held)
    not_hold = not1(c, hold_effect)
    not_clear = not1(c, general_clear)

    stage0_out = mux2(c, general_clear, or2(c, prepared, complete), c.zero)
    stage1_out = mux2(c, general_clear, or2(c, active, complete), c.zero)

    queued = and2(c, valid, and2(c, in_range, kind_valid))
    rpk = and2(c, not_clear, and2(c, idle, not_hold))
    pvr = and2(c, rpk, and2(c, queued, operand_ready))
    spop = and2(c, not_clear, and2(c, not_hold, and2(c, prepared, ns1)))
    izop = and2(c, not_clear, and2(c, active, not1(c, completion_held)))
    retire = and2(c, not_clear, and2(c, complete, not_hold))
    hold = or2(c, hold_effect, general_clear)
    raw = {
        "rpk": rpk, "pvr": pvr, "spop": spop, "izop": izop,
        "retire": retire, "hold": hold, "clear": general_clear,
    }

    # Next-address priority: clear > retire > pvr > spop > izop > stay.
    next0, next1 = stage0_out, stage1_out
    for select, value0, value1 in (
        (izop, c.one, c.one),
        (spop, c.zero, c.one),
        (pvr, c.one, c.zero),
        (retire, c.zero, c.zero),
        (general_clear, c.zero, c.zero),
    ):
        select_bar = not1(c, select)
        # mux2(select, a, b) selects b when select=1 (netlist convention).
        next0 = mux2(c, select, next0, value0, select_bar)
        next1 = mux2(c, select, next1, value1, select_bar)

    # Project ROM row for the current stage/kind; no guest entry is executed.
    rom = {
        "rpk": and2(c, idle, kind_valid),
        "spop": and2(c, prepared, kind_valid),
        "izop": and2(c, active, kind_valid),
        "retire": and2(c, complete, kind_valid),
    }

    # Shared 48-bit codec: kind participates through the issue gate, the 3-bit
    # kind index itself has no reserved word field (see ASSUMPTIONS).
    word = [next0, next1]
    for name in STROBE_NAMES:
        word.append(and2(c, raw[name], queued))
    word.extend(op)                      # bits 9..15
    word.append(c.zero)                  # bit 16: unused 8th opcode bit
    word.extend((stage0_out, stage1_out))  # bits 17..18
    word.extend([c.zero] * (UCOMMAND_BITS - len(word)))
    if len(word) != UCOMMAND_BITS:
        raise AssertionError(f"UCOMMAND width mismatch: {len(word)}")

    valid_next = and2(c, valid, in_range)
    ready_next = and2(c, operand_ready, and2(c, in_range, kind_valid))
    busy_next = and2(c, not1(c, idle), in_range)
    unsupported_next = unsupported

    c.output_bus("stage", (stage0_out, stage1_out))
    c.output_bus("next", (next0, next1))
    for name in STROBE_NAMES:
        c.output(name, raw[name])
        c.output(f"w_{name}", and2(c, raw[name], queued))
    c.output_bus("ucmd", tuple(word))
    c.output("queued", queued)
    c.output("valid_next", valid_next)
    c.output("ready_next", ready_next)
    c.output("busy_next", busy_next)
    c.output("unsupported_next", unsupported_next)
    c.output_bus("rom", tuple(rom[name] for name in
                              ("rpk", "spop", "izop", "retire")))
    return c


def _build_io() -> Circuit:
    """Real external ports only; pass-through with no gates and no state."""
    circuit = Circuit("ms-io")
    names = tuple(f"opcode{index}" for index in range(OPCODE_BITS)) + (
        "valid", "operand_ready", "fault", "completion_held",
        "general_clear", "clear",
    )
    for name in names:
        wire = circuit.input(name)
        circuit.output(name, wire)
    return circuit


def build_microsequence_slice() -> SliceSpec:
    """Build the standalone 71-bit gate microsequencer slice."""
    if SLICE_WIDTH != 71:
        raise AssertionError(f"Unexpected microsequence width: {SLICE_WIDTH}")

    issue = _build_issue()
    microfront = _build_microfront()
    io = _build_io()

    links = []
    dff = []

    def capture(name, source, load):
        data = f"d{name}"
        links.append(("post", source, data))
        dff.append({
            "name": name,
            "d": data,
            "q": name,
            "load": load,
            "hold": "io.$zero",
            "clear": "io.clear",
            "initial": 0,
        })

    # Block 0 (issue) reads only io.* through pre links: it is evaluated before
    # mid links exist, so no duplicated block-0 input port is required.
    for index in range(OPCODE_BITS):
        links.append(("pre", f"io.opcode{index}", f"issue.op{index}"))

    # microfront (block 1) reads captured state and io control through pre
    # links; the issue block's results arrive through mid links after block 0.
    links.append(("pre", "stage0", "microfront.stage0"))
    links.append(("pre", "stage1", "microfront.stage1"))
    for name in ("valid", "operand_ready", "fault", "completion_held",
                 "general_clear"):
        links.append(("pre", f"io.{name}", f"microfront.{name}"))
    for index in range(OPCODE_BITS):
        links.append(("mid", f"issue.op{index}", f"microfront.op{index}"))
    for index in range(KIND_BITS):
        links.append(("mid", f"issue.kind{index}", f"microfront.kind{index}"))
    for name in ("kind_valid", "in_range", "unsupported"):
        links.append(("mid", f"issue.{name}", f"microfront.{name}"))

    for index in range(STAGE_BITS):
        capture(f"stage{index}", f"microfront.next{index}", "io.$one")
    for index in range(OPCODE_BITS):
        capture(f"op{index}", f"issue.op{index}", "io.valid")
    for index in range(KIND_BITS):
        capture(f"kind{index}", f"issue.kind{index}", "io.valid")
    for name in STROBE_NAMES:
        capture(name, f"microfront.{name}", "io.$one")
    for name in FLAG_NAMES:
        capture(name, f"microfront.{name}_next", "io.$one")
    for index in range(UCOMMAND_BITS):
        capture(f"ucmd{index}", f"microfront.ucmd{index}", "io.$one")

    if len(dff) != SLICE_WIDTH:
        raise AssertionError(f"DFF count mismatch: {len(dff)}")
    if len({record["d"] for record in dff}) != len(dff):
        raise AssertionError("Duplicate DFF D wire")

    external = tuple(
        [f"io.opcode{index}" for index in range(OPCODE_BITS)]
        + ["io.valid", "io.operand_ready", "io.fault",
           "io.completion_held", "io.general_clear", "io.clear"]
    )
    return SliceSpec(
        width=SLICE_WIDTH,
        circuits=(("issue", issue), ("microfront", microfront), ("io", io)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind=SLICE_KIND,
    )


def microsequence_inputs(step: int) -> dict:
    """Deterministic driver: 7-bit opcode counter, binary control lines.

    Indices 0..79 are the project opcode range.  The 7-bit counter reaches
    80..83 at steps 80..83, which is the explicit unsupported verdict case.
    ``io.clear`` (the DFF reset line) is zero here; general clear is a separate
    source-backed microsequence line and is driven by ``step % 19 == 0``.
    """
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    opcode = step & MASK_OPCODE
    result = {}
    for index in range(OPCODE_BITS):
        result[f"io.opcode{index}"] = (
            Logic.ONE if (opcode >> index) & 1 else Logic.ZERO)
    result["io.valid"] = Logic.ONE
    result["io.operand_ready"] = (
        Logic.ZERO if step % 3 == 0 else Logic.ONE)
    result["io.fault"] = Logic.ONE if step % 17 == 0 else Logic.ZERO
    result["io.completion_held"] = Logic.ONE if step % 11 == 0 else Logic.ZERO
    result["io.general_clear"] = Logic.ONE if step % 19 == 0 else Logic.ZERO
    result["io.clear"] = Logic.ZERO
    return result


def microsequence_reference(spec: SliceSpec, inputs: dict, q=None) -> tuple:
    """Next DFF levels through the shared evaluator; no second executor."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    if q is None:
        q = tuple(INITIAL_LEVELS[record["initial"]] for record in spec.dff)
    return _evaluate_linked(spec, spec.circuit_map(), inputs, q)
