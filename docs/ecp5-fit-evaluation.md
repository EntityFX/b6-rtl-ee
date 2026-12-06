# ECP5 fit evaluation for the full BESM-6 machine

Status: 2026-12-06, branch `eval/ecp5-fit` (base `33629b9`). This is a static,
evidence-based **evaluation**, not a port, synthesis, fit or timing run.

> **Hard constraint respected.** The integrated Tang P&R owns the heavy lock.
> No ECP5 synthesis, place-and-route, packing or bitstream was run for this
> document. The only commands executed were tool version checks. Therefore
> this document makes **no ECP5 fit, bitstream or fmax claim**. Everything
> below is arithmetic from the measured 138K netlist and the current RTL
> memory shapes, clearly labelled.

## 0. Verdict

**The full machine does not fit LFE5U-85F.** The blocker is block RAM, not
just LUT4:

- Main memory alone is **192 EBR** (65,536 x 48) out of **208** on the 85F.
- The full 128x48 video memory is **33 EBR** by RTL shape, **28 EBR** even at
  the absolute bit-capacity floor (505,600 bits / 18,432).
- SD/FAT staging is **6 EBR** by RTL shape (10 BSRAM in the measured Gowin
  mapping).
- Total: **231 EBR** by RTL shape, **223 EBR** at the absolute floor, versus
  **208**. Even if the video used zero SD blocks, video alone forces
  **192 + 28 = 220 > 208**.
- LUT4 is also tight: the measured full build is **71,899 / 83,640 = 86.0 %**
  on the 85F, leaving only **11,741 LUT4**. The measured build is math-off and
  Gowin-specific; the 12,140 Gowin ALU cells have no ECP5 ALU equivalent.

The only realistic all-on-chip ECP5 configurations are:

1. **32K main + full 128x48 video + SD media**: 96 + 33 + 6 = **135 EBR**
   (64.9 %), LUT4 still ~86 %. This is the recommended 85F all-on-chip target
   if 32K words is acceptable (it is the historical BESM-6 size and the repo
   default).
2. **64K main + no video + SD media**: 192 + 6 = **198 EBR** (95.2 %), LUT4
   about 79.6 % by estimate. A console/compute profile with serial terminal.
3. **64K main + full video + external main memory**: 0 + 33 + 6 = **39 EBR**,
   LUT4 ~87-90 % with an SDRAM controller. This is the only way to keep both
   64K and full video on an 85F, and it needs a new external-memory controller.

`LFE5U-45F` is not a full-machine target: 44K LUT4 and 108 EBR cannot hold the
71.9K-LUT logic, and 64K main alone needs 192 EBR. Colorlight i9 (45F) and i5
(25F) are compute/network boards, not full-video BESM-6 boards.

## 1. Measured 138K baseline

From `docs/performance.md` §2.12, routed measurement top
`besm6_tang138k_full_meas_8m33_top`, `GW5AST-LV138PG484AC1/I0`, beta 0.5,
seed 1:

| Metric | Measured 138K | If the same packed count were on 85F |
|---|---:|---:|
| LUT4 | 71,899 / 138,240 (52.0 %) | 71,899 / 83,640 (**86.0 %**) |
| DFF | 17,751 | 17,751 / 83,640 (21.2 %) |
| ALU | 12,140 | **no ECP5 ALU bucket** |
| BSRAM | 222 / 340 (65.3 %) | 222 / 208 (**106.7 %**) |
| DSP | 0 | 156 available (not a limiter) |
| BUFG | 1 / 1 | global clock resource; not a limiter |
| SoC clock | 8.603 MHz | target 8.33 MHz profile |
| Pixel clock | 19.206 MHz | target 25 MHz; **fails** on Tang |

The routed `.fs` is 41,746,156 B, SHA-256 `F37118BF...67FC88`; both timing
runs produced the same `.fs`. The critical caveats are part of the baseline:

- The build is **math-off**: `BESM6_NO_HOSTED_MATH=1`; real `besm6_print` and
  real `besm6_media` are present, but hosted math is tied off. Real math is a
  separate, still-unmeasured cost (`besm6_math` OOMs in Gowin techmap).
