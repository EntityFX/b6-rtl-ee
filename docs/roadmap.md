# Roadmap: 13 phases, gates and quality backlog

**Authoritative plan: the 12-phase FPGA programme below.** It supersedes the
older RTL/SoC roadmap; the old quality/effort backlog is kept as a secondary
section (§14) because it still governs RTL acceptance. This is an engineering
acceptance plan, not a date promise, not a performance measurement and not a
synthesis report.

> **Status update 2026-12-03/05.** FPGA profiles A200T/Zynq/Tang and the paged
> MMU are present; ECP5 timing, Gowin core-only OOC, Sky130 area and the 60B
> console fits are measured. Current evidence matrix — [`status.md`](status.md).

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

## Sources merged

- `docs/besm6-fpga-plan.md` — authoritative phases 0–12, profiles, critical
  path, risks, acceptance matrix and next actions; **Phase 13** (final
  integration and simulation screens) is added here as the closing phase.
- `docs/roadmap.md` — old status snapshot, Definition of Done, F/N/M/Q/S/H
  gates, effort estimate, verification-first principles and P0–P2 quality
  backlog, retained as §11–§14.
