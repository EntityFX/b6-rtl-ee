# VGA video path on the Tang Mega 60K / 138K Dock

**Status: RTL, simulation and module-level mapping only.**  This branch adds an
OSS-buildable VGA path around the existing BESM-6 text video/UI core.  It does
**not** claim a board bitstream, a fit, timing closure, a working DAC, a monitor,
a real keyboard or an HDMI link.  OSS HDMI remains blocked
([`hdmi-oss-probe.md`](boardtop-readiness.md)); VGA on the 2x20P/camera header is
the fallback.

The pin map is a **placeholder**: the fifteen VGA balls are the OV5640
*camera-net* balls published by Sipeed, not a verified physical map of the
2x20P connector.  See §4 and §9.

## 1. What was delivered

| Item | Result |
| --- | --- |
| VGA-only board wrapper | `besm6_tang_vga_board` exposes clock, reset, UART, SD, two keys, eight LEDs and 4-4-4 VGA only.  No TMDS/HPD, no `pclk_o`, no `page_sel_o`. |
| VGA video path scope | `besm6_tang_vga_video` wraps the existing keyboard/UART receivers, character CDC, status/debug CDC and `besm6_video_text` core, with VGA-only video ports. |
| 24 -> 12-bit adapter | `besm6_vga_444` takes `rgb_o[23:20]`, `[15:12]`, `[7:4]`, plus hsync/vsync/de. |
| 60B profile | `MEM_PROFILE=0`, `VIDEO_COMPACT=1`, `VIDEO_WIDE128=0`: compact 80x30 text page, 5-BSRAM core + 2-block MEMORY window = 7 BSRAM. |
| 138K profile | override `VIDEO_COMPACT=0`: full ACPU/TERM video core (11-block 80x30 core with the default two-page ACPU ring; the packed wrapper maps to 13 blocks = 11 core + 2 MEMORY-window, see §7). |
| 128x48 / АЦПУ-128 | `VIDEO_WIDE128=1` selects 128x48 cells of 5x10 pixels; the АЦПУ page is 128 columns and a 128-character record fills exactly one row.  Pair with `VIDEO_COMPACT=0` on the 138K.  Not a 60B build. |
| Placeholder CSTs | `fpga/common/tang_vga_60k.cst`, `fpga/common/tang_vga_138k.cst`.  The real `tang60k_dock.cst` / `tang138k_dock.cst` are untouched. |
| Simulation | `tb_besm6_tang_vga_board` proves 12-bit pixels, hsync/vsync/de, nonzero text, no X, print/terminal writes and key/UART page switches. |
| Tests | `tests/test_besm6_vga_board.py` (sources, CSTs, elaboration, simulation, compact/full mapping). |

Files added in this branch:

```text
sv/rtl/video/besm6_font5x10.sv           5x7 glyphs in a 5x10 cell (128x48 mode)
sv/rtl/video/besm6_vga_444.sv            24-bit RGB -> 4-4-4 VGA adapter
sv/rtl/video/besm6_tang_vga_video.sv     VGA-only video path (TB/synth scope)
sv/rtl/platform/besm6_tang_vga_board.sv     VGA-only board wrapper
fpga/common/besm6_tang_vga_video.f video-path source list
fpga/common/besm6_tang_vga.f       full board source list
fpga/common/tang_vga_60k.cst       PLACEHOLDER VGA + Dock pin map
fpga/common/tang_vga_138k.cst      PLACEHOLDER VGA + Dock pin map
sv/tb/tb_besm6_tang_vga_board.sv   simulation / transcript
tests/test_besm6_vga_board.py      pytest coverage
docs/vga-board.md                  this document
```

## 2. Board wrapper

`besm6_tang_vga_board` is a thin wrapper around the shared Tang SoC top
(`besm6_tang138k_top`).  The shared top still contains the tied-low HDMI
wrapper, but none of its pins reach the board boundary.

| Port | Direction | Notes |
| --- | --- | --- |
| `clk_50m_i` | in | Dock 50 MHz oscillator (V22). |
| `dock_rst_n_i` | in | Active-low reset/user key (AA13). |
| `uart_rx_i`, `uart_tx_o` | in/out | USB-UART console (V14/U15). |
| `sd_sclk_o`, `sd_mosi_o`, `sd_miso_i`, `sd_cs_n_o` | out/in | SD card in SPI mode. |
| `key_i[1:0]` | in | Two active-low Dock keys, next / previous.  AA13 is the reset key. |
| `led_o[7:0]` | out | Eight PMOD LEDs. |
| `vga_r_o[3:0]`, `vga_g_o[3:0]`, `vga_b_o[3:0]` | out | 4-4-4 colour. |
| `vga_hsync_o`, `vga_vsync_o` | out | Active-low VGA syncs. |
| `vga_de_o` | out | Active-high display enable. |