- It is the **measurement top**, with trimmed board I/O and placeholder VGA
  pins, not a board build.
- The 222 BSRAM baseline does **not** include the later DEBUG/MEMORY page,
  status pre-render and scrollback additions. `docs/performance.md` and
  `docs/pixel-25mhz-plan.md` give the current full-feature Gowin budget as
  **235 / 340** (222 + 1 status + 6 scrollback + 6 page RAM). The ECP5
  arithmetic below uses the current RTL arrays, so 33 video EBR is the right
  comparison, not the older 18-ring-only count.
- Pixel is logic-bound: Tang does not close 25 MHz (19.206 MHz, slack
  -12.06 ns). ECP5 inherits the same RTL; no ECP5 full-machine pixel result
  exists.

Note the asymmetry in the numbers below: the EBR arithmetic uses the current
full-feature RTL memory arrays (including the later DEBUG/MEMORY page, status
and scrollback additions), while **71,899 LUT4** is the measured 222-block
build without those pages. The EBR requirement is therefore the current
full-feature requirement; the LUT4 number is a **lower bound** for that same
feature set.

The ECP5 core-only measurements in `synth/ecp5/README.md` are a separate,
block-level result: the pipelined core mapped to about 13.6-14.2K LUT4 and
reached 18.37-22.77 MHz at a 33 MHz target with legacy ABC. They are not a
full-machine fit or a board fmax.

## 2. ECP5 block RAM arithmetic

### 2.1 DP16KD rules

ECP5 `DP16KD` is an 18,432-bit true-dual-port block. Useful shapes:

| Shape | Bits | Notes |
|---|---:|---|
| 2,048 x 9 | 18,432 | narrowest, deepest |
| 1,024 x 18 | 18,432 | natural for 18-bit words |
| 512 x 36 | 18,432 | widest, shallowest |

For an array of `W` words by `B` bits, the minimum block count is

```
min over (depth, width) in {(2048,9), (1024,18), (512,36)}
    ceil(W / depth) * ceil(B / width)
```

The **absolute capacity floor** is `ceil(W*B / 18,432)`. No packer can beat
that, but the per-array count can be higher because width and depth
fragmentation are real. Both numbers are reported below.

Gowin GW5AST BSRAM is also an 18,432-bit block: 340 blocks x 18,432 =
6.27 Mbit (marketed 6.12 Mb). The measured 222-block split is 192 `SP` +
8 `SPX9` + 20 `DPX9B` + 2 `SDPX9B`, i.e. the normalized **SP 200 / DP 20 /
SDP 2** in the task statement (192 + 8 SP, 20 DP, 2 SDP). `SP`/`SPX9`/
`DPX9B`/`SDPX9B` are port and subtype variants, not different capacities. ECP5 `DP16KD` has the same
18,432-bit granularity, so the 48-bit main array maps 1:1 at 192 blocks. The
ECP5 family also has `PDPW16KD` (pseudo-dual-port, 16 Kbit), but this
evaluation uses `DP16KD` throughout. Small arrays can share ports/subtypes in
a real mapping, which is why the absolute floor is reported separately.

### 2.2 Main memory: 65,536 x 48

```
65,536 words / 2,048 = 32 banks
48 bits / 9 bits per block = 5.33 -> 6 blocks per bank
32 * 6 = 192 EBR
```

- Packed width per bank: `6 * 9 = 54` bits; waste `6 / 54 = 11.1 %`.
- Capacity used: `192 * 18,432 = 3,538,944` bits.
- Payload: `65,536 * 48 = 3,145,728` bits.
- Utilisation: `3,145,728 / 3,538,944 = 88.9 %`.
- Absolute floor: `ceil(3,145,728 / 18,432) = 171`; the 192 count is the
  realisable number because 48 bits does not divide by 9 and the depth is
  not a power-of-two multiple of the block depth.

| Main profile | Shape | Bits | ECP5 mode | EBR | Capacity floor |
|---|---:|---:|---:|---:|---:|
| 32K | 32,768 x 48 | 1,572,864 | 2048x9, 16 banks x 6 | **96** | 86 |
| 64K | 65,536 x 48 | 3,145,728 | 2048x9, 32 banks x 6 | **192** | 171 |
| 128K | 131,072 x 48 | 6,291,456 | 2048x9, 64 banks x 6 | **384** | 342 |

