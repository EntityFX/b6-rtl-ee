# Verification: evidence, regression, flows and RTL status

Canonical verification document. It states what is proven, by which tool, and
what is **not** claimed. The living snapshot remains [`status.md`](status.md);
this file holds the detailed regression, CDC, P&R, Verilator, runner and
RTL/export evidence.

> **Boundaries.** Hosted/diagnostic fixtures, not native MONSYS OS boot and not
> hardware readiness. `verified=false`, `hardwareOsBootProven=false`,
> `timingStatus=unknown` except where a specific measured number is labelled
> **measured**.

## 1. Evidence levels

| Level | Meaning |
|---|---|
| **verified** | exact simulation / lockstep / formal safety property |
| **measured** | output of a named tool on a named target (ECP5, Gowin OOC, Sky130, P&R) |
| **estimate** | arithmetic or expectation without a tool result |
| **not claimed** | no EDA/board/silicon result; must not be read as success |

Additional labels used in flow documents:

- **measured** — produced by an exact command on the development host;
- **pack-only** — `nextpnr --pack-only` count, not a placed/routed fit;
- **upper bound** — a number from a different feature set, not a fit target;
- **projection** — arithmetic from measured numbers;
- **not measured** — no number claimed.

Rules:

- Generic Yosys cells, AIG AND gates and CMOS-proxy are **not** LUT, µm² or
  fmax.
- Block mapping scopes are not additive; the same design measured at different
  scopes must not be summed.
- `skipped`, `TIMEOUT` and `UNSUPPORTED` are never PASS.
- A hosted `.dub` PASS is not a native OS boot.

## 2. Regression: `.dub`, CPI, BEMSH, Dhrystone

### 2.1. PASS semantics

PASS means: RTL reached STOP; final `K/H/A/Y/R/C-active` (`c_active`) and all
32768 memory words match C#; for `tools/dub_regression.py` the decoded output
must also match exactly. This is not a per-instruction lockstep check: C# and
RTL run independently. `M1..M15` are reported and warned on mismatch but are
not required PASS fields; the halt line does not print `c_active`, so that field
is informational in the runner.

### 2.2. Golden 13/13

Date 2026-12-03, merged main. 13 unique `.dub` in three groups; all **PASS
exact** (STOP; state/memory/output match C#). Golden core, default 32K.

| Example | retired | cycles | CPI |
|---|---:|---:|---:|
| algol | 787 666 | 3 409 143 | 4.328 |
| assem | 880 206 | 3 737 457 | 4.246 |
| b/fibonacci | 7 887 113 | 33 639 812 | 4.265 |
| b/hello | 5 735 543 | 24 747 285 | 4.315 |
| bemsh | 1 043 000 | 4 560 559 | 4.373 |
| dhrystone-baseline-ftn | 6 998 824 | 28 765 512 | 4.110 |
| dhrystone-baseline | 5 623 553 | 23 128 638 | 4.113 |
| dhrystone-num1-ftn | 7 001 021 | 28 774 371 | 4.110 |
| dhrystone-num10-ftn | 7 018 051 | 28 843 429 | 4.110 |
| forex | 1 326 148 | 5 672 280 | 4.277 |
| fortran | 1 365 277 | 5 823 447 | 4.265 |
| ftn | 1 309 483 | 5 553 184 | 4.241 |
| pascal | 1 600 097 | 6 867 621 | 4.292 |
| **Total** | **48 575 982** | **203 522 738** | **4.190** |

The aggregate matches the previously recorded golden baseline (203 522 738
cycles, CPI 4.190), confirming no regression. Pipeline aggregate is 134 865 677
cycles, CPI 2.776.

Two independent full runs are recorded: snapshot `b8b964d` and snapshot
`97f8a70`, both with `+EXPECT=3`, without `+DEBUGCONT`, **13/13 PASS**, 0
TIMEOUT/UNSUPPORTED/TOOL_ERROR; every run STOP, state and memory match, decoded
output exact.

Pipeline 13/13 is a mixed snapshot: 10 examples (nine non-Dhrystone and
`dhrystone-baseline-ftn`) before the retimed FPU; the last three Dhrystone on
`c8d90fc`. It is a union of three runs, not one `summary.json`:

- main: `%TEMP%\opencode\b6-all13-pipe-20261202\run-20261202-110758-11400` —
  **6 PASS** (algol, assem, b/fibonacci, b/hello, bemsh,
  dhrystone-baseline-ftn);
- small: `%TEMP%\opencode\b6-small-pipe-20261202b\run-20261202-123334-80592` —
  **5 PASS** (bemsh, forex, fortran, ftn, pascal; `bemsh` duplicates main);
- remaining Dhrystone:
  `%TEMP%\opencode\b6-dhry-remaining-20261202\run-20261202-152153-25252` —
  **3 PASS**.

`6 + (5 − 1) + 3 = 13`. Full table and ECP5/FPU evidence are in
[`microarchitecture.md`](microarchitecture.md) §12–§13.

The full suite on the current tree (2026-12-03, merged main) was **359 ran, OK,
6 skipped, 0 failures/errors** (`unittest discover`, 417 s); fast CI PASS.
Historical clean-checkout numbers (345 ran / 337 OK / 8 skipped) are a snapshot.
At `90eb26f` a later audit collected **432 pytest IDs / 431 test functions**;
the "6 skipped" figure requires Icarus, Yosys, Verilator, the C# bridge and the
external `reports/` tree, and is not a clean-checkout result.

### 2.3. Runner `tools/dub_regression.py`

The runner discovers `examples/**/*.dub`, runs each through the hosted C#
reference (`tools/CSharpBridge`) and the RTL harness `besm6_machine_tb`, and
compares final state, final memory and decoded output.

For each job it creates a fresh directory below `--out-root`:

1. export the load-time C# fixture and run the C# reference (built `.exe`,
   otherwise `dotnet run --project`);
2. convert the fixture via `tools/export_rtl_fixture.py`; drum images are
   rewritten at absolute bank addresses (`+DRUM1` starts at `@008000` because
   `$readmemh` uses absolute indices);
3. map media to simulator plusargs;
4. one `besm6_machine_tb` compile, then each job with `+EXPECT=3`, `+BOOTK`,
   `+MAXC`, `+PRINT_DEFERRED=1`, `+CHAROUT`, `+DUMPMEM`; with
   `--hybrid-exe PATH` the compile is skipped and the prebuilt hybrid machine
   runs with the same plusargs;
5. compare STOP/blocker/timeout, `K/H/A/Y/R/C`, all 32K words and decoded
   `*64`/`*71` output.

Key flags:

| Flag | Default | Purpose |
|---|---|---|
| `--out-root PATH` | — (required except `--list`) | root of a new run directory |
| `--run-id NAME` | `run-<timestamp>-<pid>` | new run-directory name |
| `--pattern GLOB` | `examples/**/*.dub` | job discovery glob |
| `--only` / `--exclude FILTER` | — | include/exclude; repeatable |
| `--list` | off | list jobs and exit |
| `--instr-limit N` | 20 000 000 | C# instruction limit |
| `--maxc N` | 40 000 000 | RTL cycle limit (`+MAXC`) |
| `--csharp-repo PATH` | `../besm6.net` | directory with `tapes/` |
| `--csharp-mode` | `auto` | `auto`, `exe`, `dotnet` |
| `--csharp-exe PATH` | — | explicit CSharpBridge executable |
| `--csharp-timeout S` | 1800 | host timeout per C# run |
| `--export-timeout S` | 300 | timeout for `export_rtl_fixture.py` |
| `--sim-timeout S` | 7200 | host timeout per `vvp` run |
| `--compile-timeout S` | 900 | timeout for one Icarus compile |
| `--iverilog-bin DIR` | — | directory with `iverilog.exe`/`vvp.exe` |
| `--hybrid-exe PATH` | — | prebuilt hybrid Verilator executable |
| `--pipe-core` | off | compile with `-DBESM6_PIPE_CORE` |
| `--define NAME` | — | extra Verilog define; repeatable |
| `--max-report N` | 10 | max diff lines per comparison |

`--pipe-core`/`--define` are Icarus build options; with `--hybrid-exe` they are
ignored with a warning (rebuild the hybrid exe).

Statuses:

| Status | Meaning |
|---|---|
| `PASS` | RTL reached STOP and K/H/A/Y/R/C, every final-memory word and decoded output match C# |
| `BLOCKED` | trap, stalled blocker, or STOP with a failed required comparison |
| `UNSUPPORTED` | unsupported RTL opcode, or a fixture mount the simulation memory model cannot represent |
| `TIMEOUT` | RTL hit `+MAXC`, or the C# reference hit its instruction limit |
| `TOOL_ERROR` | build/export/parse/invocation failure, including a missing input image |

