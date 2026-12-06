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
`sv/rtl/platform/besm6_tang_clock.sv` derives two independent clocks from it:

```
V22 50 MHz
   |-- /2 ---------------------> clk_pix  25.000 MHz  (VGA 640x480 pixel clock)
   |-- /SOC_CLK_DIV -----------> clk_soc  25/16.67/12.5/10/8.33 MHz (SoC)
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

### Board synthesis: hardware divider path (retained, blocked by chipdb)

The generic stub is fabric logic (a toggle FF for `/2` and a small counter for
`/N`).  `besm6_tang_clock.sv` also contains a `BESM6_GOWIN_CLKDIV2` path that
uses the GW5A `/2` hardware divider for the fixed pixel clock:

| Clock | N | Hardware source (CLKDIV2 path) |
|---|---|---|
| `clk_pix` | 2 | `CLKDIV2` from the 50 MHz pin |
| `clk_soc` | 2 | the same `CLKDIV2` output |
| `clk_soc` | >2 | glitch-free registered counter from the 50 MHz pin |

This path is **not enabled in the current 138K recipes**.  The installed
`chipdb-GW5AST-138C.bin` exposes no placeable `CLKDIV2` BELs (`has_5A_HCLK()`
is false and the placer reports `no BELs remaining to implement cell type
'CLKDIV2'`), so a standalone HCLK divider cannot be placed.  The recipes use the
portable toggle/counter instead; the area reductions from the RTC/media/video
fixes leave ~52 % packed LUT4, enough headroom for the fabric divider.

The `read_slang` blackbox (`fpga/tang138k/gowin_clkdiv_blackbox.sv`) and the
`CLKDIV2` RTL remain for a chipdb/toolchain that supports the primitive.  It is
parameterless on purpose: the Yosys `-lib` loader does not preserve named
parameters, and the SoC counter needs none.

## 2. Why the clocks are independent

The 138K full machine does not close at 25 MHz.  The mapped co-synthesis and
GW5AST-138C placement run measured **9.09 MHz pre-route** for `clk_soc` against
a 25 MHz target (with a large negative-slack histogram); the nextpnr run then
aborted before routing (`docs/performance.md` §2.9).  Lowering the SoC clock is
the pragmatic first step to a working bitstream, but lowering the pixel clock
would break the video path.  The two dividers are therefore separate by
design.

### 2.1 Why a 50/2.5 stub divider is not a 20 MHz timing profile

A 20 MHz period is 50 ns = **2.5 x 20 ns** input cycles.  A clock toggled on
50 MHz edges can only have high/low phases of an integer number of 20 ns
cycles.  To average 20 MHz you must alternate 2-cycle (40 ns) and 3-cycle
(60 ns) periods; the **shortest period is 40 ns = 25 MHz**, so the timing
constraint remains 25 MHz.  A fixed 2/3-duty five-state pattern has a 5-cycle
period = 10 MHz, not 20 MHz.  A "20 MHz average" jittered stub therefore gives
no fmax benefit over the integer /2 profile and is not offered as a
performance profile.  **Exact 20 MHz requires the vendor PLLA (`PLL_IMPL=1`).**

## 3. Supported profiles

`SOC_CLK_DIV` is the build parameter.  The UART divisor is
**round-to-nearest** `(SOC_CLK_HZ + UART_BAUD/2) / UART_BAUD`; the SD
identification half-period is `ceil(SOC_CLK_HZ / 800000)`; the RTC uses
`SOC_CLK_HZ / 10`.  The same rounding is used by `besm6_tang138k_top`,
`besm6_uart_key` and `besm6_sd_loader_top`, so the shared UART line has one
baud rate.

| `SOC_CLK_DIV` | `SOC_CLK_HZ` | UART div @115200 | actual baud | SD init half | SD init SCLK | SD fast SCLK | RTC div | class |
|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 2 | 25.000 MHz | 217 | 115 207 (+0.006 %) | 32 | 384.6 kHz | 6.25 MHz | 2 500 000 | legacy stub |
| **3** | **16.667 MHz** | **145** | **114 943 (-0.22 %)** | **21** | **387.6 kHz** | **4.17 MHz** | **1 666 666** | **intermediate (no PLL)** |
| 4 | 12.500 MHz | 109 | 114 679 (-0.45 %) | 16 | 378.8 kHz | 3.13 MHz | 1 250 000 | |
| 5 | 10.000 MHz | 87 | 114 943 (-0.22 %) | 13 | 370.4 kHz | 2.50 MHz | 1 000 000 | |
| **6** | **8.333 MHz** | **72** | **115 741 (+0.47 %)** | **11** | **362.3 kHz** | **2.08 MHz** | **833 333** | **recommended bring-up** |

Notes:

* The SD init SCLK is `CLK_HZ/(2*DIV_INIT_HALF+1)`, not exactly
  `CLK_HZ/(2*DIV_INIT_HALF)`: the byte engine spends one extra SoC cycle in the
  low phase (`SB_FALL` + `SB_DRIVE`).  Every profile stays below the SD
  specification's 400 kHz identification limit.
* The fast SD phase is `CLK_HZ/4` (`DIV_FAST_HALF=2`).  At 8.33 MHz this is
  2.08 MHz; at 16.667 MHz it is 4.17 MHz, comfortably within SPI-mode timing
  for a card on a short header.
* The raw `besm6_timer` counts SoC clocks; software programs its compare value.
  It sees the selected `SOC_CLK_HZ`; no RTL divider is involved.  Timer scale:
  at 16.667 MHz one count is 60 ns, 1 ms = 16 667 counts, 1 s = 16 666 666
  counts; at 8.33 MHz 1 ms = 8 333 counts.
* `besm6_uart_key` ESC timeout and key debounce are also derived from
  `SOC_CLK_HZ` (20 ms and ~40 ms at 8.33 MHz; ~13 ms and ~20 ms at 16.667 MHz).
* The SD loader's timeouts are **wall-clock** budgets (`64'(CLK_HZ) * N`), not
  a fixed cycle count: 2 s for card init/flush and 60 s for the menu wait and
  the job load.  The old fixed `8_000_000` cycles was 0.32 s at 25 MHz, which
  was shorter than the SD init limit and a real multi-MB load at 2 MHz SPI.