The Gowin mappings use exactly 192 `SP` blocks for 64K and 96 for 32K.
The ECP5 arithmetic is therefore identical at the block-count level: both
families have 18-Kbit blocks and the same 48-bit width fragmentation.

### 2.3 Video memory: 128x48 full

Current full profile: `VIDEO_WIDE128=1`, `VIDEO_COMPACT=0`,
`ACPU_HIST_PAGES=2`. In `besm6_video_text.sv`:

- `fb[0:6143]` is 12 bits (`FB_STORE_W=12`).
- `page0_mem` is `ACPU_CELLS = PAGE_ROWS * ACPU_PAGES * PAGE_COLS`
  = `46 * 2 * 128 = 11,776` words x 18 bits.
- `page1_mem` is `PAGE_CELLS = 46 * 128 = 5,888` words x 18 bits.
- `status_ram` is `2 * 128 = 256` words x 16 bits.
- `page_ram` is `FB_COLS * FB_ROWS = 6,144` words x 16 bits.
- `dump_ram` is `2 * DUMP_WORDS = 2 * (5 * 24) = 240` words x 48 bits.

| Array | Shape | Bits | ECP5 mode | EBR | Capacity floor |
|---|---:|---:|---:|---:|---:|
| Framebuffer | 6,144 x 12 | 73,728 | 2048x9, 3 banks x 2 | **6** | 4 |
| ACPU page0 (2 rings) | 11,776 x 18 | 211,968 | 2048x9, 6 banks x 2 | **12** | 12 |
| TERM page1 (1 ring) | 5,888 x 18 | 105,984 | 2048x9, 3 banks x 2 | **6** | 6 |
| Status bar | 256 x 16 | 4,096 | 1024x18, 1 | **1** | 1 |
| DEBUG/MENU page | 6,144 x 16 | 98,304 | 2048x9, 3 banks x 2 | **6** | 6 |
| dump/MEMORY | 240 x 48 | 11,520 | 512x36, 1 bank x 2 | **2** | 1 |
| **Total** | | **505,600** | | **33** | **28** |

Arithmetic notes:

- `6,144 / 1,024 = 6` blocks for the framebuffer; 12 bits fits one 18-bit
  block, so the six blocks are depth banks, not width duplication.
- Each 5,888 x 18 ring is `ceil(5,888/1,024) = 6` blocks; 18 bits exactly
  fills the 18-bit mode (95.8 % depth utilisation).
- `page0` is two such rings: `2 * 6 = 12`; `page1` is one ring: 6. The
  **actual full build has three 5,888-word rings** (two ACPU history pages
  plus one TERM page), not two. The brief's "two page rings" corresponds to
  the two ring arrays; the brief's own two-ring count would be 27 EBR
  (6 fb + 12 rings + 1 status + 6 page + 2 dump), not the full three-ring 33.
- `dump_ram` is 240 x 48. The 512x36 mode needs one depth bank and
  `ceil(48/36)=2` width blocks, so 2 EBR. The 1024x18 mode would need 3.
- Total payload 505,600 bits; `ceil(505,600/18,432)=28` EBR absolute floor;
  the per-array count is 33 (83.1 % packing efficiency).

This 33-block count is consistent with the measured Gowin split, not a new
estimate: the 128x48 core measured **24 BSRAM** (18 ring blocks + 6
framebuffer), and the current additions are **+9** (1 status + 6 DEBUG/MENU
page + 2 dump) = **33**. The same check works for the other geometries:

| Video profile | Gowin core (rings + fb) | Additions | ECP5 per-array |
|---|---:|---:|---:|
| 128x48 full | 24 | +9 | **33** |
| 128x48 compact | 9 | +9 | **18** |
| 80x30 full | 11 | +6 | **17** |
| 80x30 compact | 5 | +6 | **11** |

