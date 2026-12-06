# Boards: profiles, pinout, builds and bring-up

Canonical board document for the BESM-6-FPGA SoC. It covers the four FPGA
targets, the Tang Mega Dock pinout, the MIN/FULL build definitions, the
VGA/HDMI/PS-2 paths, the bring-up procedure and every measured board-level
result. Anything not measured is labelled **estimate** or **not claimed**.

> **Status.** RTL, simulation and OSS tooling results only where stated. No
> physical Tang/A200T/Zynq board, monitor, keyboard or SD card has been
> validated. Full-SoC fit/bitstream is proven only for the 60K console-min
> builds listed in §5. `verified=false`, `hardwareOsBootProven=false`.

## 1. Board matrix

All four profiles reuse the same RTL from `sv/rtl`; they do not fork it.

| Block | File | Parameter / role |
|---|---|---|
| SoC top | `besm6_soc_complete_top.sv` | `MEM_WORDS`, `PHYS_ADDR_W`, `PAGED_MMU` |
| MMU (legacy) | `besm6_mmu.sv` | `PADDR_W` = 15/16/17 |
| Paged MMU | `besm6_mmu_paged.sv` | PTE/RP/RZ, page-fault, `PHYS_PAGES` |
| Memory controller | `besm6_mem_controller.sv` | `ADDR_W` = 15/16/17 |
| B-SRAM 32/64K | `besm6_mem_bsram.sv` | on-chip block RAM |
| external SRAM | `besm6_mem_extsram.sv` | 128K through a daughter board |
| DDR3 seam | `besm6_mem_ddr3.sv` | placeholder, needs vendor IP |
| SD SPI | `besm6_sd_spi.sv` | CMD0/8/55+ACMD41/58/16/17/24 |
| Media SD store | `besm6_media_sd_store.sv` | 6 bytes/word, page cache |
| Media router | `besm6_media_router.sv` | drums (`addr < 0xC0000`) vs SD dense disks |
| Drum store | `besm6_drum_store.sv` | DDR3 seam / full sim model / BSRAM fallback |

The historical BESM-6 associative memory is a data cache, not a TLB; the
profiles do not build a TLB.

| Profile | Board / device | 32K | 64K | 128K | Paging | SD |
|---|---|---|---|---|---|---|
| **A200T** | Artix-7 XC7A200T (13.1 Mb B-SRAM) | B-SRAM | B-SRAM | B-SRAM | opt-in | PL SPI |
| **Zynq-7020** | Zynq XC7Z020 (~4.9 Mb BRAM) + ARM | BRAM | BRAM | external SRAM | opt-in | PS/ARM |
| **Tang 138K** | GW5AST-LV138PG484A (6.12 Mb B-SRAM) | B-SRAM | B-SRAM | external SRAM / DDR3 seam | opt-in | PL SPI or AE350 |
| **Tang 60K** | GW5AT-LV60PG484A (118 BSRAM ≈ 2.12 Mb) | B-SRAM | — | — | opt-in | PL SPI |

Capacity limits:

- **A200T:** 128K×48 = 6.29 Mb; all three sizes fit in 13.1 Mb B-SRAM.
- **Zynq:** 128K×48 = 6.29 Mb > 4.9 Mb BRAM → external SRAM (PS DDR is an
  alternative backend).
- **Tang 138K:** 128K×48 = 6.29 Mb > 6.12 Mb B-SRAM; measured Gowin mapping is
  32K = **96 SP blocks**, 64K = **192**, 128K = **384** > 340. The on-chip array
  for 128K is **never selected**; external SRAM or the DDR3 seam is required.
  The **32K profile** (`besm6_tang138k_full_8m33_32k_top`, 8.333 / 25 MHz) is
  a real 32768-word machine with the full 128×48 video and SD/FAT services,
  not a debug stub; it uses 96 main SP blocks (~139/340 BSRAM total expected)
  and is also a **routing/fmax experiment**.  64K remains the default.
- **Tang 60K:** 32K×48 = 1.5 Mb fits in 118 BSRAM (**96 blocks, ~81 %**);
  64K×48 = 3.0 Mb (192 blocks) does not fit. Drums (24×32K words = 4.72 MB) do
  not fit in BSRAM; default is SD (`DRUM_ON_SD=1`), DDR3 seam optional.
  60K profile fixes `MEM_PROFILE=0`, `DRUM_BSRAM_BANKS=0`, `DRUM_ON_SD=1`.

CPU address stays 15-bit in every profile; the MMU forms a 15/16/17-bit
physical address. `besm6_mem_controller` and the SRAM adapter carry the chosen
width; the bus zero-extends to 24 bits.

### 1.1. Board wiring and top-levels

| Profile | Top | Directory | Limits |
|---|---|---|---|
| A200T | `fpga/a200t/besm6_a200t_top.sv` | `fpga/a200t/` | XDC placeholders; Vivado Tcl never run |
| Zynq | `fpga/zynq/rtl/besm6_zynq_top.sv` | `fpga/zynq/` | XDC/BD recipe, PS AXI-Lite |
| Tang 138K | `sv/rtl/platform/besm6_tang138k_top.sv` | `fpga/tang138k/` | Dock pins from Sipeed (`tang138k_dock.cst`), not board-tested; Gowin Tcl never run |
| Tang 138K 32K | `fpga/tang138k/besm6_tang138k_full_8m33_32k_top.sv` | `fpga/tang138k/` | 32K real machine, 8.333/25 MHz; routing/fmax experiment; not board-tested |
| Tang 60K | `fpga/tang60k/besm6_tang60k_top.sv` | `fpga/tang60k/` | 32K only; Dock pins from Sipeed (`tang60k_dock.cst`) + OSS experiment, not board-tested |

Zynq PS interface: AXI4-Lite control at `0x43C00000` (boot/status, FIFO,
catalog, `FILE_*` mailbox, memory window, PTE/RP/RZ, swap doorbell) and an
AXI4-Lite media master into reserved PS DDR.

### 1.2. Memory media policy (all profiles)

- Main memory: 32/64/128K words × 48 bit.
- Media: disks/tapes on SD; drums (0..23) also on SD by default
  (`DRUM_ON_SD=1`) — a fully buildable configuration without DDR3.
  `besm6_media_router` may split address: `<0xC0000` → drum backend, else SD;
  with `DRUM_ON_SD=0` a `besm6_drum_store` (BSRAM fallback / future DDR3) is
  used. The price of SD drums is a 12-sector page change, latency and card
  wear; this is prototype-level, not historical drum timing.
- Addresses: drums 0..23 = 24×32768 words = 786 432 words (4.72 MB);
  disks/tapes = 4 slots × 288 zones × 1024 words = 1 179 648 words (7.08 MB).
- Format: **6 bytes/word**, page = 1024 words = **12 SD sectors**, E70 sector =
  256 words = **3 SD sectors**.
- Dirty write-back on page change or `flush`.
- `besm6_media` owns device semantics; the SD backend replaces only the
  external memory (`mem_rd_*`/`mem_wr_*`), not controller emulation.

### 1.3. Paging / swap

- Default: `PAGED_MMU=0`, `paging_enable_i=0`, `mmu_bypass_i=1` — direct
  physical, no PTEs/faults.
- Opt-in `PAGED_MMU=1`: `besm6_mmu_paged` ×2 (fetch/data), 16-bit PTE
  `{present, modified, referenced, supervisor, x, w, r, ppn}`.
- PTE reads OR-merge the fetch/data copies: `referenced` and `modified` visible
  together; writes go to both.
- Page-fault is a sticky latch (`fault_cause_o`, `fault_addr_o`) until `clear_i`.
- Swap: page = 12 SD sectors, sector = 3 SD sectors; write-back only when
  `modified`, then clear the bit.
- Swap policy is guest/host software: A200T — future controller, Zynq — ARM,
  Tang — AE350 (not instantiated). Mechanism without policy.

## 2. Pinout

Both Tang boards use the same **TANG MEGA NEO dockboard**. Signal names are
shared; a few FPGA pins/bank voltages differ because the two SOMs route the
connector differently. Use the per-board CST:

- `fpga/tang60k/tang60k_dock.cst`
- `fpga/tang138k/tang138k_dock.cst`

Old `*_placeholder.cst` files are **fake pins** and are not used by the current
Gowin project templates.

Pin facts come from the Sipeed "all pins" CSTs, Sipeed `NEO_DOCK.cst`/`138K_DOCK.cst`,
Dock schematics 31004 (60K) / 31005 (138K), 60K SOM schematic 30354 and the
Sipeed wiki. Sipeed examples are **CC BY-SA 4.0**: only pin locations, connector
facts and interface names are used; no Sipeed RTL or generated vendor IP is
copied into this MIT tree. The pin tables remain subject to CC BY-SA 4.0.

### 2.1. Clock: 50 MHz V22, not 33 MHz

**V22 is a 50 MHz oscillator.** Evidence: 60K SOM net
`BANK7_V22_EMCCLK_50Mhz`; Sipeed `TMDS_PLL_60HZ.mod` has `-fclkin 50`; 138K
examples call the same pin `clk_50M`.

