# Board bring-up plan: Tang Mega 60K/138K (VGA, keyboard, SD)

Status: **plan only. No hardware result is claimed.**  Nothing in this document
was fitted, programmed, or measured on a board.  Every statement below is one of
three labels:

| Label | Meaning here |
|---|---|
| **verified (source)** | The RTL/simulation exists and passes, or the pin location is present in the Sipeed all-pin CST / schematic. This is *not* a board result. |
| **placeholder** | A pin, token, PLL setting or analog value that must be confirmed before use. |
| **not claimed** | No fit, timing closure, bitstream, monitor, keyboard, SD or board behaviour is asserted. |

The scope is a Tang Mega Dock machine with **text video, a keyboard and an SD
disk**.  The two video paths (VGA and HDMI) are deliberately kept separate: VGA
is buildable in the open-source flow, HDMI is not.

Related documents:

- [`dock-pinout.md`](dock-pinout.md) — pin facts and the 50 MHz clock.
- [`tang-video-ui.md`](tang-video-ui.md) — board-top video/UI integration, CDC.
- [`hdmi-tx.md`](hdmi-tx.md) — TMDS wrapper, PHY, PLL and the OSS blocker.
- [`keyboard-input.md`](keyboard-input.md) — PS/2, UART and user-key RTL.
- [`dub-loader.md`](dub-loader.md) — FAT16/FAT32 menu, `.JOB`, SD layout.
- [`tang60b-bringup.md`](tang60b-bringup.md) — Tang 60B console flash/SD/UART
  bring-up pack and host image helper (host-side; no board result).
- [`fpga-profiles.md`](fpga-profiles.md) — memory/BSRAM profiles.
- There is **no separate `docs/sd-*.md`** in this tree; all SD material lives in
  [`dub-loader.md`](dub-loader.md) and [`fpga-profiles.md`](fpga-profiles.md).

---

## 1. Two video paths, explicitly separated

Both paths start from the Dock **50 MHz oscillator on V22** and the
`besm6_tang_clock` wrapper (`sv/rtl/besm6_tang_clock.sv`).  They differ in
clocking, PHY and tooling.  Do not enable both PHYs in one build.

### 1.1 VGA path — OSS-safe (`PLL_IMPL=0`)

**Clock.** `PLL_IMPL=0` is the default and the only path buildable with the
open-source tools used in this repo.  It is a **divide-by-2 stub**, not a PLL:

```
V22 50 MHz  ->  /2  ->  clk_soc = 25.0 MHz
                     ->  clk_pix = 25.0 MHz
                     ->  clk_pix_5x = 0   (HDMI PHY unusable)
```

`besm6_tang138k_top` computes `SOC_CLK_HZ = 25_000_000` and
`PIX_CLK_HZ = 25_000_000` when `PLL_IMPL=0`, so the UART divider
(25e6/115200 = 217) and the SD init divider (`DIV_INIT_HALF=41` →
25e6/(2·41) ≈ 305 kHz) are in range.  No `CLK_HZ` override is needed for the
stub; `CLK_HZ` only matters on the PLL path.

**Timing.**  The video core (`sv/rtl/besm6_video_text.sv`) generates
640×480@60 with the standard VESA/IBM counts:

| Parameter | Value |
|---|---|
| Pixel clock | nominal 25.175 MHz; **stub 25.000 MHz** |
| H visible / front / sync / back | 640 / 16 / 96 / 48 = **800** |
| V visible / front / sync / back | 480 / 10 / 2 / 33 = **525** |
| Sync polarity | **negative** (`hsync`/`vsync` active-low) |
| Data enable | `de_o` high for 640×480 active pixels only |
| RGB | `rgb_o[23:0]`, 8:8:8, zero outside `de_o` |

Derived numbers (for a scope/logic-analyser check):

| Quantity | at 25.175 MHz | at 25.000 MHz (stub) |
|---|---:|---:|
| Line period | 31.78 µs | 32.00 µs |
| H sync width | 3.81 µs | 3.84 µs |
| Frame period | 16.68 ms | 16.80 ms |
| Refresh | 59.94 Hz | **59.52 Hz** |

