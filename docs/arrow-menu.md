# Arrow-key SD/FAT file menu (194-entry lean build)

Status: **simulation and module-level synthesis only.**  No board bitstream,
place-and-route, timing closure, real SD-card run or hardware claim.  The SoC
stub used by the small menu proof is `besm6_machine` (CPU + RAM + `*64` print),
not a native MONSYS OS boot.

This document covers the BSRAM-backed file list, the 194-entry example card,
the arrow/paging key map, the VGA MENU page in both video geometries, and the
proof evidence.

## 1. Key map

| Key | UART | PS/2 set 2 | Action |
|---|---|---|---|
| Up | `ESC [ A` | `E0 75` | cursor up, wraps |
| Down | `ESC [ B` | `E0 72` | cursor down, wraps |
| PgUp | `ESC [ 5 ~` | `E0 7D` | previous 8-entry page, wraps |
| PgDn | `ESC [ 6 ~` | `E0 7A` | next 8-entry page, wraps |
| Home | `ESC [ H`, `ESC [ 1 ~`, `ESC O H` | `E0 6C` | first entry |
| End | `ESC [ F`, `ESC [ 4 ~`, `ESC O F` | `E0 69` | last entry |
| Enter | `CR` / `LF` | `5A` | load selected image |
| R / r | `0x52` / `0x72` | `R`/`r` | rescan FAT root |
| Esc | bare `ESC` (20 ms timeout) | `76` | cancel, hand card to SoC |
| F1/F2/F3 | `ESC O P/Q/R`, `ESC [ 11~/12~/13~` | F1/F2/F3 | jump to slots 0/1/2 |

The same UART receiver keeps the fixed 8N1 handshake.  Menu pulses are clean
one-cycle events separate from the legacy `special_o`/`char_o` terminal path.

## 2. Menu state and BSRAM list

`besm6_file_list` is a 256 x 160-bit simple dual-port inferred BSRAM.  One
record per visible `*.JOB`/`*.DUB` 8.3 root entry:

| Bits | Field |
|---|---|
| `[87:0]` | raw 8.3 name, `name[0]` in `[7:0]` |
| `[119:88]` | first cluster |
| `[151:120]` | byte size |
| `[152]` | valid |
| `[153]` | `.DUB` flag |
| `[159:154]` | reserved |

194 x 20 bytes = 3,880 B of payload.  The 256-deep table maps to **5 x
SDPX9B** (18 Kbit blocks) in the Gowin 60B flow, not LUTs.  The menu keeps only
small counters, one selected-entry detail latch and eight visible names
(704 bits) for the video page; it does **not** keep per-entry registers.

`besm6_dub_menu` writes records sequentially during the FAT root scan, uses a
single shared read port for the selected detail and the eight-name page
snapshot, and sends `MENU n`, `SEL  n`, `PAGE n/m`, `LOAD`, `DONE`,
`ERROR`, `CANCEL` over the same UART message queue.

## 3. Host card builder

`tools/make_tang60b_sd.py --examples-dir DIR` recursively converts every
`*.dub` under `DIR` with the Python COSY/JobProgramLoader port
(`dub_loader_image.dub_job_words`, the same host path used by
`dub_loader_image.py`).  The FPGA never encodes text.

Stable 8.3 mapping:

* the 13 project-doc examples keep readable names (`ALGOL`, `ASSEM`,
  `BFIBON`, `BHELLO`, `BEMSH`, `DHRYB`, `DHRYBL`, `DHRY1`, `DHRY10`,
  `FOREX`, `FORTRAN`, `FTN`, `PASCAL`);
* other root files use their sanitized/truncated stem with a numeric collision
  suffix;
* files below a known subdirectory use `PREFIXnnn.DUB`
  (`AI001`, `GAME001`, `LMAD001`, `TEST001`, ...).

