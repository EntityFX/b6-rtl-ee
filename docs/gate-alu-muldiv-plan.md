# Gate-level `a*x` / `a/x`: feasibility and sequential-block plan

Date: 29.11.2026. Scope: BESM-6 multiplicative opcodes `a*x` and `a/x` in the
explicit-NAND gate CPU. The correctness-first combinational network is now
implemented in `chips/gate_alu_muldiv_full.py` and integrated into the
composite as `alu_muldiv`; this is still not a timing or hardware-boot claim.

## 1. Decision in one paragraph

A **combinational** reference block is now implemented and tested because it
closes the opcode semantics without a Python executor: measured 31 527 NAND for
`a*x`, 71 464 for `a/x`, and 104 001 NAND / 26 001 корпусов КР1554ЛА3 / depth
4 615 for the shared opcode wrapper. Подсчёт пакетов использует КР1554ЛА3 как
функциональный 4×2И-НЕ корпус (замена K155LA3 в учёте); первичный datasheet не
подтверждён, задержки не изобретаются, `timingStatus="unknown"`. It is deliberately a correctness reference,
not the final prototype: it dominates the composite gate count. The practical
design remains a **sequential multi-cycle block** that reuses one 42-bit adder,
one shifter and a small FSM: about **2 450 NAND sections (~612 packages) plus
~190 state bits**, finishing in about **46 cycles typical, 86 worst case** with
a serial normalizer, or about **46 typical / 52 worst** with a 6-stage barrel
normalizer. Moving from the reference to the sequential block is an explicit
optimization task, not a hidden replacement.

## 2. Semantics that the block must reproduce

Word layout (48 bits):

| field | bits | meaning |
|---|---|---|
| mantissa | 0..40 | signed 41-bit two's-complement; sign at bit 40 |
| exponent | 41..47 | unsigned 7-bit, bias 64 |

A canonical mantissa lies in `-2^40 .. 2^40-1`; bit 41 is not stored and is
reconstructed by sign extension. A mantissa is *normalized* when bits 40 and 39
differ (`01` positive or `10` negative); `00` and `11` are the two denormal
ranges, including zero. This top-two-bit rule is the same one used by
`normalize_evaluate` (`i = (mantissa >> 39) & 3`, with `i == 0` and `i == 3`
requiring a left shift).

### `a*x`

The oracle path is `chips/floating.alu_multiply(acc, val, r, prev_y)`:

1. If `acc == 0` or `val == 0`: `A = 0`, `Y = prev_y & ~BITS40` (the low 40
   bits are cleared, the upper 8 bits are preserved), no overflow.
2. `y_low = low 40 bits of the signed product ma * mb`;
   `ma_high = (ma * mb) >> 40` (41-bit signed high part). This equivalence was
   checked against `ME.multiply` on 2 000 random 48-bit words with zero
   mismatches.
3. `exp = ea + eb - 64` (the oracle keeps the full Python integer; the final
   `& 0x7F` and the `0x8000`/`0x80` tests matter).
4. If the high part is denormal, shift right once and increment the exponent.
5. `normalize_evaluate`:
   * left-shift the 41-bit mantissa in 0..40 steps until its top two bits
     differ; bits shifted in come from `y_low`, and each shift decrements the
     exponent;
   * a non-zero shifted-in part kills the final round (`round_flag = False`);
   * exponent bit 15 set means underflow to the zero result;
   * rounding is enabled by `R_ROUND_DISABLE == 0`; the oracle stores
     `unrounded_mantissa` in A and only ORs the round bit into the `mantissa ==
     0` check. This quirk is faithful to `NormalizationAndRounding.cs` and must
     be reproduced, not "fixed" silently;
   * `A = ((exp & 0x7F) << 41) | (unrounded & BITS41)`,
     `Y = y_low & BITS40`;
   * `overflow = (exp & 0x80) != 0 and R_OVF_DISABLE == 0`.
6. `machine_core._float` writes `SATURATE = 0xFEFFFFFFFFFF` to A when overflow
   is reported. Saturation is therefore **outside** the multiplicative result;
   the block should export `overflow` and let the arch/commit path choose the
   saturation mux.

