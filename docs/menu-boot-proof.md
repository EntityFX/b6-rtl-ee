# Menu boot proof: FAT job selection -> media -> SoC program output

Status: **functional RTL simulation proof only.**  There is no hardware run, no
bitstream, no place-and-route, no timing result and no native MONSYS OS boot in
this evidence.  The SoC is the small `besm6_machine` stub (CPU + extracode
wrapper + 32K RAM + `*64` print), not the full MONSYS disk/DRAM system.

This document is the acceptance evidence that the machine can boot through the
SD/FAT menu, select a program image and execute it.  It complements
[`dub-loader.md`](dub-loader.md) (loader scope) and [`monsys.md`](monsys.md)
(hosted MONSYS scope).

## 1. What is proven

One Icarus Verilog simulation (`sv/tb/tb_besm6_menu_boot.sv`) proves, for three
different `.JOB` program images:

1. a behavioural SPI-mode SD card carries an MBR/FAT16 image with three
   `*.JOB` files;
2. the board wrapper `besm6_tang_sd_menu` initialises the card, scans the FAT
   root and prints the UART menu;
3. the testbench drives the real 115200 8N1 UART line with F1/F2/F3, Enter and
   R and decodes the loader's TX into a transcript;
4. the selected `.JOB` bytes are written into media drum 1 at
   `DEST_WORD_BASE = 0x008000` and are present both in the card model and
   through the post-handover media word port;
5. after handover the loaded words are copied into the SoC stub, the CPU is
   released, and the `*64` print stream is the expected byte sequence for the
   selected package.

Two negative cases prove the menu/triage behaviour:

* **missing job**: a card with no `*.JOB` prints `MENU 0`, Enter does nothing,
  and R rescans and prints `MENU 0` again;
* **bad selection**: a card with two `*.JOB` files ignores F3 (out of range),
  leaves the selection at slot 0 and loads the first package on Enter.

## 2. Exact commands

The proof tool builds the card images with the same FAT/media routines used by
`tools/dub_loader_image.py` (`build_fat`, `fat_image_bytes`, `mbr_bytes`,
`le_word_bytes`, `MediaMap` conventions), compiles the bench with Icarus and
checks the transcript.

```powershell
cd C:\projects\b6-rtl-ee-menu-boot

# Build only (writes card0/card2/card3, expect-*.hex, build.json):
python tools/prove_menu_boot.py build `
  --out "$env:TEMP\opencode\menu-boot-proof"

# Build + compile + run all five simulated cases:
python tools/prove_menu_boot.py all `
  --out "$env:TEMP\opencode\menu-boot-proof"

# Reuse the build and re-run:
python tools/prove_menu_boot.py run `
  --out "$env:TEMP\opencode\menu-boot-proof"

# Explicit simulator directory if it is not on PATH:
python tools/prove_menu_boot.py all `
  --out "$env:TEMP\opencode\menu-boot-proof" `
  --iverilog-bin "$env:TEMP\iverilog-portable\app\bin"
```

`all`/`run` exit with 0 only when every case passes and `proof.json` says
`passed: true`.  Each case writes `log-<case>.txt` and
`transcript-<case>.txt` below `--out`.

For reference, a single `.dub`-derived package can still be built with the
existing host tool:

```powershell
python tools/dub_loader_image.py build `
  --dub examples/assem.dub --tapes tapes --out out/assem
```

That path packages the COSY-encoded MONSYS job script.  The proof below uses
pre-encoded 48-bit program images instead, because the reduced SoC stub
executes the loaded words directly rather than running the hosted MONSYS
script interpreter.

## 3. Card image and job programs

The compact simulation card is built by `tools/prove_menu_boot.py`
(`build_card`):

| LBA range | Content |
|---|---|
| 0 | MBR, partition type `0x06` (FAT16), partition at LBA 1 |
| 1 .. 128 | FAT16 partition (1 reserved + 2 FATs + 32 root sectors + data) |
| 256 .. 651 | raw media map prefix; drum-1 page is sectors 640..651 |
| 1024 | end of the test card image (512 KiB) |

The FAT root contains:

| File | Cluster | Bytes | Content |
|---|---:|---:|---|
| `HELLO.JOB` | 2 | 30 | 5 little-endian 48-bit words; `*64` prints `HI` |
| `AB.JOB` | 3 | 30 | same program, text word `AB` |
| `XYZ.JOB` | 4 | 30 | same program, text word `XYZ` |
| `LAYOUT.TXT` | 5 | 146 | human-readable layout note |

The drum-1 media page (sectors 640..651) is explicitly zeroed after the card is
assembled, so a successful readback can only come from the RTL loader write.

