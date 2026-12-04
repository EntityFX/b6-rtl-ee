# Sipeed Tang Mega 60K/138K Dock pinout for the BESM-6 top

Status: **pin locations verified against Sipeed files; board fit, timing and
electrical correctness are NOT verified.**  This document and the CST files
were prepared without Gowin EDA or a board.

The 60K and 138K use the same **TANG MEGA NEO dockboard**.  The dockboard
signals are the same, but a few FPGA pins/bank voltages differ because the two
SOMs route the dockboard connector differently.  Use the per-board CST:

- `fpga/tang60k/tang60k_dock.cst`
- `fpga/tang138k/tang138k_dock.cst`

The old `*_placeholder.cst` files are **fake pins** and are not used by the
updated Gowin project templates.

## 1. Sources

Pin locations and board facts are taken from:

- Sipeed "all pins" CST:
  [60K](https://dl.sipeed.com/TANG/Mega_138K_60K/08_Misc/tang_mega_60K_pins.cst)
  and
  [138K](https://dl.sipeed.com/TANG/Mega_138K_60K/08_Misc/tang_mega_138K_pins.cst);
- Sipeed `TangMega-60K-example/cam_dvi/src/NEO_DOCK.cst` and
  `TangMega-138K-example/cam_dvi/cam2dvi/src/138K_DOCK.cst`;
- Tang Mega NEO Dock schematics 31004 (60K) / 31005 (138K), and the 60K SOM
  schematic 30354;
- Sipeed wiki:
  [60K](https://wiki.sipeed.com/hardware/en/tang/tang-mega-60k/mega-60k.html),
  [138K](https://wiki.sipeed.com/hardware/en/tang/tang-mega-138k/mega-138k.html).

The Sipeed examples are **CC BY-SA 4.0**; see §7.

## 2. Clock: 50 MHz, not 33 MHz

**V22 is a 50 MHz oscillator.**  Evidence:

- 60K SOM schematic net `BANK7_V22_EMCCLK_50Mhz`;
- Sipeed `TMDS_PLL_60HZ.mod` has `-fclkin 50`; the `.ipc` has
  `ClkinClockFrequency=50`;
- 138K examples name the same pin `clk_50M` / `pad_i_clk_50MHz`.

The board top now exposes `clk_50m_i` (V22) and drives `besm6_tang_clock`.
`PLL_IMPL=0` is a documented divide-by-2 25 MHz stub; `PLL_IMPL=1` expects a
generated Gowin PLLA wrapper.  The historical `clk_33m_i`/`CLK_HZ=33_000_000`
name is no longer used on the board boundary.  See
[`tang-video-ui.md`](tang-video-ui.md).

### Option A (recommended): 50 -> 33 MHz PLL

Feed V22 (50 MHz) to a Gowin PLLA and connect its 33.0 MHz output to
`clk_33m_i`.  Keep `CLK_HZ=33_000_000` and the SD init divider at
`DIV_INIT_HALF=41`.

An exact 33.0 MHz example (regenerate and check the VCO range in the Gowin IP
Core Generator; these are not blindly copyable vendor settings):

```text
fclkin = 50 MHz
IDIV   = 2        -> phase detector 25 MHz
MDIV   = 33       -> VCO 825 MHz
ODIV   = 25       -> CLKOUT 33.0 MHz
```

If the generated PLL wrapper has input `clk_50m_i` and output `clk_33m`, the
SDC becomes:

```tcl
create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]
create_generated_clock -name clk_33m -source [get_ports {clk_50m_i}] \
  -divide_by 50 -multiply_by 33 [get_pins {pll/CLKOUT0}]
```

The instance/pin names must match the generated IP.  The active constraints in
`tang60k.sdc` / `tang138k.sdc` assume the direct 50 MHz feed; the PLL form is
included there as a comment.

### Option B: feed 50 MHz directly

Connect V22 directly to `clk_33m_i` and override `CLK_HZ=50_000_000` (the
UART divider becomes 50e6/115200 = 434 instead of 286).  This makes the CPU
and all synchronous logic run at 50 MHz, so timing must close at 20 ns.

**SD caveat:** `besm6_sd_spi` has `DIV_INIT_HALF=41`, chosen for 33 MHz
(33e6/(2*41) = 402 kHz).  At 50 MHz the same divider gives ~610 kHz, above the
SD SPI init limit (100-400 kHz).  For a direct-50 MHz build, set
`DIV_INIT_HALF=63` (~397 kHz) and plumb the parameter through
`besm6_media_sd_store`, or divide the SD clock separately.  This RTL change is
**not** made in this branch.

The updated SDC files constrain the active `clk_33m_i` port at **20 ns
(50 MHz)** for the direct-feed case.

## 3. Pin table

`Pin` is the FPGA ball.  `Verified` means the location is present in the
Sipeed all-pin CST and/or the Sipeed example/schematic; it does **not** mean a
board build was tested.

### 3.1 Signals used by the current `besm6_tang60k_top` / `besm6_tang138k_top`

| Top port | Dock signal | 60K pin | 138K pin | IO standard | Verified |
|---|---|---|---:|---:|---|---|
| `clk_33m_i` | 50 MHz oscillator | V22 | V22 | LVCMOS33, 3.3 V | location + 50 MHz |
| `rst_btn_i` | user key / `sys_rst_n` | AA13 | AA13 | 60K: LVCMOS15/1.5 V; 138K: LVCMOS33/3.3 V | location; see polarity note |
| `uart_rx_i` | USB-JTAG/UART RX | V14 | V14 | LVCMOS33, 3.3 V | location; 60K RX line is commented in Sipeed's file, see note |
| `uart_tx_o` | USB-JTAG/UART TX | U15 | U15 | LVCMOS33, 3.3 V | location |
| `sd_sclk_o` | SD CLK | V15 | V15 | LVCMOS33, 3.3 V | location |
| `sd_mosi_o` | SD CMD / DI | Y16 | Y16 | LVCMOS33, 3.3 V | location |
| `sd_miso_i` | SD DAT0 / DO | AA15 | AA15 | LVCMOS33, 3.3 V | location |
| `sd_cs_n_o` | SD DAT3 / CS | W15 | W15 | LVCMOS33, 3.3 V | location |
| `sd_cd_n_i` | card detect | **not wired** | **not wired** | - | schematic: TF DET_A/DET_B only drive pull-ups, no FPGA net |
| `sd_wp_i` | write protect | **not wired** | **not wired** | - | TF socket has no WP switch |
| `led_o[0]` | PMOD LED 0 | T18 | T18 | LVCMOS33, 3.3 V | location |
| `led_o[1]` | PMOD LED 1 | R18 | R18 | LVCMOS33, 3.3 V | location |
| `led_o[2]` | PMOD LED 2 | R17 | R17 | LVCMOS33, 3.3 V | location |
| `led_o[3]` | PMOD LED 3 | P16 | P16 | LVCMOS33, 3.3 V | location |
| `led_o[4]` | PMOD LED 4 | U21 | U21 | LVCMOS33, 3.3 V | location |
| `led_o[5]` | PMOD LED 5 | T21 | T21 | LVCMOS33, 3.3 V | location |
| `led_o[6]` | PMOD LED 6 | R19 | R19 | LVCMOS33, 3.3 V | location |
| `led_o[7]` | PMOD LED 7 | P19 | P19 | LVCMOS33, 3.3 V | location |

Notes:

- **Reset polarity:** the Dock user keys are active-low (pressed = 0), while
  `rst_btn_i` in the RTL is active-high (`always_ff @(posedge clk or posedge
  rst_btn_i)`).  A board wrapper must invert the chosen key, e.g.
  `assign rst_btn_i = ~dock_key;`.  The CST alone cannot fix polarity.
- **UART RX:** Dock revision 31004+ uses V14 (138K and 60K schematics).
  Revision 31002 used Y14.  Sipeed's 60K all-pin CST comments the RX line and
  shows an inconsistent `LVCMOS15` / `BANK_VCCIO=3.3` pair; this repository
  uses LVCMOS33/3.3 V (bank 8 is in the 3.3 V group) and marks the 60K RX
  standard as needing board verification.
- **SD card-detect / write-protect:** tie them in the wrapper:
  `sd_cd_n_i = 1'b0` (card present) and `sd_wp_i = 1'b0` (not protected).
  External wiring to a PMOD/2x20P pin would be required to expose them.

### 3.2 Three user keys and the reconfig key

The dockboard has three user keys (`EX_KEY.0/1/2`) plus a reconfig key.  The
three user-key FPGA pins are:

| Key | Sipeed name | 60K pin | 138K pin | 60K IO | 138K IO |
|---|---|---|---:|---:|---|---|
| `key_i[0]` | `Key_in[0]` / `EX_KEY.0` | AB13 | AB13 | LVCMOS15/1.5 V, pull-up | LVCMOS33/3.3 V, pull-up |
| `key_i[1]` | `Key_in[1]` / `EX_KEY.1` | Y12 | Y12 | LVCMOS15/1.5 V, pull-up | LVCMOS33/3.3 V, pull-up |
| `key_i[2]` | `sys_rst_n` / `EX_KEY.2` | AA13 | AA13 | LVCMOS15/1.5 V, pull-up | LVCMOS33/3.3 V, pull-up |

They are active-low.  The board top exposes `dock_rst_n_i` on AA13 (inverted
internally to the active-high SoC reset) and `key_i[0]`/`key_i[1]` on
AB13/Y12.  `key_i[2]`/home is not separately mapped because AA13 is the reset;
add a PMOD key if a separate home key is required.

The reconfig key is not a general GPIO:

| Board | Reconfig net | Pin | Use |
|---|---|---|---|
| 60K | `BANK3_N12_RECONF` | N12 | board reconfiguration circuit |
| 138K | `BANK10_N12_RECONFIG` | N12 | dedicated configuration pin |

No CST entry is added for it.  The 60K/138K top does not expose a
`reconfig_key_i` port.

### 3.3 Optional HDMI/DVI TX

Same pins as `fpga/tang60k/tang60k_hdmi.cst`.  The block is **commented** in
the dock CST because the current BESM-6 top has no TMDS ports; uncomment it
when the HDMI wrapper is instantiated, or add `tang60k_hdmi.cst` to the
project (not both).

| Wrapper port | Dock pins (P,N) | Lane | IO standard | Verified |
|---|---|---|---|---|
| `tmds_d_p_o[0]` | J14, H14 | blue | LVCMOS33D, 3.3 V | location |
| `tmds_d_p_o[1]` | J15, H15 | green | LVCMOS33D, 3.3 V | location |
| `tmds_d_p_o[2]` | K17, J17 | red | LVCMOS33D, 3.3 V | location |
| `tmds_clk_p_o` | G15, G16 | clock | LVCMOS33D, 3.3 V | location |
| `hpd_en_o` | K13 | HPD enable | LVCMOS33, 3.3 V | location |

`VCCX=1.8 V` is a **Gowin Place & Route device setting** required by the
Sipeed 60K `cam_dvi` demo; it is not the TMDS bank VCCIO.  Keep the TMDS bank
at 3.3 V.  The 138K project's VCCX setting should follow the Sipeed 138K
example.  See [`docs/hdmi-tx.md`](hdmi-tx.md) for clocking and licensing.

### 3.4 Optional PS/2 on PMOD/2x20P

The Dock has **no PS/2 connector**.  The PMOD and 2x20P headers are
multiplexed with the DVP camera connector.  The Sipeed all-pin CST does not
publish the PMOD/2x20P header map, so this repository does **not** invent pin
numbers.  To add a receive-only PS/2 keyboard:

1. Get the two chosen header pins from the dockboard schematic or interactive
   BOM.
2. Add pull-ups (PS/2 is open-drain, idle-high) and use a 3.3 V-compatible
   adapter or level shifter; PS/2 adapters often drive 5 V.
3. Add `ps2_clk_i` / `ps2_data_i` IO_LOCs to the board CST and mark them
   verified in this document.

The receive-only RTL is in `sv/rtl/besm6_ps2_rx.sv` and is wired through
`besm6_tang_video_ui`; see `docs/keyboard-input.md` and
`docs/tang-video-ui.md`.  Only the physical PMOD pin assignment remains to be
added from the schematic.

## 4. What is verified and what is not

Verified (source-level):

- every active pin location in the table is present in Sipeed's all-pin CST
  and/or the Sipeed example/schematic;
- V22 is a 50 MHz oscillator;
- SD SPI CLK/CMD/DAT0/DAT3 = V15/Y16/AA15/W15;
- the 8 PMOD LED pins;
- HDMI TMDS/HPD pins;
- the three user-key pins and the reconfig pin;
- card-detect/write-protect are not routed to the FPGA.

Not verified:

- no Gowin fit, place-and-route, timing closure, bitstream or board test;
- no electrical check of bank VCCIO, drive strength, pull-ups or the 60K UART
  RX IO standard;
- no SD card, UART, key, LED or HDMI hardware test;
- no PMOD/2x20P PS/2 pin assignment;
- no claim that the 50 -> 33 MHz PLL values are accepted by the installed
  Gowin version;
- no DDR3 pin/constraint work.

## 5. Validation performed in this branch

Both new CSTs were parsed by `nextpnr-himbaechel` on a tiny GW5A design with
the same active port names (`clk_33m_i`, `rst_btn_i`, UART, SD SPI, `led_o[7:0]`).
The tiny design was synthesised with Yosys and placed/routed; this checks CST
syntax and that the I/O locations exist in the OSS chipdb.  It is **not** a fit
of the BESM-6 SoC and not a board sign-off.

```powershell
# 60K
yosys -p "read_verilog -sv tiny_dock.sv; synth_gowin -family gw5a -top tiny_dock -json tiny60.json"
nextpnr-himbaechel --device GW5AT-LV60PG484AC1/I0 `
  --chipdb <oss-cad-suite>/share/nextpnr/himbaechel/gowin/chipdb-GW5AT-60B.bin `
  --json tiny60.json --vopt family=GW5A `
  --vopt cst=fpga/tang60k/tang60k_dock.cst --write tiny60_routed.json

# 138K
nextpnr-himbaechel --device GW5AST-LV138PG484AC1/I0 `
  --chipdb <oss-cad-suite>/share/nextpnr/himbaechel/gowin/chipdb-GW5AST-138C.bin `
  --json tiny138.json --vopt family=GW5A `
  --vopt cst=fpga/tang138k/tang138k_dock.cst --write tiny138_routed.json
```

Result: both runs finished normally with 16 IOBs used (the exact active port
count), no CST parse errors and no placement/routing errors.  The HDMI and
user-key blocks are commented in the dock CST and were therefore not exercised
by this check; the HDMI locations come from the existing
`fpga/tang60k/tang60k_hdmi.cst` and `docs/hdmi-tx.md`.


## 6. Files

| File | Purpose |
|---|---|
| `fpga/tang60k/tang60k_dock.cst` | 60K Dock pin constraints (real locations) |
| `fpga/tang138k/tang138k_dock.cst` | 138K Dock pin constraints (real locations) |
| `fpga/tang60k/tang60k_hdmi.cst` | optional HDMI/DVI fragment (same TMDS pins) |
| `fpga/tang60k/tang60k.sdc` | 50 MHz board clock + PLL notes |
| `fpga/tang138k/tang138k.sdc` | 50 MHz board clock + PLL notes |
| `fpga/tang60k/tang60k.gowin.tcl` | uses `tang60k_dock.cst` |
| `fpga/tang138k/tang138k.gowin.tcl` | uses `tang138k_dock.cst` |

## 7. Licensing

The Sipeed example repositories and wiki are licensed **CC BY-SA 4.0**
(see the Sipeed `LICENSE` files).  Only board facts, pin locations and
interface names are used here; no Sipeed RTL or generated vendor IP is copied
into this MIT repository.  The pin tables above are attributed to Sipeed and
remain subject to CC BY-SA 4.0.  This repository's own text and CST files are
MIT (see `LICENSE`).
