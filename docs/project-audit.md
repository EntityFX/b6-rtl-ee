# Project audit — `b6-rtl-ee` @ `90eb26f` (2026-12-05)

**Status:** read-only audit. Work was done in the isolated worktree
`C:\projects\b6-rtl-ee-audit` on branch `docs/project-audit`. No RTL, tests,
constraints, or existing documents were rewritten. No synthesis or P&R was
run; the only test command used was `pytest --collect-only`.

**Method:** `git ls-files`, `git ls-files --eol`, `git rev-list --objects`,
`git worktree list`, `git branch --merged`, size/extension inventories,
module-instantiation grep, `pytest --collect-only -q tests`, and static reads
of the docs. Tool availability on this host was checked without running the
tools: `iverilog`, `vvp`, `verilator`, `yosys`, `sby`, `slang`, and
`nextpnr-himbaechel` are **missing**; `dotnet` and `C:\projects\besm6.net` are
present; `reports/` is absent (gitignored).

> **Snapshot note (same day, after the audit).** While this report was being
> written, `master` advanced from `90eb26f` to `a13f860` (merge of
> `docs/area-breakdown.md` from `docs/area-audit`). That commit is outside
> this snapshot. All counts, line numbers and worktree states below refer to
> `90eb26f` as instructed; re-run the inventory if you need `a13f860`.

---

## Executive summary

1. **HEAD is small and clean.** 559 tracked files, 13.05 MB total. There are
   **no tracked** `.fs`, `.bit`, `.log`, `.vcd`, `.fst`, `.ghw`, `.pdf`, or
   `.vvp` files. The 7 tracked PNGs are generated diagrams, but they are
   referenced by the docs and are intentional; only 1.15 MB.
2. **No truly orphaned RTL module.** All 75 module declarations have at least
   one instantiation somewhere. The “dead weight” is historical *build-layer*
   RTL: seven `besm6_soc_*` slice tops and `besm6_dram_ctrl` are not in any
   `.f` filelist and are used only by their own testbenches (about 146 KB
   combined). They are evidence/regression layers, not build inputs.
3. **The main documentation is honest about fit/fmax/board status**, but some
   current-state documents lag the code: “359 tests” is now 431 test functions
   / 432 pytest IDs; “three FPGA profiles” is now four (Tang 60K); “fmax only
   on ECP5” is contradicted by the measured Gowin core-only OOC results;
   `rtl-status.md` still contains absolute “no area/fmax/FPGA bring-up”
   statements from 02.12.
4. **Two concrete hygiene risks:**
   - `.gitignore` does **not** ignore `*.fs`, `*.bit`, `*.rpt`, or the outputs
     of `fpga/tang60k/probe/run_probe.ps1`. A local probe/P&R run can leave
     bitstreams and routed JSON in the tree.
   - The full test suite depends on gitignored `reports/` fixtures. On a clean
     checkout those tests skip; CI-fast intentionally runs only three modules.
5. **Git is cluttered, not broken.** 31 worktrees, 27 merged feature/doc
   branches (plus `master` and this audit branch), one rejected-but-unmerged
   branch (`fetch-control`), and two worktrees with
   uncommitted/untracked work (main and `sd-stream`). History also contains
   large generated blobs that were deleted later (9.5 MB SV dump, 5.4 MB C#
   dump, a 412 KB `.vvp`). **No branch, worktree, or file was deleted.**

No current tracked file is provably “junk” in the sense of being both unused
and unreproducible. The weakest candidates are historical/experimental files;
they should be archived or verified, not deleted blindly.

---

## 1. Inventory

### 1.1 Totals

| Metric | Value |
|---|---:|
| Tracked files | **559** |
| Total tracked bytes | **13,686,910 B (13.05 MiB)** |
| `sv/rtl` | 77 `.sv`, 1,344,998 B, 35,383 lines |
| `sv/tb` | 64 `.sv`, 31,393 lines |
| Largest top-level payload | `tapes/` 6.66 MB |
| Binary/generated PNGs | 7 files, 1,154,992 B (1.10 MiB) |
| Packed git objects | 11.54 MiB (plus 1.31 MiB loose) |

The working tree in the main checkout is much larger (463 MB) because of
ignored build output; that is not tracked content.

### 1.2 Size by top-level directory

| Directory | Files | Bytes |
|---|---:|---:|
| `tapes/` | 8 | 6,662,509 |
| `sv/` | 147 | 2,498,060 |
| `docs/` | 54 | 2,132,000 |
| `tests/` | 67 | 651,137 |
| `synth/` | 86 | 367,834 |
| `tools/` | 18 | 356,054 |
| `fpga/` | 59 | 352,069 |
| `archive/` | 32 | 181,902 |
| `hardware/` | 31 | 173,133 |
| `verilator/` | 26 | 108,960 |
| `hybrid/` | 9 | 106,643 |
| `examples/` | 13 | 58,635 |

### 1.3 Largest 30 tracked files

| Bytes | Path |
|---:|---|
| 2,605,056 | `tapes/librar.37` |
| 1,966,080 | `tapes/librar.12` |
| 1,769,472 | `tapes/monsys.9` |
| 215,062 | `docs/diagrams/07-pipeline.png` |
| 208,585 | `docs/diagrams/01-general-soc.png` |
| 177,742 | `docs/diagrams/06-processor.png` |
| 172,032 | `tapes/bemsh.739` |
| 166,539 | `docs/diagrams/05-tang138k.png` |
| 150,031 | `docs/paper-fpga-besm6.md` |
| 141,769 | `docs/diagrams/04-zynq7020.png` |
| 141,312 | `tapes/b.7` |
| 137,638 | `docs/diagrams/03-a200t.png` |
| 123,726 | `sv/rtl/besm6_core_pipe.sv` |
| 123,149 | `sv/tb/besm6_media_tb.sv` |
| 117,711 | `sv/rtl/besm6_media.sv` |
| 107,657 | `docs/diagrams/02-address-paging.png` |
| 100,935 | `sv/tb/besm6_core_pipe_lockstep_tb.sv` |
| 83,230 | `docs/paper-besm6-chip.md` |
| 72,344 | `sv/rtl/besm6_math.sv` |
| 68,323 | `sv/rtl/besm6_soc_complete_top.sv` |
| 66,719 | `tests/test_besm6_xc_wrapper.py` |
| 60,355 | `tools/dub_regression.py` |
| 58,923 | `sv/tb/tb_besm6_flow_control.sv` |
| 58,816 | `sv/rtl/besm6_xc_wrapper.sv` |
| 49,095 | `sv/rtl/besm6_video_text.sv` |
| 48,300 | `sv/rtl/besm6_core.sv` |
| 48,206 | `tools/mixed_output_compare.py` |
| 47,449 | `sv/rtl/besm6_print.sv` |
| 45,323 | `sv/tb/tb_besm6_soc_monsys.sv` |
| 43,431 | `docs/dispatcher-design.md` |