Media mapping: `Disk` unit 24 → `+DISK` with `+TAPE_ID`/`+DISK_RW`; other disk
units → `+VOLUME1/2` with `_ID`, `_RW`, `_PRESENT`; runtime tapes requested by
the job but absent from the load-time fixture (`bemsh.739`, `b.7`,
`librar.12/37`) → next free `+VOLUME<n>` with the real `TapeImage` volume id;
a missing image or exhausted slots is an explicit error, never a fake mount.
`Drum` units 0/1/14/16/17 → `+DRUM0/1/14/16/17`; drum hex is rewritten at
absolute bank addresses (`unit * 32768`), disk/volume images stay relative and
are staged by `besm6_media_mem_sim`.

Known limitations:

- Only drum units 0/1/14/16/17 can be preloaded; other initial drum units are
  `UNSUPPORTED`.
- At most two non-unit-24 disk volumes fit in free catalog slots.
- `besm6_machine_tb` cannot preload non-zero initial `A/Y/R/C/M`; such a fixture
  is `UNSUPPORTED`.
- C# and RTL run independently; there is no instruction lockstep. `--maxc`
  limits RTL cycles, `--instr-limit` limits C# instructions.
- Output equality is exact after `tools/gost_decode.py`; known print-buffer
  defects can make otherwise correct jobs `BLOCKED` on output.
- Long jobs are CPU-bound; use a fresh output root and sufficient
  `--sim-timeout`/`--csharp-timeout`.

### 2.4. Dhrystone

**NUMBER=1.** Full STOP confirmed **without `+DEBUGCONT`**: real `*67`/E67
watchpoints redirect to `K=0o11530`, as in C#. Clean run on `6797889`:
**28 631 843 cycles**, **7 001 021 retired**, `K=0o430`, `H=0`, `A=0`, `R=06`,
`C=0o1742`; final memory **32768 words, 0 differences**; line
`ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`. C# finished in 7 001 020
instructions; the one-retired difference is STOP accounting.

**NUMBER=10.** Repeat on 2026-12-01 on the tree with dynamic E57/E71: STOP,
7 018 051 retired, 28 843 429 cycles, `K=0o430/H=0`, `A=Y=0`, `R=06`,
`C=0o1742`, `c_active=0`; `M0..M15` match; **0 differences** in all 32768
memory words; **40 636/40 636** output characters match C#. C# reference:
7 018 050 instructions. Final-memory SHA-256:
`25f5a9683378fb0b20096ad37a72d4190ef46d14944347fe1d74287f0a9c3f45`.
GOST output contains `ALL 18 CONTROL VALUES MATCH THE DHRYSTONE 2.1 SPEC`;
known print-buffer line overlaps remain.

Historical repeats (not current status): an early repeat without `+DEBUGCONT`
gave the same retired/state but 28 700 432 cycles (different revision, not used
for DMIPS); after a two-step XTS fix but before later FPU/reset/media changes —
7 018 051 retired, 28 843 462 cycles, state match, 0/32768, pass line, but
`c_active` not recorded; after E64 and physIo split — 7 018 051 retired,
28 843 967 cycles, state/`c_active`/M0..M15 and memory match, but output
40 650 vs 40 636 (first difference in the header at position 148), not exact;
with `+PRINT_DEFERRED=1` — 7 018 051 retired, 28 843 429 cycles, state/memory
match, output **40 636 characters** including the pass line (final flush after
STOP not counted). Later math/print cycle limits and default/reset changes gave
the same result.

**DMIPS.** Method: two runs on one RTL/model/settings; `cycles/pass =
(cycles10 − cycles1) / 9`.

| Job | RTL cycles | RTL retired | C# instructions | Mode |
|---|---:|---:|---:|---|
| `NUMBER=1` | 28 631 843 | 7 001 021 | 7 001 020 | clean, no `+DEBUGCONT` (HEAD `6797889`) |
| `NUMBER=10` | 28 843 429 | 7 018 051 | 7 018 050 | no `+DEBUGCONT`, deferred print; later RTL |

The numbers are from different revisions/print modes, so they must not be
subtracted. The old estimate `7 621 cycles/pass` is not reproducible and must
not be used. Guest DMIPS is **not claimed**: there is no comparable
cycles-per-pass pair and no measured clock; a hypothetical frequency is not
fmax. Icarus speed is simulator speed, not guest-machine speed.

### 2.5. BEMSH

After the dynamic E57 volume catalog, `besm6_media` tracks ownership per unit
24..39, scans three external catalog slots by exact `tape_id`, and binds the
selected slot to the E70 address. A missing volume or a write to a read-only
volume gives an explicit trap; the physIo copy remains separate and writable.
The catalog is set with `+VOLUME0..2` and `+VOLUME<n>_ID/_RW/_PRESENT`.

BEMSH with the real `tapes/bemsh.739` (volume id `0x929CF08636D9`) on the hosted
machine stand:

- STOP, `trap=0`, `unsupported=0`;
- 1 043 000 retired, 4 560 561 cycles to STOP (C#: 1 042 999 instructions;
  one-retired difference is STOP accounting);
- `K=0o430/H=0`, `A=0x09817BEA0000`, `Y=0`, `R=06`, `C=0o1000`, `c_active=0`;
- `M0..M15` match C#;
- **0 differences in all 32768 words** of final memory;
- decoded output matches **character by character: 2138/2138**.

The same BEMSH run via `tools/dub_regression.py` after runtime-tape mapping:
**PASS**, 1 043 000 retired, STOP, state/memory/output exact. Before the runner
fix it did not pass `bemsh.739` into the E57 catalog and trapped at
`EA=0o2050`. This path also implemented E57 `EA=0` (floor) and register-relative
E71 terminal output (`start/end = offset + M[reg]`), both covered by directed
media tests.

### 2.6. MONSYS cold boot with a real job

`tools/monsys_retire_compare.py --job <file>`: for `examples/assem.dub`, C#
loads the job script to drum 1; RTL gets the same absolute drum image
(`@008000`) and the same MONSYS disk. Full run:

- `Matching STOP before limit: 880206 retire boundaries`;
- `RETIRE_OK instructions=880206`;
- `MEMORY_OK words=32768`;
- `OUTPUT_OK chars=1302` (including `HELLO, WORLD!`).

This confirms the **hosted** cold-boot MONSYS job path: job-card load,
`*ASSEM`/`*EXECUTE`, execution and STOP. It is not native MONSYS OS boot: the
top still uses the hosted profile and all service-present bits, MMU bypass, and
native dispatch/IRQ/guest handlers are unverified. The job mode also maps extra
C# media to E57 catalog slots. For `b-hello` (`Disk 31` = B, `Drum 1`), the
first **200 000** retire boundaries match and `MEMORY_OK words=32768`; it needs
the volume catalog passed through `besm6_soc_monsys_top`/`tb_besm6_soc_monsys`,
otherwise the E57 ASSIGN of the B volume traps. Details in [`monsys.md`](monsys.md).

### 2.7. B-examples and historical limits

`b-hello` and `b-fibonacci` no longer fail E57 ASSIGN. Bounded runs with
`+MAXC=15000000` ended in **TIMEOUT without trap/unsupported**:

| Example | RTL 15M | C# STOP |
|---|---|---|
| b-hello | timeout, 3 479 866 retired, `K=0o77313/H=1`, `A=0x10` | STOP at 5 735 542 instructions, `K=0o430`, 2386 chars, `HELLO, B!` |
| b-fibonacci | timeout, 3 550 110 retired, `K=0o76635/H=1`, `A=1` | STOP at 7 887 112 instructions, `K=0o430`, 2550 chars, `55` |

This was not PASS: RTL did not reach STOP, no full comparison. Later both
entered 13/13 with large limits. Note `*64` output is GOST-like, `*71` is
KOI7/ASCII with LF; `gost_decode.py` targets `*64`.

### 2.8. Historical table on `75864fb` (not current)

