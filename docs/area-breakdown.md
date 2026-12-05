# Area breakdown and 60K optimization backlog

**Date: 2026-12-05. Base: `90eb26f`.** This is a docs/analysis result, not an
RTL change. It uses existing mapping and P&R logs; **no new synthesis was run**
(host RAM is shared with a running 138C P&R).

> **Bottom line.** The only *measured* 60K deficit is on the earlier **unmapped**
> P&R: **62,727 LUT4 vs 59,904 available = +2,823 LUT4 (+4.71 %)**. The
> **mapped** 60K P&R has not been run. The in-progress 138C mapped P&R has
> completed packing (51,038 LUT4) and is still routing, so there is no routed
> report and no fmax. Nothing here is a fit, bitstream, timing or board claim.

All figures are one of:

- **measured** — printed by a tool for the named scope;
- **estimate** — arithmetic or a residual, not a tool count;
- **not claimed** — no evidence yet.

---

## 1. Inputs, feature sets, and units

### 1.1 Provenance

| Input | What it is | Class |
|---|---|---|
| `%TEMP%\opencode\tang-fit\console_svc_mapped.log` | mapped `synth_gowin` of `besm6_tang60k_console_top`, `BESM6_EXTERNAL_SERVICES=1`, `VIDEO_ENABLE=0` | measured mapping |
| `%TEMP%\opencode\tang-fit\console_alu_nosvc.log` | unmapped ALU-flow synth, `BESM6_NO_HOSTED_MATH=1`, `VIDEO_ENABLE=0` | measured mapping |
| `%TEMP%\opencode\tang-fit\console_nolu.log` | no-ALU flow, **default services** (math/print/media present) | measured **upper bound**, not a fit number |
| `fpga/tang138k/logs/pnr-Full-20261205-100620/console_svc_mapped-pnr-b0.8-s1.log` | 138C mapped P&R, pack-stage utilization; routing still in progress | measured pack / routed result pending |
| `fpga/tang138k/logs/pnr-Full-20261205-100603/...` | aborted SDC (unsupported `create_generated_clock`) | not a result |
| earlier 60K unmapped P&R | 62,727 LUT4 / 15,002 ALU / 18,492 DFF / 99 BSRAM; the report JSON is not retained in the current `%TEMP%` log set | measured (supplied) |
| `docs/status.md` §6, `docs/fpga-profiles.md` §7, `docs/tang-video-ui.md` §Resource accounting | block mapping counts and scope rules | measured mapping |

The 138C P&R log is **not** a routed report. Its utilization block is from
packing; at the time of writing `nextpnr-himbaechel` was still routing
(252,230 arcs). Do not read a fit or fmax from it.

### 1.2 Feature sets are not the same — this is the main caveat

| Run | Defines / parameters | Video | Math | Print/media | Services note |
|---|---|---:|---:|---:|---|
| `console_svc_mapped` (mapped) | `BESM6_EXTERNAL_SERVICES=1` | off (`VIDEO_ENABLE=0`) | tied off | tied off | area/release datapath + SD store only |
| `console_alu_nosvc` (unmapped) | `BESM6_NO_HOSTED_MATH=1` | off | tied off | **present** | console with print/media |
| `console_nolu` (no-ALU) | no service define | off | present | present | default services; different feature set again |
| `besm6_tang60k_console_top` | `PIPE_CORE=1`, `MEM_PROFILE=0`, `DRUM_ON_SD=1`, `SD_MENU=0` | off | — | — | bring-up top; video pins intentionally unconnected |

Consequences:

- **62,727 and 51,038 are not a like-for-like pair.** The mapped run removes
  `besm6_print` and `besm6_media` by define; the unmapped run keeps them. The
  observed 1,635 LUT1–4 cell and 8,931 ALU-cell differences between those two
  syntheses are therefore **not** a pure flow saving. Only a mapped
  `NO_HOSTED_MATH` run can close that comparison.
- The 60K deficit figure above is for the **print/media-on, math-off, video-off**
  console. It is not a deficit for the full machine with video.
- `BESM6_EXTERNAL_SERVICES` is a *feature removal*, not a free area trick. It
  makes `*50..*56` and print/media service calls trap.

### 1.3 Units

Two different LUT counts appear and must not be mixed:

