# CDC verification: Tang video/UI clock crossing

Scope: the clock-domain-crossing (CDC) and reset logic added by the Tang
video/UI integration (merge `9b134bd`, base `2760650`).  This document records
what was checked, what the checks actually prove, and what is **not** claimed.

Modules covered:

| File | Role |
|---|---|
| `sv/rtl/besm6_cdc_char_fifo.sv` | Source-clock 16-character queue plus a two-phase toggle/ack bundled-data handshake. |
| `sv/rtl/besm6_cdc_bundle.sv` | Wide bundled-data status/page/debug CDC with a toggle handshake. |
| `sv/rtl/besm6_tang_video_ui.sv` | The only place the SoC and pixel domains meet; owns both CDC instances and the pixel reset synchronizer. |
| `sv/rtl/besm6_tang_input.sv` | Keyboard/page/terminal combiner, entirely in the SoC domain. |
| `sv/rtl/besm6_tang_clock.sv` | 50 MHz Dock clock wrapper (divide-by-2 stub by default). |

Test artefacts:

| File | Role |
|---|---|
| `sv/tb/tb_besm6_cdc_stress.sv` | Randomized CDC stress (two clocks, resets, assertions). |
| `tests/test_besm6_cdc.py` | Source policy checks, Icarus simulation runner, optional Verilator lint. |

## Policy as implemented

### Character stream (`besm6_cdc_char_fifo`)

* A synchronous queue lives entirely in the source (SoC) clock domain.  It is a
  packed shift register, not a dual-clock RAM.
* One word is in flight at a time.  The source latches the queue head into
  `send_data_q` and flips `send_toggle_q`.
* The destination synchronizes `send_toggle_q` through `send_meta_q` /
  `send_sync_q`, captures `send_data_q` when the synchronized toggle differs
  from `dst_seen_q` and `dst_ready` is high, pulses `dst_valid` for one pixel
  clock, and flips `ack_toggle_q`.
* The source synchronizes `ack_toggle_q` through `ack_meta_q` / `ack_sync_q`,
  pops the head and clears `send_busy_q`.
* The word bus is held from the send toggle until the acknowledge returns, so
  only the two toggle bits are metastability sources.  Data is stable for a
  full round trip.

Two instances are used by the Tang glue: the print/text stream and the terminal
input stream.  In compact mode the terminal instance additionally gates
`dst_ready` on the pixel-domain page selection.

### Status/debug bundle (`besm6_cdc_bundle`)

* The source registers the whole wide bundle into `src_hold_q` and flips
  `src_toggle_q` on `src_send`.
* The destination synchronizes the toggle with `toggle_meta_q` /
  `toggle_sync_q` and captures `src_hold_q` when the synchronized toggle
  differs from `dst_seen_q`.
* The bundle is 680 bits in the integration
  (`545`-bit `besm6_video_dbg_t` plus counters, page and flags).
* The caller must rate-limit sends so that a toggle period spans several
  destination clocks.  The Tang glue sends at most once per 4096 SoC clocks, or
  immediately on a page change.

### Reset coupling

* `clk` / `rst` are the SoC domain; `vid_clk_i` / `vid_rst_i` are the pixel
  domain.
* Inside `besm6_tang_video_ui`, `vid_rst_async = vid_rst_i | rst`.  Asserting the
  SoC reset therefore asserts the pixel reset too, so both sides of every CDC
  reset together.  Deassertion is synchronized to the pixel clock through
  `vid_rst_sync_q` and stretched by `vid_por_q`.
* The board top also drives `vid_rst_i` from the same board reset
  (`rst_async = ~dock_rst_n_i`), so on the board the two resets are coupled.

## What was run

### Verilator 5.055 `--lint-only -Wall`

Environment and commands (from the worktree root, Verilator 5.055 devel):

