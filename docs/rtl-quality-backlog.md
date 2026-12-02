# RTL quality backlog (read-only audit)

Date: 2026-12-01; current-tree update: 2026-12-02. Scope:
`besm6_soc_complete_top` and the current RTL source set. This is a read-only
audit; no RTL, testbench, test or existing doc was changed by the audit itself.
It is **not** a mapped synthesis, STA, CDC/RDC or hardware signoff.

## Current status (2026-12-02)

The complete-top Verilator lint on the current tree is **0 warnings** after the
media width cleanup at `c577dcf` (previously 204; the 206/204 tables below are
pre-fix audit snapshots). This closes the width-warning count, not the P1/P2
design decisions or coverage: the P1/P2 sections below remain the relevant risk
list unless separately retested. No coverage closure is claimed.

## Post-audit status (2026-12-01)

The two P0 findings below were subsequently fixed in `besm6_media.sv`:

- P0-1: M[13] is now kept as a full 7-bit field (`& 7'h7F`) and invalid units
  cannot alias into 24..39; directed test `e57_assign_m13_88_alias_refused`.
- P0-2: E57 floor uses a signed `int ea`, so tiny positive values floor to zero
  instead of wrapping the exponent; directed test `e57_floor_tiny`.
- E71 now appends the C#-equivalent LF after terminal output.

A fresh complete-top lint after these fixes and the E57 integration reported
**204 warnings**, not 206. The subsequent media width cleanup at `c577dcf`
brought the current tree to **0 warnings**. The remaining P0/P1 backlog entries
below are still open unless marked otherwise; the count tables are the pre-fix
snapshot.

## 1. Exact commands run

From `C:\projects\b6-rtl-ee`:

```powershell
pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1
pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1 -Strict -NoLog
pwsh -NoProfile -File synth/complete/run_slang_check.ps1
pwsh -NoProfile -File synth/complete/run_yosys.ps1
pwsh -NoProfile -File synth/cpu/run_verilator_lint.ps1
pwsh -NoProfile -File synth/cpu/run_slang_check.ps1
pwsh -NoProfile -File synth/cpu/run_yosys.ps1
python -X utf8 -m unittest tests.test_besm6_media -v
```

Additional read-only evidence probe (temporary files outside the repo):
`%TEMP%\opencode\b6_media_probe.sv`, compiled with the unmodified
`sv/rtl/besm6_media.sv` by Icarus 12.0 (`iverilog -g2012`). This probe only
prints the masked M[13] value and the E57 floor result; it is not part of the
project build.

Logs used:

- current lint: `synth/complete/logs/verilator_lint_20261201-130113.log`
- previous 184-warning baseline: `synth/complete/logs/verilator_lint_20261201-001818.log`
- current Slang: `synth/complete/logs/slang_check_20261201-130149.log`
- current native Yosys: `synth/complete/logs/yosys_complete_20261201-130149.log`
- CPU-only Slang: `synth/cpu/logs/slang_check_20261201-131234.log`
- CPU-only lint: `synth/cpu/logs/verilator_lint_20261201-131309.log`

## 2. Historical Verilator baseline (pre-cleanup; current tree is 0)

Command: `pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1`
Top: `besm6_soc_complete_top`; `--lint-only -Wall -Wno-fatal` with the
documented waivers in `synth/complete/run_verilator_lint.ps1`.

**Historical total at this audit point: 206 warnings = 145 WIDTHEXPAND +
61 WIDTHTRUNC.** The current tree reports 0 after `c577dcf`.

This is a regression from the last recorded 184-warning baseline
(128 WIDTHEXPAND + 56 WIDTHTRUNC): **+17 WIDTHEXPAND, +5 WIDTHTRUNC**.
The entire delta is in `sv/rtl/besm6_media.sv`: 25 warnings in the baseline log,
47 now (+22). `besm6_math`, `besm6_fpu`, `besm6_print`,
`besm6_mem_controller` and `besm6_bus` are unchanged in count.

### Per-file counts

