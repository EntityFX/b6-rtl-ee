# EXPERIMENTAL flow-optimization harness

These scripts are **measurement tools**, not the product build flow.  They were
added to answer "can the OSS Gowin flow recover LUTs without RTL changes?" on
block-level netlists only.  They never synthesize the full SoC or the full Tang
top, and they do not edit RTL.

| File | Purpose |
|---|---|
| `flow_opt.ps1` | Run one block-level synthesis variant: `share` mode, legacy `abc -lut 4`, or official `abc9 -maxlut 8 -W 500`; records mapped cells, wall time and peak process-tree RAM. |
| `pack_only.ps1` | Pack one synth JSON with `nextpnr-himbaechel --pack-only` and report packed LUT4/ALU/MUX2. No place, no route. |
| `core_ooc_experimental.cst` | Arbitrary legal `clk`/`rst` pins for the OOC packing check. Not the Dock pinout. |
| `besm6_print_wrapper_ooc.sv` | Small SoC-facing print-only harness (`-Block wrapper_print` / `wrapper_print_noreal`). |
| `besm6_media_wrapper_ooc.sv` | Small SoC-facing media-only harness (`-Block wrapper_media`). |

## Safety behaviour

* one Yosys/nextpnr process at a time;
* below-normal priority;
* refuses to start below `-MinFreeGB` (default 6 GiB) and kills the process
  tree if host free RAM falls below `-SafetyFreeGB` (default 1.5 GiB);
* hard timeout (`-TimeoutSec`, default 1800 s);
* peak RAM is sampled for the Yosys process and its `yosys-abc` child.

## Examples

```powershell
# Current board flow: no share, legacy abc -lut 4
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share none -Mapper abc

# Official-map mapper only: no share, abc9 -maxlut 8 -W 500
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share none -Mapper abc9

# Per-module share (FPU only, --keep-hierarchy), legacy abc
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
  -Block core_ooc -Share module -ShareModule 'besm6_fpu_unit*' -Mapper abc

# Pack one produced JSON (cheap LUT4/ALU/MUX2 check)
pwsh -NoProfile -File synth/experimental/pack_only.ps1 `
  -Json <out-dir>\besm6_core_pipe_ooc.json -Tag my-variant

# Hosted service blocks (print/media synthesis investigation)
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block print -Mapper abc9
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block media -Mapper abc
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block print_noreal -Mapper abc9
pwsh -NoProfile -File synth/experimental/flow_opt.ps1 -Block wrapper_print_noreal -Mapper abc9
```

`-Coarse official` additionally uses the GW5A strict DFF legalization
(`DFFCE/DFFPE/DFFRE/DFFSE` only), which is what `synth_gowin -family gw5a`
does.  `-Coarse current` keeps the board flow's generic `dfflegalize` set.
Results and the recommendation are in
[`docs/flow-optimization.md`](../../docs/flow-optimization.md).

## Scope

* `fpu` = `besm6_fpu_unit` (small);
* `core_ooc` = `besm6_core_pipe_ooc` (24,967-LUT4 routed P&R baseline);
* no full SoC / full Tang top;
* mapped counts are Yosys cells, not placed/routed utilisation.  Pack-only
  counts are labelled separately because packing differs from routing.
