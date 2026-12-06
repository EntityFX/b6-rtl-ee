# STA / ASIC-area probe for `besm6_core_pipe`

Status: **area only, no timing.** No Windows native `sta`/`openroad` binary was
found or obtained. The fallback requested for this task was run instead: Yosys
technology mapping with a Sky130 Liberty file and ABC (`abc -liberty`). That
proves ASIC cell count and cell area in um^2; it does **not** produce paths,
slack, arrival times or fmax.

All commands below were run from the repository root on the Windows host, with
no WSL/Docker/conda. Nothing in `sv/`, `tests/` or `docs/` was modified.

## 1. Windows STA binary audit (negative)

| Candidate | Check | Result |
|---|---|---|
| OSS CAD Suite `oss-cad-suite-windows-x64-20261130.tgz` | `tar -tzf` over 16,994 entries | no `sta.exe`, no `openroad.exe` |
| OSS CAD Suite `bin/` | direct listing | 100+ tools (`yosys`, `nextpnr-*`, `sby`, `verilator`, `slang`); no `sta`, no `openroad` |
| OSS CAD Suite latest release (tag `2026-12-02`, GitHub API) | release assets | only `oss-cad-suite-linux-x64-20261202.tgz` (721.4 MB); no Windows asset |
| OpenROAD GitHub releases | GitHub API, all releases | 1 release (`v0.9.0-beta`, 2020), **0 assets** |
| OpenSTA GitHub releases (`parallaxsw/OpenSTA`) | GitHub API | **0 releases** |
| conda-forge `openroad` / `opensta` | anaconda.org API | 404 (not packaged) |
| MSYS2 package search `openroad` | packages.msys2.org | no match |
| PyPI `openroad` | pypi.org JSON | `0.0.1`, only `manylinux_2_38_x86_64` wheel; unusable without Linux/WSL |
| Local disk | `sta.exe` / `openroad.exe` under `C:\Users`, `C:\tools`, `C:\Projects` | none |

The installed suite is at `%TEMP%\opencode\oss-cad\oss-cad-suite`
(`VERSION` = `20261130`), Yosys `0.71+140 (git sha1 0aea618d4)`.

Consequence: a real STA run (OpenSTA/OpenROAD) is not possible on this host
without a Linux environment or a from-source Windows build.

### Why a from-source OpenSTA build was not pursued further

The host does have MinGW-w64 GCC 16.2.0, CMake 4.4.4, Ninja 1.13.2 and
`mingw32-make` in `C:\mingw64\bin` (not on `PATH`). It does **not** have:

- `tclsh`, `tcl.h`, or a Tcl import library (Python 3.14 ships `tcl90.dll`
  only; no headers or `.lib`);
- SWIG, bison, flex, perl;
- a CUDD tree.

OpenSTA needs Tcl development files (its shell is Tcl-based) and CUDD, and its
README only documents Ubuntu and macOS builds. Building Tcl 9 + CUDD + OpenSTA
with MinGW on Windows is a multi-stage source port, not a bounded tool install,
so it was stopped here. That is the remaining blocker for real timing.

## 2. Fallback: Sky130 Liberty + Yosys/ABC area mapping

### Inputs

- Top: `besm6_core_pipe` (`sv/rtl/cpu/besm6_core_pipe.sv`, self-contained via
  `include`; no SoC wrapper, no memories in this top).
- Liberty: `sky130_fd_sc_hd__tt_025C_1v80.lib`
  - source: `https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/master/flow/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib`
  - 12,800,135 bytes, SHA-256
    `EC0E1067A35C8BF20B11E58D1E8AC53326067E4DAC84A125CC1B917A3518D0D9`
  - 428 `cell (...)` groups; area values are in um^2.
- Yosys frontend: `read_slang` (the same frontend used by `synth/stat/`),
  because the RTL uses SystemVerilog constructs the Verilog frontend rejects.

### Flow

```text
read_slang --single-unit -I sv/rtl --top besm6_core_pipe sv/rtl/cpu/besm6_core_pipe.sv
synth -noabc -noshare -top besm6_core_pipe
dfflibmap -liberty <sky130 lib>
abc -liberty <sky130 lib> -script legacy_map.abc
opt_clean
stat -liberty <sky130 lib>
write_verilog -noattr <mapped netlist>
```

`-noabc` in `synth` is intentional: it leaves generic gates for the later
Liberty-aware ABC pass. `dfflibmap` maps the generic DFFs first so ABC only has
to map combinational clouds. No `-D` delay target is given. The reduced script
does one `strash; map` pass and no area recovery, so the number below is
conservative (see "Runtime and the reduced ABC script").

### Results

Run date: 2026-12-03. Yosys 0.71+140, Sky130 HD `tt_025C_1v80`.