* `SOC_CLK_HZ` in the RTL is the integer `BOARD_CLK_HZ / SOC_CLK_DIV`
  (`16_666_666` for /3), while the physical period is exactly 60 ns; the table
  uses the integer value for the divider math, matching the RTL.
* Odd dividers use `ceil(N/2)` high and `floor(N/2)` low input cycles.  `/3`
  is 2 high / 1 low (66.7 % duty) with a 60 ns period; the timing constraint
  is the period, and the 20 ns minimum pulse is well inside the fabric.

### 3.1 Optional 20 MHz PLL performance profile

20 MHz is only available through the vendor PLLA (`PLL_IMPL=1`), see §2.1.  It
is an **optional performance profile**: the measured full-machine pre-route
estimate is 9.09 MHz, so 20 MHz is far above it and only viable after
pipelining/optimisation or a completed P&R that closes at 20 MHz.  8.33 MHz
remains the first bring-up profile.

Do not confuse 20 MHz with the **core-only OOC** numbers in
[`performance.md`](performance.md) §1.2 (GW5AST-138C core-only 20.31 MHz,
GW5AT-60B 21.37 MHz).  Those are a single `besm6_core_pipe` block, not the full
machine: they exclude the SoC glue, SD store, media/print/math and video.  A
20 MHz full-machine profile is therefore a target for later work, not a
restatement of the core-only result; a reduced feature set may close at
20 MHz sooner than the full device set.

| SoC clock | pixel clock | UART div @115200 | actual baud | SD init half | SD init SCLK | SD fast SCLK | RTC div |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 20.000 MHz | 25.175 MHz | 174 | 114 943 (-0.22 %) | 25 | 392.2 kHz | 5.00 MHz | 2 000 000 |

PLLA settings for the SoC output (verify the VCO range in the Gowin IP Core
Generator; the generated wrapper is vendor IP and is not committed):

```text
fclkin = 50 MHz
IDIV   = 2      -> phase detector 25 MHz
MDIV   = 32     -> VCO 800 MHz
ODIV   = 40     -> CLKOUT0 20.000 MHz   (exact)
```

The pixel output needs a second output/PLLA at 25.175 MHz (and 125.875 MHz for
the 5x TMDS clock).  The existing SDC records the 50 MHz x 1007/2000 ratio; the
IP generator chooses the nearest legal PLLA setting, as on the current 25.175
MHz path.  The profile wrapper is
`fpga/tang138k/besm6_tang138k_full_20m_pll_top.sv`.

## 4. Build parameters

`sv/rtl/platform/besm6_tang138k_top.sv`:

| Parameter | Default | Meaning |
|---|---:|---|
| `BOARD_CLK_HZ` | 50 000 000 | Dock V22 oscillator |
| `SOC_CLK_DIV` | 2 | stub SoC divider; 2/3/4/5/6 are the tested profiles |
| `CLK_HZ` | 25 000 000 | actual SoC clock when `PLL_IMPL=1`; for `PLL_IMPL=0` it **must** equal `BOARD_CLK_HZ/SOC_CLK_DIV` |
| `VIDEO_CLK_HZ` | 25 175 000 | pixel clock when `PLL_IMPL=1` |
| `PLL_IMPL` | 0 | 0 = integer-divider stub, 1 = vendor PLLA wrapper |

Elaboration checks reject:

* `PLL_IMPL=0` with `CLK_HZ != BOARD_CLK_HZ/SOC_CLK_DIV` (prevents a profile
  whose UART/SD/RTC dividers silently disagree with the clock);
* `SOC_CLK_DIV` outside 2..64;
* a UART `UART_BAUD` that leaves fewer than 16 SoC clocks per bit;
* `PLL_IMPL=1` with a non-positive `CLK_HZ` or `VIDEO_CLK_HZ`.

`besm6_tang_clock` also rejects `SOC_CLK_DIV < 2` and `PLL_IMPL ∉ {0,1}`.
These are `initial $error` checks (Icarus/Verilator evaluate them; synthesis
ignores them), matching the existing `besm6_fetch_fifo` parameter-check idiom.

### Profiles / wrappers

| Module | SoC / pixel | Use |
|---|---|---|
| `besm6_tang138k_top` | parameterised | shared board top (default 25/25) |
| `fpga/tang138k/besm6_tang138k_full_top.sv` | parameterised | full machine board wrapper |
| `fpga/tang138k/besm6_tang138k_full_8m33_top.sv` | **8.33 / 25 MHz** | **recommended first bitstream** (64K main) |
| `fpga/tang138k/besm6_tang138k_full_8m33_32k_top.sv` | **8.33 / 25 MHz** | 32K main (96 BSRAM); routing/fmax experiment |
| `fpga/tang138k/besm6_tang138k_full_16m67_top.sv` | **16.667 / 25 MHz** | intermediate integer profile (no PLL) |
| `fpga/tang138k/besm6_tang138k_full_20m_pll_top.sv` | **20 / 25.175 MHz** | optional performance profile (vendor PLLA) |
| `fpga/tang138k/besm6_tang138k_full_meas_top.sv` | parameterised | trimmed-I/O measurement top |

The recommended profile is the thin wrapper
`besm6_tang138k_full_8m33_top` (`SOC_CLK_DIV=6`, `CLK_HZ=8_333_333`).  It
keeps the full device set: 64K main, SD/FAT menu + SD media, real print/media/
math, full 128x48 three-page video, UART, PS/2/keys, timer, RTC, and the 25 MHz
VGA pixel clock.

### 3.2 32K main-memory variant (routing/fmax experiment)

`fpga/tang138k/besm6_tang138k_full_8m33_32k_top.sv` is the same full-machine,
8.333 MHz / 25 MHz profile with `MEM_PROFILE=0` (32768 x 48).  It is a **real
32K BESM-6 machine, not a debug stub**: 32K vs 64K changes only the main array
width (15-bit vs 16-bit physical word address); the SD/FAT menu + media, real
print, full 128x48 three-page video, UART/keys/timer/RTC and the clock profile
are identical.

Why it exists: the 64K mapping is ~235 BSRAM total, 192 of them the main
array.  32K uses **96 main SP blocks**, so the expected total is ~**139/340
BSRAM**.  The LUT count should be roughly unchanged because the array is BSRAM,
not LUTRAM; the narrower address removes only a little decode/compare logic.
Freeing 96 blocks is a **routing/fmax experiment** as well as a smaller-memory
machine; only a completed routed build can show whether congestion or fmax
improves.  64K remains the default board profile.

Build the measurement netlist with
`fpga/tang138k/besm6_tang138k_full_meas_8m33_32k.ys` (`chparam MEM_PROFILE=0`,
same Gowin ABC9 flow, `setundef -zero`, `BESM6_NO_HOSTED_MATH=1`) or via the
harness profile `8m33_32k` (§4).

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

The checked-in 16.667 MHz recipe
`fpga/tang138k/besm6_tang138k_full_16m67.ys` is the same measurement flow with
`chparam -set SOC_CLK_DIV 3 -set CLK_HZ 16666666` and
`BESM6_NO_HOSTED_MATH=1`.  It is a recipe only; do not start it while the
8.33 MHz full-machine P&R owns the shared heavy-job lock.

