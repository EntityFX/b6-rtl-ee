# OSS Gowin flow optimization: `share`, ABC9 and the 60K retry

Status: **experimental block-level measurements**, 2026-12-05.  Scope is the
`besm6_core_pipe_ooc` block (the recorded 24,967-LUT4 routed baseline) and
`besm6_fpu_unit`.  **No full SoC and no full Tang top was synthesized** in this
work; the host was shared with a concurrent ~14-18 GiB console-SoC synthesis.
The RTL was not modified.

Labels used below:

- **measured** — produced by an exact command in this document on the
  development host;
- **pack-only** — `nextpnr-himbaechel --pack-only`, a packed-netlist LUT4
  count, *not* a placed/routed fit;
- **not measured** — no number is claimed;
- **projection** — arithmetic from measured numbers, explicitly not a fit.

## 1. Baseline and methodology

Toolchain: OSS CAD Suite, **Yosys 0.71+140** (`0aea618d4`),
**nextpnr-himbaechel 0.11.1-134**, Gowin GW5AT-60B chipdb.
The current board build uses a "no-flat ALU" prefix: the hierarchy is kept
through the arithmetic map (so `alumacc`/`arith_map` sees the FPU as its own
module), then the design is flattened, `share` is skipped, and the LUT map is
legacy `abc -lut 4` with the generic `dfflegalize`.  The core block used here
is the equivalent `besm6_core_pipe_ooc` script
(`%TEMP%\opencode\tang-fit\synth_core_noshare.ys`, flatten first, `alumacc`);
it is the script behind the recorded 24,967-LUT4 P&R baseline.  This work
reproduces it with
[`synth/experimental/flow_opt.ps1`](../synth/experimental/flow_opt.ps1).

Recorded routed baseline (`fpga/tang60k/README.md`, `docs/pnr-flow.md`):

| Metric | Value |
|---|---:|
| Block | `besm6_core_pipe_ooc` |
| Routed LUT4 | **24,967 / 59,904 (41.7 %)** |
| Routed ALU | **3,504** |
| Routed DFF | **4,484** |
| BSRAM | 0 |
| OOC fmax | 21.37 MHz (beta 0.8, seed 1) |

Two count types are kept separate because they do **not** agree on the same
netlist:

| Count | Baseline |
|---|---:|
| Yosys mapped `LUT1+LUT2+LUT3+LUT4` | 22,809 |
| Yosys mapped `LUT4` only | 10,521 |
| Yosys mapped `ALU` | 3,259 |
| Yosys mapped `MUX2_LUT5..8` | 0 |
| nextpnr **pack-only** `LUT4` | 26,313 |
| nextpnr **routed** `LUT4` | 24,967 |

The pack-only number is 1,346 higher than the routed number for the identical
netlist; the packed and routed steps count LUT/FF packing differently on this
netlist.  Therefore all "before/after" savings below are stated on one metric
at a time; the routed 24,967 is never mixed with pack-only 26,313.

`flow_opt.ps1` runs one Yosys process at a time, at below-normal priority, with
a free-RAM guard and a timeout.  Peak RAM is the sampled working set of the
Yosys process plus its `yosys-abc` child.

## 2. `share` safety and variants (core_ooc)

### 2.1 The historical crash is a full-SoC crash, not an FPU-block crash

The documented `0xC00000FD` is the full flattened SoC in the generic `synth`
flow, after about **2 h 50 min**, in pass `3.13 SHARE`
(`archive/synth/synthesis-attempt/README.md`):

```powershell
yosys -Q -m slang -l full_generic_final.log -p `
  "read_slang -j 1 --unroll-limit 16000 --single-unit -f synth/complete/besm6_complete.f --top besm6_soc_complete_top; hierarchy -check -top besm6_soc_complete_top; synth -top besm6_soc_complete_top -noabc; stat; check; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_gates.v"
