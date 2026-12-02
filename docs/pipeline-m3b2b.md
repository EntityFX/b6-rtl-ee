# M3b2b: IRQ entry/return, debug watchpoints and the final commit priority

Date: 02.12.2026. Base HEAD: `a60bf2c` (`Add exception and supervisor path to
four-stage pipeline`).  Only pipeline files, their tests and this document were
changed.  The golden `besm6_core.sv`, `besm6_control.sv`, `besm6_arch_regs.sv`,
decoder/ALU/FPU, memory_if, filelists, `synth/**` and CI were not edited.  No
commit is made.

M3b2b closes the last two control paths of `besm6_core_pipe`:

- native IRQ entry/return (`irq_i/irq_vector_i/irq_ack_o`,
  `irq_return_k_o/irq_return_h_o/irq_supervisor_o`), with M27/M23 save,
  ApplyC clear, RETIRE-only acceptance, `IJ reg=3` return and blocked/held
  request behaviour;
- the E67 debug-watch owner (arm, one-shot fetch/memory hit,
  `PreviousDebugAbort`, cont redirect, abort without retire,
  `dbg_hold_apply_c`, observability ports);
- the final MEM-WB priority and the matching flush/redirect behaviour;
- an 80/80 canonical-opcode lockstep sweep including E67 (opcode 55);
- IRQ- and E67-injected seeded-random lockstep.

## 1. Files

| File | Role |
|---|---|
| `sv/rtl/besm6_core_pipe.sv` | IRQ entry/return, debug watch, commit priority/flush |
| `sv/tb/besm6_core_pipe_lockstep_tb.sv` | directed 29-36, IRQ injector, E67 arm fields, debug/IRQ event self-checks |
| `tests/test_besm6_core_pipe_lockstep.py` | directed 1-36 with exact retire counts |
| `tests/test_besm6_core_pipe_random.py` | 100x64 IRQ random + 100x64 E67/IRQ random |
| `tests/test_besm6_core_pipe_isa_sweep.py` | 80/80 opcode sweep, E67 included |
| `docs/pipeline-m3b2b.md` | this report |

No new RTL helper is needed.  `besm6_arch_regs.sv` is used unchanged.  The
only testbench ordering changes are declaration-before-use cleanups so the
same TB also elaborates under Icarus 14 from the OSS CAD Suite; behaviour is
unchanged for Icarus 12.

## 2. Implementation

### 2.1 IRQ entry and return

The pipeline owns the same state machine as the golden core:

- `irq_i` is edge-detected into `irq_pending_q`; a level held through the
  acknowledge never enters twice;
- acceptance is `irq_pending_q && retire && !irq_block`, i.e. only on a
  MEM-WB commit;
- `irq_block` reproduces the golden set: debug abort, the E67 arm-pending
  window, halt/trap/fault, vector-transfer extracodes, unsupported and
  `IJ` return.  A blocked cause keeps `irq_pending_q` set and is retried at the
  next RETIRE;
- on acceptance the retiring instruction still publishes its own A/Y/R/C/M
  state and increments `retired_o`; then K = `irq_vector_i` (zero-extended
  9 -> 15), H = 0, ApplyC = 0, Mode = Interrupt, M23 = `CaptureFlags()`,
  M27 = the next instruction word.  C is not restored or cleared, matching
  C# `EnterExternal`;
- `IJ` executed while `sup_mode != 0` is `ReturnFromInterrupt`: K = M26 for
  selector 2, M27 for selector 3, H = M23[8], ApplyC = M23[4], Mode from
  M23[3:2]; C is unchanged.  `irq_active_q` is cleared on that return and
  `irq_supervisor_o` reports the interrupt-supervisor state.

The golden core advances K/H at PVR, so its `k_o/h_o` at RETIRE already
describe the *next* half-word and `besm6_arch_regs` saves
`M27 = k_o`, `M23[8] = h_o`.  The pipeline advances K/H at RETIRE.  To make the
unchanged `besm6_arch_regs` save the same image, an IRQ-accepting instruction
spends one MEM-WB pre-advance cycle:

1. the pre-advance edge advances K/H by the ordinary sequential rule and does
   not commit;
2. the commit edge suppresses the ordinary advance and asserts `irq_take`;
3. `besm6_arch_regs` therefore saves the golden next-sequential K/H in
   M27/M23, then redirects to the vector.