| Example | Status | First blocker / note |
|---|---|---|
| algol, assem, fortran, ftn | PASS on `75864fb` | — |
| dhrystone-num1-ftn, dhrystone-num10-ftn | PASS on `75864fb` | — |
| dhrystone-baseline-ftn | matches C# on `75864fb` | C# itself has `MISMATCHES: 10` for NUMBER=0 — not a spec PASS |
| b-hello, b-fibonacci | TIMEOUT at 15M cycles | old E57 ASSIGN blocker closed; C# reaches STOP at 5.7M/7.9M instructions; raise the RTL limit |
| bemsh | PASS (hosted) | STOP; registers/M/memory/output match C# |
| pascal, dhrystone-baseline | unsupported | E70 disk seek not implemented in that version |
| forex | unsupported | E57 `EA=5` not implemented in that version |

All 13 jobs ran with `+EXPECT=3`, explicit cycle limits and without
`+DEBUGCONT`. The clean worktree ran 130 tests OK, 3 skipped (missing local
reports/fixtures). Later hosted E70 seek no-op and E57 `EA=3/5` were added with
directed tests; the listed jobs must be rerun before calling blockers closed.

## 3. CDC verification (Tang video/UI)

Scope: clock-domain crossing and reset logic from the Tang video/UI integration
(merge `9b134bd`, base `2760650`).

| File | Role |
|---|---|
| `sv/rtl/besm6_cdc_char_fifo.sv` | Source-clock 16-character queue plus a two-phase toggle/ack bundled-data handshake |
| `sv/rtl/besm6_cdc_bundle.sv` | Wide bundled-data status/page/debug CDC with a toggle handshake |
| `sv/rtl/besm6_tang_video_ui.sv` | The only place the SoC and pixel domains meet; owns both CDC instances and the pixel reset synchroniser |
| `sv/rtl/besm6_tang_input.sv` | Keyboard/page/terminal combiner, entirely in the SoC domain |
| `sv/rtl/besm6_tang_clock.sv` | 50 MHz Dock clock wrapper (divide-by-2 stub by default) |

Test artefacts: `sv/tb/tb_besm6_cdc_stress.sv` (randomised two-clock stress,
resets, assertions) and `tests/test_besm6_cdc.py` (source policy checks, Icarus
runner, optional Verilator lint).

### 3.1. Policy as implemented

**Character stream (`besm6_cdc_char_fifo`):** a synchronous queue lives entirely
in the source (SoC) clock domain — a packed shift register, not a dual-clock
RAM. One word is in flight: the source latches the head into `send_data_q` and
flips `send_toggle_q`; the destination synchronises the toggle through
`send_meta_q`/`send_sync_q`, captures data when the synchronized toggle differs
from `dst_seen_q` and `dst_ready` is high, pulses `dst_valid` for one pixel
clock and flips `ack_toggle_q`; the source synchronises the ack, pops the head
and clears `send_busy_q`. The word bus is held from send toggle to ack, so only
the two toggle bits are metastability sources.

**Status/debug bundle (`besm6_cdc_bundle`):** the source registers the whole
wide bundle into `src_hold_q` and flips `src_toggle_q` on `src_send`; the
destination synchronises the toggle and captures when it differs from
`dst_seen_q`. The bundle is 680 bits in the integration (`545`-bit
`besm6_video_dbg_t` plus counters, page and flags). The caller must rate-limit
sends so a toggle period spans several destination clocks; the Tang glue sends
at most once per 4096 SoC clocks, or immediately on a page change.

**Reset coupling:** `clk`/`rst` are the SoC domain; `vid_clk_i`/`vid_rst_i`
are the pixel domain. Inside `besm6_tang_video_ui`,
`vid_rst_async = vid_rst_i | rst`, so asserting the SoC reset asserts the pixel
reset too; deassertion is synchronised to the pixel clock through
`vid_rst_sync_q` and stretched by `vid_por_q`. The board top drives `vid_rst_i`
from the same board reset.

### 3.2. Verilator lint

Verilator 5.055 `--lint-only -Wall -Wno-fatal` on `besm6_cdc_char_fifo`,
`besm6_cdc_bundle` and `besm6_tang_video_ui` produced only benign warnings:

| Location | Warning | Assessment |
|---|---|---|
| `besm6_cdc_char_fifo.sv:58` | `UNUSEDSIGNAL`: `push_idx[4]` | benign width artefact; only low `ADDR_W` bits index the 16-entry register |
| `besm6_tang_input.sv:142` | `CMPCONST`: `uart_special <= 3'd7` constant | benign; `uart_special` is 3 bits, intended test is `>= 5` |
| `besm6_tang_clock.sv:41` | `UNUSEDSIGNAL`: `rst_i` | benign in the divide-by-2 stub, which free-runs through reset |
| `besm6_tang_clock.sv:84` | `PROCASSINIT`: `div2_q` initialized | intentional deterministic simulation / FF power-up |
| `besm6_tang_video_ui.sv:230` | `SYNCASYNCNET`: `vid_rst` async and sync | structural, benign: assertion async, removal synchronised; mixed-reset style |
| `besm6_tang_video_ui.sv:173` | `UNUSEDSIGNAL`: `uart_raw[7:1]` | benign; only bit 0 used by keep-alive XOR |
| `besm6_uart_key.sv:86` | `UNUSEDSIGNAL`: `u_rx_busy` | benign observability leftover |
| `besm6_uart_key.sv:98-106` | `PINCONNECTEMPTY` on UART TX/status | benign; receive-only use |
| `besm6_ui_keys.sv:48-49` | `WIDTHTRUNC`/`WIDTHEXPAND` on `DEBOUNCE_LIMIT` | benign parameter arithmetic |
| `besm6_ps2_rx.sv:66` | `WIDTHTRUNC` on `FILT_LIMIT` | benign parameter arithmetic |
| `besm6_uart_key.sv:74` | `WIDTHTRUNC` on `BAUD_DIV` | benign; `DIV_INT` is compile-time and fits `DIV_W` |

No warning indicates a functional CDC/reset defect in normal operation; the only
CDC-primitive warning is the harmless `push_idx[4]` bit. `-Wno-fatal` was used
only to collect the full list; `%Error` was never produced. Icarus prints a
constant-select sensitivity limitation for the packed shift register — an Icarus
limitation, not an RTL error; the simulation verifies exact ordering.

### 3.3. Randomised stress simulation

Clocks: 33 MHz SoC (30.303 ns) and 25 MHz pixel (40 ns) — non-integer 1.32
ratio, random start phase; a later phase uses a slower **irregular** pixel clock
(~7.7 MHz with ±2 ns half-cycle jitter) and resets both domains before
switching; a final directed phase uses 5 MHz to align a one-source-clock toggle
between destination edges.

Checks: ordering/loss/duplication; no write when full; no read when empty;
toggle only with stable data; ack only after capture; count integrity; bundle
self-consistency/no torn mix; resets (joint, SoC-first, pixel-first, one-domain
idle).

Observed:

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

Findings:

1. **One-sided reset corrupts the character queue (out of contract).** Resetting
   only one domain while idle after an odd number of transfers clears that
   side's toggle/seen parity; on release the source sees a spurious ack and
   `wr_count_q` underflows from 0 to 31; SoC-only reset has the same underflow.
   This is **not reachable in the Tang integration** because `vid_rst_async`
   includes the SoC `rst` and the board drives both from one reset. It is a
   documented limitation of the primitive, not an integration bug; the test
   prints a marker, and a joint reset restores normal operation.
2. **Status bundle page-change/tick collision can lose one update.**
   `bundle_send = bundle_tick | page_changed` could be high for two consecutive
   SoC clocks, producing a one-clock toggle pulse that a slower destination
   misses. The stress test reproduces this deterministically at 5 MHz
   (`CDC_BUNDLE_B2B_PULSE_LOST`) and then shows a normally spaced send arrives
   intact. It is a lost update, not a torn bundle or metastability failure;
   it self-heals within 4096 SoC clocks (~124 µs at 33 MHz). **Fix applied in
   the caller:** `besm6_tang_video_ui.sv` gates `bundle_send` with an
   8-SoC-clock holdoff (`bundle_gap_q`); the bundle module is unchanged and
   still documents the "toggle stable for several destination clocks" contract.
   `tests/test_besm6_cdc.py::test_integration_reset_and_rate_limit` asserts the
   gating; the stress TB still demonstrates the raw-module failure.
3. **No tearing observed:** across 200 moving bundles every accepted bundle was
   complete and had actually been sent; the data bus is registered once and held
   until the next send.

Proven in simulation: under the joint-reset contract the character FIFO
preserves order with no loss/duplication for randomized bursts, backpressure and
the slow clock; writes while full are ignored without changing the queue; the
FIFO never reports a word when empty in tested scenarios; the source starts only
from idle with a queued word and holds it until ack; the destination acks only
on capture; joint-reset assertion and asymmetric release recover; with documented
spacing the bundle receiver accepts only complete, self-consistent bundles in
order.