# exit -1073741571 (0xC00000FD), last pass 3.13 SHARE
```

On the blocks measured here, **plain `share` completed**:

- `besm6_fpu_unit` flattened: 32 candidate cells, **19 supercells**, exit 0;
- the same FPU with the board-style
  `read_slang --single-unit --unroll-limit 16000` invocation: same 32 cells,
  **19 supercells**, exit 0 (37.1 s);
- `besm6_core_pipe_ooc` flattened: the same 32 candidate cells (they are the
  FPU's shifters), **19 supercells**, exit 0.

So the premise "plain `share` overflows on the flattened FPU" is **not
reproducible at block level** with this Yosys build.  The risk is the size and
supercell depth of the full flattened SoC, not the FPU block by itself.  This
does not make plain `share` safe on the full board top; that was not run.

### 2.2 Variant table

All rows use `abc -lut 4` after the coarse passes, so only the `share` call
changes.  `n/m` = not measured (no JSON was packed for that row).

| `share` variant | Merges | Yosys LUT1-4 | Yosys LUT4 | Yosys ALU | pack LUT4 | pack ALU | Wall | Peak RAM | Result |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| none (current) | 0 | 22,809 | 10,521 | 3,259 | 26,313 | 3,504 | 57.8 s | 274 MB | OK |
| `share` (full) | 19 | **19,625** | 8,869 | 3,191 | **23,053** | 3,428 | 77.8 s | 275 MB | OK |
| `share -fast` | 20 | 19,704 | 8,894 | 3,219 | n/m | n/m | 58.3 s | 276 MB | OK |
| `share -pattern-limit 32` | 19 | 19,625 | 8,869 | 3,191 | n/m | n/m | 86.0 s | 275 MB | OK |
| `share -pattern-limit 64` | 19 | 19,625 | 8,869 | 3,191 | n/m | n/m | 78.6 s | 275 MB | OK |
| `share -limit 64` | 19 | 19,625 | 8,869 | 3,191 | n/m | n/m | 89.1 s | 274 MB | OK |
| `share` FPU only, `--keep-hierarchy` | 19 | **19,493** | 8,864 | 3,191 | **22,921** | 3,428 | 77.8 s | 275 MB | OK |
| full SoC `synth -noabc` | n/a | — | — | — | — | — | ~2 h 50 min | — | **0xC00000FD** |

Key points:

- Plain `share` is the **largest safe variant at block level**.  It performs
  only 19 merges (the FPU shifters).  `-fast` performs one extra merge but is
  79 LUT cells *worse* after mapping; it is not a better choice.
- `-pattern-limit 32/64` and `-limit 64` do not bind: the core has 32 candidate
  cells and fewer than 32 activation patterns per cell, so they produce the
  same mapped LUT4/ALU counts as full `share` (verified by `stat`, not by a
  netlist hash).
- The FPU-only variant (`share besm6_fpu_unit*/*` with `read_slang
  --keep-hierarchy`) gives the best legacy-ABC LUT count, 19,493 cells.  It is
  the crash-avoiding way to use `share` (only 32 cells are analyzed), but it
  requires the frontend's experimental `--keep-hierarchy` path.

At block level, full `share` + legacy ABC gives:

| Metric | Before | After | Delta |
|---|---:|---:|---:|
| Yosys LUT1-4 | 22,809 | 19,625 | **-3,184 (-14.0 %)** |
| Yosys LUT4 | 10,521 | 8,869 | -1,652 (-15.7 %) |
| Yosys ALU | 3,259 | 3,191 | -68 (-2.1 %) |
| pack LUT4 | 26,313 | 23,053 | **-3,260 (-12.4 %)** |
| pack ALU | 3,504 | 3,428 | -76 (-2.2 %) |
| Wall / peak RAM | 57.8 s / 274 MB | 77.8 s / 275 MB | +20 s / +1 MB |

### 2.3 FPU cross-check

The standalone FPU shows the same direction, and confirms that `share` itself
is safe on the block:

| FPU flow | Yosys LUT1-4 | Yosys LUT4 | Yosys ALU | MUX2 | Wall | Peak RAM |
|---|---:|---:|---:|---:|---:|---:|
| no share, `abc -lut 4` | 17,601 | 7,659 | 2,721 | 0 | 40.5 s | 204 MB |
| full `share`, `abc -lut 4` | **14,303** | 6,022 | 2,653 | 0 | 65.4 s | 224 MB |
| no share, ABC9 | 15,335 | 7,428 | 1,581 | 3,003 | 88.8 s | 454 MB |
| official `synth_gowin` (share + ABC9 + strict DFF) | 15,165 | 6,955 | 1,645 | 4,645 | 118.1 s | n/m |

On the FPU, full `share` alone cuts Yosys LUT1-4 by **18.7 %**
(17,601 → 14,303) and ALU by 2.5 %, while staying at 224 MB peak RAM.  This is
the same 32-candidate/19-merge pass as on the core; it does not overflow.

## 3. ABC9 vs legacy ABC (same coarse flow, no share)

The official `synth_gowin -family gw5a` map stage is:

```text
sort
read_verilog -icells -lib -specify -DTIMING=1 +/abc9_model.v
abc9 -maxlut 8 -W 500
clean
```

The current flow substitutes `abc -lut 4`.  On the same `core_ooc` netlist with
no `share` and the **generic** DFF legalization used by the current flow:

| Metric | `abc -lut 4` | `abc9 -maxlut 8 -W 500` | Delta |
|---|---:|---:|---:|
| Yosys LUT1-4 | 22,809 | 20,059 | -2,750 (-12.1 %) |
| Yosys LUT4 | 10,521 | 9,452 | -1,069 (-10.2 %) |
| Yosys ALU | 3,259 | 1,910 | **-1,349 (-41.4 %)** |
| Yosys MUX2_LUT5..8 | 0 | 2,806 | +2,806 |
| pack LUT4 | 26,313 | **22,105** | **-4,208 (-16.0 %)** |
| pack ALU | 3,504 | 2,046 | -1,458 (-41.6 %) |
| pack MUX2_LUT5..8 | 0 | 2,806 | +2,806 |
| Wall | 57.8 s | 100.5-108.8 s | +43-51 s |
| Peak RAM | 274 MB | 469-500 MB | +195-226 MB |

The MUX2 cells are Gowin wide-mux resources (`MUX2_LUT5..8`), reported by
nextpnr in their own buckets.  They are not part of the `LUT4` bucket above, so
the LUT4 saving is real at the pack stage; the 60K has 29,952 / 14,976 / 7,488 /
7,488 of those resources, far more than 2,806.

ABC9 also runs an internal `opt -nodffe -nosdff`, which is why its DFF count is
4,436 instead of 4,484.  That is part of the official mapper's effect, not an
RTL change.

## 4. Official `synth_gowin` sequence (minus share) + ABC9

### 4.1 A flow detail that matters: GW5A strict DFF legalization

A first harness attempt used the generic `dfflegalize` set from the current
flow.  It produced DFFR/DFFS and gave 21,212 Yosys LUT for full `share` +
ABC9.  A direct `synth_gowin -family gw5a` run on the same netlist produced
**19,933** Yosys LUT, and the difference was traced to the GW5A legalization:
`synth_gowin` allows only **DFFCE / DFFPE / DFFRE / DFFSE**
(`-strict-gw5a-dffs`), not the generic `$_DFF_?P?_` / `$_SDFF_?P?_` forms that
map to DFFR/DFFS.  With that legalization the harness reproduces the official
result exactly.

This is a mapper/legalization choice, not RTL: it changes which Gowin FF
primitive is used, and it changes what ABC9 sees at the FF boundaries.

For GW5A the official coarse pass order is the same as the current no-share
prefix (the `mul2dsp`/`dsp_map` steps are only used for gw1n/gw2a).  In the
harness, `-Coarse official` therefore selects the strict DFF legalization and
labels the official mapper; it does not replace the coarse sequence with a
different one.

### 4.2 Results

| Flow | Yosys LUT1-4 | Yosys LUT4 | Yosys ALU | Yosys MUX2 | pack LUT4 | pack ALU | pack MUX2 | Wall | Peak RAM |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| current: no share, `abc -lut 4`, generic DFF | 22,809 | 10,521 | 3,259 | 0 | 26,313 | 3,504 | 0 | 57.8 s | 274 MB |
| official coarse **minus share** + ABC9 + strict DFF | **19,618** | **9,148** | **1,912** | 2,378 | **21,666** | **2,048** | 2,378 | 108.9 s | 485 MB |
| official full flow: `share` + ABC9 + strict DFF | 19,933 | 9,198 | 1,965 | 4,392 | 22,031 | 2,098 | 4,392 | 143.7 s | ~600 MB* |
| module share + ABC9, generic DFF | 20,649 | 9,283 | 1,965 | 5,141 | 22,747 | 2,098 | 5,141 | 138.9 s | 573 MB |

\* Direct `synth_gowin` runtime is exact; RAM is from the comparable harness
run (the strict-DFF direct run was not sampled).

The **official coarse minus share + ABC9 + strict DFF** is the best measured
configuration:

| Metric | Current | Best measured | Delta |
|---|---:|---:|---:|
| Yosys LUT1-4 | 22,809 | 19,618 | **-3,191 (-14.0 %)** |
| Yosys LUT4 | 10,521 | 9,148 | -1,373 (-13.0 %) |
| Yosys ALU | 3,259 | 1,912 | -1,347 (-41.3 %) |
| Yosys MUX2_LUT5..8 | 0 | 2,378 | +2,378 |
| pack LUT4 | 26,313 | 21,666 | **-4,647 (-17.7 %)** |
| pack ALU | 3,504 | 2,048 | -1,456 (-41.6 %) |
| pack MUX2_LUT5..8 | 0 | 2,378 | +2,378 |
| Wall | 57.8 s | 108.9 s | +51.1 s |
| Peak RAM | 274 MB | 485 MB | +211 MB |

Adding full `share` to ABC9 is **worse** (22,031 vs 21,666 pack LUT4) and uses
4,392 instead of 2,378 wide muxes.  `share` is not additive with ABC9 on this
block; its merges rewrite the FPU shifters into supercells that ABC9 maps less
efficiently.

### 4.3 Cross-check against the real `synth_gowin`

The full official flow was run directly, without the harness:

```powershell
yosys -q -l official.log -p @"
read_slang -I sv/rtl --top besm6_core_pipe_ooc synth/ecp5/besm6_core_pipe_ooc.sv sv/rtl/besm6_core_pipe.sv
synth_gowin -family gw5a -top besm6_core_pipe_ooc
tee -o stat.json stat -json
"@
```

Measured: exit 0, 143.7 s, `LUT1=1587, LUT2=2526, LUT3=6622, LUT4=9198`
(19,933 total), `ALU=1965`, `MUX2_LUT5..8=4392`, `DFF=4461`.  The strict-DFF
harness flow reproduced this exactly, which is why the harness number in §4.2
is trusted for the no-share row.

## 5. Recommendation for the 60K board retry

**Use the official `synth_gowin` LUT mapper, keep `share` skipped.**  Change
only the mapper stage of the current no-flat ALU flow:

1. replace `abc -lut 4` with
   ```text
   sort
   read_verilog -icells -lib -specify -DTIMING=1 +/abc9_model.v
   abc9 -maxlut 8 -W 500
   clean
   ```
2. use the GW5A strict DFF legalization
   ```text
   dfflegalize -cell $_DFF_?_ 0 -cell $_DFFE_?P_ 0 -cell $_SDFFE_?P?P_ r -cell $_DFFE_?P?P_ r -cell $_DLATCH_?_ x -cell $_DLATCH_?P?_ x
   ```
   (this is what `synth_gowin -family gw5a` does);
3. do **not** add `share` to the full board build.

Measured on `besm6_core_pipe_ooc` (RTL unchanged):

| Outcome | Measured |
|---|---:|
| pack LUT4 | **26,313 → 21,666** (−4,647, **−17.7 %**) |
| Yosys LUT1-4 | 22,809 → 19,618 (−3,191, −14.0 %) |
| pack ALU | 3,504 → 2,048 (−1,456, −41.6 %) |
| pack MUX2 | 0 → 2,378 |
| runtime | 57.8 s → 108.9 s |
| peak RAM | 274 MB → 485 MB |

The recorded routed baseline is 24,967 LUT4.  If the pack ratio carries to
routing, the core would land near **20.6 k routed LUT4** (24,967 × 21,666 /
26,313); if the absolute pack delta carries, near 20.3 k.  Both are
**projections**, not routed measurements — the board retry must report the
actual routed LUT4 after P&R.

Why not the full official flow (with `share`)?  It measures 22,031 pack LUT4,
365 worse than skipping `share`, uses 2,014 more wide muxes, and re-introduces
the full-SoC `share` risk that caused the historical `0xC00000FD`.  The block
measurement cannot prove full-board `share` safety.

Fallback if ABC9 is rejected for runtime/RAM reasons: use the **FPU-only**
share with legacy ABC (`read_slang --keep-hierarchy`,
`share besm6_fpu_unit*/*`).  It is measured at 22,921 pack LUT4 (−3,392, −12.9 %)
with no wide muxes, 77.8 s and 275 MB, and it only analyzes the FPU's 32
candidate cells.  It still does not make full-design `share` safe; it simply
avoids it.

## 6. Exact commands

All commands run from the repository root with OSS CAD Suite on `PATH`
(`C:\tools\b6-toolchain\oss-cad-suite`).  The harness sets `YOSYSHQ_ROOT` and
`PATH` itself.

### 6.1 Current flow (baseline)

```powershell
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share none -Mapper abc
```

### 6.2 Full `share` + legacy ABC

```powershell
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share full -Mapper abc
```

### 6.3 Safe share variants

```powershell
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block core_ooc -Share fast   -Mapper abc
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block core_ooc -Share pattern -SharePatternLimit 32 -Mapper abc
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block core_ooc -Share pattern -SharePatternLimit 64 -Mapper abc
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block core_ooc -Share limit  -ShareLimit 64 -Mapper abc
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block core_ooc -Share module -ShareModule 'besm6_fpu_unit*' -Mapper abc
```

The `module` form adds `read_slang --keep-hierarchy` and shares only the
matching FPU module(s).

### 6.4 ABC9, no share

```powershell
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share none -Mapper abc9
```

### 6.5 Official coarse minus share + ABC9 + strict DFF (recommended)

```powershell
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Coarse official -Share none -Mapper abc9 `
  -EmitJson
```

