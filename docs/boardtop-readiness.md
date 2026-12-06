# Board-top readiness — Tang 138K full machine

**Status: static analysis only. This is not a fit, bitstream, timing or board
claim.**

**Status update (2026-12-06): the first board-top artifact candidate is now
prepared.**  `besm6_tang138k_vga_board_top` exposes 40 bits and the merged
`tang138k_dock_vga_rgb666.cst` assigns all 40 (18 standard Dock + 22
RGB666/sync/clock).  The build recipe and harness path exist, but they have
**not been run**: no synthesis, fit, bitstream or timing claim is made yet.
See §7 for the exact command and §8 for the remaining hardware UNKNOWNs.

The original 60-bit full-top audit still applies to the non-VGA wrapper:  The current `.fs` is from the **measurement** top
(`besm6_tang138k_full_meas_8m33_top`) with the placeholder VGA CST
(`tang138k_full_meas_vga.cst`).  Its manifest records a `-NoSdc` run in which
all clocks were compared to 8.333 MHz and the pixel domain **fails** the
25 MHz target; it is not a validated timing/bitstream artifact.  The real board
top (`besm6_tang138k_full_8m33_top` / `besm6_tang138k_full_top`) has **60
top-level I/O bits**, of which the real Dock CST assigns **18**.  It cannot be
fitted as written without a board wrapper/CST decision.

## 1. Inputs

| Item | Path | Notes |
|---|---|---|
| Board top | `fpga/tang138k/besm6_tang138k_full_8m33_top.sv` | thin wrapper over `besm6_tang138k_full_top`; same ports |
| Board top | `fpga/tang138k/besm6_tang138k_full_top.sv` | 60 top-level I/O bits |
| Measurement top | `fpga/tang138k/besm6_tang138k_full_meas_top.sv` | 33 bits; trimmed I/O; the existing `.fs` |
| Real Dock CST | `fpga/tang138k/tang138k_dock.cst` | real Sipeed locations; no VGA/RGB/TMDS/PS-2 |
| Measurement CST | `fpga/tang138k/tang138k_full_meas_vga.cst` | 33 bits; 15 placeholder camera-net VGA balls |
| VGA wrapper CST | `fpga/common/tang_vga_138k.cst` | 4-4-4 names for `besm6_tang_vga_board`, not the full board top |
| PS/2 template | `fpga/common/tang_pmod_ps2.cst` | **template tokens**, not real pins |
| HDMI CST | `fpga/tang60k/tang60k_hdmi.cst` | not added by the 138K TCL; Dock CST HDMI block is commented |

## 2. Top-level port table (board top)

`CST` = assigned by `tang138k_dock.cst` (the file the Gowin TCL adds).
`Other` = any optional/placeholder file that could assign it.

