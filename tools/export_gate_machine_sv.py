"""Export a v3 gate-machine netlist directory as deterministic SystemVerilog.

The input is the directory produced by ``tools/export_gate_machine.py``:
``gate-machine-netlist.manifest.json`` plus its binary netlist.  The generated
``besm6_gate_machine`` module mirrors the C# ``GateMachine.Evaluate`` phase
order and ``GateMachine.ResolveNext`` four-state DFF capture rule.  It is a
text-level hardware description only: no simulation, synthesis, timing,
pinout, power, guest execution or verified OS behaviour is implied.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
from dataclasses import dataclass
from typing import Any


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

INITIAL_SV = {0: "1'b0", 1: "1'b1", 2: "1'bx"}

# SV identifiers must not collide with the fixed ports or common keywords.
_SV_KEYWORDS = {
    "always", "always_comb", "always_ff", "assign", "begin", "case", "default",
    "else", "end", "endcase", "endfunction", "endmodule", "for", "function",
    "if", "input", "logic", "module", "output", "parameter", "localparam",
    "posedge", "reg", "rst", "wire", "clk",
}


@dataclass(frozen=True)
class GateRecord:
    a: int
    b: int
    y: int
    block: int
    circuit: int
    package: int
    section: int


@dataclass(frozen=True)
class PortRecord:
    kind: int
    wire: int
    block: int
    circuit: int
    name: str


@dataclass(frozen=True)
class LinkRecord:
    kind: int
    source: int
    target: int
    block: int
    circuit: int
    name: str


@dataclass(frozen=True)
class DffRecord:
    d: int
    q: int
    load: int
    hold: int
    clear: int
    name: str
    block: int
    circuit: int
    initial: int


@dataclass
class Netlist:
    directory: Path
    binary_path: Path
    manifest_path: Path
    binary: bytes
    manifest_bytes: bytes
    manifest: dict[str, Any]
    binary_sha256: str
    magic: bytes
    version: int
    wire_count: int
    gate_count: int
    block_count: int
    circuit_count: int
    input_count: int
    output_count: int
    constant_count: int
    package_count: int
    dff_count: int
    link_count: int
    gates: list[GateRecord]
    ports: list[PortRecord]
    links: list[LinkRecord]
    dffs: list[DffRecord]
    external_inputs: list[str]
    front_blocks: int
    early_blocks: int
    kind: str
    width: int


def _require_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object")
    return value


def _require_str(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    return value


def _as_u32(value: Any, label: str) -> int:
    if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
        raise ValueError(f"{label} must be a uint32")
    return value


def _as_int(value: Any, label: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{label} must be an integer")
    return value


def _read_name(table: bytes, offset: int, length: int, label: str) -> str:
    if offset < 0 or length < 0 or offset + length > len(table):
        raise ValueError(f"{label} has an invalid string-table range")
    try:
        return table[offset:offset + length].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{label} name is not UTF-8") from exc


def load_netlist(netlist_dir: str | Path) -> Netlist:
    """Read and validate a v3 gate-machine netlist without any C# dependency."""
    directory = Path(netlist_dir)
    manifest_path = directory / "gate-machine-netlist.manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest is missing: {manifest_path}")

    manifest_bytes = manifest_path.read_bytes()
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot parse manifest {manifest_path}: {exc}") from exc
    manifest = _require_mapping(manifest, "manifest")
    if manifest.get("schema") != SCHEMA:
        raise ValueError(f"Unsupported manifest schema: {manifest.get('schema')!r}")

    fmt = _require_mapping(manifest.get("format"), "manifest.format")
    binary_name = _require_str(fmt.get("binary_file"), "format.binary_file")
    if (not binary_name or "/" in binary_name or "\\" in binary_name
            or Path(binary_name).name != binary_name):
        raise ValueError(f"Unsafe binary_file in manifest: {binary_name!r}")
    binary_path = directory / binary_name
    if not binary_path.is_file():
        raise FileNotFoundError(f"Binary netlist is missing: {binary_path}")
    binary = binary_path.read_bytes()

    if _require_str(fmt.get("magic"), "format.magic") != MAGIC.decode("ascii"):
        raise ValueError("Manifest magic differs from BESMGATE")
    if _as_u32(fmt.get("version"), "format.version") != VERSION:
        raise ValueError("Manifest version differs from v3")
    if _require_str(fmt.get("endian"), "format.endian") != "little":
        raise ValueError("Only little-endian v3 netlists are supported")

    binary_sha256 = hashlib.sha256(binary).hexdigest()
    expected_sha256 = _require_str(
        fmt.get("binary_sha256"), "format.binary_sha256").lower()
    if binary_sha256 != expected_sha256:
        raise ValueError(
            f"binary SHA-256 mismatch: {binary_sha256} != {expected_sha256}")

    if len(binary) < HEADER.size:
        raise ValueError("Binary netlist is shorter than its header")
    (magic, version, wire_count, gate_count, block_count, circuit_count,
     input_count, output_count, constant_count, package_count, dff_count,
     link_count) = HEADER.unpack_from(binary, 0)
    if magic != MAGIC:
        raise ValueError(f"Unexpected binary magic: {magic!r}")
    if version != VERSION:
        raise ValueError(f"Unsupported binary version: {version}")

    header_counts = {
        "wire_count": wire_count,
        "gate_count": gate_count,
        "block_count": block_count,
        "circuit_count": circuit_count,
        "input_count": input_count,
        "output_count": output_count,
        "constant_count": constant_count,
        "package_count": package_count,
        "dff_count": dff_count,
        "link_count": link_count,
    }
    for key, value in header_counts.items():
        manifest_value = _as_u32(fmt.get(key), f"format.{key}")
        if manifest_value != value:
            raise ValueError(f"manifest {key} mismatch: {manifest_value} != {value}")

    port_count = input_count + output_count + constant_count
    if "port_count" in fmt and _as_u32(fmt["port_count"], "format.port_count") != port_count:
        raise ValueError("manifest port_count mismatch")
    fixed_length = (HEADER.size + gate_count * GATE.size
                    + port_count * PORT.size + link_count * LINK.size
                    + dff_count * DFF.size)
    if len(binary) < fixed_length:
        raise ValueError("Binary netlist is shorter than its fixed records")
    string_table = binary[fixed_length:]
    if "string_bytes" in fmt and _as_u32(fmt["string_bytes"], "format.string_bytes") != len(string_table):
        raise ValueError("manifest string_bytes mismatch")

    gates: list[GateRecord] = []
    gate_drivers: set[int] = set()
    gate_offset = HEADER.size
    for index in range(gate_count):
        a, b, y, block, circuit, package, section = GATE.unpack_from(
            binary, gate_offset + index * GATE.size)
        if y >= wire_count or a >= wire_count or b >= wire_count:
            raise ValueError(f"Gate {index} points outside the wire array")
        if a >= y or b >= y:
            raise ValueError(f"Gate {index} is not topologically ordered")
        if y in gate_drivers:
            raise ValueError(f"Gate {index} has a multiply driven output wire")
        if block >= block_count:
            raise ValueError(f"Gate {index} has an out-of-range block id")
        if package >= package_count or section not in (1, 2, 3, 4):
            raise ValueError(f"Gate {index} has an invalid package section")
        gate_drivers.add(y)
        gates.append(GateRecord(a, b, y, block, circuit, package, section))

    ports: list[PortRecord] = []
    kind_counts = {KIND_INPUT: 0, KIND_OUTPUT: 0, KIND_ZERO: 0, KIND_ONE: 0}
    port_offset = gate_offset + gate_count * GATE.size
    for index in range(port_count):
        kind, wire, block, circuit, name_offset, name_len = PORT.unpack_from(
            binary, port_offset + index * PORT.size)
        if kind not in kind_counts:
            raise ValueError(f"Port {index} has unknown kind {kind}")
        if wire >= wire_count:
            raise ValueError(f"Port {index} points outside the wire array")
        if block_count and block >= block_count:
            raise ValueError(f"Port {index} has an out-of-range block id")
        name = _read_name(string_table, name_offset, name_len, f"Port {index}")
        kind_counts[kind] += 1
        ports.append(PortRecord(kind, wire, block, circuit, name))
    expected_kind_counts = {
        KIND_INPUT: input_count, KIND_OUTPUT: output_count,
        KIND_ZERO: constant_count,
    }
    # constant_count is the sum of zero and one port records.
    if (kind_counts[KIND_ZERO] + kind_counts[KIND_ONE] != constant_count
            or kind_counts[KIND_INPUT] != expected_kind_counts[KIND_INPUT]
            or kind_counts[KIND_OUTPUT] != expected_kind_counts[KIND_OUTPUT]):
        raise ValueError("Port kind counts differ from the binary header")

    links: list[LinkRecord] = []
    link_targets: set[int] = set()
    link_offset = port_offset + port_count * PORT.size
    for index in range(link_count):
        kind, source, target, block, circuit, name_offset, name_len = LINK.unpack_from(
            binary, link_offset + index * LINK.size)
        if kind not in LINK_KINDS:
            raise ValueError(f"Link {index} has unknown kind {kind}")
        if source >= wire_count or target >= wire_count:
            raise ValueError(f"Link {index} points outside the wire array")
        if target in gate_drivers:
            raise ValueError(f"Link {index} targets a gate-driven wire")
        if target in link_targets:
            raise ValueError(f"Link {index} targets a multiply driven wire")
        name = _read_name(string_table, name_offset, name_len, f"Link {index}")
        link_targets.add(target)
        links.append(LinkRecord(kind, source, target, block, circuit, name))

    dffs: list[DffRecord] = []
    q_wires: set[int] = set()
    dff_names: set[str] = set()
    dff_offset = link_offset + link_count * LINK.size
    for index in range(dff_count):
        (d, q, load, hold, clear, name_offset, name_len,
         block, circuit, initial) = DFF.unpack_from(binary, dff_offset + index * DFF.size)
        if any(wire >= wire_count for wire in (d, q, load, hold, clear)):
            raise ValueError(f"DFF {index} points outside the wire array")
        if d not in link_targets:
            raise ValueError(f"DFF {index} D wire is not driven by a link")
        if q in q_wires or q in gate_drivers or q in link_targets:
            raise ValueError(f"DFF {index} Q wire is multiply driven")
        if initial not in INITIAL_SV:
            raise ValueError(f"DFF {index} has invalid initial level {initial}")
        name = _read_name(string_table, name_offset, name_len, f"DFF {index}")
        if name in dff_names:
            raise ValueError(f"Duplicate DFF name: {name}")
        dff_names.add(name)
        q_wires.add(q)
        dffs.append(DffRecord(d, q, load, hold, clear, name, block, circuit, initial))

    constant_wires = {p.wire for p in ports if p.kind in (KIND_ZERO, KIND_ONE)}
    if constant_wires & (gate_drivers | link_targets):
        raise ValueError("A constant wire has another driver")

    labels = manifest.get("wire_labels")
    if not isinstance(labels, list) or len(labels) != wire_count:
        raise ValueError("wire_labels length differs from wire_count")

    slice_obj = _require_mapping(manifest.get("slice"), "manifest.slice")
    external_raw = slice_obj.get("external_inputs")
    if not isinstance(external_raw, list):
        raise ValueError("slice.external_inputs must be a list")
    input_by_name: dict[str, PortRecord] = {}
    for port in ports:
        if port.kind == KIND_INPUT:
            if port.name in input_by_name:
                raise ValueError(f"Duplicate input port: {port.name}")
            input_by_name[port.name] = port
    external_inputs: list[str] = []
    for index, value in enumerate(external_raw):
        name = _require_str(value, f"slice.external_inputs[{index}]")
        if name not in input_by_name:
            raise ValueError(f"External input {name!r} is not a declared input port")
        external_inputs.append(name)

    front_blocks = _as_int(slice_obj.get("front_blocks", 1), "slice.front_blocks")
    early_blocks = _as_int(slice_obj.get("early_blocks", 0), "slice.early_blocks")
    if not 1 <= front_blocks <= block_count:
        raise ValueError(f"Invalid front_blocks {front_blocks} for {block_count} blocks")
    if not 0 <= early_blocks <= front_blocks:
        raise ValueError(f"Invalid early_blocks {early_blocks} for {front_blocks} front blocks")
    kind = _require_str(slice_obj.get("kind", "adder"), "slice.kind")
    width = _as_int(slice_obj.get("width", 0), "slice.width")

    return Netlist(
        directory=directory,
        binary_path=binary_path,
        manifest_path=manifest_path,
        binary=binary,
        manifest_bytes=manifest_bytes,
        manifest=manifest,
        binary_sha256=binary_sha256,
        magic=magic,
        version=version,
        wire_count=wire_count,
        gate_count=gate_count,
        block_count=block_count,
        circuit_count=circuit_count,
        input_count=input_count,
        output_count=output_count,
        constant_count=constant_count,
        package_count=package_count,
        dff_count=dff_count,
        link_count=link_count,
        gates=gates,
        ports=ports,
        links=links,
        dffs=dffs,
        external_inputs=external_inputs,
        front_blocks=front_blocks,
        early_blocks=early_blocks,
        kind=kind,
        width=width,
    )


