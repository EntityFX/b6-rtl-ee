# Roadmap: 13 phases, gates and quality backlog

**Authoritative plan: the 12-phase FPGA programme below.** It supersedes the
older RTL/SoC roadmap; the old quality/effort backlog is kept as a secondary
section (§14) because it still governs RTL acceptance. This is an engineering
acceptance plan, not a date promise, not a performance measurement and not a
synthesis report.

> **Status update 2026-12-03/05.** FPGA profiles A200T/Zynq/Tang and the paged
> MMU are present; ECP5 timing, Gowin core-only OOC, Sky130 area and the 60B
> console fits are measured. Current evidence matrix — [`verification.md`](verification.md) §0.

## 1. Purpose and boundaries

**Working name:** BESM-6-FPGA — a teaching machine on the BESM-6 core.
**Goal:** reproduce BESM-6 behaviour (ISA, MONSYS/Dubna, translators,
extracodes, printer/terminal/drums/disks/tapes) on inexpensive FPGAs, with
modern peripheral abstraction (VGA, PS/2, SD/FAT, UART) and a student-friendly
interface.

**Project quality goals:** modular RTL (one module — one responsibility, explicit
interfaces/parameters, no dead code or hidden globals); readable headers with
the contract (inputs, outputs, clocks, reset, protocol); documented subsystems
with measured/estimate/not-claimed; unit/integration TBs, golden transcripts,
directed exception tests, P&R artifacts, green CI; reproducible scripts, pinned
toolchain, SHA-256 artifacts; open flow (Yosys/nextpnr/apicula) without vendor
lock-in, MIN/FULL on one codebase; open licence, contribution rules, lint/width,
no X, explicit non-claims.

**Boundaries:**

- ISA exactness is mandatory. Peripherals are abstracted, but their
  software-visible behaviour (COSY, drum, disk/drum unit, extracodes) is kept.
- Targets: **Tang Mega 60K (MIN)** and **Tang Mega 138K (FULL)**. Below 60K the
  machine does not fit: 32K×48 memory = 1,536 Kbit, and a 20K/25K board has less
  BSRAM and LUT than even the core (24,967 LUT4).
- Everything claimed must be **measured** (synthesis/P&R/simulation), not
  "should fit". No hardware claim without a board.

## 2. Principles

1. **Exactness first.** Core and MONSYS bit-for-bit; peripherals abstracted but
   preserving the guest contract (COSY, `*70`, E70, drums).
2. **The machine compiles itself.** `.dub` is text; MONSYS (OS on tapes) reads
   it and compiles with built-in translators. The host does not compile (except
   three `*ASSEM`-only shortcut cases).
3. **Measured, not claimed.** Each phase closes with a measurement or a
   simulation transcript; otherwise `not claimed`.
4. **Tiered profiles.** MIN (60K, 32K, print-only, compact video) and FULL
   (138K, 64K, media, real print, 128×48, graphics).
5. **Understandability.** One menu screen, `F1–F4` pages, arrows/Enter/Esc/R,
   status bar, octal values, decimal `M0..M15`.
6. **Reproducibility.** Build scripts, tests, P&R JSON, bitstream SHA.

## 3. Target architecture

```text
                 ┌─────────────────────────────────────────────┐
  50 MHz ───────►│ PLL / clock/reset                           │
                 └───────────────┬─────────────────────────────┘
                                 │
   ┌──────────────┐   ┌──────────▼──────────┐   ┌───────────────┐
   │ PS/2 + UART  │   │  Pipeline CPU       │   │  Boot ROM     │
   │ + 3 keys     │──►│  (CPI 2.9194)       │◄──│  K=1032       │
   └──────────────┘   │  FPU / extracodes   │   └───────────────┘
                      └──────────┬──────────┘
                                 │ bus / MMU / supervisor
              ┌──────────────────┼──────────────────┐
              │                  │                  │
    ┌─────────▼────────┐ ┌───────▼────────┐ ┌───────▼─────────┐
    │ Main memory      │ │ Media          │ │ Video           │
    │ 32K / 64K BSRAM  │ │ SD/FAT + drum  │ │ VGA 640×480     │
    │                  │ │ + disk + tape  │ │ 5×10 → 128×48   │
    └──────────────────┘ └───────┬────────┘ │ pages + font    │
                                 │          └───────┬─────────┘
                          ┌──────▼──────┐           │
                          │ SD card     │           ▼
                          │ FAT: .dub + │     АЦПУ / ТЕРМИНАЛ /
                          │ OS tapes    │     DEBUG / МЕМ / МЕНЮ
                          └─────────────┘
```

**Boot flow:** menu → select `.dub` → text into COSY on drum #1 → boot ROM
(`K=1032`) → MONSYS → built-in translator → link → run → output to
printer/terminal.

**Card:** normal FAT16/32. The folder holds `.dub` (text) and OS tapes
(`monsys.9`, `b.7`, `librar.12/37`, `bemsh.739`). The PC sees/edits the files;
the FPGA reads the same FAT.

## 4. Profiles and budgets

| | **MIN — Tang 60K** | **FULL — Tang 138K** |
|---|---|---|
| LUT4 | 59 904 | 138 240 |
| ALU | 44 928 | 103 680 |
| BSRAM | 118 (2 124 Kbit) | 340 (6 120 Kbit) |
| Memory | 32K (96 BSRAM) | 64K (200 BSRAM) |
| Core | pipeline, math off | pipeline, media, real print |
| Print | print-only (formats 3/11 trap) | real print (9 662 LUT) |
| Video | 80×30 compact (printer-128 window) | 5×10 / 128×48 full |
| Menu | FAT + list in BSRAM | FAT + 194, paging |
| MONSYS | lite / hosted proof | native MONSYS + translators |
| Graphics | none (or 256×192 1-bit) | plotter/bitmap |
| LUT4 estimate | **~50–55K (84–92 %)** | **~80–100K (58–72 %)** |

**Measured anchors (2026-12-05):**

| Block | LUT4 | DFF | BSRAM | Class |
|---|---:|---:|---:|---|
| Core pipeline OOC | 24 967 | 4 484* | 0 | measured |
| console-min (32K, print-only, SD stream) | 42 662 | 7 728 | 99 | measured |
| no-service console | 32 816 | 6 170 | 99 | measured |
| SD store after streaming | 504 | 466 | 3 SPX9 | measured |
| print-only | ~9 846 | — | — | measured |
| real print | 9 662 | 1 388 ALU | — | measured |
| media (full) | 21 792 | — | — | measured |
| video compact 80×30 | 4 774 | 2 705 | 5 | measured |
| video full | 5 994 | 3 034 | 9 | measured |
| 64K wrapper | — | — | 200/340 | measured |

\* core OOC includes 1 460 harness registers; in-SoC core ~3 024 DFF.

**Performance:** `MIPS = fmax / CPI`. At CPI 2.9194: 60K ≈ 26.47 / 2.9194 ≈
**9.07 MIPS** (measured 60B console-min); 138C ≈ 24.71 / 2.9194 ≈ **8.46 MIPS**
(planned console-min; 138K board-level fmax is not measured). Full 138K machine
expected ~22–24 MHz ≈ 7.5–8.2 MIPS.

## 5. Thirteen phases

### Phase 0 — Contract and acceptance (1–2 days)

**Tasks:** freeze the ISA matrix (commands, formats, exceptions, extracodes);
freeze the peripheral-abstraction contract (what the guest sees as drum/disk/
tape/printer vs what is VGA/SD/PS-2); freeze the UI contract
([`menu-ui-design.md`](menu-ui-design.md)): pages, keys, octal format,
`M0..M15`; define MIN/FULL and their DoD; create acceptance scripts and the
artifact list.

**Gate:** documents + CI skeleton; every item has measured/estimate/not claimed.

### Phase 1 — Core and ISA exactness (mostly done)

**Tasks:** finish the pipeline core (`PIPE_CORE=1`), golden optional; close
P0-correctness from the quality backlog (§14), width/lint, FPU exactness; run
13/13 hosted `.dub`, `ISA_SWEEP 80/80`, directed FPU; fix CPI 2.9194.

**Gate:** 13/13 exact, 80/80, no X; core ≤ 25K LUT4.
**Budget:** 24 967 LUT4, ~3 024 DFF, 0 BSRAM.

### Phase 2 — Memory, MMU, supervisor

**Tasks:** 32K (96 BSRAM) for MIN, 64K (200 BSRAM) for FULL; paging/swap
optional; protection and supervisor policy; verify `MEMORY_OK words=32768` on
MONSYS.

**Gate:** memory/MMU/supervisor tests; 32K and 64K configurations.
**Budget:** 96/200 BSRAM; logic in the glue.

### Phase 3 — Storage: SD/FAT + drum/disk/tape (critical path)

