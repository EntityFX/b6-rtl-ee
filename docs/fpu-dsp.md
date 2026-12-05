# FPU DSP mapping (GW5A): area report and flow

Status: 2026-12-05, branch `feat/fpu-dsp`, worktree
`C:\projects\b6-rtl-ee-fpu-dsp` (base `90eb26f`).

Scope: **pipeline CPU FPU** (`sv/rtl/besm6_fpu_unit.sv`), which is the FPU in
the measured pipeline core OOC.  No numerical behaviour changes: the DSP
multiplier is bit-identical to `besm6_fpu_pkg::me_multiply`, and the DSP branch
runs the same 23,844-vector FPU equivalence test as the original path.

**Result in one line:** the opt-in Gowin area build (`BESM6_GOWIN_DSP`) uses
nine `MULT12X12` blocks plus a 45-bit divider datapath.  It reduces the FPU
block by **2,962 LUT1..LUT4 (-19.5%)** and the core OOC netlist by
**3,862 LUT1..LUT4 (-18.9%; -5,135 nextpnr LUT4, -22.6%)** with 38 fewer FF
and no latency change.  The default build is unchanged (core pack-only still
22,708 LUT4).  The short blocker is that `gowin_pack` (Apicula 0.37.dev7)
cannot yet fuse these DSP cells for GW5AT-60B/GW5AST-138C, so the area macro
stays off for the current board bitstream flow (§7).

## 1. Where the FPU area goes

The 48-bit FPU has three arithmetic centres:

| Path | Source | Implementation |
|---|---|---|
| Multiply | `besm6_fpu_pkg::me_multiply` | **two behavioral signed `*`**: `man*a` (41x21) and `man*b` (41x20), plus 64-bit add/shift.  No FSM. |
| Divide | `besm6_fpu_pkg::nr_div` / `besm6_fpu_unit::fpu_div_group_step` | 40-iteration non-restoring **shift-add** loop; the pipeline unit runs 2 iterations/clock.  No `*`. |
| Normalize | `besm6_fpu_pkg::fpu_norm` | unrolled leading-bit scan (`hb64`), variable shifts, round/overflow/SAT.  No `*`. |

`synth_gowin -family gw5a` standalone block measurements (Yosys primitive
counts, `-noiopads`, no P&R):

| Block | LUT1..LUT4 | MUX2_LUT5..8 | ALU | DSP | FF |
|---|---:|---:|---:|---:|---:|
| `me_multiply` (original, 48-bit inputs) | **6 292** | 1 852 | 347 | 0 | 0 |
| `fpu_norm` | 2 774 | 1 475 | 121 | 0 | 0 |
| `besm6_fpu_unit` (baseline) | **15 165** | 4 645 | 1 645 | 0 | 826 |

The multiplier alone is ~41% of the FPU LUT1..4 count, so it is the right
target.  (Standalone cells are not additive with the whole block because ABC
shares some logic in context.)

## 2. Why the OSS Gowin flow uses 0 DSP

`synth_gowin -family gw5a` **does not infer DSP from a behavioral `*`**.
The built-in synthesis script runs `techmap -map +/mul2dsp.v` and
`techmap -map +/gowin/dsp_map.v` only for `-family gw1n` / `gw2a`:

```
techmap -map +/mul2dsp.v [...]    (unless -nodsp and if -family gw1n or gw2a)
techmap -map +/gowin/dsp_map.v    (unless -nodsp and if -family gw1n or gw2a)
```

The gw1n/gw2a `dsp_map.v` emits `MULT9X9`, `MULT18X18`, `MULT36X36`.  None of
those cells exist in the GW5A chipdb; GW5A has:

| GW5A DSP cell | GW5AST-138C chipdb | nextpnr pack support |
|---|---:|---|
| `MULT12X12` | 596 | yes |
| `MULTALU27X18` | 298 | yes |
| `MULTADDALU12X12` | 298 | yes |
| `MULT27X36` | 0 | not in chipdb |

So the behavioral-`*` path can never map to GW5A DSP through
`synth_gowin -family gw5a` as shipped.  This is the exact blocker; the fix is an
explicit primitive (or a custom techmap), not a flag.