- **LUT1–4 cells**: Yosys `stat` count after `synth_gowin` mapping, before
  nextpnr packs small LUTs. The full mapped no-service design is
  **46,090 LUT1–4 cells**.
- **LUT4 tiles**: nextpnr's physical `LUT4` utilization after packing. The same
  design packed to **51,038 LUT4** on 138C. A LUT1/LUT2/LUT3 cell still
  occupies a LUT4 tile; ALU cells are counted in a separate `ALU` bucket.

The 60K budget is in **LUT4 tiles**: 59,904. Block mapping tables are mostly in
LUT1–4 cells. Comparisons below say which unit is used.

---

## 2. Budgets and measured blocks

### 2.1 Device budgets

| Device | LUT4 | ALU | DFF | BSRAM |
|---|---:|---:|---:|---:|
| GW5AT-60B | **59,904** | **44,928** | 59,904 | **118** |
| GW5AST-138C | **138,240** | **103,680** | 138,240 | **340** |

LUT4/ALU/BSRAM budgets are the values named in the task and in
`docs/pnr-flow.md`; DFF capacity is the nextpnr availability printed by the
same flow (`59,904` on 60K, `138,240` on 138C).

### 2.2 Full-design runs vs budget

| Run | LUT count | Unit | ALU | DFF | BSRAM | % 60K | % 138K | Class |
|---|---:|---|---:|---:|---:|---:|---:|---|
| Earlier **unmapped** 60K P&R | **62,727** | LUT4 tiles | 15,002 | 18,492 | 99 | **104.7 %** | 45.4 % | measured P&R (report not retained) |
| 138C **mapped** pack | **51,038** | LUT4 tiles | 4,948 | 18,458 | 99 | 85.2 % | 36.9 % | measured at pack; routing in progress |
| Mapped no-service synth | **46,090** | LUT1–4 cells | 4,690 | 18,458 | 99 | 76.9 % | 33.3 % | measured mapping |
| No-ALU upper bound | 214,542 | LUT4 cells, no ALU | 0 | 23,610 | 3 SPX9 | 358.1 % | 155.2 % | **upper bound, not a fit number** |

Notes:

- The 46,090 row is LUT1–4 cells (276 LUT1 + 5,674 LUT2 + 18,824 LUT3 +
  21,316 LUT4). Its ALU/DFF/BSRAM counts are from the same stat.
- The 51,038 row is LUT4 tiles after packing; the fact that 46,090 + 4,948
  equals 51,038 is a coincidence of this run, not a conversion rule.
- The 214,542 no-ALU row expands arithmetic into LUTs and uses **default
  services** (math/print/media), not the no-service feature set. It is only an
  upper bound on what a no-ALU flow could cost; it is not a fit number and not a
  configuration anyone would ship.

### 2.3 Block inventory (not additive)

These are separate scopes of the same design. They are **not** components to sum.

| Scope | LUT1–4 cells | LUT4 cells | ALU | DFF | BSRAM | % 60K by LUT1–4 | Class |
|---|---:|---:|---:|---:|---:|---:|---|
| `besm6_core_pipe_ooc` (core only) | 22,809 | 24,967 | 3,259 / 3,504 | 4,484 | 0 | 38.1 % | measured OOC P&R |
| `besm6_media_sd_store` (SD store + `besm6_sd_spi` + sector buffers) | 19,481 | 10,907 | 249 | 12,740 | 3 SPX9 | 32.5 % | measured mapping |
| `besm6_tang_video_ui`, compact | 4,774 | — | 1,326 | 2,705 | 5 DPX9B | 8.0 % | measured mapping |
| `besm6_video_text`, compact | 3,849 | — | — | 760 | 5 DPX9B | 6.4 % | measured mapping |
| `besm6_tang_video_ui`, full | 5,994 | — | 1,664 | 3,034 | 9 DPX9B | 10.0 % | measured mapping |
| `besm6_video_text`, full | 5,312 | — | — | 1,094 | 11 (3 DPX9B + 8 SDPX9B) | 8.9 % | measured mapping |

The `besm6_sd_spi` subset is **inside** the SD-store row: a separate
module-level mapping reports **9,551 LUTs / 8,393 FF / 0 BSRAM**, which is about
half of the SD store's LUT count and two thirds of its DFF. That 9,551 figure is
not LUT4 and must not be added to the 19,481.

### 2.4 Scope rules (do not double-count)

