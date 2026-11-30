#!/usr/bin/env python3
"""Export a BESM-6 tape/disk image to RTL hex plus a SHA-256 meta record.

Input is the dense SIMH image used by ``Besm6.Runtime/Storage/TapeImage.cs``:
6 bytes per 48-bit big-endian word, 1024 words per zone (word index =
1024*zone + 256*sector).  This is the same byte layout that
``harness/dubna.py`` and ``chips/block_io.py`` read for E70 exchanges; it is
not the 1032-word scratch/format layout of ``chips/disk_format.py``.

The source image is opened read-only and is never rewritten.  The exporter
does not copy a host file into the repository: it writes a new hex image and
a new meta JSON at the requested path.

Existing project models are reused for validation and provenance:

* ``chips/uvu_block.py`` -- source-backed E70 control-word fields and the
  drum/disk unit split (used to build and decode the reference control words);
* ``chips/block_io.py`` -- tape volume-id table from ``TapeImage.cs``;
* ``chips/drum.py`` -- drum capacity used to reject an oversized drum image.

The output is a functional preload for ``sv/rtl/besm6_media.sv``.  It is not
a physical disk geometry, not a verified controller image and not evidence of
OS boot.

The RTL disk image is a dense 288-zone x 1024-word image (294912 words), the
same geometry ``TapeImage`` uses for an empty 288-zone disk, so a full
Dhrystone/MONSYS disk is exported without truncation.  Drum controllers 0, 1,
16 and 17 are attached; ``physIo`` drum 17+ follows the C# MapDrumToDisk(17,
24) policy and is recorded in the meta JSON.

Examples:
  python -X utf8 tools/export_rtl_media.py --kind disk --unit 24 \
      --image reports/csharp-dhrystone-reference-200-20261129/media-disk-24.bin \
      --out sv/tb/fixtures/media --name disk24_288z --force
  python -X utf8 tools/export_rtl_media.py --kind drum --unit 16 \
      --image reports/csharp-dhrystone-reference-200-20261129/final-media-drum-16.bin \
      --out sv/tb/fixtures/media --name drum16 --force
  python -X utf8 tools/export_rtl_media.py --kind drum --unit 0 \
      --image reports/rtl-media/mini_drum.simh --words 8 \
      --out sv/tb/fixtures/media --name drum0 --force
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))

import block_io as BLOCK  # noqa: E402
import drum as DRUM  # noqa: E402
import uvu_block as UVU  # noqa: E402

SCHEMA = "besm6-rtl-media-v1"
MASK48 = (1 << 48) - 1
WORD_BYTES = 6
ZONE_WORDS = 1024          # TapeImage.PageNWords
RTL_DISK_ZONES = 288       # dense TapeImage disk geometry in besm6_media.sv
DRUM_CONTROLLERS = (0, 1, 16, 17)
DRUM_WORDS = 32768
DISK_BASE = UVU.DRUM_UNITS  # 24
DISK_LAST = 39
MAPPED_DRUM = 17           # C# MapDrumToDisk(17, 24)
MAPPED_DISK = 24


class ExportError(ValueError):
    """The requested image cannot be represented by this exporter."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def read_simh_image(path):
    """Read a word48-be6 image read-only; return (bytes, words)."""
    path = Path(path)
    if not path.is_file():
        raise ExportError(f"source image not found: {path}")
    data = path.read_bytes()
    if not data:
        raise ExportError("source image is empty")
    if len(data) % WORD_BYTES:
        raise ExportError(
            f"source image size {len(data)} is not a multiple of {WORD_BYTES}")
    words = [int.from_bytes(data[index:index + WORD_BYTES], "big")
             for index in range(0, len(data), WORD_BYTES)]
    return data, words


def select_words(words, *, zones=None, words_limit=None):
    """Apply an explicit, recorded truncation to a dense image."""
    if zones is not None and words_limit is not None:
        raise ExportError("use either --zones or --words, not both")
    total = len(words)
    if words_limit is not None:
        if words_limit < 1:
            raise ExportError("--words must be positive")
        selected = words[:words_limit]
    elif zones is not None:
        if zones < 1:
            raise ExportError("--zones must be positive")
        selected = words[:zones * ZONE_WORDS]
    else:
        selected = list(words)
    if not selected:
        raise ExportError("selected image is empty")
    return selected, total