The compact 128x48 case keeps the 6,144-cell framebuffer/status/page RAM
(`COMPACT_PAGES` only changes the page ring), which is why the total is
18 EBR, not the 9-block core count. The 80x30 compact case is the small
60K-style geometry: 11 EBR by these arrays (the CPAGE ring is 1,920 x 16,
so 2 blocks).

### 2.4 SD/FAT staging

Current RTL staging arrays:

| Array | Shape | Bits | EBR |
|---|---:|---:|---:|
| SD page buffer | 1,024 x 48 | 49,152 | 3 |
| Sector staging (two) | 512 x 8 each | 8,192 | 2 |
| FAT stream | 512 x 8 | 4,096 | 1 |
| **Total** | | **61,440** | **6** |

The measured Gowin full build uses **10 BSRAM** for the same subsystem
(8 `SPX9` + 2 `SDPX9B`). ECP5 capacity arithmetic gives 6; 10 is the
Gowin-parity upper bound. Use **6-10 EBR** for ECP5 estimates.

### 2.5 Full-machine EBR total

| Component | Per-array EBR | Capacity floor |
|---|---:|---:|
| Main 64K | 192 | 192 (realisable block count) |
| Full 128x48 video | 33 | 28 |
| SD/FAT staging | 6 | 4 |
| **Total** | **231** | **223** |
| 85F available | 208 | 208 |
| **Deficit** | **+23** | **+15** |

If the Gowin SD count (10) is used instead of 6, the per-array total becomes
**235**, the same figure as the repo's stated Gowin full-feature budget
(222 + 1 status + 6 scrollback + 6 page RAM, `docs/performance.md` and
`docs/pixel-25mhz-plan.md`). The ECP5 count also includes the 2-block
dump/MEMORY array; if that array is additional to the repo's 235, the Gowin
comparison is 237. Either way the 85F is over capacity. The strongest
statement is the capacity floor: **223 > 208**, so no amount of inference or
block sharing can make the current full feature set fit.

## 3. Device and board comparison

| Device | LUT4 (nextpnr) | EBR | EBR bits | DSP | Board class | Main memory on-chip | Full machine |
|---|---:|---:|---:|---:|---|---|
| **LFE5U-85F** | 83,640 (84K nominal) | **208** | 3,833,856 (3.7 Mbit marketed) | 156 | ULX3S 85F, 32 MB SDRAM, GPDI | 64K = 192, leaves 16 | **No** with full video; 32K yes |
| LFE5U-45F | ~43,800 (44K nominal) | 108 | 1,990,656 (1.9 Mbit) | 72 | Colorlight i9, 8 MB SDRAM, no video | 64K = 192 > 108; 32K = 96, leaves 12 | **No** (LUT and EBR) |
| LFE5U-25F | 24,000 (24K nominal) | 56 | 1,032,192 (1.0 Mbit) | 28 | Colorlight i5 / 5A-75B, 8 MB SDRAM | 32K = 96 > 56 | **No** |

- **85F:** 64K main uses 92.3 % of EBR and leaves 16 blocks. Full video needs
  28 minimum, so 64K + full video is impossible. 32K main leaves 112 blocks
  and fits full video comfortably (135 total, 64.9 %). LUT4 is the remaining
  concern at 86.0 %.
- **45F:** 64K main alone is 192 > 108, so 64K on-chip is impossible before
  any video or media. 32K main leaves 12 EBR, less than the 28-block video
  floor. LUT4 is 71,899 / ~43,800 = ~164 %. 45F is only a CPU-subset or
  external-memory part.
- **25F:** 32K main (96) already exceeds 56 EBR. Not a target.

Board notes (external board facts, not measured in this repo):

- **ULX3S 85F**: LFE5U-85F-6BG381C, 84K LUT, 32 MB 16-bit SDRAM at 166 MHz,
  4-16 MB QSPI flash, microSD, 56 GPIO, GPDI digital video. Open toolchain.
  This is the only ECP5 board in this comparison with enough LUT4, EBR and
  external RAM for a serious BESM-6 evaluation.
- **Colorlight i5**: LFE5U-25F-6BG381C, 8 MB SDRAM, 2 MB flash, two GbE PHYs.
  **Colorlight i9**: LFE5U-45F-6BG381C, 8 MB SDRAM (32-bit), 8 MB flash, two
  GbE PHYs. Both have no video output; they are network/compute boards. 45F
  LUT4 and EBR are below the full machine.