def sanitize_identifier(name: str) -> str:
    """Map a hierarchical netlist name to a flat, legal-looking SV identifier."""
    sanitized = re.sub(r"[^A-Za-z0-9]", "_", name)
    if not sanitized:
        sanitized = "_unnamed"
    if sanitized[0].isdigit():
        sanitized = "_" + sanitized
    if sanitized in _SV_KEYWORDS:
        sanitized = "_" + sanitized
    return sanitized


def _claim_identifier(base: str, reserved: set[str], suffix: str) -> str:
    """Return a unique module-port name, keeping the plain name when possible."""
    candidate = base
    counter = 1
    while candidate in reserved:
        candidate = f"{base}_{suffix}"
        if counter > 1:
            candidate = f"{candidate}{counter}"
        counter += 1
    reserved.add(candidate)
    return candidate


def _module_port_lists(netlist: Netlist) -> tuple[
        list[tuple[PortRecord, str]], list[tuple[str, str, int]], list[tuple[str, str, int]]]:
    """Return constants, external inputs and outputs for the module interface."""
    reserved = {
        "clk", "rst", "w", "q", "WIRE_COUNT", "DFF_COUNT",
        "options_mask", "resolve_next",
    }
    input_by_name = {p.name: p for p in netlist.ports if p.kind == KIND_INPUT}

    constants: list[tuple[PortRecord, str]] = []
    for port in netlist.ports:
        if port.kind == KIND_ZERO:
            constants.append((port, "1'b0"))
        elif port.kind == KIND_ONE:
            constants.append((port, "1'b1"))

    externals: list[tuple[str, str, int]] = []
    for name in netlist.external_inputs:
        base = sanitize_identifier(name)
        sv_name = _claim_identifier(base, reserved, "in")
        externals.append((name, sv_name, input_by_name[name].wire))

    outputs: list[tuple[str, str, int]] = []
    for port in netlist.ports:
        if port.kind != KIND_OUTPUT:
            continue
        base = sanitize_identifier(port.name)
        sv_name = _claim_identifier(base, reserved, "out")
        outputs.append((port.name, sv_name, port.wire))
    return constants, externals, outputs