The following are deliberately **not** ports of this wrapper:

* `pclk_o` -- a VGA monitor has no pixel-clock input.
* `page_sel_o` -- a status/debug signal, not a video signal; the testbench
  observes the page through the inner hierarchy instead.
* `tmds_d_p_o`, `tmds_d_n_o`, `tmds_clk_p_o`, `tmds_clk_n_o`, `hpd_en_o` --
  HDMI/DVI is not part of this path and OSS HDMI is blocked.

The shared top is instantiated with the VGA wrapper's parameters, including
`VIDEO_ENABLE=1` and `VIDEO_COMPACT`.  The board wrapper's default is the 60B
configuration.  A 138K build can instantiate it with `VIDEO_COMPACT=0` and
optionally `MEM_PROFILE=1`.

### 12-bit mapping

```systemverilog
vga_r_o = rgb_o[23:20];
vga_g_o = rgb_o[15:12];
vga_b_o = rgb_o[7:4];
```

This is the same 4-4-4 convention as the existing template
`fpga/common/tang_pmod_vga.cst`.  The text palette is green (ACPU), cyan
(TERM), amber (DEBUG) and a white-on-dark-blue status bar, so the 4-bit
channels retain enough colour to distinguish the pages.

## 3. Video core and status line

The path reuses the platform-agnostic `besm6_video_text` core:

* ACPU page: GOST print stream from `besm6_print`;
* TERM page: UART/PS/2 terminal input;
* DEBUG page: live BESM-6 registers one per line (A/Y/R/C/K/H/M0..M15 plus
  PC/EA/STG/IRQ/MMU/IR/PTE/RET/CYC and halt/trap/page),
  SD/FAT and retired/cycle/CPI counters.

`VIDEO_WIDE128=1` selects the 128x48 grid of 5x10 cells.  The АЦПУ page then
stores 128-character rows; `0xFE` ends a record and a 128-character record
fills exactly one 640-pixel row with no 80-column fold.  The status bar keeps
its left-aligned fields; the DEBUG page switches from the 80-column
second-column fallback to the 128-column one-register-per-line layout and
simply has 48 extra blank columns.  The 60B default keeps `VIDEO_WIDE128=0`; the wide build is a
138K configuration.

The two status rows already carry the requested status/menu information:

```text
BESM-6  UP HH:MM:SS  RET ................  CYC ................  CPI ....
CORE PIPE  SD OK  FAT NO  RUN   PAGE 0 ACPU
```

SD/FAT state, page number/name, halt/trap and core mode are on row 1; PC is on
the DEBUG page.  No new status overlay was added: the existing rows are the
status line for this VGA path.

**Gap: there is no on-screen SD `.JOB` menu.**  The SD/FAT loader
`besm6_tang_sd_menu` is UART-only: it owns the UART during boot, prints its
menu to the serial console and selects a `.JOB` there before handing the UART
to the hosted SoC.  It does not export a menu state bundle to the video path.
The VGA screen can therefore show SD/FAT *status*, but it cannot select a job
or show the job list.  A future change would need to bring the loader state
into the status CDC and add a video-side selection input; that is out of scope
here.  The default board wrapper keeps `SD_MENU=0` (the buildable 60B path).

## 4. Pin provenance and placeholder CSTs

The fifteen VGA balls come from the OV5640 camera-net table in
[`vga-ps2-pinmap.md`](tangconsole-138k-pinout.md) §2.  They are **not** a verified
physical 2x20P header map.  The official Sipeed CSTs list these as camera
signals; the dockboard schematic / continuity test is still required.

