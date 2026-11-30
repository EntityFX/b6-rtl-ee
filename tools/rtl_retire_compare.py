#!/usr/bin/env python3
"""Compare RTL retire trace + memory dump against a C# typed trace.

Inputs
------
``--csharp``
    JSONL/concatenated JSON written by ``CSharpBridge`` when
    ``BESM6_TYPED_TRACE`` is set.  Each record has ``sequence``,
    ``rawInstruction``, ``opcode``, ``address``, ``register``, ``before`` and
    ``after`` (K/H/A/Y/R/C/ApplyC/M0..M15).
``--rtl``
    Text captured from ``besm6_machine_tb`` with ``+TRACE=1``.  Only lines
    starting with ``TRACE`` are parsed.
``--memory-rtl`` / ``--memory-csharp`` (optional)
    ``$writememh`` dump (48-bit words) and the C# ``word48-be6`` image.

The comparison is one-to-one by retired instruction.  A mismatch is reported
with the first differing field; the exit code is 1.  This tool is a diagnostic
boundary comparator, not an OS-boot proof.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


def load_json_records(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    records = []
    index = 0
    while True:
        while index < len(text) and text[index].isspace():
            index += 1
        if index >= len(text):
            return records
        value, index = decoder.raw_decode(text, index)
        if not isinstance(value, dict):
            raise ValueError(f"{path}: expected a JSON object per record")
        records.append(value)


def parse_rtl_trace(path: Path) -> list[dict[str, str]]:
    records = []
    for line in path.read_text(encoding="ascii").splitlines():
        if not line.startswith("TRACE"):
            continue
        fields = {}
        for item in line.split()[1:]:
            key, value = item.split("=", 1)
            fields[key] = value
        records.append(fields)
    return records


def parse_rtl_memory(path: Path) -> list[int]:
    words = []
    for line in path.read_text(encoding="ascii").splitlines():
        text = line.strip()
        if not text or text.startswith("//") or text.startswith("#"):
            continue
        if text.startswith("@"):
            raise ValueError(f"{path}: address directives are not supported")
        words.append(int(text, 16))
    return words


def parse_csharp_memory(path: Path) -> list[int]:
    data = path.read_bytes()
    if len(data) % 6:
        raise ValueError(f"{path}: size is not a multiple of six bytes")
    return [int.from_bytes(data[i:i + 6], "big")
            for i in range(0, len(data), 6)]


def m_word(m_flat: int, reg: int) -> int:
    if reg == 0:
        return 0
    return (m_flat >> ((reg - 1) * 15)) & 0x7FFF


def compare_instruction(rtl: dict[str, str], csharp: dict) -> list[tuple]:
    before = csharp["before"]
    after = csharp["after"]
    mismatches: list[tuple] = []

    def check(name, rtl_value, cs_value):
        if rtl_value != cs_value:
            mismatches.append((name, rtl_value, cs_value))

    check("PC", int(rtl["PC"], 8), before["k"])
    check("H", int(rtl["H"]), int(bool(before["rightHalf"])))
    check("W", int(rtl["W"], 16), csharp["rawInstruction"])
    check("K", int(rtl["K"], 8), after["k"])
    check("HH", int(rtl["HH"]), int(bool(after["rightHalf"])))
    check("A", int(rtl["A"], 16), after["a"])
    check("Y", int(rtl["Y"], 16), after["y"])
    check("R", int(rtl["R"], 16), after["r"])
    check("C", int(rtl["C"], 8), after["c"])
    check("ApplyC", int(rtl["AC"]), int(bool(after["applyC"])))

    m_flat = int(rtl["MFLAT"], 16)
    for reg in range(16):
        check(f"M{reg}", m_word(m_flat, reg), after["m"][reg])
    return mismatches


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare RTL retire trace/memory against C# typed trace")
    parser.add_argument("--rtl", required=True, type=Path)
    parser.add_argument("--csharp", required=True, type=Path)
    parser.add_argument("--memory-rtl", type=Path)
    parser.add_argument("--memory-csharp", type=Path)
    parser.add_argument("--max-report", type=int, default=8)
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()

    rtl = parse_rtl_trace(args.rtl)
    csharp = load_json_records(args.csharp)
    if len(rtl) != len(csharp):
        print(f"count mismatch: RTL {len(rtl)} vs C# {len(csharp)}",
              file=sys.stderr)
        return 1

    report = {
        "schema": "besm6-rtl-retire-compare-v1",
        "instructions": len(rtl),
        "mismatch": None,
        "memory": None,
    }
    for index, (rtl_record, cs_record) in enumerate(zip(rtl, csharp)):
        mismatches = compare_instruction(rtl_record, cs_record)
        if mismatches:
            report["mismatch"] = {
                "index": index,
                "rtlRetired": int(rtl_record["ret"]),
                "csharpSequence": cs_record["sequence"],
                "opcode": cs_record["opcode"],
                "address": cs_record["address"],
                "fields": mismatches[:args.max_report],
            }
            print(f"MISMATCH index={index} ret={rtl_record['ret']} "
                  f"opcode={cs_record['opcode']} "
                  f"addr=0{cs_record['address']:o}")
            for name, rtl_value, cs_value in mismatches[:args.max_report]:
                print(f"  {name}: RTL={rtl_value!r} C#={cs_value!r}")
            break
    else:
        print(f"RETIRE_OK instructions={len(rtl)}")

    if (args.memory_rtl is None) != (args.memory_csharp is None):
        print("both --memory-rtl and --memory-csharp are required together",
              file=sys.stderr)
        return 2
    if args.memory_rtl is not None:
        rtl_memory = parse_rtl_memory(args.memory_rtl)
        cs_memory = parse_csharp_memory(args.memory_csharp)
        if len(rtl_memory) != len(cs_memory):
            print(f"memory size mismatch: RTL {len(rtl_memory)} "
                  f"vs C# {len(cs_memory)}", file=sys.stderr)
            return 1
        diffs = [(i, a, b) for i, (a, b) in enumerate(zip(rtl_memory, cs_memory))
                 if a != b]
        report["memory"] = {
            "words": len(rtl_memory),
            "mismatches": len(diffs),
            "first": [{"address": i, "rtl": a, "csharp": b}
                      for i, a, b in diffs[:args.max_report]],
        }
        if diffs:
            print(f"MEMORY_MISMATCH words={len(rtl_memory)} diffs={len(diffs)}")
            for i, a, b in diffs[:args.max_report]:
                print(f"  @0{i:o}: RTL=0x{a:012x} C#=0x{b:012x}")
        else:
            print(f"MEMORY_OK words={len(rtl_memory)}")

    if args.json_out:
        args.json_out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    ok = report["mismatch"] is None and (
        report["memory"] is None or report["memory"]["mismatches"] == 0)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
