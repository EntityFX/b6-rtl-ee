# Tang Mega 60K (GW5AT-60B) console bring-up pack

Status: **host-side pack: flash procedure, SD image tool, expected console
behaviour, triage and evidence checklist.**  No bitstream, SD card, monitor,
keyboard or board has been tested here.  Nothing below is a board-validation
claim.

This pack targets the **console milestone** bitstream:

```
top:          besm6_tang60k_console_top
configuration: MEM_PROFILE=0 (32K), DRUM_ON_SD=1, SD_MENU=0 (legacy raw SD;
               no on-board FAT menu), PIPE_CORE=1, VIDEO_ENABLE=0,
               BESM6_PRINT_ONLY + BESM6_PRINT_NO_REAL,
               PLL_IMPL=0 (50 MHz / 2 stub), CLK_HZ=25_000_000
interfaces:    UART terminal, SPI SD card, AA13 reset, 8 LEDs
```

> **60B console-min vs 138K full.**  The 60B bitstream uses `SD_MENU=0`: the
> SD card must contain the host-prepared raw media image at sector 24576
> (`tools/make_tang60b_sd.py`), and there is **no on-board F1/F2/F3 menu**.
> Sections below that describe the FAT/`.JOB` menu apply to the 138K full
> build (`SD_MENU=1`).  The 60B also has no media extracodes (`*70`), and
> real number formats 3/11 trap.

The console build deliberately has **no video ports**.  If `VIDEO_ENABLE=1` or
the fuller `besm6_tang60k_top` is used, the VGA/HDMI caveats in
[`board-bringup.md`](board-bringup.md), [`dock-pinout.md`](dock-pinout.md) and
[`vga-ps2-pinmap.md`](vga-ps2-pinmap.md) still apply; none of those paths are
claimed here.

| Label | Meaning in this document |
|---|---|
| **verified (source/RTL/sim)** | Pin location is in the Sipeed files, or behaviour passes simulation/Icarus. Not a board result. |
| **verified (host test)** | Covered by a host-side test in this repository. No hardware involved. |
| **placeholder** | Must be filled in or confirmed before use (hash, active LED level, physical timing). |
| **not claimed** | No board, monitor, card, keyboard, fit or timing result is asserted. |

---

## 1. Flash

### 1.1 Artifact path convention

`fpga/tang60k/run_pnr.ps1` names every run from the input JSON stem and the
beta/seed tag.  For an input JSON named `besm6_tang60k_console.json`:

| Artifact | Path produced by `run_pnr.ps1` |
|---|---|
| routed JSON | `fpga/tang60k/logs/pnr-Full-<stamp>/besm6_tang60k_console-routed-b<beta>-s<seed>.json` |
| P&R report JSON | `fpga/tang60k/logs/pnr-Full-<stamp>/besm6_tang60k_console-report-b<beta>-s<seed>.json` |
| P&R log | `fpga/tang60k/logs/pnr-Full-<stamp>/besm6_tang60k_console-pnr-b<beta>-s<seed>.log` |
| bitstream | `fpga/tang60k/logs/pnr-Full-<stamp>/besm6_tang60k_console-b<beta>-s<seed>.fs` |
| summary | `fpga/tang60k/logs/pnr-Full-<stamp>/summary.md` |

For flashing, use the **canonical copy** (no beta/seed tag):

```
fpga/tang60k/logs/pnr-Full-<stamp>/besm6_tang60k_console.fs
fpga/tang60k/logs/pnr-Full-<stamp>/besm6_tang60k_console.fs.sha256
```

That is the path the rest of this document calls `<bitstream>`.  Do not flash
an untagged `.fs` from a failed or timing-failing run without recording that
fact first.

### 1.2 Place, route and pack

The full-SoC synthesis JSON must already exist; this pack does not run synth
or P&R (it is written while another synthesis owns host RAM).  Then:

```powershell
$json = "fpga/tang60k/logs/besm6_tang60k_console.json"

pwsh -NoProfile -File fpga/tang60k/run_pnr.ps1 `
  -Mode Full -Json $json -Top besm6_tang60k_console_top `
  -Beta 0.5,0.8,1.0 -Seed 1 -Freq 25 -NoSdc
```

`-NoSdc` is the accepted flow for this milestone; `--timing-allow-fail` is
used by the script, so **exit 0 does not prove timing closure**.  Pick the run
whose `summary.md` has the best fmax/WNS and whose report meets the LUT/BSRAM
budget, then copy and hash it:

