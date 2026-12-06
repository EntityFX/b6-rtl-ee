# Performance: area, fmax, budgets and economics

This document collects the measured area/timing numbers, the 60K/138K budgets,
the optimization backlog and the chip-economics estimates. It is **not** a fit,
timing closure or silicon sign-off. Every number carries a class:
**measured**, **estimate**, **projection**, **upper bound** or **not claimed**.

> **Bottom line.** The only *measured* 60K deficit is on the earlier **unmapped**
> P&R: **62 727 LUT4 vs 59 904 available = +2 823 LUT4 (+4.71 %)**. The mapped
> 60K P&R has not been run. The 138C mapped no-service design packed to
> **51 038 LUT4** but was not routed. Nothing here is a full fit, bitstream,
> timing or board claim, except the measured 60B console fits in
> [`boards.md`](boards.md) §5.

## 1. Measured area and fmax

### 1.1. Generic / ECP5 / Sky130

| Metric | Value | Status |
|---|---:|---|
| CPU generic (`besm6_core`) | 180 831 cells / 1 238 FF | measured, generic |
| SoC generic | 218 153 cells / 5 640 FF | measured, generic |
| Pipeline + retimed FPU | 106 915 cells / 2 986 FF | measured, generic |
| CPU pre-ABC9 AIG | **308 176 AND gates** | measured before ABC9 |
| CPU LUT6 (estimate) | **~50–80K** | estimate from AIG packing |
| FPGA LUT on A7-Lite | 20 800 | datasheet |
| FPGA BRAM on A7-Lite | 1 800 Kb | datasheet |

ABC9 on CPU-only **did not finish in ~3 hours** and was stopped. There is no
exact mapped LUT/fmax; 308 176 AIG is an upper bound on complexity before LUT
packing, not final area.

**Measured ECP5-85F timing** (post-route `nextpnr-ecp5` for
`besm6_core_pipe`, block-level OOC harness, LFE5U-85F, CABGA381):

| Metric | Value |
|---|---:|
| LUT4 sites | 20 606 / 83 640 (24.6 %) |
| FF | 4 270 / 83 640 (5.1 %) |
| DSP | 14 / 156 (9.0 %) |
| BRAM | 0 |
| fmax post-route | **7.65 MHz** (seed 1), 7.60 MHz (seed 2) |
| WNS | **−100.3 ns** |
| Critical path | FPU: `ex_wb_opcode_q` → `u_fpu.result_q`, 194 elements, 31.1 ns logic + 99 ns routing |

Logic fits with margin (25 % LUT), but **33 MHz is not reached**: FPU logic
delay alone (31.1 ns) exceeds the 30.3 ns period. This is ECP5-85F, legacy ABC
without the ECP5 delay model, block-level; not Xilinx and not ASIC. Pipelining/
retiming the FPU is required for 33 MHz; 77 MHz is substantially further.

With the FPU work (`fpu-pipeline`, `fpu-div-pack`) the same harness measures:
baseline 7.65 MHz → 2-stage FPU **18.37 MHz** → index-order fetch FIFO
**21.65 MHz** → grouped slow FPU **22.77 MHz** (seed 1; seeds 1–3 20.71–22.77,
median 22.03). 25/33 MHz are still not reached; the critical path moved to the
EX hazard/flush/redirect cone. Details and per-seed WNS are in
[`microarchitecture.md`](microarchitecture.md) §13.5 and
[`verification.md`](verification.md).

**Measured Sky130 HD logic area** (Yosys + Liberty, no area recovery, no timing):
`besm6_core_pipe` — **88 609 mapped cells / 2 960 FF / 0.507 mm²**
(507 198 µm²; sequential 14.6 %). Logic only, no SRAM; conservative mapping, not
PPA/fmax. Details in `synth/sta/README.md`.

### 1.2. Gowin OOC

| Scope | LUT4 | FF | BSRAM | fmax | Class |
|---|---:|---:|---:|---:|---|
| `besm6_core_pipe_ooc`, GW5AT-60B | 24 967 | 4 484 | 0 | **21.37 MHz** | measured OOC P&R (beta=0.8, experimental CST, hold warnings) |
| `besm6_core_pipe_ooc`, GW5AST-138C | 24 967 | 4 484 | 0 | **20.31 MHz** | measured OOC P&R (experimental CST) |

These are core-only, not board tops. The 60B run needed
`--placer-heap-beta 0.8` (the default heap placer failed at 41.7 % LUT
occupancy) and had 175 hold/min violations. Full-SoC LUT/BSRAM/fmax is **not
measured**.

## 2. 60K / 138K budgets

### 2.1. Device budgets

| Device | LUT4 | ALU | DFF | BSRAM |
|---|---:|---:|---:|---:|
| GW5AT-60B | **59 904** | **44 928** | 59 904 | **118** |
| GW5AST-138C | **138 240** | **103 680** | 138 240 | **340** |

LUT4/ALU/BSRAM are the values named in the task and `verification.md`; DFF
capacity is the nextpnr availability printed by the same flow.

### 2.2. Full-design runs vs budget

| Run | LUT count | Unit | ALU | DFF | BSRAM | % 60K | % 138K | Class |
|---|---:|---|---:|---:|---:|---:|---:|---|
| Earlier **unmapped** 60K P&R | **62 727** | LUT4 tiles | 15 002 | 18 492 | 99 | **104.7 %** | 45.4 % | measured P&R (report not retained) |
| 138C **mapped** pack | **51 038** | LUT4 tiles | 4 948 | 18 458 | 99 | 85.2 % | 36.9 % | measured at pack; routing in progress |
| Mapped no-service synth | **46 090** | LUT1–4 cells | 4 690 | 18 458 | 99 | 76.9 % | 33.3 % | measured mapping |
| No-ALU upper bound | 214 542 | LUT4 cells, no ALU | 0 | 23 610 | 3 SPX9 | 358.1 % | 155.2 % | **upper bound, not a fit number** |

Notes:

- The 46 090 row is LUT1–4 cells (276 LUT1 + 5 674 LUT2 + 18 824 LUT3 + 21 316
  LUT4). Its ALU/DFF/BSRAM counts are from the same stat.
- The 51 038 row is LUT4 tiles after packing; `46 090 + 4 948 = 51 038` is a
  coincidence of this run, not a conversion rule.
- The 214 542 no-ALU row expands arithmetic into LUTs and uses **default
  services** (math/print/media), not the no-service feature set. It is only an
  upper bound on what a no-ALU flow could cost; not a fit and not a shippable
  configuration.

Feature sets are **not** the same — the main caveat:

| Run | Defines / parameters | Video | Math | Print/media | Services note |
|---|---|---:|---:|---:|---|
| `console_svc_mapped` (mapped) | `BESM6_EXTERNAL_SERVICES=1` | off | tied off | tied off | area/release datapath + SD store only |
| `console_alu_nosvc` (unmapped) | `BESM6_NO_HOSTED_MATH=1` | off | tied off | **present** | console with print/media |
| `console_nolu` (no-ALU) | no service define | off | present | present | default services; another feature set |
| `besm6_tang60k_console_top` | `PIPE_CORE=1`, `MEM_PROFILE=0`, `DRUM_ON_SD=1`, `SD_MENU=0` | off | — | — | bring-up top; video pins unconnected |

`62 727` and `51 038` are **not** a like-for-like pair: the mapped run removes
`besm6_print`/`besm6_media` by define, the unmapped run keeps them. The observed
1 635 LUT1–4 cell and 8 931 ALU-cell differences are therefore not a pure flow
saving. `BESM6_EXTERNAL_SERVICES` is a feature removal, not a free area trick:
it makes `*50..*56` and print/media calls trap.

### 2.3. Units

Two LUT counts must not be mixed:

- **LUT1–4 cells** — Yosys `stat` after `synth_gowin` mapping, before nextpnr
  packs small LUTs. The mapped no-service design is **46 090 LUT1–4 cells**.
- **LUT4 tiles** — nextpnr physical `LUT4` utilization after packing. The same
  design packed to **51 038 LUT4** on 138C. A LUT1/2/3 cell still occupies a LUT4
  tile; ALU cells are a separate bucket.

The 60K budget is in **LUT4 tiles**: 59 904. Block mapping tables are mostly in
LUT1–4 cells. Comparisons below state which unit is used.

### 2.4. Block inventory (not additive)

| Scope | LUT1–4 cells | LUT4 cells | ALU | DFF | BSRAM | % 60K by LUT1–4 | Class |
|---|---:|---:|---:|---:|---:|---:|---|
| `besm6_core_pipe_ooc` (core only) | 22 809 | 24 967 | 3 259 / 3 504 | 4 484 | 0 | 38.1 % | measured OOC P&R |
| `besm6_media_sd_store` (SD store + `besm6_sd_spi` + sector buffers) | 19 481 | 10 907 | 249 | 12 740 | 3 SPX9 | 32.5 % | measured mapping |
| `besm6_tang_video_ui`, compact | 4 774 | — | 1 326 | 2 705 | 5 DPX9B | 8.0 % | measured mapping |
| `besm6_video_text`, compact | 3 849 | — | — | 760 | 5 DPX9B | 6.4 % | measured mapping |
| `besm6_tang_video_ui`, full | 5 994 | — | 1 664 | 3 034 | 9 DPX9B | 10.0 % | measured mapping |
| `besm6_video_text`, full | 5 312 | — | — | 1 094 | 11 (3 DPX9B + 8 SDPX9B) | 8.9 % | measured mapping |

The `besm6_sd_spi` subset is **inside** the SD-store row: a separate module-level
mapping reports **9 551 LUTs / 8 393 FF / 0 BSRAM**, about half of the SD store's
LUT count and two thirds of its DFF. That 9 551 figure is not LUT4 and must not
be added to 19 481.

Scope rules:

1. **Core-only** is `besm6_core_pipe` in an OOC harness, excluding SoC, MMU,
   bus, boot, UART, media, video and SD store. Its DFF count includes **1 460
   harness registers** (1 396 output-capture bits + 64-bit LFSR), so the in-SoC
   core is about **3 024 DFF**, not 4 484.
2. **SD store** already contains `besm6_sd_spi`; do not add the 9 551-LUT row.
3. **Video/UI integration** already contains a video core; do not add
   `besm6_video_text` to `besm6_tang_video_ui`. Compact and full are
   alternatives, not components.
4. The mapped no-service run has no video and no math/print/media; adding video
   rows to it is arithmetic scenario only.

### 2.5. The 60K deficit

| Item | Value |
|---|---:|
| 60K LUT4 budget | 59 904 |
| Earlier unmapped 60K P&R LUT4 | 62 727 |
| **Deficit** | **2 823 LUT4** |
| **Deficit as % of budget** | **4.71 %** |

Other 60K buckets on that run: ALU 15 002 / 44 928 (33.4 %, headroom 29 926);
DFF 18 492 / 59 904 (30.9 %, headroom 41 412); BSRAM 99 / 118 (83.9 %, headroom
19). On 138K the same run is 62 727 / 138 240 = 45.4 % LUT4, 14.5 % ALU, 13.4 %
DFF, 29.1 % BSRAM; the 138K is not area-constrained for this build.

The mapped 138C pack (51 038 LUT4 = 85.2 % of 60K, 8 866 LUT4 arithmetic
headroom) is encouraging but **not** a 60K fit claim: it is a 138C pack, pack
only (no routed utilization/fmax), and a no-service feature set. The 11 689-LUT4
gap between 62 727 and 51 038 is not a measured flow win.

### 2.6. BSRAM

The mapped design uses 99 BSRAM: 96 SP for 32K main + 3 SPX9 for the SD page
cache. No video. Measured video arithmetic:

| Configuration | Main 32K | Video | SD page cache | Total / 118 | Free |
|---|---:|---:|---:|---:|---:|
| Compact video | 96 | 5 | 3 | **104** | 14 |
| Full video | 96 | 11 | 3 | **110** | 8 |

This is **estimate (budget arithmetic)**, not a fit; it does not model BSRAM
column placement, the rest of logic, I/O or timing. The 60K is already at 83.9 %
BSRAM without video.

### 2.7. SoC glue / unaccounted delta (estimate)

Uses the mapped no-service stat: 46 090 LUT1–4, 18 458 DFF (core + MMU/bus/
boot/UART/peripherals + SD store; no video/math/print/media).

| Component | LUT1–4 cells | Share of 46 090 |
|---|---:|---:|
| Core (`besm6_core_pipe` synth scope, includes OOC harness) | 22 809 | 49.5 % |
| SD store (incl. `besm6_sd_spi`) | 19 481 | 42.3 % |
| **SoC glue / unaccounted (residual)** | **3 800** | **8.2 %** |

`46 090 − 22 809 − 19 481 = 3 800`. This is an **estimate** because core and SD
come from separate synthesis scopes and cross-module optimisation can move
logic. It is still a useful bound: MMU/bus/boot/UART/clock/reset/top glue is
about **3.8k LUT1–4**, not the source of a 2.8k deficit by itself.