The 32K variant uses the harness profile `8m33_32k`, which selects
`besm6_tang138k_full_meas_8m33_32k.ys`, the same **8.333 MHz** nextpnr target
and the same `tang138k_8m33.sdc` (25 MHz pixel / 120 ns SoC).  Use
`-RequireTimingGate` for the per-domain gate and `-KeepRoutedJson` to retain
the routed netlist, for example:

```powershell
pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 `
     -Profile 8m33_32k -Stage All -RequireTimingGate -KeepRoutedJson
```

The `8m33_32k` profile enables `-RequireTimingGate` and `-KeepRoutedJson` by
default (they are routing/fmax-experiment safeguards); pass
`-RequireTimingGate:$false` or `-KeepRoutedJson:$false` to opt out.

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
  `SOC_CLK_DIV=2/3/4/5/6` (40/60/80/100/120 ns) and the UART start-bit width
  for the round-to-nearest dividers (217/145/109/87/72), plus the optional
  20 MHz PLL divisor (174) on a direct 20 MHz test clock;
* `sv/tb/tb_besm6_sd_spi_divider.sv`: measured SD SCLK high/low phases for the
  derived init dividers (32/21/16/13/11), all below 400 kHz, plus the optional
  20 MHz divisor (25);
* a Python divider-table check for 16.667 MHz (UART 145, SD 21, RTC 1 666 666)
  and 20 MHz (UART 174, SD 25, RTC 2 000 000);
* an illegal `SOC_CLK_DIV=1` elaboration/simulation check.

`run_checks.ps1` additionally elaborates the five stub clock profiles, the
recommended 8.33 MHz full-machine wrapper, the **32K 8.33 MHz variant**, the
intermediate 16.667 MHz wrapper, the optional 20 MHz PLL wrapper, and runs the
Tang boot smoke at both 25 MHz and 8.33 MHz (both reach the same 111-cycle
internal boot).

## 8. Recommended order

| Order | Profile | SoC / pixel | PLL? | Role |
|---:|---|---|---|---|
| 1 | `besm6_tang138k_full_8m33_top` | 8.333 / 25 MHz | no | **first bring-up** |
| 1b | `besm6_tang138k_full_8m33_32k_top` | 8.333 / 25 MHz | no | 32K main; routing/fmax experiment |
| 2 | `besm6_tang138k_full_16m67_top` | 16.667 / 25 MHz | no | intermediate timing step |
| 3 | `besm6_tang138k_full_20m_pll_top` | 20.000 / 25.175 MHz | **yes** | optional performance |
| 4 | 25/33 MHz | 25/33 / 25 MHz | 25 no / 33 yes | legacy / further optimisation |

**First bitstream: 8.333 MHz (`SOC_CLK_DIV=6`).**  It is the first supported
profile below the 9.09 MHz pre-route estimate, keeps the full device set, and
keeps the VGA pixel clock at 25 MHz.  The margin over that estimate is only
~9 % (110 ns → 120 ns period), so it is a **first attempt**, not a safe
closure.  Do **not** use `SOC_CLK_DIV=5` (10 MHz) as a "safe" fallback: 10 MHz
is above the only measured estimate.

**Intermediate step: 16.667 MHz (`SOC_CLK_DIV=3`).**  This is the next timing
experiment after 8.33 MHz.  It needs no vendor PLL, is a 60 ns period, and
keeps the pixel clock at 25 MHz.  It is above the 9.09 MHz full-machine
estimate, so it is *not* a bring-up profile and remains unproven until P&R.

**Optional performance: 20 MHz via PLL**
(`besm6_tang138k_full_20m_pll_top`).  This is *not* a bring-up profile: 20 MHz
is more than twice the only measured pre-route estimate.  It becomes relevant
only after the pipelining/area work (or a P&R at 20 MHz with positive WNS).
The exact SoC PLL settings are `IDIV=2, MDIV=32, ODIV=40` (20.000 MHz, VCO
800 MHz); UART/SD/RTC dividers are 174 / 25 / 2 000 000.  **PLL-seam caveat:**
without the generated Gowin PLLA wrapper (vendor IP, not committed), the
`PLL_IMPL=1` branch holds the clocks low; the 20 MHz profile cannot run until
that IP is generated and dropped into the seam.

The next gate is a completed GW5AST-138C P&R on
`besm6_tang138k_full_8m33_top` (or the equivalent `chparam` measurement
netlist) at 8.333 MHz, reporting LUT/DFF/BSRAM, fmax and WNS.  No hardware or
timing claim exists until that run completes.
