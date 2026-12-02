# Formal / SVA harnesses for bus, arbiter, boot copy, dispatch, memory, and pipeline units

Status: **bounded and unbounded proofs completed** (2026-12-02) on the
checked-in RTL; current tree HEAD `41b89c8`, formal task-set snapshot `c4da371`.
Nothing in this directory is synthesizable
RTL and no existing RTL/TB/SVA file was modified.  The bus/arbiter results
below were produced earlier on HEAD `0d9899e`; the boot/dispatch blocks were
added on `b8b964d`; the memory-controller queue has an unbounded
compositional `abc pdr` proof from `cc1f4dd`; the pipeline track below is new
on `a02fa64` and covers the fetch FIFO and hazard/forwarding units only, not
the full `besm6_core_pipe` commit/IRQ/debug path.  The direct one-shot PDR run
on the mixed memory-queue property set is still intractable; its exact blocker
is recorded under Limitations.

This directory is new and self-contained:

| File | Purpose |
| --- | --- |
| `besm6_bus_flow_fv.sv` | Formal copy of the 13 bus flow properties from `sv/tb/besm6_flow_sva.sv` as clocked immediate assertions/covers. |
| `besm6_service_arbiter_flow_fv.sv` | Formal copy of the 12 service-arbiter flow properties. |
| `besm6_bus_fv_top.sv` | Bus wrapper: local reset generator, free environment stimulus, master-handshake assumptions. |
| `besm6_service_arbiter_fv_top.sv` | Arbiter wrapper: same, plus `boot_active_i` rules and `clear_i = 0`. |
| `bus_bmc.sby`, `arb_bmc.sby` | BMC, depth 40, `smtbmc yices`. |
| `bus_prove_pdr.sby`, `arb_prove_pdr.sby` | Unbounded safety proof, `abc pdr`. |
| `bus_prove_smt.sby`, `arb_prove_smt.sby` | Basecase + SMT temporal induction attempt (basecase passes, induction does not close; see below). |
| `bus_cover.sby`, `arb_cover.sby` | Cover reachability, depth 40. |
| `bus_double_complete_bug.sby` | Negative control against an injected-bug RTL copy (BMC). |
| `bus_double_complete_bug_pdr.sby` | Same negative control under `abc pdr`. |
| `negative/besm6_bus_double_complete_bug.sv` | Copy of `besm6_bus` with the fetch duplicate-completion latch deliberately broken. **Not real RTL.** |
| `besm6_boot_copy_fv_top.sv` | Boot wrapper: `besm6_boot_rom` + `besm6_boot_copy`, independent expected-image monitor, sequence/handshake checks. |
| `boot_bmc.sby`, `boot_prove_pdr.sby`, `boot_cover.sby` | Boot copy/ROM BMC depth 60, unbounded `abc pdr`, cover depth 60. |
| `boot_addr_bug.sby` | Negative control against a boot-copy address-offset bug (BMC). |
| `negative/besm6_boot_copy_addr_bug.sv` | Copy of `besm6_boot_copy` with `service_addr_o` offset by one. **Not real RTL.** |
| `besm6_xc_dispatch_fv_top.sv` | Dispatch-boundary wrapper: `besm6_service_dispatch`/`besm6_supervisor` routing, fault-log, and privilege checks. |
| `xc_dispatch_bmc.sby`, `xc_dispatch_prove_pdr.sby`, `xc_dispatch_cover.sby` | Dispatch BMC depth 40, unbounded `abc pdr`, cover depth 50. |
| `besm6_mem_controller_queue_fv_top.sv` | Memory-controller queue/ordering wrapper with a shadow address/be FIFO; free environment. Supports build-time property-group split and refinement-invariant assert/assume modes. |
| `mem_queue_bmc.sby`, `mem_queue_cover.sby` | Bounded queue safety BMC depth 16 and cover depth 30 (full mixed property set). |
| `mem_queue_inv_pdr.sby` | Unbounded `abc pdr` proof of the white-box refinement invariants (shadow head/count and all eight address/be slots match the DUT queue). Uses `read_slang` for hierarchical references. |
| `mem_queue_prove_pdr.sby` | Unbounded `abc pdr` proof of the full queue property set, using the separately proven refinement invariants as lemmas. |
| `mem_queue_order_bug.sby`, `mem_queue_occ_bug.sby` | Negative controls (BMC) against injected queue-order and queue-overflow RTL copies. |
| `mem_queue_order_bug_pdr.sby` | Same queue-order bug under `abc pdr` with the proven invariants assumed; shows the assume-guarantee proof still catches the bug. |
| `negative/besm6_mem_controller_order_bug.sv` | Copy of `besm6_mem_controller` that drains the slot after `head`. **Not real RTL.** |
| `negative/besm6_mem_controller_occ_bug.sv` | Copy of `besm6_mem_controller` that accepts stores when the queue is full. **Not real RTL.** |
| `besm6_mem_controller_data_fv_top.sv` | Directed data/forwarding scenario through the real controller (fixed self-checking sequence). |
| `mem_data_bmc.sby`, `mem_data_cover.sby` | Directed data BMC depth 60 and cover depth 60. |
| `besm6_pipe_fetch_fifo_fv_top.sv` | Pipeline fetch-FIFO wrapper: real `besm6_fetch_fifo`, free environment, count/flag/flush/push/pop/invalidate/order properties. Supports `PIPE_FIFO_ON_*` property-group selects. |
| `pipe_fifo_bmc.sby`, `pipe_fifo_cover.sby` | Full fetch-FIFO property set BMC depth 20 and cover depth 30. |
| `pipe_fifo_control_pdr.sby`, `pipe_fifo_order_pdr.sby`, `pipe_fifo_slots_pdr.sby` | Split unbounded `abc pdr` proofs: occupancy/flags/count transitions, head/push/pop order, and cleared-slot/empty-head invariants. |
| `pipe_fifo_inv_bug.sby` | Negative control against an injected FIFO invalidation-comparator bug (BMC). |
| `negative/besm6_pipe_fetch_fifo_inv_bug.sv` | Copy of `besm6_fetch_fifo` whose invalidation compares `invalidate_addr_i ^ 1`. **Not real RTL.** |
| `besm6_pipe_hazard_fv_top.sv` | Pipeline hazard/forwarding wrapper: real `besm6_pipe_hazard`, free environment, EX-vs-WB priority, load-use/C stall, branch/commit flush policy. |
| `pipe_hazard_bmc.sby`, `pipe_hazard_prove_pdr.sby`, `pipe_hazard_cover.sby` | Hazard BMC depth 12, unbounded `abc pdr`, cover depth 16. |
| `pipe_hazard_ex_load_bug.sby` | Negative control against an injected load-like EX stale-WB forwarding bug (BMC). |
| `negative/besm6_pipe_hazard_ex_load_bug.sv` | Copy of `besm6_pipe_hazard` that forwards the older MEM-WB A value when a load-like EX producer hits. **Not real RTL.** |
| `run_formal.ps1` | Locates the OSS CAD Suite, runs every task, writes logs, checks expected statuses. |
| `logs/` | Generated run logs (root `.gitignore` ignores `*.log`; the runner regenerates them). |

