# M3b2a: exceptions, supervisor/native path and STOP in the pipeline

Date: 02.12.2026. Base HEAD: `d01ba3f` (`Add FPU and extracode boundary to
four-stage pipeline`).  This milestone does not touch the golden core, the
decoder/ALU/FPU, `besm6_arch_regs.sv`, filelists, `synth/**`, or CI, and no
commit is made.

M3b2a closes the synchronous control side of the M3b2 list in
`besm6_core_pipe`:

- real `STOP` retirement/halt, `clear_i`, `completion_held_i` and halt state;
- precise MEM-WB fetch/data fault exceptions with younger flush, no partial
  architectural commit, and a latched `pipe_fault_o`;
- supervisor entry/return: `MOD`, `EXT`, `*33`, `*46`, `*47`, `IJ reg=2/3`,
  saved/restored flags, M26/M23 state and return K/H;
- native/guest vector routing and the E75(16) arithmetic intercept, including
  overflow and div-zero consumption, with intercept priority over branch;
- a deterministic 79/80 canonical-opcode lockstep sweep plus the M3b1 service
  model.

IRQ entry/return and debug watchpoints are **not** in this milestone.  They
remain explicit ties (`irq_take_i=0`, `dbg_*=0`) and E67 is excluded from the
sweep.  Nothing fakes a successful IRQ/debug path.

## 1. Files

| File | Role |
|---|---|
| `sv/rtl/besm6_core_pipe.sv` | M3b2a control/exceptions/supervisor/intercept path |
| `sv/tb/besm6_core_pipe_lockstep_tb.sv` | directed programs 18-28, env holds, fault self-checks, supervisor-state comparison |
| `tests/test_besm6_core_pipe_lockstep.py` | directed 1-28 + precise fault tests |
| `tests/test_besm6_core_pipe_isa_sweep.py` | 79-opcode lockstep sweep |
| `tests/test_besm6_core_pipe_random.py` | unchanged 100 x 64 seeded-random lockstep |
| `docs/pipeline-m3b2a.md` | this report |

No new RTL helper is needed.  `besm6_arch_regs.sv` is used unchanged.

## 2. Implementation

### 2.1 STOP, clear, completion_held and halt

- `OP_STOP` is an ordinary supported instruction in ID.  It commits normally,
  increments `retired_o`, then sets `halted_q` on the same RETIRE edge.
- A STOP/extracode-terminal RETIRE flushes IF/ID, ID/EX, EX/MEM-WB and the
  fetch FIFO; later fetch is suppressed.  No younger instruction commits.
- `clear_i` resets pipeline stage registers, the fetch FIFO/PC (redirect to
  K=0/H=0), `retired_o`, halt/trap/fault/intercept state, the extracode
  controller and `besm6_arch_regs`.  It dominates commit and fetch.
- `completion_held_i` and environment `fault_i` hold the MEM-WB commit and
  freeze all younger stages without flushing them, matching the golden
  `control` hold_effect.  A held instruction commits once the hold drops.

### 2.2 Precise fetch/data faults

- Fetch faults travel with the fetch-FIFO entry (`if_id_fetch_fault`) and are
  carried to MEM-WB.  A data-side fault is attached to the speculative read or
  to the committing store/stack transaction.
- At MEM-WB the faulting instruction does not publish A/Y/R/C/M/K/H and does
  not increment `retired_o`.  Younger stages and the fetch stream are flushed
  and `pipe_fault_o` stays latched until `clear_i`/`flush_all_i`.
- Older instructions have already committed; there is no partial commit of the
  faulting instruction.
- This round deliberately has no fault vector/handler (the golden core has no
  per-instruction fault tag either).  `pipe_fault_o` is the precise-exception
  state, not a fake service completion.

### 2.3 Supervisor entry/return

`besm6_arch_regs` already owns the C# `SupervisorControl` image.  The pipeline
supplies the missing sequencing:

- a guest vector RETIRE asserts `sup_ext_entry_i`, saving M26/M23 and entering
  mode Extracode at the same RETIRE, exactly like the golden core;
- a vector-entering extracode spends one extra MEM-WB cycle so that its
  EnterExtracode save sees the next-sequential K/H image: the first edge
  advances K/H, the RETIRE edge saves M26 = K+1 and suppresses the ordinary
  advance.  This is needed because the pipeline advances K/H at RETIRE while
  the golden core advances at PVR;
