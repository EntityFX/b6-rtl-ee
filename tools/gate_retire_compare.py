"""Python wrapper for the C# retire-boundary differential comparer.

The comparison logic lives in ``tools/GateSimCSharp/GateRetireComparer.cs``.
This module only normalises JSON traces, invokes the opt-in C# JSON entry point,
and renders a report plus a machine-readable verdict.  It deliberately does not
reimplement the comparison in Python.

Usage (portable Python on Windows):

    python -X utf8 tools/gate_retire_compare.py gate.json oracle.json \
        --verdict-out verdict.json

A gate trace may be a native ``besm6-retire-trace-v1`` object or a
``besm6-gate-machine-run-v1`` report from GateSimCSharp.  An oracle trace may be
a native object or CSharpBridge checkpoint records.  Only boundaries with
explicit evidence are paired; a state hash or a command-boundary seed never
becomes a boundary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any

SIM = Path(__file__).resolve().parents[1]
SOURCE = SIM / "tools" / "GateSimCSharp" / "GateRetireComparer.cs"
VERDICT_SCHEMA = "besm6-gate-retire-verdict-v1"
READINESS_BEFORE = 38.4
READINESS_AFTER = 38.4
READINESS_DATE = "2026-11-29"

_STATUS_NAMES = {0: "Unknown", 1: "Executed", 2: "Mismatch", 3: "Verified"}
_DIMENSION_NAMES = {
    0: "Boundary",
    1: "Registers",
    2: "Word",
    3: "MemorySelection",
    4: "Carry",
    5: "Hazards",
    6: "Events",
}


class TraceFormatError(ValueError):
    """Raised when a trace cannot be normalised without inventing evidence."""


def load_json_records(path: str | os.PathLike[str]) -> Any:
    """Load JSON, including CSharpBridge's concatenated top-level objects."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        records: list[Any] = []
        depth = 0
        start = -1
        in_string = False
        escape = False
        for index, char in enumerate(text):
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                if depth == 0:
                    start = index
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0 and start >= 0:
                    records.append(json.loads(text[start:index + 1]))
                    start = -1
        if depth != 0 or not records:
            raise TraceFormatError(f"{path}: incomplete or invalid JSON")
        return records


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        return int(text, 0)
    raise TraceFormatError(f"expected an integer, got {value!r}")


def _as_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("one", "true", "1", "yes"):
            return True
        if text in ("zero", "false", "0", "no"):
            return False
    raise TraceFormatError(f"expected a boolean/LogicLevel, got {value!r}")


def is_hash_only(raw: Any) -> bool:
    """True when a document offers only digests/seeds, never a boundary."""
    if not isinstance(raw, dict) or "boundaries" in raw or "cpuTrace" in raw:
        return False
    hash_keys = ("stateSha256", "stateTrace", "command", "memorySha256")
    return any(key in raw for key in hash_keys)


def _base_trace(raw: dict[str, Any], source: str, notes: list[str]) -> dict[str, Any]:
    return {
        "schema": "besm6-retire-trace-v1",
        "source": source,
        "boundaries": [],
        "notes": notes,
    }


def normalize_trace(raw: Any, role: str) -> dict[str, Any]:
    """Convert a supported trace format to the C# comparer input shape."""
    if role not in ("gate", "oracle"):
        raise TraceFormatError(f"unknown trace role {role!r}")
    if isinstance(raw, dict) and "boundaries" in raw:
        boundaries = raw["boundaries"]
        if not isinstance(boundaries, list):
            raise TraceFormatError("boundaries must be a JSON array")
        notes = list(raw.get("notes") or [])
        return {
            "schema": raw.get("schema", "besm6-retire-trace-v1"),
            "source": raw.get("source", role),
            "boundaries": boundaries,
            "notes": notes,
        }
    if is_hash_only(raw):
        trace = _base_trace(raw, f"{role}-hash-only", [])
        trace["notes"].append(
            "hash-only evidence: stateSha256/stateTrace/command seeds are not retire boundaries")
        return trace
    if role == "gate" and isinstance(raw, dict) and raw.get("schema") == "besm6-gate-machine-run-v1":
        return _normalize_gate_report(raw)
    if role == "oracle":
        return _normalize_oracle_records(raw)
    raise TraceFormatError(
        f"{role}: unsupported trace format; supply boundaries or the known GateSim/CSharpBridge schema")


