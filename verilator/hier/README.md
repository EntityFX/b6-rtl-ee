# Hierarchical full-machine Verilator harness

Builds `besm6_machine_tb` with `besm6_media` as a Verilator `hier_block`.
Media is still RTL; this is not the hybrid/blackbox path.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hier/build_hier_machine.ps1
```

Options: `-BuildRoot`, `-Jobs` (top, default **1**), `-Opt` (default 0),
`-Force`, and `-SkipGenerate` / `-SkipMedia` / `-SkipTop` to reuse stages.
Output defaults to `%TEMP%\opencode\vlmachine\hier\build`.

**Memory.** The generated top is huge; `--output-split 1000` /
`--output-split-cfuncs 200` are on by default. With `-Jobs 1` the peak is
~4–5 GB; with `-Jobs 4` it was measured near **14 GB** and will thrash swap on
a 24 GB machine. The script warns when free RAM < 2 + 3.5·Jobs GB.

**This is not the dev loop.** Use the hybrid model (`verilator/hybrid`,
~2 GB, ~9× faster than Icarus) for normal regression; run this full-RTL build
only for exact-equivalence checks, with nothing else heavy running. On a
24 GB Windows host prefer `-Jobs 1`, or run it under WSL2 with a ~20 GB
memory cap. Add the build directory to Windows Defender exclusions.

Run a fixture:

```powershell
$exe = "$env:TEMP\opencode\vlmachine\hier\build\Vbesm6_machine_tb.exe"
& $exe "+MEM=$PWD/sv/tb/fixtures/hello.mem" "+EXPECT=1"
& $exe "+MEM=$PWD/sv/tb/fixtures/smoke.mem" "+EXPECT=2"
```

`makewrap.c` is build plumbing for Verilator's hierarchical makefiles on
Windows. Results, cost and caveats are in
`docs/verilator.md`.
