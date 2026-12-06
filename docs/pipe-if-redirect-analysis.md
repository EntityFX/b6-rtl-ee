# Fetch redirect cone: `besm6_pipe_if` and the branch-decision path

Status: **analysis only** (2026-12-06). No RTL change is made by this
document. It is not synthesis, not STA, not fmax, and it does not re-run the
tang138k P&R. The heavy routed build owns the host; only Icarus-level reasoning
and the existing reports were used.

Scope: the combinational path from the core's redirect decision (`if_redirect`
/ `if_redirect_k` / `if_redirect_h`) through `sv/rtl/cpu/besm6_pipe_if.sv` to
`u_fetch_fifo` push/pop and the fetch PC update, compared with the EX
branch-decision cone, and an evaluation of the reviewer's proposed EX
repipeline. The held change under discussion is `be7b538` (registered EX branch
redirect, `ex_redirect_q`), which is **not merged** and costs **+0.213 CPI on
`assem`**.

## 1. Where the current limiter actually is

The 2026-12-06 routed full-machine attribution supplied with this task places
the **`clk_soc`** critical path in **`besm6_media` (101 path references)**. The
FPU contributes 2 references; the core-pipe fetch/redirect logic is not on that
path. In the latest completed profile-SDC P&R run (`138k-8m33-sdc`) the
`clk_soc` gate passes at 8.33 MHz; the failing domain in that run was
`clk_pix`, not the CPU.

Consequence for this analysis: **no CPU fetch/redirect change can shorten the
current full-machine critical path.** Everything below is about the CPU core's
*own* register-to-register paths and only becomes relevant if `besm6_media` (and
the pixel domain) is fixed and a routed build shows the CPU fetch cone as the
`clk_soc` limiter again.

## 2. As-built fetch/redirect control (with `be7b538` held)

Relevant RTL:

- `sv/rtl/cpu/besm6_core_pipe.sv`
  - `ex_redirect_q` / `ex_redirect_k_q` / `ex_redirect_h_q` (the held retime),
  - `int_redirect`, `if_redirect`, `if_redirect_k`, `if_redirect_h`,
  - `fifo_flush`, `fifo_pop`, `fifo_pop_eff`, `if_stall`.
- `sv/rtl/cpu/besm6_pipe_if.sv` — PC and fetch request/push.
- `sv/rtl/cpu/besm6_fetch_fifo.sv` — compaction, push/pop, flush, count.

As built, `if_redirect` is the OR of:

```
clear_i | redirect_i_ext | selfmod_redirect | dbg_abort_commit
        | int_redirect | irq_redirect
        | wb_ext_vector_redirect | wb_dbg_arm_redirect | wb_sup_ret
        | wb_intercept_take
where int_redirect = ex_ext_redirect | ex_redirect_q
```

`ex_redirect_q` is the registered EX branch decision. `ex_ext_redirect`
(across the extracode EX hold), the WB-origin redirects and `selfmod_redirect`
are still combinational into `if_redirect`. (`redirect_i_ext` above is the
core's external `redirect_i` port, distinct from the `besm6_pipe_if` port of
the same name, which the core drives with `if_redirect`.) In the SoC-facing CPU
top (`besm6_cpu_top_pipe.sv:173-177`) the external `flush_all_i`, `redirect_i`,
`redirect_k_i`, `redirect_h_i` and `ext_skip_half_i` are tied to zero, so in
the full machine the live redirect sources are the internal ones only.

`if_redirect` fans out to three fetch destinations:

1. `u_if.redirect_i` — suppresses `fetch_req_o` and selects the PC next value;
2. `fifo_flush` — `u_fetch_fifo.flush_i` (clears the queue and forces
   `push_ok = 0`);
3. `fifo_pop` — the local gated pop used only for `fifo_full_i`
   (`fifo_pop = !fifo_empty && !fifo_flush && !if_stall`).

