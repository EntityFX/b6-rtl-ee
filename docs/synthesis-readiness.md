# Synthesis / STA readiness

Date: 2026-12-01; current-tree update: 2026-12-02. Scope:
`besm6_soc_complete_top` and the current RTL source set. This is a readiness
audit and a fail-closed scaffold, **not** a synthesis, STA, area, fmax, CDC/RDC
or hardware-signoff result. The audit tables remain the `a81ba8f` snapshot;
current-tree facts are marked separately.

## Status at a glance

| Item | Status |
| --- | --- |
| Full-top Slang structural check | **PASS** on the audit snapshot: 0 errors, 1 warning, 0 problems |
| Verilator full-top lint | **0 warnings** on the current tree (`c577dcf`, media width cleanup), 0 `%Error`; historical 180 at audit `a81ba8f`, 204 before cleanup |
| Native Yosys frontend | **FAIL**: `import` at `sv/rtl/besm6_decoder.sv:59` |
| OpenSTA (`sta`) | **MISSING** |
| Timing liberty | **MISSING** |
| Mapped gate-level netlist | **MISSING** |
| Generic SoC netlist (Yosys/ABC) | **218,153 generic cells** (not a mapped netlist, not µm²/fmax) |
| Generic CPU netlist (Yosys/ABC) | **180,831 generic cells / 1,238 FF** (not a mapped netlist) |
| Non-placeholder target SDC | **MISSING** (only the old placeholder SDC) |
| **STA actually run** | **No** |
| **Timing/area/fmax claim** | **None** |

The structural numbers above were produced from a pristine
`git archive a81ba8f` tree, because the shared working tree moved during the
audit (it reached `91c286c`, then `8198e4f`, with uncommitted RTL edits).
Do not attribute the current live-tree logs to `a81ba8f`. Re-run after the
tree settles.

The current tree's Verilator count is **0**, after the media width cleanup at
`c577dcf`. The 180/204 warning figures retained in the audit sections are
historical snapshots, not the current status. The generic cell/FF counts above
come from a word-level Yosys/ABC attempt; they are not LUTs, µm² or fmax and do
not produce a mapped-netlist or STA result.

## Tool audit

Reproduce with:

```powershell
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Json
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict   # exits 127 until the gate is ready
```

The portable tools live under the user TEMP directory; no system-wide change
was made. `audit_synth_tools.ps1` sets `YOSYSHQ_ROOT`, `VERILATOR_ROOT` and the
suite `bin`/`lib` paths only for its own process.

| Tool | Status | Exact version | Path |
| --- | --- | --- | --- |
| Yosys | available | `0.71+140` (git `0aea618d4`) | `%TEMP%\opencode\oss-cad\oss-cad-suite\bin\yosys.exe` |
| Yosys Slang plugin | available | slang `12.1.0+42710c788` | loaded with `yosys -m slang` |
| Slang standalone | available | `12.1.0+42710c788` | suite `bin\slang.exe` |
| Verilator | available | `5.055 devel` (`v5.054-449-g0697660a6`) | suite `bin\verilator_bin.exe` |
| sv2v | available | `0.0.13` | `%TEMP%\opencode\sv2v\sv2v-Windows\sv2v.exe` |
| Icarus (project baseline) | available | `12.0 (devel)` | `%TEMP%\iverilog-portable\app\bin\iverilog.exe` |
| Icarus (suite) | available | `14.0 (devel)` | suite `bin\iverilog.exe` |
| SBY | available | `v0.71-7-gb21f778` | suite `bin\sby.exe` |
| nextpnr-ice40 | available | `0.11.1-134-ge8cf7979` | suite `bin\nextpnr-ice40.exe` |
| ABC | available | `1.01` (compiled 2026-11-28) | suite `bin\yosys-abc.exe` |
| **OpenSTA** | **MISSING** | — | not shipped in the Windows OSS CAD Suite 20261130 build |
| **Liberty** | **MISSING** | — | no timing `.lib`/`.liberty` under `synth/`, `chips/`, `chip_specs/` or the suite share tree |
| **Mapped netlist** | **MISSING** | — | none under `synth/` |
| Vivado | MISSING | — | not on PATH or in the usual install roots |
| Quartus | MISSING | — | not on PATH |
| WSL / Docker | MISSING | — | no fallback Linux OpenSTA path |