1. **Core-only** is `besm6_core_pipe` in an OOC harness. It excludes the SoC,
   MMU, bus, boot, UART, media, video and SD store. Its DFF count includes
   **1,460 harness registers** (1,396 output-capture bits + 64-bit LFSR), so the
   in-SoC core is about **3,024 DFF**, not 4,484.
2. **SD store** already contains `besm6_sd_spi`. Do **not** add the 9,551-LUT
   `besm6_sd_spi` row to the 19,481-LUT SD-store row.
3. **Video/UI integration** already contains a video core. Do **not** add
   `besm6_video_text` to `besm6_tang_video_ui`; 4,774 + 3,849 and 5,994 + 5,312
   are meaningless. Compact and full are alternatives, not components.
4. The **mapped no-service run has no video and no math/print/media**. Do not add
   the video rows to it as if they were measured in the same netlist; that is an
   arithmetic scenario only (shown explicitly in §5.5).

---

## 3. The 60K deficit

### 3.1 Arithmetic

| Item | Value |
|---|---:|
| 60K LUT4 budget | 59,904 |
| Earlier unmapped 60K P&R LUT4 | 62,727 |
| **Deficit** | **2,823 LUT4** |
| **Deficit as % of budget** | **4.71 %** |

The other 60K buckets are not the constraint on this run:

| Bucket | Used / 60K | % | Headroom |
|---|---:|---:|---:|
| ALU | 15,002 / 44,928 | 33.4 % | 29,926 |
| DFF | 18,492 / 59,904 | 30.9 % | 41,412 |
| BSRAM | 99 / 118 | 83.9 % | 19 |

On 138K the same unmapped run is 62,727 / 138,240 = 45.4 % LUT4, 14.5 % ALU,
13.4 % DFF, 29.1 % BSRAM. The 138K is not area-constrained for this build.

### 3.2 What the mapped 138C pack says — and does not say

The mapped no-service design packs to **51,038 LUT4 = 85.2 % of the 60K
budget**, with 8,866 LUT4 of arithmetic headroom. That is encouraging, but it is
**not** a 60K fit claim:

- It is a **138C** pack, not a 60K pack.
- It is **pack only**; routing was still running and there is no routed
  utilization or fmax. No `*-report-*.json` exists yet; the harness writes it
  after routing.
- It is the **no-service** feature set: print/media are tied off. The 60K
  deficit number (62,727) is the print/media-on build. The 11,689-LUT4 gap
  between 62,727 and 51,038 is therefore **not** a measured flow win.

### 3.3 BSRAM is tight but separate

The mapped design uses 99 BSRAM: 96 `SP` for 32K main + 3 `SPX9` for the SD page
cache. That is **no video**. The measured block arithmetic for a video build is:

| Configuration | Main 32K | Video | SD page cache | Total / 118 | Free |
|---|---:|---:|---:|---:|---:|
| Compact video | 96 | 5 | 3 | **104** | 14 |
| Full video | 96 | 11 | 3 | **110** | 8 |

That is **estimate (budget arithmetic)**, not a fit. It does not model BSRAM
column placement, the rest of the logic, I/O or timing. The 60K is already at
83.9 % BSRAM without video; adding video leaves only 8–14 blocks.

### 3.4 The no-ALU number is an upper bound

`console_nolu.log` reports 214,542 LUT4 (773,510 LUT1–4 cells), 23,610 DFF and
3 SPX9. It is the no-ALU flow on the **default-services** build. It is useful
only to show that letting ABC map all arithmetic to LUT4 is not a viable area
path. **It is not a fit number, not the same feature set, and not a target.**

---

## 4. SoC glue / unaccounted delta (estimate)

This section uses the **mapped no-service** stat: 46,090 LUT1–4 cells, 18,458
DFF. Its feature set has core + MMU/bus/boot/UART/peripherals + SD store, with
no video, math, print or media.

### 4.1 LUT delta

| Component | LUT1–4 cells | Share of 46,090 |
|---|---:|---:|
| Core (`besm6_core_pipe` synth scope, includes OOC harness) | 22,809 | 49.5 % |
| SD store (incl. `besm6_sd_spi`) | 19,481 | 42.3 % |
| **SoC glue / unaccounted (residual)** | **3,800** | **8.2 %** |

Arithmetic: `46,090 − 22,809 − 19,481 = 3,800`.

