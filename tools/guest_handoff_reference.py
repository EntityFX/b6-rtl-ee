#!/usr/bin/env python3
"""Read-only independent reference for a future guest handoff.

This module is an oracle, not a processor.  It reads already exported C#
fixture/reference files and compares pre-recorded state at two agreed
boundaries: load/prepared and STOP/final.  It never executes guest code, never
calls hardware/guest executors, never starts dotnet or a subprocess, and never
writes files.  In particular, a C# functional hosted reference is not proof of
a hardware OS boot and must not be substituted for a native guest result.

Frozen API:
    collect(fixture_dir, reference_dir) -> dict
    compare(actual, expected) -> list of diffs
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

SCHEMA = "guest-handoff-reference-v1"
WORD_BYTES = 6
WORD_COUNT = 32768
WORD_FORMAT = "word48-be6"
PHYSICAL_CONTROL_BITS_POLICY = "absent-in-functional-memory-do-not-invent"
HOSTED_REFERENCE_MODE = "csharp-functional-hosted-reference"
SUPPORTED_LOAD_KINDS = frozenset(
    ("raw-program", "assembler-program", "hosted-monsys-bootstrap")
)

_MISSING = object()

_SUPERVISOR_REASON = (
    "CSharpBridge CpuState() exports only K/A/Y/R/C/ApplyC/H and M0..M15; "
    "it does not export SupervisorControl special registers M23/M26/M27. "
    "The Dubna reference profile has no Supervisor instance."
)
_TRACE_REASON = (
    "The exported directories contain no InstructionTrace/.mem trace file; "
    "per-step expected boundaries do not exist in these exports."
)
_MEDIA_REASON = (
    "reference.json records final memory and output only; no post-run "
    "snapshot or SHA-256 of disk/drum images is exported."
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def _checked_file(root: Path, description: dict) -> bytes:
    """Read a manifest-described file and verify its format/hash, without writing."""
    name = description.get("file")
    if not isinstance(name, str):
        raise ValueError("Export descriptor has no file name")
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Fixture file escapes its directory")
    data = path.read_bytes()
    expected_sha = description.get("sha256")
    if not isinstance(expected_sha, str) or _sha256_bytes(data) != expected_sha:
        raise ValueError(f"SHA256 mismatch: {path.name}")
    if description.get("format") != WORD_FORMAT:
        raise ValueError(f"Unsupported word format: {path.name}")
    words = description.get("words")
    if type(words) is not int or words < 0 or len(data) != words * WORD_BYTES:
        raise ValueError(f"Word count/size mismatch: {path.name}")
    return data


def _words(data: bytes) -> list[int]:
    return [
        int.from_bytes(data[offset:offset + WORD_BYTES], "big")
        for offset in range(0, len(data), WORD_BYTES)
    ]


def _available(value: Any) -> dict:
    return {"value": value, "status": "available", "reason": None}


def _unavailable(status: str, reason: str) -> dict:
    if status == "available":
        raise ValueError("unavailable field cannot have available status")
    return {"value": None, "status": status, "reason": reason}


def _uint(value: Any, bits: int, name: str) -> int:
    if type(value) is not int or not 0 <= value < (1 << bits):
        raise ValueError(f"Invalid {name}: {value!r}")
    return value


def _flag(value: Any, name: str) -> int:
    if type(value) is not bool:
        raise ValueError(f"{name} must be a boolean")
    return int(value)


def _m_bank(cpu: dict) -> list[int]:
    values = cpu.get("m")
    if not isinstance(values, list) or len(values) != 16:
        raise ValueError("CPU export must contain exactly M0..M15")
    if any(type(value) is not int or not 0 <= value < (1 << 15)
           for value in values):
        raise ValueError("Invalid M register value")
    if values[0] != 0:
        raise ValueError("M0 must be the constant zero")
    return list(values)


def _registers(cpu: dict, m: list[int], *, supervisor_status: str) -> dict:
    """M14 is a view of m[14], not a second storage location."""
    return {
        "K": _available(_uint(cpu.get("k"), 15, "K")),
        "H": _available(_flag(cpu.get("rightHalf"), "rightHalf")),
        "A": _available(_uint(cpu.get("a"), 48, "A")),
        "Y": _available(_uint(cpu.get("y"), 48, "Y")),
        "R": _available(_uint(cpu.get("r"), 6, "R")),
        "C": _available(_uint(cpu.get("c"), 15, "C")),
        "ApplyC": _available(_flag(cpu.get("applyC"), "applyC")),
        "M14": _available(m[14]),
        "M23": _unavailable(supervisor_status, _SUPERVISOR_REASON),
        "M26": _unavailable(supervisor_status, _SUPERVISOR_REASON),
        "M27": _unavailable(supervisor_status, _SUPERVISOR_REASON),
    }


def _memory(data: bytes, description: dict) -> dict:
    return {
        "words": description["words"],
        "format": description["format"],
        "sha256": description["sha256"],
        "data": _words(data),
        "status": "available",
        "reason": None,
    }


def _output(text: str, *, status: str = "available", reason: str | None = None) -> dict:
    return {
        "value": text,
        "length": len(text),
        "sha256": _sha256_text(text),
        "status": status,
        "reason": reason,
    }


def _media(fixture_root: Path, descriptors: Any) -> dict:
    if not isinstance(descriptors, list):
        raise ValueError("Fixture media must be a list")
    items = []
    seen = set()
    for description in descriptors:
        if not isinstance(description, dict):
            raise ValueError("Invalid media descriptor")
        key = (description.get("kind"), description.get("unit"))
        if key in seen:
            raise ValueError(f"Duplicate media unit: {key!r}")
        seen.add(key)
        data = _checked_file(fixture_root, description)
        if len(data) != description["words"] * WORD_BYTES:
            raise ValueError("Media image size mismatch")
        items.append({
            "kind": description["kind"],
            "unit": description["unit"],
            "volumeId": description.get("volumeId"),
            "readOnly": description.get("readOnly"),
            "words": description["words"],
            "file": description["file"],
            "sha256": description["sha256"],
            "format": description["format"],
            "verified": True,
        })
    return {"status": "available", "items": items, "reason": None}


def _origin(fixture: dict, reference: dict) -> tuple[str, bool, list[str]]:
    mode = reference.get("mode")
    hardware_boot = bool(reference.get("hardwareOsBootProven", False))
    explicit = reference.get("origin")
    if isinstance(explicit, dict) and explicit.get("kind") in (
            "functional_hosted", "native_guest", "unknown"):
        kind = explicit["kind"]
        hardware_boot = bool(explicit.get("hardwareOsBootProven", hardware_boot))
    elif mode == HOSTED_REFERENCE_MODE:
        kind = "functional_hosted"
    else:
        kind = "unknown"
    if kind == "functional_hosted":
        if hardware_boot:
            raise ValueError("Hosted reference cannot claim hardwareOsBootProven")
        if fixture.get("execution") != "not-executed":
            raise ValueError("Hosted fixture must be load-time only")
    evidence = [
        f"fixture.json:execution={fixture.get('execution')}",
        f"reference.json:mode={mode}",
        f"reference.json:hardwareOsBootProven={hardware_boot}",
        "tools/CSharpBridge/Program.cs:51-56 CpuState() has no supervisor specials",
        "tools/CSharpBridge/Program.cs:135-137 hosted functional reference",
    ]
    return kind, hardware_boot, evidence


def _result(reference: dict | None) -> dict:
    if reference is None:
        return _unavailable("not_started", "The load boundary precedes execution")
    result = reference.get("result")
    if not isinstance(result, dict):
        raise ValueError("reference.json has no result object")
    fields = {}
    for name in ("success", "stopped", "k", "instructions",
                 "errorMessage", "limitExceeded"):
        if name not in result:
            raise ValueError(f"reference.json result has no {name}")
        fields[name] = result[name]
    if type(fields["instructions"]) is not int or fields["instructions"] < 0:
        raise ValueError("Invalid result.instructions")
    return {"status": "available", "value": fields, "reason": None}


def _counters(instructions: int, *, started: bool) -> dict:
    if not started:
        return {
            "csharp_instructions": 0,
            "python_step": 0,
            "normalized_step": 0,
            "convention": "not_started",
        }
    # C# counts successfully completed guest instructions and does not count
    # the final STOP; the Python gate counts every attempted half-step, so the
    # same STOP boundary is step = instructions + 1.
    return {
        "csharp_instructions": instructions,
        "python_step": instructions + 1,
        "normalized_step": instructions + 1,
        "convention": (
            "C# instructions exclude final STOP; Python step includes it. "
            "Compare at normalized_step, never by raw counter equality."
        ),
    }


def collect(fixture_dir: str | Path, reference_dir: str | Path) -> dict:
    """Collect expected vectors from ready C# exports.  Read-only."""
    fixture_root = Path(fixture_dir).resolve()
    reference_root = Path(reference_dir).resolve()
    if not fixture_root.is_dir():
        raise FileNotFoundError(f"fixture directory not found: {fixture_root}")
    if not reference_root.is_dir():
        raise FileNotFoundError(f"reference directory not found: {reference_root}")

    fixture = _read_json(fixture_root / "fixture.json")
    if fixture.get("schema") != "besm6-csharp-fixture-v1":
        raise ValueError("Unsupported fixture schema")
    if fixture.get("physicalControlBits") != PHYSICAL_CONTROL_BITS_POLICY:
        raise ValueError("Unrecognised physical control-bit policy")
    if fixture.get("execution") != "not-executed":
        raise ValueError("Expected a load-time, unexecuted fixture")
    if bool(fixture.get("hardwareOsBootProven")):
        raise ValueError("A C# fixture cannot claim a hardware OS boot")
    if fixture.get("loadKind") not in SUPPORTED_LOAD_KINDS:
        raise ValueError("Unknown loader route")

    reference = _read_json(reference_root / "reference.json")
    origin_kind, hardware_boot, evidence = _origin(fixture, reference)
    source = fixture.get("source")
    if not isinstance(source, dict):
        raise ValueError("Fixture source metadata is missing")
    job_bytes = (fixture_root / "input.dub").read_bytes()
    if _sha256_bytes(job_bytes) != source.get("jobSha256"):
        raise ValueError("Job hash mismatch")

    initial_desc = fixture.get("memory")
    if not isinstance(initial_desc, dict):
        raise ValueError("Fixture memory descriptor is missing")
    initial_bytes = _checked_file(fixture_root, initial_desc)
    if initial_desc.get("words") != WORD_COUNT:
        raise ValueError("Only the 32K functional fixture is supported")
    initial_words = _words(initial_bytes)

    final_desc = reference.get("memory")
    if not isinstance(final_desc, dict):
        raise ValueError("Reference memory descriptor is missing")
    final_bytes = _checked_file(reference_root, final_desc)
    if final_desc.get("words") != WORD_COUNT:
        raise ValueError("Only the 32K functional reference is supported")
    reference_words = _words(final_bytes)

    load_cpu = fixture.get("cpu")
    stop_cpu = reference.get("cpu")
    if not isinstance(load_cpu, dict) or not isinstance(stop_cpu, dict):
        raise ValueError("CPU state is missing")
    load_m = _m_bank(load_cpu)
    stop_m = _m_bank(stop_cpu)

    media_load = _media(fixture_root, fixture.get("media"))
    load_vector = {
        "id": "load",
        "boundary": "prepared",
        "registers": _registers(
            load_cpu, load_m, supervisor_status="not_applicable"),
        "m_bank": load_m,
        "memory": _memory(initial_bytes, initial_desc),
        "output": _output("", reason="Execution has not started"),
        "media": media_load,
        "result": _result(None),
        "counters": _counters(0, started=False),
    }

    stop_result = _result(reference)
    instructions = stop_result["value"]["instructions"]
    stop_output = reference.get("output")
    if not isinstance(stop_output, str):
        raise ValueError("Reference output is missing")
    stop_vector = {
        "id": "stop",
        "boundary": "stop_completed",
        "registers": _registers(
            stop_cpu, stop_m, supervisor_status="not_exported"),
        "m_bank": stop_m,
        "memory": _memory(final_bytes, final_desc),
        "output": _output(stop_output),
        "media": {
            "status": "not_exported",
            "items": [],
            "reason": _MEDIA_REASON,
        },
        "result": stop_result,
        "counters": _counters(instructions, started=True),
    }
    if stop_result["value"]["k"] != stop_cpu.get("k"):
        raise ValueError("result.k differs from final CPU K")

    return {
        "schema": SCHEMA,
        "origin": {
            "kind": origin_kind,
            "hardwareOsBootProven": hardware_boot,
            "evidence": evidence,
        },
        "source": {
            "fixture_dir": str(fixture_root),
            "reference_dir": str(reference_root),
            "load_kind": fixture.get("loadKind"),
            "reference_mode": reference.get("mode"),
            "requested_instruction_limit": reference.get(
                "requestedInstructionLimit"),
            "job_sha256": source.get("jobSha256"),
            "runtime_sha256": source.get("runtimeSha256"),
            "processor_sha256": source.get("processorSha256"),
        },
        "vectors": [load_vector, stop_vector],
        "unavailable": [
            {"field": "M23", "status": "not_exported", "reason": _SUPERVISOR_REASON},
            {"field": "M26", "status": "not_exported", "reason": _SUPERVISOR_REASON},
            {"field": "M27", "status": "not_exported", "reason": _SUPERVISOR_REASON},
            {"field": "trace.per_step", "status": "absent", "reason": _TRACE_REASON},
            {"field": "media.final", "status": "not_exported", "reason": _MEDIA_REASON},
        ],
        "provenance": [
            "tools/CSharpBridge/Program.cs:51-56 CpuState()",
            "tools/CSharpBridge/Program.cs:57-67 SaveMemory()",
            "tools/CSharpBridge/Program.cs:71-79 exported media descriptors",
            "tools/CSharpBridge/Program.cs:81-89 load-time fixture manifest",
            "tools/CSharpBridge/Program.cs:91-139 hosted functional reference",
            "docs/monsys-bootstrap.md:16-47 bootstrap words and table",
            "docs/w0-track-b-guest-handler.md:20-27 empty vector area, hosted route",
            "docs/s7-boot-status.md:42-45 C#/Python counter convention",
        ],
    }