```powershell
$env:PATH = "C:\tools\b6-toolchain\oss-cad-suite\bin;C:\tools\b6-toolchain\oss-cad-suite\lib;$env:PATH"
$env:VERILATOR_ROOT = "C:\tools\b6-toolchain\oss-cad-suite\share\verilator"

verilator_bin.exe --lint-only -Wall -Wno-fatal -Isv/rtl `
  --top-module besm6_cdc_char_fifo sv/rtl/besm6_cdc_char_fifo.sv
verilator_bin.exe --lint-only -Wall -Wno-fatal -Isv/rtl `
  --top-module besm6_cdc_bundle sv/rtl/besm6_cdc_bundle.sv
verilator_bin.exe --lint-only -Wall -Wno-fatal -Isv/rtl `
  --top-module besm6_tang_video_ui `
  sv/rtl/besm6_video_pkg.sv sv/rtl/besm6_uart.sv sv/rtl/besm6_font8x16.sv `
  sv/rtl/besm6_video_text.sv sv/rtl/besm6_ps2_rx.sv sv/rtl/besm6_ui_keys.sv `
  sv/rtl/besm6_uart_key.sv sv/rtl/besm6_cdc_char_fifo.sv `
  sv/rtl/besm6_cdc_bundle.sv sv/rtl/besm6_tang_input.sv `
  sv/rtl/besm6_tang_video_ui.sv
```

(`verilator` itself is a shell wrapper in the OSS CAD Suite on this host; the
`_bin.exe` form avoids the wrapper.)

Warnings, and whether they are real:

| Location | Warning | Assessment |
|---|---|---|
| `besm6_cdc_char_fifo.sv:58` | `UNUSEDSIGNAL`: `push_idx[4]` unused | **Benign.** `push_idx` is `ADDR_W+1` bits; only the low `ADDR_W` bits index the 16-entry shift register.  The extra bit is a width artefact. |
| `besm6_tang_input.sv:142` | `CMPCONST`: `uart_special <= 3'd7` is constant | **Benign.** `uart_special` is 3 bits, so the upper bound is always true; the intended test is `uart_special >= 5`. |
| `besm6_tang_clock.sv:41` | `UNUSEDSIGNAL`: `rst_i` unused | **Benign in the default stub.** The divide-by-2 stub deliberately free-runs through reset; `rst_i` is only meaningful for a generated PLL wrapper. |
| `besm6_tang_clock.sv:84` | `PROCASSINIT`: `div2_q` initialized at declaration | **Intentional.** Documented free-running clock divider; the init value gives deterministic simulation and maps to the FF power-up state. |
| `besm6_tang_video_ui.sv:230` | `SYNCASYNCNET`: `vid_rst` used as async and sync reset | **Structural, benign here.** `vid_rst` asserts asynchronously and deasserts synchronously to `vid_clk_i`; using it as the CDC async reset and as a synchronous reset for `vid_ready_cnt_q` is safe because removal is synchronized.  It is still a mixed-reset style warning. |
| `besm6_tang_video_ui.sv:173` | `UNUSEDSIGNAL`: `uart_raw[7:1]` unused | **Benign.** Only `uart_raw[0]` is used by the keep-alive XOR. |
| `besm6_uart_key.sv:86` | `UNUSEDSIGNAL`: `u_rx_busy` unused | **Benign** observability leftover. |
| `besm6_uart_key.sv:98-106` | `PINCONNECTEMPTY` on UART TX/status pins | **Benign.** Receive-only use. |
| `besm6_ui_keys.sv:48-49` | `WIDTHTRUNC` / `WIDTHEXPAND` on `DEBOUNCE_LIMIT` | **Benign.** Parameter arithmetic fits the 19-bit counter for the supported parameter range. |
| `besm6_ps2_rx.sv:66` | `WIDTHTRUNC` on `FILT_LIMIT` | **Benign.** Same parameter-arithmetic pattern. |
| `besm6_uart_key.sv:74` | `WIDTHTRUNC` on `BAUD_DIV` | **Benign.** `DIV_INT` is a compile-time constant that fits `DIV_W`. |

No warning indicates a functional CDC or reset defect in normal operation.  The
only CDC-primitive lint warning is the harmless `push_idx[4]` bit.  All lint
runs used `-Wno-fatal` only to keep collecting the full warning list; `%Error`
was never produced.

