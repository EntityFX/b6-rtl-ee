"""Gate-level architectural registers and effective-address path.

This slice is the first gate owner of the BESM-6 architectural registers that
feed address modification.  All state is held only by the 358 DFF records:

* A/Y: 48 bits each;
* R: 6 bits;
* C (the canonical cell for the C/M16 alias): 15 bits;
* ApplyC: 1 bit;
* M1..M15: 15 bits each; M0 is wired zero and has no storage;
* EA latch: 15 bits.

The combinational graph is explicit and acyclic NAND logic:

* ``modifier`` (block 0) is a 16:1 NAND mux over M0..M15 selected by the
  4-bit register field; M0 is ``circuit.zero``.
* ``address`` (block 1) is the existing ``build_address_circuit`` network for
  ``(addr + M[reg] + (ApplyC ? C : 0)) mod 2**15``.  Its final carry is
  dropped, which is the architectural 15-bit wrap.
* ``io`` (block 2) declares external write/control ports.  Read ports for
  C/ApplyC/M1..M15 are *not* external: pre links drive them from the owning
  DFF Q wires before any gate evaluates.

No instruction is executed here, no guest state is interpreted, and no
electrical claim is made.  Timing, pinout, package BOM and historical
microprogram details stay outside this slice.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from address_unit import build_address_circuit  # noqa: E402
from cpu_internal_netlist import MASK15, SliceSpec, _evaluate_linked  # noqa: E402
from netlist import Circuit, Logic, mux2, not1  # noqa: E402

SLICE_KIND = "arch_address"
A_BITS = 48
Y_BITS = 48
R_BITS = 6
C_BITS = 15
APPLY_BITS = 1
REG_BITS = 4
M_COUNT = 15          # M1..M15; M0 is wired zero
M_BITS = 15
EA_BITS = 15
MASK6 = (1 << R_BITS) - 1
MASK48 = (1 << A_BITS) - 1
DFF_COUNT = (A_BITS + Y_BITS + R_BITS + C_BITS + APPLY_BITS
             + M_COUNT * M_BITS + EA_BITS)  # 358
MIX = 0x2545F4914F6CDD1D
HASH = 0x9E3779B97F4A7C15
INITIAL_LEVELS = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}

ASSUMPTIONS = (
    "C and M16 are one canonical 15-bit cell named C; no alias storage exists.",
    "M0 is a wired zero and is not a DFF; writes to M0 are ignored.",
    "The 15-bit EA is latched by an explicit load strobe; this is a project "
    "pipeline contract, not a reconstructed historical strobe.",
    "The 16:1 modifier mux and two ripple adders are zero-delay four-state "
    "NAND logic; no setup, hold or propagation time is claimed.",
)

UNMODELLED = (
    "A/Y/R writeback policy and per-opcode register update rules.",
    "Historical control-store fields, pinout, package BOM and electrical timing.",
    "Guest instruction execution, interrupt/extracode state and OS boot.",
)


def _build_modifier() -> Circuit:
    """16:1 NAND mux over M0..M15; register field is the select bus."""
    c = Circuit("arch-modifier")
    reg = c.input_bus("reg", REG_BITS)
    reg_bar = tuple(not1(c, wire) for wire in reg)
    m_buses = [tuple(c.zero for _ in range(M_BITS))]
    m_buses.extend(c.input_bus(f"m{index}b", M_BITS)
                   for index in range(1, M_COUNT + 1))
    selected = []
    for bit in range(M_BITS):
        layer = [bus[bit] for bus in m_buses]
        for level in range(REG_BITS):
            layer = [
                mux2(c, reg[level], layer[index], layer[index + 1],
                     select_bar=reg_bar[level])
                for index in range(0, len(layer), 2)
            ]
        selected.append(layer[0])
    c.output_bus("m", tuple(selected))
    return c


def _build_io() -> Circuit:
    """External write/control ports plus internal read ports for the address path."""
    c = Circuit("arch-io")
    names = [f"addr{bit}" for bit in range(EA_BITS)]
    names.extend(f"reg{bit}" for bit in range(REG_BITS))
    names.extend(f"w_a{bit}" for bit in range(A_BITS))
    names.extend(f"w_y{bit}" for bit in range(Y_BITS))
    names.extend(f"w_r{bit}" for bit in range(R_BITS))
    names.extend(f"w_c{bit}" for bit in range(C_BITS))
    names.append("w_applyc")
    for index in range(1, M_COUNT + 1):
        names.extend(f"w_m{index}b{bit}" for bit in range(M_BITS))
    names.extend((
        "load_a", "load_y", "load_r", "load_c", "load_applyc", "load_m",
        "load_ea", "clear",
    ))
    for name in names:
        wire = c.input(name)
        c.output(name, wire)

    # These are link targets from the owning DFF Q wires, not external ports.
    for bit in range(C_BITS):
        c.input(f"c{bit}")
    c.input("applyc")
    for index in range(1, M_COUNT + 1):
        for bit in range(M_BITS):
            c.input(f"m{index}b{bit}")
    return c


def build_arch_address_slice() -> SliceSpec:
    """Build the 358-DFF architectural register and EA slice."""
    modifier = _build_modifier()
    address = build_address_circuit()
    io = _build_io()
    if DFF_COUNT != 358:
        raise AssertionError(f"Unexpected architectural slice width: {DFF_COUNT}")

    links = []

    def capture(name: str, source: str, load: str) -> None:
        data = f"d{name}"
        links.append(("post", source, data))
        dff.append({
            "name": name, "d": data, "q": name, "load": load,
            "hold": "io.$zero", "clear": "io.clear", "initial": 0,
        })

    # Register fields are available before block 0 evaluates.
    for bit in range(REG_BITS):
        links.append(("pre", f"io.reg{bit}", f"modifier.reg{bit}"))
    for index in range(1, M_COUNT + 1):
        for bit in range(M_BITS):
            name = f"m{index}b{bit}"
            links.append(("pre", name, f"io.{name}"))
            links.append(("pre", f"io.{name}", f"modifier.{name}"))
    for bit in range(EA_BITS):
        links.append(("pre", f"io.addr{bit}", f"address.addr{bit}"))
        links.append(("pre", f"c{bit}", f"io.c{bit}"))
        links.append(("mid", f"io.c{bit}", f"address.c{bit}"))
    links.append(("pre", "applyc", "io.applyc"))
    links.append(("mid", "io.applyc", "address.apply_c"))
    for bit in range(M_BITS):
        links.append(("mid", f"modifier.m{bit}", f"address.m{bit}"))

    dff = []
    for bit in range(A_BITS):
        capture(f"a{bit}", f"io.w_a{bit}", "io.load_a")
    for bit in range(Y_BITS):
        capture(f"y{bit}", f"io.w_y{bit}", "io.load_y")
    for bit in range(R_BITS):
        capture(f"r{bit}", f"io.w_r{bit}", "io.load_r")
    for bit in range(C_BITS):
        capture(f"c{bit}", f"io.w_c{bit}", "io.load_c")
    capture("applyc", "io.w_applyc", "io.load_applyc")
    for index in range(1, M_COUNT + 1):
        for bit in range(M_BITS):
            capture(f"m{index}b{bit}", f"io.w_m{index}b{bit}", "io.load_m")
    for bit in range(EA_BITS):
        capture(f"ea{bit}", f"address.ea{bit}", "io.load_ea")

    external = tuple(
        [f"io.addr{bit}" for bit in range(EA_BITS)]
        + [f"io.reg{bit}" for bit in range(REG_BITS)]
        + [f"io.w_a{bit}" for bit in range(A_BITS)]
        + [f"io.w_y{bit}" for bit in range(Y_BITS)]
        + [f"io.w_r{bit}" for bit in range(R_BITS)]
        + [f"io.w_c{bit}" for bit in range(C_BITS)]
        + ["io.w_applyc"]
        + [f"io.w_m{index}b{bit}" for index in range(1, M_COUNT + 1)
           for bit in range(M_BITS)]
        + ["io.load_a", "io.load_y", "io.load_r", "io.load_c",
           "io.load_applyc", "io.load_m", "io.load_ea", "io.clear"]
    )
    return SliceSpec(
        width=len(dff),
        circuits=(("modifier", modifier), ("address", address), ("io", io)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind=SLICE_KIND,
    )


def arch_address_initial_state(spec: SliceSpec) -> tuple:
    """Decode DFF ``initial`` records into four-state logic levels."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    return tuple(INITIAL_LEVELS[record["initial"]] for record in spec.dff)


