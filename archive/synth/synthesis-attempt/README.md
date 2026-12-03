# Generic synthesis attempt: what OSS tools can and cannot produce

Status: **mapped synthesis and STA remain BLOCKED**. A bounded *generic*
gate-level netlist was produced and read back cleanly. It is **not** a
technology-mapped netlist and has no timing, area (um²) or fmax meaning.

- Date: 01.12.2026
- HEAD: `3c3fb19`
- Frozen snapshot: `git archive 3c3fb19` extracted to
  `%TEMP%\opencode\b6-synth-3c3fb19` (no working-tree edits used)
- Scope: this attempt only added new files under
  `archive/synth/synthesis-attempt/`; it did not edit RTL/tests/docs/tools and
  did not commit. (Other agents' working-tree edits were not used: the snapshot
  is `git archive 3c3fb19`.)

## Answer to the core question

Yosys can emit its **internal generic gate cells** (`$_AND_`, `$_OR_`,
`$_XOR_`, `$_MUX_`, `$_DFF_*`, ...) without any Liberty file. That is a
*generic gate-level / structural* netlist, **not technology mapping**:

- no standard-cell library is selected;
- no cell area (µm²), no fmax, no slack, no power;
- OpenSTA cannot link it without a matching library;
- `synth/complete/run_sta.ps1` rejects it by design (it contains `$_AND_` etc.).

So the honest result is: **generic/structural netlist, not a mapped netlist.**

What actually worked:

| Flow | Result |
| --- | --- |
| Yosys + Slang, CPU-only (`besm6_core`), lean generic flow | **PASS** (generic cells, readback clean) |
| Yosys + Slang, full SoC, `synth -noabc` | **FAIL** — `0xC00000FD` stack overflow in SAT `share` after ~2 h 50 min |
| Yosys + Slang, full SoC, lean flow | **FAIL** — exit 3 inside `techmap` (192-bit math lowering) |
| Same, 64 MiB-stack Yosys binary | **FAIL** — identical exit 3, so not stack depth |
| sv2v → native Yosys, full SoC, hosted services black-boxed | **PASS** (generic cells, readback clean) |

Yosys + Slang **flattens the whole SoC to one module**, so the hosted services
cannot be black-boxed after elaboration. The bounded full-SoC result therefore
uses the `sv2v` frontend (hierarchy preserved) and black-boxes
`besm6_math`, `besm6_print`, `besm6_media`.

## Toolchain

| Tool | Version / status |
| --- | --- |
| Yosys | 0.71+140 (git 0aea618d4) |
| Yosys Slang plugin | slang revision 12.1.0+42710c788 |
| sv2v | v0.0.13 |
| ABC (`yosys-abc`) | 1.01 (available, **not used**: no Liberty input) |
| OpenSTA (`sta.exe`) | **MISSING** |
| Liberty `.lib` / `.liberty` | **MISSING** (searched repo, suite, `C:\tools`) |

## Reproduce

### 0. Frozen snapshot

```powershell
$dest = "$env:TEMP\opencode\b6-synth-3c3fb19"
New-Item -ItemType Directory -Force $dest | Out-Null
git archive 3c3fb19 | tar -x -C $dest
```

### 1. CPU-only Yosys + Slang generic netlist (PASS)

Run from the snapshot root:

```powershell
yosys -Q -m slang -l cpu_generic_lean.log -p `
 "read_slang -j 1 --unroll-limit 16000 --single-unit -f archive/synth/cpu/besm6_cpu.f --top besm6_core; hierarchy -check -top besm6_core; proc; opt -full; memory_map; opt; techmap; opt; check; stat; stat -tech cmos; write_verilog -noexpr -noattr besm6_cpu_generic_gates.v"
```

Result: exit 0; `check` reported 0 problems.

- Generic cells: **180,831**
  (`$_AND_` 47,820, `$_MUX_` 72,523, `$_OR_` 28,409, `$_XOR_` 22,536,
  `$_NOT_` 8,305, `$_DFFE_PP0P_` 1,202, `$_DFF_PP0_` 36)
- `stat -tech cmos` estimate: **1,614,692 transistors** (excludes memory
  macros; not µm²)
- Netlist: `artifacts/besm6_cpu_generic_gates.v`, 19,985,896 bytes,
  SHA256 `CE9EFA457E7E51846BF1A20CEA33063EB70822A9B1A007F9C315E95FA7BEDDAF`
- Readback with Yosys `share/yosys/simcells.v`: 0 problems
  (`logs/verify_cpu_netlist_readback.log`)

### 2. Full-SoC Yosys + Slang, default generic flow (BLOCKED)

```powershell
yosys -Q -m slang -l full_generic_final.log -p `
 "read_slang -j 1 --unroll-limit 16000 --single-unit -f synth/complete/besm6_complete.f --top besm6_soc_complete_top; hierarchy -check -top besm6_soc_complete_top; synth -top besm6_soc_complete_top -noabc; stat; check; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_gates.v"
```

- Exit: `-1073741571` (`0xC00000FD`, Windows stack overflow)
- Last pass: `3.13 SHARE` (SAT-based resource sharing)
- No netlist written; full log was 20,516,081 bytes
- Excerpt: `logs/default_synth_share_crash_excerpt.log`

Lean flow (skips `fsm`/`share`/`alumacc`):

```powershell
yosys -Q -m slang -l full_generic_lean.log -p `
 "read_slang ...; hierarchy -check -top besm6_soc_complete_top; proc; opt -full; memory_map; opt; techmap; opt; check; stat; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_gates.v"
