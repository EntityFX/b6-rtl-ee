#!/usr/bin/env python3
"""Boot a C# fixture on BlockMachine and report loop/termination evidence."""
from __future__ import annotations

import argparse
from collections import Counter, deque
import json
from pathlib import Path
import sys

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from decoder import decode  # noqa: E402
from machine_core import BlockMachine, UnsupportedInstruction  # noqa: E402


def load_fixture(root):
    root = Path(root)
    fixture = json.loads((root / "fixture.json").read_text(encoding="utf-8"))
    data = (root / fixture["memory"]["file"]).read_bytes()
    machine = BlockMachine()
    io = machine.attach_block_io()
    io.hosted_e57 = True
    host_dir = root / "host-files"
    io.host_file_directory = host_dir if host_dir.is_dir() else None
    disk = next(m for m in fixture["media"] if m["kind"] == "Disk" and m["unit"] == 24)
    io.mount_disk(24, root / disk["file"], root,
                  volume_id=disk.get("volumeId"))
    drum = next(m for m in fixture["media"] if m["kind"] == "Drum" and m["unit"] == 1)
    drum_bytes = (root / drum["file"]).read_bytes()
    io.load_drum(1, [int.from_bytes(drum_bytes[i:i + 6], "big")
                     for i in range(0, len(drum_bytes), 6)])
    for address in range(32768):
        machine.memory.write_math(address, int.from_bytes(data[address * 6:address * 6 + 6], "big"))
    cpu = fixture["cpu"]
    machine.a.clock(cpu["a"])
    machine.y.clock(cpu["y"])
    machine.mode = cpu["r"]
    machine.fetch.branch(cpu["k"])
    machine.fetch.half = int(cpu["rightHalf"])
    for index, value in enumerate(cpu["m"]):
        machine.address.set_m(index, value)
    return machine, io


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--max-steps", type=int, default=300_000)
    parser.add_argument("--window", type=int, default=20_000)
    parser.add_argument("--no-loop-detect", action="store_true",
                        help="Do not stop on a temporary K loop (matches C# --no-loop-detect).")
    args = parser.parse_args()
    machine, io = load_fixture(args.fixture)
    history = []
    last_ops = deque(maxlen=64)
    transition = None
    previous_name = None
    names = Counter()
    last = None
    try:
        for step in range(1, args.max_steps + 1):
            before = (machine.fetch.k, machine.fetch.half)
            last = machine.step()
            names[last.name] += 1
            if last.name == "atx" and previous_name != "atx" and transition is None:
                transition = list(last_ops)
            previous_name = last.name
            last_ops.append((before, last.name, machine.fetch.k, machine.fetch.half))
            history.append(machine.fetch.k)
            if len(history) > args.window:
                history.pop(0)
            if step % 50_000 == 0:
                print(f"{step} K={machine.fetch.k:o} H={machine.fetch.half} A={machine.a.value:o}",
                      flush=True)
            if not args.no_loop_detect and len(history) == args.window and step % args.window == 0:
                span = max(history) - min(history)
                if span < 16:
                    print(f"LOOP K={machine.fetch.k:o} span={span} at step={step}", flush=True)
                    break
            if machine.halted:
                break
    except UnsupportedInstruction as error:
        print(f"UNSUPPORTED {error} K={machine.fetch.k:o} H={machine.fetch.half}", flush=True)
    except Exception as error:
        print(f"ERROR {type(error).__name__}: {error} K={machine.fetch.k:o}", flush=True)
    print(f"END step={step} halted={machine.halted} K={machine.fetch.k:o} "
          f"H={machine.fetch.half} A={machine.a.value:o} Y={machine.y.value:o}", flush=True)
    print(f"last={last.name if last else None} unhandled={io.unhandled}", flush=True)
    # C# ExecutionLoop calls ExtracodeHandler.FinishOutput() on STOP. The BESM
    # print buffer is line-buffered, so raw io.output is incomplete without it.
    output = io.finish()
    print(f"output_chars={len(output)} hello_world={'HELLO, WORLD!' in output}", flush=True)
    print("output_tail=" + repr(output[-200:]), flush=True)
    print("top_ops=" + ",".join(f"{name}:{count}" for name, count in names.most_common(12)),
          flush=True)
    print("transition_to_atx:", flush=True)
    for before, name, after, half in (transition or [])[-20:]:
        print(f"  {before[0]:05o}/{before[1]} {name} -> {after:05o}/{half}", flush=True)
    print("last_ops:", flush=True)
    for before, name, after, half in last_ops:
        print(f"  {before[0]:05o}/{before[1]} {name} -> {after:05o}/{half}", flush=True)


if __name__ == "__main__":
    main()
