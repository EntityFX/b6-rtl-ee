# Unified SoC: real synthesis / lint / STA attempt

Target top: `besm6_soc_complete_top` in `sv/rtl/soc/besm6_soc_complete_top.sv`.
Synthesis snapshot: **`e0ec171`** (02.12.2026); historical snapshot
`75864fb` is retained below.

## Working-tree follow-up (01–02.12.2026)

On the later working tree, the peripheral bridge declaration-order errors were
fixed. Default complete-top Verilator lint on the current tree now exits with
**0 warnings** after the media width cleanup at `c577dcf`; the earlier
204-warning snapshot (144 WIDTHEXPAND and 60 WIDTHTRUNC) is historical. The
detailed backlog and remaining P1/P2 risks are in `../roadmap.md`.
Explicit defaults eliminate the previously reported math latches; scratch
variables are scoped locally and no BLKSEQ warning remains.
Media attachment state now has a single process owner; the three previous
MULTIDRIVEN warnings are gone. Separate fetch/data ROM views also eliminate the
three UNOPTFLAT warnings. `-Wno-fatal` remains in the script, but the current
count is 0. Following the FPU early-return rewrite, Yosys gets past the package
and fails parsing `import` at `besm6_decoder.sv:59`; OpenSTA remains blocked by
the missing executable, liberty and mapped netlist. These are working-tree
results, not results for the historical snapshot below. No mapped synthesis,
area or timing claim follows from them.

Generic word-level Yosys/ABC results are **218,153 cells** for the SoC and
**180,831 cells / 1,238 FF** for the CPU. These are generic cells, not LUTs,
µm² or fmax, and they do not replace a mapped netlist or STA.

The Yosys Slang plugin compiles the complete-top AST, but its normal Windows
binary exited with `0xC00000FD` (stack overflow) while lowering the full design.
An isolated copy with a 64 MiB stack reached RTL diagnostics. After separating
the reported asynchronous reset and synchronous clear constructs, a repeat
still fails on nonconstant/unbounded hosted math/print loops at the default
4000 unroll limit; async-load warnings also need review. Subsequently the
formatter loops were bounded, decimal powers and priority encoders were
rewritten with directed equivalence checks, and the three media
multiple-driver warnings were fixed. An intermediate Slang run using an unroll
limit of 16000 reached `check` but reported combinational loops; its exit 0
used `check` without `-assert`, so it is not a clean check. The subsequent ROM
view change eliminates the corresponding Verilator UNOPTFLAT warnings; a
subsequent strict Yosys/Slang `check -assert` on the updated tree exited 0
with 0 structural problems. After moving print real-format temporaries to
combinational logic, the full-top `run_slang_check.ps1` repeat completed with
**0 errors, 1 warning and 0 structural problems**. The single warning is an
asynchronous load value missing for `p_attach.i` at
`sv/rtl/services/besm6_media.sv:1121`; CPU-only Slang is 0 warnings / 0 problems. This
check is not a timing or hardware signoff.
AST compilation alone is not a synthesis result. CPU-only Slang lowering and
`check` do complete; see `archive/synth/cpu/README.md`.

For a fail-closed repeat, `run_slang_check.ps1` invokes the plugin with
`check -assert` and an explicit unroll limit. On the tested Windows build the
ordinary 2 MiB-stack executable overflowed; `-Yosys <path>` can select a
separately prepared executable with a larger stack. The script does not modify
or install Yosys, suppress diagnostics, or make a timing claim.

> The shared working tree moved to `5c398e0` and gained uncommitted edits
> (`besm6_service_arbiter.sv`, `besm6_guest_mmio.sv`, changes to the complete
> top) while this attempt was running. To keep the result reproducible, every
> stage below was re-run against a pristine `git archive 75864fb` snapshot
> (`%TEMP%\opencode\b6-head-75864fb`). Logs are copied here with the
> `head75864fb_` prefix. Do not mix them with later-tree results.

This is **RTL read/elaborate/process/check/stat plus lint**, not technology
mapping. No area, cell count or fmax is claimed anywhere.

## Toolchain

Portable, user-scoped installs only; no system-wide settings were changed.

| Tool | Status | Version | Location |
| --- | --- | --- | --- |
| Yosys | available | 0.71+140 (git 0aea618d4) | `%TEMP%\opencode\oss-cad\oss-cad-suite\bin\yosys.exe` |
| Verilator | available | 5.055 devel (v5.054-449-g0697660a6) | same suite, `verilator_bin.exe` |
| Icarus Verilog | available | 12.0 (devel) | `%TEMP%\iverilog-portable\app\bin` |
| sv2v | available | 0.0.13 | `%TEMP%\opencode\sv2v\sv2v-Windows\sv2v.exe` |
| nextpnr | available | 0.11.1-134 | OSS CAD Suite |
| OpenSTA (`sta`) | **MISSING** | — | not shipped in the Windows OSS CAD Suite 20261130 build |
| Timing library | **MISSING** | — | no `.lib`/`.liberty` anywhere under `synth/`, `hardware/chips/`, `hardware/chip_specs/` |