def check_device(kind, unit, selected):
    """Validate the unit against the source-backed E70 drum/disk split."""
    if kind == "drum":
        if unit not in DRUM_CONTROLLERS:
            raise ExportError(
                f"drum unit {unit} is unsupported; the simplified RTL block "
                "accepts controllers 0, 1, 16 and 17")
        capacity = DRUM.WORDS
        if len(selected) > capacity:
            raise ExportError(
                f"drum image has {len(selected)} words; capacity is {capacity}")
    elif kind in ("disk", "tape"):
        if not DISK_BASE <= unit <= DISK_LAST:
            raise ExportError(
                f"disk unit {unit} is unsupported; the simplified RTL block "
                f"accepts units {DISK_BASE}..{DISK_LAST}")
        capacity = RTL_DISK_ZONES * ZONE_WORDS
        if len(selected) > capacity:
            raise ExportError(
                f"disk image has {len(selected)} words; the simplified RTL "
                f"block addresses {RTL_DISK_ZONES} dense zones ({capacity} "
                "words); use --zones/--words for an explicitly recorded slice")
    else:
        raise ExportError(f"unknown media kind {kind!r}")


def e70_control_words(kind, unit):
    """Reference read/write control words for zone/tract 0, sector 0, page 0.

    Fields are built from the constants in ``chips/uvu_block.py`` and then
    decoded back with the independent ``decode_e70`` so a divergence is an
    error, not a silent assumption.
    """
    base = (unit & UVU.E70_UNIT_MASK) << UVU.E70_UNIT_SHIFT
    read = base | (1 << UVU.E70_READ_BIT)
    write = base
    records = {}
    for name, control in (("read", read), ("write", write)):
        transfer = UVU.decode_e70(control)
        expected_device = "drum" if kind == "drum" else "host"
        if transfer.unit != unit or transfer.device != expected_device:
            raise ExportError(
                f"E70 control decode diverged for {name}: unit={transfer.unit} "
                f"device={transfer.device}")
        records[name] = {
            "control": f"0x{control:012x}",
            "control_octal": f"0{control:o}",
            "unit": transfer.unit,
            "device": transfer.device,
            "is_read": transfer.is_read,
            "sect_io": transfer.sect_io,
            "page": transfer.mem_page,
            "memory_address": transfer.mem_address,
            "words": transfer.words,
        }
    return records


def volume_id_for(source_name):
    """Known TapeImage volume id for a source file name, or None."""
    return BLOCK.TAPE_FILE_TO_ID.get(Path(source_name).name)


def hex_text(words):
    return "".join(f"{word & MASK48:012x}\n" for word in words)


def build_meta(*, source, source_bytes, source_words, kind, unit, selected,
               hex_name, hex_data, zones, words_limit, note=None):
    known_id = volume_id_for(source.name)
    meta = {
        "schema": SCHEMA,
        "scope": ("functional RTL media preload for sv/rtl/besm6_media.sv; "
                  "not a physical disk geometry, not a verified controller "
                  "and not an OS boot proof"),
        "provenance_note": None if note is None else str(note),
        "source": {
            "name": source.name,
            "bytes": len(source_bytes),
            "sha256": sha256_bytes(source_bytes),
            "format": "word48-be6",
            "layout": ("dense TapeImage: 6 bytes/word, 1024 words/zone, "
                       "word index = 1024*zone + 256*sector"),
            "total_words": len(source_words),
            "modified": False,
        },
        "export": {
            "hex_name": hex_name,
            "hex_bytes": len(hex_data),
            "hex_sha256": sha256_bytes(hex_data),
            "words": len(selected),
            "full_zones": (len(selected) // ZONE_WORDS
                           if kind in ("disk", "tape") else None),
            "partial_zone_words": (len(selected) % ZONE_WORDS
                                   if kind in ("disk", "tape") else None),
            "truncated": len(selected) != len(source_words),
            "zones_requested": zones,
            "words_requested": words_limit,
            "rtl_capacity_words": (DRUM.WORDS if kind == "drum"
                                   else RTL_DISK_ZONES * ZONE_WORDS),
            "rtl_capacity_zones": (None if kind == "drum" else RTL_DISK_ZONES),
            "dense_zero_fill_beyond_export": True,
        },
        "device": {
            "kind": kind,
            "e70_unit": unit,
            "drum_controller": unit if kind == "drum" else None,
            "disk_unit": unit if kind in ("disk", "tape") else None,
            "known_volume_id": None if known_id is None else f"0x{known_id:012x}",
            "read_only_source": True,
            "rtl_image_port": "media_we_i/media_sel_i/media_addr_i",
            "plusarg_load": (f"+DRUM{unit}=<hex>" if kind == "drum"
                             else "+DISK=<hex>"),
        },
        "map_drum_to_disk": {
            "policy": "C# MapDrumToDisk(17, 24)",
            "mapped_drum": MAPPED_DRUM,
            "disk_unit": MAPPED_DISK,
            "disk_zones": RTL_DISK_ZONES,
            "note": ("physIo drum unit >= mapped_drum is served by the dense "
                     "disk image at zone tract + (unit - mapped_drum) * 32; "
                     "this is a C# policy, not a hardware passport"),
        },
        "control_words": e70_control_words(kind, unit),
        "validation": {
            "uvu_decode_e70": "passed",
            "drum_capacity": (DRUM.WORDS if kind == "drum" else None),
            "source_readback_ok": True,
            "hex_readback_ok": True,
            "verified": False,
        },
        "limitations": [
            "no physical disk geometry, rotation, seek or sector headers",
            "no RAS/CAS, refresh, ECC or electrical timing",
            "no E57 filesystem; only the *57 mount protocol is simplified",
            "not evidence of OS boot or of a historical controller",
        ],
    }
    return meta


