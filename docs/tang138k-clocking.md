# Tang 138K clocking profiles

**Status: RTL, elaboration and directed simulation.** This document defines the
SoC/pixel clock architecture for the Tang Mega 138K Dock, the supported clock
profiles, and the recommended starting profile for a first working bitstream.
It makes **no timing-closure, fit, fmax, bitstream or hardware claim.** The
full machine has a measured *pre-route* estimate of 9.09 MHz for the SoC clock
(see [`performance.md`](performance.md) §2.9); only a completed P&R with a
positive WNS can establish closure.

## 1. Architecture (PLL_IMPL=0 stub)

The board oscillator on **V22 is 50 MHz** (not 33 MHz).  The stub in
`sv/rtl/besm6_tang_clock.sv` derives two independent clocks from it:

```
V22 50 MHz
   |-- /2 ---------------------> clk_pix  25.000 MHz  (VGA 640x480 pixel clock)
   |-- /SOC_CLK_DIV -----------> clk_soc  25/12.5/10/8.33 MHz (SoC)
```

* **The pixel clock is never lowered with the SoC clock.**  The text-video core
  and the 640x480 timing need the ~25 MHz pixel rate.  Only the SoC domain
  (CPU, main memory, UART, SD, media, RTC, timer, keyboard receivers) runs at
  the divided clock.
* `clk_pix` is exactly **50/2 = 25.000 MHz**.  It is not 25.175 MHz, so the
  frame rate is 59.5 Hz rather than 59.94 Hz; most VGA monitors accept it.  An
  exact 25.175 MHz (and the 5x TMDS clock) still needs the vendor PLLA.
* At `SOC_CLK_DIV=2` the SoC clock reuses the historical /2 register, so both
  domains are exactly synchronous and there is one clock net.  At
  `SOC_CLK_DIV>2` the SoC clock is a separate glitch-free divided clock; the
  SoC and pixel domains are then asynchronous/mesochronous.
* The stub clocks free-run through reset.  A gated clock would leave the reset
  synchroniser with no edge to initialise on power-up.

### Board synthesis: hardware HCLK divider for the pixel clock

The generic stub is fabric logic (a toggle FF for `/2` and a small counter for
`/N`).  For board synthesis the Tang recipes define `BESM6_GOWIN_CLKDIV2`, and
`besm6_tang_clock.sv` uses the GW5A hardware divider for the fixed pixel clock:

| Clock | N | Source |
|---|---|---|
| `clk_pix` | 2 | `CLKDIV2` from the 50 MHz pin |
| `clk_soc` | 2 | the same `CLKDIV2` output |
| `clk_soc` | >2 | glitch-free registered counter from the 50 MHz pin |

This keeps the 25 MHz pixel clock on the HCLK/global clock network and removes
the only raw `DFF` in the 138K full-machine netlist (the `/2` toggle fed by an
inverter `LUT1`).  That pair was what OSS nextpnr could not place at this
density: once legalisation separated the LUT from the DFF,
`create_passthrough_luts()` asserted (`d_net != nullptr`).  The SoC divider is
the same registered counter used by the generic path, so the only vendor
primitive added is the parameterless `CLKDIV2`.

`read_slang` requires the primitive to be defined at elaboration time, so the
file list includes `fpga/tang138k/gowin_clkdiv_blackbox.sv` (a parameterless
`(* blackbox *)` `CLKDIV2`).  The normal `read_verilog -lib
+/gowin/cells_xtra_gw5a.v` load afterwards replaces it with the vendor
blackbox of the same port shape.  Do not add a `DIV_MODE` parameter: the
`-lib` loader does not preserve named parameters.

The generic toggle/counter path remains for Icarus, Verilator and any flow that
does not define `BESM6_GOWIN_CLKDIV2`, so simulation does not depend on vendor
primitives.

## 2. Why the clocks are independent

The 138K full machine does not close at 25 MHz.  The mapped co-synthesis and
GW5AST-138C placement run measured **9.09 MHz pre-route** for `clk_soc` against
a 25 MHz target (with a large negative-slack histogram); the nextpnr run then
aborted before routing (`docs/performance.md` §2.9).  Lowering the SoC clock is
the pragmatic first step to a working bitstream, but lowering the pixel clock
would break the video path.  The two dividers are therefore separate by
design.

## 3. Supported profiles

`SOC_CLK_DIV` is the build parameter.  The UART divisor is
`SOC_CLK_HZ / UART_BAUD`; the SD identification half-period is
`ceil(SOC_CLK_HZ / 800000)`; the RTC uses `SOC_CLK_HZ / 10`.