Not proven: no formal CDC proof, no metastability injection/MTBF, no async
reset-removal proof, no synthesis/P&R/STA, no board claim. The 33/25 MHz ratio
and slow clock are simulation models, not measured board clocks. Icarus is not a
CDC sign-off tool; Verilator lint is structural only.

## 4. P&R flow and harness

Status: harness ready; tiny-design smoke measured on both Tang devices;
full-SoC P&R not run (no full-SoC JSON in the tree).

| File | Purpose |
|---|---|
| `fpga/tang60k/run_pnr.ps1` | GW5AT-60B smoke/full P&R harness |
| `fpga/tang138k/run_pnr.ps1` | GW5AST-138C smoke/full P&R harness |
| `fpga/common/pnr_smoke_counter.sv` | tiny counter with ports matching the real Dock CSTs |
| `tools/pnr_report.py` | nextpnr JSON+log → Markdown summary |
| `tests/test_pnr_harness.py` | existence/flag/parser tests; no heavy P&R |

Exact tool/device strings:

| Item | Tang 60K | Tang 138K |
|---|---|---|
| `nextpnr-himbaechel --device` | `GW5AT-LV60PG484AC1/I0` | `GW5AST-LV138PG484AC1/I0` |
| OSS chipdb | `chipdb-GW5AT-60B.bin` | `chipdb-GW5AST-138C.bin` |
| `gowin_pack -d` | `GW5AT-60B` | `GW5AST-138C` |
| real CST | `fpga/tang60k/tang60k_dock.cst` | `fpga/tang138k/tang138k_dock.cst` |
| SDC | `fpga/tang60k/tang60k.sdc` | `fpga/tang138k/tang138k.sdc` |
| full-SoC top | `besm6_tang60k_top` | `besm6_tang138k_top` |

Do **not** pass `--vopt family=GW5A` to this nextpnr build: it was measured to
write `packer.chipdb=GW5A` into the routed JSON, and `gowin_pack` then rejects
the netlist ("generated for chip GW5A, but chip … is specified"). Omitting
`--vopt family` lets nextpnr infer the exact device string. `gowin_pack` prints
Python warnings about Numpy/Msgspec/fastcrc; they are performance warnings, not
pack failures.

Smoke mode synthesises `fpga/common/pnr_smoke_counter.sv`, then packs/places/
routes and runs `gowin_pack`. It exercises the CST parser and chipdb but is
**not** a BESM-6 fit and not a board test.

**Measured 2026-12-05** (OSS CAD Suite, nextpnr-0.11.1-134-ge8cf7979, beta 0.8,
seed 1, `-Freq 50`):

| Device | LUT4 | DFF | BSRAM | ALU | IOB | BUFG | PLL | fmax | WNS | warnings/errors | bitstream |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 60K | 8 / 59 904 | 24 / 59 904 | 0 / 118 | 26 / 44 928 | 18 / 285 | 1 / 16 | 0 / 3 | 402.58 MHz | +17.52 ns | 0 / 0 | 17 307 358 B |
| 138K | 9 / 138 240 | 24 / 138 240 | 0 / 340 | 24 / 103 680 | 18 / 297 | 1 / 1 | n/a | 396.04 MHz | +17.47 ns | 0 / 0 | 34 690 078 B |

Full mode does **no synthesis**; it requires a JSON from `synth_gowin` for the
board top. Producer command (not run in this branch):

```powershell
# 60K
yosys -p "plugin -i slang; read_slang -I sv/rtl --top besm6_tang60k_top -f fpga/tang60k/besm6_tang60k.f; synth_gowin -family gw5a -top besm6_tang60k_top -json fpga/tang60k/logs/besm6_tang60k.json"
# 138K
yosys -p "plugin -i slang; read_slang -I sv/rtl --top besm6_tang138k_top -f fpga/tang138k/besm6_tang138k.f; synth_gowin -family gw5a -top besm6_tang138k_top -json fpga/tang138k/logs/besm6_tang138k.json"
```

Then `run_pnr.ps1 -Mode Full -Json <json> -Beta 0.5,0.8,1.0 -Seed 1 -Threads 8`.
Outputs under `fpga/tang{60k,138k}/logs/pnr-<mode>-<timestamp>/` (gitignored):
routed JSON, report JSON, P&R log, bitstream, `summary.md`, smoke synth log.

`tools/pnr_report.py` emits LUT4/DFF/BSRAM/ALU/IOB/DSP/BUFG/PLL as
`used/available (percent)`, worst-clock fmax/target,
`WNS = 1000/target − 1000/fmax` in ns, warning/error counts and seed/beta/
device. Reading rules:

- **`n/a`** means the bucket is absent from that report/device or no log was
  supplied; it does not mean zero.
- With several clocks the table shows the worst WNS; inspect every clock in the
  JSON before claiming closure.
- `--timing-allow-fail` makes nextpnr exit 0 even when timing fails. **Exit 0 is
  not timing closure**; negative WNS is the result.
- Warnings/errors are log-line counts, not a substitute for reading the log;
  hold/min violations may be informational lines and are noted in the footer.

Caveats: default heap placer can fail at high LUT occupancy (60K pipeline-core
OOC used 24 967 LUT4 = 41.7 % and needed `--placer-heap-beta 0.8`); 60K OOC
timing is 21.37 MHz with 175 hold/min violations, below 25/33 MHz; 138C OOC is
20.31 MHz with hold/timing warnings. Hold violations are real in the OOC
experiments and nextpnr's JSON has no hold summary — read the log. CST locations
are real but experimental for this OSS flow; UART RX revision, key polarity, SD
CD/WP tie-offs and bank VCCIO still need review. Default `-Freq` is 25 MHz
because the stub divides V22 by 2; for the 33 MHz PLL path change the SDC and
`-Freq`. Full-SoC capacity is not proven; the 60K is 32K-only with tight BSRAM.
No vendor EDA/DDR3/HDMI/board test. Run one full-SoC P&R at a time.

Validation record (2026-12-05, `feat/pnr-harness` worktree): 60K and 138K smoke
both exit 0 with bitstream and summary; `pytest tests/test_pnr_harness.py -q` →
**7 passed**; full mode without a JSON exits 127 and prints the producer command
(both board scripts). Not claimed: any full-SoC fit/fmax/bitstream, board test
or timing closure.

## 5. Verilator and hybrid

| Path | Status | `assem` speed | Purpose |
|---|---|---:|---|
| `verilator/` core harness (`besm6_core_pipe`, O1) | works | ~0.38 s (47.7×) | CPU/FPU/CPI |
| Full-RTL hierarchical (`/*verilator hier_block*/`, O0) | works | **332.8 s** vs Icarus 243.1 s | full-RTL equivalence |
| Hybrid C++ media (DPI) | works | **24.4 s** vs Icarus 220.3 s (~9.0×) | fast pre-screen |

Full-RTL hierarchical is **not faster than Icarus**: the O0 media function
dominates. It is an equivalence path, not regression acceleration. For speed use
hybrid; for media sign-off use Icarus with RTL `besm6_media`.

Full-RTL hierarchical: `besm6_machine_tb` builds under Verilator on Windows;
`besm6_media` stays RTL (nothing blackboxed). Changes that made it work:
`besm6_machine.sv` explicitly drives defaulted hosted-service inputs
(`profile_hosted_i=1`, `profile_we_i=0`, `profile_hosted_rst_i=1`,
`service_present_i={80{1'b1}}`, `service_present_we_i=0`,
`service_present_rst_i={80{1'b1}}`, `xc_supervisor_i=0`,
`xc_privileged_i=0`, `supervisor_ret_i=0`; unused `*77` MMIO `mmio_ready_i=1`,
`mmio_rdata_i=0`, `mmio_error_i=1`); `besm6_xc_wrapper.sv` drives
`media_probe_unit_i=6'd24`; `besm6_media.sv` has `/*verilator hier_block*/`;
`besm6_machine_tb.sv` hides media-internal probes behind
`ifndef BESM6_TB_NO_MEDIA_PROBES`. Icarus applied port defaults; Verilator ties
unconnected inputs to 0, selecting native dispatch and losing hosted `*64/*71`.

Build flags: `--cc --exe --main --timing --hierarchical -O0`,
`-DBESM6_SIM_PRELOAD -DBESM6_TB_NO_MEDIA_PROBES`,
`-CFLAGS -D_GLIBCXX_USE_CXX11_ABI=0`; media model `-O0 -j1`, top `-O0 -j4`,
link `-Wl,--stack,1073741824`.