```powershell
$run = "fpga/tang60k/logs/pnr-Full-<stamp>"   # replace <stamp>
Copy-Item "$run/besm6_tang60k_console-b0.8-s1.fs" `
          "$run/besm6_tang60k_console.fs"
Get-FileHash -Algorithm SHA256 "$run/besm6_tang60k_console.fs" |
  ForEach-Object { "$($_.Hash)  besm6_tang60k_console.fs" } |
  Set-Content "$run/besm6_tang60k_console.fs.sha256"
```

If the bitstream must be packed by hand (OSS CAD Suite `bin` on `PATH`):

```powershell
gowin_pack -d GW5AT-60B `
  -o "$run/besm6_tang60k_console.fs" `
  "$run/besm6_tang60k_console-routed-b0.8-s1.json"
```

`gowin_pack -d GW5AT-60B` is the exact pack device string used by
`run_pnr.ps1`.  Do not pass `--vopt family=GW5A` to nextpnr for this flow; the
script explains why in its header.

**Bitstream SHA-256 placeholder.**  Nothing in this repository can predict the
hash before the `.fs` exists.  Record it after packing:

| Field | Value |
|---|---|
| `bitstream` | `fpga/tang60k/logs/pnr-Full-<stamp>/besm6_tang60k_console.fs` |
| `sha256` | `PENDING — fill with the 64 hex characters from Get-FileHash` |
| `run` | `pnr-Full-<stamp>` |
| `beta` / `seed` | `<beta>` / `<seed>` |
| `device` | `GW5AT-LV60PG484AC1/I0` (pack `GW5AT-60B`) |
| `git commit` | `<git rev-parse HEAD>` |
| `fit summary` | `fpga/tang60k/logs/pnr-Full-<stamp>/summary.md` |

### 1.3 Gowin Programmer (vendor path)

Sipeed's 60K wiki states:

- The device is `GW5AT-LV60PG484AC1/I0`, package **PBG484A**, device version
  **B**.
- A Gowin IDE that knows the 60K is required: commercial **≥ 1.9.10.03** or
  educational **≥ 1.9.11.03**.
- For flash, the recommended operation is **exFlash Erase, Program through
  GAO-Bridge 5A** (IDE ≥ 1.9.10.03) or **exFlash Erase, Program through
  GAO-Bridge Arora V** (IDE ≥ 1.9.12).  Sipeed recommends the standalone
  **1.9.12 SP1 Programmer** if the IDE is awkward.
- The board is powered by **12 V DC (DC5521)** or dual 5 V USB; hold the power
  button for ~2 s to turn it on.  Check the DIP switch position against the
  Sipeed wiki before an exFlash operation; do not guess it.

Procedure:

1. Power the Dock (12 V DC is the least ambiguous option), hold **PWR** ~2 s,
   confirm the board is actually on.
2. Set the flash-programming DIP switch to the position shown in the Sipeed
   60K wiki.  For a first SRAM-only test this is not needed, but for a
   persistent image it is.
3. Connect the USB debug/JTAG port to the PC.  Confirm a COM port appears for
   UART; the same bridge provides JTAG.
4. Start **Gowin Programmer**.  Scan for the device and select
   `GW5AT-LV60PG484AC1/I0` (PBG484A, version B) if it is not auto-detected.
5. Add the `.fs` file.
6. First use **SRAM Program** (volatile): fastest proof that the bitstream and
   board are alive; it disappears on power-off.
7. Once SRAM boot is understood, use **exFlash Erase, Program** (the
   GAO-Bridge 5A or Arora V entry for the installed version) to make it
   persistent.  Do not select secure/encryption options for this image.
8. Program, wait for completion, then power-cycle and confirm the design
   starts again from flash.

The exact menu labels differ between IDE and standalone Programmer versions.
Record the version you used; "it programmed" without the version is weak
evidence.

### 1.4 openFPGALoader alternative

Upstream openFPGALoader lists a board named **`tangconsole`** — "Sipeed Tang
Console (dock board for Tang Mega 60K or 138K SOM)" — with FPGA and flash
support.  Confirm the installed version knows it:

```powershell
openFPGALoader --list-boards | Select-String tangconsole
```

If it is listed:

```powershell
# Volatile SRAM load (lost on power-off)
openFPGALoader -b tangconsole -m "$run/besm6_tang60k_console.fs"