## Tool versions / exact paths

```
suite_root = C:\Users\sysadm\AppData\Local\Temp\opencode\oss-cad\oss-cad-suite
Yosys 0.71+140 (git sha1 0aea618d4, Release, GNU /usr/bin/x86_64-w64-mingw32-g++ 15.2.1)
SBY v0.71-7-gb21f778
slang version 12.1.0+42710c788
sv2v v0.0.13   (C:\Users\sysadm\AppData\Local\Temp\opencode\sv2v\sv2v-Windows\sv2v.exe)
```

The runner finds the suite through `-SuiteRoot`, `YOSYSHQ_ROOT`, or the two
portable locations used by the other `synth/*` scripts.

## Commands

```powershell
pwsh -NoProfile -File synth/formal/run_formal.ps1
# or, per task, from synth/formal:
$env:PATH = "<suite>\lib;<suite>\bin;" + $env:PATH
sby -f -d "$env:TEMP\opencode\b6_formal\bus_bmc" bus_bmc.sby
sby -f -d "$env:TEMP\opencode\b6_formal\arb_bmc" arb_bmc.sby
sby -f -d "$env:TEMP\opencode\b6_formal\bus_prove_pdr" bus_prove_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\arb_prove_pdr" arb_prove_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\bus_cover" bus_cover.sby
sby -f -d "$env:TEMP\opencode\b6_formal\arb_cover" arb_cover.sby
sby -f -d "$env:TEMP\opencode\b6_formal\bus_prove_smt" bus_prove_smt.sby
sby -f -d "$env:TEMP\opencode\b6_formal\arb_prove_smt" arb_prove_smt.sby
sby -f -d "$env:TEMP\opencode\b6_formal\bus_double_complete_bug" bus_double_complete_bug.sby
sby -f -d "$env:TEMP\opencode\b6_formal\bus_double_complete_bug_pdr" bus_double_complete_bug_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\boot_bmc" boot_bmc.sby
sby -f -d "$env:TEMP\opencode\b6_formal\boot_prove_pdr" boot_prove_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\boot_cover" boot_cover.sby
sby -f -d "$env:TEMP\opencode\b6_formal\boot_addr_bug" boot_addr_bug.sby
sby -f -d "$env:TEMP\opencode\b6_formal\xc_dispatch_bmc" xc_dispatch_bmc.sby
sby -f -d "$env:TEMP\opencode\b6_formal\xc_dispatch_prove_pdr" xc_dispatch_prove_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\xc_dispatch_cover" xc_dispatch_cover.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_queue_bmc" mem_queue_bmc.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_queue_cover" mem_queue_cover.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_queue_inv_pdr" mem_queue_inv_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_queue_prove_pdr" mem_queue_prove_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_queue_order_bug" mem_queue_order_bug.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_queue_order_bug_pdr" mem_queue_order_bug_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_queue_occ_bug" mem_queue_occ_bug.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_data_bmc" mem_data_bmc.sby
sby -f -d "$env:TEMP\opencode\b6_formal\mem_data_cover" mem_data_cover.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_fifo_bmc" pipe_fifo_bmc.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_fifo_control_pdr" pipe_fifo_control_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_fifo_order_pdr" pipe_fifo_order_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_fifo_slots_pdr" pipe_fifo_slots_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_fifo_cover" pipe_fifo_cover.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_fifo_inv_bug" pipe_fifo_inv_bug.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_hazard_bmc" pipe_hazard_bmc.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_hazard_prove_pdr" pipe_hazard_prove_pdr.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_hazard_cover" pipe_hazard_cover.sby
sby -f -d "$env:TEMP\opencode\b6_formal\pipe_hazard_ex_load_bug" pipe_hazard_ex_load_bug.sby
```