def _wrapped(value: Any) -> tuple[Any, str, Any]:
    if isinstance(value, dict):
        status = value.get("status", "available")
        return value.get("value"), status, value.get("reason")
    return value, "available", None


def _plain(mapping: Any, key: str) -> Any:
    if isinstance(mapping, dict):
        return mapping.get(key, _MISSING)
    return _MISSING


def _diff(path: str, kind: str, expected: Any, actual: Any,
          reason: str | None = None) -> dict:
    result = {
        "path": path,
        "kind": kind,
        "expected": expected,
        "actual": actual,
    }
    if reason is not None:
        result["reason"] = reason
    return result


def _compare_registers(path: str, actual_regs: Any,
                       expected_regs: Any, diffs: list[dict]) -> None:
    if not isinstance(expected_regs, dict):
        return
    for name, expected_field in expected_regs.items():
        field_path = f"{path}.registers.{name}"
        expected_value, expected_status, _ = _wrapped(expected_field)
        actual_field = _plain(actual_regs, name)
        if actual_field is _MISSING:
            if expected_status == "available":
                diffs.append(_diff(field_path, "missing", expected_value, None))
            continue
        actual_value, actual_status, _ = _wrapped(actual_field)
        if expected_status != "available":
            if actual_status == "available" or actual_value is not None:
                diffs.append(_diff(
                    field_path, "unverifiable_claim", None, actual_value,
                    "Expected reference marks this field unavailable"))
            continue
        if actual_status != "available":
            diffs.append(_diff(
                field_path, "missing", expected_value, actual_value,
                f"actual status={actual_status}"))
            continue
        if actual_value != expected_value:
            diffs.append(_diff(field_path, "value", expected_value, actual_value))