### `a/x`

The oracle path is `alu_divide` → `nr_div`:

1. **Divisor validity check**: `((val ^ (val << 1)) & BIT41) == 0` compares
   mantissa bits 40 and 39. This is a **denormal-divisor check**, not strictly
   a zero test. `MultiplicativeOperations.cs` throws
   `ProcessorException("Division by zero")`; the Python port instead returns
   `A = 0, Y = 0` with no overflow. The gate block must expose a
   `divisor_invalid` verdict so the target machine can trap explicitly; the
   differential test against Python compares the zero mapping, the
   differential test against C# compares the fault.
2. Special case `d.mantissa == BIT40` (`+2^40`) is unreachable for a canonical
   41-bit mantissa but is kept for bit-for-bit fidelity.
3. `n <<= 1`, `d <<= 1`; if `abs(n) >= abs(d)` then `n >>= 1, exp += 1`.
4. `exp = en - ed + 64`.
5. 41-step signed non-restoring loop (`bitmask = BIT40 >> step`):
   * stop early when `remainder == 0`;
   * if `((remainder + BIT40 - 1) & 2^64-1) < (2*BIT40 - 1)`:
     `remainder *= 2`;
   * else if `(remainder ^ divisor) >= 0`:
     `quotient += bitmask`, `remainder = remainder*2 - divisor`;
   * else: `quotient -= bitmask`, `remainder = remainder*2 + divisor`.
   `MASK64` matters: the oracle applies it only in the first comparison, so the
   gate comparator must be an unsigned 64-bit view of a signed 43-bit-ish
   remainder.
6. Shared `normalize_evaluate(quot, 0, False, r, prev_y)`.

The divisor check and the signed non-restoring step are the two places where a
"generic" multiplier/divider would diverge from the reference. They must be
implemented explicitly.

## 3. Combinational feasibility: measured cost

Method: `chips/gate_alu_muldiv.py` builds real explicit-NAND archetypes and
reports `Circuit.resources()`. The multiplier and divider are correct circuits
(exhaustive for widths 1..5 and 8, random vectors at 41 bits), so the counts
describe working logic, not dead netlists. They are **cost archetypes**, not the
BESM algorithm: signed correction, exponent arithmetic and normalization are not
in the arrays.

| block | NAND sections | quad packages | max depth |
|---|---:|---:|---:|
| unsigned 41x41 array multiplier | 33 620 | 8 405 | 410 |
| 41-stage restoring divider | 22 428 | 5 607 | 3 611 |
| 42-bit ripple adder | 378 | 95 | 88 |
| 41-bit leading-one detector | 246 | 62 | 83 |
| 82-bit x 6-stage barrel shifter | 1 968 | 492 | 13 |
| declared signed/exponent/rounding allowance | 2 500 | 625 | — |
| **combinational total** | **≈61 100** | **≈15 300** | **≈3 800** |
| current composite CPU (sum of per-circuit allocations) | 40 395 | 10 109 | 129 |

The checklist pools child packages across the composite (8 457 slots); the
10 109 figure is the sum of each circuit's own quad-NAND allocation, used here
for an apples-to-apples per-block comparison.

Consequences:

* one opcode would need ~1.5x the NAND sections and ~1.5x the per-circuit
  package allocation of the entire current CPU;
* the single-cycle critical path would be dominated by the divider array
  (3 611 gate levels before the shared glue), versus the current composite
  depth of 129 — a zero-delay prototype would turn into a clock-period
  blocker;
* a Wallace/Dadda multiplier would reduce depth but not the quadratic gate
  count, and does not address the divider.

**Verdict: combinational is technically constructible but not a practical
chip-count or timing design for this project. Do not expose it as
`build_muldiv`.**

## 4. Sequential multi-cycle design

### 4.1 Working state (DFF-owned, ~190 bits)

| register | width | role |
|---|---:|---|
| `p` | 82 | product / combined remainder-and-quotient shift register |
| `mq` | 41 | multiplier (multiply) / quotient (divide) |
| `mc` | 42 | multiplicand / divisor, left-shiftable |
| `exp` | 8 | biased/signed exponent accumulator |
| `cnt` | 6 | iteration / normalization counter |
| `state` | 3 | six FSM states |
| `sign`, `sticky`, `round_flag`, `zero_path`, `ovf`, `divisor_invalid`, `busy`, `done` | 8 | control and result flags |
| **total** | **190** | |