This is an **estimate**, because the core and SD numbers come from separate
synthesis scopes and cross-module optimisation can move logic between them. It
is nevertheless a useful bound: the MMU/bus/boot/UART/clock/reset/top glue is
about **3.8k LUT1–4 cells**, not the source of a 2.8k deficit by itself.

A packed cross-check gives the same order: `51,038 − 24,967 (core LUT4) −
19,481 (SD LUT cells used as a tile proxy) = 6,590 LUT4`. This is a **mixed-basis
estimate**, not a second count; the SD tile count in the full design is not
separately known and the core OOC includes harness logic.

### 4.2 DFF delta

| Component | DFF | Share of 18,458 |
|---|---:|---:|
| SD store (measured) | 12,740 | 69.0 % |
| Core in SoC (derived: 4,484 OOC − 1,460 harness) | 3,024 | 16.4 % |
| **SoC glue (residual)** | **2,694** | **14.6 %** |

Arithmetic: `18,458 − 12,740 − 3,024 = 2,694`.

The 1,460 harness registers are 1,396 `cap_*` output-capture bits plus the
64-bit LFSR in `synth/ecp5/besm6_core_pipe_ooc.sv`. The core and glue split is a
**derived estimate**; the SD figure and the total are measured.

The important measured fact is the share: **SD store alone is 69 % of all DFF in
the no-service SoC.**

### 4.3 Interpretation

- The big three in this build are core (≈49.5 % LUT, ≈16.4 % DFF), SD store
  (≈42.3 % LUT, 69 % DFF) and glue (≈8.2 % LUT, ≈14.6 % DFF).
- Video is absent, so any video discussion is a separate scenario, not part of
  this delta.
- Print/media are absent from this stat. They are present in the 62,727
  unmapped build, but no isolated mapped count exists.
- The deficit is **not** explained by an untracked glue monster. If the mapped
  60K build still exceeds 59,904, the likely causes are (a) print/media added
  back and (b) the SD sector buffers, not MMU/bus/boot.

---

## 5. Top LUT/DFF consumers and why

### 5.1 Measured and derived shares in the no-service mapped build

| Consumer | LUT1–4 | Share LUT | DFF | Share DFF | Why it is large |
|---|---:|---:|---:|---:|---|
| SD store | 19,481 | 42.3 % | 12,740 | 69.0 % | three 4096-bit sector arrays + byte-lane muxing + page-cache pack/unpack |
| Core (CPU + FPU) | 22,809 | 49.5 % | 3,024 (derived) | 16.4 % | 48-bit datapath, FPU, fetch FIFO, hazard/forwarding; FPU is the largest sub-block |
| SoC glue (MMU/bus/boot/UART/periph) | 3,800 (estimate) | 8.2 % | 2,694 (estimate) | 14.6 % | two MMUs, bus muxing, boot ROM/copy, UART, timer, reset/clock |
| Print/media | not in this build | — | — | — | tied off by `BESM6_EXTERNAL_SERVICES`; present in the 62,727 unmapped build |
| Video | not in this build | — | — | — | `VIDEO_ENABLE=0`; separate compact/full measurements below |

### 5.2 SD sector buffers

The SD store is the single biggest DFF consumer and the second biggest LUT
consumer:

- `besm6_sd_spi` has `rd_buf[4095:0]` and `wr_buf[4095:0]` — **8,192 FF** — and
  maps to **9,551 LUTs / 8,393 FF / 0 BSRAM** on its own.
- `besm6_media_sd_store` has `work_buf_q[4095:0]` — another **4,096 FF** — plus
  the 1024×48 page cache (3 SPX9) and byte-lane pack/unpack logic.
- The three arrays are **12,288 FF = 96.5 % of the SD store's 12,740 DFF** and
  **66.6 % of the whole no-service SoC's 18,458 DFF**.
- The full SD store maps to 19,481 LUT1–4 cells, 249 ALU, 2,557
  `MUX2_LUT5..8` wide muxes and 3 SPX9. The wide mux count is a direct symptom
  of the 4096-bit register arrays and byte selection.

### 5.3 Core / FPU

- Core-only OOC: **24,967 LUT4, 3,504 ALU, 4,484 DFF, 0 BSRAM** on GW5AT-60B
  (41.7 % of the 60K LUT4 budget).
- The core synth stat is 22,809 LUT1–4 cells + 3,259 ALU; the difference is
  packing, not a different core.
