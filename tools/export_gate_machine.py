"""Export a gate-level CPU-internal slice for the C# v2 gate machine.

Slices: ``adder`` (adder -> register -> DFF), ``kh`` (K/H fetch next-state),
``fetch_decode`` (K/H + half-word latch + decode), ``memory`` (logical page
map/protection plus an eight-word 50-bit DFF array), ``address_bridge``
(EA -> page map), ``register_file`` (8x50 BRZ file with read-out) and
``arch_address`` (A/Y/R/C/ApplyC/M1..M15 plus effective address).  The v2
format adds explicit DFF
capture records and explicit inter-block link records to the flat NAND graph
of the v1 exporter.  It is intentionally a separate exporter: v1 hashes and
the verified combinational self-check stay untouched.  No timing, pinout,
electrical or verified-machine claim is made.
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

import cpu_internal_netlist  # noqa: E402
from netlist import Wire  # noqa: E402


SCHEMA = "besm6-gate-machine-netlist-v3"
MAGIC = b"BESMGATE"
VERSION = 3

# magic, version, 11 uint32 counts
HEADER = struct.Struct("<8sIIIIIIIIIII")
# a, b, y, block_id, circuit_id, package_index, section
GATE = struct.Struct("<IIIIIII")
# kind, wire, block_id, circuit_id, name_offset, name_len
PORT = struct.Struct("<IIIIII")
# kind, source, target, block_id, circuit_id, name_offset, name_len
LINK = struct.Struct("<IIIIIII")
# d, q, load, hold, clear, name_offset, name_len, block_id, circuit_id, initial
DFF = struct.Struct("<IIIIIIIIII")

KIND_INPUT = 0
KIND_OUTPUT = 1
KIND_ZERO = 2
KIND_ONE = 3
PORT_KINDS = {
    KIND_INPUT: "input", KIND_OUTPUT: "output",
    KIND_ZERO: "constant_zero", KIND_ONE: "constant_one",
}
LINK_PRE = 0
LINK_MID = 1
LINK_POST = 2
LINK_EARLY = 3
LINK_KINDS = {LINK_PRE: "pre", LINK_EARLY: "early",
              LINK_MID: "mid", LINK_POST: "post"}
INITIAL_LEVELS = {0: "zero", 1: "one", 2: "X"}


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


def export_slice(spec, destination: Path) -> ExportResult:
    """Write one deterministic v2 binary netlist plus its manifest."""
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(f"Output directory already exists: {destination}")
    destination.mkdir(parents=True)

    circuit_offsets = []
    circuit_wire_counts = []
    wire_labels = []
    port_rows = []   # (kind, wire, block_id, circuit_id, name)
    gate_rows = []
    block_rows = []
    for block_id, (circuit_id_name, circuit) in enumerate(spec.circuits):
        wires = [circuit.zero, circuit.one]
        wires.extend(circuit.inputs.values())
        wires.extend(circuit.outputs.values())
        for gate in circuit.gates:
            wires.extend((gate.a, gate.b, gate.y))
        indices = [wire.index for wire in wires]
        if not all(isinstance(wire, Wire) and wire.index >= 0 for wire in wires):
            raise TypeError(f"{circuit_id_name}: invalid wire")
        if set(indices) != set(range(max(indices) + 1)):
            raise AssertionError(f"{circuit_id_name}: wire indices are not contiguous")

        offset = sum(circuit_wire_counts)
        circuit_offsets.append(offset)
        circuit_wire_counts.append(max(indices) + 1)
        labels = [None] * (max(indices) + 1)

        def local(wire: Wire) -> int:
            if not isinstance(wire, Wire) or wire.owner is not circuit._owner:
                raise ValueError(f"{circuit_id_name}: foreign wire")
            return offset + wire.index

        def label(wire: Wire, text: str) -> None:
            if labels[wire.index] is None:
                labels[wire.index] = text

        label(circuit.zero, "const:0")
        label(circuit.one, "const:1")
        port_rows.append((KIND_ZERO, local(circuit.zero), block_id,
                          block_id, f"{circuit_id_name}.$zero"))
        port_rows.append((KIND_ONE, local(circuit.one), block_id,
                          block_id, f"{circuit_id_name}.$one"))
        for port in sorted(circuit.inputs):
            label(circuit.inputs[port], f"in:{circuit_id_name}.{port}")
            port_rows.append((KIND_INPUT, local(circuit.inputs[port]), block_id,
                              block_id, f"{circuit_id_name}.{port}"))
        for port in sorted(circuit.outputs):
            label(circuit.outputs[port], f"out:{circuit_id_name}.{port}")
            port_rows.append((KIND_OUTPUT, local(circuit.outputs[port]), block_id,
                              block_id, f"{circuit_id_name}.{port}"))

        package_base = sum((len(c.gates) + 3) // 4 for _, c in spec.circuits[:block_id])
        for index, gate in enumerate(circuit.gates):
            label(gate.y, f"g:{circuit_id_name}:{index}")
            gate_rows.append((local(gate.a), local(gate.b), local(gate.y),
                              block_id, block_id,
                              package_base + index // 4, index % 4 + 1))
        for index, text in enumerate(labels):
            wire_labels.append(text if text is not None
                               else f"{circuit_id_name}/w{index}")
        block_rows.append({
            "index": block_id,
            "name": circuit_id_name,
            "wires": max(indices) + 1,
            "gates": len(circuit.gates),
            "packages": (len(circuit.gates) + 3) // 4,
            "package_first": package_base,
            "max_logic_depth": circuit.resources()["max_logic_depth"],
        })

    circuits_by_id = {name: (index, circuit)
                      for index, (name, circuit) in enumerate(spec.circuits)}
    wire_count = sum(circuit_wire_counts) + 2 * len(spec.dff)

    q_wires = {}
    d_wires = {}
    for index, record in enumerate(spec.dff):
        q_wires[record["q"]] = sum(circuit_wire_counts) + index
        d_wires[record["d"]] = sum(circuit_wire_counts) + len(spec.dff) + index
        wire_labels.append(f"dff.q:{record['q']}")
    for index, record in enumerate(spec.dff):
        wire_labels.append(f"dff.d:{record['d']}")

    def resolve(endpoint: str) -> int:
        if endpoint in q_wires:
            return q_wires[endpoint]
        if endpoint in d_wires:
            return d_wires[endpoint]
        if "." in endpoint:
            circuit_name, port_name = endpoint.split(".", 1)
            if circuit_name not in circuits_by_id:
                raise ValueError(f"Unknown circuit in endpoint: {endpoint}")
            block_id, circuit = circuits_by_id[circuit_name]
            if port_name == "$zero":
                return circuit_offsets[block_id] + circuit.zero.index
            if port_name == "$one":
                return circuit_offsets[block_id] + circuit.one.index
            if port_name in circuit.inputs:
                return circuit_offsets[block_id] + circuit.inputs[port_name].index
            if port_name in circuit.outputs:
                return circuit_offsets[block_id] + circuit.outputs[port_name].index
        raise ValueError(f"Cannot resolve endpoint: {endpoint}")

    gate_drivers = {row[2] for row in gate_rows}
    constant_drivers = {row[1] for row in port_rows if row[0] in (KIND_ZERO, KIND_ONE)}
    link_targets = set()
    link_rows = []
    for kind_name, source, target in spec.links:
        if kind_name not in LINK_KINDS.values():
            raise ValueError(f"Unknown link kind: {kind_name}")
        kind = {"pre": LINK_PRE, "early": LINK_EARLY,
                "mid": LINK_MID, "post": LINK_POST}[kind_name]
        source_wire = resolve(source)
        target_wire = resolve(target)
        if target_wire in gate_drivers | constant_drivers | set(q_wires.values()) | link_targets:
            raise ValueError(f"Multiple drivers for wire {target_wire} ({target})")
        if target_wire >= wire_count:
            raise ValueError(f"Link target outside the wire array: {target}")
        link_targets.add(target_wire)
        link_rows.append((kind, source_wire, target_wire, 0, 0,
                          f"{source}->{target}"))

    for record in spec.dff:
        if record["d"] not in d_wires:
            raise ValueError(f"DFF {record['name']} has no D wire")
        if resolve(record["d"]) not in link_targets:
            raise ValueError(f"DFF {record['name']} D wire is not driven")

    dff_rows = []
    for record in spec.dff:
        initial = record["initial"]
        if initial not in INITIAL_LEVELS:
            raise ValueError(f"Invalid DFF initial level: {initial}")
        dff_rows.append((
            resolve(record["d"]), resolve(record["q"]), resolve(record["load"]),
            resolve(record["hold"]), resolve(record["clear"]),
            0, 0, 0, 0, initial,
        ))

    # One string table for port, link and DFF names.
    names = [row[4] for row in port_rows]
    names.extend(row[5] for row in link_rows)
    names.extend(record["name"] for record in spec.dff)
    string_table = bytearray()
    offsets = []
    for name in names:
        encoded = name.encode("utf-8")
        offsets.append((len(string_table), len(encoded)))
        string_table.extend(encoded)
    port_offsets = offsets[:len(port_rows)]
    link_offsets = offsets[len(port_rows):len(port_rows) + len(link_rows)]
    dff_offsets = offsets[len(port_rows) + len(link_rows):]

    package_count = sum((len(c.gates) + 3) // 4 for _, c in spec.circuits)
    header = HEADER.pack(
        MAGIC, VERSION, wire_count, len(gate_rows), len(spec.circuits),
        len(spec.circuits),
        sum(row[0] == KIND_INPUT for row in port_rows),
        sum(row[0] == KIND_OUTPUT for row in port_rows),
        sum(row[0] in (KIND_ZERO, KIND_ONE) for row in port_rows),
        package_count, len(dff_rows), len(link_rows),
    )
    binary = bytearray(header)
    for row in gate_rows:
        binary.extend(GATE.pack(*row))
    for (kind, wire, block_id, circuit_id, _), (offset, length) in zip(port_rows, port_offsets):
        binary.extend(PORT.pack(kind, wire, block_id, circuit_id, offset, length))
    for (kind, source, target, block_id, circuit_id, _), (offset, length) in zip(link_rows, link_offsets):
        binary.extend(LINK.pack(kind, source, target, block_id, circuit_id, offset, length))
    for row, (offset, length) in zip(dff_rows, dff_offsets):
        binary.extend(DFF.pack(*row[:5], offset, length, *row[7:]))
    binary.extend(string_table)
    binary_bytes = bytes(binary)

    binary_path = destination / "gate-machine-netlist.bin"
    manifest_path = destination / "gate-machine-netlist.manifest.json"
    with binary_path.open("xb") as stream:
        stream.write(binary_bytes)

    totals = {
        "kind": spec.kind,
        "width": spec.width,
        "circuits": len(spec.circuits),
        "wires": wire_count,
        "nand_gates": len(gate_rows),
        "ports": len(port_rows),
        "dff": len(dff_rows),
        "links": len(link_rows),
        "pre_links": sum(row[0] == LINK_PRE for row in link_rows),
        "early_links": sum(row[0] == LINK_EARLY for row in link_rows),
        "mid_links": sum(row[0] == LINK_MID for row in link_rows),
        "post_links": sum(row[0] == LINK_POST for row in link_rows),
        "packages": package_count,
        "max_logic_depth": max(
            (circuit.resources()["max_logic_depth"] for _, circuit in spec.circuits),
            default=0,
        ),
    }
    manifest = {
        "schema": SCHEMA,
        "generator": "tools/export_gate_machine.py",
        # One row per named NAND block/circuit.  block_id in every gate, port,
        # link and DFF row refers to this table, so packages are never silently
        # merged across logical owners.
        "blocks": block_rows,
        "format": {
            "binary_file": binary_path.name,
            "magic": MAGIC.decode("ascii"),
            "version": VERSION,
            "endian": "little",
            "header": "<8sIIIIIIIIIII",
            "gate_record": "<IIIIIII",
            "port_record": "<IIIIII",
            "link_record": "<IIIIIII",
            "dff_record": "<IIIIIIIIII",
            "string_table": "utf-8",
            "port_kinds": PORT_KINDS,
            "link_kinds": LINK_KINDS,
            "initial_levels": INITIAL_LEVELS,
            "binary_sha256": _sha256(binary_bytes),
            "binary_size": len(binary_bytes),
            "wire_count": wire_count,
            "gate_count": len(gate_rows),
            "block_count": len(spec.circuits),
            "circuit_count": len(spec.circuits),
            "input_count": sum(row[0] == KIND_INPUT for row in port_rows),
            "output_count": sum(row[0] == KIND_OUTPUT for row in port_rows),
            "constant_count": sum(row[0] in (KIND_ZERO, KIND_ONE) for row in port_rows),
            "port_count": len(port_rows),
            "package_count": package_count,
            "dff_count": len(dff_rows),
            "link_count": len(link_rows),
            "string_bytes": len(string_table),
            **totals,
        },
        "source_hashes": _source_hashes(),
        "slice": {
            "kind": spec.kind,
            "width": spec.width,
            "front_blocks": getattr(spec, "front_blocks", 1),
            "early_blocks": getattr(spec, "early_blocks", 0),
            "external_inputs": list(spec.external_inputs),
            "dff_names": [record["name"] for record in spec.dff],
        },
        "wire_labels": wire_labels,
        "timing": "zero-delay-edge-capture",
        "physical_pinout_verified": False,
        "verified": False,
        "timing_status": "unknown",
        "scope": "explicit NAND datapath with DFF capture and explicit links; "
                 "not a complete CPU, no guest execution, no gate delays, "
                 "no pinout, power or routing",
    }
    with manifest_path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(manifest, ensure_ascii=False, indent=2,
                                sort_keys=True) + "\n")
    return ExportResult(destination, binary_path, manifest_path, totals)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--kind", choices=(
        "adder", "kh", "fetch_decode", "memory", "address_bridge", "register_file",
        "microsequence", "alu52", "dram_control", "guest_io", "composite"),
        default="adder")
    parser.add_argument("--width", type=int, default=4,
                        help="adder data width; ignored for other kinds")
    args = parser.parse_args()
    if args.kind == "kh":
        spec = cpu_internal_netlist.build_kh_slice()
    elif args.kind == "fetch_decode":
        spec = cpu_internal_netlist.build_fetch_decode_slice()
    elif args.kind == "memory":
        spec = cpu_internal_netlist.build_memory_slice()
    elif args.kind == "address_bridge":
        from gate_address_bridge import build_address_bridge_slice
        spec = build_address_bridge_slice()
    elif args.kind == "register_file":
        from gate_register_file import build_register_file_slice
        spec = build_register_file_slice()
    elif args.kind == "microsequence":
        from gate_microsequence import build_microsequence_slice
        spec = build_microsequence_slice()
    elif args.kind == "alu52":
        from gate_alu52 import build_alu52_slice
        spec = build_alu52_slice()
    elif args.kind == "dram_control":
        from gate_dram_control import build_dram_control_slice
        spec = build_dram_control_slice()
    elif args.kind == "guest_io":
        from gate_guest_io import build_guest_io_slice
        spec = build_guest_io_slice()
    elif args.kind == "composite":
        from gate_composite import build_composite_slice
        spec = build_composite_slice()
    else:
        spec = cpu_internal_netlist.build_slice(args.width)
    result = export_slice(spec, args.output_dir)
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