| File | Total | WIDTHEXPAND | WIDTHTRUNC |
|---|---:|---:|---:|
| `sv/rtl/besm6_math.sv` | 82 | 60 | 22 |
| `sv/rtl/besm6_media.sv` | 47 | 33 | 14 |
| `sv/rtl/besm6_fpu.sv` | 27 | 15 | 12 |
| `sv/rtl/besm6_print.sv` | 22 | 15 | 7 |
| `sv/rtl/besm6_mem_controller.sv` | 10 | 10 | 0 |
| `sv/rtl/besm6_bus.sv` | 6 | 6 | 0 |
| `sv/rtl/besm6_periph_bridge.sv` | 4 | 0 | 4 |
| `sv/rtl/besm6_core.sv` | 2 | 2 | 0 |
| `sv/rtl/besm6_irq_ctrl.sv` | 2 | 1 | 1 |
| `sv/rtl/besm6_boot_rom.sv` | 1 | 0 | 1 |
| `sv/rtl/besm6_guest_mmio.sv` | 1 | 1 | 0 |
| `sv/rtl/besm6_service_arbiter.sv` | 1 | 1 | 0 |
| `sv/rtl/besm6_supervisor.sv` | 1 | 1 | 0 |
| **Total** | **206** | **145** | **61** |

Strict mode (`-Strict -NoLog`) exits 1 with
`%Error: Exiting due to 206 warning(s)`. There are no `%Error` diagnostics from
elaboration; the only failure is the warning policy.

### Diagnostic classes

Only `WIDTHEXPAND` and `WIDTHTRUNC` are present. Explicitly checked and **not
present** in the audit log:

`LATCH`, `BLKSEQ`, `COMBDLY`, `MULTIDRIVEN`, `UNOPTFLAT`, `UNDRIVEN`,
`CASEINCOMPLETE`, `IMPLICIT`, and any `%Error`.

## 3. Structural checks (not mapped synthesis)

| Check | Result | What it proves |
|---|---|---|
| `synth/complete/run_slang_check.ps1` | **PASS**: `0 errors`, `1 warning`, `Found and reported 0 problems` | Full-top word-level Slang elaboration, hierarchy, `check -assert`, generic `stat` |
| `synth/complete/run_yosys.ps1` | **FAIL**: exit 1 at `sv/rtl/besm6_decoder.sv:59`, `syntax error, unexpected TOK_IMPORT` | Native Verilog frontend limitation; no hierarchy/check/stat for this flow |
| `synth/cpu/run_slang_check.ps1` | **PASS**: CPU-only word-level hierarchy/opt/check/stat | CPU-only structure |
| `synth/cpu/run_yosys.ps1` | **FAIL**: same `import` at `besm6_decoder.sv:59` | Native frontend limitation |
| `synth/cpu/run_verilator_lint.ps1` | 29 warnings (17 expand, 12 trunc) | CPU-only lint subset; not the complete-top gate |

At this audit snapshot, the Slang pass was **not warning-free**. The full-top
warning is still present (the current-tree Verilator count is 0):

```text
sv\rtl\besm6_media.sv:1121: Warning: asynchronous load value missing for variable
  '\u_xc.u_media.p_attach.i'
Build succeeded: 0 errors, 1 warning
...
Found and reported 0 problems.
```

The script only checks the process exit code, so its printed `PASS` does not mean
"0 warnings". The warning is the loop integer `i` inside the asynchronous-reset
`always_ff` `p_attach` (declared at line 1119, warning at 1121). Without
`BESM6_SIM_PRELOAD` the reset branch does not execute the loop that assigns `i`,
so Slang treats it as an async-loaded variable without a reset value. This is a
structural-cleanliness issue, not a proven functional bug.

**Important boundary:** none of these checks is a mapped netlist, timing,
area, CDC/RDC or silicon check. `run_slang_check.ps1` says so in its own output.
The `check -assert` result only covers word-level structural problems.

## 4. P0: correctness / false-success blockers

### P0-1. E57 ASSIGN M[13] is masked too narrowly; invalid unit values alias into 24..39

Evidence:

