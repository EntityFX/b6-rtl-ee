# ECP5-85F timing estimate for `besm6_core_pipe`

Status: 2026-12-03. Toolchain: OSS CAD Suite (Yosys 0.71+140,
nextpnr-ecp5 0.11.1-134). Target: **Lattice ECP5 `LFE5U-85F`, CABGA381**
(ULX3S board class). This is **ECP5-85F FPGA** timing only: it is not an
Artix-7 XC7A35T/XC7A100T result, and it is not an ASIC result.

## Result summary

| Metric | Value |
|---|---|
| Bare `besm6_core_pipe` P&R | **fails at I/O placement**: 127 ports / 1,672 port bits, package has 205 user I/O |
| Harnessed core P&R (`besm6_core_pipe_ooc`) | **placed and routed** (0 routing warnings) |
| LUT4 sites (nextpnr pre-pack, harness) | **20,606 / 83,640 (24.6%)** = 16,882 logic + 3,724 carry |
| Packed logic tiles (`TRELLIS_COMB`) | **21,182 / 83,640 (25.3%)** |
| Flip-flops | **4,270 / 83,640 (5.1%)** (2,966 core + ≈1,304 harness) |
| DP16KD block RAM | **0 / 208 (0%)** |
| MULT18X18D DSP | **14 / 156 (9.0%)** |
| User I/O (harness) | 2 / 205 (clk, rst) |
| Target clock | 33.00 MHz (30.303 ns) |
| **Achieved fmax (post-route, seed 1)** | **7.65 MHz (130.65 ns)** |
| **WNS** | **-100.343 ns** |
| **TNS** | **≈ -46.8 µs** (estimated from nextpnr's slack histogram; see note) |
| Seed-2 repeat (same netlist) | 7.60 MHz (131.61 ns), WNS -101.302 ns, TNS ≈ -49.2 µs |
| Failing endpoints | ≈2,641 endpoints in negative-slack histogram bins (seed 1); ≈2,715 (seed 2) |
| Critical-path start | `u_core.ex_wb_opcode_q_TRELLIS_FF_Q_2.Q` @ (9,40) |
| Critical-path end | `u_core.u_fpu.result_q_TRELLIS_FF_Q_11.DI` @ (34,47) |
| Critical path composition | 194 logic elements (LUT4/CCU2), 31.10 ns logic + 0.525 ns clk-to-q + 99.02 ns routing |

Core-only mapped cells before packing (Yosys `stat`, legacy ABC): **17,017
LUT4, 1,862 CCU2C (2,966 FF, 14 MULT18X18D, 0 DP16KD)**. That is 20.3% of the
83,640 LUT4 sites, 3.5% of the FFs, 9.0% of the DSPs and 0% of the block RAMs
before nextpnr packs CCU2Cs into two carry-LUT4 sites each (hence the 20,606
packed count above). The bare-core run aborted during I/O placement, before
logic packing, so there is no separate post-pack utilisation figure for it.

The critical path is in the **FPU**: the opcode/instruction register feeds the
combinational arithmetic/normalization cone that ends at
`u_core.u_fpu.result_q` (the RTL has unrolled normalization loops and a
combinational fast path). Its logic delay alone (31.10 ns; 31.63 ns including
clk-to-q) is already longer than the 30.303 ns period of 33 MHz, so this
mapped netlist cannot meet 33 MHz even with zero interconnect delay.

### WNS/TNS note

WNS is exact: 30.303 ns required - 130.646 ns path = **-100.343 ns**, matching
nextpnr's first slack-histogram bin boundary. nextpnr 0.11.1 does **not** emit
a TNS field in its JSON report. TNS was therefore estimated by multiplying
each negative slack-histogram bin's endpoint count by its midpoint
(~2,641 failing endpoints, `*`=38 endpoints, `+`=1..37): **≈ -46.8 µs**.
Treat TNS as an estimate; WNS and the critical path are exact tool output.

## Pipelined FPU fast path (2026-12-03, branch `fpu-pipeline`)

This is a **new measurement**, added after the 7.65 MHz record above; the old
result is kept unchanged as the pre-pipeline baseline. The pipelined FPU unit
(`sv/rtl/cpu/besm6_fpu_unit.sv`, pipeline core only) splits the former one-cycle
combinational fast path into two registered stages: stage 1 reproduces the
`fpu_add`/`fpu_multiply`/exponent/sign prologue and registers the exact
`{ex, man, y, rflag}` tuple; stage 2 runs the unchanged `fpu_norm` plus
round/overflow/SAT. One outstanding operation, `result_valid_o` held until
`ack_i`, one extra fast-path cycle.

Same flow as above (legacy ABC, `--freq 33`, seed 1, block-level OOC harness):

| Metric | 2-stage fast path (kept) | 3-stage cross-check |
|---|---:|---:|
| Post-route fmax | **18.37 MHz** (54.44 ns) | 17.92 MHz (55.81 ns) |
| WNS vs 33 MHz | **−24.140 ns** | −25.506 ns |
| Critical-path start | `u_core.id_ex_a_q` | `u_core.ex_wb_opcode_q` |
| Critical-path end | `u_core.u_fetch_fifo.entry_q` | `u_core.u_fetch_fifo.entry_q` |
| Critical path | **54.44 ns** (19.67 logic + 35.24 routing) | 55.81 ns (19.20 + 36.61) |
| Critical path is FPU? | **No — fetch FIFO** | **No — fetch FIFO** |
| LUT4 / CCU2C / FF (mapped) | 13,647 / 1,523 / 4,541 | 13,625 / 1,439 / 4,821 |
| `TRELLIS_COMB` | 17,141 / 83,640 (20.5 %) | 16,927 / 83,640 (20.2 %) |
| MULT18X18D / DP16KD | 14 / 0 | 14 / 0 |

The FF count includes the ≈1,304-FF harness; the core is ≈3,237 FF in the
2-stage netlist. Even counting the harness logic, mapped LUT4 fell from the
17,017 core-only baseline to 13,647 in the harness netlist: the old fast path
instantiated the `fpu_norm` tail once per operation family, while the pipelined
version has a single stage-2 `fpu_norm` shared by ADD/MUL/EXP/CHSIGN.
The 3-stage variant was synthesized and placed only as a
cross-check: it moved the critical path off the FPU as well, but the new
limiter is the fetch-FIFO compaction/`next_q` cone, so the extra stage bought
no core fmax and was not kept (it costs an extra CPI cycle).

**33 MHz still does not close.** The FPU fast path is no longer the critical
path; the post-route limiter is now `u_core.u_fetch_fifo` (the compaction /
`next_q` mux and its invalidate/full comparisons). The measured post-route
core fmax is **18.37 MHz**, not 33 MHz.

Artifacts (outside the repository):

| Path | Contents |
|---|---|
| `%TEMP%\opencode\ecp5-fastpipe\synth_ooc_abc.log` | 2-stage harness synthesis |
| `%TEMP%\opencode\ecp5-fastpipe\core_ooc_abc.json` | 2-stage nextpnr input netlist |
| `%TEMP%\opencode\ecp5-fastpipe\pnr_33.log`, `report_33.json` | 2-stage P&R / timing |
| `%TEMP%\opencode\ecp5-fastpipe3\...` | 3-stage cross-check netlist/report |

## Fetch FIFO index-order retime (2026-12-03, branch `fpu-pipeline`)

This is the next measurement after the 18.37 MHz FPU-split result; the 7.65 MHz
and 18.37 MHz records above are kept unchanged. The 18.37 MHz critical path
was still the fetch FIFO's 65-bit compaction mux. The FIFO now keeps data words
in fixed slots and compacts only a small array of 2–3-bit slot indices
(`order_q`); `entry_o` is a 4:1/8:1 data mux selected by the registered
`order_q[0]`. Invalidation compares addresses per data slot and removes their
indices; push/pop/flush semantics are unchanged. The FIFO's `pop_i` is also no
longer gated by `flush_i` because the flush branch already overrides the
compaction result.

| Metric | Value |
|---|---:|
| Post-route fmax | **21.65 MHz** (46.18 ns) |
| WNS vs 33 MHz | **−15.880 ns** |
| Critical path | `u_core.ex_wb_opcode_q` → EX/MEM-WB hazard/forwarding → `u_core.u_fetch_fifo.count_q` / `entry_q` write-enable |
| Critical path composition | **46.18 ns** (12.51 ns logic + 33.15 ns routing), 155 elements |
| Critical path is FPU? | **No** |
| Critical path is FIFO compaction? | **No** — the limiter is the hazard/forwarding control cone feeding the FIFO push/pop/count |
| LUT4 / CCU2C / FF (mapped) | 13,265 / 1,504 / 4,545 |
| `TRELLIS_COMB` | 16,711 / 83,640 (20.0 %) |
| MULT18X18D / DP16KD | 14 / 0 |

The FF count includes the ≈1,304-FF harness; the core is ≈3,241 FF. This
retime is timing-only: it adds no cycles and does not change retired count,
state, memory or output. The FPU-split CPI table in `docs/pipeline.md` is
unchanged; `assem` cycles were rechecked for equality.

**25 MHz and 33 MHz still do not close.** The new limiter is the core's
EX/MEM-WB hazard/forwarding control cone that feeds the FIFO push/pop/count,
not the FIFO itself. A repeat with `--freq 25` on the same netlist produced the
same **21.65 MHz** result (same 46.18 ns path), so 25 MHz does not close either.
Breaking this needs a registered branch/flush/fetch-control stage (one extra
cycle per taken branch/redirect) or an added fetch stage; that is the next
step, not claimed here.

Artifacts:

| Path | Contents |
|---|---|
| `%TEMP%\opencode\ecp5-fetch3\synth_ooc_abc.log` | index-order FIFO synthesis (loop-free priority select) |
| `%TEMP%\opencode\ecp5-fetch3\core_ooc_abc.json` | nextpnr input netlist |
| `%TEMP%\opencode\ecp5-fetch3\pnr_33.log`, `report_33.json` | 2-stage FPU + index-order FIFO P&R / timing |

## Grouped slow FPU path (2026-12-03, branch `fpu-div-pack`)

This is the next measurement after the 21.65 MHz index-order-FIFO record; the
7.65, 18.37 and 21.65 MHz records above are kept unchanged. Only the
multi-cycle slow path of `besm6_fpu_unit.sv` changed: DIV runs two
non-restoring steps per clock (radix-4 with the same early `stop`/2^39
shortcut), PACK/UNPACK consume 8 bits per clock through one shared group
datapath, and COUNT/ANX use parallel popcount/leading-one logic. The fast path
and the pipeline/FIFO control are untouched.

A first attempt with 16-bit PACK/UNPACK groups measured **19.89 MHz** (seed 1)
and **20.16 MHz** (seed 2) with **+4,972 LUT4**; it was rejected. The 8-bit
shared-datapath variant below is the kept result.

| Metric | Value |
|---|---:|
| Post-route fmax (seed 1) | **22.77 MHz** (43.92 ns) |
| Post-route fmax (seed 2) | **20.71 MHz** (48.29 ns) |
| Post-route fmax (seed 3) | **22.03 MHz** (45.39 ns) |
| WNS vs 33 MHz (seed 1) | **−13.62 ns** |
| WNS vs 33 MHz (seed 2) | **−17.99 ns** |
| WNS vs 33 MHz (seed 3) | **−15.09 ns** |
| Seed range (1–3) | **20.71–22.77 MHz**; median 22.03 |
| Critical path (seed 1) | `u_core.id_ex_a_q` → ID/EX branch/EA → hazard/forwarding → `u_core.u_fetch_fifo.entry_q` CE |
| Critical path (seed 2) | `u_core.ex_wb_operand_q` → hazard/forwarding → `u_core.u_fetch_fifo.entry_q` |
| Critical path (seed 3) | `u_core.ex_wb_reg_q` → hazard/forwarding → `u_core.u_fetch_fifo.entry_q` |
| Critical path composition (seed 1) | **43.92 ns** (13.57 ns logic + 30.36 ns routing) |
| Critical path is FPU? | **No** (all three seeds end at fetch-FIFO entry) |
| LUT4 / CCU2C / FF (mapped) | 14,242 / 1,651 / 4,484 |
| `TRELLIS_COMB` | 17,986 / 83,640 (21.5 %) |
| MULT18X18D / DP16KD | 14 / 0 |

Area/timing delta vs the 21.65 MHz baseline: **+977 LUT4 (+7.4 %)**,
**+147 CCU2C (+9.8 %)**, **−61 FF**, `TRELLIS_COMB` +1,275 (+7.6 %). The added
logic is the grouped PACK/UNPACK datapath and the second non-restoring DIV
step; the post-route critical path remains the fetch/hazard cone, so slow-op
latency improved (DIV 42→22, PACK/UNPACK 50→8, COUNT/ANX 50→2 commit cycles)
without an fmax regression. The full `.dub` pipeline gate on this exact RTL is
**13/13 PASS exact** (CPI 2.9194 vs 2.9347 baseline, −0.52 %; see
`docs/pipeline.md` §5.7).

Three seeds on the same netlist give **20.71–22.77 MHz** (median 22.03), i.e.
2.71–2.98× over the 7.65 MHz baseline. The spread is **9.0 %** below seed 1;
this is still a seed sample, not a distribution. On the same seed 2 the
previous index-order result was 20.66 MHz, so the grouped slow path does not
regress the matched-seed comparison. In all three seeds the critical path ends
at `u_fetch_fifo.entry_q`, confirming the limiter is the EX hazard/forwarding
cone feeding fetch-FIFO, **not the FPU**.

Artifacts:

| Path | Contents |
|---|---|
| `%TEMP%\opencode\ecp5-divpack-g8\synth_ooc_abc.log` | 8-bit grouped slow path synthesis (legacy ABC) |
| `%TEMP%\opencode\ecp5-divpack-g8\core_ooc_abc.json` | nextpnr input netlist |
| `%TEMP%\opencode\ecp5-divpack-g8\pnr_33_seed1.log`, `report_33_seed1.json` | seed-1 P&R / timing (22.77 MHz) |
| `%TEMP%\opencode\ecp5-divpack-g8\pnr_33_seed2.log`, `report_33_seed2.json` | seed-2 P&R / timing (20.71 MHz) |
| `%TEMP%\opencode\ecp5-divpack-g8\pnr_33_seed3.log`, `report_33_seed3.json` | seed-3 P&R / timing (22.03 MHz) |
| `%TEMP%\opencode\ecp5-divpack\...` | rejected 16-bit-group experiment (19.89/20.16 MHz) |

## Why a wrapper is used

`besm6_core_pipe` is an internal block, not a pin-level FPGA top. Its 127 ports
are 1,672 bits (48-bit FPU/data buses, monitoring buses, etc.), while CABGA381
has 205 user I/O. Placing the bare core fails exactly with:

```
Info: Device utilisation:
Info:             TRELLIS_IO:    1672/    205   815%
Info: Placed 2 cells based on constraints.
ERROR: Unable to place cell 'ex_wb_w_o[6]$tr_io', no BELs remaining to
       implement cell type 'TRELLIS_IO'
```

`synth/ecp5/besm6_core_pipe_ooc.sv` is an auto-generated harness
(`synth/ecp5/gen_ooc_wrapper.ps1`) that leaves the core RTL untouched:

* only `clk`/`rst` are top-level pins, so the clock is promoted to a global net;
* all 274 non-clock core input bits are driven by a free-running 64-bit LFSR,
  so no core logic is constant-folded away;
* all 1,396 core output bits are captured in `(* keep *)` registers, so output
  cones survive synthesis.

This measures **block-internal register-to-register timing**, not board I/O
timing. The harness adds 1,460 nominal FFs (64 LFSR + 1,396 capture; 1,304
after Yosys FF merging) and no BRAM/DSP. Its placement is unconstrained except
for the clock/reset pins, so absolute fmax is placement-seed dependent (seed 2
is recorded below).

## Synthesis flow (legacy ABC, not ABC9)

This Yosys release's `synth_ecp5` uses **ABC9** inside its `map_luts` stage.
ABC9 was excluded per the task. The flow therefore runs `synth_ecp5`
up to `map_luts`, substitutes the legacy `abc -lut 4`, then resumes
`synth_ecp5` at `map_cells`. The Yosys SystemVerilog frontend also rejects
`import` (`sv/rtl/cpu/besm6_decoder.sv:59`), so the `slang` plugin is used.

Environment (both `bin` and `lib` are required on Windows; with only `bin`,
`yosys.exe` exits with 0xC0000135 / DLL not found):

```powershell
$suite = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:YOSYSHQ_ROOT = $suite
$env:PATH = "$suite\bin;$suite\lib;$env:PATH"
```

Harness synthesis (this is the netlist that was placed and routed):

```powershell
$out = "$env:TEMP\opencode\ecp5"
yosys -l "$out\synth_ooc_abc.log" -p @"
plugin -i slang
read_slang -I sv/rtl --top besm6_core_pipe_ooc synth/ecp5/besm6_core_pipe_ooc.sv sv/rtl/cpu/besm6_core_pipe.sv
synth_ecp5 -top besm6_core_pipe_ooc -run begin:map_luts
abc -lut 4
clean
synth_ecp5 -top besm6_core_pipe_ooc -run map_cells: -json $out\core_ooc_abc.json
"@
```

Core-only mapped statistics (same flow, no wrapper, no JSON):

```powershell
yosys -l "$env:TEMP\opencode\ecp5\synth_core_abc.log" -p @"
plugin -i slang
read_slang -I sv/rtl --top besm6_core_pipe sv/rtl/cpu/besm6_core_pipe.sv
synth_ecp5 -top besm6_core_pipe -run begin:map_luts
abc -lut 4
clean
synth_ecp5 -top besm6_core_pipe -run map_cells:
"@
```

## Place and route

```powershell
nextpnr-ecp5 --85k --package CABGA381 `
  --json "$env:TEMP\opencode\ecp5\core_ooc_abc.json" `
  --freq 33 --threads 8 --seed 1 `
  --report "$env:TEMP\opencode\ecp5\report_33.json" `
  --log "$env:TEMP\opencode\ecp5\pnr_33.log"
```

`--freq 33` enables timing-driven place and route; timing analysis is always
on. Do **not** pass `--timing`: nextpnr-ecp5 0.11.1 rejects it with
`unrecognised option '--timing'` (exit 125).

The 33 MHz run completes placement and routing, then exits 1 with:

```
ERROR: Max frequency for clock '$glbnet$clk$TRELLIS_IO_IN': 7.65 MHz (FAIL at 33.00 MHz)
```

The report JSON is still written. Per the task, the 77 MHz repeat was **not**
run because the 33 MHz target did not succeed.

Seed-2 repeat (same netlist, `--seed 2 --timing-allow-fail`):

```powershell
nextpnr-ecp5 --85k --package CABGA381 `
  --json "$env:TEMP\opencode\ecp5\core_ooc_abc.json" `
  --freq 33 --threads 8 --seed 2 --timing-allow-fail `
  --report "$env:TEMP\opencode\ecp5\report_33_seed2.json" `
  --log "$env:TEMP\opencode\ecp5\pnr_33_seed2.log"
```

Seed 2 placed and routed successfully with the same netlist and the same
33 MHz constraint:

* fmax **7.60 MHz** (131.61 ns), WNS **-101.302 ns**, TNS **≈ -49.2 µs**;
* critical path `u_core.ex_wb_w_q_TRELLIS_FF_Q.Q` @ (9,49) →
  `u_core.u_fpu.result_q_TRELLIS_FF_Q_7.DI` @ (50,50);
* 180 logic elements, 31.04 ns logic + 0.525 ns clk-to-q + 100.05 ns routing.

Both seeds land within 0.7% of each other (7.65 vs 7.60 MHz), so the result is
not a single-placement outlier.

The report was written despite the timing failure because seed 2 used
`--timing-allow-fail` (exit 0). Seed 1 exits 1 on the same timing failure but
still writes its report.

## Logs and artifacts

All logs are outside the repository, under `%TEMP%\opencode\ecp5`:

| File | Contents |
|---|---|
| `synth_ooc_abc.log` | harness synthesis, legacy-ABC flow, ends with JSON backend |
| `core_ooc_abc.json` | harness netlist handed to nextpnr (≈29 MB) |
| `pnr_33.log` | seed-1 place/route log, critical path, slack histogram |
| `report_33.json` | seed-1 nextpnr JSON report (fmax, utilisation, critical path) |
| `pnr_33_seed2.log`, `report_33_seed2.json` | seed-2 repeat |
| `synth_core_abc.log` | core-only Yosys cell statistics (17,017 LUT4, 2,966 FF) |
| `pnr_33_ooc.log`, `report_33_ooc.json` | exploratory `--out-of-context` run on the bare core; **not used** (predates the legacy-ABC netlist and OOC disables global clock promotion/routing) |

Build products in this directory:

| File | Purpose |
|---|---|
| `besm6_core_pipe_ooc.sv` | generated timing harness (core unchanged) |
| `gen_ooc_wrapper.ps1` | regenerates the harness from `sv/rtl/cpu/besm6_core_pipe.sv` |

## Caveats

1. **ECP5-85F only.** Do not present these numbers as XC7A35T/XC7A100T or
   ASIC timing. ECP5 has 4-input LUTs; a 6-input-LUT Xilinx flow would map the
   FPU path differently.
2. **Legacy ABC, area-oriented mapping.** ABC9 and `synth_xilinx` were excluded.
   The legacy `abc -lut 4` run has no ECP5 delay model and is not
   timing-driven, so the 194-element FPU path may be pessimistic versus a
   timing-driven commercial flow. It is still the real post-route result of
   this open-source flow.
3. **Block-level harness.** Inputs are LFSR-driven and outputs captured
   internally; there are no board I/O timing constraints. The measured fmax is
   a core-internal reg-to-reg estimate, not a board-level system fmax.
4. **Placement seed.** Only two seeds were measured; fmax can move with
   placement. Both runs are reported instead of cherry-picking.
5. **No BRAM inferred.** The pipe core keeps its state in flip-flops, so the
   0/208 DP16KD result is expected for this block, not a missing-memory bug.
