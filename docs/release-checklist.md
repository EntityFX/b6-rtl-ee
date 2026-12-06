# R0 acceptance checklist

**Date: 2026-12-06.** This is the single R0 acceptance document. It records
what was actually run, where the artifacts are, and what is still not checked.
It links to the canonical layer documents instead of copying their status
tables: [`verification.md`](verification.md), [`performance.md`](performance.md),
[`boards.md`](boards.md), [`monsys.md`](monsys.md),
[`menu-boot-proof.md`](menu-boot-proof.md), [`timing-gate.md`](timing-gate.md)
and [`cdc-register.md`](cdc-register.md).

> **Bottom line: R0 is not accepted.** No hardware was run. A routed
> measurement-top `.fs` at 8.333 MHz exists, but its pixel domain is below
> 25 MHz and the run used the `--freq` fallback rather than the per-domain SDC. The end-to-end
> menu -> real `.dub` job -> RTL machine path is proven through the loader and
> 70,747 retired instructions, but the **math-off** build then traps at `*50`
> (hosted math), because the MONSYS job path uses it. The math-on end-to-end
> run is the R1-MATH baseline and is recorded in §4.6.2; it does not make R0 a
> math-off release. Everything else in this table is a tool-level or
> simulation result, not a board or silicon result.

## 1. Release definitions

| Release | Scope | What it must not claim |
|---|---|---|
| **R0** | First public menu -> selected SD/FAT `.JOB` -> RTL machine run: 8.333 MHz SoC / 25.000 MHz pixel, math off, at least three jobs, cold boot, guest I/O, SD write-back, soak, packed `.fs`. | Full functionality with math off; 20/33 MHz; PLL; native OS boot; hardware acceptance until a board run exists. |
| **R1-MATH** | Full hosted math (`*50..*56`) on the same machine, at the frequencies the final timing closure supports. | That math-off R0 evidence proves math functionality. Math synthesis/area is a separate gate. |
| **R1-FAST** | Explicitly faster profile with hosted math tied off (`BESM6_NO_HOSTED_MATH`), currently 8.333 MHz SoC. | Full BESM-6 functionality, 20/33 MHz, or that "faster with math off" is the full release. |

R0 is the only release this document gates. R1-MATH and R1-FAST are separate
releases with separate evidence; a green R0 must never be presented as a green
R1-MATH.

## 2. Status vocabulary

| Status | Meaning in this document |
|---|---|
| **PASS** | The stated check ran and met its threshold **in the stated scope** (simulation, tool-level, or measured artifact). It is not a hardware claim unless the evidence row says hardware. |
| **FAIL** | The stated check ran and missed its threshold. The failure is not waived because another domain passed. |
| **NOT CHECKED** | The check did not run, the required artifact is absent, or the supported flow cannot measure it. It is not PASS. |

Hardware, board, bitstream-load, monitor, real SD card, power-on and soak claims
are **never** inferred from simulation or from a `.fs` file.

### 2.1 Evidence provenance

| Item | Value |
|---|---|
| Base master | `b8ae98f2b455d67fb8a6f920ac269e6967237249` |
| End-to-end harness commit | `752dc56c585d5c4407f6617104eee4914d0d48d9` |
| Blocker/trace harness commit | `17c30c8` (this branch) |
| Per-domain timing/CDC docs | `c34cbb12e34652928e53dad68fa85575d1eeda69` |
| Routed 8.33 artifact commit | `037250b` on `fix/138k-pnr` (not merged here) |
| ASSEM card SHA-256 | `0036c86b1750bdfc2025ed24c23b314137481e6d3abfe07df0fec2e35affdfbe` |
| ASSEM job drum SHA-256 | `b82d5ad24f997c703c637d2e5d1e72d4f136d54dda2e9655a5406d8a6db4ab89` |
| MONSYS disk SHA-256 | `e26a2036011bc33a2671b052ea63eaa60b6f577235cfe7080837978d1df1118b` |

## 3. R0 gate table

