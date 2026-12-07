#!/usr/bin/env python3
"""Build the board-top SD card hex for tb_besm6_fpga_like.

Reuses the host FAT/menu/job builder, sets the media base sector to the
full-top default (24576), puts several .JOB examples in the FAT root and writes
the reversed-sector hex the bench expects.

The default card holds the interactive games from ``examples/games`` (``2048``
first, so Enter/F1 starts it) followed by the 13 documented examples.
``--no-games`` builds the old 13-entry card, and ``--jobs``/``--job`` replace
the list completely.

Examples::

    python -X utf8 verilator/fpga_like/make_card.py \
        --out "$env:TEMP/opencode/card-all"

    python -X utf8 verilator/fpga_like/make_card.py \
        --no-games --out "$env:TEMP/opencode/card-13"

    python -X utf8 verilator/fpga_like/make_card.py \
        --jobs examples/assem.dub,examples/algol.dub \
        --out "$env:TEMP/opencode/card-two"

    python -X utf8 verilator/fpga_like/make_card.py --list-jobs
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"

BASE_JOBS = [
    "examples/assem.dub",
    "examples/algol.dub",
    "examples/forex.dub",
    "examples/fortran.dub",
    "examples/pascal.dub",
    "examples/ftn.dub",
    "examples/bemsh.dub",
    "examples/b/hello.dub",
    "examples/b/fibonacci.dub",
    "examples/dhrystone-baseline.dub",
    "examples/dhrystone-baseline-ftn.dub",
    "examples/dhrystone-num1-ftn.dub",
    "examples/dhrystone-num10-ftn.dub",
]

# Interactive line-oriented games (FORTRAN, write(54)+readc).  They appear in
# the board-top SD/FAT menu but are intentionally absent from
# verilator/hybrid/menu_runner.DEFAULT_JOBS: the batch runner expects a job to
# halt, and 2048 waits for keyboard input.  ``2048`` prints KOI-7 text.
# Games come first on the default card, so 2048 is slot 1 (Enter/F1 on the
# board-top); ``--no-games`` keeps the historical 13-example order.
GAME_JOBS = [
    "examples/games/2048.dub",
    "examples/games/guess.dub",
    "examples/games/wumpus.dub",
    "examples/games/hamurabi.dub",
    "examples/games/startrek.dub",
    "examples/games/oregon.dub",
    "examples/games/delmar.dub",
    "examples/games/quinio.dub",
    "examples/games/adventure1.dub",
]

DEFAULT_JOBS = GAME_JOBS + BASE_JOBS


def select_jobs(job: str | None, jobs: str, include_games: bool) -> list[str]:
    """Return the .dub list for one card.

    ``--job``/``--jobs`` replace the defaults; otherwise the games come first
    (2048 is slot 1) followed by the 13 documented examples, and the games are
    omitted when *include_games* is false.
    """
    if job:
        return [job]
    if jobs.strip():
        return [x for x in jobs.replace(",", " ").split() if x]
    return (list(GAME_JOBS) if include_games else []) + list(BASE_JOBS)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", default=None,
                        help="single job (overrides --jobs)")
    parser.add_argument("--jobs", default="",
                        help="comma/space-separated .dub list; default: "
                             "9 games + 13 examples")
    parser.add_argument("--no-games", action="store_true",
                        help="default card without examples/games/*")
    parser.add_argument("--list-jobs", action="store_true",
                        help="print the selected .dub list and exit")
    parser.add_argument("--tapes", default="tapes")
    parser.add_argument("--out", default=None)
    parser.add_argument("--media-base-lba", type=int, default=24576)
    parser.add_argument("--sd-size-mb", type=int, default=32)
    parser.add_argument("--partition-lba", type=int, default=1)
    parser.add_argument("--partition-sectors", type=int, default=2048)
    parser.add_argument("--sectors-per-cluster", type=int, default=1)
    parser.add_argument("--fat-bits", choices=("16", "32"), default="16")
    args = parser.parse_args(argv)

    jobs = select_jobs(args.job, args.jobs, not args.no_games)
    if args.list_jobs:
        for job in jobs:
            print(job)
        return 0
    if not args.out:
        parser.error("--out is required unless --list-jobs is used")

    out = Path(args.out).resolve()
    if out.exists():
        print(f"refusing to reuse existing output directory: {out}",
              file=sys.stderr)
        return 2
    host = out / "host"
    out.mkdir(parents=True)
    host.mkdir(parents=True)

    jobs_abs = [(ROOT / job).resolve() for job in jobs]
    for job in jobs_abs:
        if not job.is_file():
            print(f"missing job: {job}", file=sys.stderr)
            return 2

    jobs_file = out / "jobs.txt"
    jobs_file.write_text(
        "\n".join(str(job) for job in jobs_abs[1:]) + "\n",
        encoding="utf-8")

    cmd = [
        sys.executable, "-X", "utf8", str(TOOLS / "dub_loader_image.py"),
        "build",
        "--dub", str(jobs_abs[0]),
        "--out", str(host),
        "--tapes", str((ROOT / args.tapes).resolve()),
        "--layout", "menu",
        "--media-base-lba", str(args.media_base_lba),
        "--partition-lba", str(args.partition_lba),
        "--partition-sectors", str(args.partition_sectors),
        "--sectors-per-cluster", str(args.sectors_per_cluster),
        "--fat-bits", args.fat_bits,
        "--sd-size-mb", str(args.sd_size_mb),
        "--jobs-file", str(jobs_file),
    ]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stdout, proc.stderr, file=sys.stderr)
        return proc.returncode

    sd = (host / "sd.img").read_bytes()
    if len(sd) % 512:
        print("sd.img is not sector aligned", file=sys.stderr)
        return 2
    sectors = len(sd) // 512

    # The bench indexes card[sector][byte*8 +: 8] (byte 0 is the low byte), so
    # each 512-byte sector is stored reversed in the 1024-hex-digit line.
    card_hex = out / "card.hex"
    lines = [sd[off:off + 512][::-1].hex()
             for off in range(0, len(sd), 512)]
    card_hex.write_text("\n".join(lines) + "\n", encoding="ascii")

    builder_manifest = json.loads(
        (host / "manifest.json").read_text(encoding="utf-8"))
    manifest = {
        "jobs": builder_manifest.get("jobs", []),
        "jobCount": len(builder_manifest.get("jobs", [])),
        "jobShas": {str(job): sha256_file(job) for job in jobs_abs},
        "cardHex": str(card_hex),
        "cardBytes": len(sd),
        "sectors": sectors,
        "mediaBaseLba": args.media_base_lba,
        "cardSha256": hashlib.sha256(sd).hexdigest(),
        "sdImg": str(host / "sd.img"),
        "hostManifest": str(host / "manifest.json"),
    }
    (out / "card.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