The three-job card (`card3`) SHA-256 is
`899a526134107e3bfd02c1eb1468546975fef74da8ceba8d069db4f997087e69`;
rebuilding it produces the same image.  `card2` is
`1b48d73a6dfa14d79246b0bd168e3ddcf2327e4cab6f12b058e061262cd113ca`
and `card0` is
`1d0aa4cd41a443086dd6423684c6ecf42c03e80ed8ca9fe8e4ecce507707339e`.

The five words of the base program (from `sv/tb/fixtures/hello.mem`) are:

```text
034202000000
0d8000000000
000204000000
000000800000
2d427a000000   ; *64 text word: 2d 42 7a 00 00 00 ("HI" + 0x7a terminator)
```

The selected text word changes per package:

| Package | Word 4 | Expected `*64` bytes |
|---|---|---|
| `HELLO.JOB` | `2d427a000000` | `2d 42 fe` (`HI` + record end) |
| `AB.JOB` | `41427a000000` | `41 42 fe` (`AB`) |
| `XYZ.JOB` | `58595a7a0000` | `58 59 5a fe` (`XYZ`) |

`0x7a` is the GOST end-of-information terminator; `0xfe` is the print line
separator emitted by `besm6_print` at the end of the `*64` call.  The expected
output for the unchanged `hello.mem` program is the same `2d 42 fe` sequence
checked by the existing machine/SoC tests.

## 4. Menu transcript

The testbench sends `ESC O P` (F1), `ESC O Q` (F2), `ESC O R` (F3) and CR
(Enter) at 115200 8N1, and decodes the loader UART TX.  For the F1 case the
transcript is:

```text
MENU 3\r\n
SEL  1\r\n
LOAD  \r\n
DONE  \r\n
```

For F2/F3 the `SEL` line is `SEL  2` / `SEL  3`.  The exact bytes are
`4d 45 4e 55 20 33 0d 0a 53 45 4c 20 20 31 0d 0a ...`.

> **Two RTL defects found and fixed by this proof.**
>
> 1. `besm6_dub_menu` advanced its UART shifter whenever `tx_ready_i` was high.
>    `tx_ready_i` is still high for one cycle after `tx_valid`, so every other
>    byte was presented before the UART registered busy and was silently
>    dropped.  The shifter now waits for the UART to actually go busy
>    (`tx_pending_q`).
> 2. A new status line could overwrite the line still being shifted (the host
>    can send F1/Enter faster than eight bytes drain).  The menu now has a
>    four-entry message FIFO; `MENU`, `SEL`, `LOAD` and `DONE` are queued and
>    transmitted in order.
>
> Neither defect was visible to the older loader/Tang benches because they
> never decoded the menu TX pin.

## 5. Loaded job bytes and addresses

After `menu_done` the testbench checks two independent views:

* the behavioural card model at media byte offset `0x008000 * 6` (sector
  `256 + 384 = 640`), and
* the external media word port of `besm6_tang_sd_menu` after the loader ->
  media-store handover.

For F1 (`HELLO.JOB`) both views return exactly:

```text
word 0x008000: 034202000000
word 0x008001: 0d8000000000
word 0x008002: 000204000000
word 0x008003: 000000800000
word 0x008004: 2d427a000000
```

The test log lines are:

```text
MENU_BOOT_CARD words=5 sector=640
MENU_BOOT_MEDIA words=5
```

F2 and F3 load the same first four words and the `AB` / `XYZ` text word.

## 6. SoC program output

The loaded words are written into the `besm6_ram` used by the
`besm6_machine` stub at `0o1000` (512), the CPU is released at
`K=0o1000, H=0`, and it runs to STOP.  The observed program state is:

```text
MENU_BOOT_PROGRAM chars=3 2d 42 fe
MENU_BOOT_SOC halted=1 retired=2 K=1001 H=1 A=000000000000
```

for F1; F2 prints `41 42 fe`, F3 prints `58 59 5a fe`, with the same STOP
state.  This is the same `*64`/STOP behaviour as the existing `hello.mem`
machine test; the only difference is that the words came through the menu,
FAT, SD card, media store and handover first.

## 7. Negative cases

### Missing job (`card0`)

`card0` has no `*.JOB`.  The transcript is:

```text
MENU 0\r\n
MENU 0\r\n
```

The first `MENU 0` is the boot scan.  Enter is ignored (the menu requires
`job_count != 0`); R triggers a rescan and the second `MENU 0`.  The bench
also checks `menu_done == 0`, `menu_state == ST_MENU` and `job_count == 0`.

### Bad selection (`card2`)

`card2` has `HELLO.JOB` and `AB.JOB` only.  The bench sends F3 (slot 3 is out
of range), verifies the selection stays at slot 0 and no `SEL  3` line is
printed, then sends Enter.  The transcript is:

```text
MENU 2\r\n
LOAD  \r\n
DONE  \r\n
```

and the loaded package is `HELLO.JOB` (`2d 42 fe`), proving both the triage of
an invalid selection and the slot-0 default.