| Gate | Requirement | Status | Evidence |
|---|---|---|---|
| **R0.1** | Clean/dirty provenance, SHA, params/defines/seed/threads, chipdb/packer versions, input JSON SHA; `.fs` byte-identical over two builds. | **NOT CHECKED** | One routed `.fs` with a full manifest; no second build. See §4.1. |
| **R0.2** | Three independent `create_clock` domains (50 MHz / 8.333 MHz / 25.000 MHz), automatic binding, per-domain WNS >= 0, intra/inter separated, hold explicit. | **FAIL** | Constraints and binding **PASS**. Routed no-SDC: `clk_soc` **8.603 MHz / 8.333** → **PASS**, ~3.2 % margin; `clk_pix` **19.206 MHz** → **FAIL vs 25 MHz**; `clk_50m` 471 MHz but **unconstrained / NOT CHECKED**. Constrained SDC run **in progress / NOT CHECKED**; hold **FAIL**. See §4.2 and [`timing-gate.md`](timing-gate.md). |
| **R0.3** | CDC register, synchronizer chains, reset release, bundled-data payload setup, explicit list of what STA does not check; zero unexplained unconstrained paths in the supported STA scope. | **NOT CHECKED** | Register and directed CDC stress PASS; no routed per-domain STA/CDC run. See §4.3 and [`cdc-register.md`](cdc-register.md). |
| **R0.4** | Power -> menu -> select job -> automatic run of the selected job (selection itself manual). | **NOT CHECKED** | Simulation reaches menu, selection, loader handover and 70,747 retired instructions; the math-off build then traps at `*50`. No power-on or board run. See §4.4. |
| **R0.5** | At least 3 verified jobs compatible with math-off. | **FAIL** | 0/3. `assem.dub` is proven math-off-incompatible: it traps at `*50` after 70,747 retired. The other two jobs were not run. The hosted 13/13 regression is default-service, not math-off and not this path. See §4.5. |
| **R0.6** | Guest I/O: reads input, prints with no lost characters. | **FAIL (math-off)** | The math-off run produced 0 `*64` characters because it trapped at `*50`; no STOP. The math-on end-to-end result is in §4.6.2 and belongs to the R1-MATH baseline, not R0. See §4.6. |
| **R0.7** | SD write-back: correct flush, repeated cycles, no data loss. | **NOT CHECKED** | Loader simulation passes one post-handover write/flush/read cycle; repeated-cycle and hardware write-back are not tested. See §4.7. |
| **R0.8** | Soak: at least 1 h cyclic load, no hang, error counters zero. | **NOT CHECKED** | Not run. See §4.8 for the plan. |
| **R0.9** | `.fs` produced, clock/RAM primitive compatibility verified; route completion alone is not enough. | **PASS (measurement artifact)** | Routed `.fs` and `gowin_pack` artifact exist for the measurement top; 222/340 BSRAM, 0 DSP, BUFG 1/1, portable clock dividers. The board-top `.fs` (real Dock CST/VGA pins) and any load are NOT CHECKED. See §4.9. |
| **R0.10** | Explicit disabled list: hosted math, 20/33 MHz, PLL profile, anything else. | **PASS** | The list is §5. |

## 4. Evidence by gate

### 4.1 R0.1 provenance and reproducibility

The routed artifact was produced by the 8.33 MHz measurement flow on the
`fix/138k-pnr` line. The manifest is the complete provenance record:

| Item | Value |
|---|---|
| Git HEAD at manifest write | `037250b` |
| RTL/merge basis | `1cf8a58` + `8e0215f` |
| `setundef -zero` fold-in | `e1b0cfe` |
| Manifest | `C:\projects\b6-rtl-ee-138k-pnr\fpga\tang138k\logs\138k-8m33-x0\pnr-20261206-152206\manifest.md` |
| `.fs` | `...\besm6_tang138k_full_meas_8m33_x0-b0.5-s1.fs`, 41,746,156 bytes |
| `.fs` SHA-256 | `f37118bf176530499080772930c881585e6db25a3956ef51598474074967fc88` |
| Routed JSON SHA-256 | `c7659ba24590a2241ec7b0b5dff529e3c2870da43156f8e61372db1894ebfc22` |
| Report JSON SHA-256 | `20d53b909de56bd812a8b997d2822260680ba467ec0a2c6c11a85dd0c9cc2dbd` |
| P&R log SHA-256 | `1b6f1f741f4c42d71a2d90851c977ceaa1e68ef086c02ef5b712e3f292dbdd3b` |
| Netlist SHA-256 | `239850ea5a8dac7e8f01f720fe837831b69700883841bbbb5a8e3a6510cec301` |
| Pre-zeroed synth JSON SHA-256 | `5491c8f23e9c60dab2f747ca0ba3da3a6dda89b216d87bfd0f52e132f83d025d` |
| CST SHA-256 | `55d7c23c9fc328a0b1f28d7b8a691b87b996fafe65e2317c436c63267aa7c5f` |
| Synth recipe SHA-256 | `096de9040a61251757621f79d08dfc46c621a23e9babec1f93ebff5a476144d0` |
| Filelist SHA-256 | `6c01e368e548dd66475f764f9884f062d8546aa26eefdb89f3e3a54fe5f1b7d7` |
| Clock RTL SHA-256 | `47c88909148662436c46690ae227670a136aa17dcee4f2322e95647cafb678be` |

