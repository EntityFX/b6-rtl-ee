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
| `sv/rtl/video/besm6_video_text.sv` | Timing generator, framebuffer, page buffers, renderer, status/debug UI, CPI divider; `WIDE128` selects 80x30/8x16 or 128x48/5x10 |
| `sv/rtl/video/besm6_font8x16.sv` | Original 5x7 glyphs expanded to an 8x16 cell (ASCII) |
| `sv/rtl/video/besm6_font5x10.sv` | Same 5x7 glyphs in a 5x10 cell (rows 1..7; 3-row gap) for the 128x48 grid |
| `sv/rtl/video/besm6_video_pkg.sv` | Optional packed debug-bundle typedef for integrators/testbenches |
| `sv/tb/tb_besm6_video_text.sv` | Icarus testbench (fast functional instance + real 640x480 instance) |
| `sv/tb/tb_besm6_video_text_compact.sv` | Compact-mode testbench (shared page, real timing/pixels) |
| `sv/tb/tb_besm6_video_text_wide.sv` | WIDE128 testbench: 128-char record, 128-column wrap/scroll, 5x10 line/glyph pixel capture, real timing |
| `sv/tb/tb_besm6_video_text_scroll.sv` | Directed 200-record ACPU scrollback test (92/56-row rings, PgUp/Home/End, freeze) |
| `tests/test_besm6_video_text.py` | Pytest source checks and simulation assertions for the 80x30 and compact modes |
| `tests/test_besm6_video_text_wide.py` | Pytest checks for the 128x48 mode, including module-level synthesis |
| `tests/test_besm6_video_text_scroll.py` | Pytest directed check of the ACPU scrollback ring (128x48 and 80x30 full) |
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
| `ACPU_HIST_PAGES` | 2 | Full-mode retained ACPU pages (2 = 92 rows at 128x48, 56 at 80x30); compact ignores it |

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
| 2 | DEBUG (registers) | live `dbg_i` and status inputs; `mem_view_i=1` selects the MEMORY sub-view |
| 3 | MENU | reserved for the arrow-menu SD/FAT image menu |

The MEMORY dump is a **sub-view of DEBUG**, selected by `mem_view_i` (the `M`
key in the Tang integration).  It uses `dump_base_i`, `dump_rdata_i`,
`dump_valid_i` and `dump_idx_o`.  Page 3 stays free for the arrow-menu page.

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
  or MEMORY and back preserves the active shared page.  The DEBUG and MEMORY
  pages are generated from live data and use all live text rows.  Vertical
  scroll depth is 24 rows.  The 80-column compact mode is the 5-BSRAM 60B
  profile; the 128-column compact mode is a 138K single-page option (9 BSRAM)
  and must not be used for the 60B build.  The MEMORY window adds one small
  pixel-clock RAM in the integration wrapper.  ACPU/printer input is accepted
  in the background; TERM/keyboard input is accepted while page 1 is selected.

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
text area.  The ACPU page is a circular row ring; full mode retains
`ACPU_HIST_PAGES` visible pages (default **2**): **92 rows at 128x48** and
**56 rows at 80x30**, of which 46/28 are on screen.  Compact mode keeps its
single 24-row ring and has no off-screen history.

PgUp/PgDn move half a screen through the retained history; Home jumps to the
oldest retained window and End returns to the newest.  While the view is
offset, new output advances the view offset so the reviewed window stays put;
once the history ring is full the oldest rows are recycled.  Scrolling is
implemented for full mode at both 80x30 and 128x48; compact mode ignores the
scroll keys.  The directed test `tb_besm6_video_text_scroll` feeds 200 records
and checks PgUp/Home/End, freeze-on-new-output and oldest-row drop in both full
geometries.

The extra wide ring is 46 x 128 x 24 = 141,312 bits.  Module-level
`synth_gowin` mapping of `besm6_video_text` measures **12 DPX9B + 12 DPB**
for `ACPU_HIST_PAGES=2` versus **18 DPX9B** for one page, i.e. **+6 BSRAM
blocks**.  The 138K device has **340 BSRAM blocks** (nextpnr GW5AST-138C
chipdb / `docs/boards.md`); the running full-machine figure is 213 blocks,
so 219/340 is the arithmetic after this change.  This is module mapping, not
a full-machine fit, P&R or timing claim.  More history is available by setting
`ACPU_HIST_PAGES`; 4 pages adds another 46-row ring (about +6 blocks at this
mapping) and still fits the block budget, but only 2 pages are enabled by
default.