def _compare_m_bank(path: str, actual_vector: Any,
                    expected_vector: Any, diffs: list[dict]) -> None:
    expected_bank = _plain(expected_vector, "m_bank")
    if not isinstance(expected_bank, list):
        return
    actual_bank = _plain(actual_vector, "m_bank")
    bank_path = f"{path}.m_bank"
    if not isinstance(actual_bank, list):
        diffs.append(_diff(bank_path, "missing", len(expected_bank), None))
        return
    if len(actual_bank) != len(expected_bank):
        diffs.append(_diff(bank_path, "value", len(expected_bank), len(actual_bank)))
        return
    for index, (expected, actual) in enumerate(zip(expected_bank, actual_bank)):
        if actual != expected:
            diffs.append(_diff(f"{bank_path}[{index}]", "value", expected, actual))


def _compare_memory(path: str, actual_vector: Any,
                    expected_vector: Any, diffs: list[dict]) -> None:
    expected_memory = _plain(expected_vector, "memory")
    if not isinstance(expected_memory, dict):
        return
    memory_path = f"{path}.memory"
    expected_status = expected_memory.get("status", "available")
    actual_memory = _plain(actual_vector, "memory")
    if expected_status != "available":
        if isinstance(actual_memory, dict) and (
                actual_memory.get("status") == "available"
                or actual_memory.get("items")):
            diffs.append(_diff(
                memory_path, "unverifiable_claim", None, actual_memory,
                "Expected reference has no memory data at this boundary"))
        return
    if not isinstance(actual_memory, dict):
        diffs.append(_diff(memory_path, "missing", expected_memory.get("sha256"), None))
        return
    expected_data = expected_memory.get("data")
    actual_data = actual_memory.get("data")
    if isinstance(expected_data, list) and isinstance(actual_data, list):
        if len(actual_data) != len(expected_data):
            diffs.append(_diff(
                f"{memory_path}.words", "value",
                len(expected_data), len(actual_data)))
            return
        for address, (expected, actual) in enumerate(zip(expected_data, actual_data)):
            if actual != expected:
                diffs.append(_diff(
                    f"{memory_path}.word[{address:05o}]", "value", expected, actual))
        return
    expected_sha = expected_memory.get("sha256")
    actual_sha = actual_memory.get("sha256")
    if actual_sha is _MISSING:
        diffs.append(_diff(f"{memory_path}.sha256", "missing", expected_sha, None))
    elif actual_sha != expected_sha:
        diffs.append(_diff(f"{memory_path}.sha256", "checksum",
                           expected_sha, actual_sha))