OSS CAD Suite source:
`https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-11-30/oss-cad-suite-windows-x64-20261130.tgz`
(610,536,306 bytes). The suite needs `YOSYSHQ_ROOT`, `VERILATOR_ROOT` and its
`lib/` directory on `PATH`; the scripts set these per process. sv2v is a
separate single-binary release (`zachjs/sv2v` v0.0.13).

Run `pwsh -NoProfile -File synth/complete/detect_tools.ps1` to reproduce the
table. Icarus inside the suite is 14.0; the run scripts deliberately keep using
the portable 12.0 install used by the repository tests.

## Source list

`synth/complete/besm6_complete.f` lists the 25 synthesizable RTL files (the
testbench half of `tests/test_besm6_soc_complete.py::SOURCES` minus
`sv/tb/besm6_media_mem_sim.sv` and `sv/tb/tb_besm6_soc_complete.sv`).
`besm6_fpu.sv` is `include`d by `besm6_pkg.sv` and `besm6_extracode.sv` by
`besm6_core.sv`; both have include guards. `besm6_media`'s plusarg preload block
is behind `BESM6_SIM_PRELOAD`, which this flow does not define, so the
simulation-only media memory and time-zero file access stay out.

`synth/complete/yosys_complete.ys` must list the same files;
`run_yosys.ps1` fails with exit 2 if the two lists drift.

## Commands and stage results (HEAD 75864fb)

All commands are run from the snapshot root.

| # | Stage | Command | Result |
| --- | --- | --- | --- |
| 0 | Tool detection | `pwsh -NoProfile -File synth/complete/detect_tools.ps1` | **PASS** |
| 1 | Verilator lint, default | `pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1` | **FAIL** (4 `USEBEFOREDECL` errors) |
| 1b | Verilator lint, triage | same `-ExtraArgs '-Wno-USEBEFOREDECL'` | **PASS with warnings** (257) |
| 2 | Yosys read/elab/check/stat | `pwsh -NoProfile -File synth/complete/run_yosys.ps1` | **BLOCKED** at `read_verilog -sv` |
| 2b | sv2v → Yosys diagnostic | `sv2v` then Yosys on the converted file | **BLOCKED** (two further blockers) |
| 3 | Icarus RTL elaboration | `pwsh -NoProfile -File synth/complete/run_iverilog_elab.ps1` | **PASS** |
| 4 | Icarus directed testbench | `pwsh -NoProfile -File synth/complete/run_iverilog_tb.ps1` | **PASS** (91 cases, 474 cycles) |
| 5 | Existing SoC elaboration | `pwsh -NoProfile -File archive/synth/soc/run_iverilog_elab.ps1` | **FAIL** (stale `.f`, see below) |
| 5b | Existing SoC unit test | `python -m unittest tests.test_besm6_soc -v` | **PASS** (6 tests) |
| 6 | OpenSTA | `pwsh -NoProfile -File synth/complete/run_opensta.ps1` | **BLOCKED** |

Logs: `synth/complete/logs/head75864fb_*`.

## First real synthesis blocker (Yosys)

```
1. Executing Verilog-2005 frontend: sv/rtl/common/besm6_pkg.sv
Parsing SystemVerilog input from `sv/rtl/common/besm6_pkg.sv' to AST representation.
sv/rtl/cpu/besm6_fpu.sv:67: ERROR: syntax error, unexpected TOK_ID
```

`besm6_pkg.sv` line 11 does `` `include "cpu/besm6_fpu.sv" ``, so the failure is at
`sv/rtl/cpu/besm6_fpu.sv:67`:

```systemverilog
61:  function automatic int hb64(input logic [63:0] v);
62:    int h;
63:    h = -1;
64:    for (int j = 63; j >= 0; j = j - 1)
65:      if (v[j] && h < 0)
66:        h = j;
67:    return h;          // <-- Yosys 0.71 SV frontend rejects `return`
68:  endfunction
```

Minimal reproduction (same Yosys build):

```systemverilog
module t(input logic [3:0] a, output logic [3:0] y);
  function automatic int f(input logic [3:0] v);
    int h; h = 0; return h;
  endfunction
  assign y = f(a);
endmodule
```

