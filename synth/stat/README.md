# Generic stat table for the current tree

Measured with Yosys's generic word-level flow on 2026-12-03.

- Tree: `C:\projects\b6-rtl-ee`, code snapshot `f8236e5` (same RTL as current
  HEAD `77f45b1`; only docs changed after the measurement).
- Tool: Yosys 0.71+140 (git `0aea618d4`, OSS CAD Suite), Slang frontend.
- Scope: generic Yosys cells (`$_AND_`, `$_MUX_`, `$_DFF*`, ...). **These are
  not LUTs, not um^2 and not fmax.** No ABC9 and no `synth_xilinx` was used.
  No Liberty/technology mapping was involved.
- Only new files under `synth/stat/`; RTL, tests and docs were not modified.

## Flow

Every row uses the same passes:

```text
read_slang --single-unit -I sv/rtl <sources> [defines] [blackboxes] --top <top>
synth -noabc -noshare -top <top>
stat
stat -tech cmos
```

`stat` gives the cell/FF count; `stat -tech cmos` adds Yosys's built-in CMOS
transistor proxy. The proxy is an estimate (`... +` in the log), not a library
area and not a wire-load/timing number.

## Results

| # | Top / config | Defines | Cells | FF | FF cell types | CMOS proxy | Wall | Status |
|---|---|---|---:|---:|---|---:|---:|---|
| 1 | `besm6_core_pipe` | none | **76 212** | **2 960** | `$_DFFE_PP0P_` 2650, `$_DFFE_PP1P_` 17, `$_DFF_PP0_` 292, `$_DFF_PP1_` 1 | 705 386+ | 48.8 s | PASS |
| 2 | `besm6_core` (golden) | none | **181 304** | **1 239** | `$_DFFE_PP0P_` 1207, `$_DFF_PP0_` 31, `$_DFF_PP1_` 1 | 1 612 718+ | 134.5 s | PASS |
| 3 | `besm6_fpu_unit` | none | **59 821** | **633** | `$_DFFE_PP0P_` 627, `$_DFFE_PP1P_` 5, `$_DFF_PP0_` 1 | 562 476+ | 31.2 s | PASS |
| 4 | `besm6_machine` area | `BESM6_PIPE_CORE`, `BESM6_EXTERNAL_SERVICES` | **78 054** | **3 045** | `$_DFFE_PP0P_` 2735, `$_DFFE_PP1P_` 17, `$_DFF_PP0_` 292, `$_DFF_PP1_` 1 | 721 804+ | 51.2 s | PASS |
| 5 | `besm6_machine` services | `BESM6_PIPE_CORE`, `BESM6_HYBRID_MEDIA`, `besm6_media_dpi` blackboxed | - | - | - | - | 1636.1 s | **FAIL (exit -1)** |
| 6 | `besm6_soc_complete_top` | - | - | - | - | - | - | **not run (skipped)** |

FF is the sum of the `$_DFF*`, `$_DFFE*` and `$_SDFF*` cells required by the
task. The four successful runs contain no `$_SDFF*` or `$_ALDFFE*` cells, so
the FF column is also the total sequential-cell count for those rows. Some
older notes list `$_ALDFFE_PPP_` separately for other flows; that cell class is
excluded by the counting rule above.

Row 4 is the `besm6_machine` wrapper around the pipeline core with all hosted
services removed. The wrapper delta over row 1 is **+1 842 cells / +85 FF**
(78 054 - 76 212 = 1 842; 3 045 - 2 960 = 85).

### Delta vs the requested baselines

| # | Target | Baseline cells | Measured | Delta | Baseline FF | Measured FF | Delta |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | `besm6_core_pipe` | 76 212 | 76 212 | **0 (0.00 %)** | ~2 960 | 2 960 | 0 |
| 2 | `besm6_core` | 180 831 | 181 304 | **+473 (+0.26 %)** | 1 238 | 1 239 | **+1** |
| 3 | `besm6_fpu_unit` | 59 840 | 59 821 | **-19 (-0.03 %)** | - | 633 | - |
| 4 | `besm6_machine` area | 79 456 | 78 054 | **-1 402 (-1.76 %)** | 3 071 | 3 045 | **-26 (-0.85 %)** |