The print path is the GOST stream from `besm6_print`: `0xFE` ends a record and
`0xFD` clears the page.  The capture bench feeds a scripted 160-record
MONSYS/assem.dub-style listing: the early frame shows the listing head, the
newest frame shows records 114..159 with `STOP`, and the Home frame shows the
retained history window 68..113.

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
BESM-6  UP HH:MM:SS  RET 0 104 421 464 212 531 473 610  CPI(h) 0008
CORE PIPE  SD OK  FAT NO  RUN   PAGE 3 MEM   CYC 1 146 525 674 633 573 577 400
```

* `UP` is the uptime from the `clk_hz_i` divider (24-hour wrap).
* `RET` and `CYC` are 64-bit **grouped octal**, 22 digits, MSB first, updated
  live.  A 64-bit field is `0 000 000 000 000 000 000 000`.
* `CPI(h)` is a 4-digit **hexadecimal** average `cycles / retired`, computed by
  a 64-step sequential divider once per 1 Hz tick.  It saturates at `FFFF`; a
  zero retired count displays `0000`.  The `(h)` label makes the base explicit
  now that the counters are octal.
* `CORE` is `PIPE` when `core_mode_i=1`, otherwise `GOLD`.
* `SD` and `FAT` show `OK` or `NO` from `sd_ok_i` / `fat_ok_i`.
* The state field is `TRAP`, `HALT` or `RUN `.
* `PAGE` shows the current page number and name (`ACPU`, `TERM`, `DBG`, `MEM`).

### Number format

All DEBUG/MEMORY register and memory values use the BESM-6 monitor convention:
octal, grouped in threes from the right, with the leading group shortened to the
exact field width (never padded to a multiple of three).

| Field | Digits | Example |
| --- | ---: | --- |
| 48-bit A/Y/IR/PTE | 16 | `0 000 000 000 000 000` |
| 64-bit RET/CYC | 22 | `0 000 000 000 000 000 000 000` |
| 15-bit C/K/H/M/PC/EA | 5 | `00 000` |
| 6-bit R | 6 bits | `101 010` (`= 52` octal) |
| 6-bit IRQ | 2 | `00` |
| 3-bit stage / 1-bit flag | 1 | `0` / `1` |
| 15-bit main-memory address | 5 | `00000` |
| 16/17-bit main-memory address | 6 | `010000` |
| 21-bit media address | 7 | `0100000` |

R is shown as **all six bits in two groups of three** plus its two-digit octal
value; the bits are the `R` register described in the textbook (§4): bit 6 =
normalization lock, 5 = rounding lock, 4/3/2 = logic/multiply/add group, 1 =
overflow-interrupt lock.  C is the real **15-bit change register value** plus
the separate `ACT` (apply-C) flag, not the one-bit carry/active state.  K and
H are printed as 15-bit fields; the core stores H as the one-bit half-word
selector, zero-extended into that field.  Register indices stay decimal
(M0..M15).  Memory-dump words use the same 48-bit 21-character form; the
80-column page shows three words per row and the 128-column page five.

Register **indices remain decimal**: M0..M15.  M0 is the architectural
constant zero and is shown as `M0   00 000`; the 225-bit bundle carries
M1..M15.  M15 is the stack pointer.  Only values are octal.

## Debug page

The DEBUG page follows the historical monitor/dialog practice of
**one register per line** and shows the main registers first, then the auxiliary
state after a separator.  It is **pre-rendered**: `debug_char` / `mem_char` /
`menu_char` run in a small format engine while the framebuffer renderer is
idle, and the vblank scan reads a shared 16-bit `page_ram` exactly like the
ACPU/TERM rings.  The pixel scan path no longer evaluates the formatter muxes.
Values are grouped octal (see the number-format table); register numbers are
decimal M0..M15.  Layout at 128x48:

```text
BESM-6 DEBUG
A 0 022 150 531 704 653
Y 7 755 627 246 073 124
R 101 010 = 52
C 11 064 ACT 1
K 00 012
H 00 365
M0   00 000
M1   00 001
...
M15  00 017
----------- AUXILIARY -----------
PC 11 064
EA 00 000
STG 3
IRQ 05
MMU 1
IR 0 443 212 636 115 274
PTE 0 000 000 000 137 357
RET 0 104 421 464 212 531 473 610
CYC 1 146 525 674 633 573 577 400
CPI(h) 0008  CORE PIPE  SD OK  FAT NO
HALT 0 TRAP 1 PAGE 2 DBG
R bits 6..1: NORM ROUND LOG MUL ADD OVFL
C = 15-bit change register; ACT = apply flag
M0 = 0 (CONSTANT ZERO, NOT AN INDEX)
```

At 128 columns that is 38 text rows, well inside the 46 rows below the status
bar.  The 80-column geometry has only 28 text rows, so it uses the documented
**second-column fallback**: A/Y/R/C/K/H and M0..M15 stay one-per-line in the
left column (rows 0..22), and the auxiliary block moves to the right column at
column 40 with a `|` separator at column 38.  Every register still has its own
line; no line carries two unrelated registers.

A/Y are 48-bit octal (16 digits / 21 characters), grouped in threes (the
project contract, *not* the Android formatter's 4x4 grouping).  K/H/C/M/PC/EA
are 15-bit (5 digits / 6 characters); R is six bits in two groups of three plus
the two-digit octal equivalent.  C is the 15-bit value plus `ACT`; the one-bit
apply flag is not substituted for the register.  IR/PTE are 48-bit; RET/CYC are
64-bit confined octal; IRQ is 6-bit; stage is 3-bit; MMU fault, halt and trap
are one bit.  M0 is the constant zero; the bundle carries M1..M15.  M15 is the
stack pointer.

### Historical note

The available textbook sources (`fortran-1976/01-besm6.md` §3-§4 and
`09-execution-madlen.md`) describe A/Y as 48-bit, R as six named bits, C and
M1..M15 as 15-bit, and print R in octal (for example `23B`); they do not
contain a complete old monitor dump layout.  The modern register dialog in
`besm6.net/src/Besm6.Android/Services/RegisterFormatter.cs` is the closest
one-register-per-line reference: K/C address rows, one A/Y row each, R as a
two-digit octal field, a separate ApplyC line, and one M per line.  The
project's grouped-by-three contract and the two-group R bits above are display
choices layered on those descriptions, not a claim about one exact historic
printout.

## MEMORY page (DEBUG sub-view)

The MEMORY page is a pure view inside DEBUG (`mem_view_i=1`).  The integration
reads the SoC main memory through the idle-cycle debug mux and presents a
48-word window:

```text
BESM-6 MEMORY DUMP  BASE 00020  PC 00 020  EA 00 000
ADDR     +0                    +1                    +2
00020  0 022 150 531 704 653  7 755 627 246 073 124  0 000 000 000 000 001
00023  0 000 000 000 125 715  . ... ... ... ... ...  . ... ... ... ... ...
...
```

* 16 data rows x 3 words, 48 words per window.  Row stride is 3 words.
* The address is octal at the view's width: 5 digits for a 15-bit main memory,
  6 digits for 16/17-bit, 7 for a 21-bit media view.
* The dot cells in the example are octal-group placeholders for a word the test
  did not initialise; a real page shows `0 000 000 000 000 000` for zero.
* Controls and the seam are documented in
  [`menu-ui-design.md`](menu-ui-design.md) §9 and
  [`tang-video-ui.md`](tang-video-ui.md) §CDC.

## Debug bundle

The core takes one flat 575-bit `dbg_i` bus.  `besm6_video_pkg.sv` provides the
matching packed `besm6_video_dbg_t` for wrappers and tests.  The field order
(both representations) is:

| Bits | Field |
| --- | --- |
| `[574:527]` | `a` (48) |
| `[526:479]` | `y` (48) |
| `[478:431]` | `k` (48) |
| `[430:383]` | `h` (48) |
| `[382:335]` | `opcode` / IR (48) |
| `[334:287]` | `pte` (48) |
| `[286:62]` | `m` (M1..M15, 15 bits each, M1 in `[76:62]`) |
| `[61:47]` | `pc` (15) |
| `[46:32]` | `ea` (15) |
| `[31:26]` | `r` (6) |
| `[25:20]` | `irq` (6) |
| `[19:17]` | `stage` (3) |
| `[16:2]` | `c_o` (15-bit change register C) |
| `[1]` | `c_active` (apply-C flag; was the old 1-bit `c`) |
| `[0]` | `mmu_fault` |

The M field is M1..M15 (15 registers); M0 is the constant zero and is not
carried.  This matches `besm6_arch_regs.sv`, which packs `m_q[1]..m_q[15]`.
The Tang packing/CDC and the testbenches carry the same 575-bit bundle;
`besm6_tang_video_ui` takes a 15-bit `c_i` plus `c_active_i`.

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
white on dark blue.  Full mode stores the 2-bit palette index with the
character in the page rings; the bar/cursor flags live only in the
framebuffer.  Compact mode stores `{generation, char}` and derives the
attribute from the selected page and cursor position.

## Memory / block-RAM style

The canonical framebuffer is `FB_COLS x FB_ROWS x 16 bits`.  `WIDE128` changes
it from 80x30 = 2,400 cells to 128x48 = 6,144 cells.  The page rings are
`PAGE_ROWS x PAGE_COLS x 18 bits` (`{generation, palette[1:0], char}`) in full
mode and `24 x CPAGE_COLS x 16 bits` (`{generation, char}`) in compact mode.
The framebuffer stores only the 12 bits the scan reads (`bar`, `cursor`,
`palette[1:0]`, `char`); both memories expand to the legacy 16/24-bit scan
word on read, so the renderer and pixel mapping are unchanged.

| Storage | 80x30 default | 128x48 wide |
| --- | ---: | ---: |
| Framebuffer cells | 2,400 | 6,144 |
| Framebuffer bits (12 stored) | 28,800 (28.8 Kb) | 73,728 (73.7 Kb) |
| Full ACPU ring cells (2 pages) | 56x80 = 4,480 | 92x128 = 11,776 |
| Full ACPU ring bits (18 stored) | 80,640 (80.6 Kb) | 211,968 (212.0 Kb) |
| Full TERM ring bits (18 stored) | 40,320 (40.3 Kb) | 105,984 (106.0 Kb) |
| Full text total (2-page ACPU + TERM + fb) | 149,760 (149.8 Kb) | 391,680 (391.7 Kb) |
| Compact page cells | 24x80 = 1,920 | 24x128 = 3,072 |
| Compact page bits | 30,720 (30.72 Kb) | 49,152 (49.15 Kb) |
| Compact 1-page total | 69,120 (69.1 Kb) | 147,456 (147.5 Kb) |
| DEBUG/MENU page RAM bits | 30 x 80 x 16 = 38,400 | 48 x 128 x 16 = 98,304 |

The DEBUG/MENU page RAM is one shared 16-bit array; 128x48 is
98,304 bits (about 6 `DPX9B`), 80x30 is 38,400 bits (about 3 `DPX9B`).  This is
an estimate; module mapping is deferred while the 8.33 MHz P&R owns the heavy
lock.  With the gathered 222/340 baseline plus status (1), ACPU scrollback (6)
and this page RAM (6), the arithmetic budget is **235/340**, 105 free.

Full mode:

* ACPU and TERM each have a private ring.  ACPU retains `ACPU_HIST_PAGES`
  visible pages (2 by default); TERM keeps the original `PAGE_ROWS` ring.
  Page text is written into the ring; scrolling advances the row top instead
  of copying the page.  An 8-bit generation tag per physical row invalidates
  the row that becomes the new bottom line, so no erase pass or write stall
  is needed.
* All storage processes are single-clock `always_ff @(posedge clk)` with no
  asynchronous reset.  The arrays themselves are not reset; an `INIT_CELLS`
  initialization writes spaces into both page rings after reset (`2240` in the
  default geometry, `5888` in the wide geometry).
* `128x48` full mode is a **138K** configuration: the stored framebuffer is
  73.7 Kb, and three pages total 285.7 Kb.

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
  .COMPACT_PAGES(1'b1),
  // Full mode retains two visible ACPU pages (92 rows at 128x48);
  // compact mode ignores this and keeps its 24-row page.
  .ACPU_HIST_PAGES(2)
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
live RET/CYC and debug fields.  DEBUG/MENU are snapshotted by the page-RAM
format pass before the vblank render; a very recent live-register change can
therefore appear one frame later than in the old combinational scan.

## BSRAM / timing note

The DEBUG/MENU page RAM is **98,304 bits** at 128x48 (about **6 DPX9B**) and
38,400 bits at 80x30 (about **3 DPX9B**).  This is an estimate, not a mapped
result: module-level Yosys is deferred while the 8.33 MHz P&R owns the heavy
lock.  The page formatter runs three clocks per cell (18,432 clocks for wide)
and the framebuffer scan 6,144 clocks, fitting inside the ~36,000-clock
vblank.  fmax is **not measured** until the next routed build.

## Resource estimate

Generic `synth_gowin -family gw5a -top besm6_video_text -noiopads` with the
current OSS CAD Suite (Yosys/slang), 0 problems in all four modes.  These are
core-only mapping counts, not wrapper or full-SoC counts:

| Geometry | Mode | BSRAM | LUT4 | ALU | DFF/DFFRE/DFFSE |
| --- | --- | ---: | ---: | ---: | ---: |
| 80x30, 8x16 | Full (`COMPACT_PAGES=0`, 2-page ACPU) | 11 `DPX9B` | 5,085 | 2,486 | 94 / 1,230 / 11 |
| 80x30, 8x16 | Compact (`COMPACT_PAGES=1`) | 5 `DPX9B` | 3,967 | 1,070 | 61 / 689 / 8 |
| 128x48, 5x10 | Full (`COMPACT_PAGES=0`, 2-page ACPU) | 12 `DPX9B` + 12 `DPB` | 6,468 | 3,259 | 96 / 1,669 / 11 |
| 128x48, 5x10 | Compact (`COMPACT_PAGES=1`) | 9 `DPX9B` | 4,116 | 1,252 | 65 / 692 / 8 |

The earlier 80x30 full note recorded an 11-block split (3 `DPX9B` + 8
`SDPX9B`).  The current flow packs the same arrays into 9 larger blocks for
one page; adding the second ACPU page gives the 24-block full mapping
(12 `DPX9B` + 12 `DPB`).  The wide framebuffer stores 73.7 Kb and the
two-page ACPU ring stores 212.0 Kb; both are depth-limited (6 and 12 blocks),
so narrowing the stored width changes the primitive mix but not the block
total.  Block *counts* vary with the tool mapping, the storage capacity does
not.

This is a block-RAM inference and cell-count estimate only; it is not
placement, routing, fmax or a Gowin fit result.

### 60B vs 138K

The 60B default is the **80x30 compact** video core (5 BSRAM).  The 128x48
geometry is materially larger:

| Configuration | Video BSRAM | 60B total (96 main + 3 SD + video) | Headroom |
| --- | ---: | ---: | ---: |
| 80x30 compact (60B default) | 5 | **104 / 118** | 14 |
| 128x48 single shared page | 9 | **108 / 118** | 10 |
| 128x48 full, 2-page ACPU + TERM | 24 | **123 / 118** | -5 |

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
* **138K:** use `WIDE128=1` with `COMPACT_PAGES=0` (24 BSRAM with the default
  two-page ACPU ring).  The 138K has ample block RAM (340 BSRAM); the full
  128-column, two-page ACPU history is the intended wide build.

The 128x48 compact mode (9 BSRAM) is available as a 138K single-page option,
but it is deliberately **not** the 60B default.  These are BSRAM arithmetic
counts from mapping, not a fit, placement, routing or board result.

## Tests

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 -m pytest tests/test_besm6_video_text.py -q
python -X utf8 -m pytest tests/test_besm6_video_text_wide.py -q
python -X utf8 -m pytest tests/test_besm6_video_text_scroll.py -q
```