# SPI-flash load (persistent; -f is the flash operation)
openFPGALoader -b tangconsole -f "$run/besm6_tang60k_console.fs"
```

This is **not tested on this board**.  Sipeed's FAQ says to update the debugger
firmware if openFPGALoader does not work; if the board name is absent or the
cable is not detected, use Gowin Programmer.  Do not use `-f` until an SRAM
load has been seen to work.

---

## 2. Power, clock and reset

### 2.1 Power

| Item | Expected | Notes |
|---|---|---|
| Board input | **12 V DC** (DC5521), dual 5 V USB, or 3.7 V Li-ion | Sipeed 60K wiki.  Use one method; a weak USB supply can brown out at power-on. |
| Power button | hold ~2 s | The board does not necessarily power up on plug-in alone. |
| I/O banks | 3.3 V for clock, UART, SD, PMOD LEDs | Do not apply 5 V to any FPGA pin. |
| Key bank | **1.5 V** on the 60K | AB13/Y12/AA13 are in the 1.5 V key group; never put 3.3 V/PS-2 on that bank. |
| VCCX | **1.8 V only for the HDMI/DVI vendor flow** | Not used by the console build and not a bank VCCIO. |

Measure the rails before connecting a VGA/PS-2 adapter or a bench supply to
any header.  Rail values are **not measured in this repository**.

### 2.2 Clock

| Item | Value |
|---|---|
| Oscillator | **V22 = 50 MHz** (Sipeed SOM net `BANK7_V22_EMCCLK_50Mhz`) |
| `PLL_IMPL` | `0` (console build) |
| SoC clock | 50 MHz / 2 = **25.0 MHz** divide-by-2 stub |
| Pixel clock | 25.0 MHz stub (unused: `VIDEO_ENABLE=0`) |
| UART divider | 25 000 000 / 115 200 = **217** |
| SD init clock | 25 MHz / (2 × 41) ≈ **305 kHz** |

`PLL_IMPL=0` is a stub, not a PLL; `pll_locked_o` is tied high.  The LED2
heartbeat is the practical "clock is alive" indicator.  If a `PLL_IMPL=1`
build is used, the generated Gowin PLLA wrapper must be present, otherwise the
clock outputs stay low and there is no UART.

`CLK_HZ` must match the actual clock.  For this console build it is
`25_000_000`; using a 33 MHz constant with the 25 MHz stub makes the UART and
SD init rates wrong.

### 2.3 Reset

- **AA13** is the Dock reset key, **active-low**.
- The top inverts it internally (`rst_async = ~dock_rst_n_i`), synchronises it
  through two `clk_soc` flops, and adds a short power-on stretch.  Release is
  roughly 15–17 `clk_soc` cycles after the key is released (~0.6–0.7 µs at
  25 MHz), plus the boot/menu gate.
- With `SD_MENU=1`, the SoC is additionally held in reset while the menu owns
  the boot phase.  `menu_done_o` releases it and switches the UART.
- AA13 is reset, **not** a general "home" key.  There is no third free Dock
  key; add a PMOD key if a separate home key is ever needed.

---

## 3. UART terminal

### 3.1 Wiring and settings

| Signal | FPGA pin | Direction | Standard |
|---|---|---|---|
| `uart_rx_i` | **V14** | FPGA input (PC TX) | LVCMOS33, 3.3 V |
| `uart_tx_o` | **U15** | FPGA output (PC RX) | LVCMOS33, 3.3 V |

Use the onboard **USB-JTAG/UART** bridge; it appears as a PC COM port.

| Setting | Value |
|---|---|
| Baud | **115200** |
| Data / parity / stop | **8N1** |
| Flow control | none |
| Local echo | off (the FPGA echoes nothing) |
| Newline received | CR (`0x0D`) or LF (`0x0A`) both count as Enter |
| Newline sent | CR LF (`\r\n`) |

Save the raw log.  A terminal that line-buffers or rewrites the line can hide
the menu's short messages; turn off local line editing for the function keys.

### 3.2 Menu keys

| Key | Sequence accepted | Effect |
|---|---|---|
| **F1** | `ESC O P` or `ESC [ 1 1 ~` | select first `*.JOB` (slot 0) |
| **F2** | `ESC O Q` or `ESC [ 1 2 ~` | select second `*.JOB` (slot 1) |
| **F3** | `ESC O R` or `ESC [ 1 3 ~` | select third `*.JOB` (slot 2) |
| **Enter** | CR or LF | load the selected package; slot 0 if none selected |
| **R** / **r** | literal `R` | rescan the FAT root (menu phase) |

F1/F2/F3 do **not** print a filename; the menu stores only the entry
geometry.  F2/F3 are ignored if fewer entries exist.  Enter is ignored when
`MENU 0` (no `.JOB` found).  `R` after `DONE` is not a supported way to get
back to the menu; the SoC already owns the console.  Use **AA13 reset** to
restart the whole boot.

### 3.3 Expected text

After a successful SD init and FAT scan, the menu prints (CR LF line endings):

```
MENU 1
```

`MENU <n>` means **n visible `*.JOB` entries**, 0–3.  It is not the selected
index.  A normal single-job interaction looks like:

```
MENU 1
SEL  1
LOAD
DONE
```

Exact byte content from `besm6_dub_menu.sv` (note the spaces; older docs
abbreviate these as `MENUn`/`SEL n`):

| Message | Bytes after CR/LF normalisation |
|---|---|
| `MENU <n>` | `M E N U SPACE '0'+n CR LF` |
| `SEL  <n>` | `S E L SPACE SPACE '1'+slot CR LF` |
| `LOAD  ` | `L O A D SPACE SPACE CR LF` |
| `DONE  ` | `D O N E SPACE SPACE CR LF` |
| `ERROR ` | `E R R O R SPACE CR LF` |

There is **no separate banner** before `MENU <n>`.  While the menu is active
the SoC is in reset and the UART belongs to the menu.  After `DONE` the UART
is handed to the SoC and further output is whatever the hosted job prints —
job-dependent and not printed by the menu.

For `examples/assem.dub`, the existing hosted simulation evidence is
`OUTPUT_OK chars=1302` including `HELLO, WORLD!` (`docs/monsys.md`).  That is a
simulation expectation, **not** a hardware result.

---

## 4. SD card and `.JOB` menu

### 4.1 Wiring and electrical facts

| SPI signal | FPGA pin | Card signal |
|---|---|---|
| `sd_sclk_o` | **V15** | CLK |
| `sd_mosi_o` | **Y16** | CMD / DI |
| `sd_miso_i` | **AA15** | DAT0 / DO |
| `sd_cs_n_o` | **W15** | DAT3 / CS |

- All four are 3.3 V.  The TF socket is powered by the dockboard.
- **Card detect is not routed to the FPGA**: the wrapper ties
  `sd_cd_n_i = 1'b0` (present).
- **Write protect is not routed**: the wrapper ties `sd_wp_i = 1'b0`
  (not protected).  The socket has no WP switch.
- **No hot-plug.**  Insert the card before power-up.  Removing it during
  operation is an error path, not a supported workflow.
- Prefer an **SDHC/SDXC** card (block addressing).  The loader assumes block
  addressing; SDSC (< 2 GB) cards need a re-init after the loader's CMD0 and
  are not supported by this bring-up.
- The loader gives up after `LOAD_TIMEOUT = 8_000_000` clocks ≈ **0.32 s** at
  25 MHz.  A card that needs longer than that to initialise will fail; try
  another card or fix the timeout in RTL before calling it a card failure.

### 4.2 Card layout

| LBA | Bytes | Content |
|---|---:|---|
| 0 | 512 | MBR; partition type `0x06` (FAT16) or `0x0C` (FAT32) |
| 2048 … 24575 | 11 MiB | FAT partition, 8.3 names, read-only |
| **24576** … | 11.25 MiB | raw media map (little-endian 6-byte words) |
| tail | optional | zero padding; never read |

`MEDIA_SD_BASE_SECTOR = 24576` is the **Tang 60K wrapper default**.  If that
parameter is changed, the image must be rebuilt with the same
`--base-sector`; otherwise the SoC reads the wrong sectors and disk 24 is
garbage.

The FAT partition carries:

- `NAME.DUB` — the original text job card, for reference (only when built from
  `--dub`);
- `NAME.JOB` — little-endian 6-byte words, the file the RTL menu loads;
- `LAYOUT.TXT` — a human-readable note with the base sectors.

The raw media map is **not** read through FAT.  It contains drum 1 at word
`0x008000`, MONSYS disk 24 at word `0x0C0000`, and the physIo clone at
`0x198000`.  Dropping a raw `.dub` onto the FAT partition without a `.JOB` is
not enough for the current RTL.

### 4.3 Build the image (exact commands)

The helper is `tools/make_tang60b_sd.py`.  It is host-side only.

```powershell
# 1. Plan only.  Writes nothing; prints the FAT/root listing and sizes.
python tools/make_tang60b_sd.py `
  --dub examples/assem.dub `
  --tapes tapes `
  --out out/tang60b/assem/sd.img `
  --sd-size-mb 32 `
  --dry-run

# 2. Build the real image + manifest.
python tools/make_tang60b_sd.py `
  --dub examples/assem.dub `
  --tapes tapes `
  --out out/tang60b/assem/sd.img `
  --sd-size-mb 32

# 3. List the FAT root of the result.
python tools/make_tang60b_sd.py --list out/tang60b/assem/sd.img
```

Expected `--list` names for `examples/assem.dub`:

```json
["ASSEM.DUB", "ASSEM.JOB", "LAYOUT.TXT"]
```

The build prints a JSON summary and writes
`out/tang60b/assem/sd.manifest.json` with the image SHA-256.  `--sd-size-mb 32`
pads the image to 32 MiB; the minimum image is ≈23.25 MiB.  Padding is not
required by the RTL, but it makes disk-imaging tools and card sizes less
surprising.

To package an already-encoded little-endian job instead:

```powershell
python tools/make_tang60b_sd.py `
  --job out/assem/job-drum1.le6 `
  --name ASSEM.JOB `
  --tapes tapes `
  --out out/tang60b/assem/sd.img
```

`--no-media` builds only the FAT + job with an empty disk 24.  It is useful
for testing the menu, but the hosted MONSYS job will not run; do not use it
for a real bring-up image.

### 4.4 Write the image to a card

The output is a **raw disk image**, not a file to copy onto a mounted volume.
Use Win32DiskImager, balenaEtcher, Rufus in DD mode, or an equivalent raw
writer.  Select the physical SD card, not a partition.  Before writing:

```powershell
Get-Disk | Format-Table Number,FriendlyName,Size,BusType
Get-PhysicalDisk | Format-Table DeviceId,FriendlyName,MediaType,Size
```

Hash the image and keep the manifest:

```powershell
Get-FileHash -Algorithm SHA256 out/tang60b/assem/sd.img
```

Insert the card **before** powering the board.  If the board is already on,
power-cycle after inserting it.

---

## 5. Keys and LEDs

### 5.1 Keys

| Signal | Pin | Electrical | Console build behaviour |
|---|---|---|---|
| `key_i[0]` | **AB13** | LVCMOS15, 1.5 V, pull-up, active-low | constrained but **unused** (`VIDEO_ENABLE=0`); no page change |
| `key_i[1]` | **Y12** | LVCMOS15, 1.5 V, pull-up, active-low | same |
| `dock_rst_n_i` | **AA13** | LVCMOS15, 1.5 V, pull-up, active-low | **reset**; inverted/synchronised internally |
| `key_i[2]` / home | — | — | not mapped; AA13 is reset |

In a future `VIDEO_ENABLE=1` build, AB13/Y12 are the next/previous page keys.
The console bitstream does not instantiate the video/UI block, so pressing
them is expected to do nothing.  Do not use a key test as a console-build
acceptance criterion.

### 5.2 LEDs

`led_o[n] = 1` is assumed to mean "LED on".  Confirm the Dock LED polarity with
a meter or a known bitstream; the active level is **placeholder** in this doc.

| LED | Pin | Source | Meaning |
|---|---|---|---|
| LED0 | T18 | `boot_done` | SoC boot ROM completed |
| LED1 | R18 | `boot_error` | boot error |
| LED2 | R17 | `heartbeat_q[26]` | clock alive; toggles ≈ every 2.7 s at 25 MHz |
| LED3 | P16 | `sd_init_done` | media-store SD init succeeded |
| LED4 | U21 | `sd_init_error` | SD init failed |
| LED5 | T21 | `media_store_busy` | media store busy |
| LED6 | R19 | menu phase: `menu_ready`; after handover: `halt \| trap` | menu ready / SoC stopped |
| LED7 | P19 | menu phase: `menu_error`; after handover: `mmu_data_fault` | menu error / MMU data fault |

Expected menu phase: LED2 toggling, LED3 on when the card initialises, LED6 on
when the menu is ready, LED7 off.  After `DONE`: LED6/LED7 change to their SoC
meanings; LED0 should come on if the boot ROM completes.

No LED is assigned to "bitstream loaded" or "UART active"; LED2 is the clock
indicator, not a boot indicator.

---

## 6. Expected first boot

1. **Power.**  Connect 12 V DC (or dual 5 V USB), hold PWR ~2 s.  The board
   LEDs come on; the SOM must be powered, not just the dock indicators.
2. **Clock.**  LED2 begins its slow toggle.  If LED2 never changes, stop:
   check power, the 50 MHz oscillator and the bitstream load before chasing
   UART or SD.
3. **SD init.**  The loader initialises the media store first, then its own
   SD engine.  SCLK is ≈305 kHz during init.  On success LED3 comes on and
   LED4 stays off.
4. **FAT scan.**  The root directory is read and `*.JOB` entries are counted.
   The UART prints `MENU <n>`.
5. **Menu.**  LED6 on.  F1/F2/F3 select, Enter loads.  The menu prints
   `SEL  <n>`, then `LOAD`, then `DONE`.
6. **Handover.**  The loader flushes, the media store takes the card, the
   store engine is re-initialised, `menu_done_o` releases the SoC and the
   UART switches to it.  LED6/LED7 return to their SoC meanings.
7. **Hosted job.**  The SoC boots the hosted MONSYS path with the selected job
   in drum 1.  Output is job-dependent; capture it.  For `assem.dub` the
   simulation expects the `HELLO, WORLD!` output, but this is not a hardware
   claim.
8. **Reset.**  AA13 restarts the whole sequence, including the menu.  A power
   cycle does the same and also re-runs SD init.

There is no guaranteed elapsed-time budget.  SD init at 305 kHz and a large
FAT scan can take noticeably longer than the UART messages suggest; use the
LEDs and a scope/logic analyser rather than guessing.

---

## 7. Failure triage

| Symptom | Likely cause | Check / action |
|---|---|---|
| **No UART text at all**, LED2 not toggling | no power, PWR not held, bitstream not loaded, clock dead, AA13 stuck low | Check 12 V/5 V and PWR; re-flash SRAM; scope V22 and AA13; try another USB cable/port. |
| **No UART text**, LED2 toggling, LED7 on, LED3 off (LED4 may also be on) | SD init failed before the menu started | Card inserted before power? SDHC/SDXC? contacts/power? The loader times out after ≈0.32 s and holds the error state; no menu text is printed on init failure. Try a different card. |
| **No UART text**, LED2 toggling, LED3 on, LED7 on, LED6 off | media store initialised but the loader's own SD/FAT init failed | Same checks as above; the loader's `init_error` path has no menu text. Re-seat/replace the card; check SD SCLK/CS activity. |
| **No UART text**, LED2 toggling, LED3 on, LED6 on | UART wiring/terminal, not the loader | Check COM port, 115200 8N1, RX/TX orientation, local echo; probe U15 for activity. |
| **Garbled UART** | wrong baud/clock, or debugger firmware bug | Confirm `CLK_HZ=25_000_000`, 115200 8N1; Sipeed FAQ notes a ×4 baud firmware bug — update the debugger firmware. |
| **`MENU 0`** | no `*.JOB` visible | Raw `.dub` only? LFN-only/8.3 mismatch? Wrong partition? Rebuild with `make_tang60b_sd.py`; run `--list`. |
| **`ERROR`** | FAT/MBR/BPB invalid, unsupported partition, card read error, file deleted during scan | `--list` the image; rebuild; re-seat card; check the MBR signature `55 AA` and partition type `0x06`/`0x0C`. |
| **F1 does nothing (no `SEL`)** | terminal sends a different F1 sequence, or `MENU 0` | Use xterm `ESC O P` or CSI `ESC [ 1 1 ~`; with one job only F1 is valid; check `MENU <n>`. |
| **`SEL` but Enter does nothing** | Enter is not CR/LF, or local line editing consumed it | Send raw CR (`0x0D`) or LF (`0x0A`); disable terminal line buffering. |
| **`LOAD` then no `DONE`** | file chain/size error, card removed, job exceeds drum 1, media write error | Job must be ≤32768 words; rebuild the image; keep the card seated; check LED5/CS activity. The loader holds `ERROR`/error state until AA13 reset. |
| **`DONE` but no hosted output** | job prints nothing, disk 24 empty (`--no-media`), wrong base sector, or SoC fault | Check LED0/LED1/LED6/LED7; rebuild with `--tapes tapes`; confirm `--base-sector 24576`; try `examples/assem.dub`; capture the full UART log. |
| **`DONE` then pressing R corrupts or interleaves text** | the menu still sees UART RX and can rescan while the SoC owns the console/SD bus | Do not press R after `DONE`; use AA13 to restart the whole boot. |
| **No/wrong video** | console build has `VIDEO_ENABLE=0` and no video ports | No monitor output is expected. A video build needs `besm6_tang60k_top`, a verified VGA header map and an analog network; HDMI OSS is blocked. See `board-bringup.md` §1. |
| **Board resets/loops at power-on** | supply brown-out, PWR timing, shorted header | Use 12 V DC or dual 5 V USB; disconnect adapters; re-check rails; hold PWR ~2 s. |
| **Flash load works but power-cycle is blank** | SRAM Program used instead of exFlash, or wrong DIP/operation | Re-program with exFlash Erase+Program; verify DIP switch; record the Programmer version. |
| **openFPGALoader cannot find the board** | old debugger firmware, missing `tangconsole` board, cable/driver | Update debugger firmware; `openFPGALoader --list-boards`; fall back to Gowin Programmer. |

When a failure is ambiguous, capture the evidence in §8 **before** changing
the bitstream or the card.  A changed setup with no "before" log is not
triage.

---

## 8. Evidence capture

A bring-up claim needs artifacts.  Keep these together under
`out/tang60b/<date>/` (or the run directory):

| Artifact | How | Suggested name |
|---|---|---|
| UART log | `python -m serial.tools.miniterm COM5 115200 --logging out/uart.log` | `uart.log` |
| Photo | board with probes, SD card, power, LEDs, any adapter | `board.jpg` |
| Bitstream hash | `Get-FileHash -Algorithm SHA256 <bitstream>` | `besm6_tang60k_console.fs.sha256` |
| SD image hash | `Get-FileHash -Algorithm SHA256 out/.../sd.img` | `sd.img.sha256` |
| FIT/P&R summary | `fpga/tang60k/logs/pnr-Full-<stamp>/summary.md` | copy with the log |
| P&R report | `.../besm6_tang60k_console-report-b<beta>-s<seed>.json` | keep raw |
| P&R log | `.../besm6_tang60k_console-pnr-b<beta>-s<seed>.log` | keep raw |
| routed JSON | `.../besm6_tang60k_console-routed-b<beta>-s<seed>.json` | keep; proves what was packed |
| SD manifest | `out/tang60b/.../sd.manifest.json` | keep with the image |
| Tool/commit identity | `git rev-parse HEAD`, Yosys/nextpnr/gowin_pack versions, Gowin Programmer version, CST/SDC file list | `versions.txt` |

Useful commands:

```powershell
git rev-parse HEAD
git status --short
python -c "import sys; print(sys.version)"
yosys -V
nextpnr-himbaechel --version
Get-FileHash -Algorithm SHA256 `
  fpga/tang60k/logs/pnr-Full-<stamp>/besm6_tang60k_console.fs
Get-FileHash -Algorithm SHA256 out/tang60b/assem/sd.img
```

If a scope/logic analyser is available, capture V22, AA13, UART TX/RX and SD
SCLK/MOSI/CS during init; save the screenshot and CSV.  For the console build
there is no pixel clock, hsync, vsync, `de` or RGB to measure — those belong to
a video build and are not part of this milestone.

---

## 9. Verified / placeholder / not claimed

| Item | Label | Where / why |
|---|---|---|
| 50 MHz oscillator on V22 | **verified (source)** | Sipeed SOM schematic/Sipeed PLL; not measured here |
| 25 MHz stub (`PLL_IMPL=0`) | **verified (RTL/sim)** | `besm6_tang_clock` divide-by-2 |
| AA13 active-low reset, inversion/sync/POR | **verified (RTL/sim)** | `besm6_tang138k_top` reset synchroniser |
| UART V14 (RX) / U15 (TX) | **verified (source)** | Dock locations; 60K RX IO standard still needs a board check |
| 115200 8N1, divider 217 at 25 MHz | **verified (RTL)** | `UART_DIV` / `besm6_uart` |
| F1/F2/F3/Enter/R menu key mapping | **verified (sim)** | `besm6_uart_key` / `besm6_dub_menu` benches |
| `MENU <n>`/`SEL  <n>`/`LOAD`/`DONE`/`ERROR` text | **verified (sim/RTL)** | `besm6_dub_menu.sv`; not a hardware log |
| SD SPI V15/Y16/AA15/W15 | **verified (source)** | Dock locations; electrical/hot-plug untested |
| CD/WP tied to present/not-protected | **verified (source): not routed** | wrapper tie-offs; no FPGA net |
| FAT16/FAT32 + `.JOB` layout at LBA 24576 | **verified (host test)** | `tests/test_make_tang60b_sd.py`, `tests/test_besm6_dub_loader.py` |
| Image helper `tools/make_tang60b_sd.py` | **verified (host test)** | tiny image build, dry-run, directory listing |
| LED mapping and menu-phase meanings | **verified (RTL)** | `led_o` assignments; active level **placeholder** |
| AB13/Y12 keys | **verified (source)** | locations; **unused in the console bitstream** |
| Bitstream `.fs` and SHA-256 | **placeholder** | must be produced by the fit/P&R and hashed |
| P&R fit / fmax / WNS / BSRAM totals | **not claimed** | no run in this pack; read `summary.md` when it exists |
| Physical board flash/program | **not claimed** | no board connected |
| Physical SD card read/write/init | **not claimed** | no card tested |
| Real menu/handover on hardware | **not claimed** | simulation only |
| Hosted `HELLO, WORLD!` on hardware | **not claimed** | simulation evidence only |
| UART on the physical 60K (RX standard) | **placeholder** | `tang60k_dock.cst` uses LVCMOS33/3.3 V; verify bank 8 |
| LED active-high/active-low | **placeholder** | assumed `1 = on` |
| Monitor/VGA | **not claimed** | console build has `VIDEO_ENABLE=0`; VGA header map placeholder |
| HDMI/DVI | **not claimed** | OSS PLL→IOLOGIC route blocked; vendor flow only |
| 60B full fit / timing closure | **not claimed** | depends on the P&R report |

---

## 10. Acceptance checklist (manual, in order)

Run this only after the bitstream exists and the image has been built.  Stop at
the first failed must-pass step; do not skip ahead to the hosted job.

- [ ] **0. Artifacts present.** `<bitstream>` and its `.sha256` exist; the P&R
  `summary.md` and report are saved; `git rev-parse HEAD` is recorded.
- [ ] **1. Build the card image.**
  `python tools/make_tang60b_sd.py --dub examples/assem.dub --tapes tapes --out out/tang60b/assem/sd.img --sd-size-mb 32`
  then `--list` shows `ASSEM.JOB`.  Record the image SHA-256 and manifest.
- [ ] **2. Write and insert.**  Write the raw image to an SDHC/SDXC card with a
  disk-imaging tool, verify the write if the tool supports it, insert the card
  **before** power-up.
- [ ] **3. Power and clock.**  Apply 12 V DC (or dual 5 V USB), hold PWR ~2 s.
  Confirm rails and LED2 heartbeat.  Confirm V22 = 50 MHz if a scope is
  available.
- [ ] **4. Program SRAM.**  Load `<bitstream>` with Gowin Programmer SRAM
  Program or `openFPGALoader -b tangconsole -m`.  Confirm the board stays
  alive; capture the programmer/tool version.
- [ ] **5. UART up.**  Open 115200 8N1, no flow control, start logging.
  Reset with AA13.  Expect `MENU 1` after SD init/FAT scan; LED2 toggling,
  LED3 on, LED6 on, LED7 off.
- [ ] **6. Menu select.**  Press **F1**; expect `SEL  1`.  Press **Enter**;
  expect `LOAD`, then `DONE`.  Save the complete UART log.
- [ ] **7. Handover.**  Confirm LED6/LED7 change to SoC meanings and the
  hosted job output appears (for `assem.dub`, the simulation expectation is
  `HELLO, WORLD!`; record what the board actually prints).
- [ ] **8. Reset cycle.**  Press **AA13**; the menu must come back and the
  same sequence must repeat.  Do not use R after DONE.
- [ ] **9. Persistent flash.**  If required, repeat with exFlash
  Erase+Program, power-cycle, and confirm the menu returns without JTAG.
- [ ] **10. Evidence.**  Save `uart.log`, photo(s), bitstream hash, image hash,
  manifest, fit report and `versions.txt` in one directory.  Mark every item
  above that was not actually observed as **not claimed**.

Only after all of the above may a commit message or status table say "console
bring-up passed on hardware".  Until then the correct status is: bitstream
placeholder, host tool verified, board behaviour not claimed.