- RTL: `sv/rtl/besm6_media.sv:415`
  `wire [5:0] e57_m13_unit = m_at(m_flat_i, 13) & 6'h3F;`
- C# reference:
  `C:\projects\besm6.net\src\Besm6.Runtime\Extracodes\HostedStorageService.Files.cs:63`
  uses `cpu.GetM(13) & 0x7F`, then `TapeMountService.MountTape`
  (`TapeMountService.cs:51`) rejects units outside 24..55.
- Current RTL range check is 24..39 (`besm6_media.sv:1019`).

Counterexample from the read-only probe:

```text
M13_INPUT=88 M13_MASKED=24
```

C# would see unit 88, reject it and trap. The RTL masks 88 (0x58) to 24 with
`& 0x3F`, finds a valid modelled unit and can attach/mount a volume. Values
88..103 all alias to 24..39. This violates the no-false-success rule for
unsupported units.

Fix direction (not applied): use the full 7-bit field (`& 7'h7F`, or compare
`m_at(...)[6:0]`) and perform the 24..39/40..55 range decision **before**
narrowing to 6 bits. Add directed tests for M[13] = 88..103, not only 40.

### P0-2. E57 EA=0 floor truncates its exponent to 7 bits and returns a huge number instead of 0

Evidence:

- `sv/rtl/besm6_media.sv:331` declares `logic [6:0] ea;`
- `sv/rtl/besm6_media.sv:339` assigns `ea = word[47:41];`
- `sv/rtl/besm6_media.sv:349` / `352` do `ea = ea - (39 - h);` /
  `ea = ea + (h - 39);` in 7-bit width
- `sv/rtl/besm6_media.sv:354` computes `d = ea - 64;`
- `sv/rtl/besm6_media.sv:356` calls `b6_finish_floor(ea, ra, nres)`

When the true exponent after normalization is negative, the 7-bit assignment
wraps to a large positive value. The range test `d >= 40` then takes the
overflow path instead of returning zero.

Read-only probe with `A = 48'h0000004000000000` (exponent 0, mantissa bit 38
set; value is approximately 2^-66) produced:

```text
FLOOR_INPUT=0000004000000000 FLOOR_A=fe8000000000 TRAP=0 UNSUP=0
```

C# `Besm6Math.Floor` is `DoubleToBesm6(Math.Floor(d))`
(`C:\projects\besm6.net\src\Besm6.Runtime\Extracodes\Besm6Math.cs:159-163`);
for this positive value below 1.0 it returns zero. The RTL returns a large
non-zero word and reports normal completion (`TRAP=0`). The existing media test
covers only `3.75 -> 3.0` (`sv/tb/besm6_media_tb.sv:122-123,870-871`), so this
case is not covered.

Fix direction (not applied): compute `ea` in a signed 32-bit/int temporary,
perform the normalization and `d = ea - 64` checks before narrowing, and clamp
only after the `er < 0` / `er > 127` decisions. Add tests for exponent 0 with
mantissa highest bits around 38/39, and for values that must floor to 0.

## 5. P1: width/address/data-path risks

These are not all confirmed functional bugs. They are the places where a
width warning corresponds to real address/data intent and therefore needs an
explicit decision, assertion or equivalence test before calling the RTL clean.

### P1-1. `merge48` results are silently truncated into narrow CSR fields

Evidence:

- `sv/rtl/besm6_periph_bridge.sv:260-272` defines a 48-bit byte-lane merge.
- `sv/rtl/besm6_periph_bridge.sv:784` assigns the 48-bit result to 16-bit
  `uart_baud_q`.
- `sv/rtl/besm6_periph_bridge.sv:956-958` assigns to the 32-bit
  `sup_service_q[79:48]`.
- `sv/rtl/besm6_periph_bridge.sv:998-1000` assigns to a 13-bit `mmu_page_q`
  entry.

If a CSR write asserts byte lanes above the narrow field, `merge48` merges them
into bits that are then discarded. The write can pass `width_ok` and still
update nothing. This is either an intentional ABI restriction (only low lanes
are valid for these CSRs) or a silent data-loss bug; it is not documented at
these assignments.