- The FPU is the largest core sub-block by generic cell count:
  `besm6_fpu_unit` = **59,821 cells / 633 FF**, versus `besm6_core_pipe` =
  76,212 cells — **78.5 %** of the generic core. This is a generic-cell ratio,
  not a LUT4 count; the FPU's mapped LUT4 share is not separately measured.
- The FPU has already had one area pass: `docs/roadmap.md` records
  **90,176 → 59,840 generic cells (−33.6 %)** from merging `fpu_add` calls.
- The mapped packed design uses **0 DSP**: the 138C pack report shows
  `MULT12X12 0/596`, `MULTALU27X18 0/298`, `MULTADDALU12X12 0/298`. The FPU
  multiplier is still LUT logic.

### 5.4 MMU / bus / boot / print / media

- MMU/bus/boot/UART/peripherals are inside the 3,800-cell glue residual. They
  are real but bounded: about 8 % of the mapped LUT cells and 13 % of DFF.
- `besm6_print` and `besm6_media` are not in the mapped no-service stat. The
  only nearby measurement is the comparison between the print/media-on
  unmapped synth (47,725 LUT1–4, 13,621 ALU) and the print/media-off mapped
  synth (46,090 LUT1–4, 4,690 ALU). The 1,635-cell / 8,931-ALU difference is
  **confounded by the flow change** and is not a print/media area number.
- `besm6_math` (the 192-bit hosted CORDIC) is the stated `alumacc` bottleneck in
  `BESM6_NO_HOSTED_MATH`; the 60K console **synthesis** already sets that define
  (the source top itself does not).

### 5.5 Video

Video is **not** in either the 46,090-cell mapped stat or the 62,727 P&R; the
console top sets `VIDEO_ENABLE=0`. Separate measurements:

| Video scope | LUT1–4 | ALU | DFF | BSRAM |
|---|---:|---:|---:|---:|
| `besm6_tang_video_ui`, compact | 4,774 | 1,326 | 2,705 | 5 |
| `besm6_tang_video_ui`, full | 5,994 | 1,664 | 3,034 | 9 |
| `besm6_video_text`, compact | 3,849 | — | 760 | 5 |
| `besm6_video_text`, full | 5,312 | — | 1,094 | 11 |

Compact-vs-full saving: **1,220 LUT / 329 DFF / 4 BSRAM** (integration) or
**1,463 LUT / 334 DFF / 6 BSRAM** (core). Use one scope, never both.

If compact video were added to the mapped no-service build, the arithmetic
scenario is `51,038 + 4,774 = 55,812 LUT4 (93.2 % of 60K)`, `18,458 + 2,705 =
21,163 DFF (35.3 %)`, `99 + 5 = 104 BSRAM (88.1 %)`. This is **scenario
arithmetic, not a fit**; the blocks were not synthesised together. On the
unmapped 62,727 build the same addition is 67,501 LUT4 = 112.7 % — over budget.

---

## 6. Prioritized backlog

Savings are **estimates**, not measured results. They are not additive: several
touch the same logic, and only a fresh synth/P&R of the same feature set can
confirm any of them. The 2,823-LUT4 measured deficit is the target to beat.

### P0 — Measure the right thing first (no RTL, highest information value)

**Change:** run the mapped ALU pass sequence from `console_svc_mapped.ys`
(`alumacc` + `abc -lut 4`) but with the **same feature set as the 62,727 run**
(`BESM6_NO_HOSTED_MATH=1` instead of `BESM6_EXTERNAL_SERVICES=1`, print/media
on, video off), then P&R it on **GW5AT-60B**. Keep the existing 138C run going,
but do not compare it to 62,727.

**Why:** the mapped no-service number (51,038) drops print/media. The unmapped
number (62,727) keeps them. Until the same feature set is mapped, the 4.7 %
deficit may be a flow artefact, an RTL-area problem, or both. The observed
unmapped→mapped LUT4 delta is **11,689** (18.6 %), so this measurement can
change the conclusion more than any single RTL edit.

**Expected saving:** unknown until measured. Do not book a saving.

**Gate:** record 60K LUT4/ALU/DFF/BSRAM and whether routing completes. A mapped
60K result **below 59,904** would remove the measured deficit; **above** it
keeps the RTL backlog live.

### P1 — SD 4096-bit buffers → stream/share (largest RTL lever)