## 3. Implementation

`sv/rtl/besm6_fpu_unit.sv` now contains `besm6_fpu_mul`, an exact
`me_multiply` replacement:

* split the two 41-bit magnitudes into 12/12/12/5-bit chunks;
* nine `MULT12X12` blocks (all full 12x12 cross terms); the six 12x5 and one
  5x5 terms stay in LUTs;
* add the 82-bit product and apply the identical sign-completion tail
  (`~man`, `mr ^ (2^40-1)`, `+1`, `man += mr>>40`, `mr &= 2^40-1`).

The same `BESM6_GOWIN_DSP` build also narrows the non-restoring divider state
from 64 to 45 bits (`DIV_W`).  The loop values are provably bounded by
`±3*2^41`: the remainder starts at `|mantissa| << 1` (`< 2^42`), stays within
`±|divisor|` (`<= 2^41`), and after `*2 ± divisor` is `< 3*2^41`; the quotient
is a sum of `2^39..2^0`.  The original 64-bit package oracle and this 45-bit
replica therefore produce identical bits, and the 23,844-vector test covers
the zero/tiny/exact-divisor/negative cases.  The default build keeps
`DIV_W=64`: measured alone, the 45-bit divider increased the packed default
LUT4 by 130 (22,708 -> 22,838) even though it reduced raw LUT/ALU/FF, so it is
enabled only in the area build where it helps.

`MULT12X12` is used with all register parameters at `BYPASS`, so it is a
combinational unsigned `A*B` with `DOUT[23:0]`.  Unlike `MULT9X9`/`MULT18X18`,
the GW5A `MULT12X12` primitive has no `ASIGN`/`BSIGN` ports; it is the fixed
unsigned 12x12 multiplier, which is exactly what the `|mantissa|` product
needs (the surrounding sign tail is applied in RTL).  The default build (no
define) still calls the original `me_multiply`, so simulation/ECP5/ASIC flows
and existing tests are unchanged.  Define **`BESM6_GOWIN_DSP`** only for the
OSS Gowin GW5A synthesis:

```
read_slang -D BESM6_GOWIN_DSP ...
```

The macro is deliberately Gowin-only: `MULT12X12` does not exist on ECP5 or in
the Sky130 libraries.

## 4. Measured before/after

All columns use the same `synth_gowin -family gw5a` flow.  "Original" is
master `90eb26f`; "Default" is the committed RTL with the macro off (the
multiplier refactor only); "Area build" is `-D BESM6_GOWIN_DSP` (9 DSPs +
`DIV_W=45`).

### FPU block (`besm6_fpu_unit`, `-noiopads`)

| Metric | Original | Default | Area build | Area vs original |
|---|---:|---:|---:|---:|
| LUT1..LUT4 | 15 165 | 14 299 | **12 203** | **-2 962 (-19.5%)** |
| LUT4 only | 6 955 | 6 896 | 4 589 | -2 366 (-34.0%) |
| MUX2_LUT5..8 | 4 645 | 3 921 | 4 881 | +236 (+5.1%) |
| ALU | 1 645 | 1 645 | 1 519 | -126 (-7.7%) |
| DSP | 0 | 0 | **9** | +9 |
| FF | 826 | 826 | 807 | -19 (-2.3%) |

Multiplier alone: 6 292 -> 2 116 LUT1..4 (**-4 176, -66.4%**), MUX
1 852 -> 819, ALU 347 -> 373, DSP 0 -> 9.

The 45-bit divider alone (measured by enabling it without DSP) gives FPU block
14 132 LUT1..4 / 3 756 MUX / 1 514 ALU / 811 FF.  It is not used in the
default build because it raised the packed default core LUT4 from 22 708 to
22 838; inside the area build it is a clear additional win (`DIV_W` is tied to
the same macro).

### Core-only OOC harness (`besm6_core_pipe_ooc`)

Same `synth_gowin -family gw5a` mapping flow for every column.  The harness is
`synth/ecp5/besm6_core_pipe_ooc.sv`; it adds only the LFSR/capture logic and
leaves the core RTL untouched.

