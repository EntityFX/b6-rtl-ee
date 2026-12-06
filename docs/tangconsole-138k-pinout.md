# Tang Console 138K / Tang Mega 138K Dock — public pinout findings

**Status: web/document research only. This is not a board fit, bitstream,
timing or hardware claim.**  It records only ball numbers found in public
Sipeed sources.  Anything not found is listed as **UNKNOWN**; no ball is
guessed.

## 0. Sources

| Source | URL |
|---|---|
| Tang Mega 138K Dock wiki | https://wiki.sipeed.com/hardware/en/tang/tang-mega-138k/mega-138k.html |
| Tang Console wiki | https://wiki.sipeed.com/hardware/en/tang/tang-console/mega-console.html |
| TangMega-138K-example repo | https://github.com/sipeed/TangMega-138K-example |
| Official HDMI factory config (issue #6, Sipeed collaborator) | https://github.com/sipeed/TangMega-138K-example/issues/6 |
| RGB666 LCD CST | https://github.com/sipeed/TangMega-138K-example/blob/main/lcd_rgb666_screen/eda_proj/src/eda_proj.cst |
| DVP/RGB example CST (camera + LCD) | https://github.com/sipeed/TangMega-138K-example/blob/main/dvp_rgb/ov5640_480_272/src/top.cst |
| PMOD-LED example CST | https://github.com/sipeed/TangMega-138K-example/blob/main/pmod_led/eda_proj/src/eda_proj.cst |
| 486tang (Console PS/2 is host emulation) | https://github.com/nand2mario/486tang |

Key public facts:

- The **Dock** has **HDMI TX/RX**, **no VGA connector**, and an **RGB888 screen
  interface**.  Its two **PMOD** headers are multiplexed with the **DVP CONN**
  and the **2×20P header** at the top.  It has 3 user keys + 1 reconfig key,
  8 PMOD LEDs + 4 battery LEDs, and a 1-bit SDIO/SPI SD slot.  (Dock wiki.)
- The **Console 138K** is a different dock board for the same 138K SOM:
  **HDMI TX**, **2 PMOD**, **2 independent 2×20P headers**, **RGB888 screen +
  RGB-to-VGA converter**, **2 user keys + 1 reconfig**, **3 battery + 3 user
  (2× RGB) LEDs**, **microSD 4-bit**, **no PS/2**.  (Console wiki.)
- The official HDMI factory config uses the Dock/Console **TMDS P/N pairs
  directly from FPGA differential pins**; there is no external PHY in that
  path.  It also uses the MS5351 27 MHz reference on V10 and requires
  `tmds_psv` K14 high.  (Issue #6, Sipeed collaborator.)

## 1. Tang Mega 138K Dock — documented pins

These are the balls used by the official Dock examples.  Bank/IO values are
from the cited `.cst` files; all listed standard/interface pins are
**LVCMOS33, BANK_VCCIO=3.3**.

### 1.1 Clock, reset, keys, UART, SD, LEDs

| Function | Board-top port | Ball | IO / bank | Source |
|---|---|---|---|---|
| 50 MHz oscillator | `clk_50m_i` | **V22** | LVCMOS33, 3.3 V | Dock CST; `dvp_rgb/.../top.cst` (`clk`) |
| Reset key / active-low | `dock_rst_n_i` | **AA13** | LVCMOS33, 3.3 V, pull-up | Dock CST; `dvp_rgb/.../top.cst` (`rst_n`) |
| User key 0 | `key_i[0]` | **AB13** | LVCMOS33, 3.3 V, pull-up | Dock CST / Sipeed all-pin |
| User key 1 | `key_i[1]` | **Y12** | LVCMOS33, 3.3 V, pull-up | Dock CST / Sipeed all-pin |
| UART RX | `uart_rx_i` | **V14** | LVCMOS33, 3.3 V | Dock CST (rev 31004+; older 31002 Y14) |
| UART TX | `uart_tx_o` | **U15** | LVCMOS33, 3.3 V | Dock CST |
| SD CLK | `sd_sclk_o` | **V15** | LVCMOS33, 3.3 V | Dock CST |
| SD CMD/DI | `sd_mosi_o` | **Y16** | LVCMOS33, 3.3 V | Dock CST |
| SD DAT0/DO | `sd_miso_i` | **AA15** | LVCMOS33, 3.3 V | Dock CST |
| SD DAT3/CS | `sd_cs_n_o` | **W15** | LVCMOS33, 3.3 V | Dock CST |
| PMOD LED 0..7 | `led_o[0..7]` | **T18, R18, R17, P16, U21, T21, R19, P19** | LVCMOS33, 3.3 V | Dock CST; `pmod_led` example (order reversed) |

The Dock has 3 user keys total: two are `key_i[0]`/`key_i[1]`; the third is the
reset key **AA13** (`dock_rst_n_i`).  There is **no separate `key_i[2]` pin**
unless a PMOD button is added.  The reconfig key is a dedicated configuration
pin (N12), not a general GPIO.

### 1.2 HDMI / TMDS (official factory configuration)

The FPGA drives the TMDS pairs directly; there is no external PHY in the
official example.  The P/N pair is written as two balls in `IO_LOC`.

| Function | Ball pair | IO | Source |
|---|---|---|---|
| TMDS data lane 0 | **J14 (P) / H14 (N)** | LVCMOS33, 3.3 V, drive 3.5 | Issue #6 (factory config) |
| TMDS data lane 1 | **J15 (P) / H15 (N)** | LVCMOS33, 3.3 V, drive 3.5 | Issue #6 |
| TMDS data lane 2 | **K17 (P) / J17 (N)** | LVCMOS33, 3.3 V, drive 3.5 | Issue #6 |
| TMDS clock | **G15 (P) / G16 (N)** | LVCMOS33, 3.3 V, drive 3.5 | Issue #6 |
| TMDS power-save / enable | **K14** | LVCMOS33, 3.3 V, pull-up; drive **1** for HDMI | Issue #6 (`tmds_psv`) |
| MS5351 27 MHz reference | **V10** | LVCMOS33, 3.3 V, **PULL_MODE=NONE** | Issue #6 (`ms5351_clk`) |

**Important correction:** the repo's `tang138k_dock.cst` has a commented
`hpd_en_o` at **K13** (copied from the 60K HDMI CST).  The official 138K
factory config uses **K14** for `tmds_psv` and drives it high.  Do not use K13
as the 138K TMDS enable without a hardware check.  The board top's
`hpd_en_o` is not necessarily the same function as `tmds_psv`; a board wrapper
should tie K14 high (or drive it from a verified enable) and keep `hpd_en_o`
separate.

The board top exposes separate `tmds_d_p_o`/`tmds_d_n_o`/`tmds_clk_p_o`/
`tmds_clk_n_o` ports.  The official example uses a single differential port per
lane (P/N pair).  A real HDMI wrapper must use the vendor differential
primitive (`TLVDS_OBUF`/`OSER10` path), not two independent LVCMOS pins.  The
current `besm6_hdmi_tx` with `HDMI_PHY_IMPL=0` ties the TMDS outputs low; this
is not an HDMI-ready path.

### 1.3 RGB666 LCD interface (the only documented RGB output path)

The official `lcd_rgb666_screen` example drives a 40-pin RGB666 TN LCD in
SYNC-DE mode.  The same `lcd_*` balls appear in the DVP example CST.  All are
LVCMOS33, 3.3 V, drive 24.

| LCD signal | Wrapper port | Ball | Source |
|---|---|---|---|
| Pixel clock (`sc_clk`) | `pclk_o` | **L19** | LCD CST / DVP CST (`lcd_dclk`) |
| Data enable (`sc_de`) | `de_o` | **L14** | LCD CST / DVP CST (`lcd_de`) |
| Horizontal sync (`sc_hs`) | `hsync_o` | **N20** | LCD CST / DVP CST (`lcd_hs`) |
| Vertical sync (`sc_vs`) | `vsync_o` | **L15** | LCD CST / DVP CST (`lcd_vs`) |
| Red bit 5 (MSB, `rgb_o[23]`) | `rgb6_r[5]` | **K21** | LCD CST (`r_out[5]`) |
| Red bit 4 (`rgb_o[22]`) | `rgb6_r[4]` | **K22** | LCD CST |
| Red bit 3 (`rgb_o[21]`) | `rgb6_r[3]` | **J22** | LCD CST |
| Red bit 2 (`rgb_o[20]`) | `rgb6_r[2]` | **H22** | LCD CST |
| Red bit 1 (`rgb_o[19]`) | `rgb6_r[1]` | **G17** | LCD CST |
| Red bit 0 (LSB, `rgb_o[18]`) | `rgb6_r[0]` | **G18** | LCD CST |
| Green bit 5 (MSB, `rgb_o[15]`) | `rgb6_g[5]` | **L18** | LCD CST (`g_out[5]`) |
| Green bit 4 (`rgb_o[14]`) | `rgb6_g[4]` | **N22** | LCD CST |
| Green bit 3 (`rgb_o[13]`) | `rgb6_g[3]` | **M22** | LCD CST |
| Green bit 2 (`rgb_o[12]`) | `rgb6_g[2]` | **M21** | LCD CST |
| Green bit 1 (`rgb_o[11]`) | `rgb6_g[1]` | **L21** | LCD CST |
| Green bit 0 (LSB, `rgb_o[10]`) | `rgb6_g[0]` | **K18** | LCD CST |
| Blue bit 5 (MSB, `rgb_o[7]`) | `rgb6_b[5]` | **M20** | LCD CST (`b_out[5]`) |
| Blue bit 4 (`rgb_o[6]`) | `rgb6_b[4]` | **L16** | LCD CST |
| Blue bit 3 (`rgb_o[5]`) | `rgb6_b[3]` | **K16** | LCD CST |
| Blue bit 2 (`rgb_o[4]`) | `rgb6_b[2]` | **N18** | LCD CST |
| Blue bit 1 (`rgb_o[3]`) | `rgb6_b[1]` | **N19** | LCD CST |
| Blue bit 0 (LSB, `rgb_o[2]`) | `rgb6_b[0]` | **M18** | LCD CST |

Caveats:

- The Dock wiki says "RGB888 screen"; the public example is **RGB666**.  Only
  18 colour balls are documented.  The extra 6 balls for a true 8:8:8 path are
  **UNKNOWN**.  The board wrapper
  `fpga/tang138k/besm6_tang138k_vga_board_top.sv` exposes exactly 18 colour
  bits (`rgb6_r/g/b[5:0]` = the upper six bits of each 8-bit channel) plus
  `pclk_o`/`de_o`/`hsync_o`/`vsync_o`; the lower bits are not board ports, so
  there are no unconstrained RGB outputs.
- There is **no VGA connector**.  A VGA monitor needs an external
  **RGB-to-VGA converter**.  The Console wiki explicitly lists that converter;
  the Dock wiki only says "RGB888 screen".  Do not call this a VGA port.
- The example's `reset` ball **F4** is an LCD-panel reset input in that project
  (`LVCMOS15`, `BANK_VCCIO=1.5`).  It is **not** the Dock key AA13 and is not
  mapped here.  Whether F4 is usable/needed on the Dock adapter is UNKNOWN.
- The example's `sc_hs`/`sc_vs` are declared but not driven by its `top.v`
  (SYNC-DE mode).  Mapping the board top's `hsync_o`/`vsync_o` to N20/L15 is a
  proposal for an RGB-to-VGA converter; the LCD example itself may ignore
  them.  Verify the adapter's expected sync mode/polarity.

### 1.4 Camera / DVP and PMOD / 2×20P

The DVP example maps the camera nets exactly:

| Camera net | Ball | Direction in example |
|---|---|---|
| `cmos_scl` | **AA14** | I²C out (unused in VGA maps) |
| `cmos_sda` | **Y13** | I²C in/out |
| `cmos_vsync` | **Y21** | input |
| `cmos_href` | **AB21** | input |
| `cmos_pclk` | **AB20** | input |
| `cmos_xclk` | **AA21** | output |
| `cmos_rst_n` | **Y22** | output |
| `cmos_pwdn` | **AB22** | output |
| `cmos_db[0..7]` | **P14, P15, R16, R14, N15, T20, AA19, AA20** | input |

These are the **DVP camera** balls (3.3 V), and they are the same balls the
repo's placeholder `tang_vga_138k.cst` / `tang138k_full_meas_vga.cst` uses.
They are **not** a published PMOD-connector VGA map.

The `pmod_led` example uses the 8 onboard PMOD LEDs (T18/R18/R17/P16/U21/T21/
R19/P19) for `led[7:0]` and the camera/DVP balls **Y21, Y22, AB21, AB22,
AA21, AA20, AB20, AA19** for `led[15:8]`.  It does **not** publish a PMOD
header pin map.  The two PMOD headers are multiplexed with the DVP CONN and
2×20P header; the exact PMOD pin positions are **UNKNOWN** from public `.cst`
files.  The existing `fpga/common/tang_pmod_vga.cst` remains a token-only
template and must not be used as a real map.

**PS/2:** no physical PS/2 clock/data pins are documented for the Dock or the
Console.  The `486tang` project on the Console implements PS/2 keyboard/mouse
**emulation through a host PC/Mac**, not a physical PS/2 connector
(https://github.com/nand2mario/486tang).  The repo's
`fpga/common/tang_pmod_ps2.cst` is a token-only template; it does not give a
real ball.

## 2. Tang Console 138K — documented vs UNKNOWN

The Console is a **different dock board** for the same 138K SOM.  The
`TangMega-138K-example` repository is the **Dock** example set; its `.cst`
files are not automatically valid for the Console.

| Function | Public finding | Ball status |
|---|---|---|
| HDMI TX | Same TMDS pairs as the Dock; hardware-confirmed on a Console 138K in issue #6: **J14/H14, J15/H15, K17/J17, G15/G16**; `tmds_psv` **K14**; `ms5351_clk` **V10** | **documented** (issue #6) |
| PMOD ×2 | Standard 800 mil, dual PMOD modules (Console wiki) | **UNKNOWN** exact balls |
| 2×20P ×2 | Independent, up to 2×38 I/O, can be modified for DE10-Nano (Console wiki) | **UNKNOWN** exact balls |
| RGB888 / RGB-to-VGA | Console wiki lists an RGB888 screen interface and an RGB-to-VGA converter | **UNKNOWN** exact balls; do not reuse the Dock L14..K18 set without schematic check |
| microSD | 4-bit SDIO/MMC or SPI (Console wiki) | **UNKNOWN** exact balls; Dock V15/Y16/AA15/W15 not confirmed |
| Keys | 2 user keys + 1 reconfig (Console wiki) | **UNKNOWN** exact balls |
| LEDs | 3 battery + 3 user (2× RGB) (Console wiki) | **UNKNOWN** exact balls |
| PS/2 | No PS/2 connector/pins (Console wiki; 486tang uses host PC/Mac emulation) | **UNKNOWN**, no physical pins |
| VGA connector | None; RGB-to-VGA converter is external | N/A |

The Console schematic is **32001C** (Scribd/public PDF) and the all-pin CST is
linked from the Console wiki under `08_Misc`; the text of that CST was not
retrievable in this research, and the Dock example CSTs are not a substitute.
Any Console-specific PMOD/2×20P/RGB/keys/LED ball must come from that CST or a
continuity check.

## 3. What is now assignable on the Dock board top

The board top has **60 top-level I/O bits**.  From public Dock sources:

| Group | Bits | Status |
|---|---:|---|
| Clock, reset, 2 keys, UART, SD, 8 LEDs | 18 | **assignable** (`tang138k_dock.cst`) |
| RGB666 LCD: 18 colour + pclk + DE + HS + VS | 22 | **assignable** (proposal `tang138k_dock_rgb666_lcd.cst`) |
| HDMI: 3 data P + 1 clock P + `hpd_en_o`/PSV | 5 | **assignable** P/PSV balls from issue #6; N sides are paired |
| **Total assignable** | **45 / 60** |  |
| `key_i[2]` | 1 | **UNKNOWN** (no separate Dock key; PMOD button only) |
| PS/2 clock/data | 2 | **UNKNOWN** (no physical Dock/Console pins) |
| `page_sel_o` | 2 | **no physical pin** (internal observability; omit or use verified spare) |
| TMDS N-side separate ports | 4 | paired with J14/H14, J15/H15, K17/J17, G15/G16; need a vendor differential wrapper, not separate pins |
| Lower 2 RGB bits per channel | 6 | **UNKNOWN** (public example is RGB666; no 8:8:8 balls) |
| **Total unresolved / wrapper/tie** | **15 / 60** |  |

If HDMI is out of scope for the first board test, the assignable set is
**40/60** (18 standard + 22 RGB666) and the 5 HDMI P/PSV bits are tied/removed
with the other 15.

**Implemented wrapper:** `fpga/tang138k/besm6_tang138k_vga_board_top.sv` is the
full-machine board top for this 40-bit VGA path.  It exposes the 18 standard
Dock pins (clock/reset/UART/SD/2 keys/8 LEDs) and the 22 RGB666/sync/clock
pins, i.e. **40 / 60** bits.  The missing five are the HDMI P/PSV bits:
`tmds_d_p_o[2:0]`, `tmds_clk_p_o` and `hpd_en_o`.  The wrapper deliberately
does **not** include HDMI because the current tree has no vendor TMDS PHY
(`HDMI_PHY_IMPL=0` ties TMDS low); a real HDMI build is a separate wrapper.
It has the same feature profile as `besm6_tang138k_full_8m33_top` (64K,
SD/FAT menu + media, print, full 128×48 video, UART/keys/timer/RTC, portable
clock, default `SOC_CLK_DIV=6`).

## 4. Proposed CST and the PMOD question

**`fpga/tang138k/tang138k_dock_rgb666_lcd.cst`** is the proposed companion
fragment for the documented 40-pin RGB666 LCD interface.  It maps
`pclk_o`/`de_o`/`hsync_o`/`vsync_o` and `rgb6_r/g/b[5:0]` to the exact Sipeed
balls.  It is marked **PROPOSAL / VERIFY-SCHEMATIC**; it is not a VGA connector
and not a board-verified map.  The names match the wrapper ports, so it can be
combined with the real `tang138k_dock.cst` without renaming or duplicating the
18 standard pins.

**No `tang138k_dock_vga_pmod.cst` was written.**  The public sources do not
support "VGA only via PMOD": the documented RGB output is the 40-pin RGB666 LCD
interface, and the PMOD/2×20P header positions are not published in the
official Dock examples.  Writing a PMOD VGA CST would require guessing balls,
which this task forbids.  The existing `fpga/common/tang_pmod_vga.cst` stays a
token-only template.

## 5. Exact next step for a board-top CST

1. **Decide the first board I/O set.**  UART + SD + LEDs + RGB666 LCD is the
   documented set; HDMI is separate.
2. **Use one standard CST:** `tang138k_dock.cst` (18 pins) plus the proposed
   `tang138k_dock_rgb666_lcd.cst` (22 pins, no duplicates).
3. **Use the implemented board wrapper** `besm6_tang138k_vga_board_top` (or
   clone it for HDMI).  It exposes the 40 documented VGA-path bits and ties /
   removes:
   - `key_i[2]` -> `1'b1` (released; the Dock has key 0/1 plus reset AA13);
   - `ps2_clk_i`, `ps2_data_i` -> `1'b1` (idle high; no verified pins);
   - `page_sel_o` -> open (no physical pin; status is on screen/UART);
   - `tmds_d_p_o`, `tmds_d_n_o`, `tmds_clk_p_o`, `tmds_clk_n_o`, `hpd_en_o` ->
     open (no vendor PHY in this wrapper);
   - the lower two bits of each RGB channel -> not exposed (no documented
     balls).
4. **For HDMI**, use the documented P/N pairs and **K14 high** (not K13); add
   the vendor differential/OSER10 PHY (`HDMI_PHY_IMPL=1`), the 5× clock and
   the Gowin constraints.  The current `HDMI_PHY_IMPL=0` path is tied low.
5. **Verify the 40-pin RGB666 LCD/adapter and the PMOD/2×20P header** with the
   Dock schematic or continuity test.  The exact PMOD VGA map remains UNKNOWN.
6. **For a Console 138K**, obtain the Console 32001C schematic / `08_Misc`
   all-pin CST first.  The Dock RGB/PMOD/SD/key/LED balls are not confirmed for
   the Console; only the HDMI pins are hardware-confirmed in issue #6.
7. **Only after the CST/wrapper and hardware check** run a fit.  This document
   and the CST proposal make no bitstream, timing, VGA, HDMI, monitor, PS/2 or
   hardware claim.