Note the FIFO's actual `pop_i` is `fifo_pop_eff = !fifo_empty_o && !if_stall`
(flush is not in it, because the FIFO's flush branch already overrides the
compaction result).

## 3. Path map: `if_redirect` → `besm6_pipe_if` → `u_fetch_fifo`

```
                     +------------------------------------------------+
 if_redirect ------>| u_if.redirect_i                                |
 (core)             |   fetch_req_o = !flush_i & !redirect_i         |
                    |                 & !ext_skip_half_i             |
                    |                 & !fifo_full_i                 |---> fifo_push_o --> u_fetch_fifo.push_i
                    |   fifo_push_o = fetch_req_o & fetch_ready_i    |
                    |   pc_k_q/pc_h_q  D-mux  <--- redirect_k_i/h_i  |
                    +------------------------------------------------+
        |                                                              ^
        | fifo_flush                                                   | fifo_full_i
        +------------------> u_fetch_fifo.flush_i                      | = fifo_full_o & !fifo_pop
        |                                                              |
        +------------------> fifo_pop ----> fifo_full_i ---------------+
                                   ^
 if_stall = stall_if_total | pipe_hold  ---> fifo_pop_eff ---> u_fetch_fifo.pop_i
```

FIFO internals (per cycle, combinational except the registers):

```
count_q, order_q[]  (regs)
   |
   +--> full_o  = (count_q == DEPTH)          [1 compare level]
   +--> empty_o = (count_q == 0)              [1 compare level]
   +--> entry_o = empty ? 0 : entry_q[order_q[0]]   [4:1 data mux, select is a reg]
   |
   +--> next_order[] / nxt  = compact(count_q, order_q[], pop_i, inv_match[])
   |        nxt = number of surviving entries (+ push if push_ok)
   +--> free_slot           = priority_encode(~slot_used)
   +--> push_ok = push_i && (nxt < DEPTH)     [AND with a 3-bit compare]
   |
   +--> entry_q[free_slot]  : D = entry_i, CE = push_ok
   +--> count_q             : D = next_count
   +--> order_q[]           : D = next_order[]
   +--> flush_i overrides: next_count=0, next_order=0, push_ok=0
```

`inv_match[i]` is `invalidate_valid_i && (entry_q[i].addr == invalidate_addr_i)`;
in the SoC `invalidate_valid_i` is normally low, so it is a comparator that is
mostly disabled but still structurally present.

### 3.1 Structural LUT-level estimate (RTL estimate, not synthesis)

Ideal 4-input-LUT levels, ignoring routing and fan-out; this is an *ordering*
aid, not a cell count or ns. The routed report is the authority.

| Segment | From → to | Est. LUT4 levels |
|---|---|---:|
| R1 | `redirect_k_i/h_i` (the core `if_redirect_k` priority mux, 10 inputs) → `pc_k_q`/`pc_h_q` D | 3–4 (mux) |
| R2 | `if_redirect` (10-input OR tree) → `fetch_req_o` (4-input AND) | 2–3 |
| R3 | `fetch_req_o` → `fifo_push_o` (AND fetch_ready) | 1 |
| R4 | `push_i` → FIFO `push_ok` (`nxt < DEPTH`) | 1–2 |
| R5 | FIFO `nxt`/`next_order` compaction (DEPTH=4 skip/pop/invalidate loop) | 3–4 |
| R6 | `slot_used` → `free_slot` priority encode + `entry_q` write decode | 2–3 |
| R7 | `if_redirect` → `fifo_flush` (OR) → FIFO flush override mux | 2–3 |
| R8 | `if_stall` → `fifo_pop_eff` → FIFO `pop_i` → compaction (R5) | 1 + R5 |
| R8a | `ex_wb_*`/EX destination regs → hazard `stall_use`/`wb_need_stall` → `stall_if` → `pipe_hold` OR → `if_stall` | 3–4 (the hazard/forwarding cone) |
| R9 | `order_q[0]` (reg) → `entry_q[...]` 4:1 mux → `if_id`/`fifo_head` | 1–2 + wide routing |
| P1 | `count_q` (reg) → `full_o` → `fifo_full_i` → `fetch_req_o` | 2 |
| P2 | `if_stall` (hazard/mem/FPU) → `fifo_pop` → `fifo_full_i` → `fetch_req_o` | 2–3 + if_stall |