Icarus prints `sorry: constant selects in always_* processes are not currently
supported (all bits will be included)` for the packed shift register.  This is
an Icarus sensitivity-list limitation, not an RTL error: the simulation below
verifies exact ordering through the shift register, and Verilator elaborates the
same code without this message.

### Randomized stress simulation (`tb_besm6_cdc_stress`)

Clocks:

* 33 MHz SoC (`30.303 ns`) and 25 MHz pixel (`40 ns`): non-integer 1.32 ratio,
  random start phase.
* A later phase uses a slower, **irregular** pixel clock (~7.7 MHz with a
  per-half-cycle +/-2 ns jitter) and resets both domains before switching.
* A final directed phase uses a 5 MHz pixel clock to align a one-source-clock
  toggle pulse between destination edges.

Checks (procedural, Icarus-compatible):

* **Ordering / loss / duplication:** exact byte-by-byte comparison of every
  accepted source write against every `dst_valid` byte.
* **No write when full:** writes attempted while `src_full` are dropped and do
  not change the queue count or the accepted stream; the queue reports full at
  exactly depth 16.
* **No read when empty:** `dst_valid` with an empty expected stream is a
  failure; a `dst_valid` must also have `dst_ready` high.
* **Toggle only with stable data:** a `send_toggle_q` change must start from
  idle, with a non-empty queue, and `send_data_q` must equal the pre-edge queue
  head.  `send_data_q` must not change while a transfer is in flight.
* **Ack only after capture:** `ack_toggle_q` may only change on the cycle a
  `dst_valid` capture pulse is present.
* **Count integrity:** on every source edge, `wr_count_q` changes exactly by the
  recorded push minus the recorded acknowledge, and never exceeds depth.
* **Bundle:** every accepted bundle must be self-consistent (sequence,
  complement, constants and rotation all agree), must equal a bundle actually
  sent, and sequence numbers must not regress.  This rejects a torn mix.
* **Resets:** both domains together in the middle of a burst; SoC-first and
  pixel-first release orders; then one-domain-only resets while idle.

Observed simulation results (this run):

```text
CDC_STRESS char random: accepted=600 received=600
CDC_STRESS char full/backpressure: 16 accepted, 8 dropped cleanly
CDC_STRESS both-domain reset mid-stream: recovered, 70 chars
CDC_STRESS asymmetric release src-first: OK
CDC_STRESS asymmetric release pixel-first: OK
CDC_STRESS bundle moving status: 200 complete bundles, 0 torn
CDC_STRESS slow/irregular pixel clock: accepted=200 received=200
CDC_DST_ONLY_RESET_QUEUE_CORRUPTION count=31 busy=1 idle=0
CDC_SRC_ONLY_RESET_QUEUE_CORRUPTION count=31 busy=1 idle=0
CDC_BUNDLE_B2B_PULSE_LOST (page-change/tick collision pattern)
CDC_BUNDLE_B2B recovery: single bundle intact
TB_BESM6_CDC_STRESS PASS
```

## Findings

### 1. One-sided reset corrupts the character queue (out of contract)

If only one domain is reset while the FIFO is idle after an odd number of
transfers, the reset side clears its toggle/seen state while the other side
retains the old parity.  On release, the source sees a spurious acknowledge:

* pixel-only reset: `ack_toggle_q` returns to 0 while `ack_seen_q` is 1, so the
  source pops an empty queue and `wr_count_q` underflows from 0 to 31;
* SoC-only reset: `ack_seen_q` returns to 0 while `ack_toggle_q` is 1, with the
  same underflow.

The stress test reproduces both (`count=31 busy=1 idle=0`) and then recovers
with a joint reset.  The module header's remark that "a one-sided reset flushes
the in-flight word" is too strong: a one-sided reset can corrupt the queue or
leave a transfer stuck.

This is **not reachable in the Tang integration**: `vid_rst_async` includes the
SoC `rst`, and the board top drives both from the same board reset.  It is
therefore a documented limitation of the primitive, not an integration bug.
The test prints a marker instead of failing, and a joint reset restores normal
operation.

