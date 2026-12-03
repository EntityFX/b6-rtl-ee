# CPU-only synthesis/lint baseline

Baseline for the `besm6_core` CPU only. It exists to answer three questions
without pulling in the machine wrapper or the math/print/media services:

1. Does the CPU-only source set parse and elaborate?
2. What do Yosys `check` and Verilator lint report (latches, multiple drivers,
   unconstrained nets)?
3. What is the smallest realistic next step before a mapped synthesis run?

This is **not** a technology-mapped synthesis flow. No cell counts, area or
fmax numbers are produced or claimed.

## Working-tree follow-up (30.11.2026)

The portable OSS CAD Suite is now available under
`%TEMP%\opencode\oss-cad\oss-cad-suite`. On the later uncommitted working
tree, `run_verilator_lint.ps1` completed with **29 width warnings**
(`-Wno-fatal`; not clean lint). After replacing FPU early returns, the current
`run_yosys.ps1` gets past the FPU package but Yosys 0.71+140 fails on `import`
at `besm6_decoder.sv:59`, before hierarchy/check/stat. With the Yosys `slang`
plugin and explicit asynchronous reset/synchronous clear, the reproducible
`pwsh -NoProfile -File archive/synth/cpu/run_slang_check.ps1` completes CPU
hierarchy/opt/check/stat with **0 check problems**. This is word-level
elaboration, not mapped synthesis or timing closure. The tool status and
results below describe the earlier run, not the current environment.

## Earlier tool status (2026-11-30, before portable install)

Detection command:

```powershell
pwsh -NoProfile -File archive/synth/cpu/detect_tools.ps1
```

| Tool | Status | Version / path |
| --- | --- | --- |
| Yosys | **missing** | not on `PATH`, not in the checked fallback locations |
| Verilator | **missing** | not on `PATH`, not in the checked fallback locations |
| Icarus Verilog | **available** | 12.0 (devel) s20150603, `%TEMP%\iverilog-portable\app\bin\iverilog.exe` |
| sv2v | **missing** | not on `PATH`, not in the checked fallback locations |

No tool was installed or downloaded while producing this baseline.

## Files

| File | Purpose |
| --- | --- |
| `besm6_cpu.f` | CPU-only source list, paths relative to the repo root. Also usable by `verilator -f`. |
| `yosys_cpu.ys` | `read_verilog -sv` -> `hierarchy -check -top besm6_core` -> `proc` -> `opt` -> `check` -> `stat`. |
| `run_yosys.ps1` | Resolves Yosys, cross-checks the `.f`/`.ys` source sets, writes `logs/yosys_cpu_<stamp>.log`. |
| `run_verilator_lint.ps1` | `--lint-only -Wall` with the documented waivers; writes `logs/verilator_lint_<stamp>.log`. |
| `run_iverilog_elab.ps1` | Icarus parse/elaboration of the same list; writes a log and `.vvp`. |
| `detect_tools.ps1` | Reports Yosys/Verilator/Icarus/sv2v availability (never installs). |
| `logs/` | Generated logs, `.vvp` and Verilator build dirs; kept untracked by `logs/.gitignore` (`*.log` is also ignored repo-wide). |

Source order is `pkg, decoder, alu, address_unit, arch_regs, control,
extracode, memory_if, core`. `besm6_pkg.sv` includes `besm6_fpu.sv` (CPU
floating arithmetic), so `sv/rtl` must be an include directory;
`besm6_fpu.sv` is not listed separately, matching `sv/rtl/besm6_rtl.f`.
`besm6_core.sv` also includes `besm6_extracode.sv`; the include guard makes
the explicit listing safe.

## Exact commands

Run from the repository root.

### Icarus: parse + elaboration (available today)

```powershell
pwsh -NoProfile -File archive/synth/cpu/run_iverilog_elab.ps1
```

POSIX equivalent:

```bash
iverilog -g2012 -Wall -I sv/rtl -s besm6_core -o /tmp/besm6_cpu.vvp \
  $(grep -E '^sv/' archive/synth/cpu/besm6_cpu.f)
```

### Yosys: elaboration + `check` + generic `stat`

```powershell
pwsh -NoProfile -File archive/synth/cpu/run_yosys.ps1
# or, if yosys is not on PATH:
pwsh -NoProfile -File archive/synth/cpu/run_yosys.ps1 -Yosys C:\tools\oss-cad-suite\bin\yosys.exe
```

Direct invocation:

```bash
mkdir -p archive/synth/cpu/logs
yosys -l archive/synth/cpu/logs/yosys_cpu.log -s archive/synth/cpu/yosys_cpu.ys
```

### Verilator: lint only

```powershell
pwsh -NoProfile -File archive/synth/cpu/run_verilator_lint.ps1
# strict mode: warnings become a non-zero exit code
pwsh -NoProfile -File archive/synth/cpu/run_verilator_lint.ps1 -Strict
```

Direct invocation (default `-Wno-fatal` so all findings are collected):

```bash
verilator --lint-only -Wall --top-module besm6_core \
  -f archive/synth/cpu/besm6_cpu.f --Mdir archive/synth/cpu/logs/verilator_obj \
  -Wno-fatal \
  -Wno-DECLFILENAME -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM -Wno-PINCONNECTEMPTY
```

## Earlier results (before portable install)

### Icarus (run 2026-11-30)

