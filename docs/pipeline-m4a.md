# M4a: real memory-interface semantics in `besm6_core_pipe`

Date: 02.12.2026. Base HEAD: `74d50cb`.  Only pipeline files and their tests
were changed; a new pipeline-only helper was added.  The golden
`besm6_core.sv`, `besm6_control.sv`, `besm6_arch_regs.sv`,
`besm6_memory_if.sv`, decoder/ALU/FPU, filelists, `synth/**` and CI were not
edited.  No commit is made and no SoC/filelist wiring was attempted.

## 1. Files

| File | Role |
|---|---|
| `sv/rtl/besm6_pipe_mem_if.sv` | **new helper**: 8-slot operand store buffer, zero rule, tag-checked forwarding |
| `sv/rtl/besm6_core_pipe.sv` | data-port valid/ready, one-shot transaction state, store-buffer instance, observability ports |
| `sv/tb/besm6_core_pipe_lockstep_tb.sv` | ready/valid memory model, programs 37-39, forwarding positive control |
| `tests/test_besm6_core_pipe_lockstep.py` | directed 1-39, ready modes 0-7 |
| `tests/test_besm6_core_pipe_random.py` | 100 x 64 seeded-random ready-jitter lockstep |
| `docs/pipeline-m4a.md` | this report |

The helper is included by `besm6_core_pipe.sv`; it is deliberately **not** in
`sv/rtl/besm6_rtl.f` yet.

## 2. Implementation

### 2.1 Store buffer and forwarding

`besm6_pipe_mem_if` reproduces the frozen `besm6_memory_if` contract:

- eight 48-bit store registers selected by `addr_i[2:0]`;
- control bits 48/49 of `store_word_o` and `store_buffer_flat_o` are zero;
- `ready_o = req_i && ext_ready_i`;
- a store is written only on an accepted handshake
  (`req_i && write_i && ext_ready_i`) and never for address zero;
- address zero reads as zero and is never forwarded.

It adds one architectural property that the outer SoC memory controller
provides for the golden core: a load whose full 15-bit address matches a live
slot returns that slot's committed word instead of `ext_rdata_i`.  The match is
`tag_q[addr_i[2:0]] == addr_i`, not just the low three bits, so two words that
share a slot (for example `0x0300` and `0x0308`) do not alias.  Since the
buffer is direct-mapped, the slot content is by construction the newest
committed store to that address.  `store_forward_hit_o` exposes accepted
forwarded reads for the directed positive control.

This is a shadow of the committed stores, not the SoC posted-write queue.  It
is written in program order and never invalidated by an external write; see
section 6.

### 2.2 Data-port valid/ready and backpressure

The public data port is now a real transaction port:

- `data_req_o` is held until `data_ready_i` completes the handshake;
- `data_write_o`, `data_addr_o` and `data_wdata_o` stay stable while it is held;
- a nonzero store in MEM-WB owns the single data port over a younger EX read;
- a zero-address store/load uses no bus transaction and completes immediately;
- `data_ready_i` only completes the transaction actually selected on the port,
  not any unrelated store/read that happens to be present.

Duplication is prevented by explicit acceptance state:

- `ex_read_done_q` / `ex_read_data_q` latch an accepted EX read, so a later
  MEM-WB `completion_held_i`/`fault_i` hold cannot re-issue the read and lose
  its data;
- `ex_wb_store_accepted_q` latches an accepted MEM-WB store, so a later
  completion/fault hold cannot repeat the external write or the buffer write;
- stack micro-steps advance only on `wb_stack_txn_done` (or immediately for a
  zero-address step), so a read/write step is neither lost nor repeated.

### 2.3 Zero operand

For an ordinary operand access or a stack micro-step at address 0:

- a load returns zero and issues no bus request;
- a store is dropped and issues no bus request;
- the instruction still retires normally.

The golden `besm6_memory_if` suppresses a zero-address *write* but still drives
the request as a read, so it can wait for `ext_mem_ready_i`.  The pipeline
deliberately omits that transaction.  This is architecturally identical (C#
`ProcessorMemoryAccess` treats address 0 as the unwritable zero cell) and
matches `docs/pipeline-plan.md` section 5.2.  Lockstep compares architectural
state per retire, not bus cycles, so the shorter path does not diverge.

