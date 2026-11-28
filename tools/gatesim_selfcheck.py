"""Python cross-check for the C# gate evaluator's deterministic vector hash."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct


HEADER = struct.Struct("<8sIIIIIIIII")
GATE = struct.Struct("<IIIIIII")
PORT = struct.Struct("<IIIIII")
MAGIC = b"BESMGATE"
VERSION = 1


def load(directory: Path):
    binary = (directory / "gatesim-netlist.bin").read_bytes()
    manifest = json.loads((directory / "gatesim-netlist.manifest.json").read_text(encoding="utf-8"))
    (magic, version, wires, gates, blocks, circuits, inputs,
     outputs, constants, packages) = HEADER.unpack_from(binary)
    if magic != MAGIC or version != VERSION:
        raise ValueError("Unsupported gate netlist header")
    if hashlib.sha256(binary).hexdigest() != manifest["format"]["binary_sha256"]:
        raise ValueError("Netlist hash mismatch")

    gate_offset = HEADER.size
    port_offset = gate_offset + gates * GATE.size
    string_start = port_offset + (inputs + outputs + constants) * PORT.size
    gate_rows = [GATE.unpack_from(binary, gate_offset + i * GATE.size) for i in range(gates)]
    port_rows = []
    for index in range(inputs + outputs + constants):
        kind, wire, block_id, circuit_id, name_offset, name_length = PORT.unpack_from(
            binary, port_offset + index * PORT.size)
        start = string_start + name_offset
        name = binary[start:start + name_length].decode("utf-8")
        port_rows.append((kind, wire, block_id, circuit_id, name))
    return wires, gate_rows, port_rows


def nand(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 1
    if a == 1 and b == 1:
        return 0
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--netlist-dir", type=Path, required=True)
    parser.add_argument("--vectors", type=int, default=4)
    args = parser.parse_args()
    if args.vectors < 1:
        raise ValueError("--vectors must be positive")

    wires, gate_rows, port_rows = load(args.netlist_dir)
    inputs = [row for row in port_rows if row[0] == 0]
    outputs = [row for row in port_rows if row[0] == 1]
    state = [2] * wires
    for kind, wire, _, _, _ in port_rows:
        if kind == 2:
            state[wire] = 0
        elif kind == 3:
            state[wire] = 1

    observed = bytearray()
    for vector in range(args.vectors):
        for index, (_, wire, _, _, _) in enumerate(inputs):
            state[wire] = (index + vector) % 2
        for a, b, y, _, _, _, _ in gate_rows:
            state[y] = nand(state[a], state[b])
        for _, wire, _, _, _ in outputs:
            observed.append(state[wire])

    print(json.dumps({
        "schema": "besm6-gatesim-selfcheck-v1",
        "vectors": args.vectors,
        "gates": len(gate_rows),
        "input_ports": len(inputs),
        "output_ports": len(outputs),
        "output_sha256": hashlib.sha256(observed).hexdigest(),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