`run_formal.ps1` exits 0 only when every task returns its expected status.

## Results

| Task | Engine / depth | Status | Evidence |
| --- | --- | --- | --- |
| `bus_bmc` | `smtbmc yices`, depth 40 | **PASS** | no assertion failure at steps 0..39 |
| `arb_bmc` | `smtbmc yices`, depth 40 | **PASS** | no assertion failure at steps 0..39 |
| `bus_prove_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 0.94 s", all outputs solved in frame 9 |
| `arb_prove_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 0.71 s", all outputs solved in frame 8 |
| `bus_cover` | `smtbmc yices`, depth 40 | **PASS** | 11/11 covers reached (steps 8..10) |
| `arb_cover` | `smtbmc yices`, depth 40 | **PASS** | 12/12 covers reached (steps 8..10) |
| `bus_prove_smt` | `smtbmc yices` | **UNKNOWN** | basecase PASS through step 29; temporal induction FAIL at `p_no_double_completion` (line 115) |
| `arb_prove_smt` | `smtbmc yices` | **UNKNOWN** | basecase PASS through step 29; temporal induction FAIL at `p_no_double_completion` (line 103) |
| `bus_double_complete_bug` | `smtbmc yices`, depth 40 | **FAIL (expected)** | detects injected duplicate completion at step 11 |
| `bus_double_complete_bug_pdr` | `abc pdr` | **FAIL (expected)** | detects the same bug at step 13 |
| `boot_bmc` | `smtbmc yices`, depth 60 | **PASS** | no assertion failure at steps 0..59; full 21-word walk completes at step ~52 |
| `boot_prove_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 2.71 s"; slowest output frame 30, rest converged |
| `boot_cover` | `smtbmc yices`, depth 60 | **PASS** | 12/12 covers reached (steps 8..53), including both blocks and `done_o` |
| `boot_addr_bug` | `smtbmc yices`, depth 60 | **FAIL (expected)** | address-offset negative control detected at step 11 |
| `xc_dispatch_bmc` | `smtbmc yices`, depth 40 | **PASS** | no assertion failure at steps 0..39 |
| `xc_dispatch_prove_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 0.46 s"; slowest output frame 5, rest converged |
| `xc_dispatch_cover` | `smtbmc yices`, depth 50 | **PASS** | 13/13 covers reached (steps 1..17) |
| `mem_queue_bmc` | `smtbmc yices`, depth 16 | **PASS (bounded)** | no assertion failure at steps 0..15 on the full mixed property set |
| `mem_queue_cover` | `smtbmc yices`, depth 30 | **PASS** | 13/13 covers reached (steps 1..11) |
| `mem_queue_inv_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 1.76 s"; refinement invariants proved by frame 10, all outputs converged |
| `mem_queue_prove_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 13.46 s"; full property set under the proven invariants, slowest outputs at frame 12 |
| `mem_queue_order_bug` | `smtbmc yices`, depth 20 | **FAIL (expected)** | injected drain-from-next-slot bug detected at step 10 (address-order assert) |
| `mem_queue_order_bug_pdr` | `abc pdr` | **FAIL (expected)** | same bug asserted in frame 10 (2.35 s) even with the proven invariants assumed |
| `mem_queue_occ_bug` | `smtbmc yices`, depth 18 | **FAIL (expected)** | injected full-queue-store bug detected at step 16 (`sh_count <= 8`) |
| `mem_data_bmc` | `smtbmc yices`, depth 60 | **PASS** | full directed store/forward/load/fetch/fill/drain sequence checked |
| `mem_data_cover` | `smtbmc yices`, depth 60 | **PASS** | 10/10 covers reached (steps 1..24) |
| `pipe_fifo_bmc` | `smtbmc yices`, depth 20 | **PASS (bounded)** | no assertion failure at steps 0..19 on the full FIFO property set |
| `pipe_fifo_control_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 0.08 s"; occupancy/flags/count outputs proved by frame 8 |
| `pipe_fifo_order_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 0.87 s"; head/push/pop order outputs proved by frame 7 |
| `pipe_fifo_slots_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 0.47 s"; cleared-slot/empty-head outputs proved by frame 6 |
| `pipe_fifo_cover` | `smtbmc yices`, depth 30 | **PASS** | 10/10 covers reached (steps 8..12) |
| `pipe_fifo_inv_bug` | `smtbmc yices`, depth 16 | **FAIL (expected)** | injected invalidation-comparator bug detected at step 10 (`p_invalidate_count`) |
| `pipe_hazard_bmc` | `smtbmc yices`, depth 12 | **PASS (bounded)** | no assertion failure at steps 0..11 |
| `pipe_hazard_prove_pdr` | `abc pdr` | **PASS (unbounded)** | "Property proved. Time = 0.03 s"; all 37 outputs proved by frame 2 |
| `pipe_hazard_cover` | `smtbmc yices`, depth 16 | **PASS** | 10/10 covers reached (step 8) |
| `pipe_hazard_ex_load_bug` | `smtbmc yices`, depth 14 | **FAIL (expected)** | injected stale-WB bug detected at step 8 (`p_fwd_a_load_no_wb`, `p_fwd_a_wb_requires_older`) |

The SMT induction failure is not a design failure: induction starts from an
arbitrary (unreachable) state where the checker `done_q` mirror is inconsistent
with the RTL latch.  The PDR runs prove the same properties from the reset
state over all reachable states, so unbounded safety is established by PDR.
The basecase (depth 29) independently agrees.

Coverage reached (all bins):

* bus: single requester, multiple requesters, slave stall, backpressure,
  simultaneous fetch+data new requests, refresh completion, fetch/data/service
  completion, fetch completion with pending data, data completion with pending
  service.
* arbiter: single requester, multiple requesters, slave stall, backpressure,
  boot-exclusive ownership, simultaneous wrap+ext new requests, boot/wrap/ext
  completion, and boot/wrap/ext grant.

The two `*_flow_fv.sv` files contain 18 immediate asserts each: the bus copy
represents the 13 checked-in SVA properties and the arbiter copy represents
the 12, with the conjunction-style properties (`p_error_with_ready`,
`p_no_double_completion`, `p_no_reissue_*`, `p_owner_follows_grant`,
`p_blocked_after_ready`) split into one assert per implication.

## What is proven

Bus (`besm6_bus`), under the assumptions below:

* `mc_req_o` holds until `mc_ready_i`.
* `mc_write/addr/wdata/be/size/src` are stable while `mc_req_o && !mc_ready_i`.
* At most one completion pulse per cycle.
* Every completion requires an active `mc_req_o && mc_ready_i`.
* `fetch/data/service/refresh` completions carry the matching `mc_src_o`.
* `*_error_o` only asserts together with the matching ready.
* No second completion for a held request; `done_q` mirror / no-reissue
  checks pass.
* Negative control: removing the fetch `done_q` latch makes the same harness
  fail at step 11.

Arbiter (`besm6_service_arbiter`), under the assumptions below:

* `s_req_o` holds until `s_ready_i`; `s_write/addr/wdata/be/size/owner_o`
  stable while waiting.
* At most one master completion per cycle; completion requires
  `s_req_o && s_ready_i`.
* `grant_o` one-hot; `owner_o` follows a grant on the next cycle; owner is
  non-zero while busy; `busy_o == s_req_o`; `complete_o == s_req_o && s_ready_i`.
* `boot_active_i` grants are boot-only.
* No double completion; a held completed request shows the matching
  `blocked_o` bit on the next cycle.

Boot copy (`besm6_boot_rom` + `besm6_boot_copy`):

* `busy_o` is exactly the START/WAIT/REQ window; `done_o` and `error_o` are
  mutually exclusive and never assert while busy.
* `copy_start_o` is a single-cycle pulse and is not reissued while a walk is
  in progress.
* `service_req_o` holds until `service_ready_i`, and
  `write/addr/wdata/be/size` are stable while waiting.
* `copy_ready_o` (the ROM advance/overlay handshake) only asserts on a
  successful `service_req_o && service_ready_i && !service_error_i` cycle;
  there is never a second copy handshake without an intervening request.
* Every service request presents the ROM word for the current progress
  position: addresses run 1032..1043 then 1536..1544, and the 48-bit data
  matches an independent copy of the image.
* `done_o` implies exactly 21 completed words; a copy error stops the walk
  with a sticky `error_o`, and a restart from ERROR retries the interrupted
  word rather than silently skipping it.
* Negative control: adding one to `service_addr_o` makes the address property
  fail at step 11.

Dispatch boundary (`besm6_service_dispatch` + `besm6_supervisor`, the seam
used by `besm6_xc_wrapper`):

* At most one of vector/service/trap is asserted, and only while `xc_req_i`
  is high.
* Opcode > 79 always traps; `*20`/`*21` and CPU-marked supervisor transfers
  use 0x170/0x171 or 0x140+opcode in both profiles.
* Native profile uses 0x140+opcode; hosted profile selects an external
  service only when the matching bitmap bit is set, otherwise traps.
* Each accepted trap request adds exactly one fault-log entry (code 2 service
  absent, code 3 unknown opcode); the 4-entry count saturates and sets the
  sticky overflow flag.
* Supervisor entry saves `xc_privileged_i` and sets `privileged_o`;
  `supervisor_ret_i` restores the saved bit (entry wins on a same-cycle tie).
* CSR write ports update the profile/bitmap exactly on the write cycle.

Memory controller (`besm6_mem_controller`):

The queue properties below are now proven **unbounded** by `abc pdr`, in two
compositional steps.  `mem_queue_inv_pdr` proves the refinement invariants
from reset: the shadow head/count equal the DUT `head`/`count`, and for every
one of the eight slots the shadow address/be equal the DUT `q_addr`/`q_be`.
`mem_queue_prove_pdr` then proves the full property set with those invariants
as assumptions (assume-guarantee).  The invariants are ordinary assertions in
the first task, not assumptions, so nothing circular is assumed.

* Queue occupancy never exceeds 8, and a store is not accepted when full.
* Drain order matches the shadow FIFO: address and byte-enable of each
  accepted store appear on the SRAM port in the same order.
* The SRAM port carries one transaction at a time and is idle for at least
  one sampled cycle after a completion; request/payload is stable while the
  SRAM stalls.
* Load/fetch completions return `mem_rdata_i`; a blocked store is
  acknowledged with an error and never enters the queue; the page-fault and
  write-error hooks latch.
* The directed data scenario additionally proves store-to-load forwarding of
  the **newest** matching queued word (A/D1 then A/D2 forwards D2), a
  non-queued load and a fetch from SRAM, all eight slots filling, rejection
  of the ninth store, and FIFO drain of E0..E7 with exact address/data/be.
* Negative controls now cover both queue classes: draining the slot after
  `head` makes `mem_queue_order_bug` fail at step 10 (and the same bug is
  caught by `mem_queue_order_bug_pdr` in frame 10 with the proven invariants
  assumed), and accepting a store when the queue is full makes
  `mem_queue_occ_bug` fail at step 16.

Pipeline fetch FIFO (`besm6_fetch_fifo`, the unit instantiated by
`besm6_core_pipe`), under a completely free environment:

* Occupancy never exceeds `DEPTH` (4).  `full_o`/`empty_o` agree with the
  count; every slot at or above the count is cleared, and `entry_o` is zero
  when empty.
* A push while full is ignored (no overflow), a push with room adds exactly one
  entry, a pop removes exactly one, and a same-cycle push+pop leaves the count
  unchanged.
* Flush empties the queue on the next edge and takes priority over every
  other operation.
* A push into an empty queue becomes the head, including a same-cycle
  invalidate (the appended entry survives, matching the documented ordering).
  A pop advances the head to the former second slot; an idle queue keeps its
  head.
* Invalidation drops every live entry whose word address matches (checked on
  the internal compacted slot array), reduces the count by exactly the number
  of matches, and never leaves a matching survivor.  The invalidation
  properties are **bounded BMC only** (depth 20): the full-set PDR attempt on
  this unit did not converge in a useful time, so the PDR result is split into
  control, order, and cleared-slot tasks that exclude the 15-bit address
  invalidation equality scan.
* Negative control: comparing the invalidated address to `addr ^ 1` makes
  `pipe_fifo_inv_bug` fail at step 10.

Pipeline hazard/forwarding (`besm6_pipe_hazard`, combinational), under a
completely free environment:

* EX has priority over MEM-WB for A/Y/R/M0/M1.  A ready EX hit selects EX; a
  load-like EX hit selects nothing and never falls through to the older MEM-WB
  value, which is the stale-value hazard.
* C is commit-time state: an EX C writer never selects EX and falls back to
  nothing; a MEM-WB C writer forwards normally.
* A load-use or C-writer raw hit inserts a one-cycle stall (`stall_id_o` and
  `stall_if_o`, no flush) when no higher-priority control applies.
* A taken branch flushes IF/ID only (the branch itself is in ID/EX and must
  still reach MEM-WB); `commit_flush_i` flushes all three stages; `ext_stall_i`
  freezes ID and IF without flushing.  No stall or flush is produced without
  the matching cause.
* Negative control: making a load-like EX A producer fall back to the WB value
  makes `pipe_hazard_ex_load_bug` fail at step 8.

These are unit-level proofs for two of the core's sub-units.  Commit/retire
ordering, branch-kill of a specific instruction, IRQ/debug priority, and the
full `besm6_core_pipe` datapath are **not** covered here; see Limitations.

## Environment assumptions (explicit)

The original bus/arbiter assumptions are listed first; the new harnesses add
only the assumptions called out in the following subsections.

These are all in the two `*_fv_top.sv` wrappers.  They encode the documented
master contract, not design behavior:

1. **Request held until ready**: if a master's `req` was high and its matching
   `ready` was low on the previous edge, `req` must still be high.  This is the
   level-handshake contract.  It also makes the checker `done_q` mirror match
   the RTL's priority (`ready` is always accompanied by `req`).
2. **Stable payload while `req` stays high**: `write/addr/wdata/be/size` are
   unchanged across edges while the master keeps `req` asserted.  A new
   request therefore needs at least one sampled low cycle; a held request after
   `ready` stays blocked by the DUT latch.
3. **Boot rule**: `boot_active_i` may not change between two consecutive
   cycles in which `busy_o` is high (no rising/falling edge in the middle of an
   active service transaction).
4. **Reset**: a local 4-bit counter initialised to 0 drives `rst` high for the
   first seven sampled edges, then low.  Properties start after `past_valid`
   has been high for one full cycle.  SBY's default zero-initialisation of
   uninitialised flops is used.
5. **No liveness/fairness**: `mc_ready_i` and `s_ready_i` are free.  Nothing
   here proves progress, starvation escape timing, or eventual service.
6. `clear_i` is tied to 0 on the arbiter; synchronous clear behavior is not
   part of this proof.

New harnesses:

* **Boot copy**: `start_i`, `service_ready_i`, `service_error_i` and
  `service_rdata_i` are free; there is no reset of the ROM between a copy
  error and a restart.  The harness therefore models the real behaviour where
  an ERROR restart retries the ROM's interrupted word.  `clear_i` is tied low.
* **Dispatch**: the profile/bitmap reset values and CSR write ports are free,
  so routing is checked for arbitrary configuration.  `clear_i` is tied low
  (fault-log clear is out of scope).
* **Memory queue**: the documented master contract is assumed (request held
  until ready, payload stable while waiting); `mem_ready_i`, the refresh hook,
  protection hook and errors are otherwise free.  `clear_i` is tied low.
  The unbounded tasks add no environment restriction: `mem_queue_inv_pdr`
  uses `read_slang` only so the monitor can reference the DUT's internal
  `head`/`count`/`q_addr`/`q_be`; `mem_queue_prove_pdr` assumes the
  invariants that the first task proves.  The build-time
  `MEM_QUEUE_ON_*`/`MEM_QUEUE_ASSUME_INV` selects are property-set/monitor
  controls, not RTL or input assumptions.
* **Memory directed data**: no external inputs beyond `clk`; the stimulus is a
  fixed self-checking sequence, so the result is a directed proof rather than
  a universal free-environment proof.
* **Pipeline fetch FIFO and hazard**: every DUT input is free; there is no
  master/handshake assumption and no input-abstraction define.  A local reset
  counter holds the unit in reset for the first seven sampled edges, then
  releases it.  The `PIPE_FIFO_ON_*` defines only select property groups; they
  do not change the DUT or constrain inputs.  The FIFO wrapper uses
  `read_slang` to read the internal compacted `entry_q` for the cleared-slot
  and invalidation-survivor checks.

The cover runs use the same assumptions, reach all listed bins, and therefore
show the assumption set is satisfiable and non-vacuous.

## Tool-support blocker for the checked-in SVA file

The checked-in `sv/tb/besm6_flow_sva.sv` cannot be fed to the available formal
frontends as-is:

```text
yosys -p "read_verilog -formal -sv -DBESM6_FLOW_SVA sv/tb/besm6_flow_sva.sv"
  -> ERROR: syntax error, unexpected TOK_PROPERTY   (line 69)