def _string_field(value: Any) -> tuple[Any, str]:
    if isinstance(value, str):
        return value, "available"
    if isinstance(value, dict):
        return value.get("value"), value.get("status", "available")
    return None, "missing"


def _compare_output(path: str, actual_vector: Any,
                    expected_vector: Any, diffs: list[dict]) -> None:
    expected_output = _plain(expected_vector, "output")
    if expected_output is None and "output" not in expected_vector:
        return
    output_path = f"{path}.output"
    expected_text, expected_status = _string_field(expected_output)
    actual_text, actual_status = _string_field(_plain(actual_vector, "output"))
    if expected_status != "available":
        if actual_status == "available" and actual_text is not None:
            diffs.append(_diff(
                output_path, "unverifiable_claim", None, actual_text,
                "Expected reference has no output at this boundary"))
        return
    if actual_status != "available" or actual_text is None:
        diffs.append(_diff(output_path, "missing",
                           _sha256_text(expected_text), None))
        return
    if actual_text != expected_text:
        diffs.append(_diff(
            output_path, "value",
            {"sha256": _sha256_text(expected_text), "length": len(expected_text)},
            {"sha256": _sha256_text(actual_text), "length": len(actual_text)}))


def _media_index(value: Any) -> tuple[str, dict]:
    if not isinstance(value, dict):
        return "missing", {}
    status = value.get("status", "available")
    items = value.get("items", [])
    if not isinstance(items, list):
        return status, {}
    indexed = {}
    for item in items:
        if isinstance(item, dict):
            indexed[(item.get("kind"), item.get("unit"))] = item
    return status, indexed


