#!/usr/bin/env python3
"""Build a bootable SD image and RTL job image from a BESM-6 ``.dub`` job card.

This is a *host-side* prototype for the Tang SD/FAT menu flow.  It does not
change the C# reference and does not claim a native MONSYS OS boot.  Two output
modes are supported:

  menu  MBR at LBA 0, a FAT16/FAT32 partition at 1 MiB, and the raw media map
        at 12 MiB.  The raw media map is the byte layout consumed by
        ``besm6_media_sd_store`` with ``BASE_SECTOR = 24576``.  The FAT
        partition carries the original text as ``.SRC`` and a pre-encoded
        job-drum image (``.JOB``) for the RTL menu/loader.  It never stores raw
        text under ``.DUB``; the RTL menu treats ``.DUB`` as pre-encoded.
  raw   Legacy media-only image at LBA 0 (``BASE_SECTOR = 0``), no MBR/FAT.

Media layout (48-bit words, 6 bytes per word, *little-endian* in the SD image
because ``besm6_media_sd_store`` maps byte 0 to word bit 0):

    word 0x000000 + n                 drum 0
    word 0x008000 + n                 drum 1  (job script image)
    ...
    word 0x0C0000 + 294912*slot + n   dense disk volume slot 0..2
    word 0x198000 + n                 writable physIo clone of disk 24

The job image itself is produced exactly like
``Besm6.Runtime.Loading.JobProgramLoader.WriteScriptToDrum``: every raw line is
COSY-encoded (KOI-7, 83-column pad, space packing, 6-byte alignment), a line
starting with a backtick is one raw octal word, and a final ``*end file`` line
is appended.

Usage examples::

    python tools/dub_loader_image.py build --dub examples/assem.dub \
        --tapes tapes --out out/assem

    python tools/dub_loader_image.py build --dub examples/assem.dub \
        --fixture C:/tmp/csharp-fixture --out out/assem

    python tools/dub_loader_image.py encode --dub examples/assem.dub \
        --out out/assem/job-drum1.be6

    python tools/dub_loader_image.py verify --sd out/assem/sd.img
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

MASK48 = (1 << 48) - 1

# ---------------------------------------------------------------------------
# Media map constants (keep in sync with sv/rtl/services/besm6_media.sv).
# ---------------------------------------------------------------------------
DRUM_WORDS = 32768
DRUM_BANKS = 24
DISK_ZONES = 288
DISK_WORDS = DISK_ZONES * 1024
VOLUME_SLOTS = 3
DISK_BASE_WORD = DRUM_BANKS * DRUM_WORDS          # 0x0C0000
PHYSIO_BASE_WORD = DISK_BASE_WORD + VOLUME_SLOTS * DISK_WORDS  # 0x198000
MEDIA_TOTAL_WORDS = PHYSIO_BASE_WORD + DISK_WORDS  # 1966080
MEDIA_TOTAL_BYTES = MEDIA_TOTAL_WORDS * 6          # 11796480

MENU_MEDIA_BASE_LBA = 24576        # 12 MiB
MENU_PARTITION_LBA = 2048          # 1 MiB
DEFAULT_PARTITION_SECTORS = MENU_MEDIA_BASE_LBA - MENU_PARTITION_LBA  # 11 MiB

TAPE_MONSYS = 0xB6FBB3E73009


# ---------------------------------------------------------------------------
# 48-bit word helpers.  SIMH/TapeImage files are big-endian; the SD media map is
# little-endian (see besm6_media_sd_store.sv ST_ACCESS).
# ---------------------------------------------------------------------------
def read_simh(path: Path) -> list[int]:
    data = path.read_bytes()
    if len(data) % 6:
        raise ValueError(f"{path}: size {len(data)} is not a multiple of 6")
    return [int.from_bytes(data[i:i + 6], "big") & MASK48
            for i in range(0, len(data), 6)]


def simh_bytes(words: Iterable[int]) -> bytes:
    return b"".join((w & MASK48).to_bytes(6, "big") for w in words)


def le_word_bytes(words: Iterable[int]) -> bytes:
    return b"".join((w & MASK48).to_bytes(6, "little") for w in words)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# KOI-7 / COSY.  Port of Besm6.Runtime.Encoding.Koi7Codec + CosyEncoder.
# ---------------------------------------------------------------------------
def _build_tab0() -> bytes:
    t = bytearray(range(256))
    t[0x5C] = 0x1D
    t[0x5E] = 0x5C
    t[0x5F] = 0x5F
    t[0x60] = 0
    t[0x7B] = 0x0E
    t[0x7C] = 0x5E
    t[0x7D] = 0x0F
    t[0x7E] = 0x1F
    t[0x7F] = 0
    for i in range(26):
        t[0x61 + i] = 0x41 + i
    return bytes(t)


TAB0 = _build_tab0()

_CYRILLIC = {
    0x0401: ord("E"), 0x0404: ord("E"), 0x0406: ord("I"), 0x0407: ord("I"),
    0x0410: ord("A"), 0x0411: 0x62, 0x0412: ord("B"), 0x0413: 0x67,
    0x0414: 0x64, 0x0415: ord("E"), 0x0416: 0x76, 0x0417: 0x7A,
    0x0418: 0x69, 0x0419: 0x6A, 0x041A: ord("K"), 0x041B: 0x6C,
    0x041C: ord("M"), 0x041D: ord("H"), 0x041E: ord("O"), 0x041F: 0x70,
    0x0420: ord("P"), 0x0421: ord("C"), 0x0422: ord("T"), 0x0423: ord("Y"),
    0x0424: 0x66, 0x0425: ord("X"), 0x0426: 0x63, 0x0427: 0x7E,
    0x0428: 0x7B, 0x0429: 0x7D, 0x042A: 0x05, 0x042B: 0x79,
    0x042C: 0x78, 0x042D: 0x7C, 0x042E: 0x60, 0x042F: 0x71,
    0x0430: ord("A"), 0x0431: 0x62, 0x0432: ord("B"), 0x0433: 0x67,
    0x0434: 0x64, 0x0435: ord("E"), 0x0436: 0x76, 0x0437: 0x7A,
    0x0438: 0x69, 0x0439: 0x6A, 0x043A: ord("K"), 0x043B: 0x6C,
    0x043C: ord("M"), 0x043D: ord("H"), 0x043E: ord("O"), 0x043F: 0x70,
    0x0440: ord("P"), 0x0441: ord("C"), 0x0442: ord("T"), 0x0443: ord("Y"),
    0x0444: 0x66, 0x0445: ord("X"), 0x0446: 0x63, 0x0447: 0x7E,
    0x0448: 0x7B, 0x0449: 0x7D, 0x044A: 0x05, 0x044B: 0x79,
    0x044C: 0x78, 0x044D: 0x7C, 0x044E: 0x60, 0x044F: 0x71,
    0x0451: ord("E"), 0x0454: ord("E"), 0x0456: ord("I"), 0x0457: ord("I"),
}


def unicode_to_koi7(ch: str) -> int:
    cp = ord(ch)
    if cp < 0x80:
        return TAB0[cp]
    if cp in (0x2015,):
        return 0x25
    if cp in (0x2018,):
        return 0x20
    if cp in (0x2019,):
        return 0x33
    if cp == 0x2228:
        return 0x0A
    if cp == 0x2032:
        return 0x32
    if cp == 0x203E:
        return 0x5C
    if cp in _CYRILLIC:
        return _CYRILLIC[cp]
    if cp == 0x00B0:
        return 0x31
    if cp == 0x00D7:
        return 0x06
    if cp == 0x00F7:
        return 0x3A
    return 0


def utf8_to_koi7(text: str) -> bytes:
    out = bytearray()
    for ch in text:
        b = unicode_to_koi7(ch)
        if b:
            out.append(b)
    return bytes(out)


def encode_cosy_line(text: str) -> bytes:
    """Port of CosyEncoder.Encode over an already-KOI-7 line."""
    line = bytearray(utf8_to_koi7(text))
    n = len(line)
    pad = 83 - n
    if pad > 0:
        line.extend(b" " * pad)
    line.append(0x0A)

    out = bytearray()
    spaces = 0
    for b in line:
        if b == 0x20:
            spaces += 1
        else:
            if spaces:
                # C# casts (0x80 + numSpaces) to byte.
                out.append((0x80 + spaces) & 0xFF)
                spaces = 0
            out.append(b)
    rem = len(out) % 6
    if rem:
        out.extend(b" " * (6 - rem - 1) + b"\n")
    return bytes(out)


def parse_octal_word(text: str) -> int:
    text = text.strip()
    if not text:
        return 0
    text = text.lstrip("0") or "0"
    if len(text) > 16:
        text = text[-16:]
    if any(c < "0" or c > "7" for c in text):
        raise ValueError(f"invalid octal word: {text!r}")
    return int(text, 8) & MASK48


def dub_job_words(raw_lines: list[str]) -> list[int]:
    """Port of JobProgramLoader.WriteScriptToDrum (ForexAsFortran disabled)."""
    words: list[int] = []
    for line in raw_lines:
        line = line.rstrip("\r\n")
        if line.startswith("`"):
            words.append(parse_octal_word(line[1:]))
            continue
        enc = encode_cosy_line(line)
        for i in range(0, len(enc), 6):
            words.append(int.from_bytes(enc[i:i + 6], "big"))
    enc = encode_cosy_line("*end file")
    for i in range(0, len(enc), 6):
        words.append(int.from_bytes(enc[i:i + 6], "big"))
    if len(words) > DRUM_WORDS:
        raise ValueError(f"job drum image has {len(words)} words > {DRUM_WORDS}")
    return words


def read_dub_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return text.splitlines()


def parse_tape_mounts(lines: list[str]) -> list[dict]:
    mounts = []
    for line in lines:
        s = line.strip()
        if not s.lower().startswith("*tape"):
            continue
        rest = s.split(None, 1)
        arg = rest[1] if len(rest) > 1 else ""
        channel = None
        name = arg
        zone = None
        if "/" in arg:
            head, tail = arg.split("/", 1)
            try:
                channel = int(head.strip(), 8)
            except ValueError:
                channel = None
            name = tail.strip()
            if "," in name:
                name, z = name.rsplit(",", 1)
                try:
                    zone = int(z.strip(), 10)
                except ValueError:
                    zone = None
        mounts.append({"channel": channel, "name": name, "zone": zone})
    return mounts


# ---------------------------------------------------------------------------
# FAT builder (read-only image: FAT16 or FAT32).
# ---------------------------------------------------------------------------
@dataclass
class FatFile:
    name: str
    data: bytes
    cluster: int = 0
    clusters: int = 0

    @property
    def short_name(self) -> tuple[bytes, bytes]:
        stem = self.name.replace(" ", "").upper()
        if "." in stem:
            base, ext = stem.rsplit(".", 1)
        else:
            base, ext = stem, ""
        base = "".join(c if c.isalnum() or c in "$%'-_@~`!(){}^#&" else "_"
                       for c in base)[:8].ljust(8)
        ext = "".join(c if c.isalnum() or c in "$%'-_@~`!(){}^#&" else "_"
                      for c in ext)[:3].ljust(3)
        return base.encode("ascii"), ext.encode("ascii")


@dataclass
class FatImage:
    boot: bytes
    fat: bytes
    root: bytes
    data: bytes
    files: list[FatFile] = field(default_factory=list)
    fat_bits: int = 16
    sectors_per_cluster: int = 4
    reserved: int = 1
    num_fats: int = 2
    root_entries: int = 512
    total_sectors: int = 0
    partition_lba: int = 0

    @property
    def fat_size_sectors(self) -> int:
        return len(self.fat) // 512


def _fat_date() -> int:
    # 2026-12-04, fixed for reproducible images.
    return ((2026 - 1980) << 9) | (12 << 5) | 4


def _dir_entry(short: tuple[bytes, bytes], cluster: int, size: int,
               attr: int = 0x20) -> bytes:
    base, ext = short
    e = bytearray(32)
    e[0:8] = base
    e[8:11] = ext
    e[11] = attr
    date = _fat_date()
    struct.pack_into("<H", e, 14, 0)          # create time
    struct.pack_into("<H", e, 16, date)       # create date
    struct.pack_into("<H", e, 18, date)       # access date
    struct.pack_into("<H", e, 20, (cluster >> 16) & 0xFFFF)
    struct.pack_into("<H", e, 24, date)       # write date
    struct.pack_into("<H", e, 26, cluster & 0xFFFF)
    struct.pack_into("<I", e, 28, size & 0xFFFFFFFF)
    return bytes(e)


def build_fat(files: list[FatFile], total_sectors: int, fat_bits: int = 16,
              sectors_per_cluster: int = 4, reserved: int = 1,
              root_entries: int = 512, num_fats: int = 2,
              partition_lba: int = 0, volume_label: str = "BESM6") -> FatImage:
    if fat_bits == 32 and reserved < 32:
        reserved = 32
    if fat_bits == 16:
        root_sectors = (root_entries * 32 + 511) // 512
        fat_size = 1
        while True:
            data_sectors = total_sectors - reserved - num_fats * fat_size - root_sectors
            clusters = data_sectors // sectors_per_cluster
            need = ((clusters + 2) * 2 + 511) // 512
            if need <= fat_size:
                break
            fat_size = need
        if clusters >= 65525:
            raise ValueError("FAT16 cluster count is too large; use FAT32")
    elif fat_bits == 32:
        root_sectors = 0
        root_entries = 0
        fat_size = 1
        while True:
            data_sectors = total_sectors - reserved - num_fats * fat_size
            clusters = data_sectors // sectors_per_cluster
            need = ((clusters + 2) * 4 + 511) // 512
            if need <= fat_size:
                break
            fat_size = need
        if clusters < 65525:
            # Still build a spec-shaped FAT32 image; many readers accept it.
            pass
    else:
        raise ValueError("fat_bits must be 16 or 32")

    data_sectors = total_sectors - reserved - num_fats * fat_size - root_sectors
    clusters = data_sectors // sectors_per_cluster
    cluster_bytes = sectors_per_cluster * 512

    # Allocate files sequentially.  FAT32 reserves cluster 2 for the root
    # directory, so files start at cluster 3 there.
    next_cluster = 3 if fat_bits == 32 else 2
    chains: dict[int, int] = {}
    for f in files:
        n = max(1, (len(f.data) + cluster_bytes - 1) // cluster_bytes)
        f.cluster = next_cluster
        f.clusters = n
        for i in range(n):
            cur = next_cluster + i
            nxt = cur + 1 if i + 1 < n else 0xFFFF if fat_bits == 16 else 0x0FFFFFFF
            chains[cur] = nxt
        next_cluster += n
    end_cluster = 0xFFF8 if fat_bits == 16 else 0x0FFFFFF8
    if next_cluster > clusters + 2:
        raise ValueError(f"files need cluster {next_cluster}, only {clusters + 2} exist")

    # FAT.
    fat = bytearray(fat_size * 512)
    if fat_bits == 16:
        struct.pack_into("<H", fat, 0, 0xFFF8)
        struct.pack_into("<H", fat, 2, 0xFFFF)
        for c, nxt in chains.items():
            struct.pack_into("<H", fat, c * 2, nxt & 0xFFFF)
    else:
        struct.pack_into("<I", fat, 0, 0x0FFFFFF8)
        struct.pack_into("<I", fat, 4, 0x0FFFFFFF)
        root_cluster = 2
        # Root directory is a one-cluster chain; files start at cluster 3.
        struct.pack_into("<I", fat, root_cluster * 4, 0x0FFFFFFF)
        for c, nxt in chains.items():
            struct.pack_into("<I", fat, c * 4, nxt & 0x0FFFFFFF)

    # Root directory.
    label_entry = _dir_entry((b"BESM6   ", b"   "), 0, 0, 0x08)
    if fat_bits == 16:
        root = bytearray(root_sectors * 512)
        entries = [label_entry]
        entries += [_dir_entry(f.short_name, f.cluster, len(f.data)) for f in files]
        for i, e in enumerate(entries):
            root[i * 32:i * 32 + 32] = e
        root_cluster = 0
    else:
        root = bytearray(cluster_bytes)
        entries = [label_entry]
        entries += [_dir_entry(f.short_name, f.cluster, len(f.data)) for f in files]
        for i, e in enumerate(entries):
            root[i * 32:i * 32 + 32] = e
        root_cluster = 2

    # Data region.
    data = bytearray(data_sectors * 512)
    for f in files:
        base = (f.cluster - 2) * cluster_bytes
        data[base:base + len(f.data)] = f.data

    # Boot sector.
    boot = bytearray(512)
    boot[0:3] = b"\xEB\x3C\x90"
    boot[3:11] = b"BESM6   "
    struct.pack_into("<H", boot, 11, 512)
    boot[13] = sectors_per_cluster
    struct.pack_into("<H", boot, 14, reserved)
    boot[16] = num_fats
    struct.pack_into("<H", boot, 17, root_entries)
    if fat_bits == 32:
        struct.pack_into("<H", boot, 19, 0)
        struct.pack_into("<I", boot, 32, total_sectors)
    elif total_sectors < 65536:
        struct.pack_into("<H", boot, 19, total_sectors)
    else:
        struct.pack_into("<H", boot, 19, 0)
        struct.pack_into("<I", boot, 32, total_sectors)
    boot[21] = 0xF8
    struct.pack_into("<H", boot, 24, 32)
    struct.pack_into("<H", boot, 26, 64)
    struct.pack_into("<I", boot, 28, partition_lba)
    label = volume_label.encode("ascii")[:11].ljust(11)
    if fat_bits == 16:
        struct.pack_into("<H", boot, 22, fat_size)
        boot[36] = 0x80
        boot[38] = 0x29
        struct.pack_into("<I", boot, 39, 0x1234ABCD)
        boot[43:54] = label
        boot[54:62] = b"FAT16   "
    else:
        struct.pack_into("<H", boot, 22, 0)
        struct.pack_into("<I", boot, 36, fat_size)
        struct.pack_into("<I", boot, 44, root_cluster)
        struct.pack_into("<H", boot, 48, 1)       # FSInfo
        struct.pack_into("<H", boot, 50, 6)       # backup boot
        boot[64] = 0x80
        boot[66] = 0x29
        struct.pack_into("<I", boot, 67, 0x1234ABCD)
        boot[71:82] = label
        boot[82:90] = b"FAT32   "
    boot[510:512] = b"\x55\xAA"

    return FatImage(boot=bytes(boot), fat=bytes(fat), root=bytes(root),
                    data=bytes(data), files=files, fat_bits=fat_bits,
                    sectors_per_cluster=sectors_per_cluster,
                    reserved=reserved, num_fats=num_fats,
                    root_entries=root_entries, total_sectors=total_sectors,
                    partition_lba=partition_lba)


def fat_image_bytes(img: FatImage) -> bytes:
    if img.fat_bits == 32:
        reserved = bytearray(img.reserved * 512)
        reserved[0:512] = img.boot
        fsinfo = bytearray(512)
        struct.pack_into("<I", fsinfo, 0, 0x41615252)
        struct.pack_into("<I", fsinfo, 484, 0x61417272)
        struct.pack_into("<I", fsinfo, 488, 0xFFFFFFFF)
        struct.pack_into("<I", fsinfo, 492, 0xFFFFFFFF)
        struct.pack_into("<I", fsinfo, 508, 0xAA550000)
        if img.reserved >= 2:
            reserved[512:1024] = fsinfo
        if img.reserved >= 7:
            reserved[6 * 512:7 * 512] = img.boot
        out = bytearray(reserved)
        for _ in range(img.num_fats):
            out += img.fat
        # The FAT32 root directory lives at cluster 2 inside the data region.
        data = bytearray(img.data)
        data[0:len(img.root)] = img.root
        out += data
        return bytes(out)
    out = bytearray()
    out += img.boot
    out += b"\x00" * (img.reserved - 1) * 512
    for _ in range(img.num_fats):
        out += img.fat
    out += img.root
    out += img.data
    return bytes(out)


def mbr_bytes(partition_lba: int, partition_sectors: int, ptype: int = 0x06) -> bytes:
    mbr = bytearray(512)
    # Partition entry 0.
    mbr[446] = 0x80
    mbr[447:450] = b"\x00\x02\x00"      # start CHS (informational)
    mbr[450] = ptype
    mbr[451:454] = b"\xFE\xFF\xFF"      # end CHS (informational)
    struct.pack_into("<I", mbr, 454, partition_lba)
    struct.pack_into("<I", mbr, 458, partition_sectors)
    mbr[510:512] = b"\x55\xAA"
    return bytes(mbr)


# ---------------------------------------------------------------------------
# Media map.
# ---------------------------------------------------------------------------
class MediaMap:
    def __init__(self) -> None:
        self.data = bytearray(MEDIA_TOTAL_BYTES)

    def write_words(self, base_word: int, words: Iterable[int]) -> None:
        off = base_word * 6
        blob = le_word_bytes(words)
        end = off + len(blob)
        if end > len(self.data):
            raise ValueError(f"media write {base_word}+{len(blob)//6} exceeds map")
        self.data[off:end] = blob

    def read_word(self, word: int) -> int:
        off = word * 6
        return int.from_bytes(self.data[off:off + 6], "little")


def media_from_fixture(fixture: Path, media: MediaMap) -> dict:
    """Load a C# fixture directory (media-*.bin, big-endian 6-byte words)."""
    manifest_path = fixture / "fixture.json"
    if not manifest_path.is_file():
        raise ValueError(f"{fixture}: fixture.json not found")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    loaded = []
    disk_slots = 0
    for item in manifest.get("media", []):
        kind = str(item["kind"]).lower()
        unit = int(item["unit"])
        path = fixture / item["file"]
        words = read_simh(path)
        if kind == "drum":
            if unit >= DRUM_BANKS:
                raise ValueError(f"fixture drum unit {unit} is outside 0..23")
            media.write_words(unit * DRUM_WORDS, words)
        elif kind == "disk":
            if unit == 24:
                slot = 0
            else:
                disk_slots += 1
                slot = disk_slots
            if slot >= VOLUME_SLOTS:
                raise ValueError(f"fixture disk unit {unit} needs slot {slot}, "
                                 f"only {VOLUME_SLOTS} slots")
            media.write_words(DISK_BASE_WORD + slot * DISK_WORDS, words)
            if slot == 0:
                media.write_words(PHYSIO_BASE_WORD, words)
        else:
            raise ValueError(f"unsupported fixture media kind {kind!r}")
        loaded.append({"kind": kind, "unit": unit, "words": len(words),
                       "slot": 0 if kind == "drum" else slot})
    return {"source": str(fixture), "media": loaded}


