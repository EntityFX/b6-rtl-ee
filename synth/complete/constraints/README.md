# Target constraints

`besm6_soc_complete.sdc.in` is a tokenised SDC template.  It is not read by
OpenSTA directly.  `../New-TargetSdc.ps1` fills the tokens from a target
manifest, and `../run_sta.ps1` rejects a generated file if any token or
placeholder text remains.

## Why not use the old SDC directly?

`../besm6_complete.sdc` contains explicit `PLACEHOLDER` values (100 MHz,
0.25 ns uncertainty, 2 ns I/O delays).  It documents the shape of the
constraints, not a board or library timing budget.  Running STA with it would
produce numbers that look real but have no target meaning.  The strict gate
therefore rejects it until real values are supplied.

## Generate

```powershell
# 1. Copy and fill the manifest (never commit a target with guessed values).
Copy-Item synth/complete/targets/target.example.json `
  synth/complete/targets/my-target.json

# 2. Generate the SDC.  Relative paths are resolved from the repo root.
pwsh -NoProfile -File synth/complete/New-TargetSdc.ps1 `
  -TargetSpec synth/complete/targets/my-target.json

# 3. Set constraints.sdc in the manifest to the generated file, e.g.
#    synth/complete/constraints/generated/my-target.sdc

# 4. Validate the whole gate without running STA.
pwsh -NoProfile -File synth/complete/run_sta.ps1 `
  -TargetSpec synth/complete/targets/my-target.json -PreflightOnly
```

Generated files default to `constraints/generated/`.  That directory is
ignored by git because a generated SDC is target-specific build output.

## Required manifest fields used here

| Field | Meaning |
| --- | --- |
| `targetName` | Short target id used in generated filenames/comments. |
| `constraints.clockName` | Top-level clock port.  Current RTL has one: `clk`. |
| `constraints.clockPeriodNs` | Target clock period in ns (> 0). |
| `constraints.clockUncertaintyNs` | Jitter + skew budget in ns (>= 0). |
| `constraints.clockTransitionNs` | Clock transition in ns (> 0). |
| `constraints.inputDelayNs` | Uniform first-gate input delay in ns (>= 0). |
| `constraints.outputDelayNs` | Uniform first-gate output delay in ns (>= 0). |
| `constraints.inputTransitionNs` | Input transition in ns (> 0). |
| `constraints.outputLoadPf` | Output load in pF (> 0). |
| `constraints.resetPort` | Reset port name.  Current RTL: `rst`. |
| `constraints.resetStyle` | `async` or `sync`; written into the header. |
| `constraints.resetFalsePath` | Boolean.  Set `true` only for a documented asynchronous reset with no synchronizer, and record that fact in `resetSynchronizer`. |
| `constraints.resetSynchronizer` | Path/description of the reset synchronizer, or a clear statement that none exists. |

A uniform I/O budget is suitable only for the first mapped-netlist gate.  The
top has many interface classes (SRAM, external DMA/service, media image,
UART, IRQ, debug).  Signoff requires per-interface delays, transitions, loads
and I/O standards from the board and library data.

## Non-claims

A generated SDC is an input to STA, not evidence of timing closure.  No
area, fmax, slack or hardware-signoff claim is valid until a mapped netlist
and matching liberty file have been linked and the resulting report has been
reviewed.