| Stage | Wall | Peak RSS |
|---|---:|---:|
| Verilator generation | 14.4 s | 0.9 GB |
| Media C++ compile (`-O0`, j1) | 383.9 s | **14.2 GB** |
| Top build/link (`-O0`, j4) | 46.9 s | 1.9 GB |
| Total | ~7.5 min | 14.2 GB |

Generated C++: **142.16 MB / 122 files**; largest TU **129.73 MB**
(`Vbesm6_media_..._0.cpp`), one non-splittable function.

| Fixture | Verilator | Icarus | Comparison |
|---|---|---|---|
| `smoke.mem` | PASS, cycles=12 | PASS, cycles=13 | state exact; one-tick TB artifact |
| `hello.mem` | PASS, chars `2d 42 fe`, cycles=43 | PASS, cycles=44 | chars/state exact; −1 artifact |
| `assem.dub` | PASS | PASS vs C# | retired=880206, K=1002 H=0 A=09817bea0000 Y=0 R=06 C=1000 M14=0; 1302/1302 output SHA equal; 32768/32768 memory equal; cycles 3 737 456 vs 3 737 457 |

`assem`: Verilator **332.8 s** (3 737 456 cycles) vs Icarus **243.1 s** (~0.73×).
The O0 giant media function dominates.

Blocker history (flattened build): one root TU **287.6 MB** (media ~97 %);
`--output-split*` could not split one generated function. `-O1 -fgate` re-merged
the machine into **301 686 876 bytes** root TU (5.13 GB Verilator allocation) and
did not build. `hello` then gave `chars n=0`, `cycles=11` with exact
state/memory; the cause was unconnected defaulted inputs, not an RTL bug.
Experimental start-hold/reset edits were reverted; explicit connections are the
correct direction.

Caveats: full RTL, not hybrid; media is `besm6_media.sv`, not media sign-off; TB
media probes absent; one-cycle difference is Icarus/TB scheduling; Windows-only
build plumbing (`makewrap.c`), RTL portable; media `-O1` (~211 MB) not attempted
(likely beyond host memory); no fmax/synthesis.

Hybrid variant **D** (pipeline core + O2 via DPI) gave exact state, 32768/32768
memory and matching output SHA on `assem`; **24.4 s vs 220.3 s** with Icarus
(~9.0×); all **13/13** hosted `.dub` exact through `--hybrid-exe`, total
**1284.5 s vs 11 717.2 s** (~9.1×). Build ~54–73 s at ~2.0–2.1 GB peak; exe
3.97 MB. Golden variant A remains ~99 s on `assem`. Earlier `smoke` and `hello`
also passed (with a known one-tick TB artifact). Limits: not full-RTL media
sign-off; DPI shim is not cycle-accurate, so do not compare cycles/service
latency; hybrid is a fast pre-screen, not an Icarus replacement. Details in
[`hybrid-media-dpi.md`](hybrid-media-dpi.md).

### 5.1. Simulation screen gallery (Phase 13, planned)

The final integration phase (roadmap §5, Phase 13) will capture a labeled contact
sheet under `docs/images/sim/` from a full-machine simulation (SoC + video +
keyboard + SD image). Planned scenarios: MENU (list/details/paging, 194 entries),
LOADING, ERROR, АЦПУ-128 (one 128-column line), TERMINAL, DEBUG (octal exact
width, decimal `M0..M15`) and MEMORY dump, driven by F1–F4, arrows, PgUp/PgDn,
Home/End, Enter, Esc and R. Every image must be marked **"simulation render, not
a hardware capture"**, and the gallery stays a set of images plus this short
section — no new Markdown document. The gallery does not exist yet; this is an
acceptance target, not evidence already produced.

## 6. Multi-job runner (Phase 0)

`tools/run_jobs.py` is a host-side queue over the existing one-job simulator
paths. **This is sequential batch execution, not multiprogramming:** a job runs
to completion (or host timeout) before the next starts; no shared memory, no
PCB, no scheduler, no context switch, no timer preemption, no I/O overlap, no
native OS, no simultaneous execution. It proves job packaging, host-state
isolation and per-job reporting — not a dispatcher.

Phase 0 does:

1. resolve `.dub` jobs from paths, a directory, or a text/JSON manifest;
2. for each job in order: create a fresh work directory below `--out`; render
   `--sim-command` and start a fresh child process; enforce a hard per-job host
   timeout; capture stdout/stderr to separate files; parse `retired`/`cycles`/
   `CPI`; merge a simulator `summary.json`/`result.json` when present;
3. write `results.json` and `summary.md`.

Wall-clock is the sum of jobs (plus process startup), not the max.

| Phase | What runs | Switching | Isolation |
|---|---|---|---|
| **0 (this tool)** | host process per `.dub`, one at a time | process exit; no guest context switch | fresh process/work dir; no shared guest memory |
| 1 | RTL cooperative dispatcher, two tasks | voluntary SVC/yield | cooperative only; no preemption |
| 2 | RTL timer preemption and I/O interrupts | timer/IRQ context switch | per-task MMU/IRQ state only after CSR paths exist |
| 3 | native OS/dispatcher image | OS-defined | native media/MMU/privilege/boot still blocked |

A `.dub` is text; the hosted path turns it into a COSY job script on media drum
1 and boots the hosted MONSYS job flow. There is no single `.dub → vvp`
command: `tools/rtl_sim.py` preloads a `.mem` fixture and cannot parse `.dub`;
the hook is the C# load-time fixture export (`dub_regression.py` one job, or
`monsys_retire_compare.py --job`).

Default command (when `--sim-command` omitted) is `dub_regression.py` for one
job with `--instr-limit 20000000 --maxc 40000000 --sim-timeout <timeout>`; it
exports the C# fixture, runs `besm6_machine_tb` with `+EXPECT=3`, compares STOP,
state, 32K words and output, and writes `<workdir>/run/summary.json` which the
runner merges. `--sim-command` is deliberately generic; e.g. the hybrid exe can
be used through `dub_regression.py`.

Inputs: positional paths, repeatable `--jobs`, `--directory` (recursive
`*.dub`), `--manifest` (text one path per line with `#` comments and optional
`path<TAB>name`, or JSON list / `{"jobs":[...]}`). Duplicate resolved paths run
once; order is collection order (directory scans sorted).

Template placeholders: `{python}`, `{root}`, `{reference}`, `{csharp_cli}`,
`{dub}`/`{job}`, `{dub_rel}`, `{name}`, `{index}`, `{workdir}`, `{out}`,
`{timeout}`, `{instr_limit}`, `{max_cycles}`. The template is split before
substitution; a JSON array of tokens is safest on Windows.

Options: `--out`, `--timeout` (hard per-job; timeout is never PASS), `--dry-run`,
`--list`, `--sim-command`, `--sim-cwd`, `--env K=V`, `--instr-limit`,
`--max-cycles`, `--fail-fast`. Exit codes: `0` all PASS/DRY_RUN, `1` any
FAIL/ERROR, `2` usage/input, `3` at least one host TIMEOUT.

Artifacts: `results.json`, `summary.md`, `jobs/NNN-name/stdout.log`,
`stderr.log`, `command.txt`, `job-run.json` and simulator evidence.
`results.json` starts with schema `besm6-multijob-runner-v1`, `phase: 0`,
`mode: "sequential"`, `concurrency: 1`, `isMultiprogramming: false`.

Statuses: `PASS` (exit 0, no failure marker/evidence conflict), `FAIL` (nonzero
exit, simulator status other than PASS, or negative comparison marker),
`TIMEOUT` (host killed at `--timeout`), `ERROR` (command could not be
rendered/started or work dir not created), `DRY_RUN` (no process). A
simulator's own TIMEOUT is `FAIL` with `simStatus: "TIMEOUT"`, not a host
timeout. `CPI` is used if printed, else `cycles/retired`; C# model cycles and
RTL cycles are different quantities.

Tests: `tests/test_multijob_runner.py` uses a tiny fake simulator (no Icarus/
Verilator/C# bridge) — **8 tests, OK** — covering queue order, fresh work dir/
process, log separation, counter parsing + summary merge, host timeout,
failure/continue/`--fail-fast`, dry-run, directory/JSON discovery, external job
requiring `--sim-command`, unknown placeholder usage error.

Real C# smoke (two examples, `--instr-limit 900000`, `--timeout 120`,
`--sim-cwd C:\projects\besm6.net`): both PASS.

