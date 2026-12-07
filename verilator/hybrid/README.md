# Hybrid machine: full RTL + C++ media model

Builds `besm6_machine_tb` with the **full RTL CPU/bus/MMU/print/math** and the
media service replaced by the C++ model copied into `hybrid/vendor/` from the
former standalone `b6-rtl-ee-media-cpp` worktree. The RTL `besm6_media` on Icarus remains the
signoff reference; this path is a speed harness, not media signoff.

This is the **fast functional loop**. The four simulation loops, the
media-signoff rule and the cheap-diagnostics policy are in
[`docs/simulation-loops.md`](../../docs/simulation-loops.md).

Status (historical, pre-merge `e0ec171`; the coordinated re-measurement is
added after the next heavy-job window):

| Fixture | Result | Notes |
| --- | --- | --- |
| `smoke.mem` | PASS | state, 32768 words, chars exact; cycles 12 vs Icarus 13 |
| `hello.mem` | PASS | state, 32768 words, chars `2d 42 fe` exact; cycles 43 vs 44 |
| `examples/assem.dub` | PASS | retired 880206, K=1002/H=0/A=09817bea0000/Y=0/R=06/C=1000; 32768/32768 words and 1302/1302 output bytes exact; variant D cycles 2,600,947 (variant A 3,706,434 vs Icarus 3,737,457) |

Variant D (pipeline + O2) `assem` wall clock: **24.4 s vs 220.3 s Icarus** on
this host (~9.0x); all **13/13** hosted `.dub` files are exact through
`--hybrid-exe` (**1284.5 s vs 11717.2 s, ~9.1x**). The golden-core variant A is
~99 s. The full-RTL hierarchical Verilator path is ~333 s for the same run.

## Build

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1
```

Defaults: `-Opt 1`, 4 build jobs, output under
`%TEMP%\opencode\vlmachine\hybrid\build`. Use `-Force` to rebuild.

Historical cost on this host (24 GB RAM / 8 threads, pre-merge `e0ec171`):

| Stage | Value |
| --- | ---: |
| Build wall | ~53-76 s (run-to-run variance) |
| Peak RSS | ~2.0-2.1 GB |
| Generated C++ | 20.7 MB in 19 files (largest TU 15.71 MB) |
| Executable | 4.28 MB (static MinGW runtime) |

For comparison, the full-RTL hierarchical media build is ~7.5 min and 14.2 GB
peak. The hybrid excludes `besm6_media.sv` and `besm6_media_mem_sim.sv`; only
the compact DPI shim and the C++ model are compiled.

### Fingerprinted build cache

The build is content-addressed. Before doing anything it hashes:

- the RTL file list and every `.sv`/`.svh` reachable through `` `include ``
  (media is the DPI shim, not `besm6_media.sv`);
- `sv/tb/besm6_ram.sv` and `sv/tb/besm6_machine_tb.sv`;
- `hybrid/media_dpi.*`, `hybrid/vendor/media_*.{h,cpp}` and their include
  closure;
- the `-D` defines, `-PipeCore`, `-Opt`, `-CxxOpt`, the hard-coded CFLAGS/
  LDFLAGS and the build script itself;
- the Verilator, g++ and make versions.

The 20-hex fingerprint is printed, written to `build-info.txt` and
`fingerprint.txt`, and used as the shared cache key below
`<parent-of-BuildRoot>\hybrid-cache\<fingerprint>`. The same key reuses the
executable (local or shared cache); any changed input forces a clean rebuild
and updates the cache. This is what keeps multiple worktrees from silently
running an exe built from other RTL. Use `-CacheRoot` to relocate the shared
cache, `-NoCache` to disable it, or `-PrintFingerprint` to inspect the key
without building.

The build watchdog now samples **only this build's process tree** (the
`verilator`/`make` root and its descendants). It no longer scans every `g++`,
`cc1plus`, `make` or `verilator_bin` on the host, so a concurrent build or a
P&R job is neither charged to this build nor killed by it. `generate:` and
`make:` report the sampled tree peak separately; `build total` reports the
build wall time.

## Faster variants

Two independent levers are exposed by the build script:

```powershell
# A: current hybrid (golden core, Verilator -O1, default C++ OPT_*)
...\build_hybrid_machine.ps1 -BuildRoot <A> -Force

# B: pipeline CPU core
...\build_hybrid_machine.ps1 -BuildRoot <B> -PipeCore -Force

# C: Verilator -O2 plus C++ OPT_FAST/OPT_SLOW/OPT_GLOBAL=-O2
...\build_hybrid_machine.ps1 -BuildRoot <C> -Opt 2 -CxxOpt -O2 -Force

# D: pipeline + O2
...\build_hybrid_machine.ps1 -BuildRoot <D> -PipeCore -Opt 2 -CxxOpt -O2 -Force
```

The same settings can be supplied through the environment:
`BESM6_PIPE_CORE=1`, `BESM6_OPT_LEVEL=2`, `BESM6_CXX_OPT=-O2`.

When `-CxxOpt` is set the script generates with `--cc --exe --main --timing`
and then runs the generated makefile itself, because Verilator hard-assigns
`OPT_FAST`/`OPT_SLOW`/`OPT_GLOBAL`; a plain `-CFLAGS -O2` is overridden by
`OPT_FAST=-Os` on the compile line.

Measured on `examples/assem.dub` against the existing full-RTL Icarus
reference (same HEAD `e0ec171`; Icarus ~229 s, not rerun during this
measurement). Host was also running a separate full hybrid 13 job at that
time (that run is now complete: 13/13 exact), so wall
times are noisy; one run per variant.

| Variant | Build wall | Peak RSS | Exe | `assem` wall | Cycles | Exact |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| A golden, default | 55.9 s | 2022 MB | 4.28 MB | 97.72 s | 3,706,434 | yes |
| B pipeline | 48.7 s | 2089 MB | 4.28 MB | 52.81 s | 2,600,947 | yes |
| C golden + O2 | 52.6 s | 2023 MB | 3.98 MB | 37.34 s | 3,706,434 | yes |
| D pipeline + O2 | 53.6 s | 2065 MB | 3.97 MB | **25.67 s** | 2,600,947 | yes |

"Exact" means state line (ignoring `cycles`), all 32768 RAM words and the
1302-byte character stream match Icarus; `hello` also matches state, 32768
words and `2d 42 fe` for every variant. Speedups: B 1.85x, C 2.62x, D 3.81x
over A; D is ~8.9x faster than the ~229 s Icarus reference. Pipeline hybrid
cycles are higher than the pure-RTL pipeline figure (2,566,819) because the
DPI media service is not cycle-accurate; architectural results are unaffected.

Recommended fastest exact variant: **D (pipeline + O2)**. A second `assem`
run of D gave 25.4 s, so the result is stable. The full 13 hosted `.dub` set
passes exact with D through `--hybrid-exe` (13/13; 1284.5 s total). The hybrid
is still not media signoff and not cycle-accurate; run the full 13 on Icarus for
signoff.

## Run

```powershell
$exe = "$env:TEMP\opencode\vlmachine\hybrid\build\Vbesm6_machine_tb.exe"
& $exe "+MEM=$PWD/sv/tb/fixtures/hello.mem" "+EXPECT=1"
& $exe "+MEM=$PWD/sv/tb/fixtures/smoke.mem" "+EXPECT=2"
```

For `assem`, use the normal `dub_regression`/`export_rtl_fixture` fixture and
the same plusargs as the Icarus reference:

```powershell
& $exe "+MEM=<fixture>\memory.hex" "+EXPECT=3" "+BOOTK=1032" `
  "+MAXC=40000000" "+PRINT_DEFERRED=1" `
  "+CHAROUT=<out>.chr" "+DUMPMEM=<out>.mem" `
  "+DRUM1=<fixture>\drum-1.hex" "+DISK=<fixture>\disk-24.hex" `
  "+TAPE_ID=B6FBB3E73009" "+DISK_RW=0"
```

To run the whole hosted set through a prebuilt hybrid exe, the runner skips the
Icarus compile and keeps the same plusargs and comparisons:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\dub-hybrid-D" `
  --hybrid-exe "$env:TEMP\opencode\vlmachine\hybrid-D\build\Vbesm6_machine_tb.exe" `
  --jobs 2
```

### Parallel jobs and the C# reference cache

The runner builds `CSharpBridge` once before any worker and compiles the
Icarus machine once (not used with `--hybrid-exe`). Then `--jobs N` starts up
to N independent jobs, each with its own directory and result. Start at
`--jobs 2` on the 4-core/8-thread host; A/B against `--jobs 4` before raising
it for a new job mix.