**25.0 vs 25.175 MHz.**  The stub is **0.70 % low**.  The pixel/line/frame
counts are unchanged, so the monitor sees a correct 640×480 raster at
59.52 Hz instead of 59.94 Hz (horizontal rate 31.25 kHz vs 31.47 kHz).  Most
VGA monitors accept this, but it is **not monitor-certified**, and the 50 MHz
oscillator's own tolerance adds to the error.  If a monitor refuses to lock,
that is an expected possible outcome, not a bug in the RTL.

**RGB resistor DAC (example topology, not a certified analog design).**  Take
the top four bits per colour and drive a 4-bit R-2R ladder per channel:

```
red   = rgb_o[23:20]   (4 MSBs)
green = rgb_o[15:12]
blue  = rgb_o[7:4]
hsync = hsync_o
vsync = vsync_o
de    = de_o          (optional; VGA derives blanking from sync)
```

- Suggested ladder: `R = 500 Ω`, `2R = 1 kΩ`, 1 % resistors (E24/E96), one
  ladder per colour, common ground at the connector.
- A bare 3.3 V R-2R gives roughly 0…3.1 V, while VGA expects **0.7 Vpp into
  75 Ω**.  A passive ladder straight into the connector is therefore **out of
  spec**: add a buffer/attenuator (video op-amp or emitter/source follower plus
  a 75 Ω series resistor) or use a real 3-channel video DAC.  The exact analog
  network is **placeholder** and must be simulated/measured.
- Header: a single PMOD (8 I/O) cannot carry 12 colour bits + 2 syncs.  Use
  the **2x20P** header (or two PMODs) and at least one ground return per
  channel.  The Dock PMOD/2x20P map is **not** in the Sipeed all-pin CST, so
  the pins are **placeholder** until taken from the dockboard schematic.

A commented template is in
[`../fpga/common/tang_pmod_vga.cst`](../fpga/common/tang_pmod_vga.cst).  It
contains tokens, not real pins.  Note that the board top still drives all 24
`rgb_o` bits; constrain the 12 used bits and either constrain the unused 12 to
spare pins or shrink the port in the wrapper.  An unconstrained top-level port
is a fit error, not a warning.

### 1.2 HDMI path — Gowin-only (`PLL_IMPL=1`, `HDMI_PHY_IMPL=1`)

**Clock.**  `PLL_IMPL=1` expects a generated Gowin `PLLA` wrapper (the stub
branch in `besm6_tang_clock.sv` holds all clocks low until that wrapper is
supplied).  The board build needs:

| Output | Frequency | Use |
|---|---:|---|
| `clk_soc` | 33.0 MHz | SoC (matches the historical `CLK_HZ=33_000_000`) |
| `clk_pix` | 25.175 MHz (or 25.2) | pixel clock |
| `clk_pix_5x` | 125.875 MHz (or 126) | `OSER10` DDR bit clock |

The `tang60k.sdc` comment shows `-divide_by 200 -multiply_by 1007` for the
pixel clock (`50 MHz × 1007/2000 = 25.175 MHz`); the same ratio gives the 5×
clock as `50 MHz × 1007/400 = 125.875 MHz`.  The
`IDIV/MDIV/ODIV` values must be produced by the Gowin IP Core Generator for the
installed device and VCO range; the suggested 33.0 MHz set
(`IDIV=2, MDIV=33, ODIV=25 → 825 MHz VCO`) is **placeholder** until the IP
generator accepts it.  Do not copy the Sipeed 720p PLL settings.

**PHY.**  Set the board parameter `HDMI_PHY_IMPL=1` (passed to
`besm6_hdmi_tx` as `PHY_IMPL=1`).  The PHY is `OSER10` per lane plus
`ELVDS_OBUF` differential outputs and the pixel clock lane.  `PHY_IMPL=0` ties
all TMDS outputs low.

**Board pins / settings.**

| Signal | Dock pins | Notes |
|---|---|---|
| `tmds_d_p_o[0]` (blue) | J14,H14 | `LVCMOS33D`, bank 3.3 V |
| `tmds_d_p_o[1]` (green) | J15,H15 | same |
| `tmds_d_p_o[2]` (red) | K17,J17 | same |
| `tmds_clk_p_o` | G15,G16 | same |
| `hpd_en_o` | K13 | HPD pull-up enable |