Fix direction (not applied): decide the byte-lane contract, then either
(a) slice the merged value explicitly and assert that unsupported lanes are
zero, or (b) merge only the field lanes. Add a directed CSR test with each
byte enable for UART baud, SUP_SVC_HI and MMU_ENTRY.

### P1-2. `A := M[...]` relies on implicit zero-extension from 15 to 48 bits

Evidence:

- `sv/rtl/besm6_core.sv:863` `AS_INDEX_M: a_next = selected_m;`
- `sv/rtl/besm6_core.sv:867` `AS_M_EA: a_next = m_read[effective_addr_o[3:0]];`
- `selected_m` and `m_read[]` are 15-bit; `a_next` is 48-bit.

Zero-extension is probably the intended BESM-6 address/M-register behavior, but
the code expresses it implicitly. Verify against C# for `A := M` paths and make
the extension explicit (`{33'b0, ...}` or a sized local). If any path expects
sign extension, this is a real data-path error; the current structural checks
cannot distinguish the two.

### P1-3. Media external-address construction is range-proven but fragile

The 21-bit external media address is assembled from 32-bit integer arithmetic
and then narrowed. The ranges currently fit, but the proof is spread across
control-field checks; one missing check becomes silent address truncation.

- `sv/rtl/besm6_media.sv:177-179` — 21-bit `DISK_BASE_ADDR`,
  `PHYSIO_BASE_ADDR`, `MEDIA_WORDS` from 32-bit `int` arithmetic. Values fit
  (max `0x1DFFD8`), but constants should be sized.
- `sv/rtl/besm6_media.sv:621` — 15-bit service `c_mem_base` plus
  `{7'd0,c_para,8'b0}` (17-bit expression). Page <=31, para <=3, sum <=
  `0x7F00`, so it fits; assert it.
- `sv/rtl/besm6_media.sv:628-629` — `({7'd0,c_zone} << 10)` and sector offset
  are evaluated before the `c_zone >= DISK_ZONES` validity check. The invalid
  address is not latched, but the expression is 19/17-bit inside a 21-bit
  target. Compute only after the zone check or widen explicitly.
- `sv/rtl/besm6_media.sv:643` — `bank * DRUM_WORDS + c_tract*1024 + ...`
  (32-bit int) into 21-bit `c_media_base`; max drum address is below 2^21.
- `sv/rtl/besm6_media.sv:673` — disk base + slot*294912 + zone*1024 into
  21 bits; slot<3 and zone<288 are checked before the assignment.
- `sv/rtl/besm6_media.sv:727`, `734`, `755` — 15-bit service addresses assembled
  with 48/15-bit masks. The low-15-bit wrap is intended, but should be an
  explicit `[14:0]` slice.

Fix direction (not applied): size localparams and address temporaries explicitly
(21/15 bits), move address formation after range checks, and add assertions:
`c_zone < DISK_ZONES`, `c_disk_slot < DISK_SLOTS`, `c_disk_idx < 16`,
`e70_cur_addr < MEDIA_WORDS`, `mem_base + index` wrap is intentional.

### P1-4. Hosted math contains large variable-width dividers/modulos

Not a Verilator warning, but a real mapped-synthesis/area/timing risk:

- `sv/rtl/besm6_math.sv:319` and `:884` — 82-bit variable divisor
  `num / {41'd0, rb}` and `num % {41'd0, rb}`.
- `sv/rtl/besm6_math.sv:1219-1220` — 192-bit `v / den` and `v % den`.

The word-level Slang/Yosys checks accept these, but a mapped flow may produce a
very large combinational divider. Decide whether hosted math is in the
synthesizable release scope; if yes, pipeline or replace with a bounded
restoring divider, then re-check area/timing. This is separate from lint.

## 6. P2: style/noise and mechanical cleanup

These are real warnings but currently look benign or are dead/defensive code.
They should be cleaned or explicitly waived only after the P0/P1 items.

- `sv/rtl/besm6_media.sv:1119-1121` — Slang async-load warning for loop variable
  `i` inside `p_attach`. Use `for (int i = ...)` in each loop or declare/initialize
  the loop variable outside the clocked process.
