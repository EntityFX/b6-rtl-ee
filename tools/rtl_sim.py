#!/usr/bin/env python3
"""Compile and run the minimal BESM-6 RTL harness with Icarus Verilog.

This is a smoke simulator only: one CPU, one 32Kx48 RAM image, no disk/drum/
printer and no guest OS.  A missing simulator is a hard diagnostic, not a
silent success.

Examples:
  python -X utf8 tools/rtl_sim.py
  python -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/hello.mem
  python -X utf8 tools/rtl_sim.py --iverilog-bin C:/iverilog/bin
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


def source_files() -> list[Path]:
    files = []
    for raw in (RTL / "besm6_rtl.f").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        files.append(RTL / line)
    files += [TB / "besm6_ram.sv", TB / "besm6_tb.sv"]
    return files


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mem", default="sv/tb/fixtures/smoke.mem",
                        help="hex memory image for +MEM")
    parser.add_argument("--iverilog-bin", default=None,
                        help="directory containing iverilog.exe and vvp.exe")
    parser.add_argument("--out", default=None,
                        help="compiled .vvp path (default: temp)")
    args = parser.parse_args()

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
        Path(tempfile.gettempdir()) / "besm6_rtl_sim.vvp")

    compile_cmd = [
        str(iverilog), "-g2012", "-s", "besm6_tb", "-I", str(RTL),
        "-o", str(out), *map(str, source_files())
    ]
    print("+ " + " ".join(compile_cmd))
    compiled = subprocess.run(compile_cmd, cwd=ROOT)
    if compiled.returncode != 0:
        return compiled.returncode

    run_cmd = [str(vvp), str(out), f"+MEM={mem}"]
    print("+ " + " ".join(run_cmd))
    return subprocess.run(run_cmd, cwd=ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