def _normalize_gate_report(raw: dict[str, Any]) -> dict[str, Any]:
    trace = _base_trace(raw, "gatesim-machine-report", [
        "normalised from besm6-gate-machine-run-v1 cpuTrace; only samples with retire=One become boundaries",
        "C/ApplyC/M, control bits 48/49, PVR/IZOP, page/bank selection and full carry chain are absent "
        "from this export and remain unknown",
        "memPhys is an 8-word window index, not a full 32K physical address",
    ])
    retire_index = 0
    for sample in raw.get("cpuTrace") or []:
        if _as_bool(sample.get("retire")) is not True:
            continue
        sample_retired = _as_int(sample.get("retired"))
        retire_index = sample_retired if sample_retired is not None else retire_index + 1
        word_value = _as_int(sample.get("memDout"))
        half = _as_int(sample.get("h"))
        trace["boundaries"].append({
            "id": f"retire:{retire_index}",
            "step": _as_int(sample.get("step")) or 0,
            "retireIndex": retire_index,
            "retired": True,
            "registers": {
                "k": _as_int(sample.get("k")),
                "a": _as_int(sample.get("a")),
                "y": _as_int(sample.get("y")),
                "r": _as_int(sample.get("r")),
                "c": None,
                "applyC": None,
                "h": _as_bool(sample.get("h")),
                "m": None,
            },
            "word": {
                "value50": word_value,
                "half": half,
                "control48": None,
                "control49": None,
            },
            "memory": {
                "logicalAddress": _as_int(sample.get("memAddr")),
                "physicalAddress": _as_int(sample.get("memPhys")),
                "bank": None,
                "page": None,
                "offset": None,
                "selectionSource": "gate-window-index",
            },
            "carry": None,
            "hazards": None,
            "events": None,
        })
    if not trace["boundaries"]:
        trace["notes"].append("no retire=One sample present; nothing was compared")
    return trace


def _normalize_oracle_records(raw: Any) -> dict[str, Any]:
    if isinstance(raw, list):
        records = raw
    elif isinstance(raw, dict):
        records = raw.get("records") or raw.get("trace") or [raw]
    else:
        raise TraceFormatError("oracle trace must be an object or an array of records")
    trace = _base_trace(raw, "csharp-functional-oracle", [
        "normalised from CSharpBridge functional checkpoint records",
        "functional oracle has no gate strobe, physical page map, control-bit 48/49 or carry-chain "
        "evidence; those dimensions remain unknown unless supplied in a native boundary trace",
        "word is the functional 48-bit dump; bits 48/49 are deliberately not invented",
    ])
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise TraceFormatError("oracle records must be JSON objects")
        step = _as_int(record.get("step")) or (index + 1)
        cpu = record.get("cpu") or {}
        if not isinstance(cpu, dict):
            raise TraceFormatError("oracle cpu must be a JSON object")
        right_half = _as_bool(cpu.get("rightHalf"))
        trace["boundaries"].append({
            "id": f"retire:{step}",
            "step": step,
            "retireIndex": step,
            "retired": True,
            "registers": {
                "k": _as_int(cpu.get("k")),
                "a": _as_int(cpu.get("a")),
                "y": _as_int(cpu.get("y")),
                "r": _as_int(cpu.get("r")),
                "c": _as_int(cpu.get("c")),
                "applyC": _as_bool(cpu.get("applyC")),
                "h": right_half,
                "m": [_as_int(value) for value in (cpu.get("m") or [])],
            },
            "word": {
                "value50": _as_int(record.get("word")),
                "half": 1 if right_half else (0 if right_half is False else None),
                "control48": None,
                "control49": None,
            },
            "memory": {
                "logicalAddress": _as_int(cpu.get("k")),
                "physicalAddress": None,
                "bank": None,
                "page": None,
                "offset": None,
                "selectionSource": "functional-logical-address",
            },
            "carry": None,
            "hazards": None,
            "events": None,
        })
    return trace


def status_name(value: Any) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return _STATUS_NAMES.get(value, "Unknown")
    return str(value)


def dimension_name(value: Any) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return _DIMENSION_NAMES.get(value, str(value))
    return str(value)