The pre-advance flag is sticky while the instruction is held in MEM-WB, so an
external `completion_held_i` cannot cause a second advance.  The pipeline also
redirects its own fetch PC to `{6'b0, irq_vector_i}`/H=0 and flushes IF/ID,
ID/EX, EX/WB and the fetch FIFO.  In particular, an IRQ accepted on a
committing store wins the fetch redirect over the conservative store-to-fetch
redirect; the younger stream is flushed either way and the return to M27
re-fetches it after the store is visible.

### 2.2 Debug watchpoints (E67)

The pipeline owns `dbg_fetch_armed_q`, `dbg_mem_armed_q` (mode 1 = write,
mode 2 = read), the watch/cont addresses, `dbg_prev_abort_q` and the one-cycle
E67 branch pending bit:

- an arm request with `dbg_arm_valid_i` latches the watch, cont and the xfer
  target (`xfer`, else `PreviousDebugAbort`, else `cont`); mode 0 arms a fetch
  watch, modes 1/2 arm a memory watch;
- the E67 RETIRE takes the pending xfer branch, holds ApplyC across the retire
  (`dbg_hold_apply_c`), records M14/R as an ordinary extracode and flushes
  younger stages;
- a fetch watch matches the committing instruction's K with `!H`; a memory
  watch matches the store intent, the operand-read intent, or the current
  stack micro-step address and direction.  The E67 word that arms a watch is
  never the target of its own arm;
- on a hit the instruction does not retire, does not publish A/Y/R/C/M/K/H and
  does not write memory; IF/ID, ID/EX, EX/WB and the FIFO are flushed and IF is
  redirected to `cont` with H=0, C=0, ApplyC=0.  The one-shot watch is disarmed
  and `dbg_prev_abort_o` records `cont`;
- a matching read watch suppresses the speculative EX data read and the
  extracode service start before they can escape, so aborting an extracode
  operand read cannot issue a ghost service request;
- `dbg_fetch_armed_o`, `dbg_mem_armed_o`, `dbg_mode_o`, `dbg_watch_addr_o`,
  `dbg_hit_o`, `dbg_hit_cont_o` and `dbg_prev_abort_o` are exposed.

The fetch watch is evaluated on the committing instruction rather than in RPK.
This is architecturally exact for the in-order pipeline: a speculative fetch
that is flushed cannot trigger an abort, and an architectural instruction that
the golden core would fetch is checked exactly once.  The arming E67 itself is
excluded from its own watch (the golden core fetched it before the arm existed).
A watch placed on the E67 word while an older watch is already armed is the
one excluded corner; see section 6.

### 2.3 Commit priority and flush rules

The pipeline reproduces the golden RTL exactly, not a different conceptual
order:

| Cause | Retire? | Architectural effect | Flush/redirect |
|---|---|---|---|
| `clear_i` | no | reset-class | K=0/H=0, FIFO+all stages |
| debug abort | **no** | no write, K=cont/H=0/C=0/ApplyC=0 | FIFO+IF/ID+ID/EX+EX/WB |
| pre-existing environment fault/hold | no | commit held, not flushed | none |
| STOP / extracode halt/trap/unsupported | yes | own writes, then halt/trap | younger stream + FIFO |
| precise fetch/data fault | no | no write | younger stream + FIFO |
| E67 arm branch | yes | own extracode writes, K=xfer/H=0, ApplyC held | younger stream + FIFO |
| guest vector / supervisor return | yes | vector/return, ApplyC/H/mode rules | younger stream + FIFO |
| IRQ entry | yes | own writes, then K=vector/H=0/ApplyC=0/M27/M23 | younger stream + FIFO |
| arithmetic intercept | yes | intercept K=16/H=0/C=0/ApplyC=0, div-zero suppresses A/Y | younger stream + FIFO |
| normal branch / half-skip / normal retire | yes | K/H rules, ApplyC consume | branch redirect as before |

The golden RTL lets an arithmetic intercept and an IRQ both fire on the same
RETIRE; `besm6_arch_regs` gives the intercept K/ApplyC precedence while the IRQ
state machine still acknowledges and saves.  The pipeline keeps that exact
behaviour instead of inventing a mutually exclusive priority.  Halt/trap/fault
and vector/return blocks keep IRQ pending rather than dropping it.  Debug
abort owns the commit over a fetch-tagged fault (debug > fault), but an
environment `fault_i`/`completion_held_i` freezes the owning instruction first,
exactly like the golden phases.

