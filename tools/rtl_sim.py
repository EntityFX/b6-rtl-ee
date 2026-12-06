#!/usr/bin/env python3
"""Compile and run the BESM-6 RTL harnesses with Icarus Verilog.

Two top levels are available:

  --top besm6_tb       minimal CPU + RAM smoke harness (no services)
  --top besm6_machine  CPU + external extracode wrapper + math/print/media
                       + 32Kx48 RAM; records the *64/*71 char stream

This is a functional simulation only: no DRAM RAS/CAS, no guest OS, no
synthesis/timing proof.  A missing simulator is a hard diagnostic, not a
silent success.

Examples:
  python -X utf8 tools/rtl_sim.py
  python -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/hello.mem
  python -X utf8 tools/rtl_sim.py --top besm6_machine \
      --mem sv/tb/fixtures/hello.mem --expect 1
  python -X utf8 tools/rtl_sim.py --top besm6_machine \
      --mem sv/tb/fixtures/smoke.mem --expect 2
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"


def find_tool(directory: Path, name: str) -> Path | None:
    for suffix in ("", ".exe"):
        candidate = directory / (name + suffix)
        if candidate.is_file():
            return candidate
    return None


def locate_simulator(explicit: str | None = None) -> tuple[Path, Path] | None:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = find_tool(directory, "iverilog")
        vvp = find_tool(directory, "vvp")
        if iverilog and vvp:
            return iverilog, vvp
    return None


def cpu_sources() -> list[Path]:
    # Filelist entries are relative to sv/rtl, not the caller's cwd.  Resolve
    # ../tb/system as well so callers receive canonical absolute paths.
    files = []
    for raw in (RTL / "besm6_rtl.f").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        files.append((RTL / line).resolve())
    return files


def source_files(top: str) -> list[Path]:
    # besm6_rtl.f already lists the CPU, external services, wrapper and machine.
    files = cpu_sources()
    if top == "besm6_machine":
        files += [
            TB / "besm6_ram.sv",
            TB / "besm6_media_mem_sim.sv",
            TB / "besm6_machine_tb.sv",
        ]
    else:
        files += [TB / "besm6_ram.sv", TB / "besm6_tb.sv"]
    return files


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mem", default="sv/tb/fixtures/smoke.mem",
                        help="hex memory image for +MEM")
    parser.add_argument("--top", default="besm6_tb",
                        choices=("besm6_tb", "besm6_machine"),
                        help="testbench/top-module to elaborate")
    parser.add_argument("--expect", type=int, default=0,
                        help="+EXPECT mode for besm6_machine_tb "
                             "(1=hello, 2=smoke, 3=dhrystone, 0=diagnostic)")
    parser.add_argument("--plusarg", action="append", default=[],
                        help="extra +plusarg passed to vvp (repeatable)")
    parser.add_argument("--iverilog-bin", default=None,
                        help="directory containing iverilog.exe and vvp.exe")
    parser.add_argument("--pipe-core", action="store_true",
                        help="compile the machine with -DBESM6_PIPE_CORE "
                             "(pipeline CPU; default: golden besm6_core)")
    parser.add_argument("--define", action="append", default=[], metavar="NAME",
                        help="extra Verilog define (repeatable), e.g. "
                             "--define BESM6_PIPE_CORE")
    parser.add_argument("--out", default=None,
                        help="compiled .vvp path (default: temp)")
    args = parser.parse_args()

    defines = list(args.define)
    if args.pipe_core and "BESM6_PIPE_CORE" not in defines:
        defines.append("BESM6_PIPE_CORE")

    sim = locate_simulator(args.iverilog_bin)
    if sim is None:
        print("iverilog/vvp not found. Install Icarus Verilog or set "
              "IVERILOG_BIN to its bin directory.", file=sys.stderr)
        return 2
    iverilog, vvp = sim

    mem = Path(args.mem)
    if not mem.is_absolute():
        mem = ROOT / mem
    if not mem.is_file():
        print(f"memory image not found: {mem}", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else (
        Path(tempfile.gettempdir()) / f"{args.top}.vvp")

    top_module = "besm6_machine_tb" if args.top == "besm6_machine" else args.top
    compile_cmd = [
        str(iverilog), "-g2012", "-DBESM6_SIM_PRELOAD",
        *[f"-D{name}" for name in defines],
        "-s", top_module, "-I", str(RTL),
        "-o", str(out), *map(str, source_files(args.top))
    ]
    print("+ " + " ".join(compile_cmd))
    compiled = subprocess.run(compile_cmd, cwd=ROOT)
    if compiled.returncode != 0:
        return compiled.returncode

    run_cmd = [str(vvp), str(out), f"+MEM={mem}"]
    if args.top == "besm6_machine":
        run_cmd.append(f"+EXPECT={args.expect}")
    run_cmd.extend(args.plusarg)
    print("+ " + " ".join(run_cmd))
    return subprocess.run(run_cmd, cwd=ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
