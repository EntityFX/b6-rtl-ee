# 138K full machine: buildable media and real print

**Date: 2026-12-05. Branch: `feat/138k-full` (base `4c2030c`).** This document
records the refactors, module measurements, wrapper configuration and remaining
work for the **full 138K machine**: `MEM_PROFILE=1` (64K main), `SD_MENU=1`,
the pipelined core, the full hosted services (`besm6_print` with the real
formatter, `besm6_media`, and the default real `besm6_math`) and selectable
text video.  No full 138C place-and-route, bitstream, fmax or board result was
produced; those remain the central build's job.

## 1. Bottom line

- **Media is now small enough for the 138K.** `besm6_media` went from
  **66,943 LUT1-4 + 18,979 ALU** to **21,792 LUT1-4 + 2,183 ALU**
  (abc, both runs measured the same way).  Wall time fell from 1,055 s to
  71 s and peak RAM from 5.6 GB to 271 MB.
- **Full print now synthesizes.** The full `besm6_print` (formats 3/11 real
  included) maps to **9,662 LUT1-4 + 1,388 ALU** in 46 s / 253 MB.  The old
  192-bit combinational formatter exhausted ~16.5 GB and was killed before
  ABC.  The SoC-facing print-only wrapper maps to **10,524 LUT1-4**.
- **The 138K BSRAM budget is comfortable.** 64K main is 192 BSRAM, the SD page
  cache is 3, and full text video is 9 (compact 5): **204 / 340** full,
  **200 / 340** compact.  The LUT budget is 138,240 LUT4; the two service
  blocks are 21,792 and 10,524 mapped *Yosys* cells (not packed LUT4), so this
  is a scenario, not a fit.
- **Recommended build:** the new `besm6_tang138k_full_top` wrapper with **no**
  service defines (full math/print/media), `MEM_PROFILE=1`, `SD_MENU=1`,
  `VIDEO_ENABLE=1`, `PLL_IMPL=0`, `DRUM_ON_SD=1`.  See section 7.
- **Remaining blockers:** full-SoC synthesis has not completed, and 138C
  P&R/fmax/bitstream have not been run; module areas are not additive;
  `besm6_math` was not remeasured here; the end-to-end `.dub` runs still need
  the C# bridge.  See section 6.

## 2. Media: what was wrong and what changed

`besm6_media` has a 32-entry per-unit mount table (units 24..55) and an
index-by-volume-id bitmap (`unit_indexed_q`).  Release and mount updates need
an "oldest remaining unit with the same 48-bit volume id" search.  The original
code called `release_indexed_mask()` / `mount_indexed_mask()` **inside the
32-way unit-update for-loops**, and `release_indexed_mask()` itself called
`oldest_match_index()` once per released bit.  At elaboration this produced up
to 32 copies of a function that already contained a 32-entry scan, i.e. ~1,024
inlined 48-bit id comparators and 8-bit sequence comparators.  That is the
66.9k-LUT / 19k-ALU block the earlier document measured.

The refactor keeps the semantics and changes the structure:

1. **Hoist the indexed-mask call out of the 32-way loops.**  The loops only
   select the one matching unit; the mask is computed once from the
   already-decoded unit index.
2. **One shared `indexed_update()`** serves all four attach/detach sites: host
   config attach, host config detach, E57 ASSIGN, and E70 lazy mount.  These
   are mutually exclusive in `p_attach`, so one 32-entry scan is enough.
3. **Sequential release engine.**  The generic RELEASE bitmask (the one path
   that can release several indexed units at once) now walks the
   released+indexed set one bit per cycle through a single shared
   `oldest_match_index()` scan.  The service waits in `ST_E57_REIDX` and
   commits in `ST_E57_REL`.  Cost: at most 32 extra cycles per RELEASE; no
   numerical or unit-table semantics change.
4. **One-pass `find_unit()`.**  The old two-pass (indexed first, any fallback)
   search is now one pass with both classes; the indexed class still wins.

The per-unit registers, the attachment notifications, the private-image copy,
the file catalog path and the media memory protocol are unchanged.

### 2.1 Measured media area

Same harness (`synth/experimental/flow_opt.ps1`), same mapper (`abc -lut 4`),
same Gowin coarse prefix.  Counts are Yosys mapped cells, not packed LUT4.

| `besm6_media` | LUT1-4 | LUT4 | ALU | DFF | Wall | Peak RAM |
|---|---:|---:|---:|---:|---:|---:|
| before | **66,943** | 31,889 | **18,979** | 3,238 | 1,055.1 s | 5,640.9 MB |
| after  | **21,792** | 14,765 | **2,183** | 3,310 | 70.8 s | 270.7 MB |
| change | **-67.4 %** | -53.7 % | **-88.5 %** | +2.2 % | **14.9x faster** | **20.8x less** |