The full 194-name mapping is in
[`arrow-menu-194-manifest.txt`](arrow-menu-194-manifest.txt).  The same list is
written to `MANIFEST.TXT` on the card (`8.3-name<TAB>source-path`).

### Production image

```powershell
python tools/make_tang60b_sd.py `
  --examples-dir C:\projects\besm6.net\examples `
  --no-media --sd-size-mb 32 `
  --out out/tang60b/all194/sd.img --force
python tools/make_tang60b_sd.py --list out/tang60b/all194/sd.img
```

Result (host tool, measured):

* 194 `.dub` files, 460,384 source bytes;
* 421,632 encoded bytes (COSY host conversion; max single image 30,120 B);
* 32 MiB image (`33,554,432` bytes, 65,536 sectors);
* FAT partition at LBA 2048, media base LBA **24,576**;
* FAT16 root used **196 / 512** entries (194 `.DUB` + `MANIFEST.TXT` +
  `LAYOUT.TXT`);
* free FAT space **10,807,296 bytes** (21,108 sectors);
* default drum-1 preload is `AI001.DUB` (first lexical 8.3 name).

For the explicit proof card, a compact 2.25 MiB image is used (`BASE_SECTOR =
4096`, partition 1..4095, media truncated to 512 sectors) so the Icarus bench
does not need a 32 MiB card model.  It still contains all 194 entries.

## 4. Transcript and 194 proof

A successful 194-entry run prints, among the normal trace:

```text
MENU 194
PAGE 25/25
LOAD  
DONE  
```

The proof selects the **last** entry (End), which is `WRCARD.DUB`, and checks
the loaded media words against the host-encoded file:

* source `wrcard.dub`, 1,487 bytes;
* encoded 1,308 bytes / 218 words;
* sha256 `1c2f73033b7c44f6...` (full value in the generated manifest);
* all 218 words match both the card model and the post-handover media port.

Because the real example is a COSY job script, not the five-word SoC-stub
program, the 194 proof sets `+SKIPSOC`.  The separate 3-job proof still runs
the SoC stub and prints `MENU_BOOT_PROGRAM chars=3 2d 42 fe`.

Reproduction (compact proof card):

```powershell
python tools/make_tang60b_sd.py --examples-dir C:\projects\besm6.net\examples `
  --no-media --base-sector 4096 --partition-lba 1 --partition-sectors 4095 `
  --media-sectors 512 --out "$env:TEMP\opencode\menu194\card194.img" --force
