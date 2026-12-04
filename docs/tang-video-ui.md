# Tang text video / UI integration

**Status: RTL and simulation only.**  This document describes how the merged
text video/UI and keyboard blocks are wired into the Tang Mega 60K/138K board
tops.  It does not claim a board bitstream, a PLL lock, an HDMI link, monitor
output, timing closure or a real keyboard.

## Files

| File | Purpose |
| --- | --- |
| `sv/rtl/besm6_tang_clock.sv` | 50 MHz Dock clock wrapper (divide-by-2 stub, Gowin PLLA seam) |
| `sv/rtl/besm6_tang_input.sv` | PS/2 ASCII/F-key decode, unified page register, terminal arbitration |
| `sv/rtl/besm6_tang_video_ui.sv` | Board glue: keyboard receivers, character CDC, status CDC, video core instance |
| `sv/rtl/besm6_cdc_char_fifo.sv` | Source queue + two-phase bundled-data character handshake |
| `sv/rtl/besm6_cdc_bundle.sv` | Wide bundled-data CDC with a toggle handshake |
| `sv/rtl/besm6_video_text.sv` | 80x30 text UI, 640x480 timing, status/debug pages (merged) |
| `sv/rtl/besm6_ps2_rx.sv`, `besm6_ui_keys.sv`, `besm6_uart_key.sv` | Keyboard/terminal input blocks (merged) |
| `sv/rtl/besm6_hdmi_tx.sv`, `besm6_tmds_encoder.sv` | Optional TMDS wrapper (merged) |
| `sv/tb/tb_besm6_tang_video_ui.sv` | Integration smoke testbench |
| `tests/test_besm6_tang_video_ui.py` | Source and simulation checks |

The shared board RTL is `sv/rtl/besm6_tang138k_top.sv`; the 60K profile is the
thin wrapper `fpga/tang60k/besm6_tang60k_top.sv`.  Both tops expose the same
video/keyboard ports.  The 60K wrapper selects `VIDEO_COMPACT=1`; the 138K
profile defaults to full `COMPACT_PAGES=0` and can be overridden.

## Clocking and reset

The Dock oscillator is **50 MHz on V22**, not 33 MHz.  The board top therefore
takes `clk_50m_i` and instantiates `besm6_tang_clock`.

* **`PLL_IMPL=0` (default, OSS-buildable):** a divide-by-2 stub drives both the
  SoC and pixel domains at 25 MHz.  25 MHz is in the allowed 25/33 MHz SoC
  range and is close to the 25.175 MHz VGA clock.  It is **not** a PLL, the VGA
  period is not exact, and `clk_pix_5x_o` is low so the TMDS PHY is not usable.
  The clock free-runs through reset; the SoC reset synchronizer therefore sees
  edges and initializes correctly.
* **`PLL_IMPL=1` (Gowin EDA):** replace the stub branch with the generated PLLA
  wrapper.  Suggested 50 -> 33.0 MHz settings (verify the VCO range in the
  Gowin IP Core Generator):
  `IDIV=2, MDIV=33, ODIV=25 -> 33.0 MHz`.
  A second output/PLLA is needed for 25.175 MHz, and a 125.875 MHz output for
  the 5x TMDS bit clock.  The generated wrapper is vendor IP and is not
  committed here; without it the PLL branch holds the clocks low.

The Dock reset/user key on **AA13 is active-low**.  The board top takes
`dock_rst_n_i` and inverts it internally to the active-high SoC reset.  It is
not named `rst_btn_i` on the board boundary, to avoid the historical polarity
trap.  The three user keys are active-low; AA13 is used as the reset key, so
the two general keys are AB13/Y12.  The integration still accepts a third
`key_i[2]` for a PMOD/home key, but the default CST leaves it unmapped.

`sd_cd_n_i` and `sd_wp_i` are not routed to the FPGA; the top does not expose
them and the media path uses the safe "card present / not protected" values.

## Board-top ports