- `sv/rtl/besm6_print.sv:97` — `localparam logic [3:0] LINEW = 128;` truncates
  128 to 0. The parameter is currently unused; remove it or widen it. If it is
  used later as a buffer bound, this is a latent bug.
- `sv/rtl/besm6_mem_controller.sv:109,116-119,125,200` — `head + count` and
  `% QUEUE_DEPTH` are 32-bit int expressions; `QUEUE_DEPTH=8`, so the values fit.
  Use explicit 4-bit arithmetic/indices.
- `sv/rtl/besm6_bus.sv:136-150` — 8-bit `*_age` compared with int
  `STARVE_LIMIT=8`; zero-extension is safe. Use a sized constant.
- `sv/rtl/besm6_guest_mmio.sv:121` and
  `sv/rtl/besm6_service_arbiter.sv:176` — same 8-bit age vs int limit.
- `sv/rtl/besm6_supervisor.sv:233` — 2-bit `fault_index_i` vs 3-bit
  `fault_count_q` (0..4). Current zero-extension is correct; write
  `{1'b0,fault_index_i} < fault_count_q` explicitly.
- `sv/rtl/besm6_irq_ctrl.sv:71,114` and
  `sv/rtl/besm6_periph_bridge.sv:375` — integer loop index assigned to a 3-bit
  selector. Loops are 0..7, so safe; slice explicitly.
- `sv/rtl/besm6_boot_rom.sv:78` — `LAST_INDEX = COPY_WORDS - 1` into 5 bits;
  `COPY_WORDS=21`, so safe.
- `sv/rtl/besm6_media.sv:278,287,327,506,524,682,692-693,1059,1069` — 6/15/41/48
  bit expression style. `m_at` returns 48 bits but E71 uses the low 15; make the
  slice explicit. `e71_char` is the low byte of a 48-bit AND; use an 8-bit local.
- `sv/rtl/besm6_math.sv` truncation groups:
  `:164,898` (isqrt82 `rem << 2`), `:236,247,265,276,818,825,852,859`
  (normalizing shifts), `:970` (192-to-48 pack), `:1031,1062` (`rem >>> 68`),
  `:1307,1320,1337` (`% 10` into 4 bits), `:1350-1352` (decimal digit add),
  `:1708,1896` (byte extraction), `:1849` (64-to-48 negate).
  The shift truncations rely on normalization invariants (`h` is the highest set
  bit and the result fits 41 bits); add assertions or explicit slices rather
  than leaving the proof implicit.
- `sv/rtl/besm6_fpu.sv:117-151,295-311,429,443` — 48-bit mantissas in 64-bit
  shift/mask expressions. The final `& M48` makes the low 48 bits intentional;
  size the temporaries explicitly.
- `sv/rtl/besm6_print.sv:205,315,327,698,972-974` and the arithmetic expansion
  warnings at `:284,304,307,314,929,948,966,1052` — byte extraction, decimal
  digits and index arithmetic; all currently guarded or range-limited.

## 7. What is already clean

- No `LATCH`, `BLKSEQ`, `COMBDLY`, `MULTIDRIVEN`, `UNOPTFLAT`, `UNDRIVEN`,
  `CASEINCOMPLETE` or `IMPLICIT` in the complete-top lint log.
- No `%Error` from Verilator elaboration.
- Slang `check -assert` reports `0 problems`; CPU-only Slang also passes.
- No synthesizable RTL `initial`, `$display`, `$readmem`, file I/O, delay or
  assertion constructs in the RTL source set. The only `initial`/`$value$plusargs`
  block is in `besm6_media.sv:422-462`, behind `BESM6_SIM_PRELOAD`, and the
  complete-top `.f` does not define that macro.
- The media attachment state has a single process owner (`p_attach`); the
  previous `MULTIDRIVEN` class is absent.
- The fetch/data ROM views and the bus/queue structures show no
  `UNOPTFLAT`/combinational-loop warnings.