### 1.4 Committed build artifacts

**None at HEAD.** Specifically:

| Class | Tracked at HEAD? | Evidence |
|---|---|---|
| Gowin `.fs` / Xilinx `.bit` | No | `git ls-files '*.fs' '*.bit'` is empty |
| Logs / VCD / FST / GHW | No | `.gitignore` covers them; no tracked matches |
| PDFs | No | 5 PDFs exist only in history (deleted diagram exports) |
| `.vvp` / simulation output | No | one historical `.vvp` exists only in an ancestor commit |
| Build reports | No | `reports/` is gitignored and absent |
| `logs/` directories | Only `.gitignore` / `.gitkeep` | `fpga/*/logs/`, `synth/formal/logs/`, etc. |
| JSON | Yes, but data | 20 chip specs, `tapes/manifest.json`, `target.example.json`, `e64_finish.json` |
| PNG | Yes, generated diagrams | `docs/diagrams/*.png`, 7 files, referenced by docs |
| `.dub` | Yes, 13 inputs | `examples/**/*.dub`, 58.6 KB total |
| `synth/sta/results.txt` | Yes | Captured Sky130 area evidence with tool version and SHA-256 |

The PNG diagrams are generated from the checked-in SVGs
(`docs/diagrams/gen_svgs.py` + `render.js`). They are **intentional committed
output** because GitHub renders PNG reliably; there is no `package.json` or
lockfile for the npm dependencies, so regeneration is documented but not
pinned. This is a reproducibility nit, not a reason to delete the images.

The tape images (`tapes/*.9`, `.12`, `.37`, `.739`, `.7`) total 6.66 MB and are
intentional test media. Five are listed in `tapes/manifest.json` with sizes,
SHA-256 and tape IDs, and `tools/verify_tapes.py tapes` returns all `ok`.
One extra file, `tapes/transport.24` (6,144 B), is **not** in the manifest and
has no code/doc references; see §6.

### 1.5 `.gitignore` gaps (verified with `git check-ignore`)

| Pattern / path | Currently ignored? | Risk |
|---|---|---|
| `fpga/tang60k/probe/tmds_pll.fs` | **No** | `run_probe.ps1` writes `.fs`, `.json`, `.log` into `probe/` |
| `fpga/tang60k/probe/tmds_pll_probe.json` | **No** | routed/packed netlist can be committed by `git add .` |
| `synth/foo.bit` | **No** | Xilinx bitstreams are not covered |
| `synth/foo.rpt` | **No** | timing/utilization reports are not covered |
| `docs/diagrams/01-general-soc.pdf` | **No** | old PDF export could return |
| `fpga/*/logs/*` | Yes | nested `*` ignore files |
| `synth/complete/constraints/generated/*` | Yes | nested `*` ignore file |
| `archive/synth/*/logs/*` | Yes | nested ignore files |

Recommended additions are in `docs/cleanup-plan.md`. The global ignore file
does cover `*.log`, `*.vcd`, `*.fst`, `*.ghw`, `*.vvp`, `*.bin`, `reports/`,
`scans/`, and `tapes/local/`.

### 1.6 Repository history (not current junk)

`git rev-list --objects --all` shows large **deleted** artifacts that still
inflate clone history:

| Uncompressed | Path | Last visible commit |
|---:|---|---|
| 9,592,349 B | `sv/generated/composite/besm6_gate_machine.sv` | deleted in `164e2fb` |
| 5,468,192 B | `tools/GeneratedGateSim/Generated.cs` | deleted in `d43d45c` |
| 412,502 B | `synth/soc/logs/besm6_soc_elab_20261130-183523.vvp` | deleted in `e362410` |
| 239,294 B total | 5 `docs/diagrams/*.pdf` | removed earlier |
| 3,854,729 B total | 23 revisions of the 7 diagram PNGs | regenerated repeatedly |

All deleted blob commits are ancestors of `master`, so a shallow clone does
not avoid them; they are in the packed history. Cleaning this requires a
history rewrite (`git filter-repo`) and coordination; it is **not** a
normal cleanup step. See §7, P3.

---

## 2. RTL dead code, duplication, and structure

### 2.1 Filelist coverage

There are 77 `sv/rtl/*.sv` files and 75 unique module names (the only
multi-module file is `besm6_math.sv` with `besm6_fp_core` + `besm6_math`).
Every `.sv` file has an include guard, so double-listing through `include`
and `.f` is currently safe.

Only 11 `.f` files exist. `sv/rtl/besm6_rtl.f` lists 22 files; the board and
complete filelists list more. **19 of 77 `sv/rtl` files are in no `.f` at all**:

| File | Why it is absent | Classification |
|---|---|---|
| `besm6_core_pipe.sv` | included by `besm6_cpu_top_pipe.sv` | intentional include |
| `besm6_fetch_fifo.sv` | included by `besm6_core_pipe.sv` | intentional include |
| `besm6_fpu.sv` | included by `besm6_pkg.sv` (package) | intentional include |
| `besm6_fpu_unit.sv` | included by `besm6_core_pipe.sv` | intentional include |
| `besm6_guest_mmio.sv` | included by `besm6_soc_complete_top.sv` | intentional include |
| `besm6_pipe_hazard.sv` | included by `besm6_core_pipe.sv` | intentional include |
| `besm6_pipe_if.sv` | included by `besm6_core_pipe.sv` | intentional include |
| `besm6_pipe_mem_if.sv` | included by `besm6_core_pipe.sv` | intentional include |
| `besm6_service_arbiter.sv` | included by `besm6_soc_complete_top.sv` | intentional include |
| `besm6_service_dispatch.sv` | included by `besm6_xc_wrapper.sv` | intentional include |
| `besm6_dram_ctrl.sv` | only `besm6_soc_dram_top` + `tb_besm6_dram` | **test-only legacy** |
| `besm6_machine.sv` | hosted simulation top | **simulation-only top** |
| `besm6_media_dpi.sv` | Verilator/DPI boundary | **simulation-only** |
| `besm6_soc_boot_top.sv` | only `tb_besm6_soc_boot` | **test-only slice** |
| `besm6_soc_dram_top.sv` | only `tb_besm6_soc_dram` | **test-only slice** |
| `besm6_soc_full_top.sv` | only `tb_besm6_soc_full` | **test-only slice** |
| `besm6_soc_mmu_top.sv` | only `tb_besm6_soc_mmu` | **test-only slice** |
| `besm6_soc_monsys_top.sv` | only `tb_besm6_soc_monsys` | **validation slice** |
| `besm6_soc_periph_top.sv` | only `tb_besm6_soc_periph` | **test-only slice** |

No module declaration is unreferenced. The grep found zero modules with no
instantiation outside their own file.

### 2.2 Historical SoC slice tops (not in any build)

| File | Bytes | Only references |
|---|---:|---|
| `sv/rtl/besm6_soc_top.sv` | 20,899 | archive filelist, old TBs, docs |
| `sv/rtl/besm6_soc_boot_top.sv` | 16,979 | `tb_besm6_soc_boot.sv` |
| `sv/rtl/besm6_soc_dram_top.sv` | 10,261 | `tb_besm6_soc_dram.sv` |
| `sv/rtl/besm6_soc_full_top.sv` | 17,968 | `tb_besm6_soc_full.sv` |
| `sv/rtl/besm6_soc_mmu_top.sv` | 17,420 | `tb_besm6_soc_mmu.sv` |
| `sv/rtl/besm6_soc_monsys_top.sv` | 19,723 | `tb_besm6_soc_monsys.sv` |
| `sv/rtl/besm6_soc_periph_top.sv` | 20,878 | `tb_besm6_soc_periph.sv` |
| `sv/rtl/besm6_dram_ctrl.sv` | 22,421 | `besm6_soc_dram_top`, `tb_besm6_dram.sv` |

Total historical slice RTL + DRAM: about 146 KB. `AGENTS.md` explicitly calls
`besm6_soc_monsys_top` a validation/legacy slice; the others are incremental
validation layers. They are **not junk**, but they are not in the production
board path and should be labelled “regression/validation only” if the tree is
decluttered.

### 2.3 Deliberate duplicate-looking implementations

| Pair / family | Verdict | Evidence |
|---|---|---|
| `besm6_core.sv` (golden 4-phase) vs `besm6_core_pipe.sv` (IF/ID/EX/WB) | **Keep both** | Board default is golden; Tang default `PIPE_CORE=1`; both are tested, docs explain the choice |
| `besm6_fpu.sv` package vs `besm6_fpu_unit.sv` module | **Keep both** | Golden core uses the package; pipeline includes the retimed unit; `besm6_pkg.sv:11` includes the package |
| `besm6_mmu.sv` (legacy) vs `besm6_mmu_paged.sv` (PTE) | **Keep both** | `PAGED_MMU=0` default is legacy; paged is opt-in; both in board filelists |
| `besm6_media_sd_store.sv` vs `besm6_sd_loader_top.sv` vs `besm6_sd_catalog.sv` vs `besm6_drum_store.sv` | **Keep all** | SD page store, FAT menu loader, A200T static catalog, and BSRAM drum fallback are different roles |
| `besm6_soc_complete_top.sv` vs seven `besm6_soc_*_top.sv` slices | **Archive/keep as tests** | Complete top is the official SoC top; slices are historical incremental tests |
| `besm6_mem_ddr3.sv` + `besm6_gowin_ddr3_word_bridge.sv` | **Keep as documented seam** | Comments/docs say placeholder requiring Gowin DDR3 IP; not a working controller |
| `besm6_mem_extsram.sv` / `besm6_drum_store.sv` | **Keep** | External-SRAM and BSRAM fallback seams used by Tang top |

There is no accidental duplicate module name; 75 names are unique.

### 2.4 Filelist inconsistency

`sv/rtl/besm6_rtl.f` is the **only** `.f` file that uses bare filenames
(`besm6_pkg.sv`, …). Every other `.f` uses repository-root-relative paths
(`sv/rtl/besm6_pkg.sv`, …). It is consumed by `tools/rtl_sim.py:68-75`, which
prepends `sv/rtl`, so the tool path works, but a direct
`iverilog -f sv/rtl/besm6_rtl.f` from the repo root does not. The list also
deliberately omits the SoC/peripheral files (`periph_bridge`, `uart`, `timer`,
`mmu`, `irq_ctrl`, `supervisor`, `boot_*`, `bus`, `mem_controller`,
`soc_complete_top`) even though its name suggests the full RTL.

This is a structural footgun, not dead code. Recommended: rename to
`besm6_cpu_services.f` or normalize paths and add a second complete list.

### 2.5 RTL quality scan

Static grep over `sv/rtl/*.sv` found:

- **0** `TODO` / `FIXME` / `XXX` markers.
- **0** `$display` / `$write` / `$dumpfile` / `$monitor` / `$fopen` system
  tasks in synthesizable RTL. (`$display` exists only in `sv/tb`/`fpga/.../sim`
  testbenches.)
- **0** disabled/commented-out RTL blocks. The 38 lines matching
  `// assign|always|if|...` are prose comments (e.g. “ASSIGN unit”) and were
  reviewed by inspection.
- **0** vendor IP files. The only Gowin/vendor primitives are documented
  behavioural seams in `besm6_mem_ddr3.sv`, `besm6_tang_clock.sv`,
  `besm6_hdmi_tx.sv`, and the probe files; generated PLL/DVI IP is explicitly
  *not* committed (`besm6_hdmi_tx.sv:182`, `besm6_tang_clock.sv:64`,
  `fpga/tang60k/hdmi_tx.f`).
- Large tables are intentional authored constants:
  `besm6_font8x16.sv` (font ROM, 5.9 KB), `besm6_boot_rom.sv` (21 loader/table
  words), `besm6_math.sv` (192-bit fixed-point/atan helpers + service).
  None has a “generated, do not edit” header.

---

## 3. Documentation consistency

The project’s best documents (`docs/status.md`, `docs/fpga-profiles.md`,
`docs/board-bringup.md`, `docs/paging-swap.md`) are careful and explicitly
separate **verified / measured / estimate / not claimed**. The problems below
are mostly *index/date drift*, not false hardware claims.

### 3.1 Stale test counts

| Location | Claim | Actual evidence | Severity |
|---|---|---|---|
| `README.md:179` | “359 ran, OK, 6 skipped” (present tense, no date) | `pytest --collect-only` = **432 IDs**; 431 `def test` at `90eb26f` | High |
| `CHANGELOG.md:32` | “359 ran, OK, 6 skipped” under Unreleased | same | High |
| `docs/status.md:62` | 359 (03.12.2026 snapshot) | dated; historically plausible (362 defs at `3f7c59d`), but now stale | Medium |
| `docs/regression.md:33-34` | 359 (03.12.2026 snapshot) | dated; stale | Medium |
| `docs/paper-fpga-besm6.md:35,56,71,105,334,343,362,571,753` | 359 tests | paper snapshot; should carry a date/“as of 03.12” | Low |
| `docs/paper-besm6-chip.md:556` | 359 (dated 03.12.2026) | explicitly a snapshot | Low |

The papers explicitly label some counts as 03.12 measurements; the README and
CHANGELOG do not. At `90eb26f` there are 13 additional test files added after
03.12 (bsram_gowin, cdc, dub_loader, hdmi_tx, keyboard, media_router,
media_sd_store, sd_loader, tang_sd_menu, tang_video_ui, video_text, multijob,
pnr).

### 3.2 Stale profile counts (three vs four)

Tang 60K was added after the 03.12 docs snapshot.

| Location | Claim | Contradiction |
|---|---|---|
| `docs/README.md:12` | “структура процессора и **три FPGA-профиля**” | `docs/fpga-profiles.md:36-41` defines four (A200T, Zynq-7020, Tang 138K, Tang 60K) |
| `docs/README.md:43` | `fpga-profiles.md` summary lists only “A200T / Zynq-7020 / Tang 138K” | omits Tang 60K |
| `CHANGELOG.md:16` | “Архитектурные схемы … **три платы**” | four profiles now |
| `CHANGELOG.md:12` | “FPGA-профили A200T, Zynq-7020, Tang 138K” | omits Tang 60K |
| `docs/architecture-diagrams.md:72-106` | board sections 4, 5, 6 = A200T, Zynq, Tang 138K | no Tang 60K section/diagram |
| `docs/paper-besm6-chip.md:5,13,387,572,623` | three-board list | frozen 03.12 companion; banner at line 7 points to newer paper |

### 3.3 “fmax only on ECP5” is now false

The measured Gowin core-only OOC fmax (20.31 MHz on GW5AST-138C, 21.37 MHz on
GW5AT-60B) is in `docs/status.md:43-45`, `docs/fpga-profiles.md:157-163`,
`docs/paper-fpga-besm6.md:563`, and the board READMEs. Yet:

| Location | Claim | Contradiction |
|---|---|---|
| `docs/architecture-diagrams.md:125` | “измеренная частота есть только для ECP5-85F” | Gowin OOC numbers exist |
| `docs/diagrams/README.md:72-73` | same “only ECP5-85F” | same |
| `docs/README.md:58` | measured level = “ECP5, Sky130” | omits Gowin OOC |
| `docs/README.md:64-65` | `timingStatus`: “ECP5/Sky130 — measured, Xilinx/Tang/ASIC — unknown” | Tang core-only OOC fmax is measured, explicitly not board-level |
| `README.md:11-12` | “timing измерен для ECP5-85F, плюс pipeline-core OOC fit на GW5AST-138C” | omits the 60B OOC number (21.37 MHz) |
| `docs/paper-fpga-besm6.md:39` | abstract: “fmax is measured only on ECP5” | same paper, §10 item 1 (`:563`) reports Gowin OOC 20.31 MHz |

The correct statement is: *board-level fmax is not measured; ECP5 has the only
full core-harness measurement; Gowin has core-only OOC measurements; Xilinx
has none.* The docs should use that wording consistently.

### 3.4 `rtl-status.md` is an absolute snapshot that now reads as current

`docs/rtl-status.md` is dated **02.12.2026** and has an update banner on
03.12, but its body still says:

- `:13-17`: “**нет** mapped netlist, Liberty, OpenSTA, STA/timing closure,
  площади, fmax, FPGA/board bring-up…” — contradicted by ECP5 timing,
  Sky130 area, and Gowin core-only P&R measured on 03-05.12.
- `:189-196`: “OpenSTA MISSING · Timing/area/fmax claim: **None**”.
- `:173-175`: “348 ran, 346 OK, 2 skipped” on commit `41b89c8`.
- `:119`: “`besm6_periph_bridge` и новые SoC-блоки пока не входят в
  `besm6_rtl.f`” — still true, but it reinforces the filelist footgun.