def prepare_cli(dotnet: str | None = None) -> tuple[str, Path]:
    """Build (and cache) the opt-in C# JSON entry point."""
    executable = dotnet or shutil.which("dotnet")
    if executable is None:
        raise RuntimeError("dotnet is not installed or not on PATH")
    if not SOURCE.is_file():
        raise RuntimeError(f"missing comparer source: {SOURCE}")
    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()[:16]
    root = Path(tempfile.gettempdir()) / "besm6-gate-retire-compare" / digest
    root.mkdir(parents=True, exist_ok=True)
    project = root / "GateRetireComparer.Cli.csproj"
    content = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net9.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <AssemblyName>GateRetireComparer.Cli</AssemblyName>
    <DefineConstants>$(DefineConstants);GATE_RETIRE_CLI</DefineConstants>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
    <InvariantGlobalization>true</InvariantGlobalization>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="{SOURCE}" />
  </ItemGroup>
</Project>
"""
    if not project.is_file() or project.read_text(encoding="utf-8") != content:
        project.write_text(content, encoding="utf-8")
        dll = root / "bin" / "Release" / "net9.0" / "GateRetireComparer.Cli.dll"
        if dll.is_file():
            dll.unlink()
    dll = root / "bin" / "Release" / "net9.0" / "GateRetireComparer.Cli.dll"
    if not dll.is_file():
        build = subprocess.run(
            [executable, "build", str(project), "-c", "Release", "--nologo", "-v", "quiet"],
            capture_output=True, text=True, encoding="utf-8", timeout=300)
        if build.returncode != 0:
            raise RuntimeError(f"C# comparer build failed: {build.stdout[-1500:]}{build.stderr[-1500:]}")
    return executable, dll


def _run_cli(dotnet: str, dll: Path, arguments: list[str],
             output_file: Path | None = None) -> dict[str, Any]:
    result = subprocess.run(
        [dotnet, str(dll), *arguments],
        capture_output=True, text=True, encoding="utf-8", timeout=300)
    if result.returncode != 0:
        raise RuntimeError(
            f"C# comparer failed ({result.returncode}): {result.stdout[-1500:]}{result.stderr[-1500:]}")
    if output_file is not None:
        return json.loads(output_file.read_text(encoding="utf-8"))
    return json.loads(result.stdout)


def self_test(dotnet: str | None = None) -> dict[str, Any]:
    """Run the C#-only synthetic pass/mismatch probe."""
    executable, dll = prepare_cli(dotnet)
    output = _run_cli(executable, dll, ["--self-test"])
    for key in ("pass", "mismatch"):
        if key in output:
            output[key + "Status"] = status_name(output[key].get("verdict"))
    return output


def _file_metadata(path: str | os.PathLike[str]) -> dict[str, Any]:
    file = Path(path)
    return {
        "path": str(file),
        "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
    }