def arch_address_inputs(step: int) -> dict:
    """Deterministic, shared driver for the slice's external inputs."""
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    address = (step * 37) & MASK15
    index = step % 16
    r = (step * 11) & MASK6
    c = ((step * MIX) ^ ((step >> 2) * HASH)) & MASK15
    apply_c = (step // 3) & 1
    a = ((step + 1) * HASH) & MASK48
    y = ((step + 3) * MIX) & MASK48
    result = {}
    for bit in range(EA_BITS):
        result[f"io.addr{bit}"] = Logic.ONE if (address >> bit) & 1 else Logic.ZERO
    for bit in range(REG_BITS):
        result[f"io.reg{bit}"] = Logic.ONE if (index >> bit) & 1 else Logic.ZERO
    for bit in range(A_BITS):
        result[f"io.w_a{bit}"] = Logic.ONE if (a >> bit) & 1 else Logic.ZERO
    for bit in range(Y_BITS):
        result[f"io.w_y{bit}"] = Logic.ONE if (y >> bit) & 1 else Logic.ZERO
    for bit in range(R_BITS):
        result[f"io.w_r{bit}"] = Logic.ONE if (r >> bit) & 1 else Logic.ZERO
    for bit in range(C_BITS):
        result[f"io.w_c{bit}"] = Logic.ONE if (c >> bit) & 1 else Logic.ZERO
    result["io.w_applyc"] = Logic.ONE if apply_c else Logic.ZERO
    for m_index in range(1, M_COUNT + 1):
        value = ((step * (m_index + 3) * HASH) ^ (m_index * MIX)) & MASK15
        for bit in range(M_BITS):
            result[f"io.w_m{m_index}b{bit}"] = (
                Logic.ONE if (value >> bit) & 1 else Logic.ZERO)
    for name in ("load_a", "load_y", "load_r", "load_c", "load_applyc",
                 "load_m", "load_ea"):
        result[f"io.{name}"] = Logic.ONE
    result["io.clear"] = Logic.ZERO
    return result


def arch_address_reference(spec: SliceSpec, inputs: dict, q=None) -> tuple:
    """One edge through the declared links; no second logic executor."""
    if spec.kind != SLICE_KIND:
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    if q is None:
        q = arch_address_initial_state(spec)
    return _evaluate_linked(spec, spec.circuit_map(), inputs, q)


def seed_arch_state(spec: SliceSpec, *, a: int = 0, y: int = 0, r: int = 0,
                    c: int = 0, apply_c: int = 0, m=None) -> tuple:
    """Set the architectural DFF Q wires for explicit oracle vectors."""
    if m is None:
        m = {}
    state = list(arch_address_initial_state(spec))
    index = {record["name"]: position for position, record in enumerate(spec.dff)}

    def word(prefix: str, value: int, width: int) -> None:
        if not 0 <= value < (1 << width):
            raise ValueError(f"{prefix} value does not fit {width} bits")
        for bit in range(width):
            state[index[f"{prefix}{bit}"]] = (
                Logic.ONE if (value >> bit) & 1 else Logic.ZERO)

    word("a", a, A_BITS)
    word("y", y, Y_BITS)
    word("r", r, R_BITS)
    word("c", c, C_BITS)
    if apply_c not in (0, 1):
        raise ValueError("apply_c must be a bit")
    state[index["applyc"]] = Logic.ONE if apply_c else Logic.ZERO
    for m_index in range(1, M_COUNT + 1):
        word(f"m{m_index}b", m.get(m_index, 0), M_BITS)
    return tuple(state)
