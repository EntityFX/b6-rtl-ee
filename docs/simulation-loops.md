# Simulation loops: fast functional, CPU/FPU, peripherals, integration

This note fixes the **four simulation loops** used by the project, what each
one proves, and which loop a change must use before it is called verified. It
also records the cheap-by-default diagnostics policy and the two caches that
keep repeated runs from rebuilding.

The loops are not interchangeable. In particular, the fast hybrid loop is a
functional pre-screen; it is **not media sign-off**.

## 1. Fast functional loop — hybrid Verilator (DPI media)

**Purpose.** Run the hosted `.dub` functional regression and the common
CPU/print/math/bus/MMU paths quickly, with exact final state, memory and
decoded output.

**What is real RTL.** The CPU (golden or pipeline), bus, MMU/paging,
`besm6_math`, `besm6_print`, the extracode wrapper, the machine wrapper and
the machine testbench, all compiled from the current RTL. Video/scrollback and
the SoC-level debug bundle are not part of this harness; they belong to the
peripheral loop below.

**What is replaced.** Only `besm6_media` (and its external media-memory
model) is replaced by `sv/rtl/services/besm6_media_dpi.sv` → `hybrid/media_dpi.cpp` →
the C++ media model in `hybrid/vendor/`. The shim is **not cycle-accurate**.

**Run it.**

```powershell
# Build the fastest exact variant D (pipeline core + O2); the build script
# reuses a fingerprinted executable when nothing changed.
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1 `
  -BuildRoot "$env:TEMP\opencode\vlmachine\hybrid-D" `
  -PipeCore -Opt 2 -CxxOpt "-O2" -Jobs 4

# Full hosted .dub set, two bounded workers, C# reference built once.
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\dub-hybrid-D" `
  --hybrid-exe "$env:TEMP\opencode\vlmachine\hybrid-D\build\Vbesm6_machine_tb.exe" `
  --jobs 2
```

**What a PASS means.** RTL reached STOP and K/H/A/Y/R/C, every one of the
32768 final memory words, and the decoded `*64`/`*71` output match the C#
reference. M1..M15 are reported but are not required. Cycle counts are not
compared because the DPI service is not cycle-accurate.

**What a PASS does not mean.** It does **not** replace:

- real-RTL media tests (`besm6_media` on Icarus);
- board-top integration or P&R/timing;
- the SD/FAT protocol or a real card;
- the video/UI, scrollback, HDMI or keyboard paths;
- native MONSYS OS boot.

See `verilator/hybrid/README.md` for the measured build/exec table.

## 2. CPU/FPU loop — core Verilator + lockstep

**Purpose.** Fast, cycle-level CPU/FPU and pipeline work without the machine
wrapper or media.

**Tools.** `verilator/` core harness (`besm6_core_pipe`), the lockstep
testbenches (`sv/tb/besm6_core_pipe_lockstep_tb.sv`,
`besm6_cpu_top_pipe_lockstep_tb.sv`) and the directed FPU/ISA testbenches.

```powershell
powershell -File verilator/build.ps1
python -X utf8 -m pytest tests/test_besm6_core_pipe_lockstep.py -q
```

**Use it for.** Decoder/ALU/hazard/FPU changes, CPI checks, and
golden-core/pipeline equivalence. It is not a `.dub` regression and does not
prove media or the full SoC.

## 3. Peripherals loop — small directed RTL testbenches

**Purpose.** Prove one peripheral or protocol at a time with a focused
testbench and a small, deterministic stimulus.

**Tools.** The `sv/tb/tb_besm6_*.sv` benches and their pytest wrappers
(`tests/test_besm6_*.py`): SD SPI/arbiter/sector buffer, FAT directory/file
stream, media router/store, video text/scrollback, keyboard/PS-2, RTC, DMA,
boot/loader, etc. Run them with Icarus (and Yosys/Verilator lint where the
test asks for it).

```powershell
python -X utf8 -m pytest tests/test_besm6_media_router.py `
  tests/test_besm6_video_text.py -q
```

**Use it for.** Any peripheral, protocol, timing or board-glue change. These
benches are the place for SD/FAT/video/scrollback proof; the hybrid loop
cannot substitute.

## 4. Integration loop — full RTL / Icarus

**Purpose.** Sign-off reference for the complete RTL machine, including the
real `besm6_media`, and the full hosted `.dub` set.

**Tools.** `tools/rtl_sim.py` / `tools/dub_regression.py` with Icarus and the
full `sv/rtl/besm6_rtl.f` file list (`besm6_media` present), plus the
full-RTL hierarchical Verilator path (`verilator/hier/`) for equivalence.
The hierarchical path is not a speed replacement for Icarus.

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\dub-icarus" --jobs 1
powershell -File verilator/hier/build_hier_machine.ps1
```