Parameters/defines recorded by the manifest: `CLK_HZ=8_333_333`,
`SOC_CLK_DIV=6`, `UART_BAUD=115200`, `PLL_IMPL=0`, `MEM_PROFILE=1` (64K),
`SD_MENU=1`, `DRUM_ON_SD=1`, `PIPE_CORE=1`, `VIDEO_ENABLE=1`,
`VIDEO_COMPACT=0`, `VIDEO_WIDE128=1`, `HDMI_PHY_IMPL=0`, `MEDIA_PRESENT=1`,
`MEDIA_WRITABLE=1`, `MEDIA_SD_BASE_SECTOR=24576`,
`BESM6_NO_HOSTED_MATH=1`; `BESM6_GOWIN_CLKDIV2` not defined. Placer: heap,
beta 0.5, seed 1, `--placer-heap-no-ctrl-set`,
`--placer-heap-cell-placement-timeout 0`, threads 8. Tools: OSS CAD Suite
`20261130`, Yosys `0.71+140` (git `0aea618d4`), nextpnr-himbaechel
`20261130` build, chipdb `chipdb-GW5AST-138C.bin`, `gowin_pack` for
GW5AST-138C.

**Why the gate is NOT CHECKED:** the strict criterion is a byte-identical
`.fs` from two independent builds. Only one routed `.fs` exists at this
writing. The single artifact and its provenance are recorded, but the
two-build comparison has not been done. A second build must use the same
netlist and manifest and compare the `.fs` SHA-256; a mismatch is an open
deviation, not a PASS. The manifest also does not embed a clean/dirty diff;
the evidence worktree was observed clean at HEAD `037250b`, but that
observation is not part of the artifact.

The host job/card path itself is deterministic: rebuilding the ASSEM card
twice produces the same card SHA-256 (`0036c86b...`) and the same 40-word job
image (`b82d5ad2...`), covered by
`tests/test_besm6_menu_job_run.py`. That is input reproducibility, not the
`.fs` criterion. This manifest is for the pre-optimization netlist; the merged
fanout/page-RAM RTL needs a new manifest and `.fs` before R0.1 can be
re-opened.

### 4.2 R0.2 per-domain timing

The three independent constraints are in
`fpga/tang138k/tang138k_8m33.sdc` (SHA-256
`6ae437204fff41facf3ec27798fbb634772d3fc3f60d6a94f156c8fa9eea828e`):

```text
create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]
create_clock -name clk_pix -period 40.000 [get_pins {dut.dut.u_clock.g_stub.pix_clk_q_DFF_Q/Q}]
create_clock -name clk_soc -period 120.000 [get_pins {dut.dut.u_clock.g_stub.g_soc_div.soc_clk_q_DFF_Q/Q}]
```

**Automatic binding:** PASS. The exact synthesized JSON was checked before
P&R:

```powershell
python tools/check_sdc_pins.py `
  --json C:\projects\b6-rtl-ee-138k-pnr\fpga\tang138k\logs\138k-8m33\besm6_tang138k_full_meas_8m33.json `
  --sdc fpga/tang138k/tang138k_8m33.sdc
```

Result: all three `create_clock` targets bound (`clk_50m_i`, `pix_clk_q/Q`,
`soc_clk_q/Q`). A missing/renamed target exits non-zero and refuses the
`--freq` fallback.

**Routed no-SDC report (corrected numbers):** the available routed artifact
is explicitly a `-NoSdc` run with a single global `--freq 8.333` constraint
(manifest §"No-SDC routed timing"). It does not apply the per-domain SDC. The
corrected achieved numbers are:

| Domain | Required period | Applied constraint (no-SDC run) | Routed fmax | Slack | Verdict |
|---|---:|---:|---:|---:|---|
| `clk_soc` | 120.000 ns (8.333 MHz) | 120.005 ns (8.333 MHz) | **8.603 MHz** | **+3.762 ns** | **PASS**, ~3.2 % above 8.333 MHz |
| `clk_pix` | 40.000 ns (25.000 MHz) | 120.005 ns (8.333 MHz) | **19.206 MHz** | -12.06 ns vs 25 MHz | **FAIL vs 25 MHz** |
| `clk_50m` | 20.000 ns (50 MHz) | 120.005 ns (8.333 MHz) | 471.254 MHz | — | **unconstrained / NOT CHECKED** |

