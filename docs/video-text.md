# Text video / UI core (`besm6_video_text`)

**Status: RTL + simulation only.**  This document describes a platform-agnostic
text display with a 640x480@60 VGA-style pixel stream.  Two character
geometries are selectable: the original **80x30** grid of **8x16** cells and a
1.5x-smaller **128x48** grid of **5x10** cells.  The 128-column mode gives the
АЦПУ printer page a full-width line: a 128-character record fills exactly one
row with no 80-column fold.  No board, VGA connector, HDMI PHY or timing
sign-off is implied.  The block is intended to sit under a later VGA/HDMI
wrapper; it contains no vendor primitives.

## Files

| File | Purpose |
| --- | --- |
| `sv/rtl/besm6_video_text.sv` | Timing generator, framebuffer, page buffers, renderer, status/debug UI, CPI divider; `WIDE128` selects 80x30/8x16 or 128x48/5x10 |
| `sv/rtl/besm6_font8x16.sv` | Original 5x7 glyphs expanded to an 8x16 cell (ASCII) |
| `sv/rtl/besm6_font5x10.sv` | Same 5x7 glyphs in a 5x10 cell (rows 1..7; 3-row gap) for the 128x48 grid |
| `sv/rtl/besm6_video_pkg.sv` | Optional packed debug-bundle typedef for integrators/testbenches |
| `sv/tb/tb_besm6_video_text.sv` | Icarus testbench (fast functional instance + real 640x480 instance) |
| `sv/tb/tb_besm6_video_text_compact.sv` | Compact-mode testbench (shared page, real timing/pixels) |
| `sv/tb/tb_besm6_video_text_wide.sv` | WIDE128 testbench: 128-char record, 128-column wrap/scroll, 5x10 line/glyph pixel capture, real timing |
| `tests/test_besm6_video_text.py` | Pytest source checks and simulation assertions for the 80x30 and compact modes |
| `tests/test_besm6_video_text_wide.py` | Pytest checks for the 128x48 mode, including module-level synthesis |
| `docs/video-text.md` | This document |

## Pixel-stream interface

`clk` is the pixel clock.  The nominal frequency is 25.175 MHz for
640x480@60; `pclk` is the same clock brought out for the PHY.  All UI inputs
are synchronous to this clock.  A CPU-side wrapper must synchronize character
writes and status/debug fields into this domain.

| Signal | Direction | Description |
| --- | --- | --- |
| `clk` | in | Pixel clock (25.175 MHz nominal) |
| `rst` | in | Synchronous active-high reset |
| `pclk` | out | Pixel clock (= `clk`) |
| `hsync` | out | Horizontal sync, active low |
| `vsync` | out | Vertical sync, active low |
| `de` | out | Display enable: visible pixel |
| `rgb` | out | 24-bit RGB, 8 bits per component |
| `clk_hz_i` | in | Clock frequency for the 1 Hz time base; 0 selects `CLK_HZ` |

`rgb` is zero whenever `de` is low.  The pixel pipeline is two cycles from the
internal scan counters to `rgb`/`de`; the sync and DE outputs are delayed
together so the stream is already aligned.

### VGA timing

| Parameter | Default | Meaning |
| --- | --- | --- |
| `H_VISIBLE` | 640 | Visible columns |
| `H_FRONT` | 16 | Horizontal front porch |
| `H_SYNC` | 96 | Horizontal sync width |
| `H_BACK` | 48 | Horizontal back porch |
| `V_VISIBLE` | 480 | Visible lines |
| `V_FRONT` | 10 | Vertical front porch |
| `V_SYNC` | 2 | Vertical sync width |
| `V_BACK` | 33 | Vertical back porch |
| `CLK_HZ` | 25175000 | Fallback pixel clock frequency |
| `WIDE128` | 0 | 0 = 80x30 cells of 8x16 pixels; 1 = 128x48 cells of 5x10 pixels |
| `COMPACT_PAGES` | 0 | 0 = full ACPU/TERM page history; 1 = one shared 24-row text page |