→ `ERROR: syntax error, unexpected TOK_ID` on the `return` line.

`return` appears **29 times**: `besm6_fpu.sv` (4), `besm6_math.sv` (24),
`besm6_print.sv` (1). This is a frontend-language limitation, not an RTL
connectivity error. Icarus and Verilator both accept these files.

**Next concrete RTL fix:** rewrite each function to assign its own name instead
of `return`, e.g. `hb64 = h;` and convert early-exit functions to
`if / else if / else` with the function name assigned exactly once per path.
Do not patch the generated `sv2v` file and claim a synthesis result.

### Diagnostic path past the parser (not a synthesis result)

To see what waits behind the parser limitation, `sv2v v0.0.13` was run on the
same 25 files (in `%TEMP%`, RTL untouched). This is documented only as a
blocker probe; the canonical Yosys run above is still the failed one.

1. `sv2v` itself succeeds (empty stderr).
2. Yosys on the raw output:
   ```
   ...\head75864fb_sv2v.v:1457: ERROR: Input port `\ext_done_i' is declared as register.
   ```
   Cause: SystemVerilog default values on input ports (`input logic ext_done_i
   = 1'b0`, `besm6_core.sv:59`) are lowered by sv2v to `input reg`, which is
   invalid Verilog and rejected by Yosys. Verilator accepts the original.
3. Replacing `input reg` with `input wire` in the temporary generated file (a
   diagnostic-only edit) reaches the next blocker:
   ```
   ...\head75864fb_sv2v_wire.v:6053: ERROR:2nd expression of procedural for-loop is not constant!
   ```
   which maps to `sv/rtl/services/besm6_math.sv:1104-1109`:
   ```systemverilog
   function automatic logic [191:0] pow10_192(input int k);
     logic [191:0] p;
     p = 192'd1;
     for (int i = 0; i < k; i = i + 1)   // k is a run-time input
       p = p * 192'd10;
     pow10_192 = p;
   endfunction
   ```
   Yosys requires a constant loop bound. The same pattern exists at
   `besm6_math.sv:1206,1209,1215,1218,1228,1231,1248,1250,1255,1258` and
   `besm6_print.sv:235` (`i < k`, `i < n`, `i < p`, `i < w`, `i < clen`).

**Fix for the loop blockers:** bound every procedural loop at a compile-time
constant and guard the body, e.g. `for (i = 0; i < 64; i++) if (i < k) p = p *
192'd10;`, or implement `pow10`/formatting as a fixed-iteration datapath or
lookup. This affects the hosted math/print service, not the CPU core.

## Verilator lint

Default run stops at `besm6_periph_bridge.sv:329-330`:

```
%Error-USEBEFOREDECL: sv/rtl/soc/besm6_periph_bridge.sv:329:29: Reference to signal 'sup_service_q' before its declaration
  329 |   assign sup_service_lo_c = sup_service_q[47:0];
  335 |   logic [79:0] sup_service_q;
%Error-USEBEFOREDECL: ... 'sup_service_hi_c' ...
  330 |   assign sup_service_hi_c = sup_service_q[79:48];
  337 |   logic [31:0] sup_service_hi_c;
```

IEEE 1800-2023 requires a declaration before use. **Fix:** move `logic [79:0]
sup_service_q;` and `logic [47:0] sup_service_lo_c;` / `logic [31:0]
sup_service_hi_c;` above the two `assign`s (before line 328), or move the two
assigns below line 337.

With `-Wno-USEBEFOREDECL` (triage only), lint completes with **257 warnings**
and no further errors:

| Class | Count | Notes |
| --- | --- | --- |
| `WIDTHEXPAND` | 125 | mostly `math` (60), `media` (17), `fpu` (15), `print` (13) |
| `WIDTHTRUNC` | 55 | mostly `math` (22), `fpu` (12), `media` (8) |
| `LATCH` | 51 | 50 in `besm6_math.sv` (`always @*` locals at 161 and 1157), 1 in `besm6_media.sv:366` |
| `BLKSEQ` | 20 | `print` 844-911 (18), `math:1840`, `media:757` |
| `MULTIDRIVEN` | 3 | `media:744-746` `disk_unit_q`, `mounted_q`, `writable_q` |
| `UNOPTFLAT` | 3 | combinational loops: `core:301` `dbg_txn_valid`, `core:305` `dbg_mem_hit`, top `:354` `boot_ov_addr` |