| Port | Bits | CST | Other | Status |
|---|---:|---|---|---|
| `clk_50m_i` | 1 | **V22**, LVCMOS33, 3.3 V | same ball in VGA CSTs | assigned |
| `dock_rst_n_i` | 1 | **AA13**, LVCMOS33, 3.3 V, pull-up | same in VGA CSTs | assigned |
| `uart_rx_i` | 1 | **V14**, LVCMOS33, 3.3 V, pull-up | same in VGA CSTs | assigned; V14 is rev 31004+ (older 31002: Y14) |
| `uart_tx_o` | 1 | **U15**, LVCMOS33, 3.3 V, drive 8 | same in VGA CSTs | assigned |
| `sd_sclk_o` | 1 | **V15**, LVCMOS33, 3.3 V | same in VGA CSTs | assigned |
| `sd_mosi_o` | 1 | **Y16**, LVCMOS33, 3.3 V | same in VGA CSTs | assigned |
| `sd_miso_i` | 1 | **AA15**, LVCMOS33, 3.3 V | same in VGA CSTs | assigned |
| `sd_cs_n_o` | 1 | **W15**, LVCMOS33, 3.3 V | same in VGA CSTs | assigned |
| `key_i[0]` | 1 | **AB13**, LVCMOS33, 3.3 V, pull-up | same in VGA CSTs | assigned |
| `key_i[1]` | 1 | **Y12**, LVCMOS33, 3.3 V, pull-up | same in VGA CSTs | assigned |
| `key_i[2]` | 1 | **—** | PMOD template token only | **unassigned**; default 1, but a top-level port still needs an IO_LOC |
| `ps2_clk_i` | 1 | **—** | `tang_pmod_ps2.cst` is a template | **unassigned**; no verified Dock/header pin |
| `ps2_data_i` | 1 | **—** | template only | **unassigned** |
| `pclk_o` | 1 | **—** | measurement top omits it | **unassigned** |
| `hsync_o` | 1 | **—** | placeholder files use `vga_hsync_o` | **unassigned for this name** |
| `vsync_o` | 1 | **—** | placeholder files use `vga_vsync_o` | **unassigned for this name** |
| `de_o` | 1 | **—** | placeholder files use `vga_de_o` | **unassigned for this name** |
| `rgb_o[23:0]` | 24 | **—** | placeholders are 4+4+4 `vga_r/g/b_o` | **unassigned**; 24 bits vs 12 placeholder balls |
| `page_sel_o[1:0]` | 2 | **—** | none | **unassigned**; observability-only |
| `tmds_d_p_o[2:0]` | 3 | **—** (Dock block commented) | `tang60k_hdmi.cst` not added | **unassigned** |
| `tmds_d_n_o[2:0]` | 3 | **—** | same | **unassigned** |
| `tmds_clk_p_o` | 1 | **—** | same | **unassigned** |
| `tmds_clk_n_o` | 1 | **—** | same | **unassigned** |
| `hpd_en_o` | 1 | **—** | same | **unassigned** |
| `led_o[7:0]` | 8 | **T18 R18 R17 P16 U21 T21 R19 P19**, LVCMOS33, 3.3 V | same in VGA CSTs | assigned |

**Totals:** 60 I/O bits; **18 assigned** by `tang138k_dock.cst`; **42
unassigned** (key2 1, PS/2 2, pclk 1, syncs+DE 3, RGB 24, page_sel 2, TMDS 8,
HPD 1).

## 3. Measurement top vs board top

The measurement top (`besm6_tang138k_full_meas_8m33_top`) is deliberately
trimmed: **33 bits**, all assigned by `tang138k_full_meas_vga.cst` (18 standard
+ 15 placeholder VGA bits).  It uses **4-4-4** `vga_r_o[3:0]` /
`vga_g_o[3:0]` / `vga_b_o[3:0]` / `vga_hsync_o` / `vga_vsync_o` / `vga_de_o`
and **omits** `pclk_o`, `page_sel_o`, `ps2_*`, `key_i[2]` and all TMDS/HPD
ports.

Consequences for the board top:

- The measurement CST cannot constrain the board top: the VGA port names and
  widths differ (24-bit `rgb_o`/`hsync_o`/`vsync_o`/`de_o` vs 4-4-4
  `vga_*_o`).
- The 15 placeholder VGA balls are **camera-net** balls, not a verified
  2×20P/header map.  The file headers say so; the camera FPC may not expose
  them as general I/O.  They are acceptable for an OSS placement experiment,
  not for a board claim.
- The board top still needs `pclk_o`, `page_sel_o`, TMDS/HPD, PS/2 and
  `key_i[2]` resolved; the measurement top avoided them by trimming.

## 4. Pin / voltage verification

