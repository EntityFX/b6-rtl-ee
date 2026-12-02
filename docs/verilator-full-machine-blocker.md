# Full-machine Verilator investigation — results (stopped)

> **Update (02.12.2026):** a working full-RTL route was found with
> `/*verilator hier_block*/` on `besm6_media` plus `-O0`. It is slower than
> Icarus but builds and passes `smoke`, `hello` and `assem` exactly. See
> `verilator-hierarchical-machine.md`. The note below remains the record of
> the flattened-build attempt.

Decision: **do not pursue full-machine Verilator further.**  Use
`../verilator/` (`besm6_core_pipe`, O1) for CPU/FPU/CPI and Icarus for the
full `.dub` / media regression.  This directory is kept as a results note only;
no build scripts, generated trees or RTL changes remain.

## P0: was `print_start` an RTL bug?

**No.  The evidence points to a Verilator-specific unconnected-default-pin
issue, not an RTL bug.**  No RTL change should be merged into main.

What was tried and observed:

1. `hello.mem` in the Verilator machine TB: `MACHINE_CHARS n=0`,
   `cycles=11` (Icarus: `n=3 2d 42 fe`, `cycles=44`), while final K/H/A/Y/R/C/
   M14/MFLAT, `trap/unsupported/xc_unsupported` and all 32768 memory words were
   exact.
2. Holding the one-cycle `print_start`/`math_start`/`media_start` through
   `W_WAIT` until the service reports busy was implemented and Icarus stayed
   identical — but hello still failed.  So the start pulse was not the cause.
3. Starting the TB with `rst=0` and asserting a real 0→1 reset edge was
   implemented and Icarus stayed identical — but hello still failed.
4. Root cause found in the RTL structure:
   `besm6_service_dispatch`/`besm6_supervisor` initialize
   `profile_hosted_q` and `service_present_q` from
   `profile_hosted_rst_i` / `service_present_rst_i`.  `besm6_machine` leaves
   those wrapper inputs **unconnected**.  Icarus applies the wrapper port
   defaults (`profile_hosted_rst_i=1`, `service_present_rst_i={80{1'b1}}`);
   Verilator's `PINMISSING` handling ties unconnected inputs to **0**.  The
   wrapper therefore selects the native/empty-service path: `disp_service=0`,
   `disp_vector_valid=1`, `state_q=W_DONE`, no hosted service.  The machine
   ties the golden core's `ext_vector_i` to 0, so the CPU retires the `*64`
   instruction with no print.  This exactly matches the observed
   `cycles=11`, `n=0`, `trap=0`.
5. An explicit connection of those defaulted inputs
   (`profile_hosted_*`, `service_present_*`, `xc_*`, `supervisor_ret_i`,
   `mmio_*`) in `besm6_machine.sv` was written, but **not rebuilt or tested**
   before the stop.  It was reverted.  It is the correct direction only if the
   full-machine Verilator path is ever revisited; it is not an Icarus fix.

Conclusion: for Icarus, the RTL behavior is correct.  The mismatch is
Verilator not honoring default input-port values on unconnected pins.  Do not
merge the experimental start-hold/reset/connection edits.

## Smoke / hello before stopping

Last tested build: `-O0 -fgate`, `--output-split 1000
--output-split-cfuncs 1000`, `-j1`, with the (now reverted) start-hold + TB
reset experiment.  It did **not** include the explicit dispatch-CSR connection
fix.

| Fixture | Result |
| --- | --- |
| `smoke.mem` | **PASS**: `MACHINE_TB PASS expect=2`; chars `n=0`; retired/K/H/A/R/C/M14 exact; 32768 memory words **0 differing**; cycles 12 vs Icarus 13 (known artifact). |
| `hello.mem` | **FAIL**: `MACHINE_CHARS n=0` vs Icarus `n=3 2d 42 fe`; cycles 11 vs 44; final architectural state and 32768 memory words exact; TB fails only `hello char count`. |
| `assem.dub` | Not run to completion.  At C++ `-O0` the previous full-machine binary did not finish within 120 s; plus the print/service mismatch would fail output.  Icarus reference: 3,737,457 cycles / 220.3 s. |

## Build cost / media TU

| Item | Value |
| --- | --- |
| Generated C++ | 140.99 MB in 125 files (`-O0 -fgate`, split 1000) |
| Largest TU | `Vbesm6_machine_tb_besm6_media__0.cpp` = **137,451,206 bytes** |
| Media share | ~97.5% of generated C++ (the 131.1 MB figure in earlier notes is MiB) |
| Peak `cc1plus` RSS | **~11.6–12.5 GB** (media TU) |
| Build wall / make | **398.8 s / 386.3 s** at `-j1` (earlier `-j4`: 318.0 s / 306.5 s) |
| Output binary | ~41 MB |

`--output-split`/`--output-split-cfuncs` 2000, 5000 and 1000 all leave the
same 137,451,206-byte media TU: it is a single generated function with local
variables, which Verilator cannot split.

### O1 result

`-O1 -fgate` does **not** fit this route.  It re-merges the machine into one
**301,686,876-byte** `___024root` translation unit (64.1 s generation,
5.13 GB Verilator allocation).  That TU is the same unbuildable shape as the
default-optimization build; O1 is not a memory improvement for the full
machine.  Do not retry it without a much larger compiler host.

## What is reusable

* This results note only.
* The owned/correct path remains `../verilator/`:
  `besm6_core_pipe` harness with O1 for CPU/FPU/CPI, plus `verify.ps1` A/B.
* For full `.dub` / media: keep Icarus (`tools/dub_regression.py`).

## If full-machine Verilator is revisited later

1. Explicitly connect the wrapper's defaulted inputs in
   `besm6_machine.sv` (especially `profile_hosted_rst_i`,
   `service_present_rst_i`, `profile_hosted_i`, `service_present_i`, and the
   `mmio_*` defaults).  This is portable RTL cleanup that should leave Icarus
   unchanged; test `hello`/`smoke` before any `.dub`.
2. Only then consider `assem`; at `-O0` the full machine is not competitive
   with Icarus (media compile 12+ GB, simulation slow).
3. Do not blackbox media/print if full `.dub` RTL signoff is required; a
   blackboxed build is not equivalent verification.
4. Do not hand-write a full-machine C++ emulator; it would duplicate the
   golden C#/Icarus differential.