| Component | DFF | Share of 18 458 |
|---|---:|---:|
| SD store (measured) | 12 740 | 69.0 % |
| Core in SoC (4 484 OOC − 1 460 harness) | 3 024 | 16.4 % |
| **SoC glue (residual)** | **2 694** | **14.6 %** |

The 1 460 harness registers are 1 396 `cap_*` bits plus the 64-bit LFSR in
`synth/ecp5/besm6_core_pipe_ooc.sv`. The core/glue split is a **derived
estimate**; SD and total are measured. The important measured fact: **SD store
alone is 69 % of all DFF in the no-service SoC.**

If the mapped 60K build still exceeds 59 904, the likely causes are (a)
print/media added back and (b) SD sector buffers, not MMU/bus/boot.

### 2.8. Top consumers

| Consumer | LUT1–4 | Share LUT | DFF | Share DFF | Why large |
|---|---:|---:|---:|---:|---|
| SD store | 19 481 | 42.3 % | 12 740 | 69.0 % | three 4096-bit sector arrays + byte-lane muxing + page-cache pack/unpack |
| Core (CPU + FPU) | 22 809 | 49.5 % | 3 024 (derived) | 16.4 % | 48-bit datapath, FPU, fetch FIFO, hazard/forwarding; FPU largest sub-block |
| SoC glue (MMU/bus/boot/UART/periph) | 3 800 (estimate) | 8.2 % | 2 694 (estimate) | 14.6 % | two MMUs, bus muxing, boot ROM/copy, UART, timer, reset/clock |
| Print/media | not in this build | — | — | — | tied off by `BESM6_EXTERNAL_SERVICES` |
| Video | not in this build | — | — | — | `VIDEO_ENABLE=0` |

SD sector buffers:

- `besm6_sd_spi` has `rd_buf[4095:0]` and `wr_buf[4095:0]` — **8 192 FF** — and
  maps to **9 551 LUTs / 8 393 FF / 0 BSRAM** on its own.
- `besm6_media_sd_store` has `work_buf_q[4095:0]` — another **4 096 FF** — plus
  the 1024×48 page cache (3 SPX9) and byte-lane pack/unpack.
- The three arrays are **12 288 FF = 96.5 % of the SD store's 12 740 DFF** and
  **66.6 % of the whole no-service SoC's 18 458 DFF**.
- The full SD store maps to 19 481 LUT1–4, 249 ALU, 2 557 `MUX2_LUT5..8` wide
  muxes and 3 SPX9; the wide muxes are a direct symptom of the 4096-bit arrays.

Core/FPU: core-only OOC is **24 967 LUT4, 3 504 ALU, 4 484 DFF, 0 BSRAM** on
GW5AT-60B (41.7 % of the 60K LUT4 budget). The core synth stat is 22 809 LUT1–4
+ 3 259 ALU; the difference is packing. The FPU is the largest core sub-block by
generic cell count: `besm6_fpu_unit` = **59 821 cells / 633 FF** vs
`besm6_core_pipe` = 76 212 cells — **78.5 %** of the generic core. This is a
generic-cell ratio, not LUT4; the FPU mapped LUT4 share is not separately
measured. The FPU already had one area pass: 90 176 → 59 840 generic cells
(−33.6 %) from merging `fpu_add` calls. The mapped packed design uses **0 DSP**
(`MULT12X12 0/596`, `MULTALU27X18 0/298`, `MULTADDALU12X12 0/298`); the FPU
multiplier is still LUT logic.

Video is absent from both the 46 090 mapped stat and the 62 727 P&R (console top
sets `VIDEO_ENABLE=0`). Separate measurements:

| Video scope | LUT1–4 | ALU | DFF | BSRAM |
|---|---:|---:|---:|---:|
| `besm6_tang_video_ui`, compact | 4 774 | 1 326 | 2 705 | 5 |
| `besm6_tang_video_ui`, full | 5 994 | 1 664 | 3 034 | 9 |
| `besm6_video_text`, compact | 3 849 | — | 760 | 5 |
| `besm6_video_text`, full | 5 312 | — | 1 094 | 11 |

Compact-vs-full saving: **1 220 LUT / 329 DFF / 4 BSRAM** (integration) or
**1 463 LUT / 334 DFF / 6 BSRAM** (core). Use one scope, never both.

If compact video were added to the mapped no-service build, the arithmetic
scenario is `51 038 + 4 774 = 55 812 LUT4 (93.2 % of 60K)`,
`18 458 + 2 705 = 21 163 DFF (35.3 %)`, `99 + 5 = 104 BSRAM (88.1 %)`. This is
**scenario arithmetic, not a fit**. On the unmapped 62 727 build the addition is
67 501 LUT4 = 112.7 % — over budget.

### 2.9. 138K full machine (`meas/138k-full`, 2026-12-06)

Measured on `GW5AST-LV138PG484AC1/I0` from master `a0392fd` with the mapped
Gowin ABC9 recipe (`synth_gowin` prefix, `abc9 -maxlut 8 -W 500`) and
`nextpnr-himbaechel`. The DUT is the shared `besm6_tang138k_top`; the
measurement wrapper `fpga/tang138k/besm6_tang138k_full_meas_top.sv` only trims
board I/O with no verified Dock pin map (24-bit RGB, pclk, page_sel, TMDS).
The VGA balls in `tang138k_full_meas_vga.cst` are **placeholders**.

Configuration: 64K main (`MEM_PROFILE=1`), `SD_MENU=1`, `DRUM_ON_SD=1`,
`PIPE_CORE=1`, `VIDEO_ENABLE=1`, `VIDEO_COMPACT=0`, `VIDEO_WIDE128=1`
(128×48, three-page history), `HDMI_PHY_IMPL=0`, `PLL_IMPL=0`. Real
`besm6_print` and real `besm6_media`; **hosted math tied off** with
`BESM6_NO_HOSTED_MATH` (see the blocker below). The 194-entry menu
(`feat/arrow-menu`, WIP `0fb5655`) and octal DEBUG/MEMORY pages
(`feat/debug-mem`, WIP `fc88ec3`) are **not merged into master** and are not in
this build.

Mapped co-synthesis, before nextpnr packing:

| Metric | Measured |
|---|---:|
| `LUT1` / `LUT2` / `LUT3` / `LUT4` | 3 637 / 5 730 / 20 911 / 39 645 |
| **LUT1–4 cells** | **69 923** |
| `ALU` | **9 851** |
| DFF (`DFF*` total) | **22 175** |
| BSRAM | **213** = 192 `SP` + 3 `SPX9` + 18 `DPX9B` |
| `MUX2_LUT5/6/7/8` | 7 847 / 536 / 201 / 56 |

BSRAM splits exactly as predicted: 64K main = 192 `SP`, SD page cache = 3
`SPX9`, 128×48 full three-page video = 18 `DPX9B`.

#### Post-merge measured mapping (2026-12-06 14:46)

The `opt/138k-lut` merge (`5412fab`: synchronous-reset RTC, media comparator
sharing, video registered counters) remeasured the same full-machine
configuration.  These are **measured mapping** numbers.  The table is the
final **portable-divider** netlist used for P&R; the earlier CLKDIV2-variant
run measured 60 566 LUT1-4 / 72 718 packed LUT4, i.e. about one `LUT1` + one
`DFF` more (the CLKDIV2 primitive is not placeable with this chipdb).

| Metric | Pre-merge | Post-merge (portable) | Delta |
|---|---:|---:|---:|
| `LUT1` / `LUT2` / `LUT3` / `LUT4` | 3 637 / 5 730 / 20 911 / 39 645 | 4 177 / 6 883 / 19 988 / 29 386 | - |
| **LUT1-4 cells** | **69 923** | **60 434** | **-9 489 (-13.6 %)** |
| `ALU` | 9 851 | 11 233 | +1 382 |
| DFF (`DFF*` total) | 22 175 | 17 751 | -4 424 |
| BSRAM | 213 | **222** = 192 `SP` + 8 `SPX9` + 20 `DPX9B` + 2 `SDPX9B` | +9 |
| `MUX2_LUT5/6/7/8` | 7 847 / 536 / 201 / 56 | 7 204 / 691 / 257 / 89 | - |
| **Packed LUT4** | **80 581** (58.3 %) | **72 574** (52.5 %) | **-8 007 (-9.9 %)** |
| Packed ALU | 10 658 | 12 140 | +1 482 |
| Packed BSRAM | 213 / 340 (62.6 %) | 222 / 340 (65.3 %) | +9 |

The BSRAM count grows because the new video memory infers `SDPX9B`/more `SPX9`
blocks, but 222/340 leaves the planned +1 history ring (~8 blocks) well inside
headroom.  The LUT reduction is large but did **not** by itself remove the
`create_passthrough_luts` abort (see below).

GW5AST-138C placement (`beta 0.5`, seed 1, target 25 MHz,
`--timing-allow-fail`, `--placer-heap-cell-placement-timeout 0`):

| Metric | Used | Available | % |
|---|---:|---:|---:|
| LUT4 | 80 581 | 138 240 | 58.3 % |
| ALU | 10 658 | 103 680 | 10.3 % |
| DFF | 22 175 | 138 240 | 16.0 % |
| BSRAM | 213 | 340 | 62.6 % |
| fmax (SoC clock, pre-route) | **9.09 MHz** | 25 MHz target | FAIL |
| routed JSON / bitstream | **none** | — | nextpnr assertion |

**P&R blocker (tool, not fit).** The default heap placer (beta 1.0 or 0.8)
reports `Unable to find legal placement` even at 58 % LUT4. With
`--placer-heap-cell-placement-timeout 0` and beta 0.5 a legal placement is
found (HeAP ~420 s, SA refinement ~490 s), but nextpnr then aborts in
`create_passthrough_luts`:

```text
Assertion failure: d_net != nullptr
  (himbaechel/uarch/gowin/gowin.cc:1224)
```

No routed JSON and no `.fs` are produced, so this is **not a fit claim** and
not a bitstream. The pre-route timing estimate before the abort is
**9.09 MHz** for `dut.clk_soc` against the 25 MHz target, with a large
negative-slack histogram. Even if the nextpnr assertion is worked around, the
full machine needs pipelining (or a lower SoC clock) before it can be called
timing-closed.

The clock architecture now supports that lower SoC clock **without lowering the
VGA pixel clock** (`docs/tang138k-clocking.md`): `clk_pix` stays 50/2 = 25 MHz,
while `clk_soc = 50/SOC_CLK_DIV` for 25/16.67/12.5/10/8.33 MHz
(`SOC_CLK_DIV=2/3/4/5/6`). The recommended first-bitstream profile is
`SOC_CLK_DIV=6` = **8.33 MHz** (`besm6_tang138k_full_8m33_top`), the first
supported profile below the 9.09 MHz estimate. It is a starting point for a
P&R attempt, **not** a measured closure: no run at 8.33 MHz has been completed
yet.

#### P&R assertion risk and fallback (portable divider)

The CLKDIV2 hardware divider is not placeable with the installed GW5AST-138C
chipdb (no `CLKDIV2` BELs; `has_5A_HCLK()` is false), so the 8.33/6.25/5
recipes use the portable free-running pixel toggle FF and the registered SoC
counter.  That brings back the raw `DFF` clock net that was the prime suspect
for `create_passthrough_luts: d_net != nullptr`.  A scan of the 14:46 synth
JSON finds **0 DFF-like cells with a missing D port and 0 with a literal
constant D**, so a recurrence could only come from a net removed during packing
or a packer-inserted cell, not from the RTL.

Mitigations in force:
- area: **72 718 / 138 240 LUT4 (52.6 %)**, **222 / 340 BSRAM** — 7 863 fewer
  packed LUT4 than the failing 80 581 build;
- placer: heap beta 0.5, seed 1, `--placer-heap-no-ctrl-set`,
  `--placer-heap-cell-placement-timeout 0` (the only configuration that
  legalised the old design).

Concrete fallback if the assert recurs:
1. Reuse the same netlist and sweep beta {0.4, 0.5, 0.6, 0.7} and seeds
   {1..4}; the abort is placement-dependent and needs no re-synthesis.
2. If one seed fails deterministically, rerun it with `--debug` and read the
   final-placement dump plus the last `Found an unused LUT` line to name the
   DFF/BEL.
3. If it is a packer-created cell or a net removed during packing, build a
   **local** nextpnr with a guard in `create_passthrough_luts` (log the cell and
   remove an unused DFF / tie D through a passthrough constant) and point the
   harness at it with `-Nextpnr`; do not patch the installed suite globally.
The intermediate **16.667 MHz** profile (`SOC_CLK_DIV=3`,
`besm6_tang138k_full_16m67_top`) is the next timing step: 60 ns period, no
vendor PLL, same 25 MHz pixel clock. It is above the 9.09 MHz estimate, so it
is not a bring-up profile. The checked-in synthesis recipe is
`fpga/tang138k/besm6_tang138k_full_16m67.ys` (`BESM6_NO_HOSTED_MATH=1`).