Totals are 800x525 pixels/lines.  Both syncs are active low, the usual VGA
polarity.  The parameters exist so a testbench can reduce the frame length;
the character grid itself is fixed by `WIDE128`.

### Character geometry

| Mode | Cell | Columns | Rows | Status rows | Text rows | Pixel clock |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Default (`WIDE128=0`) | 8x16 | 80 | 30 | 0..1 | 2..29 (28) | 25.175 MHz |
| Wide (`WIDE128=1`) | 5x10 | 128 | 48 | 0..1 | 2..47 (46) | 25.175 MHz |

Both are exact at 640x480: `80*8 = 128*5 = 640` and `30*16 = 48*10 = 480`.
The pixel clock, hsync/vsync periods and DE window are unchanged; only the
cell division changes.  The 5x10 cell uses the same 5x7 glyph rows 1..7, with
row 0 and rows 8..9 blank (a 3-row vertical gap), so a 128-character line is
`128*5 = 640` pixels wide with no horizontal padding.

## Pages and character inputs

`page_sel_i` selects one page at the next redraw:

| Value | Page | Input |
| --- | --- | --- |
| 0 | ACPU (printer) | `print_char_i` / `print_we_i` |
| 1 | TERM (terminal) | `term_char_i` / `term_we_i` |
| 2 | DEBUG | live `dbg_i` and status inputs |

The top two character rows are the status area.  The text area starts at row
2.  Storage modes differ below that:

* **Full mode (`COMPACT_PAGES=0`, default).**  Page text occupies the rows
  below the status area: 28 rows x 80 columns in the default geometry, 46
  rows x 128 columns in `WIDE128` mode.  ACPU and TERM each have a private
  circular row ring, so switching pages preserves both text streams.  This is
  the original mode.
* **Compact mode (`COMPACT_PAGES=1`).**  ACPU and TERM share one 24-row text
  page (rows 2..25; the remaining text rows are blank for text pages).
  The page is 80 columns wide by default and 128 columns wide in `WIDE128`.
  Switching between ACPU and TERM clears the shared page.  Switching to DEBUG
  and back preserves the active shared page.  The DEBUG page still uses all
  live text rows.  Vertical scroll depth is 24 rows.  The 80-column compact
  mode is the 5-BSRAM 60B profile; the 128-column compact mode is a 138K
  single-page option (9 BSRAM) and must not be used for the 60B build.
  ACPU/printer input is accepted in the background; TERM/keyboard input is
  accepted while page 1 is selected.

### ACPU input

`print_char_i` accepts the GOST-like stream from `besm6_print`:

* `0xFE` end of record: new line; at the bottom it scrolls;
* `0xFD` form feed: clears the page;
* everything else is a GOST display code.  It is transliterated to printable
  ASCII for the bitmap font.  GOST `0x0F` is space, `0x00..0x09` are digits,
  `0x0A..0x1F` are punctuation, and the mixed GOST/Cyrillic alphabet is mapped
  to Latin homoglyphs/transliterations (for example `0x20 -> A`,
  `0x21 -> B`, `0x22 -> V`, `0x3D -> U`).  This is a display convenience, not a
  reversible text encoding.

In the default 80-column mode a printable character at column 79 wraps to
column 0 of the next row.  In `WIDE128` mode the wrap point is column 127, not
column 79: the АЦПУ line is **128 characters**, one printer line per text row.

A record that exactly fills the line is handled without an extra blank line:
the last printable character auto-advances to the next row and sets a
"wrapped" flag; a following `0xFE` consumes that flag instead of advancing a
second time.  A short record followed by `0xFE` starts on the next row as
before.  The simulation proof writes 128 characters, then `0xFE`, then a short
`A` record and shows the `A` on the immediately following row.

At the bottom text row (27 in default full mode, 45 in wide full mode; 23 in
either compact mode) the display scrolls instead of writing below the visible
text area.

