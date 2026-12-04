# Text video / UI core (`besm6_video_text`)

**Status: RTL + simulation only.**  This document describes a platform-agnostic
80x30 character display with a 640x480@60 VGA-style pixel stream.  No board,
VGA connector, HDMI PHY or timing sign-off is implied.  The block is intended
to sit under a later VGA/HDMI wrapper; it contains no vendor primitives.

## Files

| File | Purpose |
| --- | --- |
| `sv/rtl/besm6_video_text.sv` | Timing generator, framebuffer, page buffers, renderer, status/debug UI, CPI divider |
| `sv/rtl/besm6_font8x16.sv` | Original 5x7 glyphs expanded to an 8x16 cell (ASCII) |
| `sv/rtl/besm6_video_pkg.sv` | Optional packed debug-bundle typedef for integrators/testbenches |
| `sv/tb/tb_besm6_video_text.sv` | Icarus testbench (fast functional instance + real 640x480 instance) |
| `sv/tb/tb_besm6_video_text_compact.sv` | Compact-mode testbench (shared page, real timing/pixels) |
| `tests/test_besm6_video_text.py` | Pytest source checks and simulation assertions for both modes |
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
| `COMPACT_PAGES` | 0 | 0 = full ACPU/TERM page history; 1 = one shared 24-row text page |

Totals are 800x525 pixels/lines.  Both syncs are active low, the usual VGA
polarity.  The parameters exist so a testbench can reduce the frame length;
the character geometry is still 80x30 cells of 8x16 pixels.

## Pages and character inputs

`page_sel_i` selects one page at the next redraw:

| Value | Page | Input |
| --- | --- | --- |
| 0 | ACPU (printer) | `print_char_i` / `print_we_i` |
| 1 | TERM (terminal) | `term_char_i` / `term_we_i` |
| 2 | DEBUG | live `dbg_i` and status inputs |

The top two character rows are the status area.  The text area starts at row
2.  Storage modes differ below that:

* **Full mode (`COMPACT_PAGES=0`, default).**  Page text occupies rows 2..29
  (28 rows x 80 columns).  ACPU and TERM each have a private circular row ring,
  so switching pages preserves both text streams.  This is the original mode.
* **Compact mode (`COMPACT_PAGES=1`).**  ACPU and TERM share one 24-row x
  80-column text page (rows 2..25; rows 26..29 are blank for text pages).
  Switching between ACPU and TERM clears the shared page.  Switching to DEBUG
  and back preserves the active shared page.  The DEBUG page still uses all
  28 live rows.  Vertical scroll depth is 24 rows.  This mode exists to reduce
  video BSRAM from 11 blocks to 5.  ACPU/printer input is accepted in the
  background; TERM/keyboard input is accepted while page 1 is selected.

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

A printable character at column 79 wraps to column 0 of the next row.  At the
bottom row (27 in full mode, 23 in compact mode) the display scrolls instead of
writing below the visible text area.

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

The font is an original 5x7 glyph table drawn for this project and expanded
vertically into a true 8x16 cell (rows 1..14, columns 1..5).  It covers
printable ASCII `0x20..0x7E`; other codes display as blank.  No copyrighted or
vendor font data is included.

Each framebuffer cell is `{attr[7:0], char[7:0]}`:

* `attr[7]`: status-bar background;
* `attr[6]`: reverse-video cursor;
* `attr[1:0]`: palette index (0 light gray, 1 green, 2 cyan, 3 amber).

ACPU text is green, TERM text cyan, DEBUG text amber, and the status bar is
white on dark blue.  Full mode stores the attribute with the character in the
page rings.  Compact mode stores only `{generation, char}` and derives the
attribute from the selected page and cursor position.

## Memory / block-RAM style

Full mode (`COMPACT_PAGES=0`):

* Canonical framebuffer: 80x30 x 16 bits = 38.4 Kb.
* ACPU page ring: 28x80 x 24 bits = 53.76 Kb (`{generation, attr, char}`).
* TERM page ring: 28x80 x 24 bits = 53.76 Kb.
* Page text is written into the ring; scrolling advances the row top instead of
  copying 2240 cells.  An 8-bit generation tag per physical row invalidates the
  row that becomes the new bottom line, so no erase pass or write stall is
  needed.
* All storage processes are single-clock `always_ff @(posedge clk)` with no
  asynchronous reset.  The arrays themselves are not reset; a 2240-cycle
  initialization writes spaces into both page rings after reset.

Compact mode (`COMPACT_PAGES=1`):

* The canonical framebuffer remains 80x30 x 16 bits.
* One shared text page: 24x80 x 16 bits = 30.72 Kb
  (`{generation, char}`).  The generation byte invalidates the row that becomes
  the new bottom line, so scroll still needs no erase pass.
* ACPU and TERM use the same page and cursor.  A switch between page 0 and
  page 1 clears the shared page; a switch to/from DEBUG preserves it.
* Text rows are 2..25.  Rows 26..29 are blank for ACPU/TERM; the DEBUG page
  still generates rows 2..29.

In both modes, the renderer rewrites all 2400 framebuffer cells during vertical
blanking, so the visible image is stable while it is scanned.

## Integration

### PHY

```systemverilog
besm6_video_text #(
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

Generic `synth_gowin -family gw5a -top besm6_video_text -noiopads` with Yosys
0.71+140, 0 problems in both modes:

| Mode | BSRAM | LUT1..LUT4 | ALU | DFF/DFFRE/DFFSE | MUX2_LUT5..8 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full (`COMPACT_PAGES=0`) | 11 (3 `DPX9B` + 8 `SDPX9B`) | 5,236 | 1,395 | 1,094 | 712 |
| Compact (`COMPACT_PAGES=1`) | 5 (`5 DPX9B`) | 3,849 | 1,055 | 760 | 534 |

This is a block-RAM inference and cell-count estimate only; it is not
placement, routing, fmax or a Gowin fit result.  The exact memory split is
tool-dependent.

### Does the Tang 60K budget fit?

Using the stated budget of 96 BSRAM for the 32K main memory and 3 for the SD
cache:

* full video: 96 + 3 + 11 = **110 / 118 BSRAM**, 8 blocks left;
* compact video: 96 + 3 + 5 = **104 / 118 BSRAM**, 14 blocks left.

So compact video fits the BSRAM budget with 14 blocks of headroom.  This is a
BSRAM count only; it is not a complete place-and-route, timing or board-fit
result.

## Tests

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m pytest tests/test_besm6_video_text.py -q
```

The simulation covers ACPU transliteration, terminal write/wrap/scroll, page
switching, status/CPI formatting, all debug fields, the terminal cursor,
640x480 hsync/vsync/de timing, and a nonzero RGB stream with no non-black
pixels outside `de`.  The compact testbench additionally covers the shared
24-row page, clear-on-text-page-switch, preserve-on-debug-switch, compact
scroll, cursor and real-timing pixel stream.

Result (2026-12-04): **10 passed**; the testbenches print
`TB_BESM6_VIDEO_TEXT DONE errors=0` and
`TB_BESM6_VIDEO_TEXT_COMPACT DONE`.  Verilator 5.055 `--lint-only -Wall`
reports 0 warnings in both parameterizations.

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
  it.  Text depth is 24 rows (2..25), with rows 26..29 blank for text pages.