def compare_files(gate_path: str | os.PathLike[str],
                  oracle_path: str | os.PathLike[str],
                  dotnet: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Normalise two trace files, run the C# comparer and build a verdict."""
    gate_raw = load_json_records(gate_path)
    oracle_raw = load_json_records(oracle_path)
    gate = normalize_trace(gate_raw, "gate")
    oracle = normalize_trace(oracle_raw, "oracle")
    executable, dll = prepare_cli(dotnet)
    with tempfile.TemporaryDirectory(prefix="gate-retire-compare-") as folder:
        gate_file = Path(folder) / "gate.json"
        oracle_file = Path(folder) / "oracle.json"
        output_file = Path(folder) / "comparison.json"
        gate_file.write_text(json.dumps(gate, ensure_ascii=False), encoding="utf-8")
        oracle_file.write_text(json.dumps(oracle, ensure_ascii=False), encoding="utf-8")
        comparison = _run_cli(executable, dll, [
            "--gate", str(gate_file), "--oracle", str(oracle_file), "--out", str(output_file)],
            output_file=output_file)

    status = status_name(comparison.get("verdict"))
    unknown_dimensions = []
    for boundary in comparison.get("boundaries") or []:
        for dimension in boundary.get("dimensions") or []:
            if dimension.get("status") == "unknown":
                unknown_dimensions.append({
                    "boundaryId": boundary.get("boundaryId"),
                    "dimension": dimension_name(dimension.get("dimension")),
                    "fields": dimension.get("unknownFields") or [],
                })
    verdict = {
        "schema": VERDICT_SCHEMA,
        "scope": "retire-boundary-differential-only",
        "status": status.lower(),
        "verified": status == "Verified",
        "hardwareOsBootProven": False,
        "timingStatus": "unknown",
        "readiness": {
            "beforePercent": READINESS_BEFORE,
            "afterPercent": READINESS_AFTER,
            "date": READINESS_DATE,
        },
        "counts": {
            "gateBoundaries": comparison.get("gateBoundaries"),
            "oracleBoundaries": comparison.get("oracleBoundaries"),
            "pairedBoundaries": comparison.get("pairedBoundaries"),
            "verifiedBoundaries": comparison.get("verifiedBoundaries"),
            "mismatchBoundaries": comparison.get("mismatchBoundaries"),
            "unknownBoundaries": comparison.get("unknownBoundaries"),
        },
        "mismatches": comparison.get("mismatches") or [],
        "unknownDimensions": unknown_dimensions,
        "notes": list(comparison.get("notes") or [])
        + list(gate.get("notes") or []) + list(oracle.get("notes") or []),
        "sources": {
            "gate": _file_metadata(gate_path),
            "oracle": _file_metadata(oracle_path),
        },
    }
    return comparison, verdict


def render_report(comparison: dict[str, Any], verdict: dict[str, Any]) -> str:
    lines = [
        "Gate retire-boundary differential",
        f"  verdict              : {verdict['status']} (verified={verdict['verified']})",
        f"  boundaries           : gate={verdict['counts']['gateBoundaries']} "
        f"oracle={verdict['counts']['oracleBoundaries']} "
        f"paired={verdict['counts']['pairedBoundaries']}",
        f"  verified boundaries  : {verdict['counts']['verifiedBoundaries']}",
        f"  mismatched boundaries: {verdict['counts']['mismatchBoundaries']}",
        f"  unknown boundaries   : {verdict['counts']['unknownBoundaries']}",
        "  readiness            : "
        f"{verdict['readiness']['beforePercent']}% -> "
        f"{verdict['readiness']['afterPercent']}% "
        f"({verdict['readiness']['date']})",
        "  hardwareOsBootProven : false",
        "  timingStatus         : unknown",
    ]
    if verdict["mismatches"]:
        lines.append("Mismatches:")
        for item in verdict["mismatches"]:
            detail = f" ({item['detail']})" if item.get("detail") else ""
            lines.append(
                f"  {item['boundaryId']}: {dimension_name(item.get('dimension'))}."
                f"{item['field']}: gate={item['gateValue']} "
                f"oracle={item['oracleValue']}{detail}")
    if verdict["unknownDimensions"]:
        lines.append("Unknown dimensions (not verified):")
        for item in verdict["unknownDimensions"]:
            fields = ", ".join(item["fields"]) or "<none>"
            lines.append(f"  {item['boundaryId']}: {item['dimension']}: {fields}")
    lines.append("Notes:")
    for note in verdict["notes"]:
        lines.append(f"  - {note}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gate", nargs="?", help="gate trace JSON")
    parser.add_argument("oracle", nargs="?", help="oracle trace JSON")
    parser.add_argument("--verdict-out", help="write machine-readable verdict JSON here")
    parser.add_argument("--json", action="store_true", help="print only the verdict JSON")
    parser.add_argument("--self-test", action="store_true",
                        help="run the C# synthetic pass/mismatch probe")
    parser.add_argument("--dotnet", help="path to the dotnet executable")
    args = parser.parse_args(argv)

    if args.self_test:
        output = self_test(args.dotnet)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0 if output.get("passStatus") == "Verified" and output.get("mismatchStatus") == "Mismatch" else 1
    if args.gate is None or args.oracle is None:
        parser.error("gate and oracle trace paths are required")
    try:
        comparison, verdict = compare_files(args.gate, args.oracle, args.dotnet)
    except (RuntimeError, TraceFormatError, OSError, json.JSONDecodeError) as error:
        print(f"gate_retire_compare: {error}", file=sys.stderr)
        return 2

    if args.verdict_out:
        Path(args.verdict_out).write_text(
            json.dumps(verdict, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
    else:
        print(render_report(comparison, verdict))
    return {"verified": 0, "mismatch": 1}.get(verdict["status"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