def media_from_tapes(tapes: Path, media: MediaMap) -> dict:
    monsys = tapes / "monsys.9"
    if not monsys.is_file():
        raise ValueError(f"{monsys} not found; pass --tapes with monsys.9")
    words = read_simh(monsys)
    if len(words) > DISK_WORDS:
        raise ValueError(f"{monsys}: {len(words)} words > {DISK_WORDS}")
    media.write_words(DISK_BASE_WORD, words)
    media.write_words(PHYSIO_BASE_WORD, words)
    return {"monsys": str(monsys), "words": len(words)}


# ---------------------------------------------------------------------------
# Commands.
# ---------------------------------------------------------------------------
def job_fat_name(stem: str) -> str:
    """Return the 8.3 FAT base name for a .dub job stem."""
    return "".join(ch for ch in stem.upper() if ch.isalnum())[:8] or "JOB"


def build_command(args: argparse.Namespace) -> int:
    dub = Path(args.dub)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    lines = read_dub_lines(dub)
    jobs: list[Path] = [dub]
    if getattr(args, "jobs_file", None):
        for raw in Path(args.jobs_file).read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            extra = Path(line)
            if not extra.is_absolute():
                extra = Path.cwd() / extra
            extra = extra.resolve()
            if extra not in [j.resolve() for j in jobs]:
                jobs.append(extra)

    if args.fixture:
        fixture = Path(args.fixture)
        media = MediaMap()
        media_info = media_from_fixture(fixture, media)
        job_words = None
        job_source = "fixture"
        # Prefer the C# drum-1 image; it is the exact hosted job image.
        drum1 = fixture / "media-drum-1.bin"
        if drum1.is_file():
            job_words = read_simh(drum1)
            media.write_words(DRUM_WORDS, job_words)
        else:
            job_words = dub_job_words(lines)
            media.write_words(DRUM_WORDS, job_words)
            job_source = "python-cosy"
    else:
        media = MediaMap()
        media_info = media_from_tapes(Path(args.tapes), media)
        job_words = dub_job_words(lines)
        media.write_words(DRUM_WORDS, job_words)
        job_source = "python-cosy"

    job_words = list(job_words)
    job_be = simh_bytes(job_words)
    (out / "job-drum1.be6").write_bytes(job_be)
    (out / "job-drum1.le6").write_bytes(le_word_bytes(job_words))
    (out / "media.bin").write_bytes(bytes(media.data))

    job_specs: list[tuple[Path, list[int]]] = [(dub, list(job_words))]
    for extra in jobs[1:]:
        job_specs.append((extra, dub_job_words(read_dub_lines(extra))))

    manifest: dict = {
        "schema": "besm6-dub-loader-image-v1",
        "dub": str(dub),
        "dubSha256": sha256_file(dub),
        "job": {
            "words": len(job_words),
            "source": job_source,
            "be6": "job-drum1.be6",
            "le6": "job-drum1.le6",
            "sha256Be6": sha256_bytes(job_be),
            "drumWordBase": DRUM_WORDS,
            "mediaSectorBase": DRUM_WORDS * 6 // 512,
        },
        "media": {
            "totalWords": MEDIA_TOTAL_WORDS,
            "totalBytes": MEDIA_TOTAL_BYTES,
            "diskSlot0Word": DISK_BASE_WORD,
            "physioCloneWord": PHYSIO_BASE_WORD,
            "wordByteOrder": "little-endian-6",
            "source": media_info,
        },
        "tapeMounts": parse_tape_mounts(lines),
        "files": [],
        "layout": args.layout,
        "warnings": [
            "Host-side prototype: hosted MONSYS job path only.",
            "Native MONSYS OS boot is not proven; see docs/monsys.md.",
            "No real SD card or C# runtime was exercised by this builder.",
        ],
        "hardwareOsBootProven": False,
    }
    job_manifest: list[dict] = []

    if args.layout == "raw":
        sd = bytes(media.data)
        (out / "sd.img").write_bytes(sd)
        manifest["sdImage"] = {
            "layout": "raw-media",
            "mediaBaseLba": 0,
            "bytes": len(sd),
            "sha256": sha256_bytes(sd),
        }
    else:
        partition_lba = int(args.partition_lba)
        partition_sectors = int(args.partition_sectors)
        if partition_lba + partition_sectors > int(args.media_base_lba):
            raise ValueError("FAT partition would overlap the media base LBA")
        file_specs: list[FatFile] = []
        used_names: set[str] = set()
        for job, words in job_specs:
            base = job_fat_name(job.stem)
            name = base
            suffix = 1
            while name in used_names:
                name = (base[:7] + str(suffix))[:8]
                suffix += 1
            used_names.add(name)
            # Original job card.  The menu lists the pre-encoded .JOB image.
            file_specs.append(FatFile(f"{name}.SRC", job.read_bytes()))
            file_specs.append(FatFile(f"{name}.JOB", le_word_bytes(words)))
            job_manifest.append({
                "name": f"{name}.JOB",
                "dub": str(job),
                "words": len(words),
                "sha256": sha256_file(job),
            })
        # Human-readable layout note.
        note_lines = [
            "BESM6 DUB LOADER IMAGE",
            f"jobs={len(job_specs)}",
            f"drum1_word_base={DRUM_WORDS}",
            f"drum1_lba={DRUM_WORDS * 6 // 512}",
            f"disk24_word_base={DISK_BASE_WORD}",
            f"physio_word_base={PHYSIO_BASE_WORD}",
            f"media_base_lba={args.media_base_lba}",
        ]
        note_lines += [f"job={item['name']} {item['dub']}"
                       for item in job_manifest]
        note_lines.append(
            "The .JOB file is little-endian 6-byte words for the RTL media writer.")
        note = ("\r\n".join(note_lines) + "\r\n").encode("ascii")
        file_specs.append(FatFile("LAYOUT.TXT", note))

        fat = build_fat(file_specs, total_sectors=partition_sectors,
                        fat_bits=int(args.fat_bits),
                        sectors_per_cluster=int(args.sectors_per_cluster),
                        root_entries=512 if int(args.fat_bits) == 16 else 0,
                        partition_lba=partition_lba)
        part = fat_image_bytes(fat)
        if len(part) != partition_sectors * 512:
            raise AssertionError(f"partition size {len(part)} != "
                                 f"{partition_sectors * 512}")
        total_sectors = int(args.media_base_lba) + (MEDIA_TOTAL_BYTES + 511) // 512
        if args.sd_size_mb:
            total_sectors = max(total_sectors, int(args.sd_size_mb) * 1024 * 1024 // 512)
        sd = bytearray(total_sectors * 512)
        sd[0:512] = mbr_bytes(partition_lba, partition_sectors,
                              ptype=0x06 if int(args.fat_bits) == 16 else 0x0C)
        sd[partition_lba * 512:partition_lba * 512 + len(part)] = part
        media_off = int(args.media_base_lba) * 512
        sd[media_off:media_off + MEDIA_TOTAL_BYTES] = media.data
        (out / "sd.img").write_bytes(bytes(sd))
        manifest["files"] = [
            {"name": f.name, "cluster": f.cluster, "clusters": f.clusters,
             "bytes": len(f.data), "sha256": sha256_bytes(f.data)}
            for f in fat.files
        ]
        manifest["fat"] = {
            "bits": fat.fat_bits,
            "sectorsPerCluster": fat.sectors_per_cluster,
            "reservedSectors": fat.reserved,
            "numFats": fat.num_fats,
            "fatSizeSectors": fat.fat_size_sectors,
            "rootEntries": fat.root_entries,
            "totalSectors": fat.total_sectors,
            "partitionLba": partition_lba,
            "partitionSectors": partition_sectors,
            "partitionType": "0x06" if fat.fat_bits == 16 else "0x0C",
        }
        manifest["sdImage"] = {
            "layout": "mbr-fat-media",
            "mediaBaseLba": int(args.media_base_lba),
            "partitionLba": partition_lba,
            "bytes": len(sd),
            "sha256": sha256_bytes(bytes(sd)),
            "mediaSectorBase": int(args.media_base_lba),
        }
        manifest["rtl"] = {
            "mediaStoreBaseSector": int(args.media_base_lba),
            "note": "set besm6_media_sd_store BASE_SECTOR (and the Tang top "
                    "parameter) to this value",
        }

    manifest["jobs"] = job_manifest
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


def encode_command(args: argparse.Namespace) -> int:
    words = dub_job_words(read_dub_lines(Path(args.dub)))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(simh_bytes(words))
    print(f"wrote {out}: {len(words)} words")
    return 0


def verify_command(args: argparse.Namespace) -> int:
    path = Path(args.sd)
    blob = path.read_bytes()
    if len(blob) < 512:
        raise SystemExit("image is too small")
    mbr = blob[:512]
    if mbr[510:512] != b"\x55\xAA":
        raise SystemExit("no MBR signature")
    ptype = mbr[450]
    part_lba = struct.unpack_from("<I", mbr, 454)[0]
    part_sectors = struct.unpack_from("<I", mbr, 458)[0]
    boot = blob[part_lba * 512:(part_lba + 1) * 512]
    bps = struct.unpack_from("<H", boot, 11)[0]
    spc = boot[13]
    reserved = struct.unpack_from("<H", boot, 14)[0]
    num_fats = boot[16]
    root_entries = struct.unpack_from("<H", boot, 17)[0]
    fat16 = struct.unpack_from("<H", boot, 22)[0]
    fat32 = struct.unpack_from("<I", boot, 36)[0]
    fat_size = fat16 or fat32
    if bps != 512:
        raise SystemExit(f"unsupported bytes/sector {bps}")
    assert ptype in (0x06, 0x0E, 0x0B, 0x0C), f"unexpected partition type {ptype:#x}"
    root_lba = part_lba + reserved + num_fats * fat_size
    root_sectors = (root_entries * 32 + 511) // 512
    if fat16:
        root = blob[root_lba * 512:(root_lba + max(root_sectors, 1)) * 512]
    else:
        data_lba = root_lba + root_sectors
        root_cluster = struct.unpack_from("<I", boot, 44)[0]
        off = (data_lba + (root_cluster - 2) * spc) * 512
        root = blob[off:off + spc * 512]
    names = []
    for i in range(0, len(root), 32):
        e = root[i:i + 32]
        if len(e) < 32 or e[0] == 0:
            break
        if e[0] == 0xE5 or e[11] == 0x0F or (e[11] & 0x08):
            continue
        base = e[0:8].decode("ascii", "replace").rstrip()
        ext = e[8:11].decode("ascii", "replace").rstrip()
        names.append(base + (("." + ext) if ext else ""))
    print(json.dumps({
        "image": str(path),
        "partitionType": f"0x{ptype:02X}",
        "partitionLba": part_lba,
        "partitionSectors": part_sectors,
        "fatSizeSectors": fat_size,
        "rootEntries": names,
        "sha256": sha256_bytes(blob),
    }, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    b = sub.add_parser("build", help="build media/job/SD outputs")
    b.add_argument("--dub", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--tapes", default="tapes",
                   help="directory with monsys.9 (ignored with --fixture)")
    b.add_argument("--fixture", default=None,
                   help="optional C# fixture directory (media-*.bin)")
    b.add_argument("--jobs-file", default=None,
                   help="optional text file with extra .dub paths (one per line)")
    b.add_argument("--layout", choices=("menu", "raw"), default="menu")
    b.add_argument("--media-base-lba", type=int, default=MENU_MEDIA_BASE_LBA)
    b.add_argument("--partition-lba", type=int, default=MENU_PARTITION_LBA)
    b.add_argument("--partition-sectors", type=int,
                   default=DEFAULT_PARTITION_SECTORS)
    b.add_argument("--fat-bits", choices=("16", "32"), default="16")
    b.add_argument("--sectors-per-cluster", type=int, default=4)
    b.add_argument("--sd-size-mb", type=int, default=0,
                   help="minimum image size; 0 = media tail only")
    b.set_defaults(func=build_command)

    e = sub.add_parser("encode", help="write a job-drum image only")
    e.add_argument("--dub", required=True)
    e.add_argument("--out", required=True)
    e.set_defaults(func=encode_command)

    v = sub.add_parser("verify", help="inspect MBR/FAT root of an SD image")
    v.add_argument("--sd", required=True)
    v.set_defaults(func=verify_command)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
