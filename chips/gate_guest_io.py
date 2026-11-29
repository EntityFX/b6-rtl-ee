"""Standalone gate-level guest I/O / extracode dispatch slice.

This slice is deliberately **not** integrated into ``MachineCore``, the C#
runner, ``block_io`` or the native supervisor profile.  It fixes an address,
a command/data word, a guest word, status and interrupt/ack waves in DFF
records.  It never executes guest mathematics, printing or media exchange and
never calls a host callback.  Guest words arrive as external ``io.guest_word*``
ports and are only captured; SHA validation and dispatch permission belong to
the data-only ``native_supervisor`` adapter used by the tests as an oracle.

State ownership (one DFF record per bit, no aliases):

    vector          48 bits  -- captured 48-bit supervisor/vector address
    command         48 bits  -- captured command/data word (never executed)
    guest_word      48 bits  -- captured external guest word (never decoded
                                into an instruction by this slice)
    status           8 bits  -- explicit status encoding below
    irq/ack/busy/unsupported/guest_words_installed  5 one-bit flags
    accommodation    8 bits  -- counter of acknowledged accommodations

The NAND graph is explicit and acyclic.  Three blocks are declared:

    guest_decode  vector/extracode decode, one-hot guest-word select,
                  IRQ/ack/busy/unsupported generation and status update
    io            pure pass-through of every external ``io.*`` port
    counter       8-bit ripple increment for the accommodation counter

Link targets are only circuit input ports or DFF D wires; every D wire has
exactly one driver, so ``tools/export_gate_machine.py`` can resolve the spec.
Timing, pinout, packages and electrical qualification are out of scope.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cpu_internal_netlist import SliceSpec, _evaluate_linked  # noqa: E402
from netlist import Circuit, Logic, adder, and2, not1, or2  # noqa: E402

SLICE_KIND = "guest_io"

VECTOR_BITS = 48
COMMAND_BITS = 48
GUEST_WORD_BITS = 48
EXTRACODE_BITS = 7
STATUS_BITS = 8
FLAG_NAMES = ("irq", "ack", "busy", "unsupported", "guest_words_installed")
ACCOMMODATION_BITS = 8
SLICE_WIDTH = (
    VECTOR_BITS + COMMAND_BITS + GUEST_WORD_BITS + STATUS_BITS
    + len(FLAG_NAMES) + ACCOMMODATION_BITS
)  # 165

# Status encoding (all bits are captured from the same edge as the flags).
ST_VECTOR_KNOWN = 1 << 0
ST_GUEST_WORD_SELECTED = 1 << 1
ST_COMMAND_LATCHED = 1 << 2
ST_BUSY = 1 << 3
ST_ACK = 1 << 4
ST_IRQ = 1 << 5
ST_UNSUPPORTED = 1 << 6
ST_ACCOMMODATION = 1 << 7

# The four data-only vector classes accepted by native_supervisor.
KNOWN_VECTORS = (0x140, 0x141, 0x170, 0x171)
LONG_VECTOR_OPCODES = {0x170: 0x80, 0x171: 0x88}

# 7-bit field interpreted as a BESM octal extracode name.  Short native entries
# cover 050..077; the hosted print/math/device names below are never a zero
# command and are always flagged unsupported.
HOSTED_EXTRACODES = (0o50, 0o64, 0o70)
SUPPORTED_SHORT_EXTRACODES = tuple(
    value for value in range(0o50, 0o100) if value not in HOSTED_EXTRACODES
)
UNSUPPORTED_EXTRACODES = (0o64, 0o50)  # deterministic driver subset
DRIVER_SUPPORTED_EXTRACODES = (0o51, 0o52, 0o53, 0o54)

# External, SHA-checked guest words.  The slice only exposes them on ports.
GUEST_WORDS = (
    0x140000000001,
    0x141000000002,
    0x170000000003,
    0x171000000004,
)

INITIAL_LEVELS = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X}

ASSUMPTIONS = (
    "Bit layout: 48-bit vector, 48-bit command/data, 48-bit guest word, "
    "8-bit status, five single-bit flags and an 8-bit accommodation counter; "
    "the sum is SLICE_WIDTH=165 and every bit is a distinct DFF record.",
    "Status encoding: bit0 known vector, bit1 guest word selected, bit2 "
    "command latched, bit3 busy (valid without ready), bit4 ack, bit5 IRQ "
    "event, bit6 unsupported extracode, bit7 accommodation increment.",
    "Project dispatch contract: the four known vectors are the data-only "
    "0x140/0x141/0x170/0x171 classes of chips/native_supervisor; the 7-bit "
    "field is an octal extracode name, 050..077 are short native entries "
    "except the hosted 050/064/070 names, and installed guest words are an "
    "external port, not a computed permission.",
    "Decode observes the vector latched at the start of the edge (exactly the "
    "fetch_decode contract); fresh io.vector* bits are captured simultaneously.",
    "No historical ABI reconstruction: no physical 50-bit control bits, no "
    "tape layout, no panel switches and no opcode semantics are invented here.",
    "Unavailable channels and hosted services raise an explicit unsupported "
    "flag/IRQ; they are never silently converted to a zero command.",
)

UNMODELLED = (
    "guest handler execution, guest arithmetic, printing and OS work",
    "real УВУ channels, DMA arbitration, disk/drum and media I/O",
    "host callbacks, BlockIo/DubnaIO services and Python/C# guest execution",
    "pinout, gate delays, fan-out, power, package allocation and BOM",
    "Functional S7 / .dub integration: this is a standalone slice",
)


def _eq(circuit: Circuit, wires, value: int):
    """NAND equality detector for one fixed constant."""
    terms = [
        wire if (value >> index) & 1 else not1(circuit, wire)
        for index, wire in enumerate(wires)
    ]
    result = terms[0]
    for term in terms[1:]:
        result = and2(circuit, result, term)
    return result


def _or_many(circuit: Circuit, wires):
    result = wires[0]
    for wire in wires[1:]:
        result = or2(circuit, result, wire)
    return result


def _and_many(circuit: Circuit, wires):
    result = wires[0]
    for wire in wires[1:]:
        result = and2(circuit, result, wire)
    return result


def _buffer(circuit: Circuit, wire):
    """Explicit NAND buffer used to name a status/flag output."""
    return not1(circuit, not1(circuit, wire))


def _build_guest_decode() -> Circuit:
    """Build all five explicit NAND networks of the dispatch slice."""
    circuit = Circuit("guest-decode")
    vector = circuit.input_bus("v", VECTOR_BITS)
    extracode = circuit.input_bus("e", EXTRACODE_BITS)
    valid = circuit.input("valid")
    ready = circuit.input("ready")
    clear = circuit.input("clear")
    install = circuit.input("install")
    old_installed = circuit.input("old_installed")

    # 1. 48-bit vector -> four mutually exclusive known classes.
    known = {}
    for name, value in (("140", 0x140), ("141", 0x141),
                        ("170", 0x170), ("171", 0x171)):
        known[name] = _eq(circuit, vector, value)
        circuit.output(f"known{name}", known[name])
    known_any = _or_many(circuit, tuple(known.values()))
    circuit.output("known_any", known_any)

    # 2. 7-bit extracode -> supported / explicitly hosted-unsupported.
    supported = _or_many(circuit, tuple(
        _eq(circuit, extracode, value)
        for value in SUPPORTED_SHORT_EXTRACODES
    ))
    circuit.output("ecode_supported", supported)
    hosted = {}
    for name, value in (("64", 0o64), ("50", 0o50), ("70", 0o70)):
        hosted[name] = _eq(circuit, extracode, value)
        circuit.output(f"hosted{name}", hosted[name])
    hosted_any = _or_many(circuit, tuple(hosted.values()))
    circuit.output("hosted_any", hosted_any)
    unsupported = not1(circuit, supported)
    circuit.output("ecode_unsupported", unsupported)

    # 3. One-hot guest-word select; no guest word bit is computed here.
    guard = not1(circuit, clear)
    live = _and_many(circuit, (valid, old_installed, guard))
    selects = []
    for index, name in enumerate(("140", "141", "170", "171")):
        selected = and2(circuit, known[name], live)
        circuit.output(f"gw_sel{index}", selected)
        selects.append(selected)
    guest_word_load = _or_many(circuit, tuple(selects))
    circuit.output("gw_load", guest_word_load)

    # 4. IRQ / ack / busy generation.  A fault is a diagnostic event, never a
    #    silent zero-command dispatch.  IRQ itself is sticky until clear.
    capture = _and_many(circuit, (valid, ready, guard))
    circuit.output("capture", capture)
    command_capture = _and_many(circuit, (capture, known_any, supported))
    circuit.output("command_capture", command_capture)
    ack = and2(circuit, command_capture, old_installed)
    circuit.output("ack", ack)
    circuit.output("advance", _buffer(circuit, ack))
    not_known = not1(circuit, known_any)
    not_installed = not1(circuit, old_installed)
    fault = _or_many(circuit, (not_known, unsupported, not_installed))
    irq_event = and2(circuit, capture, fault)
    circuit.output("irq_d", irq_event)
    circuit.output("irq_load", irq_event)
    circuit.output("irq_hold", not1(circuit, irq_event))
    busy = _and_many(circuit, (valid, not1(circuit, ready), known_any, guard))
    circuit.output("busy_d", busy)
    circuit.output("ack_d", _buffer(circuit, ack))
    unsupported_event = and2(circuit, capture, unsupported)
    circuit.output("unsupported_d", unsupported_event)

    # 5. Status update: one named NAND output per status bit.
    status_bits = (
        known_any,
        guest_word_load,
        command_capture,
        busy,
        ack,
        irq_event,
        unsupported_event,
        circuit.outputs["advance"],
    )
    for index, wire in enumerate(status_bits):
        circuit.output(f"status_b{index}", _buffer(circuit, wire))
    return circuit


def _build_io() -> Circuit:
    """Pure pass-through block; its input ports are the only external ports."""
    circuit = Circuit("guest-io-ports")
    for endpoint in external_port_names():
        # External driver keys and link sources keep the ``io.`` prefix; the
        # circuit's own port is the part after it, so the exporter resolves
        # ``io.vector0`` to this block's ``vector0`` input wire.
        port = endpoint.split(".", 1)[1]
        wire = circuit.input(port)
        circuit.output(port, wire)
    return circuit


def _build_counter() -> Circuit:
    """8-bit modulo-256 accommodation counter built from an explicit NAND adder."""
    circuit = Circuit("guest-accommodation-counter")
    addends = circuit.input_bus("a", ACCOMMODATION_BITS)
    increment = circuit.input("inc")
    increments = (increment,) + (circuit.zero,) * (ACCOMMODATION_BITS - 1)
    sums, carry = adder(circuit, addends, increments)
    circuit.output_bus("sum", sums)
    circuit.output("cout", carry)
    return circuit


def external_port_names() -> tuple:
    """All external inputs are real ``io.*`` ports, in a stable order."""
    return (
        tuple(f"io.vector{index}" for index in range(VECTOR_BITS))
        + tuple(f"io.command{index}" for index in range(COMMAND_BITS))
        + tuple(f"io.guest_word{index}" for index in range(GUEST_WORD_BITS))
        + tuple(f"io.extracode{index}" for index in range(EXTRACODE_BITS))
        + ("io.ready", "io.valid", "io.clear", "io.install")
    )


def build_guest_io_slice() -> SliceSpec:
    """Build the standalone 165-DFF guest I/O / dispatch slice."""
    decode = _build_guest_decode()
    io = _build_io()
    counter = _build_counter()

    links = []
    dff = []

    def capture(name, source, load, hold="io.$zero", clear="io.clear",
                initial=0):
        data = f"d{name}"
        links.append(("post", source, data))
        dff.append({
            "name": name,
            "d": data,
            "q": name,
            "load": load,
            "hold": hold,
            "clear": clear,
            "initial": initial,
        })

    # Pre links: the NAND decode reads external ports and captured state; the
    # counter reads the captured accommodation word.
    for index in range(VECTOR_BITS):
        # Decode observes the vector latched at the start of the edge, exactly
        # like the fetch_decode slice; fresh io.vector* is captured in parallel.
        links.append(("pre", f"vector{index}", f"guest_decode.v{index}"))
    for index in range(EXTRACODE_BITS):
        links.append(("pre", f"io.extracode{index}", f"guest_decode.e{index}"))
    for name in ("ready", "valid", "clear", "install"):
        links.append(("pre", f"io.{name}", f"guest_decode.{name}"))
    links.append(("pre", "guest_words_installed",
                  "guest_decode.old_installed"))
    for index in range(ACCOMMODATION_BITS):
        links.append(("pre", f"accom{index}", f"counter.a{index}"))

    # Mid link: block 0 has been evaluated, so the increment is available to
    # the counter without introducing combinational feedback.
    links.append(("mid", "guest_decode.advance", "counter.inc"))

    # Post links: every D wire has exactly one driver.
    for index in range(VECTOR_BITS):
        capture(f"vector{index}", f"io.vector{index}", "guest_decode.capture")
    for index in range(COMMAND_BITS):
        capture(f"command{index}", f"io.command{index}",
                "guest_decode.command_capture")
    for index in range(GUEST_WORD_BITS):
        capture(f"guest_word{index}", f"io.guest_word{index}",
                "guest_decode.gw_load")
    for index in range(STATUS_BITS):
        capture(f"status{index}", f"guest_decode.status_b{index}", "io.$one")
    capture("irq", "guest_decode.irq_d", "guest_decode.irq_load",
            "guest_decode.irq_hold")
    capture("ack", "guest_decode.ack_d", "io.$one")
    capture("busy", "guest_decode.busy_d", "io.$one")
    capture("unsupported", "guest_decode.unsupported_d", "io.$one")
    capture("guest_words_installed", "io.$one", "io.install")
    for index in range(ACCOMMODATION_BITS):
        capture(f"accom{index}", f"counter.sum{index}",
                "guest_decode.advance")

    if len(dff) != SLICE_WIDTH:
        raise AssertionError(f"Unexpected guest I/O width: {len(dff)}")
    return SliceSpec(
        width=SLICE_WIDTH,
        circuits=(("guest_decode", decode), ("io", io), ("counter", counter)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external_port_names(),
        kind=SLICE_KIND,
    )


def guest_io_initial_state(spec: SliceSpec) -> tuple:
    """Decode DFF ``initial`` records into four-state logic levels."""
    return tuple(INITIAL_LEVELS[record["initial"]] for record in spec.dff)


def guest_io_inputs(step: int) -> dict:
    """Deterministic external port driver: four known vectors, then two faults.

    Steps ``0..3 mod 6`` carry the four known vectors with supported short
    extracodes.  Steps ``4..5 mod 6`` repeat known vectors with the hosted
    ``*64`` / ``*50`` extracodes so that unsupported dispatch is exercised.
    """
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    phase = step % 6
    class_index = phase % len(KNOWN_VECTORS)
    vector = KNOWN_VECTORS[class_index]
    if phase < len(KNOWN_VECTORS):
        extracode = DRIVER_SUPPORTED_EXTRACODES[phase]
    else:
        extracode = UNSUPPORTED_EXTRACODES[phase - len(KNOWN_VECTORS)]
    word = GUEST_WORDS[class_index]

    result = {}
    for index in range(VECTOR_BITS):
        result[f"io.vector{index}"] = (
            Logic.ONE if (vector >> index) & 1 else Logic.ZERO)
    for index in range(COMMAND_BITS):
        result[f"io.command{index}"] = (
            Logic.ONE if (word >> index) & 1 else Logic.ZERO)
    for index in range(GUEST_WORD_BITS):
        result[f"io.guest_word{index}"] = (
            Logic.ONE if (word >> index) & 1 else Logic.ZERO)
    for index in range(EXTRACODE_BITS):
        result[f"io.extracode{index}"] = (
            Logic.ONE if (extracode >> index) & 1 else Logic.ZERO)
    result["io.valid"] = Logic.ONE
    result["io.ready"] = Logic.ZERO if step % 4 == 0 else Logic.ONE
    result["io.install"] = Logic.ONE if step % 8 == 0 else Logic.ZERO
    result["io.clear"] = Logic.ZERO
    return result


def guest_io_reference(spec: SliceSpec, inputs: dict, q=None) -> tuple:
    """One simultaneous DFF edge through ``_evaluate_linked`` only.

    No guest service, host callback, math, print or media engine is invoked.
    """
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    if set(inputs) != set(spec.external_inputs):
        missing = sorted(set(spec.external_inputs) - set(inputs))
        extra = sorted(set(inputs) - set(spec.external_inputs))
        raise ValueError(f"Input mismatch: missing={missing}, extra={extra}")
    if q is None:
        q = guest_io_initial_state(spec)
    return _evaluate_linked(spec, spec.circuit_map(), inputs, q)


if __name__ == "__main__":
    spec = build_guest_io_slice()
    gates = sum(len(circuit.gates) for _, circuit in spec.circuits)
    print(f"guest_io_slice kind={spec.kind} width={SLICE_WIDTH}")
    print(f"guest_io_slice dff={len(spec.dff)} links={len(spec.links)} "
          f"nand_gates={gates} external_inputs={len(spec.external_inputs)}")