## 3. Directed lockstep

TB output for the new programs (all with `FIRST_DIVERGENCE` absent):

```text
PIPE_LOCKSTEP PASS prog=29 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=30 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=31 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=32 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=33 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=34 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=35 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=36 retired=20 memory_writes=0
```

| PROG | Content | What is proven |
|---:|---|---|
| 29 | IRQ level raised before boot, interrupt first instruction (H=0), IJ reg=3 | M27 = 0x20, H=1; return to right half; mode/flags |
| 30 | Delayed S50 service barrier, IRQ on its request edge (H=1) | M27 = 0x21, H=0; exact H=1 save/return |
| 31 | IRQ pending at E67 RETIRE | `dbg_pending` blocks IRQ; retry at the xfer handler; arm branch |
| 32 | E67 fetch watch on 0x40, cont 0x50 | abort without retire, younger flush, redirect |
| 33 | E67 read watch on XTA 0x105 | speculative read suppressed, no A publish, no retire |
| 34 | E67 write watch on ATX 0x205 | no store, no retire, memory image unchanged |
| 35 | UTC ApplyC=0x40, E67 arm | `dbg_hold_apply_c` preserves ApplyC; xfer UJ target 0x70 |
| 36 | IRQ pending + E67 fetch watch | IRQ blocked at E67, debug abort wins over the retried IRQ, IRQ then taken at cont |

Programs 1-28 are unchanged and still pass (see section 5).  The TB compares
every retired snapshot (K/H/A/Y/R/C/ApplyC/M1-M15/trap/unsupported/halted and
mode/M23/M26/M27/status), the ordered memory-write trace, the final memory
image, the IRQ acknowledge count, the debug-hit count, `PreviousDebugAbort`,
and the saved `irq_return_k/h` for the directed runs.  The debug/IRQ event
counters are additional positive evidence: a directed debug program fails if
no hit actually occurred.

## 4. Opcode sweep: 80/80

The sweep now includes E67 (opcode 55).  The TB presents a harmless fetch watch
(`watch=0x7FFE`, `cont=0x70`, `xfer=0x70`); the E67 retires, takes the xfer
branch to the deterministic 0x70 self-loop, and both cores continue identically.

```text
ISA_SWEEP PASS opcodes=80/80 excluded=[] retires=16/7
```

This is a lockstep statement for one deterministic image per canonical opcode,
not a claim that every possible operand/service combination is covered.

## 5. Seeded random: IRQ and E67 injection

Two independent 100-sequence runs, each 64 committed instructions:

```text
RANDOM_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 irq=1
RANDOM_DEBUG_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 e67_watch=0x029 irq=1
```

- **IRQ run**: the first random half (word 0x28) is a normal S50 service
  barrier.  The TB delays the service `done` and raises a per-core interrupt
  on the request edge; because the service cannot complete first, both cores
  latch the pending bit and accept the interrupt at that exact instruction.
  The handler is a single `IJ reg=3` at 0x1C0 with M27/H return.
- **E67 run**: the first random half is an E67 that arms a fetch watch on the
  next word (0x029).  The wrapper mirrors E67's EA into xfer, so the arm
  branch resumes at 0x029; that fetch aborts without retire to cont 0x02A.
  The IRQ raised on the E67 request is blocked by the arm-pending window and is
  retried at cont.  Both cores then run the IRQ handler as well.

The event counters require at least one IRQ acknowledge and at least one debug
hit in every sequence; a run that silently skipped the event fails.

## 6. Exclusions and honest limits

- **E67 watched while an older watch is armed**: the golden core would abort
  that E67 at fetch before it re-arms; the pipeline excludes the arming E67
  from fetch/memory hits.  This corner is not tested and is not claimed.
- **Memory watch on an extracode operand read**: the speculative read and
  service start are suppressed and the instruction is aborted at MEM-WB, so no
  ghost service request is issued; this path is covered by the pipeline logic
  but only the ordinary load watch is directed-tested.
- **Two-step stack watch on the second transaction**: the logic checks each
  stack micro-step and lets an earlier write commit before a later read abort,
  matching the golden transaction order.  This is implemented but not
  separately directed-tested this round.
