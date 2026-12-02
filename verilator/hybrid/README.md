# Hybrid machine: full RTL + C++ media model

Builds `besm6_machine_tb` with the **full RTL CPU/bus/MMU/print/math** and the
media service replaced by the C++ model from the standalone
`b6-rtl-ee-media-cpp` worktree. The RTL `besm6_media` on Icarus remains the
signoff reference; this path is a speed harness, not media signoff.

Status (this worktree, branch `hybrid-media`):

| Fixture | Result | Notes |
| --- | --- | --- |
| `smoke.mem` | PASS | state, 32768 words, chars exact; cycles 12 vs Icarus 13 |
| `hello.mem` | PASS | state, 32768 words, chars `2d 42 fe` exact; cycles 43 vs 44 |
| `examples/assem.dub` | PASS | retired 880206, K=1002/H=0/A=09817bea0000/Y=0/R=06/C=1000; 32768/32768 words and 1302/1302 output bytes exact; cycles 3,706,434 vs Icarus 3,737,457 |

`assem` wall clock: **~113-129 s hybrid** vs **~250 s Icarus** on this host
(~2.0-2.2x). The full-RTL hierarchical Verilator path is ~333 s for the same
run.

## Build

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hybrid/build_hybrid_machine.ps1
```

Defaults: `-Opt 1`, 4 build jobs, output under
`%TEMP%\opencode\vlmachine\hybrid\build`. Use `-Force` to rebuild.

Measured cost on this host (24 GB RAM / 8 threads):

| Stage | Value |
| --- | ---: |
| Build wall | ~53-76 s (run-to-run variance) |
| Peak RSS | ~2.0-2.1 GB |
| Generated C++ | 20.7 MB in 19 files (largest TU 15.71 MB) |
| Executable | 4.28 MB (static MinGW runtime) |

For comparison, the full-RTL hierarchical media build is ~7.5 min and 14.2 GB
peak. The hybrid excludes `besm6_media.sv` and `besm6_media_mem_sim.sv`; only
the compact DPI shim and the C++ model are compiled.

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
| `sv/rtl/besm6_media_dpi.sv` | Port-compatible DPI shim; uploads planned guest ranges, calls the model, writes back changed words, drains E71 bytes |
| `hybrid/media_dpi.h/.cpp` | C ABI adapter: model lifecycle, guest shadow, upload plan, dirty list, hex loaders |
| `hybrid/vendor/media_model.*` | Full C++ media model (copied unchanged) |
| `hybrid/vendor/media_capi.*` | Vendor C ABI (renamed from `media_dpi.*` to avoid an object-file basename collision) |
| `hybrid/minimal/*` | Earlier minimal model, retained for reference, not built |
| `verilator/hybrid/*.ps1` | Build/check/self-test scripts |
| `docs/hybrid-media-dpi.md` | DPI API and integration details |

## Caveats

- Not full-RTL media signoff, not synthesis/timing, not DRAM/ECC.
- The DPI shim is not cycle-accurate. final state/memory/output are exact for
  the fixtures above; cycle counts differ.
- E57/E70/E71 semantics come from the standalone model; see its supported /
  unsupported table in `hybrid/vendor/README.md`.
- No host file I/O. File catalogs are populated from harness plusargs; file
  bytes must already be in the nominated dense slot.
- The vendor model is a copy; re-copy it if the standalone model changes.