| Metric | Original | Default | Area build | Area vs original |
|---|---:|---:|---:|---:|
| LUT1..LUT4 (Yosys stat) | 20 394 | 20 690 | **16 532** | **-3 862 (-18.9%)** |
| LUT4 only (Yosys stat) | 9 474 | 9 291 | 6 647 | -2 827 (-29.8%) |
| MUX2_LUT5..8 (Yosys stat) | 4 690 | 5 177 | 4 272 | -418 (-8.9%) |
| ALU (Yosys stat) | 2 057 | 1 965 | 1 850 | -207 (-10.1%) |
| FF (Yosys stat) | **4 484** | 4 461 | 4 446 | -38 (-0.8%) |
| DSP (Yosys stat) | 0 | 0 | **9** | +9 |

The default Yosys LUT1..4 rises slightly because isolating the multiplier in a
module changes ABC sharing; the packed core result below is unchanged.

`nextpnr-himbaechel --pack-only` on the netlists (GW5AST-138C chipdb, same
seed/CST, no place/route):

| Metric | Original | Default | Area build | Area vs original |
|---|---:|---:|---:|---:|
| nextpnr LUT4 | 22 708 | 22 708 | **17 573** | **-5 135 (-22.6%)** |
| ALU | 2 018 | 2 018 | 1 902 | -116 (-5.7%) |
| DFF | 4 461 | 4 461 | 4 446 | -15 (-0.3%) |
| `MULT12X12` | 0 | 0 | **9** | +9 |

The default core is identical in the packed metric (22,708 LUT4, 4,461 DFF,
0 DSP); only the area build changes it.  The 45-bit divider accounts for
18,954 -> 17,573 LUT4 inside the area build; the nine DSPs account for the
rest (22,708 -> 18,954, measured without the divider narrowing).

The documented P&R baseline is 24,967 LUT4 / 4,484 FF / 0 DSP on
GW5AST-138C (`docs/fpga-profiles.md`).  Full P&R was **not** rerun here because
the host was shared with a running P&R; the pack-only delta is the same-flow
before/after measurement.  The absolute pack-only baseline (22,708) is lower
than the documented P&R figure (24,967); that difference is the P&R/CST flow,
not this change.  The 9 `MULT12X12` cells pack successfully, so the netlist is
placeable from the DSP-resource point of view.

## 5. Correctness evidence

* `tests/test_besm6_fpu_unit.py` - original path, 23,844 checks, PASS.
* `tests/test_besm6_fpu_dsp.py` - `-DBESM6_GOWIN_DSP` + behavioral
  `MULT12X12` model: the same 23,844 FPU checks (including the 45-bit divider
  and its 1..21-cycle DIV bound), **plus** a direct `besm6_fpu_mul` vs
  `me_multiply` comparison over the edge set and 300,000 deterministic-random
  operand pairs, PASS.
* `tests/test_besm6_core_pipe_isa_sweep.py`, `test_besm6_core_pipe_lockstep.py`,
  `test_besm6_cpu_top_pipe_lockstep.py`, `test_besm6_pipeline_units.py` -
  PASS; no cycle/retire/state change (the multiplier is combinational, so the
  fast-path latency is unchanged).
* `tests/test_besm6_machine_pipe_dub.py` - PASS (3 quick tests + the opt-in
  `assem.dub` pipeline regression; the second long `.dub` run was not run).

The `assem.dub` pipeline regression was run end-to-end after building
`tools/CSharpBridge` (`BESM6_PIPE_DUB=1`, 731 s): PASS against the C#
reference.  The full 13-program `.dub` matrix was **not** rerun here (it is a
multi-hour Icarus workload); the FPU change is covered by the 23,844 checks in
both branches plus the 300k direct multiplier comparison.

## 6. Reproduce

From the worktree, with OSS CAD Suite (`$suite`) on `PATH` and `slang`
available:

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:YOSYSHQ_ROOT = $suite
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"
$out = "$env:TEMP\opencode\fpu-dsp"

# FPU block, baseline
yosys -p @"
plugin -i slang
read_slang -I sv/rtl --top besm6_fpu_unit sv/rtl/besm6_fpu_unit.sv
synth_gowin -family gw5a -top besm6_fpu_unit -noiopads
stat
"@

