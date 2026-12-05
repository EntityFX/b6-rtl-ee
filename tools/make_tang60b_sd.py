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
                 JobProgramLoader path (same as tools/dub_loader_image.py).
                 The encoded job words are stored in the FAT root under a
                 ``NAME.DUB`` 8.3 name so the on-board menu lists them; the
                 original text is kept as ``NAME.SRC`` (not listed by the
                 menu).  The FPGA never encodes text.
    --job FILE   an already-built little-endian 6-byte-word job image; its
                 name must end in .JOB or .DUB

The helper is deliberately host-side: it never talks to a board, a card
reader or a USB cable.  Use a disk-imaging program to write the resulting
``sd.img`` to a real SDHC/SDXC card.

Examples::

    # Plan only; writes nothing.
    python tools/make_tang60b_sd.py --dub examples/assem.dub --dry-run

    # Full card image at the default 12 MiB media base.
    python tools/make_tang60b_sd.py --dub examples/assem.dub \
        --tapes tapes --out out/tang60b/assem/sd.img --sd-size-mb 32

    # Package a prebuilt little-endian job image instead (8.3 .JOB/.DUB).
    python tools/make_tang60b_sd.py --job out/assem/job-drum1.le6 \
        --name ASSEM.DUB --tapes tapes --out out/tang60b/assem/sd.img

    # List the root directory of an image.
    python tools/make_tang60b_sd.py --list out/tang60b/assem/sd.img
"""
from __future__ import annotations

import argparse
import json
import re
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
DUB_MANIFEST_NAME = "MANIFEST.TXT"

# Stable 8.3 mappings for the examples called out by the project docs.  Long
# names are intentionally not auto-truncated here: the mapping is part of the
# card contract and is repeated in the on-card MANIFEST.TXT.
KNOWN_DUB_83 = {
    "algol": "ALGOL",
    "assem": "ASSEM",
    "b/fibonacci": "BFIBON",
    "b/hello": "BHELLO",
    "bemsh": "BEMSH",
    "dhrystone-baseline-ftn": "DHRYB",
    "dhrystone-baseline": "DHRYBL",
    "dhrystone-num1-ftn": "DHRY1",
    "dhrystone-num10-ftn": "DHRY10",
    "forex": "FOREX",
    "fortran": "FORTRAN",
    "ftn": "FTN",
    "pascal": "PASCAL",
}

# Subdirectory prefixes for recursive example cards.  Files below a directory
# are named PREFIXnnn.DUB in relative-path order, leaving room for 999 files per
# group.  Root files use their sanitized/truncated stem.
SUBDIR_PREFIX = {
    "ai": "AI",
    "b": "B",
    "cernlib": "CERN",
    "games": "GAME",
    "grafor": "GRAF",
    "learning-madlen": "LMAD",
    "libraries": "LIB",
    "machines": "MACH",
    "overlay": "OVLY",
    "presentation-madlen": "PMAD",
    "quine": "Q",
    "tests": "TEST",
    "web-jobs": "WEB",
}

_83_BAD = re.compile(r"[^A-Z0-9$%'\-_@~`!(){}^#&]")


def _slug83(text: str) -> str:
    text = _83_BAD.sub("_", text.upper())
    return (text[:8] or "JOB").ljust(8, "_")


def _dub_83_map(rel_paths: list[str]) -> dict[str, str]:
    """Return a deterministic unique 8.3 basename (without .DUB) per path.

    Known doc examples keep their hand-written names.  Every other root file
    uses a sanitized/truncated stem.  Files in a known subdirectory use
    PREFIXnnn in sorted relative-path order.  Collisions get a numeric suffix.
    """
    rel_sorted = sorted(rel_paths)
    mapping: dict[str, str] = {}
    used: set[str] = set(KNOWN_DUB_83.values())
    counters: dict[str, int] = {}

    for rel in rel_sorted:
        key = rel[:-4].replace("\\", "/").lower() if rel.lower().endswith(".dub") else rel
        if key in KNOWN_DUB_83:
            mapping[rel] = KNOWN_DUB_83[key]
            used.add(KNOWN_DUB_83[key])

    for rel in rel_sorted:
        key = rel[:-4].replace("\\", "/").lower() if rel.lower().endswith(".dub") else rel
        if key in KNOWN_DUB_83:
            continue
        posix = rel.replace("\\", "/")
        parts = posix.split("/")
        if len(parts) > 1 and parts[0] in SUBDIR_PREFIX:
            prefix = SUBDIR_PREFIX[parts[0]]
            counters[prefix] = counters.get(prefix, 0) + 1
            base = f"{prefix}{counters[prefix]:03d}"
            if base in used:
                # Extremely unlikely with distinct prefixes; keep deterministic.
                for n in range(1, 1000):
                    cand = f"{prefix}{n:03d}"
                    if cand not in used:
                        base = cand
                        break
        else:
            stem = parts[-1][:-4] if parts[-1].lower().endswith(".dub") else parts[-1]
            base = _slug83(stem).rstrip("_") or "JOB"
            if base in used:
                for n in range(2, 1000):
                    suf = f"{n:02d}"
                    base = (_slug83(stem)[:8 - len(suf)] + suf)
                    if base not in used:
                        break
        if base in used:
            raise ValueError(f"cannot assign a unique 8.3 name to {rel!r}")
        used.add(base)
        mapping[rel] = base
    return mapping


def _manifest_text(mapping: dict[str, str]) -> bytes:
    lines = ["BESM6 DUB MANIFEST", "8.3-NAME<TAB>SOURCE-PATH"]
    for rel in sorted(mapping):
        lines.append(f"{mapping[rel]}.DUB\t{rel.replace(chr(92), '/')}")
    lines.append("Content: pre-encoded little-endian 48-bit job words; "
                 "text was COSY-encoded on the host.")
    return ("\r\n".join(lines) + "\r\n").encode("ascii", "replace")


@dataclass
class BuildOptions:
    dub: Path | None = None
    job: Path | None = None
    examples_dir: Path | None = None
    default_name: str | None = None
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
    if not (name.endswith(".JOB") or name.endswith(".DUB")):
        raise ValueError(
            f"FAT job name must end in .JOB or .DUB (got {name!r}); the RTL "
            "menu lists both extensions")
    base, ext = name.rsplit(".", 1)
    if not base or len(base) > 8 or len(ext) != 3:
        raise ValueError(f"FAT job name must fit 8.3 (got {name!r})")
    return name


def _encode_dub(path: Path) -> tuple[bytes, int]:
    """Host-encode one .dub to little-endian 48-bit words, like the C# path."""
    lines = dl.read_dub_lines(path)
    try:
        words = dl.dub_job_words(lines)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    return dl.le_word_bytes(words), len(lines)


