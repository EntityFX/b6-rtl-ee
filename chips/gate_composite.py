"""Large-block composite gate machine (logical, not electrical).

This module joins the isolated v2 slices into one acyclic NAND graph with
explicit DFF ownership and explicit inter-block links.  Every child keeps its
own storage owner: fetch/decode owns K/H/W/opcode and the decoded address field,
the arch slice owns A/Y/R/C/ApplyC/M1..M15 and the effective-address latch, the
memory slice owns RP/RZ/address/data, the register-file slice owns BRZ, and the
control, ALU, DRAM-control and guest-I/O slices own their own state.  Cross-block
wires are links, never Python calls and never a second executor.

Two small pipeline latches are added because the v2 runner has a single
block-0/mid/block-N phase order: a half-word selected from memory and a store
word selected between BRZ and the ALU are captured after all child blocks and
presented to fetch/decode and memory on the next edge.  This is an explicit
project assumption, not a hidden Python register.

The missing parts of the historical control store, DRAM geometry, arbitration
priority and guest ABI are explicit project assumptions.  They are collected
in ``ASSUMPTIONS`` and must not be presented as passport data.  There are no
gate delays, pin/polarity tables, BOM qualified parts or guest execution here.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cpu_internal_netlist import (  # noqa: E402
    SliceSpec, _evaluate_linked, build_fetch_decode_slice, build_memory_slice,
)
from gate_address_bridge import build_address_bridge_slice  # noqa: E402
from gate_arch_address import build_arch_address_slice  # noqa: E402
from gate_register_file import build_register_file_slice  # noqa: E402
from netlist import Circuit, Logic, mux2  # noqa: E402

SLICE_KIND = "composite"

ASSUMPTIONS = (
    "RPK/PVR/SPOP/IZOP are project stage strobes; their exact historical "
    "microsequence and UCOMMAND bit layout are not reconstructed.",
    "The memory write strobe is IZOP, address capture is RPK and register "
    "writeback is RETIRE; this routing is a design contract, not a passport.",
    "The DRAM control slice uses an assumed row/column partition and a fixed "
    "CPU/DMA/refresh priority; it is a logical FSM, not an electrical DRAM.",
    "Control bits 48/49 of a 50-bit memory word are observed only; H selects "
    "bits 23..0 when H=0 and bits 47..24 when H=1.",
    "The selected half-word and the selected store word are captured in two "
    "explicit 24-bit/50-bit DFF latches because v2 has one global mid phase.",
    "Guest vector/status encodings and channel handshakes are project-level "
    "dispatch assumptions derived from the data-only native adapters.",
    "All NAND evaluation is zero-delay topological four-state logic.",
)

UNMODELLED = (
    "32K x 50 physical DFF array with capacitor charge",
    "RAS/CAS electrical timing, refresh interval and pinout",
    "K155/K584/K565/K573 passport data, fan-out, power and routing",
    "opcode-to-ALU-operation decode and ALU-result writeback selection",
    "guest instruction execution, OS handlers and host callbacks",
    "block I/O media, interrupt acknowledge and checkpoint S7 comparison",
)


def _prefix_child(spec: SliceSpec, prefix: str):
    """Rename one child slice so several can share one exporter namespace."""
    circuits = tuple((f"{prefix}{name}", circuit) for name, circuit in spec.circuits)
    child_circuits = {name for name, _ in spec.circuits}
    dff_map = {}
    for record in spec.dff:
        dff_map[record["q"]] = f"{prefix}{record['q']}"
        dff_map[record["d"]] = f"{prefix}{record['d']}"

    def rename(endpoint: str) -> str:
        if "." in endpoint:
            circuit_name, port = endpoint.split(".", 1)
            if circuit_name in child_circuits:
                return f"{prefix}{circuit_name}.{port}"
        if endpoint in dff_map:
            return dff_map[endpoint]
        raise ValueError(f"Cannot rename endpoint {endpoint!r} with prefix {prefix!r}")

    links = tuple((kind, rename(source), rename(target))
                  for kind, source, target in spec.links)
    dff = []
    for record in spec.dff:
        clone = dict(record)
        clone["name"] = f"{prefix}{record['name']}"
        clone["q"] = rename(record["q"])
        clone["d"] = rename(record["d"])
        for field in ("load", "hold", "clear"):
            clone[field] = rename(record[field])
        dff.append(clone)
    external = tuple(rename(name) for name in spec.external_inputs)
    return circuits, links, tuple(dff), external


def _trailing_index(name: str) -> int:
    index = len(name) - 1
    while index >= 0 and name[index].isdigit():
        index -= 1
    tail = name[index + 1:]
    return int(tail) if tail.isdigit() else 0


def composite_input_level(name: str, step: int) -> Logic:
    """Name-based deterministic driver for unlinked composite ports.

    The C# ``GateMachine.CompositeInput`` mirrors this function byte for byte,
    including the SHA-256 digest used for unnamed bits.
    """
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    if name.endswith(".clear"):
        return Logic.ZERO
    if ".load" in name or name.endswith((".valid", ".install", ".start")):
        return Logic.ONE
    if name.endswith(".ready"):
        return Logic.ZERO if step % 4 == 0 else Logic.ONE
    if name.endswith(".write"):
        return Logic.ZERO if step % 3 == 0 else Logic.ONE
    if ".rz" in name:
        return Logic.ONE if (step // 4 + _trailing_index(name)) % 7 == 0 else Logic.ZERO
    if name.endswith(".branch"):
        return Logic.ONE if step % 5 == 3 else Logic.ZERO
    digest = sha256(f"{step}:{name}".encode("utf-8")).digest()[0]
    return Logic.ONE if digest & 1 else Logic.ZERO


def composite_inputs(step: int, spec: SliceSpec) -> dict:
    """Drive every root-level external port of the composite."""
    return {name: composite_input_level(name, step)
            for name in spec.external_inputs}


def _halfword_glue():
    circuit = Circuit("halfword-mux")
    select = circuit.input("h")
    left = circuit.input_bus("left", 24)
    right = circuit.input_bus("right", 24)
    for index in range(24):
        # mux2(select, a, b) selects b when select=1, so H=1 takes bits 47..24.
        circuit.output(f"w{index}", mux2(circuit, select, right[index], left[index]))
    return circuit


def _store_glue():
    circuit = Circuit("store-mux")
    select = circuit.input("sel")
    register = circuit.input_bus("reg", 50)
    alu = circuit.input_bus("alu", 50)
    for index in range(50):
        circuit.output(f"d{index}", mux2(circuit, select, register[index], alu[index]))
    return circuit


def build_composite_slice() -> SliceSpec:
    """Join all gate-level blocks without changing any child's storage owner."""
    from gate_alu52 import build_alu52_slice
    from gate_dram_control import build_dram_control_slice
    from gate_guest_io import build_guest_io_slice
    from gate_microsequence import build_microsequence_slice

    children = (
        ("fd_", build_fetch_decode_slice()),
        ("arch_", build_arch_address_slice()),
        ("mem_", build_memory_slice()),
        ("rf_", build_register_file_slice()),
        ("us_", build_microsequence_slice()),
        ("alu_", build_alu52_slice()),
        ("dram_", build_dram_control_slice()),
        ("guest_", build_guest_io_slice()),
    )
    front_circuits: list = []
    back_circuits: list = []
    child_links: list = []
    root_links: list = []
    dff: list = []
    external: list = []

    for prefix, child in children:
        child_circuits, prefixed_links, child_dff, child_external = _prefix_child(child, prefix)
        if prefix == "rf_":
            # The standalone slice re-asserts io.addr onto write_decode.a in a
            # mid link and also exposes write_decode.a as an external port.
            # The composite drives that port directly from the decode latch,
            # so the duplicate mid link must be removed here only.
            owned = {f"rf_write_decode.a{bit}" for bit in range(3)}
            prefixed_links = tuple(link for link in prefixed_links if link[2] not in owned)
        # The v2 runner evaluates only global block 0 before the single mid
        # phase.  Every child's own block 0 must therefore come first; its
        # mid links can then see those outputs before any later child block.
        front_circuits.append(child_circuits[0])
        back_circuits.extend(child_circuits[1:])
        child_links.extend(prefixed_links)
        dff.extend(child_dff)
        external.extend(child_external)

    halfword = _halfword_glue()
    store = _store_glue()
    root = Circuit("root")
    root.input("clear")
    circuits = front_circuits + back_circuits + [
        ("halfword", halfword), ("store", store), ("root", root),
    ]
    external.append("root.clear")

    def add_link(kind: str, source: str, target: str) -> None:
        # Cross-block links must be applied before a child's own links.  Many
        # child circuits consume their own ``io.*`` ports as link sources, so
        # a stale synthetic driver would otherwise be latched before the real
        # inter-block source overwrites that port.
        root_links.append((kind, source, target))

    def add_latch(prefix: str, width: int, source) -> None:
        """Capture a glue output after all blocks; expose Q on the next edge."""
        for bit in range(width):
            name = f"{prefix}{bit}"
            d = f"d{name}"
            add_link("post", source(bit), d)
            dff.append({
                "name": name, "d": d, "q": name,
                "load": "root.$one", "hold": "root.$zero", "clear": "root.clear",
                "initial": 0,
            })

    # Explicit reset fan-out: clear dominates every child's load/hold.
    for clear_port in (
        "fd_control.clear", "arch_io.clear", "mem_io.clear", "rf_io.clear",
        "us_io.clear", "alu_io.clear", "dram_io.clear", "guest_io.clear",
    ):
        add_link("pre", "root.clear", clear_port)

    # Fetch/decode: branch uses the latched long/EA state, and the instruction
    # half-word arrives from the explicit half-word latch on the next edge.
    add_link("pre", "fd_long", "fd_kh.branch")
    for bit in range(15):
        add_link("pre", f"fd_ea{bit}", f"fd_kh.branch_addr{bit}")
    for bit in range(24):
        add_link("pre", f"hw{bit}", f"fd_fetch_input.w{bit}")
    add_link("pre", "us_rpk", "fd_control.load")

    # Architectural address path: the decoded base address/register field enter
    # the arch slice, whose EA latch is captured by RPK.  M1..M15, C and ApplyC
    # are read from that slice's own DFFs through its internal pre links; no
    # synthetic input can override them.  Register write strobes are held here;
    # the standalone slice tests their capture contract.
    for bit in range(15):
        add_link("pre", f"fd_ea{bit}", f"arch_io.addr{bit}")
    for bit in range(4):
        add_link("pre", f"fd_reg{bit}", f"arch_io.reg{bit}")
    for load_port in ("load_a", "load_y", "load_r", "load_c", "load_applyc",
                      "load_m"):
        add_link("pre", "root.$zero", f"arch_io.{load_port}")
    add_link("pre", "us_rpk", "arch_io.load_ea")

    # The effective address, not the raw decoded field, drives both the logical
    # memory and DRAM FSM.  A is the canonical store/BRZ data source for the
    # diagnostic atx boundary; ALU-result selection remains unmodelled.
    for bit in range(15):
        add_link("pre", f"arch_ea{bit}", f"mem_io.a{bit}")
        add_link("pre", f"arch_ea{bit}", f"dram_io.addr{bit}")
    for bit in range(48):
        add_link("pre", f"arch_a{bit}", f"mem_io.d{bit}")
        add_link("pre", f"arch_a{bit}", f"rf_io.data{bit}")
    for bit in (48, 49):
        add_link("pre", "root.$zero", f"mem_io.d{bit}")
        add_link("pre", "root.$zero", f"rf_io.data{bit}")
    for bit in range(50):
        add_link("pre", f"mem_dout{bit}", f"dram_io.data{bit}")
        add_link("pre", f"rf_dout{bit}", f"store.reg{bit}")
        add_link("pre", f"alu_r{bit}", f"store.alu{bit}")
    add_link("pre", "us_izop", "mem_io.write")
    add_link("pre", "us_rpk", "mem_io.load_addr")
    add_link("pre", "us_izop", "store.sel")

    # Register file: decode selects the BRZ address; the gate-owned A register
    # is the diagnostic write data and RETIRE is the write strobe.  Selecting an
    # ALU result here is still unmodelled.
    for bit in range(3):
        add_link("pre", f"fd_reg{bit}", f"rf_io.addr{bit}")
        add_link("pre", f"fd_reg{bit}", f"rf_write_decode.a{bit}")
    add_link("pre", "us_retire", "rf_io.write")

    # Microsequence: opcode and issue faults/held completion come from the
    # fetched instruction and the guest/DRAM status latches.
    for bit in range(7):
        add_link("pre", f"fd_op{bit}", f"us_io.opcode{bit}")
        add_link("pre", f"fd_op{bit}", f"guest_io.extracode{bit}")
    add_link("pre", "guest_unsupported", "us_io.fault")
    add_link("pre", "guest_busy", "us_io.completion_held")
    add_link("pre", "root.clear", "us_io.general_clear")

    # ALU: BRZ and the memory word are the two 52-bit operands; the upper two
    # bits are explicit zeroes.  SPOP starts and loads the result latch.
    for bit in range(50):
        add_link("pre", f"rf_dout{bit}", f"alu_io.a{bit}")
        add_link("pre", f"mem_dout{bit}", f"alu_io.b{bit}")
    for bit in (50, 51):
        add_link("pre", "root.$zero", f"alu_io.a{bit}")
        add_link("pre", "root.$zero", f"alu_io.b{bit}")
    for bit in range(3):
        add_link("pre", f"fd_op{bit}", f"alu_io.op{bit}")
    add_link("pre", "root.$zero", "alu_io.carry_in")
    add_link("pre", "us_spop", "alu_io.load")
    add_link("pre", "us_spop", "alu_io.start")

    # DRAM control: the same EA/data drive the controller, and marked status
    # latches stand in for CPU/DMA/refresh requests.
    add_link("pre", "us_izop", "dram_io.we")
    add_link("pre", "us_busy", "dram_io.cpu_req")
    add_link("pre", "guest_irq", "dram_io.dma_req")
    add_link("pre", "dram_refresh7", "dram_io.refresh_req")
    add_link("pre", "us_rpk", "dram_io.load")

    # Guest I/O: opcode and memory word are only captured as command/vector
    # state.  No guest mathematics or host callback is performed here.
    for bit in range(48):
        add_link("pre", f"mem_dout{bit}", f"guest_io.command{bit}")
        add_link("pre", f"mem_dout{bit}", f"guest_io.vector{bit}")

    # Post-phase glue: selected half-word and selected store word become
    # pipeline latches so every consumer sees them as stable DFF Q next edge.
    add_link("pre", "fd_h", "halfword.h")
    for bit in range(24):
        add_link("pre", f"mem_dout{bit}", f"halfword.right{bit}")
        add_link("pre", f"mem_dout{bit + 24}", f"halfword.left{bit}")
    add_latch("hw", 24, lambda bit: f"halfword.w{bit}")
    add_latch("st", 50, lambda bit: f"store.d{bit}")

    # Keep every child port in the external list.  Several child circuits use
    # their own input ports as link *sources* (for example mem_io.a0 feeding
    # the mapping NANDs); the Python evaluator needs a level for those ports
    # before pre links can re-drive them from another block.  The C# runner
    # mirrors this and applies links after the driver, so link-driven ports are
    # still governed by the explicit inter-block wires.
    width = len(dff)
    return SliceSpec(
        width=width,
        circuits=tuple(circuits),
        links=tuple(root_links + child_links),
        dff=tuple(dff),
        external_inputs=tuple(external),
        kind=SLICE_KIND,
        front_blocks=len(children),
    )


def composite_reference(spec: SliceSpec, inputs: dict, q=None) -> tuple:
    """One edge of the composite through the shared link-phase evaluator."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    if q is None:
        initial = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}
        q = tuple(initial[record["initial"]] for record in spec.dff)
    return _evaluate_linked(spec, spec.circuit_map(), inputs, q)
