# Hierarchical full-machine Verilator harness

Builds `besm6_machine_tb` with `besm6_media` as a Verilator `hier_block`.
Media is still RTL; this is not the hybrid/blackbox path.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hier/build_hier_machine.ps1
```

Options: `-BuildRoot`, `-Jobs` (top, default 4), `-Opt` (default 0),
`-Force`, and `-SkipGenerate` / `-SkipMedia` / `-SkipTop` to reuse stages.
Output defaults to `%TEMP%\opencode\vlmachine\hier\build`.
The media stage alone needs ~14 GB RAM and ~6.5 minutes at `-O0`; do not run
it in parallel with another large build.

Run a fixture:

```powershell
$exe = "$env:TEMP\opencode\vlmachine\hier\build\Vbesm6_machine_tb.exe"
& $exe "+MEM=$PWD/sv/tb/fixtures/hello.mem" "+EXPECT=1"
& $exe "+MEM=$PWD/sv/tb/fixtures/smoke.mem" "+EXPECT=2"
```

`makewrap.c` is build plumbing for Verilator's hierarchical makefiles on
Windows. Results, cost and caveats are in
`docs/verilator-hierarchical-machine.md`.