The board top exposes `clk_50m_i` (V22) and drives `besm6_tang_clock`.
`PLL_IMPL=0` is a documented integer-divider stub: `clk_pix = 50/2 = 25 MHz`
and `clk_soc = 50/SOC_CLK_DIV` (25/16.67/12.5/10/8.33 MHz for 2/3/4/5/6).
`PLL_IMPL=1` expects a generated Gowin PLLA wrapper.  The recommended first
bitstream uses the stub at `SOC_CLK_DIV=6` (8.33 MHz SoC / 25 MHz pixel); the
order is 8.33 -> 16.67 -> 20 (PLL) -> 25/33.  See
[`tang138k-clocking.md`](tang138k-clocking.md).

**Option A (recommended first bitstream): 8.33 MHz stub.** No vendor IP. The
full-machine pre-route estimate is 9.09 MHz, so 8.33 MHz is the first supported
profile below it; the pixel clock stays 25 MHz. Use
`besm6_tang138k_full_8m33_top` or set `SOC_CLK_DIV=6, CLK_HZ=8_333_333`.
This is not a timing-closure claim until P&R completes.

**Intermediate step: 16.667 MHz stub.** `SOC_CLK_DIV=3` (50/3, 60 ns) needs no
vendor IP and keeps the pixel clock at 25 MHz. Use
`besm6_tang138k_full_16m67_top` or `SOC_CLK_DIV=3, CLK_HZ=16_666_666`.
UART 145, SD init half 21, RTC 1 666 666.  It is above the 9.09 MHz estimate,
so it is the next timing experiment after 8.33 MHz, not a bring-up profile.

**Optional performance target: 20 MHz PLL.** The integer stub cannot make a
true 20 MHz clock (period 2.5 input cycles; any 50 MHz-edge pattern has a 40 ns
= 25 MHz shortest period). Exact 20 MHz needs `PLL_IMPL=1` and
`besm6_tang138k_full_20m_pll_top`: `IDIV=2, MDIV=32, ODIV=40` → 20.000 MHz
(VCO 800 MHz), pixel 25.175 MHz, UART 174, SD init half 25, RTC 2 000 000.
This is above the 9.09 MHz estimate and is **not** a bring-up profile.
Without the generated Gowin PLLA IP the PLL branch holds the clocks low.

**Option B: vendor PLLA 50 → 33 MHz.** Feed V22 to a Gowin PLLA and use
33.0 MHz once the design closes at that rate. Example (regenerate and check the
VCO range in Gowin IP Core Generator; not blindly copyable):

```text
fclkin = 50 MHz
IDIV   = 2        -> phase detector 25 MHz
MDIV   = 33       -> VCO 825 MHz
ODIV   = 25       -> CLKOUT 33.0 MHz
```

```tcl
create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]
create_generated_clock -name clk_33m -source [get_ports {clk_50m_i}] \
  -divide_by 50 -multiply_by 33 [get_pins {pll/CLKOUT0}]
```

**Direct 50 MHz feed** is also expressible (`SOC_CLK_DIV=1` is rejected by the
elaboration check; use the PLL path or extend the divider).  The SD init
divider is now derived from `CLK_HZ` (`ceil(CLK_HZ/800000)`), so a 50 MHz SoC
clock gets `DIV_INIT_HALF=63` automatically (≈397 kHz), and the UART divider
follows too.

### 2.2. Dock signals used by the current tops

`Pin` is the FPGA ball; `Verified` means present in the Sipeed all-pin CST
and/or example/schematic — it does **not** mean a board build was tested.

| Top port | Dock signal | 60K pin | 138K pin | IO standard | Verified |
|---|---|---|---:|---:|---|
| `clk_33m_i` | 50 MHz oscillator | V22 | V22 | LVCMOS33, 3.3 V | location + 50 MHz |
| `rst_btn_i` | user key / `sys_rst_n` | AA13 | AA13 | 60K LVCMOS15/1.5 V; 138K LVCMOS33/3.3 V | location; polarity note |
| `uart_rx_i` | USB-JTAG/UART RX | V14 | V14 | LVCMOS33, 3.3 V | location; 60K RX commented in Sipeed file |
| `uart_tx_o` | USB-JTAG/UART TX | U15 | U15 | LVCMOS33, 3.3 V | location |
| `sd_sclk_o` | SD CLK | V15 | V15 | LVCMOS33, 3.3 V | location |
| `sd_mosi_o` | SD CMD/DI | Y16 | Y16 | LVCMOS33, 3.3 V | location |
| `sd_miso_i` | SD DAT0/DO | AA15 | AA15 | LVCMOS33, 3.3 V | location |
| `sd_cs_n_o` | SD DAT3/CS | W15 | W15 | LVCMOS33, 3.3 V | location |
| `sd_cd_n_i` | card detect | **not wired** | **not wired** | — | TF DET_A/DET_B only drive pull-ups |
| `sd_wp_i` | write protect | **not wired** | **not wired** | — | TF socket has no WP switch |
| `led_o[0]` | PMOD LED 0 | T18 | T18 | LVCMOS33, 3.3 V | location |
| `led_o[1]` | PMOD LED 1 | R18 | R18 | LVCMOS33, 3.3 V | location |
| `led_o[2]` | PMOD LED 2 | R17 | R17 | LVCMOS33, 3.3 V | location |
| `led_o[3]` | PMOD LED 3 | P16 | P16 | LVCMOS33, 3.3 V | location |
| `led_o[4]` | PMOD LED 4 | U21 | U21 | LVCMOS33, 3.3 V | location |
| `led_o[5]` | PMOD LED 5 | T21 | T21 | LVCMOS33, 3.3 V | location |
| `led_o[6]` | PMOD LED 6 | R19 | R19 | LVCMOS33, 3.3 V | location |
| `led_o[7]` | PMOD LED 7 | P19 | P19 | LVCMOS33, 3.3 V | location |

Notes:

- **Reset polarity:** Dock keys are active-low (pressed = 0); `rst_btn_i` in RTL
  is active-high. A wrapper must invert, e.g. `assign rst_btn_i = ~dock_key;`.
  The CST alone cannot fix polarity.
- **UART RX:** Dock revision 31004+ uses V14. Revision 31002 used Y14. Sipeed's
  60K all-pin CST comments the RX line and shows an inconsistent
  `LVCMOS15`/`BANK_VCCIO=3.3` pair; this repository uses LVCMOS33/3.3 V and
  marks the 60K RX standard as needing board verification.
- **SD CD/WP:** tie in the wrapper: `sd_cd_n_i = 1'b0` (present),
  `sd_wp_i = 1'b0` (not protected). External wiring would be required to expose
  them.

### 2.3. Three user keys and the reconfig key

| Key | Sipeed name | 60K pin | 138K pin | 60K IO | 138K IO |
|---|---|---|---:|---:|---|---|
| `key_i[0]` | `Key_in[0]` / `EX_KEY.0` | AB13 | AB13 | LVCMOS15/1.5 V, pull-up | LVCMOS33/3.3 V, pull-up |
| `key_i[1]` | `Key_in[1]` / `EX_KEY.1` | Y12 | Y12 | LVCMOS15/1.5 V, pull-up | LVCMOS33/3.3 V, pull-up |
| `key_i[2]` | `sys_rst_n` / `EX_KEY.2` | AA13 | AA13 | LVCMOS15/1.5 V, pull-up | LVCMOS33/3.3 V, pull-up |

They are active-low. The top exposes `dock_rst_n_i` on AA13 (inverted internally
to an active-high SoC reset) and `key_i[0]`/`key_i[1]` on AB13/Y12.
`key_i[2]`/home is not separately mapped because AA13 is reset; add a PMOD key
if a separate home key is required.

| Board | Reconfig net | Pin | Use |
|---|---|---|---|
| 60K | `BANK3_N12_RECONF` | N12 | board reconfiguration circuit |
| 138K | `BANK10_N12_RECONFIG` | N12 | dedicated configuration pin |

No CST entry is added; the top does not expose a `reconfig_key_i` port.

### 2.4. HDMI/DVI TMDS pins

Same pins as `fpga/tang60k/tang60k_hdmi.cst`. The block is **commented** in the
dock CST because the current BESM-6 top has no TMDS ports; uncomment it when
the HDMI wrapper is instantiated, or add `tang60k_hdmi.cst` (not both).

| Wrapper port | Dock pins (P,N) | Lane | IO standard | Verified |
|---|---|---|---|---|
| `tmds_d_p_o[0]` | J14, H14 | blue | LVCMOS33D, 3.3 V | location |
| `tmds_d_p_o[1]` | J15, H15 | green | LVCMOS33D, 3.3 V | location |
| `tmds_d_p_o[2]` | K17, J17 | red | LVCMOS33D, 3.3 V | location |
| `tmds_clk_p_o` | G15, G16 | clock | LVCMOS33D, 3.3 V | location |
| `hpd_en_o` | K13 | HPD enable | LVCMOS33, 3.3 V | location |

`VCCX=1.8 V` is a **Gowin Place & Route device setting** required by the Sipeed
60K `cam_dvi` demo; it is not the TMDS bank VCCIO. Keep the TMDS bank at 3.3 V.
The 138K project's VCCX should follow the Sipeed 138K example.

### 2.5. VGA/PS-2 on the camera / 2x20P header

The Dock has **no PS/2 connector** and no published PMOD/2x20P net map. The
official CSTs list the header as OV5640 **camera** pins. Camera-header, TMDS,
HPD and LED balls are **identical on the 60K and 138K Dock CSTs**; all are
LVCMOS33/3.3 V.

| Camera signal | Ball | | TMDS signal | Ball(s) |
|---|---|---|---:|---|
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