Search scope for `.lib`/`.liberty`: the repository (including `synth/`,
`chips/`, `chip_specs/`) and the OSS CAD Suite `share/`. A wider user-profile
recursive search timed out; absence in the project and tool suite is the
relevant fact for this gate.

The suite source is
`https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-11-30/oss-cad-suite-windows-x64-20261130.tgz`.
The project tests deliberately keep using portable Icarus 12.0, not the suite
Icarus 14.0.

## First reproducible next step

Today the reproducible result is a clean blocker:

```powershell
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict
# exit 127: first mapped-netlist gate is not ready
```

The first real work item is therefore external to the RTL: choose the target,
obtain a matching liberty file and a working OpenSTA binary, then fill
`synth/complete/targets/<target>.json`.  Until those inputs exist, every
attempt to produce timing numbers is expected to stop at `RESULT: BLOCKED`.

## What was actually run

From the pristine snapshot root
`%TEMP%\opencode\b6-a81ba8f\tree`:

```powershell
pwsh -NoProfile -File synth/complete/run_slang_check.ps1
pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1
pwsh -NoProfile -File synth/complete/run_yosys.ps1
```

Results:

| Command | Exit | Evidence |
| --- | --- | --- |
| `run_slang_check.ps1` | 0 | `Build succeeded: 0 errors, 1 warning`; `check -assert` found `0 problems` |
| `run_verilator_lint.ps1` | 0 | historical audit snapshot `a81ba8f`: 180 warnings (125 `WIDTHEXPAND`, 55 `WIDTHTRUNC`); current tree is 0 warnings |
| `run_yosys.ps1` | 1 | `sv/rtl/besm6_decoder.sv:59: ERROR: syntax error, unexpected TOK_IMPORT` |

The single full-top Slang warning is (CPU-only Slang is 0 warnings / 0
problems):

```text
sv\rtl\besm6_media.sv:1121: Warning: asynchronous load value missing for variable
  '\u_xc.u_media.p_attach.i'
```

No simulation, testbench, mapping or STA command was run during this audit.
The Slang and Verilator checks only read and elaborate RTL.

The live-tree logs `synth/complete/logs/*_20261201-151234.log` belong to a
moving, dirty working tree and must not be presented as `a81ba8f` evidence.
The snapshot logs are outside the repository and are reproducible with the
commands above.

## First mapped-netlist gate: exact required inputs

The gate is implemented by `synth/complete/run_sta.ps1`. It refuses to run
unless every item below is present and valid.

### 1. A completed target manifest

Copy `synth/complete/targets/target.example.json`, fill it, and keep it
reviewable. Required decisions:

- `targetName`, `kind` (`asic` or `fpga`);
- `top` and `netlist.topModule` (both `besm6_soc_complete_top` unless a
  wrapper is deliberately introduced);
- `technology.libraryId`, `technology.corner`, `technology.libertyFiles`;
- for `kind=asic`: `technology.voltageV` and `technology.temperatureC`;
- for `kind=fpga`: `technology.device`, `technology.package`,
  `technology.speedGrade`;
- `netlist.path`, `netlist.producer`, `netlist.producerVersion`,
  `netlist.mapped = true`;
- `constraints.sdc`, clock name/period/uncertainty/transition, clock source,
  reset port/style/synchronizer/false-path policy, input/output delays, input
  transition, output load;
- `blackBoxPolicy.mode` plus modules/justification when not `synthesize-all`;
- `memoryPolicy.sram`, `bootRom`, `mediaImage`, `scratchArrays`;
- `tool.opensta` (optional path; otherwise resolved from PATH/known locations).

`target.example.json` intentionally contains nulls. Passing it to
`run_sta.ps1` produces `RESULT: BLOCKED` and the exact missing field list.

### 2. A real liberty file

The liberty file(s) must match the cells instantiated by the netlist. The gate
checks that each file exists and contains a Liberty `library (...)` declaration.
Generic Yosys cells are rejected:

```text
$_AND_, $_DFF_, $_MUX_, $_NOT_, $_OR_, $_XOR_
```

A `.lib` that does not correspond to the netlist is not a usable input.

### 3. A mapped gate-level netlist

The netlist must:

- declare `module besm6_soc_complete_top` (or the manifest `top`);
- be produced by a real mapping step (`yosys` + `abc -liberty`, Vivado,
  Quartus, ...);
- contain no generic Yosys `$_*` cells;
- link against the supplied liberty file, including any black boxes.

At audit time the repository has no such file.

### 4. Target constraints

Generate from the tokenised template:

```powershell
pwsh -NoProfile -File synth/complete/New-TargetSdc.ps1 `
  -TargetSpec synth/complete/targets/<target>.json
```

The generated SDC must contain real values, not the old
`synth/complete/besm6_complete.sdc` placeholder (100 MHz, 0.25 ns
uncertainty, 2 ns I/O delays). `run_sta.ps1` rejects files containing
`PLACEHOLDER`, `TODO`, `TBD` or unresolved `@TOKEN@` text.

The first-gate template applies one uniform I/O budget. That is not a signoff
constraint set: the top has SRAM, external DMA/service, media-image, UART, IRQ
and debug interfaces with different board requirements.

### 5. OpenSTA

A working `sta` executable. The Windows suite does not include one. There is
no WSL or Docker fallback on this machine. Installing or building OpenSTA is
a separate prerequisite; the repository does not vendor it.

### 6. Black-box policy for hosted math/print/media

The hosted blocks are:

| Module | Instance path in the complete top |
| --- | --- |
| `besm6_math` | `u_xc.u_math` |
| `besm6_print` | `u_xc.u_print` |
| `besm6_media` | `u_xc.u_media` |

Allowed manifest modes:

- `synthesize-all` — no RTL black boxes. This is the only mode that can
  support a claim that hosted-service logic was timed.
- `hosted-services` — black-box the three modules above. The first gate may
  use this to bound runtime, but the resulting report excludes those paths
  and must say so.
- `explicit-module-list` — list every black box plus a justification.

Black boxes do not remove the need to link the rest of the netlist to the
liberty file. A black-boxed run is not full-design timing closure.

### 7. Memory mapping policy

- Main SRAM: top-level `sram_*` ports; normally `external-top-ports`.
- Media image: top-level `media_mem_*` ports; normally `external-top-ports`.
- Boot ROM: constant `localparam` image and `case` function; no `$readmemh`
  and no initial block. Normally `inferred-rom` or `constant-logic`.
- Scratch arrays: `besm6_math` formatting buffers (64 bytes x 3),
  `besm6_print` line buffer (128 bytes), memory-controller queue, MMU page
  tables. Policy must choose `inferred-distributed-ram`,
  `inferred-block-ram` or `technology-macro`.

If block RAM or a technology macro is required, its liberty/model and wrapper
are part of the gate inputs. The current top deliberately leaves the large
SRAM and media image outside the RTL, so no external SRAM macro is needed for
a first gate.

## Commands and expected failure today

```powershell
# Tool audit; exits 0, shows what is missing.
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1

# Strict readiness; exits 127 today.
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict

# Fail-closed STA gate; exits 127 today.
pwsh -NoProfile -File synth/complete/run_sta.ps1

# Same with the incomplete example manifest: lists every missing field.
pwsh -NoProfile -File synth/complete/run_sta.ps1 `
  -TargetSpec synth/complete/targets/target.example.json -PreflightOnly

# Once a real manifest exists:
pwsh -NoProfile -File synth/complete/New-TargetSdc.ps1 `
  -TargetSpec synth/complete/targets/<target>.json
pwsh -NoProfile -File synth/complete/run_sta.ps1 `
  -TargetSpec synth/complete/targets/<target>.json -PreflightOnly
pwsh -NoProfile -File synth/complete/run_sta.ps1 `
  -TargetSpec synth/complete/targets/<target>.json