| VGA signal | Ball | Camera net |
| --- | --- | --- |
| `vga_r_o[0]` | AA20 | `cmos_db[7]` |
| `vga_r_o[1]` | AA19 | `cmos_db[6]` |
| `vga_r_o[2]` | T20 | `cmos_db[5]` |
| `vga_r_o[3]` | N15 | `cmos_db[4]` |
| `vga_g_o[0]` | R14 | `cmos_db[3]` |
| `vga_g_o[1]` | R16 | `cmos_db[2]` |
| `vga_g_o[2]` | P15 | `cmos_db[1]` |
| `vga_g_o[3]` | P14 | `cmos_db[0]` |
| `vga_b_o[0]` | AB20 | `cmos_pclk` |
| `vga_b_o[1]` | AB21 | `cmos_href` |
| `vga_b_o[2]` | Y21 | `cmos_vsync` |
| `vga_b_o[3]` | AA21 | `cmos_xclk` |
| `vga_hsync_o` | AB22 | `cmos_pwdn` |
| `vga_vsync_o` | Y22 | `cmos_rst_n` |
| `vga_de_o` | Y13 | `cmos_sda` |

The 16th camera ball, `cmos_scl` = AA14, is intentionally unused.  `vga_de_o`
is mapped even though VGA blanking is defined by the syncs; leaving a
top-level port unconstrained is a fit error.

Both CST files carry a **PLACEHOLDER / VERIFY-SCHEMATIC** banner.  Standard
Dock pins (clock, reset, keys, UART, SD, LEDs) are copied from the real CSTs;
the 60K file keeps the 1.5 V key bank (`LVCMOS15`), while the 138K file uses
the 3.3 V key bank (`LVCMOS33`).  All camera/VGA pins are `LVCMOS33` / 3.3 V
per the published files.  The real Dock CSTs are not edited.

## 5. Electrical caveats (external hardware)

The FPGA pins are 3.3 V CMOS.  VGA video is **0.7 Vpp into 75 ohm** per
channel.  A bare 3.3 V R-2R ladder is out of spec; use one of:

* a buffered/attenuated 4-bit ladder (series resistors plus an emitter/source
  follower or op-amp), or
* a dedicated video DAC / analog front end.

Also required on the adapter:

* at least one header ground per colour pair; the header GND pins are not FPGA
  pins and are not in the CST;
* series resistors / ESD protection on the connector side;
* hsync/vsync are 3.3 V TTL-level in this RTL.  Check the monitor's sync input
  tolerance; a series resistor or level shifter may be needed;
* no pixel clock is sent to the monitor -- correct for VGA;
* the default `PLL_IMPL=0` is a 50/2 = 25 MHz stub, not the exact 25.175 MHz
  VGA clock.  Frame rate is therefore about 59.5 Hz, not exactly 60 Hz.  The
  timing counters and pixel stream are correct for the configured clock, but
  exact VGA timing needs a PLL or an external 25.175 MHz oscillator;
* the 60K SOM key bank is 1.5 V; do not connect 3.3 V logic to those pins.
  The camera/VGA bank is documented as 3.3 V.

No DAC, adapter, monitor, cable, ground return or crosstalk measurement is part
of this branch.

## 6. Simulation evidence

Testbench: `sv/tb/tb_besm6_tang_vga_board.sv`, target
`besm6_tang_vga_video` (the VGA-only version of the board video path).  It
writes GOST `A B C` through the print path, sends UART F2 and `Hi` to the TERM
page, uses the Dock keys for DEBUG/TERM and UART F1 to return to ACPU, then
measures the actual 12-bit VGA port and prints a captured window.

The committed default uses a reduced **160x120** visible area (hsync total 320)
to keep Icarus fast.  `-DTB_VGA_FULL_FRAME` selects the real **640x480@60**
timing.  Both runs pass.

### Reduced-frame run (committed default)

```text
TB: VGA video ready
TB: ACPU page=0 de=19200 lit=5222 green=102 cyan=0 amber=0 white=994 X=0
TB: TERM page=1 de=19200 lit=5300 green=0 cyan=180 amber=0 white=994 X=0
TB: DEBUG page=2 de=19200 lit=7862 green=0 cyan=0 amber=2742 white=994 X=0
TB: hsync period=320 low=96; vsync period=52800 low=640
TB_BESM6_TANG_VGA_BOARD PASS
```

* DE is high for exactly 160x120 = 19,200 pixels.
* hsync is 96 pixel clocks low; vsync is 2 lines (640 pixel clocks) low.
* Each page produces its expected palette: ACPU green, TERM cyan, DEBUG amber.
* `X=0`: no unknown bit on the pixel/sync stream.

### Full-frame run (`-DTB_VGA_FULL_FRAME`)