`A` and `Y` themselves stay owned by `arch_address`; the block drives
`w_a[48]`, `w_y[48]` and write strobes on commit. This keeps the single
register-owner rule from `AGENTS.md`. A standalone diagnostic variant may own
`md_a`/`md_y` latches for tests; that does not change the architectural owner.

### 4.2 FSM

| state | action | next |
|---|---|---|
| `IDLE` | wait `start`; capture A/B/R/Y and `op_hits` | `LOAD` |
| `LOAD` | unpack exponent/mantissa, sign, zero/denormal tests; select multiply or divide | `MUL`, `DIV`, or `COMMIT` (zero/invalid shortcut) |
| `MUL` | 41 add/shift steps; decrement `cnt` | `SIGN` when `cnt == 0` |
| `SIGN` | two's-complement `p` if product sign is negative | `NORM` |
| `DIV` | one non-restoring step; decrement `cnt`; early exit on zero remainder | `NORM` |
| `NORM` | one left or right shift step; update exponent and sticky; stop when top two bits differ | `COMMIT` |
| `COMMIT` | pack A/Y, compute overflow, pulse `done`, optionally assert `divisor_invalid` | `IDLE` |

A one-hot or binary-encoded state register is acceptable; the project's
`SliceSpec` DFF records own it. `start` is ignored while `busy`; `clear`
dominates every load.

### 4.3 Multiply flow (per cycle)

1. `LOAD`: `p = {sign-extended ma, 0}`, `mq = |mb|`, `mc = |ma|`,
   `sign = (ma < 0) xor (mb < 0)`.
2. Each `MUL` cycle:
   * if `mq[0] == 1`, add `mc` into the high half of `p` (42-bit adder);
   * shift the 82-bit `p` right one and `mq` right one;
   * `cnt -= 1`.
   The low 40 bits of the final product are already the oracle's `y_low`; the
   high 41 bits are `ma_high`.
3. `SIGN`: if `sign`, negate the 82-bit `p` (invert + increment).
4. `NORM`: if the high part is denormal, shift right once (`exp += 1`), then
   left-normalize 0..40 steps.
5. `COMMIT`: apply the rounding/zero/exponent/overflow rules from §2.

### 4.4 Divide flow (per cycle)

1. `LOAD`: check `divisor_invalid`; `p` holds the sign-extended dividend
   remainder, `mc` the shifted divisor, `mq = 0`, `cnt = 41`.
2. Preparation: `n <<= 1`, `d <<= 1`, conditional `n >>= 1, exp += 1`.
3. Each `DIV` cycle: evaluate the three-way oracle branch, update `p` and
   `mq`, shift the one-hot `bitmask`, `cnt -= 1`. Stop early on zero remainder.
4. `NORM` and `COMMIT` are shared with multiply; the divide result has
   `y = 0`.

### 4.5 Cycle budget (one iteration per clock)

| phase | multiply serial | multiply barrel | divide serial | divide barrel |
|---|---:|---:|---:|---:|
| load/unpack | 1 | 1 | 1 (+validity) | 1 |
| preparation | — | — | 1 | 1 |
| core iterations | 41 | 41 | 41 | 41 |
| sign correction | 1 | 1 | — | — |
| denormal right | 0..1 | 0..1 | — | — |
| normalization | 0..40 | 0..6 | 0..40 | 0..6 |
| commit | 2 | 2 | 2 | 2 |
| **worst** | **86** | **52** | **85** | **51** |
| **typical** | **46** | **46** | **46** | **46** |
| zero/invalid shortcut | 2 | 2 | 2 | 2 |

The 41 core iterations are an algorithmic choice matching the oracle bit
width, not a reconstructed historical cycle count. The serial-normalizer variant
is recommended because the project minimises packages; the barrel variant is
available when latency matters.

### 4.6 Gate budget (itemised estimate from measured sub-blocks)