def _compare_media(path: str, actual_vector: Any,
                   expected_vector: Any, diffs: list[dict]) -> None:
    expected_media = _plain(expected_vector, "media")
    if expected_media is None and "media" not in expected_vector:
        return
    media_path = f"{path}.media"
    expected_status, expected_items = _media_index(expected_media)
    actual_status, actual_items = _media_index(_plain(actual_vector, "media"))
    if expected_status != "available":
        if actual_status == "available" or actual_items:
            diffs.append(_diff(
                media_path, "unverifiable_claim", None, actual_status,
                "Expected reference has no media snapshot at this boundary"))
        return
    for key, expected_item in expected_items.items():
        actual_item = actual_items.get(key)
        label = f"{key[0]}:{key[1]}"
        if actual_item is None:
            diffs.append(_diff(f"{media_path}[{label}]", "missing",
                               expected_item.get("sha256"), None))
            continue
        for field in ("volumeId", "readOnly", "words", "sha256", "format"):
            if field in expected_item and actual_item.get(field, _MISSING) != expected_item[field]:
                diffs.append(_diff(
                    f"{media_path}[{label}].{field}", "value",
                    expected_item[field], actual_item.get(field)))


def _compare_result(path: str, actual_vector: Any,
                    expected_vector: Any, diffs: list[dict]) -> None:
    expected_result = _plain(expected_vector, "result")
    if not isinstance(expected_result, dict):
        return
    result_path = f"{path}.result"
    expected_status = expected_result.get("status", "available")
    actual_result = _plain(actual_vector, "result")
    if expected_status != "available":
        if isinstance(actual_result, dict) and (
                actual_result.get("status") == "available"
                or actual_result.get("value") is not None):
            diffs.append(_diff(
                result_path, "unverifiable_claim", None, actual_result,
                "Expected reference has no execution result at this boundary"))
        return
    expected_value = expected_result.get("value", {})
    if not isinstance(actual_result, dict):
        diffs.append(_diff(result_path, "missing", expected_value, None))
        return
    actual_value = actual_result.get("value", actual_result)
    if not isinstance(actual_value, dict):
        diffs.append(_diff(result_path, "missing", expected_value, actual_value))
        return
    for name, expected in expected_value.items():
        actual = actual_value.get(name, _MISSING)
        if actual is _MISSING:
            diffs.append(_diff(f"{result_path}.{name}", "missing", expected, None))
        elif actual != expected:
            diffs.append(_diff(f"{result_path}.{name}", "value", expected, actual))