`VCCX = 1.8 V` is a **Gowin Place & Route device setting**, not the TMDS bank
VCCIO (which stays 3.3 V).  HPD is driven high, but there is no DDC/EDID or HPD
input.

**The OSS blocker.**  The open-source flow cannot complete this path today:
`nextpnr-himbaechel` packs `OSER10`/`ELVDS_OBUF`, but routing the PLLA outputs
to the IOLOGIC `FCLK`/`DCLK` inputs fails, because the Gowin `INS_LOC` parser
accepts `R#C#` I/O sites but not the `PLL_R[0]` site used by the Sipeed CST.
The observed error is the `MPLLCLKOUT0/1 → FCLKA/…` dedicated-routing failure
documented in [`hdmi-tx.md`](hdmi-tx.md) §7.  **HDMI is therefore Gowin-EDA-only
in this plan.**  Do not describe an OSS HDMI build as possible until that
placement/routing issue is fixed.

**Additional 60K caveat.**  The thin wrapper `fpga/tang60k/besm6_tang60k_top.sv`
does not currently expose `HDMI_PHY_IMPL` (it hardcodes `VIDEO_COMPACT=1` and
passes only `PLL_IMPL`).  An HDMI build on the 60K needs a one-line parameter
pass-through (or use the 138K top directly).  That is an RTL change, not a
constraint change.

### 1.3 Do not mix

One build = one PHY.  `PLL_IMPL=0` cannot feed the TMDS PHY (5× clock is 0),
and `PLL_IMPL=1` needs the vendor PLL wrapper.  The VGA and HDMI pin sets are
independent, but an HDMI build still uses the same board top and would leave
the VGA DAC pins unconstrained unless the wrapper is trimmed.

---

## 2. Keyboard

Three input paths exist in the RTL and are merged in `besm6_tang_input`.  Use
the UART terminal first; add PS/2 only if a real PS/2 keyboard is required.

### 2.1 UART terminal — the primary path (onboard USB-JTAG/UART)

- Pins: **RX = V14**, **TX = U15**, both 3.3 V.
- 115200 8N1, no flow control.  At 25 MHz the divider is 217 (+0.006 %); at
  33 MHz it is 286 (+0.16 %).
- The SoC console UART and the keyboard block share the same `uart_rx_i`
  (two parallel receivers).  UART F1/F2/F3 (`ESC O P/Q/R` or
  `ESC [ 11..13 ~`) select the video page; printable bytes go to the terminal
  stream; Enter/Backspace/Tab are mapped.
- This needs no extra hardware: a USB cable and a terminal program.
- 60K caveat: Sipeed's 60K all-pin CST comments the RX line and shows an
  inconsistent IO standard.  This repo uses `LVCMOS33/3.3 V` (bank 8), which
  still needs a **board check** before it is called verified.

**Loopback for bring-up.**  Prefer a design echo (receive a byte and transmit
it back) or the bridge's own loopback mode.  A physical V14↔U15 jumper is only
safe if the USB-JTAG/UART bridge output is not driving V14 at the same time;
otherwise the two drivers contend.

### 2.2 PS/2 on PMOD/2x20P — placeholder pins

The Dock has **no PS/2 connector**.  The PS/2 receiver is receive-only
(`besm6_ps2_rx`): it never drives the bus and sends no host commands.

**Proposal (all placeholder until the Dock header map is confirmed):**

| Signal | 2x20P proposal | Electrical |
|---|---|---|
| PS/2 clock | `PMOD_PS2_CLK` | 4.7–10 kΩ pull-up to 3.3 V, 100–330 Ω series |
| PS/2 data | `PMOD_PS2_DATA` | 4.7–10 kΩ pull-up to 3.3 V, 100–330 Ω series |
| GND | header GND | common with keyboard/adapter |
| +3.3 V | header 3.3 V | only if the adapter is 3.3 V |

- PS/2 is open-drain, idle high.  Enable the FPGA pull-up **and** fit an
  external pull-up; do not rely on the internal weak pull alone.