### 2.4 Store order and store-to-fetch coherence

- Stores enter the buffer and the external port in commit order.
- The ordered memory-write trace is compared by retired index, so a delayed
  handshake cannot reorder or duplicate a write.
- Store-to-fetch coherence now fires on the one-shot acceptance event
  (`wb_store_accept_now` / `wb_stack_write_fire`) rather than on a held
  "store done" level.  The existing conservative flush-and-refetch policy is
  unchanged: any younger in-flight half-word is discarded and re-fetched after
  a committed nonzero store.

### 2.5 Fetch/data arbitration hooks

M4a keeps the existing split ports: `fetch_req_o/fetch_ready_i` for IF and
`data_req_o/data_ready_i` for operands.  There is no internal fetch/data
arbiter and no fetch-FIFO priority change here.  The hooks for M4b are the
stable held request, accepted-transaction state and the exposed store-buffer
image; a single-port controller can select fetch or data between transactions
without changing this core.

## 3. Directed lockstep and ready model

The TB drives both memories through the same ready/valid model.  Mode 0 is
always-ready and is cycle-identical to M3b2b, so programs 1-36 keep their
existing behaviour.  Modes 1-5 insert a fixed 1-5 cycle wait per transaction;
mode 6 mixes 1-5 cycle waits with a deterministic per-transaction pattern;
mode 7 is a burst mix with periodic 5-cycle waits.  The wait counter is
request-relative and is reset by the handshake, so a held valid is never
counted as a second transaction.  Stores are recorded only on
`req && write && ready`.

New directed programs:

```text
PIPE_LOCKSTEP PASS prog=37 retired=20 memory_writes=4
PIPE_LOCKSTEP PASS prog=38 retired=20 memory_writes=4
PIPE_LOCKSTEP PASS prog=39 retired=20 memory_writes=1
```

| PROG | Content | What is proven |
|---:|---|---|
| 37 | six stores/loads through one slot pair (`0x0300`/`0x0308`), zero store/load, mixed ready 1-5 | full-address forwarding, no slot aliasing, zero rule, real forward hits (`store_forward_hit_o > 0`) |
| 38 | `STX/XTS/ITS/STI` plus stack pre-decrement under fixed 5-cycle ready | two-step stack read/write, backpressure, ordered stores |
| 39 | self-modifying ATX store under mixed ready | store-to-fetch flush/refetch with a stalled store transaction |

Program 37 is additionally run with `+READY_MODE=0..7`, covering always-ready,
each fixed 1-5 cycle delay, and both mixed patterns.  A run that never hits the
forwarding path fails the TB positive control even if the final image matches.

All directed programs 1-39 pass through
`tests.test_besm6_core_pipe_lockstep` (the earlier programs keep their exact
retire counts from M3b2b).  Sample unchanged lines:

```text
PIPE_LOCKSTEP PASS prog=1 retired=160 memory_writes=0
PIPE_LOCKSTEP PASS prog=2 retired=160 memory_writes=3
PIPE_LOCKSTEP PASS prog=4 retired=160 memory_writes=4
PIPE_LOCKSTEP PASS prog=29 retired=20 memory_writes=0
PIPE_LOCKSTEP PASS prog=36 retired=20 memory_writes=0
```

## 4. Seeded random with ready jitter

The existing seeded-random generator is reused unchanged.  A third run drives
`+READY_MODE=6 +READY_SEED=<seed>`; the random stream already contains many
stores, stack forms and same-low-bit slot conflicts, and all 64 retires of each
sequence are compared.

```text
RANDOM_READY_LOCKSTEP PASS sequences=100 retires=64 seeds=0..99 ready=mode6
```

The two M3b2b random runs (IRQ and E67/IRQ) are unchanged and still pass.

## 5. Verification commands and results

Icarus 14, `%TEMP%\opencode\oss-cad\oss-cad-suite`:

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"

iverilog -g2012 -s besm6_core_pipe_lockstep_tb -I sv/rtl `
  -o "$env:TEMP\opencode\pipe_m4a.vvp" `
  sv/rtl/besm6_pkg.sv sv/rtl/besm6_control.sv sv/rtl/besm6_decoder.sv `
  sv/rtl/besm6_address_unit.sv sv/rtl/besm6_alu.sv `
  sv/rtl/besm6_arch_regs.sv sv/rtl/besm6_memory_if.sv `
  sv/rtl/besm6_fetch_fifo.sv sv/rtl/besm6_pipe_if.sv `
  sv/rtl/besm6_pipe_hazard.sv sv/rtl/besm6_core.sv `
  sv/rtl/besm6_core_pipe.sv sv/tb/besm6_core_pipe_lockstep_tb.sv
```

