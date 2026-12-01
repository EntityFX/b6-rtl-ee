#!/usr/bin/env python3
"""Compare a bounded MONSYS cold start against the C# reference.

By default this is the zero-drum boot-only path.  With ``--job`` the bridge
loads the job onto drum 1 and the RTL receives the same absolute drum image, so
the comparison covers the first real job path (*NAME/*ASSEM/*EXECUTE) without
claiming a complete native OS boot.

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


def words_from_bin(path: Path) -> list[int]:
    data = path.read_bytes()
    if len(data) % 6:
        raise ValueError(f"{path}: size is not a multiple of 6 bytes")
    return [int.from_bytes(data[i:i + 6], "big") & ((1 << 48) - 1)
            for i in range(0, len(data), 6)]


def write_hex_words(path: Path, words: list[int], base: int = 0) -> None:
    with path.open("w", encoding="ascii", newline="\n") as stream:
        stream.write(f"@{base:06X}\n")
        for word in words:
            stream.write(f"{word & ((1 << 48) - 1):012X}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path,
                        help="new directory for logs, traces and memory dumps")
    parser.add_argument("--reference", type=Path, default=Path("C:/projects/besm6.net"))
    parser.add_argument("--count", type=int, default=20000)
    parser.add_argument("--max-cycles", type=int, default=200000)
    parser.add_argument("--job", type=Path,
                        help="load this .dub job onto drum 1 instead of boot-only mode; "
                             "the same absolute drum image is supplied to RTL")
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
    job = (args.job.resolve() if args.job
           else (ROOT / "examples/dhrystone-num1-ftn.dub"))
    if not job.is_file():
        parser.error(f"job not found: {job}")
    try:
        output.mkdir(parents=True, exist_ok=False)
        cs_out = output / "csharp"
        cs_trace = output / "csharp-trace.jsonl"
        env = os.environ.copy()
        for name in ("BESM6_TYPED_TRACE_FROM", "BESM6_TYPED_OPCODE",
                     "BESM6_DEBUG_TRACE", "BESM6_MONBOOT_ONLY"):
            env.pop(name, None)
        if args.job is None:
            env["BESM6_MONBOOT_ONLY"] = "1"
        env["BESM6_TYPED_TRACE"] = str(cs_trace)
        run_to_log(["dotnet", str(BRIDGE), str(args.reference.resolve()),
                    str(job), str(cs_out), str(args.count)],
                   output / "csharp.log", env=env, timeout=300)

        rtl_media_args: list[str] = []
        if args.job is not None:
            # Use exactly the load-time media exported by C#; do not guess a
            # job drum or silently run a different disk image.
            manifest = json.loads((cs_out / "fixture.json").read_text(encoding="utf-8"))
            media = manifest.get("media", [])
            disk_item = next((m for m in media
                              if m.get("kind") == "Disk" and int(m.get("unit", -1)) == 24), None)
            if disk_item is None:
                raise ValueError("job fixture has no Disk unit 24 (MONSYS)")
            disk_hex = output / "disk.hex"
            write_hex_words(disk_hex, words_from_bin(cs_out / disk_item["file"]))
            drum_item = next((m for m in media
                              if m.get("kind") == "Drum" and int(m.get("unit", -1)) == 1), None)
            if drum_item is None:
                raise ValueError("job fixture has no Drum unit 1 (job script)")
            drum_hex = output / "drum1.hex"
            write_hex_words(drum_hex, words_from_bin(cs_out / drum_item["file"]),
                            base=0x8000)
            unsupported = [
                m for m in media
                if not ((m.get("kind") == "Disk" and int(m.get("unit", -1)) == 24)
                        or (m.get("kind") == "Drum" and int(m.get("unit", -1)) == 1))
            ]
            if unsupported:
                names = ", ".join(f"{m.get('kind')} unit {m.get('unit')}" for m in unsupported)
                raise ValueError(
                    "job mode currently supports only Disk 24 + Drum 1; "
                    f"unsupported fixture mounts: {names}")
            rtl_media_args.append(f"+DRUM1={drum_hex}")
        else:
            disk = ROOT / "tapes/monsys.9"
            words = words_from_bin(disk)
            if len(words) != 288 * 1024:
                raise ValueError(f"unexpected MONSYS tape size: {len(words)} words")
            disk_hex = output / "disk.hex"
            write_hex_words(disk_hex, words)

        model = output / "monsys.vvp"
        run_to_log([str(sim[0]), "-g2012", "-s", "tb_besm6_soc_monsys",
                    "-f", "synth/complete/besm6_complete.f", "-o", str(model),
                    "sv/rtl/besm6_soc_monsys_top.sv", "sv/tb/besm6_media_mem_sim.sv",
                    "sv/tb/tb_besm6_soc_monsys.sv"], output / "compile.log", timeout=180)
        rtl_trace = output / "rtl-trace.txt"
        rtl_mem = output / "rtl-memory.hex"
        run_to_log([str(sim[1]), str(model), f"+DISK={disk_hex}", *rtl_media_args,
                    "+MONSYS_TRACE_ALL", "+MONSYS_PRINT_DIAG",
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