- `IJ` is classified as ReturnFromInterrupt when SupervisorMode != 0.  It forms
  no EA, reads no operand, starts no extracode and publishes no M14.  Its RETIRE
  restores K from M26 (selector 2) or M27 (selector 3), H from M23[8], ApplyC
  from M23[4] and mode/address controls from M23;
- C is not restored, matching C#;
- vector/return RETIREs redirect IF and flush every younger stage.

M27 remains zero in this milestone because only IRQ entry writes it.

### 2.4 Native dispatch and intercept

- `*20/*21`, `MOD/EXT/*33/*46/*47` and an `IJ` outside supervisor mode take the
  CPU-owned guest vectors (`0x170/0x171` and `0x140+opcode`) without an external
  service request.
- `ext_vector_i=1` is the native-profile path for ordinary extracodes: the
  controller vectors instead of requesting a hosted service.  The directed
  native program checks that no `ext_req` is issued.
- E75(16) is supplied through `xc_intercept_set_i`; it loads exactly one
  pending intercept.  At MEM-WB a floating div-zero or overflow consumes it:
  div-zero suppresses A/Y, overflow publishes the saturated result first, and
  both redirect K=16/H=0 with C=0/ApplyC=0.  The intercept wins over a normal
  branch and flushes younger work.

## 3. Directed lockstep

TB output lines (all with `FIRST_DIVERGENCE` absent):

```text
PIPE_LOCKSTEP PASS prog=1 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=2 retired=160 memory_writes=3
PIPE_LOCKSTEP PASS prog=3 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=4 retired=160 memory_writes=4
PIPE_LOCKSTEP PASS prog=5 retired=160 memory_writes=1
PIPE_LOCKSTEP PASS prog=6 retired=160 memory_writes=1
PIPE_LOCKSTEP PASS prog=7 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=9 retired=160 memory_writes=1
PIPE_LOCKSTEP PASS prog=10 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=11 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=12 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=13 retired=3 memory_writes=0
PIPE_LOCKSTEP PASS prog=14 retired=3 memory_writes=0
PIPE_LOCKSTEP PASS prog=15 retired=3 memory_writes=0
PIPE_LOCKSTEP PASS prog=16 retired=3 memory_writes=0
PIPE_LOCKSTEP PASS prog=17 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=18 retired=3 memory_writes=0
PIPE_LOCKSTEP PASS prog=19 retired=12 memory_writes=0
PIPE_LOCKSTEP PASS prog=20 retired=16 memory_writes=0
PIPE_LOCKSTEP PASS prog=21 retired=12 memory_writes=0
PIPE_LOCKSTEP PASS prog=22 retired=12 memory_writes=0
PIPE_LOCKSTEP PASS prog=23 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=24 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=25 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=26 retired=24 memory_writes=0
PIPE_FAULT PASS prog=27 retired=4 mode=fetch
PIPE_FAULT PASS prog=28 retired=4 mode=data
```

Programs 18-26 compare K/H/A/Y/R/C/ApplyC/M1-M15/trap/unsupported/halted and
the supervisor state (mode/M23/M26/M27/status) at every retired index.
Programs 23/24 drive periodic environment fault/completion holds; both cores
must produce identical architectural streams despite different hold timing.
The TB masks only the transient golden `trap_o` bit at a snapshot edge where
the environment fault hold is high; the latched `pipe_fault_o` is checked by
programs 27/28 instead.

## 4. Opcode sweep

`tests/test_besm6_core_pipe_isa_sweep.py` runs one deterministic image per
canonical opcode through the same lockstep TB and M3b1 service model.

```text
ISA_SWEEP PASS opcodes=79/80 excluded=[55] retires=16/7
```

Covered forms:

| Canonical opcodes | Forms exercised |
|---|---|
| 0-1, 3, 8-25, 28-39, 66-73, 76-79 | ordinary/FPU/branch/stack/index/C forms |
| 26, 27, 38, 39 | `EXT`, `*33`, `*46`, `*47` supervisor vectors |
| 40-47, 49, 52, 53, 58, 59, 61-63 | E50-E57/E61/E64/E65/E72/E73/E75-E77 service model |
| 48, 50, 54 | E60/E62/E66 local reserved trap |
| 51 | E63 native vector (`+EXTVEC=1`) |
| 56, 57 | E70 service trap / E71 service halt |
| 60 | E74 halt |
| 64, 65 | `*20`/`*21` fixed guest vectors |
| 74 | `IJ` outside supervisor -> `0x14A` guest vector |
| 75 | `STOP` |

