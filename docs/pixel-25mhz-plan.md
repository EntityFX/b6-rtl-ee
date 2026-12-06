# Pixel 25 MHz plan (if the page-RAM build still misses)

Source evidence: routed report
`fpga/tang138k/logs/138k-8m33-sdc/pnr-20261206-173737/besm6_tang138k_full_meas_8m33_x0-report-b0.5-s1.json`
(nextpnr 0.11.1, seed 1, beta 0.5).  This report predates the status-bar and
DEBUG/MENU page pre-renders.  It is **evidence for the pre-render path**, not a
claim about the current build.

> **Status: rank 1 (formatter split) is implemented** in `opt/138k-timing`
> (`a9f9237`).  It removes the measured 64-bit RET/CYC shift from the per-cell
> formatter and splits the CPI divider into two registered 32-bit phases; the
> page engine stays at 3 clocks/cell, with 0 new BSRAM and ~103 DFF.  A
> directed cell dump gives 0 differing DEBUG/MEMORY/MENU cells at both
> geometries.  The effect on fmax is **not yet measured**; the next routed
> build is the measurement.  See the W2 note in `docs/performance.md`.

## 1. What the old routed report says

| Metric | Value |
|---|---:|
| `clk_pix` fmax | **19.206 MHz** |
| Constraint | 25.000 MHz (40.000 ns) |
| WNS | **−12.07 ns** |
| Worst path period | 52.066 ns |
| Logic / routing / clock | 29.202 / 21.019 / 1.541 ns |

The worst `clk_pix` path is the **vblank framebuffer renderer**, not the live
pixel scan:

| Path component | Delay | Cells | RTL |
|---|---:|---:|---|
| `page0_mem…DOB_7` (ACPU ring read) | 5.254 ns | 15 | page-ring read |
| `div_num` cone | **21.554 ns** | 40 LUT3 | CPI divider/status formatter |
| `dump_ready_q` | 1.053 ns | 3 | memory-dump window |
| `page0_mem…DOB_6` | 1.083 ns | 3 | page-ring / attribute mux |
| `fb…DIA_2_MUX2` | 0.258 ns | 1 | framebuffer write mux |

Measured source attribution (10 `video_text` + 3 `core_pipe` refs):

| Line (report tree) | Function |
|---|---|
| `besm6_video_text.sv:414` | `oct_digit_at`: `v >> (3*(digits-1-n))`, 64-bit variable shift |
| `besm6_video_text.sv:436` | `oct_field_char`: `n = lead + (loc/4)*3 + (loc%4) - 1` |
| `besm6_video_text.sv:942` | `hex_at({48'd0,cpi_value}, 60, 4, col)` (CPI field) |
| `besm6_video_text.sv:347` | `rnd_col/rnd_col_d` declaration (path start/autoname) |
| `besm6_core_pipe.sv:1971` | extracode-R publication; almost certainly an ABC9 source-attribution artefact, not video logic |

Path start cell is `rnd_col_d_DFFRE_Q_5`; end cell is `fb.0.2`.  The live scan
path (`fb_q` → `besm6_font5x10` → `pixel_on` → `palette` → `rgb_q`, RTL lines
1678–1773) is **not** the 19.2 MHz limiter in this report.  The font-ROM option
is therefore a contingency, not the first cut.

## 2. What remains after status/page pre-render

The merged tree already has:

- `status_q` for rows 0/1, replacing `status_char` in `fb_wdata`
  (`besm6_video_text.sv:1898–1899`, `1943–1944`);
- `page_q` for DEBUG/MEMORY/MENU, replacing `debug_char`/`mem_char`/
  `menu_char` (`:1908–1909`, `:1945–1946`);
- a page pre-render formatter (`page_pre_cell`, `:1642–1657`) that still calls
  those functions at 25 MHz; it starts late in active video, runs two clocks
  per cell, and must complete before vblank;
- a continuous status pre-render engine that still calls `status_char`
  (`:1961–1982`), with the 64-bit RET/CYC shift replaced by digit arrays.

The residual **renderer** path is therefore `page0_mem`/`page1_mem` read →
generation compare/attribute mux → `fb_wdata` → `fb` write.  The residual
**scan** path is `fb_q` → font ROM → pixel select → palette → `rgb_q`.

If the new report still attributes the worst path to `div_num`, `oct_field_char`
or `hex_at`, the formatter was **moved, not shortened**, and the first cut must
be inside the pre-render engine.

## 3. Ranked next cuts

Expected ns are estimates from the old path components; they are not routed
results.  None changes the 640×480 pixel timing unless stated.