| Group | Pin names and bank | Verified source | Caveat |
|---|---|---|---|
| Clock | `clk_50m_i` **V22**, LVCMOS33, 3.3 V | `tang138k_dock.cst` / Sipeed 138K | 50 MHz oscillator, not 33 MHz |
| Reset / keys | `dock_rst_n_i` **AA13**; `key_i[0]` **AB13**; `key_i[1]` **Y12**; all LVCMOS33, 3.3 V, pull-up | `tang138k_dock.cst` | 138K keys are 3.3 V; the 60K 1.5 V key bank caveat does **not** apply |
| UART | RX **V14**, TX **U15**, LVCMOS33, 3.3 V | `tang138k_dock.cst` | rev 31002 used Y14 for RX; verify the board revision |
| SD | CLK **V15**, CMD **Y16**, DAT0 **AA15**, DAT3/CS **W15**, LVCMOS33, 3.3 V | `tang138k_dock.cst` | CD/WP not wired; tie safe values |
| LEDs | **T18 R18 R17 P16 U21 T21 R19 P19**, LVCMOS33, 3.3 V | `tang138k_dock.cst` | |
| PS/2 | **no real pins** | `tang_pmod_ps2.cst` template only | use a 3.3 V bank, external pull-ups/level shifter; never 5 V into the FPGA |
| VGA/RGB | board top names **unassigned**; 15 placeholder camera-net balls in `tang_vga_138k.cst` / `tang138k_full_meas_vga.cst` (LVCMOS33, 3.3 V) | placeholder files; not schematic-verified | camera FPC vs 2×20P header still must be confirmed |
| TMDS/HPD | **unassigned** by default; commented block in `tang138k_dock.cst`: J14/H14, J15/H15, K17/J17, G15/G16, K13 | Dock CST comments / `tang60k_hdmi.cst` | `LVCMOS33D`, 3.3 V; VCCX (1.8 V for the 60K demo) is a separate supply, follow the 138K Sipeed project |

Note: the Dock CST's TMDS lines are **commented**, and they constrain only the
P ball with `LVCMOS33D` (the N ball is the paired differential pin).  The board
top exposes separate `tmds_*_p_o`/`tmds_*_n_o` ports; with `HDMI_PHY_IMPL=0` the
N side is tied low and no active TMDS constraint exists.  A real HDMI build
needs the vendor differential output/OSER10 path, not two independent LVCMOS
pins.
| `page_sel_o` / `pclk_o` | **no pin** | none | observability/debug only; omit or move to spare pins in a wrapper |

## 5. Duplicated / conflicting pins

- `tang138k_dock.cst`, `fpga/common/tang_vga_138k.cst` and
  `tang138k_full_meas_vga.cst` all repeat the **same 18** standard pins
  (clock, reset, key0/1, UART, SD, LEDs).  Add **exactly one** of them to a
  project; adding two produces duplicate `IO_LOC`s for the same ball.
- `tang_vga_138k.cst` and `tang138k_full_meas_vga.cst` define the **same 15**
  placeholder VGA balls; do not add both.
- `tang138k_dock_vga_rgb666.cst` is the single merged file for the VGA board
  top (18 standard + 22 RGB666).  Do **not** add `tang138k_dock.cst` or
  `tang138k_dock_rgb666_lcd.cst` together with it: the standard or RGB
  `IO_LOC`s would be repeated.  `tools/check_board_cst.py` fails on any
  duplicate ball or uncovered wrapper port.
- The Dock CST's HDMI block is **commented**.  If it is uncommented, do not
  also add `tang60k_hdmi.cst` (duplicate TMDS `IO_LOC`s).
- `tang_pmod_ps2.cst` uses token names (`PMOD_PS2_CLK`, …), not real balls; it
  must not be added as-is.
- No active ball conflict was found between the Dock CST and the placeholder
  VGA CSTs (the VGA balls are distinct from the standard pins), but the VGA
  balls themselves are unverified camera nets.

## 6. Board-top checklist

1. **Choose the first board I/O set.**  For a minimal bring-up: clock, reset,
   UART, SD, LEDs, two keys.  Add VGA only after the header map is verified.
2. **Use one standard CST only:** `tang138k_dock.cst`.  Do not add a VGA CST
   that repeats the standard pins.
