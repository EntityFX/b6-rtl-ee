"""Standalone gate-level address bridge slice (not integrated into the CPU).

The slice reuses the existing NAND page-map/protection network from
``memory_block.build_mapping_circuit`` and drives it from explicit bridge
inputs.  All state is owned by the 223 DFF records of the ``SliceSpec``:

    RP  32 x 5 bits, held from ``MEMORY_INITIAL_PAGES``
    RZ  32 bits
    EA  15 bits
    phys 15 bits
    prot  1 bit

``io`` is a pure pass-through block: it has no NAND gates and its own input
ports are the external inputs.  Pre links feed the mapping inputs from those
io ports; post links drive the DFF
D wires.  There are no mid links and no combinational feedback.  Link targets
are only circuit inputs or DFF D wires, so the v2 exporter sees a single
driver per wire.

This is a slice, not a CPU, DRAM controller or guest execution.  Timing,
pinout and electrical qualification are out of scope.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cpu_internal_netlist import (  # noqa: E402
    MASK15, MEMORY_INITIAL_PAGES, SliceSpec, _evaluate_linked,
)
from memory_block import PAGES, PAGE_BITS, build_mapping_circuit  # noqa: E402
from netlist import Circuit, Logic  # noqa: E402

ADDRESS_BITS = 15
PHYS_BITS = ADDRESS_BITS
DFF_COUNT = (PAGES * PAGE_BITS + PAGES + ADDRESS_BITS + PHYS_BITS + 1)
INITIAL_LEVELS = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X}


def build_address_bridge_slice() -> SliceSpec:
    """Build mapping -> io -> DFF capture with explicit inter-block links."""
    if DFF_COUNT != 223:
        raise AssertionError(f"Unexpected address bridge width: {DFF_COUNT}")

    mapping = build_mapping_circuit()
    io = Circuit("bridge-io")
    ea = io.input_bus("ea", ADDRESS_BITS)
    rz = io.input_bus("rz", PAGES)
    io.input("clear")
    io.input("load_ea")
    io.input("load_rz")
    # Pass-through: outputs alias input wires, no gates are introduced.
    io.output_bus("ea", ea)
    io.output_bus("rz", rz)

    links = []

    # The NAND mapper sees the new EA, but the old RP/RZ captured state.
    # External inputs are real io.* ports, so the v2 exporter can resolve every
    # link endpoint without aliases.
    for bit in range(ADDRESS_BITS):
        links.append(("pre", f"io.ea{bit}", f"mapping.addr15{bit}"))
    for page in range(PAGES):
        for bit in range(PAGE_BITS):
            links.append(("pre", f"rp{page}b{bit}", f"mapping.p{page}{bit}"))
    for page in range(PAGES):
        links.append(("pre", f"rz{page}", f"mapping.prot32{page}"))

    dff = []
    for page in range(PAGES):
        for bit in range(PAGE_BITS):
            dff.append({
                "name": f"rp{page}b{bit}",
                "d": f"drp{page}b{bit}",
                "q": f"rp{page}b{bit}",
                "load": "io.$zero",
                "hold": "io.$zero",
                "clear": "io.clear",
                "initial": (MEMORY_INITIAL_PAGES[page] >> bit) & 1,
            })
    for page in range(PAGES):
        dff.append({
            "name": f"rz{page}",
            "d": f"drz{page}",
            "q": f"rz{page}",
            "load": "io.load_rz",
            "hold": "io.$zero",
            "clear": "io.clear",
            "initial": 0,
        })
    for bit in range(ADDRESS_BITS):
        dff.append({
            "name": f"ea{bit}",
            "d": f"dea{bit}",
            "q": f"ea{bit}",
            "load": "io.load_ea",
            "hold": "io.$zero",
            "clear": "io.clear",
            "initial": 0,
        })
    for bit in range(PHYS_BITS):
        dff.append({
            "name": f"phys{bit}",
            "d": f"dphys{bit}",
            "q": f"phys{bit}",
            "load": "io.$one",
            "hold": "io.$zero",
            "clear": "io.clear",
            "initial": 0,
        })
    dff.append({
        "name": "prot",
        "d": "dprot",
        "q": "prot",
        "load": "io.$one",
        "hold": "io.$zero",
        "clear": "io.clear",
        "initial": 0,
    })

    # Post links resolve every D wire exactly once.
    for page in range(PAGES):
        for bit in range(PAGE_BITS):
            links.append(("post", "io.$zero", f"drp{page}b{bit}"))
    for page in range(PAGES):
        links.append(("post", f"io.rz{page}", f"drz{page}"))
    for bit in range(ADDRESS_BITS):
        links.append(("post", f"io.ea{bit}", f"dea{bit}"))
    for bit in range(PHYS_BITS):
        links.append(("post", f"mapping.physical15{bit}", f"dphys{bit}"))
    links.append(("post", "mapping.protected", "dprot"))

    external = tuple(
        [f"io.ea{bit}" for bit in range(ADDRESS_BITS)]
        + [f"io.rz{page}" for page in range(PAGES)]
        + ["io.clear", "io.load_ea", "io.load_rz"]
    )
    return SliceSpec(
        width=DFF_COUNT,
        circuits=(("mapping", mapping), ("io", io)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind="address_bridge",
    )


def address_bridge_initial_state(spec: SliceSpec):
    """Decode DFF ``initial`` records into four-state logic levels."""
    return tuple(INITIAL_LEVELS[record["initial"]] for record in spec.dff)


def address_bridge_inputs(step: int) -> dict:
    """Deterministic, shared driver for the bridge's external inputs."""
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    address = (step * 37) & MASK15
    result = {}
    for bit in range(ADDRESS_BITS):
        result[f"io.ea{bit}"] = (
            Logic.ONE if (address >> bit) & 1 else Logic.ZERO)
    for page in range(PAGES):
        result[f"io.rz{page}"] = (
            Logic.ONE if ((step // 3 + page) % 5) == 0 else Logic.ZERO)
    result["io.clear"] = Logic.ZERO
    result["io.load_ea"] = Logic.ONE
    result["io.load_rz"] = Logic.ONE
    return result


def address_bridge_reference(spec: SliceSpec, inputs: dict, q):
    """One edge through the declared links; no second logic executor."""
    if spec.kind != "address_bridge":
        raise ValueError(f"Unexpected slice kind: {spec.kind}")
    return _evaluate_linked(spec, spec.circuit_map(), inputs, q)