| item | NAND |
|---|---:|
| 42-bit adder/subtractor | 378 |
| operand complement/select | 210 |
| 82-bit product shift/load mux | 328 |
| 42-bit multiplicand shift/load mux | 168 |
| serial normalizer mux (82-bit) | 328 |
| leading one/zero detector (2 x 246) | 492 |
| exponent 8-bit add/sub | 144 |
| sign/zero/round/overflow logic | 250 |
| FSM and 6-bit counter | 150 |
| **serial total** | **≈2 450 (~612 packages)** |
| barrel variant (add 1 968, remove 328) | ≈4 090 (~1 022 packages) |

This is about **6% of the composite's NAND sections** instead of 150%. It is an
estimate, not a built slice; only the adder/detector/barrel sub-counts are
measured, and the rest is declared glue.

## 5. Interface

### 5.1 Proposed standalone slice

Following the existing `SliceSpec` pattern:

```
build_muldiv_slice() -> SliceSpec
```

External inputs (driven through `pre` links):

```
io.op_mult, io.op_div      one-hot opcode hits
io.a[48]                   accumulator A
io.b[48]                   selected R/M operand word
io.r[6]                    mode register
io.y[48]                   previous Y
io.start, io.clear
```

DFF outputs / observation ports:

```
md_a[48], md_y[48]         result latches (diagnostic variant)
md_overflow                overflow verdict (caller applies SATURATE)
md_divisor_invalid         denormal/zero divisor verdict
md_busy, md_done           handshake
```

### 5.2 Integration contract with the composite

* The microsequence must hold the multiplicative opcode in a wait state while
  `md_busy = 1`; the current fixed RPK/SPOP/IZOP/RETIRE cadence cannot express
  a 46..86-cycle operation.
* On `md_done`, the commit path drives `arch_io.w_a[48]`, `arch_io.w_y[48]`
  and the A/Y load strobes, then applies `SATURATE` when `md_overflow = 1`.
* `md_divisor_invalid` must raise the gate trap (or the guest-visible
  arithmetic fault), not silently write zero. The Python oracle's zero mapping
  is a test adapter only.
* `a*x`/`a/x` also set `R` to multiplicative mode (`set_mode(R, R_MULT)`); that
  is control-plane work outside this block and must stay in the existing
  opcode-control network.

### 5.3 Combinational reference is implemented

The correctness-first combinational network is in
`chips/gate_alu_muldiv_full.py`; `chips/gate_alu_muldiv.py::build_muldiv`
delegates to it. It has no clock/busy handshake, so it is explicitly a reference
block, not the practical single-cycle prototype. The composite owns it as the
separate `alu_muldiv` block and selects it through the normal opcode-control
network.

## 6. Tests for the implemented reference

The reference block is tested by `tests/test_gate_alu_muldiv.py` (30 OK):
differential edge/random vectors against `floating.alu_multiply` /
`alu_divide`, zero and denormal operands, signed/exponent/normalization cases,
all mode bits, previous-Y behaviour, X propagation, opcode selection and
source-import audit. `tests/test_gate_extended_commands.py` additionally runs
`a*x`/`a/x` through the exported composite NetList in both Python and C#, with
A/Y/R and the state trace compared. These are command-boundary proofs, not a
10 000-vector sequential-contract proof.

The sequential block would additionally need:

1. **Differential against the oracle** (`chips/floating.alu_multiply`,
   `alu_divide`, imported only by tests): for every vector, reset, assert
   `start`, tick until `done`, compare `A`, `Y`, `overflow`, `round_on_output`
   and the number of steps. 10 000 random 48-bit operand pairs plus all
   directed/boundary vectors below, with `r` in
   `{0, R_NORM_DISABLE, R_ROUND_DISABLE, R_OVF_DISABLE, combinations}`.
2. **Directed vectors**: zero A, zero B, both zero; `±1`; `-2^40`;
   `2^40-1`; exponents 0, 1, 63, 64, 126, 127; mantissas 0, 1, `2^39`,
   `2^39±1`, `2^40-1`; normal/denormal divisor; exact and inexact quotients;
   product needing right shift, left shift, and the `i == 3` complement branch;
   result that goes to zero from mantissa and from Y; exponent underflow;
   overflow with and without `R_OVF_DISABLE`.