Pre-map population fell from 106,415 cells (79,962 `$mux`, 5,007 `$lt`) to
7,799 cells (4,469 `$mux`, 175 `$lt`).  The extra 72 DFF are the release
engine (`reidx_*`, shared scan registers), not new table storage.

An intermediate measurement with only the hoisting (before the sequential
release and the shared `indexed_update`) mapped to 28,502 LUT1-4.  That is
useful as a breakdown: the loop hoisting alone is not enough because the
single generic release still inlines 32 scans; the sequential engine is the
step that removes the remaining bulk.

## 3. Print: the real formatter is now sequential

The old formatter computed the whole decimal real conversion in one
combinational `always_comb`: a 192-bit `pow10_192` chain, a 192x192 multiply
or a 192-bit divide/modulo in `dec_scale`, and a 20-step 192-bit `% 10` digit
loop.  The Gowin `techmap`/`arith_map` stage expanded this before ABC and
exhausted memory.  Removing it (`BESM6_PRINT_NO_REAL`) made the block
synthesizable but formats 3/11 trapped.

The new implementation keeps the **exact** algorithm and result but walks it
over cycles with a narrow, shared datapath:

1. find the decimal exponent `de` in [-20,19] by comparing against the same
   rounded `P20*10^i` chain (now a 160-bit register and a 160-bit
   multiply-by-10);
2. for `k = digits-5-de >= 0`, multiply the 160-bit mantissa by 10 `k` times,
   take the rounded `p/2^96` quotient;
3. for `k < 0`, divide by `10^-k` in the decimal domain: `v>>96` with the low
   `-k` decimal digits dropped, rounding up when the first dropped digit is
   >= 5 (10^m is even, so the discarded binary fraction cannot change a
   half-up decision);
4. convert the <=64-bit result to BCD with one shared double-dabble unit;
5. apply the "drop one digit and bump the exponent" correction and emit the
   BCD digits directly.

There is no 192-bit multiplier, divider or modulo left.  The only wide
operators are a 160-bit multiply-by-10 (shift+add), a 160-bit compare, a
64-bit double-dabble BCD converter and small decimal increment/mux logic.
`pow10_192`/`dec_scale` remain in the source for the legacy testbench
reference (`dut.pow10_192`) but are not instantiated in the real path.
`BESM6_PRINT_NO_REAL` still removes the whole engine and traps formats 3/11;
the default build is unchanged.

### 3.1 Measured print area

| Scope | Mapper | Result | LUT1-4 | LUT4 | ALU | DFF | MUX2 | Wall | Peak RAM |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `besm6_print` full | abc9 | **OK** | **9,662** | 5,151 | 1,388 | 2,005 | 1,323 | 45.8 s | 252.5 MB |
| `besm6_print` full | abc9 (old) | **OOM** | - | - | - | - | - | 87 s | 16,499.9 MB |
| `besm6_print` no-real | abc9 | OK | 7,930 | 4,416 | 395 | 1,570 | 1,337 | 23.5 s | 150.6 MB |
| `besm6_print_wrapper_ooc` full | abc9 | **OK** | **10,524** | 5,602 | 1,454 | 2,156 | 1,414 | 46.5 s | 282.8 MB |
| `besm6_print_wrapper_ooc` no-real | abc9 | OK | 8,682 | 4,855 | 451 | 1,721 | 1,397 | 25.7 s | 196.7 MB |

The real engine costs about 1.7k LUT1-4 and 435 DFF over the no-real subset.
The wrapper adds ~860 LUT1-4 of dispatcher/FSM glue.

### 3.2 Bit-exact proof

- The committed `sv/tb/tb_besm6_print.sv` passes (`TB_BESM6_PRINT PASS
  checks=265`), including all seven real vectors at digits=10.
- An additional 255-case sweep was run against the pre-refactor
  `besm6_print.sv`: digits 4..20 on the seven vectors plus zero,
  `0x010000000000`, `0xff0000000000`, max/min exponent and random mantissas.
  The emitted byte streams are **identical**.
- A Python model of the same algorithm matches the old RTL on 200,000 random
  48-bit words and an exponent/mantissa boundary sweep.

## 4. The 138K wrapper

[`fpga/tang138k/besm6_tang138k_full_top.sv`](../fpga/tang138k/besm6_tang138k_full_top.sv)
is a thin board wrapper around `besm6_tang138k_top` with:

| Parameter | Value |
|---|---|
| `MEM_PROFILE` | `1` (65,536 x 48 in BSRAM) |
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

Exposed Dock ports: 50 MHz clock, active-low reset key, UART RX/TX, SD
SPI (CLK/MOSI/MISO/CS), three keys, PS/2, 8 LEDs, VGA
(`pclk/hsync/vsync/de/rgb/page_sel`) and the TMDS/HPD bundle.  The shared
top's DDR3, external-SRAM and MMU-CSR observability ports are deliberately
left unconnected because `MEM_PROFILE=1` never selects them.

### 4.1 BSRAM confirmation

| Store | Words x bits | BSRAM |
|---|---|---:|
| 64K main (`besm6_mem_bsram`, 65,536 x 48) | 3,145,728 bit | **192** |
| SD page cache (`besm6_media_sd_store`, 1,024 x 48) | 49,152 bit | **3** |
| Text video, full (`fb` + two 24-bit text pages) | - | **9** |
| Text video, compact (two-page history) | - | **5** |
| **Total, full video** | | **204 / 340** |
| **Total, compact video** | | **200 / 340** |

The 64K main store is 192 x 9-bit-wide 1K blocks (3 blocks per 1K words x 64).
The SD page cache is 3.  The text-video memories map to 9 BSRAM in full mode
and 5 in compact mode; earlier documents used a conservative 11 for full
video, but the actual `memory_libmap` result is 9 (the difference is the
mapping shape of the 80x30x16 framebuffer plus the two 80x28x24 history
pages).  Either way the total is well below 340.  The per-module counts are
confirmed with
`memory_libmap -lib +/gowin/lutrams.txt -lib +/gowin/brams.txt`; the exact
script is [`synth/experimental/bsram_budget.ys`](../synth/experimental/bsram_budget.ys).

## 5. Wrapper-level measurements

| Scope | Mapper | LUT1-4 | LUT4 | ALU | DFF | MUX2 | BSRAM | Wall | Peak RAM |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `besm6_media_wrapper_ooc` (media-only) | abc9 | **26,090** | 15,864 | 1,720 | 3,358 | 8,367 | 0 | 119.9 s | 472.3 MB |
| `besm6_print_wrapper_ooc` (print-only) | abc9 | **10,524** | 5,602 | 1,454 | 2,156 | 1,414 | 0 | 46.5 s | 282.8 MB |

The OOC wrappers contain the real dispatcher + wrapper FSM and one service;
they are not board tops and their cells do not simply add (the shared
dispatcher and bus glue are counted twice if added).

The harness also has a `-Block full` target for the complete
`besm6_tang138k_full_top`.  On this shared host that run reached 11.2 GB and
905 s and was still in the Yosys optimisation prefix (flatten/opt), so it was
stopped without a mapped netlist.  This is the measured evidence that the
**full-SoC synthesis** is the next heavy job, not a claim that it cannot fit:
the board top elaborates under Icarus (`run_checks.ps1`) and its BSRAM charges
are confirmed per module in section 4.1.  The central build owns the full
synth/P&R.

## 6. What synthesizes and what does not

**Synthesizes cleanly at module/wrapper level (measured above):**

- `besm6_media` with the full unit/file/disk model (21,792 LUT1-4).
- `besm6_print` with the real formatter (9,662 LUT1-4); formats 3/11 now
  produce real output instead of trapping.
- The print-only and media-only SoC-facing wrappers.
- The 138K board wrapper elaborates under Icarus for full and compact video
  (`run_checks.ps1` targets `icarus-138k-full` and
  `icarus-138k-full-novideo`).

**Not yet proven (the remaining blockers):**

1. **Full-SoC synthesis and 138C P&R.**  This task deliberately did not run
   the full board top through P&R (host RAM is shared and the central build
   owns that run).  A `-Block full` synthesis attempt reached 11.2 GB / 905 s
   in the optimisation prefix and was stopped before mapping; the full-SoC
   synth is the next heavy job.  No packed LUT4, fmax, WNS or bitstream claim
   follows.
2. **Module counts are not additive.**  The Yosys mapped counts above use
   different wrappers and do not include the core, MMU, video, SD loader or
   math.  The full default build includes `besm6_math`; its area was not
   remeasured here.  If the central build is tight, `-DBESM6_NO_HOSTED_MATH`
   keeps print+media and ties math off (a documented build option).
