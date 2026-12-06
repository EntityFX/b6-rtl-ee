# CDC and unchecked-path register (Tang 138K full machine)

**Scope.** This is a register of every clock/power domain crossing in the
Tang 138K full-machine build, what mechanism protects it, what validates it,
and what the OSS STA flow does **not** check. It is not a formal CDC proof and
not a metastability/MTBF analysis.

## 1. Domains

| Domain | Source | Nominal | Clock resource |
|---|---|---:|---|
| `clk_50m` | V22 oscillator / IBUF / BUFG | 50 MHz | BUFG |
| `clk_soc` | registered divider from 50 MHz (`SOC_CLK_DIV`) | 8.333 MHz (profile) | fabric/global clock net |
| `clk_pix` | free-running /2 toggle from 50 MHz | 25.000 MHz | fabric/global clock net |

The OSS chipdb has no placeable `CLKDIV2`, so both divided clocks come from
fabric registers (see `tang138k-clocking.md`).

## 2. Crossing register

| # | Crossing | Direction | Protection | Payload / reset rule | Validation | STA |
|---|---|---|---|---|---|---|
| 1 | Board reset `dock_rst_n_i` → SoC | async → `clk_soc` | 2FF `rst_sync_q` + POR counter | Async assert, synchronous release; SoC held until POR done | reset/power-up test, boot smoke | **not timed** (async reset) |
| 2 | Board reset → pixel/video | async → `clk_pix` | `vid_rst_sync_q` + `vid_por_q` | Same one-sided release | video UI tests | **not timed** |
| 3 | SoC → pixel status/config bundle | `clk_soc` → `clk_pix` | `besm6_cdc_bundle`: toggle + 2FF, payload held, rate-limited (≥4096 SoC clks) | Source holds bundle until next accepted send | `tb_besm6_cdc_stress`, `tests/test_besm6_cdc.py` | inter-domain path only; phase **not modeled** |
| 4 | SoC → pixel character stream | `clk_soc` → `clk_pix` | `besm6_cdc_char_fifo`: two-phase toggle + 2FF, FIFO head held until ack | Data stable send→ack | CDC stress + video tests | same |
| 5 | SoC → pixel word/snapshot stream | `clk_soc` → `clk_pix` | `besm6_cdc_word_fifo`: same policy | Data stable send→ack | CDC stress + debug/MEMORY tests | same |
| 6 | UART RX pin → SoC | async → `clk_soc` | 2FF `rx_meta_q`/`rx_sync_q`, oversampled | Baud/escape timeouts derived from `SOC_CLK_HZ` | UART + loader tests at profile clock | **not timed** |
| 7 | PS/2 CLK/DATA pins → SoC | async → `clk_soc` | 2FF + glitch filter, sample on falling edge | Keyboard tests | `tests/test_besm6_ps2_rx.py` | **not timed** |
| 8 | Keys → SoC | async → `clk_soc` | 2FF + debounce (`besm6_ui_keys`/`besm6_tang_input`) | Debounce length in wall-clock terms | key/UI tests | **not timed** |
| 9 | SD card MISO → SoC | async → `clk_soc` | sampled by `besm6_sd_spi` at the generated SPI clock | SD init ≤400 kHz / fast phase from `SOC_CLK_HZ` | SD SPI/loader tests | **not timed**; low-rate input review |
| 10 | RTC / timer | `clk_soc` only | — | Divisors derived from `SOC_CLK_HZ` | RTC/timer tests | intra-domain |
| 11 | UART TX, SD, VGA, LEDs → pins | `clk_soc`/`clk_pix` → pins | — | — | board-level tests not run | reg-to-pin paths timed with no I/O budget; report any violation |

## 3. What this STA flow does not check

Because nextpnr-himbaechel implements only `create_clock` (no
`create_generated_clock`, no `set_clock_groups`, no `set_max_delay`, and
`set_false_path` is a no-op), **none of the following is proven by STA**:

- the phase relationship between the 50 MHz input and either divided clock;
- inter-domain (`clk_soc` ↔ `clk_pix`) phase or setup/hold;
- the bundled-data payload stability window (validated by the handshake hold
  and directed simulation, not by an STA exception);
- metastability, MTBF, or synchronizer resolution time;
- asynchronous reset recovery/removal;
- I/O timing against a board budget (no `set_input_delay`/`set_output_delay`);
- hold, unless the installed nextpnr report/log explicitly reports hold arcs
  (it is recorded as *not checked* if absent).

The gate is therefore **“zero unexplained unconstrained paths in the supported
STA scope”** plus this register — not a bare “zero unconstrained paths”.