- The 85F's 32 MB SDRAM is ample for 64K x 48 (0.375 MB) or even 128K x 48
  (0.75 MB). The issue is not capacity but adding a controller and accepting
  external-memory latency/arbitration. The repo currently has only a generic
  async external-SRAM adapter (`besm6_mem_extsram.sv`) and a non-functional
  Gowin DDR3 seam (`besm6_mem_ddr3.sv`); there is no SDRAM controller.
- These ECP5 boards have **SDRAM, not DDR3**: ULX3S 32 MB 16-bit, Colorlight
  i5/i9 8 MB. A DDR3 option would require a different board and a different
  controller; the Gowin DDR3 seam does not transfer to ECP5.

## 4. Fit verdict and quantified cuts

### 4.1 Full machine verdict

**No fit on LFE5U-85F.** The EBR deficit is decisive:

- Even the measured 222-block netlist, before the later status/page/scrollback
  additions, is **222 > 208** (106.7 %).
- Full 64K + 128x48 full video + SD: **223 (floor) to 231 (per-array)**, or
  **235** with Gowin-parity SD. 85F has **208**.
- Video alone: **28 floor / 33 per-array**; with 192 main, the floor is
  **220 > 208**.
- LUT4 at **86.0 %** leaves 11,741 sites, and the measured number is
  math-off and uses Gowin ALU cells that ECP5 does not have. An ECP5
  full-machine synth could be higher, not lower.
- Tang's own pixel path already fails 25 MHz (19.206 MHz); ECP5 has no
  full-machine timing result. A fit would not imply timing closure.

### 4.2 Cut table

Savings are EBR and LUT4. LUT4 savings marked "estimate" are not incremental
fit deltas; the measured module counts are upper bounds.

| Cut | EBR saved | LUT4 saved | Resulting 64K config | Verdict |
|---|---:|---:|---|---|
| 64K -> 32K main | **-96** | ~0 | 96 + 33 + 6 = **135 EBR**; 71,899 LUT4 (86.0 %) | **EBR fits**; LUT tight; recommended all-on-chip |
| Full 128x48 -> 80x30 compact | **-22** (33 -> 11) | ~1,220 (measured compact/full integration delta) | 192 + 11 + 6 = **209 EBR**; 70,679 LUT4 (84.5 %) | **Over by 1**; drop dump (-2) or share -> 207; marginal |
| Full 128x48 -> 128x48 compact | **-15** (33 -> 18) | ~1,220 | 192 + 18 + 6 = **216 EBR**; 84.5 % | Still over by 8; not enough |
| Drop one ACPU history ring (2 -> 1) | **-6** | small | 64K full: 192 + 27 + 6 = **225 EBR** | Still over by 17; not enough alone |
| Drop DEBUG/MENU dump | **-2** | small | 64K + 80x30 compact: **207 EBR** | May fit; loses DEBUG/MEMORY page |
| Video off | **-33** | ~5,312 (video core LUT1-4; estimate) | 192 + 0 + 6 = **198 EBR**; ~66.6K LUT4 (79.6 %) | Fits; console/serial-terminal profile |
| Media off (SD store removed) | **-6** (Gowin -10) | 10,907 LUT4 (measured SD-store module) | 32K full: 96 + 33 = **129 EBR**; 60,992 LUT4 (72.9 %) | Fits; loses SD/media/FAT |
| External main (64K/128K) | **-192** | +1-3K controller (estimate) | 0 + 33 + 6 = **39 EBR**; 73-75K LUT4 (87-90 %) | EBR fits; LUT tight; new SDRAM controller + latency |
| 32K + 80x30 compact + media off | -96 -22 -6 | ~13K total | 96 + 11 = **107 EBR**; ~59.8K LUT4 (71.5 %) | Comfortable, but loses 64K, full video and media |

### 4.3 Configuration table

