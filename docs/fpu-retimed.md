# Retimed FPU: multi-cycle DIV/PACK and pipeline integration

Date: 02.12.2026.  Base commit: `3119674` (`fpu-pipeline` branch, worktree
`C:\projects\b6-rtl-ee-fpu`).  No commit was made.

This is the first optimization step from `docs/fpu-pipeline-plan.md`: the
**retimed** variant.  Add/sub/mul/exponent/misc stay on a one-cycle
combinational fast path; DIV, PACK, UNPACK, COUNT and ANX are explicit
multi-cycle operations with `busy`/`result_valid` handshakes.  The pipeline
core issues FPU work at MEM-WB and holds the owning instruction until the unit
reports a completed result.

The golden `besm6_core` and `besm6_fpu_pkg` are unchanged.  The retimed path is
pipeline-only and remains behind `-DBESM6_PIPE_CORE`; the golden core is still
the default.

## 1. Files

| File | Role |
|---|---|
| `sv/rtl/besm6_fpu_unit.sv` | **new** retimed FPU unit: fast path + serial DIV/PACK/UNPACK/COUNT/ANX FSM |
| `sv/rtl/besm6_core_pipe.sv` | issue at MEM-WB, hold/commit, abort/hold/IRQ/debug integration, intercept gating |
| `sv/rtl/besm6_pipe_hazard.sv` | `wb_ready_i`: no WB forwarding and an ID stall while a multi-cycle WB producer is not ready |
| `sv/rtl/besm6_rtl.f` | lists the new unit (the pipeline core also includes it) |
| `sv/tb/besm6_core_pipe_lockstep_tb.sv` | directed programs 41-49 and FPU-busy positive control |
| `sv/tb/besm6_pipe_units_tb.sv` | not-ready WB forwarding/stall checks |
| `sv/tb/besm6_fpu_unit_tb.sv` | **new** sequential equivalence TB against `fpu_exec` |
| `tests/test_besm6_core_pipe_lockstep.py` | runs programs 41-49 |
| `tests/test_besm6_fpu_unit.py` | **new** unit TB test |
| `verilator/gen_fpu_mem.py` | **new** generator for the FPU-heavy `.mem` programs |
| `verilator/prog_fpu_*.mem` | **new** six FPU-heavy harness images |
| `verilator/verify.ps1` | extended to compare the FPU images too |
| `docs/fpu-retimed.md` | this document |

## 2. Design

### 2.1 Unit structure

`besm6_fpu_unit` has the interface requested by the plan:

```systemverilog
module besm6_fpu_unit (
    input  logic        clk, rst, clear_i,
    input  logic        issue_valid_i,
    output logic        issue_ready_o,
    input  logic [4:0]  op_i,
    input  logic [47:0] acc_i, val_i, prev_y_i,
    input  logic [5:0]  r_i,
    input  logic [14:0] imm_i,
    input  logic        ack_i,
    output logic        result_valid_o,
    output logic        busy_o,
    output logic [96:0] result_o
);
```

