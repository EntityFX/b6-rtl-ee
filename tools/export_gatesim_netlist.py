"""Export explicit BESM-6 NAND circuits for the C# gate simulator.

The exporter rebuilds every explicit block from ``machine_netlist.collect()``,
assigns global wire indices and writes a compact little-endian binary plus a
JSON manifest.  It never overwrites an existing output directory and never
claims electrical timing or a verified pinout.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))

import machine_netlist  # noqa: E402
from netlist import Circuit, Wire  # noqa: E402


SCHEMA = "besm6-gatesim-netlist-v1"
MAGIC = b"BESMGATE"
VERSION = 1

# header: magic, version, wire_count, gate_count, block_count, circuit_count,
#         input_count, output_count, constant_count, package_count
HEADER = struct.Struct("<8sIIIIIIIII")
# a, b, y, block_id, circuit_id, package_index, section
GATE = struct.Struct("<IIIIIII")
# kind, wire, block_id, circuit_id, name_offset, name_len
PORT = struct.Struct("<IIIIII")

KIND_INPUT = 0
KIND_OUTPUT = 1
KIND_ZERO = 2
KIND_ONE = 3

PORT_KINDS = {
    KIND_INPUT: "input",
    KIND_OUTPUT: "output",
    KIND_ZERO: "constant_zero",
    KIND_ONE: "constant_one",
}


@dataclass(frozen=True)
class ExportResult:
    directory: Path
    binary: Path
    manifest: Path
    totals: dict


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _source_hashes() -> dict:
    paths = sorted((ROOT / "chips").glob("*.py"))
    paths.append(Path(__file__).resolve())
    return {
        path.relative_to(ROOT).as_posix(): _sha256(path.read_bytes())
        for path in paths
    }


def _wire_count(circuit: Circuit) -> int:
    wires = [circuit.zero, circuit.one]
    wires.extend(circuit.inputs.values())
    wires.extend(circuit.outputs.values())
    for gate in circuit.gates:
        wires.extend((gate.a, gate.b, gate.y))
    for wire in wires:
        if not isinstance(wire, Wire) or wire.index < 0:
            raise TypeError(f"{circuit.name}: invalid wire in circuit")
    indices = [wire.index for wire in wires]
    if set(indices) != set(range(max(indices) + 1)):
        raise AssertionError(f"{circuit.name}: wire indices are not contiguous")
    return max(indices) + 1


def export_blocks(blocks, destination: Path) -> ExportResult:
    """Build one deterministic binary netlist from registry rows.

    ``blocks`` must be rows returned by ``machine_netlist.collect()`` or an
    equivalent iterable with ``id``, ``status`` and ``circuits`` fields.
    """
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(f"Output directory already exists: {destination}")
    destination.mkdir(parents=True)

    gate_rows = []
    port_rows = []  # (kind, wire, block_id, circuit_id, name)
    blocks_out = []
    wire_labels = []
    next_wire = 0
    next_package = 0
    max_depth = 0

    for block_id, entry in enumerate(blocks):
        circuits_out = []
        for circuit_id, circuit in enumerate(entry["circuits"]):
            if not isinstance(circuit, Circuit):
                raise TypeError(f"{entry['id']}: builder returned a non-Circuit")
            local_count = _wire_count(circuit)
            offset = next_wire

            def global_wire(wire: Wire) -> int:
                if not isinstance(wire, Wire) or not 0 <= wire.index < local_count:
                    raise ValueError(f"{circuit.name}: wire outside circuit")
                return offset + wire.index

            labels = [None] * local_count

            def set_label(wire: Wire, text: str) -> None:
                index = wire.index
                if labels[index] is None:
                    labels[index] = text

            set_label(circuit.zero, "const:0")
            set_label(circuit.one, "const:1")
            port_rows.append((KIND_ZERO, global_wire(circuit.zero),
                              block_id, circuit_id, "$zero"))
            port_rows.append((KIND_ONE, global_wire(circuit.one),
                              block_id, circuit_id, "$one"))

            for port in sorted(circuit.inputs):
                wire = circuit.inputs[port]
                set_label(wire, f"in:{port}")
                port_rows.append((KIND_INPUT, global_wire(wire),
                                  block_id, circuit_id, port))
            for port in sorted(circuit.outputs):
                wire = circuit.outputs[port]
                set_label(wire, f"out:{port}")
                port_rows.append((KIND_OUTPUT, global_wire(wire),
                                  block_id, circuit_id, port))

            for index, gate in enumerate(circuit.gates):
                set_label(gate.y, f"g{index}")
                gate_rows.append((
                    global_wire(gate.a),
                    global_wire(gate.b),
                    global_wire(gate.y),
                    block_id,
                    circuit_id,
                    next_package + index // 4,
                    index % 4 + 1,
                ))

            for index, label in enumerate(labels):
                wire_labels.append(label if label is not None
                                   else f"{entry['id']}/{circuit.name}/w{index}")

            resources = circuit.resources()
            circuits_out.append({
                "name": circuit.name,
                "nand_gates": resources["nand_gates"],
                "packages": resources["quad_nand_packages"],
                "max_logic_depth": resources["max_logic_depth"],
                "max_internal_input_loads": resources["max_internal_input_loads"],
            })
            max_depth = max(max_depth, resources["max_logic_depth"])
            next_wire += local_count
            next_package += (len(circuit.gates) + 3) // 4

        blocks_out.append({
            "id": entry["id"],
            "title": entry["title"],
            "module": entry["module"],
            "builder": entry["builder_name"],
            "status": entry["status"],
            "circuits": circuits_out,
        })

    names = [row[4] for row in port_rows]
    string_table = bytearray()
    offsets = []
    for name in names:
        encoded = name.encode("utf-8")
        offsets.append((len(string_table), len(encoded)))
        string_table.extend(encoded)

    wire_count = next_wire
    gate_count = len(gate_rows)
    input_count = sum(row[0] == KIND_INPUT for row in port_rows)
    output_count = sum(row[0] == KIND_OUTPUT for row in port_rows)
    constant_count = sum(row[0] in (KIND_ZERO, KIND_ONE) for row in port_rows)

    header = HEADER.pack(
        MAGIC,
        VERSION,
        wire_count,
        gate_count,
        len(blocks_out),
        sum(len(block["circuits"]) for block in blocks_out),
        input_count,
        output_count,
        constant_count,
        next_package,
    )
    binary = bytearray(header)
    for gate in gate_rows:
        binary.extend(GATE.pack(*gate))
    for (kind, wire, block_id, circuit_id, _), (offset, length) in zip(port_rows, offsets):
        binary.extend(PORT.pack(kind, wire, block_id, circuit_id, offset, length))
    binary.extend(string_table)
    binary_bytes = bytes(binary)

    binary_path = destination / "gatesim-netlist.bin"
    manifest_path = destination / "gatesim-netlist.manifest.json"
    with binary_path.open("xb") as stream:
        stream.write(binary_bytes)

    manifest = {
        "schema": SCHEMA,
        "generator": "tools/export_gatesim_netlist.py",
        "format": {
            "binary_file": binary_path.name,
            "magic": MAGIC.decode("ascii"),
            "version": VERSION,
            "endian": "little",
            "header": "<8sIIIIIIIII",
            "gate_record": "<IIIIIII",
            "port_record": "<IIIIII",
            "string_table": "utf-8",
            "port_kinds": PORT_KINDS,
            "wire_count": wire_count,
            "gate_count": gate_count,
            "block_count": len(blocks_out),
            "circuit_count": sum(len(block["circuits"]) for block in blocks_out),
            "input_count": input_count,
            "output_count": output_count,
            "constant_count": constant_count,
            "package_count": next_package,
            "binary_sha256": _sha256(binary_bytes),
            "binary_size": len(binary_bytes),
        },
        "source_hashes": _source_hashes(),
        "totals": {
            "blocks": len(blocks_out),
            "circuits": sum(len(block["circuits"]) for block in blocks_out),
            "wires": wire_count,
            "nand_gates": gate_count,
            "packages": next_package,
            "inputs": input_count,
            "outputs": output_count,
            "constants": constant_count,
            "max_logic_depth": max_depth,
        },
        "blocks": blocks_out,
        "wire_labels": wire_labels,
        "timing": "zero-delay-topological",
        "physical_pinout_verified": False,
        "verified": False,
        "timing_status": "unknown",
        "scope": "explicit functional NAND graphs from machine_netlist.collect(); "
                 "no sequential capture, gate delays, pinout, power or routing",
    }
    text = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
    with manifest_path.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")
    return ExportResult(destination, binary_path, manifest_path, manifest["totals"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path, required=True,
        help="new directory for the binary netlist and manifest",
    )
    args = parser.parse_args()
    result = export_blocks(machine_netlist.collect(), args.output_dir)
    print(json.dumps({
        "schema": SCHEMA,
        "directory": str(result.directory),
        "binary": str(result.binary),
        "manifest": str(result.manifest),
        "totals": result.totals,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