- PS/2 adapters/keyboards often drive 5 V.  Use a 3.3 V-compatible keyboard or
  a level shifter (e.g. TXS0108E / 74LVC245 powered at 3.3 V).  Do not feed
  5 V into a non-tolerant bank.
- On the 60K, the user-key pins are in a **1.5 V bank**; put PS/2 on a 3.3 V
  bank, never on the key bank.
- A USB keyboard needs a USB-to-PS/2 adapter; the Dock has no USB host.

A tokenised template is in
[`../fpga/common/tang_pmod_ps2.cst`](../fpga/common/tang_pmod_ps2.cst).  It is
**not addable** until the tokens become real ball numbers.

### 2.3 User keys (AB13 / Y12, AA13 = reset)

The dockboard has three user keys plus a reconfig key.  On the FPGA:

| Key | Pin | Role | IO |
|---|---|---|---|
| `key_i[0]` | AB13 | next page | 60K LVCMOS15/1.5 V; 138K LVCMOS33/3.3 V |
| `key_i[1]` | Y12 | previous page | same |
| `dock_rst_n_i` | AA13 | **reset**, active-low | same |
| `key_i[2]` | — | home (unmapped) | add a PMOD key |

Consequences:

- **Only two general keys plus reset.**  AA13 is the reset key, so there is no
  free third Dock key for "home".  `key_i[2]` defaults to `3'b111` (released)
  in the wrapper; either add a PMOD home key or accept two keys + reset.
- **Polarity.**  All three are active-low.  The top takes `dock_rst_n_i`
  (active-low) and inverts it internally (`rst_async = ~dock_rst_n_i`) into a
  synchronised, stretched active-high SoC reset.  The UI keys are debounced
  active-low.  If a carrier inverts them, set `ACTIVE_LOW=0` in `besm6_ui_keys`
  instead of trying to fix it in the CST.
- The reconfig key (N12) is a dedicated configuration pin, not a GPIO; do not
  constrain it.

---

## 3. SD disk

### 3.1 Wiring, power and level

| Signal | Pin | Note |
|---|---|---|
| `sd_sclk_o` | V15 | SPI clock |
| `sd_mosi_o` | Y16 | CMD/DI |
| `sd_miso_i` | AA15 | DAT0/DO |
| `sd_cs_n_o` | W15 | DAT3/CS |

- All four are 3.3 V.  The TF socket is powered by the dockboard; SD cards are
  3.3 V parts.  Do not apply 5 V to the card or the FPGA pins.
- **Card detect and write protect are not routed to the FPGA.**  The TF
  socket's DET_A/DET_B only drive board pull-ups and there is no WP switch.
  The wrapper must tie them:
  `sd_cd_n_i = 1'b0` (present) and `sd_wp_i = 1'b0` (not protected).  External
  wiring to a PMOD/2x20P pin would be required to expose them.
- **No hot-plug.**  Since CD is not sensed, insert the card before power-up
  (or before the SD init).  Removing the card mid-operation is an error path,
  not a supported workflow.
- Prefer an **SDHC/SDXC** card (block addressing, `CCS=1`).  The loader's
  handover assumes block addressing; an SDSC (<2 GB) card would need a re-init
  after the loader's CMD0, which is a real-card bring-up item, not implemented.
- Read-only is recommended: the loader writes only the raw media map, but the
  FAT volume should be treated as read-only.

### 3.2 Card layout (FAT16/FAT32 + raw media map)

The host tool `tools/dub_loader_image.py` builds one image:

| LBA | Bytes | Content |
|---|---:|---|
| 0 | 512 | MBR; partition type `0x06` (FAT16) or `0x0C` (FAT32) |
| 2048 … 24575 | 11 MiB | FAT partition, 8.3 names, read-only |
| **24576** … 47615 | 11.25 MiB | raw media map (`besm6_media_sd_store` words, 6 bytes/word, LE) |
| tail | — | zero padding, never read |

- **`MEDIA_SD_BASE_SECTOR = 24576`** is the default of the **Tang 60K
  wrapper** (`fpga/tang60k/besm6_tang60k_top.sv`).  The shared
  `besm6_tang138k_top` defaults to **0**; set the parameter to `24576` for the
  same FAT layout on the 138K, or 0 for the legacy media-only card.
