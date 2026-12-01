# Formal / SVA harness for `besm6_bus` and `besm6_service_arbiter`

Status: **real bounded and unbounded proofs completed** (2026-12-01) on the
checked-in RTL at HEAD `0d9899e`.  Nothing in this directory is synthesizable
RTL and no existing RTL/TB/SVA file was modified.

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

## Environment assumptions (explicit)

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

* Only `besm6_bus` and `besm6_service_arbiter` are covered.  The integrated SoC
  top, `besm6_boot_copy`, `besm6_xc_wrapper`, memory controller and DRAM timing
  are not part of this proof.
* Handshake/ownership safety only.  Data integrity, address decoding,
  protection, refresh scheduling and bus throughput are not modeled.
* No liveness: a permanently low `*_ready` is allowed.  Starvation escape is
  exercised by the randomized Icarus TB, not proven here.
* The properties are a hand translation of the checked-in SVA, not the SVA
  source itself (the source is not accepted by the tools; see above).
* `clear_i` and asynchronous-clear semantics are out of scope.
* Proofs start from the harness reset state, not from an arbitrary state.
  PDR proves the safety properties for all reachable states after that reset.
* The negative control is one injected bug class (duplicate completion); it is
  evidence of non-vacuity, not a mutation campaign.

## No commit

This work was produced without committing.  This task only added files under
`synth/formal/`.  Unrelated pre-existing working-tree changes
(`tools/dub_regression.py`, `tests/test_dub_regression_runtime_tapes.py`,
`tests/test_mixed_output_compare.py`, `tools/mixed_output_compare.py`,
`synth/complete/synthesis-attempt/`) were already present and were left
untouched.