# Convert card194.img to one reversed 4096-bit sector per line, build
# expect-WRCARD.hex from MANIFEST.TXT, then compile with tb_besm6_menu_194.sv.
```

Recorded result:

```text
MENU_BOOT_SCAN jobs=194 state=2
MENU_BOOT_SELECT deep=1 selected=193 of 194
MENU_BOOT_DONE state=5 owner=2 selected=193
MENU_BOOT_CARD words=218
MENU_BOOT_MEDIA words=218
MENU_BOOT_SOC skipped=1 (real .dub job image)
TB_BESM6_MENU_BOOT PASS mode=deep
```

The 194 card check exposed a testbench bug: `card_word()` assumed a 6-byte
word never crosses a 512-byte sector boundary.  It now resolves each byte's
sector.  It also exposed a real loader bug: `besm6_job_image_loader` consumed
the first byte of the next beat twice when `beat_ready` was registered.  A
one-cycle `beat_gap_q` after byte 511 fixes it; this affects any file longer
than 512 bytes.  These were fixed, not masked.

## 5. VGA MENU page, both geometries

Page 3 of the 2-bit selector is `MENU`.  While `menu_active_i` is high the
video wrapper forces page 3; after handover it returns to the normal
ACPU/TERM/DEBUG page.  The page shows:

* title `BESM-6  SD/FAT  select image`;
* eight rows per page, each a stable 8.3 name with `>` on the cursor row;
* `STATE <state>  FILES <n>  SEL <n>  PAGE <n>/<m>`;
* `UP/DOWN select   PGUP/PGDN page   ENTER load   R rescan   ESC cancel`;
* `F1/F2/F3 shortcuts   HOME/END first/last`;
* `SD OK  FAT OK  PAGE 3 MENU`.

Only the eight visible names, cursor, count, page and state cross the existing
bundled-data CDC.  No per-entry list crosses the clock boundary.

`tb_besm6_video_menu.sv` checks the framebuffer in both geometries:

```text
TB_BESM6_VIDEO_MENU PASS geometry=0   (80x30, 8x16)
TB_BESM6_VIDEO_MENU PASS geometry=1   (128x48, 5x10)
```

It checks the title, list names, cursor row, status, both footer lines, no
undefined framebuffer cells and no X pixels in one full frame.  The
font-128 geometry from `feat/font-128` is retained; the menu uses rows 0..22
in either geometry.

Full-frame simulation captures are in
[`docs/images/sim/`](images/sim/manifest.txt):
`menu-80x30-sim.png` and `menu-128x48-sim.png` (simulation render, not a
hardware capture).  The captures use a simulated 194-entry FAT-OK snapshot;
no SD card or FAT scan is present in the bench.  The 128x48 capture exposed a
5-bit row truncation in `menu_char`/`menu_attr` that repeated the top of the
menu in rows 34..47.  The row width is now tied to `ROW_W`, the caller passes
the 6-bit renderer row unchanged, and the canonical framebuffer scan is
invalidated on every page/MENU switch; the next full render rewrites every
cell, including blank rows below the footer.  The frame test checks that rows
below the footer are blank; the committed PNG was visually verified.

## 6. Module-level area (Yosys `synth_gowin -family gw5a`)

These are generic technology-mapped cell counts, **not** a 60B fit result.

| Module | LUT4 | LUT1-3 | MUX2_LUT5/6 | DFF/DFFCE/etc. | BSRAM |
|---|---:|---:|---:|---:|---:|
| `besm6_dub_menu` + `besm6_file_list` | 603 | 1,784 | 152 / 5 | 2,031 | **5 SDPX9B** |
| `besm6_fat_dir_reader` | 5,474 | - | 2,267 / 709 | 481+ | - |
| `besm6_fat_file_stream` | 6,798 | - | 3,512 / 1,327 | 4,288+ | - |
| `besm6_job_image_loader` | 2,765 | - | 2,214 / 882 | 201+ | - |
| `besm6_sd_arbiter` | 10 | - | 1 | 11 | - |
| `besm6_video_text` WIDE128=0 | 4,086 | - | 892 / 72 | 1,090 | 8 SDPX9B |
| `besm6_video_text` WIDE128=1 | 4,464 | - | 955 / 77 | 1,382 | 0 (generic pass) |

**60B conclusion:** the 194-entry list costs **5 BSRAM** and about 2.4k LUT1-4,
not 16k LUT.  The remaining cost is the existing FAT scanner + sector streamer
+ job writer (~15k LUT4 plus DFFs).  Against the measured 60B console-min base
of 42,662 LUT4 / 99 BSRAM and the 59,904 LUT4 budget, the full generic-mapped
loader path still does not establish a 60B fit.  A 60B build needs the scanner/
streamer/job path fused or reduced; the 194-entry menu itself is not the
blocker.  The full hosted SoC remains a 138K target.  No P&R/timing claim is
made.

## 7. Limits

* `.dub` text is encoded on the host; the FPGA loads pre-encoded 48-bit words.
* C# `tools/CSharpBridge` is an execution/reference bridge, not a batch
  encoder; the Python COSY path is the conversion used here.
* No native MONSYS OS boot is claimed from the menu.
* The 194 proof checks loaded bytes; the SoC stub output proof uses the
  separate small 3-job program.
* No board, bitstream, fit, fmax or real-card result is claimed.