`clk_soc` is the only domain the no-SDC run actually constrained at its
profile period; it passes with about 3 % margin. `clk_pix` was compared
against the global 8.333 MHz period, not 40 ns; its achieved 19.206 MHz is
still below the 25 MHz requirement, so the pixel gate is **FAIL** regardless
of the `PASS at 8.33` line in the log. `clk_50m` was not constrained at 20 ns;
its 471 MHz is informational only and the domain is **NOT CHECKED**.

The pre-route estimate for the same attempt was 21.58 MHz on `clk_pix`
(10.01 MHz `clk_soc`, 639.80 MHz `clk_50m`); both pre-route and routed pixel
numbers are below 25 MHz. The **constrained per-domain SDC run is still in
progress**; its per-domain WNS is **NOT CHECKED until it lands**. The same
gate tool with both `--report` and `--log` reports the three domains as
ambiguous because the log adds a second clock object and exits 1; the
report-only table above is used for the achieved fmax, and the log is used
only for the constraint caveat. Hold: the routed report/log has 10 hold/min
warnings with negative `clk_soc` slack; this is recorded as **FAIL (reported
negative hold slack, not a full hold signoff)**, with the flow caveats in
[`timing-gate.md`](timing-gate.md). Intra-domain fmax and inter-domain max
delays are printed separately by the gate tool; that separation is **PASS**.

Therefore R0.2 is **FAIL**: the 25.000 MHz pixel domain is not met.
`clk_50m` and the full constrained run remain NOT CHECKED.

### 4.3 R0.3 CDC gate

The crossing register is [`cdc-register.md`](cdc-register.md): 11 crossings
(board reset, pixel reset, SoC-to-pixel status bundle, character stream,
word/snapshot stream, UART RX, PS/2, keys, SD MISO, RTC, pins), each with its
protection and validation. The register and the directed stress evidence in
[`verification.md`](verification.md) §3 cover the synchronizer chains, reset
assert/release, bundled-data payload hold and the `tb_besm6_cdc_stress`
results.

What the supported STA flow does **not** check is listed in
[`cdc-register.md`](cdc-register.md) §3: divided-clock phase, inter-domain
setup/hold, the bundled-data window, metastability/MTBF, async reset recovery,
I/O budgets and hold without a hold-capable report. The gate phrase is
"zero unexplained unconstrained paths in the supported STA scope", not a bare
"zero unconstrained paths".

**Status: NOT CHECKED.** The register and stress evidence are present, but no
routed per-domain STA/CDC run with the SDC has been completed, so the
unconstrained-path gate cannot be closed.

### 4.4 R0.4 cold boot from SD

The simulation path is:

1. behavioural SPI SD card with the FAT16 card built from a real `.dub`;
2. `besm6_tang_sd_menu` initialises the card, scans the FAT root and prints the
   menu;
3. the bench presses F1 and Enter (manual selection);
4. the selected `*.JOB` is streamed into media drum 1, flushed and handed to
   `besm6_media_sd_store`;
5. `besm6_soc_monsys_top` is released, starts from zero SRAM through the
   internal ROM copy, boots the hosted MONSYS path and reads the job from
   drum 1.

The menu-selection and loader half passes: `MENU_JOB_SCAN jobs=1`,
`MENU_JOB_DONE state=5 owner=2`, `MENU_JOB_CARD words=40`, transcript
`MENU 1 / SEL 1 / LOAD / DONE`. The separate five-case menu proof
(`python tools/prove_menu_boot.py all`) passes 5/5: three positive function-key
selections plus the missing-job and bad-selection negative cases
(`%TEMP%\opencode\r0-menu-boot-proof\proof.json`). The machine half reaches
70,747 retired instructions with `privileged_i=0`, then the math-off build
traps at `*50` (see §4.5/§4.6). The math-on run is the R1-MATH baseline.

**Status: NOT CHECKED.** The logical path is simulated through the loader and
70,747 retired instructions, but there is no power-on event, no real SD card
and no board. The math-off trap is an open release blocker.

### 4.5 R0.5 at least three math-off jobs

**FAIL (0/3).** The only job run through the SD/FAT/menu path with
`-DBESM6_NO_HOSTED_MATH` is `examples/assem.dub`. With `privileged_i=0` it
reaches 70,747 retired instructions and then traps at canonical `op=40`
(`*50`, hosted math), which the math-off build deliberately ties off. The
guest trap vector then reaches a HALT at `K=0o1526`. This is a direct proof
that at least one real job is **not** compatible with math-off; the MONSYS job
path itself uses the hosted math service.