The C# reference result is cached under `--cache-dir` (default
`%TEMP%\opencode\besm6-dub-cache`). The key covers the `.dub` bytes, the tape
images, the reference source/executable identity, the instruction limit and
`BESM6_EXECUTION_MODEL`/`BESM6_MONBOOT_ONLY`. A hit restores the exact
`csharp-fixture` directory, so export, media planning and comparisons are
unchanged. Delete the cache directory to force fresh reference runs; use
`--no-cache` for a one-off uncached run.

### Diagnostics are cheap by default

No VCD/FST, no per-instruction trace and no periodic memory dump. The required
evidence is one final state line, one final 32768-word memory image and the
decoded output. On a non-PASS job, `--trace-on-fail` opts into one bounded
rerun: `+TRACEFROM` is anchored at the failure's retired count,
`--trace-window` (default 20000) bounds the covered instructions and
`--trace-max-lines` (default 4000) bounds the log via a stride. The original
output/memory evidence is not overwritten. The machine testbench has no
snapshot/restore, so this bounded tail rerun is the supported form; when a
checkpoint is available, restore it and rerun only the failing segment.

## Verify

Smoke/hello (runs Icarus and the hybrid, compares state, all 32768 words and
the character stream):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/check_hybrid.ps1
```

`assem` (Icarus reference + hybrid + state/memory/output comparison; pass
`-NoIcarus` only when the reference files already exist in `-WorkRoot`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/check_assem_hybrid.ps1 `
  -FixtureDir "$env:TEMP\opencode\assem-hybrid\run1\assem\rtl-fixture"
```

Standalone DPI shim/model self-test (E71 bytes, E57 floor/delay/Forex,
unsupported traps):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/run_media_dpi_selftest.ps1
```

## Layout

| Path | Purpose |
| --- | --- |
| `sv/rtl/services/besm6_media_dpi.sv` | Port-compatible DPI shim; uploads planned guest ranges, calls the model, writes back changed words, drains E71 bytes |
| `hybrid/media_dpi.h/.cpp` | C ABI adapter: model lifecycle, guest shadow, upload plan, dirty list, hex loaders |
| `hybrid/vendor/media_model.*` | Full C++ media model (copied unchanged) |
| `hybrid/vendor/media_capi.*` | Vendor C ABI (renamed from `media_dpi.*` to avoid an object-file basename collision) |
| `hybrid/minimal/*` | Earlier minimal model, retained for reference, not built |
| `verilator/hybrid/*.ps1` | Build/check/self-test scripts |
| `docs/hybrid-media-dpi.md` | DPI API and integration details |

## Loops and media signoff

| Loop | What runs | Use it for |
| --- | --- | --- |
| Fast functional (this directory) | full RTL CPU/bus/MMU/print/math + C++ media DPI | hosted `.dub` regression, CPU/print/math/bus/MMU pre-screen |
| CPU/FPU | core Verilator + lockstep TBs, no media | decoder/ALU/FPU/hazard/pipeline/CPI |
| Peripherals | small directed RTL benches (Icarus) | SD/FAT, media router/store, video/scrollback, keyboard, RTC, DMA, boot/loader |
| Integration | full RTL / Icarus with real `besm6_media`; full-RTL hierarchical Verilator | media sign-off, final `.dub` proof, cycle-level media |

**Media rule.** Any change to media semantics always requires a real-RTL
media test. A hybrid PASS on `assem`, the B examples or Dhrystone is not
evidence that an E57/E70/E71, drum, disk, tape, SD or FAT change is correct.
Run the directed media benches and the full-RTL Icarus `.dub` set before
claiming a media change is verified. The hybrid PASS also does not replace
board-top integration/P&R, the SD protocol, or the video/scrollback/HDMI/
keyboard paths.

## Caveats

- Not full-RTL media signoff, not synthesis/timing, not DRAM/ECC.
- The DPI shim is not cycle-accurate. final state/memory/output are exact for
  the fixtures above; cycle counts differ.
- E57/E70/E71 semantics come from the standalone model; see its supported /
  unsupported table in `hybrid/vendor/README.md`.
- No host file I/O. File catalogs are populated from harness plusargs; file
  bytes must already be in the nominated dense slot.
- The vendor model is a copy; re-copy it if the standalone model changes.