| Port | Direction | Notes |
| --- | --- | --- |
| `clk_50m_i` | in | 50 MHz Dock oscillator on V22. |
| `dock_rst_n_i` | in | Active-low reset/user key on AA13. |
| `key_i[2:0]` | in | Active-low user keys; AB13/Y12 are mapped, AA13 is the reset, `key_i[2]` may be a PMOD key. |
| `ps2_clk_i`, `ps2_data_i` | in | Receive-only PS/2 pair on a PMOD/2x20P adapter; idle high, use pull-ups and a 3.3 V-compatible adapter. |
| `pclk_o` | out | Pixel clock from `besm6_tang_clock`. |
| `hsync_o`, `vsync_o`, `de_o` | out | VGA-style active-low syncs and display enable. |
| `rgb_o[23:0]` | out | 8:8:8 RGB; zero while `de_o` is low. |
| `page_sel_o[1:0]` | out | Current page (0 ACPU, 1 TERM, 2 DEBUG), SoC domain. |
| `tmds_d_p_o[2:0]`, `tmds_d_n_o[2:0]`, `tmds_clk_p_o`, `tmds_clk_n_o`, `hpd_en_o` | out | Optional HDMI/DVI wrapper pins; tied low/inactive unless `HDMI_PHY_IMPL=1`. |

The existing UART pins (`uart_rx_i`/`uart_tx_o`) are unchanged.  `uart_rx_i` is
snooped by a second `besm6_uart` receiver inside `besm6_uart_key`; the SoC's own
console UART keeps its normal receiver, divider and transmitter.  Both
receivers use the same board line and the same `CLK_HZ/UART_BAUD` divider.

## Clock domains and CDC

There are two clock domains: the SoC domain (`clk_soc`) and the pixel domain
(`clk_pix`).  All keyboard receivers, debounce counters, the PS/2 parser, the
page register and the terminal arbitration live in the SoC domain.  Nothing
from a PS/2 or UART pin is used directly in the pixel domain.

1. **Print stream (GOST, `besm6_print` `char_o`/`char_we_o`).**
   `besm6_cdc_char_fifo` keeps a 16-character source-clock queue.  One word is
   transferred at a time with a two-phase bundled-data handshake: the source
   holds `send_data` and flips `send_toggle`; the destination synchronizes the
   toggle with two flops, captures the stable word when `dst_ready` is high,
   pulses `dst_valid` for one pixel clock and flips `ack_toggle`; the source
   synchronizes the acknowledgement, pops the queue and starts the next word.
   Only the toggle bits are metastability sources.  The source queue is a
   packed shift register (128 flops), not a dual-clock RAM array.

2. **Terminal stream (UART printable bytes/special keys and PS/2 ASCII).**
   A second `besm6_cdc_char_fifo`.  In compact mode its `dst_ready` is gated by
   `page_vid == 1`, because the compact page storage is shared with ACPU; bytes
   typed while another page is visible wait in the source queue instead of
   being dropped.

3. **Status/debug bundle and page selection.**
   One wide bundled-data CDC (`besm6_cdc_bundle`).  The source registers a
   680-bit bundle (545-bit `besm6_video_pkg::besm6_video_dbg_t`, retired and
   cycle counters, page, core mode, halt/trap, SD/FAT) and toggles one control
   bit.  The destination synchronizes that bit through two flops and captures
   the bundle when it changes.  The source sends at most once per 4096 SoC
   clocks, or immediately on a page change.  Only the toggle can be metastable;
   the wide bus is not synchronized bit-by-bit.

Reset policy: `vid_rst_i` and the SoC reset are ORed to assert the pixel-domain
reset asynchronously; it is released through a two-flop synchronizer and a
short stretch counter.  A SoC reset therefore resets both sides of every CDC
together.  The board top ties the pixel reset to the same board reset.

## Status/debug mapping

| Video input | Source |
| --- | --- |
| `retired_i` | `besm6_soc_complete_top.retired_o` |
| `cycles_i` | 64-bit counter in the SoC clock domain |
| `dbg.a/y/r/c` | `a_o`, `y_o`, `r_o`, `c_active_o` |
| `dbg.k`, `dbg.pc` | `k_o` (K is the BESM-6 instruction address/PC) |
| `dbg.h` | zero-extended `h_o` (H is one bit; the UI field is 48 bits) |
| `dbg.opcode` | zero-extended 7-bit `opcode_o` |
| `dbg.pte` | zero-extended 16-bit `pte_rdata_o` |
| `dbg.m` | `m_flat_o` (M0..M14) |
| `dbg.stage` | zero-extended 2-bit `stage_o` |
| `dbg.irq` | low six bits of `irq_vector_o` |
| `dbg.mmu_fault` | `mmu_data_fault_o \| mmu_page_fault_o` |
| `halt/trap` | `halt_o`, `trap_o` |
| `sd_ok` | `sd_init_done` |
| `fat_ok` | `sd_init_done & ~sd_init_error` (no FAT parser is instantiated in the PL; this is the SD-ready proxy) |
| `core_mode` | `PIPE_CORE` |