The dock board CST uses 8 PMOD LEDs (`T18,R18,R17,P16,U21,T21,R19,P19`); the
camera CST lists only the first five. T21/R19/P19 are the only "extra" 3.3 V
pins outside the 16 camera signals.

Mapping options (placeholder until the connector wiring is confirmed):

- **A. 4-4-4 VGA + UART keyboard (recommended for OSS).** 12 colour + hsync +
  vsync + de = 15 camera balls. UART terminal is the primary keyboard
  (V14/U15); PS/2 optional. `pclk_o` is not needed for VGA; `page_sel_o` can
  drive two LEDs.
- **B. 3-3-2 VGA + PS/2 + home key.** 8 colour + 3 sync + 2 PS/2 + 1 home key =
  14; `page_sel_o` uses two state LEDs.
- **C. HDMI with Gowin EDA.** TMDS/HPD balls are known and identical; OSS
  routing is blocked (§4.2), so this needs the vendor PLLA/PHY, VCCX=1.8 V and
  a Gowin fit.

A bare 3.3 V R-2R ladder cannot meet 0.7 Vpp into 75 Ω; use a buffer /
attenuator / video DAC. A fit CST can be written from the table today, but it
is **placeholder until the connector wiring is verified**.

The receive-only PS/2 RTL is `sv/rtl/input/besm6_ps2_rx.sv`, wired through
`besm6_tang_video_ui`. Only the physical PMOD pin assignment remains; it is not
published by the Sipeed CST and is not invented here.

### 2.6. CST validation performed

Both CSTs were parsed by `nextpnr-himbaechel` on a tiny GW5A design with the
same active port names (`clk_33m_i`, `rst_btn_i`, UART, SD SPI, `led_o[7:0]`).
The tiny design was synthesised with Yosys and placed/routed; 16 IOBs used, no
CST parse/placement/routing errors. This checks CST syntax and chipdb I/O
locations; it is **not** a BESM-6 fit and not a board sign-off.

## 3. MIN / FULL builds

### 3.1. Definition of done (60B release)

A 60B release is ready when all of these exist and agree:

1. **Bitstream** `besm6_tang60k_console.fs` built with
   `gowin_pack -d GW5AT-60B` from a routed JSON, plus SHA-256.
2. **P&R report** on `GW5AT-LV60PG484AC1/I0` with the real Dock CST:
   LUT4 ≤ 59 904, ALU ≤ 44 928, BSRAM ≤ 118, DFF ≤ 59 904, and a reported
   fmax/WNS. `--timing-allow-fail` is acceptable only if fmax/WNS are stated.
3. **Functional RTL configuration**: `MEM_PROFILE=0` (32K), `DRUM_ON_SD=1`,
   `SD_MENU=0` (legacy raw SD; the FAT menu is a 138K feature), `PIPE_CORE=1`,
   `VIDEO_ENABLE=0`, `BESM6_PRINT_ONLY` + `BESM6_PRINT_NO_REAL`.
4. **Tests green**: SD/media/loader suite, Tang 60K `run_checks.ps1`, core
   `.dub` regression, FPU/CDC suites.
5. **Bring-up pack**: flash instructions, FAT SD image with `.JOB`, UART
   settings, key/LED map, expected boot log, failure-triage table.
6. **Docs** updated with measured 60B numbers and honest non-claims.

Physical board validation is **not** required for this definition; it is the
next step and needs hardware.

### 3.2. 60B console-min configuration

| Knob | 60B value | Why |
|---|---|---|
| `MEM_PROFILE` | `0` (32K) | 32K = 96 BSRAM; 64K/128K do not fit |
| `DRUM_ON_SD` | `1` | no DDR3 on the buildable path |
| `SD_MENU` | `0` for 60B | legacy raw SD; FAT/`.JOB` menu is a 138K feature |
| `PIPE_CORE` | `1` | CPI 2.9194 vs 4.190 |
| `VIDEO_ENABLE` | `0` for console | VGA pin map not verified |
| `VIDEO_COMPACT` | `1` if video stretch | 5 BSRAM |
| `BESM6_PRINT_ONLY` + `BESM6_PRINT_NO_REAL` | `1` | print `*64` without the 192-bit real formatter; media off |
| `CLK_HZ` | `25_000_000` | `PLL_IMPL=0` 50/2 stub |
| `PLL_IMPL` | `0` for OSS | Gowin PLLA is a separate vendor build |

BSRAM budget: 96 (32K main) + 3 (SD page cache) = **99/118**; add 5 for compact
video → **104/118**. This is arithmetic; the measured fits are in §5.

The 60B console uses `SD_MENU=0`: the SD card must contain the host-prepared raw
media image at sector 24576 (`tools/make_tang60b_sd.py`), and there is **no
on-board F1/F2/F3 menu**. The console build deliberately has no video ports.
The 60B also has no media extracodes (`*70`), and real number formats 3/11 trap.

### 3.3. 138K full machine

`besm6_tang138k_full_top` in `fpga/tang138k/besm6_tang138k.f` is a thin board
wrapper around `besm6_tang138k_top`.

| Parameter | Value |
|---|---|
| `MEM_PROFILE` | `1` (65 536 × 48 in BSRAM) |
| `MEM_128K_BACKEND` | `1` (unused at 64K) |
| `SD_MENU` | `1` (FAT/`.JOB` menu, then card handover) |
| `DRUM_ON_SD` | `1` (drums/disks/tapes on the SD store) |
| `DRUM_BSRAM_BANKS` | `0` |
| `PIPE_CORE` | `1` |
| `MEDIA_SD_BASE_SECTOR` | `24576` (12 MiB FAT layout) |
| `PLL_IMPL` | `0` (divide-by-2 25 MHz stub) |
| `HDMI_PHY_IMPL` | `0` (TMDS pins tied low; VGA is live) |
| `VIDEO_ENABLE` | parameter, default `1` |
| `VIDEO_COMPACT` | parameter, default `0` (full three-page history) |
| Hosted services | default `besm6_xc_wrapper`: real math, real print, real media |

Exposed Dock ports: 50 MHz clock, active-low reset key, UART RX/TX, SD SPI
(CLK/MOSI/MISO/CS), three keys, PS/2, 8 LEDs, VGA
(`pclk/hsync/vsync/de/rgb/page_sel`) and the TMDS/HPD bundle. The shared top's
DDR3, external-SRAM and MMU-CSR observability ports are left unconnected
because `MEM_PROFILE=1` never selects them.

BSRAM confirmation:

| Store | Words × bits | BSRAM |
|---|---|---:|
| 64K main (`besm6_mem_bsram`, 65 536 × 48) | 3 145 728 bit | **192** |
| SD page cache (`besm6_media_sd_store`, 1 024 × 48) | 49 152 bit | **3** |
| Text video, full (`fb` + TERM + one-page ACPU baseline) | — | **18** |
| Text video, compact (two-page history) | — | **5** |
| **Total, full video (one-page ACPU baseline)** | | **213 / 340** |
| **Total, compact video** | | **200 / 340** |

The 64K main store is 192 × 9-bit-wide 1K blocks (3 blocks per 1K words × 64).
The SD page cache is 3. The full 128x48 text video is 18 DPX9B in the running
full-machine figure; the compact profile is 5. Earlier `memory_libmap` notes
recorded 9 for a smaller array packing, but the current core/full-machine
number is 18. Either way the total is well below 340. Per-module counts are
confirmed with
`memory_libmap -lib +/gowin/lutrams.txt -lib +/gowin/brams.txt`; the script is
`synth/experimental/bsram_budget.ys`.

The ACPU 2-page scrollback ring (2026-12) adds 46 rows × 128 × 24 bit =
141,312 bit. Module-level `synth_gowin` mapping of `besm6_video_text` rises
from **18 DPX9B** to **12 DPX9B + 12 DPB**, i.e. **+6 BSRAM blocks**.  Against
the running full-machine figure of **213 blocks** this is **219 / 340**;
that is an arithmetic/module-mapping estimate, not a full-machine fit or P&R
result.  The capacity 340 is the GW5AST-138C nextpnr chipdb limit
(`chipdb-GW5AST-138C.bin`, `0 / 340` in the measured tiny-design report).

Recommended 138K build: no service defines (default `besm6_xc_wrapper`
instantiates real math/print/media), `MEM_PROFILE=1`, `SD_MENU=1`,
`VIDEO_ENABLE=1`, `PLL_IMPL=0`, `DRUM_ON_SD=1`.

```powershell
# Synthesis (OSS Yosys/Slang; no P&R here)
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 16000 --single-unit \
  -f fpga/tang138k/besm6_tang138k.f --top besm6_tang138k_full_top; \
  synth_gowin -family gw5a -top besm6_tang138k_full_top -json besm6_tang138k_full.json"

# P&R of the resulting JSON (central build; not run here)
pwsh -NoProfile -File fpga/tang138k/run_pnr.ps1 -Mode Full `
  -Json besm6_tang138k_full.json -Top besm6_tang138k_full_top