def _first_int(mapping: Any, names: tuple[str, ...]) -> int | None:
    for name in names:
        value = _plain(mapping, name)
        if type(value) is int:
            return value
    return None


def _normalized_step(counters: Any) -> int | None:
    if not isinstance(counters, dict):
        return None
    direct = _first_int(counters, ("normalized_step", "python_step", "step"))
    if direct is not None:
        return direct
    instructions = _first_int(
        counters, ("csharp_instructions", "instructions", "instructions_executed"))
    return None if instructions is None else instructions + 1


def _compare_counters(path: str, actual_vector: Any,
                      expected_vector: Any, diffs: list[dict]) -> None:
    expected_counters = _plain(expected_vector, "counters")
    if not isinstance(expected_counters, dict):
        return
    actual_counters = _plain(actual_vector, "counters")
    counter_path = f"{path}.counters"
    expected_step = expected_counters.get("normalized_step")
    actual_step = _normalized_step(actual_counters)
    if actual_step is None:
        diffs.append(_diff(f"{counter_path}.normalized_step", "missing",
                           expected_step, None))
    elif actual_step != expected_step:
        diffs.append(_diff(
            f"{counter_path}.normalized_step", "value",
            expected_step, actual_step,
            "C# instructions + final STOP must equal Python step"))
    if isinstance(actual_counters, dict) and expected_step:
        instructions = _first_int(
            actual_counters, ("csharp_instructions", "instructions",
                              "instructions_executed"))
        step = _first_int(actual_counters, ("python_step", "step"))
        if instructions is not None and step is not None and step != instructions + 1:
            diffs.append(_diff(
                f"{counter_path}.convention", "value",
                instructions + 1, step,
                "C# instructions exclude final STOP; Python step includes it"))