```text
TB: ACPU page=0 de=307200 lit=20582 green=102 cyan=0 amber=0 white=3008 X=0
TB: TERM page=1 de=307200 lit=20660 green=0 cyan=180 amber=0 white=2974 X=0
TB: DEBUG page=2 de=307200 lit=30310 green=0 cyan=0 amber=9830 white=2966 X=0
TB: hsync period=800 low=96; vsync period=420000 low=1600
TB_BESM6_TANG_VGA_BOARD PASS
```

800 x 525 = 420,000 pixel clocks per frame; vsync low = 2 lines = 1,600
pixel clocks; DE = 640 x 480 = 307,200 pixels.  The full run takes about three
minutes in Icarus on the development host, which is why the committed test uses
the reduced frame.

### Captured transcript

The testbench prints the 8x16 bitmap of the first text cell.  On the ACPU page
(the first GOST character, `A`) it captures:

```text
VGA_CAPTURE glyph row=2 col=0 (8x16):
VGA|........
VGA|...###..
VGA|...###..
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#####.
VGA|..#####.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|........
```

On the TERM page after UART `Hi` it captures `H`:

```text
VGA_CAPTURE glyph row=2 col=0 (8x16):
VGA|........
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#####.
VGA|..#####.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|..#...#.
VGA|........
```

It also prints a 160x48 top-left window (2x2 downsample) showing the live
status line and the text row; the first status lines include the `BESM-6` and
`CORE ... SD ... FAT ... PAGE ...` fields.  This is a frame/pixel proof, not a
monitor test.

Reproduce:

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m pytest tests/test_besm6_vga_board.py -q
```

Optional full 640x480 run (same TB, longer wall time):

```powershell
$bin = "$env:TEMP\iverilog-portable\app\bin"
& "$bin\iverilog.exe" -g2012 -DTB_VGA_FULL_FRAME `
  -s tb_besm6_tang_vga_board -I sv/rtl -o "$env:TEMP\vga_full.vvp" `
  sv/rtl/common/besm6_pkg.sv sv/rtl/video/besm6_video_pkg.sv sv/rtl/soc/besm6_uart.sv `
  sv/rtl/video/besm6_font8x16.sv sv/rtl/video/besm6_font5x10.sv `\n  sv/rtl/video/besm6_video_text.sv `
  sv/rtl/input/besm6_ps2_rx.sv sv/rtl/input/besm6_ui_keys.sv sv/rtl/input/besm6_uart_key.sv `
  sv/rtl/common/besm6_cdc_char_fifo.sv sv/rtl/common/besm6_cdc_bundle.sv `
  sv/rtl/input/besm6_tang_input.sv sv/rtl/video/besm6_tang_video_ui.sv `
  sv/rtl/video/besm6_vga_444.sv sv/rtl/video/besm6_tang_vga_video.sv `
  sv/tb/tb_besm6_tang_vga_board.sv
& "$bin\vvp.exe" "$env:TEMP\vga_full.vvp"
```

## 7. Module-level synthesis (mapping only)

Scope: `besm6_tang_vga_video` (text core + keyboard/UART receivers + CDC +
4-4-4 adapter) with `synth_gowin -family gw5a -noiopads`.  This is **mapping
only**, not placement, routing, fmax, a fit or a bitstream.

| Scope | Geometry / mode | BSRAM | LUT1..LUT4 | DFF family | ALU |
| --- | --- | ---: | ---: | ---: | ---: |
| `besm6_tang_vga_video` | 80x30 compact (`COMPACT_PAGES=1`) | 7 (5 `DPX9B` + 2 `SDPX9B`) | 10,542 | 3,337 | 2,273 |
| `besm6_tang_vga_video` | 80x30 full (`COMPACT_PAGES=0`) | 13 (11 `DPX9B` + 2 `SDPX9B`) | 11,119 | 3,666 | 2,628 |
| `besm6_video_text` (core only) | 80x30 compact | 5 `DPX9B` | 3,967 | 758 | 1,070 |
| `besm6_video_text` (core only) | 80x30 full | 11 `DPX9B` | 5,085 | 1,335 | 2,486 |
| `besm6_video_text` (core only) | 128x48 compact (`WIDE128=1`) | 9 `DPX9B` | 4,116 | 765 | 1,252 |
| `besm6_video_text` (core only) | 128x48 full (`WIDE128=1`) | 12 `DPX9B` + 12 `DPB` | 6,468 | 1,776 | 3,259 |