### TERM input

`term_char_i` is 8-bit ASCII:

* `0x0A` or `0x0D`: new line;
* `0x08` or `0x7F`: backspace;
* `0x09`: next 8-column tab stop;
* `0x0C`: form feed / clear page;
* `0x20..0x7E`: printable characters.

The terminal has a reverse-video cursor at the active text page's write
position, shown even on a blank cell.  In compact mode the cursor belongs to the
shared ACPU/TERM page and is shown when `page_sel_i=1`.

## Status bar

Rows 0 and 1 are:

```text
BESM-6  UP HH:MM:SS  RET ................  CYC ................  CPI ....
CORE PIPE  SD OK  FAT NO  RUN   PAGE 0 ACPU
```

* `UP` is the uptime from the `clk_hz_i` divider (24-hour wrap).
* `RET` and `CYC` are 64-bit hexadecimal, MSB first, updated live.
* `CPI` is a 4-digit hexadecimal average `cycles / retired`, computed by a
  64-step sequential divider once per 1 Hz tick.  It saturates at `FFFF`; a zero
  retired count displays `0000`.
* `CORE` is `PIPE` when `core_mode_i=1`, otherwise `GOLD`.
* `SD` and `FAT` show `OK` or `NO` from `sd_ok_i` / `fat_ok_i`.
* The state field is `TRAP`, `HALT` or `RUN `.
* `PAGE` shows the current page number and name (`ACPU`, `TERM`, `DBG`).

## Debug page

The DEBUG page is generated combinationally from the bundle; it is not a
writable text page.  Layout (logical rows 0..11 shown):

```text
BESM-6 DEBUG
A  ............  Y ............
R .. C . K ............ H ............
M0 .... M1 .... M2 .... M3 .... M4 ....
M5 .... M6 .... M7 .... M8 .... M9 ....
MA .... MB .... MC .... MD .... ME ....
PC ....  IR ............  STG .
IRQ ..  MMU .  PTE ............
RET ................
CYC ................
CPI ....  CORE ....  SD ..  FAT ..
HALT .  TRAP .  PAGE . ....
```

`MA..ME` are the hexadecimal labels for M10..M14.  A/Y/K/H are 48-bit
hexadecimal; M0..M14 are 15-bit; PC is 15-bit; opcode/PTE are 48-bit; IRQ is
6-bit; stage is 3-bit; R is 6-bit; C, MMU fault, halt and trap are one bit.

## Debug bundle

The core takes one flat 545-bit `dbg_i` bus.  `besm6_video_pkg.sv` provides the
matching packed `besm6_video_dbg_t` for wrappers and tests.  The field order
(both representations) is:

| Bits | Field |
| --- | --- |
| `[544:497]` | `a` (48) |
| `[496:449]` | `y` (48) |
| `[448:401]` | `k` (48) |
| `[400:353]` | `h` (48) |
| `[352:305]` | `opcode` / IR (48) |
| `[304:257]` | `pte` (48) |
| `[256:32]` | `m` (M0..M14, 15 bits each, M0 in `[46:32]`) |
| `[31:17]` | `pc` (15) |
| `[16:11]` | `r` (6) |
| `[10:5]` | `irq` (6) |
| `[4:2]` | `stage` (3) |
| `[1]` | `c` |
| `[0]` | `mmu_fault` |

## Font and attributes

The font is an original 5x7 glyph table drawn for this project.  It covers
printable ASCII `0x20..0x7E`; other codes display as blank.  No copyrighted or
vendor font data is included.

* `besm6_font8x16` (default): the 5x7 pattern is expanded vertically into a
  true 8x16 cell (rows 1..14, columns 2..6, with one blank column on the
  right).
* `besm6_font5x10` (`WIDE128`): the same 5x7 pattern occupies rows 1..7 of a
  full 5-column cell, with row 0 and rows 8..9 blank.  The 5-pixel width is
  exact, so there is no horizontal padding and 128 cells fill 640 pixels.