## Page selection and keyboard

All input paths drive one page register in `besm6_tang_input`:

1. UART `F1`/`F2`/`F3` (`ESC O P/Q/R` or `ESC [ 1 1..13 ~`) has priority.
2. PS/2 set-2 `F1=0x05`, `F2=0x06`, `F3=0x04` (make only, non-extended).
3. Dock keys: `key_i[0]` next, `key_i[1]` previous, `key_i[2]` home.

The page register is part of the bundled CDC, so the video core sees the new
page on the next transfer.

The PS/2 ASCII table is a small US set-2 convenience map for letters, digits,
space, Enter, Backspace, Tab and common punctuation, with Shift make/release
tracking.  It is deliberately not a full keyboard layout engine.  UART terminal
input is the complete text path.

## Pin constraints

Use the real CSTs merged in this branch:

* `fpga/tang60k/tang60k_dock.cst`
* `fpga/tang138k/tang138k_dock.cst`

They map `clk_50m_i` to V22, `dock_rst_n_i` to AA13, `key_i[0]` to AB13,
`key_i[1]` to Y12, UART to V14/U15, SD to V15/Y16/AA15/W15 and the LEDs to
T18/R18/R17/P16/U21/T21/R19/P19.  The Dock TMDS/HPD pins are in
`tang60k_hdmi.cst` (J14/H14, J15/H15, K17/J17, G15/G16, K13).  The PS/2 pins
are not assigned because the PMOD/2x20P header map must come from the actual
Dock schematic; add them only after verification.  The old
`*_placeholder.cst` files are fake-pin templates and are not used by the Gowin
projects.

## What still requires a PLL / board

* **Pixel clock PLL.**  The default stub is 25 MHz, not the exact 25.175 MHz
  VGA clock.  A Gowin PLLA (or an external oscillator) is required for exact
  640x480@60 and for the 5x/10x TMDS clocks.
* **HDMI/DVI PHY.**  `besm6_hdmi_tx` is instantiated with `HDMI_PHY_IMPL=0`, so
  the TMDS pins are tied low.  A real HDMI build needs `HDMI_PHY_IMPL=1`, the
  5x pixel clock, the Gowin `OSER10`/`ELVDS_OBUF` constraints, the Dock
  TMDS/HPD pin constraints, and the vendor `VCCX` setting.  See
  [`hdmi-tx.md`](hdmi-tx.md).
* **VGA DAC/connector.**  `rgb_o`/`hsync_o`/`vsync_o`/`de_o` are a digital
  pixel stream.  A VGA connector needs a resistor DAC or an analog front end.
* **PS/2 electrical layer and pins.**  PS/2 is open-drain and often 5 V; use
  pull-ups and a 3.3 V-compatible adapter or level shifter.  The PMOD pins are
  not assigned.
* **Board validation.**  No monitor, PS/2 keyboard, USB-to-PS/2 adapter, user
  key, SD card or audio/video timing has been tested on hardware.

## Tests

```powershell
python -X utf8 -m pytest tests/test_besm6_tang_video_ui.py -v
pwsh -NoProfile -File fpga/tang60k/run_checks.ps1
pwsh -NoProfile -File fpga/tang138k/run_checks.ps1
```

The integration smoke test writes print bytes, switches to TERM with UART `F2`,
types terminal text, returns with a Dock key, switches to DEBUG with UART `F3`,
wraps back with another key, and measures the VGA `hsync` period, `DE` width and
absence of X on the pixel stream.  The Tang boot smoke also drives the new
50 MHz board clock through the wrapper and checks that the video outputs are
defined.

## Resource estimate

`synth_gowin -family gw5a -top besm6_tang_video_ui -noiopads` (Yosys
0.71+140), integration module only, excluding the SoC:

| Mode | BSRAM | LUT1..LUT4 | DFF | ALU | MUX2_LUT5..8 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Compact (`COMPACT_PAGES=1`) | 5 DPX9B | 4,774 | 2,705 | 1,326 | 711 |
| Full (`COMPACT_PAGES=0`) | 9 DPX9B | 5,994 | 3,034 | 1,664 | 940 |

This is mapping, not placement, routing, fmax or a Gowin fit.  The full Tang
top also contains the SoC, 32K main BSRAM and the SD store; a full-top
`synth_gowin` run is extremely large and is treated separately in the branch
report.