- The FAT partition holds `NAME.DUB` (the text source, for reference) and
  `NAME.JOB` (little-endian 6-byte words, what the RTL loads).  Dropping a raw
  `.dub` on the card is not enough; run the host tool first.
- FAT16 is the default and is enough for a few hundred bytes of `.JOB`.
  FAT32 is supported by both the host tool and the RTL reader.
- The media map is **not** read from FAT: drums, disk 24 and the physIo clone
  live directly at their word bases (see [`dub-loader.md`](dub-loader.md) §2).

### 3.3 `.JOB` menu and integration status (be precise)

The RTL menu (`besm6_dub_menu`) is implemented and simulated:

- `F1`/`F2`/`F3` select the first/second/third visible `*.JOB`;
- `Enter` loads the selected package (slot 0 if none selected);
- `R` rescans the root directory;
- it prints `MENUn`, `SEL n`, `LOAD`, `DONE`, `ERROR` on the same UART TX.

**The FAT/menu loader is now wired into the Tang board path at RTL level.**
`besm6_tang138k_top` gained an `SD_MENU` parameter (default 0, legacy
media-only path) and the Tang 60K wrapper enables it by default.  With
`SD_MENU=1` the new `besm6_tang_sd_menu` adapter owns the loader + SD arbiter +
`besm6_media_sd_store`; the SoC is held in reset and the physical UART is owned
by the menu until `menu_done`, then both are handed to the hosted SoC.
`MEDIA_SD_BASE_SECTOR`, `DRUM_ON_SD`, `MEDIA_PRESENT` and `MEDIA_WRITABLE`
keep their meaning.  The job write assumes `DRUM_ON_SD=1` (the 60K default).
No pin/CST change is required.

This integration is **verified in simulation and Icarus elaboration** (the 60K
`run_checks.ps1` elaborates `SD_MENU=1` and the `tests/test_besm6_tang_sd_menu.py`
bench drives the wrapper end to end).  It is **not** a hardware result: no real
card, fit, timing or bitstream has been run.  The wrapper also has no
module-level resource count yet (the synth was postponed to protect a
concurrent full-SoC job).

So the SD bring-up now has three phases:

1. **Phase 1 (constraints only):** SD init/identify, read sector 0, print the
   MBR signature over UART.  Uses the top as it stands.
2. **Phase 2 (RTL integration, done in simulation):** `SD_MENU=1` instantiates
   `besm6_tang_sd_menu`, scans FAT, loads a `.JOB` and hands over the card.
3. **Phase 3 (hardware):** real-card bring-up, fit/timing, then the menu on a
   physical Tang.

Do not describe Phase 3 as done until a real card and a fitted bitstream are
tested.

---

## 4. Bring-up checklist

Run in this order.  Do not skip a must-pass item to reach video.

### 4.1 Must pass

| # | Check | Pass criterion | How |
|---|---|---|---|
| 1 | **Power rails** | 5 V input, 3.3 V, 1.5 V (60K key bank), 1.8 V (only if VCCX=1.8) all within the dockboard spec; no brown-out on plug-in | DMM/scope before programming |
| 2 | **50 MHz clock** | V22 = 50.0 MHz ± oscillator spec | scope/frequency counter |
| 3 | **Reset polarity** | AA13 low → SoC held in reset; release → runs; no re-trigger from bounce | scope on AA13 + UART/LED |
| 4 | **UART** | 115200 8N1 echo/loopback works both directions | terminal log |
| 5 | **SD init/identify** | CMD0/CMD8/CMD55+ACMD41/CMD58 complete; `sd_init_done=1`, `sd_init_error=0`; CMD17 reads sector 0 | UART status / logic analyser |
| 6 | **SD MBR** | sector 0 ends `55 AA`; partition type 0x06/0x0C; media base 24576 (60K) | hex dump over UART |
| 7 | **Video clocks** | `pclk_o` = 25.0 MHz (stub); line period 31.78/32.0 µs (31.47/31.25 kHz); frame ≈ 16.8 ms; `de_o` high 640 px/line | scope/logic analyser |
| 8 | **Monitor** | monitor locks and shows a stable 640×480 raster (test pattern is enough) | photo of screen |
| 9 | **Keys** | AB13 and Y12 each produce exactly one page change per press; AA13 resets | UART/LED/page indicator |

