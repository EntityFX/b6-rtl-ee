# Print/media synthesis: which service blocks the 60B console?

> **Update (2026-12-05, `feat/138k-full`):** the two service blockers measured
> below were refactored.  `besm6_media` no longer replicates the indexed-mask
> scans inside the 32-way unit-update loops, and the `besm6_print` real
> formatter is now a sequential decimal engine instead of the 192-bit
> combinational `pow10_192`/`dec_scale` chain.  The numbers in this document
> are the historical "before" measurements; see
> [`docs/138k-full-machine.md`](138k-full-machine.md) for the after areas and
> the 138K full-machine build.

**Date: 2026-12-05. Base: `c7ced8e` (branch `feat/print-media`).** This is a
block-level measurement + build-option change.  No full-SoC synth, no P&R, no
bitstream, no board result was produced.  All runs were one at a time with the
RAM-guarded harness; the host was not shared with another synth/P&R job.

## 1. Bottom line

- **`besm6_print` is the blocker.**  At module level it exhausts ~16.5 GB of
  RAM in ~87 s **before the LUT mapper**, in the shared `techmap`/`arith_map`
  stage, so both ABC9 and legacy `abc -lut 4` fail identically.  The cause is
  the 192-bit decimal real formatter (`pow10_192`/`dec_scale`, with 192-bit
  `*`, `/` and `%`).
- **`besm6_media` is not the OOM blocker, but it is also too large to fit.**
  Legacy `abc -lut 4` completes in 880.6 s at 5.6 GB and maps to **66,943
  LUT1–4 cells + 18,979 ALU** — more than the whole 60K LUT4 budget by itself.
  ABC9 did not finish within 1,500 s.  The size comes from nested 32×32
  function inlining (`release_indexed_mask` calls `oldest_match_index` inside a
  32-unit loop), producing ~80k pre-map `$mux` cells.
- **Print becomes synthesizable once the 192-bit real formatter is removed.**
  With the new opt-in `BESM6_PRINT_NO_REAL`, the real formats (3/11) trap and
  the print service maps in **23.5 s / 150.6 MB**.  The SoC-facing print-only
  wrapper maps to **8,682 LUT1–4 cells (4,855 LUT4)** with ABC9.
- **Recommended 60B console configuration:** the existing board profile
  (`MEM_PROFILE=0`, `DRUM_ON_SD=1`, `PIPE_CORE=1`, `VIDEO_ENABLE=0`) plus
  `-DBESM6_PRINT_ONLY -DBESM6_PRINT_NO_REAL`.  `BESM6_NO_HOSTED_MATH` is
  implied by `BESM6_PRINT_ONLY` (math is tied off by design).
- **Next step for the full console:** run one full 60B synth + P&R with those
  two defines.  Keeping media requires a separate loop/area refactor first
  (see §7).

## 2. Method

The measurements use the existing block harness
[`synth/experimental/flow_opt.ps1`](../synth/experimental/flow_opt.ps1),
extended with service blocks:

| Block | Top | Notes |
|---|---|---|
| `print` | `besm6_print` | hosted `*64` service, full |
| `print_noreal` | `besm6_print` | `-DBESM6_PRINT_NO_REAL` |
| `media` | `besm6_media` | hosted `*57/*70/*71` service |
| `wrapper_print` | `besm6_print_wrapper_ooc` | dispatcher + wrapper FSM + print |
| `wrapper_print_noreal` | `besm6_print_wrapper_ooc` | same, `PRINT_NO_REAL` |
| `wrapper_media` | `besm6_media_wrapper_ooc` | dispatcher + wrapper FSM + media |

`-Mapper abc9` is the official Gowin map stage
(`read_verilog -icells -lib -specify -DTIMING=1 +/abc9_model.v` +
`abc9 -maxlut 8 -W 500`); `-Mapper abc` is legacy `abc -lut 4`.  Both use the
same coarse prefix (`proc`/`opt`/`fsm`/`wreduce`/`alumacc`/`memory_libmap`/
`techmap`/`dfflegalize`/`simplemap`).  Counts are Yosys mapped cells, **not**
nextpnr packed/routed LUT4.  The harness samples the Yosys + `yosys-abc`
working set and kills the tree at 1.5 GB free RAM, which is why the OOM rows
show `exit_code=-1` and a high peak.