Excluded:

| Opcode | Reason |
|---|---|
| 55 (`*67`, E67) | debug-watch arm belongs to M3b2b; no fake success |

All other 79 canonical opcodes pass.  This is **not** a claim of full-ISA
functional closure: hosted service semantics, IRQ/debug and SoC/store-queue
behaviour remain outside this milestone.

## 5. Seeded random

`tests/test_besm6_core_pipe_random.py` is unchanged and still covers the M3a/
M3b1 supported mix:

```text
RANDOM_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99
```

## 6. Verification commands

Icarus (PowerShell; OSS CAD Suite under `%TEMP%\opencode\oss-cad`):

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"

iverilog -g2012 -s besm6_core_pipe_lockstep_tb -I sv/rtl `
  -o "$env:TEMP\opencode\pipe_m3b2a.vvp" `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_control.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_memory_if.sv `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/rtl/besm6_core.sv `
  sv/rtl/besm6_core_pipe.sv sv/tb/besm6_core_pipe_lockstep_tb.sv
```

Python:

```powershell
python -X utf8 -m unittest -v `
  tests.test_besm6_pipeline_units `
  tests.test_besm6_core_pipe_lockstep `
  tests.test_besm6_core_pipe_random `
  tests.test_besm6_core_pipe_isa_sweep `
  tests.test_pipeline_lockstep_compare
```

Result: **17 tests OK** plus the two printed PASS lines above.

Verilator:

```powershell
$env:VERILATOR_ROOT = "$suite\share\verilator"
verilator_bin.exe --lint-only -Wall -Wno-fatal `
  -Wno-UNUSEDPARAM -Wno-UNUSEDSIGNAL -Wno-DECLFILENAME `
  --top-module besm6_core_pipe -Isv/rtl `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv
```

Exit 0.  This invocation reports **0 warnings**; no warning was suppressed with
a new waiver.  Inherited golden/decoder/FPU warnings, if a different frontend
prints them, are unchanged by this milestone.

Yosys generic check/stat:

```powershell
yosys -Q -m slang -p "read_slang -j 1 --unroll-limit 10000 --single-unit `
  -I sv/rtl --top besm6_core_pipe `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_fetch_fifo.sv `
  sv/rtl/besm6_pipe_if.sv sv/rtl/besm6_pipe_hazard.sv `
  sv/rtl/besm6_core_pipe.sv; `
  synth -top besm6_core_pipe -noabc -noshare; check; stat -top besm6_core_pipe"
```

Result: `check` reports **0 problems**; **187648 cells** and **1655 FF**
(`$_DFFE_PP0P_` 1356, `$_DFFE_PP1P_` 12, `$_DFF_PP0_` 286, `$_DFF_PP1_` 1).
This is generic pre-ABC logic, not an area/fmax claim.  M3b1 reported
190365 cells / 1625 FF; the delta is the added control/exceptions/supervisor
sequencing plus sharing changes in the generic mapping.

## 7. What remains for M3b2b and M4

M3b2b (IRQ/debug, explicitly not claimed here):

1. IRQ entry via `irq_i/irq_vector_i/irq_ack`, M27/M23 save, ApplyC clear,
   RETIRE-only acceptance, and `IJ reg=3` return.
2. Debug watch: E67 arm, fetch/mem watchpoints, `PreviousDebugAbort`, `cont`,
   `dbg_hold_apply_c`, debug abort redirect without RETIRE, and the
   `dbg_*` observability ports.
3. IRQ/debug priority with the existing halt/fault/intercept/vector ordering.

M4 (SoC/store queue/CPI and full-ISA functional closure):

1. Store queue/backpressure and single-port fetch/data arbitration against the
   real SoC memory controller; current testbench uses immediate ready.
2. Wire the pipeline core into the SoC/filelist, MMU fault plumbing and the
   hosted/native wrapper without changing golden defaults.
3. Full-ISA functional coverage: 13 `.dub`, Dhrystone/BENSH, CPI measurements,
   hosted service semantics and the remaining E67/IRQ/debug cases.
4. Synthesis/fmax work for the FPU and the final M4 gate; generic cell counts
   here are not an fmax result.