| Metric | Value |
|---|---:|
| Total mapped cells | **88,609** |
| Sequential cells | **2,960** (`sky130_fd_sc_hd__dfrtp_1` x 2,942, `sky130_fd_sc_hd__dfstp_1` x 18) |
| Combinational cells | **85,649** |
| **Total mapped area** | **507,197.6928 um^2** |
| Sequential area | 74,093.5616 um^2 (14.61 %) |
| Combinational area | 433,104.1312 um^2 (85.39 %) |

Every cell in the `stat` is a `sky130_fd_sc_hd__*` library cell; there is no
`$lut`, `$_AND_` or other unmapped generic cell in the final netlist. The
largest contributors are `nand2_1` (17,967), `nor2_1` (12,796), `o21ai_0`
(12,049), `clkinv_1` (9,251), `a21oi_1` (9,170), `nand3_1` (5,338) and
`xor2_1` (4,136). The mapper also used 15 `lpflow_inputiso0p_1` cells as
buffers; their area is included.

Raw output is in `%TEMP%\opencode\sta\work\liberty_area_*.log`; the mapped
netlist is written there too (11.5 MB Verilog).

### Runtime and the reduced ABC script

The literal `abc -liberty <lib>` default script (which includes `&fraig -x`,
`dretime` and `&dch -f` area recovery) did **not finish** on the 81,839-cell
combinational cloud: after about 8 minutes of ABC CPU time it had produced no
mapped output and was stopped. That is a tool-runtime limit on this host, not a
design failure.

The reported run therefore uses a reduced, deterministic ABC script:

```text
read_lib -w <sky130 lib>
strash
map
```

It is invoked as `abc -liberty <lib> -script legacy_map.abc`. The explicit
`read_lib` inside the script is needed because in Yosys 0.71 the `read_lib`
that Yosys itself prefixes does not populate the legacy mapper when `-script`
is used (without it the result is `$lut` cells with no area). This reduced pass
does no don't-care or area recovery, so **507,197.6928 um^2 is a conservative
upper-bound-style mapping, not a minimized area**. A quality-oriented ABC run
could be smaller.

The full run takes about 2-3 minutes on this host (most of it in
`read_slang` + `synth`), versus the default script that did not complete in
8 minutes of ABC alone.

## 3. What the numbers mean / do not mean

- They **are** a real mapping to Sky130 HD standard cells: every cell in the
  result has a Liberty `area` value, and `stat -liberty` sums those values.
- They are **not** timing. There is no placement, no clock tree, no parasitics,
  no wire-load model, no SDC, no setup/hold analysis. Do not quote an fmax.
- The area is for one ABC mapping pass, not an optimized PPA result. A
  different ABC script, `-D` target, cell subset, or utilization would change
  it.
- The top has no SRAM/macro; all state is flops. Any large memory in the SoC
  is out of scope here.
- No power number is claimed.

## 4. Reproduction

The wrapper is fail-closed: it exits 127 if Yosys, the Liberty file, the top
source, or the `Chip area` line is missing, or if the result contains `$lut`.

```powershell
# 1. Liberty (already downloaded to %TEMP%\opencode\sta\lib)
New-Item -ItemType Directory -Force "$env:TEMP\opencode\sta\lib" | Out-Null
Invoke-WebRequest -UseBasicParsing `
  -Uri 'https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/master/flow/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib' `
  -OutFile "$env:TEMP\opencode\sta\lib\sky130_fd_sc_hd__tt_025C_1v80.lib"

# 2. Run from the repository root
pwsh -NoProfile -File synth/sta/run_liberty_area.ps1

# Equivalent raw Yosys script (paths shortened):
#   read_slang --single-unit -I sv/rtl --top besm6_core_pipe sv/rtl/cpu/besm6_core_pipe.sv
#   synth -noabc -noshare -top besm6_core_pipe
#   dfflibmap -liberty <sky130 lib>
#   abc -liberty <sky130 lib> -script legacy_map.abc
#   opt_clean
#   stat -liberty <sky130 lib>
```

`legacy_map.abc` is generated by the wrapper and contains the three lines shown
in section 2. The wrapper prints the complete `stat -liberty` table and the
final `RESULT: MAPPED AREA = ... um^2` line.

## 5. Files

- `README.md` — this report.
- `results.txt` — the exact `stat -liberty` table from the reported run
  (88,609 instances across 66 library cell types).
- `run_liberty_area.ps1` — bounded, fail-closed wrapper; writes only under
  `%TEMP%\opencode\sta\`.
- Work products (liberty, logs, mapped Verilog) stay outside the repo in
  `%TEMP%\opencode\sta\`; nothing was committed.