The deliberately unwaived classes were `LATCH`, `MULTIDRIVEN`, `UNDRIVEN`,
`WIDTH`, `CASEINCOMPLETE`, `BLKSEQ`, `COMBDLY`, `IMPLICIT`. Waived, with
reasons in the script header: `DECLFILENAME`, `UNUSEDSIGNAL`, `UNUSEDPARAM`,
`PINCONNECTEMPTY`.

`MULTIDRIVEN` is a real two-process write: the media configuration `always_ff`
(`besm6_media.sv:291-320`) and the media sequencer `always_ff`
(`besm6_media.sv:532-760`) both drive `disk_unit_q`, `mounted_q`,
`writable_q`. Fix by giving one block exclusive ownership (move the config
writes into the sequencer block or add a single owner mux).

`UNOPTFLAT` means Verilator cannot schedule the logic; these are potential
combinational loops that a real synthesis/STA run must resolve. Confirm with
Yosys `check` after the parser blockers are fixed.

## STA / constraints

SDC: **`synth/complete/besm6_complete.sdc`**.

- One clock: `create_clock -name clk -period 10.000 [get_ports clk]`
  (**placeholder 100 MHz**; no board oscillator is defined).
- Placeholder `set_clock_uncertainty` 0.250 ns, `set_clock_transition`
  0.100 ns, `set_input_delay`/`set_output_delay` 2.000 ns (20% of period),
  `set_input_transition` 0.100 ns, `set_load` 0.010.
- Only justified false path: `set_false_path -from [get_ports rst]`
  (asynchronous reset; no synchronizer exists yet). UART, SRAM, IRQ and debug
  ports remain timed.
- Everything marked `PLACEHOLDER` must be replaced with board/technology data.

`run_opensta.ps1` refuses to run without all four inputs and reports the exact
missing piece. Attempt log
`logs/head75864fb_opensta_attempt_20261130-201639.log`:

```
sta: MISSING
liberty: MISSING
netlist: MISSING
RESULT: BLOCKED
MISSING: OpenSTA (sta.exe)
MISSING: timing liberty file (-Liberty <cells.lib>)
MISSING: mapped gate-level netlist (-Netlist <netlist.v>)
timingStatus=unknown; no timing numbers produced.
```

**timingStatus = unknown.** Missing: (1) an OpenSTA binary, (2) a target
`.lib`/`.liberty`, (3) a gate-level netlist mapped to that library. None exist
in this repository or the installed suite. No timing/area/fmax number is
claimed.

## Icarus sanity checks

- `run_iverilog_elab.ps1`: **PASS** on all 25 files; only known Icarus
  "sorry" messages (constant selects in `always_*`, ignored `unique`).
- `run_iverilog_tb.ps1`: **PASS**, all four scenarios:
  - `COMPLETE_BOOT done=1 K=2010 H=0 writes=21 overlay=0`
  - `COMPLETE_BOOT_FETCH addr=2010 data=1a7ffb038602 overlay=0`
  - `COMPLETE_HELLO chars=3 2d 42 fe K=1001 H=1 retired=2`
  - `COMPLETE_MMU A=112233445566 MEM[C00]=112233445566 active=1 fault=0`
  - `COMPLETE_IRQ ack=1 vector=141 K=501 ret=1000 sup=1`
- Existing `archive/synth/soc/run_iverilog_elab.ps1`: **FAIL** because
  `archive/synth/soc/besm6_soc.f` is stale — it omits `besm6_mmu.sv`,
  `besm6_irq_ctrl.sv`, `besm6_supervisor.sv`, which `besm6_soc_top` now
  instantiates (`Unknown module type`, 4 errors). The unit test
  `tests.test_besm6_soc` uses its own correct list and **PASSES** (6 tests).
  Fix if desired: add those three files to `archive/synth/soc/besm6_soc.f`.

## Ordered next actions

1. **RTL:** replace the 29 `return` statements with function-name assignment
   (`fpu`, `math`, `print`). This unblocks the canonical Yosys run.
2. **RTL:** move the `sup_service_*` declarations above their assigns in
   `besm6_periph_bridge.sv` (Verilator error), or document a narrowly scoped
   waiver until fixed.
3. **RTL:** remove default values from input ports (or adjust the flow) so
   sv2v does not emit illegal `input reg`; then bound the variable loops in
   `math`/`print`.
4. **RTL:** fix the two-process media writes and review the three
   combinational loops.
5. **Tooling:** install OpenSTA + a real cell library, map with Yosys
   `abc -liberty`, then run `run_opensta.ps1` and replace the placeholder SDC.

Do not claim mapped synthesis, area, µm² or timing until steps 1-5 produce real
tool output. The 218,153/180,831 generic cell counts above are not area or fmax
results; the current Verilator count is 0, but that is a lint result only.