3. **Resolve the 42 unassigned bits** in a dedicated board wrapper/CST:
   - remove/tie `key_i[2]`, `ps2_clk_i`, `ps2_data_i` for a no-keyboard build;
   - remove/tie `pclk_o`, `page_sel_o` (not required for text VGA);
   - map 12 of `rgb_o[23:0]` to the verified VGA header (or shrink the wrapper
     to 4-4-4); do not leave the other 12 unconstrained;
   - remove/tie `tmds_*`/`hpd_en_o` unless HDMI is explicitly in scope.
4. **Verify the VGA/PS-2 header map** from the actual dockboard schematic or
   continuity test.  The current balls are camera-net placeholders.
5. **If HDMI is in scope:** use `HDMI_PHY_IMPL=1`, the 5× pixel clock, the
   Gowin `OSER10`/`ELVDS` constraints, `tang60k_hdmi.cst`, and the correct
   VCCX; do not combine with the commented Dock HDMI block.
6. **Check the 138K bank VCCIO** for every assigned pin; the active Dock CST
   uses 3.3 V.  The 60K 1.5 V key bank does not apply to the 138K.
7. **Only then run a fit.**  The current measurement `.fs` is not a board
   bitstream: it uses the trimmed top and placeholder VGA balls.
8. **No board/hardware claim** until the fitted `.fs` is programmed and the
   UART, SD, VGA and keys are exercised on the real Dock.

## 6.1 Public-source follow-up