_FUNCTIONS_SV = """\
function automatic logic [1:0] options_mask(input logic value);
  case (value)
    1'b0: options_mask = 2'b01;
    1'b1: options_mask = 2'b10;
    default: options_mask = 2'b11;
  endcase
endfunction

function automatic logic resolve_next(
  input logic d,
  input logic load,
  input logic hold,
  input logic clear,
  input logic old
);
  logic [1:0] dm, lm, hm, cm, om;
  logic has_zero, has_one;
  logic next_value;

  dm = options_mask(d);
  lm = options_mask(load);
  hm = options_mask(hold);
  cm = options_mask(clear);
  om = options_mask(old);
  has_zero = 1'b0;
  has_one = 1'b0;
  next_value = 1'bx;

  for (int ci = 0; ci < 2; ci++) begin
    if (((cm >> ci) & 1'b1) == 1'b1) begin
      for (int hi = 0; hi < 2; hi++) begin
        if (((hm >> hi) & 1'b1) == 1'b1) begin
          for (int li = 0; li < 2; li++) begin
            if (((lm >> li) & 1'b1) == 1'b1) begin
              for (int di = 0; di < 2; di++) begin
                if (((dm >> di) & 1'b1) == 1'b1) begin
                  for (int oi = 0; oi < 2; oi++) begin
                    if (((om >> oi) & 1'b1) == 1'b1) begin
                      // clear > hold > load > old, as in C# ResolveNext.
                      if (ci == 1) begin
                        next_value = 1'b0;
                      end else if (hi == 1) begin
                        next_value = (oi == 0) ? 1'b0 : 1'b1;
                      end else if (li == 1) begin
                        next_value = (di == 0) ? 1'b0 : 1'b1;
                      end else begin
                        next_value = (oi == 0) ? 1'b0 : 1'b1;
                      end
                      if (next_value === 1'b0) begin
                        has_zero = 1'b1;
                      end else if (next_value === 1'b1) begin
                        has_one = 1'b1;
                      end
                    end
                  end
                end
              end
            end
          end
        end
      end
    end
  end

  if ((has_zero == 1'b1) && (has_one == 1'b0)) begin
    resolve_next = 1'b0;
  end else if ((has_one == 1'b1) && (has_zero == 1'b0)) begin
    resolve_next = 1'b1;
  end else begin
    resolve_next = 1'bx;
  end
endfunction
"""