| `SOC_CLK_DIV` | `SOC_CLK_HZ` | UART div @115200 | actual baud | SD init half | SD init SCLK | SD fast SCLK | RTC div | class |
|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 2 | 25.000 MHz | 217 | 115 207 (+0.006 %) | 32 | 384.6 kHz | 6.25 MHz | 2 500 000 | legacy stub |
| 4 | 12.500 MHz | 108 | 115 740 (+0.47 %) | 16 | 378.8 kHz | 3.13 MHz | 1 250 000 | |
| 5 | 10.000 MHz | 86 | 116 279 (+0.94 %) | 13 | 370.4 kHz | 2.50 MHz | 1 000 000 | |
| **6** | **8.333 MHz** | **72** | **115 740 (+0.47 %)** | **11** | **362.3 kHz** | **2.08 MHz** | **833 333** | **recommended** |

Notes:

* The SD init SCLK is `CLK_HZ/(2*DIV_INIT_HALF+1)`, not exactly
  `CLK_HZ/(2*DIV_INIT_HALF)`: the byte engine spends one extra SoC cycle in the
  low phase (`SB_FALL` + `SB_DRIVE`).  Every profile stays below the SD
  specification's 400 kHz identification limit.
* The fast SD phase is `CLK_HZ/4` (`DIV_FAST_HALF=2`).  At 8.33 MHz this is
  2.08 MHz, comfortably within SPI-mode timing for a card on a short header.
* The raw `besm6_timer` counts SoC clocks; software programs its compare value.
  It sees the selected `SOC_CLK_HZ`; no RTL divider is involved.
* `besm6_uart_key` ESC timeout and key debounce are also derived from
  `SOC_CLK_HZ` (20 ms and ~40 ms at 8.33 MHz).