Each framebuffer cell is `{attr[7:0], char[7:0]}`:

* `attr[7]`: status-bar background;
* `attr[6]`: reverse-video cursor;
* `attr[1:0]`: palette index (0 light gray, 1 green, 2 cyan, 3 amber).

ACPU text is green, TERM text cyan, DEBUG text amber, and the status bar is
white on dark blue.  Full mode stores the attribute with the character in the
page rings.  Compact mode stores only `{generation, char}` and derives the
attribute from the selected page and cursor position.

## Memory / block-RAM style

The canonical framebuffer is `FB_COLS x FB_ROWS x 16 bits`.  `WIDE128` changes
it from 80x30 = 2,400 cells to 128x48 = 6,144 cells.  The page rings are
`PAGE_ROWS x PAGE_COLS x 24 bits` (`{generation, attr, char}`) in full mode and
`24 x CPAGE_COLS x 16 bits` (`{generation, char}`) in compact mode.

| Storage | 80x30 default | 128x48 wide |
| --- | ---: | ---: |
| Framebuffer cells | 2,400 | 6,144 |
| Framebuffer bits | 38,400 (38.4 Kb) | 98,304 (98.3 Kb) |
| Full ACPU ring cells | 28x80 = 2,240 | 46x128 = 5,888 |
| Full ACPU ring bits | 53,760 (53.76 Kb) | 141,312 (141.3 Kb) |
| Full TERM ring bits | 53,760 (53.76 Kb) | 141,312 (141.3 Kb) |
| Full 3-page total | 145,920 (145.9 Kb) | 380,928 (380.9 Kb) |
| Compact page cells | 24x80 = 1,920 | 24x128 = 3,072 |
| Compact page bits | 30,720 (30.72 Kb) | 49,152 (49.15 Kb) |
| Compact 1-page total | 69,120 (69.1 Kb) | 147,456 (147.5 Kb) |

Full mode:

* ACPU and TERM each have a private ring.  Page text is written into the ring;
  scrolling advances the row top instead of copying the page.  An 8-bit
  generation tag per physical row invalidates the row that becomes the new
  bottom line, so no erase pass or write stall is needed.
* All storage processes are single-clock `always_ff @(posedge clk)` with no
  asynchronous reset.  The arrays themselves are not reset; an `INIT_CELLS`
  initialization writes spaces into both page rings after reset (`2240` in the
  default geometry, `5888` in the wide geometry).
* `128x48` full mode is a **138K** configuration: the framebuffer alone is
  98.3 Kb, and three pages total 380.9 Kb.

Compact mode:

* One shared text page (ACPU/TERM) plus the framebuffer.  The generation byte
  invalidates the row that becomes the new bottom line, so scroll needs no
  erase pass.
* ACPU and TERM use the same page and cursor.  A switch between page 0 and
  page 1 clears the shared page; a switch to/from DEBUG preserves it.
* Text rows are 2..25.  Remaining text rows are blank for ACPU/TERM; the DEBUG
  page still generates all text rows.
* The **80-column** compact mode is the 5-BSRAM 60B profile.  The **128-column**
  compact mode is 9 BSRAM and is a 138K option only; see the 60B/138K budget
  below.

In both modes, the renderer rewrites every framebuffer cell (2,400 or 6,144)
during vertical blanking, so the visible image is stable while it is scanned.

## Integration

### PHY