def generate_sv(netlist: Netlist) -> str:
    """Render one deterministic SystemVerilog module from a parsed netlist."""
    constants, externals, outputs = _module_port_lists(netlist)
    lines: list[str] = [
        "// Generated by tools/export_gate_machine_sv.py; text-level export only.",
        f"// source binary sha256: {netlist.binary_sha256}",
        f"// source binary name: {netlist.binary_path.name}",
        f"// manifest name: {netlist.manifest_path.name}",
        f"// manifest slice: {netlist.kind} width={netlist.width}",
        f"// wires: {netlist.wire_count}",
        f"// gates: {len(netlist.gates)}",
        f"// ports: {len(netlist.ports)}",
        f"// links: {len(netlist.links)}",
        f"// dff: {len(netlist.dffs)}",
        f"// blocks: {netlist.block_count}",
        f"// packages: {netlist.package_count}",
        f"// front_blocks: {netlist.front_blocks}",
        f"// early_blocks: {netlist.early_blocks}",
        "// verified=false",
        "// timingStatus=unknown",
        "// guest execution not included",
        "// no primary pinout/power/timing",
        "",
    ]

    declarations = ["  input logic clk", "  input logic rst"]
    declarations.extend(f"  input logic {sv_name}" for _, sv_name, _ in externals)
    declarations.extend(f"  output logic {sv_name}" for _, sv_name, _ in outputs)
    lines.append("module besm6_gate_machine (")
    for index, declaration in enumerate(declarations):
        suffix = "," if index + 1 < len(declarations) else ""
        lines.append(declaration + suffix)
    lines.append(");")
    lines.append("")
    lines.append(f"  localparam int WIRE_COUNT = {netlist.wire_count};")
    lines.append(f"  localparam int DFF_COUNT = {len(netlist.dffs)};")
    lines.append("  logic w [0:WIRE_COUNT-1];")
    lines.append("  logic q [0:DFF_COUNT-1];")
    lines.append("")

    for line in _FUNCTIONS_SV.rstrip("\n").splitlines():
        lines.append(("  " + line) if line else "")

    lines.append("")
    lines.append("  always_comb begin")
    lines.append("    // constants and external inputs")
    for port, level in constants:
        lines.append(f"    w[{port.wire}] = {level};")
    for _, sv_name, wire in externals:
        lines.append(f"    w[{wire}] = {sv_name};")

    lines.append("")
    lines.append("    // q wire aliases from q[]")
    for index, dff in enumerate(netlist.dffs):
        lines.append(f"    w[{dff.q}] = q[{index}];")

    links_by_kind = {
        kind: [link for link in netlist.links if link.kind == kind]
        for kind in (LINK_PRE, LINK_EARLY, LINK_MID, LINK_POST)
    }

    def emit_links(kind: int, comment: str) -> None:
        lines.append(f"    // {comment}")
        for link in links_by_kind[kind]:
            lines.append(f"    w[{link.target}] = w[{link.source}];")

    def emit_gates(label: str, start: int, stop: int, inclusive: bool = False) -> None:
        if inclusive:
            range_text = f"{start}..{stop} inclusive"
            blocks = range(start, stop + 1)
        elif stop > start:
            range_text = f"{start}..{stop - 1}"
            blocks = range(start, stop)
        else:
            range_text = f"{start}..none"
            blocks = range(0)
        lines.append(f"    // gates: {label}, blocks {range_text}")
        for block in blocks:
            for gate in netlist.gates:
                if gate.block == block:
                    lines.append(
                        f"    w[{gate.y}] = ~(w[{gate.a}] & w[{gate.b}]);")

    emit_links(LINK_PRE, "pre links")
    emit_gates("early", 0, netlist.early_blocks)
    emit_links(LINK_EARLY, "early links")
    emit_gates("front", netlist.early_blocks, netlist.front_blocks)
    emit_links(LINK_MID, "mid links")
    emit_gates("remaining", netlist.front_blocks, netlist.block_count, inclusive=True)
    emit_links(LINK_POST, "post links")
    lines.append("  end")
    lines.append("")

    lines.append("  always_ff @(posedge clk or posedge rst) begin")
    lines.append("    if (rst) begin")
    for index, dff in enumerate(netlist.dffs):
        lines.append(f"      q[{index}] <= {INITIAL_SV[dff.initial]};")
    lines.append("    end else begin")
    for index, dff in enumerate(netlist.dffs):
        lines.append(
            f"      q[{index}] <= resolve_next(w[{dff.d}], w[{dff.load}], "
            f"w[{dff.hold}], w[{dff.clear}], q[{index}]);")
    lines.append("    end")
    lines.append("  end")
    lines.append("")

    lines.append("  // outputs")
    for _, sv_name, wire in outputs:
        lines.append(f"  assign {sv_name} = w[{wire}];")
    lines.append("endmodule")
    return "\n".join(lines) + "\n"