def _compare_vector(path: str, actual: Any, expected: Any,
                    diffs: list[dict]) -> None:
    if not isinstance(actual, dict):
        diffs.append(_diff(path, "missing", "vector object", None))
        return
    _compare_registers(path, actual.get("registers"), expected.get("registers"), diffs)
    _compare_m_bank(path, actual, expected, diffs)
    _compare_memory(path, actual, expected, diffs)
    _compare_output(path, actual, expected, diffs)
    _compare_media(path, actual, expected, diffs)
    _compare_result(path, actual, expected, diffs)
    _compare_counters(path, actual, expected, diffs)


def compare(actual: dict, expected: dict) -> list[dict]:
    """Compare an actual handoff snapshot against a collected reference.

    Only fields that the export can actually authorize are compared.  A value
    supplied for an unavailable expected field is reported as
    ``unverifiable_claim`` rather than silently passing or failing as a normal
    mismatch.  A functional hosted expectation cannot be declared equivalent
    to a native guest snapshot.
    """
    diffs: list[dict] = []
    if not isinstance(expected, dict) or expected.get("schema") != SCHEMA:
        diffs.append(_diff(
            "schema", "schema", SCHEMA,
            expected.get("schema") if isinstance(expected, dict) else None))
        return diffs
    if not isinstance(actual, dict):
        return [_diff("actual", "missing", "dict", type(actual).__name__)]

    expected_origin = expected.get("origin", {})
    actual_origin = actual.get("origin", _MISSING)
    if actual_origin is _MISSING:
        diffs.append(_diff("origin.kind", "missing",
                           expected_origin.get("kind"), None))
    else:
        actual_kind = (actual_origin.get("kind") if isinstance(actual_origin, dict)
                       else actual_origin)
        if actual_kind != expected_origin.get("kind"):
            diffs.append(_diff("origin.kind", "origin_mismatch",
                               expected_origin.get("kind"), actual_kind,
                               "Hosted functional state is not native guest state"))
        if (isinstance(actual_origin, dict)
                and actual_origin.get("hardwareOsBootProven") is True
                and expected_origin.get("hardwareOsBootProven") is False):
            diffs.append(_diff(
                "origin.hardwareOsBootProven", "origin_mismatch", False, True,
                "S7 functional gate is not a hardware OS boot proof"))

    expected_vectors = expected.get("vectors", [])
    actual_vectors = actual.get("vectors", [])
    if isinstance(actual_vectors, dict):
        actual_by_id = dict(actual_vectors)
    elif isinstance(actual_vectors, list):
        actual_by_id = {
            item.get("id"): item for item in actual_vectors
            if isinstance(item, dict) and item.get("id") is not None
        }
    else:
        actual_by_id = {}
        diffs.append(_diff("vectors", "missing", len(expected_vectors), None))

    expected_ids = set()
    for expected_vector in expected_vectors:
        if not isinstance(expected_vector, dict):
            continue
        vector_id = expected_vector.get("id")
        expected_ids.add(vector_id)
        actual_vector = actual_by_id.get(vector_id, _MISSING)
        if actual_vector is _MISSING:
            diffs.append(_diff(f"vectors[{vector_id}]", "missing", vector_id, None))
            continue
        _compare_vector(f"vectors[{vector_id}]", actual_vector,
                        expected_vector, diffs)
    for vector_id in actual_by_id:
        if vector_id not in expected_ids:
            diffs.append(_diff(
                f"vectors[{vector_id}]", "unverifiable_claim", None, vector_id,
                "Expected export has no per-step trace boundary"))

    if any(entry.get("field") == "trace.per_step"
           for entry in expected.get("unavailable", [])
           if isinstance(entry, dict)):
        trace = actual.get("trace")
        if trace not in (None, {}, [], ""):
            diffs.append(_diff(
                "trace.per_step", "unverifiable_claim", None, type(trace).__name__,
                _TRACE_REASON))
    return diffs


def main() -> None:
    """Print a collected reference as JSON; stdout only, never a file."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture_dir", type=Path)
    parser.add_argument("reference_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(collect(args.fixture_dir, args.reference_dir),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
