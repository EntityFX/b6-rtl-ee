#!/usr/bin/env python3
"""Prove a real ``.dub`` job through SD/FAT/menu -> RTL machine -> STOP.

This tool is the end-to-end companion to ``tools/prove_menu_boot.py`` and
``tools/native_monsys_proof.py``.  It:

1. builds the FAT16/SD card with the existing host loader
   (:mod:`dub_loader_image`) from a real ``.dub`` job card;
2. zeroes the drum-1 page in the card image so the RTL loader must write it;
3. compiles ``sv/tb/tb_besm6_menu_job_run.sv`` with Icarus Verilog;
4. runs the bench, which presses F1/Enter, loads the selected ``*.JOB`` into
   media drum 1 through ``besm6_tang_sd_menu``/``besm6_media_sd_store``,
   releases ``besm6_soc_monsys_top`` and runs the hosted MONSYS job path to
   STOP;
5. compares the raw ``*64`` output, the final 32768-word memory, the final
   K/H/A/Y/R/C state and the loader words against the C# reference (when a
   reference fixture is supplied).

The MONSYS disk (unit 24) and every media address outside drum 1 come from the
testbench ``besm6_media_mem_sim``.  Only the job drum is supplied by the
SD/FAT/menu path; this is stated in the result JSON and the acceptance doc.

This is functional RTL simulation only.  It is not a real SD card, a board,
a bitstream, a timing result or a hardware boot claim.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
sys.path.insert(0, str(TOOLS))

import dub_loader_image as dl  # noqa: E402
import gost_decode  # noqa: E402
import rtl_retire_compare  # noqa: E402
import rtl_sim  # noqa: E402

BASE_SECTOR = 256
CARD_SECTORS = 1024
DEST_WORD = 0x008000
DEST_DRUM_WORDS = 32768


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_reversed_sector_hex(path: Path, image: bytes) -> int:
    assert len(image) % 512 == 0
    lines = [image[off:off + 512][::-1].hex()
             for off in range(0, len(image), 512)]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return len(lines)


def write_word_hex(path: Path, words: list[int], base: int = 0) -> None:
    lines = [f"@{base:06X}"]
    lines.extend(f"{word & dl.MASK48:012x}" for word in words)
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def build_card(job: Path, tapes: Path, out: Path) -> dict:
    """Build the real FAT card and the compact test card image."""
    host = out / "host"
    cmd = [
        sys.executable, "-X", "utf8", str(TOOLS / "dub_loader_image.py"),
        "build", "--dub", str(job), "--tapes", str(tapes),
        "--out", str(host), "--layout", "menu",
        "--media-base-lba", str(BASE_SECTOR),
        "--partition-lba", "1", "--partition-sectors", "128",
        "--sectors-per-cluster", "1", "--fat-bits", "16",
    ]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          timeout=300)
    if proc.returncode != 0:
        raise RuntimeError("dub_loader_image failed:\n" + proc.stdout
                           + proc.stderr)

    manifest = json.loads((host / "manifest.json").read_text(encoding="utf-8"))
    sd = bytearray((host / "sd.img").read_bytes())
    media_page_sector = BASE_SECTOR + (DEST_DRUM_WORDS * 6) // 512
    for sector in range(media_page_sector, media_page_sector + 12):
        sd[sector * 512:(sector + 1) * 512] = b"\x00" * 512
    compact = bytes(sd[:CARD_SECTORS * 512])
    card_hex = out / "card.hex"
    write_reversed_sector_hex(card_hex, compact)

    job_le = (host / "job-drum1.le6").read_bytes()
    words = [int.from_bytes(job_le[i:i + 6].ljust(6, b"\x00"), "little")
             for i in range(0, len(job_le), 6)]
    expect_hex = out / "expect.hex"
    write_word_hex(expect_hex, words)

    monsys = dl.read_simh(tapes / "monsys.9")
    disk_hex = out / "disk24.hex"
    write_word_hex(disk_hex, monsys)

    return {
        "hostManifest": str(host / "manifest.json"),
        "hostManifestSha256": sha256_file(host / "manifest.json"),
        "dub": str(job),
        "dubSha256": sha256_file(job),
        "jobDrumWords": len(words),
        "jobDrumBe6Sha256": sha256_file(host / "job-drum1.be6"),
        "jobDrumLe6Sha256": sha256_file(host / "job-drum1.le6"),
        "cardHex": str(card_hex),
        "cardSectors": CARD_SECTORS,
        "cardBytes": len(compact),
        "cardSha256": sha256_bytes(compact),
        "mediaPageSector": media_page_sector,
        "mediaBaseLba": BASE_SECTOR,
        "diskHex": str(disk_hex),
        "diskWords": len(monsys),
        "diskSha256": sha256_file(tapes / "monsys.9"),
    }


def complete_sources() -> list[Path]:
    files: list[Path] = []
    text = (ROOT / "synth" / "complete" / "besm6_complete.f").read_text(
        encoding="utf-8")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//") or line.startswith("+incdir+"):
            continue
        files.append(ROOT / line)
    return files


def loader_sources() -> list[Path]:
    return [
        RTL / "soc" / "besm6_uart.sv",
        RTL / "input" / "besm6_uart_key.sv",
        RTL / "storage" / "besm6_sd_spi.sv",
        RTL / "storage" / "besm6_sd_sector_buf.sv",
        RTL / "storage" / "besm6_sd_arbiter.sv",
        RTL / "storage" / "besm6_fat_dir_reader.sv",
        RTL / "storage" / "besm6_fat_file_stream.sv",
        RTL / "storage" / "besm6_job_image_loader.sv",
        RTL / "storage" / "besm6_media_sd_store.sv",
        RTL / "storage" / "besm6_file_list.sv",
        RTL / "storage" / "besm6_dub_menu.sv",
        RTL / "storage" / "besm6_sd_loader_top.sv",
        RTL / "platform" / "besm6_tang_sd_menu.sv",
    ]


def compile_tb(out: Path, sim: tuple[Path, Path], no_hosted_math: bool) -> Path:
    iverilog = sim[0]
    sources = (complete_sources() + loader_sources() +
               [RTL / "soc" / "besm6_soc_monsys_top.sv",
                TB / "besm6_media_mem_sim.sv",
                TB / "tb_besm6_menu_job_run.sv"])
    vvp = out / "tb_besm6_menu_job_run.vvp"
    cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_menu_job_run",
           "-I", str(RTL), "-o", str(vvp)]
    if no_hosted_math:
        cmd.append("-DBESM6_NO_HOSTED_MATH")
    cmd.extend(map(str, sources))
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          timeout=900)
    (out / "compile.log").write_text(proc.stdout + proc.stderr,
                                     encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError("iverilog failed; see compile.log\n"
                           + proc.stdout + proc.stderr)
    return vvp


def parse_fields(line: str) -> dict[str, str]:
    return {item.split("=", 1)[0]: item.split("=", 1)[1]
            for item in line.split()[1:] if "=" in item}


def parse_log(text: str) -> dict:
    result = {"stop": None, "reg": None, "chars": None, "tx": None,
              "card": None, "scan": None, "done": None, "rawPass": False}
    for line in text.splitlines():
        if line.startswith("MENU_JOB_STOP "):
            result["stop"] = parse_fields(line)
        elif line.startswith("MENU_JOB_REG "):
            result["reg"] = parse_fields(line)
        elif line.startswith("MENU_JOB_CHARS "):
            result["chars"] = parse_fields(line)
        elif line.startswith("MENU_JOB_TX_BYTES="):
            result["tx"] = line
        elif line.startswith("MENU_JOB_CARD "):
            result["card"] = parse_fields(line)
        elif line.startswith("MENU_JOB_SCAN "):
            result["scan"] = parse_fields(line)
        elif line.startswith("MENU_JOB_DONE "):
            result["done"] = parse_fields(line)
        elif "TB_BESM6_MENU_JOB_RUN PASS" in line:
            result["rawPass"] = True
    return result


def compare_output(chars: Path, expected: str | None) -> dict:
    data = chars.read_bytes() if chars.is_file() else b""
    decoded = gost_decode.decode_bytes(data)
    report = {
        "chars": len(data),
        "decodedChars": len(decoded),
        "sha256": sha256_bytes(data),
        "expectedChars": None if expected is None else len(expected),
        "exact": None,
        "containsHelloWorld": "HELLO, WORLD!" in decoded,
        "firstDiff": None,
    }
    if expected is not None:
        report["exact"] = decoded == expected
        if not report["exact"]:
            limit = min(len(decoded), len(expected))
            for index in range(limit):
                if decoded[index] != expected[index]:
                    report["firstDiff"] = {
                        "index": index,
                        "rtl": repr(decoded[max(0, index - 30):index + 30]),
                        "reference": repr(expected[max(0, index - 30):index + 30]),
                    }
                    break
            if report["firstDiff"] is None and len(decoded) != len(expected):
                report["firstDiff"] = {
                    "index": limit,
                    "kind": "length",
                    "rtl": repr(decoded[max(0, limit - 30):limit + 30]),
                    "reference": repr(expected[max(0, limit - 30):limit + 30]),
                }
    return report


def compare_memory(dump: Path, reference: Path | None) -> dict | None:
    if reference is None or not reference.is_file() or not dump.is_file():
        return None
    rtl = rtl_retire_compare.parse_rtl_memory(dump)
    cs = rtl_retire_compare.parse_csharp_memory(reference)
    diffs = [(index, a, b) for index, (a, b) in enumerate(zip(rtl, cs))
             if a != b]
    return {
        "rtlWords": len(rtl),
        "csharpWords": len(cs),
        "mismatches": len(diffs) + abs(len(rtl) - len(cs)),
        "first": [{"address": index, "rtl": f"{a:012x}",
                   "csharp": f"{b:012x}"} for index, a, b in diffs[:8]],
    }


def compare_state(reg: dict | None, reference: dict | None) -> dict | None:
    if reg is None or reference is None:
        return None
    cpu = reference.get("cpu", {})
    expected = {
        "k": int(cpu.get("k", 0)),
        "h": 1 if cpu.get("rightHalf") else 0,
        "a": int(cpu.get("a", 0)),
        "y": int(cpu.get("y", 0)),
        "r": int(cpu.get("r", 0)),
        "c": int(cpu.get("c", 0)),
    }
    actual = {
        "k": int(reg["K"], 8),
        "h": int(reg["H"], 10),
        "a": int(reg["A"], 16),
        "y": int(reg["Y"], 16),
        "r": int(reg["R"], 8),
        "c": int(reg["C"], 8),
    }
    diffs = [{"field": name, "rtl": actual[name], "reference": expected[name]}
             for name in expected if actual[name] != expected[name]]
    return {"actual": actual, "expected": expected,
            "mismatches": len(diffs), "diffs": diffs}


def find_reference(path: Path | None) -> tuple[Path | None, dict | None]:
    if path is None:
        return None, None
    if path.is_dir():
        json_path = path / "reference.json"
        mem_path = path / "reference-memory.bin"
    else:
        json_path = path
        mem_path = path.parent / "reference-memory.bin"
    if not json_path.is_file():
        return None, None
    reference = json.loads(json_path.read_text(encoding="utf-8"))
    return mem_path, reference


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--job", type=Path,
                        default=ROOT / "examples" / "assem.dub")
    parser.add_argument("--tapes", type=Path, default=ROOT / "tapes")
    parser.add_argument("--out", type=Path, required=True,
                        help="new output directory")
    parser.add_argument("--reference", type=Path, default=None,
                        help="C# fixture directory or reference.json")
    parser.add_argument("--maxc", type=int, default=40_000_000,
                        help="SoC cycle budget after handover")
    parser.add_argument("--sim-timeout", type=float, default=7200.0,
                        help="host timeout for the vvp run (seconds)")
    parser.add_argument("--iverilog-bin", default=None)
    parser.add_argument("--verilator-exe", default=None,
                        help="prebuilt Verilator --binary executable for "
                             "tb_besm6_menu_job_run; skips the Icarus compile")
    parser.add_argument("--no-hosted-math", action="store_true",
                        help="compile with -DBESM6_NO_HOSTED_MATH")
    parser.add_argument("--trace", action="store_true",
                        help="emit the full retire trace (+MONSYS_TRACE_ALL)")
    parser.add_argument("--trace-from", type=int, default=0)
    parser.add_argument("--trace-to", type=int, default=0)
    parser.add_argument("--media-diag", action="store_true",
                        help="log every media read/write transaction")
    parser.add_argument("--keep", action="store_true",
                        help="keep the compiled .vvp (always kept in --out)")
    args = parser.parse_args(argv)

    out = args.out.resolve()
    if out.exists():
        print(f"refusing to reuse existing output directory: {out}",
              file=sys.stderr)
        return 2
    out.mkdir(parents=True)
    job = args.job.resolve()
    tapes = args.tapes.resolve()

    verilator_exe = None
    if args.verilator_exe:
        verilator_exe = Path(args.verilator_exe).resolve()
        if not verilator_exe.is_file():
            print(f"verilator executable not found: {verilator_exe}",
                  file=sys.stderr)
            return 2
        if args.no_hosted_math:
            print("warning: --verilator-exe must already be built with "
                  "-DBESM6_NO_HOSTED_MATH; the runtime flag cannot change the "
                  "compiled model", file=sys.stderr)
        sim = None
    else:
        sim = rtl_sim.locate_simulator(args.iverilog_bin)
        if sim is None:
            print("iverilog/vvp not found; set IVERILOG_BIN", file=sys.stderr)
            return 2

    started = time.monotonic()
    card = build_card(job, tapes, out)
    print(f"card: {card['cardHex']} sha256={card['cardSha256']}")

    if verilator_exe is not None:
        vvp = verilator_exe
        print(f"verilator: {vvp}")
    else:
        vvp = compile_tb(out, sim, args.no_hosted_math)
        print(f"compiled: {vvp}")

    chars = out / "rtl-output.chr"
    dump = out / "rtl-memory.hex"
    transcript = out / "transcript.txt"
    run_cmd = [
        *([str(sim[1]), str(vvp)] if sim is not None else [str(vvp)]),
        f"+IMAGE={card['cardHex']}",
        f"+SECTORS={CARD_SECTORS}",
        f"+EXPECT={out / 'expect.hex'}",
        f"+WORDS={card['jobDrumWords']}",
        f"+DISK={out / 'disk24.hex'}",
        f"+MAXC={args.maxc}",
        f"+CHAROUT={chars}",
        f"+DUMPMEM={dump}",
        f"+TRANSCRIPT={transcript}",
    ]
    if args.trace:
        run_cmd.append("+MONSYS_TRACE_ALL")
        if args.trace_from:
            run_cmd.append(f"+TRACE_FROM={args.trace_from}")
        if args.trace_to:
            run_cmd.append(f"+TRACE_TO={args.trace_to}")
    if args.media_diag:
        run_cmd.append("+MEDIA_DIAG")
    run_started = time.monotonic()
    try:
        proc = subprocess.run(run_cmd, cwd=ROOT, capture_output=True,
                              text=True, timeout=args.sim_timeout)
    except KeyboardInterrupt:
        raise
    elapsed = time.monotonic() - run_started
    log = proc.stdout + proc.stderr
    (out / "rtl.log").write_text(log, encoding="utf-8", errors="replace")
    print(log)

    parsed = parse_log(log)
    reference_memory, reference = find_reference(args.reference)
    output = compare_output(chars, None if reference is None
                            else str(reference.get("output", "")))
    memory = compare_memory(dump, reference_memory)
    state = compare_state(parsed["reg"], reference)

    checks = {
        "simExit": proc.returncode,
        "testbenchPass": parsed["rawPass"],
        "stop": parsed["stop"] is not None
                and parsed["stop"].get("reason") == "HALT",
        "loaderCard": parsed["card"] is not None
                      and int(parsed["card"].get("words", -1))
                      == card["jobDrumWords"],
        "nonEmptyOutput": output["chars"] > 0,
        "helloWorld": output["containsHelloWorld"],
        "outputExact": output["exact"],
        "memoryExact": None if memory is None else memory["mismatches"] == 0,
        "stateExact": None if state is None else state["mismatches"] == 0,
    }
    required = ["testbenchPass", "stop", "loaderCard", "nonEmptyOutput",
                "helloWorld"]
    if checks["outputExact"] is not None:
        required.append("outputExact")
    ok = (proc.returncode == 0 and all(checks[key] for key in required)
          and (checks["memoryExact"] is not False)
          and (checks["stateExact"] is not False))

    result = {
        "schema": "besm6-menu-job-run-v1",
        "simulationOnly": True,
        "hardwareValidated": False,
        "nativeOsBoot": False,
        "job": str(job.relative_to(ROOT)),
        "tool": "tools/prove_menu_job_run.py",
        "commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
            text=True).stdout.strip(),
        "treeDirty": bool(subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
            text=True).stdout.strip()),
        "params": {
            "baseSector": BASE_SECTOR,
            "cardSectors": CARD_SECTORS,
            "destWord": f"0x{DEST_WORD:06x}",
            "maxc": args.maxc,
            "noHostedMath": args.no_hosted_math,
        },
        "card": card,
        "run": {
            "command": run_cmd,
            "wallSeconds": round(elapsed, 3),
            "totalSeconds": round(time.monotonic() - started, 3),
            "log": str(out / "rtl.log"),
            "chars": str(chars),
            "memory": str(dump),
            "transcript": str(transcript),
        },
        "parsed": parsed,
        "output": output,
        "memory": memory,
        "state": state,
        "checks": checks,
        "passed": ok,
    }
    (out / "result.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print(f"result: {'PASS' if ok else 'FAIL'}")
    print(f"wall: {elapsed:.1f}s")
    print(f"json: {out / 'result.json'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