def build_summary(netlist: Netlist) -> dict[str, Any]:
    """Build the JSON summary written by ``--summary``."""
    _, externals, outputs = _module_port_lists(netlist)
    fmt = netlist.manifest.get("format", {})
    hashes = {
        "binary_sha256": netlist.binary_sha256,
        "manifest_sha256": hashlib.sha256(netlist.manifest_bytes).hexdigest(),
        "generator_sources": netlist.manifest.get("source_hashes", {}),
    }
    return {
        "schema": SCHEMA,
        "manifest_name": netlist.manifest_path.name,
        "binary_name": netlist.binary_path.name,
        "source_hashes": hashes,
        "counts": {
            "wires": netlist.wire_count,
            "gates": len(netlist.gates),
            "ports": len(netlist.ports),
            "links": len(netlist.links),
            "dff": len(netlist.dffs),
            "blocks": netlist.block_count,
            "packages": netlist.package_count,
        },
        "manifest_counts": {
            "wire_count": fmt.get("wire_count"),
            "gate_count": fmt.get("gate_count"),
            "port_count": fmt.get("port_count"),
            "link_count": fmt.get("link_count"),
            "dff_count": fmt.get("dff_count"),
            "block_count": fmt.get("block_count"),
            "package_count": fmt.get("package_count"),
        },
        "front_blocks": netlist.front_blocks,
        "early_blocks": netlist.early_blocks,
        "slice_kind": netlist.kind,
        "width": netlist.width,
        "port_names": {
            "external_inputs": [name for name, _, _ in externals],
            "sv_inputs": ["clk", "rst"] + [sv for _, sv, _ in externals],
            "outputs": [name for name, _, _ in outputs],
            "sv_outputs": [sv for _, sv, _ in outputs],
        },
        "verified": False,
        "timingStatus": "unknown",
    }