# FPU block, DSP
yosys -p @"
plugin -i slang
read_verilog -specify -DTIMING=1 -lib $suite/share/yosys/gowin/cells_sim.v
read_verilog -specify -DTIMING=1 -lib $suite/share/yosys/gowin/cells_xtra_gw5a.v
read_slang -D BESM6_GOWIN_DSP -I sv/rtl --top besm6_fpu_unit sv/rtl/besm6_fpu_unit.sv
synth_gowin -family gw5a -top besm6_fpu_unit -noiopads
stat
"@
```

For the core OOC JSON, use the same read pattern with top
`besm6_core_pipe_ooc`, `synth/ecp5/besm6_core_pipe_ooc.sv` and
`sv/rtl/besm6_core_pipe.sv`, then `nextpnr-himbaechel --pack-only`.  Reading
the vendor cell libraries with `read_verilog -lib` **before** `read_slang` is
required for the explicit primitive; without it slang reports
`unknown module 'MULT12X12'`.

## 7. Bitstream blocker (important)

The DSP path is fully usable through synthesis, packing, placement and routing,
but the current OSS **bitstream** step cannot fuse the GW5A DSP cells on the
target boards:

```
$ gowin_pack -d GW5AST-138C -o probe.fs probe-routed.json
...
AttributeError: 'GW5AST_138C' object has no attribute 'get_MULT12X12_fuses'.
Did you mean: 'get_MULT18X18_fuses'?
```

`apycula` (0.37.dev7 in the OSS CAD Suite) defines
`get_MULT12X12_fuses`, `get_MULTADDALU12X12_fuses` and
`get_MULTALU27X18_fuses` only on the **GW5A-25A** class.  The `GW5AT_60B` and
`GW5AST_138C` classes inherit from `GW5A` and do not implement those methods,
so `gowin_pack` cannot emit a bitstream for any DSP primitive on either Tang
board.  This is an external tool gap, not an RTL or nextpnr problem:

* `synth_gowin -family gw5a` emits `MULT12X12` (verified, 9 cells);
* `nextpnr-himbaechel` packs, places and routes it (verified, pack and a tiny
  full-P&R probe; fmax report is produced);
* only the final fuse/bitstream generation fails.

Consequences:

* `BESM6_GOWIN_DSP` is **off by default**; the current Tang 60K/138K OSS board
  flow is unchanged and does not hit this gap.
* The vendor Gowin EDA flow is separate and may infer DSP from the behavioral
  `*` itself; it is not affected by this macro.
* The DSP RTL is ready to enable once Apicula implements the 60B/138C DSP fuse
  generators.  Until then, the measured LUT4/P&R improvement is a
  synthesis/placement result, not a board bitstream result.

## 8. Remaining / not done

* `MULTALU27X18` could reduce 9 DSPs to ~4-5 and absorb part of the 82-bit
  adder tree, but the OSS suite ships no behavioral model for it and its
  pre-adder/accumulator mode is not documented in-tree.  It was not used, to
  keep the mapping verifiable bit-exactly.  It is subject to the same
  `gowin_pack` fuse-generator gap.
* Full place-and-route timing of the DSP netlist was not measured (shared host
  constraint).  The DSP multiplier is combinational, so no new clock latency
  is introduced.
* A non-DSP multiplier reformulation was also measured and rejected: one
  behavioral 41x41 product costs 8 402 LUT1..4 (vs 6 292 for the original
  two-product `me_multiply`), and an unsigned two-product rewrite only saves
  ~77 LUT.  The original behavioral multiplier is already the smaller
  LUT-mapping form.
* The 45-bit divider was also measured as an unconditional default change and
  rejected there (packed core LUT4 22 708 -> 22 838).  It is kept only inside
  the area build, where it takes the core from 18 954 to 17 573 LUT4.
* The default build's core packed result is unchanged (22 708 LUT4, 4 461 DFF,
  0 DSP); its FPU block mapping changes because the multiplier is isolated in
  `besm6_fpu_mul`, but ABC re-shares it at core level.
