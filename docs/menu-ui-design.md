# BESM-6 Tang monitor menu — UI design and implementation contract

Status: **design + build contract**, not a hardware capture.  This defines the
80×30 text UI for the Tang monitor: the SD/FAT image menu and the four monitor
views.  It is the reference for the arrow-menu and debug/mem RTL agents.

## 1. Principles

- **Simple.** One list, one cursor, one primary action (Enter = load).
- **Precise.** Exact 8.3 name, size, sector count, load address, status code.
  No decorative or invented data.
- **Detailed.** The selected item has a detail pane; every state has a
  specific message, including the cause of an error.
- **Consistent.** Fixed columns, fixed key map, fixed palette, no color-only
  information (cursor `>`, `ERR`, `[SEL]`).

## 2. Information architecture (2-bit page select)

| Page | Screen | Enter from |
|---:|---|---|
| 0 | ACPU line printer | F1 / boot default |
| 1 | TERM terminal (input + cursor) | F2 |
| 2 | DEBUG registers; `M` toggles MEMORY dump | F3 |
| 3 | MENU: SD/FAT image selection | F4 / boot |

- **F1–F4** select pages; **Arrows** move/scroll; **Enter** load/confirm;
  **R** rescan; **Esc** cancel/back.
- The MENU is a page, not a modal: after a successful load the machine switches
  to ACPU/TERM; Esc returns to ACPU.
- The MEMORY dump is a **sub-view of DEBUG** (`M` toggles registers/memory), so
  the 2-bit page selector stays 0–3.

## 3. Grid, palette, typography

- Default 80 columns × 30 rows, 8×16 glyphs; rows 0–1 status, row 2 separator,
  rows 3..26 content, rows 27–29 footer.  The `WIDE128` mode is 128×48 cells
  of 5×10 pixels; the menu can use the same 128×48 grid, and the АЦПУ page is
  128 columns wide (see §10).
- Palette: ACPU green, TERM cyan, DEBUG/MEM amber, MENU white/amber,
  status white on dark blue, error red/orange.
- ASCII only in the 8×16 font (`-`, `=`, `|`, `#`, `>`): no missing glyphs.
- Uppercase headers; FAT 8.3 names are uppercase.

## 4. MENU layout (80 columns)

```text
BESM-6  TANG 60K/138K  SD/FAT  MENU
SD OK  FAT16  CARD 0  194 JOBS  980 MB FREE
MENU 194   PAGE 1/5   SELECT IMAGE   ESC CANCEL
--------------------------------------------------------------
 #  NAME         TYPE  SIZE   SECT  LOAD
>1  AI01.DUB     DUB   1 KB   2     100000
 2  AI02.DUB     DUB   1 KB   2     100000
 3  AI03.DUB     DUB   1 KB   2     100000
 ...
--------------------------------------------------------------
 SELECTED 1/194  AI01.DUB
 DETAILS  NAME AI01.DUB   TYPE DUB
          SOURCE ai/01_perceptron.dub
          SIZE 1 KB / 2 SEC   LOAD 100000
          CRC OK   STATE READY
 ENTER load   UP/DOWN select   PGUP/PGDN page   HOME/END
 R rescan   ESC cancel
 ...
F1 ACPU  F2 TERM  F3 DEBUG  F4 MENU
```

Columns: cursor 0, `#` 2, name 4..15, type 17..20, size 22..27, sectors
29..33, load 35..40.  The list is full width; the selected-item details are a
**separate block below the list**, not a side-by-side pane, so no column can
collide.  Only the selected row is highlighted; the cursor is also `>` so
color is redundant.  `LOAD` is a BESM-6 address in octal; `SECT`/`SIZE` are
decimal.  The card holds **all 194 `.dub` examples**; the list is paged
(`PAGE n/m`), not truncated.  `SOURCE` maps the 8.3 name back to the original
`examples/...` path from the manifest.

## 5. States and exact messages

| State | Status line | Body |
|---|---|---|
| SCAN | `SD OK  SCANNING ...` | `READING FAT16/32 ROOT` |
| LIST | `SD OK  FAT16  CARD 0  N JOBS` | the list |
| LOAD | `LOADING <NAME>` | progress bar + `SECTOR n/m` + `ADDR` |
| DONE | `DONE <NAME>` | `ENTER: RUN   R: RESCAN` |
| EMPTY | `SD OK  FAT16  0 JOBS` | `NO .DUB IMAGES` + `BASE 24576` |
| ERR_FAT | `ERR  FAT NOT FOUND` | `CHECK CARD / BASE 24576` |
| ERR_NO_DUB | `ERR  NO .DUB` | `FILES MUST BE 8.3 *.DUB` |
| ERR_READ | `ERR  SECTOR n` | `CARD REMOVED OR I/O ERROR` |
| CARD_REMOVED | `ERR  CARD` | `INSERT CARD, R RESCAN` |