The two structurally longest chains are:

- **push chain**: `if_redirect`/`fifo_full` → `fetch_req_o` → `fifo_push_o` →
  `push_ok` → `nxt`/`free_slot` → `entry_q` CE (≈ R2+R3+R4+R5/R6 ≈ 6–9 levels
  from a registered redirect source; from `ex_wb_opcode_q` add the WB-redirect
  decode ≈ R2-ish 2–3), plus the `if_stall → fifo_pop → fifo_full_i` leg (P2)
  that feeds it;
- **drain chain**: `ex_wb_*`/EX destination regs → hazard/forwarding
  (`stall_use`, `wb_need_stall`) → `stall_if`/`pipe_hold` → `if_stall` (R8a,
  ≈ 3–4 levels) → `fifo_pop_eff` → FIFO compaction → `count_q`/`order_q` CE
  (R8+R5 ≈ 5–7) ≈ **7–11 levels**, plus the `order_q[0] → entry_o` read mux
  (R9, wide routing).

`pipe_if` itself is shallow (R2/R3 ≈ 3 levels). The depth comes from the
`if_redirect`/`if_redirect_k` priority mux and the hazard `if_stall` generation
*before* the port, and from the FIFO compaction *after* `push_i`/`pop_i`.

## 4. The EX branch-decision cone

In `besm6_core_pipe.sv` the taken/target decision is:

```
ex_branch_take  : opcode mux over  id_ex_a_q[47], id_ex_a_q[40],
                                   (id_ex_a_q == 0),          <-- 48-bit NOR
                                   (id_ex_selected_m_q == 0), <-- 15-bit NOR
                                   (id_ex_selected_m_q != 0),
                                   id_ex_r_q[4:2], id_ex_opcode_q
ex_branch_addr  : id_ex_ea_q | id_ex_c_applied_q   (mux only, no arithmetic)
        |
        +--> ex_redirect_q / ex_redirect_k_q   (flops, held `be7b538`)
        +--> ex_wb_branch_take_q / ex_wb_branch_addr_q (flops, existing)
        +--> hazard branch_i (same-cycle IF/ID + ID/EX kill)
```

Which bit is expensive:

- `OP_UZA`/`OP_U1A` with `R[4]` test one A bit (`a[40]`), `R[3]` tests the sign
  bit (`a[47]`). Both are **flop outputs** — not a compare cone.
- `R[2]` tests `A == 0`: a **48-bit all-zero reduction**, the only wide compare
  in the branch condition (≈ 3–4 LUT4 levels).
- `VZM/S36/V1M/VLM` compare `id_ex_selected_m_q` (15-bit) — ≈ 2 levels, much
  smaller.
- `UJ/VJM` are unconditional.

So the branch-decision cone is ≈ 4–6 LUT levels from `id_ex_*` flops to
`ex_redirect_q` D: 48-bit NOR (3–4) + opcode/R mux (1–2), and the target path
is `id_ex_ea_q`/`id_ex_c_applied_q` → `ex_redirect_k_q` (mux/routing only).

**After `be7b538` this cone terminates in a flop** (`ex_redirect_q`). It is no
longer chained into `if_redirect`/`if_redirect_k`/`fifo_flush`; it is a
register-to-register path of its own. Before the retime it fed the redirect mux
and the FIFO flush combinationally.

## 5. Which cone is longer now?

RTL-level answer: **the pipe_if → FIFO push/drain cone is the longer fetch
path, not the branch-decision cone.** Three independent reasons:

1. Structurally (section 3.1): the push chain is ≈ 6–9 LUT levels from a
   registered redirect source (≈ 8–12 from `ex_wb_opcode_q`), and the drain
   chain is ≈ 7–11 levels including the hazard `if_stall` generation — both
   plus wide routing; the branch-decision flop-to-flop path is ≈ 4–6 levels
   with no wide data fan-out.
2. Historical OOC endpoint: the kept 21.65 MHz and 22.77 MHz ECP5-85F results
   in `synth/ecp5/README.md` ended the critical path at
   `u_fetch_fifo.entry_q` CE / `u_fetch_fifo.count_q`, driven by the
   EX/MEM-WB hazard/forwarding and WB-redirect cones — i.e. the FIFO push/drain
   leg, not the branch compare.
3. The rejected `fetch-control` experiment (branch `18a11ae`) registered the
   *whole* redirect and added a 2-slot output queue; the critical path then
   moved to the FPU at 46.7 ns. That confirms that once the redirect is
   registered the *remaining* fetch limiter is the FIFO push/drain/read path,
   which the branch-decision change does not touch.

Caveat: this is RTL reasoning, not this week's routed netlist. The routed
`clk_soc` path is `besm6_media`, so neither cone is the full-machine limiter
today.

## 6. The reviewer's proposed EX repipeline, step by step

| Step | What it changes | Shortens the full-machine `clk_soc` path? | Shortens the CPU fetch path? | Risk |
|---|---|---|---|---|
| 1. Register the branch decision | removes EX branch cone from the IF redirect/FIFO flush | no (media) | yes — already done by `be7b538` | none beyond the held CPI cost |
| 2. Remove `branch_i` from the hazard unit | stops the same-cycle IF/ID + ID/EX kill | no | marginal: shortens branch → hazard → `if_id`/`id_ex` CE, not the FIFO push/drain | **correctness**: a wrong-path ID instruction enters EX for one cycle and can assert `ext_start` (extracode service may write memory) and a data read |
| 3. Add `flush_id_ex_o` for the registered redirect | kills ID/EX one cycle later | no | marginal | only safe together with a "redirect pending" block on EX side effects |
| 4. Flag-forwarding (`is_zero`/`sign`/`bit40`) | removes the 48-bit `A==0` from the branch condition | no | rebalances the branch-decision cone and the producer/forward cone; see §7 | adds a flag pipeline and a forwarding select; exactness depends on the publish point |

**None of the four can shorten the current full-machine path**, because that
path is inside `besm6_media`. They can only matter after media is fixed and a
routed build puts the CPU fetch cone back on the `clk_soc` critical path.

Step 2 deserves a hard warning. The current same-cycle kill is what guarantees
that a wrong-path instruction never reaches EX. If `branch_i` is removed and
the kill is deferred to the registered redirect, the wrong-path instruction
spends one cycle in EX with its combinational side-effect logic live. A
wrong-path extracode would assert `ex_ext_active` → `ext_start` and start a
service (the wrapper can write memory); a wrong-path load asserts
`ex_read_req`. Deferring the kill therefore needs an explicit
`redirect_pending` gate on `ext_start`, the data read request and the M/store
publish, which partially re-creates the very cone being removed. I would not
take step 2 without that gate and a dedicated directed test.

## 7. Flag-forwarding: exactness, cost, effect

### What is actually being removed

Only the **48-bit `A == 0`** compare used by `UZA/U1A` when `R[2] = 1`. The
`sign` (`A[47]`) and `A[40]` tests are already single flop bits; the
`VZ*/V1*/VLM` compares are 15-bit. Forwarding 48-bit `A` already happens; the
only extra bit that matters is a precomputed `a_is_zero`.

### Exactness in BESM-6 sign-magnitude

BESM-6 is 48-bit sign-magnitude / 1's complement: `-0` is all-ones and is a
**different word** from `+0`. The current RTL predicate is the exact 48-bit
all-zero check `(id_ex_a_q == 48'b0)`, so `-0` is not "zero" for `UZA/U1A`.
The forwarded `is_zero` must replicate that exact predicate; a
magnitude-zero/A[47]-agnostic flag would change `-0` behavior and must be
rejected. The lockstep tests pass today, so the C# reference agrees with the
48-bit equality (or the directed set does not yet exercise `-0`; see §9).

