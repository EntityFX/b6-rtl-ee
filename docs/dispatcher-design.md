# Minimal multiprogramming dispatcher for the BESM-6 RTL

Status: **design note only** (no RTL change, no synthesis, no place-and-route).
Baseline: `2760650` (master), branch `docs/dispatcher-design`.
No synthesis or P&R was run for this note; the host was left to the existing
full-SoC synthesis job.
Audience: RTL, SoC and verification work that will later add a supervisor /
dispatcher seam.

Labels used below:

- **[HIST]** historical or secondary-source statement;
- **[PROJ]** present in this repository and observable in RTL/docs/tests;
- **[EST]** engineering estimate, not a measured synthesis result;
- **[PROP]** proposed design, not implemented.

---

## 1. Why the current simulator stops

### 1.1 One `.dub` becomes one job image

A `.dub` is text. The host tool converts it into one COSY-encoded `*.JOB`
package and the RTL loader moves that package to media drum 1. The relevant
chain is:

```text
NAME.DUB (text)
  -> host: NAME.JOB (little-endian 6-byte words)
  -> besm6_fat_dir_reader      (FAT16/FAT32 root directory)
  -> besm6_dub_menu            (F1/F2/F3 select, Enter load, R rescan)
  -> besm6_fat_file_stream     (cluster chain -> 512-byte beats)
  -> besm6_job_image_loader    (beats -> 48-bit words -> media write port)
  -> media word base 0x008000  (drum 1)
  -> besm6_sd_loader_top       (flush, hand card to media store, menu_done_o)
```

**[PROJ]** `besm6_job_image_loader` writes exactly `word_count_i` words at
`dest_word_base_i`; `besm6_sd_loader_top` defaults that base to
`0x008000` (drum 1). The loader does not load a program into main memory, does
not relocate it, and has no concept of a second job. `besm6_dub_menu` may retain
up to three visible `*.JOB` entries, but only the selected one is streamed; after
`menu_done_o` the SD card is handed to `besm6_media_sd_store` and the menu flow
is over.

The boot ROM contains only the familiar 12 loader words at `1032..1043`
(octal `2010..2023`) plus the 9-word table at `1536..1544` (octal
`3000..3010`), and releases the CPU at `K=1032`, `H=0`
(`besm6_boot_rom.sv`, `besm6_boot_copy.sv`, `besm6_soc_complete_top.sv`). This
is the hosted MONSYS bootstrap, not a native OS boot and not a job queue.

### 1.2 The machine stops at `*74` / `STOP`

There are two terminal paths:

1. **`*74` extracode.** `besm6_extracode.sv` classifies opcode `*74` as
   `is_halt`, raises `halt_o`, and `besm6_core.sv` sets its sticky
   `halted_q` at RETIRE. `halt_o` is visible at the machine/SoC boundary.
2. **`STOP` instruction** (BESM-6 opcode octal `0330`; RTL canonical
   `OP_STOP`). The decoder raises `halted_o`; the same `halted_q` latch is set.

Once `halted_q` is set, fetch is suppressed (`fetch_req_o` is qualified by
`!halted_q` in `besm6_cpu_top.sv`), `valid_o` is low, and only `rst` or
`clear_i` clears the latch. `clear_i` is not a task switch: it also clears the
architectural registers, the MMU/PTE state and the control counters. There is no
"resume after halt" input.

The hosted differential harness treats this as the end of the run. For example,
`tools/monsys_retire_compare.py --allow-stop` accepts a matching STOP before the
requested retire count and then compares final memory; it does not continue with
another job.

### 1.3 There is no supervisor, dispatcher or PCB

`besm6_supervisor.sv` is a **policy/status block**, not a scheduler. It owns:

- native/hosted profile and an 80-bit service-present bitmap;
- a privileged bit and the privilege saved at supervisor entry;
- a 4-entry fault/trap log.

It deliberately owns no CPU state: no `A/Y/R/C/K/M`, no fetch/decode, no task
table. In `besm6_soc_complete_top.sv` its transfer decisions are observational,
and the hosted wrapper has its own supervisor instance. There is no PCB, ready
queue, wait queue, semaphore table or quantum.

`besm6_irq_ctrl`, `besm6_timer`, `besm6_mmu` and `besm6_xc_wrapper` provide
useful hardware seams (Section 3), but no block connects them into a scheduler.

### 1.4 Therefore

The current machine can run one job and stop, or run one job for a bounded
number of retires in a testbench. It cannot:

- start a second job after the first reaches `*74`/`STOP`;
- save the first job's registers and resume it later;
- preempt a running job on a timer;
- overlap a blocked I/O job with a CPU-bound job;
- protect one job from another.

That is the gap this document designs for.

---

## 2. Historical reference (brief, secondary)