| Job | retired | model cycles | CPI (C# model) | wall |
|---|---:|---:|---:|---:|
| `assem` | 880206 | 1471155 | 1.671 | 0.756 s |
| `algol` | 787666 | 1360490 | 1.727 | 0.691 s |

This proves the runner's process/timeout/report path against a real simulator;
it is the C# model, not the RTL harness, not a dispatcher. The default hosted RTL
command was not run end-to-end in the Phase 0 worktree (needs `CSharpBridge` +
Icarus; minutes per job). No RTL result is claimed from Phase 0.

Verified: dry-run over two repository jobs; eight fake-simulator tests; two real
sequential C# CLI jobs. Estimate: wall-clock is the sum; memory is one process at
a time; default RTL cost is the existing `dub_regression.py` cost. Not claimed:
multiprogramming, native OS, PCB, context switch, scheduler, timer preemption,
I/O overlap, fairness, memory isolation, Phase 1–3 implementation, native MONSYS
boot, synthesis/P&R/timing/fmax/area; a simulator PASS is only what that
simulator reported.

## 7. RTL / export status

### 7.1. Three layers

Only the first is synthesizable RTL.

**Synthesizable hardware controllers:**

| Block | Role |
|---|---|
| CPU / core | pipeline phases, ALU/FPU, registers, extracode boundary |
| Pipeline CPU (experimental) | IF/ID/EX/MEM-WB, fetch redirect on extracode, operand store buffer; `-DBESM6_PIPE_CORE` |
| Bus / memory | arbiter fetch/data/service/refresh, 32K×48, posted store queue, forwarding |
| MMU | page map, protection/supervisor fault, ROM-window write fault |
| IRQ / supervisor | 8 level sources, mask/pending/vector/ack; profile, privilege, fault log |
| Boot ROM / copy | 21-word loader/table, reset `K=1032/H=0`, copy over service bus |
| DRAM controller | closed-row RAS/CAS, CBR refresh, CSR timing, CPU/DMA arbitration |
| UART / timer | 8N1 UART with CSR; 64-bit counter/compare/sticky IRQ |
| Peripheral bridge | single system-bus slave, MMIO windows, byte/half enables, error path |

Also synthesizable glue: `besm6_service_arbiter.sv`, `besm6_guest_mmio.sv`.
`besm6_xc_wrapper.sv` is synthesizable RTL but its service semantics are hosted.
These blocks are the provisional service-fabric ABI (`besm6_soc_complete_top`).

Pipeline CPU is not default: the golden path builds without the flag, pipeline
with `-DBESM6_PIPE_CORE`. On it: 80/80 canonical decoder codes, 30 pipeline
tests, `assem`/`b/hello` exact (CPI 2.916/3.025), full **13/13** real pipeline
`.dub` PASS exact (10 before retimed FPU, 3 Dhrystone after; aggregate CPI
2.776). This is a union of three runs, not one `summary.json`. Icarus wall-clock
on early `assem` is worse than golden (651.89 s vs 276.22 s) at better
architectural CPI; not remeasured after the retimed FPU.

**Functional / hosted models:**

| Model | Where | What it models | What it is not |
|---|---|---|---|
| Math / print / media | `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv` | `*50..*56`, `*64`, `*57/*70/*71`, line buffering, deferred finish, drum/disk transfers | not historical controllers or hardware peripherals; no tape electrical/timing |
| Media-memory sim | `sv/tb/besm6_media_mem_sim.sv` | external media backing store, image preload | testbench only, not RTL/hardware |
| DRAM timing model | `besm6_dram_ctrl.sv` + TB model | CSR tRCD/tRAS/tRP/tCAS, refresh interval, functional read | not JEDEC-complete, no ECC/electrical signoff; not silicon-measured |
| C# fixture bridge | `tools/CSharpBridge`, `tools/rtl_retire_compare.py`, fixtures | reference memory, typed retire trace, RTL comparison | host software, not RTL, not OS-boot proof |

Hosted models are useful oracles/diagnostic stands; their presence does not
prove hardware boot, timing or chip readiness. `besm6_media` keeps images in
external media memory and has a 3-slot E57 catalog; three slots is the current
boundary, not a full file service. The physIo clone is independent.

**Simulation-only constructs:**

- `$readmemh`/`$value$plusargs`/`$fopen`/`$fwrite`/`$display` in testbenches
  (`sv/tb/*_tb.sv`, `besm6_tb.sv`, `besm6_machine_tb.sv`, directed TB) — not RTL.
- `+MEM=`, `+TRACE=`, `+DEBUGCONT`, `+SCEN=` and similar plusargs — testbench
  parameters, not CPU modes.
- Media preload guard: in `besm6_media.sv` plusargs `DISK_UNIT=`/`MAP_DRUM=` only
  inside `` `ifdef BESM6_SIM_PRELOAD ``. The synthesizable path has no arrays,
  `initial`, `$readmemh` or file I/O; preload images live in
  `besm6_media_mem_sim.sv`.

Rules: `sv/rtl/` has no simulation system tasks and no `initial` (except an
explicitly guarded configuration that does not affect synthesis); the synthesis
source list excludes `sv/tb/` and the media-memory sim; a hosted model must not
be presented as a synthesizable controller, and simulation-only preload is not
hardware boot.

External boundaries: native MONSYS OS boot is officially **out of scope**
(2026-12-01); FPGA/board are also excluded; there is no physical tape controller
(`besm6_media` is a dense model). Synthesis/STA/fmax/area were not run; coverage
closure is not claimed. Historical hosted runs (`NUMBER=1` 7 001 021 retired;
MONSYS job 880 206 retire boundaries; BEMSH 1 043 000 retired) prove functional
semantics on the stand, not native OS boot.

### 7.2. Source list and phase contract

CPU source list: `archive/synth/cpu/besm6_cpu.f`; full top:
`synth/complete/besm6_complete.f`.

- **CPU/core:** `besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_alu.sv`,
  `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_memory_if.sv`,
  `besm6_control.sv`, `besm6_core.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`,
  `besm6_cpu_top.sv`.
- **Pipeline:** `besm6_core_pipe.sv`, `besm6_cpu_top_pipe.sv`,
  `besm6_pipe_hazard.sv`, `besm6_pipe_if.sv`, `besm6_pipe_mem_if.sv`.
- **Hosted:** `besm6_math.sv`, `besm6_print.sv`, `besm6_media.sv`,
  `besm6_xc_wrapper.sv`, `besm6_machine.sv`.
- **SoC:** `besm6_bus.sv`, `besm6_mem_controller.sv`, `besm6_mmu.sv`,
  `besm6_irq_ctrl.sv`, `besm6_supervisor.sv`, `besm6_dram_ctrl.sv`,
  `besm6_uart.sv`, `besm6_timer.sv`, `besm6_boot_rom.sv`,
  `besm6_periph_bridge.sv`, `besm6_service_arbiter.sv`,
  `besm6_guest_mmio.sv`, `besm6_boot_copy.sv`, `besm6_soc_top.sv`,
  `besm6_soc_complete_top.sv`.

`besm6_soc_top` is the first slice (`besm6_cpu_top → besm6_bus →
besm6_mem_controller → SRAM` + boot ROM read-overlay); MMU, IRQ, DRAM,
UART/timer, bridge and hosted tiles are not in it; `besm6_periph_bridge` and the
new SoC blocks are not in `besm6_rtl.f`. `besm6_soc_complete_top` unifies CPU,
MMU path, hosted services, IRQ and peripherals — the official synthesis-
readiness top.

CPU phase contract:

1. RPK/IDLE — half-word fetch and decode.
2. PVR — capture W and advance K/H.
3. SPOP — operand address, `req`, wait for `ready`.
4. IZOP — ALU/FPU, store, extracode.
5. RETIRE — publish A/Y/R/C/M, branch, `retired`.

C-active (historical ApplyC) applies to the address field before effective
address/branch. A left extracode after RETIRE skips the right half (`K+1, H=0`).
Address 0 reads as zero; a store there is ignored.

### 7.3. Export/elaboration

Yosys + Slang plugin is the standard path. The native Yosys frontend fails on
`import` in `sv/rtl/besm6_decoder.sv:59`; that is a frontend limitation, not
proof that mapping is impossible. Slang bypasses it.

```powershell
# CPU-only: -f archive/synth/cpu/besm6_cpu.f --top besm6_core
# Full top: -f synth/complete/besm6_complete.f --top besm6_soc_complete_top
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 16000 --single-unit -f <source-list>; hierarchy -check -top <top>; proc; opt -full; memory_map; opt; techmap; opt; check; stat; write_verilog -noexpr -noattr <out>.v"
```

CPU-only passes; the full top on the current tree fails before writing a netlist
(§7.5). `read_slang` flattens the SoC, so hosted services cannot be blackboxed
after elaboration. A bounded full-SoC path uses `sv2v` (keeps hierarchy), then
native Yosys + `blackbox`:

```powershell
$files = Get-Content synth/complete/besm6_complete.f |
  ForEach-Object { $_.Trim() } |
  Where-Object { $_ -match '^sv/.*\.sv$' }
sv2v -I sv/rtl @files > all_sv2v.v

yosys -Q -l generic_bb_sv2v.log -p `
  "read_verilog -sv all_sv2v.v; hierarchy -check -top besm6_soc_complete_top; blackbox besm6_math; blackbox besm6_print; blackbox besm6_media; proc; opt -full; memory_map; opt; techmap; opt; check; stat -hierarchy; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_bb_sv2v.v"
```

The generic netlist reads back with `share/yosys/simcells.v` + blackbox stubs
(0 problems). This is structural readback, not standalone Verilog for OpenSTA:
it contains `$_AND_`, `$_MUX_`, `$_DFF_*` and other internal cells. A mapped flow
needs `abc -liberty` (or vendor mapper) and real Liberty; Liberty is absent.

Functional check: current full suite on `41b89c8` — **348 ran, 346 OK, 2
skipped, 0 failures/errors** (both skips are opt-in long pipeline `.dub`); HEAD
`0fbdab3` — 80 tests OK, 2 skipped. Directed: bus 119, DRAM 60, boot ROM 271,
UART/timer 24, bridge 78, MMU 40, IRQ/supervisor 18, first SoC top 5.
Retire trace (`+TRACE=1`) and memory (`+DUMPMEM=...`) are compared with C# via
`tools/rtl_retire_compare.py`; 500 000/1 000 000-instruction slices matched
registers and 32768 words. The historical `NUMBER=1` STOP (7 001 021 retired,
`K=0o430`) used `+DEBUGCONT` — a TB plusarg, not RTL and not native boot; the
7M run without it is in §2.4. `*67` watchpoints are covered by unit tests.

### 7.4. Lint and structural checks

| Check | Status |
|---|---|
| Full-top Slang structural check | **PASS** on audit snapshot: 0 errors, **1 warning, 0 problems** |
| CPU-only Slang | **0 warnings / 0 problems** |
| Verilator full-top lint, current tree | **0 warnings**, 0 `%Error` (`c577dcf`, media width cleanup) |
| Native Yosys frontend | **FAIL**: `import` at `sv/rtl/besm6_decoder.sv:59` |
| OpenSTA (`sta`) | **MISSING** |
| Timing Liberty | **MISSING** |
| Mapped gate-level netlist | **MISSING** |
| Non-placeholder target SDC | **MISSING** (only the old placeholder) |
| STA actually run | **No** |
| Timing/area/fmax claim | **None** |

```powershell
pwsh -NoProfile -File synth/complete/run_slang_check.ps1
pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1
```

`run_slang_check.ps1` exits 0 (`Build succeeded: 0 errors, 1 warning`),
`check -assert` 0 problems; `run_verilator_lint.ps1` exits 0, current tree 0
warnings; `run_yosys.ps1` exits 1 on the native frontend. The only full-top Slang
warning is:

```text
sv\rtl\besm6_media.sv:1121: Warning: asynchronous load value missing for variable
  '\u_xc.u_media.p_attach.i'
```

Historical 180/204 Verilator warnings are snapshots (`a81ba8f`/before cleanup),
**not** current status. Current lint is not coverage or timing closure. Slang
`check -assert` is word-level structural evidence, not proof of timing,
reset-domain correctness or synthesizability.

### 7.5. Generic synthesis numbers

All are **generic Yosys cells**, not LUT, µm², gates or fmax. CMOS-proxy
(`stat -tech cmos`) is a built-in Yosys estimate, not library area. No mapped
netlist or STA.

| Object | Cells | FF | Conditions |
|---|---:|---:|---|
| CPU `besm6_core` | **180 831** | **1 238** | Yosys + Slang, CPU-only, lean generic; readback clean |
| SoC `besm6_soc_complete_top` | **218 153** | **5 640** | sv2v + native Yosys, math/print/media black-boxed; 218 150 generic + 3 black-box |
| Pipeline `besm6_core_pipe` (retimed FPU) | **106 915** | **2 986** | current pipeline, generic pre-ABC |
| Pipeline M4a (history) | 190 925 | 2 351 | before retimed FPU |

M4a → retimed FPU: **−84 010 cells / +635 FF** — long DIV/PACK loops stopped
being combinational; FSM/result state was added. This is a generic pre-ABC
delta, not area. E64 finish (microcode) was **NO-GO**: +31.7 % cells, +59.1 % FF;
the track stopped.

New pre-ABC9 AIG data point: `besm6_core` CPU-only mapping before ABC9 is
**308 176 AIG AND gates**. ABC9 did not finish in ~3 hours, so there is no
technology mapping. This is **not** mapped LUT/fmax or area: 308 176 is AIG
(AND nodes) before ABC9, not LUT count, delay or slack. A rough post-LUT6
estimate is **~50–80k LUT6**; it is an **estimate**, not a measurement, and must
not enter area/fmax/timing claims without `abc -liberty` + STA.

Full-SoC generic flow limits:

| Flow | Result |
|---|---|
| Yosys + Slang, CPU-only (`besm6_core`), lean | **PASS** (generic cells, readback clean) |
| Yosys + Slang, full SoC, `synth -noabc` | **FAIL** — `0xC00000FD` stack overflow in SAT `share` after ~2 h 50 min |
| Yosys + Slang, full SoC, lean | **FAIL** — exit 3 inside `techmap` (192-bit math lowering) |
| Same with 64 MiB-stack Yosys | **FAIL** — identical exit 3, so not stack depth |
| sv2v → native Yosys, full SoC, hosted black-boxed | **PASS** (generic cells, readback clean) |

A full-SoC netlist was obtained only through the bounded black-box path
(`besm6_math`/`besm6_print`/`besm6_media` logic **not synthesised**). This is a
first gate, not full-design closure. Warnings: 17 (memory inferred as registers,
two non-constant async resets); `sv2v` — 48-bit literal truncation in
`besm6_core.sv:926`. Not fixed.

### 7.6. Mapped synthesis / STA gate

```powershell
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict
# exit 127: first mapped-netlist gate is not ready
```

The first real work item is external to RTL: choose a target, obtain matching
Liberty and a working OpenSTA, fill
`synth/complete/targets/<target>.json`. Until these exist, any timing attempt
stops at `RESULT: BLOCKED`.

`run_sta.ps1` refuses to run until all inputs are present and valid:

1. **Completed target manifest** — `targetName`, `kind` (`asic`/`fpga`),
   `top`/`netlist.topModule`, technology (libraryId, corner, Liberty files;
   voltage/temp for ASIC or device/package/speedGrade for FPGA), netlist
   (path, producer, version, `mapped=true`), constraints (SDC, clock/reset/I/O,
   false paths), `blackBoxPolicy`, `memoryPolicy`, optional `tool.opensta`.
   The example contains nulls and gives `RESULT: BLOCKED` with missing fields.
2. **Real Liberty** matching the netlist cells and containing `library (...)`;
   generic Yosys cells (`$_AND_`, `$_DFF_`, `$_MUX_`, `$_NOT_`, `$_OR_`,
   `$_XOR_`) are rejected; a `.lib` that does not match the netlist is not a
   usable input.
3. **Mapped gate-level netlist** declaring `module besm6_soc_complete_top` (or
   manifest `top`), produced by real mapping (`yosys` + `abc -liberty`, Vivado,
   Quartus, …), with no `$_*` cells and linking with Liberty, including black
   boxes. No such file exists.
4. **Target SDC** from
   `pwsh -NoProfile -File synth/complete/New-TargetSdc.ps1 -TargetSpec ...`.
   Real values required; `run_sta.ps1` rejects `PLACEHOLDER`, `TODO`, `TBD`,
   `@TOKEN@`. The old `besm6_complete.sdc` (100 MHz, 0.25 ns uncertainty, 2 ns
   I/O) is a placeholder. A uniform I/O budget is not a signoff set.
5. **OpenSTA** — a working `sta`. Not in the Windows OSS CAD Suite; no WSL/
   Docker fallback. Installing/building it is a separate prerequisite.
6. **Black-box policy** for hosted math/print/media (`u_xc.u_math`,
   `u_xc.u_print`, `u_xc.u_media`): `synthesize-all` (the only mode that can
   support a claim that hosted logic was timed), `hosted-services` (black-box
   the three; the report excludes those paths and must say so),
   `explicit-module-list` (each box + justification). Black-boxing does not
   remove the need to link the rest with Liberty; it is not full-design closure.
7. **Memory mapping policy** — main SRAM top-level `sram_*`
   (`external-top-ports`); media image `media_mem_*`
   (`external-top-ports`); boot ROM constant `localparam`/`case`, no
   `$readmemh`/`initial`; scratch arrays — math buffers (64 B × 3), print line
   buffer (128 B), memory-controller queue, MMU tables
   (`inferred-distributed-ram`, `inferred-block-ram`/`technology-macro`). Block
   RAM/macro needs a model and wrapper in gate inputs. The current top leaves
   large SRAM and media image outside RTL, so no external SRAM macro is needed
   for the first gate.

`run_sta.ps1` exit codes: `0` STA completed and report has slack values; `3`
OpenSTA exited 0 but no slack report; `127` blocked in preflight (missing/invalid
input); other — OpenSTA failed, see log. Exit 0 means "report produced", **not**
"timing closed". Legacy `run_opensta.ps1` is diagnostic only: it checks four
files but does not require a target manifest, does not reject placeholder SDC
and does not require a mapped (non-`$_*`) netlist; it is not a readiness gate.

Tool audit: portable tools live in user TEMP, no system-wide changes.
`audit_synth_tools.ps1` sets `YOSYSHQ_ROOT`, `VERILATOR_ROOT` and suite
`bin`/`lib` for its process only.

**Available:** Yosys `0.71+140` (git `0aea618d4`), Yosys Slang plugin and Slang
standalone `12.1.0+42710c788`, Verilator `5.055 devel`
(`v5.054-449-g0697660a6`), sv2v `0.0.13`, Icarus `12.0 (devel)` (project
baseline) and `14.0 (devel)` (suite), SBY `v0.71-7-gb21f778`, nextpnr-ice40
`0.11.1-134-ge8cf7979`, ABC `1.01` (2026-11-28).

**MISSING:** OpenSTA (not in Windows OSS CAD Suite 20261130), Liberty (no
`.lib`/`.liberty` in `synth/`, `hardware/chips/`, `hardware/chip_specs/`, suite
`share/`), mapped netlist (none under `synth/`), Vivado, Quartus, WSL/Docker.
Suite: `oss-cad-suite-windows-x64-20261130.tgz`.

Order of work: clean snapshot → choose library and obtain Liberty/OpenSTA →
fill manifest and generate SDC → mapped netlist (`abc -liberty` or vendor) →
black-box/memory policy → run gate and triage link/clock/reset → fix RTL →
CDC/RDC, multi-corner, back-annotation, hardware signoff. Roughly 4–20+ working
days to the first STA report; signoff is a separate stage. The short path is an
ASIC-style open-source flow (Yosys + OpenSTA + matching open-cell Liberty),
because Vivado/Quartus/OpenSTA are not installed. FPGA flow still needs a real
timing model; a vendor P&R report is a different claim.

Explicit non-claims: no mapped synthesis/technology mapping/area/µm²/fmax —
218 153-cell SoC, 180 831/1 238 CPU and 308 176 AIG AND gates before ABC9 are
not mapped results; ~50–80K LUT6 is only an estimate. OpenSTA never ran,
`timingStatus=unknown`. Slang `check -assert` is word-level structural evidence.
Verilator 0 warnings is lint, not coverage/timing. The native Yosys failure is a
frontend limitation. Native MONSYS OS boot, FPGA/board bring-up and a physical
tape controller are excluded; this is not hardware boot/silicon signoff.

### 7.7. KR1554 qualification state

Status: **`provisional-secondary`**. `timingStatus="unknown"`,
`hardwareOsBootProven=false`. Secondary/user-supplied data is separated from
anything requiring a primary artifact; secondary delays are **not** timing
closure and are not transferred into the netlist.

Known with "secondary/user-supplied": KR1554 series — CMOS, 2–6 V supply;
3.3 V ±0.3 V and 5 V ±10 %; −45..+85 °C; static current ≤4 µA (simple) /
≤8 µA (MSI); output drive ≥24 mA at 4.5 V/3.86 V and ≥12 mA at 3 V/2.56 V;
DIP 14/16/20; V+ on the highest pin, GND on the pin equal to half the highest.
Sources: user data, lib.qrz.ru, riostat.ru. KR1554LA3 — 4× 2-input NAND,
package 201.14-1, TU `АДБК.431200.005-01ТУ`; secondary 74AC00 analogue. From the
Bitran-hosted PDF only pin classes are known: inputs 1,2,4,5,9,10,12,13; outputs
3,6,8,11; GND 7; V+ 14. Gate signal names are unreliable and **not asserted**.
Conditional values: `VIL ≤ 1.65 V`, `VIH ≥ 3.85 V` at `Cn=50 pF, Up=5.5 V`;
`VOL ≤ 0.32 V`, `VOH ≥ 4.86 V` at `Iout=−24 mA` **as printed** (polarity needs
the original scan); `Ipot ≤ 4 µA` at 5.5 V; `Cin=4.5 pF`; `Cn ≤ 500 pF`.
Bitran delays: ≤6.5 ns turn-on, ≤8 ns turn-off at `Cn=50 pF, Up=4.5 V`.
texnic.ru gives 8.5 ns without conditions; the conflict is not merged. No number
is connected to the netlist.

Candidate types (notes, not pinout): KR1554TL2 (74AC14, 6 Schmitt inverters;
2102.14-1; TU `АДБК.431200.005ТУ`); KR1554KP2 (74AC153; 402.16-32 or 5119.16-А;
TU `АЕЯР.431200.182-11ТУ`); KR1554IR40 (74AC533, 20 pins; TU
`АЕЯР.431200.182-14ТУ`; fmax 60 MHz, secondary); KR1554IR41 (74AC534, 20 pins;
same TU; fmax 100 MHz, secondary). Exact pinout not found; missing pin numbers
are not invented.

Open primary artifacts: manufacturer passport/TU scan with exact pinout and
polarities; `tPLH/tPHL` min/typ/max at 3.3 V and 5 V; fan-out/load and
capacitive limits; power/current vs temperature; package and order codes;
assembly/qualification data. Board-level checklist: DRAM RAS/CAS AC times;
refresh/arbitration; bus buffers/direction/load; clocking/reset/power sequence;
full-netlist timing closure with passport delays (secondary 6.5/8/8.5 ns not
accepted).

Readiness recount: old **38.4 %**, new **38.4 %**, date 29.11.2026. Evidence:
only a secondary-data tracker was created; no primary TU/passport, gate-level
boot, electrical measurement or timing closure. `verified` is not raised,
`hardwareOsBootProven=false`, `timingStatus="unknown"`.

## 8. Non-claims

- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
- No mapped netlist, STA, timing/area closure, CDC/RDC signoff, fmax or power;
  generic cells are not LUT/µm²/silicon area.
- No coverage closure: 36 formal tasks are safety proofs; 8 FAIL are expected
  negative controls; the direct monolithic memory-queue PDR remains UNKNOWN.
- Hosted math/print/media are not historical hardware controllers; guest
  MMIO/DMA ABI is provisional.
- Full native MONSYS OS boot, FPGA/board, pinout, BOM, PCB, electrical
  qualification and certification are out of the current scope.
- E64 microcode finish is stopped and not in the remaining effort; old
  180/184/204/206 lint counts and old readiness percentages are historical.
- Hybrid Verilator is a fast pre-screen, not cycle-accurate and not media
  signoff; full-RTL hierarchical is an equivalence path, not acceleration.

## Sources merged

- `docs/regression.md` — `.dub` gate, runner, Dhrystone/BEMSH/MONSYS, DMIPS.
- `docs/cdc-verification.md` — Tang video/UI CDC policy, lint, stress results.
- `docs/pnr-flow.md` — Tang OSS P&R harness, device strings, smoke measurements.
- `docs/verilator.md` — full-RTL hierarchical Verilator and blocker history.
- `docs/multijob-runner.md` — Phase 0 sequential batch runner.
- `docs/rtl-status.md` — RTL/hosted/simulation layers, export, lint, generic
  synthesis, mapped/STA gate, KR1554 qualification.

`docs/status.md` remains the living snapshot and is intentionally **not** merged
here.
