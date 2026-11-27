#!/usr/bin/env python3
"""Run a fixture on BlockMachine and compare its final state with a C# export."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))
from boot_probe import load_fixture  # noqa: E402
from decoder import decode  # noqa: E402
from machine_core import UnsupportedInstruction  # noqa: E402


def machine_cpu(machine):
    return {
        "k": machine.fetch.k,
        "a": machine.a.value,
        "y": machine.y.value,
        "r": machine.mode,
        "c": machine.address.c,
        "applyC": machine.address.apply_c,
        "rightHalf": bool(machine.fetch.half),
        "m": [machine.address.get_m(i) for i in range(16)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--max-steps", type=int, default=3_000_000)
    parser.add_argument("--no-loop-detect", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--trace-window", type=int, default=0,
                        help="Print the last N executed instructions before stop.")
    args = parser.parse_args()

    machine, io = load_fixture(args.fixture)
    last_ops = []
    step = 0
    try:
        for step in range(1, args.max_steps + 1):
            before = (machine.fetch.k, machine.fetch.half)
            word = machine.memory.read_math(before[0])
            half = (word >> 24) & 0xFFFFFF if before[1] == 0 else word & 0xFFFFFF
            name = decode(half).name
            machine.step()
            if args.trace_window:
                last_ops.append((before, name, machine.fetch.k, machine.fetch.half))
                if len(last_ops) > args.trace_window:
                    last_ops.pop(0)
            if machine.halted:
                break
    except UnsupportedInstruction as error:
        print(f"UNSUPPORTED {error} K={machine.fetch.k:o} H={machine.fetch.half}", flush=True)
    except Exception as error:
        print(f"ERROR {type(error).__name__}: {error} K={machine.fetch.k:o}", flush=True)

    cpu = machine_cpu(machine)
    # C# ExecutionLoop flushes the line-buffered E64 printer on STOP.
    output = io.finish()
    mem = b"".join(machine.memory.read_math(a).to_bytes(6, "big")
                   for a in range(32768))

    ref = json.loads((args.reference / "reference.json").read_text(encoding="utf-8-sig"))
    ref_mem = (args.reference / ref["memory"]["file"]).read_bytes()
    ref_cpu = ref["cpu"]
    ref_output = ref["output"]

    print(f"step={step} halted={machine.halted} unhandled={io.unhandled}", flush=True)
    for key in ("k", "a", "y", "r", "c", "applyC", "rightHalf"):
        if cpu[key] != ref_cpu[key]:
            print(f"CPU {key}: PY {cpu[key]!r} CS {ref_cpu[key]!r}", flush=True)
    for i in range(16):
        if cpu["m"][i] != ref_cpu["m"][i]:
            print(f"CPU M{i}: PY {cpu['m'][i]:o} CS {ref_cpu['m'][i]:o}", flush=True)

    diffs = []
    for address in range(32768):
        py = int.from_bytes(mem[address * 6:address * 6 + 6], "big")
        cs = int.from_bytes(ref_mem[address * 6:address * 6 + 6], "big")
        if py != cs:
            diffs.append((address, py, cs))
    print(f"memory_diffs={len(diffs)}", flush=True)
    for address, py, cs in diffs[:30]:
        print(f"  {address:05o} PY {py:016o} CS {cs:016o}", flush=True)

    print(f"output: PY {len(output)} CS {len(ref_output)} equal={output == ref_output}",
          flush=True)
    print(f"PY tail={output[-120:]!r}", flush=True)
    print(f"CS tail={ref_output[-120:]!r}", flush=True)

    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "python-final.json").write_text(json.dumps({
            "step": step,
            "halted": machine.halted,
            "cpu": cpu,
            "unhandled": io.unhandled,
            "output": output,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        (args.out / "python-memory.bin").write_bytes(mem)

    if args.trace_window:
        print("last_ops:", flush=True)
        for before, name, after, half in last_ops:
            print(f"  {before[0]:05o}/{before[1]} {name} -> {after:05o}/{half}", flush=True)


if __name__ == "__main__":
    main()
