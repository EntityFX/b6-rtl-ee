#!/usr/bin/env python3
"""Prove the simulated menu -> FAT job -> media -> SoC boot path.

This is the reproducible acceptance harness for the SD/FAT menu loader.  It:

1. builds three MBR/FAT16 card images with the *existing* host routines in
   :mod:`dub_loader_image`:

   * ``card3``: three different ``*.JOB`` program images (HELLO, AB, XYZ);
   * ``card2``: two ``*.JOB`` images (used for a bad-selection negative case);
   * ``card0``: no ``*.JOB`` image (used for a missing-job negative case);

2. compiles ``sv/tb/tb_besm6_menu_boot.sv`` with Icarus Verilog together with
   the menu/loader/FAT/media RTL and the ``besm6_machine`` SoC stub;

3. runs the real UART menu (F1/F2/F3, Enter, R), checks the decoded menu
   transcript, checks the selected job bytes in the card model and through the
   post-handover media word port, then releases the SoC and compares the
   ``*64`` print stream;

4. writes ``proof.json`` and the raw transcripts below ``--out``.

The ``*.JOB`` files are pre-encoded little-endian 6-byte-word program images
(the format ``besm6_job_image_loader`` writes into media drum 1).  The program
itself is the five-word BESM-6 example used by ``sv/tb/fixtures/hello.mem``;
each package only changes the 48-bit text word so the selected package has a
distinct, checkable ``*64`` output.

Scope: this is a functional RTL simulation.  It is *not* a real SD card, a
Tang board, a bitstream, a place-and-route result, a timing result, or a native
MONSYS OS boot.  The SoC is the small ``besm6_machine`` stub (CPU + extracode
wrapper + 32K RAM + ``*64`` print), not the full MONSYS disk/DRAM system.

Examples::

    python tools/prove_menu_boot.py build --out "$env:TEMP\\opencode\\menu-boot"
    python tools/prove_menu_boot.py run   --out "$env:TEMP\\opencode\\menu-boot"
    python tools/prove_menu_boot.py all   --out "$env:TEMP\\opencode\\menu-boot"

``run`` reuses an existing build if the manifests are present; ``all`` always
rebuilds.  Exit code 0 means every simulated case passed.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
TOOLS = ROOT / "tools"

sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT / "tests"))

import dub_loader_image as dl  # noqa: E402

# Must match sv/tb/tb_besm6_menu_boot.sv.
BASE_SECTOR = 256
CARD_SECTORS = 1024
PARTITION_LBA = 1
PARTITION_SECTORS = 128
DEST_WORD = 0x008000

# The five-word hello.mem program, loaded by the stub at 0o1000 (512).
#   0o1000 *64 descriptor at 0o1002
#   0o1002 descriptor -> text at 0o1004, end of text 0x7A
#   0o1004 text word (low six bytes big-endian) + 0x7A terminator
BASE_PROGRAM = [
    0x034202000000,
    0x0D8000000000,
    0x000204000000,
    0x000000800000,
    0x2D427A000000,
]
PROG_BASE = 0o1000

# name -> (text bytes, human label).  The expected *64 stream is text + 0xFE.
PROGRAMS = [
    ("HELLO", bytes([0x2D, 0x42]), "HI"),
    ("AB", bytes([0x41, 0x42]), "AB"),
    ("XYZ", bytes([0x58, 0x59, 0x5A]), "XYZ"),
]


def program_words(text: bytes) -> list[int]:
    """Return the five-word job image that prints ``text`` via *64."""
    if len(text) > 5:
        raise ValueError("text must fit in one 48-bit word leaving 0x7A room")
    word = bytearray(6)
    word[0:len(text)] = text
    word[len(text)] = 0x7A
    return list(BASE_PROGRAM[:-1]) + [int.from_bytes(word, "big")]


def expected_output(text: bytes) -> bytes:
    return bytes(text) + b"\xFE"


def write_reversed_sector_hex(path: Path, image: bytes) -> int:
    """One 4096-bit sector per line; byte 0 lands in rd_data[7:0]."""
    assert len(image) % 512 == 0
    lines = [image[off:off + 512][::-1].hex()
             for off in range(0, len(image), 512)]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return len(lines)


def write_word_hex(path: Path, words: list[int]) -> None:
    path.write_text("\n".join(f"{w & dl.MASK48:012x}" for w in words) + "\n",
                    encoding="ascii")


def build_card(out_dir: Path, jobs: list[tuple[str, bytes]]) -> dict:
    """Build a compact MBR/FAT16 card with ``jobs`` and a zero media map.

    ``jobs`` is a list of ``(NAME, program_words_le_bytes)``.  The FAT builder
    is the same routine used by ``tools/dub_loader_image.py`` and
    ``tools/make_tang60b_sd.py``.
    """
    files = [dl.FatFile(f"{name}.JOB", data) for name, data in jobs]
    (out_dir / "jobs").mkdir(parents=True, exist_ok=True)
    for name, data in jobs:
        (out_dir / "jobs" / f"{name}.JOB").write_bytes(data)
        words = [int.from_bytes(data[i:i + 6], "little")
                 for i in range(0, len(data), 6)]
        write_word_hex(out_dir / f"expect-{name}.hex", words)

    note = (
        "BESM6 MENU BOOT PROOF IMAGE\r\n"
        f"jobs={','.join(name for name, _ in jobs)}\r\n"
        f"media_base_lba={BASE_SECTOR}\r\n"
        "Each JOB is a 48-bit-word BESM-6 program image; see docs/menu-boot-proof.md.\r\n"
    ).encode("ascii")
    files.append(dl.FatFile("LAYOUT.TXT", note))

    fat = dl.build_fat(
        files,
        total_sectors=PARTITION_SECTORS,
        fat_bits=16,
        sectors_per_cluster=1,
        root_entries=512,
        partition_lba=PARTITION_LBA,
    )
    part = dl.fat_image_bytes(fat)
    if len(part) != PARTITION_SECTORS * 512:
        raise AssertionError(f"partition size {len(part)} != "
                             f"{PARTITION_SECTORS * 512}")

    sd = bytearray(CARD_SECTORS * 512)
    sd[0:512] = dl.mbr_bytes(PARTITION_LBA, PARTITION_SECTORS, ptype=0x06)
    sd[PARTITION_LBA * 512:
       PARTITION_LBA * 512 + len(part)] = part

    # The media map starts at BASE_SECTOR.  Zero the whole drum-1 page so a
    # successful card readback can only come from the RTL loader write.
    media_page_sector = BASE_SECTOR + (dl.DRUM_WORDS * 6) // 512
    if media_page_sector + 12 > CARD_SECTORS:
        raise AssertionError("card image is too small for the drum-1 page")
    sd[media_page_sector * 512:(media_page_sector + 12) * 512] = b"\x00" * 6144

    card_path = out_dir / "card.hex"
    write_reversed_sector_hex(card_path, bytes(sd))

    info = {
        "image": str(card_path),
        "sectors": CARD_SECTORS,
        "bytes": len(sd),
        "sha256": dl.sha256_bytes(bytes(sd)),
        "mediaBaseLba": BASE_SECTOR,
        "mediaDrumPageSector": media_page_sector,
        "jobs": [name for name, _ in jobs],
        "fat": {
            "bits": 16,
            "sectorsPerCluster": 1,
            "numFats": 2,
            "rootEntries": 512,
            "partitionLba": PARTITION_LBA,
            "partitionSectors": PARTITION_SECTORS,
            "files": [
                {"name": f.name, "cluster": f.cluster, "clusters": f.clusters,
                 "bytes": len(f.data), "sha256": dl.sha256_bytes(f.data)}
                for f in fat.files
            ],
        },
    }
    (out_dir / "card.json").write_text(
        json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return info


def build_all(out_root: Path) -> dict:
    out_root.mkdir(parents=True, exist_ok=True)
    built: dict = {"schema": "besm6-menu-boot-build-v1", "cards": {}}

    job_specs = {name: program_words(text) for name, text, _ in PROGRAMS}
    job_bytes = {name: dl.le_word_bytes(words)
                 for name, words in job_specs.items()}

    three = out_root / "card3"
    built["cards"]["card3"] = build_card(
        three, [(name, job_bytes[name]) for name, _, _ in PROGRAMS])
    built["cards"]["card3"]["programs"] = {
        name: {
            "text": text.hex(),
            "label": label,
            "words": job_specs[name],
            "output": expected_output(text).hex(),
        }
        for name, text, label in PROGRAMS
    }

    two = out_root / "card2"
    built["cards"]["card2"] = build_card(
        two, [(PROGRAMS[0][0], job_bytes[PROGRAMS[0][0]]),
              (PROGRAMS[1][0], job_bytes[PROGRAMS[1][0]])])

    zero = out_root / "card0"
    built["cards"]["card0"] = build_card(zero, [])

    built["programBase"] = PROG_BASE
    built["destWord"] = DEST_WORD
    (out_root / "build.json").write_text(
        json.dumps(built, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return built


# ---------------------------------------------------------------------------
# Simulator discovery / compile / run.
# ---------------------------------------------------------------------------
def find_iverilog(explicit: str | None = None) -> tuple[Path, Path] | None:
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
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


def rtl_sources() -> list[Path]:
    import rtl_sim
    return list(rtl_sim.cpu_sources())


def compile_tb(out_dir: Path, sim: tuple[Path, Path]) -> Path:
    iverilog, _ = sim
    sources = rtl_sources() + [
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
        TB / "besm6_ram.sv",
        TB / "tb_besm6_menu_boot.sv",
    ]
    vvp = out_dir / "tb_besm6_menu_boot.vvp"
    cmd = [str(iverilog), "-g2012", "-DBESM6_SIM_PRELOAD",
           "-s", "tb_besm6_menu_boot", "-I", str(RTL), "-o", str(vvp),
           *map(str, sources)]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError("iverilog failed:\n" + proc.stdout + proc.stderr)
    return vvp


def run_case(vvp: Path, sim: tuple[Path, Path] | None, out_dir: Path,
             name: str, args: dict[str, str]) -> dict:
    transcript = out_dir / f"transcript-{name}.txt"
    log_path = out_dir / f"log-{name}.txt"
    plusargs = [f"+{key}={value}" for key, value in args.items()]
    plusargs.append(f"+TRANSCRIPT={transcript.as_posix()}")
    # ``sim`` is the Icarus (iverilog, vvp) pair; when a prebuilt Verilator
    # ``--binary`` executable is supplied, ``vvp`` *is* the executable and the
    # command line carries only the plusargs.
    if sim is None:
        cmd = [str(vvp), *plusargs]
    else:
        cmd = [str(sim[1]), str(vvp), *plusargs]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          timeout=1800)
    log = proc.stdout + proc.stderr
    log_path.write_text(log, encoding="utf-8", errors="replace")
    if transcript.is_file():
        # Read bytes: Path.read_text would apply universal-newline translation
        # and hide the CR in the menu's CRLF line endings.
        text = transcript.read_bytes().decode("latin-1")
        # Tolerate a simulator that opens the transcript in Windows text mode.
        text = text.replace("\r\r\n", "\r\n")
    else:
        text = ""
    return {
        "name": name,
        "command": cmd,
        "exitCode": proc.returncode,
        "log": str(log_path),
        "transcriptPath": str(transcript),
        "transcript": text,
        "passed": (proc.returncode == 0 and
                   "TB_BESM6_MENU_BOOT PASS" in log and
                   "MENU_BOOT_ERROR" not in log and
                   "FAIL" not in log),
        "stdout": log,
    }


def expect_in(haystack: str, needle: str, problems: list[str]) -> None:
    if needle not in haystack:
        problems.append(f"missing {needle!r}")


def expect_not_in(haystack: str, needle: str, problems: list[str]) -> None:
    if needle in haystack:
        problems.append(f"unexpected {needle!r}")


def check_transcript(case: str, result: dict) -> list[str]:
    problems: list[str] = []
    text = result["transcript"]
    log = result["stdout"]
    if not result["passed"]:
        problems.append(f"simulator did not PASS (exit {result['exitCode']})")
    if "MENU_BOOT_ERROR" in log:
        problems.append("testbench reported MENU_BOOT_ERROR")
    if case == "positive_f1":
        expect_in(text, "MENU 3\r\n", problems)
        expect_in(text, "SEL  1\r\n", problems)
        expect_in(text, "LOAD  \r\n", problems)
        expect_in(text, "DONE  \r\n", problems)
        expect_not_in(text, "ERROR \r\n", problems)
        expect_in(log, "MENU_BOOT_PROGRAM chars=3 2d 42 fe", problems)
        expect_in(log, "MENU_BOOT_CARD words=5", problems)
        expect_in(log, "MENU_BOOT_MEDIA words=5", problems)
    elif case == "positive_f2":
        expect_in(text, "MENU 3\r\n", problems)
        expect_in(text, "SEL  2\r\n", problems)
        expect_in(text, "DONE  \r\n", problems)
        expect_in(log, "MENU_BOOT_PROGRAM chars=3 41 42 fe", problems)
    elif case == "positive_f3":
        expect_in(text, "MENU 3\r\n", problems)
        expect_in(text, "SEL  3\r\n", problems)
        expect_in(text, "DONE  \r\n", problems)
        expect_in(log, "MENU_BOOT_PROGRAM chars=4 58 59 5a fe", problems)
    elif case == "bad_selection":
        expect_in(text, "MENU 2\r\n", problems)
        expect_not_in(text, "SEL  3\r\n", problems)
        expect_in(text, "LOAD  \r\n", problems)
        expect_in(text, "DONE  \r\n", problems)
        expect_in(log, "MENU_BOOT_BADSEL ignored F3 selection=0", problems)
        expect_in(log, "MENU_BOOT_PROGRAM chars=3 2d 42 fe", problems)
    elif case == "missing_job":
        if text.count("MENU 0\r\n") < 2:
            problems.append("expected two MENU 0 lines (scan + R rescan)")
        expect_not_in(text, "SEL  ", problems)
        expect_not_in(text, "LOAD  \r\n", problems)
        expect_not_in(text, "DONE  \r\n", problems)
        expect_not_in(text, "ERROR \r\n", problems)
        expect_in(log, "MENU_BOOT_NEG_NONE ok", problems)
    else:
        problems.append(f"unknown case {case!r}")
    return problems


def make_cases(build: dict) -> list[dict]:
    card3 = build["cards"]["card3"]
    card2 = build["cards"]["card2"]
    card0 = build["cards"]["card0"]
    programs = card3["programs"]

    def pos(name: str, sel: int, card: dict, job: str) -> dict:
        info = programs[job]
        return {
            "name": f"positive_f{sel}",
            "args": {
                "IMAGE": card["image"],
                "SECTORS": str(CARD_SECTORS),
                "JOBS": "3",
                "MODE": "positive",
                "SEL": str(sel),
                "EXPECT": str(Path(card["image"]).parent / f"expect-{job}.hex"),
                "WORDS": str(len(info["words"])),
                "OUT": info["output"],
                "OUTLEN": str(len(info["output"]) // 2),
                "PROGBASE": str(PROG_BASE),
            },
        }

    return [
        pos("positive_f1", 1, card3, "HELLO"),
        pos("positive_f2", 2, card3, "AB"),
        pos("positive_f3", 3, card3, "XYZ"),
        {
            "name": "bad_selection",
            "args": {
                "IMAGE": card2["image"],
                "SECTORS": str(CARD_SECTORS),
                "JOBS": "2",
                "MODE": "badsel",
                "SEL": "1",
                "EXPECT": str(Path(card2["image"]).parent /
                              "expect-HELLO.hex"),
                "WORDS": "5",
                "OUT": programs["HELLO"]["output"],
                "OUTLEN": "3",
                "PROGBASE": str(PROG_BASE),
            },
        },
        {
            "name": "missing_job",
            "args": {
                "IMAGE": card0["image"],
                "SECTORS": str(CARD_SECTORS),
                "JOBS": "0",
                "MODE": "none",
            },
        },
    ]


def cmd_build(args: argparse.Namespace) -> int:
    out = Path(args.out)
    build = build_all(out)
    print(json.dumps({
        "schema": build["schema"],
        "out": str(out),
        "cards": {name: card["image"] for name, card in build["cards"].items()},
    }, indent=2, sort_keys=True))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    out = Path(args.out)
    build_file = out / "build.json"
    if args.build or not build_file.is_file():
        build = build_all(out)
    else:
        build = json.loads(build_file.read_text(encoding="utf-8"))

    verilator_exe = getattr(args, "verilator_exe", None)
    if verilator_exe:
        vvp = Path(verilator_exe).resolve()
        if not vvp.is_file():
            print(f"verilator executable not found: {vvp}", file=sys.stderr)
            return 2
        sim = None
        print(f"verilator: {vvp}")
    else:
        sim = find_iverilog(args.iverilog_bin)
        if sim is None:
            print("iverilog/vvp not found; set IVERILOG_BIN", file=sys.stderr)
            return 2
        try:
            vvp = compile_tb(out, sim)
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 2

    cases = []
    for case in make_cases(build):
        result = run_case(vvp, sim, out, case["name"], case["args"])
        problems = check_transcript(case["name"], result)
        cases.append({
            "name": case["name"],
            "plusargs": case["args"],
            "exitCode": result["exitCode"],
            "passed": not problems,
            "problems": problems,
            "transcriptPath": result["transcriptPath"],
            "logPath": result["log"],
            "transcript": result["transcript"],
        })
        status = "PASS" if not problems else "FAIL"
        print(f"[{case['name']}] {status}")
        for problem in problems:
            print(f"    {problem}")

    proof = {
        "schema": "besm6-menu-boot-proof-v1",
        "simulationOnly": True,
        "hardwareValidated": False,
        "nativeOsBoot": False,
        "tool": "tools/prove_menu_boot.py",
        "programBase": PROG_BASE,
        "destWord": DEST_WORD,
        "cases": cases,
        "passed": all(case["passed"] for case in cases),
    }
    (out / "proof.json").write_text(
        json.dumps(proof, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print()
    print(f"proof: {out / 'proof.json'}")
    print(f"result: {'PASS' if proof['passed'] else 'FAIL'}")
    return 0 if proof["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    default_out = Path(tempfile.gettempdir()) / "opencode" / "menu-boot-proof"

    b = sub.add_parser("build", help="build the three FAT card images")
    b.add_argument("--out", default=str(default_out))
    b.set_defaults(func=cmd_build)

    r = sub.add_parser("run", help="compile and run all simulated cases")
    r.add_argument("--out", default=str(default_out))
    r.add_argument("--build", action="store_true",
                   help="rebuild the card images before running")
    r.add_argument("--iverilog-bin", default=None)
    r.add_argument("--verilator-exe", default=None,
                   help="prebuilt Verilator --binary executable for "
                        "tb_besm6_menu_boot (skips the Icarus compile)")
    r.set_defaults(func=cmd_run)

    a = sub.add_parser("all", help="build, then compile and run")
    a.add_argument("--out", default=str(default_out))
    a.add_argument("--iverilog-bin", default=None)
    a.add_argument("--verilator-exe", default=None,
                   help="prebuilt Verilator --binary executable for "
                        "tb_besm6_menu_boot (skips the Icarus compile)")
    a.set_defaults(func=lambda ns: cmd_run(argparse.Namespace(
        out=ns.out, build=True, iverilog_bin=ns.iverilog_bin,
        verilator_exe=ns.verilator_exe)))

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())