def _write_text(path: Path, text: str, force: bool, label: str) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing {label}: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w" if force else "x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-n", "--netlist-dir", type=Path, required=True,
                        help="Directory produced by tools/export_gate_machine.py")
    parser.add_argument("-o", "--out", type=Path, required=True,
                        help="Destination SystemVerilog file")
    parser.add_argument("--summary", type=Path,
                        help="Optional JSON summary destination")
    parser.add_argument("--force", action="store_true",
                        help="Overwrite existing output/summary files")
    args = parser.parse_args(argv)

    if args.summary is not None and args.summary.resolve() == args.out.resolve():
        parser.error("--summary must differ from --out")
    try:
        netlist = load_netlist(args.netlist_dir)
        sv_text = generate_sv(netlist)
        summary = build_summary(netlist)
        _write_text(args.out, sv_text, args.force, "output")
        if args.summary is not None:
            summary_text = json.dumps(summary, ensure_ascii=False, indent=2,
                                      sort_keys=True) + "\n"
            _write_text(args.summary, summary_text, args.force, "summary")
    except (OSError, ValueError) as exc:
        print(f"export_gate_machine_sv: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({
        "out": str(args.out),
        "summary": str(args.summary) if args.summary is not None else None,
        "binary_sha256": netlist.binary_sha256,
        "counts": summary["counts"],
        "verified": False,
        "timingStatus": "unknown",
    }, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