### 4.2 Nice to have (or must-pass only for the path you claim)

| # | Check | Notes |
|---|---|---|
| 10 | **PS/2** | Must-pass **if** PS/2 is the chosen keyboard.  Idle-high, F1/F2/F3 scancodes, no frame errors. |
| 11 | **Home key** | Add a PMOD key to `key_i[2]`; otherwise skip. |
| 12 | **Text UI** | Readable 80×30 text; АЦПУ/Терминал/Debug pages switch. |
| 13 | **Colour depth** | 4-bit ladder first; 6/8-bit later.  Analog network must meet 0.7 Vpp/75 Ω. |
| 14 | **FAT scan + `.JOB`** | `SD_MENU=1`: scan FAT, print menu, F1+Enter loads drum 1, handover to the store. Wired in RTL; hardware unverified. | UART log + SD activity |
| 15 | **HDMI (Gowin only)** | PLL lock, `OSER10` placement, monitor detects, stable image.  Not applicable to the OSS/VGA build. |
| 16 | **fmax/utilisation** | Record the fit report; do not call it timing closure unless WNS ≥ 0. |

### 4.3 Evidence to capture

A claim without an artefact is not a bring-up result.  Capture and keep:

- **Photos:** board with probe points, VGA/HDMI cable, monitor showing the test
  pattern, SD card and PS/2 adapter (if used).
- **UART logs:** full text log with the exact baud/port and the commands sent
  (e.g. `python -m serial.tools.miniterm COM5 115200 --logging out/uart.log`).
- **Scope/logic-analyser captures:** 50 MHz, `pclk_o`, `hsync_o`/`vsync_o`,
  `de_o`, SD `sclk` during init (~305 kHz) and fast mode; PS/2 clock/data.
  Save the screenshot and the CSV.
- **Bitstream hash:** `Get-FileHash -Algorithm SHA256 <file>.fs` (and the
  `.json`/`.rpt` if a fit was run).
- **SD image hash:** `Get-FileHash -Algorithm SHA256 out/<name>/sd.img`.
- **Tool versions and commit:** record `git rev-parse HEAD`, Gowin version (if
  used), nextpnr/Yosys versions, and the exact CST/SDC file list.
- **Fit report:** utilisation, WNS/TNS, unrouted nets, and the exact placer
  options.  Keep it even if it fails.

---

## 5. Verified / placeholder / not claimed

Pin **locations** marked "verified" are present in the Sipeed all-pin CST
and/or the Dock schematic.  They are not board-tested.  Exact files:

- `fpga/tang60k/tang60k_dock.cst` — 60K Dock (real locations)
- `fpga/tang138k/tang138k_dock.cst` — 138K Dock (real locations)
- `fpga/tang60k/tang60k_hdmi.cst` — HDMI/DVI fragment (real TMDS/HPD pins)

