# VGA / PS/2 on the Tang Dock 2x20P header

Status: **pin research + options, not a board-verified pinout.**  OSS HDMI is
blocked (see [`hdmi-oss-probe.md`](hdmi-oss-probe.md)); this note records what
is actually known about the Dock's 2x20P/camera header and what it would take
to use it for VGA and PS/2.

## 1. Sources checked

- Sipeed `TangMega-60K-example/cam_dvi/src/NEO_DOCK.cst` (fetched).
- Sipeed `TangMega-138K-example/cam_dvi/cam2dvi/src/138K_DOCK.cst` (fetched).
- `fpga/tang60k/tang60k_dock.cst`, `fpga/tang60k/tang60k_hdmi.cst`.
- `docs/dock-pinout.md`, `docs/board-bringup.md`.

The official CSTs list the header signals as the OV5640 **camera** pins, not as
a generic PMOD.  Neither CST publishes a separate "PMOD/2x20P" net map.

## 2. What is verified

The camera-header, TMDS, HPD and LED balls are **identical on the 60K and 138K
Dock CSTs**; all camera/TMDS/LED pins are `LVCMOS33` / 3.3 V.

| Camera signal | Ball | | TMDS signal | Ball(s) |
|---|---|---:|---|---|
| `cmos_pwdn` | AB22 | | `tmds_d_p[0]` | J14,H14 |
| `cmos_rst_n` | Y22 | | `tmds_d_p[1]` | J15,H15 |
| `cmos_xclk` | AA21 | | `tmds_d_p[2]` | K17,J17 |
| `cmos_sda` | Y13 | | `tmds_clk_p` | G15,G16 |
| `cmos_scl` | AA14 | | `hpd_en` | K13 |
| `cmos_db[7]` | AA20 | | `state_led[0..4]` | T18,R18,R17,P16,U21 |
| `cmos_db[6]` | AA19 | | | |
| `cmos_db[5]` | T20 | | | |
| `cmos_db[4]` | N15 | | | |
| `cmos_db[3]` | R14 | | | |
| `cmos_db[2]` | R16 | | | |
| `cmos_db[1]` | P15 | | | |
| `cmos_db[0]` | P14 | | | |
| `cmos_pclk` | AB20 | | | |
| `cmos_href` | AB21 | | | |
| `cmos_vsync` | Y21 | | | |

The Dock board CST uses 8 PMOD LEDs (`T18,R18,R17,P16,U21,T21,R19,P19`); the
camera CST lists only the first five.  T21/R19/P19 are therefore the only
"extra" 3.3 V pins outside the 16 camera signals.

## 3. What is NOT verified

- The physical connector type/wiring of the 2x20P header (camera FPC vs PMOD)
  and whether it can host a VGA DAC + PS/2 adapter.  This needs the dockboard
  schematic, which the official CST does not replace.
- No board measurement, no monitor test, no electrical sign-off.
- A bare 3.3 V R-2R ladder cannot meet 0.7 Vpp into 75 ohm; use a buffer /
  attenuator / video DAC.

## 4. Mapping options

**A. 4-4-4 VGA + UART keyboard (recommended for OSS).**
- 12 colour + hsync + vsync + de = 15 camera balls.
- UART terminal is the primary keyboard (V14/U15); PS/2 is optional.
- Leaves 1 camera ball; use it for PS/2 data and one state LED for PS/2 clock,
  or skip PS/2.
- `pclk_o` is not needed for VGA; omit it from the board wrapper.
- `page_sel_o` can drive two LEDs (status only), not a required video signal.

**B. 3-3-2 VGA + PS/2 + home key.**
- 8 colour + 3 sync + 2 PS/2 + 1 home key = 14; `page_sel_o` uses 2 state LEDs.
- Lower colour depth, but PS/2 fits without sacrificing video pins.

**C. HDMI with Gowin EDA.**
- TMDS/HPD balls are known and identical; OSS routing is blocked, so this path
  requires the vendor PLLA/PHY, VCCX=1.8 V and a Gowin fit.

## 5. Next step

Confirm the header connector/wiring from the dockboard schematic, then add a
**VGA-only board wrapper** (no TMDS/HPD/`pclk_o`/`page_sel_o` ports) using
option A or B.  A fit CST can be written from the table above today; it is
**placeholder until the connector wiring is verified**.