The flag must also be generated at the **same publish point** as A, with the
same write enable, because A has many sources:

- ALU logic result (`ex_a_next`, `wb_a_next`, `wb_alu_result`);
- memory load (`wb_operand`, only valid after the load completes — this is a
  WB source, so the flag must come from WB, like the existing non-EX-forwardable
  rule);
- FPU result (`wb_fpu_res[47:0]`, after the saturation/overflow mux);
- extracode result (`ex_wb_ext_a_q`);
- stack forms (`wb_stack_a_next`, recomputed at commit);
- intercept suppression (`intercept_suppress_ay` suppresses A publication;
  the flag must not advance either).

Reusing the existing `fwd_a_o` select (NONE/EX/WB) automatically gives the
"only forward from a producer that writes A" rule and matches the load/FPU
non-EX-forwardable cases.

### Cost

The reviewer's estimate is "~51 FF + a 3rd forwarding bit". 51 FF corresponds
to a **second 48-bit A image plus 3 flag bits**. That shadow A is not required:
A is already registered in ID/EX (`id_ex_a_q`) and EX/MEM-WB (`ex_wb_*`), and
the forwarded flag can travel beside it. The essential cost is:

- one `a_is_zero` bit per pipeline stage (ID/EX, EX/MEM-WB) and, if arch A is
  not re-derived, one registered `arch_a_is_zero` updated on retire: **~2–4 FF**;
- a 1-bit 3:1 flag mux selected by the existing `fwd_a_o`;
- the 48-bit NOR still exists, but at the producer/forward stage (ALU/FPU/load
  result → flag) instead of the branch stage.

A faithful "publish a 48-bit A image + 3 flags" version would indeed be
~51 FF, but it duplicates storage that already exists.

### Effect on the path

Yes, it removes the 48-bit compare from the branch path: the branch would use
`id_ex_a_is_zero_q` (a flop) plus `id_ex_r_q[2]`, so `UZA/U1A R[2]` becomes a
1-bit mux instead of a 48-bit NOR. But it **moves** the ≈3–4 LUT levels into the
EX/WB-result → forwarding → ID/EX-flag path. Since both are register-to-register
paths, the maximum only drops if the branch-decision path was the longer of the
two. After `be7b538` it is not: the pipe_if → FIFO push/drain cone is longer.
So flag-forwarding is a **rebalance, not a win**, until the FIFO cone is dealt
with.

### Verdict

Worth doing **only if** (a) `besm6_media` is fixed, (b) a routed build shows the
branch-decision/`ex_redirect_q` path as the `clk_soc` limiter, and (c) the FIFO
push/drain cone has already been addressed. Otherwise it is a net-zero change
with real exactness surface.

## 8. Ranked options

Ranked for the *current* project state (media is the limiter):

0. **Do nothing until media is fixed. Keep `perf/core-fetch` parked.**
   The routed `clk_soc` path is media; no CPU change can move it. This is the
   cheapest correct option and the recommendation.
1. **Fix `besm6_media` / the pixel domain first.** This is the only work that
   can move today's full-machine `clk_soc`/`clk_pix` numbers. Not part of this
   task.
2. **(Only after media is fixed, if the CPU fetch cone returns as limiter)
   Attack the FIFO push/drain/read cone.** The prior `fetch-control` output
   stage (registered 2-slot queue between the wide FIFO and IF/ID) is the known
   way to decouple `if_stall → pop` and the `entry_q` read mux from the wide
   FIFO. It was rejected on CPI (+0.489 on `assem`), so it must be re-costed as
   a fetch-only change, not a general redirect change.