The OOC wrappers are only measurement/elaboration blocks:

- [`synth/experimental/besm6_print_wrapper_ooc.sv`](../synth/experimental/besm6_print_wrapper_ooc.sv)
- [`synth/experimental/besm6_media_wrapper_ooc.sv`](../synth/experimental/besm6_media_wrapper_ooc.sv)

They instantiate the real `besm6_xc_wrapper` and the real service, with the
other services tied off.  They are not board tops.

## 3. Exact commands

Run from the repository root with OSS CAD Suite on `PATH`
(`C:\tools\b6-toolchain\oss-cad-suite`).  The harness sets `YOSYSHQ_ROOT` and
`PATH` itself.

```powershell
# full print, ABC9 and legacy abc (both fail the same way)
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block print -Mapper abc9 -OutDir "$env:TEMP\opencode\print-media\print-abc9" `
  -TimeoutSec 1500 -MinFreeGB 5
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block print -Mapper abc  -OutDir "$env:TEMP\opencode\print-media\print-abc" `
  -TimeoutSec 600 -MinFreeGB 5

# media, ABC9 (timeout) and legacy abc (completes)
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block media -Mapper abc9 -OutDir "$env:TEMP\opencode\print-media\media-abc9" `
  -TimeoutSec 1500 -MinFreeGB 5
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block media -Mapper abc  -OutDir "$env:TEMP\opencode\print-media\media-abc" `
  -TimeoutSec 900 -MinFreeGB 5

# print without the 192-bit real formatter, both mappers
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block print_noreal -Mapper abc9 -OutDir "$env:TEMP\opencode\print-media\print-noreal-abc9" `
  -TimeoutSec 900 -MinFreeGB 5
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block print_noreal -Mapper abc  -OutDir "$env:TEMP\opencode\print-media\print-noreal-abc" `
  -TimeoutSec 900 -MinFreeGB 5

# SoC-facing print-only wrapper
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block wrapper_print -Mapper abc9 -OutDir "$env:TEMP\opencode\print-media\wrapper-print-abc9" `
  -TimeoutSec 600 -MinFreeGB 5
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block wrapper_print_noreal -Mapper abc9 -OutDir "$env:TEMP\opencode\print-media\wrapper-print-noreal-abc9" `
  -TimeoutSec 900 -MinFreeGB 5
```