`RESULT: PASS` - the 9-file CPU-only set parses and elaborates around
`besm6_core`. 0 errors, 0 warnings. Icarus emits 27 `sorry:` notes from its
`vvp` target, which are simulator limitations, not RTL errors:

- 18 x `constant selects in always_* processes are not currently supported`
  (`besm6_alu.sv:23`, `besm6_core.sv:702/735`);
- 9 x `Case unique/unique0 qualities are ignored`
  (`besm6_decoder.sv:128`, `besm6_alu.sv:38`, `besm6_core.sv:687/705/725/741/759/775/806`).

Elaboration success is the only claim this run supports.

### Yosys (blocked)

Not run: no Yosys installation was found. Therefore there is **no** Yosys
elaboration result, `check` result, latch/multiple-driver/unconstrained
report, cell count or fmax. `run_yosys.ps1` exits 127 with a `BLOCKED:` note.

### Verilator (blocked)

Not run: no Verilator installation was found. Therefore there is **no** lint
report. `run_verilator_lint.ps1` exits 127 with a `BLOCKED:` note.

### Latches / multiple drivers / unconstrained nets

No tool result is available. A manual read of the CPU-only `always_comb`
blocks shows explicit defaults before every `case` (`besm6_alu.sv`,
`besm6_address_unit.sv`, `besm6_core.sv`, `besm6_decoder.sv`) and clocked
state in `always_ff`, so no obvious latch source was found. This is an
observation, not a synthesis check. Multiple-driver and unconstrained-net
status remains unknown until Yosys `check` or Verilator lint runs.

## Verilator waivers

Keep the waiver list short; remove an entry when the underlying issue is fixed.

| Waiver | Reason |
| --- | --- |
| `-Wno-DECLFILENAME` | `besm6_pkg.sv` also defines `besm6_fpu_pkg` via an include. Renaming would break the single-package compile list used by simulation. |
| `-Wno-UNUSEDSIGNAL` | Debug/observability ports are intentionally unused by the CPU top (for example `reg_observed_o`). |
| `-Wno-UNUSEDPARAM` | Reserved ISA/encoding constants in `besm6_pkg` / `besm6_fpu_pkg`. |
| `-Wno-PINCONNECTEMPTY` | `besm6_core` intentionally leaves `reg_observed_o` open. |

Deliberately **not** waived: `LATCH`, `MULTIDRIVEN`, `UNDRIVEN`, `WIDTH`,
`CASEINCOMPLETE`. Those are the findings this baseline is meant to surface.

## Blockers (current working tree)

1. **Yosys frontend failure.** The current Yosys run stops on `import` at
   `besm6_decoder.sv:59`; `run_slang_check.ps1` uses the Slang plugin instead
   and completes a structural word-level `check`.
2. **Lint warnings remain.** The CPU-only Verilator run reports 29 width
   warnings with `-Wno-fatal`; they have not been individually resolved.
3. **No mapped synthesis.** Even if Yosys succeeds, `yosys_cpu.ys` stops after
   `proc/opt/check/stat`. A cell count or fmax claim requires a technology
   library and a real `synth`/`abc`/STA run, which this baseline does not do.

## Top-3 RTL changes needed before CPU synthesis

These are the changes most likely to make a first mapped synthesis run
feasible. They were based on static inspection plus Icarus elaboration before
the later Yosys/Verilator attempts; treat them as priorities, not as proof of
timing or area.

1. **Take the floating block off the single-cycle combinational path.**
   `besm6_core.sv:696` calls `fpu_exec()` unconditionally, and
   `besm6_fpu.sv` elaborates every operation: 64-bit `*` in `me_multiply`
   (lines 211-212) and a 40-iteration restoring division loop in `nr_div`
   (line 257), plus 48-bit pack/unpack/count loops. All of it is built for
   every instruction and muxed by `d_fp_op`, so expect a very large cone,
   long synthesis and no timing closure. Move the FPU behind an op-gated or
   multi-cycle unit (or split integer/FPU paths) before mapping.
2. **Remove default values from `besm6_core` input ports.**
   `besm6_core.sv:59-77,97-98` use `input logic ... = <constant>`. This is
   legal SystemVerilog and fine for Icarus/Verilator, but stricter/older
   synthesis frontends may reject it or silently ignore it. Drive tie-offs
   from the parent wrapper, or make them parameters, before the first Yosys
   run. This is the most likely first elaboration error.
3. **Flatten unpacked register arrays and the dual variable write ports.**
   `besm6_arch_regs.sv:68` (`m_q[1:15]`), `besm6_core.sv:196-198`
   (`m_regs`/`m_read`/`m_flat`) and `besm6_memory_if.sv:27` (`store_q[0:7]`)
   rely on unpacked arrays with variable indexing; `besm6_arch_regs.sv:136-141`
   has two variable-index writes to `m_q` in one `always_ff`. This can be
   inferred as registers with large muxes, or as a memory with conflicting
   write ports, depending on the tool. Use packed vectors plus explicit
   read/write muxes (or merge to one write port) to make the inferred
   structure portable and predictable.

## Notes

- `archive/synth/cpu/logs/` is local build output; `archive/synth/cpu/logs/.gitignore` keeps
  generated logs, `.vvp` files and Verilator build dirs untracked.
- The Yosys script and the `.f` list must be edited together.
  `run_yosys.ps1` refuses to run if their source sets differ.
- `archive/synth/cpu` deliberately contains no machine wrapper, `xc_wrapper`,
  math/print/media, RAM or testbench sources.