3. **`abc9` runtime.**  The legacy `abc -lut 4` media run completes in 71 s;
   the official `abc9 -maxlut 8` media-only wrapper completes in 120 s.  A
   standalone `besm6_media` abc9 run was stopped at 363 s to keep one job at a
   time (it was still running, not failed).  The full print abc9 run completes
   in 46 s.  Budget several minutes if the central build runs abc9 on the
   whole board top.
4. **`besm6_math`.**  The full machine default keeps the real math service.
   It is not part of this refactor and was not measured.
5. **End-to-end `.dub` jobs.**  The 13-example `.dub` regression needs the
   C# reference bridge and minutes per job under Icarus.  The contract tests
   (`tests/test_dub_regression_runtime_tapes.py`) pass; the actual jobs were
   not run here.  The print vectors and media directed benches are the
   numerical evidence for the refactors.
6. **Real-number latency.**  A real number now takes a few hundred cycles
   (exponent search 40, up to 35 multiply steps, 64 BCD shifts and the digit
   emission).  This is a service-latency change, not a numerical change.
7. **Multi-cycle release.**  RELEASE now holds the service busy for up to 32
   extra cycles while the index rebuild runs.  The directed media bench covers
   release/mount/config sequences; a host `media_config_we_i` pulse arriving
   in the same window is not exercised (the board pulses it once after SD
   init, long before guest release).

## 7. Recommended 138K build

Board top: `besm6_tang138k_full_top` (in `fpga/tang138k/besm6_tang138k.f`).
No service defines: the default `besm6_xc_wrapper` instantiates real math,
print and media.

```powershell
# Synthesis (OSS Yosys/Slang; no P&R here)
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 16000 --single-unit \
  -f fpga/tang138k/besm6_tang138k.f --top besm6_tang138k_full_top; \
  synth_gowin -family gw5a -top besm6_tang138k_full_top -json besm6_tang138k_full.json"

# P&R of the resulting JSON (central build; not run here)
pwsh -NoProfile -File fpga/tang138k/run_pnr.ps1 -Mode Full `
  -Json besm6_tang138k_full.json -Top besm6_tang138k_full_top
```

For a no-video area experiment, instantiate the wrapper with
`.VIDEO_ENABLE(1'b0)` (or `chparam -set VIDEO_ENABLE 0 besm6_tang138k_full_top`);
for the smaller history use `.VIDEO_COMPACT(1'b1)` (200 BSRAM instead of 204).
For a print+media build without hosted math add `-DBESM6_NO_HOSTED_MATH`.
`BESM6_PRINT_NO_REAL` remains available as a fallback if a build needs to drop
the real engine again; it traps formats 3/11.

## 8. What was run

| Check | Result |
|---|---|
| `pytest tests/test_besm6_print_tb.py` | pass (`TB_BESM6_PRINT PASS checks=265`) |
| 255-case real sweep vs old RTL | byte-identical |
| `pytest tests/test_besm6_media.py` | 2 passed (directed + 5-slot catalog) |
| `pytest tests/test_besm6_rtl.py tests/test_besm6_xc_wrapper.py tests/test_besm6_e71_print_flush.py tests/test_besm6_deferred_print.py` | 31 passed, 2 skipped |
| `pytest tests/test_besm6_service_build_options.py` | 7 passed (updated for the sequential engine) |
| `pytest tests/test_dub_regression_runtime_tapes.py tests/test_besm6_machine_pipe_dub.py` | 11 passed, 2 skipped (contract/source checks; long `.dub` runs not enabled) |
| Icarus elaboration `besm6_tang138k_full_video_check` / `_novideo_check` | pass |
| `flow_opt -Block media -Mapper abc` | after: 21,792 LUT1-4 / 2,183 ALU |
| `flow_opt -Block media -Mapper abc` (before) | 66,943 LUT1-4 / 18,979 ALU |
| `flow_opt -Block print -Mapper abc9` | 9,662 LUT1-4 / 1,388 ALU |
| `flow_opt -Block wrapper_print -Mapper abc9` | 10,524 LUT1-4 / 1,454 ALU |
| `flow_opt -Block wrapper_media -Mapper abc9` | 26,090 LUT1-4 / 1,720 ALU |
| `flow_opt -Block full` | full-SoC attempt: 905 s / 11,228 MB, stopped in the optimisation prefix (no LUT/fit claim) |
| `synth/experimental/bsram_budget.ys` | 192 main + 3 SD + 9/5 video BSRAM |
| `pwsh fpga/tang138k/run_checks.ps1` | **ALL REQUESTED TANG CHECKS PASSED** (6 Icarus elaborations, smoke, paging) |

No full SoC synthesis, no 138C P&R, no bitstream, no board test.