`-Coarse official` selects the GW5A strict DFF legalization.  The output JSON
can be packed without placement or routing:

```powershell
pwsh -NoProfile -File synth/experimental/pack_only.ps1 `
  -Json "$env:TEMP\opencode\flow-opt\<out>\besm6_core_pipe_ooc.json" `
  -Tag official-noshare-abc9
```

### 6.6 Direct official cross-check

```powershell
yosys -q -l official.log -p @"
read_slang -I sv/rtl --top besm6_core_pipe_ooc synth/ecp5/besm6_core_pipe_ooc.sv sv/rtl/besm6_core_pipe.sv
synth_gowin -family gw5a -top besm6_core_pipe_ooc
tee -o stat.json stat -json
"@
```

## 7. Artifacts and reproducibility

Raw outputs are outside the repository under
`%TEMP%\opencode\flow-opt\` (result JSON, Yosys log, generated `flow.ys`, and
pack-only reports).  The reusable scripts are:

| File | Purpose |
|---|---|
| `synth/experimental/flow_opt.ps1` | one block-level flow variant, with RAM/timeout guards |
| `synth/experimental/pack_only.ps1` | `nextpnr --pack-only` LUT4/ALU/MUX2 count |
| `synth/experimental/core_ooc_experimental.cst` | arbitrary legal clk/rst pins for pack-only |
| `synth/experimental/README.md` | usage and safety notes |

`synth/experimental/flow_opt.ps1` refuses to start below `-MinFreeGB` and kills
its own process tree if host free RAM falls below `-SafetyFreeGB`; this is why
two attempts show `OOM_KILLED` in the raw logs (the host job was using
14-18 GiB).  The successful runs above are the ones with `status=OK`.

## 8. Caveats

1. **Block-level only.**  These are `besm6_core_pipe_ooc` and
   `besm6_fpu_unit` numbers.  They are not a full console-SoC or full Tang
   60K fit, and not a board result.
2. **Pack-only vs routed.**  The pack-only baseline is 26,313 LUT4 while the
   routed baseline is 24,967.  Savings are compared within one metric.  The
   ~20.6 k routed figure in §5 is a projection.
3. **`share` safety is size-dependent.**  Full `share` is safe on the FPU and
   on `core_ooc` (32 candidates, 19 merges) but crashed at `0xC00000FD` on the
   full flattened SoC.  The block success does not transfer to the board.
4. **`--keep-hierarchy` is experimental** in this Slang frontend; the
   FPU-only share variant is a measurement, not a recommended production path.
5. **Strict GW5A DFF legalization is not RTL.**  It changes the FF primitive
   choice (DFFCE/DFFPE/DFFRE/DFFSE) and therefore the ABC9 boundary; it should
   be validated with the normal RTL tests and the board timing run.
6. **One job at a time.**  No P&R was run for the new variants; the host was
   shared with a concurrent full-console synthesis.  The board retry should
   measure the routed LUT4/fmax before any fit claim.