| Configuration | Main | Video | Media | Total / 208 | LUT4 / 83,640 | On-paper verdict |
|---|---:|---:|---:|---:|---:|---|
| 64K + 128x48 full + media (current full) | 192 | 33 | 6 | **231** | 71,899 (86.0 %) | **No** (floor 223) |
| 32K + 128x48 full + media | 96 | 33 | 6 | **135** | 71,899 (86.0 %) | **EBR yes; LUT tight** |
| 64K + 128x48 compact + media | 192 | 18 | 6 | **216** | 70,679 (84.5 %) | **No** (over 8) |
| 64K + 80x30 compact + media | 192 | 11 | 6 | **209** | 70,679 (84.5 %) | **Edge**; drop dump -> 207 |
| 64K + no video + media | 192 | 0 | 6 | **198** | ~66.6K (79.6 %) | **Yes, estimate** |
| 32K + 80x30 compact + media | 96 | 11 | 6 | **113** | 70,679 (84.5 %) | **Yes, EBR** |
| 64K external main + 128x48 full + media | 0 | 33 | 6 | **39** | 73-75K (87-90 %) | **EBR yes; LUT tight** |
| 64K external main + 80x30 compact + media | 0 | 11 | 6 | **17** | 72-74K (86-88 %) | **EBR yes; LUT tight** |

Media is 6 EBR by RTL shape; the Gowin-parity upper bound is 10, so add 4 to
every media-inclusive row. The 209/207 edge cases only work at the 6-block end.

"On-paper yes" is not a fit. The 86 % LUT4 cases need an actual ECP5 synth and
fit; the EBR cases need the inference to land at or below the per-array count.

### 4.4 Device recommendation

**Only LFE5U-85F-6BG381C (ULX3S 85F) is a candidate.** 45F and 25F are out on
LUT4 and/or EBR. The recommended ECP5 configurations, in order:

1. **32K main + full 128x48 video + SD media** (135 EBR, 86 % LUT4). This is
   the only all-on-chip 85F configuration that keeps the full machine
   feature set. 32K words is the historical BESM-6 size and the repo default.
2. **64K main + no video + SD media** (198 EBR, ~79.6 % LUT4). A console /
   compute profile with UART/terminal, not the full video machine.
3. **64K main + full video + ULX3S 32 MB SDRAM** (39 EBR, ~87-90 % LUT4). The
   only way to keep 64K and full video, but it needs a new SDRAM controller and
   external-memory latency work.

Do **not** plan a 64K + full-video on-chip 85F build. Do **not** use 45F for
the full machine.

## 5. Toolchain check

Installed suite: `%TEMP%\opencode\oss-cad\oss-cad-suite`.

| Tool | Path | Version |
|---|---|---|
| `nextpnr-ecp5` | `...\oss-cad-suite\bin\nextpnr-ecp5.exe` | `nextpnr-0.11.1-134-ge8cf7979` |
| `ecppack` | `...\oss-cad-suite\bin\ecppack.exe` | `Project Trellis ecppack Version 1.4-88-g2d12005` |
| `yosys` | `...\oss-cad-suite\bin\yosys.exe` | `Yosys 0.71+140 (git sha1 0aea618d4)`; Slang plugin used |

Both required ECP5 tools are present and runnable. `nextpnr-ecp5` supports
`--85k --package CABGA381` (the ULX3S package) and `ecppack` can produce a
`.config`/`.bit`; the missing piece is a full-machine ECP5 flow and board
constraints, not the tools.

### 5.1 What the repo has for ECP5

`synth/ecp5/` exists, but it is **core-only OOC timing**, not a board flow:

- `synth/ecp5/README.md` - LFE5U-85F CABGA381 OOC results and commands.
- `synth/ecp5/besm6_core_pipe_ooc.sv` - auto-generated core harness.
- `synth/ecp5/gen_ooc_wrapper.ps1` - harness generator.

There is **no** `fpga/ecp5/`, no ECP5 board top, no `.lpf`, no full-machine
`.ys`, no `ecppack` invocation and no ECP5 bitstream in the repository. The
only nextpnr command in the tree is the OOC core:

```text
nextpnr-ecp5 --85k --package CABGA381 --json core_ooc_abc.json --freq 33 ...
```

### 5.2 What a port would need