The generated `flow.ys` files are the exact scripts; the raw logs and
`result.json`/`stat.json` live under `%TEMP%\opencode\print-media\` and are not
committed.

For a reduced print **elaboration** check (no synth), the module/wrapper can be
read directly:

```powershell
yosys -p "read_slang --unroll-limit 16000 -DBESM6_PRINT_ONLY -DBESM6_PRINT_NO_REAL -I sv/rtl --top besm6_print_wrapper_ooc sv/rtl/besm6_pkg.sv synth/experimental/besm6_print_wrapper_ooc.sv sv/rtl/besm6_xc_wrapper.sv sv/rtl/besm6_print.sv; hierarchy -check -top besm6_print_wrapper_ooc"
```

## 4. Measurements

All counts are Yosys mapped cells after the full Gowin mapping, before
nextpnr packing.  `LUT1–4` is `LUT1+LUT2+LUT3+LUT4`.  Peak RAM is the sampled
working set of Yosys plus its ABC child.

| Scope | Mapper | Result | Wall | Peak RAM | LUT1 | LUT2 | LUT3 | LUT4 | LUT1–4 | ALU | MUX2 | DFF | BSRAM |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `besm6_print` (full) | ABC9 | **OOM_KILLED** | 87.0 s | 16,499.9 MB | — | — | — | — | — | — | — | — | — |
| `besm6_print` (full) | `abc -lut 4` | **OOM_KILLED** | 87.1 s | 16,498.0 MB | — | — | — | — | — | — | — | — | — |
| `besm6_media` | ABC9 | **TIMEOUT** | 1,500.3 s | 5,603.5 MB | — | — | — | — | — | — | — | — | — |
| `besm6_media` | `abc -lut 4` | **OK** | 880.6 s | 5,647.7 MB | 47 | 10,552 | 24,455 | 31,889 | **66,943** | **18,979** | 0 | 3,238 | 0 |
| `besm6_print` no-real | ABC9 | OK | 23.5 s | 150.6 MB | 884 | 550 | 2,080 | 4,416 | **7,930** | 395 | 1,337 | 1,570 | 0 |
| `besm6_print` no-real | `abc -lut 4` | OK | 16.1 s | 135.7 MB | 5 | 1,140 | 2,454 | 4,607 | **8,206** | 414 | 0 | 1,570 | 0 |
| `wrapper_print` (full print) | ABC9 | **OOM_KILLED** | 90.1 s | 16,718.6 MB | — | — | — | — | — | — | — | — | — |
| `wrapper_print` no-real | ABC9 | **OK** | 25.7 s | 196.7 MB | 875 | 716 | 2,236 | 4,855 | **8,682** | 451 | 1,397 | 1,721 | 0 |

Notes:

- The full-print OOM happens in the shared `techmap -map +/gowin/arith_map.v`
  stage after `alumacc`, not inside `abc9`/`abc`.  The log ends while applying
  `_80_gw1n_alu` templates; both mappers therefore fail at the same point.
- `besm6_media` reaches ABC9 (the log shows 320,743 extracted AND gates,
  46,328 inputs, 98,189 outputs) but ABC9 does not finish in 25 min.  Legacy ABC
  completes at 880.6 s.
- `besm6_media` pre-map (`stat-pre-share.json`) has 106,415 cells: 79,962
  `$mux`, 7,773 `$logic_and`, 5,051 `$logic_not`, 5,007 `$lt`, 4,910
  `$logic_or`, 1,391 `$eq`, 380 `$ne`.  This is the nested-loop inlining, not
  storage (media storage is external).
- No run used BSRAM; both services are all LUT/FF at this scope.
- The print-only wrapper adds the dispatcher/wrapper FSM on top of the service:
  8,682 vs 7,930 LUT1–4 cells (~750 cells of glue).

## 5. Interpretation: which service is the blocker

**Print is the blocker for synthesis**, and the failure is deterministic:
16.5 GB in ~87 s in the ALU techmap, independent of the LUT mapper.  The
removed formatter is exactly the 192-bit decimal normalizer/divider in
`besm6_print.sv`:

- `pow10_192` multiplies 192-bit constants in a chain;
- `dec_scale` multiplies by 192×192 and divides/mods 192-bit values;
- the digit loop divides and mods by 10 up to 20 times.

Those operations become thousands of `$alu` cells; `techmap`/`arith_map`
expands them before ABC ever runs.  Stubbing that block out (with formats 3/11
trapping) drops the whole scope from an OOM to 7.9k LUT cells in 23.5 s.

**Media is not the OOM blocker but is a fit blocker.**  At 66,943 LUT1–4 +
18,979 ALU it cannot be added to a 32.8k-LUT4 console on a 59,904-LUT4 device.
The ABC9 timeout is a size/runtime symptom, not the same memory failure as
print.  Media-only is therefore not a useful 60B console configuration.

## 6. The new build options

`sv/rtl/besm6_xc_wrapper.sv` now has two fine-grained defines (default
unchanged — no define keeps math/print/media):

| Define | Math | Print | Media |
|---|---|---|---|
| *(none)* | real | real | real |
| `BESM6_EXTERNAL_SERVICES` | tied off | tied off | tied off |
| `BESM6_NO_HOSTED_MATH` | tied off | real | real |
| `BESM6_PRINT_ONLY` | tied off | **real** | tied off |
| `BESM6_MEDIA_ONLY` | tied off | tied off | **real** |
| `BESM6_PRINT_ONLY` + `BESM6_MEDIA_ONLY` | tied off | tied off | tied off |

`BESM6_EXTERNAL_SERVICES` wins over the fine-grained options.  Tied-off
services trap exactly like the existing area/release configuration; no service
is silently faked.  In `BESM6_MEDIA_ONLY`, `print_finished_o` is tied high so
the E71 terminal flush is immediately acknowledged (there is nothing to flush).

`sv/rtl/besm6_print.sv` has one reduced-build define:

- `BESM6_PRINT_NO_REAL` — the 192-bit real formatter is removed and formats
  **3 and 11** raise `unsupported_o` (no successful `done_o`).  Everything
  else (GOST 0/8, ITM 4/12, octal 2/10, hex 6/7/14/15, instruction
  1/5/9/13, Dubna raw, line buffer/lifecycle) is unchanged.  The default build
  and all numerical results are unchanged.

## 7. Recommended 60B console configuration

Add to the current board profile:

```text
-DBESM6_PRINT_ONLY
-DBESM6_PRINT_NO_REAL
```

with the existing `MEM_PROFILE=0` (32K), `DRUM_ON_SD=1`, `PIPE_CORE=1`,
`VIDEO_ENABLE=0` board settings.  `BESM6_NO_HOSTED_MATH` is redundant because
`BESM6_PRINT_ONLY` already ties math off.

Measured cost of the print-only wrapper at Yosys mapping:

| Metric | Value |
|---|---:|
| LUT1–4 cells | **8,682** |
| LUT4 cells | 4,855 |
| ALU | 451 |
| DFF | 1,721 |
| MUX2_LUT5..8 | 1,397 |
| BSRAM | 0 |
| wall / peak RAM | 25.7 s / 196.7 MB |

This is a **scenario projection**, not a fit: the no-service 60B console is
32,816 packed LUT4, and packing the 4,855 print LUT4 cells is not additive.
The next step is one full 60B synth + P&R with the two defines and the real
Dock CST; only that run can report routed LUT4/BSRAM/fmax.  Do not quote a fit
from this document.

Unsupported formats in this configuration: E64 real-number formats **3 and
11** trap.  Every other `*64` format listed above remains available.  If a
`.dub` job uses real formatting, its output will stop with an unsupported trap
instead of printing a wrong number.

### 7.1 Minimal print subset (if print must be smaller still)

The measured `BESM6_PRINT_NO_REAL` subset is the recommended minimum: it keeps
the whole byte-stream/line-buffer path and drops only the decimal real
formatter.  The absolute minimum needed by the `.dub`/video character stream is
smaller, but is not implemented or measured here:

- walk the `*64` pointer word, take start/end address and the Dubna-raw flag;
- emit raw data bytes (6 bytes/word, high byte first) with `0xFE` at record end
  and `0xFD` for form feed, exactly as the video text page consumes them;
- treat `0x7E` as the raw-stream terminator and `>= 0x80` as the packed-space
  count.

That raw-only service would additionally make **GOST 0/8, ITM 4/12, octal
2/10, hex 6/7/14/15, instruction 1/5/9/13 and all E64 formatting** explicit
unsupported traps.  It is a valid fallback only if the `.dub` corpus is known
to use raw text exclusively.

## 8. What was run

- `python -m pytest tests/test_besm6_print_tb.py -q` — 1 passed.
- `python -m pytest tests/test_besm6_rtl.py -q` — 12 passed.
- `python -m pytest tests/test_besm6_xc_wrapper.py -q` — 17 passed, 2 skipped.
- `python -m pytest tests/test_besm6_service_build_options.py -q` — 7 passed
  (source checks + default/print-only/media-only/print-only-no-real Icarus
  elaboration).
- `pwsh -NoProfile -File fpga/tang60k/run_checks.ps1` — elaboration-32k,
  smoke and paging-integration passed.  The `-Yosys` hierarchy pass was not
  run (the full SoC elaboration/stat is outside this task's synth budget).

## 9. Non-claims

- No full console SoC synthesis, no P&R, no bitstream, no board test.
- The 8,682-cell print-only number is a Yosys mapping count, not a packed or
  routed LUT4 count.
- The 60B scenario in §7 is arithmetic on different count types and is not a
  fit.
- Media-only is not recommended and was not wrapped through the full flow;
  its module-level measurement already exceeds the device LUT budget.