* The SD loader's timeouts are **wall-clock** budgets (`64'(CLK_HZ) * N`), not
  a fixed cycle count: 2 s for card init/flush and 60 s for the menu wait and
  the job load.  The old fixed `8_000_000` cycles was 0.32 s at 25 MHz, which
  was shorter than the SD init limit and a real multi-MB load at 2 MHz SPI.

## 4. Build parameters

`sv/rtl/besm6_tang138k_top.sv`:

| Parameter | Default | Meaning |
|---|---:|---|
| `BOARD_CLK_HZ` | 50 000 000 | Dock V22 oscillator |
| `SOC_CLK_DIV` | 2 | stub SoC divider; 2/4/5/6 are the tested profiles |
| `CLK_HZ` | 25 000 000 | actual SoC clock when `PLL_IMPL=1`; for `PLL_IMPL=0` it **must** equal `BOARD_CLK_HZ/SOC_CLK_DIV` |
| `VIDEO_CLK_HZ` | 25 175 000 | pixel clock when `PLL_IMPL=1` |
| `PLL_IMPL` | 0 | 0 = integer-divider stub, 1 = vendor PLLA wrapper |

Elaboration checks reject:

* `PLL_IMPL=0` with `CLK_HZ != BOARD_CLK_HZ/SOC_CLK_DIV` (prevents a profile
  whose UART/SD/RTC dividers silently disagree with the clock);
* `SOC_CLK_DIV` outside 2..64;
* a UART `UART_BAUD` that leaves fewer than 16 SoC clocks per bit.

`besm6_tang_clock` also rejects `SOC_CLK_DIV < 2` and `PLL_IMPL ∉ {0,1}`.
These are `initial $error` checks (Icarus/Verilator evaluate them; synthesis
ignores them), matching the existing `besm6_fetch_fifo` parameter-check idiom.

### Profiles / wrappers

| Module | SoC / pixel | Use |
|---|---|---|
| `besm6_tang138k_top` | parameterised | shared board top (default 25/25) |
| `fpga/tang138k/besm6_tang138k_full_top.sv` | parameterised | full machine board wrapper |
| `fpga/tang138k/besm6_tang138k_full_8m33_top.sv` | **8.33 / 25 MHz** | **recommended first bitstream** |
| `fpga/tang138k/besm6_tang138k_full_meas_top.sv` | parameterised | trimmed-I/O measurement top |

The recommended profile is the thin wrapper
`besm6_tang138k_full_8m33_top` (`SOC_CLK_DIV=6`, `CLK_HZ=8_333_333`).  It
keeps the full device set: 64K main, SD/FAT menu + SD media, real print/media/
math, full 128x48 three-page video, UART, PS/2/keys, timer, RTC, and the 25 MHz
VGA pixel clock.

For a measurement/P&R netlist at the low clock, override the measurement top's
parameters (the checked-in synthesis script targets
`besm6_tang138k_full_meas_top` at 25 MHz by default):

```text
read_slang ... --top besm6_tang138k_full_meas_top
hierarchy -top besm6_tang138k_full_meas_top
chparam -set SOC_CLK_DIV 6 -set CLK_HZ 8333333 besm6_tang138k_full_meas_top
hierarchy -top besm6_tang138k_full_meas_top
...
```

and run nextpnr with a target frequency of 8.333 MHz.  The result is only a
closure claim if the full P&R completes with a non-negative WNS **and** the
bitstream is built from that netlist.

## 5. CDC and reset

`besm6_tang_video_ui` is the only SoC↔pixel boundary:

* print and terminal characters: `besm6_cdc_char_fifo`, a source-clock queue
  plus a two-phase bundled-data toggle handshake;
* status/debug/page/menu bundle: `besm6_cdc_bundle`, a rate-limited
  bundled-data toggle CDC (at most once per 4096 SoC clocks or on a page
  change, with a 7-SoC-clock gap);
* MEMORY dump: `besm6_cdc_word_fifo` + a banked pixel-domain RAM.

Only the toggle bits cross as asynchronous signals; the wide buses are held
stable around them.  This is valid for the N>2 asynchronous case and remains
correct (just conservative) when N=2 makes the clocks synchronous.  The pixel
reset is asserted asynchronously from the SoC reset and released through a
two-flop synchroniser and POR stretch, so both sides of every CDC reset
together.

## 6. PLL_IMPL=1 (vendor path preserved)

`PLL_IMPL=1` still expects a generated Gowin PLLA wrapper (vendor IP, not
committed) and holds the clocks low when `BESM6_GOWIN_PLL` is not defined.  The
suggested 50→33 MHz settings (`IDIV=2, MDIV=33, ODIV=25`) and the separate
25.175 MHz / 125.875 MHz pixel/TMDS outputs are unchanged.  `SOC_CLK_DIV` is
ignored for `PLL_IMPL=1`; `CLK_HZ` and `VIDEO_CLK_HZ` define the nominal
frequencies.

## 7. Verification

Run:

```powershell
python -X utf8 -m pytest tests/test_besm6_tang_clock.py -q
pwsh -NoProfile -File fpga/tang138k/run_checks.ps1
```

`tests/test_besm6_tang_clock.py` provides:

* source checks that the pixel divider is fixed at /2, the SoC divider is
  parameterised, `SOC_CLK_HZ` reaches the SoC/RTC/UART/SD/video blocks, and the
  SDC pins match the generated-clock registers;
* `sv/tb/tb_besm6_tang_clock.sv`: measured clock periods for
  `SOC_CLK_DIV=2/4/5/6` (40/80/100/120 ns) and the UART start-bit width for the
  derived dividers (217/108/86/72);
* `sv/tb/tb_besm6_sd_spi_divider.sv`: measured SD SCLK high/low phases for the
  derived init dividers (32/16/13/11), all below 400 kHz;
* an illegal `SOC_CLK_DIV=1` elaboration/simulation check.

`run_checks.ps1` additionally elaborates the four clock profiles, the
recommended 8.33 MHz full-machine wrapper, and runs the Tang boot smoke at both
25 MHz and 8.33 MHz (both reach the same 111-cycle internal boot).

## 8. Recommended first bitstream

**SoC 8.333 MHz (`SOC_CLK_DIV=6`), pixel 25.000 MHz.**  It is the first
supported profile below the 9.09 MHz pre-route estimate, keeps the full device
set, and keeps the VGA pixel clock at 25 MHz.  The margin over that estimate is
only ~9 % (110 ns → 120 ns period), so it is a **first attempt**, not a safe
closure.  Do **not** use `SOC_CLK_DIV=5` (10 MHz) as a "safe" fallback: 10 MHz
is above the only measured estimate.  If P&R still fails to close at 8.33 MHz,
the generic parameter allows a lower divider (`SOC_CLK_DIV=8` → 6.25 MHz or
`10` → 5 MHz; the UART/SD/RTC divisors follow automatically), but those
frequencies are not in the measured profile table yet.

The next gate is a completed GW5AST-138C P&R on
`besm6_tang138k_full_8m33_top` (or the equivalent `chparam` measurement
netlist) at 8.333 MHz, reporting LUT/DFF/BSRAM, fmax and WNS.  No hardware or
timing claim exists until that run completes.