The current-tree numbers for rows 1-4 also agree with the committed summary in
`docs/microarchitecture.md` section 9.2. The small differences from the older
public baselines for `besm6_core` (180 831 / 1 238) and `besm6_fpu_unit`
(59 840) are therefore current-tree values, not a flow change.

## Not measured

### Row 5: `besm6_machine` services

Result: **FAIL, exit code -1**, 1636.1 s wall, no `stat` output. The Yosys log
is 9 476 245 bytes and ends abruptly inside the `synth` script:

```text
2.9.  Executing WREDUCE pass (reducing word size of cells).
2.10. Executing PEEPOPT pass (run peephole optimizers).
2.11. Executing OPT_CLEAN pass (remove unused cells and wires).
```

There is no `ERROR:` line and no `stat`, so no cells/FF/CMOS number exists for
this configuration. The log already contains a very large 192-bit expansion
from `besm6_math` (for example `Removed top 151 bits (of 192)` and generated
cell names above `$procmux$1500000`), so this is a resource/flow limit during
elaboration/optimization, not a completed synthesis. A concurrent services run
from the separate area workflow on the same host also exited `-1`; the host has
24 GB RAM and another Yosys job was active. This row is reported as blocked,
not estimated.

### Row 6: `besm6_soc_complete_top`

Not run. The complete top is strictly larger than row 5: it adds the bus,
MMU, boot ROM/copy, IRQ/supervisor, UART, timer and the dense `besm6_media`
model, and it uses the golden core. Since the smaller services configuration
already terminates at 27 min without a netlist/stat, the complete top does not
fit the "finishes reasonably" condition for this run. The repository's earlier
attempts (`archive/synth/synthesis-attempt/README.md`) document the same class
of failure: SAT-share stack overflow after ~2 h 50 min for the default full-SoC
flow, and exit 3 in `techmap` for the lean flow on the 192-bit math. No number
is claimed here.

## Exact commands

Set the suite environment first, then run from the repository root:

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:YOSYSHQ_ROOT = $suite
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"
Set-Location C:\projects\b6-rtl-ee
New-Item -ItemType Directory -Force "$env:TEMP\opencode\stat" | Out-Null
```

### Row 1 - `besm6_core_pipe`

```powershell
$src = @('sv/rtl/cpu/besm6_core_pipe.sv')
yosys -l "$env:TEMP\opencode\stat\core_pipe_synth.log" -p `
  "read_slang --single-unit -I sv/rtl $($src -join ' ') --top besm6_core_pipe; synth -noabc -noshare -top besm6_core_pipe; stat; stat -tech cmos"
```

`besm6_core_pipe.sv` includes `besm6_pkg.sv`, `besm6_fpu_unit.sv` and the pipe
units through include guards, so one source file is enough.

### Row 2 - `besm6_core`

```powershell
$src = @(
  'sv/rtl/common/besm6_pkg.sv'
  'sv/rtl/cpu/besm6_decoder.sv'
  'sv/rtl/cpu/besm6_alu.sv'
  'sv/rtl/cpu/besm6_address_unit.sv'
  'sv/rtl/cpu/besm6_memory_if.sv'
  'sv/rtl/cpu/besm6_control.sv'
  'sv/rtl/cpu/besm6_arch_regs.sv'
  'sv/rtl/services/besm6_extracode.sv'
  'sv/rtl/cpu/besm6_core.sv'
)
yosys -l "$env:TEMP\opencode\stat\core_synth.log" -p `
  "read_slang --single-unit -I sv/rtl $($src -join ' ') --top besm6_core; synth -noabc -noshare -top besm6_core; stat; stat -tech cmos"
```

### Row 3 - `besm6_fpu_unit`

```powershell
$src = @('sv/rtl/cpu/besm6_fpu_unit.sv')
yosys -l "$env:TEMP\opencode\stat\fpu_synth.log" -p `
  "read_slang --single-unit -I sv/rtl $($src -join ' ') --top besm6_fpu_unit; synth -noabc -noshare -top besm6_fpu_unit; stat; stat -tech cmos"
```

`besm6_fpu_unit.sv` includes `besm6_pkg.sv` (which includes `besm6_fpu.sv`).

### Rows 4 and 5 - `besm6_machine`

Yosys 0.71's Slang frontend rejects the committed `always_ff` at
`sv/tb/system/besm6_machine.sv:473`:

```text
sv/tb/system/besm6_machine.sv:474: ERROR: condition cannot be matched to any signal
from the event list
```

The block is `always_ff @(posedge clk or posedge rst)` with
`if (rst || clear_i)`, and `clear_i` is not in the event list. The RTL is not
edited. Copy it and perform the semantics-preserving split used by the area
flow:

```powershell
$work = "$env:TEMP\opencode\stat\work"
New-Item -ItemType Directory -Force $work | Out-Null
$text = Get-Content -LiteralPath 'sv/tb/system/besm6_machine.sv' -Raw
$pattern = '    if \(rst \|\| clear_i\)(\r?\n)      xc_unsup_q <= 1''b0;'
if ([regex]::Matches($text, $pattern).Count -ne 1) {
  throw 'expected exactly one rst || clear_i xc_unsup_q branch'
}
$text = [regex]::Replace($text, $pattern,
  '    if (rst)$1      xc_unsup_q <= 1''b0;$1    else if (clear_i)$1      xc_unsup_q <= 1''b0;')
Set-Content -LiteralPath "$work\besm6_machine.sv" -Value $text -NoNewline
```

The only difference from committed RTL is that split (`if (rst) ... else if
(clear_i) ...` instead of `if (rst || clear_i) ...`).

```powershell
$workf = $work -replace '\\', '/'
$src = @(
  'sv/rtl/common/besm6_pkg.sv'
  'sv/rtl/cpu/besm6_decoder.sv'
  'sv/rtl/cpu/besm6_alu.sv'
  'sv/rtl/cpu/besm6_address_unit.sv'
  'sv/rtl/cpu/besm6_memory_if.sv'
  'sv/rtl/cpu/besm6_control.sv'
  'sv/rtl/cpu/besm6_arch_regs.sv'
  'sv/rtl/services/besm6_extracode.sv'
  'sv/rtl/cpu/besm6_fpu_unit.sv'
  'sv/rtl/cpu/besm6_core.sv'
  'sv/rtl/cpu/besm6_core_pipe.sv'
  'sv/rtl/cpu/besm6_cpu_top_pipe.sv'
  'sv/rtl/services/besm6_math.sv'
  'sv/rtl/services/besm6_print.sv'
  'sv/rtl/services/besm6_media.sv'
  'sv/rtl/services/besm6_media_dpi.sv'
  'sv/rtl/services/besm6_xc_wrapper.sv'
  "$workf/besm6_machine.sv"
)
$common = "read_slang --single-unit -I sv/rtl $($src -join ' ')"
```

Area config:

```powershell
yosys -l "$env:TEMP\opencode\stat\machine_area_synth.log" -p `
  "$common -D BESM6_PIPE_CORE -D BESM6_EXTERNAL_SERVICES --top besm6_machine; synth -noabc -noshare -top besm6_machine; stat; stat -tech cmos"
```

Services config (the run that failed):

```powershell
yosys -l "$env:TEMP\opencode\stat\machine_services_synth.log" -p `
  "$common -D BESM6_PIPE_CORE -D BESM6_HYBRID_MEDIA --blackboxed-module besm6_media_dpi --top besm6_machine; synth -noabc -noshare -top besm6_machine; stat; stat -tech cmos"
```

`besm6_media_dpi.sv` cannot be lowered by Slang (DPI-C call lowering fails at
its line 423), so it is passed as a blackbox exactly as in the earlier area
measurement. Its own
small control FSM is therefore not counted; the published services area would
be a lower bound if that run completed. The dense `besm6_media` array is not
instantiated under `BESM6_HYBRID_MEDIA`.

## Logs

Raw Yosys logs are under `%TEMP%\opencode\stat\`:

| File | Bytes | Purpose |
|---|---:|---|
| `fpu_synth.log` | 1 565 254 | row 3 |
| `core_pipe_synth.log` | 1 904 467 | row 1 |
| `core_synth.log` | 3 508 719 | row 2 |
| `machine_area_synth.log` | 2 471 079 | row 4 |
| `machine_services_synth.log` | 9 476 245 | row 5, truncated by exit -1 |
| `work\besm6_machine.sv` | - | patched machine copy (temporary only) |

Every successful log contains `Build succeeded: 0 errors` (the machine rows
also contain 13 unconnected-output warnings from `besm6_xc_wrapper`, which do
not affect the cell/FF counts).
