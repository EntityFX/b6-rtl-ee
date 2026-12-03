# SoC slice elaboration baseline

This directory is the first synthesis-facing source set for the integrated SoC
slice:

```text
besm6_cpu_top
  -> besm6_bus
  -> besm6_mem_controller
  -> external SRAM pins
besm6_boot_rom (read overlay)
```

It does **not** include the hosted `math`/`print`/`media` tiles, the machine
wrapper, MMU/IRQ/DRAM/peripheral integration, or a board-level top. Those are
separate integration gates.

## Source list

`besm6_soc.f` is the authoritative source list. Paths are relative to the
repository root. `besm6_fpu.sv` is pulled in by `besm6_pkg.sv`, so the include
directory must be visible.

## Checks

Icarus elaboration is the currently available baseline:

```powershell
$env:IVERILOG_BIN = Join-Path $env:TEMP 'iverilog-portable\app\bin'
pwsh -NoProfile -File archive/synth/soc/run_iverilog_elab.ps1
```

Yosys and Verilator are not installed in the current environment. Do not claim
cell count, area, or fmax until one of them has actually run against this list.