The simulation covers ACPU transliteration, terminal write/wrap/scroll, page
switching, status/CPI formatting, the one-register-per-line DEBUG page (and the
80-column second-column fallback), decimal M0..M15 labels, the memory-dump
page, the terminal cursor, 640x480 hsync/vsync/de timing, and a nonzero RGB
stream with no non-black pixels outside `de`.  The compact testbench
additionally covers the shared 24-row page, clear-on-text-page-switch,
preserve-on-debug-switch, compact scroll, cursor and real-timing pixel stream.
`tests/test_besm6_video_text_scroll.py` feeds 200 ACPU records and proves the
two-page ring and PgUp/Home/End windows at both 128x48 and 80x30 full.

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

Result (2026-12): **11 passed** for `tests/test_besm6_video_text.py` (including
the page-RAM/scan-path source check); the
testbenches print `TB_BESM6_VIDEO_TEXT DONE errors=0` and
`TB_BESM6_VIDEO_TEXT_COMPACT DONE`.  `tests/test_besm6_video_text_wide.py`
passes the source, simulation and core-mapping checks and prints
`TB_BESM6_VIDEO_TEXT_WIDE DONE errors=0`; the scroll test (**2 passed**: 128x48
and 80x30 full) prints `TB_BESM6_VIDEO_TEXT_SCROLL DONE errors=0`.  The separate
MEMORY-page integration test is `tb_besm6_debug_mem`; its page/key contract
lives in `docs/menu-ui-design.md`.  The VGA board suite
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
* ACPU full mode retains 2 visible pages (92 rows at 128x48, 56 at 80x30);
  PgUp/PgDn scroll half a screen, Home/End jump to oldest/newest.  Compact
  mode retains only its 24-row page and ignores the scroll keys.  The extra
  wide ring measures +6 BSRAM blocks at module level; this is not a
  full-machine fit claim.
* The 128-column compact mode is a 138K single-page option, not the 5-BSRAM
  60B build.  The 60B АЦПУ-128 path is the 80-column window proposal above and
  is not implemented in this video core.
* The wide mode changes only the character grid.  The pixel clock, syncs and
  DE are the same 640x480 timing; no board, monitor or timing closure is
  claimed.