yosys -p "read_slang --std 1800-2017 -DBESM6_FLOW_SVA sv/tb/besm6_flow_sva.sv"
  -> ERROR: SVA unsupported (ignore all assertions with '--ignore-assertions')

sv2v sv/tb/besm6_flow_sva.sv
  -> exits 0 but emits no assertions (silently drops assert property)
```

In addition, standalone `slang --lint-only` rejects the file at the property
declarations that conjoin two implication properties with `&&`
(lines 114/122/255/283/291: `expected 'endproperty'`).  The SVA intent is
clearly conjunction, but `&&` between `|->` properties is not legal property
syntax; `and` would be.  Icarus never parses this file unless
`BESM6_FLOW_SVA` is defined, so the defect is currently latent.

Consequence: this harness uses **formal-specific copies** of the properties as
clocked immediate `assert`/`assume`/`cover` statements.  Every original
property is represented:

| Original SVA property | Formal copy |
| --- | --- |
| `p_mc_req_hold`, `p_mc_payload_stable` | same, `$past`-based |
| `p_one_completion`, `p_completion_needs_txn` | same |
| `p_fetch_src`, `p_data_src`, `p_service_src`, `p_refresh_src` | same |
| `p_error_with_ready` | three separate asserts (one per master) |
| `p_no_double_completion` | four separate asserts |
| `p_no_reissue_selected/_data/_service` | three separate asserts |
| `p_s_req_hold`, `p_s_payload_stable` | same, `$past`-based |
| `p_one_completion`, `p_completion_needs_txn` | same |
| `p_grant_onehot` | explicit sum <= 1 |
| `p_owner_follows_grant` | three `$past(grant)` checks |
| `p_boot_exclusive_grant`, `p_busy_matches_req`, `p_complete_matches_slave`, `p_owner_valid_while_busy` | same |
| `p_no_double_completion` | three separate asserts |
| `p_blocked_after_ready` | three `$past(ready)` checks |
| all `c_*` covers | same expressions, plus extra ownership bins |

## Limitations

* Covered blocks: `besm6_bus`, `besm6_service_arbiter`, the
  `besm6_boot_rom`/`besm6_boot_copy` copy path, the
  `besm6_service_dispatch`/`besm6_supervisor` seam used by
  `besm6_xc_wrapper`, `besm6_mem_controller`, and the pipeline
  `besm6_fetch_fifo`/`besm6_pipe_hazard` units.  The integrated SoC tops,
  the full `besm6_xc_wrapper` service container, the full
  `besm6_core_pipe` datapath, and `besm6_dram_ctrl` timing are **not**
  covered.
* The pipeline track is deliberately unit-level.  It does **not** prove
  commit/retire (one commit per cycle, killed instructions never committing,
  commit order), IRQ/debug/STOP/fault priority, the IF PC redirect semantics,
  or the ID/EX bubble insertion in the surrounding core.  Those properties
  need a core-level harness and are left as future work; no full-pipeline
  coverage is claimed.
* The fetch-FIFO invalidation properties are bounded BMC (depth 20) and are
  exercised by the negative control; the full mixed FIFO property set was not
  tractable for a single `abc pdr` run.  The three split PDR tasks intentionally
  omit the invalidation equality scan and the wide payload interactions they
  do not assert; re-run the full BMC after any FIFO RTL change.
* The hazard proof is combinational-unit safety only.  It proves the
  decision function, not the registered stage behaviour that consumes it.
* The dispatch proof covers routing/fault-log/privilege policy at the seam; it
  does not prove any individual math/print/media service implementation.
* The boot proof covers the loader copy stream only; the synchronous read port
  and combinational overlay port of `besm6_boot_rom` are not exercised here
  (their image is shared with the copy stream, but the ports are tied off).
  A copy error leaves the ROM mid-walk; the harness models the documented
  retry-the-interrupted-word behaviour rather than a clean ROM restart.
* The **manual, direct, one-shot** `abc pdr` proof of the mixed queue property
  set is still intractable and is not used by the unbounded result.  It was run
  on the same model by invoking `abc pdr` directly (no separate `.sby` task is
  kept, so the runner stays fast).  On the 22-output
  model, PDR proves 20 outputs (occupancy, protocol, error/refresh hooks, and
  the `pop -> sh_count != 0` check).  The two remaining outputs are exactly
  `mem_addr_o == sh_addr[sh_head]` and `mem_be_o == sh_be[sh_head]` at a drain
  (`besm6_mem_controller_queue_fv_top.sv:246/247`).  With `abc pdr -T 60` the
  run reached frame 13 with ~2024 clauses after 73 s and reported a per-output
  timeout; the earlier longer run reached frame 17 with ~2516 clauses after
  ~147 s, still with 20/22 proved and no counterexample.  The blocker is the
  8-entry, 15-bit address shadow plus 6-bit be shadow refinement under a free
  24-bit address environment: PDR must discover the whole 8-slot relational
  invariant, and the forwarding equality scan feeds control, so it cannot be
  dropped as irrelevant data.  A reduced-alphabet experiment (addresses
  confined to eight values, be to four; `MEM_QUEUE_REDUCED_ENV`) got to frame
  23 with ~1068 clauses in 26 s but still timed out per output.  The final
  proof avoids the monolithic search by proving the refinement invariants
  first (~2 s) and then the public properties under them (~14 s).
* The unbounded queue result is **compositional**: it relies on `read_slang`
  resolving the DUT's internal signals for the invariant monitor, and on the
  two-task assume-guarantee split.  Re-run both tasks together after any RTL
  or tool change; `mem_queue_bmc`/`mem_queue_cover` remain the independent
  bounded evidence.
* Deeper BMC of the mixed queue is not part of the runner; depth 16 is kept as
  the independent bounded check.  The directed data scenario at depth 60
  checks the full 48-bit payload path for its fixed sequence.
* The directed memory data scenario is a single deterministic sequence, not a
  free-environment proof; it shows specific forwarding/queue behaviour rather
  than all input combinations.
* Handshake/ownership/ordering safety only.  Cycle-level DRAM timing, refresh
  scheduling, protection semantics beyond the documented stubs, throughput and
  data integrity against external memory corruption are not modeled.
* No liveness: a permanently low ready input is allowed.  Starvation escape is
  exercised by the randomized Icarus TB, not proven here.
* The bus/arbiter properties are a hand translation of the checked-in SVA, not
  the SVA source itself (the source is not accepted by the tools; see above).
* `clear_i` and asynchronous-clear semantics are out of scope for the new
  harnesses (tied low); the arbiter carries the original note.
* Proofs start from the harness reset state, not from an arbitrary state.
  PDR proves the safety properties for all reachable states after that reset;
  bounded BMC/cover results apply only through their stated depth.
* The negative controls are six injected bug classes (bus duplicate
  completion, boot address offset, queue drain order, queue overflow, FIFO
  invalidation comparator, load-like EX stale-WB forwarding); they are
  evidence of non-vacuity, not a mutation campaign.

## No commit

This work was produced without committing.  The pipeline task added only files
under `synth/formal/`: `besm6_pipe_fetch_fifo_fv_top.sv`,
`besm6_pipe_hazard_fv_top.sv`, the new `pipe_fifo_*`/`pipe_hazard_*` `.sby`
tasks, two negative RTL copies under `negative/`, and updates to
`synth/formal/README.md` and `synth/formal/run_formal.ps1`.
Earlier tasks in this directory added the memory-queue wrapper and its tasks.
Unrelated working-tree changes made by other tasks/agents were left untouched.
No RTL/TB/test/doc/filelist/CI file outside `synth/formal/` was modified.