**Concrete changes:**

1. `sv/rtl/besm6_media_sd_store.sv`
   - Remove `work_buf_q[4095:0]`. Stream the incoming `sd_rd_data` bytes directly
     into `page_buf` as the sector arrives; for write-back, read `page_buf` words
     and present bytes directly to the SD write beat.
   - If the SD engine needs a contiguous beat, use **one 512×8 BSRAM** staging
     buffer (1 BSRAM) with a byte counter, not 4,096 FFs.
   - Replace the dynamic part-select `work_buf_q[wb_byte_q*8 +: 8]` with a
     registered byte lane or a RAM write port.
2. `sv/rtl/besm6_sd_spi.sv`
   - Collapse `rd_buf[4095:0]` and `wr_buf[4095:0]` into one shared 512×8 BSRAM
     (or a byte-wide shift path). The SPI engine is byte-serial; it does not need
     a full sector in flip-flops.
   - Keep the CMD17/CMD24 block transfer semantics and the existing timeouts.

**Expected saving (estimate):** **5,000–9,000 LUT4** and **8,000–12,000 DFF**.
Hard ceiling on DFF is 12,288 (three 4096-bit arrays). BSRAM cost: **+1–3
blocks**; the no-video 60K has 19 free, and even the compact-video budget
(104/118) has 14 free.

**Why it is plausible:** 12,288 FF is 66.6 % of the SoC DFF, and the 2,557 wide
muxes in the SD store are exactly the kind of logic that disappears when a
register array becomes a RAM/stream.

**Validation:** existing `tests/test_besm6_media_sd_store.py` (sector read,
write-back, page cache), `tests/test_besm6_media.py`, `test_besm6_media_router.py`;
add a 4096-bit beat test that checks byte order and the 6-byte/word packing.
This is a host/media path; it should not change the 13/13 hosted `.dub` gate,
but run it anyway.

**Risk:** the sector latency changes; the SD SPI byte engine, not the buffer, is
the throughput limit. Confirm no read-after-write hazard in the page cache.

### P2 — FPU multiplier → DSP

**Concrete change:** in `sv/rtl/besm6_fpu_unit.sv` (and the `besm6_fpu.sv`
helper path), add a build-time `FPU_DSP=1` variant that maps the 48×48 mantissa
multiply to Gowin DSP. Use a small primitive wrapper (`MULTALU27X18` /
`MULT12X12`) or `(* multstyle = "dsp" *)` on the multiply, decomposed into
12×12/27×18 partial products as needed. Keep the default LUT path for
portability and for exact comparison.

**Expected saving (estimate):** **1,500–3,500 LUT4**, **0 BSRAM**, **2–6 DSP**.
The 60K has 596 `MULT12X12` and 298 `MULTALU27X18`; DSP is not the constraint.
The packed design currently uses **0 DSP**, so this is unexploited.

**Why it is plausible:** the FPU is 78.5 % of the generic core, and a 48×48
LUT multiplier is a multi-thousand-LUT structure. Moving even the mantissa
multiply to hard DSP should remove a meaningful part of the core's 24,967 LUT4.

**Validation:** `test_besm6_fpu_unit` (21 opcodes / 7,844 checks),
`FPU_UNIT_TB`, retimed lockstep 41–49, `ISA_SWEEP 80/80`, and 13/13 hosted
`.dub`. FPU results must be bit-identical (rounding/truncation/SAT).

**Risk:** DSP inference from plain `*` may not happen; a primitive wrapper may
add a pipeline register and change latency/CPI. Treat it as an experiment until
the exactness gate passes.

### P3 — Gate debug/optional logic; keep compact video mandatory

**Concrete changes:**

- If a video build is required, make `VIDEO_COMPACT=1` mandatory on 60K. The
  measured compact-vs-full saving is **1,220 LUT / 329 DFF / 4 BSRAM**
  (integration) or **1,463 / 334 / 6** (core); do not quote both.
- Gate the DEBUG page, the 64-bit retired/cycle counters and the 680-bit
  status/debug CDC bundle behind a `VIDEO_DEBUG=0`/release define. The bundle
  alone is 680 source bits plus destination capture; expect **0.7–1.4k DFF** and
  **0.3–1.0k LUT4** (estimate).