```systemverilog
besm6_video_text #(
  // 0 = 80x30/8x16 (60B default); 1 = 128x48/5x10 (138K wide).
  .WIDE128(1'b0),
  // Default 0 keeps both text pages.  Use 1 for the 5-BSRAM compact build.
  .COMPACT_PAGES(1'b1)
) u_video (
  .clk(clk_pix), .rst(rst_pix), .clk_hz_i(32'd25175000),
  .page_sel_i(page_sel),
  .print_char_i(print_char), .print_we_i(print_we),
  .term_char_i(term_char), .term_we_i(term_we),
  .retired_i(retired), .cycles_i(cycles),
  .core_mode_i(core_mode), .halt_i(halt), .trap_i(trap),
  .sd_ok_i(sd_ok), .fat_ok_i(fat_ok),
  .dbg_i(dbg_flat),
  .pclk(pclk), .hsync(hsync), .vsync(vsync), .de(de), .rgb(rgb)
);
```

A VGA PHY can use `pclk`, `hsync`, `vsync`, `de`, `rgb` directly (including
the usual resistor DAC or an RGB-to-HDMI encoder).  The core does not drive
sync polarity inversion, analog levels, TMDS or board pins.

### Keyboard / terminal

A keyboard controller should debounce and synchronize key events into the
`pclk` domain, translate them to ASCII, and pulse `term_char_i` with
`term_we_i`.  `page_sel_i` is a static or synchronized 2-bit page request; it
is sampled at the start of each framebuffer redraw.  The ACPU stream is the
`char_o`/`char_we_o` pair from `besm6_print` (GOST codes, `0xFE` end of record,
`0xFD` form feed).

### Status/debug

Drive `retired_i`, `cycles_i`, the flags and the flat debug bundle from the
CPU/pipeline.  These inputs are sampled directly on `pclk`; crossing from
another clock domain requires synchronizers or an async FIFO.  The status text
is refreshed every 1 Hz for uptime/CPI and every framebuffer redraw for the
live RET/CYC and debug fields.

## Resource estimate

Generic `synth_gowin -family gw5a -top besm6_video_text -noiopads` with the
current OSS CAD Suite (Yosys/slang), 0 problems in all four modes.  These are
core-only mapping counts, not wrapper or full-SoC counts:

| Geometry | Mode | BSRAM | LUT1..LUT4 | ALU | DFF/DFFRE/DFFSE |
| --- | --- | ---: | ---: | ---: | ---: |
| 80x30, 8x16 | Full (`COMPACT_PAGES=0`) | 9 `DPX9B` | 5,158 | 1,411 | 93 / 985 / 11 |
| 80x30, 8x16 | Compact (`COMPACT_PAGES=1`) | 5 `DPX9B` | 3,967 | 1,070 | 61 / 689 / 8 |
| 128x48, 5x10 | Full (`COMPACT_PAGES=0`) | 18 `DPX9B` | 6,208 | 1,848 | 96 / 1,276 / 11 |
| 128x48, 5x10 | Compact (`COMPACT_PAGES=1`) | 9 `DPX9B` | 4,116 | 1,252 | 65 / 692 / 8 |

The earlier 80x30 full note recorded an 11-block split (3 `DPX9B` + 8
`SDPX9B`).  The current flow packs the same arrays into 9 larger blocks; the
block *count* is tool-dependent, the storage capacity is not.  The wide
framebuffer is 98.3 Kb and a wide full page ring is 141.3 Kb, which is why the
wide modes need more 18 Kb blocks.

This is a block-RAM inference and cell-count estimate only; it is not
placement, routing, fmax or a Gowin fit result.

### 60B vs 138K

The 60B default is the **80x30 compact** video core (5 BSRAM).  The 128x48
geometry is materially larger:

| Configuration | Video BSRAM | 60B total (96 main + 3 SD + video) | Headroom |
| --- | ---: | ---: | ---: |
| 80x30 compact (60B default) | 5 | **104 / 118** | 14 |
| 128x48 single shared page | 9 | **108 / 118** | 10 |
| 128x48 full 3-page history | 18 | **117 / 118** | 1 |

A 128x48 **three-page** history cannot fit the 5-BSRAM compact allocation and
leaves only one BSRAM in the 60B arithmetic, so it is not a 60B build target.
A 128x48 single-page/scroll variant technically fits the block count (9), but
it gives up ACPU/TERM cross-page history and still quadruples the video
allocation from 5 to 9.