`docs/tangconsole-138k-pinout.md` records the public Sipeed balls found after
this audit.  It resolves the Dock HDMI P/N pairs (J14/H14, J15/H15, K17/J17,
G15/G16), the official `tmds_psv` **K14** (not the repo's commented K13), and
the 40-pin RGB666 LCD balls (L14/L15/N20/L19 plus 18 colour bits).  With those,
**45/60** board-top bits are assignable from public sources; **15/60** remain
UNKNOWN or need a wrapper/tie (key2, PS/2, page_sel, TMDS N-side, lower RGB
bits).  The proposed companion CST is
`fpga/tang138k/tang138k_dock_rgb666_lcd.cst` (PROPOSAL / VERIFY-SCHEMATIC).
The corresponding board top is
`fpga/tang138k/besm6_tang138k_vga_board_top.sv`: the full-machine profile with
a 6:6:6 RGB output, exposing **40/60** bits (18 standard + 22 RGB666/sync).
The five omitted bits are the HDMI P/PSV signals; HDMI needs the vendor TMDS
PHY and is a separate wrapper.  The wrapper ties `key_i[2]`, `ps2_clk_i` and
`ps2_data_i` high and leaves `page_sel_o`/TMDS/HPD unconnected.
No PMOD VGA CST is proposed: the documented RGB path is the 40-pin RGB666 LCD,
not the PMOD headers, and the PMOD header ball map is not public.

The merged build artifact is now `tang138k_dock_vga_rgb666.cst` (18 + 22 = 40
pins) plus the recipe `besm6_tang138k_vga_board_8m33.ys`; see §7.

## 7. First board-top artifact candidate (VGA/RGB666)

This is the **first board-top artifact candidate**, not a fitted artifact.

| Item | Path |
|---|---|
| Board top | `fpga/tang138k/besm6_tang138k_vga_board_top.sv` |
| Merged CST | `fpga/tang138k/tang138k_dock_vga_rgb666.cst` |
| Synth recipe | `fpga/tang138k/besm6_tang138k_vga_board_8m33.ys` |
| Harness | `fpga/tang138k/run_138k_full.ps1` |
| SDC | `fpga/tang138k/tang138k_8m33.sdc` |
| CST checker | `tools/check_board_cst.py` |
| Source test | `tests/test_tang138k_board_cst.py` |

The wrapper exposes **40 bits**: 18 standard Dock (clock, reset, key0/1, UART,
SD, eight LEDs) + 22 RGB666 (pclk, DE, HS, VS, 6:6:6 RGB).  The merged CST
assigns all 40, with **40 distinct balls**.  `key_i[2]`, PS/2, `page_sel_o`,
TMDS/HPD and the lower two bits of each RGB channel are deliberately not
exposed.

Exact build command (**not run in this change**):

```pwsh
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 `
  -Stage All -Top vga_board -Profile 8m33_vga `
  -RequireTimingGate -KeepRoutedJson
```

`-Top vga_board` is an alias for `-Profile 8m33_vga`.  The path selects:

- recipe `besm6_tang138k_vga_board_8m33.ys`: full `besm6_tang138k.f`, top
  `besm6_tang138k_vga_board_top`, `BESM6_NO_HOSTED_MATH=1`, the Gowin GW5A
  BRAM map, ABC9 `-maxlut 8 -W 500`, and `setundef -zero`;
- merged CST `tang138k_dock_vga_rgb666.cst`;
- SDC `tang138k_8m33.sdc` (50 MHz input, 8.333 MHz SoC, 25 MHz pixel), applied
  with `-Sdc` (not `-NoSdc`); `tools/check_sdc_pins.py` must bind every exact
  clock pin before P&R;
- `-RequireTimingGate` (fatal on a missing/ambiguous domain, a wrong applied
  period, or a silent `--freq` fallback) and `-KeepRoutedJson`.

Outputs are distinct from the measurement build:

- `fpga/tang138k/logs/138k-8m33-vga-board/besm6_tang138k_vga_board_8m33.json`
- `fpga/tang138k/logs/138k-8m33-vga-board/stat-8m33-vga-board.json`
- `fpga/tang138k/logs/138k-8m33-vga-board/pnr-<stamp>/...` summaries/reports.

Preparation checks that **were** run (no Yosys/P&R/fit):

- `python tools/check_board_cst.py` -> **PASS**: 40 pins = 18 + 22, 40
  distinct balls, 40 wrapper bits covered, no duplicate port.
- Icarus elaboration of `besm6_tang138k_vga_board_top` and
  `besm6_tang138k_vga_board_check` from the full 68-file list -> **pass**.
- `tests/test_tang138k_board_cst.py`, `tests/test_tangconsole_pinout.py` and
  `tests/test_pnr_harness.py` -> **17 passed**.

## 8. Remaining hardware UNKNOWNs

1. **RGB666 adapter/FPC schematic and continuity.**  The 22 balls are the
   Sipeed example balls, not a VGA-connector map.  Confirm the 40-pin
   FPC/header order, the 3.3 V bank, the panel reset/backlight/ground pins and
   the external RGB-to-VGA adapter before connecting a monitor or panel.
2. **PMOD header map.**  It is not part of the public all-pin CST, so no PMOD
   VGA or PS/2 pins are assigned.  Do not guess header balls.
3. **PS/2.**  No physical Dock PS/2 pins are documented;
   `ps2_clk_i`/`ps2_data_i` are tied high in this wrapper.
4. **True RGB888.**  The Dock wiki calls the interface "RGB888", but the
   public example uses RGB666.  The lower two bits per channel
   (`rgb_o[17:16]`, `rgb_o[9:8]`, `rgb_o[1:0]`) have no documented balls.  A
   true RGB888 build needs a verified 24-bit map and is not this wrapper.
5. **UART RX board revision.**  V14 is for the 31004+ Dock; older 31002 boards
   used Y14.  Confirm the revision before relying on the UART.
6. **HDMI / PSV.**  The five HDMI P/PSV bits (including the K14 `tmds_psv`
   correction) are omitted.  HDMI needs the vendor TMDS PHY/OSER10 path and a
   separate wrapper; it is not this VGA board top.
7. **No board test.**  There is no fitted `.fs` for this wrapper, no
   programming, and no monitor/SD/UART/key exercise on hardware.

## 9. Non-claims

This is a static comparison of RTL port names, CST files and the existing
measurement-top artifacts.  It does not claim a board fit, `.fs`, pinout
correctness, voltage-bank correctness, timing, monitor output, SD operation or
PS/2 operation.  The VGA and PS/2 ball names remain placeholders until checked
against the dockboard schematic.