**Tasks:** (1) SD SPI stream — one 512-byte sector buffer in BSRAM, not 4096 FF;
(2) FAT read-only — MBR/BPB, FAT16/32, 8.3, root or one folder (`BESM6\`), list
in BSRAM (194×20 B ≈ 2 blocks); (3) file streamer — selected file → 512-byte
beats → drum; (4) media model — disk/drum/tape, `*70`/E70, COSY; (5) native
MONSYS media — disk 24 (`monsys.9`), drum 17 → disk 24, job drum 1, extra disks,
E70 hardware hook, bootstrap hook; (6) COSY encoder text → drum (or host
pre-encode).

**Gate (simulation):** a normal FAT card is visible on the PC and readable by
the FPGA; `MENU N` = number of `.dub`; `assem.dub` and `hello.dub` compile and
run **in MONSYS**; `MEMORY_OK`, `OUTPUT_OK` with `HELLO, WORLD!`.
**Budget:** FAT/menu ~6–10K LUT + 2 BSRAM; media 21 792 (FULL) / stream (MIN).
**This is the main area risk.**

### Phase 4 — Video and graphics

**Tasks:** VGA 640×480, PLL or divider; sync/DE without X; font **5×10**, grid
**128×48**; printer-128 in one line (no wrap); pages **АЦПУ, ТЕРМИНАЛ, DEBUG,
МЕМ, МЕНЮ**; 2-bit page select; status line; scrolling; 60K window (80 columns,
`COL n–n/128`); graphics (FULL): plotter/vector page or 1-bit bitmap (256×192 ≈
3 BSRAM; 512×256 ≈ 8 BSRAM); BSRAM: one page/history; 128×48×3 ≈ 9–11 blocks.

**Gate:** full frame (sync/DE), proof of a 128-character line, page switching;
module LUT/BSRAM synthesis.
**Budget:** compact 4 774 / 5; full 5 994 / 9; graphics +3–8 BSRAM.

### Phase 5 — Input

**Tasks:** `besm6_ps2_rx`, `besm6_uart_key`, `besm6_ui_keys` (3 buttons); keys
`↑/↓`, `PgUp/PgDn`, `Home/End`, `Enter`, `Esc`, `R`, `F1–F4`; a single consumer
interface; debounce; repeat.

**Gate:** 10 keyboard tests + UI integration. **Budget:** ~1K LUT.

### Phase 6 — Debug and observability

**Tasks:** **DEBUG**: A, Y, K, H, IR, PTE, flags, `M0..M15` (decimal numbers),
values **octal, exact width** (48→16, 64→22, 15→5, 6→2); **МЕМ**: word dump
3–4 per line, octal address; status bar: mode, RET/CYC (octal), CPI (signed);
optional breakpoint/step over UART host.

**Gate:** TB with exact lines; no hex; 80 columns. **Budget:** 0.5–1K LUT.

### Phase 7 — Load and UX

**Tasks:** boot ROM (`K=1032`), menu states SCAN/LIST/LOAD/DONE/EMPTY/ERR_*;
select `.dub` → COSY → drum → MONSYS; progress by sector; precise errors; `R`
rescan; `Esc` cancel; recovery; 194 records, paging, `SOURCE` from the 8.3
manifest.

**Gate:** end-to-end simulation: `assem.dub`, `hello.dub`, deep record;
transcripts. **Budget:** menu ~2–3K LUT + 2 BSRAM.

### Phase 8 — Area and speed optimization

| Method | Effect | Status |
|---|---|---|
| SD 4096-bit FF → stream | −10.4K LUT, −12.3K DFF | done |
| media 66 943 → 21 792 | −45K LUT | done |
| real print OOM → 9 662 | fits | done |
| list 194 → BSRAM | 2 blocks, 0 LUT storage | in progress |
| video compact vs full | −1 220…−1 463 LUT | measured |
| FAT: one buffer in BSRAM, 8.3 | −3–6K | plan |
| gating DEBUG/counters | −0.5–2K | plan |
| FPU → DSP | −1.5–3.5K | **blocker** `gowin_pack` MULT12X12 |
| `share`/`abc9` | −0.5–2K | experiment |

**Gate:** co-synth MIN ≤ 59 904 LUT4 and P&R; FULL ≤ 138 240; fmax/WNS.
**Rule:** one heavy synth/P&R at a time (24 GB host).

### Phase 9 — Board integration

**Tasks:** CST: 50 MHz V22, reset AA13, UART, SD, 3 keys, LEDs; VGA 2×20P
(verify from schematic), PS/2 (verify), DAC; bitstream via `gowin_pack`;
SHA-256; P&R log.

**Gate:** P&R + bitstream. **Without a board, no hardware claim.**
**Risk:** VGA/PS-2 pinout unconfirmed; OSS HDMI blocked.

### Phase 10 — Verification and evidence

**Tasks:** unit/integration TB, menu-boot proof, MONSYS retire compare; P&R
JSON, routed JSON, bitstream + SHA; simulation transcripts and screenshots
(labeled "simulation").

**Gate:** all tests PASS; artifact list; honest non-claims.

### Phase 11 — Teaching package

**Tasks:** guide (RU): power-on, menu, keys, pages, octal, `M0..M15`,
printer-128; labs from `learning-madlen` (`01-arithmetic` … `05-functions`), then
`assem`, `fortran`, `b/hello`; catalog of 194 examples with 8.3/`SOURCE`;
recovery instructions (card, flash, errors).

**Gate:** a student loads, debugs and runs a `.dub` without hints.

### Phase 12 — Release and CI

**Tasks:** MIN/FULL profiles, reproducible builds, versions, changelog; CI:
tests, synth, P&R (scheduled), artifact publication; explicit non-claims in the
README.

**Gate:** release tag + artifacts + measurement log.

### Phase 13 — Final integration and simulation screens

**Goal:** glue everything together and "poke" the full machine in simulation,
capturing screens. Simulation only; no hardware claim.

**Tasks:**

1. **Merge all feature branches into master in a controlled order** —
   `feat/font-128`, `feat/arrow-menu`, `feat/debug-mem`, `feat/native-monsys`,
   plus the docs consolidation; resolve conflicts; run the full test suite and
   the 13/13 hosted `.dub` regression.
2. **Build a full-machine simulation harness** (SoC + video + keyboard + SD
   image) that injects a scripted key sequence and captures 640×480 frames to
   PNG.
3. **Scripted scenarios and screens:** MENU (list + details + paging, 194
   entries), LOADING, ERROR, АЦПУ-128 (one 128-column line), TERMINAL, DEBUG
   (octal exact width, decimal `M0..M15`), MEMORY dump. Keys: F1–F4, arrows,
   PgUp/PgDn, Home/End, Enter, Esc, R.
4. **Optional interactive mode:** an SDL/UART live window that feeds keys and
   shows the framebuffer.
5. **Acceptance:** a labeled contact sheet under `docs/images/sim/` plus
   transcripts; every image explicitly marked **"simulation render, not a
   hardware capture"**. Keep the gallery to images + a short section in
   [`verification.md`](verification.md) and this phase; no new Markdown sprawl.

**Gate:** full-machine simulation runs the scripted key sequence end to end;
contact sheet, transcripts and the "simulation render" label are present; 13/13
hosted `.dub` still exact; no board/physical claim.

**Dependency / in-flight note:** the screens exercise the still-in-flight video/
UI, input, boot and storage work (`video-text.md`, `tang-video-ui.md`,
`menu-ui-design.md`, `keyboard-input.md`, `monsys.md`, `dub-loader.md`,
`edu/**`). This phase adds **text only** here; it does not edit those files or
create another Markdown document. It is blocked until their merges land.

## 6. Critical path

1. **Native MONSYS media** (Phase 3) — without it, "the machine compiles
   `.dub`" remains a hosted proof, not FPGA operation.
2. **MIN area** (Phase 8) — FAT + video + print in 60K is tight (~50–55K); solve
   with light FAT and the BSRAM list.
3. **Video 128×48** (Phase 4) — BSRAM 9–11; for 60K perhaps an 80-column window.
4. **Board** (Phase 9) — VGA/PS-2 pinout.

In parallel: video/UI (Phases 4–7) and media/MONSYS (Phase 3) do not overlap in
files and can proceed in separate worktrees.

## 7. Risks and fallbacks

| Risk | Fallback |
|---|---|
| MIN does not fit FAT+video | print-only, 80×30, legacy raw SD, pre-converted jobs |
| Native MONSYS blocked | hosted job conversion for demos; FULL native |
| 128×48 does not fit BSRAM (60K) | 80-column window + horizontal scroll |
| FPU DSP does not pack | LUT path (current) |
| HDMI does not route | VGA 4-4-4 |
| VGA/PS-2 pinout wrong | verify from schematic/scope; temporary UART terminal |

## 8. Acceptance matrix

| Capability | Artifact | Class |
|---|---|---|
| ISA exact | 13/13 `.dub`, 80/80 sweep | measured (sim) |
| 32K/64K memory | `MEMORY_OK words=32768/65536` | measured (sim) |
| FAT card on PC | image + `--list` | measured (host) |
| MONSYS compiles `.dub` | retire compare, `HELLO, WORLD!` | measured (sim, hosted) |
| native MONSYS on FPGA | simulation + P&R | **not proven** |
| Video 128×48 | frame + 128-char line | measured (sim/synth) |
| 60K fit | LUT4 ≤ 59 904 + P&R | **not proven** (estimate) |
| 138K full fit | LUT4 ≤ 138 240 + P&R | **not proven** |
| Bitstream | `.fs` + SHA | 60K console-min exists |
| Simulation screens | `docs/images/sim/` contact sheet + transcripts | **planned (Phase 13)**; simulation only |
| Hardware | board/monitor/SD/keyboard | **not claimed** |

## 9. Non-claims (plan level)

- No hardware: board, monitor, real SD, keyboard untested.
- No HDMI; VGA 2×20P is placeholder until the schematic is checked.
- Native MONSYS boot not proven (media-mapping blocker).
- 60K full (FAT+video+MONSYS) is an estimate, not a fit.
- Full 138K SoC P&R/fmax/bitstream not done.
- FPU DSP bitstream blocked by `gowin_pack`.

## 10. Next actions

1. Merge `feat/font-128` (5×10/128×48), `feat/arrow-menu` (light FAT + BSRAM
   list), `feat/debug-mem` (octal + `M0..M15`); run tests.
2. **Co-synth 60K MIN** (32K + print-only + video + FAT menu) and measure
   LUT/BSRAM/fmax — answer "does it fit".
3. **Native MONSYS media** in a separate worktree: disk 24, drum 17, job drum,
   E70 hook, COSY text→drum; prove `assem.dub`/`hello.dub` in simulation.
4. **Full 138K** co-synth (64K + media + real print + 194 + video) → 138C P&R →
   bitstream.
5. **Teaching guide + lab 1** (arithmetic → `assem` → `hello`).
6. **Phase 13:** after the merges, build the scripted full-machine simulation
   and the labeled `docs/images/sim/` contact sheet.

---

## 11. Secondary: old roadmap status snapshot

This section is the older RTL/SoC acceptance backlog, retained because it defines
quality gates; it does not replace the 13 phases above.

| Check | Status on 2026-12-02 |
|---|---|
| Golden hosted `.dub` | **13/13 PASS** exact on `b8b964d` and `97f8a70` (`+EXPECT=3`, no `+DEBUGCONT`, 0 TIMEOUT/UNSUPPORTED/TOOL_ERROR) |
| Pipeline `.dub` | **13/13 PASS** exact (10 before retimed FPU, 3 Dhrystone after); 80/80 decoder codes, 30 pipeline tests, aggregate CPI **2.776** |
| Hybrid Verilator, variant D | **13/13** exact through `--hybrid-exe`; `assem` 24.4 s vs 220.3 s Icarus (~9.0×), total 1284.5 s vs 11 717.2 s (~9.1×) |
| Icarus regression, current tree | **348 ran, 346 OK, 2 skipped, 0 failures/errors**; both skips are opt-in long pipeline `.dub` |
| Clean checkout | **345 ran, 337 OK, 8 skipped, 0 failures**; fast CI **24 ran, 0 skipped** |
| Formal (`4df9292`, extended `c4da371`) | **36 tasks: 26 PASS, 2 UNKNOWN (SMT induction), 8 expected FAIL** (negative controls) |
| Verilator lint complete-top | **0 warnings** (`c577dcf`); 180/184/204/206 are historical snapshots |
| Slang full-top | **1 warning / 0 problems**: async load `p_attach.i`, `besm6_media.sv:1121`; CPU-only 0/0 |
| MONSYS empty-drum cold start | `RETIRE_OK=76174`, `MEMORY_OK=32768`, `OUTPUT_OK=202` |
| MONSYS + real `assem` job | 880 206 retire boundaries; memory and 1302 output chars match C# |
| BEMSH `tapes/bemsh.739` | STOP, **1 043 000** retired, 0/32768 memory differences, **2138/2138** output chars |
| Dhrystone `NUMBER=10` | STOP, **7 018 051** retired, **28 843 429** cycles, 0/32768 differences, **40 636/40 636** chars |
| E64 microcode finish | **NO-GO** (+31.7 % generic cells, +59.1 % FF); track stopped |
| Generic area (word-level, not LUT/µm²) | SoC 218 153 cells; CPU 180 831 / 1 238 FF; pipeline retimed 106 915 / 2 986 FF |

Boundaries: golden and pipeline are hosted runs, not native OS boot. MONSYS is a
hosted job path; native dispatch/IRQ/guest handlers are directed-tested but full
native boot is out of scope. Hybrid is a pre-screen, not signoff or cycle-
accurate. Formal is safety, not coverage closure. Slang/Yosys `check` is
word-level structural, not mapped synthesis or STA. Icarus wall-clock on early
`assem` (276.22 s vs 651.89 s) is historical, before M4b2c, not remeasured after
the retimed FPU.

## 12. Definition of Done ("100 % RTL")

1. All claimed `.dub` and hosted MONSYS jobs exactly match C# on
   K/H/A/Y/R/C-active, M0..M15, 32768 words and output, without trap/
   unsupported; or an exact blocker is officially accepted. Full native MONSYS
   OS boot is **out of scope** (decision 2026-12-01): C# reference unchanged;
   acceptance is hosted boot/job, print and correct count.
2. Media/E57 provides the claimed set of volumes, units, file operations and
   write modes; unsupported modes trap explicitly, no fake success.
3. RTL lints without errors; current Verilator lint **0 warnings**, width/CDC/
   initialization waivers documented. Slang 0 errors / 0 problems.
4. A mapped netlist on the chosen library and STA without violations at the
   target frequency; tool versions and reports saved.
5. Directed + differential + assertions + coverage close the agreed scope;
   known gaps are listed and not counted as pass.
6. The target scenario is verified on FPGA/board, or the 100 % RTL scope is
   officially limited to FPGA level.

Pinout, BOM, PCB, electrical qualification and certification are out of scope
unless separately agreed.

## 13. Acceptance gates by stream

| Stream | Content | Gate |
|---|---|---|
| **F** — Functional hosted closure | Golden and pipeline all-`.dub`, media/hybrid acceptance, repeat `NUMBER=10` and MONSYS | Golden table closed; pipeline table has no "unknown"; BEMSH and Dhrystone exact |
| **N** — Native MONSYS OS job | Hosted job to result; directed proof of RTL dispatch/ABI; full native boot out of scope | Hosted job exact; native dispatch/ABI covered; blocker recorded |
| **M** — Media/E57 scope | `VOLUME_SLOTS`, `FILE_SEARCH`/`FILE_OPEN`/`SCRATCH_OPEN`, release, multiple units, physIo | Directed + end-to-end media; all unsupported modes trap |
| **Q** — RTL quality/verification | Lint/width, scoreboards, SVA, coverage, CI, clean-checkout regression | Lint/assertions/coverage gates; reproducible regression |
| **S** — Synthesis/STA | Target/library, constraints, mapped CPU and complete top, frequency sweep | Mapped netlist + STA clean; structural `check` insufficient |
| **H** — FPGA/board | Bitstream, media/UART/timer/DRAM, smoke, MONSYS/Dhrystone/BEMSH | Target scenario works on hardware/FPGA |

Dependencies: F and N parallel; M depends on confirmed F/N requirements; Q starts
immediately for lint/assertions/scoreboards, final coverage after F/M/N stabilise;
S needs stable RTL and a chosen library; H depends on S and a board. Synthesis
smoke and frequency sweep start before final functional acceptance, so a timing/
area blocker is not found late.

## 14. Remaining effort and quality backlog

### 14.1. Effort estimate

Human-days; ranges are wide and **do not add mechanically**. This is not a
calendar forecast: there is no actual-effort statistics or approved library/
synthesis target. One human-day is one engineer; calendar time depends on people,
tools and sequential dependencies.

| Work | Remaining, person-days | Dependencies and acceptance boundary |
|---|---:|---|
| Agree provisional MMIO/DMA/IRQ ABI and negative scenarios | 2–6 | ownership, protection, errors, hold, starvation; versioned contract |
| Lint/width closure (P0–P2) | 6–15 | P0 1–3, P1 2–6, P2 3–8, verification 1–3 |
| Extend assertions/coverage and flow scoreboards | 5–15 | measurable coverage, fault/reset, integration; directed PASS ≠ coverage |
| RTL hardening/coverage (Q) | 15–40 | includes overlap with lint/width; do not add to the row above |
| Technology synthesis of CPU and complete top | 10–30 | target/library, P1/P2 risks, reproducible mapped netlist |
| First STA with a conditional library | 5–15 | OpenSTA, compatible Liberty, mapped netlist, correct constraints; not board signoff |
| Media acceptance, E57 filesystem/media-state | 8–25 | golden and pipeline 13/13 closed; hybrid D 13/13 pre-screen; E57 state remains |
| Native MONSYS OS boot with a job | out of scope | if revisited separately — 20–60+ and guest handlers/services, not only the hosted model |

Summary guide with the accepted MONSYS blocker: **20–60+ person-days** after
target/tools are chosen. The upper bound grows if hosted math/print enter the
synthesizable scope or new volumes change media-state. Re-estimate after the
first mapped netlist and dynamic-volume regression. The old `~72 %` has no
common measurable scale with the current RTL/SoC scope; a new percentage is not
claimed until gate weights/criteria are agreed.

### 14.2. Verification-first principles

1. **Transactional model/scoreboard** — compare not only with the final C#
   fixture but with an independent block-level transaction model.
2. **Randomized valid/ready and backpressure** — random ready delays, bursts,
   simultaneous read/write, no-loss/no-double-completion/no-hang.
3. **SVA** — valid/ready invariants, single-outstanding, owner stability,
   no-double-completion, media single-owner, no-fake-success, reset/clear.
4. **Functional coverage** — bins for media/E57, IRQ/MMIO/DMA, service fabric
   and failures; coverage is not replaced by the number of directed tests.
5. **CI loop** — fast smoke per commit, full differential and long jobs
   separately; `skipped`/`TIMEOUT` are never PASS.
6. **Review agent tests** — a generated test is a draft; semantics are checked
   against C#/spec, not against a green run.
7. **Early synthesis** — mapped synthesis and frequency sweep before final
   functional acceptance, to avoid a late timing/area blocker.

### 14.3. P0 — correctness / false-success (closed; keep as regression)

- **P0-1, M[13] alias.** Was `& 6'h3F`, so units 88..103 aliased into 24..39 and
  could mount a volume instead of trapping. Fixed to the full 7-bit field
  (`& 7'h7F`); directed test `e57_assign_m13_88_alias_refused`.
- **P0-2, E57 floor.** 7-bit `ea` overflowed on a negative exponent and floor
  returned a large number instead of zero with `TRAP=0`. Fixed with signed
  `int ea`; directed test `e57_floor_tiny`.
- **E71.** C#-equivalent LF added after terminal output.

Exit criterion: directed tests on M[13] 88..103 (trap, no mount) and floor with
exponent 0 / high mantissa bits (zero, no false done); lint unchanged; Slang 0
errors/0 problems; repeat BEMSH and `NUMBER=10` exact. Mapped synthesis does not
follow from these checks.

### 14.4. P1 — width/address/data-path risks

Not all are confirmed bugs: places where width expresses a real address/data-
path intent and needs an explicit decision, assertion or equivalence test.

- **P1-1, `merge48` → narrow CSR.** 48-bit byte-lane merge assigned to 16-bit
  `uart_baud_q`, 32-bit `sup_service_q[79:48]` and 13-bit `mmu_page_q`. A write
  can pass `width_ok` and update nothing. Needs a byte-lane contract: explicit
  slice + assert zero invalid lanes, or merge fields only; directed test per byte
  enable.
- **P1-2, `A := M[...]`.** 15-bit `selected_m`/`m_read[]` implicitly zero-extend
  into 48-bit `a_next`. Verify against C# and make the extension explicit
  (`{33'b0, ...}`); sign extension would be a real bug.
- **P1-3, media addresses.** 21-bit external address assembled from 32-bit
  arithmetic and narrowed; ranges pass today but proof is spread across control
  checks. Set explicit widths for localparams/temporaries, form the address
  after range-check, add assertions: `c_zone < DISK_ZONES`,
  `c_disk_slot < DISK_SLOTS`, `c_disk_idx < 16`, `e70_cur_addr < MEDIA_WORDS`.
- **P1-4, hosted math dividers.** 82-bit `num / {41'd0, rb}` and `%`, plus
  192-bit `v / den` and `%`, risk a huge combinational divider. Decide whether
  hosted math is in the synthesizable release; if yes, pipeline it or use a
  bounded restoring divider and recheck area/timing.

Exit criterion: every address temporary has explicit width and a range
assertion; byte-lane behavior documented and tested; `A := M` checked against
C#; all `WIDTHTRUNC` in address/data paths removed or covered by a justified
waiver.

### 14.5. P2 — style/noise and waiver debt

- Slang async-load `p_attach.i`: declare/initialize the loop variable outside the
  clocked process or use `for (int i = ...)`.
- `besm6_print.sv:97`: `localparam logic [3:0] LINEW = 128` truncates 128 to 0;
  the parameter is unused — remove or widen.
- `head + count` and `% QUEUE_DEPTH` in mem_controller: explicit 4-bit
  arithmetic/indexing.
- Age comparisons in bus/guest_mmio/service_arbiter: sized constants, not int.
- `fault_index_i` vs `fault_count_q`, loop index → 3-bit selector, `LAST_INDEX`:
  explicit slice/zero-extension.
- Truncation groups in math/fpu/print/media: explicit widths and assertions
  instead of implicit proof by invariants.

Exit: `-Strict` passes with a short review waiver list or the agreed warning
budget; **0 warnings kept as a regression gate**; Slang 0 errors/0 problems and
0 warnings or a documented waiver for the known `p_attach.i`; waivers by class
and reason, no blanket `-Wno-WIDTH`.

### 14.6. Checks after each change batch

1. `run_verilator_lint.ps1` — record total and per-class counts.
2. `run_slang_check.ps1` — 0 errors and 0 problems; record warnings.
3. `run_yosys.ps1` — record the native-frontend limit (`import` in
   `besm6_decoder.sv`); do not call it mapped synthesis.
4. `python -X utf8 -m unittest discover -s tests` — full regression.
5. BEMSH and `NUMBER=10` — compare registers, 32768 words and output with C#.
6. Only after a separate target/library decision — mapped synthesis + STA.

### 14.7. What is already clean

No `LATCH`, `BLKSEQ`, `COMBDLY`, `MULTIDRIVEN`, `UNOPTFLAT`, `UNDRIVEN`,
`CASEINCOMPLETE`, `IMPLICIT` or `%Error` in complete-top lint. No synthesizable
`initial`/`$display`/`$readmem`/file I/O/delay/assertion; the only
`initial`/`$value$plusargs` is in `besm6_media.sv:422-462` behind
`BESM6_SIM_PRELOAD`, and the complete-top `.f` does not define it. Media
attachment has one process owner (`p_attach`); FSM registers have reset. The
media directed test passes; two P0 cases were added.

### 14.8. Explicit non-claims

- `verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.
- No mapped netlist, STA, timing/area closure, CDC/RDC signoff, fmax or power;
  generic cells are not LUT/µm²/silicon area.
- No coverage closure: 36 formal tasks are safety proofs, 8 FAIL are expected
  negative controls; the direct monolithic memory-queue PDR remains UNKNOWN.
- Hosted math/print/media are not historical hardware controllers; guest
  MMIO/DMA ABI is provisional.
- Full native MONSYS OS boot, FPGA/board, pinout, BOM, PCB, electrical
  qualification and certification are out of the current scope.
- E64 microcode finish is stopped and not in the remaining effort; old
  180/184/204/206 lint and old readiness percentages are historical.
- The old optimisation protocol stands: any change that increases CPI/cycles on
  any of the four reference scenarios (`assem`, `b/hello`, `bemsh`,
  `Dhrystone NUMBER=10`) or breaks exactness is reverted; "area for cycles" is a
  separate explicit decision with a recorded baseline.

The decision log, audit and cleanup records are folded here. There is no
separate `decisions.md`; this is the single place for ADR-style decisions,
the read-only audit, cleanup policy/results and deferred work.

## 15. Decision log / audit

Status values: **accepted**, **accepted with limits**, **provisional**,
**deferred**, **rejected**, **superseded**. "Evidence" points to the canonical
document or artifact.

| ID | Decision | Status | Rationale | Evidence |
|---|---|---|---|---|
| D1 | `besm6_soc_complete_top` is the single official SoC integration target | accepted | one contract for source list, TB and tests; slice tops drift otherwise | [`soc.md`](soc.md) §1 |
| D2 | Seven `besm6_soc_*_top` slices and `besm6_dram_ctrl` stay as validation/legacy layers | accepted with limits | they are directed-test layers, not build inputs; deleting them loses regression evidence | [`verification.md`](verification.md) §7 |
| D3 | Golden `besm6_core` + pipeline `besm6_core_pipe` both stay | accepted | golden is the lockstep oracle; pipeline is the performance path; both tested | [`microarchitecture.md`](microarchitecture.md) §1 |
| D4 | Legacy `besm6_mmu` + opt-in `besm6_mmu_paged` both stay | accepted | default 32K direct/identity keeps 13/13 stable; paging is additive | [`soc.md`](soc.md) §5 |
| D5 | Page/sheet size is **1024 words**, 32 sheets; 64-word pages are not used | accepted | matches the original TO and C#/media; 64 words is smaller than an SD sector | [`soc.md`](soc.md) §5.1, §5.4 |
| D6 | Default memory map is 32K direct/identity; paging is opt-in | accepted | 13/13 hosted gate; paged MMU is a separate functional mechanism | [`soc.md`](soc.md) §2 |
| D7 | CPU has no service semantics; extracodes dispatch to a guest vector or an external service | accepted | keeps the ISA boundary exact and the services replaceable | [`soc.md`](soc.md) §4 |
| D8 | C-active (historical ApplyC) renamed to `c_active`; JSON `applyC` stays an external alias | accepted | state, not action; matches the microprogram model; external C# contract unchanged | [`soc.md`](soc.md) §4.5 |
| D9 | Native MONSYS OS boot is **out of scope** (2026-12-01) | accepted | no native media path/OS image; acceptance is hosted boot/job, print and count | [`verification.md`](verification.md) §2.6; [`roadmap.md`](roadmap.md) §12 |
| D10 | Media is a dense model plus an SD backend, not a historical tape controller | accepted with limits | no physical tape hardware; guest-visible E57/E70 semantics preserved | [`soc.md`](soc.md) §2; [`boards.md`](boards.md) §1.2 |
| D11 | `BESM6_EXTERNAL_SERVICES` / `BESM6_NO_HOSTED_MATH` / `BESM6_PRINT_ONLY` / `BESM6_MEDIA_ONLY` are explicit build options | accepted | area/release builds must remove services explicitly and trap, never fake success | [`performance.md`](performance.md) §5.2; [`boards.md`](boards.md) §3.5 |
| D12 | 60B builds the **console-min** (print-only, legacy raw SD); the full FAT+media machine is 138K | accepted | print+SD-menu placement fails on 60B; media alone is 66 943 LUT1-4 | [`boards.md`](boards.md) §5 |
| D13 | OSS HDMI/TMDS is not a working path today; VGA is the OSS fallback | rejected for OSS | measured `clk_5x → FCLKA` routing failure; chipdb lacks HCLK→FCLK pips | [`boards.md`](boards.md) §4.2 |
| D14 | FPU DSP mapping is opt-in (`BESM6_GOWIN_DSP`) and off by default | provisional | measured area win, but `gowin_pack` cannot fuse GW5A DSP cells | [`performance.md`](performance.md) §4 |
| D15 | Dispatcher/multiprogramming is deferred; only a host-side sequential runner exists | deferred | no PCB/context switch/preemption; Phase 0 is batch, not multiprogramming | §17 below; [`verification.md`](verification.md) §6 |
| D16 | One architecture layer = one doc; no per-milestone duplicates | accepted | the 50-file tree had heavy overlap; merge+delete, keep "Sources merged" | [`README.md`](README.md) |
| D17 | The former `status.md` snapshot is folded into `verification.md` §0; detailed documents are canonical per layer | accepted | avoids a second stale status table; one verification document owns both snapshot and detail | [`verification.md`](verification.md) §0 |
| D18 | Historical 02.12 `rtl-status.md` content is folded into `verification.md` with measured classes | superseded | the old absolute "no fmax/area" wording became stale | [`verification.md`](verification.md) §7 |
| D19 | Repo history blobs are not rewritten as part of normal cleanup | deferred | `git filter-repo` rewrites every hash and needs a coordinated re-clone | §16.4 |
| D20 | `fetch-control` experiment is preserved as an unmerged branch/tag, never `-D` | accepted | rejected performance experiment, but evidence should survive | §16.3 |

#### 15.1. Project audit findings

Snapshot: `b6-rtl-ee` @ `90eb26f`, 2026-12-05, isolated worktree
`b6-rtl-ee-audit`. Read-only: no RTL/tests/constraints/docs rewritten; no
synthesis/P&R; only `pytest --collect-only`.

#### 2.1. Inventory

| Metric | Value |
|---|---:|
| Tracked files | **559** |
| Total tracked bytes | **13 686 910 B (13.05 MiB)** |
| `sv/rtl` | 77 `.sv`, 1 344 998 B, 35 383 lines |
| `sv/tb` | 64 `.sv`, 31 393 lines |
| Largest top-level payload | `tapes/` 6.66 MB |
| Binary/generated PNGs | 7 files, 1 154 992 B (1.10 MiB) |
| Packed git objects | 11.54 MiB (+1.31 MiB loose) |

The working tree in the main checkout was much larger (463 MB) because of
ignored build output; that is not tracked content.

| Directory | Files | Bytes |
|---|---:|---:|
| `tapes/` | 8 | 6 662 509 |
| `sv/` | 147 | 2 498 060 |
| `docs/` | 54 | 2 132 000 |
| `tests/` | 67 | 651 137 |
| `synth/` | 86 | 367 834 |
| `tools/` | 18 | 356 054 |
| `fpga/` | 59 | 352 069 |
| `archive/` | 32 | 181 902 |
| `hardware/` | 31 | 173 133 |
| `verilator/` | 26 | 108 960 |
| `hybrid/` | 9 | 106 643 |
| `examples/` | 13 | 58 635 |

**No committed build artifacts at HEAD:** no tracked `.fs`, `.bit`, `.log`,
`.vcd`, `.fst`, `.ghw`, `.pdf`, `.vvp`; `reports/` absent (gitignored); only
`.gitignore`/`.gitkeep` under `fpga/*/logs/`. The 7 PNG diagrams are generated
from checked-in SVGs and referenced by docs, so they are intentional; only
1.15 MB. There is no `package.json`/lockfile for the npm render dependencies —
a reproducibility nit, not a reason to delete images. The tapes (6.66 MB) are
intentional test media; five are in `tapes/manifest.json` with sizes/SHA-256/
tape IDs and `tools/verify_tapes.py` returns all `ok`. One extra
`tapes/transport.24` (6 144 B) is not in the manifest and has no code/doc
reference.

#### 2.2. RTL structure and dead code

- 77 `sv/rtl/*.sv`, 75 unique module names (only `besm6_math.sv` has two
  modules: `besm6_fp_core` + `besm6_math`). Every file has an include guard, so
  double-listing through `include` and `.f` is safe.
- Only 11 `.f` files exist. `sv/rtl/besm6_rtl.f` lists 22 files; **19 of 77
  `sv/rtl` files are in no `.f` at all**. Ten are intentional includes
  (`besm6_core_pipe`, `besm6_fetch_fifo`, `besm6_fpu`, `besm6_fpu_unit`,
  `besm6_guest_mmio`, `besm6_pipe_hazard`, `besm6_pipe_if`,
  `besm6_pipe_mem_if`, `besm6_service_arbiter`, `besm6_service_dispatch`).
  `besm6_dram_ctrl` and the seven SoC slices are test-only/validation;
  `besm6_machine` and `besm6_media_dpi` are simulation-only.
- **No truly orphaned module:** all 75 declarations have at least one
  instantiation somewhere. The "dead weight" is historical build-layer RTL: the
  seven `besm6_soc_*` slice tops and `besm6_dram_ctrl` are not in any `.f` and
  are used only by their own testbenches (~146 KB combined). They are evidence/
  regression layers, not build inputs.

| Pair/family | Verdict | Evidence |
|---|---|---|
| `besm6_core.sv` (golden 4-phase) vs `besm6_core_pipe.sv` (IF/ID/EX/WB) | **Keep both** | board default golden; Tang default `PIPE_CORE=1`; both tested |
| `besm6_fpu.sv` package vs `besm6_fpu_unit.sv` module | **Keep both** | golden uses the package; pipeline includes the retimed unit |
| `besm6_mmu.sv` vs `besm6_mmu_paged.sv` | **Keep both** | `PAGED_MMU=0` default; paged opt-in; both in board filelists |
| `besm6_media_sd_store` vs `besm6_sd_loader_top` vs `besm6_sd_catalog` vs `besm6_drum_store` | **Keep all** | SD page store, FAT menu loader, A200T static catalog, BSRAM drum fallback are different roles |
| `besm6_soc_complete_top` vs seven slices | **Keep complete top; archive slices as tests** | complete top is official; slices are historical incremental tests |
| `besm6_mem_ddr3` + `besm6_gowin_ddr3_word_bridge` | **Keep as documented seam** | placeholder requiring Gowin DDR3 IP; not a working controller |
| `besm6_mem_extsram` / `besm6_drum_store` | **Keep** | external-SRAM and BSRAM fallback seams used by the Tang top |

There is no accidental duplicate module name; 75 names are unique.

**Filelist inconsistency:** `sv/rtl/besm6_rtl.f` is the only `.f` using bare
filenames; every other `.f` uses root-relative paths. It is consumed by
`tools/rtl_sim.py:68-75`, which prepends `sv/rtl`, so the tool path works, but a
direct `iverilog -f sv/rtl/besm6_rtl.f` from the root does not. It also omits the
SoC/peripheral files even though the name suggests the full RTL. Recommended:
rename to `besm6_cpu_services.f` or normalise paths and add a complete list. This
is a structural footgun, not dead code.

#### 2.3. RTL quality scan (static)

- **0** `TODO`/`FIXME`/`XXX` markers.
- **0** `$display`/`$write`/`$dumpfile`/`$monitor`/`$fopen` system tasks in
  synthesizable RTL; `$display` exists only in `sv/tb`/`fpga/.../sim`.
- **0** disabled/commented-out RTL blocks; the 38 matching `// assign|always|if...`
  are prose comments (e.g. "ASSIGN unit"), reviewed by inspection.
- **0** vendor IP files. The only Gowin/vendor primitives are documented
  behavioural seams in `besm6_mem_ddr3.sv`, `besm6_tang_clock.sv`,
  `besm6_hdmi_tx.sv` and the probe files; generated PLL/DVI IP is explicitly not
  committed.
- Large tables are authored constants: `besm6_font8x16.sv` (font ROM, 5.9 KB),
  `besm6_boot_rom.sv` (21 loader/table words), `besm6_math.sv` (192-bit
  fixed-point/atan helpers + service). None has a "generated" header.

#### 2.4. Documentation consistency findings

The best docs (`status.md`, `fpga-profiles.md`, `board-bringup.md`,
`paging-swap.md`) carefully separate verified/measured/estimate/not claimed. The
problems were mostly index/date drift, not false hardware claims.

| Location | Claim | Actual evidence | Severity |
|---|---|---|---|
| `README.md:179` | "359 ran, OK, 6 skipped" (present tense, no date) | `pytest --collect-only` = **432 IDs**; 431 `def test` at `90eb26f` | High |
| `CHANGELOG.md:32` | same 359 under Unreleased | same | High |
| `docs/status.md:62` | 359 (03.12.2026 snapshot) | dated; historically plausible (362 defs at `3f7c59d`), now stale | Medium |
| `docs/regression.md:33-34` | 359 (03.12.2026 snapshot) | dated; stale | Medium |
| `docs/paper-fpga-besm6.md` (multiple) | 359 tests | paper snapshot; should carry a date | Low |
| `docs/paper-besm6-chip.md:556` | 359 (dated 03.12.2026) | explicitly a snapshot | Low |
| `docs/README.md:12` | "three FPGA profiles" | `fpga-profiles.md` defines four (A200T, Zynq, Tang 138K, Tang 60K) | High |
| `docs/README.md:43` | profile summary omits Tang 60K | four profiles | High |
| `CHANGELOG.md:16` | "three boards" | four profiles | High |
| `docs/architecture-diagrams.md:125` | "measured frequency only on ECP5-85F" | Gowin core-only OOC numbers exist | High |
| `docs/diagrams/README.md:72-73` | same "only ECP5-85F" | same | High |
| `docs/README.md:58` | measured level "ECP5, Sky130" | omits Gowin OOC | Medium |
| `docs/README.md:64-65` | `timingStatus`: ECP5/Sky130 measured, Xilinx/Tang/ASIC unknown | Tang core-only OOC fmax is measured, explicitly not board-level | Medium |
| `docs/paper-fpga-besm6.md:39` | abstract "fmax measured only on ECP5" | same paper §10 reports Gowin OOC 20.31 MHz | Medium |
| `docs/rtl-status.md:13-17,189-196` | "no mapped netlist/Liberty/OpenSTA/area/fmax/FPGA bring-up" | contradicted by ECP5 timing, Sky130 area, Gowin core-only P&R | High |
| `docs/rtl-status.md:173-175` | "348 ran, 346 OK, 2 skipped" on `41b89c8` | stale snapshot | Medium |

Correct/good claims (do not "fix"): page geometry is correct and explicit
(5-bit sheet + 10-bit offset = 32×1024; the `besm6.net` 512×64 secondary
description is called out as a contradiction); full-design fit/bitstream/board
fmax is consistently `not claimed`; HDMI is consistently "not working OSS / not
board-tested"; the 13 example names match `git ls-files 'examples/*.dub'`.

The correct replacement wording for the fmax issue: *board-level fmax is not
measured; ECP5 has the only full core-harness measurement; Gowin has core-only
OOC measurements; Xilinx has none.* This consolidation applies that wording in
[`architecture.md`](architecture.md), [`boards.md`](boards.md) and
[`performance.md`](performance.md).

#### 2.5. Tests and CI

`python -m pytest --collect-only -q tests` → **432 tests collected in 0.43 s, 0
collection errors** (431 `def test_*`; the extra ID is one parametrised test in
`test_pnr_harness.py` with two board cases). There is no `pytest.ini`,
`pyproject.toml`, `setup.cfg`, `tox.ini` or `conftest.py`.

CI does not use plain `pytest`: `tools/ci_run.py:79-83` defines a fast subset of
only **three modules** (`test_ci_contract`, `test_monsys_compare`,
`GostDecoderTest`), so ~95 % of collected tests are not CI-gated in fast mode.
`FULL_REQUIRED_PATHS` (`tools/ci_run.py:87-92`) lists external reports needed for
a non-skipping full run.

Skip gates (static analysis; no test run): missing Icarus (~50 files
`skipTest`), missing Yosys (2 mapping tests), missing Verilator (2 lint tests),
missing C# bridge/reference, missing `reports/` (8+1+1 tests always skip on a
clean checkout), opt-in long pipeline runs (`BESM6_PIPE_DUB=1`,
`BESM6_PIPE_DUB_HELLO=1`), missing `tapes/monsys.9` (present). The 03.12 "6
skipped" is plausible only with Icarus, Yosys, Verilator, the C# bridge and
restored `reports/`; a clean checkout skips much more.

Portability/fixture issues: `tests/test_besm6_dub_loader.py:72` hardcodes
`C:\projects\besm6.net`; `test_csharpbridge_native_hardware.py:28` has the same
default (overridable); `test_besm6_boot_copy.py:55` and
`test_besm6_cpu_top.py:164,175` write fixed `%TEMP%` `.vvp` names (collision risk
with parallel agents); `test_besm6_cdc.py` has absolute tool fallbacks;
`tools/detect_tools.ps1:21` hardcodes a user path. Slow tests: 2 h opt-in
pipeline `.dub`; 900 s CDC; several 900 s/300–600 s directed tests. Duplicate
coverage: "elaboration" appears in seven files/classes and
`testbench_covers_acceptance` in four; they cover different tops/slices, which is
deliberate layer-by-layer smoke, not copy-paste.

#### 2.6. Git, branches, worktrees (audit snapshot)

- 30 local branches; 27 feature/doc branches + `master` + the audit branch were
  merged into `master`. **One unmerged: `fetch-control`** at `18a11ae`
  ("Experimental fetch-control: 21.41 MHz, +0.489 CPI on assem; rejected"), 77
  commits ahead. Do not delete with `-D`; archive as a tag.
- Four non-master branches sat exactly at `master` (`docs/area-audit`,
  `feat/flow-opt`, `feat/fpu-dsp`, `feat/sd-stream`); no unique commits.
- **31 worktrees**, ~1.0 GB on disk. Two had uncommitted/untracked work:
  main (`besm6_tang60k_console.f`, `..._console_top.sv`) and `sd-stream`
  (`besm6_sd_spi.sv`, `besm6_media_sd_store.sv`). The table was a report, not an
  instruction; nothing was removed.
- Index: 546 text files are `i/lf`, 13 binary `i/-text`; zero `i/crlf`/`i/mixed`.
  Worktree: all 546 text files are `w/crlf` because `core.autocrlf=true`,
  conflicting with `.editorconfig` `end_of_line = lf`. Zero trailing whitespace
  in tracked `.sv/.py/.md/.ps1/.f/.json/.tcl/.cst/.sdc/.yml`.
- Only three tracked files exceed 500 KB (all tapes). The only licence is MIT.
  Tapes are third-party (attributed in `tapes/manifest.json`) with no separate
  licence statement — a provenance note, not a repo bug. No tracked vendor/
  protected IP.

#### 2.7. Junk/dead/stale classification

Confidence is confidence in the classification, not that deletion is safe.

| Class | Path/area | Evidence | Recommended action | Confidence |
|---|---|---|---|---|
| Junk-ish asset | `tapes/transport.24` | 6 144 B; not in manifest; 0 refs | verify with owner; add or remove with evidence | Medium |
| Junk-ish gap | `fpga/tang60k/probe/` | `run_probe.ps1` writes `.json`/`.fs`/logs; not ignored at audit time | nested `.gitignore` | High |
| Junk-ish gap | root `.gitignore` | no `*.fs`, `*.bit`, `*.rpt`, probe outputs | add patterns | High |
| Orphan doc | `docs/vga-ps2-pinmap.md` | 0 refs then; unique VGA/PS-2 options | archive or link; **not delete** | High |
| Obsolete constraint | `tang138k_placeholder.cst`, `tang60k_placeholder.cst` | not used by current Tcl | archive after docs update | High |
| Obsolete constraint | `tang60k_keyboard_placeholder.cst` | fake pins; referenced by docs | archive or keep as documented placeholder | Medium |
| Experimental constraint | `tang60k_oss_experimental.cst` | valid OSS tokens, not used by scripts | keep (experiment evidence) | Medium |
| Dead in build | `sv/rtl/storage/besm6_dram_ctrl.sv` | not in any `.f`; legacy DRAM top/TB | keep as regression; label "not in board build" | High |
| Dead in build | 7 `besm6_soc_*_top.sv` slices | not in any `.f`; each only its TB | keep as validation slices; add header note | High |
| Structural footgun | `sv/rtl/besm6_rtl.f` | only bare-path `.f`; omits SoC/periph | normalise/rename or add complete list | High |
| Stale doc | `docs/rtl-status.md` | 02.12 absolute claims; 348 tests; "fmax: None" | add historical banner/update | High |
| Stale doc | `CHANGELOG.md` | Unreleased stops at 03.12; "three boards"; 359 | rewrite Unreleased | High |
| Stale doc | `docs/README.md` | "three profiles"; omits 60K; measured class omits Gowin | update index | High |
| Stale doc | `docs/architecture-diagrams.md` | 3 board sections; "freq only ECP5" | add 60K note; fix | High |
| Stale doc | `docs/diagrams/README.md` | "only ECP5-85F" | fix | High |
| Stale doc | `README.md` | 359 tests; omits 60K OOC | update/freeze date | High |
| Inconsistency | paper abstract vs §10 fmax wording | abstract says only ECP5; body reports Gowin OOC | fix abstract; numbers unchanged | Medium |
| Frozen snapshot | `docs/paper-besm6-chip.md` | omits 60K; dated 03.12 with banner | keep; no change | Low |
| Test portability | hardcoded C# repo; fixed `%TEMP%` names | see §15.1 (2.5) | use `BESM6_REFERENCE`/`mkdtemp` | High/Medium |
| CI gap | fast CI = 3 modules; full needs `reports/` | `tools/ci_run.py` | document expected skips/provide fixtures | High |
| Repo hygiene | 29 merged branches; 24+ stale worktrees | `git branch --merged`; `git worktree list` | remove with approval, in order | High |
| History hygiene | deleted 9.5 MB + 5.4 MB + 412 KB blobs | `git rev-list --objects --all` | optional `filter-repo`, planned/backed up | High |
| EOL policy | index LF vs worktree CRLF | `git ls-files --eol`; `autocrlf=true` | align policy or add `.gitattributes` | Medium |

Bottom line: the repository is not a dump. HEAD has no committed bitstreams/
logs/PDFs, the RTL has no TODO stubs or simulation tasks, and hardware claims are
unusually careful. The real problems were **drift and build hygiene**: docs
indices/CHANGELOG lagged the 5 Dec merges; `.gitignore` did not protect
bitstream/probe outputs; clean-checkout tests depended on external `reports/`;
seven historical slices and a DRAM controller stayed as test-only layers; 29
merged branches and 31 worktrees needed housekeeping.

## 16. Cleanup

#### 3.1. Policy

The guiding rule: **archive or verify, do not delete blindly**. Specifically:

- Do not use `git clean -fdx` — it would delete `reports/`, local tapes, build
  caches and other agents' untracked work.
- Do not use `git worktree remove --force` unless the tree is dirty for a known
  reason.
- Do not `git branch -D fetch-control` — unmerged experiment; tag it first.
- Do not `git filter-repo` as part of normal cleanup — it rewrites every hash.
- Remove a worktree first, then delete the merged branch with `git branch -d`
  (lower-case refuses unmerged commits).
- Only after no other agent is using the affected worktree.

Recommended `.gitignore` additions (applied in cleanup): `*.fs`, `*.bit`,
`*.rbf`, `*.rpt`, `*.sof`, `*.dcp`, `*.jou`, `*.str`, `.Xil/`, `obj_dir/`,
`*.gch`, `docs/diagrams/*.pdf`, `fpga/tang60k/probe/*.fs`,
`fpga/tang60k/probe/*.json`, editor/OS temp files. Verify without staging with
`git check-ignore -v`.

Documentation-only fixes recommended by the audit: date or update the 359 test
count; update the four-profile list; add Gowin OOC to the measured class; fix
the "only ECP5" wording; add a historical banner to `rtl-status.md`; fix the
paper abstract wording (numbers unchanged). This consolidation performs the
link/structure part; the frozen papers keep their own dated numbers.

Archive, do not delete: `docs/vga-ps2-pinmap.md` (now merged into
[`boards.md`](boards.md) §2.5); stale placeholder CSTs (after updating the Tcl/
doc mentions); `tapes/transport.24` after identifying it; `fetch-control` as a
tag. Keep `tang60k_oss_experimental.cst` as valid experiment evidence.

Do-not-delete list: tapes + manifest; 13 `examples/**/*.dub`; diagram SVG/PNG;
`rtl-status.md` historical evidence (now folded into `verification.md`);
`archive/**`; chip specs; `synth/sta/results.txt`; both MMU and both core/FPU
implementations; DRAM/SoC slices; DDR3/external-SRAM seams; placeholder CSTs
until docs are updated; `besm6_rtl.f` (consumed by tools/tests); gitignored
`reports/`; `fetch-control`.

#### 3.2. Executed cleanup (`chore/repo-cleanup`, 2026-12-06)

Base `a3dd2c9`. Worktree `b6-rtl-ee-cleanup`. Scope: conservative tracked-junk
cleanup plus removal of obvious generated/ignored junk from the main checkout.
No worktree/branch created, moved, removed or deleted; `.git` not modified by
hand.

| Result | Value |
|---|---:|
| Tracked files deleted | **0** (0 bytes) |
| Tracked files modified/added | `.gitignore`, cleanup report |
| Tracked content before | 608 files, **14 123 399 B** (13.47 MiB) |
| Tracked content after | 609 files, **14 140 182 B** |
| Untracked/ignored junk removed from main | **178 files, 17 801 060 B** (16.98 MiB) |
| Main working tree (excl. `.git`) before | 1 006 files, 1 347 572 873 B (1 285.15 MiB) |
| Main working tree (excl. `.git`) after | 828 files, 1 329 771 813 B (1 268.17 MiB) |
| Worktrees touched | **0** (29 listed only) |
| Branches touched | **0** (41 listed only) |
| Empty directories found | 0 |

Removed (untracked/gitignored, machine-regenerable): `tests/__pycache__/`
(80 files, 1 343 060 B), `tools/__pycache__/` (17, 487 795 B),
`archive/microcode/asm/__pycache__/` (1, 21 264 B), `.pytest_cache/` (5,
14 519 B), `tools/CSharpBridge/obj/` (39, 516 890 B),
`tools/CSharpBridge/bin/` (36, 15 417 532 B) — total **178 files /
17 801 060 B**.

Tracked cleanup: **none**. At this HEAD `git ls-files` has no `*.fs`, `*.bit`,
`*.rbf`, `*.rpt`, `*.log`, `*.vcd`, `*.fst`, `*.ghw`, `*.vvp`, `*.pdf`; only
`.gitignore`/`.gitkeep` under `fpga/*/logs/`, `synth/*/logs/`,
`archive/synth/*/logs/`. A SHA-256 content-duplicate scan found only four
identical 16-byte `logs/.gitignore` files (intentional per-directory plumbing).
No empty directories, no `*.tmp`/`*.bak`/editor/OS metadata/`__pycache__`
tracked.

`.gitignore` changes were future-proofing only: `docs/diagrams/*.pdf`; Quartus/
Vivado/Verilator outputs (`*.rbf`, `*.sof`, `*.dcp`, `*.jou`, `*.str`, `.Xil/`,
`obj_dir/`, `*.gch`); editor/OS/temp (`*~`, `*.swp`, `*.swo`, `*.tmp`, `*.bak`,
`*.orig`, `*.rej`, `.DS_Store`, `Thumbs.db`, `desktop.ini`). `git ls-files -ci
--exclude-standard` reports only two pre-existing entries
(`fpga/tang138k/logs/.gitignore`, `fpga/tang60k/logs/.gitignore`), which are
tracked but "ignored" because the root `fpga/*/logs/` rule is redundant with
their nested rules. No new tracked file became ignored.

Kept but suspicious (human decision): `tapes/transport.24`;
`tang138k_placeholder.cst`, `tang60k_placeholder.cst`,
`tang60k_keyboard_placeholder.cst` (obsolete/documented, `fpga/*.cst` protected);
`docs/vga-ps2-pinmap.md` (no longer an orphan at this HEAD; referenced by
`tang60b-bringup`, `tang60b-final-plan`, `vga-board` and two CST comments);
`docs/rtl-status.md`; `docs/cleanup-plan.md`; `docs/project-audit.md`; diagram/
image PNGs; `synth/sta/results.txt`.

Large ignored build trees left for human: `verilator/build/` (288 511 254 B);
four Tang P&R directories (166–235 MB each); `archive/synth/.../artifacts/`
(55 761 726 B); `fpga/*/logs/*.vvp`/`*.log` (tens of MB); `tapes/local/`
(327 680 B); `besm6_disk.bin`/`besm6_drum.bin` (327 680 B each).

Repository-health note (not fixed): `git count-objects -v` in the main checkout
printed several `warning: no corresponding .pack` messages — `.git/objects/pack`
has `.idx` files without matching `.pack` (2 valid packs, ~7 orphan `.idx`).
Git commands work; this looks like an interrupted/concurrent repack. `.git` was
not touched; a human should verify and run a single `git gc`/`git repack` when no
agents are active.

#### 3.3. Worktree/branch policy (not executed)

Clean, merged worktrees may be removed one at a time, then merged branches
deleted with `git branch -d`. Do **not** remove: main (untracked console files),
the active audit/cleanup worktree, `b6-rtl-ee-fetch` (`fetch-control` unmerged),
`b6-rtl-ee-sd-stream` (uncommitted streaming-SD work), and the five dirty
worktrees identified later (`60k-min`, `arrow-menu`, `debug-mem`, `font128`,
`native-monsys`). Preserve `fetch-control` as `git tag archive/fetch-control`
before any deletion.

#### 3.4. History and EOL

Deleted blobs still in `master` ancestry: `sv/generated/composite/besm6_gate_machine.sv`
(9.5 MB), `tools/GeneratedGateSim/Generated.cs` (5.4 MB),
`synth/soc/logs/...vvp` (412 KB). `git gc` cannot remove them while commits are
reachable. Optional only: back up, then `git filter-repo --invert-paths --path
sv/generated --path tools/GeneratedGateSim --path synth/soc/logs`; this rewrites
every hash and requires a coordinated re-clone. Not recommended as normal
cleanup.

EOL: index LF vs worktree CRLF (`core.autocrlf=true`) conflicts with
`.editorconfig` `end_of_line = lf`. Choose one policy (set `autocrlf=false` or
change `.editorconfig` to CRLF for Windows) and add explicit binary rules for
tape extensions if desired.

## 17. Deferred / experimental: dispatcher

Status: **design note only** (baseline `2760650`, branch
`docs/dispatcher-design`). No RTL change, synthesis or P&R. This is a design for
a later supervisor/dispatcher seam, not an implementation.

#### 4.1. Why the current machine stops

A `.dub` becomes one COSY-encoded `NAME.JOB`, and the RTL loader moves it to
media drum 1 (`0x008000`). The loader writes exactly `word_count_i` words at
`dest_word_base_i`, has no relocation and no concept of a second job; the menu
may retain up to three visible `*.JOB` entries but streams only the selected
one. After `menu_done_o` the SD card is handed to `besm6_media_sd_store` and the
menu flow is over.

Two terminal paths: `*74` extracode (`is_halt`, `halt_o`, sticky `halted_q` at
RETIRE) and `STOP` (octal `0330`, decoder `halted_o`, same latch). Once
`halted_q` is set, fetch is suppressed and only `rst`/`clear_i` clears it.
`clear_i` is not a task switch: it also clears architectural registers, MMU/PTE
state and control counters; there is no "resume after halt".

`besm6_supervisor` is a policy/status block, not a scheduler: native/hosted
profile, 80-bit service bitmap, privilege + saved privilege, 4-entry fault log.
It owns no CPU state, no task table. There is no PCB, ready queue, wait queue,
semaphore table or quantum. `irq_ctrl`, `timer`, `mmu` and `xc_wrapper` provide
seams but no block connects them into a scheduler. The machine can run one job
and stop, or run one job for a bounded retire count in a TB. It cannot start a
second job, save/resume, preempt on a timer, overlap blocked I/O, or protect one
job from another.

#### 4.2. Historical reference (secondary)

The `besm6.net` book describes "Дубна" (1968, early monitor, batch, no
multiprogramming/protection) and ДИСПАК (1972+, supervisor for external/
internal/program interrupts, context switch, memory allocation, scheduling;
up to **4 concurrent tasks**, round-robin quantum ~**100 ms**, up to **8 priority
levels**, ready/wait queues, semaphores/events, async I/O and spooling). The
classic PCB save list is `A, Y, R, C, K, I0..I15` (project `M0..M15`; `M0` is
constant zero, `M15` stack pointer). These are historical targets, not
requirements for the first RTL prototype.

#### 4.3. Existing seams

| Block | Today | Reusable seam | Missing for a dispatcher |
|---|---|---|---|
| `besm6_supervisor` | profile, privilege + saved, 80-bit service bitmap, 4-entry fault log | profile/privilege, absence/unknown-opcode traps, fault log | no CPU state/task table; in complete top decisions are observational and `privileged_o` is not wired to CPU/MMU; hosted wrapper has a second instance; fault log global |
| `besm6_irq_ctrl` | 8 async levels, 2-flop sync, sticky rising pending, per-source mask, fixed priority bit 7→0, `vector=base+index`, one-cycle ack | timer/I/O entry, vector decode, mask, ack | only source 0 wired in complete top; no per-source priority/vector table/nested stack/task ID; bridge and SoC each latch/ack |
| `besm6_timer` | 48-bit free-running, compare, sticky match/IRQ, clear/enable/ack | quantum timebase, preemption | no auto-reload/periodic mode; a compare in the past does not fire until wrap; software/hardware must rearm; real timer is `0xFF0C00`, not bridge `0xFF0300` |
| `besm6_mmu` | 32×1024, 13-bit PTE, 64 entries, bypass, ROM window | per-page assignment/protection, supervisor pages, ROM | no present/modified/referenced, no fault, no per-task map/ASID; CSR ports are top-level, not guest MMIO |
| `besm6_mmu_paged` | 32 PTEs, RP0..RP7, RZ0..RZ3, fault cause/address | faulting pages, dirty/reference bits, per-task map, swap hook | no ASID/task banks; two instances = two PTE copies (ref/mod OR-merge); fault is a sticky SoC latch cleared only by `clear_i`, no W1C/ack; no swap policy |
| `besm6_xc_wrapper` | hosted math/print/media, `*77` MMIO, traps, halt, vectors | extracode dispatch, service-present policy, `*77` 24-bit MMIO, guest vectors | no supervisor-call/task-completion ABI; services are blocking (CPU waits for `ext_done`), so no I/O overlap; privilege outputs not connected |
| `besm6_periph_bridge` | 24-bit MMIO at `0xFF0000`, CSR windows, request ports | CSR/MMIO, mask/pending/vector, UART/timer requests | real MMU CSR and SoC IRQ mask are top-level, not driven by the bridge; only one external IRQ reaches the SoC; no doorbell/queue; narrow-CSR byte-lane care |
| `besm6_uart` | 8N1 TX/RX, divider, status, frame error | console I/O; RX byte can be latched | no FIFO, no RX IRQ line to the controller, no non-blocking console driver |
| `besm6_media` + sd store | E70 drum/disk, 6 bytes/word, page cache, base sector; page 12 sectors, E70 sector 3 | media image/page transfer, future swap backend | E70 is blocking, no completion IRQ/per-task queue; SD handoff race is a separate fix; real-card latency/removal not modelled |
| boot ROM/loader | copies 21 words, releases at `K=1032`; writes one job to drum 1 | boot entry/job media format | no configurable boot image, job table, relocation or multi-job load |

Two integration gaps change the phase plan:

1. **The real MMU CSR is not guest-programmable in the complete top.**
   `besm6_soc_complete_top` drives the fetch/data MMUs from top-level
   `mmu_csr_*`/`pte_we_i`/`rp_we_i`/`rz_we_i` ports. The bridge's `0xFF0200`
   MMU window is a separate register model; a guest OS cannot change the live
   page map through `*77`.
2. **Supervisor privilege is not fully wired.** CPU decode privilege is
   `privileged_eff = privileged_i | irq_active_q | (sup_mode != 0)`, but
   `mmu_supervisor = mmu_supervisor_i | privileged_i | irq_supervisor_o`; an
   extracode vector handler does not automatically satisfy a supervisor-only
   page. `besm6_supervisor`/wrapper `privileged_o` are observational/
   unconnected, so the saved privilege is not what the MMU sees; IRQ entry
   reports `irq_supervisor_o`, but not every trap uses IRQ entry.

#### 4.4. PCB model (proposed)

A PCB is valid only at an **instruction boundary after RETIRE**, when all memory
effects of the previous instruction completed. Do not save mid-instruction,
mid-store, or with a speculative fetch outstanding. Fields: `tid` (2–3 bits;
4 tasks historical), `state` (3: free/ready/running/wait-io/wait-sem/done/
fault), `priority` (3; 8 historical levels, start with 4), `quantum_remaining`
(24–48), `K` (15), `H` (1), `C` (15), `c_active` (1), `A` (48), `Y` (48),
`R` (6), `M1..M15` (15 each; `M0` no storage), `ApplyC`/flags, supervisor/
privilege state, MMU map/ASID or RP/RZ bank, IRQ mask/pending view, fault/trap
state. The PCB is tiny (~1 kbit); the binding constraint is the working-set
memory, not the PCB.

#### 4.5. Phased plan

**Phase 0 — host-side multi-job batch runner (not multiprogramming).** Run
several `.dub` sequentially on the hosted path with no RTL change; fresh process
per job; report `RETIRE_OK`/`MEMORY_OK`/`OUTPUT_OK`/STOP/output. FPGA cost **0
LUT/FF/BSRAM**. Honest limit: batch script, not a dispatcher; proves packaging/
result isolation, not multiprogramming. (Implemented as
`tools/run_jobs.py`; see [`verification.md`](verification.md) §6.)

**Phase 1 — cooperative context switch on extracode/trap.** Guest supervisor
stub in supervisor pages (or a test-only kernel) with a PCB table, save/restore
using `ATX/XTA/YTA/RTE/XTR/ATI/VJM+UJ/IJ`, ready queue round-robin; `YIELD` SVC
(`*63` native vector or agreed opcode) and `EXIT`; a `halt_to_trap` gate so
`*74`/`STOP` enters the dispatcher; optional Phase-1b CSR for arbitrary `K/H` and
`C/c_active` (otherwise the ABI is restricted to `H=0`, `c_active=0` switch
points). Cost estimate: trap/ABI gate ~0.1–0.3k LUT, <0.5k FF, 0 BSRAM; kernel/
stub ~0.5–2K words of main memory (~2–6 % of 32K); 60K fits in existing 32K and
leaves 22 spare BSRAM; 138K comfortable. Honest limit: a non-yielding task
monopolizes the machine; no preemption/I/O overlap/hard isolation; proves
context round-trip, not fairness.

**Phase 2 — preemptive timer quantum + I/O interrupts.** Exact context save/
restore (`ctx_we/ctx_resume` or software save + minimal `K/H/C/c_active/
privilege` CSR); PCB storage for 4 tasks; per-task MMU map/RP-RZ bank (or a
documented 32-write reload); per-task IRQ mask/quantum; wire the real timer IRQ
through the controller, rearm/ack correctly; wire at least one non-timer source
(UART RX and/or media completion); non-blocking I/O request/completion (if E70
stays blocking, preempt CPU-bound tasks but do not claim I/O overlap); idle path
(`wfi`/halt-until-interrupt or documented spin); per-task page-fault ack, not
`clear_i`. Cost estimate: dispatcher FSM/muxing ~0.5–1.5k LUT; PCB/context muxing
~1–2k LUT and 2–6k FF if FF-based, or 1–2 BSRAM if banked; per-task MMU bank
4×32×13 = 1 664 bits (legacy) or 4×32×16 = 2 048 bits (paged), ~1 BSRAM and
~0.5–1k LUT, or a 32-write reload per switch; IRQ/timer/queue glue ~0.2–0.5k
LUT. 60K: ~18–21 BSRAM remain before video/SD; a dispatcher-only build is
feasible, a full SoC with video/SD/4 tasks is tight. 138K: 64K uses 192, leaving
148 BSRAM; comfortable; 128K needs external SRAM/DDR3. Honest limit:
"preemptive" is not real-time; the timer is a cycle counter, SD latency is not
modelled, no timing signoff, and a broken driver/stuck interrupt can still be
unfair.

**Phase 3 — native OS boot (blocked).** Blocked by: C# has no native disk 24/
drum 17/job-drum media path (native E70 goes to an unpopulated guest vector);
complete-top MMU CSR and SoC IRQ mask are not guest-programmable and supervisor
privilege is not fully wired; no native OS image, multi-job boot loader or tested
swap policy. Needed: hardware-mode E70/native media service, native media
configuration for disk 24/drum 17/job drums, bootstrap hook for the OS image,
real MMU/IRQ/privilege CSR paths, loader/job table. This is a separate project,
not a dispatcher-only change. 32K is not realistic; use 64K/128K or SD swapping
with a real policy; on 60K (32K only) this phase is not realistic; on 138K use
64K on-chip or 128K external. No estimate beyond "significantly larger than
Phase 2".

#### 4.6. Feasibility summary

| Profile | Main memory | BSRAM | Dispatcher implication |
|---|---|---:|---|
| Tang 60K | 32K | 96/118 used (~81 %) | 22 free. A 32K machine with an ~8K-word kernel leaves ~24K for jobs/buffers; 2–4 small tasks plausible, full DISPAK + 4 real jobs not. No 64K on-chip. |
| Tang 138K | 32K/64K on-chip; 128K external | 340 total; 32K=96, 64K=192, 128K=384 > 340 | 64K leaves 148 BSRAM and is the realistic minimum for OS + several tasks; 128K needs external SRAM/DDR3. |
| A200T | 32/64/128K | 13.1 Mb | 128K×48 = 6.29 Mb fits; good dispatcher target. |
| Zynq-7020 | 32/64K BRAM; 128K external | ~4.9 Mb | 128K needs external SRAM/PS DDR. |

A resident task needs code/data/stack; the PCB is ~1 kbit. The binding constraint
is the working set: 32K with an 8K kernel leaves ~24K; four 6K tasks barely fit
with no I/O buffers; 64K is much more comfortable. SD swapping is mechanically
possible (page 1024 words = 12 sectors, E70 sector 3), but slow, with a known
page-cache handoff race; not a substitute for resident memory in a first
prototype. A 48-bit timer at 33 MHz wraps after ~99 days, so a 100 ms quantum
(3.3M cycles) has headroom; simulation should use a much smaller quantum
(1k–1M cycles). A retired-instruction quantum may be more portable across the
golden and pipeline cores, but there is no hardware retired-compare interrupt;
the timer is the available source.

#### 4.7. Dispatcher non-claims

No RTL dispatcher/PCB/queue/scheduler; no guest OS/supervisor/kernel image; no
RTL change; no synthesis/P&R/timing/area/fmax/BSRAM fit; no native OS boot,
native MONSYS boot or multi-job native boot; the current loader cannot load/run
more than one job; `*74`/`STOP` does not resume or schedule another task; the
current supervisor does not provide CPU privilege, memory isolation or a task
table; the historical DISPAK numbers are not exact primary-source requirements;
resource estimates are not measured; no real SD behavior/hot-plug/timing/
endurance; no security/fairness/real-time/priority-inversion guarantees.

The concrete next step remains Phase 0 (host-side sequential runner with per-job
evidence); Phase 1 should be a two-task cooperative prototype with an explicit
ABI and a small `halt_to_trap`/context seam, before any claim of preemptive
multiprogramming.

## Sources merged

- `docs/besm6-fpga-plan.md` — authoritative phases 0–12, profiles, critical
  path, risks, acceptance matrix and next actions; **Phase 13** (final
  integration and simulation screens) is added here as the closing phase.
- `docs/roadmap.md` — old status snapshot, Definition of Done, F/N/M/Q/S/H
  gates, effort estimate, verification-first principles and P0–P2 quality
  backlog, retained as §11–§14.
- `docs/project-audit.md`, `docs/cleanup-plan.md`, `docs/cleanup-report.md` —
  audit findings, cleanup policy and executed cleanup; folded into §15–§16.
- `docs/dispatcher-design.md` — deferred dispatcher/PCB/phases; folded into
  §17.
