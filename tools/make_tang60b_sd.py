#!/usr/bin/env python3
"""Build a Tang 60B-ready SD card image for the FAT/``.JOB`` menu loader.

This is a thin, board-specific wrapper around :mod:`dub_loader_image`.  It
produces the layout the Tang 60K board wrapper expects by default:

    LBA 0            MBR, partition type 0x06 (FAT16) or 0x0C (FAT32)
    LBA 2048..24575  FAT partition with NAME.DUB / NAME.JOB / LAYOUT.TXT
    LBA 24576..      raw media map used by besm6_media_sd_store

``MEDIA_SD_BASE_SECTOR`` in ``fpga/tang60k/besm6_tang60k_top.sv`` defaults to
24576, so the raw media map must start exactly there.  The selected job is
also written into the media map at drum 1 (word ``0x008000``) so the hosted
SoC sees it immediately after the menu handover.

Both source forms are supported:

    --dub FILE   text job card; encoded on the host exactly like the C#
                 JobProgramLoader path (same as tools/dub_loader_image.py)
    --job FILE   an already-built little-endian 6-byte-word job image
                 (for example the ``NAME.JOB`` produced by the other tool)

The helper is deliberately host-side: it never talks to a board, a card
reader or a USB cable.  Use a disk-imaging program to write the resulting
``sd.img`` to a real SDHC/SDXC card.

Examples::

    # Plan only; writes nothing.
    python tools/make_tang60b_sd.py --dub examples/assem.dub --dry-run

    # Full card image at the default 12 MiB media base.
    python tools/make_tang60b_sd.py --dub examples/assem.dub \
        --tapes tapes --out out/tang60b/assem/sd.img --sd-size-mb 32

    # Package a prebuilt little-endian job image instead.
    python tools/make_tang60b_sd.py --job out/assem/job-drum1.le6 \
        --name ASSEM.JOB --tapes tapes --out out/tang60b/assem/sd.img

    # List the root directory of an image.
    python tools/make_tang60b_sd.py --list out/tang60b/assem/sd.img
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

import dub_loader_image as dl

# Board defaults (keep in sync with fpga/tang60k/besm6_tang60k_top.sv).
TANG60B_BASE_SECTOR = 24_576       # 12 MiB; MEDIA_SD_BASE_SECTOR default
TANG60B_PARTITION_LBA = 2_048      # 1 MiB
# Word address of drum 1 / the selected .JOB (besm6_sd_loader_top).
JOB_DRUM_WORD_BASE = 0x008000


@dataclass
class BuildOptions:
    dub: Path | None = None
    job: Path | None = None
    job_name: str | None = None
    tapes: Path | None = None
    no_media: bool = False
    base_sector: int = TANG60B_BASE_SECTOR
    partition_lba: int = TANG60B_PARTITION_LBA
    # 0 means "from partition_lba up to the media base".
    partition_sectors: int = 0
    fat_bits: int = 16
    sectors_per_cluster: int = 4
    sd_size_mb: int = 0
    # 0 means the full 11.25 MiB media map.  A smaller value truncates the
    # tail; it is for tests/diagnostics only, because disk 24 lives near the
    # end of the real map.
    media_sectors: int = 0


@dataclass
class BuildResult:
    blob: bytes
    info: dict
    warnings: list[str] = field(default_factory=list)


def _validate_job_name(name: str) -> str:
    name = name.strip().upper()
    if not name.endswith(".JOB"):
        raise ValueError(
            f"FAT job name must end in .JOB (got {name!r}); the RTL menu only "
            "lists *.JOB files")
    base, ext = name.rsplit(".", 1)
    if not base or len(base) > 8 or len(ext) != 3:
        raise ValueError(f"FAT job name must fit 8.3 (got {name!r})")
    return name


def _load_source(opts: BuildOptions) -> tuple[list[dl.FatFile], bytes, str, str]:
    """Return (fat files, job_le_bytes, job_fat_name, job_source_label)."""
    if bool(opts.dub) == bool(opts.job):
        raise ValueError("pass exactly one of --dub or --job")

    if opts.dub:
        dub = Path(opts.dub)
        if not dub.is_file():
            raise ValueError(f"{dub}: .dub file not found")
        lines = dl.read_dub_lines(dub)
        try:
            words = dl.dub_job_words(lines)
        except ValueError as exc:
            raise ValueError(f"{dub}: {exc}") from exc
        name = opts.job_name or f"{dub.stem}.JOB"
        name = _validate_job_name(name)
        extra = [dl.FatFile(f"{dub.stem}.DUB", dub.read_bytes())]
        return ([*extra, dl.FatFile(name, dl.le_word_bytes(words))],
                dl.le_word_bytes(words), name, str(dub))

    job = Path(opts.job)
    if not job.is_file():
        raise ValueError(f"{job}: .JOB file not found")
    blob = job.read_bytes()
    if len(blob) % 6:
        raise ValueError(f"{job}: size {len(blob)} is not a multiple of 6")
    if len(blob) > JOB_DRUM_WORD_BASE * 6:
        raise ValueError(f"{job}: {len(blob)} bytes exceed one 32K-word drum")
    name = opts.job_name or job.name
    name = _validate_job_name(name)
    return ([dl.FatFile(name, blob)], blob, name, str(job))


def _root_entries(blob: bytes) -> list[str]:
    """Return 8.3 names from the MBR/FAT root of a built image."""
    if len(blob) < 1024 or blob[510:512] != b"\x55\xAA":
        raise ValueError("image has no MBR signature")
    part_lba = struct.unpack_from("<I", blob, 454)[0]
    boot = blob[part_lba * 512:(part_lba + 1) * 512]
    if len(boot) < 512:
        raise ValueError("image is too small for its partition LBA")
    bps = struct.unpack_from("<H", boot, 11)[0]
    if bps != 512:
        raise ValueError(f"unsupported bytes/sector {bps}")
    spc = boot[13]
    reserved = struct.unpack_from("<H", boot, 14)[0]
    num_fats = boot[16]
    root_entries = struct.unpack_from("<H", boot, 17)[0]
    fat16 = struct.unpack_from("<H", boot, 22)[0]
    fat32 = struct.unpack_from("<I", boot, 36)[0]
    fat_size = fat16 or fat32
    root_lba = part_lba + reserved + num_fats * fat_size
    root_sectors = (root_entries * 32 + 511) // 512
    if fat16:
        root = blob[root_lba * 512:(root_lba + max(root_sectors, 1)) * 512]
    else:
        data_lba = root_lba + root_sectors
        root_cluster = struct.unpack_from("<I", boot, 44)[0]
        off = (data_lba + (root_cluster - 2) * spc) * 512
        root = blob[off:off + spc * 512]

    names: list[str] = []
    for i in range(0, len(root), 32):
        e = root[i:i + 32]
        if len(e) < 32 or e[0] == 0:
            break
        if e[0] == 0xE5 or e[11] == 0x0F or (e[11] & 0x08):
            continue
        base = e[0:8].decode("ascii", "replace").rstrip()
        ext = e[8:11].decode("ascii", "replace").rstrip()
        names.append(base + (("." + ext) if ext else ""))
    return names


def build_image(opts: BuildOptions) -> BuildResult:
    """Build the image in memory.  No files are written."""
    if opts.base_sector <= 0:
        raise ValueError("--base-sector must be positive")
    if opts.partition_lba <= 0:
        raise ValueError("--partition-lba must be positive")
    if opts.fat_bits not in (16, 32):
        raise ValueError("--fat-bits must be 16 or 32")
    if opts.sectors_per_cluster <= 0:
        raise ValueError("--sectors-per-cluster must be positive")

    partition_sectors = opts.partition_sectors or (
        opts.base_sector - opts.partition_lba)
    if partition_sectors <= 0:
        raise ValueError("FAT partition would be empty")
    if opts.partition_lba + partition_sectors > opts.base_sector:
        raise ValueError("FAT partition would overlap the media base LBA")

    warnings: list[str] = []
    fat_files, job_bytes, job_name, job_source = _load_source(opts)
    if len(job_bytes) > dl.DRUM_WORDS * 6:
        raise ValueError(
            f"job image is {len(job_bytes)} bytes; only {dl.DRUM_WORDS} words fit")

    media = dl.MediaMap()
    if not opts.no_media:
        if not opts.tapes:
            raise ValueError("--tapes is required unless --no-media is given")
        try:
            dl.media_from_tapes(Path(opts.tapes), media)
        except ValueError as exc:
            raise ValueError(
                f"{exc}; pass --tapes <dir with monsys.9> or --no-media") from exc
    else:
        warnings.append(
            "media map has no MONSYS disk 24 (--no-media); the hosted job "
            "path will not run")

    job_words = [int.from_bytes(job_bytes[i:i + 6], "little")
                 for i in range(0, len(job_bytes), 6)]
    media.write_words(JOB_DRUM_WORD_BASE, job_words)

    layout = (
        "BESM6 TANG 60B SD IMAGE\r\n"
        f"job={job_name}\r\n"
        f"job_bytes={len(job_bytes)}\r\n"
        f"job_words={(len(job_bytes) + 5) // 6}\r\n"
        f"drum1_word_base={JOB_DRUM_WORD_BASE}\r\n"
        f"media_base_lba={opts.base_sector}\r\n"
        "The .JOB file is little-endian 6-byte words for the RTL media writer.\r\n"
    ).encode("ascii")
    fat_files.append(dl.FatFile("LAYOUT.TXT", layout))

    fat = dl.build_fat(
        fat_files,
        total_sectors=partition_sectors,
        fat_bits=opts.fat_bits,
        sectors_per_cluster=opts.sectors_per_cluster,
        root_entries=512 if opts.fat_bits == 16 else 0,
        partition_lba=opts.partition_lba,
    )
    part = dl.fat_image_bytes(fat)
    if len(part) != partition_sectors * 512:
        raise AssertionError(
            f"partition size {len(part)} != {partition_sectors * 512}")

    media_bytes = (opts.media_sectors * 512 if opts.media_sectors
                   else dl.MEDIA_TOTAL_BYTES)
    job_end = (JOB_DRUM_WORD_BASE * 6) + len(job_bytes)
    if media_bytes < job_end:
        raise ValueError(
            f"--media-sectors {opts.media_sectors} is too small for the job "
            f"(needs at least {(job_end + 511) // 512} sectors)")
    if opts.media_sectors:
        warnings.append(
            "media map is truncated (--media-sectors); test/diagnostic only")
    media_blob = bytes(media.data[:media_bytes])

    total_sectors = opts.base_sector + (media_bytes + 511) // 512
    if opts.sd_size_mb:
        total_sectors = max(total_sectors,
                            opts.sd_size_mb * 1024 * 1024 // 512)

    sd = bytearray(total_sectors * 512)
    sd[0:512] = dl.mbr_bytes(
        opts.partition_lba, partition_sectors,
        ptype=0x06 if opts.fat_bits == 16 else 0x0C)
    sd[opts.partition_lba * 512:
       opts.partition_lba * 512 + len(part)] = part
    media_off = opts.base_sector * 512
    sd[media_off:media_off + media_bytes] = media_blob

    info = {
        "schema": "besm6-tang60b-sd-v1",
        "sizeBytes": len(sd),
        "sha256": dl.sha256_bytes(bytes(sd)),
        "imageSectors": total_sectors,
        "mbr": {
            "partitionLba": opts.partition_lba,
            "partitionSectors": partition_sectors,
            "partitionType": "0x06" if opts.fat_bits == 16 else "0x0C",
        },
        "fat": {
            "bits": fat.fat_bits,
            "sectorsPerCluster": fat.sectors_per_cluster,
            "reservedSectors": fat.reserved,
            "numFats": fat.num_fats,
            "fatSizeSectors": fat.fat_size_sectors,
            "rootEntries": fat.root_entries,
        },
        "mediaBaseLba": opts.base_sector,
        "mediaBytes": media_bytes,
        "mediaSectors": (media_bytes + 511) // 512,
        "job": {
            "fatName": job_name,
            "source": job_source,
            "bytes": len(job_bytes),
            "words": (len(job_bytes) + 5) // 6,
            "drumWordBase": JOB_DRUM_WORD_BASE,
        },
        "files": [
            {"name": f.name, "cluster": f.cluster, "bytes": len(f.data),
             "sha256": dl.sha256_bytes(f.data)}
            for f in fat.files
        ],
        "rootEntries": _root_entries(bytes(sd)),
        "warnings": warnings,
        "hardwareValidated": False,
    }
    return BuildResult(blob=bytes(sd), info=info, warnings=warnings)


def list_image_from_bytes(blob: bytes, name: str = "<memory>") -> dict:
    if len(blob) < 512 or blob[510:512] != b"\x55\xAA":
        raise ValueError("image has no MBR signature")
    ptype = blob[450]
    part_lba = struct.unpack_from("<I", blob, 454)[0]
    part_sectors = struct.unpack_from("<I", blob, 458)[0]
    boot = blob[part_lba * 512:(part_lba + 1) * 512]
    fat16 = struct.unpack_from("<H", boot, 22)[0]
    fat32 = struct.unpack_from("<I", boot, 36)[0]
    return {
        "image": name,
        "sizeBytes": len(blob),
        "sha256": dl.sha256_bytes(blob),
        "partitionType": f"0x{ptype:02X}",
        "partitionLba": part_lba,
        "partitionSectors": part_sectors,
        "fatBits": 16 if fat16 else 32,
        "rootEntries": _root_entries(blob),
    }


def list_image(path: Path) -> dict:
    return list_image_from_bytes(path.read_bytes(), str(path))


def _write_outputs(result: BuildResult, out: Path, force: bool) -> dict:
    if out.exists() and not force:
        raise ValueError(f"{out} exists; pass --force to overwrite")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(result.blob)
    manifest_path = out.with_name(out.stem + ".manifest.json")
    manifest_path.write_text(
        json.dumps(result.info, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    payload = dict(result.info)
    payload["image"] = str(out)
    payload["manifest"] = str(manifest_path)
    return payload


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--dub", metavar="FILE",
                     help="text .dub job card; encoded on the host")
    src.add_argument("--job", metavar="FILE",
                     help="prebuilt little-endian 6-byte-word .JOB image")
    src.add_argument("--list", metavar="SD_IMG",
                     help="list the FAT root of an existing image and exit")

    parser.add_argument("--name", metavar="NAME.JOB",
                        help="FAT 8.3 name for the packaged job")
    parser.add_argument("--tapes", metavar="DIR", default="tapes",
                        help="directory with monsys.9 (default: tapes)")
    parser.add_argument("--no-media", action="store_true",
                        help="leave disk 24 empty (job-only diagnostic image)")
    parser.add_argument("--base-sector", type=int, default=TANG60B_BASE_SECTOR,
                        help="first media-map LBA (default: 24576)")
    parser.add_argument("--partition-lba", type=int,
                        default=TANG60B_PARTITION_LBA,
                        help="FAT partition start LBA (default: 2048)")
    parser.add_argument("--partition-sectors", type=int, default=0,
                        help="FAT partition size; 0 = media base - LBA")
    parser.add_argument("--fat-bits", type=int, choices=(16, 32), default=16)
    parser.add_argument("--sectors-per-cluster", type=int, default=4)
    parser.add_argument("--sd-size-mb", type=int, default=0,
                        help="optional minimum image size in MiB")
    parser.add_argument("--media-sectors", type=int, default=0,
                        help="truncate the media map (test/diagnostic only)")
    parser.add_argument("--out", metavar="SD_IMG",
                        default="out/tang60b/sd.img",
                        help="output image (default: out/tang60b/sd.img)")
    parser.add_argument("--force", action="store_true",
                        help="overwrite an existing output image")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the plan/manifest without writing files")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.list:
            print(json.dumps(list_image(Path(args.list)), indent=2))
            return 0

        opts = BuildOptions(
            dub=Path(args.dub) if args.dub else None,
            job=Path(args.job) if args.job else None,
            job_name=args.name,
            tapes=Path(args.tapes) if args.tapes else None,
            no_media=args.no_media,
            base_sector=args.base_sector,
            partition_lba=args.partition_lba,
            partition_sectors=args.partition_sectors,
            fat_bits=args.fat_bits,
            sectors_per_cluster=args.sectors_per_cluster,
            sd_size_mb=args.sd_size_mb,
            media_sectors=args.media_sectors,
        )
        result = build_image(opts)
        out = Path(args.out)
        if args.dry_run:
            payload = dict(result.info)
            payload["image"] = str(out)
            payload["dryRun"] = True
            payload["manifest"] = "<not written>"
            print(json.dumps(payload, indent=2, sort_keys=True))
            return 0
        payload = _write_outputs(result, out, args.force)
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