| Rank | Cut | Expected | BSRAM/DFF | Risk | Tests |
|---:|---|---:|---|---|---|
| 1 | **Pipeline the page/status pre-render formatter** (two registered stages using the existing 2-clock/cell slot; or a slow pre-render clock with the existing status/page RAM) | 8–15 ns | 0 BSRAM, ~16–64 DFF (registers); 1 dual-clock RAM only if a slow clock is chosen | Low–medium | video text/wide/debug/menu, debug_mem, Tang UI |
| 2 | **Registered ACPU/TERM row buffer** for the vblank renderer: read one 128-cell ring row into a 128×16 buffer, then write `fb` from the buffer | 5–8 ns | +1 BSRAM (2,048 bits) or 2,048 DFF | Low | video text/scroll, page switch |
| 3 | **Pre-render ACPU/TERM visible rows into 16-bit page RAM** (one 6-DPX9B RAM per page, or one shared 6-DPX9B RAM with re-render on page switch) | 8–12 ns | +12 DPX9B both pages, +6 shared | Medium (scrollback/ring update) | video text/scroll, cursor, page switch |
| 4 | **Register the font-ROM read** (one-pixel pipeline: `fb_q`→font→glyph register, delay RGB/DE/HS/VS together) | 3–6 ns | 0 BSRAM, ~40 DFF | Medium (alignment) | video text/wide/tang UI/vga board |
| 5 | **Reduce wide muxes** (page select, attribute, palette) | 1–3 ns | 0 BSRAM, LUT-only | Low | video text/all pages |
| 6 | **ACPU scrollback address/gen-tag register** (`acpu_phys_row`/`phys_gen`) if the new report names it | 2–5 ns | 0 BSRAM, few DFF | Medium (scrollback) | video scroll |

### Why this order

The old 52 ns path spends **21.55 ns in the status/debug formatter** after the
page-ring read.  The merged pre-renders change *where* that formatter runs, not
its combinational depth.  If the formatter is still the limiter, adding a
font pipeline or a row buffer cannot help; the pre-render engine must be
pipelined or slowed.  The row buffer is the cheapest residual-renderer cut if
the formatter disappears and the page ring/mux becomes the limiter.  Full
ACPU/TERM page pre-render is the area-expensive version of the same cut.  Font
registering is only relevant if the new report moves the limiter to the scan
path, which the old report does not show.

## 4. BSRAM budget

Current stated full-machine budget: **222 (base) + 1 (status) + 6 (scrollback)
+ 6 (page RAM) = 235/340 (69.1 %), 105 free.**

| Option | Added blocks | New total |
|---|---:|---:|
| Pipeline formatter (registers) | 0 | 235/340 |
| Row buffer | +1 | 236/340 |
| ACPU/TERM pre-render, both pages | +12 | 247/340 |
| ACPU/TERM pre-render, one shared page | +6 | 241/340 |
| Font-ROM pipeline | 0 | 235/340 |
| Wide-mux reduction | 0 | 235/340 |

The status/page pre-renders are already counted; do not add them again.

## 5. 640×480 alignment

- **Row buffer / ACPU/TERM page pre-render / formatter pipeline:** all are
  render-side and outside the visible scan.  `hc`, `vc`, `H_TOTAL`, `V_TOTAL`,
  `pclk`, `hsync`, `vsync`, `de` and `rgb_q` timing are unchanged.  A row buffer
  adds at most 128 cycles per row inside the ~36,000-clock vblank; an
  active-video page pre-render must finish before vblank (it already has a
  late-start budget).
- **Font-ROM pipeline:** keep the pixel counters and total timing unchanged;
  register `glyph_bits`, `hc_d1`, `de_d1`, `hs_d1`, `vs_d1`, and drive
  `rgb_q`, `de`, `hsync`, `vsync` from the delayed copies.  The visible pixel
  stream is delayed by exactly one pixel; RGB, DE, HS and VS must all use the
  same delayed control so the line/frame relationship is preserved.  `pclk`
  remains the same 25 MHz pixel clock.
- **Wide-mux reduction:** no timing change; only mux depth.

## 6. Decision criteria for the new routed report

1. If the worst path still has `div_num`, `oct_field_char`, `oct_digit_at`,
   `hex_at`, `debug_char`, `mem_char` or `menu_char` **in the pre-render
   engine**: do rank 1 (pipeline/slow the formatter).  This is the expected
   case if 19.2 does not improve.
2. If the path is `page0_mem`/`page1_mem` → generation/attribute mux →
   `fb_wdata` with the formatter gone: do rank 2 (row buffer).
3. If the path is `fb_q` → font → `pixel_on` → `rgb_q`: do rank 4 (font
   pipeline).
4. If the path names `acpu_phys_row`, `phys_gen` or the scrollback pages: do
   rank 6 (address/tag register).
5. If the path still lists `besm6_core_pipe.sv:1971` with no matching video
   cell, check the source attribution; it is an ABC9 artefact, not a video cut.
6. If the path is the CPI divider alone (`div_num`/`div_r`) after the status
   formatter is gone, split or slow the 64-bit divider; do not add video area.

## 7. Recommended first move if 19.2 does not improve

**Pipeline the status/page pre-render formatter** (rank 1).  The evidence is
that the 52 ns path is dominated by the status/debug formatter (21.55 ns in a
40-cell LUT3/ALU cone), and the pre-renders currently only relocate it.  Use
the page engine's existing two clocks per cell as two registered stages (or
run the pre-render engine on a slow clock with the already-present BSRAM).
This is a no/one-BSRAM, low-area change and preserves 640×480.  If the new
report instead shows the formatter gone and the page-ring/mux at the top, the
first move becomes the +1-BSRAM row buffer.

No fmax or timing-closure claim is made.  The target is to recover the
**12.07 ns** WNS; the options above are estimates until a new routed report.
