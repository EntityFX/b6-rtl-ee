#!/usr/bin/env python3
"""Compare a bounded MONSYS cold start against the C# reference.

By default this is the zero-drum boot-only path.  With ``--job`` the bridge
loads the job and the RTL receives every mount listed in the C# fixture:
Disk 24 becomes the bootstrap ``+DISK`` catalog slot, up to two further disks
become ``+VOLUME1``/``+VOLUME2`` with their exact id and write permission, and
supported drums are preloaded at their absolute bank address.  The comparison
covers the first real job path (*NAME/*ASSEM/*EXECUTE) without claiming a
complete native OS boot.

Artifacts are written to a new directory and never overwrite existing output.
This is a functional hosted-reference comparison, not proof of a complete OS boot.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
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

BOOT_DISK_UNIT = 24          # MONSYS bootstrap disk -> catalog slot 0 (+DISK)
CATALOG_SLOTS = 3            # slot 0 + at most two additional disks
DRUM_BANKS = (0, 1, 14, 16, 17)
DRUM_WORDS = 32768
DISK_WORDS = 288 * 1024      # one dense disk image / catalog slot
WORD_BITS = 48
WORD_MASK = (1 << WORD_BITS) - 1


@dataclass(frozen=True)
class MediaMount:
    """One fixture image resolved to an RTL plusarg and memory address."""

    kind: str
    unit: int
    file: str
    words: int | None
    slot: int | None        # volume catalog slot for Disk; None for Drum
    plus_name: str          # DISK, VOLUME1, VOLUME2, DRUM0, DRUM1, ...
    base: int               # absolute hex-image base for drums; 0 for disks
    volume_id: int
    read_only: bool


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
    return [int.from_bytes(data[i:i + 6], "big") & WORD_MASK
            for i in range(0, len(data), 6)]


def write_hex_words(path: Path, words: list[int], base: int = 0) -> None:
    with path.open("w", encoding="ascii", newline="\n") as stream:
        stream.write(f"@{base:06X}\n")
        for word in words:
            stream.write(f"{word & WORD_MASK:012X}\n")


def plan_job_media(media: list[dict]) -> list[MediaMount]:
    """Map fixture media entries onto catalog slots and drum banks.

    Disk 24 is the MONSYS bootstrap and always occupies catalog slot 0
    (+DISK).  Any other Disk unit takes the next free catalog slots
    (+VOLUME1, +VOLUME2) carrying its exact ``volumeId`` and ``readOnly``.
    Drum units must be one of the historically preloadable banks and are
    encoded at their absolute bank address (``unit * 32768``).
    """
    disks: list[dict] = []
    drums: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for item in media:
        if not isinstance(item, dict):
            raise ValueError(f"fixture media entry is not an object: {item!r}")
        kind = item.get("kind")
        unit = item.get("unit")
        if kind not in ("Disk", "Drum"):
            raise ValueError(f"unsupported fixture media kind: {kind!r} "
                             f"(unit {unit!r})")
        if not isinstance(unit, int) or unit < 0:
            raise ValueError(f"fixture {kind} has invalid unit: {unit!r}")
        key = (kind, unit)
        if key in seen:
            raise ValueError(f"duplicate fixture media mount: {kind} unit {unit}")
        seen.add(key)
        if kind == "Disk":
            disks.append(item)
        else:
            drums.append(item)

    boot = [item for item in disks if item["unit"] == BOOT_DISK_UNIT]
    if len(boot) != 1:
        raise ValueError("job fixture must contain exactly one Disk unit "
                         f"{BOOT_DISK_UNIT} (MONSYS bootstrap)")
    extra_disks = [item for item in disks if item["unit"] != BOOT_DISK_UNIT]
    if len(extra_disks) > CATALOG_SLOTS - 1:
        units = ", ".join(str(item["unit"]) for item in extra_disks)
        raise ValueError(
            f"job fixture mounts {len(extra_disks)} non-{BOOT_DISK_UNIT} disks "
            f"(units {units}); at most {CATALOG_SLOTS - 1} fit beside the "
            f"bootstrap (catalog slots 1..{CATALOG_SLOTS - 1})")

    if not any(item["unit"] == 1 for item in drums):
        raise ValueError("job fixture has no Drum unit 1 (job script)")

    mounts: list[MediaMount] = []
    for slot, item in enumerate([boot[0], *extra_disks]):
        mount = _disk_mount(item, slot)
        mounts.append(mount)
    for item in sorted(drums, key=lambda entry: entry["unit"]):
        mounts.append(_drum_mount(item))
    return mounts


def _media_file(item: dict) -> tuple[str, int | None]:
    name = item.get("file")
    if not isinstance(name, str) or not name:
        raise ValueError(f"fixture {item.get('kind')} unit {item.get('unit')} "
                         "has no image file")
    words = item.get("words")
    if words is not None and (not isinstance(words, int) or words < 0):
        raise ValueError(f"fixture image {name} has invalid word count: {words!r}")
    return name, words


def _disk_mount(item: dict, slot: int) -> MediaMount:
    unit = item["unit"]
    file, words = _media_file(item)
    volume_id = item.get("volumeId")
    if not isinstance(volume_id, int) or not 0 <= volume_id <= WORD_MASK:
        raise ValueError(f"fixture Disk unit {unit} has invalid volumeId: "
                         f"{volume_id!r}")
    read_only = item.get("readOnly", False)
    if not isinstance(read_only, bool):
        raise ValueError(f"fixture Disk unit {unit} has invalid readOnly: "
                         f"{read_only!r}")
    return MediaMount(kind="Disk", unit=unit, file=file, words=words, slot=slot,
                      plus_name="DISK" if slot == 0 else f"VOLUME{slot}",
                      base=0, volume_id=volume_id, read_only=read_only)


def _drum_mount(item: dict) -> MediaMount:
    unit = item["unit"]
    if unit not in DRUM_BANKS:
        supported = ", ".join(str(bank) for bank in DRUM_BANKS)
        raise ValueError(f"fixture Drum unit {unit} is not preloadable; "
                         f"supported drum units: {supported}")
    file, words = _media_file(item)
    return MediaMount(kind="Drum", unit=unit, file=file, words=words, slot=None,
                      plus_name=f"DRUM{unit}", base=unit * DRUM_WORDS,
                      volume_id=0, read_only=False)


def write_job_media(media: list[dict], cs_out: Path,
                    output: Path) -> tuple[list[str], list[str]]:
    """Validate fixture images, export them and return (plusargs, report).

    Disk/volume images stay relative (base 0) because the memory model stages
    them into their catalog slot.  Drum images are absolute bank addresses.
    """
    mounts = plan_job_media(media)
    plusargs: list[str] = []
    report: list[str] = []
    for mount in mounts:
        image = cs_out / mount.file
        if not image.is_file():
            raise ValueError(f"fixture image not found: {image}")
        words = words_from_bin(image)
        if mount.words is not None and len(words) != mount.words:
            raise ValueError(f"{image}: {len(words)} words but fixture declares "
                             f"{mount.words}")
        capacity = DRUM_WORDS if mount.kind == "Drum" else DISK_WORDS
        if len(words) > capacity:
            raise ValueError(f"{image}: {len(words)} words exceeds "
                             f"{mount.kind} capacity {capacity}")
        hex_path = output / f"{mount.plus_name.lower()}.hex"
        write_hex_words(hex_path, words, base=mount.base)
        writable = int(not mount.read_only)
        if mount.kind == "Drum":
            plusargs.append(f"+{mount.plus_name}={hex_path}")
            detail = f"absolute base=0x{mount.base:X}"
        elif mount.slot == 0:
            plusargs.extend([f"+DISK={hex_path}",
                             f"+TAPE_ID={mount.volume_id:X}",
                             f"+DISK_RW={writable}"])
            detail = f"catalog slot 0 id=0x{mount.volume_id:X} rw={writable}"
        else:
            plusargs.extend([f"+{mount.plus_name}={hex_path}",
                             f"+{mount.plus_name}_ID={mount.volume_id:X}",
                             f"+{mount.plus_name}_RW={writable}"])
            detail = (f"catalog slot {mount.slot} id=0x{mount.volume_id:X} "
                      f"rw={writable}")
        report.append(f"media {mount.kind} unit {mount.unit} -> "
                      f"+{mount.plus_name} {detail} words={len(words)} "
                      f"file={mount.file}")
    return plusargs, report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path,
                        help="new directory for logs, traces and memory dumps")
    parser.add_argument("--reference", type=Path, default=Path("C:/projects/besm6.net"))
    parser.add_argument("--count", type=int, default=20000)
    parser.add_argument("--max-cycles", type=int, default=200000)
    parser.add_argument("--job", type=Path,
                        help="run this .dub job instead of boot-only mode; every "
                             "fixture mount (Disk 24, extra disks, drums) is "
                             "supplied to the RTL rather than silently dropped")
    parser.add_argument("--allow-stop", action="store_true",
                        help="accept matching STOP before count; still compare every trace record and memory")
    parser.add_argument("--print-media", action="store_true",
                        help="export the C# fixture, print the media-to-plusarg "
                             "mapping, and stop before RTL compilation")
    args = parser.parse_args()
    if args.count <= 0 or not 0 < args.max_cycles <= 100_000_000:
        parser.error("count must be positive; max-cycles must be in 1..100000000")
    if not BRIDGE.is_file():
        parser.error(f"missing {BRIDGE}; build tools/CSharpBridge in Release first")
    sim = locate_simulator()
    if sim is None and not args.print_media:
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
        # A media-plan diagnostic does not need the (potentially long) reference
        # run, only the load-time fixture.
        reference_steps = 0 if args.print_media else args.count
        run_to_log(["dotnet", str(BRIDGE), str(args.reference.resolve()),
                    str(job), str(cs_out), str(reference_steps)],
                   output / "csharp.log", env=env, timeout=300)

        rtl_media_args: list[str] = []
        media_report: list[str] = []
        if args.job is not None:
            # Use exactly the load-time media exported by C#; do not guess a
            # job drum or silently run a different disk image.
            manifest = json.loads((cs_out / "fixture.json").read_text(encoding="utf-8"))
            rtl_media_args, media_report = write_job_media(
                manifest.get("media", []), cs_out, output)
        else:
            disk = ROOT / "tapes/monsys.9"
            words = words_from_bin(disk)
            if len(words) != 288 * 1024:
                raise ValueError(f"unexpected MONSYS tape size: {len(words)} words")
            disk_hex = output / "disk.hex"
            write_hex_words(disk_hex, words)
            rtl_media_args.append(f"+DISK={disk_hex}")
            media_report.append(f"media Disk unit 24 -> +DISK boot-only image={disk}")

        if args.print_media:
            for line in media_report:
                print(line)
            print(f"Media plan: {output}")
            return 0

        model = output / "monsys.vvp"
        run_to_log([str(sim[0]), "-g2012", "-s", "tb_besm6_soc_monsys",
                    "-f", "synth/complete/besm6_complete.f", "-o", str(model),
                    "sv/rtl/soc/besm6_soc_monsys_top.sv", "sv/tb/besm6_media_mem_sim.sv",
                    "sv/tb/tb_besm6_soc_monsys.sv"], output / "compile.log", timeout=180)
        rtl_trace = output / "rtl-trace.txt"
        rtl_mem = output / "rtl-memory.hex"
        run_to_log([str(sim[1]), str(model), *rtl_media_args,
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
