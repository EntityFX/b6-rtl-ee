#!/usr/bin/env python3
"""Native MONSYS proof from raw ``.dub`` text.

This tool deliberately does **not** use the C# fixture media.  It builds the
job drum itself from the raw ``.dub`` text with the independent Python COSY
encoder in :mod:`dub_loader_image` (the same encoder used by the SD image
builder), writes ``tapes/monsys.9`` as disk unit 24, boots the RTL through its
internal ROM loader and lets the guest MONSYS compile and run the text.

The C# bridge is optional and used only as a verification oracle: it produces
the expected final memory and output for the hosted reference.  Disk 24 and
drum 1 are always built from the raw text/image, never from the fixture.  With
``--media-from-reference`` the fixture's *extra* compiler/library volumes are
reused for jobs such as ``b/hello``; the job text on drum 1 is still the
independently encoded one.  With ``--emit-trace`` the tool also captures the
full retire trace and runs ``rtl_retire_compare.py``; without it the proof uses
the final STOP retire count, the memory dump and the output stream.

Media mapping (word addresses, see ``sv/tb/besm6_media_mem_sim.sv``):

  * disk unit 24  -> catalog slot 0 (+DISK)
  * drum unit 1   -> drum bank 1, absolute base 0x008000 (+DRUM1)
  * drum unit 17  -> disk 24 writable physIo clone (no image needed)

Usage::

  python -X utf8 tools/native_monsys_proof.py \
      --job examples/assem.dub --output "$env:TEMP\\opencode\\native-assem" \
      --expect "HELLO, WORLD!" --count 900000 --max-cycles 9000000

  python -X utf8 tools/native_monsys_proof.py \
      --job examples/b/hello.dub --output ... \
      --expect "Hello, B!" --native-profile --hw-mask 0x...

``--native-profile`` drives ``profile_hosted_i=0`` and the hardware device mask
(``native_hw_service_mask_i``).  The device bits are BESM-6 real hardware:
``*57`` (tape/files), ``*64`` (print), ``*70`` (disk/drum), ``*71`` (terminal).
With the mask set, E70 is serviced by ``besm6_media`` instead of trapping to the
guest vector 0x140+70 (octal 0o570).  No host-side compilation takes place:
MONSYS receives only COSY-encoded text.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from dub_loader_image import (  # noqa: E402
    DRUM_WORDS,
    dub_job_words,
    read_dub_lines,
    read_simh,
)
from gost_decode import decode_file  # noqa: E402
from monsys_retire_compare import write_hex_words, write_job_media  # noqa: E402
from rtl_retire_compare import parse_csharp_memory, parse_rtl_memory  # noqa: E402
from rtl_sim import locate_simulator  # noqa: E402

BRIDGE = ROOT / "tools/CSharpBridge/bin/Release/net8.0/CSharpBridge.dll"

# Canonical opcode indices (see sv/rtl/common/besm6_pkg.sv).
DEVICE_E57 = 47
DEVICE_E64 = 52
DEVICE_E70 = 56
DEVICE_E71 = 57
DEFAULT_HW_MASK = ((1 << DEVICE_E57) | (1 << DEVICE_E64) |
                   (1 << DEVICE_E70) | (1 << DEVICE_E71))

LOADER_ENTRY = 0o53401


def run(command: list[str], log: Path, *, timeout: int, env=None) -> int:
    with log.open("w", encoding="utf-8", newline="\n") as stream:
        result = subprocess.run(command, cwd=ROOT, env=env, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=timeout)
    return result.returncode


def build_media(job: Path, output: Path) -> tuple[Path, Path]:
    disk_hex = output / "disk24-native.hex"
    drum_hex = output / "drum1-native.hex"
    disk = read_simh(ROOT / "tapes/monsys.9")
    if len(disk) != 288 * 1024:
        raise ValueError(f"unexpected MONSYS image size: {len(disk)} words")
    write_hex_words(disk_hex, disk)
    words = dub_job_words(read_dub_lines(job))
    # A full bank keeps $readmemh range behaviour identical on every simulator.
    words.extend([0] * (DRUM_WORDS - len(words)))
    write_hex_words(drum_hex, words, base=DRUM_WORDS)
    return disk_hex, drum_hex


def run_reference(job: Path, output: Path, count: int,
                  want_trace: bool) -> dict | None:
    if not BRIDGE.is_file():
        return None
    cs_out = output / "csharp"
    trace = output / "csharp-trace.jsonl"
    env = os.environ.copy()
    for name in ("BESM6_TYPED_TRACE_FROM", "BESM6_TYPED_OPCODE",
                 "BESM6_DEBUG_TRACE", "BESM6_MONBOOT_ONLY"):
        env.pop(name, None)
    if want_trace:
        env["BESM6_TYPED_TRACE"] = str(trace)
        if trace.exists():
            trace.unlink()
    rc = run(["dotnet", str(BRIDGE), str(Path("C:/projects/besm6.net")),
              str(job), str(cs_out), str(count)],
             output / "csharp.log", timeout=300, env=env)
    if rc:
        raise RuntimeError(f"C# reference failed; see {output / 'csharp.log'}")
    return json.loads((cs_out / "reference.json").read_text(encoding="utf-8"))


def parse_state(text: str) -> dict:
    state = {"retired": None, "halt": False, "trap": False,
             "unsupported": False, "cycle_limit": False, "livelock": False,
             "entry": False}
    for line in text.splitlines():
        if line.startswith("MONSYS_ENTRY "):
            state["entry"] = True
        if line.startswith("MONSYS_OS_STATE "):
            parts = line.split()
            if len(parts) >= 3:
                kind = parts[2]
                state["halt"] = kind == "HALT"
                state["trap"] = kind == "TRAP"
                state["unsupported"] = kind == "UNSUPPORTED"
                state["cycle_limit"] = kind == "CYCLE_LIMIT"
                state["livelock"] = kind == "LIVELOCK"
            for part in parts:
                if part.startswith("ret="):
                    state["retired"] = int(part.split("=", 1)[1])
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--count", type=int, default=900000)
    parser.add_argument("--max-cycles", type=int, default=9000000)
    parser.add_argument("--expect", action="append", default=[],
                        help="required substring in the decoded output")
    parser.add_argument("--native-profile", action="store_true",
                        help="drive profile_hosted_i=0 so the guest owns its "
                             "vector handlers")
    parser.add_argument("--hw-mask", type=lambda s: int(s, 0),
                        default=DEFAULT_HW_MASK,
                        help="hardware device mask for --native-profile "
                             "(default: E57|E64|E70|E71)")
    parser.add_argument("--emit-trace", action="store_true",
                        help="capture and compare the full retire trace")
    parser.add_argument("--no-reference", action="store_true",
                        help="do not run the C# oracle")
    parser.add_argument("--media-from-reference", action="store_true",
                        help="reuse the C# fixture's extra disk/library media "
                             "(for jobs such as b/hello that mount a compiler "
                             "volume); disk 24 and drum 1 still come from the "
                             "raw .dub text and tapes/monsys.9")
    args = parser.parse_args()

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    job = args.job.resolve()
    sim = locate_simulator()
    if sim is None:
        parser.error("iverilog/vvp not found; set IVERILOG_BIN")

    reference = None
    if not args.no_reference:
        reference = run_reference(job, output, args.count, args.emit_trace)

    disk_hex, drum_hex = build_media(job, output)
    model = output / "native-monsys.vvp"
    rc = run([str(sim[0]), "-g2012", "-s", "tb_besm6_soc_monsys",
              "-f", "synth/complete/besm6_complete.f", "-o", str(model),
              "sv/rtl/soc/besm6_soc_monsys_top.sv",
              "sv/tb/besm6_media_mem_sim.sv",
              "sv/tb/tb_besm6_soc_monsys.sv"],
             output / "compile.log", timeout=300)
    if rc:
        print(f"compile failed; see {output / 'compile.log'}", file=sys.stderr)
        return 1

    trace = output / "rtl-trace.txt"
    memory = output / "rtl-memory.hex"
    chars = output / "rtl-output.chr"
    run_log = output / "rtl.log"
    extra_media: list[str] = []
    if args.media_from_reference and reference is not None:
        fixture = json.loads(
            (output / "csharp/fixture.json").read_text(encoding="utf-8"))
        media_args, media_report = write_job_media(
            fixture.get("media", []), output / "csharp", output)
        for arg in media_args:
            # Disk 24 and drum 1 are replaced by the raw-.dub-built media.
            if (arg.startswith("+DISK=") or arg.startswith("+TAPE_ID=")
                    or arg.startswith("+DISK_RW=")
                    or arg.startswith("+DRUM1=")):
                continue
            extra_media.append(arg)
        for line in media_report:
            print(line)
    plusargs = [str(sim[1]), str(model),
                f"+DISK={disk_hex}", f"+DRUM1={drum_hex}",
                *extra_media,
                f"+MAX_RETIRED={args.count}",
                f"+MAX_RUN={args.max_cycles}",
                f"+DUMPMEM={memory}", f"+CHAROUT={chars}"]
    if args.native_profile:
        plusargs += ["+PROFILE_HOSTED=0", f"+HW_MASK={args.hw_mask:X}"]
    if args.emit_trace:
        plusargs.append("+MONSYS_TRACE_ALL")
    rc = run(plusargs, run_log if not args.emit_trace else trace, timeout=7200)
    text = (run_log if not args.emit_trace else trace).read_text(
        encoding="ascii", errors="replace")
    state = parse_state(text)
    if "TB_BESM6_SOC_MONSYS FAIL" in text or "MONSYS_DIVERGE" in text:
        print("RTL testbench failure", file=sys.stderr)
        return 1

    print(f"job={job.name} profile="
          f"{'native' if args.native_profile else 'hosted'}")
    print(f"MONSYS_ENTRY={'yes' if state['entry'] else 'NO'}")
    print(f"STOP={state['halt']} trap={state['trap']} "
          f"unsupported={state['unsupported']} "
          f"cycle_limit={state['cycle_limit']} livelock={state['livelock']}")
    print(f"RETIRED={state['retired']}")
    if not state["halt"]:
        print("NATIVE_MONSYS INCOMPLETE: no STOP; see "
              f"{run_log}", file=sys.stderr)
        return 1

    output_text = decode_file(chars)
    (output / "rtl-output.txt").write_text(output_text, encoding="utf-8")
    ok = True
    if reference is not None:
        expected = reference.get("output", "")
        if output_text != expected:
            first = next((i for i, (a, b) in enumerate(
                zip(output_text, expected)) if a != b),
                min(len(output_text), len(expected)))
            print(f"OUTPUT_MISMATCH first={first} "
                  f"RTL_chars={len(output_text)} C#_chars={len(expected)}",
                  file=sys.stderr)
            ok = False
        else:
            print(f"OUTPUT_OK chars={len(output_text)}")
    else:
        print(f"OUTPUT chars={len(output_text)} (no reference)")
    for needle in args.expect:
        if needle not in output_text:
            print(f"EXPECT_MISSING {needle!r}", file=sys.stderr)
            ok = False
        else:
            print(f"EXPECT_OK {needle!r}")

    if reference is not None and memory.is_file():
        cs_memory = output / "csharp/reference-memory.bin"
        if cs_memory.is_file():
            rtl_mem = parse_rtl_memory(memory)
            cs_mem = parse_csharp_memory(cs_memory)
            if len(rtl_mem) != len(cs_mem):
                print(f"MEMORY_MISMATCH sizes RTL={len(rtl_mem)} "
                      f"C#={len(cs_mem)}", file=sys.stderr)
                ok = False
            else:
                diffs = [(i, a, b) for i, (a, b) in enumerate(
                    zip(rtl_mem, cs_mem)) if a != b]
                if diffs:
                    print(f"MEMORY_MISMATCH words={len(rtl_mem)} "
                          f"diffs={len(diffs)}")
                    for i, a, b in diffs[:8]:
                        print(f"  @0{i:o}: RTL=0x{a:012x} C#=0x{b:012x}")
                    ok = False
                else:
                    print(f"MEMORY_OK words={len(rtl_mem)}")
        if args.emit_trace:
            compare = subprocess.run(
                [sys.executable, "-X", "utf8",
                 str(ROOT / "tools/rtl_retire_compare.py"),
                 "--rtl", str(trace),
                 "--csharp", str(output / "csharp-trace.jsonl")],
                cwd=ROOT)
            if compare.returncode:
                ok = False

    print(f"Artifacts: {output}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