- Keep `BESM6_EXTERNAL_SERVICES` as an explicit **compute-only** option, not as
  a way to claim the console fits. It removes print/media and makes those
  services trap. The observed print/media-on vs -off syntheses differ by 1,635
  LUT1–4 cells and 8,931 ALU cells, but the flows differ; do not book that as a
  measured saving.

**Expected saving (estimate):** **0.5–2.0k LUT4** and **0.7–1.4k DFF** for
debug gating, plus the compact-video delta if a full-video build was planned.

**Feature cost:** debug page/counters disappear; compute-only builds lose
print/media. Both must be named in the profile.

### P4 — `share` / `abc9` flow experiment

**Concrete change:** add a second synthesis recipe (do not replace the working
one) that runs `share -aggressive` after `opt`/before `techmap`, and tries
`abc9 -lut 4 -dff` with the Gowin delay model (or `abc9 -lut 4` without the
delay model as a first step). Keep `abc -lut 4` as the fallback. Run it on the
same feature set as P0.

**Expected saving (estimate):** **0.5–2.0k LUT4** (1–4 %). `abc9` may do better
on the arithmetic cones, but the docs already record a full-SoC `share` stack
overflow / multi-hour risk. Measure runtime and RAM before adopting.

**Why it is worth trying:** the current `console_svc_mapped.ys` uses
`abc -lut 4`, no `share`; `memory_share` is not the same optimisation. The
no-share log exists but there is no measured same-feature-set delta.

### P5 — Freeze a 60K-min profile (packaging, not a new saving)

The current `besm6_tang60k_console_top` is already close to the minimum:
32K, `PIPE_CORE=1`, `DRUM_ON_SD=1`, `VIDEO_ENABLE=0`, `SD_MENU=0`, math removed
by the board build define, no DDR3, no drum BSRAM. **That is the baseline, not a
new area saving.**

If a video build is required, define `BESM6_60K_MIN` as:

- 32K main, compact video, `VIDEO_DEBUG=0`, no HDMI/TMDS PHY, no FAT loader in
  the same image (loader as a separate boot stage), no paged MMU, no DDR3, no
  drum BSRAM, SD store with the P1 streaming buffers.

The only measured feature-removal saving available is compact-vs-full video
(above). Do not invent an 8–15k number: the console baseline already removed
video and math. The remaining lever is P1/P2/P4.

### 6.1 Savings are not additive

P1 and P2 touch different blocks but share the same 60K budget; P4 optimises
whatever RTL remains; P3 removes features. Do not sum the ranges. The only
acceptable summary is:

> The measured deficit is 2,823 LUT4 (4.71 %). P1 alone is estimated at
> 5,000–9,000 LUT4, which would close it with margin **if measured**, but that
> is an estimate on a different feature set until P0 is done.

---

## 7. Measured vs estimate vs not claimed