These are scoped to the old generic/STA flow, but the page does not say so
prominently enough. Recommended: add a top banner “historical 02.12 snapshot;
for current claims see `status.md`” or rewrite §1/§3/§4 to point at the new
measured classes.

### 3.5 `CHANGELOG.md` Unreleased is three days behind

The latest entries are 03.12 (`CHANGELOG.md:6-33`). Since then `master`
includes (by `git log`):

- Tang 60K profile and 60K/138K nextpnr P&R harness (`46df3b4`, `c6ef0a0`);
- sequential multi-job runner (`636f17e`);
- HDMI OSS probe (`74d25cc`);
- Dock 2x20P VGA/PS/2 notes (`5635dbc`);
- board `BESM6_NO_HOSTED_MATH` build option (`ac74daf`);
- P&R `-Top` override / nextpnr SDC (`90eb26f`).

`CHANGELOG.md:16` also still says “три платы” and `:12` omits Tang 60K.

### 3.6 Orphan/superseded docs

| File | References found | Status |
|---|---|---|
| `docs/vga-ps2-pinmap.md` | **0** in `.md`/`.py`/`.ps1`/`.sv`/`.yml` | Superseded by `docs/dock-pinout.md` + `docs/board-bringup.md`; still has unique VGA/PS/2 mapping options, so **archive, do not delete** |
| `docs/cdc-verification.md` | test code only (`tests/test_besm6_cdc.py:120,185`) | Not linked from docs index, but read by a test; keep |
| `docs/pnr-flow.md` | `tools/pnr_report.py:11,283` docstrings | Not linked from docs index; keep (tool documentation) |

`docs/README.md` is the canonical index; `vga-ps2-pinmap` should either be
linked there or moved to `archive/docs/`.

### 3.7 Correct/good claims (do not “fix”)

- **Page geometry is correct and explicit.** `docs/paging-swap.md:21-43`
  defines 5-bit sheet + 10-bit offset = 32 pages × 1024 words and explicitly
  calls out the `besm6.net` “512 × 64” secondary description as a
  contradiction. `docs/status.md:14,40`, `docs/architecture-diagrams.md:50`,
  `docs/paper-fpga-besm6.md:165` and `:515` agree.
- **Full-design fit/bitstream/board fmax is consistently `not claimed`.**
  The docs distinguish OOC core-only P&R from board sign-off. No stale “the
  60K SoC fits” claim was found. The closest wording risk is
  `docs/dispatcher-design.md:664` (“60K: fits in the existing 32K main
  memory…”), but the same section is labelled `Cost [EST]` and says “no
  synthesis or fit was run” (`:660`, `:748`).
- **HDMI is consistently described as not working OSS / not board-tested.**
  `docs/hdmi-oss-probe.md`, `docs/hdmi-tx.md:3`, `docs/status.md:34-38,187`,
  and `fpga/tang60k/probe/README.md:3` all agree.
- **13/13 examples are consistent.** `git ls-files 'examples/*.dub'` = 13 and
  the docs’ list of 13 names matches.

---

## 4. Tests

### 4.1 Collection

Command: `python -m pytest --collect-only -q tests`

Result: **432 tests collected in 0.43 s, 0 collection errors**.
There are 431 `def test_*` functions; the extra ID is one parametrized test
(`test_pnr_harness.py`, two board cases). There is no `pytest.ini`,
`pyproject.toml`, `setup.cfg`, `tox.ini`, or `conftest.py`.

CI does not use plain `pytest`: `tools/ci_run.py:79-83` defines a fast subset
of only **three modules** (`test_ci_contract`, `test_monsys_compare`,
`GostDecoderTest`), so ~95% of collected tests are not CI-gated in fast mode.
`FULL_REQUIRED_PATHS` (`tools/ci_run.py:87-92`) lists the external reports
needed for a non-skipping full run.

### 4.2 Skip gates (static analysis; no test was run)

| Gate | Where | Consequence |
|---|---|---|
| Missing Icarus (`iverilog`/`vvp`) | ~50 test files call `skipTest("iverilog not found…")` | On this host Icarus is absent, so all simulator-backed tests skip |
| Missing Yosys | `tests/test_besm6_bsram_gowin.py:93` | 2 mapping tests skip |
| Missing Verilator | `tests/test_besm6_cdc.py:244,271` | 2 lint tests skip |
| Missing C# bridge DLL / C# reference | `tests/test_besm6_dub_loader.py:72-87`, `tests/test_csharpbridge_native_hardware.py:70-76` | skip if `C:\projects\besm6.net` or the built DLL is absent |
| Missing `reports/` | `tests/test_dhrystone_output.py:73-75` (class-level, 8 tests), `tests/test_besm6_xc_wrapper.py:1461-1465` (1), `tests/test_mixed_output_compare.py:207-213` (1) | Always skip on a clean checkout; `reports/` is gitignored |
| Opt-in long runs | `tests/test_besm6_machine_pipe_dub.py:182,195` | 2 skip unless `BESM6_PIPE_DUB=1` / `BESM6_PIPE_DUB_HELLO=1` |
| Missing tape | `tests/test_besm6_soc_monsys.py:239-240` | 1 skip if `tapes/monsys.9` is missing (it is present) |

The 03.12 “6 skipped” is plausible only on a machine with Icarus, Yosys,
Verilator, the C# bridge and restored `reports/`. On a clean checkout the
skip count is much larger.

### 4.3 Tests with portability/fixture problems