Python (only the requested pipeline tests; the full suite was not run):

```powershell
python -X utf8 -m unittest -v `
  tests.test_besm6_pipeline_units `
  tests.test_besm6_core_pipe_lockstep `
  tests.test_besm6_core_pipe_random `
  tests.test_besm6_core_pipe_isa_sweep `
  tests.test_pipeline_lockstep_compare
```

Results: `test_besm6_core_pipe_lockstep` **6 tests OK** (including the ready
pattern test); `test_besm6_core_pipe_random` **3 tests OK** (including the new
100 x 64 jitter run); the remaining three modules pass unchanged.  The full
suite was deliberately not run.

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

Exit 0, **0 warnings** (the helper is pulled in by the include).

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

Result: `check` **0 problems**; **190925 cells** and **2351 FF**
(`$_DFFE_PP0P_` 2047, `$_DFFE_PP1P_` 12, `$_DFF_PP0_` 291, `$_DFF_PP1_` 1).
M3b2b reported 188484 cells / 1789 FF.  The +2441 cells / +562 FF are the
8 x (48 data + 15 tag + valid) buffer state, the forwarding comparators/muxes
and the accepted-transaction flags.  These are generic pre-ABC values, not
area or fmax.

## 6. Exclusions and honest limits

- **No SoC wiring.**  `besm6_core_pipe` and the new helper are still not in
  `sv/rtl/besm6_rtl.f`, and no wrapper drives the real memory controller.
- **No queue-full/backpressure model.**  The core exposes a transaction port
  and an 8-slot shadow buffer, but it does not implement the controller's
  posted-write queue, queue-full stall, drain scheduling or store retirement
  acknowledgement.  The current buffer accepts every committed store; a full
  queue cannot yet stall commit.  This is exactly the M4b hook.
- **No single-port arbitration.**  Fetch and data remain separate ports in this
  core.  A fetch/data arbiter, fetch-FIFO low/high-water policy and
  non-preemptive SRAM cycle ownership are not implemented or measured.
- **No external invalidation.**  A DMA/IO write after a core store would not
  invalidate the shadow slot, so forwarding could return stale data in a
  coherent-DMA system.  The M4b controller must either invalidate/compare
  against the posted queue or make the core buffer the authoritative queue.
- **No MMU/page/refresh/fault modelling beyond the existing `data_fault_i`.**
  Store-buffer writes have no per-access protection or page-fault side effects.
- **No real store visibility delay.**  The TB writes its external bank on the
  ready handshake, so forwarding is exercised and positively counted, but the
  test does not hide stores for an arbitrary drain latency.
- **No formal proof.**  Section 8.4 properties (single outstanding transaction,
  no post-flush store, forwarding correctness) are still future work.
- All cell/FF numbers are generic pre-ABC Yosys values, not area or fmax.

## 7. What M4b must add

1. **SoC/filelist wiring** behind the golden-default switch, without changing
   golden defaults; drive the real `besm6_mem_controller` from the pipeline
   data/fetch ports and expose `store_word_o`/`store_buffer_flat_o`.
2. **Controller queue semantics**: posted-write enqueue, queue-full stall of
   MEM-WB commit, drain ordering, store acknowledgement, and a coherent
   forwarding/invalidation rule between the core shadow buffer and the
   controller queue.
3. **Single-port arbitration**: fetch/data selection between complete
   transactions, fetch-FIFO watermarks, anti-starvation drain, and measured
   CPI/load-use impact.
4. **MMU/IRQ/debug integration**: page/protection faults on fetch and data,
   refresh/busy hooks, external interrupt controller, debug wrapper arm decode,
   and the supervisor ABI in the SoC.
5. **Full regression**: 13 `.dub`, Dhrystone/BEMSH exact, and the remaining
   corner cases (external invalidation, DMA/IO stores, queue-full, held
   completion on a committing store) with directed lockstep.