**Why the full wrapper is 13 blocks.**  The wrapper adds 2 `SDPX9B` for the
2 x 48 x 48-bit MEMORY-window RAM to the core mapping.  The current
Yosys/slang flow packs the 80x30 two-page ACPU core arrays into 11 `DPX9B`
blocks; an earlier one-page note recorded an 11-block split (3 `DPX9B` + 8
`SDPX9B`).  The block *count* is tool-dependent, the storage capacity is not.
Do not add the core and wrapper rows: the wrapper already contains the core.

60B BSRAM budget (arithmetic on measured mapping counts, not a fit):

| Configuration | Main 32K | Video | SD cache | Total | Free |
| --- | ---: | ---: | ---: | ---: | ---: |
| 80x30 compact (60B default) | 96 | 7 | 3 | **106 / 118** | 12 |
| 128x48 single page (138K option) | 96 | 11 | 3 | **110 / 118** | 8 |
| 128x48 full, 2-page ACPU (138K) | 96 | 26 | 3 | **125 / 118** | -7 |

The 128x48 three-page history leaves one BSRAM and is not a 60B target.  For
АЦПУ-128 on the 60B, keep the 80x30 compact video and use an 80-column window
over a 128-character line buffer in the print/wrapper path (see
[`video-text.md`](video-text.md) §Memory / block-RAM style).  The 128x48
`WIDE128=1` core is intended for the 138K, which has a much larger BSRAM
budget.  No full-SoC fit was run, so no 138K utilisation number is claimed.
In particular, this branch does **not** run full-SoC/Tang synthesis or P&R;
the host is shared.

Reproduce the mapping:

```powershell
$root = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$root\lib;$root\bin;$env:PATH"
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 16000 --single-unit --no-proc -f fpga/common/besm6_tang_vga_video.f --top besm6_tang_vga_video -G COMPACT_PAGES=1; synth_gowin -family gw5a -top besm6_tang_vga_video -noiopads; stat"
# Repeat with -G COMPACT_PAGES=0 for the full mode.
# The 128x48 core-only mapping is exercised by
# tests/test_besm6_video_text_wide.py with -G WIDE128=1.
```

## 8. What the simulation does and does not prove

Proved by simulation:

* the 12-bit VGA port carries nonzero text pixels and the expected page
  colours;
* hsync/vsync periods and low widths match the configured timing;
* DE is high for exactly the visible area;
* no `X` appears on the pixel/sync stream;
* print-stream and terminal text reach the framebuffer through the CDC;
* UART F1/F2/F3 and Dock next/previous keys change the page;
* the board wrapper and both profiles elaborate; the VGA video path maps in
  compact and full modes;
* the wide text core (`WIDE128=1`) maps in single-page (9 BSRAM) and full
  three-page (18 BSRAM) modes, and its own testbench proves a 128-character
  АЦПУ record fills one 640-pixel row with no 80-column fold (this is a core
  proof, not a board proof).

**Not proved:**

* the physical 2x20P connector wiring or that the camera nets are usable as
  general I/O;
* the DAC, analog levels, termination, ESD, ground return or cable;
* a monitor accepting the 25 MHz (≈59.5 Hz) stub timing;
* a Gowin fit, placement, routing, fmax or bitstream;
* HDMI/DVI (still blocked) or PS/2 on a real adapter;
* the SD `.JOB` menu on screen (it is UART-only).

## 9. Exact next step

1. **Verify the 2x20P schematic.**  Obtain the dockboard schematic or perform
   continuity from the 2x20P/camera header to the fifteen balls in §4.  Confirm
   the connector type, the 3.3 V bank, ground pins and that the camera nets are
   accessible as I/O.  Only then remove the PLACEHOLDER banner and mark the
   pins verified.
2. **Build the VGA DAC.**  Design the 4-4-4 network for 0.7 Vpp into 75 ohm
   (buffered/attenuated ladder or video DAC), add sync series/level handling,
   grounds and ESD.  Verify with a scope before connecting a monitor.
3. **Then, and only then**, run a Tang P&R (60B compact first, then 138K full),
   check timing, program the board and test a monitor.  All board/video claims
   require that hardware step.

Until step 1 and step 2 are complete, the pin map is a placeholder and the
simulation is evidence about timing and pixels only -- not about a monitor.
