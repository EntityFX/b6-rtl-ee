# Full-machine Verilator via hierarchical Verilation (working, O0)

Status: **working full-RTL simulation path** for `besm6_machine_tb` under
Verilator on Windows. `besm6_media` remains the RTL module; nothing is
blackboxed or replaced by a C++ model. This is a simulation-equivalence
result, not media signoff, synthesis, or timing closure.

The previous note `verilator-full-machine-blocker.md` documented the blocker:
the flattened machine produced one 287.6 MB root translation unit (the media
module was ~97% of it), and `--output-split*` could not split a single
generated function. This note records the route that works.

## What changed

1. **P0 portability fix in `sv/rtl/besm6_machine.sv`.** The wrapper instance
   now drives its defaulted hosted-service inputs explicitly:
   `profile_hosted_i=1`, `profile_we_i=0`, `profile_hosted_rst_i=1`,
   `service_present_i={80{1'b1}}`, `service_present_we_i=0`,
   `service_present_rst_i={80{1'b1}}`, `xc_supervisor_i=0`,
   `xc_privileged_i=0`, `supervisor_ret_i=0`. It also ties the unused *77 MMIO
   port to its trap-safe defaults (`mmio_ready_i=1`, `mmio_rdata_i=0`,
   `mmio_error_i=1`). Icarus applied the port defaults; Verilator ties
   unconnected inputs to 0, which selected native dispatch and dropped hosted
   `*64/*71`. Icarus `smoke`/`hello` and `tests.test_besm6_media` remain
   unchanged and pass.
2. **`sv/rtl/besm6_xc_wrapper.sv`** drives `media_probe_unit_i=6'd24`
   explicitly (same reason).
3. **`sv/rtl/besm6_media.sv`** carries the comment-only metacomment
   `/*verilator hier_block*/`. It is inert for Icarus/synthesis; Verilator
   uses it to emit media as a separate hierarchical model.
4. **`sv/tb/besm6_machine_tb.sv`** guards its media-internal diagnostic
   ($E71/$E70/$E57) with `ifndef BESM6_TB_NO_MEDIA_PROBES`. Hierarchical
   Verilation cannot read symbols inside a `hier_block`; the define is set
   only for the Verilator build. Icarus is unchanged.

No CPU/bus/print/math RTL was changed.

## Implementation

The full flow is `verilator/hier/build_hier_machine.ps1`. It uses
`verilator/hier/makewrap.c` because Verilator's hierarchical makefiles embed
native Windows paths in `make` recipes and invoke the Perl launcher. The
wrapper:

- rewrites drive-letter paths in the generated `*_hier.mk` and
  `*__hierMkArgs.f` files to forward slashes;
- points the child Verilation at `verilator_bin.exe` (the portable Perl
  launcher cannot find its install root here);
- keeps `argv[0]="make"` so recursive `$(MAKE)` calls use the wrapper too.

Key Verilator flags:

```
--cc --exe --main --timing --hierarchical -O0
-DBESM6_SIM_PRELOAD -DBESM6_TB_NO_MEDIA_PROBES
-CFLAGS -D_GLIBCXX_USE_CXX11_ABI=0
```

C++ build:

- media hierarchical model: **`-O0`, `-j1`** (this is the 130 MB function);
- top model: `-O0`, `-j4`;
- final link: `-Wl,--stack,1073741824` (the O0 media function needs more than
  the 1 MB Windows default stack; without this the process dies with
  `STATUS_STACK_OVERFLOW`).

## Cost (measured on this host, 24 GB RAM / 8 threads)

| Stage | Wall | Peak RSS |
| --- | ---: | ---: |
| Verilator generation (hierarchical, O0) | 14.4 s | 0.9 GB |
| Media model C++ compile (`-O0`, j1) | 383.9 s | **14.2 GB** |
| Top model build/link (`-O0`, j4) | 46.9 s | 1.9 GB |
| Total build | ~7.5 min | 14.2 GB |

Generated C++: **142.16 MB in 122 files**. Largest TU:
**129.73 MB** (`Vbesm6_media_7_besm6_media_7__0.cpp`). That is still one
un-splittable function at O0; hierarchical Verilation isolates it but does not
shrink it below ~130 MB. `-O1`/default bloat it to ~211 MB, so O0 is
deliberate. Flattened default-optimization build was 310 MB / 287.6 MB root.

## Results

Icarus is the reference (`tools/rtl_sim.py` for `smoke`/`hello`,
`tools/dub_regression.py --only assem` for the hosted fixture).

| Fixture | Verilator result | Icarus | Comparison |
| --- | --- | --- | --- |
| `smoke.mem` | PASS, `cycles=12`, chars `n=0`, `A=123456789abc`, `retired=3` | PASS, `cycles=13` | state exact; cycles differ by the known one-tick TB artifact |
| `hello.mem` | PASS, `MACHINE_CHARS n=3 2d 42 fe`, `cycles=43`, `retired=2`, K=1001/H=1, A=0, M14=1002 | PASS, `cycles=44` | chars and state exact; cycles -1 artifact |
| `examples/assem.dub` | PASS (`MACHINE_TB PASS expect=3`) | PASS vs C# | `retired=880206`, K=1002 H=0 A=09817bea0000 Y=0 R=06 C=1000 M14=0, trap=0; 1302/1302 output bytes identical (SHA-256 equal); 32768/32768 memory words identical; cycles 3,737,456 vs 3,737,457 |

`assem` run command plusargs were taken unchanged from the Icarus
`dub_regression` record: `+MEM`, `+BOOTK=1032`, `+EXPECT=3`,
`+PRINT_DEFERRED=1`, `+DRUM1`, `+DISK`, `+TAPE_ID=B6FBB3E73009`,
`+DISK_RW=0`, `+CHAROUT`, `+DUMPMEM`.

## Speed

`assem`: Verilator **332.8 s** (3,737,456 cycles, ~11.2 k cycles/s) versus
Icarus **243.1 s** for the same run on the same host. At O0 the hierarchical
media model is **slower than Icarus** (~0.73x); the O0 giant function dominates.
This path is
for full-RTL equivalence checks, not for a fast regression. CPU/FPU work
should stay on the existing `besm6_core_pipe` O1 harness.

## Caveats

- **Full RTL, not hybrid**: media is `besm6_media.sv`; there is no C++ media
  model and no blackbox. It is still not "media signoff".
- The TB media-internal probes are omitted in this build
  (`BESM6_TB_NO_MEDIA_PROBES`); they are diagnostics only, not checks.
- The known one-cycle difference comes from Icarus/TB scheduling; all
  architectural state, memory and output are exact.
- Windows-only build plumbing (`makewrap.c`); the RTL changes are portable.
- `-O1` for the media model would be ~211 MB and was not attempted; it is very
  likely over this host's memory budget.

## Reproduce

```powershell
powershell -NoProfile -ExecutionPolicy Bypass `
  -File verilator/hier/build_hier_machine.ps1

$exe = "$env:TEMP\opencode\vlmachine\hier\build\Vbesm6_machine_tb.exe"
& $exe "+MEM=$PWD/sv/tb/fixtures/hello.mem" "+EXPECT=1"
& $exe "+MEM=$PWD/sv/tb/fixtures/smoke.mem" "+EXPECT=2"
```