```

For a no-video area experiment instantiate with `.VIDEO_ENABLE(1'b0)`; for the
smaller history use `.VIDEO_COMPACT(1'b1)` (200 BSRAM instead of 204). For
print+media without hosted math add `-DBESM6_NO_HOSTED_MATH`.
`BESM6_PRINT_NO_REAL` remains a fallback; it traps formats 3/11.

Remaining 138K blockers: full-SoC synthesis has not completed; 138C
P&R/fmax/bitstream have not been run; module areas are not additive;
`besm6_math` was not remeasured; end-to-end `.dub` runs still need the C#
bridge.

### 3.4. 138K media/print refactors

- **Media** went from **66 943 LUT1-4 + 18 979 ALU** to **21 792 LUT1-4 +
  2 183 ALU** (abc, same harness). Wall time 1 055 s → 71 s; peak RAM 5.6 GB →
  271 MB. The win comes from hoisting indexed-mask scans out of the 32-way
  unit-update loops, one shared `indexed_update()`, and a sequential release
  engine (−67.4 % LUT1-4, −88.5 % ALU, +2.2 % DFF).
- **Full print** now synthesises: **9 662 LUT1-4 + 1 388 ALU** in 46 s /
  253 MB. The old 192-bit combinational formatter exhausted ~16.5 GB and was
  killed before ABC. The SoC-facing print-only wrapper maps to **10 524
  LUT1-4**. The sequential engine keeps the exact algorithm: 160-bit
  multiply-by-10, 64-bit double-dabble BCD, no 192-bit `*`/`/`/`%`.
- Bit-exact proof: `TB_BESM6_PRINT PASS checks=265`; a 255-case sweep vs the
  pre-refactor RTL is byte-identical; a Python model matches 200 000 random
  48-bit words and an exponent/mantissa boundary sweep.
- Pre-map population fell from 106 415 cells (79 962 `$mux`, 5 007 `$lt`) to
  7 799 cells (4 469 `$mux`, 175 `$lt`). An intermediate hoisting-only media
  measurement mapped to 28 502 LUT1-4; the sequential release engine removes the
  remaining bulk. The extra 72 DFF are the release engine, not new table storage.

Measured service areas (Yosys mapped cells, not packed LUT4):

| Scope | Mapper | Result | LUT1-4 | LUT4 | ALU | DFF | Wall | Peak RAM |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `besm6_print` full | abc9 | **OK** | **9 662** | 5 151 | 1 388 | 2 005 | 45.8 s | 252.5 MB |
| `besm6_print` full | abc9 (old) | **OOM** | — | — | — | — | 87 s | 16 499.9 MB |
| `besm6_print` no-real | abc9 | OK | 7 930 | 4 416 | 395 | 1 570 | 23.5 s | 150.6 MB |
| `besm6_print_wrapper_ooc` full | abc9 | **OK** | **10 524** | 5 602 | 1 454 | 2 156 | 46.5 s | 282.8 MB |
| `besm6_print_wrapper_ooc` no-real | abc9 | OK | 8 682 | 4 855 | 451 | 1 721 | 25.7 s | 196.7 MB |
| `besm6_media` before | abc | OK | **66 943** | 31 889 | **18 979** | 3 238 | 1 055.1 s | 5 640.9 MB |
| `besm6_media` after | abc | OK | **21 792** | 14 765 | **2 183** | 3 310 | 70.8 s | 270.7 MB |
| `besm6_media_wrapper_ooc` (media-only) | abc9 | OK | 26 090 | 15 864 | 1 720 | 3 358 | 119.9 s | 472.3 MB |

The OOC wrappers contain the real dispatcher + wrapper FSM and one service;
they are not board tops and their cells do not simply add.

The harness's `-Block full` attempt on `besm6_tang138k_full_top` reached
**11.2 GB and 905 s** and was still in the Yosys optimisation prefix
(flatten/opt), so it was stopped without a mapped netlist. This is measured
evidence that **full-SoC synthesis** is the next heavy job, not a claim that it
cannot fit: the board top elaborates under Icarus (`run_checks.ps1`) and its
BSRAM charges are confirmed per module. The central build owns full synth/P&R.

### 3.5. Build options for services

`besm6_xc_wrapper.sv` defines (default unchanged — no define keeps
math/print/media):

| Define | Math | Print | Media |
|---|---|---|---|
| *(none)* | real | real | real |
| `BESM6_EXTERNAL_SERVICES` | tied off | tied off | tied off |
| `BESM6_NO_HOSTED_MATH` | tied off | real | real |
| `BESM6_PRINT_ONLY` | tied off | **real** | tied off |
| `BESM6_MEDIA_ONLY` | tied off | tied off | **real** |
| `BESM6_PRINT_ONLY` + `BESM6_MEDIA_ONLY` | tied off | tied off | tied off |

`BESM6_EXTERNAL_SERVICES` wins over the fine-grained options. Tied-off services
trap exactly like the area/release configuration; nothing is silently faked. In
`BESM6_MEDIA_ONLY`, `print_finished_o` is tied high so the E71 terminal flush is
immediately acknowledged.

`besm6_print.sv` has `BESM6_PRINT_NO_REAL`: the 192-bit real formatter is
removed and formats **3 and 11** raise `unsupported_o` (no successful `done_o`).
Everything else (GOST 0/8, ITM 4/12, octal 2/10, hex 6/7/14/15, instruction
1/5/9/13, Dubna raw, line buffer/lifecycle) is unchanged.

## 4. VGA / HDMI / PS-2

### 4.1. VGA path — OSS-safe (`PLL_IMPL=0`)

`PLL_IMPL=0` is the only path buildable with the OSS tools in this repo. It is
an **integer-divider stub**, not a PLL.  The pixel clock is fixed at /2 and the
SoC clock is an independent /N:

```text
V22 50 MHz  ->  /2      ->  clk_pix = 25.0 MHz      (always)
            ->  /N      ->  clk_soc  = 25/16.67/12.5/10/8.33 MHz (N=2/3/4/5/6)
            ->  clk_pix_5x = 0   (HDMI PHY unusable)
```

`besm6_tang138k_top` computes `SOC_CLK_HZ = 50_000_000/SOC_CLK_DIV` and
`PIX_CLK_HZ = 25_000_000` when `PLL_IMPL=0`, so the UART, SD init, RTC and
video/keyboard timing all follow the selected profile.  At 25 MHz the UART
divider is 217 and the SD init half-period is 32 (≈385 kHz, below the SD
400 kHz limit).  See [`tang138k-clocking.md`](tang138k-clocking.md) for the
profile table; the recommended first bitstream is `SOC_CLK_DIV=6` (8.33 MHz
SoC, 25 MHz pixel).

The video core (`sv/rtl/video/besm6_video_text.sv`) generates 640×480@60:

| Parameter | Value |
|---|---|
| Pixel clock | nominal 25.175 MHz; **stub 25.000 MHz** |
| H visible / front / sync / back | 640 / 16 / 96 / 48 = **800** |
| V visible / front / sync / back | 480 / 10 / 2 / 33 = **525** |
| Sync polarity | **negative** (`hsync`/`vsync` active-low) |
| Data enable | `de_o` high for 640×480 active pixels only |
| RGB | `rgb_o[23:0]`, 8:8:8, zero outside `de_o` |

| Quantity | at 25.175 MHz | at 25.000 MHz (stub) |
|---|---:|---:|
| Line period | 31.78 µs | 32.00 µs |
| H sync width | 3.81 µs | 3.84 µs |
| Frame period | 16.68 ms | 16.80 ms |
| Refresh | 59.94 Hz | **59.52 Hz** |

The stub is **0.70 % low**; monitors usually accept 59.52 Hz but it is **not
monitor-certified**, and oscillator tolerance adds to the error. If a monitor
refuses to lock, that is an expected possible outcome, not an RTL bug.

Example RGB resistor DAC (not a certified analog design): take the top four
bits per colour and drive a 4-bit R-2R ladder per channel:

```text
red   = rgb_o[23:20]   (4 MSBs)
green = rgb_o[15:12]
blue  = rgb_o[7:4]
hsync = hsync_o
vsync = vsync_o
de    = de_o          (optional; VGA derives blanking from sync)
```

Suggested ladder `R = 500 Ω`, `2R = 1 kΩ`, 1 % resistors. A bare 3.3 V R-2R
gives roughly 0–3.1 V, while VGA expects **0.7 Vpp into 75 Ω**; a passive ladder
straight into the connector is **out of spec**. Add a buffer/attenuator (video
op-amp or emitter/source follower plus 75 Ω series) or a real 3-channel video
DAC. The exact network is **placeholder**.

A single PMOD (8 I/O) cannot carry 12 colour bits + 2 syncs; use the **2x20P**
header (or two PMODs) with at least one ground return per channel. The Dock
PMOD/2x20P map is **not** in the Sipeed all-pin CST; pins are **placeholder**
until taken from the board schematic. A commented template is
`fpga/common/tang_pmod_vga.cst` (tokens, not real pins). The top drives all 24
`rgb_o` bits; constrain the 12 used bits and either constrain the unused 12 to
spare pins or shrink the port in the wrapper. An unconstrained top-level port
is a fit error, not a warning.

### 4.2. HDMI path — Gowin-only (`PLL_IMPL=1`, `HDMI_PHY_IMPL=1`)

`PLL_IMPL=1` expects a generated Gowin `PLLA` wrapper; the stub branch in
`besm6_tang_clock.sv` holds all clocks low until that wrapper is supplied.

| Output | Frequency | Use |
|---|---:|---|
| `clk_soc` | 33.0 MHz | SoC (matches historical `CLK_HZ=33_000_000`) |
| `clk_pix` | 25.175 MHz (or 25.2) | pixel clock |
| `clk_pix_5x` | 125.875 MHz (or 126) | `OSER10` DDR bit clock |

The `tang60k.sdc` comment shows `-divide_by 200 -multiply_by 1007` for the
pixel clock (50 MHz × 1007/2000 = 25.175 MHz); the same ratio gives the 5× clock
as 50 MHz × 1007/400 = 125.875 MHz. `IDIV/MDIV/ODIV` must be produced by the
Gowin IP Core Generator for the installed device/VCO; the suggested 33.0 MHz
set (`IDIV=2, MDIV=33, ODIV=25 → 825 MHz VCO`) is **placeholder**. Do not copy
Sipeed 720p PLL settings.

`HDMI_PHY_IMPL=1` selects the `OSER10` + `ELVDS_OBUF` PHY per lane plus the
pixel-clock lane; `PHY_IMPL=0` ties all TMDS outputs low. The wrapper
`sv/rtl/video/besm6_hdmi_tx.sv` implements a portable DVI 1.0 8b/10b encoder
(`besm6_tmds_encoder.sv`) and uses Gowin primitives only for the PHY. Simulation
(`tests/test_besm6_hdmi_tx.py`) covers the four control symbols in `OSER10` bit
order, directed 8b/10b vectors with running disparity, all 256 data values at
disparity zero, lane mapping and the tied-low stub; the encoder was
cross-checked against `hdl-util/hdmi` over 20 000 random data/control symbols
with no mismatch. Yosys elaborates `PHY_IMPL=0/1`; `PHY_IMPL=1` maps to 3×
`OSER10` + 4× `ELVDS_OBUF` plus encoder logic. This is a synthesis/elaboration
check, not a fit.

DVI lane mapping:

| Lane | Pixel data | Control symbols when `de_i=0` |
|---|---|---|
| 0 | blue | `{vsync_i, hsync_i}` |
| 1 | green | `2'b00` |
| 2 | red | `2'b00` |

If a monitor shows red and blue swapped, swap lane 0 and lane 2 in the CST, or
swap `rgb_i[7:0]` and `rgb_i[23:16]` at the pixel source.

**The OSS blocker (measured).** The OSS flow synthesizes, packs and places a
`PLLA` + `OSER10` + true-LVDS output, but **cannot route the 5× pixel clock
into `OSER10.FCLK`** on the Dock TMDS pins. Smallest failing step is
`nextpnr-himbaechel` full routing; `--pack-only` and `--no-route` succeed. The
probe used nextpnr-0.11.1-134-ge8cf7979 and the `GW5AT-60B` chipdb
(20 549 508 B).

| Question | Result |
|---|---|
| Yosys elaborates `PLLA` + `OSER10` + differential output? | **Measured: yes** |
| `--pack-only` packs `PLLA` and `OSER10`? | **Measured: yes**, `PLLA 1/3`, `IOLOGICO 1/306` |
| `--no-route` places them? | **Measured: yes**, PLL at `X144Y37/PLL` (`PLL_R[0]`), `OSER10` at `X146Y25/IOLOGICAO` |
| Full routing connects PLL 5× output to `OSER10.FCLK`? | **Measured: no**, `clk_5x` cannot reach `X146Y25/FCLKA` |
| Ordinary input pin drives `OSER10.FCLK`? | **Measured: no** (same `FCLKA` dead end) |
| `CLKDIV2`/`CLKDIV`/`BUFG`/global clock workarounds? | **Measured: no** |
| `gowin_pack` reachable for a routed data lane? | **Measured: no** |
| Any working OSS HDMI/TMDS data path today? | **No**; the clock lane alone routes and packs |

Exact failure:

```text
Info: route clock net 'clk_5x', src:u_pll
Warning: Failed to route net 'clk_5x' from X144Y37/MPLLCLKOUT1 to X146Y25/FCLKA using dedicated routing.
Warning: Failed to route net 'u_oser_D9' from X37Y73/F5 to X146Y26/C3 using dedicated routing.
Warning: Failed to route net 'u_oser_D2' from X39Y73/F5 to X146Y25/C4 using dedicated routing.
Warning: Failed to route net 'clk_pix' from X144Y37/MPLLCLKOUT0 to X146Y23/D1 using dedicated routing.
Warning: Failed to route net 'clk_pix' from X144Y37/MPLLCLKOUT0 to X146Y25/CLK0 using dedicated routing.
Warning: Failed to route net 'clk_pix' from X144Y37/MPLLCLKOUT0 to X146Y26/CLK0 using dedicated routing.
Warning: Failed to find a route for arc 0 of net clk_5x.
ERROR: Routing design failed.
7 warnings, 1 error
```

The same failure occurs with the PLL at the default slot
(`X144Y64/MPLLCLKOUT1`) or the DDR slot (`X72Y73/MPLLCLKOUT1`); it is not
specific to `PLL_R[0]`.

Constraint findings (measured on nextpnr-0.11.1-134):

| Constraint | Result |
|---|---|
| `INS_LOC "u_pll" PLL_R[0];` | `Warning: Invalid constraint` — ignored |
| `INS_LOC "u_pll" R37C144[0][A];` | Parsed but no-op for a PLL; `Constrained 0 LUTFF pairs` |
| `IO_LOC "u_pll" PLL_R[0];` | `ERROR: Pin PLL_R[0] not found` |
| `(* BEL = "X144Y37/PLL" *) PLLA ...` | **Works**: PLL binds to `PLL_R[0]`; routing still fails |
| `CLKDIV2` between PLL and `FCLK` | `Unable to place ... no BELs available to implement cell type 'CLKDIV2'` |
| `gowin_pack` on pack-only/no-route JSON | `KeyError: 'ROUTING'` / `KeyError: 'IOLOGIC_FCLK'` |
| `ELVDS_OBUF` on Dock TMDS pins | `gowin_pack` rejects: location is a True LVDS pin |
| `TLVDS_OBUF` on Dock TMDS pins | Fixes the pack-time true-LVDS check; clock lane packs, data lane still fails at `FCLKA` |

Static chipdb analysis explains it: the `GW5AT-60B` msgpack has
`len(device.hclk_pips) == 0`, and a full scan of `pips`, `clock_pips` and
`alonenode` finds **no pip whose source or destination is `FCLK`**. The HCLK
switch matrix that would feed `FCLKA` is absent. This is a chipdb/tool gap, not
an RTL bug.

**Next step (HDMI):** Gowin EDA vendor flow — generate `PLLA` 25.175/125.875
MHz, use the Gowin DVI TX IP (or a Gowin-EDA `OSER10` + `TLVDS_OBUF` PHY) and
the `INS_LOC ... PLL_R[0]` sitepath that Gowin accepts, set VCCX=1.8 V, add
TMDS/HPD pins, fit, program, test with a 640×480 monitor. Until then, no HDMI
claim. For OSS, nextpnr/apicula must populate the `GW5AT-60B` HCLK→IOLOGIC
`FCLK` routing and accept the vendor named-site form (or a supported `BEL`
attribute), and the wrapper should use `TLVDS_OBUF` (not `ELVDS_OBUF`) on the
true-LVDS pins.

**Additional 60K caveat:** `fpga/tang60k/besm6_tang60k_top.sv` does not expose
`HDMI_PHY_IMPL` (it hardcodes `VIDEO_COMPACT=1` and passes only `PLL_IMPL`). An
HDMI build on the 60K needs a one-line parameter pass-through (or use the 138K
top directly).

One build = one PHY. `PLL_IMPL=0` cannot feed the TMDS PHY (5× clock is 0), and
`PLL_IMPL=1` needs the vendor PLL wrapper. The VGA and HDMI pin sets are
independent, but an HDMI build still uses the same board top and would leave the
VGA DAC pins unconstrained unless the wrapper is trimmed.

### 4.3. Keyboard

Three input paths exist in RTL and are merged in `besm6_tang_input`. Use the
UART terminal first; add PS/2 only if a real PS/2 keyboard is required.

- **UART terminal (primary):** RX = V14, TX = U15, 3.3 V; 115200 8N1, no flow
  control. At 25 MHz the divider is 217 (+0.006 %); at 33 MHz it is 286
  (+0.16 %). The SoC console UART and the keyboard block share `uart_rx_i`
  (two parallel receivers). UART F1/F2/F3 (`ESC O P/Q/R` or
  `ESC [ 11..13 ~`) select the video page; printable bytes go to the terminal
  stream; Enter/Backspace/Tab are mapped. 60K caveat: Sipeed's 60K all-pin CST
  comments the RX line and shows an inconsistent IO standard; this repo uses
  LVCMOS33/3.3 V (bank 8), still needing a **board check**.
- **PS/2 on PMOD/2x20P (placeholder pins):** the Dock has no PS/2 connector.
  The receiver (`besm6_ps2_rx`) is receive-only; it never drives the bus and
  sends no host commands. Proposed wiring: 4.7–10 kΩ pull-up to 3.3 V,
  100–330 Ω series; PS/2 is open-drain, idle high. Use a 3.3 V-compatible
  keyboard or level shifter; PS/2 adapters often drive 5 V. On the 60K the user
  keys are in a **1.5 V bank**; put PS/2 on a 3.3 V bank, never on the key bank.
  A USB keyboard needs a USB-to-PS/2 adapter; the Dock has no USB host. The
  tokenised template `fpga/common/tang_pmod_ps2.cst` is **not addable** until
  the tokens become real ball numbers.
- **User keys:** AB13 = next page, Y12 = previous page, AA13 = reset. Only two
  general keys plus reset; `key_i[2]`/home is unmapped (add a PMOD key). All
  three are active-low; the top inverts `dock_rst_n_i` internally and debounces
  the UI keys. If a carrier inverts them, set `ACTIVE_LOW=0` in `besm6_ui_keys`
  instead of fixing it in the CST. N12 is a dedicated configuration pin, not a
  GPIO; do not constrain it.

### 4.4. SD disk

| Signal | Pin | Note |
|---|---|---|
| `sd_sclk_o` | V15 | SPI clock |
| `sd_mosi_o` | Y16 | CMD/DI |
| `sd_miso_i` | AA15 | DAT0/DO |
| `sd_cs_n_o` | W15 | DAT3/CS |

All four are 3.3 V. **Card detect and write protect are not routed to the
FPGA.** Tie `sd_cd_n_i = 1'b0` (present) and `sd_wp_i = 1'b0` (not protected).
No hot-plug: insert the card before power-up; removal mid-operation is an error
path. Prefer **SDHC/SDXC** (block addressing, `CCS=1`); SDSC (<2 GB) would need
a re-init after CMD0, not implemented. Read-only is recommended: the loader
writes only the raw media map, but the FAT volume should be treated as
read-only.

Card layout (built by `tools/dub_loader_image.py` or `tools/make_tang60b_sd.py`):

| LBA | Bytes | Content |
|---|---:|---|
| 0 | 512 | MBR; partition type `0x06` (FAT16) or `0x0C` (FAT32) |
| 2048 … 24575 | 11 MiB | FAT partition, 8.3 names, read-only |
| **24576** … 47615 | 11.25 MiB | raw media map (`besm6_media_sd_store` words, 6 bytes/word, LE) |
| tail | — | zero padding, never read |

`MEDIA_SD_BASE_SECTOR = 24576` is the Tang 60K wrapper default. The shared
`besm6_tang138k_top` defaults to **0**; set it to 24576 for the same FAT layout
on the 138K. The FAT partition holds `NAME.DUB` (text source, reference),
`NAME.JOB` (little-endian 6-byte words, what the RTL loads) and `LAYOUT.TXT`.
Dropping a raw `.dub` on the card is not enough. The media map is **not** read
through FAT: drum 1 at word `0x008000`, MONSYS disk 24 at `0x0C0000`, physIo
clone at `0x198000`.

For `examples/assem.dub` the host tool prints `ASSEM.DUB`, `ASSEM.JOB`,
`LAYOUT.TXT`. `--sd-size-mb 32` pads to 32 MiB; the minimum image is ≈23.25 MiB.
Write the result as a **raw disk image** with Win32DiskImager/balenaEtcher/Rufus
DD, selecting the physical card, not a partition. Insert before power-up.

The FAT/menu loader is wired into the Tang board path at RTL level:
`besm6_tang138k_top` gained `SD_MENU` (default 0, legacy media-only) and the
60K wrapper enables it by default. With `SD_MENU=1`, `besm6_tang_sd_menu` owns
the loader + SD arbiter + `besm6_media_sd_store`; the SoC is held in reset and
the UART belongs to the menu until `menu_done`, then both are handed to the
hosted SoC. `MEDIA_SD_BASE_SECTOR`, `DRUM_ON_SD`, `MEDIA_PRESENT` and
`MEDIA_WRITABLE` keep their meaning. This is **verified in simulation and
Icarus elaboration** (60K `run_checks.ps1`; `tests/test_besm6_tang_sd_menu.py`
drives the wrapper end to end), **not** hardware.

SD bring-up phases:

1. **Phase 1 (constraints only):** SD init/identify, read sector 0, print the
   MBR signature over UART; use the top as it stands.
2. **Phase 2 (RTL integration, done in simulation):** `SD_MENU=1` instantiates
   `besm6_tang_sd_menu`, scans FAT, loads a `.JOB` and hands over the card.
3. **Phase 3 (hardware):** real-card bring-up, fit/timing, then the menu on a
   physical Tang. Do not describe Phase 3 as done until a real card and a
   fitted bitstream are tested.

## 5. Measured results

Only mapping/P&R counts are listed; **this is not a fit, not P&R and not fmax**
unless the row says otherwise. Rows use different scopes and must not be summed.

| Scope | LUT | FF/DFF | BSRAM | fmax | Class |
|---|---:|---:|---:|---:|---|
| `besm6_core_pipe_ooc`, GW5AT-60B | 24 967 LUT4 | 4 484 FF | 0 | **21.37 MHz** | measured (OOC P&R; beta=0.8; experimental CST; hold warnings; not board) |
| `besm6_core_pipe_ooc`, GW5AST-138C | 24 967 LUT4 | 4 484 FF | 0 | **20.31 MHz** | measured (OOC P&R; experimental CST; not board) |
| `besm6_media_sd_store` | 504 LUT4 (929 LUT1–4 total) | 466 DFFCE + 20 DFFPE | **3 SPX9** | — | measured mapping; streaming refactor |
| `besm6_tang_video_ui`, compact | 4 774 LUT1–4 | 2 705 DFF | **5 DPX9B** | — | measured mapping |
| `besm6_tang_video_ui`, full | 5 994 LUT1–4 | 3 034 DFF | **9 DPX9B** | — | measured mapping |
| `besm6_video_text`, compact | 3 849 LUT1–4 | 760 DFF | **5 DPX9B** | — | measured mapping |
| `besm6_video_text`, full | 5 312 LUT1–4* | 1 094 DFF | **11** (3 DPX9B + 8 SDPX9B) | — | measured mapping |

\* `docs/video-text.md` after the compact refactor gives 5 236 LUT; the original
measurement is 5 312. Both are mapping; the BSRAM budget is unaffected.

`besm6_tang_video_ui` is integration glue (video core + keyboard/CDC/board
glue), `besm6_video_text` is only the video core; these are alternate scopes,
not addends. `besm6_core_pipe_ooc` is core only, without SoC/memory/media/video.

**60K BSRAM budget (arithmetic, not fit):** main 96 + video compact 5 + SD 3 =
**104/118**, 14 free; full video 96 + 11 + 3 = **110/118**, 8 free. This does
not model BSRAM column placement, the rest of logic or timing.

**Measured 60B fits (first successful P&R + `gowin_pack`, 2026-12-05):**

| Metric | No-service console | Console-min (print-only, legacy SD) |
|---|---:|---:|
| LUT4 | **32 816 / 59 904 (54.8 %)** | **42 662 / 59 904 (71.2 %)** |
| DFF | 6 170 / 59 904 (10.3 %) | 7 728 / 59 904 (12.9 %) |
| BSRAM | **99 / 118 (83.9 %)** | **99 / 118 (83.9 %)** |
| ALU | 3 024 / 44 928 (6.7 %) | 3 544 / 44 928 (7.9 %) |
| fmax (SoC clock) | **26.55 MHz** (target 25; WNS **+2.33 ns**) | **26.47 MHz** (target 25; WNS **+2.22 ns**) |
| bitstream | `console_svc_abc9-b0.8-s1.fs`, 20 701 118 B | `console_print_abc9-b0.8-s1.fs`, 20 628 934 B |
| SHA-256 | `58CB389269BD88B06AD0B750F74B519AD9FBC842B5862E5008B4570155999A20` | `D321F3552AB3045E8748508382E1960029D4EA6B59E45EDAE4CA104EC11C28C2` |

Both used `GW5AT-LV60PG484AC1/I0`, Dock CST, beta 0.8, seed 1, ABC9; the
no-service build used `BESM6_EXTERNAL_SERVICES=1` (print/media tied off), the
console-min used `BESM6_PRINT_ONLY` + `BESM6_PRINT_NO_REAL`, legacy `SD_MENU=0`.
Artifacts: `fpga/tang60k/logs/pnr-Full-20261205-143854/` and
`...-165057/` (gitignored).

**60K MIN full UI (2026-12-06): area fits, placement fails.** With the
streamed SD SPI and the single-port 194-entry list, the FAT/`.JOB` menu +
compact video + print-only profile maps to **47 805 LUT1-4** and packs to
**57 261 / 59 904 LUT4 (95.6 %)**, **111 / 118 BSRAM (94.1 %)**. The heap
placer still reports `Unable to find legal placement` at beta 0.5/0.8, so
there is no bitstream. After the debug-memory merge, `dump_ram` also infers
`SDPX9B`, whose `RESETB` port does not match the installed GW5A cell model;
the updated 60K filelist therefore fails synthesis until that page is dropped
or remapped. See [`performance.md`](performance.md) §2.10. The 60B
console-min remains the buildable fallback: no FAT/`.JOB` menu (raw SD), no
media extracodes (`*70`), real number formats 3/11 trap, no video/HDMI.

**OSS P&R smoke (tiny counter on the real CST, 2026-12-05, beta 0.8, seed 1,
`-Freq 50`):**

| Device | `--device` | LUT4 | DFF | BSRAM | ALU | IOB | BUFG | PLL | fmax | WNS | warnings/errors | bitstream |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 60K | `GW5AT-LV60PG484AC1/I0` | 8 / 59 904 | 24 / 59 904 | 0 / 118 | 26 / 44 928 | 18 / 285 | 1 / 16 | 0 / 3 | 402.58 MHz | +17.52 ns | 0 / 0 | 17 307 358 B |
| 138K | `GW5AST-LV138PG484AC1/I0` | 9 / 138 240 | 24 / 138 240 | 0 / 340 | 24 / 103 680 | 18 / 297 | 1 / 1 | n/a | 396.04 MHz | +17.47 ns | 0 / 0 | 34 690 078 B |

The 138K tiny run completes in well under a minute. A full-SoC run is much
larger; if RAM is tight use `-PackOnly` or `-NoRoute` and say which step ran.

**Full-SoC LUT/BSRAM/fmax is not measured for Tang:** full-Tang synthesis
stalls; a separate SoC-datapath synth was still running with no JSON. Board-level
fmax, PLL lock, HDMI link, monitor, real keyboard and real SD are **not
claimed**. Native OS boot and multiprogramming are **not claimed**.

**Board recommendation.** Use the **138K** for the full machine: 32K/64K on-chip,
full text video (11 BSRAM) and the SD store fit comfortably next to the SoC; the
same Dock/UART/SD/key pins apply, set `MEDIA_SD_BASE_SECTOR=24576`. Use the
**60K** only for the minimal machine: 32K main, compact video
(96+5+3 = 104/118), drums/disks on SD, keys in a 1.5 V bank. Placement/timing
risk on 60K is real: the core-only OOC pipeline run reached **21.37 MHz** with
the default placer failed and 175 hold/min violations, below the 25 MHz stub
and far below 33 MHz. Treat 60K as "try it, measure it"; 138K is the honest
default for a full machine.

## 6. Bring-up checklist

Run in order; stop at the first failed must-pass step.

### 6.1. Flash and clock (Tang 60B console)

Artifact convention: `fpga/tang60k/run_pnr.ps1` names every run from the input
JSON stem and beta/seed. For `besm6_tang60k_console.json` it writes routed JSON,
report, log, `.fs` and `summary.md` under
`fpga/tang60k/logs/pnr-Full-<stamp>/`. Flash the **canonical copy** (no
beta/seed tag) plus its `.sha256`; never flash an untagged `.fs` from a failed
or timing-failing run without recording that fact.

```powershell
$json = "fpga/tang60k/logs/besm6_tang60k_console.json"
pwsh -NoProfile -File fpga/tang60k/run_pnr.ps1 `
  -Mode Full -Json $json -Top besm6_tang60k_console_top `
  -Beta 0.5,0.8,1.0 -Seed 1 -Freq 25 -NoSdc
```

`-NoSdc` is accepted for this milestone and `--timing-allow-fail` is used by
the script, so **exit 0 does not prove timing closure**. Pick the best
fmax/WNS, copy and hash:

```powershell
$run = "fpga/tang60k/logs/pnr-Full-<stamp>"
Copy-Item "$run/besm6_tang60k_console-b0.8-s1.fs" "$run/besm6_tang60k_console.fs"
Get-FileHash -Algorithm SHA256 "$run/besm6_tang60k_console.fs" |
  ForEach-Object { "$($_.Hash)  besm6_tang60k_console.fs" } |
  Set-Content "$run/besm6_tang60k_console.fs.sha256"
```

If packing by hand: `gowin_pack -d GW5AT-60B -o <out.fs> <routed.json>`. Do not
pass `--vopt family=GW5A` to nextpnr for this flow; it writes `packer.chipdb=GW5A`
and `gowin_pack` rejects the netlist.

Vendor path: device `GW5AT-LV60PG484AC1/I0`, package PBG484A, version B; Gowin
IDE ≥ 1.9.10.03 (commercial) or ≥ 1.9.11.03 (educational). Recommended flash:
**exFlash Erase, Program through GAO-Bridge 5A** (IDE ≥ 1.9.10.03) or **Arora V**
(IDE ≥ 1.9.12); Sipeed recommends the standalone 1.9.12 SP1 Programmer. Power
12 V DC (DC5521) or dual 5 V USB; hold PWR ~2 s. Check the DIP switch position
against the Sipeed wiki; do not guess it. First use **SRAM Program** (volatile),
then exFlash. `openFPGALoader -b tangconsole -m` / `-f` is an alternative, **not
tested on this board**; do not use `-f` until an SRAM load works.

Power/clock/reset:

| Item | Expected | Notes |
|---|---|---|
| Board input | **12 V DC** (DC5521), dual 5 V USB, or 3.7 V Li-ion | one method; weak USB can brown out |
| Power button | hold ~2 s | board may not power on plug-in alone |
| I/O banks | 3.3 V for clock, UART, SD, PMOD LEDs | never 5 V on an FPGA pin |
| Key bank | **1.5 V** on 60K | AB13/Y12/AA13; never 3.3 V/PS-2 on that bank |
| VCCX | **1.8 V only for HDMI/DVI vendor flow** | not a bank VCCIO; unused by console |
| Oscillator | **V22 = 50 MHz** | `PLL_IMPL=0` → clk_pix 25.0 MHz, clk_soc 50/N |
| UART divider | `round(SOC_CLK_HZ/115200)`: 217 @25 MHz, 145 @16.67 MHz, 72 @8.33 MHz | follows the selected profile |
| SD init clock | `CLK_HZ/(2*DIV_INIT_HALF+1)` ≈ 362–388 kHz | divider = `ceil(CLK_HZ/800000)` |

`PLL_IMPL=0` is a stub, not a PLL; `pll_locked_o` ties high. LED2 heartbeat is
the practical "clock alive" indicator. AA13 is active-low reset; the top
inverts/synchronises it and adds a short power-on stretch (~15–17 `clk_soc`
cycles ≈ 0.6–0.7 µs at 25 MHz). With `SD_MENU=1` the SoC is held in reset while
the menu owns boot; `menu_done_o` releases it.

### 6.2. UART and menu

| Signal | FPGA pin | Direction | Standard |
|---|---|---|---|
| `uart_rx_i` | **V14** | FPGA input (PC TX) | LVCMOS33, 3.3 V |
| `uart_tx_o` | **U15** | FPGA output (PC RX) | LVCMOS33, 3.3 V |

115200 8N1, no flow control, local echo off; CR or LF = Enter; output CR LF.
Expected menu text (byte-exact, note the spaces):

| Message | Bytes after CR/LF normalisation |
|---|---|
| `MENU <n>` | `M E N U SPACE '0'+n CR LF` |
| `SEL  <n>` | `S E L SPACE SPACE '1'+slot CR LF` |
| `LOAD  ` | `L O A D SPACE SPACE CR LF` |
| `DONE  ` | `D O N E SPACE SPACE CR LF` |
| `ERROR ` | `E R R O R SPACE CR LF` |

`MENU <n>` is the number of visible `*.JOB` entries (0–3), not the selected
index. F1/F2/F3 = `ESC O P/Q/R` or `ESC [ 11~`/`12~`/`13~`; Enter loads slot 0
if none selected; R rescans the FAT root. F1/F2/F3 do not print a filename.
Enter is ignored when `MENU 0`. `R` after `DONE` is not a supported way back;
use AA13 reset.

Expected normal interaction:

```text
MENU 1
SEL  1
LOAD
DONE
```

There is no separate banner. While the menu is active the SoC is in reset and
the UART belongs to the menu; after `DONE` the UART is handed to the SoC and
further output is whatever the hosted job prints. For `examples/assem.dub` the
simulation expectation is `OUTPUT_OK chars=1302` including `HELLO, WORLD!` —
that is **not** a hardware result.

### 6.3. Keys and LEDs

| Signal | Pin | Electrical | Console behaviour |
|---|---|---|---|
| `key_i[0]` | **AB13** | LVCMOS15, 1.5 V, pull-up, active-low | constrained but **unused** (`VIDEO_ENABLE=0`) |
| `key_i[1]` | **Y12** | LVCMOS15, 1.5 V, pull-up, active-low | same |
| `dock_rst_n_i` | **AA13** | LVCMOS15, 1.5 V, pull-up, active-low | **reset**, inverted/synchronised internally |
| `key_i[2]`/home | — | — | not mapped; AA13 is reset |

`led_o[n] = 1` is assumed "LED on"; confirm polarity with a meter or known
bitstream (active level is **placeholder**).

| LED | Pin | Source | Meaning |
|---|---|---|---|
| LED0 | T18 | `boot_done` | boot ROM completed |
| LED1 | R18 | `boot_error` | boot error |
| LED2 | R17 | `heartbeat_q[26]` | clock alive; toggles ≈ every 2.7 s at 25 MHz |
| LED3 | P16 | `sd_init_done` | media-store SD init succeeded |
| LED4 | U21 | `sd_init_error` | SD init failed |
| LED5 | T21 | `media_store_busy` | media store busy |
| LED6 | R19 | menu: `menu_ready`; after handover: `halt \| trap` | menu ready / SoC stopped |
| LED7 | P19 | menu: `menu_error`; after handover: `mmu_data_fault` | menu error / MMU data fault |

Expected menu phase: LED2 toggling, LED3 on when the card initialises, LED6 on,
LED7 off. After `DONE`, LED6/LED7 take their SoC meanings; LED0 should come on
if boot ROM completes.

### 6.4. Expected first boot

1. Power (12 V DC or dual 5 V USB), hold PWR ~2 s.
2. LED2 begins toggling. If not, stop: check power, 50 MHz oscillator, bitstream
   load before UART/SD.
3. SD init: media store first, then the loader's own SD engine; SCLK ≈305 kHz
   during init. LED3 on, LED4 off.
4. FAT scan: root directory read, `*.JOB` counted; UART prints `MENU <n>`.
5. Menu: LED6 on. F1/F2/F3 select, Enter loads; prints `SEL  <n>`, `LOAD`,
   `DONE`.
6. Handover: loader flushes, media store takes the card, store engine
   re-initialised, `menu_done_o` releases SoC, UART switches.
7. Hosted job: SoC boots the hosted MONSYS path with the selected job in drum 1.
   Output is job-dependent; capture it. For `assem.dub` simulation expects
   `HELLO, WORLD!`, not a hardware claim.
8. Reset: AA13 restarts the whole sequence including menu; power cycle also
   re-runs SD init.

There is no guaranteed elapsed-time budget. Use LEDs and a scope/logic analyser,
not guesses.

### 6.5. Failure triage

| Symptom | Likely cause | Check / action |
|---|---|---|
| **No UART text**, LED2 not toggling | no power, PWR not held, bitstream not loaded, clock dead, AA13 stuck low | check 12 V/5 V and PWR; re-flash SRAM; scope V22/AA13; try another USB cable/port |
| **No UART text**, LED2 toggling, LED7 on, LED3 off | SD init failed before menu | card inserted before power? SDHC/SDXC? contacts? loader times out ≈0.32 s and holds error; try another card |
| **No UART text**, LED2 toggling, LED3 on, LED7 on, LED6 off | media store initialised, loader's own SD/FAT init failed | re-seat/replace card; check SCLK/CS activity |
| **No UART text**, LED2 toggling, LED3 on, LED6 on | UART wiring/terminal | check COM port, 115200 8N1, RX/TX orientation, local echo; probe U15 |
| **Garbled UART** | wrong baud/clock or debugger firmware bug | confirm `CLK_HZ=25_000_000`; Sipeed FAQ notes a ×4 baud firmware bug — update debugger firmware |
| **`MENU 0`** | no `*.JOB` visible | raw `.dub` only? LFN-only/8.3 mismatch? wrong partition? rebuild with `make_tang60b_sd.py`; `--list` |
| **`ERROR`** | FAT/MBR/BPB invalid, unsupported partition, card read error | `--list`; rebuild; re-seat; check MBR `55 AA` and type `0x06`/`0x0C` |
| **F1 does nothing** | terminal sends a different F1 sequence, or `MENU 0` | use xterm `ESC O P` or CSI `ESC [ 11 ~`; with one job only F1 is valid |
| **`SEL` but Enter does nothing** | Enter is not CR/LF, or local line editing consumed it | send raw CR/LF; disable line buffering |
| **`LOAD` then no `DONE`** | file chain/size error, card removed, job > drum 1, media write error | job ≤32768 words; rebuild; keep card seated; check LED5/CS |
| **`DONE` but no hosted output** | job prints nothing, disk 24 empty (`--no-media`), wrong base sector, SoC fault | check LED0/LED1/LED6/LED7; rebuild with `--tapes`; confirm base 24576; try `assem.dub` |
| **`DONE` then R corrupts text** | menu still sees UART RX and rescans while SoC owns console/SD | do not press R after `DONE`; AA13 reset |
| **No/wrong video** | console build has `VIDEO_ENABLE=0` and no video ports | no monitor output expected; a video build needs `besm6_tang60k_top`, verified VGA header map, analog network |
| **Board resets/loops at power-on** | supply brown-out, PWR timing, shorted header | 12 V DC or dual 5 V; disconnect adapters; check rails; hold PWR ~2 s |
| **Flash works, power-cycle blank** | SRAM Program instead of exFlash, wrong DIP/operation | re-program exFlash Erase+Program; verify DIP; record Programmer version |
| **openFPGALoader cannot find board** | old debugger firmware, missing `tangconsole`, cable/driver | update firmware; `--list-boards`; fall back to Gowin Programmer |

When ambiguous, capture evidence **before** changing bitstream or card.

### 6.6. Evidence to capture

Keep under `out/tang60b/<date>/` (or the run directory): UART log, board photo,
bitstream SHA-256, SD image SHA-256, FIT/P&R `summary.md`, P&R report/log,
routed JSON, SD manifest, and `versions.txt` (`git rev-parse HEAD`, Yosys/nextpnr/
gowin_pack versions, Gowin Programmer version, CST/SDC list). If a scope/logic
analyser is available, capture V22, AA13, UART TX/RX and SD SCLK/MOSI/CS during
init; save screenshot and CSV. The console build has no pixel clock/hsync/vsync/
`de`/RGB to measure.

### 6.7. Acceptance checklist (manual, in order)

- [ ] **0. Artifacts present.** `<bitstream>` + `.sha256`; `summary.md` and
  report saved; `git rev-parse HEAD` recorded.
- [ ] **1. Build the card image.**
  `python tools/make_tang60b_sd.py --dub examples/assem.dub --tapes tapes --out out/tang60b/assem/sd.img --sd-size-mb 32`,
  then `--list` shows `ASSEM.JOB`; record SHA-256 and manifest.
- [ ] **2. Write and insert.** Write the raw image to SDHC/SDXC; verify if the
  tool supports it; insert **before** power-up.
- [ ] **3. Power and clock.** 12 V DC (or dual 5 V), hold PWR ~2 s; confirm rails
  and LED2; confirm V22 = 50 MHz if a scope is available.
- [ ] **4. Program SRAM.** Load `<bitstream>` with Gowin Programmer SRAM Program
  or `openFPGALoader -b tangconsole -m`; confirm the board stays alive; capture
  the programmer/tool version.
- [ ] **5. UART up.** 115200 8N1, no flow control, start logging; reset AA13;
  expect `MENU 1`, LED2 toggling, LED3 on, LED6 on, LED7 off.
- [ ] **6. Menu select.** F1 → `SEL  1`; Enter → `LOAD`, `DONE`; save the log.
- [ ] **7. Handover.** LED6/LED7 change to SoC meanings; hosted job output
  appears (for `assem.dub` expect `HELLO, WORLD!`; record what the board does).
- [ ] **8. Reset cycle.** AA13 brings the menu back and repeats; do not use R
  after DONE.
- [ ] **9. Persistent flash.** If required, exFlash Erase+Program, power-cycle,
  confirm the menu returns without JTAG.
- [ ] **10. Evidence.** Save UART log, photos, bitstream hash, image hash,
  manifest, fit report and `versions.txt`; mark everything not observed as
  **not claimed**.

Only after all of the above may a commit/status table say "console bring-up
passed on hardware". Until then: bitstream placeholder, host tool verified,
board behaviour not claimed.

## 7. Verified / placeholder / not claimed

**Verified (source/RTL/sim/host test):**

- Pin locations in the Sipeed all-pin CST/schematic; V22 = 50 MHz.
- UART V14/U15; SD SPI V15/Y16/AA15/W15; 8 LEDs; TMDS/HPD; 3 keys + reset.
- CD/WP not routed; wrapper ties present/not-protected.
- VGA 640×480 timing, negative sync, `de_o` semantics (`besm6_video_text`).
- 25 MHz divide-by-2 stub; AA13 reset inversion/sync/POR.
- 115200 8N1 divider 217 at 25 MHz.
- F1/F2/F3/Enter/R mapping and `MENU/SEL/LOAD/DONE/ERROR` text.
- FAT16/FAT32 + `.JOB` layout at LBA 24576; image helper dry-run/list.
- LED mapping (active level placeholder).
- 60B console-min and no-service fits (§5), 138K media/print module areas.
- Block RAM mapping 32K = 96 SP, 64K = 192, 128K = 384.
- SD page cache 1024×48 → **3 SPX9**.
- Shared paged MMU: **147 checks**; 15 loader tests; 34 video/keyboard tests.
- OSS tools accept both Tang devices on a tiny design (parse/pack/place/route).

**Placeholder:**

- VGA pin map on PMOD/2x20P; VGA R-2R analog network.
- PLL `IDIV/MDIV/ODIV` values; HDMI 25.175/125.875 plan.
- PS/2 physical pins; LED active level; 60K UART RX IO standard.
- Bitstream `.fs`/SHA-256 before a fit is produced.

**Not claimed:**

- Full-SoC fit/bitstream/fmax for A200T/Zynq/Tang 138K; board-level fmax.
- PLL lock, HDMI link/monitor, real keyboard, real SD card, hot-plug.
- Native OS boot, multiprogramming, real tape controller.
- Electrical qualification, BOM, PCB, certification; 25/33/77 MHz targets.
- Vivado/Gowin EDA full-design results; XDC/BD are placeholders.

**Measured but not board sign-off:** Gowin core-only OOC (60B 21.37 MHz, 138C
20.31 MHz), 60B console fits, ECP5-85F timing, Sky130 area. See
[`performance.md`](performance.md) and [`verification.md`](verification.md).

## Sources merged

- `docs/fpga-profiles.md` — four profiles, common layer, memory/media/paging,
  board wiring, resource accounting.
- `docs/tang60b-bringup.md` — 60B flash/power/clock/UART/SD/menu/triage and
  acceptance checklist.
- `docs/tang60b-final-plan.md` — 60B definition of done, build configuration,
  measured fits and fallbacks.
- `docs/138k-full-machine.md` — 138K wrapper, media/print refactors, BSRAM
  confirmation, service measurements.
- `docs/dock-pinout.md` — Dock pins, clock options, keys, HDMI, licensing.
- `docs/board-bringup.md` — VGA/HDMI split, keyboard, SD, bring-up checklist,
  board recommendation.
- `docs/hdmi-oss-probe.md` — measured OSS HDMI/TMDS routing failure and chipdb
  analysis.
- `docs/hdmi-tx.md` — TMDS wrapper, timing, vendor/native PHY options.
- `docs/vga-ps2-pinmap.md` — camera/2x20P header table and VGA/PS-2 options.