1. **Board top** (`fpga/ecp5/besm6_ecp5_ulx3s_top.sv` or similar):
   clock/reset, UART, SD SPI, keys, LEDs, and a video path. The full Tang
   board top cannot be reused directly because the pin primitives, PLL and
   BSRAM inference differ.
2. **LPF constraints** (none exist):
   - `LOCATE COMP "clk" SITE "P3";` (ULX3S 25 MHz) and `IOBUF PORT "clk"`
     with the correct `IO_TYPE`.
   - `FREQUENCY PORT "clk" 25 MHz;` and generated-clock constraints for
     `clk_soc` (8.33/12.5/25 MHz) and `clk_pix` (25.175 MHz), e.g.
     `FREQUENCY NET "clk_soc" 8.33 MHz;`.
   - `LOCATE`/`IOBUF` for UART, SD, keys, LEDs and every video pin; `IO_TYPE`
     and drive/slew per bank.
   - CDC constraints/attributes for the existing CDC bundles. Tang uses SDC;
     ECP5 needs LPF equivalents.
3. **Clocking**: a 25 MHz input to ECP5 `EHXPLLL` (or a portable divider) for
   the pixel and SoC clocks. Tang's portable dividers exist because the
   installed Gowin chipdb has no placeable `CLKDIV2`; ECP5 has PLLs and global
   buffers, but the exact PLL/divider choice and BUFG assignment are new work.
4. **BSRAM inference**: `besm6_mem_bsram.sv` already uses
   `(* ram_style = "block" *)` and a registered read, so `synth_ecp5` should
   infer `DP16KD`. The 48-bit word should map to 3 x 18-bit (or 6 x 9-bit)
   blocks; the 12/16/18-bit video arrays should map as in §2. The 48-bit
   `dump_ram` should use 2 x 36-bit. This must be checked with Yosys `stat`
   and nextpnr utilization; inference may choose different modes or share
   ports. No ECP5 inference run exists yet.
5. **I/O and video**: ULX3S has GPDI (TMDS) but no VGA connector. ECP5 has no
   Gowin `OSER10`; a TMDS path needs ECP5 DDR/serialization and a 5x clock, or
   a PMOD RGB666 + resistor DAC / external RGB LCD. Colorlight has no video
   output at all. This is real board work, not a constraint-file edit.
6. **External memory (only if 64K + video)**: ULX3S's 32 MB 16-bit SDRAM needs
   a new controller. The repo has an async ext-SRAM adapter and a Gowin DDR3
   placeholder, not an ECP5 SDRAM controller. At 8.33 MHz the 48-bit word
   rate is about 50 MB/s, well inside 166 MHz x 16-bit SDRAM bandwidth, but
   latency, refresh and CPU arbitration are unproven.
7. **Full-machine synthesis/fit**: `read_slang` -> `synth_ecp5` (ABC9 or legacy
   `abc -lut 4`) -> `nextpnr-ecp5 --85k --package CABGA381` -> `ecppack`.
   This is the deferred heavy job. It must wait for the Tang P&R lock.

## 6. Risk and effort versus the Tang path

| Item | Tang 138K (current) | ECP5 85F (proposed) |
|---|---|---|
| LUT4 headroom | 66,341 free (48.0 %) | 11,741 free (14.0 %) |
| EBR | 340 total; 235 full-feature budget (69.1 %) | 208 total; 223-235 needed (107-113 %) |
| Routed artifact | `.fs` 41,746,156 B exists for the measurement top | none; no full-machine synth/fit |
| Board video | RGB666 wrapper + `tang138k_dock_rgb666_lcd.cst` proposal | new GPDI/TMDS or RGB666 path; no board wrapper |
| Clocking | portable dividers; 8.33 MHz SoC / 25 MHz pixel; pixel fails at 19.206 MHz | new PLL/LPF; no full-machine timing |
| Memory | 64K on-chip works; 235/340 BSRAM | 64K leaves 16 EBR; full video impossible |
| Toolchain | Gowin `nextpnr-himbaechel` + `gowin_pack` working | `nextpnr-ecp5` + `ecppack` installed, no flow |
| Main risk | pixel timing closure; board CST/proposal; real math OOM | EBR capacity + 86 % LUT4 + new board/flow/timing |
| Effort | timing/board bring-up on an existing routed build | new full port, board top, LPF, video, optional SDRAM, fit, timing |