- `issue_ready_o = !busy && !result_valid`; at most one operation is in flight.
- `result_valid_o` is a **held level**.  It stays high and `result_o` stays
  stable until `ack_i` (the core's retire/abort) or `clear_i`.
- `busy_o` is high only while a slow operation is still iterating.
- `clear_i` cancels an unfinished operation without publishing a partial result.

The fast path is a module-local `fpu_fast_exec` that mirrors the non-slow
branches of `fpu_exec`.  It deliberately does **not** instantiate the
combinational `fpu_exec`: the unrolled divider and bit loops are not reachable
from the fast-path output mux, so synthesis cannot keep them in the fast path.

The slow path is a one-iteration-per-clock FSM:

| Operation | Sequential algorithm | Result finalization |
|---|---|---|
| DIV | 40-iteration non-restoring `nr_div`, same early `stop`, same 2^39 shortcut | `fpu_norm(qe, quot, ...)`, zero-divisor rule, SAT |
| PACK | 48 iterations, conditional right shift | `{0, 48'd0, result}` |
| UNPACK | 48 iterations, conditional left shift | `{0, 48'd0, result}` |
| COUNT | 48 one-bit increments | `fpu_cyclic_add(count, val)` |
| ANX | 48-bit high-to-low priority scan | `fpu_shift` + `fpu_cyclic_add(highest, val)` |

All architectural result rules come from `besm6_fpu_pkg`: `fpu_norm`,
`fpu_shift`, `fpu_cyclic_add`, `R_LOG`, rounding/normalization disables,
overflow/SAT and the zero-result `prev_y` rule.

### 2.2 Pipeline integration

At MEM-WB the FPU instruction is the oldest, so `a_o`/`arch_y`/`wb_operand`
are exactly the values the golden core would pass to `fpu_exec` at RETIRE.

- `fpu_issue` asserts once when an FPU instruction is valid at MEM-WB, the unit
  is idle and no clear/flush/abort/hold is active.
- `fpu_pending = wb_fpu_instr && !result_valid && !abort` is added to
  `wb_hold` and `pipe_hold`.  MEM-WB, ID/EX and IF/ID freeze; the unit drains.
- `wb_commit` requires `!fpu_pending`.  `retire` is the single ack, so an FPU
  instruction commits exactly once.  A held result survives
  `completion_held_i`/`fault_i` and is consumed on the eventual commit.
- `fpu_abort = clear_i || flush_all_i || dbg_abort_commit || wb_fault_hit`
  cancels the unit.  STOP/terminal paths are not FPU instructions, so they
  never leave a half-written A/Y/R.
- IRQ pre-advance (`irq_wants`) now requires `!fpu_pending`: K/H is not
  pre-advanced and the interrupt is not accepted until the FPU result is final.
  Debug abort still owns the commit priority; it clears the unit and produces
  no architectural write.
- Overflow/div-zero intercepts are evaluated on the retiring instruction only.
  `wb_intercept_overflow` additionally requires `fpu_result_valid`, so a held
  or stale result cannot arm an intercept.
- `wb_fpu_ready = !wb_fpu_instr || result_valid` feeds the hazard unit.
  While a slow FPU owns MEM-WB, a younger A/Y/R/M consumer stalls in ID instead
  of forwarding a stale WB value.  Forwarding is still only from MEM-WB; there
  is no speculative EX forward for FPU results.

Younger load/store/stack instructions are frozen in EX/ID while the FPU owns
MEM-WB.  A load that already issued keeps its single valid/ready transaction;
stack micro-sequences start only after the FPU commits.  The directed tests
below check that no transaction is repeated.

## 3. Latency and throughput

Measured from the RTL FSM (issue edge to `result_valid`, then to commit):

| Class | Ops | Result-valid latency | Commit latency | Notes |
|---|---|---:|---:|---|
| `fp_add` | ADD/SUB/REVSUB/AMX | 0 cycles after issue edge (registered result) | 1 cycle after issue edge | Fast path; 2 MEM-WB occupancy cycles vs 1 baseline |
| `fp_mul` | MUL | same | same | Fast path |
| `fp_exp` | EXP_*, YTA | same | same | Fast path |
| `fp_misc` | CHSIGN/SHIFT_*/CYCLIC/RTE | same | same | Fast path |
| `fp_div` | DIV | 41 cycles | 42 cycles | 40 iterations + finalize + result register; 2^39 shortcut finalizes after 1 cycle |
| `fp_pack` | PACK/UNPACK/COUNT/ANX | 49 cycles | 50 cycles | 48 iterations + finalize + result register |

The fast path is one combinational evaluation plus a result register.  This
costs one extra MEM-WB hold cycle for every FPU instruction, but it makes a
completion/fault hold after issue safe without a second result buffer.  A later
optimization can commit fast ops in the issue cycle; the current design chose
the simpler, testable contract.

The divider keeps the architectural early-stop behavior, but this FSM still
counts all 40 steps (stopped iterations do no work).  A later radix-4 or
early-stop-terminating FSM can reduce the 41-cycle DIV latency.

## 4. Verification

### 4.1 Required pipeline tests

All of these pass:

```text
python -X utf8 -m unittest -v \
  tests.test_besm6_pipeline_units \
  tests.test_besm6_core_pipe_lockstep \
  tests.test_besm6_core_pipe_random \
  tests.test_besm6_core_pipe_isa_sweep \
  tests.test_besm6_cpu_top_pipe_lockstep \
  tests.test_besm6_machine_pipe \
  tests.test_pipeline_lockstep_compare \
  tests.test_besm6_fpu_unit
```

Observed PASS lines:

```text
Ran 30 tests ... OK
RETIMED_FPU_LOCKSTEP PASS programs=41..49 busy=div/pack/unpack/count/anx irq/dbg/fault/clear/edges=1
RANDOM_DEBUG_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 e67_watch=0x029 irq=1
RANDOM_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 irq=1
RANDOM_READY_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 ready=mode6
ISA_SWEEP PASS opcodes=80/80 excluded=[] retires=16/7
FPU_UNIT_TB PASS ops=21 checks=3844
```

### 4.2 New directed lockstep programs 41-49

| Program | Coverage |
|---|---|
| 41 | back-to-back DIV -> PACK -> UNPACK -> COUNT -> ANX -> DIV, no integer work between |
| 42 | every slow FPU result consumed by the next FPU, then store/load and branch on A |
| 43 | DIV busy with younger ATX/XTA/STX/XTS/ITS/STI traffic; also ready-jitter mode |
| 44 | IRQ level raised before boot; the first instruction is a slow DIV |
| 45 | E67 fetch watch armed, then a slow DIV runs before the watched load |
| 46 | FPU busy with periodic environment `fault_i` holds |
| 47 | FPU busy with periodic `completion_held_i` holds |
| 48 | `clear_i` asserted while a DIV is in flight (post-clear stream compared) |
| 49 | DIV 2^39 shortcut, divide by zero, overflow divide, PACK/UNPACK zero/all-ones masks, COUNT all ones, ANX zero/nonzero |

The TB also has a positive control (`u_dut.u_fpu.busy_o`) that fails the run
if these programs somehow pass without entering the multi-cycle path.

### 4.3 Unit equivalence

`sv/tb/besm6_fpu_unit_tb.sv` drives every architectural opcode (0..19 plus the
default) through a deterministic cross-product of accumulator/operand/R/imm/
`prev_y` values and compares the unit result with `fpu_exec`:

- 21 opcodes, **3844 checks**, exact equality;
- zero, all-ones, saturation, maximum exponent, negative mantissa;
- 2^39 exact divisor, zero divisor, tiny divisor;
- result-held-until-ack;
- `clear_i` abort of a busy DIV without a partial result;
- recovery after clear.

### 4.4 Verilator harness

The worktree contains the bounded `besm6_core_pipe` Verilator harness
(`verilator/`).  Six FPU-heavy images were generated with
`verilator/gen_fpu_mem.py`:

- `prog_fpu_div.mem`
- `prog_fpu_pack.mem`
- `prog_fpu_count.mem`
- `prog_fpu_back2back.mem`
- `prog_fpu_dependent.mem`
- `prog_fpu_busy_mem.mem`

All eight harness images (the two existing plus the six FPU ones) match the
Icarus reference **line-for-line** at 500 retires (`verilator/verify.ps1`
`ALL COMPARISONS PASS`).  At 2000 retires the FPU images also match exactly.

The FPU busy/result-valid handshake is entirely inside the RTL; the C++
harness needed **no changes** for busy/done.  It does not drive
`clear_i`/IRQ/debug/fault, so those cases are covered by the Icarus lockstep
programs, not by this bounded harness.

Measured speed (one process, external wall-clock, 2000 retires):

| Image | Icarus wall | Verilator wall | Verilator cycles/s | Speedup |
|---|---:|---:|---:|---:|
| `prog_fpu_div.mem` | 2.915 s | 0.183 s | 255,537 | 15.9x |
| `prog_fpu_back2back.mem` | 3.543 s | 0.224 s | 351,584 | 15.8x |
| `prog_fpu_busy_mem.mem` | 2.116 s | 0.075 s | 268,398 | 28.4x |
| `prog_mem.mem` (50k retires, reference) | 18.753 s | 0.306 s | 326,778 | 61.3x |

The integer-only workload benefits more because the FPU-heavy programs spend
most cycles in the serialized slow unit; the Verilator speedup is still
15-28x on the FPU images.

## 5. CPI and area impact

### 5.1 CPI

`examples/assem.dub` with `--pipe-core` completed and matched C#:

```text
PASS retired=880206 cycles=2631970 CPI=2.990
```

The previous pipeline run in `docs/pipeline-m4b2c.md` was 2.916 CPI.  The
+0.074 is the cost of holding MEM-WB for every FPU instruction and serializing
slow FPU operations.  `examples/b/hello.dub` was not re-run: the long Icarus
run was cancelled and the machine-level Verilator harness is not ready.

FPU-specific cycles/retire from the bounded Verilator images (stress programs,
not representative mixes):

| Image | Cycles | Retires | Cycles/retire |
|---|---:|---:|---:|
| `prog_fpu_div.mem` | 46,751 | 2,000 | 23.4 |
| `prog_fpu_pack.mem` | 61,437 | 2,000 | 30.7 |
| `prog_fpu_count.mem` | 59,724 | 2,000 | 29.9 |
| `prog_fpu_back2back.mem` | 78,649 | 2,000 | 39.3 |
| `prog_fpu_dependent.mem` | 48,952 | 2,000 | 24.5 |
| `prog_fpu_busy_mem.mem` | 20,014 | 2,000 | 10.0 |

These are intentionally FPU-dense loops; they are useful for relative
iteration, not as a prediction for the 13 examples.

### 5.2 Generic area/FF

Yosys + slang, `synth -noabc -noshare; check; stat` on `besm6_core_pipe`
(the same flow used for the documented baseline):

```text
check: 0 problems
cells: 106,915
FF:     2,986
        $_DFFE_PP0P_ 2,676
        $_DFFE_PP1P_    17
        $_DFF_PP0_     292
        $_DFF_PP1_       1
```

Baseline from `docs/pipeline-m4a.md` (same generic pre-ABC flow):
**190,925 cells / 2,351 FF**.

Delta: **-84,010 cells / +635 FF**.  This is a generic pre-ABC structural
count, not area and not fmax.  The large cell reduction is expected: the
40-iteration divider and the 48-iteration pack/unpack/count/anx loops are no
longer unrolled combinational logic.  The FF increase is the FSM/result state
(about 0.63k FFs), higher than the plan's +150 estimate but bounded.

## 6. Remaining work

- **pipe2**: split the fast path into two registered stages (unpack/align ->
  compute/normalize) and add a result-valid/scoreboard.  The current fast path
  is one combinational cycle plus a result register; it is not yet the target
  `pipe2` structure.
- **STA**: run ABC + a target-technology/SDC flow and report top paths, slack
  and frequency.  No fmax is claimed in this document.
- **Fast-op commit**: optionally commit fast ops in the issue cycle to remove
  the extra MEM-WB hold and recover part of the CPI cost.
- **DIV latency**: terminate the FSM on the early `stop` and/or use a radix-4
  divider; the current implementation always counts 40 iterations.
- **Model calibration**: replace the structural L/II in
  `tools/fpu_latency_model.py` with the measured values (fast 2, DIV 42,
  PACK/UNPACK/COUNT/ANX 50) and re-run the CPI matrix.
- **Exception-during-busy in Verilator**: extend `verilator/sim_main.cpp` (or
  add scripted plusargs) to drive `clear_i`, IRQ, debug and fault while an FPU
  operation is in flight.  The RTL is verified for these in Icarus, but the
  bounded C++ harness does not drive those inputs yet.
- **Machine-level Verilator**: not ready.  The full 13 examples and `hello`
  were not run; only `assem` completed.
- **No commit** was made, per the task constraint.