3. **Cycle contract**: `busy` is high exactly from `start` to `done`; no A/Y
   write strobe before `done`; `cnt` never below zero or above 41; zero/invalid
   shortcuts finish in 2 cycles; worst case within 86 (serial) / 52 (barrel).
4. **Control conflicts**: `clear` during `busy`, `start` during `busy`, both
   `op_mult` and `op_div` high, neither high, and X/Z on any control input must
   produce an explicit trap/refusal rather than a partial commit.
5. **Arithmetic-fault contract**: `divisor_invalid` is asserted for the
   denormal predicate, and the composite traps; the Python-adapter zero result
   is never presented as a successful division. Confirm against the C#
   `ProcessorException("Division by zero")` path.
6. **Gate-level structural checks**: measured NAND count and DFF count within
   the declared budget; no `floating` import in the evaluated module; the
   netlist is acyclic and every DFF D/Q has one driver.
7. **Integration**: in `gate_composite`, execute `a*x` then `a/x` then continue
   with an independent instruction; compare the full A/Y/R/memory trace and
   confirm the microsequence wait state and `R_MULT` update.
8. **C# GateSim equivalence**: replay the same vectors through the generated
   NetList and compare DFF traces to Python, as required by the project's main
   harness.

These tests prove command-boundary execution and oracle parity; they do **not**
prove the multi-cycle contract or a 10 000-vector sweep.

## 7. Blockers and open questions

1. **Reference block is too large.** `alu_muldiv` is ~105 k NAND, roughly half
   of the current composite. The sequential block is still the practical design.
2. **No sequential slice is built.** It requires a busy/done interface,
   opcode-control wait state and integration with the microsequence.
3. **Historical cycle count unknown.** 41/40 iterations follow the oracle bit
   width, not a reconstructed BESM-6 microprogram.
4. **Divisor-invalid semantics diverge.** Python returns zero; C# raises. The
   command test currently treats Python's zero mapping as an adapter; a target
   trap still needs a guest-visible fault policy.
5. **Rounding quirk.** A uses the unrounded mantissa; the round flag affects
   only the zero check and the exported flag.
6. **Overflow ownership.** Saturation lives in `machine_core._float`, not in
   the oracle result. The block exports overflow; the commit path owns
   saturation.
7. **Y preservation.** The zero path keeps Y bits 40..47 and clears 0..39; the
   normal path sets `Y = y & BITS40`.
8. **No timing/pinout/power/BOM qualification.** All counts are functional
   four-NAND allocations from explicit circuits.

## 8. Files and reproduction

Files:

* `chips/gate_alu_muldiv_full.py` — implemented explicit-NAND reference;
* `chips/gate_alu_muldiv.py` — measured archetypes, sequential budget and the
  delegating `build_muldiv` wrapper;
* `tests/test_gate_alu_muldiv.py` — differential/oracle and structural tests;
* `docs/gate-alu-muldiv-plan.md` — this note.

Reproduce (from the repository root):

```powershell
python -X utf8 -m unittest tests.test_gate_alu_muldiv -v
python -X utf8 -m unittest tests.test_gate_extended_commands.GateExtendedCommandTests.test_multiplicative_commands_match_gate_oracle -v
```

Observed: 30 module tests OK; the composite command test passes in Python and
C# for `a*x` and `a/x`. Reference cost: multiply 31 527 NAND, divide 71 464,
shared wrapper 104 001 NAND / 26 001 packages / depth 4 615. The sequential
estimate remains 2 448 NAND / 612 packages / 190 state bits.

## 9. Status

| item | status |
|---|---|
| feasibility measured with real NAND archetypes | done |
| combinational reference `a*x` / `a/x` | **implemented and tested** |
| sequential design (state, cycles, gates, interface) | specified here |
| sequential slice implementation | not done |
| `a*x` / `a/x` gate execution | command-boundary Python/C# parity done |
| verified | **no** |

This document is not evidence for OS boot or electrical qualification. It
records a working reference block and the remaining optimization/verification
work.
