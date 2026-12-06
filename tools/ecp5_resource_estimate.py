#!/usr/bin/env python3
"""Static ECP5 resource arithmetic for the BESM-6 memory arrays.

This script is deliberately *not* a synthesis or fit tool.  It answers one
question: how many ECP5 DP16KD EBR blocks do the RTL memory shapes need, and
how does that compare with the LFE5U-85F / LFE5U-45F budgets?

ECP5 DP16KD is an 18,432-bit block with the useful shapes
2048x9, 1024x18 and 512x36.  The estimator tries all three shapes and picks
the minimum block count for each array.  It also reports the absolute capacity
floor (total bits / 18,432), which is the best any packer could do.

Inputs are the shapes in the current RTL:
  * main memory:  besm6_mem_bsram (32K/64K/128K x 48)
  * video:        besm6_video_text / besm6_tang_video_ui
  * SD staging:   besm6_media_sd_store / sector buffers / FAT stream

Run:
    python tools/ecp5_resource_estimate.py
    python tools/ecp5_resource_estimate.py --markdown
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from typing import Iterable

EBR_BITS = 2048 * 9  # 18,432 bits; also 1024*18 and 512*36
EBR_MODES = ((2048, 9), (1024, 18), (512, 36))


@dataclass(frozen=True)
class Array:
    name: str
    words: int
    width: int

    @property
    def bits(self) -> int:
        return self.words * self.width


@dataclass(frozen=True)
class Device:
    name: str
    lut4: int
    ebr: int
    dsp: int
    board: str

    @property
    def ebr_bits(self) -> int:
        return self.ebr * EBR_BITS


def ebr_pack(words: int, width: int) -> tuple[int, int, int]:
    """Return (blocks, depth_mode, width_mode) for the cheapest DP16KD shape."""
    best: tuple[int, int, int] | None = None
    for depth, wmode in EBR_MODES:
        blocks = math.ceil(words / depth) * math.ceil(width / wmode)
        if best is None or blocks < best[0]:
            best = (blocks, depth, wmode)
    assert best is not None
    return best


def capacity_floor(words: int, width: int) -> int:
    """Absolute lower bound: no packer can use fewer than ceil(bits/18,432)."""
    return math.ceil(words * width / EBR_BITS)


# ---------------------------------------------------------------------------
# Memory shapes.  Names match the RTL arrays where practical.
# ---------------------------------------------------------------------------

MAIN = {
    "32K main": Array("main 32K", 32768, 48),
    "64K main": Array("main 64K", 65536, 48),
    "128K main": Array("main 128K", 131072, 48),
}

# 128x48 full, VIDEO_WIDE128=1 / VIDEO_COMPACT=0, ACPU_HIST_PAGES=2.
# page0 is 92 rows x 128 columns = 2 x 5,888; page1 is 46 x 128 = 5,888.
# fb/status/page_ram keep the FB_COLS x FB_ROWS geometry in both compact and
# full modes; COMPACT_PAGES only changes the page ring storage.
VIDEO_WIDE_FULL = [
    Array("fb 6144x12", 6144, 12),
    Array("page0 (2x5888)x18", 11776, 18),
    Array("page1 5888x18", 5888, 18),
    Array("status 256x16", 256, 16),
    Array("DEBUG/MENU page 6144x16", 6144, 16),
    Array("dump/MEMORY 240x48", 240, 48),
]

# 128x48 compact: one shared CPAGE ring (128 x 24), fb/status/page_ram stay
# 128x48.  This is the WIDE128=1, COMPACT_PAGES=1 alternative.
VIDEO_WIDE_COMPACT = [
    Array("fb 6144x12", 6144, 12),
    Array("CPAGE 3072x16", 3072, 16),
    Array("status 256x16", 256, 16),
    Array("DEBUG/MENU page 6144x16", 6144, 16),
    Array("dump/MEMORY 240x48", 240, 48),
]

# 80x30 full: FB_ROWS=30, PAGE_ROWS=28, ACPU_HIST_PAGES=2.
# page0 = 56 x 80 = 4,480; page1 = 28 x 80 = 2,240.
VIDEO_NARROW_FULL = [
    Array("fb 2400x12", 2400, 12),
    Array("page0 (2x2240)x18", 4480, 18),
    Array("page1 2240x18", 2240, 18),
    Array("status 160x16", 160, 16),
    Array("DEBUG/MENU page 2400x16", 2400, 16),
    Array("dump/MEMORY 96x48", 96, 48),
]

# 80x30 compact: one CPAGE ring (80 x 24) plus 80x30 fb/status/page_ram.
VIDEO_NARROW_COMPACT = [
    Array("fb 2400x12", 2400, 12),
    Array("CPAGE 1920x16", 1920, 16),
    Array("status 160x16", 160, 16),
    Array("DEBUG/MENU page 2400x16", 2400, 16),
    Array("dump/MEMORY 96x48", 96, 48),
]

# SD/FAT staging in the current RTL.  The Gowin mapping measured 10 BSRAM for
# the same subsystem (8 SPX9 + 2 SDPX9B); ECP5 capacity arithmetic gives 6.
# Use 6 as the RTL-shape lower estimate and 10 as the Gowin-parity upper bound.
MEDIA = [
    Array("SD page_buf 1024x48", 1024, 48),
    Array("sector staging 512x8", 512, 8),
    Array("sector staging 512x8", 512, 8),
    Array("FAT stream 512x8", 512, 8),
]

DEVICES = [
    Device("LFE5U-85F", 83640, 208, 156, "ULX3S 85F (32 MB SDRAM, GPDI)"),
    Device("LFE5U-45F", 43800, 108, 72, "Colorlight i9 (8 MB SDRAM, no video)"),
    Device("LFE5U-25F", 24000, 56, 28, "Colorlight i5 / 5A-75B (8 MB SDRAM)"),
]

FULL_LUT4 = 71899  # measured packed LUT4, 138K full-machine build
FULL_DFF = 17751
FULL_ALU = 12140


def sum_blocks(arrays: Iterable[Array]) -> int:
    return sum(ebr_pack(a.words, a.width)[0] for a in arrays)


def sum_bits(arrays: Iterable[Array]) -> int:
    return sum(a.bits for a in arrays)


def fmt_int(n: int) -> str:
    return f"{n:,}"


def print_array_table(title: str, arrays: list[Array], show_total: bool = True) -> None:
    print(f"\n{title}")
    print(f"{'array':28s} {'shape':>16s} {'bits':>10s} {'mode':>9s} {'EBR':>5s} {'floor':>6s}")
    for a in arrays:
        blocks, depth, width = ebr_pack(a.words, a.width)
        print(
            f"{a.name:28s} {a.words:7,d}x{a.width:<2d} {a.bits:10,d} "
            f"{depth:4d}x{width:<3d} {blocks:5d} {capacity_floor(a.words, a.width):6d}"
        )
    if show_total:
        print(
            f"{'TOTAL':28s} {'':>16s} {sum_bits(arrays):10,d} {'':>9s} "
            f"{sum_blocks(arrays):5d} {math.ceil(sum_bits(arrays)/EBR_BITS):6d}"
        )


def print_config(name: str, main: Array, video: list[Array], media: list[Array]) -> None:
    main_ebr = ebr_pack(main.words, main.width)[0]
    video_ebr = sum_blocks(video)
    media_ebr = sum_blocks(media)
    total = main_ebr + video_ebr + media_ebr
    floor = main_ebr + math.ceil((sum_bits(video) + sum_bits(media)) / EBR_BITS)
    print(
        f"{name:40s} {main_ebr:4d} {video_ebr:5d} {media_ebr:5d} "
        f"{total:5d} {floor:5d}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markdown", action="store_true", help="emit Markdown tables")
    args = parser.parse_args()

    print("ECP5 DP16KD: 18,432 bits/block; modes 2048x9, 1024x18, 512x36")
    print("All counts are static arithmetic, not a synthesis or fit result.")

    print("\nDevices")
    print(f"{'device':12s} {'LUT4':>7s} {'EBR':>5s} {'EBR bits':>12s} {'DSP':>5s}  board")
    for d in DEVICES:
        print(
            f"{d.name:12s} {d.lut4:7,d} {d.ebr:5d} {d.ebr_bits:12,d} {d.dsp:5d}  {d.board}"
        )

    print_array_table("Main memory (profiles are alternatives, no total)", list(MAIN.values()), show_total=False)
    print_array_table("Video: 128x48 full (current 138K profile)", VIDEO_WIDE_FULL)
    print_array_table("Video: 128x48 compact", VIDEO_WIDE_COMPACT)
    print_array_table("Video: 80x30 full", VIDEO_NARROW_FULL)
    print_array_table("Video: 80x30 compact", VIDEO_NARROW_COMPACT)
    print_array_table("SD/FAT staging", MEDIA)

    print("\nConfiguration arithmetic (EBR / 208 on LFE5U-85F)")
    print(f"{'configuration':40s} {'main':>4s} {'video':>5s} {'media':>5s} {'total':>5s} {'floor':>5s}")
    print_config("64K + 128x48 full + media", MAIN["64K main"], VIDEO_WIDE_FULL, MEDIA)
    print_config("32K + 128x48 full + media", MAIN["32K main"], VIDEO_WIDE_FULL, MEDIA)
    print_config("64K + 128x48 compact + media", MAIN["64K main"], VIDEO_WIDE_COMPACT, MEDIA)
    print_config("64K + 80x30 compact + media", MAIN["64K main"], VIDEO_NARROW_COMPACT, MEDIA)
    print_config("64K + no video + media", MAIN["64K main"], [], MEDIA)
    print_config("32K + 80x30 compact + media", MAIN["32K main"], VIDEO_NARROW_COMPACT, MEDIA)
    print_config("external main + 128x48 full + media", Array("external main", 0, 48), VIDEO_WIDE_FULL, MEDIA)

    print("\nLUT4 / DFF / ALU reference (measured Gowin 138K full-machine build)")
    print(f"LUT4 {FULL_LUT4:,} / 83,640 = {FULL_LUT4/83640*100:.1f} % on 85F")
    print(f"LUT4 {FULL_LUT4:,} / 43,800 = {FULL_LUT4/43800*100:.1f} % on 45F")
    print(f"DFF  {FULL_DFF:,}; ALU {FULL_ALU:,} (ECP5 has no ALU bucket)")
    print("Full video capacity floor: "
          f"{math.ceil(sum_bits(VIDEO_WIDE_FULL)/EBR_BITS)} EBR; "
          f"per-array: {sum_blocks(VIDEO_WIDE_FULL)} EBR")
    print("Full video + media capacity floor: "
          f"{math.ceil((sum_bits(VIDEO_WIDE_FULL)+sum_bits(MEDIA))/EBR_BITS)} EBR; "
          f"per-array: {sum_blocks(VIDEO_WIDE_FULL)+sum_blocks(MEDIA)} EBR")

    if args.markdown:
        print("\nMarkdown: 128x48 full video")
        print("| Array | Shape | Bits | ECP5 mode | EBR | Capacity floor |")
        print("|---|---:|---:|---:|---:|---:|")
        for a in VIDEO_WIDE_FULL:
            blocks, depth, width = ebr_pack(a.words, a.width)
            print(
                f"| `{a.name}` | {a.words:,}x{a.width} | {a.bits:,} | "
                f"{depth}x{width} | {blocks} | {capacity_floor(a.words, a.width)} |"
            )
        print(
            f"| **Total** | | **{sum_bits(VIDEO_WIDE_FULL):,}** | | "
            f"**{sum_blocks(VIDEO_WIDE_FULL)}** | "
            f"**{math.ceil(sum_bits(VIDEO_WIDE_FULL)/EBR_BITS)}** |"
        )


if __name__ == "__main__":
    main()