### 2. Status bundle: page-change/tick collision can lose one update

`besm6_tang_video_ui` computes `bundle_send = bundle_tick | page_changed`.
If a page change lands on the source clock immediately before the 4096-clock
tick, `src_send` is high for two consecutive SoC clocks.  The bundle toggle then
flips twice in two clocks, so the toggle is high for a single SoC-clock pulse.
A slower destination clock (33 MHz SoC / 25 MHz pixel, or the Gowin PLL
configuration) can miss that pulse entirely: the two-flop synchronizer never
samples it.  The receiver keeps the old bundle, and the new page/status update
is not seen until the next 4096-clock tick.

The stress test reproduces the missed pulse deterministically with a 5 MHz
destination clock (`CDC_BUNDLE_B2B_PULSE_LOST`) and then shows that a normally
spaced send still arrives intact.  This is a **lost-update** issue, not a torn
bundle and not a metastability failure.  It self-heals within 4096 SoC clocks
(about 124 us at 33 MHz).

**Fix applied in the caller.** `besm6_tang_video_ui.sv` now gates
`bundle_send` with an 8-SoC-clock holdoff (`bundle_gap_q`), so two `src_send`
pulses are never adjacent.  A page change that collides with the 4096-clock
tick waits for the gap counter; the status update is delayed by at most the
holdoff, not by a whole 4096-clock window.  The bundle module itself is
unchanged and still documents the "toggle stable for several destination
clocks" contract.  `tests/test_besm6_cdc.py::test_integration_reset_and_rate_limit`
asserts the gating; the stress TB still demonstrates the raw-module failure
mode independently.

### 3. No tearing observed

Across 200 moving status bundles (and the additional directed sends), every
accepted bundle was a complete self-consistent value that had actually been
sent.  The data bus is registered once and held until the next send, and the
test spacing keeps it stable across the capture edge.

## What is proven (simulation)

* Under the joint-reset contract, the character FIFO preserves order with no
  loss or duplication for randomized bursts, backpressure and the slow clock.
* Writes while full are ignored without changing the queue, and the FIFO never
  reports a word when empty in the tested scenarios.
* The source starts a transfer only from idle with a queued word, holds the word
  stable until acknowledge, and the destination acknowledges only on capture.
* Both joint-reset assertion and asymmetric reset release recover cleanly.
* With the documented send spacing, the bundle receiver accepts only complete,
  self-consistent bundles in order and loses none.

## What is NOT proven / not claimed

* **No formal CDC proof.**  There is no clock-domain crossing formal property
  check, no metastability injection, and no MTBF calculation.
* **No asynchronous reset removal proof.**  The test observes simulation
  behaviour only; it does not prove reset-recovery/removal timing.
* **No synthesis, place-and-route, or static timing analysis.**  No board bit
  stream was built or measured; no Tang full-SoC synthesis or nextpnr P&R was
  run for this work.  All claims are module-level simulation.
* **No board claim.**  The pixel clock, PLL, monitor, PS/2 adapter and actual
  Tang hardware are outside this verification.
* The 33/25 MHz ratio and the slow/irregular pixel clock are simulation models,
  not measured board clocks.
* Icarus is not a CDC sign-off tool.  Verilator lint is used for structural
  warnings only.
* The one-sided reset and back-to-back bundle behaviours above are known
  limitations, not signed-off behaviour.

## Reproduce

```powershell
$env:PATH = "C:\tools\b6-toolchain\oss-cad-suite\bin;C:\tools\b6-toolchain\oss-cad-suite\lib;$env:PATH"
$env:VERILATOR_ROOT = "C:\tools\b6-toolchain\oss-cad-suite\share\verilator"
$env:IVERILOG_BIN = "C:\tools\b6-toolchain\iverilog-portable\app\bin"

python -m pytest tests/test_besm6_cdc.py -v
python -m pytest tests/test_besm6_tang_video_ui.py -v
```
