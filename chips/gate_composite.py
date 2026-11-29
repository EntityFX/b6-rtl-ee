"""Large-block composite gate machine (logical, not electrical).

This module joins the isolated v2 slices into one acyclic NAND graph with
explicit DFF ownership and explicit inter-block links.  Every child keeps its
own storage owner: fetch/decode owns K/H/W/opcode and the decoded address field,
the arch slice owns A/Y/R/C/ApplyC/M1..M15 and the effective-address latch, the
memory window owns RP/RZ/address/data, the register-file slice owns BRZ, and the
control, ALU and DRAM-control slices own their own state.  Device controllers and
guest I/O are deliberately outside this CPU NetList.  Cross-block wires are
links, never Python calls and never a second executor.

Two small pipeline latches are added because the v2 runner has a single
block-0/mid/block-N phase order: a half-word selected from memory and a store
word selected between BRZ and the ALU are captured after all child blocks and
presented to fetch/decode and memory on the next edge.  This is an explicit
project assumption, not a hidden Python register.

The missing parts of the historical control store and DRAM geometry are
explicit project assumptions.  They are collected in ``ASSUMPTIONS`` and must
not be presented as passport data.  There are no gate delays, pin/polarity
tables, BOM qualified parts, device models or guest execution here; devices and
their wiring remain software/host-side.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cpu_internal_netlist import (  # noqa: E402
    MEMORY_SELECT_BITS, MEMORY_WORD_BITS, MEMORY_WORDS,
    SliceSpec, _evaluate_linked, build_fetch_decode_slice, build_memory_slice,
)
from decode_block import build_decode_circuit  # noqa: E402
from decoder import all_opcodes  # noqa: E402
from gate_address_bridge import build_address_bridge_slice  # noqa: E402
from gate_arch_address import build_arch_address_slice  # noqa: E402
from gate_full_execution import (  # noqa: E402
    build_arith_glue, build_branch_glue, build_exp_glue, build_extracode_glue,
    build_halt_glue, build_m_write_glue, build_mem_addr_glue,
    build_muldiv_glue, build_source_glue,
)
from gate_register_file import build_register_file_slice  # noqa: E402
from netlist import Circuit, Logic, and2, mux2, not1, or2  # noqa: E402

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
    "explicit 24-bit/50-bit DFF latches; ALU results cross the v3 early phase "
    "before the single global mid phase reaches arch_io.",
    "All 80 project opcodes are recognised by a gate-owned support network. "
    "Logical, index, control and memory-transfer cases drive A/Y/R/M writeback, "
    "branch capture, memory addressing and stack adjustment through explicit "
    "NAND selection networks. Arithmetic/exponent and multiplicative cases use "
    "separate alu_* NAND blocks; extracodes form M14 and a supervisor vector "
    "request; only privileged cases assert a gate trap in mathematical mode.",
    "Branch decisions are latched on RETIRE and cleared on the next RPK, so "
    "K/H consumes exactly one pulse.  A vjm-style PC write uses the current "
    "15-bit K latch because the historical full PC recovery is not rebuilt.",
    "The composite operand block selects ALU B from the eight memory-word "
    "DFFs through a NAND 8:1 mux driven by the low bits of the latched "
    "physical address.  A gate-owned phase-select network captures the live "
    "fetch word, its contract decode and the operand address on the raw RPK "
    "strobe; ``root.phase_fetch=0`` keeps the seeded command testbench stable.",
    "The gate scope is the processor only.  Device controllers, guest channels, "
    "media, interrupt handlers and their wiring remain software/host-side as in "
    "the current toolchain; they are not part of this NetList.",
    "All NAND evaluation is zero-delay topological four-state logic.",
)

UNMODELLED = (
    "32K x 50 physical DFF array with capacitor charge",
    "RAS/CAS electrical timing, refresh interval and pinout",
    "KR1554/K584/K565/K573 passport data, fan-out, power and routing",
    "sequential optimized multiply/divide and final chip-level timing",
    "guest extracode handlers, media and interrupt vector return",
    "full 32K x 50 memory with RAS/CAS, refresh and arbitration",
    "guest OS boot, printer output and checkpoint S7 comparison",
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
    if name.endswith(".privileged"):
        # Mathematical mode is the default diagnostic testbench state.  A
        # supervisor-mode owner is not part of this slice yet.
        return Logic.ZERO
    if name == "root.phase_fetch":
        # Command testbenches seed their own half-word; only the fixture
        # acceptance path enables the live fetch/decode phase explicitly.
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
        # H=0 selects bits 47..24, H=1 selects bits 23..0.
        circuit.output(f"w{index}", mux2(circuit, select, left[index], right[index]))
    return circuit


def _store_glue():
    circuit = Circuit("store-mux")
    select = circuit.input("sel")
    register = circuit.input_bus("reg", 50)
    alu = circuit.input_bus("alu", 50)
    for index in range(50):
        circuit.output(f"d{index}", mux2(circuit, select, register[index], alu[index]))
    return circuit


def _retire_glue():
    """Gate the latched writeback controls with the retiring strobe."""
    circuit = Circuit("retire-gate")
    retire = circuit.input("retire")
    valid = circuit.input("valid")
    for name in ("write_a", "write_y", "write_r"):
        control = circuit.input(name)
        circuit.output(f"load_{name[6:]}",
                       and2(circuit, retire, and2(circuit, valid, control)))
    return circuit


def _store_control_glue():
    """Permit the IZOP memory write only for a decoded store opcode."""
    circuit = Circuit("store-control")
    izop = circuit.input("izop")
    permit = circuit.input("write_mem")
    circuit.output("write", and2(circuit, izop, permit))
    return circuit


def _phase_select_glue():
    """Gate-owned fetch/decode/address phase selection.

    The command path keeps the original child semantics: W is captured from the
    seeded half-word input, the decode latches follow the held W, and the
    operand address follows the execution block's own effective address.  The
    fixture path decodes the live ``fetch_data`` word in this phase and follows
    GatePhaseContract's field extraction.  ``root.phase_fetch`` is the only
    selector, so no host code computes decode or addresses for the gate CPU.
    """
    circuit = Circuit("phase-select")
    enable = circuit.input("enable")
    h = circuit.input("h")
    branch = circuit.input("branch")
    fetch = circuit.input_bus("fetch", 48)
    held_w = circuit.input_bus("held_w", 24)
    seed_w = circuit.input_bus("seed_w", 24)
    seed_mem_addr = circuit.input_bus("seed_mem_addr", 15)

    # The K/H child computes next_h as branch ? 0 : !h.  Reproducing that
    # NAND verdict here lets the freshly fetched half-word be decoded in the
    # same phase in which fd_h is captured, without a second executor.
    branch_bar = not1(circuit, branch)
    h_next = mux2(circuit, branch, not1(circuit, h), circuit.zero,
                  select_bar=branch_bar)
    # H=0 selects bits 47..24; H=1 selects bits 23..0.
    fresh_w = tuple(mux2(circuit, h_next, fetch[bit + 24], fetch[bit])
                    for bit in range(24))

    def decoded_opcode(word):
        is_long = word[19]
        return tuple(
            mux2(circuit, is_long, word[12 + bit], word[15 + bit])
            for bit in range(4)
        ) + tuple(
            mux2(circuit, is_long, word[16 + bit], circuit.zero)
            for bit in range(2)
        ) + (mux2(circuit, is_long, circuit.zero, circuit.one),)

    def decoded_long_ea(word):
        is_long = word[19]
        return word[:12] + tuple(
            mux2(circuit, is_long, word[18], word[12 + bit])
            for bit in range(3)
        )

    # The live operand window follows GatePhaseContract: bits 0..11 plus the
    # bit-18 extension, for both short and long words.  The command path keeps
    # decode_block's long form with bits 12..14.
    contract_ea = tuple(fresh_w[:12]) + (fresh_w[18], fresh_w[18], fresh_w[18])
    select = lambda held, fresh: mux2(circuit, enable, held, fresh)
    circuit.output_bus("w", tuple(select(seeded, fresh)
                                  for seeded, fresh in zip(seed_w, fresh_w)))
    circuit.output_bus("op", tuple(select(held, fresh)
                                   for held, fresh in zip(decoded_opcode(held_w),
                                                          decoded_opcode(fresh_w))))
    circuit.output_bus("ea", tuple(select(held, fresh)
                                   for held, fresh in zip(decoded_long_ea(held_w),
                                                          contract_ea)))
    circuit.output_bus("reg", tuple(select(held, fresh)
                                    for held, fresh in zip(held_w[20:24],
                                                           fresh_w[20:24])))
    circuit.output("long", select(held_w[19], fresh_w[19]))
    circuit.output_bus("mem_addr", tuple(select(seeded, fresh)
                                         for seeded, fresh in zip(seed_mem_addr,
                                                                  contract_ea)))
    return circuit


def _strobe_select_glue():
    """Select the RPK capture strobe for the live fetch/decode phase.

    The standalone command testbenches seed their own half-word and expect the
    latched ``us_rpk`` Q to drive capture.  The fixture-acceptance path needs the
    raw combinational RPK verdict from the current stage Q, because the DFF Q
    would otherwise arrive one edge after the fetch word and effective address
    are valid.  Both strobes are gate-owned; only ``root.phase_fetch`` selects
    between them, so no host code computes a strobe or a decode.
    """
    circuit = Circuit("strobe-select")
    enable = circuit.input("enable")
    latched = circuit.input("latched_rpk")
    stage0 = circuit.input("stage0")
    stage1 = circuit.input("stage1")
    general_clear = circuit.input("general_clear")
    fault = circuit.input("fault")
    completion_held = circuit.input("completion_held")

    idle = and2(circuit, not1(circuit, stage0), not1(circuit, stage1))
    hold = or2(circuit, fault, completion_held)
    raw = and2(circuit,
               and2(circuit, not1(circuit, general_clear), idle),
               not1(circuit, hold))
    circuit.output("capture_rpk", mux2(circuit, enable, latched, raw))
    return circuit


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


def _opcode_hit(circuit: Circuit, op, name: str):
    """NAND minterm for one mnemonic from the single opcode registry."""
    names = all_opcodes()
    if name not in names:
        raise KeyError(f"Unknown opcode mnemonic: {name}")
    code = names.index(name)
    literals = tuple(op[bit] if (code >> bit) & 1 else not1(circuit, op[bit])
                     for bit in range(7))
    return _and_tree(circuit, literals)


def _opcode_support_glue():
    """Explicit NAND verdict for all 80 project opcodes.

    This reads the captured ``fd_op`` latch, not the front decode that drives
    the timing-sensitive ALU/write controls.  Recognition of an opcode is not
    a claim of full execution: the separate halt glue asserts ``trap`` for the
    intentionally unmapped complex/arithmetic/guest cases.
    """
    circuit = Circuit("opcode-support")
    op = circuit.input_bus("op", 7)
    names = tuple(all_opcodes())
    matches = [_opcode_hit(circuit, op, name) for name in names]
    supported = _or_tree(circuit, matches)
    circuit.output("supported", supported)
    circuit.output("unsupported", not1(circuit, supported))
    circuit.output("vtm", _opcode_hit(circuit, op, "vtm"))
    return circuit


def _m_write_glue():
    """Gate-owned M[reg] writeback for vtm.

    Reads the captured fd_op/fd_reg/fd_ea latches and the architectural M DFFs.
    Only the selected M1..M15 receives the decoded address at RETIRE; M0 is a
    wired zero with no DFF, so a reg=0 hit deliberately asserts no load.  The
    non-selected M inputs reproduce their own Q, which makes the shared load
    strobe safe for the whole bank.  No ISA executor or Python register write
    participates in the data path.
    """
    circuit = Circuit("m-write")
    op = circuit.input_bus("op", 7)
    reg = circuit.input_bus("reg", 4)
    addr = circuit.input_bus("addr", 15)
    retire = circuit.input("retire")
    old_m = [circuit.input_bus(f"m{index}b", 15)
             for index in range(1, 16)]

    vtm = _opcode_hit(circuit, op, "vtm")
    reg_bar = tuple(not1(circuit, wire) for wire in reg)
    hits = {}
    for index in range(1, 16):
        literals = tuple(reg[bit] if (index >> bit) & 1 else reg_bar[bit]
                         for bit in range(4))
        hits[index] = and2(circuit, vtm, _and_tree(circuit, literals))
    circuit.output("load", and2(circuit, retire, _or_tree(circuit, hits.values())))

    for index in range(1, 16):
        select_bar = not1(circuit, hits[index])
        for bit in range(15):
            circuit.output(f"w_m{index}b{bit}",
                           mux2(circuit, hits[index], old_m[index - 1][bit],
                                addr[bit], select_bar=select_bar))
    return circuit


def build_composite_slice() -> SliceSpec:
    """Join all gate-level blocks without changing any child's storage owner."""
    from gate_alu52 import build_alu52_slice, build_composite_operand_circuit
    from gate_dram_control import build_dram_control_slice
    from gate_microsequence import build_microsequence_slice
    from gate_opcode_control import build_opcode_control_circuit

    children = (
        ("fd_", build_fetch_decode_slice()),
        ("arch_", build_arch_address_slice()),
        ("mem_", build_memory_slice()),
        ("rf_", build_register_file_slice()),
        ("us_", build_microsequence_slice()),
        ("alu_", build_alu52_slice()),
        ("dram_", build_dram_control_slice()),
        # Device controllers and guest I/O stay outside the gate CPU.  The
        # standalone gate_guest_io slice remains a diagnostic data-only model;
        # it is not part of the processor NetList.
    )
    front_circuits: list = []
    back_circuits: list = []
    child_links: list = []
    root_links: list = []
    dff: list = []
    external: list = []

    for prefix, child in children:
        child_circuits, prefixed_links, child_dff, child_external = _prefix_child(child, prefix)
        if prefix == "fd_":
            # Phase-select owns these D wires.  Removing the child post links
            # avoids a second driver; the replacement links are root post links
            # driven by the phase-select NAND network below.
            owned = ({f"fd_dw{bit}" for bit in range(24)}
                     | {f"fd_dop{bit}" for bit in range(7)}
                     | {f"fd_dea{bit}" for bit in range(15)}
                     | {f"fd_dreg{bit}" for bit in range(4)}
                     | {"fd_dlong"})
            prefixed_links = tuple(link for link in prefixed_links
                                   if link[2] not in owned)
        if prefix == "rf_":
            # The standalone slice re-asserts io.addr onto write_decode.a in a
            # mid link and also exposes write_decode.a as an external port.
            # The composite drives that port directly from the decode latch,
            # so the duplicate mid link must be removed here only.
            owned = {f"rf_write_decode.a{bit}" for bit in range(3)}
            prefixed_links = tuple(link for link in prefixed_links if link[2] not in owned)
        if prefix == "alu_":
            # The standalone operand block takes an external 52-bit B.  In the
            # composite the eight memory-word DFFs and the latched physical
            # address are the real operands, so the front block is replaced by
            # one with the 8:1 mux fused into it.  The A/B latch Q links are
            # stale owners and must be removed: A is driven from arch_a, B is
            # built inside the operand block, and the B latch is only observed.
            child_circuits = tuple(
                (name, build_composite_operand_circuit())
                if name == "alu_operand" else (name, circuit)
                for name, circuit in child_circuits
            )
            owned = ({
                f"alu_operand.a{bit}" for bit in range(52)
            } | {
                f"alu_operand.b{bit}" for bit in range(52)
            })
            prefixed_links = tuple(link for link in prefixed_links if link[2] not in owned)
        if prefix == "mem_":
            # The gated store permit is re-driven in the mid phase as soon as
            # the decoded control is stable; the child's own pre link would
            # otherwise be a second driver of the same NAND decoder input.
            prefixed_links = tuple(
                link for link in prefixed_links
                if link[2] != "mem_word_select.write"
            )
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
    # The opcode-control network reads the same half-word decode as the fetch
    # slice, but as a front block so its result is available in the mid phase.
    # The fetch slice's own `fd_decode` is a back block; a mid link could not
    # read it until after the decoder below had already been evaluated.
    opdecode = build_decode_circuit()
    phase_select = _phase_select_glue()
    strobe_select = _strobe_select_glue()
    back_circuits.extend((("phase_select", phase_select),
                          ("strobe_select", strobe_select)))
    store_control = _store_control_glue()
    arith_glue = build_arith_glue()
    exp_glue = build_exp_glue()
    muldiv_glue = build_muldiv_glue()
    extracode_glue = build_extracode_glue()
    # ALU-owned NAND datapaths are evaluated before the early link phase; the
    # writeback glue is evaluated immediately after it.  This is a real block
    # boundary, not just a rename of gates inside execution_source.
    front_circuits.extend((("opdecode", opdecode),
                           ("store_control", store_control),
                           ("alu_arith", arith_glue),
                           ("alu_exp", exp_glue),
                           ("alu_muldiv", muldiv_glue),
                           ("extracode_control", extracode_glue)))
    early_blocks = len(front_circuits)
    source_glue = build_source_glue()
    m_write = build_m_write_glue()
    mem_addr = build_mem_addr_glue()
    branch_glue = build_branch_glue()
    halt_glue = build_halt_glue()
    op_support = _opcode_support_glue()
    decoder = build_opcode_control_circuit()
    retire = _retire_glue()
    root = Circuit("root")
    root.input("clear")
    root.input("privileged")
    root.input("phase_fetch")
    root.input_bus("fetch_data", 48)
    front_circuits.extend((("execution_source", source_glue),
                           ("execution_m_write", m_write),
                           ("execution_mem_addr", mem_addr),
                           ("execution_branch", branch_glue),
                           ("execution_halt", halt_glue)))
    circuits = front_circuits + back_circuits + [
        ("decoder", decoder), ("retire", retire), ("op_support", op_support),
        ("halfword", halfword), ("store", store), ("root", root),
    ]
    external.append("root.clear")
    external.append("root.privileged")
    external.append("root.phase_fetch")
    external.extend(f"root.fetch_data{bit}" for bit in range(48))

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

    def add_decode_latch(name: str, source: str) -> None:
        """Capture one decoded control bit on the raw RPK micro strobe.

        Raw ``us_microfront.rpk`` is used, not the ``us_rpk`` DFF: the fetched
        W/DFF decode is only visible after the front phase, while the strobe DFF
        itself is one edge late.  Latching on the raw strobe makes the decoded
        operation available for the SPOP edge.
        """
        d = f"d{name}"
        add_link("post", source, d)
        dff.append({
            "name": name, "d": d, "q": name,
            "load": "us_microfront.rpk", "hold": "root.$zero",
            "clear": "root.clear", "initial": 0,
        })

    def add_captured(name: str, source: str, load: str,
                     clear: str = "root.clear", initial: int = 0) -> None:
        """Capture one explicit gate verdict on a named strobe."""
        d = f"d{name}"
        add_link("post", source, d)
        dff.append({
            "name": name, "d": d, "q": name,
            "load": load, "hold": "root.$zero", "clear": clear,
            "initial": initial,
        })

    # Explicit reset fan-out: clear dominates every child's load/hold.
    for clear_port in (
        "fd_control.clear", "arch_io.clear", "mem_io.clear", "rf_io.clear",
        "us_io.clear", "alu_io.clear", "dram_io.clear",
    ):
        add_link("pre", "root.clear", clear_port)

    # Fetch/decode: the branch decision is a gate-owned latch.  It is captured
    # on RETIRE and cleared on the next RPK, so K/H consumes one pulse only.
    # Before the first trap-free branch the latch stays zero and long opcodes
    # such as vtm advance sequentially instead of jumping to their address.
    add_captured("gate_branch", "execution_branch.take", "us_retire",
                 clear="us_rpk")
    for bit in range(15):
        add_captured(f"gate_branch_addr{bit}",
                     f"execution_branch.branch_addr{bit}", "us_retire")
        add_link("pre", f"gate_branch_addr{bit}", f"fd_kh.branch_addr{bit}")
    add_link("pre", "gate_branch", "fd_kh.branch")
    for bit in range(24):
        add_link("pre", f"hw{bit}", f"fd_fetch_input.w{bit}")
    # Capture uses the phase-selected RPK verdict: latched Q for seeded command
    # testbenches, raw stage-Q verdict for the live fixture phase.  The post link
    # overrides the DFF load endpoint after the back blocks have evaluated.
    add_link("post", "strobe_select.capture_rpk", "fd_control.load")

    # Gate-owned phase selection: the live fetch word and its contract decode
    # are captured in the same edge as K/H.  With the enable low the original
    # child sources are restored: W from the seeded input, decode from held W,
    # and the operand address from the execution block's effective address.
    add_link("pre", "root.phase_fetch", "phase_select.enable")
    add_link("pre", "fd_h", "phase_select.h")
    add_link("pre", "fd_kh.branch", "phase_select.branch")
    for bit in range(48):
        add_link("pre", f"root.fetch_data{bit}", f"phase_select.fetch{bit}")
    for bit in range(24):
        add_link("pre", f"fd_w{bit}", f"phase_select.held_w{bit}")
        add_link("pre", f"fd_fetch_input.w{bit}", f"phase_select.seed_w{bit}")
        add_link("post", f"phase_select.w{bit}", f"fd_dw{bit}")
    for bit in range(7):
        add_link("post", f"phase_select.op{bit}", f"fd_dop{bit}")
    for bit in range(15):
        add_link("post", f"phase_select.ea{bit}", f"fd_dea{bit}")
        add_link("mid", f"execution_mem_addr.mem_addr{bit}",
                 f"phase_select.seed_mem_addr{bit}")
    for bit in range(4):
        add_link("post", f"phase_select.reg{bit}", f"fd_dreg{bit}")
    add_link("post", "phase_select.long", "fd_dlong")

    # Architectural address path: the decoded base address/register field enter
    # the arch slice, whose EA latch is captured by RPK.  M1..M15, C and ApplyC
    # are read from that slice's own DFFs through its internal pre links; no
    # synthetic input can override them.  A/Y/R/M write data and strobes come
    # from gate-owned latches below; C/ApplyC write strobes stay held.
    for bit in range(15):
        add_link("pre", f"fd_ea{bit}", f"arch_io.addr{bit}")
    for bit in range(4):
        add_link("pre", f"fd_reg{bit}", f"arch_io.reg{bit}")
    for load_port in ("load_c", "load_applyc"):
        add_link("pre", "root.$zero", f"arch_io.{load_port}")
    add_link("post", "strobe_select.capture_rpk", "arch_io.load_ea")

    # Full execution glue: every selector reads the captured fd_op/fd_reg/fd_ea
    # latches and existing architectural/memory DFFs.  The resulting buses are
    # re-driven into the arch/memory ports before those back blocks evaluate.
    for bit in range(7):
        add_link("pre", f"fd_op{bit}", f"execution_source.op{bit}")
        add_link("pre", f"fd_op{bit}", f"execution_m_write.op{bit}")
        add_link("pre", f"fd_op{bit}", f"execution_mem_addr.op{bit}")
        add_link("pre", f"fd_op{bit}", f"execution_branch.op{bit}")
        add_link("pre", f"fd_op{bit}", f"execution_halt.op{bit}")
        add_link("pre", f"fd_op{bit}", f"alu_arith.op{bit}")
        add_link("pre", f"fd_op{bit}", f"alu_exp.op{bit}")
        add_link("pre", f"fd_op{bit}", f"alu_muldiv.op{bit}")
        add_link("pre", f"fd_op{bit}", f"extracode_control.op{bit}")
    for bit in range(4):
        add_link("pre", f"fd_reg{bit}", f"execution_source.reg{bit}")
        add_link("pre", f"fd_reg{bit}", f"execution_m_write.reg{bit}")
        add_link("pre", f"fd_reg{bit}", f"execution_branch.reg{bit}")
        add_link("pre", f"fd_reg{bit}", f"execution_mem_addr.reg{bit}")
        add_link("pre", f"fd_reg{bit}", f"alu_exp.reg{bit}")
        add_link("pre", f"fd_reg{bit}", f"extracode_control.reg{bit}")
    for bit in range(15):
        add_link("pre", f"fd_ea{bit}", f"execution_source.addr{bit}")
        add_link("pre", f"fd_ea{bit}", f"execution_m_write.addr{bit}")
        add_link("pre", f"fd_ea{bit}", f"execution_mem_addr.addr{bit}")
        add_link("pre", f"fd_ea{bit}", f"execution_branch.addr{bit}")
        add_link("pre", f"fd_ea{bit}", f"alu_exp.addr{bit}")
        add_link("pre", f"fd_ea{bit}", f"extracode_control.addr{bit}")
        add_link("pre", f"arch_c{bit}", f"execution_source.c{bit}")
        add_link("pre", f"arch_c{bit}", f"execution_m_write.c{bit}")
        add_link("pre", f"arch_c{bit}", f"execution_mem_addr.c{bit}")
        add_link("pre", f"arch_c{bit}", f"execution_branch.c{bit}")
        add_link("pre", f"arch_c{bit}", f"alu_exp.c{bit}")
        add_link("pre", f"arch_c{bit}", f"extracode_control.c{bit}")
        add_link("pre", f"fd_k{bit}", f"execution_m_write.pc{bit}")
        add_link("pre", f"fd_k{bit}", f"execution_branch.pc{bit}")
        add_link("pre", f"arch_m15b{bit}", f"execution_mem_addr.m15{bit}")
        for index in range(1, 16):
            name = f"m{index}b{bit}"
            add_link("pre", f"arch_{name}", f"execution_source.{name}")
            add_link("pre", f"arch_{name}", f"execution_m_write.{name}")
            add_link("pre", f"arch_{name}", f"execution_mem_addr.{name}")
            add_link("pre", f"arch_{name}", f"execution_branch.{name}")
            add_link("pre", f"arch_{name}", f"alu_exp.{name}")
            add_link("pre", f"arch_{name}", f"extracode_control.{name}")
    for bit in range(48):
        add_link("pre", f"arch_a{bit}", f"execution_source.a{bit}")
        add_link("pre", f"arch_a{bit}", f"execution_m_write.a{bit}")
        add_link("pre", f"arch_a{bit}", f"execution_branch.a{bit}")
        add_link("pre", f"arch_a{bit}", f"alu_arith.a{bit}")
        add_link("pre", f"arch_a{bit}", f"alu_exp.a{bit}")
        add_link("pre", f"arch_a{bit}", f"alu_muldiv.a{bit}")
        add_link("pre", f"alu_r{bit}", f"execution_source.alu{bit}")
        add_link("pre", f"arch_y{bit}", f"execution_source.y{bit}")
        add_link("pre", f"arch_y{bit}", f"alu_arith.y{bit}")
        add_link("pre", f"arch_y{bit}", f"alu_exp.y{bit}")
        add_link("pre", f"arch_y{bit}", f"alu_muldiv.y{bit}")
    for bit in range(6):
        add_link("pre", f"arch_r{bit}", f"execution_source.r{bit}")
        add_link("pre", f"arch_r{bit}", f"execution_branch.r{bit}")
        add_link("pre", f"arch_r{bit}", f"alu_arith.r{bit}")
        add_link("pre", f"arch_r{bit}", f"alu_exp.r{bit}")
        add_link("pre", f"arch_r{bit}", f"alu_muldiv.r{bit}")
    for bit in range(50):
        add_link("pre", f"mem_dout{bit}", f"execution_source.mem{bit}")
        add_link("pre", f"mem_dout{bit}", f"execution_branch.mem{bit}")
        if bit < 48:
            add_link("pre", f"mem_dout{bit}", f"alu_arith.mem{bit}")
            add_link("pre", f"mem_dout{bit}", f"alu_exp.mem{bit}")
            add_link("pre", f"mem_dout{bit}", f"alu_muldiv.mem{bit}")
    add_link("pre", "arch_applyc", "execution_source.applyc")
    add_link("pre", "arch_applyc", "execution_m_write.applyc")
    add_link("pre", "arch_applyc", "execution_mem_addr.applyc")
    add_link("pre", "arch_applyc", "execution_branch.applyc")
    add_link("pre", "arch_applyc", "alu_exp.applyc")
    add_link("pre", "arch_applyc", "extracode_control.applyc")
    add_link("pre", "root.privileged", "extracode_control.privileged")
    add_link("pre", "us_retire", "execution_source.retire")
    add_link("pre", "us_retire", "execution_m_write.retire")

    # ALU results cross the block boundary after the alu_arith/alu_exp gates and
    # before execution_source writeback.  This is the early link phase.
    for bit in range(48):
        add_link("early", f"alu_arith.a_out{bit}",
                 f"execution_source.arith_a{bit}")
        add_link("early", f"alu_arith.y_out{bit}",
                 f"execution_source.arith_y{bit}")
        add_link("early", f"alu_exp.a_out{bit}",
                 f"execution_source.exp_a{bit}")
        add_link("early", f"alu_exp.y_out{bit}",
                 f"execution_source.exp_y{bit}")
        add_link("early", f"alu_muldiv.a_out{bit}",
                 f"execution_source.muldiv_a{bit}")
        add_link("early", f"alu_muldiv.y_out{bit}",
                 f"execution_source.muldiv_y{bit}")
    add_link("early", "extracode_control.m14_write",
             "execution_m_write.extracode_m14_write")
    add_link("early", "extracode_control.trap", "execution_halt.extracode_trap")
    add_link("early", "extracode_control.extracode_request",
             "execution_branch.extracode_request")
    for bit in range(15):
        add_link("early", f"extracode_control.m14{bit}",
                 f"execution_m_write.extracode_m14{bit}")
        add_link("early", f"extracode_control.vector{bit}",
                 f"execution_branch.vector{bit}")

    add_captured("gate_halted", "execution_halt.halt", "us_retire")
    add_captured("gate_trap", "execution_halt.trap", "us_retire")
    add_captured("gate_extracode_request",
                 "extracode_control.extracode_request", "us_retire")

    # Opcode control: the front `opdecode` block decodes the W latch DFFs one
    # edge before `fd_op` is captured.  Its opcode reaches the back `decoder`
    # through a mid link; the raw RPK micro strobe then latches the operation
    # and write controls for SPOP/RETIRE.  A separate explicit NAND support
    # verdict reads the captured fd_op latch, so an observation cannot confuse
    # a stale control strobe with support for the current instruction.
    for bit in range(24):
        add_link("pre", f"fd_w{bit}", f"opdecode.h{bit}")
    for bit in range(7):
        add_link("mid", f"opdecode.op{bit}", f"decoder.op{bit}")
    for bit in range(6):
        add_link("pre", f"arch_r{bit}", f"decoder.r{bit}")
    for bit in range(48):
        add_link("pre", f"arch_a{bit}", f"decoder.a{bit}")
    for bit in range(3):
        add_decode_latch(f"dop{bit}", f"decoder.aluop{bit}")
    add_decode_latch("dvalid", "decoder.valid")
    for bit in range(7):
        add_link("pre", f"fd_op{bit}", f"op_support.op{bit}")
    add_decode_latch("dunsupported", "op_support.unsupported")

    # M, A, Y and R writeback now come from the front execution networks.  The
    # legacy decoder latches remain only for the ALU operation and observation.
    for index in range(1, 16):
        for bit in range(15):
            name = f"m{index}b{bit}"
            add_link("mid", f"execution_m_write.w_{name}", f"arch_io.w_{name}")
    add_link("mid", "execution_m_write.load", "arch_io.load_m")
    for bit in range(48):
        add_link("mid", f"execution_source.w_a{bit}", f"arch_io.w_a{bit}")
        add_link("mid", f"execution_source.w_y{bit}", f"arch_io.w_y{bit}")
    for bit in range(6):
        add_link("mid", f"execution_source.w_r{bit}", f"arch_io.w_r{bit}")
    for name in ("a", "y", "r"):
        add_link("mid", f"execution_source.load_{name}", f"arch_io.load_{name}")

    for bit in range(6):
        add_decode_latch(f"dr{bit}", f"decoder.rmode{bit}")
    for bit in range(48):
        add_decode_latch(f"dy{bit}", f"decoder.wy{bit}")
    for name in ("write_a", "write_y", "write_r", "write_memory"):
        add_decode_latch(f"d{name}", f"decoder.{name}")

    add_link("pre", "us_izop", "store_control.izop")
    add_link("pre", "dwrite_memory", "store_control.write_mem")
    # The memory child's own pre link copies mem_io.write into its NAND word
    # decoder before the mid phase, so the gate must re-drive that circuit
    # input directly as well as the public port.
    add_link("mid", "store_control.write", "mem_io.write")
    add_link("mid", "store_control.write", "mem_word_select.write")

    for source, target in (
        ("us_retire", "retire.retire"),
        ("dvalid", "retire.valid"),
        ("dwrite_a", "retire.write_a"),
        ("dwrite_y", "retire.write_y"),
        ("dwrite_r", "retire.write_r"),
    ):
        add_link("pre", source, target)
    # The retiring strobe still gates the legacy observation glue, but A/Y/R
    # load strobes now come from the front execution-source network.

    # The operand-address latch follows the phase-selected D source: the
    # execution block's own effective address in command mode, or the live
    # contract EA in fixture mode.  Both are captured on the same RPK Q.
    for bit in range(15):
        name = f"gate_mem_addr{bit}"
        d = f"d{name}"
        add_link("post", f"phase_select.mem_addr{bit}", d)
        dff.append({
            "name": name, "d": d, "q": name,
            "load": "strobe_select.capture_rpk", "hold": "root.$zero",
            "clear": "root.clear", "initial": 0,
        })
        add_link("pre", f"gate_mem_addr{bit}", f"mem_io.a{bit}")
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
    add_link("pre", "us_spop", "mem_io.load_addr")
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
    # Device/extracode work is not part of the gate CPU.  The CPU-side issue
    # path is never stalled by a device ready line; unsupported opcodes retire
    # into the explicit gate trap latch instead.
    add_link("pre", "root.$zero", "us_io.fault")
    add_link("pre", "root.$zero", "us_io.completion_held")
    add_link("pre", "root.clear", "us_io.general_clear")

    # Inputs for the gate-owned strobe selector.  These links follow the real
    # microsequence overrides above so the raw verdict sees the same cleared
    # fault/clear lines as the microfront block.
    add_link("pre", "root.phase_fetch", "strobe_select.enable")
    add_link("pre", "us_rpk", "strobe_select.latched_rpk")
    add_link("pre", "us_stage0", "strobe_select.stage0")
    add_link("pre", "us_stage1", "strobe_select.stage1")
    add_link("pre", "us_io.general_clear", "strobe_select.general_clear")
    add_link("pre", "us_io.fault", "strobe_select.fault")
    add_link("pre", "us_io.completion_held", "strobe_select.completion_held")

    # ALU: A comes from arch_a; B is selected inside the front operand block
    # from all eight memory-word DFFs by the low bits of the latched physical
    # address.  The selected raw B is re-driven to the pass-through B latch in
    # the mid phase because alu_io is a back block.  The upper two bits of both
    # operands are explicit zeroes; the latched opcode decoder, not raw opcode
    # bits, selects the operation.
    for bit in range(48):
        add_link("pre", f"arch_a{bit}", f"alu_io.a{bit}")
        add_link("pre", f"arch_a{bit}", f"alu_operand.a{bit}")
    for bit in range(MEMORY_SELECT_BITS):
        add_link("pre", f"mem_phys{bit}", f"alu_operand.sel{bit}")
    for word in range(MEMORY_WORDS):
        for bit in range(MEMORY_WORD_BITS):
            add_link("pre", f"mem_word{word}b{bit}", f"alu_operand.w{word}{bit}")
    for bit in range(MEMORY_WORD_BITS):
        add_link("mid", f"alu_operand.b{bit}", f"alu_io.b{bit}")
    for bit in (48, 49, 50, 51):
        add_link("pre", "root.$zero", f"alu_io.a{bit}")
        add_link("pre", "root.$zero", f"alu_operand.a{bit}")
    for bit in (50, 51):
        add_link("pre", "root.$zero", f"alu_io.b{bit}")
    for bit in range(3):
        add_link("pre", f"dop{bit}", f"alu_io.op{bit}")
    add_link("pre", "root.$zero", "alu_io.carry_in")
    add_link("pre", "us_spop", "alu_io.load")
    add_link("pre", "us_spop", "alu_io.start")

    # DRAM control: the same EA/data drive the controller, and marked status
    # latches stand in for CPU/DMA/refresh requests.
    add_link("pre", "us_izop", "dram_io.we")
    add_link("pre", "us_busy", "dram_io.cpu_req")
    add_link("pre", "root.$zero", "dram_io.dma_req")
    add_link("pre", "dram_refresh7", "dram_io.refresh_req")
    add_link("pre", "us_rpk", "dram_io.load")

    # Post-phase glue: selected half-word and selected store word become
    # pipeline latches so every consumer sees them as stable DFF Q next edge.
    add_link("pre", "fd_h", "halfword.h")
    for bit in range(24):
        add_link("pre", f"root.fetch_data{bit}", f"halfword.right{bit}")
        add_link("pre", f"root.fetch_data{bit + 24}", f"halfword.left{bit}")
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
        front_blocks=len(front_circuits),
        early_blocks=early_blocks,
    )


def composite_reference(spec: SliceSpec, inputs: dict, q=None) -> tuple:
    """One edge of the composite through the shared link-phase evaluator."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    if q is None:
        initial = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}
        q = tuple(initial[record["initial"]] for record in spec.dff)
    return _evaluate_linked(spec, spec.circuit_map(), inputs, q)