A **20 MHz optional performance profile** (`PLL_IMPL=1`,
`besm6_tang138k_full_20m_pll_top`) is also provided for later work: exact
`IDIV=2, MDIV=32, ODIV=40` → 20.000 MHz SoC (VCO 800 MHz), 25.175 MHz pixel,
UART 174, SD init half 25. It is more than twice the 9.09 MHz pre-route
estimate, so it is not a bring-up profile. The integer stub cannot produce a
true 20 MHz clock: a 20 MHz period is 2.5 input cycles, and any 50 MHz-edge
pattern has a 40 ns (25 MHz) shortest period. Without the generated Gowin PLLA
IP, the PLL branch holds the clocks low.

**Full machine with real math: synthesis blocker (measured).** The same netlist
with the default services (real `besm6_math` + print + media) ran for about
80 minutes and aborted in `techmap`:

```text
terminate called after throwing an instance of 'std::bad_alloc'
  what():  std::bad_alloc
```

Yosys exit code **3**, last pass `23. Executing TECHMAP`, while mapping
`_80_gw1n_alu` templates for `$alu` cells. No JSON, routed design, fmax or
bitstream was produced. Cause: `besm6_math.sv` has combinational 192-bit
arithmetic in the E50 017 formatter (`dec_scale` variable 192×192 multiply,
`pow10_192` multiply chain, 192-bit divide/modulo) plus the combinational
82-bit multiply/divide in `besm6_fp_core`; Gowin `arith_map.v` expands every
`$alu` to per-bit `ALU` primitives. `besm6_xc_wrapper.sv` documents the same
bottleneck. This is a **synthesis blocker, not a measured LUT overage** — do
not report it as a fit.

Reproduce (shared heavy-job lock; 60K MIN has priority):

```powershell
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 `
  -Stage All -NoMath -Beta 1.0 -Seed 1 -LockWaitSeconds 7200