| Item | Label | Where / why |
|---|---|---|
| 50 MHz oscillator on V22 | **verified (source)** | SOM schematic + Sipeed PLL; not measured here |
| VGA stub 25.0 MHz (`PLL_IMPL=0`) | **verified (RTL/sim)** | `besm6_tang_clock` divide-by-2; not monitor-certified |
| 640×480@60 timing / negative sync | **verified (RTL/sim)** | `besm6_video_text`; no scope/monitor result |
| VGA pin map on PMOD/2x20P | **placeholder** | header map not in Sipeed CST; tokens in `fpga/common/tang_pmod_vga.cst` |
| VGA R-2R analog network | **placeholder** | example topology; 0.7 Vpp/75 Ω compliance unproven |
| TMDS pins J14/H14, J15/H15, K17/J17, G15/G16, HPD K13 | **verified (source)** | `tang60k_hdmi.cst`; location only |
| HDMI PLL 25.175/125.875 | **placeholder** | must be generated in Gowin IP; OSS route blocked |
| HDMI link / monitor | **not claimed** | no PHY fit, no board test; OSS PLL→IOLOGIC failure |
| UART V14 (RX) / U15 (TX) | **verified (source)** | location; 60K RX IO standard still needs a board check |
| PS/2 `ps2_clk_i` / `ps2_data_i` | **placeholder** | `fpga/tang60k/tang60k_keyboard_placeholder.cst` uses fake pins; new tokens in `fpga/common/tang_pmod_ps2.cst` |
| User keys AB13 / Y12 | **verified (source)** | real Dock locations; active-low |
| Reset AA13 (active-low) | **verified (source)** | real location; inverted in the top; not debounced as a key |
| Home key `key_i[2]` | **not available** | AA13 is reset; add a PMOD key |
| SD SPI V15 / Y16 / AA15 / W15 | **verified (source)** | real locations; electrical/hot-plug untested |
| SD card-detect / write-protect | **verified (source): not routed** | tie `0` in the wrapper |
| SD init + sector read (RTL) | **verified (sim)** | `besm6_sd_spi`; no real card |
| FAT16/FAT32 + `.JOB` menu (RTL) | **verified (sim)** | `besm6_dub_menu` / loader bench; Tang 60K `SD_MENU=1` wrapper bench + Icarus elaboration; **not** hardware |
| `.JOB` menu on hardware | **not claimed** | needs a real card and a fit/bitstream |
| 60K full fit (64K/128K, BSRAM drums) | **not claimed** | 60K is 32K-only; no fit |
| Gowin fit / timing / bitstream | **not claimed** | Gowin EDA not run here |
| OSS full-SoC fit | **not claimed** | host RAM constrained; no full fit |
| Board fmax | **not claimed** | only OOC core numbers exist (see §6) |

---

## 6. Board recommendation

### 6.1 Tang 138K — full machine

Use the **138K** (`GW5AST-LV138PG484A`, 340 BSRAM) for the full machine:

- 32K/64K main on-chip; 128K needs external SRAM or the DDR3 seam.
- Full text video (11 BSRAM) and the SD store fit comfortably next to the
  SoC; the BSRAM pressure that dominates the 60K is not a concern here.
- The same Dock board, UART, SD and key pins apply; set
  `MEDIA_SD_BASE_SECTOR=24576` for the FAT layout.

This is still **not a fit claim**: the 138K OOC pipeline core measured
20.31 MHz on `GW5AST-138C`, and the full-SoC fmax has not been measured.

### 6.2 Tang 60K — minimal VGA/UART/2 keys + reset/SD build

Use the **60K** (`GW5AT-LV60PG484A`) only for the minimal machine:

- **32K main only** (`MEM_PROFILE=0`); 64K and on-chip drum banks do not fit.
- Compact video: roughly **96 main + 5 video + 3 SD = 104/118 BSRAM**,
  leaving ~14 blocks.  Full video is 110/118.  The FAT loader, if integrated,
  adds LUT/FF pressure (its sector buffers are registers, not BSRAM).
- Drums/disks are on SD (`DRUM_ON_SD=1`); there is no DDR3 drum controller.
- Keys are in a **1.5 V bank**; put any PMOD VGA/PS/2 on a 3.3 V bank and
  verify the header's bank voltage.

**Placement/timing risk is real, not theoretical.**  The 60K core-only OOC
pipeline run reached **21.37 MHz** (default placer failed; `--placer-heap-beta
0.8` was required; 175 hold/min violations), which is **below the 25 MHz VGA
stub and well below 33 MHz**.  The golden core's full-SoC fmax is unmeasured.
So even the minimal 60K build may fail to close 25 MHz once the SoC, video and
SD are combined.  Treat the 60K as a "try it, measure it" target, not a
guaranteed machine.  The 138K is the honest default for a full machine.

---

## 7. Files added by this plan

| File | Purpose |
|---|---|
| `docs/board-bringup.md` | this document |
| `fpga/common/tang_pmod_vga.cst` | commented VGA/2x20P template with **tokens** (not addable as-is) |
| `fpga/common/tang_pmod_ps2.cst` | commented PS/2 + optional home-key template with **tokens** |

No real Dock CST was edited.  The templates are inert unless explicitly added
to a project and their tokens are replaced with verified ball numbers.