def _load_sources(opts: BuildOptions) -> tuple[list[dl.FatFile], list[dict],
                                                bytes, str, str]:
    """Return (fat files, job infos, default job bytes, name, source label)."""
    if sum(bool(x) for x in (opts.dub, opts.job, opts.examples_dir)) != 1:
        raise ValueError("pass exactly one of --dub, --job or --examples-dir")

    if opts.examples_dir:
        root = Path(opts.examples_dir)
        if not root.is_dir():
            raise ValueError(f"{root}: examples directory not found")
        paths = sorted(root.rglob("*.dub"))
        if not paths:
            raise ValueError(f"{root}: no *.dub files found")
        rels = [p.relative_to(root).as_posix() for p in paths]
        mapping = _dub_83_map(rels)
        jobs: list[dict] = []
        files: list[dl.FatFile] = []
        for path, rel in zip(paths, rels):
            blob, line_count = _encode_dub(path)
            if len(blob) > dl.DRUM_WORDS * 6:
                raise ValueError(f"{rel}: encoded job exceeds one 32K-word drum")
            base = mapping[rel]
            fat_name = f"{base}.DUB"
            files.append(dl.FatFile(fat_name, blob))
            jobs.append({
                "source": rel.replace("\\", "/"),
                "fatName": fat_name,
                "sourceBytes": path.stat().st_size,
                "bytes": len(blob),
                "words": (len(blob) + 5) // 6,
                "dubLines": line_count,
                "sha256": dl.sha256_bytes(blob),
            })
        # Stable menu order: lexicographic 8.3 name, not filesystem order.
        files.sort(key=lambda f: f.name)
        jobs.sort(key=lambda j: j["fatName"])
        manifest = dl.FatFile(DUB_MANIFEST_NAME, _manifest_text(mapping))
        files.append(manifest)

        default = jobs[0]
        if opts.default_name:
            wanted = opts.default_name.strip().upper()
            match = [j for j in jobs
                     if j["fatName"].upper() == wanted
                     or j["fatName"].rsplit(".", 1)[0].upper() == wanted
                     or j["source"].upper() == wanted
                     or j["source"].upper().rsplit(".", 1)[0] == wanted]
            if not match:
                raise ValueError(
                    f"--default {opts.default_name!r} is not one of the "
                    "converted .dub files")
            default = match[0]
        default_blob = next(f.data for f in files
                            if f.name == default["fatName"])
        return (files, jobs, default_blob, default["fatName"],
                f"{root} ({len(jobs)} .dub files)")

    if opts.dub:
        dub = Path(opts.dub)
        if not dub.is_file():
            raise ValueError(f"{dub}: .dub file not found")
        blob, line_count = _encode_dub(dub)
        if len(blob) > dl.DRUM_WORDS * 6:
            raise ValueError(f"{dub}: encoded job exceeds one 32K-word drum")
        name = _validate_job_name(opts.job_name or f"{dub.stem}.DUB")
        manifest = dl.FatFile(
            DUB_MANIFEST_NAME,
            _manifest_text({dub.name: name.rsplit(".", 1)[0]}))
        info = {
            "source": dub.name,
            "fatName": name,
            "sourceBytes": dub.stat().st_size,
            "bytes": len(blob),
            "words": (len(blob) + 5) // 6,
            "dubLines": line_count,
            "sha256": dl.sha256_bytes(blob),
        }
        return ([dl.FatFile(name, blob), manifest], [info], blob, name,
                str(dub))

    job = Path(opts.job)
    if not job.is_file():
        raise ValueError(f"{job}: .JOB/.DUB file not found")
    blob = job.read_bytes()
    if len(blob) % 6:
        raise ValueError(f"{job}: size {len(blob)} is not a multiple of 6")
    if len(blob) > JOB_DRUM_WORD_BASE * 6:
        raise ValueError(f"{job}: {len(blob)} bytes exceed one 32K-word drum")
    name = _validate_job_name(opts.job_name or job.name)
    info = {
        "source": job.name,
        "fatName": name,
        "sourceBytes": job.stat().st_size,
        "bytes": len(blob),
        "words": (len(blob) + 5) // 6,
        "dubLines": 0,
        "sha256": dl.sha256_bytes(blob),
    }
    return ([dl.FatFile(name, blob)], [info], blob, name, str(job))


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
    fat_files, jobs, job_bytes, job_name, job_source = _load_sources(opts)
    if len(job_bytes) > dl.DRUM_WORDS * 6:
        raise ValueError(
            f"job image is {len(job_bytes)} bytes; only {dl.DRUM_WORDS} words fit")
    root_entries = 512 if opts.fat_bits == 16 else 0
    if root_entries and len(fat_files) > root_entries:
        raise ValueError(
            f"{len(fat_files)} FAT root entries exceed the FAT16 root "
            f"capacity ({root_entries}); use --fat-bits 32 or fewer jobs")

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
        f"dub_count={len(jobs)}\r\n"
        f"default_job={job_name}\r\n"
        f"job_bytes={len(job_bytes)}\r\n"
        f"job_words={(len(job_bytes) + 5) // 6}\r\n"
        f"drum1_word_base={JOB_DRUM_WORD_BASE}\r\n"
        f"media_base_lba={opts.base_sector}\r\n"
        f"manifest={DUB_MANIFEST_NAME}\r\n"
        "All .DUB files are host-encoded little-endian 6-byte words; "
        "the FPGA does not encode text.\r\n"
    ).encode("ascii")
    fat_files.append(dl.FatFile("LAYOUT.TXT", layout))

    fat = dl.build_fat(
        fat_files,
        total_sectors=partition_sectors,
        fat_bits=opts.fat_bits,
        sectors_per_cluster=opts.sectors_per_cluster,
        root_entries=root_entries,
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

    root_sectors = (fat.root_entries * 32 + 511) // 512
    data_sectors = partition_sectors - fat.reserved - \
        fat.num_fats * fat.fat_size_sectors - root_sectors
    used_clusters = sum(f.clusters for f in fat.files)
    free_clusters = max(0, data_sectors // fat.sectors_per_cluster - used_clusters)
    free_bytes = free_clusters * fat.sectors_per_cluster * 512
    dub_entries = [j["fatName"] for j in jobs]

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
            "rootEntriesUsed": len(fat.files),
            "dataSectors": data_sectors,
            "usedClusters": used_clusters,
            "freeClusters": free_clusters,
            "freeBytes": free_bytes,
        },
        "mediaBaseLba": opts.base_sector,
        "mediaBytes": media_bytes,
        "mediaSectors": (media_bytes + 511) // 512,
        "dubCount": len(jobs),
        "dubManifest": DUB_MANIFEST_NAME,
        "dubEntries": dub_entries,
        "jobs": jobs,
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
    entries = _root_entries(blob)
    dub = [e for e in entries if e.upper().endswith((".DUB", ".JOB"))]
    return {
        "image": name,
        "sizeBytes": len(blob),
        "sha256": dl.sha256_bytes(blob),
        "partitionType": f"0x{ptype:02X}",
        "partitionLba": part_lba,
        "partitionSectors": part_sectors,
        "fatBits": 16 if fat16 else 32,
        "dubCount": len(dub),
        "dubEntries": dub,
        "rootEntries": entries,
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
                     help="one text .dub job card; encoded on the host")
    src.add_argument("--examples-dir", metavar="DIR",
                     help="recursively convert every *.dub under DIR into one "
                          "FAT image (stable 8.3 names + MANIFEST.TXT)")
    src.add_argument("--job", metavar="FILE",
                     help="prebuilt little-endian 6-byte-word .JOB/.DUB image")
    src.add_argument("--list", metavar="SD_IMG",
                     help="list the FAT root of an existing image and exit")

    parser.add_argument("--name", metavar="NAME.JOB|NAME.DUB",
                        help="FAT 8.3 name for a single --dub/--job package")
    parser.add_argument("--default", metavar="NAME.DUB",
                        help="default job preloaded into drum 1 for "
                             "--examples-dir (default: first 8.3 name)")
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
            examples_dir=(Path(args.examples_dir) if args.examples_dir else None),
            default_name=args.default,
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
