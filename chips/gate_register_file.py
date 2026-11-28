"""Separate gate-level register-file / writeback slice (logical, not electrical).

The canonical BRZ register (``register_map.py``) is used by tests as an oracle,
never as storage here.  All 450 state bits are owned by DFF records: eight
50-bit BRZ instances (400 bits) plus one 50-bit read-out register.  The NAND
graph is explicit and acyclic:

``write_decode`` (block 0)
    3-bit one-hot address decoder qualified by write -> we0..we7.
``read_out`` (block 1)
    8:1 NAND mux tree selecting one of the eight old 50-bit words.
``io`` (block 2)
    pass-through for addr/data/write/clear.

Link phases follow ``cpu_internal_netlist._evaluate_linked``:

* ``pre`` feeds the captured register state into ``read_out.wN{b}`` and drives
  ``write_decode.write`` from ``io.write``.
* ``mid`` feeds ``io.addr{i}`` into ``read_out.sel{i}`` and ``write_decode.a{i}``.
  Block 0 is evaluated before mid links are applied, so the decoder address is
  also exposed as an external input port (driven with the same value as
  ``io.addr{i}``); the mid link re-asserts the identical level afterwards.  This
  keeps the single-driver export rule intact and makes the Python and C# phase
  orders agree without changing the shared evaluator.
* ``post`` drives the D wires of every DFF.

No gate delays, fan-out limits, package pinout, power, routing, verified
hardware, guest execution or OS boot is implied by this slice.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cpu_internal_netlist import SliceSpec, _evaluate_linked  # noqa: E402
from netlist import Circuit, Logic, and2, mux2, not1  # noqa: E402

REGISTER_NAME = "BRZ"
REGISTER_COUNT = 8
REGISTER_BITS = 50
READOUT_BITS = 50
ADDRESS_BITS = 3
DATA_MASK = (1 << REGISTER_BITS) - 1
MIX = 0x9E3779B97F4A7C15
REGISTER_FILE_WIDTH = REGISTER_COUNT * REGISTER_BITS + READOUT_BITS  # 450


def _build_write_decode():
    """One-hot 3:8 NAND decoder; all outputs low unless write is asserted."""
    circuit = Circuit("rf-write-decode")
    address = circuit.input_bus("a", ADDRESS_BITS)
    write = circuit.input("write")
    for word in range(REGISTER_COUNT):
        terms = tuple(
            address[bit] if (word >> bit) & 1 else not1(circuit, address[bit])
            for bit in range(ADDRESS_BITS)
        )
        matched = terms[0]
        for term in terms[1:]:
            matched = and2(circuit, matched, term)
        circuit.output(f"we{word}", and2(circuit, matched, write))
    return circuit


def _build_read_out():
    """8:1 NAND mux tree for one bit of the selected BRZ word."""
    circuit = Circuit("rf-read-out")
    select = circuit.input_bus("sel", ADDRESS_BITS)
    select_bar = tuple(not1(circuit, wire) for wire in select)
    words = tuple(
        tuple(circuit.input(f"w{word}b{bit}") for bit in range(REGISTER_BITS))
        for word in range(REGISTER_COUNT)
    )
    for bit in range(REGISTER_BITS):
        layer = [words[word][bit] for word in range(REGISTER_COUNT)]
        for level in range(ADDRESS_BITS):
            layer = [
                mux2(circuit, select[level], layer[index], layer[index + 1],
                     select_bar[level])
                for index in range(0, len(layer), 2)
            ]
        circuit.output(f"d{bit}", layer[0])
    return circuit


def _build_io():
    """External port pass-through; no storage and no extra gates."""
    circuit = Circuit("rf-io")
    names = ([f"addr{index}" for index in range(ADDRESS_BITS)]
             + [f"data{bit}" for bit in range(REGISTER_BITS)]
             + ["write", "clear"])
    for name in names:
        wire = circuit.input(name)
        circuit.output(name, wire)
    return circuit


def build_register_file_slice() -> SliceSpec:
    """Build the 450-DFF BRZ register file with explicit NAND decode/mux/links."""
    write_decode = _build_write_decode()
    read_out = _build_read_out()
    io = _build_io()

    links = []
    for word in range(REGISTER_COUNT):
        for bit in range(REGISTER_BITS):
            links.append(("pre", f"brz{word}b{bit}",
                          f"read_out.w{word}b{bit}"))
    links.append(("pre", "io.write", "write_decode.write"))
    for index in range(ADDRESS_BITS):
        links.append(("mid", f"io.addr{index}", f"read_out.sel{index}"))
        links.append(("mid", f"io.addr{index}", f"write_decode.a{index}"))

    dff = []
    for word in range(REGISTER_COUNT):
        for bit in range(REGISTER_BITS):
            name = f"brz{word}b{bit}"
            links.append(("post", f"io.data{bit}", f"d{name}"))
            dff.append({
                "name": name,
                "d": f"d{name}",
                "q": name,
                "load": f"write_decode.we{word}",
                "hold": "io.$zero",
                "clear": "io.clear",
                "initial": 0,
            })
    for bit in range(READOUT_BITS):
        name = f"dout{bit}"
        links.append(("post", f"read_out.d{bit}", f"d{name}"))
        dff.append({
            "name": name,
            "d": f"d{name}",
            "q": name,
            "load": "io.$one",
            "hold": "io.$zero",
            "clear": "io.clear",
            "initial": 0,
        })

    external = tuple(
        [f"io.addr{index}" for index in range(ADDRESS_BITS)]
        + [f"io.data{bit}" for bit in range(REGISTER_BITS)]
        + ["io.write", "io.clear"]
        + [f"write_decode.a{index}" for index in range(ADDRESS_BITS)]
    )
    return SliceSpec(
        width=REGISTER_FILE_WIDTH,
        circuits=(("write_decode", write_decode),
                  ("read_out", read_out),
                  ("io", io)),
        links=tuple(links),
        dff=tuple(dff),
        external_inputs=external,
        kind="register_file",
    )


def register_file_inputs(step: int) -> dict:
    """Deterministic driver: address = step & 7, data = step * golden ratio."""
    if type(step) is not int or step < 0:
        raise ValueError("step must be a non-negative integer")
    address = step & (REGISTER_COUNT - 1)
    data = (step * MIX) & DATA_MASK
    result = {}
    for index in range(ADDRESS_BITS):
        level = Logic.ONE if (address >> index) & 1 else Logic.ZERO
        result[f"io.addr{index}"] = level
        # Block 0 is evaluated before mid links, so the decoder's own input
        # port carries the same address as the mid-link source.
        result[f"write_decode.a{index}"] = level
    for bit in range(REGISTER_BITS):
        result[f"io.data{bit}"] = (
            Logic.ONE if (data >> bit) & 1 else Logic.ZERO)
    result["io.write"] = Logic.ZERO if step % 4 == 0 else Logic.ONE
    result["io.clear"] = Logic.ZERO
    return result


def register_file_reference(spec: SliceSpec, inputs: dict, q=None) -> tuple:
    """Next DFF levels through the shared ``_evaluate_linked`` evaluator."""
    circuits = spec.circuit_map()
    if q is None:
        levels = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X}
        q = tuple(levels[record["initial"]] for record in spec.dff)

    resolved = dict(inputs)
    for index in range(ADDRESS_BITS):
        resolved.setdefault(f"write_decode.a{index}",
                            resolved.get(f"io.addr{index}", Logic.X))
    resolved.setdefault("write_decode.write",
                        resolved.get("io.write", Logic.X))
    return _evaluate_linked(spec, circuits, resolved, q)