```

Artifacts (git-ignored): `fpga/tang138k/logs/138k-full/` — `stat-nomath.json`,
`pnr-<stamp>/summary.md`, `*-report-b1.0-s1.json`, `*-b1.0-s1.fs` + SHA. The
multi-hundred-MB routed JSON and synth JSON are deleted after P&R; only the
summary, report, bitstream/SHA and small logs are kept.

### 2.10. 60K MIN full UI: area fits, legal placement blocked

Measured on `feat/sd-loader-stream` at 2026-12-06, before the debug-memory
sources were merged into the 60K filelist.  Feature set: 32K main,
`PIPE_CORE=1`, compact video, `SD_MENU=1` FAT/.JOB loader, `DRUM_ON_SD=1`,
print-only services (`BESM6_PRINT_ONLY` + `BESM6_PRINT_NO_REAL`).

| Scope | LUT1–4 | LUT4 | ALU | DFF | BSRAM |
|---|---:|---:|---:|---:|---:|
| mapped (`synth_gowin` + ABC9) | **47 805** | 24 850 | 8 148 | 15 552 | **111** |
| packed (`nextpnr-himbaechel`) | — | **57 261 / 59 904 (95.6 %)** | 9 456 / 44 928 | 15 552 / 59 904 | **111 / 118 (94.1 %)** |

The streamed SD SPI and the single-port 194-entry `besm6_file_list` reduced
the earlier 60 171 LUT1–4 / 68 813 packed LUT4 result to this point.  The area
now fits, but `nextpnr` cannot find a legal placement at beta 0.5 or 0.8 and
produces no routed JSON or bitstream.  This is a **density/legality blocker**,
not a LUT overage.  The 95.6 % LUT4 and 94.1 % BSRAM figures are measured pack
counts, **not a fit claim**.

After the debug-memory merge, the 60K `besm6_debug_mem.dump_ram` memory also
infers `SDPX9B`; the installed `cells_xtra_gw5a` model has no `RESETB`, so the
updated 60K filelist fails synthesis with:

```text
ERROR: Module `SDPX9B' ... `dump_ram.0.1' does not have a port named 'RESETB'.
```

That debug-memory variant is therefore unmeasured.  A 60K release needs one of:
drop/parameterize the debug-memory page, map `dump_ram` to `SPX9`/`DPX9B`, and
then reduce LUT4 below ~95 % (or accept a reduced feature set).  The **138K**
remains the full-machine profile.
### 2.11. 138K static critical-path decomposition (`opt/138k-timing`)

The 9.09 MHz figure is an **unrouted nextpnr placement estimate**.  Until a
full P&R produces a report there is no routed WNS.  To rank the RTL changes
without another full P&R, `tools/netlist_ltp.py` walks the mapped Yosys JSON
(registers, I/O and BSRAM are path boundaries) and reports the longest
register-to-register cell chain.  It is a cell-count proxy, not ns or fmax.

Measured on the 00fce95 full-machine mapped netlist (110 838 cells), the
longest chains are:

| Scope | Longest chain | Where |
|---|---:|---|
| Full machine | **308 cells** (≈300 series ALU) | `u_video_ui.u_video` — text-video pixel/render path |
| Full machine, video excluded | **185 cells** | `g_sd_menu.u_sd_menu.u_loader.u_store.page_buf` |
| Full machine, video + print excluded | **185 cells** | same SD loader/store cone |
| Full machine, video + SD menu excluded | 34 cells | LED/status glue |
| `besm6_print` OOC | 185 cells | 160-bit decimal `mul10_160` adder |
| `besm6_fpu_unit` OOC | 134 cells | mantissa multiplier/divider (unchanged) |

The ordering explains why the full machine is slower than the 20.31 MHz
core-only OOC and the ~25 MHz console builds: the added video path is ~1.7×
the core/FPU chain, and the SD loader/store is the next limiter.  The video
chain is consistent with the 12-bit `vc / CELL_H`, `hc / CELL_W` and modulo
operations in `fb_rd_addr`/`hc_d1`/`vc_d1`; the LUT-hunter branch replaces
those with registered counters and removes the divider from the pixel path.
That is the highest-impact timing change and should remove the 308-cell cone.

Target framing: 8.33 MHz is the first bitstream profile; 20 MHz requires the
vendor PLLA (`PLL_IMPL=1`), because a 50 MHz-edge integer stub cannot make a
20 MHz period (2.5 input cycles).  The exact 8.33/20 MHz UART, SD and RTC
dividers are in the `opt/138k-clock` branch (`docs/tang138k-clocking.md`) and
are already propagated there.

Measured block-level changes in this branch:

| Block | LUT1–4 before | LUT1–4 after | ΔLUT | ALU | DFF |
|---|---:|---:|---:|---:|---:|
| `besm6_print` (abc9) | 9 662 | **9 023** | **−639** | +25 | +26 |
| `besm6_fpu_unit` (abc9) | 15 335 | **14 889** | **−446** | +158 | 0 |

`besm6_print` replaces the 128-entry `line_limit()` priority scan with an
incremental `line_high_q` register (`−639 LUT`); `besm6_fpu.sv` replaces the
64-deep `hb64` leading-one chain with a six-step binary encoder (`−446 LUT`).
Both preserve behavior: the print line-buffer/flow-control tests pass, and the
FPU unit test passes 23 844 checks (plus the 43 FPU DSP/latency tests).  After
the print change the block's longest chain is the 185-cell 160-bit decimal
`mul10_160` adder, so print fmax is now adder-limited, not `line_limit`-limited.
The FPU OOC longest chain stays 134 cells because the multiplier/divider, not
`hb64`, is its block limiter; the `hb64` edit is an area/secondary-path win.

**Not measured:** a full 138K synth after these edits.  The first 8.33 MHz
bitstream build owns the shared heavy-job slot, so the full count is deferred.
The block deltas are measured; the combined full-machine LUT estimate (with
the LUT-hunter media/RTC/video changes) is **≈75–76k packed LUT4**, an
estimate, not a routed utilisation figure.

**Path to 20 MHz (estimated):**

1. Video: remove the 12-bit divider/modulo from the pixel path (LUT-hunter
   branch).  If the 300-ALU cone remains, pre-render the DEBUG/MENU pages into
   a small BSRAM (128×48×16 ≈ 6 BSRAM) and let the renderer read a page RAM
   instead of calling `debug_char`/`menu_char` combinationally.
2. SD loader/store: register the page-buffer address/data or the FAT address
   calculation one cycle before the `page_buf` write.  The loader is not
   latency-critical (SD SCLK is 2–5 MHz), so one extra cycle per byte is free.
   Target: 185 → <100 cells.
3. Print: if 20 MHz still misses, split the 160-bit `mul10_160` add into two
   registered 80-bit halves (one extra cycle per decimal step).  Print is not
   on a latency-critical path.

No routed fmax/WNS is claimed for any of these.  The next measurement must be
a completed P&R of the 8.33 MHz (or later 20 MHz PLL) profile.

Clock-profile consequences (the divider logic is on `opt/138k-clock`; values
are derived there and must not be hard-coded independently):

| SoC clock | UART div @115200 | actual baud | SD init half / SCLK | SD fast SCLK | RTC div | timer compare scale vs 25 MHz |
|---:|---:|---:|---:|---:|---:|---:|
| 25.000 MHz | 217 | 115 207 (+0.006 %) | 32 / 384.6 kHz | 6.25 MHz | 2 500 000 | 1.00 |
| 20.000 MHz (PLL) | 173 | 115 607 (+0.35 %) | 25 / 392.2 kHz | 5.00 MHz | 2 000 000 | 0.80 |
| 12.500 MHz | 108 | 115 740 (+0.47 %) | 16 / 378.8 kHz | 3.125 MHz | 1 250 000 | 0.50 |
| 10.000 MHz | 86 | 116 279 (+0.94 %) | 13 / 370.4 kHz | 2.50 MHz | 1 000 000 | 0.40 |
| 8.333 MHz | 72 | 115 740 (+0.47 %) | 11 / 362.3 kHz | 2.08 MHz | 833 333 | 0.33 |

`CLK_HZ` must equal the actual SoC clock for the RTC 10 Hz tick; the
`opt/138k-clock` top propagates it to `besm6_soc_complete_top`/`besm6_xc_wrapper`.
The raw `besm6_timer` has no divider: software must scale its compare value by
the last column.  UART/key/SD dividers are derived from `SOC_CLK_HZ`; do not
set them by hand.

**Measured on the merged LUT/clock branch (`fix/138k-pnr`, without this
branch's D1/D2):** full 8.33 MHz-profile synthesis (same math-off feature set)
gives **Yosys LUT1–4 60,566** (baseline 69,923, **−9,357 / −13.4 %**), ALU
11,246, DFF 17,750, BSRAM 222 (20 DPX9B + 2 SDPX9B + 192 SP + 8 SPX9).  The
pack stage reports **LUT4 72,718 / 138,240 (52.6 %)**, ALU 12,152, DFF 17,750,
BSRAM 222/340 (65.3 %).  Baseline pack was 80,581 LUT4 / 22,175 DFF / 213
BSRAM, so the measured delta is **−7,863 packed LUT4 (−9.8 %) and −4,425 DFF**.
That run did not place: `CLKDIV2` has no BEL in the GW5AST-138C chipdb; the
branch has since switched to a portable clock divider and is re-running.  No
routed fmax/WNS exists.

**D1 SD page-buffer pipeline (measured block OOC).**  `besm6_media_sd_store`
now registers the page-BRAM strobes/address/data one cycle before the access
and has matching `ST_ACCESS_RD1`/`ST_WB_RD1` read-wait states.  All SD store,
loader, menu and router tests pass.  Block abc9: store LUT1–4 **1235 → 1226
(−9)**, longest chain **25 → 24 cells**; loader OOC longest **42 → 42**.  The
previously reported 185-cell `page_buf` cone is **not reproduced in either
block OOC**, so it is a cross-module full-top cone and must be re-measured on
the next full netlist.  This is a negative block-level result, not a claim that
the integrated cone was fixed.

**D2 print two-cycle `mul10_160` (measured variant + calculated DFF).**  The
real engine now does low-80 bits + 4-bit carry in `S_REAL_M10L`, then
high-80 + carry in `S_REAL_M10H`, and uses two 80-bit compares instead of one
160-bit compare.  Print vector TB (all real cases), E71 flush, flow control and
deferred print pass; the deferred filelist now includes `besm6_rtc.sv`.
Measured pre-D2 (78810d4): **9023 LUT1–4 / 1413 ALU / 1995 DFF / 185-cell
chain**.  Measured D2 variant with a 160-bit input snapshot: **9157 / 1423 /
2238 / 160**.  The committed version removes the snapshot (`calc_a` is stable
during both multiply states): **~2078 DFF by calculation**, LUT/chain expected
≈9157/160 but not re-synthesized while the 8.33 build owns the lock.  The
remaining 160-cell print chain starts at `itm_map`, not the decimal engine.

**D4 LUT-branch video verification (static, measured on the merged 8.33 synth
JSON).**  In `opt/138k-lut` the pixel path no longer contains variable `hc/5`,
`hc%5`, `vc/10`, `vc%10` (`fb_rd_addr` uses registered
`hc_cell_q`/`vc_cell_q`; `hc_d1`/`vc_d1` use `hc_pix_q`/`vc_pix_q`).  Remaining
arithmetic is constant and small: `phys_row` is a compare/subtract by 48 (not a
divider), `page_addr * 128` is a shift, `(row-TEXT_TOP)*MEM_WPR` is a
shift/add for `MEM_WPR=5`, `div10_8` is a constant ×205>>11 in the
status/decimal formatter, and `dec_digit`'s `%10` is only on a 3-bit loop
constant.  **However**, `tools/netlist_ltp.py` on the merged 8.33 synth JSON
(98,090 cells) still reports a **301-cell longest chain** (300 cells in
`u_video`), only 7 cells shorter than the 308-cell baseline.  The chain runs
through `div_num` (the CPI 64-bit divider) and status formatting, not
`fb_rd_addr`/`hc_d1`/`vc_d1`.  The pixel-address divider removal therefore did
**not** remove the dominant video cone.  The cheap next step is a status-bar
pre-render (2×128×16 = 4,096 bits, 1 BSRAM or 256 DFF) so the CPI/time/page
formatter leaves the pixel path; the DEBUG/MENU page pre-render remains the
6-DPX9B fallback.

**P1.1 status-bar pre-render (implemented).**  The top two rows
(2 × FB_COLS × 16 = 4,096 bits at 128 columns) are now pre-rendered into a
256×16 single-port BSRAM (**1 block**) during active video, one frame ahead of
the vblank framebuffer pass.  The scan path uses the registered `status_q`
instead of calling `status_char`; the 64-bit RET/CYC fields are formatted by a
sequential 66-bit shift extractor into 22 three-bit digit arrays, so the
per-cell status formatter no longer contains the 64-bit variable shift.  The
status RAM is written only while `rnd_active=0` and read only during the vblank
render, so one port is sufficient.  The merged video tests (text, wide, scroll,
debug-mem, Tang UI, VGA board) pass 45/45 in the simulation/source subset; the
wide module synth measured **25 DPX9B** total, i.e. +1 over the merged
scrollback baseline.  Exact module LUT/timing delta is deferred because the
8.33 P&R owns the lock.  The 301-cell status cone is expected to leave the
**pixel scan path**; the pre-render engine still calls `status_char` but
without the 64-bit RET/CYC formatting, and the DEBUG/MENU page formatter
remains the next candidate.

**D5 page pre-render (implemented).**  A 128×48×16 pre-render page RAM
(**~6 DPX9B estimate**; one shared DEBUG/MENU RAM, 80×30 needs ~3) is filled
during blanking and scanned like `page0`/`page1`; the scan no longer calls
`debug_char`/`menu_char`.  A directed cell dump compared all rows of DEBUG,
DEBUG>MEMORY and MENU in both geometries against the pre-change RTL:
**0 differing cells** (138 wide rows, 84 narrow rows).  Behavioral note: the
page is a snapshot consumed at the next vblank, so a live change can appear one
frame later; content is bit-identical once settled.  Budget: measured merged
branch **222/340 BSRAM** + 1 status + 6 scrollback + 6 page RAM =
**235/340**.  Exact mapped block count is deferred to the next synthesis.
Details: `docs/video-prerender-fallback.md`.

**W2 vblank formatter split (implemented).**  The pre-render formatter's
measured 52 ns cone is split in two places.  (1) The 64-bit RET/CYC octal
fields in `debug_char`/`mem_char` now read the already-registered
`retired_digits_q`/`cycles_digits_q` arrays through `status_oct_field`,
instead of the per-cell 64-bit variable shift in `oct_field_char`
(`oct_digit_at`).  (2) The CPI divider iteration is two registered phases:
phase 0 compares/subtracts the low 32 bits and registers the high-half
operands, compare results and borrow; phase 1 commits the high-half subtract,
quotient bit and dividend shift.  A division is 128 clocks (was 64), and the
start is gated by `!div_busy`; it runs once per tick, so it stays outside the
vblank budget.  The page engine is unchanged at **3 clocks/cell**
(128x48 = 18,432 clocks, inside ~36,000 vblank clocks); the status engine is
unchanged.  **0 new BSRAM** (235/340); **~103 added DFF** (`div_phase_q` 1,
`div_a_hi_q` 33, `div_b_hi_q` 33, compare/carry 4, `div_diff_lo_q` 32).
Directed cell dump against the pre-change HEAD: DEBUG, DEBUG>MEMORY and MENU
at 128x48 and 80x30 give **0 differing cells** (138 wide and 84 narrow page
rows; all 6 status rows also 0).  The six video test files (simulation/source
subset) pass **36/36**, with 3 synthesis cases deselected under the P&R lock.
No fmax claim: the next routed build is the measurement.

### 2.12. 138K routed timing: first per-domain result

Measured on the **measurement top** (`besm6_tang138k_full_meas_8m33_top`,
trimmed ports, placeholder CST), `GW5AST-LV138PG484AC1/I0`, beta 0.5, seed 1.
This is not a board build and not a closure claim.

| Run | `clk_soc` | `clk_pix` | `clk_50m` | Verdict |
|---|---:|---:|---:|---|
| routed, no SDC (`--freq 8.33` for all) | 8.603 MHz | 19.206 MHz | 471 MHz | invalid for the 25 MHz pixel requirement |
| routed, profile SDC (120 / 40 / 20 ns) | 8.603 MHz | 19.206 MHz | not checked (ambiguous binding) | **FAIL**: pixel slack −12.06 ns |

- `.fs` 41 746 156 B, SHA-256 `F37118BF…67FC88`.  Both runs produced the
  **same** `.fs`, so placement/route was insensitive to the added constraints
  (useful determinism evidence; inputs differed).
- Utilisation: LUT4 **71 899 / 138 240 (52.0 %)**, DFF 17 751, BSRAM
  **222 / 340 (65.3 %)**, ALU 12 140, BUFG 1/1.
- Routed primitive check **PASS**: BSRAM normalized to SP 200 / DP 20 / SDP 2,
  subtype 222/222, no `CLKDIV2`, no DSP.
- RTL attribution of the top paths: `clk_soc` → **`besm6_media` 101 source
  refs** (FPU 2); `clk_pix` → `besm6_video_text` 10 + `besm6_core_pipe` 3;
  `clk_50m` → the clock divider (1).
- Pixel is **logic-bound**: the timing-driven run did not move 19.206 MHz.
  SoC at 8.603 MHz has only ~3 % margin over 8.33 and must improve before any
  12.5/16.67 MHz profile is attempted.
- **Not in this netlist:** E1 media CAM, reset replication, DEBUG/MENU page
  RAM — their area/timing effect is unmeasured until the next routed build.
- Hold: 10 warnings, **not closed**.  No board or hardware claim.

## 3. Optimization backlog

Savings are **estimates**, not measured results, and are not additive: several
touch the same logic, and only a fresh synth/P&R of the same feature set can
confirm any of them. The 2 823-LUT4 measured deficit is the target to beat.

### P0 — Measure the right thing first (no RTL, highest information value)

Run the mapped ALU pass sequence from `console_svc_mapped.ys`
(`alumacc` + `abc -lut 4`) with the **same feature set as the 62 727 run**
(`BESM6_NO_HOSTED_MATH=1` instead of `BESM6_EXTERNAL_SERVICES=1`, print/media
on, video off), then P&R it on **GW5AT-60B**. Keep the 138C run going, but do
not compare it to 62 727.

Why: the mapped no-service number (51 038) drops print/media; the unmapped
number (62 727) keeps them. Until the same feature set is mapped, the 4.7 %
deficit may be a flow artefact, an RTL-area problem, or both. The observed
unmapped→mapped LUT4 delta is **11 689 (18.6 %)**, so this measurement can
change the conclusion more than any single RTL edit. Expected saving: unknown;
do not book one. Gate: record 60K LUT4/ALU/DFF/BSRAM and whether routing
completes. Below 59 904 removes the measured deficit; above keeps the RTL
backlog live.

### P1 — SD 4096-bit buffers → stream/share (largest RTL lever)

Concrete changes:

1. `besm6_media_sd_store.sv`
   - remove `work_buf_q[4095:0]`; stream `sd_rd_data` bytes directly into
     `page_buf` as the sector arrives; for write-back, read `page_buf` words and
     present bytes to the SD write beat;
   - if the SD engine needs a contiguous beat, use **one 512×8 BSRAM** staging
     buffer (1 BSRAM) with a byte counter, not 4 096 FFs;
   - replace `work_buf_q[wb_byte_q*8 +: 8]` with a registered byte lane or a RAM
     write port.
2. `besm6_sd_spi.sv`
   - collapse `rd_buf[4095:0]` and `wr_buf[4095:0]` into one shared 512×8 BSRAM
     (or a byte-wide shift path); the SPI engine is byte-serial and does not
     need a full sector in flip-flops;
   - keep CMD17/CMD24 block-transfer semantics and existing timeouts.

Expected saving (estimate): **5 000–9 000 LUT4** and **8 000–12 000 DFF**; hard
DFF ceiling 12 288 (three 4096-bit arrays). BSRAM cost **+1–3 blocks**; the
no-video 60K has 19 free, and even compact video (104/118) has 14 free.
Plausible because 12 288 FF is 66.6 % of SoC DFF and the 2 557 wide muxes
disappear when a register array becomes a RAM/stream. Validation: existing
`test_besm6_media_sd_store.py`, `test_besm6_media.py`, `test_besm6_media_router.py`;
add a 4096-bit beat test for byte order and 6-byte/word packing. Risk: sector
latency changes; the SPI byte engine, not the buffer, is the throughput limit;
confirm no read-after-write hazard in the page cache.

### P2 — FPU multiplier → DSP

Add a build-time `FPU_DSP=1` variant in `besm6_fpu_unit.sv` (and the
`besm6_fpu.sv` helper path) mapping the 48×48 mantissa multiply to Gowin DSP,
via a small primitive wrapper (`MULTALU27X18`/`MULT12X12`) or
`(* multstyle = "dsp" *)`, keeping the default LUT path.

Expected saving (estimate): **1 500–3 500 LUT4**, **0 BSRAM**, **2–6 DSP**. The
60K has 596 `MULT12X12` and 298 `MULTALU27X18`; DSP is not the constraint. The
packed design currently uses 0 DSP. Validation: `test_besm6_fpu_unit`
(21 opcodes / 7 844 checks), `FPU_UNIT_TB`, retimed lockstep 41–49, `ISA_SWEEP
80/80`, 13/13 hosted `.dub`; FPU results must be bit-identical (rounding/
truncation/SAT). Risk: DSP inference from plain `*` may not happen; a primitive
wrapper may add a pipeline register and change latency/CPI. The measured DSP
blocker is in §4.

### P3 — Gate debug/optional logic; keep compact video mandatory

- If a video build is required, make `VIDEO_COMPACT=1` mandatory on 60K. The
  measured compact-vs-full saving is **1 220 LUT / 329 DFF / 4 BSRAM**
  (integration) or **1 463 / 334 / 6** (core); do not quote both.
- Gate the DEBUG page, the 64-bit retired/cycle counters and the 680-bit
  status/debug CDC bundle behind `VIDEO_DEBUG=0`/release define. The bundle
  alone is 680 source bits plus destination capture; expect **0.7–1.4k DFF** and
  **0.3–1.0k LUT4** (estimate).
- Keep `BESM6_EXTERNAL_SERVICES` as an explicit **compute-only** option, not a
  way to claim the console fits. It removes print/media and makes those services
  trap. The observed print/media-on vs -off syntheses differ by 1 635 LUT1–4 and
  8 931 ALU cells, but the flows differ; do not book that as a measured saving.

Expected saving (estimate): **0.5–2.0k LUT4**, **0.7–1.4k DFF** plus the
compact-video delta. Feature cost: debug page/counters disappear; compute-only
builds lose print/media; name both in the profile.

### P4 — `share` / `abc9` flow experiment

Add a second recipe (do not replace the working one) that runs
`share -aggressive` after `opt`/before `techmap`, and tries `abc9 -lut 4 -dff`
with the Gowin delay model (or without as a first step); keep `abc -lut 4` as
fallback. Run on the same feature set as P0. Expected saving (estimate):
**0.5–2.0k LUT4** (1–4 %). `abc9` may do better on arithmetic cones, but the
full-SoC `share` stack overflow / multi-hour risk is documented. Measure runtime
and RAM before adopting.

### P5 — Freeze a 60K-min profile (packaging, not a new saving)

The current `besm6_tang60k_console_top` is already close to minimum: 32K,
`PIPE_CORE=1`, `DRUM_ON_SD=1`, `VIDEO_ENABLE=0`, `SD_MENU=0`, math removed by
the board define, no DDR3, no drum BSRAM. That is the baseline, not a new
saving. If video is required, define `BESM6_60K_MIN`: 32K main, compact video,
`VIDEO_DEBUG=0`, no HDMI/TMDS PHY, no FAT loader in the same image (loader as a
separate boot stage), no paged MMU, no DDR3, no drum BSRAM, SD store with P1
streaming buffers. The only measured feature-removal saving available is
compact-vs-full video. Do not invent an 8–15k number.

### 3.1. Savings are not additive

P1 and P2 touch different blocks but share the 60K budget; P4 optimises whatever
RTL remains; P3 removes features. Do not sum ranges. The only acceptable summary:

> The measured deficit is 2 823 LUT4 (4.71 %). P1 alone is estimated at
> 5 000–9 000 LUT4, which would close it with margin **if measured**, but that
> is an estimate on a different feature set until P0 is done.

### 3.2. Other measured flow levers

**`share` at block level (`core_ooc`).** Plain `share` completed at block level
(32 candidates, 19 supercells), contradicting the premise that it overflows on
the flattened FPU; the historical `0xC00000FD` is the full flattened SoC after
~2 h 50 min. Variant table (all use `abc -lut 4`):

| `share` variant | Merges | Yosys LUT1-4 | Yosys LUT4 | Yosys ALU | pack LUT4 | pack ALU | Wall | Peak RAM | Result |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| none (current) | 0 | 22 809 | 10 521 | 3 259 | 26 313 | 3 504 | 57.8 s | 274 MB | OK |
| `share` (full) | 19 | **19 625** | 8 869 | 3 191 | **23 053** | 3 428 | 77.8 s | 275 MB | OK |
| `share -fast` | 20 | 19 704 | 8 894 | 3 219 | n/m | n/m | 58.3 s | 276 MB | OK |
| `share -pattern-limit 32` | 19 | 19 625 | 8 869 | 3 191 | n/m | n/m | 86.0 s | 275 MB | OK |
| `share -pattern-limit 64` | 19 | 19 625 | 8 869 | 3 191 | n/m | n/m | 78.6 s | 275 MB | OK |
| `share -limit 64` | 19 | 19 625 | 8 869 | 3 191 | n/m | n/m | 89.1 s | 274 MB | OK |
| `share` FPU only, `--keep-hierarchy` | 19 | **19 493** | 8 864 | 3 191 | **22 921** | 3 428 | 77.8 s | 275 MB | OK |
| full SoC `synth -noabc` | n/a | — | — | — | — | — | ~2 h 50 min | — | **0xC00000FD** |

Full `share` + legacy ABC at block level: Yosys LUT1-4 22 809 → 19 625
(**−3 184, −14.0 %**), pack LUT4 26 313 → 23 053 (**−3 260, −12.4 %**), pack ALU
3 504 → 3 428. The FPU-only variant is the best legacy-ABC count (19 493), but
needs the frontend's experimental `--keep-hierarchy`.

FPU cross-check:

| FPU flow | Yosys LUT1-4 | Yosys LUT4 | Yosys ALU | MUX2 | Wall | Peak RAM |
|---|---:|---:|---:|---:|---:|---:|
| no share, `abc -lut 4` | 17 601 | 7 659 | 2 721 | 0 | 40.5 s | 204 MB |
| full `share`, `abc -lut 4` | **14 303** | 6 022 | 2 653 | 0 | 65.4 s | 224 MB |
| no share, ABC9 | 15 335 | 7 428 | 1 581 | 3 003 | 88.8 s | 454 MB |
| official `synth_gowin` (share + ABC9 + strict DFF) | 15 165 | 6 955 | 1 645 | 4 645 | 118.1 s | n/m |

On the FPU, full `share` alone cuts Yosys LUT1-4 by **18.7 %** (17 601 → 14 303)
and ALU by 2.5 %, at 224 MB peak.

**ABC9 vs legacy ABC (same coarse flow, no share).** On `core_ooc`:

| Metric | `abc -lut 4` | `abc9 -maxlut 8 -W 500` | Delta |
|---|---:|---:|---:|
| Yosys LUT1-4 | 22 809 | 20 059 | −2 750 (−12.1 %) |
| Yosys LUT4 | 10 521 | 9 452 | −1 069 (−10.2 %) |
| Yosys ALU | 3 259 | 1 910 | **−1 349 (−41.4 %)** |
| Yosys MUX2_LUT5..8 | 0 | 2 806 | +2 806 |
| pack LUT4 | 26 313 | **22 105** | **−4 208 (−16.0 %)** |
| pack ALU | 3 504 | 2 046 | −1 458 (−41.6 %) |
| Wall | 57.8 s | 100.5–108.8 s | +43–51 s |
| Peak RAM | 274 MB | 469–500 MB | +195–226 MB |

The wide muxes are separate Gowin resources (60K has 29 952/14 976/7 488/7 488),
far more than 2 806. ABC9 also runs internal `opt -nodffe -nosdff`, so its DFF
count is 4 436 instead of 4 484; that is the official mapper's effect, not RTL.

**Official `synth_gowin` minus share + ABC9 + strict GW5A DFF:**

| Flow | Yosys LUT1-4 | Yosys LUT4 | Yosys ALU | Yosys MUX2 | pack LUT4 | pack ALU | pack MUX2 | Wall | Peak RAM |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| current: no share, `abc -lut 4`, generic DFF | 22 809 | 10 521 | 3 259 | 0 | 26 313 | 3 504 | 0 | 57.8 s | 274 MB |
| official coarse **minus share** + ABC9 + strict DFF | **19 618** | **9 148** | **1 912** | 2 378 | **21 666** | **2 048** | 2 378 | 108.9 s | 485 MB |
| official full: `share` + ABC9 + strict DFF | 19 933 | 9 198 | 1 965 | 4 392 | 22 031 | 2 098 | 4 392 | 143.7 s | ~600 MB* |
| module share + ABC9, generic DFF | 20 649 | 9 283 | 1 965 | 5 141 | 22 747 | 2 098 | 5 141 | 138.9 s | 573 MB |

\* direct `synth_gowin` runtime is exact; RAM is from the comparable harness run.

The best measured configuration is official coarse minus share + ABC9 + strict
DFF: Yosys LUT1-4 −3 191 (−14.0 %), pack LUT4 **−4 647 (−17.7 %)**, pack ALU
−1 456 (−41.6 %), at +51 s/+211 MB. Adding full `share` to ABC9 is worse
(22 031 vs 21 666 pack LUT4) and uses 4 392 vs 2 378 wide muxes; `share` is not
additive with ABC9 on this block.

A direct `synth_gowin` cross-check measured exit 0, 143.7 s,
`LUT1=1587, LUT2=2526, LUT3=6622, LUT4=9198` (19 933 total), `ALU=1965`,
`MUX2_LUT5..8=4392`, `DFF=4461`. The strict-DFF harness reproduces this exactly.

**Recommendation for the 60K board retry:** use the official `synth_gowin` LUT
mapper, keep `share` skipped; replace `abc -lut 4` with
`abc9 -maxlut 8 -W 500` and the GW5A strict DFF legalization, do not add
`share` to the full board build. Measured on `besm6_core_pipe_ooc`: pack LUT4
26 313 → 21 666 (−17.7 %), Yosys LUT1-4 22 809 → 19 618 (−14.0 %), pack ALU
3 504 → 2 048 (−41.6 %), pack MUX2 0 → 2 378, runtime 57.8 → 108.9 s, RAM 274 →
485 MB. If the pack ratio carries to routing, the core would land near
**20.6k routed LUT4**; if the absolute pack delta carries, near 20.3k. Both are
**projections**, not routed measurements. Fallback: FPU-only `share` with legacy
ABC (`--keep-hierarchy`), measured at 22 921 pack LUT4 (−12.9 %), 77.8 s/275 MB;
it still does not make full-design `share` safe.

`share`/ABC9 safety caveats: block success does not transfer to the full board;
`--keep-hierarchy` is experimental; strict GW5A DFF legalization changes FF
primitives and ABC9 boundaries and must be validated by RTL tests + board timing;
one job at a time; no P&R was run for the new variants.

## 4. FPU DSP blocker

Scope: pipeline CPU FPU (`sv/rtl/cpu/besm6_fpu_unit.sv`). The opt-in Gowin area build
(`BESM6_GOWIN_DSP`) uses nine `MULT12X12` blocks plus a 45-bit divider datapath.
It reduces the FPU block by **2 962 LUT1..LUT4 (−19.5 %)** and the core OOC
netlist by **3 862 LUT1..LUT4 (−18.9 %; −5 135 nextpnr LUT4, −22.6 %)** with 38
fewer FF and no latency change. The default build is unchanged (core pack-only
still 22 708 LUT4). The blocker is that `gowin_pack` (Apicula 0.37.dev7) cannot
fuse these DSP cells for GW5AT-60B/GW5AST-138C, so the area macro stays off for
the current board bitstream flow.

### 4.1. Where the FPU area goes

| Path | Source | Implementation |
|---|---|---|
| Multiply | `besm6_fpu_pkg::me_multiply` | **two behavioural signed `*`**: `man*a` (41×21) and `man*b` (41×20), plus 64-bit add/shift; no FSM |
| Divide | `besm6_fpu_pkg::nr_div` / `besm6_fpu_unit::fpu_div_group_step` | 40-iteration non-restoring **shift-add**; pipeline runs 2 iterations/clock; no `*` |
| Normalize | `besm6_fpu_pkg::fpu_norm` | unrolled leading-bit scan (`hb64`), variable shifts, round/overflow/SAT; no `*` |

Standalone `synth_gowin -family gw5a` block measurements (Yosys primitive counts,
`-noiopads`, no P&R):

| Block | LUT1..LUT4 | MUX2_LUT5..8 | ALU | DSP | FF |
|---|---:|---:|---:|---:|---:|
| `me_multiply` (original, 48-bit inputs) | **6 292** | 1 852 | 347 | 0 | 0 |
| `fpu_norm` | 2 774 | 1 475 | 121 | 0 | 0 |
| `besm6_fpu_unit` (baseline) | **15 165** | 4 645 | 1 645 | 0 | 826 |

The multiplier alone is ~41 % of the FPU LUT1..4 count.

### 4.2. Why the OSS Gowin flow uses 0 DSP

`synth_gowin -family gw5a` **does not infer DSP from a behavioural `*`**. The
built-in script runs `mul2dsp.v` and `gowin/dsp_map.v` only for `gw1n`/`gw2a`;
those emit `MULT9X9`/`MULT18X18`/`MULT36X36`, none of which exist in the GW5A
chipdb. GW5A has:

| GW5A DSP cell | GW5AST-138C chipdb | nextpnr pack support |
|---|---:|---|
| `MULT12X12` | 596 | yes |
| `MULTALU27X18` | 298 | yes |
| `MULTADDALU12X12` | 298 | yes |
| `MULT27X36` | 0 | not in chipdb |

So the behavioural-`*` path can never map to GW5A DSP through
`synth_gowin -family gw5a` as shipped. The fix is an explicit primitive (or a
custom techmap), not a flag.

### 4.3. Implementation

`besm6_fpu_mul` is an exact `me_multiply` replacement:

- split the two 41-bit magnitudes into 12/12/12/5-bit chunks;
- nine `MULT12X12` blocks (all full 12×12 cross terms); the six 12×5 and one
  5×5 terms stay in LUTs;
- add the 82-bit product and apply the identical sign-completion tail
  (`~man`, `mr ^ (2^40−1)`, `+1`, `man += mr>>40`, `mr &= 2^40−1`).

The same build narrows the non-restoring divider state from 64 to 45 bits
(`DIV_W`), provably bounded by `±3*2^41`; the original 64-bit package oracle and
this 45-bit replica produce identical bits. The default build keeps `DIV_W=64`:
measured alone, the 45-bit divider increased packed default LUT4 by 130
(22 708 → 22 838), so it is enabled only in the area build.

`MULT12X12` uses all register parameters at `BYPASS` — a combinational unsigned
`A*B` with `DOUT[23:0]`. Unlike `MULT9X9`/`MULT18X18`, GW5A `MULT12X12` has no
`ASIGN`/`BSIGN`; it is the fixed unsigned 12×12 multiplier, exactly what the
`|mantissa|` product needs. The default build (no define) still calls
`me_multiply`, so simulation/ECP5/ASIC flows and existing tests are unchanged.
Define **`BESM6_GOWIN_DSP`** only for OSS Gowin GW5A synthesis. The macro is
Gowin-only: `MULT12X12` does not exist on ECP5 or Sky130.

### 4.4. Measured before/after

All columns use the same `synth_gowin -family gw5a` flow. "Original" is master
`90eb26f`; "Default" is the committed RTL with the macro off (multiplier
refactor only); "Area build" is `-D BESM6_GOWIN_DSP` (9 DSPs + `DIV_W=45`).

FPU block (`besm6_fpu_unit`, `-noiopads`):

| Metric | Original | Default | Area build | Area vs original |
|---|---:|---:|---:|---:|
| LUT1..LUT4 | 15 165 | 14 299 | **12 203** | **−2 962 (−19.5 %)** |
| LUT4 only | 6 955 | 6 896 | 4 589 | −2 366 (−34.0 %) |
| MUX2_LUT5..8 | 4 645 | 3 921 | 4 881 | +236 (+5.1 %) |
| ALU | 1 645 | 1 645 | 1 519 | −126 (−7.7 %) |
| DSP | 0 | 0 | **9** | +9 |
| FF | 826 | 826 | 807 | −19 (−2.3 %) |

Multiplier alone: 6 292 → 2 116 LUT1..4 (**−4 176, −66.4 %**), MUX 1 852 → 819,
ALU 347 → 373, DSP 0 → 9. The 45-bit divider alone gives FPU block 14 132
LUT1..4 / 3 756 MUX / 1 514 ALU / 811 FF; not used in the default build because
it raised packed default core LUT4 22 708 → 22 838.

Core-only OOC (`besm6_core_pipe_ooc`):

| Metric | Original | Default | Area build | Area vs original |
|---|---:|---:|---:|---:|
| LUT1..LUT4 (Yosys stat) | 20 394 | 20 690 | **16 532** | **−3 862 (−18.9 %)** |
| LUT4 only (Yosys stat) | 9 474 | 9 291 | 6 647 | −2 827 (−29.8 %) |
| MUX2_LUT5..8 (Yosys stat) | 4 690 | 5 177 | 4 272 | −418 (−8.9 %) |
| ALU (Yosys stat) | 2 057 | 1 965 | 1 850 | −207 (−10.1 %) |
| FF (Yosys stat) | **4 484** | 4 461 | 4 446 | −38 (−0.8 %) |
| DSP (Yosys stat) | 0 | 0 | **9** | +9 |

`nextpnr --pack-only` (GW5AST-138C chipdb, same seed/CST, no place/route):

| Metric | Original | Default | Area build | Area vs original |
|---|---:|---:|---:|---:|
| nextpnr LUT4 | 22 708 | 22 708 | **17 573** | **−5 135 (−22.6 %)** |
| ALU | 2 018 | 2 018 | 1 902 | −116 (−5.7 %) |
| DFF | 4 461 | 4 461 | 4 446 | −15 (−0.3 %) |
| `MULT12X12` | 0 | 0 | **9** | +9 |

The default core is identical in the packed metric (22 708 LUT4, 4 461 DFF,
0 DSP). The 45-bit divider accounts for 18 954 → 17 573 LUT4 inside the area
build; the nine DSPs account for the rest (22 708 → 18 954, measured without the
divider narrowing). The documented P&R baseline is 24 967 LUT4 / 4 484 FF / 0 DSP
on GW5AST-138C; full P&R was not rerun. The absolute pack-only baseline 22 708 is
lower than P&R 24 967; that difference is the P&R/CST flow, not this change.

### 4.5. Correctness evidence

- `tests/test_besm6_fpu_unit.py` — original path, 23 844 checks, PASS.
- `tests/test_besm6_fpu_dsp.py` — `-DBESM6_GOWIN_DSP` + behavioural `MULT12X12`
  model: the same 23 844 checks (including the 45-bit divider and its 1..21-cycle
  DIV bound), plus a direct `besm6_fpu_mul` vs `me_multiply` comparison over the
  edge set and 300 000 deterministic-random operand pairs, PASS.
- `test_besm6_core_pipe_isa_sweep`, `test_besm6_core_pipe_lockstep`,
  `test_besm6_cpu_top_pipe_lockstep`, `test_besm6_pipeline_units` — PASS; no
  cycle/retire/state change (the multiplier is combinational).
- `test_besm6_machine_pipe_dub` — PASS (3 quick tests + opt-in `assem.dub`
  pipeline regression; the second long `.dub` run was not run).

The `assem.dub` pipeline regression was run end-to-end after building
`tools/CSharpBridge` (`BESM6_PIPE_DUB=1`, 731 s): PASS against C#. The full
13-program matrix was **not** rerun (multi-hour Icarus); the FPU change is
covered by the 23 844 checks in both branches plus the 300k direct multiplier
comparison.

### 4.6. Bitstream blocker (important)

The DSP path is fully usable through synthesis, packing, placement and routing,
but the current OSS **bitstream** step cannot fuse GW5A DSP cells on the target
boards:

```text
$ gowin_pack -d GW5AST-138C -o probe.fs probe-routed.json
...
AttributeError: 'GW5AST_138C' object has no attribute 'get_MULT12X12_fuses'.
Did you mean: 'get_MULT18X18_fuses'?
```

`apycula` (0.37.dev7) defines `get_MULT12X12_fuses`,
`get_MULTADDALU12X12_fuses` and `get_MULTALU27X18_fuses` only on the **GW5A-25A**
class. `GW5AT_60B` and `GW5AST_138C` inherit from `GW5A` and do not implement
them, so `gowin_pack` cannot emit a bitstream for any DSP primitive on either
Tang board. This is an external tool gap, not an RTL or nextpnr problem:
`synth_gowin` emits `MULT12X12` (verified, 9 cells); nextpnr packs/places/routes
it (verified, pack and a tiny full-P&R probe with an fmax report); only the final
fuse/bitstream generation fails.

Consequences: `BESM6_GOWIN_DSP` is **off by default**; the current Tang 60K/138K
OSS board flow is unchanged and does not hit this gap. Vendor Gowin EDA is
separate and may infer DSP from the behavioural `*` itself. The DSP RTL is ready
once Apicula implements the 60B/138C DSP fuse generators. Until then, the
measured LUT4/P&R improvement is a synthesis/placement result, not a board
bitstream result.

Remaining: `MULTALU27X18` could reduce 9 DSPs to ~4–5 and absorb part of the
82-bit adder tree, but the OSS suite ships no behavioural model and its
pre-adder/accumulator mode is undocumented; not used, to keep mapping verifiable
bit-exactly, and subject to the same fuse gap. Full P&R timing of the DSP
netlist was not measured (shared host); the multiplier is combinational, so no
new clock latency. A non-DSP multiplier reformulation was measured and rejected:
one behavioural 41×41 product costs 8 402 LUT1..4 (vs 6 292 for the original
two-product `me_multiply`), and an unsigned two-product rewrite saves only ~77
LUT. The original behavioural multiplier is already the smaller LUT-mapping
form. The 45-bit divider as an unconditional default was rejected (packed core
22 708 → 22 838) and kept only inside the area build (18 954 → 17 573 LUT4).

## 5. Print/media synthesis

The two service blockers were refactored in `feat/138k-full`: `besm6_media` no
longer replicates indexed-mask scans inside the 32-way unit-update loops, and
`besm6_print`'s real formatter is a sequential decimal engine instead of the
192-bit combinational `pow10_192`/`dec_scale` chain. The "before" numbers below
are historical measurements; the "after" build is in [`boards.md`](boards.md)
§3.4.

### 5.1. Before the refactor

- **`besm6_print` was the blocker.** At module level it exhausted ~16.5 GB of
  RAM in ~87 s **before the LUT mapper**, in the shared `techmap`/`arith_map`
  stage, so both ABC9 and legacy `abc -lut 4` failed identically. Cause: the
  192-bit decimal real formatter (`pow10_192`/`dec_scale`, 192-bit `*`, `/`,
  `%`).
- **`besm6_media` was not the OOM blocker but was too large to fit.** Legacy
  `abc -lut 4` completed in 880.6 s at 5.6 GB and mapped to **66 943 LUT1–4 +
  18 979 ALU** — more than the whole 60K LUT4 budget. ABC9 did not finish within
  1 500 s. The size came from nested 32×32 function inlining
  (`release_indexed_mask` calls `oldest_match_index` inside a 32-unit loop),
  producing ~80k pre-map `$mux` cells.
- **Print became synthesizable once the 192-bit formatter was removed.** With
  `BESM6_PRINT_NO_REAL`, real formats 3/11 trap and the service maps in
  **23.5 s / 150.6 MB**. The SoC-facing print-only wrapper maps to **8 682
  LUT1–4 (4 855 LUT4)** with ABC9.

Measurements (Yosys mapped cells after full Gowin mapping, before nextpnr
packing; `LUT1–4 = LUT1+LUT2+LUT3+LUT4`):

| Scope | Mapper | Result | Wall | Peak RAM | LUT1 | LUT2 | LUT3 | LUT4 | LUT1–4 | ALU | MUX2 | DFF | BSRAM |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `besm6_print` (full) | ABC9 | **OOM_KILLED** | 87.0 s | 16 499.9 MB | — | — | — | — | — | — | — | — | — |
| `besm6_print` (full) | `abc -lut 4` | **OOM_KILLED** | 87.1 s | 16 498.0 MB | — | — | — | — | — | — | — | — | — |
| `besm6_media` | ABC9 | **TIMEOUT** | 1 500.3 s | 5 603.5 MB | — | — | — | — | — | — | — | — | — |
| `besm6_media` | `abc -lut 4` | **OK** | 880.6 s | 5 647.7 MB | 47 | 10 552 | 24 455 | 31 889 | **66 943** | **18 979** | 0 | 3 238 | 0 |
| `besm6_print` no-real | ABC9 | OK | 23.5 s | 150.6 MB | 884 | 550 | 2 080 | 4 416 | **7 930** | 395 | 1 337 | 1 570 | 0 |
| `besm6_print` no-real | `abc -lut 4` | OK | 16.1 s | 135.7 MB | 5 | 1 140 | 2 454 | 4 607 | **8 206** | 414 | 0 | 1 570 | 0 |
| `wrapper_print` (full print) | ABC9 | **OOM_KILLED** | 90.1 s | 16 718.6 MB | — | — | — | — | — | — | — | — | — |
| `wrapper_print` no-real | ABC9 | **OK** | 25.7 s | 196.7 MB | 875 | 716 | 2 236 | 4 855 | **8 682** | 451 | 1 397 | 1 721 | 0 |

Notes: the full-print OOM happens in the shared
`techmap -map +/gowin/arith_map.v` after `alumacc`, not inside `abc9`/`abc`; the
log ends applying `_80_gw1n_alu` templates. `besm6_media` reaches ABC9
(320 743 AND gates, 46 328 inputs, 98 189 outputs) but does not finish in 25 min;
legacy ABC completes. `besm6_media` pre-map has 106 415 cells: 79 962 `$mux`,
7 773 `$logic_and`, 5 051 `$logic_not`, 5 007 `$lt`, 4 910 `$logic_or`, 1 391
`$eq`, 380 `$ne` — nested-loop inlining, not storage (media storage is
external). No run used BSRAM; both services are all LUT/FF at this scope. The
print-only wrapper adds ~750 cells of dispatcher/FSM glue (8 682 vs 7 930).

Interpretation: print was the synthesis blocker, and the failure was
deterministic (16.5 GB in ~87 s in ALU techmap, independent of mapper). Media
was not the OOM blocker but was a fit blocker: 66 943 LUT1–4 + 18 979 ALU cannot
be added to a 32.8k-LUT4 console on a 59 904-LUT4 device. The ABC9 timeout is a
size/runtime symptom, not the print memory failure.

### 5.2. Build options and 60B recommendation

`besm6_xc_wrapper.sv` now has two fine-grained defines (default unchanged — no
define keeps math/print/media):

| Define | Math | Print | Media |
|---|---|---|---|
| *(none)* | real | real | real |
| `BESM6_EXTERNAL_SERVICES` | tied off | tied off | tied off |
| `BESM6_NO_HOSTED_MATH` | tied off | real | real |
| `BESM6_PRINT_ONLY` | tied off | **real** | tied off |
| `BESM6_MEDIA_ONLY` | tied off | tied off | **real** |
| `BESM6_PRINT_ONLY` + `BESM6_MEDIA_ONLY` | tied off | tied off | tied off |

`BESM6_EXTERNAL_SERVICES` wins over the fine-grained options. Tied-off services
trap; no service is silently faked. In `BESM6_MEDIA_ONLY`,
`print_finished_o` is tied high so the E71 terminal flush is immediately
acknowledged.

`BESM6_PRINT_NO_REAL` removes the 192-bit real formatter and makes formats
**3 and 11** raise `unsupported_o` (no successful `done_o`). Everything else
(GOST 0/8, ITM 4/12, octal 2/10, hex 6/7/14/15, instruction 1/5/9/13, Dubna raw,
line buffer/lifecycle) is unchanged.

Recommended 60B console: `BESM6_PRINT_ONLY` + `BESM6_PRINT_NO_REAL` with
`MEM_PROFILE=0`, `DRUM_ON_SD=1`, `PIPE_CORE=1`, `VIDEO_ENABLE=0`.
`BESM6_NO_HOSTED_MATH` is redundant because `BESM6_PRINT_ONLY` already ties math
off. Measured cost of the print-only wrapper at Yosys mapping:

| Metric | Value |
|---|---:|
| LUT1–4 cells | **8 682** |
| LUT4 cells | 4 855 |
| ALU | 451 |
| DFF | 1 721 |
| MUX2_LUT5..8 | 1 397 |
| BSRAM | 0 |
| wall / peak RAM | 25.7 s / 196.7 MB |

This is a **scenario projection**, not a fit: the no-service 60B console is
32 816 packed LUT4, and packing the 4 855 print LUT4 cells is not additive. The
next step is one full 60B synth + P&R with the two defines and the real Dock CST.
Unsupported formats in this configuration: E64 real-number formats **3 and 11**
trap; every other `*64` format remains.

Minimal print subset (if print must be smaller still): `BESM6_PRINT_NO_REAL` is
the recommended minimum — it keeps the whole byte-stream/line-buffer path and
drops only the decimal real formatter. The absolute minimum needed by the
`.dub`/video character stream is smaller but not implemented or measured here:
walk the `*64` pointer word, take start/end address and Dubna-raw flag; emit raw
data bytes (6 bytes/word, high byte first) with `0xFE` at record end and `0xFD`
for form feed; treat `0x7E` as raw-stream terminator and `>= 0x80` as packed-
space count. That raw-only service would make GOST 0/8, ITM 4/12, octal 2/10,
hex 6/7/14/15, instruction 1/5/9/13 and all E64 formatting explicit unsupported
traps; it is valid only if the `.dub` corpus is known to use raw text
exclusively.

What was run: `test_besm6_print_tb.py` 1 passed; `test_besm6_rtl.py` 12 passed;
`test_besm6_xc_wrapper.py` 17 passed/2 skipped;
`test_besm6_service_build_options.py` 7 passed (source checks + default/print-
only/media-only/print-only-no-real Icarus elaboration); Tang 60K `run_checks.ps1`
elaboration-32k/smoke/paging passed (the `-Yosys` hierarchy pass was not run).

## 6. Chip economics

Engineering estimates for a possible FPGA/ASIC embodiment. This is **not**
mapped synthesis, STA or fmax. All numbers are estimates except explicitly
measured CPI/cycles/generic cells/pre-ABC9 AIG.

### 6.1. XC7A35T (A7-Lite): what fits

Resources: **20 800 LUT6 / 41 600 FF / 1 800 Kb BRAM / 90 DSP**.

| Variant | LUT | BRAM | Fits? |
|---|---:|---:|---|
| Full machine + 32K×48 + media | 50–80K | 96 %+ | **no** |
| CPU-only, external memory | 50–80K | ~0 | **no** (LUT) |
| CPU + 4K×48 on-chip | 50–80K | ~11 % | **no** (LUT) |
| User-mode subset (MESM-6 class) | ~8–15K | 5–11 % | **yes** |
| Demo: ALU + decoder + UART + 1K | ~2–5K | ~2 % | **yes** |

The main limiter is not only LUT but BRAM: 32K×48 = **1 536 Kb** = 85 % of all
BRAM; in 18-bit mode 96 %, leaving almost nothing. A full machine on one
XC7A35T physically does not fit.

### 6.2. Larger and cheaper boards

| Board / FPGA | LUT | BRAM | DSP | Price guide | Comment |
|---|---:|---:|---:|---:|---|
| **QMTech XC7A100T** | 63.4K | 4.86 Mb | 240 | **$55–90** | CPU fits at the edge; memory on-chip |
| **QMTech XC7A200T** | 134.6K | 13.1 Mb | 740 | $110–170 | margin for everything |
| QMTech XC7K325T | 203.8K | 16 Mb | 840 | $180–300 | overkill |
| MicroPhase Z7-Lite / Zynq-7020 | 53.2K | 4.9 Mb | 220 | $50–90 | + ARM for media/host |
| PYNQ-Z2 / Zynq-7020 | 53.2K | 4.9 Mb | 220 | $150–250 | documentation |
| Arty/Nexys A7-100T | 63.4K | 4.86 Mb | 240 | $300+ | official |
| ULX3S ECP5-85F | 84K LUT4 | 3.7 Mb | 156 | $120–200 | open toolchain |
| DE10-Nano / Cyclone V SE | 110K LE | 5.5 Mb | 112 | $130–250 | + ARM + DDR3 |
| Tang Mega 138K / GW5A-138 | ~138K | ~7 Mb | — | $150–250 | lots of BRAM |

Prices are guides, not quotes; availability and exchange rates change. A precise
fit needs Vivado/Quartus/Gowin and a real mapped netlist.

Board recommendation: **minimum** QMTech XC7A100T, but CPU ~50–80K LUT is at the
edge; media and large memory external. **With margin:** QMTech XC7A200T.
**With ARM:** Zynq-7020 (Z7-Lite/PYNQ), media/host on ARM, PL for CPU. **Open
flow:** ULX3S ECP5-85F, but LUT4 and 3.7 Mb BRAM are tight. **77 MHz:** Artix-7
**-1** is not enough; use **-2/-3** or Kintex-7 -2/-3.

### 6.3. ASIC on a cheap process

A cheap process means an **MPW shuttle** (shared mask), not a full mask set.

| Process | PDK | MPW price | Frequency (our CPU) |
|---|---|---:|---:|
| **SkyWater SKY130 (130 nm)** | open | **$10–25k** | 40–70 MHz |
| **GF180MCU (180 nm)** | open | **$8–20k** | 30–50 MHz |
| TSMC 180 nm | closed | $15–30k | 40–70 MHz |
| IHP SG13G2 (130 nm) | open | $15–30k | 50–80 MHz |
| TSMC 65 nm | closed | $50–150k | 120–200 MHz |
| Tiny Tapeout | open | $100–500 | block only ~1 mm² |

Sky130 area estimate:

| Variant | Die |
|---|---:|
| CPU + 32K×48, media external | **3–4 mm²** |
| Media dense on-chip (1 966 080 words ≈ 94.4 Mb) | **~100+ mm² → external only** |
| CPU + 4K×48 test chip | 1.5–2.5 mm² |

Measured Sky130 HD logic area (Yosys + Liberty, no area recovery, no timing):
`besm6_core_pipe` — **88 609 mapped cells / 2 960 FF / 0.507 mm²**
(507 198 µm²; sequential 14.6 %). Logic only, no SRAM; conservative mapping,
not PPA/fmax. First silicon: **$15–35k** including packaging/test; the main cost
is engineering time, DFT, P&R, STA, DRC/LVS, SRAM macros and bring-up.

Frequency:

| Process | Now (no pipelining) | After pipelining |
|---|---:|---:|
| GF180 180 nm | 30–50 MHz | 60–90 MHz |
| **SKY130 130 nm** | **40–70 MHz** | **80–120 MHz** |
| TSMC 180 nm | 40–70 MHz | 80–110 MHz |
| TSMC 65 nm | 120–200 MHz | 200–350 MHz |
| **28 nm (commercial, estimate)** | **180–300 MHz** | **300–500 MHz** |

77 MHz on SKY130 is realistic **after pipelining**; on GF180 it is marginal.

The 28 nm row is an **extrapolation**, not a measured result: no 28 nm PDK, STA
or silicon is in this repository. It assumes the 65→28 nm frequency gain
(~1.5–2×) and the same RTL/pipeline depth. For the **full machine** (64K×48
SRAM, video, print/media, SD) the estimate is lower because the SRAM macros,
long buses and peripheral paths dominate: roughly **100–200 MHz** without
additional pipelining and **200–300 MHz** after targeted pipelining. Core-only
is the 180–300/300–500 MHz row. 28 nm is a commercial process, not a cheap open
shuttle; mask/MPW cost is not included here.

### 6.4. Transistor budget

| Block | Transistors (estimate) | Comment |
|---|---:|---|
| CPU logic (mapped) | **~0.5–0.8 M** | 88 609 cells / 2 960 FF → **0.507 mm²** Sky130 HD (no area recovery); 308K AIG is pre-ABC complexity, not area |
| SRAM 32K×48 (6T) | **~9.4 M** | ~1.2–1.8 mm²; memory is 4–5× more expensive than CPU |
| Media dense on-chip (1 966 080 words ≈ 94.4 Mb) | **~565 M** | external only |
| 32K×48 on flip-flops | ~35–40 M | 4× worse than SRAM; avoid |
| Microcode sequencer+ROM | +31.7 % cells / +59.1 % FF on E64 pilot | NO-GO for small FSMs |

How to save: memory in SRAM macros/chips, not FF/shift registers (32K×48 SRAM
≈9.4M transistors; FF ~35–40M); media external (dense 1 966 080 words ≈94.4 Mb;
on-chip ~565M transistors, impossible); do not microcode extracodes (dispatcher
`M14=EA + vector` is <1 % CPU; microcode adds 30–60 % to the replaced control);
one shared 48-bit datapath with multi-cycle div/pack/unpack, do not duplicate
adders/shifters; one core in silicon (golden is simulation only); register
file/small RAM for M1–M15, not 225 FF with a mux tree; discretely — 6 ×
К537РУ17 (32K×8) for memory, К155ИР1 for registers, К155ИП3 for ALU, no
microcode sequencer.

### 6.5. Throughput at 33 MHz

Pipeline CPI 2.776; 13 examples = 134 865 677 cycles.

| Frequency | Golden MIPS | Pipeline MIPS | 13 examples (pipeline) | `assem` |
|---:|---:|---:|---:|---:|
| 25 MHz | 6.0 | 9.0 | 5.39 s | 103 ms |
| **33 MHz** | **7.9** | **11.9** | **4.09 s** | **78 ms** |
| 40 MHz | 9.5 | 14.4 | 3.37 s | 64 ms |
| 50 MHz | 11.9 | 18.0 | 2.70 s | 51 ms |
| 77 MHz | 18.4 | 27.7 | 1.75 s | 33 ms |

`MIPS = f / CPI`; this is guest-time throughput at immediate-ready memory.
External SRAM/DDR and wait states will lower real MIPS.

## 7. Non-claims

- No fit, no fmax, no WNS, no bitstream, no board test, no PLL lock, no HDMI
  link, no real SD card, no monitor, no native OS boot.
- The 51 038 138C pack is **not** a 60K fit and **not** a routed result.
- The 62 727 60K unmapped number is **not** the same feature set as the 51 038
  mapped number; do not present their difference as a measured optimisation.
- The 214 542 no-ALU number is an **upper bound on a different feature set**,
  not a fit target.
- Block counts are mapping scopes, not additive components; the glue delta is a
  residual/estimate.
- DSP numbers are synthesis/pack results, not a board bitstream: `gowin_pack`
  cannot fuse GW5A DSP cells yet.
- ECP5-85F is block-level OOC, not Xilinx/ASIC; Gowin OOC is core-only, not a
  board top.
- Sky130 is **area only**, without timing/slack/fmax/placement/CTS; ABC without
  area recovery.
- Chip prices, MPW prices and transistor counts are estimates, not quotes or
  silicon measurements.
- Hybrid Verilator is a fast pre-screen; Icarus remains media sign-off.

## 9. Tang 138K clock profiles

### 9.0 Profile order

The current order for the full machine is **8.33 -> 16.67 -> 20 (PLL) ->
25/33 MHz**.  Only 8.33 and 16.67 are integer-stub profiles with no vendor IP;
20 and above need the Gowin PLLA.  The full-machine pre-route estimate is
9.09 MHz, so 8.33 MHz is the bring-up profile and 16.67/20/25/33 are timing
experiments.  No P&R closure is claimed for any of them.

| Order | Profile | SoC / pixel | PLL? | UART div | SD init half | Role |
|---:|---|---|---|---:|---:|---|
| 1 | `besm6_tang138k_full_8m33_top` | 8.333 / 25 MHz | no | 72 | 11 | first bring-up |
| 2 | `besm6_tang138k_full_16m67_top` | 16.667 / 25 MHz | no | 145 | 21 | intermediate timing step |
| 3 | `besm6_tang138k_full_20m_pll_top` | 20.000 / 25.175 MHz | **yes** | 174 | 25 | optional performance |
| 4 | 25/33 MHz | 25/33 / 25 MHz | PLL | 217 / 286 | 32 / 42 | legacy / further work |

**PLL-seam caveat:** without the generated Gowin PLLA wrapper (vendor IP, not
committed), `PLL_IMPL=1` holds the clocks low.  The 20 MHz profile cannot run
until that IP is generated and dropped into the seam.  The 16.667 MHz profile
does not depend on the PLL and is the next integer step after 8.33 MHz.

The 16.667 MHz synthesis recipe is
`fpga/tang138k/besm6_tang138k_full_16m67.ys`
(`chparam SOC_CLK_DIV=3, CLK_HZ=16666666`, `BESM6_NO_HOSTED_MATH=1`).  It is
not run here; do not start it while another full-machine P&R owns the shared
heavy-job lock.

## 8. План оптимизации полной машины с видео, клавиатурой и SD

**Дата: 2026-12-06. Статус: план, не отчёт о выполнении.**
План сохраняется в каноническом документе производительности, без создания
отдельного per-milestone документа. Измерения ниже взяты из существующих
документов проекта; в рамках составления плана новые тесты и P&R не запускались.

### 8.0. Текущий статус исполнения (2026-12-06)

- **Первый bitstream-кандидат:** `besm6_tang138k_full_8m33_top` — SoC 8.33 MHz,
  pixel 25 MHz, полный набор устройств; сборка math-off (`BESM6_NO_HOSTED_MATH`).
  Это **bring-up**, не цель производительности. На момент записи routed JSON и
  `.fs` ещё нет.
- **Точные 20 MHz** требуют vendor PLL: stub-делитель 50/N не даёт честные
  20 MHz (2.5 такта → короткий период всё равно 40 нс). PLL-профиль
  `20 MHz` (`IDIV=2, MDIV=32, ODIV=40`) добавлен как опция; без Gowin PLLA IP
  он не собирается.
- **20.31 / 21.37 MHz** в §1 — это **core-only OOC**, не полная машина.
  Для полной машины измеренной routed fmax пока нет; pre-route оценка 9.09 MHz.
- **RTC:** async-reset + ненулевой `DATE_INIT` не проходит Gowin `dfflegalize`;
  исправлено на synchronous reset + суженную BCD-арифметику.
- **LUT-аудит (ветка, не merged):** media comparator sharing, RTC BCD math,
  video counters/divider removal дают измеренные **−6 316 LUT1–4 / −4 704
  packed LUT4** относительно текущей ветки; ожидаемый packed margin ~76–77k
  вместо ~80.6k. Полный synth/P&R после этих правок ещё не завершён.
- **Ограничение evidence:** реального routed fmax/WNS/bitstream полной машины
  пока нет; все числа выше — measured mapping/pack или estimate, не hardware.

### 8.1. Целевая конфигурация

Для максимальной производительности полной машины основной профиль —
**Tang Mega 138K**, конвейерное ядро, оперативная память в BSRAM и SD как
внешняя память барабанов, дисков и лент.

**Главный принцип:** CPU, видео и SD не должны последовательно ждать друг
друга. Критерий оптимизации — время реальных заданий при включённой периферии,
а не только частота ядра.

| Подсистема | Целевая конфигурация |
|---|---|
| Плата | Tang 138K |
| Интеграционная цель SoC | `besm6_soc_complete_top` внутри board wrapper |
| CPU | `PIPE_CORE=1`, точная совместимость с эталоном |
| Оперативная память | 64K × 48 бит в BSRAM |
| Внешняя память | SD: барабаны, диски, ленты |
| Экран | Существующий текстовый режим 128×48; пиксельная графика — отдельное расширение |
| Ввод | PS/2-клавиатура; UART как резервный терминал |
| Видеоинтерфейс | VGA для первого запуска; HDMI — отдельный vendor-flow |
| Сервисы | Настоящие print/media; math — после устранения синтезных ограничений |
| Частота | Этап 1: 8.33 МГц bring-up (SoC) при 25 МГц pixel; затем 12.5/16.67 МГц и 20 МГц (PLL), затем 25/33 МГц — только после реального routed fmax и timing closure |

Если «память на SD» включает оперативную память, горячие код и данные должны
оставаться в BSRAM, а SD использоваться как backing store со страничным
обменом. Наличие paged MMU не означает готового автоматического swap:
политику подкачки ещё требуется реализовать и проверить.

Tang 60K остаётся отдельным компактным профилем: его ограничения не должны
определять архитектуру максимальной конфигурации.

### 8.2. Исходное состояние и границы доказательств

- **Verified, на соответствующих конфигурациях:** pipeline 13/13 exact;
  документированный CPI на `fpu-div-pack` — **2,9194**. Старые 2,776 относятся
  к pre-FPU-split baseline, см. [microarchitecture.md](microarchitecture.md).
- **Measured:** успешные P&R и bitstream урезанных 60K console-конфигураций,
  но не полной машины с экраном и всеми сервисами, см.
  [boards.md](boards.md) §5.
- **Measured, не fit:** для измерительного 138K-профиля с 64K и широким видео
  размещено **80 581 LUT4 и 213 BSRAM**. Маршрутизация оборвалась assertion
  инструмента; сборка без hosted math, см. §2.9 этого документа.
- **Реализовано в текущем RTL:** `besm6_media_sd_store` использует
  `besm6_sd_spi_stream`. Старый пункт §3 о трёх огромных секторных регистрах
  не следует повторять как ещё не выполненную задачу для этого backend.
  Legacy whole-sector wrapper остаётся отдельным путём.
- **Not claimed:** аппаратная работоспособность монитора, клавиатуры и
  реальной SD-карты; native MONSYS OS boot.

### 8.3. P0 — единый воспроизводимый baseline

**Цель:** сравнивать одинаковые наборы функций на одной ревизии RTL.

1. Зафиксировать commit, top, параметры, defines, версии инструментов и
   constraints.
2. Подготовить три сравнимых профиля:
   - **CORE:** ядро и память;
   - **MACHINE:** ядро, память, print/media, SD;
   - **INTERACTIVE:** тот же MACHINE плюс видео и клавиатура.
3. Для каждого записывать:
   - retired, cycles, CPI и время задания;
   - такты ожидания памяти, SD, FPU и вывода;
   - промахи SD-кэша, объём чтения и записи;
   - переполнения очередей;
   - LUT4, FF, BSRAM, DSP;
   - post-route setup/hold и критические пути.
4. Нагрузки: Dhrystone, `assem`, BEMSH, интенсивная печать,
   последовательное и случайное media I/O.

**Гейт:** таблица исходных результатов одной ревизии. Wall-clock симулятора
не смешивается со скоростью FPGA; block-level площади не складываются как
площадь полного дизайна.

### 8.4. P1 — работающая полная сборка

#### Инструменты и размещение

- Воспроизвести и локализовать assertion `create_passthrough_luts` в 138K P&R.
- Проверить совместимый набор Yosys/nextpnr/Apicula; при необходимости
  использовать Gowin EDA как альтернативный маршрут.
- Устранить несовместимости RAM-примитивов, включая документированную
  проблему `SDPX9B/RESETB` в debug-memory.
- Не считать `--timing-allow-fail` прохождением timing closure.

#### Тактирование

- Выделить CPU/SoC собственную частоту.
- Обеспечить видео стабильные 25,175 или 25,2 МГц независимо от CPU.
- SD оставить на делителе либо выделить домен только по результатам измерений.
- Проверить CDC, generated clocks и синхронное снятие reset в каждом домене.

#### Сервисы

- Перенести оставшуюся тяжёлую комбинационную арифметику `besm6_math` в
  последовательные или разделяемые вычислительные блоки.
- Сохранить битовую точность и явный `unsupported` для отключённых функций.
- Не выдавать `BESM6_EXTERNAL_SERVICES` за полную машину.

**Гейт:** маршрутизированный дизайн и bitstream выбранного профиля с
выполненными timing constraints. Физическая проверка платы — отдельный гейт.

### 8.5. P2 — сократить ожидания SD

Основные файлы: `sv/rtl/storage/besm6_sd_spi.sv`,
`sv/rtl/storage/besm6_media_sd_store.sv`.

**Приоритет:** уменьшить число обращений к карте, а не только поднять SPI clock.

#### Измерение интерфейса

- Посчитать такты на байт и межбайтовые паузы SPI FSM.
- Измерить чтение страницы, dirty eviction и busy после записи.
- Вывести параметры скорости SD до board top.
- Рассчитывать init clock не выше 400 кГц для каждой частоты SoC.
- Оценивать полезные МБ/с с учётом дополнительных состояний FSM, команд и
  ожиданий карты, а не только номинального делителя.

#### Кэш

Текущий backend хранит одну страницу:
**1024 слова = 6144 байта = 12 секторов SD**.

1. Сравнить одну и две страницы, прежде всего на чередовании двух областей.
2. Четыре/восемь страниц проверять только при дополнительном выигрыше.
3. Сохранить существующий посекторный dirty mask.
4. Сравнить простой replacement с разделением буферов чтения и записи.
5. Добавлять prefetch только при обнаружении последовательного доступа.

Размер кэша выбирать по времени заданий и совместному synthesis/P&R.

#### Длинные передачи

- Добавить CMD18, затем CMD25; сохранить CMD17/CMD24 как fallback.
- По возможности перекрывать передачу SD и обработку страницы вторым буфером.
- При полном перезаписывании страницы избегать предварительного чтения
  только при явном контракте полной записи.
- Убирать межбайтовые простои после проверки временных параметров интерфейса.

#### Сохранность данных

- Проверить переходы 48-битных слов через границы 512-байтных секторов.
- Не сбрасывать dirty до успешного завершения записи.
- Проверить flush перед передачей карты между loader и machine.
- Различать «принято в кэш» и «сохранено на карте»; определить безопасное
  завершение работы.

**Гейт:** снижение времени I/O-заданий без потери или перестановки данных,
включая timeout/error-сценарии.

Нативный 4-битный SD-интерфейс — поздний отдельный эксперимент. Сейчас его
нет; доступность DAT1/DAT2 на конкретной плате сначала требует проверки.

### 8.6. P3 — полезная производительность CPU

Критерий — время задания, приблизительно **CPI / f**, а не fmax отдельно.

1. Снять критические пути полного SoC. Не переносить результаты ECP5 OOC
   непосредственно на Tang.
2. Проверить hazard/forwarding, redirect/flush и fetch FIFO: они уже
   становились ограничителями после разделения FPU.
3. Сократить длинные комбинационные конусы, fanout и широкие mux.
4. Сравнить размеры fetch FIFO; не увеличивать очередь без измеренного эффекта.
5. Исследовать разделение instruction/data-портов BSRAM, если столкновения
   дают заметные простои. Сохранить корректность self-modifying code,
   арбитража и coherence с DMA/debug.
6. Сравнить LUT- и DSP-варианты FPU.

DSP-путь уже реализован как опция, но OSS bitstream-flow имеет
документированную блокировку GW5A DSP (§4). Сначала нужен рабочий vendor-flow
или исправление Apicula, затем решение о включении DSP.

После каждого изменения: lockstep, FPU-тесты, ISA sweep и 13/13 `.dub`.
Соблюдать level-handshake и запрет двойного completion; не менять
архитектурные результаты ради производительности.

**Projection, не измерение полной машины:** при неизменном CPI 2,9194
идеализированная скорость — **8,56 млн команд/с на 25 МГц** и
**11,30 млн команд/с на 33 МГц**. Ожидания SD и периферии в эти числа не входят.

**Гейт:** меньшее время заданий при прохождении функциональных проверок и
timing closure нового полного дизайна.

### 8.7. P4 — экран и клавиатура без лишних остановок CPU

#### Экран

- Оставить scanout и видеопамять независимыми от основной памяти CPU.
- Сохранить кольцевую прокрутку без копирования экрана.
- Обновлять debug/status ограниченной частотой.
- Проверить backpressure: переполнение символьной очереди не должно
  незаметно терять вывод.
- Сравнить одинаковое задание с видео и без него.

Если нужна пиксельная графика, выделить отдельный этап: например,
320×240, 4 bpp — **38 400 байт framebuffer (расчёт объёма)**. Проверить
бюджет полного дизайна и добавить line buffer. Полноцветный framebuffer и
DDR3 не включать в первый оптимизированный профиль: DDR3 backend пока заглушка.

#### Клавиатура

- Проверить весь путь «клавиша → очередь → guest-visible ввод», а не только
  отображение символа на TERM.
- Разделить горячие клавиши UI и ввод гостевой программы.
- Добавить FIFO событий и счётчик overflow.
- Проверить набор текста во время SD I/O, печати и смены страниц.
- Сохранить UART как резервный канал.

Для USB-клавиатуры нужен USB-host/активный мост либо клавиатура с поддержкой
PS/2. Пассивный переходник подходит не всем моделям. Реальные пины и
электрические уровни PS/2/VGA проверяются по плате; данный план не меняет
pinout, BOM или PCB.

**Гейт:** нет потерь ввода/вывода и неконтролируемых stalls; влияние видео
на время вычислительных заданий измерено.

### 8.8. Порядок приёмки

| Приоритет | Работа | Условие принятия |
|---|---|---|
| P0 | Baseline и счётчики | Воспроизводимые результаты одной конфигурации |
| P1 | Полный synthesis/P&R, clocks/CDC, сервисы | Bitstream и timing closure |
| P2 | SD-кэш и эффективные передачи | Быстрее реальные I/O-задания, данные exact |
| P3 | CPU/FPU и повышение частоты | Меньше время заданий, все проверки проходят |
| P4 | Видео и guest keyboard input | Нет потерь ввода/вывода и неконтролируемых stalls |
| P5 | Аппаратная проверка | Монитор, клавиатура, несколько SD-карт, длительная нагрузка |

Для финального результата сохранять конфигурацию сборки, версии инструментов,
post-route отчёты, SHA-256 bitstream и результаты аппаратных прогонов.
Generated reports и большие артефакты не коммитить вопреки правилам проекта.

**Итоговый приоритет:** воспроизводимая полная Tang 138K-машина → сокращение
SD-промахов и простоев → ускорение CPU по критическим путям полного дизайна.
Native MONSYS OS boot не включается в этот план и не становится доказанным
в результате hosted-регрессий.

## Sources merged

- `docs/area-breakdown.md` — measured area, 60K deficit, block inventory and
  P0–P5 backlog.
- `docs/flow-optimization.md` — `share`/ABC9 experiments and the recommended
  60K mapper flow.
- `docs/fpu-dsp.md` — DSP FPU area report, correctness evidence and the
  `gowin_pack` fuse blocker.
- `docs/print-media-synth.md` — print/media synthesis blocker, before areas,
  build options and the print-only subset.
- `docs/chip-economics.md` — board choices, ASIC/MPW, transistor budget, MIPS
  table.
