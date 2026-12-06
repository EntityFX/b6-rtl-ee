# Verilator video-capture path

A fast, additive Verilator path for the 640x480 BESM-6 video/UI capture.
Icarus remains the independent control.

**Simulation only.** A Verilator image is still a simulation image.  No board,
VGA connector, monitor, PLL or timing sign-off is claimed.

## What is here

| file | purpose |
| --- | --- |
| `video_capture_top.sv` | additive wrapper: real `besm6_tang_video_ui`, shared scene, simulated debug-memory model |
| `video_scene.sv` | cycle-level stimulus player (print CDC, UART keys, MENU snapshot, frame waits) |
| `video_scene_rom.svh` | generated command ROM used by **both** simulators |
| `gen_scene.py` | regenerates the ROM from the directed scenes |
| `sim_video_main.cpp` | Verilator C++ harness: binary RGB buffer, one PPM after a complete frame, wall/RSS metrics |
| `tb_video_capture_icarus.sv` | independent Icarus control with the same wrapper and scene |
| `build_video.ps1` | builds the `full` (640x480) and `short` (350x250) Verilator models |
| `compare_capture.py` | builds/runs both paths, compares PPMs byte-for-byte, writes `report.md`/`compare.json` |

The existing `sv/tb/tb_besm6_sim_capture.sv`, `tools/capture_sim_screens.py`
and `docs/images/sim/` are not modified.  The Verilator path is new files only.

## Directed scenes

The scene ROM is played by the **same** `video_scene` module in Verilator and
Icarus, so the input sequence is identical by construction.

| scene | id | geometry | contents |
| --- | ---: | --- | --- |
| `acpu_early` | 0 | full 640x480 | 30 ACPU records, real full-frame sync/DE acceptance capture |
| `menu` | 1 | short 350x250 | MENU page, simulated 194-entry FAT-OK snapshot, UART F4 |
| `debug_mem` | 2 | short 350x250 | DEBUG > MEMORY, UART F3 + M, dump scan/CDC |
| `scroll_new` | 3 | short 350x250 | ACPU newest window after 60 records |
| `scroll_home` | 4 | short 350x250 | same 60 records, then UART Home into retained history |
| `term` | 5 | short 350x250 | TERM page fed through the UART key/terminal path |
| `debug_regs` | 6 | short 350x250 | DEBUG register page via UART F3 |

The short model keeps the real pixel counters and real sync/DE timing; only the
visible window is smaller (`800x525` -> `510x295` total).  It is not a
software-rendered substitute and it does not skip DUT cycles.  The acceptance
scene always runs the full `640x480` visible / `800x525` total frame.

As in the reference bench, the SoC runs at 10 MHz, the pixel clock at 100 MHz,
and `VID_CLK_HZ` is set to 1 MHz purely as the video core's time-base
parameter.  These are simulation-speed settings, not hardware frequency
claims; the sync/DE pixel counters are the real 640x480 timing.

## Build

The heavy Verilator/g++ build must not run while the 8.33 MHz P&R
(`nextpnr`/`yosys`) is running.  Builds use `-Jobs 4` by default.

```powershell
cd C:\projects\b6-rtl-ee-vidfast
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\video\build_video.ps1
# or one variant:
powershell -NoProfile -ExecutionPolicy Bypass -File verilator\video\build_video.ps1 -Variant full
```

Environment overrides match `verilator/build.ps1`: `OSS_CAD_SUITE`,
`MINGW_BIN`, `VERILATOR_JOBS`, `VERILATOR_OPT` (default `1`).

Outputs:

* `verilator/video/build_full/Vvideo_capture_top.exe`
* `verilator/video/build_short/Vvideo_capture_top.exe`

Regenerate the scene ROM after editing `gen_scene.py`:

```powershell
python -X utf8 verilator\video\gen_scene.py
```

## Run and compare

```powershell
cd C:\projects\b6-rtl-ee-vidfast
python -X utf8 verilator\video\compare_capture.py
# use prebuilt models:
python -X utf8 verilator\video\compare_capture.py --no-build
# one scene:
python -X utf8 verilator\video\compare_capture.py --no-build --only acpu_early
# record the Icarus reference only (no Verilator build/run):
python -X utf8 verilator\video\compare_capture.py --icarus-only
```

The comparison script:

1. runs the Verilator executable for each scene;
2. compiles and runs the Icarus control with the same parameters;
3. compares the P6 files byte-for-byte and reports the first differing byte
   (x, y, channel) and the number of differing bytes;
4. records Verilator per-frame wall time, total wall time and peak RSS, and
   Icarus wall time and peak RSS;
5. writes `artifacts/video_verilator/report.md` and `compare.json`.

Manual Verilator run:

```powershell
.\verilator\video\build_full\Vvideo_capture_top.exe `
  --scene acpu_early `
  --out artifacts\video_verilator\acpu_early.verilator.ppm
```