- **Supervisor `VTM/UTM reg=0`**: the golden core raises
  `privileged_reg0_form` in supervisor mode; the pipeline still uses
  `privileged_i=0` for decode and does not model that reserved trap.  IRQ
  handlers and all directed/random programs avoid it.  This is a real gap, not
  a claimed pass.
- **`irq_return_apply_c`**: the golden core has this internal register but no
  output port and never consumes it; the pipeline does not store it.
- The TB uses a deterministic service stub (fixed A/R, E70 trap, E71 halt,
  local E60/E62/E66 traps) and immediate data memory unless the IRQ barrier
  delays `done`.  Hosted services, media, the real SoC memory controller and
  store-queue backpressure are not modelled.
- All cell/FF numbers are generic pre-ABC Yosys values, not area or fmax.

## 7. Verification commands and results

Icarus (PowerShell; OSS CAD Suite under `%TEMP%\opencode\oss-cad`):

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"

iverilog -g2012 -s besm6_core_pipe_lockstep_tb -I sv/rtl `
  -o "$env:TEMP\opencode\pipe_m3b2b.vvp" `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_control.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_memory_if.sv `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/rtl/besm6_core.sv `
  sv/rtl/besm6_core_pipe.sv sv/tb/besm6_core_pipe_lockstep_tb.sv
```

Directed programs 1-36 ran with the retire counts in
`tests/test_besm6_core_pipe_lockstep.py`; the new 29-36 PASS lines are in
section 3 and the earlier 1-26 lines are unchanged from M3b2a.

Python tests (the full suite was not run):

```powershell
python -X utf8 -m unittest -v `
  tests.test_besm6_pipeline_units `
  tests.test_besm6_core_pipe_lockstep `
  tests.test_besm6_core_pipe_random `
  tests.test_besm6_core_pipe_isa_sweep `
  tests.test_pipeline_lockstep_compare
```

Result: **18 tests OK**, including the two random PASS lines and the 80/80 ISA
sweep line above.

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

Exit 0, **0 warnings**.  The same invocation without the three `-Wno-*`
waivers reports exactly the **31 inherited warnings**: `besm6_pkg.sv` 18,
`besm6_fpu.sv` 12, `besm6_arch_regs.sv` 1.  There are no pipeline warnings.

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

Result: `check` reports **0 problems**; **188484 cells** and **1789 FF**
(`$_DFFE_PP0P_` 1485, `$_DFFE_PP1P_` 12, `$_DFF_PP0_` 291, `$_DFF_PP1_` 1).
M3b2a reported 187648 cells / 1655 FF; the +836 cells / +134 FF are the IRQ
and debug-watch state, the second redirect/priority mux and the pre-advance
control.  These are generic pre-ABC mapping numbers, not area or fmax.

## 8. What M4 must add

1. **Store queue/backpressure and SoC memory**: post stores on MEM-WB, stall
   commit when the 8-entry store queue is full, connect the real single-port
   fetch/data arbitration, refresh/page/protection hooks and store-to-fetch
   invalidation beyond the current conservative flush.
2. **SoC/filelist wiring**: add `besm6_core_pipe.sv` to the RTL filelist/SoC
   behind the golden-default switch, wire the MMU/fault vectors, external
   interrupt controller, debug wrapper (E67 arm decode) and supervisor ABI
   (M23/M26/M27, `irq_*`, `dbg_*`) without changing golden defaults.
3. **Full functional closure**: 13 `.dub` through `tools/dub_regression.py`,
   Dhrystone (7 018 051 retired) and BEMSH (1 043 000 retired) exact, hosted
   service semantics, the remaining E67/IRQ/debug corner cases in section 6,
   and the supervisor `VTM/UTM reg=0` trap.
4. **Measured CPI**: run Dhrystone/BEMSH/assem/b-hello on the wired core and
   report measured CPI against the current 4.11-4.37 baseline; the model's
   1.45-2.63 CPI estimates are not gate numbers.
5. **FPU fmax/pipelining**: STA the combinational `besm6_fpu_pkg` path, then
   add a multi-cycle/pipelined FPU (or explicit FPU stalls) with its own
   verification and fmax measurement; generic cell counts are not fmax.
6. **Formal closure**: commit/flush/forwarding/fetch-FIFO/store-to-fetch, IRQ
   and debug one-shot/exclusion properties, BMC + PDR with negative controls.