The hosted 13/13 `.dub` regression is a different configuration: it uses the
default services and the C#-fixture/hosted harness, not the math-off menu
path. It cannot be counted as an R0.5 PASS.

The other two candidate jobs (`examples/algol.dub`, `examples/forex.dub`,
`examples/fortran.dub`) were not run. The release cannot claim 3/3; the tested
job is a counterexample, not a missing measurement.

**Status: FAIL.** The math-off release does not meet R0.5 for the only job
actually exercised. The math-on end-to-end run is the R1-MATH baseline (§4.6),
not a substitute for this gate.

### 4.6 R0.6 guest I/O and end-to-end job

Job and image evidence:

| Item | Value |
|---|---|
| Job | `examples/assem.dub` |
| Job SHA-256 | `966c4b4d727fb1c04c41458a13f5db9bda5ae6b174143ff56b4f54411044bae6` |
| Host card builder | `tools/dub_loader_image.py build --dub examples/assem.dub --tapes tapes --layout menu ...` |
| Test card | 1,024 sectors, drum-1 page (sectors 640..651) zeroed |
| Card SHA-256 | `0036c86b1750bdfc2025ed24c23b314137481e6d3abfe07df0fec2e35affdfbe` |
| Job drum words | 40 |
| Job drum BE6 SHA-256 | `b82d5ad24f997c703c637d2e5d1e72d4f136d54dda2e9655a5406d8a6db4ab89` |
| MONSYS disk SHA-256 | `e26a2036011bc33a2671b052ea63eaa60b6f577235cfe7080837978d1df1118b` |
| C# reference | `%TEMP%\opencode\r0-assem-ref\reference.json`, SHA-256 `ebf7773e57b73f282b2ad3dd91ddaa18daafcc9d53876e764bdd1edb55901459` |
| C# output | 1,302 characters, SHA-256 `a24d3a1662f67888117f657e40fc5d56eaa72d102fefc599a7b5e95afd69a0e8` |
| Expected visible text | `HELLO, WORLD!` (the C# full stream is the MONSYS banner + listing + this line) |
| C# STOP | `stopped=true`, 880,205 instructions, K=514 |

The 40-word `job-drum1.be6` is byte-identical to the first 40 words of the C#
`media-drum-1.bin`; the host COSY/KOI-7 encoding is not a replacement fixture.

**RTL results:**

| Run | Compile | Trace | Result |
|---|---|---|---|
| A | `-DBESM6_NO_HOSTED_MATH`, `privileged_i=1` | 40,328-instruction trace matches C# exactly | TRAP at ret 40,320, `K=0o53527` `H=1`; supervisor VTM/UTM `reg=0` form |
| B | `-DBESM6_NO_HOSTED_MATH`, `privileged_i=0` | — | TRAP at ret 70,747, `K=0o1526` `H=0` `op=40` (`*50` math); then HALT |
| C | hosted math enabled, `privileged_i=0` | — | R1-MATH baseline, see §4.6.2 |

Run A's trace comparison is the key loader-path evidence:

```text
RETIRE_OK instructions=40328
```

so the SD/FAT job image and the media read path match C#; the trap is the
RTL's explicit privileged VTM/UTM trap, not corrupted job data. Run B then
reaches 70,747 retired instructions and traps at `*50`, which the math-off
build ties off. The guest trap vector then reaches a HALT at `K=0o1526`;
this is the trap vector, not the job's STOP. No `*64` output is produced.

Artifacts: run A `%TEMP%\opencode\r0-menu-job-trace\result.json` (SHA-256
`c8da4c4f452c860c1179ec060b2ba17aeb5c3bd1b9880b5e80c480fdcb83e0f7`);
run B `%TEMP%\opencode\r0-menu-job-assem2\result.json` (SHA-256
`a0ea399c14fc934decf267af94216b8adbb683b2aa4160867a1518d1ef574f9b`,
372.9 s wall, 0 output bytes, memory/state mismatch against the C# reference).

**Status: FAIL (math-off) / PASS (loader path).** The input/loader half is
PASS; the math-off machine output/STOP half is FAIL. This is not a fake boot
and the C# model is not substituted for the RTL result. Run C is the
R1-MATH baseline and is recorded in §4.6.2.

Artifact: `%TEMP%\opencode\r0-menu-job-assem2\result.json`; the detailed trace
comparison is in §4.6.1.

#### 4.6.1 First-divergence trace and privileged rerun

`tools/prove_menu_job_run.py --trace --trace-to 40500` emitted the RTL retire
trace, and `tools/rtl_retire_compare.py` compared it with a 40,328-record C#
typed trace:

```text
python tools/prove_menu_job_run.py --out <dir> --no-hosted-math `
  --maxc 400000 --trace --trace-to 40500
python tools/rtl_retire_compare.py --rtl <dir>\rtl.log `
  --csharp <dir>\csharp-trace-40328.jsonl
```

```text
RETIRE_OK instructions=40328
```

So the CPU state and the job/media path match C# through the trap; run A's
divergence is the RTL's explicit privileged VTM/UTM trap, not a corrupted job.
Run B with `privileged_i=0` removes that trap and reaches 70,747 retired, then
traps at `*50` because math is disabled. This is the precise boundary between
the loader/machine path (working) and the math-off release gate (failing).

If a math-off job must be made to run, the tested plan is: (1) keep the hosted
MONSYS environment at `privileged_i=0` (the configuration used by
`tools/native_monsys_proof.py`), and (2) either keep hosted math present for
the job path (which is R1-MATH, not R0), or change the guest/job path not to
use `*50`. The board-top `privileged_i=1` path is a separate blocker: implement
the supervisor VTM/UTM `reg=0` form or tie the hosted board to `privileged_i=0`.

#### 4.6.2 Math-on end-to-end baseline (R1-MATH, not R0)

Run C is the same card and job with the default hosted math enabled and
`privileged_i=0`. It is the R1-MATH baseline. It was started but stopped after
403 s while still in the loader/SoC path (`rtl.log` only reaches
`MENU_JOB_SCAN`; `result.json` is an incomplete, killed run). **No math-on
STOP/output result is claimed**; it is **NOT CHECKED** in this document. The
prior hosted `+DRUM1` proof in [`monsys.md`](monsys.md) is not this SD/FAT run
and cannot be substituted for it.

Artifact: `%TEMP%\opencode\r0-menu-job-assem-mathon\result.json` (incomplete);
command: `python -X utf8 tools/prove_menu_job_run.py --out <dir> --reference
%TEMP%\opencode\r0-assem-ref --maxc 40000000` (no `--no-hosted-math`).

### 4.7 R0.7 SD write-back

Simulation evidence:

- `python -X utf8 -m unittest tests.test_besm6_sd_loader -v` — 2 tests PASS
  (58.1 s). The integration bench loads `ASSEM.JOB` from FAT into drum 1,
  checks the card and post-handover media readback, then writes a new media
  word, flushes and reads it back.
- `python -X utf8 -m unittest tests.test_besm6_tang_sd_menu -v` — 1 test PASS
  (56.7 s), including the handover owner/re-init and card readback.

**Status: NOT CHECKED.** One simulated write/flush/read cycle passes, but
repeated cycles, power loss, real-card behaviour and hardware data retention
are not tested. This does not close the "no data loss" gate.

### 4.8 R0.8 soak

**Status: NOT CHECKED.** The required >= 1 h cyclic load/run with zero error
counters has not been run. Plan: on hardware, repeat menu -> select -> load ->
run -> SD write-back for at least one hour, log UART/LED/error counters, and
record any hang or reset. A simulation soak is not a substitute for this gate.

### 4.9 R0.9 packing

The routed artifact is a real `.fs` for `GW5AST-138C`, produced by
`gowin_pack` after a completed route of the **measurement top**
(`besm6_tang138k_full_meas_8m33_top`). The measurement wrapper trims board I/O
and uses placeholder VGA balls; it is not the final Dock board top.

| Metric | Value |
|---|---:|
| LUT4 | 71,899 / 138,240 (52.0 %) |
| DFF | 17,751 / 138,240 |
| BSRAM | 222 / 340 (65.3 %) |
| ALU | 12,140 / 103,680 |
| IOB | 33 / 297 |
| BUFG | 1 / 1 |
| DSP | 0 / 298 |
| P&R warnings/errors | 10 / 0 |
| `.fs` | 41,746,156 bytes, SHA-256 `f37118bf...67fc88` |

Clock/RAM primitive compatibility: the 8.333/25 MHz profile uses the portable
free-running pixel toggle and registered SoC divider; the vendor `CLKDIV2`
path is disabled because the installed GW5AST-138C chipdb has no placeable
`CLKDIV2` BELs. The pack succeeded with 222 BSRAM blocks (192 `SP`, 8 `SPX9`,
20 `DPX9B`, 2 `SDPX9B`) and 1 BUFG. This is tool-level pack compatibility, not
a board load or a RAM/clock electrical test.

**Status: PASS (measurement artifact).** A `.fs` exists and the primitive
mapping is recorded for the measurement top. **The board-top `.fs`, loading it
on a board, and any RAM/clock electrical behavior are NOT CHECKED.** Route
completion alone was not treated as the gate; the `.fs` and pack report are
the extra evidence. This `.fs` predates the merged `perf/fanout-reset` and
`perf/video-page-ram` RTL, so it is not evidence for their timing or area; the
next routed build must re-measure them.

### 4.10 Test results

| Command | Result |
|---|---|
| `python -X utf8 -m unittest tests.test_besm6_menu_job_run -v` | 1 test OK (2.0 s) |
| `python -X utf8 -m unittest tests.test_besm6_sd_loader -v` | 2 tests OK (58.1 s) |
| `python -X utf8 -m unittest tests.test_besm6_tang_sd_menu -v` | 1 test OK (56.7 s) |
| `python -X utf8 tools/prove_menu_boot.py all` | 5/5 PASS |
| `python -X utf8 tools/prove_menu_job_run.py ... --no-hosted-math` | loader path PASS; TRAP at `*50` after 70,747 retired; no output (§4.6) |
| `python -X utf8 tools/prove_menu_job_run.py ...` (math on) | attempt stopped at 403 s, no machine result; NOT CHECKED (§4.6.2) |

These are simulations and host checks. They do not replace the hardware gates.

### 4.11 Landed RTL optimizations and held experiment

These changes are RTL-merged (except the last) but **none has a routed
timing/fmax result yet**. "Merged" means the RTL and directed tests are in
master; it is not a timing claim.

| Branch | Landed commits | Status | Evidence |
|---|---|---|---|
| `perf/fanout-reset` | `426b43f` RTL, `e2289f3` fanout tool; merged via `5f73483`/`1528e6a` | **RTL merged; timing not measured.** 8 `clk_soc` reset copies + 4 `clk_pix` reset copies; pre-replication nets of **8,912 / 5,062 / 2,611** loads are split across domains. Logic function unchanged; no fmax/WNS claim. | [`fanout-report.md`](fanout-report.md) (load table, replication, verification) |
| `perf/video-page-ram` | `cdbef12` RTL, `6adfea2` docs; merged via `acd7362`/`d05eae1` | **RTL merged; timing not measured.** DEBUG/MENU page-RAM pre-render removes the formatter from the pixel scan path; directed framebuffer compare gives **0 differing cells** for DEBUG, MEMORY and MENU at both 128x48 and 80x30. Estimate ~**6 DPX9B** for 128x48; arithmetic budget **235/340**, 105 free. | [`video-prerender-fallback.md`](video-prerender-fallback.md) §4, [`video-text.md`](video-text.md) |
| `perf/core-fetch` | `be7b538` RTL, `3a3cc68` `+CYCLE_REPORT` test | **Held as an experiment, not merged.** Registers the EX branch redirect one cycle before IF; `assem` CPI **+0.213** (3.0373 → 3.2503). No timing measurement; not part of R0. | Branch `perf/core-fetch`, commits `be7b538`, `3a3cc68` |

### 4.12 Throughput reference

The `assem.dub` baseline is **CPI 3.0373**, from **2,673,469 cycles /
880,206 retired** (pipeline-core Icarus run). Use this as the throughput
reference for future routed-build and fetch/redirect experiments; it is a
simulation CPI, not a hardware MIPS number. Real-job execution remains
**R1-MATH**: the math-off run traps at `*50` (R0.5/R0.6 are **FAIL**).
Evidence: [`microarchitecture.md`](microarchitecture.md) §13.

### 4.13 What the next routed build must show

- **Per-domain WNS** for `clk_50m` (20 ns), `clk_soc` (120 ns) and `clk_pix`
  (40 ns), with the profile SDC applied and `check_sdc_pins.py` passing; no
  `--freq` fallback. Report intra-domain and inter-domain separately.
- **BSRAM X9 normalization**: one normalized resource count against 340,
  covering `SP`/`SPX9`/`DPX9B`/`SDPX9B`/`DPB` consistently, including the
  status-bar block and the ~6-block DEBUG/MENU page RAM; state the normalized
  total and the free headroom.
- **Single BUFG** (or the exact clock-resource count) with no duplicated
  clock net; the portable divider must still be the sourced clock.
- **Board-top `.fs`** with the real Dock CST/VGA pins, not only the
  measurement top; route completion alone is not the gate.
- **Hold** report and the open reset-replication/page-RAM timing effect, so
  "RTL merged" becomes a measured result.

## 5. R0.10 disabled list

R0 explicitly does **not** include:

- hosted math (`*50..*56`); `BESM6_NO_HOSTED_MATH` ties it off and those
  extracodes trap. This is why R1-MATH is a separate release;
- 20 MHz, 33 MHz, and any PLL profile (`PLL_IMPL=1`); only the 8.333 MHz
  integer-divider SoC / 25.000 MHz pixel profile is in R0;
- the 16.667, 12.5, 10, 6.25 and 5 MHz fallback profiles;
- native MONSYS OS boot (the run here is the hosted MONSYS job path);
- real SD card, board power-on, monitor/VGA/HDMI, PS/2/keyboard, audio;
- DRAM/JEDEC/ECC/electrical timing, DDR3, external SRAM;
- timing closure at 25/33 MHz and any board-level fmax;
- formal CDC/metastability/MTBF sign-off;
- a byte-identical two-build `.fs` result;
- a 1 h soak and hardware write-back retention.

## 6. R1 releases (not R0)

**R1-MATH** requires the full hosted math path (`*50..*56`) to synthesize,
fit and run at the supported frequency. It is **NOT CHECKED**; the 192-bit
CORDIC currently OOMs in the Gowin techmap (see
[`performance.md`](performance.md) §2.10). R0's math-off `.fs` is not evidence
for R1-MATH. The end-to-end job path itself uses `*50` (observed in run B), so
the real-job baseline belongs to R1-MATH, not R0.

**R1-FAST** is the explicit math-off fast profile. "Faster with math off" is a
release trade-off, not full BESM-6 functionality. R0 is the first step of
R1-FAST, not a substitute for R1-MATH.

## 7. Reproduce

```powershell
# Host card + end-to-end job bench (Icarus; write a NEW output directory):
python -X utf8 tools/prove_menu_job_run.py `
  --out "$env:TEMP\opencode\r0-menu-job-assem" `
  --no-hosted-math `
  --reference "$env:TEMP\opencode\r0-assem-ref"

# C# reference for the same job (optional oracle):
dotnet tools/CSharpBridge/bin/Release/net8.0/CSharpBridge.dll `
  C:\projects\besm6.net examples\assem.dub `
  "$env:TEMP\opencode\r0-assem-ref" 20000000

# Menu boot proof (5 simulated cases):
python -X utf8 tools/prove_menu_boot.py all `
  --out "$env:TEMP\opencode\menu-boot-proof"

# SD loader write-back simulation:
python -X utf8 -m unittest tests.test_besm6_sd_loader -v
python -X utf8 -m unittest tests.test_besm6_tang_sd_menu -v

# Timing gate (static binding + routed report):
python -X utf8 tools/check_sdc_pins.py `
  --json <synth.json> --sdc fpga/tang138k/tang138k_8m33.sdc
# Report-only achieved-fmax table (used in §4.2):
python -X utf8 tools/check_timing_domains.py `
  --report <report.json> --profile 8m33 --freq 8.333
# Log-inclusive fail-closed run (ambiguous duplicate clock objects -> exit 1):
python -X utf8 tools/check_timing_domains.py `
  --report <report.json> --log <pnr.log> --profile 8m33 --freq 8.333
```

## 8. Remaining NOT CHECKED and open FAILs

This list also records the open FAILs so they are not hidden behind the
NOT CHECKED entries.

- a second identical `.fs` build (R0.1);
- a constrained per-domain routed STA run with the SDC applied (R0.2);
- 50 MHz WNS, full hold closure, and any board-level timing (R0.2);
- a routed CDC/unconstrained-path sign-off (R0.3);
- power-on, real SD, board and the automatic-run handover on hardware (R0.4);
- three math-off jobs to STOP (R0.5 is FAIL: `assem` traps at `*50`);
- the actual math-off `*64` output/STOP of a real job (R0.6 is FAIL);
- the math-on end-to-end baseline (R1-MATH, §4.6.2);
- repeated-cycle and power-loss SD write-back on hardware (R0.7);
- the 1 h soak (R0.8);
- the board-top `.fs` (real Dock CST/VGA pins) and loading any `.fs` on a board
  to verify clock/RAM behavior (R0.9);
- the board top's `privileged_i=1` path: `besm6_core` explicitly traps the
  supervisor VTM/UTM `reg=0` form, so a board build using that value is not
  proven to run the same job (the simulation uses the proven
  `privileged_i=0` hosted environment);
- R1-MATH and R1-FAST acceptance.

## 9. Non-claims

`verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown` remain
the project-wide status. This document does not raise them. No synthesis/P&R
result is a hardware result, and no simulation result is a board boot.