3. **Register the WB-origin redirect terms** (`wb_ext_vector_redirect`,
   `wb_sup_ret`, `wb_intercept_take`, `dbg_abort_commit`, `selfmod_redirect`)
   if the routed path is `ex_wb_opcode_q → if_redirect → fetch`. This is the
   part of the redirect cone that `be7b538` deliberately left combinational.
   It costs one cycle per trap/IRQ/vector/return, so it is only for a measured
   WB-origin limiter.
4. **Flag-forwarding** for `UZA/U1A R[2]`. Last, only if the branch-decision →
   `ex_redirect_q` path is measured as the limiter. Cost ~2–6 FF (minimal) to
   ~51 FF (reviewer's shadow-A version); see §7.
5. **Reviewer's remove-`branch_i` + `flush_id_ex` step.** Do not do it as
   stated. It defers the wrong-path kill into EX and risks an extracode/service
   or data-read side effect, for a path that is not the FIFO limiter. If ever
   needed, pair it with a `redirect_pending` gate on EX side effects and a
   directed test.

## 9. Tests that would catch a mistake

Existing, already the gate for any fetch/redirect change:

- `tests/test_besm6_core_pipe_lockstep.py` — directed ISA, stack, C/ApplyC,
  store-to-fetch, branches (V/J/UJ/UZA/U1A/VZM/V1M/VLM), traps/halt,
  supervisor/vector, IRQ, E67 debug, completion/fault holds, retimed FPU
  (programs 41–49), plus negative controls. This is the first gate for any
  redirect timing change.
- `tests/test_besm6_core_pipe_isa_sweep.py` — 80/80 canonical opcodes.
- `tests/test_besm6_core_pipe_random.py` — seeded random lockstep, including
  IRQ + E67 fetch/load/store watch and data-ready jitter.
- `tests/test_besm6_cpu_top_pipe_lockstep.py` and
  `tests/test_besm6_machine_pipe.py` — SoC-boundary timing equivalence.
- `.dub` CPI: `assem` is the branch-heavy reference job (baseline
  `2,673,469` cycles / `880,206` retired; `be7b538` `2,861,161` cycles,
  `+0.213 CPI`). The opt-in `tests/test_besm6_machine_pipe_dub.py` hosted
  `.dub` gate is the long path; run one job, not 13, during bring-up.

New directed tests this analysis says are missing / should be added before
trusting a flag-forwarding or `branch_i` change:

- `UZA`/`U1A` with `A = +0` (all zero) and `A = -0` (all ones) for `R[2]`,
  `R[3]`, `R[4]` — proves `-0` is not treated as zero and that the forwarded
  flag matches the 48-bit compare.
- A branch immediately after a load (A only final in WB) and after an FPU,
  extracode or stack A publish — proves the flag is sourced from the same
  producer the forwarding select chooses, not from a stale EX image.
- A branch after a div-zero intercept (A publication suppressed) — proves the
  flag does not advance when A does not.
- Back-to-back taken branches and a taken branch immediately after an
  extracode — proves the registered redirect and the cancels still order
  correctly.
- A wrong-path extracode in ID when a taken branch resolves in EX — proves that
  removing `branch_i` (if ever tried) cannot start a service; this is the
  specific failure mode of reviewer step 2.

## 10. Recommendation

**Keep the fetch/redirect work parked. Do not resume it now.**

- The current full-machine `clk_soc` limiter is `besm6_media`, not fetch; the
  reviewer's steps cannot help that path.
- Even within the CPU, after `be7b538` the longer fetch path is the
  pipe_if → FIFO push/drain/read cone, not the branch-decision cone. Flag
  forwarding targets the shorter of the two.
- `be7b538` is functionally exact but costs +0.213 CPI on `assem`; it should
  stay unmerged as a held experiment, and the reviewer's larger repipeline
  should not be built on top of it until media is fixed and a routed build
  re-ranks the CPU paths.
- When the CPU fetch cone does become the limiter again, re-run the same
  routed attribution first, then take option 2 (FIFO push/drain) before option
  4 (flag-forwarding). Do not take option 5 (remove `branch_i`) without a
  `redirect_pending` side-effect gate.