```

`synth/complete/run_opensta.ps1` remains in the tree as a legacy diagnostic.
It checks for four files but does **not** enforce a target manifest, reject the
placeholder SDC, or require a mapped (non-`$_*`) netlist.  It is not the
readiness gate and must not be used for a timing claim.  Use `run_sta.ps1`.

`run_sta.ps1` exit codes:

| Code | Meaning |
| --- | --- |
| 0 | STA completed and the report contains slack values |
| 3 | OpenSTA exited 0 but no slack report was produced |
| 127 | Blocked in preflight (missing/invalid input) |
| other | OpenSTA failed; see the log |

Exit 0 still means “a report was produced”, not “timing is closed”.

## Dependency-ordered checklist

Effort ranges are rough and include verification, not just tool time.

| # | Task | Depends on | Rough effort | Exit criterion |
| --- | --- | --- | --- | --- |
| 0 | Freeze/rebase a clean snapshot; rerun structural checks | — | 0.25–0.5 d | Results attributable to one commit |
| 1 | Choose FPGA device or ASIC library; acquire matching liberty/models | 0 | 0.5–2 d | `technology.libertyFiles` and corner recorded |
| 2 | Install or build OpenSTA for Windows (or establish a supported Linux path) | 0 | 0.5–1.5 d | `sta -version` succeeds |
| 3 | Collect board clock/reset/I/O budgets; fill manifest; generate SDC | 1 | 0.5–1 d | `run_sta.ps1 -PreflightOnly` reaches only the netlist/STA checks |
| 4 | Map the netlist (`read_slang` + `synth` + `abc -liberty`, or vendor flow) | 1, 3 | 1–3 d | Netlist declares the top, has no `$_*` cells |
| 5 | Decide and record black-box/memory policy for the first gate | 1, 3 | 0.25–0.5 d | Manifest policy complete |
| 6 | Run the gate; triage link, unconstrained-path and clock/reset issues | 2, 4, 5 | 1–3 d | STA report exists; limitations documented |
| 7 | Fix RTL or constraints exposed by STA | 6 | 2–10+ d | Re-run with no unexplained paths |
| 8 | CDC/RDC, multi-corner, reset-domain, back-annotation and hardware signoff | 6, 7 | outside this gate | Separate evidence |

The shortest path on this machine is an ASIC-style open-source flow
(Yosys + OpenSTA + a matching open-cell liberty), because no Vivado, Quartus
or OpenSTA is installed. An FPGA flow still needs a real timing model; a
vendor place-and-route report is a different claim.

## Explicit non-claims

- No mapped synthesis, technology mapping, area, µm² or fmax result exists.
  The 218,153-cell SoC and 180,831-cell/1,238-FF CPU figures are generic
  Yosys/ABC counts, not mapped area.
- No OpenSTA run has been performed; `timingStatus=unknown`.
- The Slang `check -assert` pass is word-level structural evidence only.
  It does not prove timing, reset-domain correctness or synthesizability.
- The historical 180/204 Verilator warning counts are not current; the current
  tree reports 0 warnings (`c577dcf`). This is a lint result, not coverage or
  timing closure; residual P1/P2 design risks remain in
  `docs/rtl-quality-backlog.md`.
- The native Yosys failure at `besm6_decoder.sv:59` is a frontend limitation,
  not proof that the design is unmappable. The Slang plugin path is the
  current way past it.
- Native MONSYS OS boot is out of scope; FPGA/board bring-up and a physical
  tape controller are also excluded.
- Nothing here is a hardware boot, board bring-up or silicon signoff result.

## Files added by this readiness work

- `synth/complete/run_sta.ps1` — fail-closed STA gate.
- `synth/complete/New-TargetSdc.ps1` — manifest-to-SDC generator.
- `synth/complete/audit_synth_tools.ps1` — repeatable tool/input audit.
- `synth/complete/constraints/besm6_soc_complete.sdc.in` — tokenised SDC template.
- `synth/complete/constraints/README.md` — constraint workflow.
- `synth/complete/constraints/generated/.gitignore` — generated SDCs are build output.
- `synth/complete/targets/target.example.json` — intentionally incomplete manifest.
- `synth/complete/targets/README.md` — required decisions and enums.
- `docs/synthesis-readiness.md` — this document.

No RTL, testbench, test, existing doc or source-list semantics were changed.
No commit was made.