def export_image(*, image, kind, unit, out_dir, name=None, zones=None,
                 words_limit=None, force=False, note=None):
    source = Path(image)
    source_bytes, source_words = read_simh_image(source)
    selected, total = select_words(source_words, zones=zones,
                                   words_limit=words_limit)
    check_device(kind, unit, selected)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base_name = name or f"{kind}{unit}"
    hex_path = out_dir / f"{base_name}.hex"
    meta_path = out_dir / f"{base_name}.meta.json"
    if not force:
        for path in (hex_path, meta_path):
            if path.exists():
                raise ExportError(
                    f"output exists: {path} (use --force to replace)")
    hex_data = hex_text(selected).encode("ascii")
    meta = build_meta(source=source, source_bytes=source_bytes,
                      source_words=source_words, kind=kind, unit=unit,
                      selected=selected, hex_name=hex_path.name,
                      hex_data=hex_data, zones=zones, words_limit=words_limit,
                      note=note)
    if sha256_bytes(source.read_bytes()) != meta["source"]["sha256"]:
        raise ExportError("source image changed during export")
    with hex_path.open("w", encoding="ascii", newline="\n") as stream:
        stream.write(hex_data.decode("ascii"))
    with meta_path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    # Read the written hex back; the meta hash must describe the actual bytes.
    written = hex_path.read_bytes()
    if sha256_bytes(written) != meta["export"]["hex_sha256"]:
        raise ExportError("hex readback hash mismatch")
    restored = [int(line, 16) for line in written.decode("ascii").splitlines()]
    if restored != selected:
        raise ExportError("hex readback words differ from the source slice")
    return {"hex": hex_path, "meta": meta_path, "meta_data": meta,
            "words": selected}


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--image", required=True, type=Path,
                        help="source word48-be6 image (read-only)")
    parser.add_argument("--kind", required=True,
                        choices=("drum", "disk", "tape"))
    parser.add_argument("--unit", type=int, default=None,
                        help="E70 unit (default 0 for drum, 24 for disk/tape)")
    parser.add_argument("--out", type=Path,
                        default=ROOT / "sv" / "tb" / "fixtures" / "media")
    parser.add_argument("--name", default=None)
    parser.add_argument("--zones", type=int, default=None,
                        help="export only the first N dense 1024-word zones")
    parser.add_argument("--words", type=int, default=None,
                        help="export only the first N words")
    parser.add_argument("--force", action="store_true",
                        help="replace an existing hex/meta pair")
    parser.add_argument("--note", default=None,
                        help="provenance note recorded in the meta JSON")
    args = parser.parse_args()

    unit = args.unit
    if unit is None:
        unit = 0 if args.kind == "drum" else DISK_BASE
    result = export_image(image=args.image, kind=args.kind, unit=unit,
                          out_dir=args.out, name=args.name, zones=args.zones,
                          words_limit=args.words, force=args.force,
                          note=args.note)
    summary = {
        "hex": str(result["hex"]),
        "meta": str(result["meta"]),
        "words": len(result["words"]),
        "source_sha256": result["meta_data"]["source"]["sha256"],
        "hex_sha256": result["meta_data"]["export"]["hex_sha256"],
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