Loading progress uses only real counters (`sector`, `sectors`, `bytes`); no
fake percentages are shown if the total is unknown.

## 6. Key map

| Key | MENU | DEBUG | MEMORY | TERM | Global |
|---|---|---|---|---|---|
| Up/Down | move cursor (wrap) | — | address ∓ row | — | — |
| PgUp/PgDn | page the list | — | address ∓ page | ACPU scrollback (half screen) | — |
| Home/End | first/last | — | — | ACPU oldest/newest | — |
| Enter | load selected | — | — | send line | — |
| R | rescan | — | refresh | — | — |
| P / E | — | — | jump to PC / EA | — | — |
| N | — | — | jump to selected M; advances M1..M15 | — | — |
| M | — | toggle MEM | toggle registers | — | — |
| Esc | cancel → ACPU | — | close MEM | — | — |
| F1..F4 | pages | pages | pages | pages | page select |

## 7. `.DUB` vs `.JOB` contract

**Target (native).**  The card is an ordinary FAT16/32 volume.  The folder
holds `.dub` **text** jobs plus the OS/translator tapes (`monsys.9`, `b.7`,
`librar.12/37`, `bemsh.739`).  The loader writes the selected `.dub` text to
the job drum in COSY; the machine boots MONSYS, which compiles the text with
its built-in translators.  No host compiler is required.