```

- Exit: `3` (process aborted inside `TECHMAP`, no `ERROR:` line, no netlist)
- Failure point: lowering 192-bit `$mul`/`$div` arithmetic from
  `besm6_math` (`pow10_192` and friends)
- 64 MiB-stack binary reproduces the identical exit 3
- Excerpts: `logs/full_slang_techmap_abort_excerpt.log`,
  `logs/full_slang_techmap_abort_stack64_excerpt.log`

Why no black-box workaround in this flow: `read_slang` produced exactly
**one module** (`besm6_soc_complete_top`), so `blackbox besm6_math` has no
module to act on (`logs/slang_module_list.log`).

### 3. Full SoC, sv2v → native Yosys, hosted services black-boxed (PASS, bounded)

```powershell
# From the snapshot root:
$files = Get-Content synth/complete/besm6_complete.f |
  ForEach-Object { $_.Trim() } |
  Where-Object { $_ -match '^sv/.*\.sv$' }
sv2v -I sv/rtl @files > all_sv2v.v

yosys -Q -l generic_bb_sv2v.log -p `
 "read_verilog -sv all_sv2v.v; hierarchy -check -top besm6_soc_complete_top; blackbox besm6_math; blackbox besm6_print; blackbox besm6_media; proc; opt -full; memory_map; opt; techmap; opt; check; stat -hierarchy; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_bb_sv2v.v"
```

Result: exit 0; `check` reported 0 problems; netlist read back with
`simcells.v` + generated blackbox stubs: 0 problems.

- Generic cells including submodules: **218,153**
  (218,150 generic cells + 3 black-box service instances)
  - `$_AND_` 59,287
  - `$_MUX_` 79,857
  - `$_OR_` 40,371
  - `$_XOR_` 23,223
  - `$_NOT_` 9,772
  - `$_DFFE_PP0P_` 5,002
  - `$_DFF_PP0_` 377
  - `$_DFFE_PP1P_` 97
  - `$_ALDFFE_PPP_` 162
  - `$_DFF_PP1_` 2
- `stat -tech cmos` estimate for the top: **1,854,452 transistors**
  (excludes `besm6_math`/`besm6_print`/`besm6_media`; not µm²)
- Netlist: `artifacts/besm6_soc_complete_generic_bb_gates.v`, 35,370,833 bytes,
  SHA256 `8610931432B975D39AF106EC204E4D2082FFC3C5AA4CDC2577F7424B2BBA0B7B`
- Blackbox stubs: `artifacts/blackbox_stubs.v`
- Logs: `logs/generic_bb_sv2v.log`,
  `logs/verify_netlist_readback.log`

Caveats that belong with those numbers:

- Hosted `math`, `print`, `media` logic is **not synthesized**; it is a
  black box, matching the `hosted-services` policy described in
  `synth/complete/targets/README.md`. This is a bounded first gate, not
  full-design closure.
- The netlist contains Yosys internal cells; reading it requires
  `share/yosys/simcells.v` (or a Yosys-aware flow). It is not a standalone
  Verilog netlist for OpenSTA.
- Synthesis warnings: 17 (memory inferred as registers, two non-constant
  async reset values). `sv2v` warned once about a 48-bit literal
  truncation at `besm6_core.sv:926`. These are not resolved by this attempt.
- The transistor count is Yosys's built-in CMOS estimate, not a library
  area and not a wire-load/frequency model.

## Strict gate is still blocked

```powershell
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict
# exit 127
# OpenSTA: MISSING
# Liberty: MISSING
# Mapped netlist: MISSING
# Target SDC: MISSING (only placeholder)
# mappedGateReady: false
```

The generic netlist is explicitly rejected by the STA gate:

```powershell
pwsh -NoProfile -File synth/complete/run_sta.ps1 -AllowUnrecordedPolicy `
  -PreflightOnly -NoLog `
  -Netlist archive/synth/synthesis-attempt/artifacts/besm6_soc_complete_generic_bb_gates.v
# RESULT: BLOCKED; exit 127
# MISSING: OpenSTA (sta.exe)
# MISSING: timing liberty file (-Liberty <cells.lib>)
# MISSING: mapped netlist (contains generic Yosys $_DFF_ cells; run abc -liberty first)
# MISSING: target SDC (-Sdc <target.sdc>); the old placeholder SDC is not accepted
# timingStatus=unknown; no timing/area/fmax numbers produced.
```

## Smallest missing external inputs for real mapped synthesis + STA

1. **Target technology Liberty** (`.lib`/`.liberty`, all required corners) and
   memory macro models, plus the target-technology decision recorded in a
   completed manifest. This is the smallest single missing input for mapping.
2. **OpenSTA `sta.exe`** for Windows. It is not in the installed OSS CAD Suite.
3. **A mapped netlist** produced with `abc -liberty` (or another mapper) to
   that library. On the current full flat Slang netlist, `techmap` aborts
   before ABC on the 192-bit math; that needs a source-level hierarchy/
   black-box fix or a flow that maps that arithmetic differently.
4. **A non-placeholder SDC and completed target manifest** (real clock, I/O,
   reset policy, memory policy, black-box policy). The current
   `besm6_complete.sdc` is a placeholder and is rejected.

Only then can `synth/complete/run_sta.ps1` link the design and report slack.
Nothing here is a timing, area or signoff claim.

## Files

- `run_generic_synth.ps1` — Yosys + Slang generic flow (full top fails as
  documented; CPU-only uses the analogous CPU source list).
- `generic_synth.ys` — command file for that flow.
- `run_bounded_sv2v_synth.ps1` — reproduces the successful bounded
  sv2v → native Yosys run, including blackbox stubs and readback.
- `artifacts/` — generated generic netlists, sv2v output, blackbox stubs.
- `logs/` — exact logs and excerpts for every success/failure above.