**Use it for.** Media changes, final `.dub` sign-off, cycle-level media
behaviour, and any change where the hybrid result is ambiguous. The 13/13
hosted `.dub` result on Icarus is the reference; the hybrid 13/13 is a
pre-screen.

## Which loop must I run?

| Change | Minimum loop | Also required |
| --- | --- | --- |
| CPU/ALU/decoder/FPU/pipeline | CPU/FPU (core Verilator + lockstep) | fast functional for hosted `.dub` |
| Bus/MMU/extracode/print/math | fast functional (hybrid) | integration for media-adjacent changes |
| `besm6_media`, E57/E70/E71, drums/disks/tapes | **peripherals directed RTL + integration (real `besm6_media`)** | fast functional only as a pre-screen |
| SD/FAT/loader | peripherals directed RTL | integration |
| Video/scrollback/HDMI/keyboard | peripherals directed RTL | board top when claimed |
| Board top / P&R / timing | synthesis/P&R flow, not this document | measured numbers only |

## Media rule

**Any change to media semantics always requires a real-RTL media test.** The
hybrid C++ model is a copy of the standalone media model; it can be fast and
functionally exact for the hosted fixtures while still not being the RTL
`besm6_media` you are changing. A hybrid PASS on `assem`, the B examples or
Dhrystone is not evidence that an E57/E70/E71, drum, disk, tape, SD or FAT
change is correct. Run the directed media benches and the full-RTL Icarus
`.dub` set before claiming a media change is verified.

## Diagnostics are cheap by default

The fast loop is a regression, not a debugger. Defaults:

- no VCD/FST dump;
- no per-instruction `$display` / typed trace;
- no periodic or per-service full memory dump;
- one final state line, one final 32768-word memory image and the decoded
  output stream, which are the evidence the comparison needs.

If a job is not `PASS`, rerun **only that job** with a bounded trace:

```powershell
python -X utf8 tools/dub_regression.py ... --only <job> --trace-on-fail
```

`--trace-on-fail` re-runs the failing job once with `+TRACE=1`,
`+TRACEFROM` anchored at the failure's retired count, and a stride that keeps
the log under `--trace-max-lines` (default 4000) over `--trace-window`
retired instructions (default 20000). The original `+CHAROUT`/`+DUMPMEM`
evidence is untouched. The current machine testbench has no snapshot/restore,
so the supported form is a bounded rerun of the failing tail; when a
checkpoint is available, prefer restoring it and rerunning only the failing
segment.

## Build and reference caches

**Hybrid build cache.** `verilator/hybrid/build_hybrid_machine.ps1` hashes the
RTL file list, every included `.sv`/`.svh`, the testbench, the C++ media
sources and headers, the build recipe, the defines, the Verilator/C++
versions and the optimization flags. The fingerprint is printed and written
to `build-info.txt` / `fingerprint.txt`. Same fingerprint → reuse the
executable (local build or shared cache); any changed input → clean rebuild.
The build's memory watchdog walks only this build's process tree, so it cannot
kill an unrelated compiler or a concurrent P&R job.

**C# reference cache.** `tools/dub_regression.py` builds `CSharpBridge` once
before the workers start and caches the exact `csharp-fixture` directory under
`--cache-dir` (default `%TEMP%\opencode\besm6-dub-cache`). The key includes
the `.dub` bytes, the tape images used by the reference, the reference source
identity (or an explicitly supplied executable), the instruction limit and
`BESM6_EXECUTION_MODEL` / `BESM6_MONBOOT_ONLY`. A hit skips the C# run and
leaves the export/comparison path unchanged. Delete the cache directory to
force fresh reference runs.

Multiple worktrees are safe: the build key is content-based, not path-based,
and a worktree whose inputs differ computes a different key. A run never
reuses a cached executable whose fingerprint does not match the current tree.

## Parallelism

`tools/dub_regression.py --jobs N` starts up to N independent jobs after the
one C# build and the one simulator compile. Start with `--jobs 2` on this
4-core/8-thread host; A/B against `--jobs 4` for the specific job mix before
raising it. Each job writes its own directory and result, so separate output
roots are not required, but a fresh `--out-root` per run is still the rule.