- All media FSM state registers in the main `always_ff` (`besm6_media.sv:786`)
  have explicit reset values; the only Slang warning is the loop integer, not a
  data/state register.
- `tests.test_besm6_media` still passes (`1 test OK`), including the directed
  E57/E70/E71 fixture. The probe above shows two cases that fixture does not
  cover.
- Testbench files are not in `synth/complete/besm6_complete.f`; the 206 count is
  RTL-only. Any testbench lint result would be a separate baseline.

## 8. Phased cleanup gate

### P0 — correctness/synthesis blockers (must close first)

Items: P0-1 M[13] alias, P0-2 E57 floor exponent wrap.

Exit criteria:

- Directed media tests cover M[13] 88..103 (trap, no mount) and floor inputs
  with exponent 0 / high mantissa bits (zero result, no false done).
- RTL lint count does not increase; Slang remains 0 errors / 0 structural
  problems.
- Re-run BEMSH and the current `NUMBER=10` differential; compare state, memory
  and output with C#.
- No claim of mapped synthesis from these checks.

### P1 — width/address/data risks

Items: P1-1 `merge48` field truncation, P1-2 explicit M zero-extension,
P1-3 media address sizing/assertions, P1-4 divider/area decision.

Exit criteria:

- Every address temporary has an explicit width and a range assertion.
- CSR byte-lane behavior is documented and tested for narrow fields.
- `A := M` behavior has a directed C# comparison.
- At minimum, all complete-top `WIDTHTRUNC` warnings in address/data paths are
  either removed or covered by a justified waiver; lint count trend recorded.

### P2 — style/noise and waiver debt

Items: Slang loop variable, `LINEW`, age comparisons, queue/index casts, math/
fpu/print truncation style.

Exit criteria:

- `run_verilator_lint.ps1` either reaches an agreed warning budget or
  `-Strict` passes with a short, reviewed waiver list. The current tree reaches
  **0 warnings** (`c577dcf`); keep this as a regression gate.
- `run_slang_check.ps1` reports 0 errors, 0 problems and either 0 warnings or a
  documented waiver for the known `p_attach.i` async-load warning; re-run on
  the current tree rather than inferring from the audit snapshot.
- Waivers are documented by class and reason; no blanket `-Wno-WIDTH`.

### Verification after every batch

1. `run_verilator_lint.ps1` — record total and per-class counts.
2. `run_slang_check.ps1` — require 0 errors and `0 problems`; record warnings
   (full-top currently has 1 known `p_attach.i` async-load warning).
3. `run_yosys.ps1` — record the native-frontend `import` limitation if it is
   still present; do not call it mapped synthesis.
4. `python -X utf8 -m unittest discover -s tests` — full regression.
5. BEMSH fixture and `NUMBER=10` differential; compare registers, 32768 words
   and output.
6. Only after a separate target/library decision: mapped synthesis + STA.

## 9. Effort estimate (wide ranges, not a schedule)

| Work | Estimate |
|---|---:|
| P0 fixes + directed tests + BEMSH/NUMBER=10 rerun | 1–3 person-days |
| P1 address/data/CSR decisions and assertions | 2–6 person-days |
| P2 mechanical cleanup or reviewed waivers | 3–8 person-days |
| Verification overhead across the batches | 1–3 person-days |
| **Lint/width closure subtotal** | **6–15 person-days** |
| Mapped synthesis + first STA (separate, target/library dependent) | +15–45 person-days |

The P2 range is wide because a waiver-based closure can be much faster than
removing every warning. The subtotal excludes any new functional media scope,
native MONSYS OS boot and board work. It is not a calendar estimate.

## 10. Documentation drift (resolved in the 2026-12-02 sync)

The drift listed in the original audit is now resolved in the status documents:
the current-tree Verilator count is **0** (`c577dcf`); older 180/184/204/206
figures are retained only as labelled historical snapshots. `README.md`,
`AGENTS.md`, `docs/effort-forecast.md` and `synth/complete/README.md` were
updated accordingly. Test totals are likewise marked historical where they were
measured with local `reports/`; no new total is invented. The original audit
log/count tables remain pre-fix evidence.