| Item | Value | Class | Note |
|---|---|---|---|
| 60K LUT4 / ALU / BSRAM budget | 59,904 / 44,928 / 118 | measured device capacity | DFF 59,904 |
| 138K LUT4 / ALU / BSRAM budget | 138,240 / 103,680 / 340 | measured device capacity | DFF 138,240 |
| Unmapped 60K P&R | 62,727 LUT4 / 15,002 ALU / 18,492 DFF / 99 BSRAM | **measured** | earlier run; report JSON not in current logs |
| Unmapped 60K deficit | **+2,823 LUT4 = +4.71 %** | **measured arithmetic** | 62,727 − 59,904 |
| 138C mapped pack | 51,038 LUT4 / 4,948 ALU / 18,458 DFF / 99 BSRAM | **measured at pack** | routing in progress; no fmax |
| Mapped no-service synth | 46,090 LUT1–4 / 4,690 ALU / 18,458 DFF / 99 BSRAM | **measured mapping** | LUT4 cells 21,316; no video/math/print/media |
| Core-only OOC | 24,967 LUT4 / 3,504 ALU / 4,484 DFF / 0 BSRAM | **measured** | includes 1,460 harness registers |
| SD store | 10,907 LUT4 (19,481 LUT1–4) / 249 ALU / 12,740 DFF / 3 SPX9 | **measured mapping** | includes `besm6_sd_spi` |
| `besm6_sd_spi` subset | 9,551 LUTs / 8,393 FF / 0 BSRAM | **measured module mapping** | not LUT4; do not add to SD store |
| Video/UI compact | 4,774 LUT / 1,326 ALU / 2,705 DFF / 5 DPX9B | **measured mapping** | alternate scope |
| Video/UI full | 5,994 LUT / 1,664 ALU / 3,034 DFF / 9 DPX9B | **measured mapping** | alternate scope |
| Text video core compact / full | 3,849 / 5,312 LUT; 760 / 1,094 DFF; 5 / 11 BSRAM | **measured mapping** | alternate scope |
| 60K BSRAM budget with video | 104/118 compact, 110/118 full | **estimate** | arithmetic, not a fit |
| SoC glue LUT delta | 3,800 LUT1–4 (8.2 %) | **estimate** | residual of mapped stat |
| SoC glue DFF delta | 2,694 DFF (14.6 %) | **estimate** | residual after SD + derived core |
| Core in-SoC DFF | 3,024 (4,484 OOC − 1,460 harness) | **estimate** | derived |
| Mapped 60K projection | 51,038 / 59,904 = 85.2 % | **not measured** | 60K mapped P&R not run |
| 51,038 + compact video | 55,812 LUT4 = 93.2 %, 104/118 BSRAM | **estimate (scenario)** | not a co-synthesised netlist |
| P1 SD streaming saving | 5,000–9,000 LUT4; 8,000–12,000 DFF | **estimate** | not measured |
| P2 FPU DSP saving | 1,500–3,500 LUT4; 2–6 DSP | **estimate** | not measured |
| P3 debug gating saving | 0.5–2.0k LUT4; 0.7–1.4k DFF | **estimate** | not measured |
| P4 `share`/`abc9` saving | 0.5–2.0k LUT4 | **estimate** | not measured; runtime risk |
| No-ALU upper bound | 214,542 LUT4 / 773,510 LUT1–4 / 23,610 DFF | **upper bound** | not a fit; default services |
| Full-SoC 60K/138K fit, fmax, bitstream, board | — | **not claimed** | no routed 60K result; no board |
| 25/33 MHz board clock, HDMI, monitor, real SD | — | **not claimed** | no hardware |

---

## 8. What would change the conclusion

1. **P0 result below 59,904 LUT4** on the same print/media-on feature set: the
   4.7 % deficit was a flow artefact; the RTL backlog becomes optional.
2. **P0 result above 59,904**: the deficit is real for the console; P1 (SD
   streaming) is the first RTL lever, then P2/P4.
3. **A measured P1 saving ≥ 2,823 LUT4** closes the current measured deficit.
   The estimate says it should, but only the measured synth/P&R counts.
4. **A video build**: add compact video only with the 104/118 BSRAM arithmetic
   and a fresh co-synthesis; the current mapped stat has no video.

---

## 9. Non-claims

- No fit, no fmax, no WNS, no bitstream, no board test, no PLL lock, no HDMI
  link, no real SD card, no monitor, no native OS boot.
- The 51,038 138C pack is **not** a 60K fit and **not** a routed result.
- The 62,727 60K unmapped number is **not** the same feature set as the 51,038
  mapped number; do not present their difference as a measured optimisation.
- The 214,542 no-ALU number is an **upper bound on a different feature set**,
  not a fit target.
- Block counts are mapping scopes, not additive components. The glue delta is a
  residual/estimate.

## 10. Reproduction pointers

```text
%TEMP%\opencode\tang-fit\console_svc_mapped.log
%TEMP%\opencode\tang-fit\console_alu_nosvc.log
%TEMP%\opencode\tang-fit\console_nolu.log
%TEMP%\opencode\tang-fit\console_svc_mapped.ys
%TEMP%\opencode\tang-fit\console_alu_noflat.ys
fpga/tang138k/logs/pnr-Full-20261205-100620/console_svc_mapped-pnr-b0.8-s1.log
```

The `%TEMP%` logs are ephemeral and not committed. The 138C P&R directory is
git-ignored. The 60K unmapped P&R report JSON was not retained in this log set;
the 62,727 figure is the supplied measurement and should be re-captured with the
same JSON/feature set before it is used as a formal gate.

Related documents: [`status.md`](status.md),
[`fpga-profiles.md`](fpga-profiles.md),
[`tang-video-ui.md`](tang-video-ui.md),
[`pnr-flow.md`](pnr-flow.md),
[`video-text.md`](video-text.md),
[`roadmap.md`](roadmap.md).