**Go/no-go recommendation**

- **No-go** for the full machine (64K + 128x48 full video + SD media) on
  LFE5U-85F. The EBR floor alone is 223 > 208; the per-array count is 231;
  the current Gowin full-feature budget is 235. LUT4 is 86 % and the measured
  build is math-off. This is not a "tight fit"; it is over capacity.
- **Conditional go** for an ECP5 evaluation port on **ULX3S 85F** with one of:
  - 32K main + full 128x48 video + media (135 EBR, 86 % LUT4); or
  - 64K main + no video + media (198 EBR, ~79.6 % LUT4); or
  - 64K main + full video + external 32 MB SDRAM (39 EBR, ~87-90 % LUT4).
- **Gate before any board work**: when the Tang lock is free, run the full
  ECP5 synthesis and `nextpnr-ecp5 --85k` fit on the chosen configuration.
  Require packed LUT4 <= ~80K (leave margin), EBR <= ~200 (leave margin), and
  a routed result before any fmax/bitstream claim. If EBR > 208 or LUT4 >
  83,640, stop; do not "fix" it by dropping features silently.
- **Board choice**: ULX3S 85F only. Use Colorlight i9 (45F) only for a
  compute/network subset, not the full machine; i5 (25F) is out.

If the goal is a full 64K + full-video BESM-6 with an OSS-to-bitstream path,
the Tang 138K remains the realistic target. ECP5 85F is a reduced-machine
alternative (32K all-on-chip, or 64K without video, or 64K with external RAM),
not a like-for-like replacement.

## 7. Deferred until the Tang P&R lock is free

The following are deliberately **not** done and must not be inferred from this
document:

1. Full-machine ECP5 synthesis (`synth_ecp5`, Slang frontend, ABC9 or legacy
   ABC) and nextpnr-ecp5 place/route/fit on 85F.
2. Exact ECP5 EBR inference: whether 48-bit, 12-bit, 16-bit and 18-bit arrays
   map to the block counts in §2; whether `dump_ram` uses 2 x 36; whether any
   array is shared or mapped to LUTRAM.
3. LUT4 impact of removing the Gowin ALU bucket; the real-math build (the
   measured 71,899 is math-off); the DEBUG/MEMORY/status additions.
4. Whether 64K + 80x30 compact actually lands at 207-209 EBR in a real fit.
5. ECP5 SoC and pixel fmax; board-level timing; CDC constraints.
6. ECP5 board top, LPF, GPDI/TMDS or RGB666 path, external SDRAM controller,
   `ecppack` bitstream and board load.
7. Any comparison of ECP5 fmax to Tang 8.603/19.206 MHz. The ECP5 core-only
   OOC numbers (18.37-22.77 MHz at 33 MHz target) are not a full-machine result.

Only `nextpnr-ecp5 --version`, `ecppack --version` and `yosys -V` were run.
No heavy job was started while the Tang P&R lock is held.

## 8. Reproduction

```powershell
python tools/ecp5_resource_estimate.py
python tools/ecp5_resource_estimate.py --markdown
```

Primary sources:

- `docs/performance.md` §2.12 - measured 138K routed timing and utilization.
- `fpga/tang138k/besm6_tang138k_full_meas_top.sv` - exact 64K/full-video
  measurement configuration.
- `sv/rtl/soc/besm6_mem_bsram.sv` - 48-bit inferred main memory.
- `sv/rtl/video/besm6_video_text.sv` - fb/page/status/page_ram geometry.
- `sv/rtl/video/besm6_tang_video_ui.sv` - dump/MEMORY RAM and video integration.
- `docs/vga-board.md` §7 - measured Gowin module BSRAM counts and the
  128x48 full/compact splits.
- `docs/performance.md` §6.2 - ULX3S/ECP5 board comparison.
- `synth/ecp5/README.md` - installed ECP5 toolchain and core-only OOC results.
- `tools/ecp5_resource_estimate.py` - the arithmetic used in this document.