Recommended split:

* **60B:** stay on the existing 80x30 compact core (5 BSRAM, 14 blocks left).
  For АЦПУ-128 on 60B, use the **80-column window** proposal: keep the
  128-character line buffer in the print/wrapper path and show an 80-column
  viewport on the 80x30 grid.  No character is lost; the line structure is
  preserved; the framebuffer and font stay unchanged.  That window is a
  wrapper/UI feature, not part of this video core.
* **138K:** use `WIDE128=1` with `COMPACT_PAGES=0` (18 BSRAM).  The 138K has
  ample block RAM (the design note records 340 BSRAM); the full 128-column
  three-page history is the intended wide build.

The 128x48 compact mode (9 BSRAM) is available as a 138K single-page option,
but it is deliberately **not** the 60B default.  These are BSRAM arithmetic
counts from mapping, not a fit, placement, routing or board result.

## Tests

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m pytest tests/test_besm6_video_text.py -q
python -X utf8 -m pytest tests/test_besm6_video_text_wide.py -q
```

The simulation covers ACPU transliteration, terminal write/wrap/scroll, page
switching, status/CPI formatting, all debug fields, the terminal cursor,
640x480 hsync/vsync/de timing, and a nonzero RGB stream with no non-black
pixels outside `de`.  The compact testbench additionally covers the shared
24-row page, clear-on-text-page-switch, preserve-on-debug-switch, compact
scroll, cursor and real-timing pixel stream.

The wide testbench (`tests/test_besm6_video_text_wide.py`) proves:

* a 128-character АЦПУ record exactly fills one 128-cell row and does not fold
  at column 80; the next short record starts on the immediately following row
  with no blank line;
* TERM wraps at 128 columns, and the 46-row circular scroll works;
* status, debug and cursor text fit the 128-column grid;
* in the real 640x480 stream, all 128 cells of the first text row have lit
  pixels (`WLINE`/`WLINE_LIT`), the 128th cell at x=635..639 is drawn,
  `DE=307200`, no non-black pixels outside `de`, and no `X`;
* the captured 5x10 glyph has rows 1..7 used and rows 0/8/9 blank.

Result (2026-12): **10 passed** for `tests/test_besm6_video_text.py`; the
testbenches print `TB_BESM6_VIDEO_TEXT DONE errors=0` and
`TB_BESM6_VIDEO_TEXT_COMPACT DONE`.  `tests/test_besm6_video_text_wide.py`
passes the source, simulation and core-mapping checks and prints
`TB_BESM6_VIDEO_TEXT_WIDE DONE errors=0`.  The VGA board suite
(`tests/test_besm6_vga_board.py`) also passes.

## Limitations

* No physical board, VGA/HDMI PHY, keyboard controller or PMOD test is part of
  this change.  Only simulation and generic synthesis were run.
* The ACPU stream uses GOST semantics; it is not a generic UTF-8 terminal.
* Cyrillic is transliterated to Latin glyphs; there are no Cyrillic bitmaps.
* There is no blinking, underline or hardware cursor overlay separate from the
  terminal cell.
* `CPI` is an integer average in hexadecimal, refreshed at 1 Hz.
* The renderer runs once per frame; a page switch becomes visible at the next
  vertical blanking interval.
* Compact mode intentionally gives up cross-page ACPU/TERM history.  Switching
  between ACPU and TERM clears the shared page; switching to/from DEBUG keeps
  it.  Text depth is 24 rows (2..25); remaining text rows are blank for text
  pages.
* The 128-column compact mode is a 138K single-page option, not the 5-BSRAM
  60B build.  The 60B АЦПУ-128 path is the 80-column window proposal above and
  is not implemented in this video core.
* The wide mode changes only the character grid.  The pixel clock, syncs and
  DE are the same 640x480 timing; no board, monitor or timing closure is
  claimed.