**Current / fallback (proven, hosted).**  For the 60K MIN and early bring-up
the card carries host-prepared, pre-encoded `.JOB` images (the host converts
`.dub` with the C#/COSY path); the FPGA loads the image directly.  Native
MONSYS boot is not yet proven.  The on-board menu lists 8.3 `*.DUB`/`*.JOB`
entries in both cases.

The card image contains **all 194 `.dub` examples** from
`C:\projects\besm6.net\examples` (recursive; 194 files, 460,384 B).  The FAT
root holds 194 entries; a host-side manifest (and optionally `MANIFEST.TXT`)
maps each 8.3 name to the original `examples/...` path, shown as `SOURCE` in
the detail block.  The list is paged (`MENU 194`, `PAGE n/m`), never
truncated to F1/F2/F3.

Prototype note: the current simulation image uses a FAT partition plus a raw
media map at LBA 24576; the target is a plain FAT folder.  The prototype
layout is a bring-up shortcut, not the shipping contract.

## 8. Implementation notes

- The menu list/cursor/state live in the SoC/loader clock; CDC to the pixel
  domain through a small bundled-data channel (reuse `besm6_cdc_bundle` or a
  dedicated menu CDC).  No unsynchronized multi-bit crossing.
- The video core adds the MENU page (page 3) and a `DEBUG` register/memory
  sub-mode; the 8×16 font and the 80×30 framebuffer are unchanged.
- The loader/arbiter (`besm6_sd_loader_top`, `besm6_sd_arbiter`) stays the
  owner of the SD bus; the menu only selects and requests a load.
- Exact status texts above are part of the test contract; tests compare the
  transcript, not pixels.

## 9. Numeric formatting (octal)

All DEBUG register and MEMORY dump values are **octal, grouped by three
digits from the right**; the most significant group may be shorter.  No hex
on the DEBUG/MEM pages.

Index/register **numbers** follow the textbooks/TО: **decimal `M0..M15`**
(`M15` is the stack pointer; `M0` is the constant zero and is not a normal
index).  Do **not** use hex labels `MA..ME`.  Only the numeric **values** are
octal.

| Field | Digits | Example |
|---|---:|---|
| 48-bit (A/Y, IR/opcode, PTE) | 16 | `0 000 000 000 000 000` |
| 64-bit (RET, CYC) | 22 | `0 000 000 000 000 000 000 000` |
| 15-bit (C/K/H, M0..M15, PC/EA) | 5 | `00 000` |
| 6-bit R | 6 bits + octal | `101 010 = 52` |
| 6-bit IRQ | 2 | `00` (one 2-digit group; no padding) |
| 3-bit stage / 1-bit flags | 1 | `0` / `1` |
| memory address | varies | 15-bit `00000` (5), 16/17-bit `000000` (6), media 21-bit `0000000` (7) |
| memory row | — | `000000  0 000 000 000 000 000  …` (3 words per 80-col row; 5 per 128-col row) |

C is the **15-bit register value** plus `ACT`; R shows all six named bits in two
groups of three and the two-digit octal equivalent.  The DEBUG page is
one-register-per-line at 128 columns.  At 80 columns the same main block stays
in the left column and the auxiliary block moves to a second column (separator
at column 38), because 36 lines do not fit in 28 rows.

The octal digit count is the **exact field width**: 48→16, 64→22, 15→5,
6→2, 3→1, 1→1.  Group by 3 from the right for readability; the leading group
is 1–2 digits.  **Never pad to a multiple of 3** (do not print an 18-digit
48-bit word or a 6-digit 15-bit address).  Grouping is a separator, not a
leading zero.  A negative register is shown as its raw two's-complement
48-bit pattern, not a sign.  Register numbers remain decimal `M0..M15`; only
values are octal.

`RET`/`CYC` in the status bar are octal too; `CPI` may stay decimal/hex if it
is labelled.  If a 48-bit octal field and its neighbour do not fit on one
80-column row, use one field per row.

### Incremental cost, compact 60K profile

Measured with `synth_gowin -family gw5a` on `besm6_tang_video_ui`
(`COMPACT_PAGES=1`, module mapping only, not a fit):

| Build | LUT1-4 | BSRAM |
| --- | ---: | ---: |
| pre-debug wrapper (`44c0aff`, MENU + 6-bit row) | 6,898 | 5 `DPX9B` |
| DEBUG/MEMORY wrapper | 11,446 | 7 (5 `DPX9B` + 2 `SDPX9B`) |
| **delta** | **+4,548** | **+2 `SDPX9B`** |
| idle-cycle debug mux (`besm6_mem_debug_mux`) | +21 | 0 |
| **total debug/mem delta** | **+4,569** | **+2** |

The main memory stays single-port (96 BSRAM); the rejected second read port
mapped to 192 `DPB` and did not fit the 60K.  Applying the delta to the measured
60K baseline (47,805 LUT1-4 / 111 BSRAM) gives **52,374 / 113**, inside the
**59,904 / 118** budget (7,530 LUT1-4 and 5 BSRAM headroom).

## 10. АЦПУ-128: 128-column printouts

The АЦПУ line is **128 characters**.  The implemented monitor grid is 80×30
(default) or 128×48 (`WIDE128`), so the АЦПУ page must **not reflow/wrap** the
line at 80 columns.  Two configurations:

- **Window mode (60B, 80 columns).**  The АЦПУ page stores the full
  128-character line buffer and shows an 80-column viewport on the existing
  80×30/8×16 grid.  `←/→` scroll by 8/16 columns, `Home/End` jump; the status
  shows `COL nnn-nnn/128`.  The 8×16 font is unchanged and the video core
  stays 5 BSRAM.  No character is lost; the line structure is preserved.  The
  window is a wrapper/UI feature; it is not implemented in the current video
  core.
- **Full mode (138K, 128 columns).**  A **5×10** glyph cell
  (`128×5 = 640 px`, `48×10 = 480 px`) shows all 128 columns and 48 rows on
  640×480.  A 128-character record fills exactly one text row and `0xFE`
  advances to the next row with no blank line.  The core is `WIDE128=1`;
  mapping is **18 BSRAM** for the full three-page history and **9 BSRAM** for
  a single shared page.  The 138K (340 BSRAM) has room; the 60B compact video
  (5 BSRAM) uses window mode instead.

The print path writes a 128-character record; `0xFE` ends the record.  The
line buffer/ring wraps at 128, never at 80.  In the implemented full-wide core
the other pages (TERM/DEBUG) use the same 128×48 grid; the status bar keeps
its left-aligned fields and has 48 extra blank columns.  The DEBUG register
page uses one register per line at 128 columns and the documented second-column
fallback at 80 columns; the MEMORY sub-view uses five 48-bit words per row
(address + 5×21 + separators fits 128 columns) and 24 data rows.  The 80-column
build keeps three words per row and 16 data rows.  The АЦПУ ring retains two
visible pages (92 rows at 128×48, 56 at 80×30 full): PgUp/PgDn move half a
screen, Home/End jump to oldest/newest, and compact mode has only its 24-row
page.  The print stream can also be captured to SD/UART for a full 128-column
printout.

## 11. Non-claims

- No hardware monitor, SD card, or board validation.
- Native MONSYS boot / on-FPGA `.dub` text compilation is **not yet proven**;
  the proven path is hosted/pre-encoded `.JOB`.  The target is the native path.
- No HDMI in the OSS flow; VGA pin map remains placeholder until verified.