> **[HIST / secondary]** The description below is from
> `C:\projects\besm6.net\book\05-operating-systems.md` §5.2.2–5.2.5 and
> `docs/paging-swap.md` §1. The book is a modern secondary source with
> illustrative diagrams; it is not a primary hardware specification. Where it
> conflicts with the original technical descriptions, the project follows the
> latter (for example, `docs/paging-swap.md` notes that the book's 512×64-word
> page description contradicts the 32×1024-word sheet model used by the RTL and
> the C# reference).

The book describes:

- **"Дубна" (1968)**: an early monitor system, batch mode, no multiprogramming,
  no memory protection between jobs.
- **ДИСПАК (1972+)**: the most developed BESM-6 OS. Its supervisor handles
  external, internal and program interrupts, context switching, memory
  allocation and scheduling. The task dispatcher supports:
  - up to **4 concurrent tasks**;
  - **round-robin** with a quantum of about **100 ms**;
  - up to **8 priority levels**;
  - ready and wait queues, semaphores and events;
  - context switch on interrupts;
  - asynchronous I/O and spooling.

The book's interrupt diagram gives the classic PCB save list:
`A, Y, R, C, K, I0..I15` (the project calls `I0..I15` `M0..M15`; `M0` is
constant zero, `M15` is the stack pointer). This is exactly the shape of the
PCB in Section 4.

**What to take from history [PROP]:** a minimal design does not need the whole
DISPAK file system or spooler. It needs four mechanisms:

1. a privileged supervisor entry with a context save;
2. ready/wait queues and a round-robin pick;
3. a timer quantum for preemption;
4. an I/O completion event that moves a task from wait to ready.

The 4-task / ~100 ms / 8-priority numbers are historical targets, not
requirements for the first RTL prototype.

---

## 3. Existing hardware seams to reuse

The table states what exists today, what a dispatcher can reuse, and what is
missing. "Missing" means missing **for scheduling**, not necessarily missing
from the block's own contract.

| Block | What it does today | Reusable seam | Missing for a dispatcher |
|---|---|---|---|
| `besm6_supervisor` | Native/hosted profile, privilege + saved privilege, 80-bit service bitmap, 4-entry fault log | Profile selection, privilege state, service-absent/unknown-opcode traps, fault log | No CPU state, no task table. In `besm6_soc_complete_top` its decisions are observational and `privileged_o` is not wired back to the CPU/MMU; the hosted wrapper has a second instance. Fault log is global, not per task. |
| `besm6_irq_ctrl` | 8 asynchronous level inputs, 2-flop sync, sticky rising-edge pending, per-source mask, fixed priority (bit 7 highest), `vector = base + index`, one-cycle ack of the highest visible pending | Timer and I/O interrupt entry, vector decode, mask, ack | Only source 0 is wired in the complete SoC (the bridge aggregate). No programmable per-source priority, no per-source vector table, no nested-interrupt stack, no task ID. Bridge and SoC each latch/ack, so a handler must ack more than one layer. |
| `besm6_timer` | 48-bit free-running counter, compare register, sticky `match`/IRQ, clear/enable/ack | Quantum timebase; preemption source | No auto-reload/periodic mode; compare is a single value and a compare in the past does not fire until 48-bit wrap. Software/hardware must rearm. The real timer is the `0xFF0C00` request window, not the bridge's `0xFF0300` CSR model. |
| `besm6_mmu` | 32 virtual pages × 1024 words, 13-bit `{supervisor, x, w, r, ppn}`, 64 physical entries, bypass, ROM window | Per-page assignment/protection; supervisor pages; ROM window | No present/modified/referenced, no page fault, no per-task map/ASID. Actual CSR ports are top-level SoC inputs, not guest MMIO (see gap below). |
| `besm6_mmu_paged` | 32 PTEs (present/modified/referenced/supervisor/x/w/r/ppn), RP0..RP7, RZ0..RZ3, page-fault cause/address | Faulting pages, dirty/reference bits, per-task map representation, swap hook | Still no ASID/task banks. Two instances (fetch/data) mean two PTE copies; ref/mod are OR-merged on read. Fault is a sticky SoC latch cleared only by `clear_i`; no W1C/ack. No swap policy. |
| `besm6_xc_wrapper` | Hosted services: `*50..*56` math, `*64` print, `*57/*70/*71` media, `*77` MMIO; `*60/*62/*66` traps; `*74` halt; `*20/*21` vectors | Extracode dispatch, service-present policy, `*77` 24-bit MMIO, guest vectors in native profile | No supervisor-call/task-completion ABI. Services are blocking: the CPU waits for `ext_done`, so a task cannot overlap a long media operation. Wrapper privilege outputs are not connected to the CPU/MMU. |
| `besm6_periph_bridge` | 24-bit word MMIO at `0xFF0000`; supervisor/IRQ/MMU/timer/UART CSR windows; request windows for math/print/media/UART/timer; `*77` path | CSR/MMIO access, mask/pending/vector, UART/timer request ports | The real MMU CSR and SoC-level IRQ mask are top-level ports, not driven by this bridge. Only one external IRQ line reaches the SoC controller. No doorbell/queue for cross-task events. Narrow-CSR byte-lane contract still needs care. |
| `besm6_uart` | 8N1 TX/RX, divider, status, frame error | Console input/output; RX byte can be latched by the bridge | No FIFO, no RX interrupt line wired to the IRQ controller, no non-blocking console driver. |
| `besm6_media` + `besm6_media_sd_store` | E70 drum/disk word movement, 6 bytes/word, page cache, `BASE_SECTOR`; SD page = 12 sectors, E70 sector = 3 sectors | Media image and page/sector transfer; a future swap backend | E70 is a blocking extracode: no completion IRQ, no per-task I/O queue. SD page-cache handoff race is a known separate fix. Real-card latency/removal is not modelled. |
| `besm6_boot_rom` / loader | Copies 21 fixed words and releases at `K=1032`; loader writes one job to drum 1 | Boot entry and job media format | No configurable boot image, job table, relocation map or multi-job load. |

Two integration gaps deserve emphasis because they change the phase plan:

1. **Real MMU CSR is not guest-programmable in the complete top.**
   `besm6_soc_complete_top` drives the fetch/data MMUs from top-level
   `mmu_csr_we_i` / `mmu_csr_addr_i` / `mmu_csr_wdata_i` and
   `pte_we_i` / `rp_we_i` / `rz_we_i` ports. The bridge's `0xFF0200` MMU window
   is a separate register model; it is not wired to the real MMU CSR ports.
   A guest OS cannot change the live page map through `*77` today.
2. **Supervisor privilege is not fully wired.**
   The CPU decoder's privilege is
   `privileged_eff = privileged_i | irq_active_q | (sup_mode != 0)`, so an
   extracode or IRQ handler is privileged for instruction decode. The MMU's
   supervisor input is different:
   `mmu_supervisor = mmu_supervisor_i | privileged_i | irq_supervisor_o`.
   An extracode vector handler therefore does **not** automatically satisfy a
   supervisor-only page in the MMU. The `besm6_supervisor` block's
   `privileged_o`, and the wrapper's `privileged_o`, are observational /
   unconnected, so the saved supervisor privilege is not the value the MMU
   sees. IRQ entry does report `irq_supervisor_o`, but not every trap uses IRQ
   entry.

---

## 4. PCB model

A PCB is valid only at an **instruction boundary after RETIRE**, when all
memory effects of the previous instruction have completed. Do not attempt to
save mid-instruction, mid-store or with a speculative fetch outstanding.

### 4.1 Fields to save and restore

Widths are from the current RTL; `M0` has no storage.

| Field | Width | Notes |
|---|---:|---|
| `tid` | 2–3 | 4 tasks is the historical target. |
| `state` | 3 | free / ready / running / wait-io / wait-sem / done / fault. |
| `priority` | 3 | 8 scheduler levels [HIST]; start with 4 if desired. |
| `quantum_remaining` | 24–48 | Cycles or timer ticks; see Section 5.4. |
| `K` | 15 | Instruction counter. |
| `H` | 1 | Left/right half selector. |
| `C` | 15 | Register C / M16. |
| `c_active` | 1 | Whether C modifies the next instruction (historical ApplyC). |
| `A` | 48 | Accumulator. |
| `Y` | 48 | Multiplicand/quotient register. |
| `R` | 6 | Mode/flag register. |
| `M1..M15` | 15×15 = 225 | `M0` is constant zero; `M15` is the stack pointer. |
| `sup_mode` | 2 | Mathematical / Extracode / Interrupt. |
| `saved_flags` | 15 | M23 image: H, c_active, mode, M17 address controls. |
| `M26` | 15 | Extracode return word. |
| `M27` | 15 | Interrupt return word. |
| `status` | 15 | M17 address-control subset actually in use. |
| `privileged` | 1 | Saved privilege bit. |
| `assignment_blocked` | 1 | M17 bit 0 / compatibility mode. |
| `protection_blocked` | 1 | M17 bit 1. |
| `paging_enable` | 1 | Runtime paging enable. |
| `page_map` | 32×13 = 416 | Legacy `besm6_mmu` entries. |
| **or** `pte[0..31]` | 32×16 = 512 | Paged MMU PTEs. |
| **or** `rp[0..7]` | 8×5..7 | RP groups, if the OS uses RP import. |
| **or** `rz[0..3]` | 4×8 = 32 | RZ operand protection. |
| `irq_mask` | 8 | Per-task mask. Do **not** save global pending. |
| `fault_cause` | 3 | Last page/protection/trap cause. |
| `fault_addr` | 15 | Faulting virtual address. |
| `fault_pc` | 15 | Faulting K, for diagnostics. |
| `fault_code` | 4 | Trap/unsupported/fault class. |
| `io_state` | ~64–100 | Logical request: op, unit, buffer, count, direction, status. |
| `wait_reason` / `wait_id` | 2 + 8 | Device or semaphore being waited on. |
| `exit_code` | 8 | For the reaper / operator console. |

Do **not** put `EA`, `W`, pipeline stage, fetch FIFO contents or the internal
store buffer in the architectural PCB. `EA`/`W` are instruction-local; the
fetch FIFO and store buffer are microarchitectural and must be drained/flushed
before a switch. The pipeline core has `flush_all_i`/`redirect_i` for this
(`besm6_core_pipe.sv`); the four-phase core needs a comparable safe-point and
store-drain rule.

**[EST]** A legacy-map PCB is roughly 1.0-1.2 kbit; a paged PCB (PTE+RP+RZ)
is roughly 1.2-1.4 kbit. Four PCBs are therefore about 4-6 kbit, i.e. a few
kilobits of registers or one small BSRAM. The PCB itself is not the area
problem; the muxing, per-task MMU banks and control are.

### 4.2 Where the CPU exposes this state today

The machine/CPU boundary exposes the following as **outputs**:

| State | Output | Readable by a hardware dispatcher | Restorable today |
|---|---|---|---|
| `A` | `a_o[47:0]` | yes | `XTA` loads A from memory; external service `ext_a_i` can write A. No arbitrary CSR. |
| `Y` | `y_o[47:0]` | yes | No direct load. `VJM` writes `Y = old A` and branches; arithmetic writes Y as a side effect. Multi-instruction and mode-sensitive. |
| `R` | `r_o[5:0]` | yes | `XTR` loads R from operand bits `[46:41]`. `RTE` reads R into A (masked by EA). |
| `C` | `c_o[14:0]` | yes | `UTC` installs `C=EA` and arms `c_active`; `WTC` installs a non-zero operand and arms it, while a zero operand leaves C/c_active untouched. There is no instruction that sets a dormant C alone. |
| `c_active` | `c_active_o` | yes | IRQ entry saves it in M23 and clears it; `IJ` restores it from M23. |
| `K`, `H` | `k_o[14:0]`, `h_o` | yes | `boot_load_i` sets K/H; IRQ entry sets K=vector; `IJ` restores K/H from M26/M27. No general software write. |
| `M1..M15` | `m_flat_o[224:0]` | yes | `XTA` then `ATI` writes one M register from memory; `ITS`/`STI` write from A/stack. |
| `sup_mode`, `saved_flags`, `M26`, `M27` | `sup_*_o` | yes | `IJ` uses M26/M27 and M23; software cannot write M26/M27 directly. |
| page map / PTEs | no CPU port | only through SoC CSR top-level ports | 32 CSR writes (or a new banked port); not guest-visible in the complete top today. |

The CPU also exposes `irq_return_k_o` / `irq_return_h_o` after IRQ entry, which
is a convenient read of the interrupted next-instruction address.

### 4.3 Restore gaps and the minimal CSR/instruction path

A software-only context switch is possible for the **cooperative** case if the
ABI is restricted to a safe point:

- Save `A` with `ATX`.
- Save `R` with `RTE` (mask EA to keep all six bits), then `ATX`. `RTE` also
  leaves `R.Mode = Log`, which is useful for the next step.
- Save `Y` with `YTA` (now that `R.Mode = Log`), then `ATX`.
- Save `M1..M15` with `ITA` (M to A) followed by `ATX` (A to memory), or with
  stack stores.
- For a cooperative SVC, have the task pass its resume `K`/`H` explicitly in
  the ABI block (for example in A before the SVC); the CPU's M26/M27 save path
  is not a general software-readable pair. For a preemptive interrupt, software
  cannot read M27 either, so a hardware dispatcher must capture
  `irq_return_k_o`/`irq_return_h_o` into the PCB or a new CSR must expose them.
- Restore `A` with `XTA`; restore `R` with `XTR`; restore `M` with
  `XTA` then `ATI`; restore `Y` with `XTA` to load the value into A and `VJM`
  with `r=0` to a one-instruction return stub (`VJM` sets `Y = old A` and
  branches; the stub does `UJ` to the resume point).
- Restore `K/H` with `UJ` only if the task is at `H=0` and `c_active=0`.
- Use `IJ` (selector 2 or 3) to restore K/H/`c_active`/mode/flags when returning
  to the **same** task through the supervisor path.

The hard cases are:

- **C with `c_active=1`.** C is live only when `c_active=1`; IRQ entry clears
  `c_active` but leaves the C value in the register, and M23 saves only the
  `c_active` bit, not C. A handler that does not touch C preserves it for the
  same task. A **different** task with its own active C cannot be restored
  exactly: `UTC`/`WTC` can install a C value, but a normal return (`UJ`)
  consumes the active C. `IJ` can restore the saved `c_active` bit without
  using C for its own address, but the C value must already be in the register,
  and saving the old C value for a later resume is not possible with the
  current instruction set.
- **K/H for a different task.** `IJ` restores K/H from M26/M27, but M26/M27 are
  written by entry with the *current* task's return address. Software cannot
  write them. `UJ` sets `H=0` and cannot resume a right-half instruction.
- **Y without side effects.** The `VJM` trick works with `r=0` (so the
  `I[r]` return-address side effect is dropped by the `I[0]=0` rule), but it is
  not a clean load-register primitive; it changes K and relies on a one-
  instruction stub.
- **MMU map.** Even if the CPU registers are restored, the live page map is not
  guest-writable in the complete top (Section 3).
- **Fault latches.** `halted_q`, `trap_latched_q`, `unsupported_latched_q` and
  the SoC `page_fault_q` are sticky; the page-fault latch is cleared only by
  `clear_i`, which also clears CPU/MMU state. Per-task fault handling needs a
  W1C/ack, not `clear_i`.

**[PROP] Minimal clean addition.** Add a small context CSR/port to the CPU
boundary, rather than inventing CPU load/store semantics:

```systemverilog
// Read side (already mostly available as outputs):
//   a_o, y_o, r_o, c_o, c_active_o, k_o, h_o, m_flat_o, sup_*_o

// Proposed write side:
input  logic        ctx_we_i;
input  logic [47:0] ctx_a_i, ctx_y_i;
input  logic [5:0]  ctx_r_i;
input  logic [14:0] ctx_c_i, ctx_k_i;
input  logic        ctx_h_i, ctx_c_active_i;
input  logic [224:0] ctx_m_flat_i;
input  logic [1:0]  ctx_sup_mode_i;
input  logic [14:0] ctx_saved_flags_i;
input  logic        ctx_privileged_i;
input  logic        ctx_resume_i;   // apply at the next safe boundary, flush fetch
```

`ctx_we_i` would be a supervisor-only CSR write; `ctx_resume_i` would update
`besm6_arch_regs` and redirect/flush fetch at a RETIRE boundary. This is the
smallest path that makes **preemptive** switching exact without changing the
guest ISA. A narrower Phase-1 variant can add only `K/H/C/c_active/privilege`
and keep A/Y/R/M in software.

---

## 5. Dispatcher loop

### 5.1 Task states and queues

```text
             create
  FREE ───────────────► READY ◄──────────────┐
                          │                  │ I/O done / V()
                 dispatch │                  │
                          ▼                  │
                       RUNNING ── quantum ───┤
                          │                  │
              SVC/YIELD  ─┼──────────────────┘
                          │
              SVC/EXIT   ─┼──► DONE ──► reaper
              fault      ─┴──► FAULT ─► diagnostics
                          │
              I/O request ─┴──► WAIT_IO
              P(sem)      ───► WAIT_SEM
```

Queues:

- **ready[priority]** — one FIFO or bitmap per priority; four tasks makes a
  4-bit bitmap plus a round-robin pointer sufficient.
- **wait_io[device]** — list/mask keyed by device or unit. Completion IRQ moves
  the task to ready.
- **wait_sem[semaphore]** — count + waiter list; `P` blocks, `V` wakes one
  (or all, depending on the semaphore type).
- **done/fault** — reaped by the dispatcher; the operator console gets the exit
  code and fault summary.

Because there is one CPU, the kernel can protect queue updates with a
critical-section protocol (interrupts disabled / a dispatcher-owned flag); no
atomic test-and-set instruction is needed. Note that today the SoC-level IRQ
mask is a top-level port, not a guest CSR, so a guest kernel cannot rely on
masking the CPU interrupt controller until that path is wired. Do not rely on
guest code to be well-behaved: validate all pointers through the MMU.

### 5.2 Interrupt entry

A timer or I/O interrupt reaches the CPU through `besm6_irq_ctrl`. The CPU
accepts it at RETIRE, sets `K = irq_vector_i`, clears `H`, saves the next
instruction in M27, saves M23 (H/c_active/mode/address controls), clears
`c_active`, and reports `irq_supervisor_o`. That is a precise boundary.

The dispatcher entry then:

1. **Freezes** the current task: the CPU is in the handler, so no guest
   instruction is issuing. If the pipeline core is used, flush/redirect the
   fetch stream.
2. **Saves** the PCB:
   - K/H from `irq_return_k_o`/`irq_return_h_o` (or M27/M23);
   - A/Y/R/C/M from the CPU outputs or by the software save sequence;
   - MMU map/protection, IRQ mask, quantum, fault state;
   - I/O logical request if this was a blocking call.
3. **Decodes the vector/cause**:
   - timer quantum;
   - I/O completion;
   - extracode / supervisor call;
   - page/protection fault;
   - `STOP`/`*74` task completion (Section 6).
4. **Runs the handler**: rearm/ack the timer, clear the device/IRQ source, move
   the waiting task to ready, log a fault, or mark the task done.
5. **Picks the next ready task** (Section 5.3).
6. **Restores** its map/protection, mask, quantum and CPU context.
7. **Returns** to the task at a safe boundary (IRQ return or `ctx_resume_i`).

Do not use `clear_i` for any of this. It is a machine clear, not a context
switch.

### 5.3 Pick next and round-robin

With at most four tasks, a simple priority scan is enough:

```text
pick_ready():
  for p = 7 downto 0:
    if ready[p] != 0:
      t = rr[p]                 # round-robin pointer within this priority
      rr[p] = next_task(ready[p], t)
      return t
  return IDLE
```

Rules:

- Higher priority always wins when it becomes ready; preempt at the next safe
  point.
- Within a priority, round-robin with a quantum.
- A task that blocks on I/O or a semaphore leaves the ready set.
- A task that yields voluntarily goes to the end of its priority queue.
- A completed/faulted task is removed and reaped.
- If no task is ready, run an idle task. There is no WFI/halt-until-interrupt
  today; a spin loop works but burns power. A small `wfi`/`halt_until_irq`
  would be a later addition.

Priority inversion only matters if semaphores are used; a minimal design can
document it as out of scope rather than claim a solution.

### 5.4 Quantum and timer

- **[HIST]** ~100 ms round-robin quantum, up to 8 priorities.
- **[EST]** At 33 MHz, 100 ms is 3.3M cycles; at 10 MHz it is 1.0M cycles. The
  RTL CPI is roughly 2.8–4.2 depending on the core, so a 100 ms quantum is on
  the order of 10^5–10^6 guest instructions. These are order-of-magnitude
  estimates, not a performance claim.
- **[PROJ]** The real timer is `besm6_timer #(COUNT_W=48)`, programmed through
  the `0xFF0C00` request window: count `+0x00`, compare `+0x08`, control
  `+0x10` (`{ack, clear, enable}`), status `+0x18`. The `0xFF0300` window is the
  bridge's separate CSR model and does not drive the real timer IRQ.
- **[PROJ]** `match_o` is a level; `irq_o` is sticky and set on the rising edge
  of match. `irq_ack_i` clears it; a compare value already in the past does not
  fire until the 48-bit counter wraps. Therefore rearm with a future compare
  (for example `compare <= count + quantum`) or clear the counter and then set
  `compare <= quantum` in a separate step (`clear_i` dominates the compare
  write in the current timer RTL). Do not blindly write a small absolute
  compare.
- The handler must ack the real timer, the bridge's pending bit, and the SoC
  `irq_ctrl` acknowledge as applicable. The current chain has more than one
  latch; an incomplete ack leaves a stuck interrupt.

### 5.5 Sketch

```text
on reset:
  init queues; create task 0; restore task 0; run

on trap (irq | halt | fault | svc):
  t = current
  save(t)                         # PCB at RETIRE boundary
  cause = decode(vector)

  case cause:
    TIMER:     t.quantum = 0; ready.push(t)
    IO_DONE:   w = wait_io.pop(device); ready.push(w)
    SVC_YIELD: ready.push(t)
    SVC_EXIT:  t.state = DONE; reap(t)
    FAULT:     t.state = FAULT; log(t)
    STOP:      t.state = DONE; reap(t)      # converted *74/STOP
  next = pick_ready()
  restore(next)
  ack_sources()
  return_to(next)
```

The restore step is the only place that needs a new CPU/MMU port for exact
preemption. A cooperative Phase 1 can instead use the supervisor return path
with the restrictions in Section 4.3.

---

## 6. Trap/extracode ABI

### 6.1 Vectors and supervisor calls

The CPU already provides the raw mechanism: an extracode can transfer to a
guest vector `0x140 + opcode` (or `0x170/0x171` for `*20/*21`), or an external
service can complete with `ext_done`. The supervisor wrapper adds profile and
service-present policy.

**[PROP]** Use a small, explicit ABI rather than overloading every service:

- **Supervisor call / yield:** use a native-profile opcode that vectors to a
  guest handler, for example `*63` (canonical index 51, vector
  `0x140 + 51 = 0x173`). In the hosted profile
  `*63` is a service, so the OS/dispatcher build must select the native
  profile. The subfunction is in `EA` or in a documented M register; arguments
  follow the guest convention (A and M registers). The handler validates user
  pointers through the MMU.
- **Task completion:** `*74` (and the `STOP` instruction) with a new
  `halt_to_trap` configuration bit. When set, the *74/STOP boundary raises a
  dispatcher trap/vector instead of setting `halted_q`. The handler marks the
  task DONE and schedules the next task. When clear, the old halt behavior is
  preserved for legacy tests.
- **I/O request:** SVC subfunction `IO_REQ`; the kernel enqueues a request and
  moves the task to WAIT_IO. The driver starts the device; completion IRQ moves
  the task to READY. A blocking implementation can be used for Phase 1, but it
  is not true overlap.
- **Error:** page/protection fault, `trap_o`, `unsupported_o`, or an invalid SVC
  subfunction marks the task FAULT, records cause/address/K and schedules the
  next task. It must not halt the machine or silently continue.
- **Semaphore:** SVC `P`/`V`; the kernel updates the semaphore and waiter list in
  privileged mode.

A convenient software convention is:

```text
A       = SVC number / first argument
M[1..]  = additional arguments (documented per call)
M14     = EA (CPU already sets this for extracodes)
M15     = task stack pointer (saved in the PCB)
```

Return values go in A; the handler returns via `IJ` (selector 2 or 3) when
returning to the same task, or via the context-restore path when switching to
another task.

### 6.2 How STOP becomes "task done"

Today:

```text
*74 / STOP -> halt_q / halted_q -> fetch stops -> only rst/clear_i resumes
```

Proposed:

```text
*74 / STOP
  -> halt_to_trap?  (CSR bit, default 0 = legacy)
       0: old halt path (legacy tests)
       1: dispatcher trap (vector)
            -> save PCB
            -> task.state = DONE
            -> pick next ready
            -> restore next
            -> no machine halt
```

The gate must be **before** `halted_q` is set. Once `halted_q` is set, the CPU
does not accept IRQ (`irq_block` includes `d_halted`/`ext_halt`) and fetch is
suppressed, so a dispatcher cannot run from that state. A `halt_to_trap` bit in
`besm6_extracode`/`besm6_core`, or a small external trap gate that suppresses
`xc_halt_i` and raises the trap instead, is the required seam. `clear_i` is not
an acceptable "resume" mechanism.

For the `STOP` instruction the same rule applies at the decoder/core halt path;
do not special-case one and leave the other terminal.

### 6.3 I/O and error ABI details

- E70 is currently a **blocking** extracode: the CPU waits for `ext_done` and
  `ext_busy` holds the pipeline. A task that issues E70 directly cannot be
  overlapped with another task. Phase 1 can still demonstrate context switching
  around a completed I/O call; Phase 2 needs a nonblocking driver or a
  completion IRQ.
- The media/SD backend moves one word per request and a 1024-word page is 12 SD
  sectors. A page swap is therefore a long operation; the scheduler must not
  treat it as a few-cycle instruction.
- A page fault should save `fault_cause`, `fault_addr`, `fault_pc` into the
  task's PCB, mark it FAULT, and schedule another task. The current SoC
  page-fault latch is sticky until `clear_i`; this needs a W1C/ack or per-task
  latch before a real OS can use it.
- Do not promise memory isolation until the supervisor privilege and MMU CSR
  paths are wired (Section 3). A kernel that runs guest tasks without a live
  MMU map is cooperative-only.

---

## 7. Phased plan

### Phase 0 — host-side multi-job batch runner (not multiprogramming)

**Goal:** run several `.dub` jobs one after another on the existing hosted
path, with no RTL change.

**What to add:**

- A host tool, e.g. `tools/dispatcher_batch.py`, that takes a list of `.dub`
  files, prepares each `*.JOB` package, runs the existing hosted/MONSYS harness
  in a fresh process (or with an explicit clear), and collects per-job
  `RETIRE_OK`, `MEMORY_OK`, `OUTPUT_OK`, STOP count and output.
- A report that makes clear this is **sequential**, not concurrent: no shared
  memory, no scheduling, no PCB.

**Tests/TBs:**

- Existing hosted MONSYS/`assem` run: 880,206 retire boundaries, memory and
  1,302 output characters [PROJ].
- Run at least two jobs (for example `examples/assem.dub` and
  `examples/b/hello.dub`) and check that each
  result is identical to its single-job run; no cross-job memory/output
  leakage.
- No new RTL TB; reuse `tools/monsys_retire_compare.py`,
  `besm6_soc_monsys_top`, `tb_besm6_soc_complete`.

**Cost:**

- FPGA: **0 LUT/FF/BSRAM** on both 60K and 138K (host only).
- Host: one process per job; wall-clock is the sum of the jobs.

**Honest limit:** this is a batch script, not a dispatcher. It proves job
packaging and result isolation, not multiprogramming.

### Phase 1 — cooperative context switch on extracode/trap

**Goal:** two or more tasks alternate voluntarily; no timer preemption and no
I/O overlap yet.

**What to add:**

- A guest supervisor/dispatcher stub in supervisor pages (or a test-only
  kernel image) with:
  - a PCB table in memory (Section 4);
  - save/restore routines using `ATX`, `XTA`, `YTA`, `RTE`, `XTR`, `ATI`,
    `VJM`+`UJ`, and `IJ`;
  - ready queue and a round-robin pick.
- A `YIELD` SVC (`*63` native vector or another agreed opcode) and an `EXIT`
  SVC for task completion.
- A small `halt_to_trap` gate so `*74`/`STOP` enters the dispatcher instead of
  halting. If this is deferred, the test jobs must end with `EXIT`/`YIELD`
  rather than `*74`, and the design must say so.
- Optional Phase-1b CSR for arbitrary `K/H` and `C/c_active`; without it, the
  ABI is restricted to `H=0`, `c_active=0` switch points.

**Tests/TBs:**

- New `tb_besm6_dispatcher` with two tiny tasks that print/emit distinct
  markers and yield; check interleaving, register round-trip, and that the
  machine does not halt.
- Directed checks for A/Y/R/M save/restore; a C/c_active test that documents
  the restriction, or fails until the CSR exists.
- Regression: `tb_besm6_native_dispatch`, `tb_besm6_irq_native`,
  `tb_besm6_irq`, `tb_besm6_machine`; hosted `.dub` 13/13 remains unchanged
  (the dispatcher must be opt-in, not the default path).

**Cost [EST]:**

- Trap/ABI gate: ~0.1–0.3k LUT, <0.5k FF, 0 BSRAM.
- Kernel/stub: ~0.5–2K words of main memory (roughly 2–6% of 32K).
- 60K: fits in the existing 32K main memory and leaves the 22 spare BSRAM
  alone; no new large array. 138K: comfortable.
- No change to CPI for legacy paths; the dispatcher code itself adds
  instruction overhead when a task yields.

**Honest limit:** a non-yielding task monopolizes the machine; no preemption,
no I/O overlap, no hard isolation. This phase proves context round-trip, not
scheduling fairness.

### Phase 2 — preemptive timer quantum + I/O interrupts

**Goal:** timer preemption, blocked I/O, multiple runnable tasks.

**What to add:**

- A hardware or firmware dispatcher that can save/restore the exact context:
  - `ctx_we/ctx_resume` port or a software save routine plus a minimal
    `K/H/C/c_active/privilege` CSR;
  - PCB storage (FF or BSRAM) for 4 tasks;
  - per-task MMU map or RP/RZ bank (or a documented 32-write reload per switch);
  - per-task IRQ mask and quantum.
- Wire the real timer IRQ through the IRQ controller to the dispatcher; rearm
  and ack it correctly.
- Wire at least one non-timer source (UART RX and/or media completion) into the
  IRQ controller. Today only source 0 (timer via the bridge aggregate) is
  connected.
- A nonblocking I/O request/completion path. If E70 must remain blocking, the
  scheduler can still preempt CPU-bound tasks, but it cannot claim I/O overlap.
- An idle path (`wfi`/halt-until-interrupt) or a documented spin idle.
- Per-task page-fault acknowledgement; do not use `clear_i`.

**Tests/TBs:**

- New `tb_besm6_dispatcher_preempt` with two CPU-bound tasks and a small
  quantum; check both make progress, switches occur at the expected boundaries,
  and no context is lost.
- A blocked-task test: task A requests a fake UART/media operation, task B runs
  while A is waiting, completion IRQ wakes A; check ordering and no lost
  wakeup.
- Stress: 4 tasks, mixed priorities, random yields/blocks; check no starvation
  within a bounded window and no double completion.
- Regression: `tb_besm6_soc_complete`, `tb_besm6_irq`,
  `tb_besm6_native_dispatch`, `tb_besm6_mmu_paged`, hosted `.dub` 13/13.
- SVA sketches:

```systemverilog
// One running task (or idle) at a time.
property p_one_running;
  @(posedge clk) disable iff (rst) $onehot0(running_onehot);
endproperty

// A restored context must equal the saved context of the selected task.
property p_ctx_roundtrip;
  @(posedge clk) disable iff (rst)
    restore_valid |-> (restored_fields == pcb[selected].fields);
endproperty

// An interrupt acknowledge must correspond to a visible pending source.
property p_ack_has_pending;
  @(posedge clk) disable iff (rst)
    irq_ack |-> (|(irq_pending & irq_mask));
endproperty

// A woken task must not be lost: it is ready or running.
property p_no_lost_wakeup;
  @(posedge clk) disable iff (rst)
    io_done |-> (wait_io_task_was_valid -> ready_or_running(wait_io_task));
endproperty
```

**Cost [EST]:**

- Dispatcher FSM + muxing: ~0.5–1.5k LUT.
- PCB/context muxing: ~1–2k LUT and 2–6k FF if FF-based, or 1–2 BSRAM if
  banked.
- Per-task MMU bank: 4×32×13 = 1,664 bits (legacy) or 4×32×16 = 2,048 bits
  (paged), plus muxes; ~1 BSRAM and ~0.5–1k LUT, or a 32-write reload per
  switch with no bank.
- IRQ/timer/queue glue: ~0.2–0.5k LUT.
- 60K (32K main, 96/118 BSRAM): ~18–21 BSRAM remain before video/SD; a
  dispatcher-only build is feasible, but a full SoC with video, SD and four
  tasks is tight.
- 138K (340 BSRAM): 32K uses 96, 64K uses 192; 64K leaves 148 BSRAM. A 4-task
  dispatcher is comfortable on 64K; 128K needs external SRAM/DDR3.
- These are estimates; no synthesis or fit was run for this document.

**Honest limit:** "preemptive" does not mean real-time. The timer is a cycle
counter, SD latency is not modelled, and there is no timing signoff. The
dispatcher may still be unfair under a broken driver or a stuck interrupt.

### Phase 3 — native OS boot (blocked)

**Goal:** boot a native BESM-6 OS/dispatcher image, not the hosted MONSYS job
path.

**Blocked by:**

- The C# reference has no native disk 24 / drum 17 / job-drum media path; the
  native E70 service goes to a guest vector that is not populated
  (`docs/monsys.md`).
- The complete top's real MMU CSR and SoC IRQ mask are not guest-programmable;
  supervisor privilege is not fully wired (Section 3).
- There is no native OS image, no boot loader for a multi-job image, and no
  tested swap policy.

**What would be needed:** a hardware-mode E70 or native media service, native
media configuration for disk 24/drum 17/job drums, a bootstrap hook for the OS
image, real MMU/IRQ/privilege CSR paths, and a loader/job table. This is a
separate project, not a dispatcher-only change.

**Tests (not run now):** native boot trace, operator console, two jobs, I/O
interrupts, memory protection; compare against a native reference only when one
exists. Do not fake a native trace.

**Cost:** full OS kernel plus resident tasks plus media buffers. 32K is not
realistic; 64K/128K or SD swapping with a real swap policy. On 60K (32K only)
this phase is not realistic; on 138K use 64K on-chip or 128K external SRAM.
No estimate is offered beyond "significantly larger than Phase 2".

---

## 8. Resource and feasibility

### 8.1 Memory

| Profile | Main memory | BSRAM | Dispatcher implication |
|---|---:|---:|---|
| Tang 60K | 32K words | 96/118 used by 32K (~81%) | 22 BSRAM free. A 32K machine with an OS kernel (~8K words historical [HIST]) leaves ~24K for jobs/buffers. Two to four small tasks are plausible [EST]; full DISPAK plus 4 real jobs is not. No 64K on-chip. |
| Tang 138K | 32K / 64K on-chip; 128K external | 340 total; 32K=96, 64K=192, 128K=384 > 340 | 64K on-chip leaves 148 BSRAM and is the realistic minimum for OS + several tasks. 128K requires external SRAM/DDR3. |
| A200T | 32/64/128K | 13.1 Mb | 128K×48 = 6.29 Mb fits; good dispatcher target. |
| Zynq-7020 | 32/64K BRAM; 128K external | ~4.9 Mb BRAM | 128K needs external SRAM/PS DDR. |

**Summary:** 60K is a 32K-word physical machine and is tight for multiple
resident tasks; 138K with 64K/128K, or SD swapping with a real policy, is the
more realistic target.

**[EST]** A resident task needs its code, data and stack; the PCB is tiny
(~1 kbit). The binding constraint is the working set, not the PCB. A 32K
machine with an 8K-word kernel has roughly 24K words left; four 6K-word tasks
barely fit with no I/O buffers. A 64K machine is much more comfortable. These
are planning estimates, not measurements of the example jobs.

SD swapping is possible mechanically (page = 1024 words = 12 SD sectors,
E70 sector = 3 sectors), but the SD path is slow and the page-cache handoff
race is a known separate fix. It is not a substitute for resident memory in a
first prototype.

### 8.2 Logic and BSRAM

- The pipeline core is measured at ~24,967 LUT4 = 41.7% of GW5AT-60B in an
  out-of-context run [PROJ]. Full-SoC fit/fmax is not measured.
- Phase 1 adds little: a trap gate and a software kernel; no large array.
- Phase 2 adds roughly 1.5–4k LUT, 2–6k FF and 1–4 BSRAM [EST]. On 60K that is
  a few percent of the device on top of an already large CPU; on 138K it is
  comfortable. The exact number depends on whether the PCB/MMU banks are
  registers, BSRAM or main-memory software structures.
- If the PCB is kept in main memory and swapped by software, the area cost
  falls but the switch latency rises (tens to hundreds of instructions per
  switch). If it is banked in hardware, the switch is short but the mux/FF cost
  rises.

### 8.3 Quantum feasibility

- A 48-bit timer at 33 MHz wraps only after about 99 days, so a 100 ms quantum
  (3.3M cycles) has ample headroom [EST]. Simulation should use a much smaller
  quantum (for example 1k-1M cycles) so tests run in reasonable time.
- A quantum measured in retired instructions may be more portable across the
  four-phase and pipeline cores, but there is no hardware retired-compare
  interrupt today; the timer is the available source.

---

## 9. Non-claims

This document is a design note. It does **not** claim:

- any RTL implementation of a dispatcher, PCB, queue or scheduler; no
  multi-task scheduling is implemented or claimed;
- any guest OS, supervisor image or kernel implementation;
- any RTL change at all (only this Markdown file is added);
- synthesis, place-and-route, timing, area, fmax or BSRAM fit results;
- a native OS boot, a native MONSYS boot, or a multi-job native boot;
- that the current loader can load or run more than one job;
- that `*74`/`STOP` currently resumes or schedules another task;
- that the current supervisor block provides CPU privilege, memory isolation
  or a task table;
- that the historical DISPAK numbers (4 tasks, ~100 ms, 8 priorities) are
  exact primary-source requirements for this RTL;
- that the resource estimates are measured;
- real SD-card behaviour, hot-plug, timing or endurance;
- security, fairness, real-time or priority-inversion guarantees.

The concrete next step is Phase 0: a host-side sequential multi-job runner with
per-job evidence. Phase 1 should then be a two-task cooperative prototype with
an explicit ABI and a small `halt_to_trap`/context seam, before any claim of
preemptive multiprogramming.