Manual Icarus control:

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"
python -X utf8 verilator\video\compare_capture.py --no-build --only acpu_early
```

## Equivalence statement

* Both paths run the **same RTL** (`besm6_tang_video_ui` and its real
  submodules), the same simulated debug-memory model, and the same shared
  `video_scene` stimulus.
* Both paths clock every real SoC and pixel edge.  The Verilator harness
  schedules the 10 MHz SoC posedge between pixel posedges 5 and 6 of each
  10-pixel group, matching the free-running Icarus clocks.
* The directed frames are compared **bit-exactly**.  Any difference is
  reported with the exact byte, pixel and channel.
* Verilator is a two-state simulator.  It cannot represent `X`/`Z`, so the
  Verilator path cannot detect an X in the pixel stream.  The Icarus control
  counts X and fails on any X; the comparison report includes the Icarus X
  count.
* Verilator's manual clocking is cycle-equivalent for this design as exercised
  by the directed scenes.  It is not a claim that every possible RTL construct
  or every possible CDC phase is equivalent; the Icarus control remains the
  independent check.
* No DUT cycle is skipped, and no picture is rendered in software.  The only
  acceleration is the simulator itself (and the smaller visible window for
  the MENU/scroll directed tests).

## Resource policy

* One heavy build at a time; do not start `build_video.ps1` while
  `nextpnr`/`yosys` is running.
* Also respect `%TEMP%\opencode\heavy-job.lock`: if a live holder exists, the
  P&R queue is still active even when no `nextpnr` is momentarily visible.
* In this repository's workflow, wait for a sustained quiet window (>= 10
  minutes with no `nextpnr`/`yosys` and no live lock holder), announce the
  build, and then start it.  During P&R only light Icarus tests are allowed.
* `-Jobs 4` by default.
* No VCD/FST dump; frames are kept in a binary buffer and only completed
  frames are written.
* The full acceptance run is one frame; short scenes use fewer frame waits and
  a reduced visible window.

## Measured results

### Icarus control reference (recorded without Verilator)

These are the final `--icarus-only` numbers for the seven directed scenes,
measured on this host while the 8.33 MHz P&R was active (so wall times are
load-sensitive).  The full acceptance scene is `acpu_early` at 640x480:

* `DE=307200` (exactly 640x480), `blank_nz=0`, `X=0`
* hsync `800` period / `96` low, vsync `420000` period / `1600` low
* wall `75.27 s` for the whole process; frame capture `11.29 s`
* peak RSS `15.9 MiB`
* the frame is buffered and written once, not streamed per pixel
* an earlier run under lighter load measured `68.9 s` wall for the same
  full-frame control; both runs have identical DE/sync/X/blank counts

| scene | geometry | Icarus wall | frame wall | peak RSS | DE | X | sync |
| --- | --- | ---: | ---: | ---: | ---: | ---: | :---: |
| `acpu_early` | 640x480 | 75.27 s | 11.29 s | 15.9 MiB | 307200 | 0 | 800/96 420000/1600 |
| `menu` | 350x250 | 34.64 s | 4.24 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |
| `debug_mem` | 350x250 | 43.47 s | 4.35 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |
| `scroll_new` | 350x250 | 28.03 s | 4.35 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |
| `scroll_home` | 350x250 | 40.91 s | 4.40 s | 12.7 MiB | 87500 | 0 | 510/96 150450/1020 |
| `term` | 350x250 | 27.10 s | 4.27 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |
| `debug_regs` | 350x250 | 27.85 s | 4.27 s | 12.6 MiB | 87500 | 0 | 510/96 150450/1020 |

The `scroll_new` and `scroll_home` frames differ by 11549 bytes, so Home
really moved the retained-history window.

The existing Icarus gallery baseline (from `docs/images/sim/manifest.txt`) is
quoted for scale only: wide run 435.1 s / 8 frames / 10.6 MiB peak RSS,
narrow run 129.6 s / 2 frames / 10.4 MiB peak RSS, compile peak RSS 18.1 MiB.
The new control buffers the frame and writes it once; the old gallery path
streamed one `$fwrite` per pixel.

### Verilator vs Icarus

Filled by `compare_capture.py` after the Verilator build runs; see
`artifacts/video_verilator/report.md`.

| scene | geometry | Verilator wall | Verilator frame | Verilator peak RSS | Icarus wall | Icarus frame | Icarus peak RSS | bit-exact |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| _filled by the comparison run_ | | | | | | | | |

## Known limits

* Simulation only; no hardware claim.
* The wide `128x48` MENU still has the known bug documented in
  `tools/capture_sim_screens.py` (file list repeated below the footer).  The
  short MENU window shows rows 0..24, i.e. through the footer, and clips the
  rows below it.  The comparison verifies bit-exactness, not a bug fix.
* The Verilator model is built at `-O1` by default; build time and RAM scale
  with `VERILATOR_OPT`.
* Peak RSS is the process peak working set on Windows (`GetProcessMemoryInfo`);
  Icarus peak RSS is sampled with `psutil`.