| File:line | Problem | Fix |
|---|---|---|
| `tests/test_besm6_dub_loader.py:72` | hardcodes `Path(r"C:\projects\besm6.net")` | use `BESM6_REFERENCE` with that as fallback |
| `tests/test_csharpbridge_native_hardware.py:28` | same hardcoded default (already overridable) | document the env var; no code change strictly needed |
| `tests/test_besm6_boot_copy.py:55` | writes fixed `%TEMP%\tb_besm6_boot_copy.vvp` | use `mkdtemp`/`TemporaryDirectory` |
| `tests/test_besm6_cpu_top.py:164,175` | fixed `%TEMP%\besm6_cpu_top_elab.vvp`, `tb_besm6_cpu_top.vvp` | same |
| `tests/test_besm6_cdc.py:69,72,91` | absolute `C:/tools/...`, `C:/iverilog/bin` fallbacks | acceptable fallback order, but hardcoded |
| `tools/detect_tools.ps1:21` | hardcodes `C:\Users\sysadm\...` | derive from `$env:TEMP` |
| `tests/test_mixed_output_compare.py:207-213` | depends on `%TEMP%\opencode` B-run artifacts | already skips; document as external |

The fixed `%TEMP%` filenames are a real collision risk while four agents are
running tests in parallel.

### 4.4 Slow tests

Not run here, but static timeouts show the cost centres:

- `tests/test_besm6_machine_pipe_dub.py:174` — `timeout=7200` (2 h, opt-in).
- `tests/test_besm6_cdc.py:216` — `timeout=900` (15 min).
- `tests/test_besm6_machine_pipe_dub.py:66`, `tests/test_besm6_tang_sd_menu.py:82`,
  `tests/test_besm6_xc_wrapper.py:127` — 900 s.
- Many directed/sim tests use 300–600 s timeouts.

This is expected for Icarus full-machine runs; the 2 h test is correctly
opt-in. No duplicate/very-slow test was found that should be deleted.

### 4.5 Duplicate coverage

`elaboration` appears as a test name in seven different classes/files and
`testbench_covers_acceptance` in four. They cover different tops/slices, not
the same DUT; this is deliberate layer-by-layer smoke coverage. No copy-paste
test body with identical assertions was found in the audit sample.

---

## 5. Git, branches, worktrees

### 5.1 Branches

- Local branches: **30** (including `master` and this audit branch).
- **27 feature/doc branches plus `master` and `docs/project-audit` (29 total)
  are merged into `master`.** `git branch --merged master` lists all of them.
  Their tips are ancestors of `master`, so `git branch -d` is safe (after
  their worktrees are removed).
- **1 is not merged: `fetch-control`** at `18a11ae` (“Experimental
  fetch-control: 21.41 MHz, +0.489 CPI on assem; **rejected**”). It is 77
  commits ahead, 1 behind `master`, and its worktree is clean. Do **not**
  delete it with `-D`; archive it as a tag if it is no longer needed.
- Four non-master branches sit exactly at `master` (`docs/area-audit`,
  `feat/flow-opt`, `feat/fpu-dsp`, `feat/sd-stream`); they contain no unique
  commits.

### 5.2 Worktrees

`git worktree list` shows **31 worktrees**, about **1.0 GB** on disk:

| Worktree | Branch / commit | Dirty at audit | Classification |
|---|---|---|---|
| `C:\projects\b6-rtl-ee` | `master` `90eb26f` | **2 untracked** (`fpga/tang60k/besm6_tang60k_console.f`, `..._console_top.sv`) | main; do not touch |
| `C:\projects\b6-rtl-ee-audit` | `docs/project-audit` | clean | this audit |
| `C:\projects\b6-rtl-ee-area` | `docs/area-audit` `90eb26f` | clean | merged, redundant |
| `C:\projects\b6-rtl-ee-bringup` | `docs/board-bringup` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-bsram-test` | `test/bsram-mapping` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-cdc` | `test/cdc-verify` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-dispatcher` | `docs/dispatcher-design` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-dock-cst` | `feat/dock-pinout` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-dub-loader` | `feat/dub-loader` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-fetch` | `fetch-control` | clean | **unmerged experiment** |
| `C:\projects\b6-rtl-ee-flow` | `feat/flow-opt` | clean | merged, at master |
| `C:\projects\b6-rtl-ee-fpu` | `fpu-pipeline` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-fpu-dsp` | `feat/fpu-dsp` | clean | merged, at master |
| `C:\projects\b6-rtl-ee-fpu-fast` | `fpu-div-pack` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-hdmi` | `feat/hdmi-phy` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-hdmi-probe` | `feat/hdmi-oss-probe` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-keyboard` | `feat/keyboard` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-meas` | `meas` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-multijob` | `feat/multijob-runner` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-paper` | `paper-fpga` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-paper-rev` | `paper-rev` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-pnr` | `feat/pnr-harness` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-sd-bsram` | `fix/sd-page-bsram` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-sd-loader` | `feat/sd-loader-integration` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-sd-stream` | `feat/sd-stream` | **2 modified** (`besm6_sd_spi.sv`, `besm6_media_sd_store.sv`) | **active-looking; do not touch** |
| `C:\projects\b6-rtl-ee-status` | `docs/status-parallel` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-tang-sd` | `feat/tang-sd-menu` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-tang-video-ui` | `feat/tang-video-ui` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-vga-map` | `feat/vga-pinmap` | clean | merged, stale |
| `C:\projects\b6-rtl-ee-video` | `feat/video-text` | clean | merged, stale |
| `...\Temp\opencode\b6-base-wt` | detached at `3e2cd4c` | clean | merged, stale |

Do not remove any worktree while another agent may be using it. The table is a
report, not an instruction.

### 5.3 Uncommitted work (report only)

| Worktree | Content | Report |
|---|---|---|
| main `C:\projects\b6-rtl-ee` | `fpga/tang60k/besm6_tang60k_console.f` (2,141 B), `besm6_tang60k_console_top.sv` (2,733 B), untracked | Looks like an in-progress console top; leave it |
| `sd-stream` | diff of `besm6_sd_spi.sv` + `besm6_media_sd_store.sv` (392 insertions / 155 deletions at audit time) | Streaming SD SPI experiment; leave it |

### 5.4 Line endings and whitespace

- Index: **546 text files are `i/lf`**, 13 binary files are `i/-text`
  (7 PNGs + 6 tapes); **zero `i/crlf` / `i/mixed`** in the index.
- Working tree: **546 text files are `w/crlf`** because `core.autocrlf=true`.
  No committed churn, but it conflicts with `.editorconfig`’s
  `end_of_line = lf`.
- Trailing whitespace: **0** tracked `.sv` / `.py` / `.md` / `.ps1` / `.f` /
  `.json` / `.tcl` / `.cst` / `.sdc` / `.yml` files.
- `.gitattributes` only marks `*.bin`, `*.png`, `*.pdf`, `*.tgz` as binary.
  Tape files are already detected as binary (`i/-text`), but explicit
  `*.7`, `*.9`, `*.12`, `*.24`, `*.37`, `*.739` rules would be safer.

### 5.5 Huge blobs / license

Only three tracked files exceed 500 KB (all tapes). History has the deleted
blobs in §1.6. The only license file is `LICENSE` (MIT). The tapes are
third-party (attributed to `EntityFX/besm6.net tapes/` in
`tapes/manifest.json`) but carry no separate license statement in `tapes/`;
this is a provenance note, not a repo bug. No tracked vendor/protected IP was
found (Gowin DVI/PLL sources are explicitly excluded).

---

## 6. Junk / dead / duplicate / stale table

Confidence is the confidence that the **classification** is correct, not that
deletion is safe.

| Class | Path / area | Evidence | Recommended action | Confidence |
|---|---|---|---|---|
| Junk-ish asset | `tapes/transport.24` | 6,144 B; not in `tapes/manifest.json` (5 entries); **0** refs in tests/tools/docs | Verify with owner; add to manifest or remove | Medium |
| Junk-ish gap | `fpga/tang60k/probe/` | `run_probe.ps1:31-62` writes `.json`, `.fs`, logs; `git check-ignore` says they are not ignored | Add nested `.gitignore` | High |
| Junk-ish gap | root `.gitignore` | no `*.fs`, `*.bit`, `*.rpt`, probe outputs | Add patterns | High |
| Orphan doc | `docs/vga-ps2-pinmap.md` | 0 references; content superseded by `dock-pinout.md`/`board-bringup.md`; unique VGA/PS/2 options | `git mv` to `archive/docs/`; add index note | High |
| Obsolete constraint | `fpga/tang138k/tang138k_placeholder.cst` | `tang138k.gowin.tcl:9` says no longer used; only README mentions it | Archive | High |
| Obsolete constraint | `fpga/tang60k/tang60k_placeholder.cst` | `tang60k.gowin.tcl:9` says no longer used | Archive | High |
| Obsolete constraint | `fpga/tang60k/tang60k_keyboard_placeholder.cst` | fake pins; only `keyboard-input.md`/`board-bringup.md` mention it | Archive or keep as documented placeholder | Medium |
| Experimental constraint | `fpga/tang60k/tang60k_oss_experimental.cst` | valid OSS tokens, not used by scripts; README documents it as experiment | Keep (experiment evidence) | Medium |
| Dead in build | `sv/rtl/besm6_dram_ctrl.sv` | not in any `.f`; only legacy `soc_dram_top`/TB | Keep as regression; label “not in board build” | High |
| Dead in build | 7 `besm6_soc_*_top.sv` slices | not in any `.f`; each only its TB | Keep as validation slices; add header note | High |
| Structural footgun | `sv/rtl/besm6_rtl.f` | only bare-path `.f`; omits SoC/peripheral files | Normalize/rename or add complete list | High |
| Stale doc | `docs/rtl-status.md` | 02.12 absolute claims; 348 tests; “fmax: None” | Add “historical” banner and update §1/3/4 | High |
| Stale doc | `CHANGELOG.md` | Unreleased stops at 03.12; “three boards”; 359; misses 5 Dec work | Rewrite Unreleased | High |
| Stale doc | `docs/README.md` | “три FPGA-профиля”; omits 60K; measured classes omit Gowin | Update index | High |
| Stale doc | `docs/architecture-diagrams.md` | 3 board sections; “freq only ECP5” | Add 60K note; fix line 125 | High |
| Stale doc | `docs/diagrams/README.md` | “only ECP5-85F” | Fix | High |
| Stale doc | `README.md` | 359 tests; omits 60K OOC | Update/freeze date | High |
| Inconsistency | `docs/paper-fpga-besm6.md:39` vs `:563` | abstract says fmax only ECP5; body reports Gowin OOC | Fix abstract wording | Medium |
| Frozen snapshot | `docs/paper-besm6-chip.md` | omits 60K; dated 03.12 with banner | Keep; no change needed | Low |
| Test portability | `tests/test_besm6_dub_loader.py:72`, `test_csharpbridge_native_hardware.py:28` | hardcoded `C:\projects\besm6.net` | Prefer `BESM6_REFERENCE` | High |
| Test flake | `test_besm6_boot_copy.py:55`, `test_besm6_cpu_top.py:164,175` | fixed `%TEMP%` filenames | Use `mkdtemp` | Medium |
| CI gap | `tools/ci_run.py:79-92` | fast CI = 3 modules; full needs gitignored `reports/` | Document expected skips / provide fixtures | High |
| Repo hygiene | 29 merged branches; 24+ stale worktrees | `git branch --merged`; `git worktree list` | Remove with approval, in order | High |
| History hygiene | deleted 9.5 MB + 5.4 MB + 412 KB blobs | `git rev-list --objects --all` | Optional `filter-repo`, planned/backed up | High |
| EOL policy | index LF vs worktree CRLF | `git ls-files --eol`; `autocrlf=true`; `.editorconfig:lf` | Align policy or add `.gitattributes` | Medium |

---

## 7. Prioritized cleanup plan

### P1 — do first (low risk, high signal)

1. **Close the `.gitignore` holes**: add `*.fs`, `*.bit`, `*.rbf`, `*.rpt`,
   `docs/diagrams/*.pdf`, and a nested ignore for
   `fpga/tang60k/probe/{*.fs,*.json}`. This prevents a 1 MB+ bitstream from
   being committed by `git add .`.
2. **Update current-state docs only**: `README.md` (test count + 60K OOC),
   `docs/README.md` (four profiles, Gowin measured class),
   `docs/architecture-diagrams.md:125` and `docs/diagrams/README.md:72-73`
   (Gowin OOC), `CHANGELOG.md` (5 Dec work), and add a “historical 02.12
   snapshot” banner to `docs/rtl-status.md`.
3. **Make the paper wording internally consistent**: change
   `docs/paper-fpga-besm6.md:39` from “fmax is measured only on ECP5” to
   “board-level fmax is measured only on ECP5; Gowin core-only OOC is
   reported in §10”. Do not change the frozen numbers.
4. **Document the test reality**: add a note near `docs/status.md`/CI docs
   that `reports/` is external, fast CI is 3 modules, and the “6 skipped”
   figure requires the full tool/fixture set. Keep the dated 359 line as
   history or mark it “as of 03.12.2026”.

### P2 — cleanup with review

5. **Archive the orphan doc**: `git mv docs/vga-ps2-pinmap.md
   archive/docs/` or link it from `docs/README.md`. It has unique content, so
   do not delete.
6. **Archive unused placeholder CSTs** (`tang138k_placeholder.cst`,
   `tang60k_placeholder.cst`, optionally `tang60k_keyboard_placeholder.cst`)
   under `archive/fpga/`, after updating the two comments that mention them.
7. **Normalize `besm6_rtl.f`**: either prefix paths with `sv/rtl/` and update
   `tools/rtl_sim.py`, or rename it to `besm6_cpu_services.f`. Add a
   `besm6_full.f` (or point to `synth/complete/besm6_complete.f`) if a
   root-level complete list is expected.
8. **Replace hardcoded test paths**: `BESM6_REFERENCE` in both C# tests; use
   `tempfile.mkdtemp()` for the fixed `.vvp` names.
9. **Label the historical slice tops** in their headers as “validation layer,
   not in the board build”; do not delete them while their TBs exist.
10. **Verify `tapes/transport.24`**: if it is a valid tape, add it to
    `manifest.json` with SHA-256 and source; if not, remove it in a dedicated
    commit with evidence. Do not delete it now.

### P3 — coordinated / destructive

11. **Worktree/branch cleanup**: remove clean worktrees whose branches are
    merged, then `git branch -d` the merged branches. Preserve `fetch-control`
    (tag it if retiring) and the two dirty worktrees (`main`, `sd-stream`).
    Use the exact commands in `docs/cleanup-plan.md`, one worktree at a time,
    and only when no other agent is active.
12. **History blob cleanup**: optional `git filter-repo` for
    `sv/generated/`, `tools/GeneratedGateSim/`, and
    `synth/soc/logs/*.vvp`. This rewrites every hash and requires a
    coordinated re-clone; do not do it as part of normal cleanup.
13. **EOL policy**: either set `core.autocrlf=false` and keep `.editorconfig`
    LF, or change `.editorconfig` to `end_of_line = crlf` for Windows. Add
    explicit binary rules for tape extensions if desired.

### Keep / do not delete

See §8.

---

## 8. Do not delete (intentional compatibility, evidence, or inputs)

| Path / family | Why keep |
|---|---|
| `tapes/*.9`, `*.12`, `*.37`, `*.739`, `*.7` + `tapes/manifest.json` | Checksummed test media; five are referenced by tests/tools |
| `examples/**/*.dub` (13) | Functional gate inputs; 13/13 evidence |
| `docs/diagrams/*.svg` + `*.png` | Docs reference the PNGs; SVG is the source |
| `docs/rtl-status.md` | Historical 02.12 evidence; update/banner, do not delete |
| `archive/**` | Explicit archive (microcode NO-GO, old synth flows) |
| `hardware/chip_specs/*.json`, `hardware/chips/**` | Reference data, not build output |
| `synth/sta/results.txt` | Sky130 area evidence with tool version + SHA-256 |
| `besm6_mmu.sv` + `besm6_mmu_paged.sv` | Legacy default + opt-in paged MMU |
| `besm6_core.sv` + `besm6_core_pipe.sv` | Golden + pipeline cores, both tested |
| `besm6_fpu.sv` + `besm6_fpu_unit.sv` | Golden FPU package + retimed pipeline unit |
| `besm6_dram_ctrl.sv`, `besm6_soc_*_top.sv` | Validation/regression layers; `AGENTS.md` names the monsys slice |
| `besm6_mem_ddr3.sv`, `besm6_gowin_ddr3_word_bridge.sv` | Documented integration seams, not working IP |
| Placeholder CSTs | Historical pin research; archive only after docs are updated |
| `besm6_rtl.f` | Consumed by `tools/rtl_sim.py`, `tests/test_besm6_machine_pipe.py`, Verilator/build scripts |
| `reports/` | External generated fixtures; keep gitignored, do not commit |
| `fetch-control` branch | Rejected experiment, but unmerged; tag/archive, never `-D` without sign-off |

---

## 9. Bottom line

The repository is **not** a dump: HEAD has no committed bitstreams/logs/PDFs,
the RTL is free of TODO stubs and simulation tasks, and the hardware claims
are unusually careful. The real problems are **drift and build hygiene**:

- docs indices and CHANGELOG lag the 5 Dec merges;
- `.gitignore` does not protect bitstream/probe outputs;
- clean-checkout tests depend on external `reports/`;
- seven historical SoC slices and a DRAM controller remain in-tree as
  test-only layers;
- 29 merged branches and 31 worktrees need housekeeping.

Fix the P1 items first; archive rather than delete the historical docs/CSTs;
and leave the tapes, `.dub` inputs, generated diagrams, and both MMU/core
implementations alone.