## 8. Result

`python tools/prove_menu_boot.py all` result (Icarus Verilog, 2026-12-05):

| Case | Result | Cycles | Menu transcript | Program output |
|---|---|---:|---|---|
| `positive_f1` | PASS | 867197 | `MENU 3` / `SEL  1` / `LOAD` / `DONE` | `2d 42 fe` |
| `positive_f2` | PASS | 867197 | `MENU 3` / `SEL  2` / `LOAD` / `DONE` | `41 42 fe` |
| `positive_f3` | PASS | 867201 | `MENU 3` / `SEL  3` / `LOAD` / `DONE` | `58 59 5a fe` |
| `bad_selection` | PASS | 917196 | `MENU 2` / `LOAD` / `DONE` (no `SEL  3`) | `2d 42 fe` |
| `missing_job` | PASS | 354719 | `MENU 0` twice (scan + R rescan) | none (no load) |

Exact F1 simulator lines:

```text
MENU_BOOT_SCAN jobs=3 state=2 owner=0 cycles=189002
MENU_BOOT_SELECT sel=1 selected=0
MENU_BOOT_DONE state=5 owner=2 selected=0 cmd0=4 cycles=561592
MENU_BOOT_CARD words=5 sector=640
MENU_BOOT_MEDIA words=5
MENU_BOOT_PROGRAM chars=3 2d 42 fe
MENU_BOOT_SOC halted=1 retired=2 K=1001 H=1 A=000000000000
MENU_BOOT_TX_BYTES=32 hex=4d454e5520330d0a53454c2020310d0a4c4f414420200d0a444f4e4520200d0a
TB_BESM6_MENU_BOOT PASS mode=positive cycles=867197
```

Exact negative-case lines:

```text
MENU_BOOT_BADSEL ignored F3 selection=0
MENU_BOOT_PROGRAM chars=3 2d 42 fe
TB_BESM6_MENU_BOOT PASS mode=badsel cycles=917196

MENU_BOOT_NEG_NONE ok state=2 jobs=0 txlen=16
MENU_BOOT_TX_BYTES=16 hex=4d454e5520300d0a4d454e5520300d0a
TB_BESM6_MENU_BOOT PASS mode=none cycles=354719
```

The machine-readable result is `proof.json` in the output directory
(`passed: true` and one record per case); each case also keeps its full
simulator log and raw UART transcript.

## 9. What is still hardware-only / not claimed

* No real SD card, card reader, Tang board, bitstream, place-and-route, timing
  or fmax result.  The card is a behavioural SPI model.
* No SDSC block-length handover; the model behaves like an SDHC card.
* No native MONSYS OS boot.  The full hosted MONSYS `.dub` path (disk 24, drum
  17, the COSY job script) is covered separately by
  `tests/test_besm6_tang_sd_menu.py`, `tests/test_besm6_soc_monsys.py` and
  `docs/monsys.md`; the SoC here is a reduced executable stub.
* The three `.JOB` files are pre-encoded 48-bit program images, not
  on-FPGA `.dub` text encoding.  The host preprocessing contract is unchanged
  (see `docs/dub-loader.md`).
* No synthesis/resource claim for `besm6_tang_sd_menu` or the Tang top.
* One media-store page-cache handoff caveat from `docs/dub-loader.md` still
  applies; the proof deliberately uses word 0 of the loaded page (sector 0 of
  the 12-sector page), which is the documented safe case.

## 10. Files

| File | Role |
|---|---|
| `sv/tb/tb_besm6_menu_boot.sv` | end-to-end menu/FAT/media/SoC bench |
| `sv/rtl/storage/besm6_dub_menu.sv` | queued, handshake-correct UART status output |
| `tools/prove_menu_boot.py` | card builder, Icarus runner, transcript/proof checker |
| `tests/test_besm6_menu_boot.py` | fast deterministic build/checker tests (no simulator) |
| `docs/menu-boot-proof.md` | this document |

## 11. Rendered screenshots (simulation)

These are renders of the exact simulation transcript, **not hardware
captures**.  The first is the UART SD menu after selecting F1; the second is
the loaded `HELLO.JOB` program output captured from the SoC stub.

![SD menu simulation](images/menu-sim.png)

![Loaded program simulation](images/program-sim.png)

The menu bytes are `MENU 3\r\nSEL  1\r\nLOAD  \r\nDONE  \r\n`; the program
output is `2d 42 fe` (`-B` + `0xFE` newline).

Regression runs used while producing this proof:

```powershell
python -m pytest tests/test_besm6_menu_boot.py -q
# 3 passed

python -m pytest tests/test_besm6_tang_sd_menu.py tests/test_besm6_sd_loader.py -q
# 3 passed
```

The full simulation suite (`python tools/prove_menu_boot.py all`) was run after
these changes: 5/5 cases PASS.
