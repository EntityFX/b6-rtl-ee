#!/usr/bin/env python3
"""Compare a bounded zero-drum MONSYS cold start against the C# reference.

Artifacts are written to a new directory and never overwrite existing output.
This is a functional hosted-reference comparison, not proof of a complete OS boot.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from rtl_retire_compare import load_json_records, parse_rtl_trace
from rtl_sim import locate_simulator
from gost_decode import decode_file

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "tools/CSharpBridge/bin/Release/net8.0/CSharpBridge.dll"


def run_to_log(command: list[str], path: Path, *, env=None, timeout: int) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as log:
        result = subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                                stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"exit {result.returncode}; see {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path,
                        help="new directory for logs, traces and memory dumps")
    parser.add_argument("--reference", type=Path, default=Path("C:/projects/besm6.net"))
    parser.add_argument("--count", type=int, default=20000)
    parser.add_argument("--max-cycles", type=int, default=200000)
    parser.add_argument("--allow-stop", action="store_true",
                        help="accept matching STOP before count; still compare every trace record and memory")
    args = parser.parse_args()
    if args.count <= 0 or not 0 < args.max_cycles < 9_000_000:
        parser.error("count must be positive; max-cycles must be in 1..8999999")
    if not BRIDGE.is_file():
        parser.error(f"missing {BRIDGE}; build tools/CSharpBridge in Release first")
    sim = locate_simulator()
    if sim is None:
        parser.error("iverilog/vvp not found; set IVERILOG_BIN")
    output = args.output.resolve()
    try:
        output.mkdir(parents=True, exist_ok=False)
        disk = ROOT / "tapes/monsys.9"
        data = disk.read_bytes()
        if len(data) != 288 * 1024 * 6:
            raise ValueError(f"unexpected MONSYS tape size: {len(data)}")
        disk_hex = output / "disk.hex"
        with disk_hex.open("w", encoding="ascii", newline="\n") as stream:
            stream.write("@000000\n")
            for i in range(0, len(data), 6):
                stream.write(f"{int.from_bytes(data[i:i + 6], 'big'):012X}\n")

        cs_trace = output / "csharp-trace.jsonl"
        env = os.environ.copy()
        for name in ("BESM6_TYPED_TRACE_FROM", "BESM6_TYPED_OPCODE", "BESM6_DEBUG_TRACE"):
            env.pop(name, None)
        env["BESM6_MONBOOT_ONLY"] = "1"
        env["BESM6_TYPED_TRACE"] = str(cs_trace)
        # A job argument is required by the bridge CLI, but boot-only mode does
        # not load it onto the drum or execute it.
        run_to_log(["dotnet", str(BRIDGE), str(args.reference.resolve()),
                    str(ROOT / "examples/dhrystone-num1-ftn.dub"),
                    str(output / "csharp"), str(args.count)],
                   output / "csharp.log", env=env, timeout=180)

        model = output / "monsys.vvp"
        run_to_log([str(sim[0]), "-g2012", "-s", "tb_besm6_soc_monsys",
                    "-f", "synth/complete/besm6_complete.f", "-o", str(model),
                    "sv/rtl/besm6_soc_monsys_top.sv", "sv/tb/besm6_media_mem_sim.sv",
                    "sv/tb/tb_besm6_soc_monsys.sv"], output / "compile.log", timeout=180)
        rtl_trace = output / "rtl-trace.txt"
        rtl_mem = output / "rtl-memory.hex"
        run_to_log([str(sim[1]), str(model), f"+DISK={disk_hex}", "+MONSYS_TRACE_ALL",
                    "+MONSYS_PRINT_DIAG",
                    f"+MAX_RETIRED={args.count}", f"+MAX_RUN={args.max_cycles}",
                    f"+DUMPMEM={rtl_mem}", f"+CHAROUT={output / 'rtl-output.chr'}"],
                   rtl_trace, timeout=900)
        text = rtl_trace.read_text(encoding="ascii")
        if "TB_BESM6_SOC_MONSYS FAIL" in text or "MONSYS_DIVERGE" in text:
            raise RuntimeError(f"testbench failure; see {rtl_trace}")
        cs_count = len(load_json_records(cs_trace))
        rtl_count = len(parse_rtl_trace(rtl_trace))
        reference = json.loads((output / "csharp/reference.json").read_text(encoding="utf-8"))
        reference_result = reference["result"]
        matching_stop = (args.allow_stop and 0 < cs_count == rtl_count <= args.count
                         and reference_result.get("stopped") is True
                         and reference_result.get("success") is True
                         and "MONSYS_OS_BLOCKER reason=HALT" in text
                         and "MONSYS_OS_BLOCKER reason=TRAP" not in text
                         and "MONSYS_OS_BLOCKER reason=UNSUPPORTED" not in text)
        if (cs_count, rtl_count) != (args.count, args.count) and not matching_stop:
            raise RuntimeError(f"requested {args.count} retires, got C#={cs_count}, RTL={rtl_count}")
        if matching_stop and rtl_count < args.count:
            print(f"Matching STOP before limit: {rtl_count} retire boundaries")
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "tools/rtl_retire_compare.py"),
             "--rtl", str(rtl_trace), "--csharp", str(cs_trace),
             "--memory-rtl", str(rtl_mem), "--memory-csharp",
             str(output / "csharp/reference-memory.bin")], cwd=ROOT)
        if matching_stop and result.returncode == 0:
            rtl_output = decode_file(output / "rtl-output.chr")
            cs_output = reference["output"]
            if "\ufffd" in rtl_output or rtl_output != cs_output:
                first = next((i for i, (a, b) in enumerate(zip(rtl_output, cs_output)) if a != b),
                             min(len(rtl_output), len(cs_output)))
                print(f"OUTPUT_MISMATCH first={first} RTL_chars={len(rtl_output)} "
                      f"C#_chars={len(cs_output)}", file=sys.stderr)
                return 1
            print(f"OUTPUT_OK chars={len(rtl_output)}")
        else:
            print("OUTPUT_UNCHECKED: character streams are saved but not compared")
        print(f"Artifacts: {output}")
        return result.returncode
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"MONSYS comparison failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
