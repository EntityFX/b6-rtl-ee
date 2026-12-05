# Repository cleanup report — `chore/repo-cleanup`

**Date:** 2026-12-06
**Base commit:** `a3dd2c9` (`master`)
**Worktree used:** `C:\projects\b6-rtl-ee-cleanup`
**Scope:** conservative cleanup of tracked junk in the worktree, plus removal
of obvious generated/ignored junk from the main checkout
`C:\projects\b6-rtl-ee`. No worktree or branch was created, moved, removed or
deleted, and `.git` was not modified by hand.

This report accompanies `docs/project-audit.md` and `docs/cleanup-plan.md`.
Both are snapshots: `master` has advanced since the audit and already contains
most of the recommended `.gitignore` fixes, so some audit findings are stale
(see “Notes on the earlier audit” below).

---

## Summary

| Result | Value |
|---|---:|
| Tracked files deleted | **0** (0 bytes) |
| Tracked files modified / added | `.gitignore`, this report |
| Tracked content before | 608 files, **14,123,399 B** (13.47 MiB) |
| Tracked content after this commit | 609 files, **14140182 B** |
| Untracked/ignored junk removed from main | **178 files, 17,801,060 B** (16.98 MiB) |
| Main working tree (excl. `.git`) before | 1,006 files, 1,347,572,873 B (1,285.15 MiB) |
| Main working tree (excl. `.git`) after | 828 files, 1,329,771,813 B (1,268.17 MiB) |
| Worktrees touched | **0** (29 listed only) |
| Branches touched | **0** (41 listed only) |
| Empty directories found | 0 |

**Bottom line:** `HEAD` contained **no committed build outputs, logs, or
bitstreams** — nothing tracked was provably junk. The real local junk was
ignored build output in the main checkout. I removed the small, unambiguous
part (Python caches, `.pytest_cache`, .NET `bin/`+`obj/`) and left the large
reproducible P&R/Verilator trees for human review because they are large and
may still be in use.

Tracked byte counts above are canonical Git blob sizes
(`git ls-tree -r -l`), not on-disk CRLF sizes. The “after” figure is measured
from the staged tree including this report.

---

## 1. Removed — untracked / ignored junk in the main checkout

All paths below were **untracked and gitignored** in `C:\projects\b6-rtl-ee`.
They were removed with `Remove-Item -Recurse -Force` (ignored files are not
recoverable through Git), and are all machine-regenerable.

| Path (main checkout) | Files | Bytes | Why safe |
|---|---:|---:|---|
| `tests/__pycache__/` | 80 | 1,343,060 | CPython bytecode cache (`*.pyc`); recreated on next import |
| `tools/__pycache__/` | 17 | 487,795 | CPython bytecode cache; recreated on next import |
| `archive/microcode/asm/__pycache__/` | 1 | 21,264 | CPython bytecode cache; recreated on next import |
| `.pytest_cache/` | 5 | 14,519 | pytest run cache; recreated on next run |
| `tools/CSharpBridge/obj/` | 39 | 516,890 | .NET intermediate build output; `dotnet build` regenerates |
| `tools/CSharpBridge/bin/` | 36 | 15,417,532 | .NET build output; `dotnet build` regenerates |
| **Total** | **178** | **17,801,060** | |

Deliberately **not** removed (large or possibly in use) — see §3.

---

## 2. Tracked cleanup

**Tracked deletions: none.** The audit’s “committed P&R/build output” category
is empty at this `HEAD`:

- `git ls-files` contains no `*.fs`, `*.bit`, `*.rbf`, `*.rpt`, `*.log`,
  `*.vcd`, `*.fst`, `*.ghw`, `*.vvp`, or `*.pdf`.
- The only files under `fpga/*/logs/`, `synth/*/logs/`, `archive/synth/*/logs/`
  are `.gitignore` / `.gitkeep` placeholders.
- Content-duplicate scan (`SHA256` over all tracked files) found only four
  identical **16-byte** `logs/.gitignore` files. That is intentional
  per-directory ignore plumbing, not junk, so it was kept.
- Empty-directory scan found none.
- No `*.tmp`, `*.bak`, editor swap, OS metadata, or `__pycache__` files are
  tracked.

### `.gitignore` changes

The base already ignored `*.fs`, `*.bit`, `*.rpt`,
`fpga/tang60k/probe/*.json`, `fpga/*/logs/`, Python caches, `.NET bin/obj`,
Verilator `build/`, and common simulation outputs. This commit adds
future-proofing only:

- `docs/diagrams/*.pdf` (diagram PDF exports)
- `*.rbf`, `*.sof`, `*.dcp`, `*.jou`, `*.str`, `.Xil/`, `obj_dir/`, `*.gch`
  (Quartus / Vivado / Verilator default outputs)
- `*~`, `*.swp`, `*.swo`, `*.tmp`, `*.bak`, `*.orig`, `*.rej`, `.DS_Store`,
  `Thumbs.db`, `desktop.ini` (editor / OS / temp files)

Verification:

- `git ls-files -ci --exclude-standard` reports only two **pre-existing**
  entries (`fpga/tang138k/logs/.gitignore`, `fpga/tang60k/logs/.gitignore`) —
  they are tracked but “ignored” because the root `fpga/*/logs/` rule is
  redundant with their nested `*`/`!.gitignore`. No new tracked file became
  ignored by these patterns.
- `git status` in the cleanup worktree shows only `.gitignore` and this report.

---

## 3. Kept but suspicious (human decision recommended)

| Path | Bytes | Why kept |
|---|---:|---|
| `tapes/transport.24` | 6,144 | Not in `tapes/manifest.json`, no test/tool/doc reference. `cleanup-plan.md` explicitly says identify it before deletion. Needs owner verification (hash + manifest entry, or a dedicated removal commit). |
| `fpga/tang138k/tang138k_placeholder.cst` | 3,624 | Obsolete fake-pin constraint, but `fpga/*.cst` is out of scope for this task and it is referenced by `fpga/tang138k/README.md` and `tang138k.gowin.tcl`. |
| `fpga/tang60k/tang60k_placeholder.cst` | 2,041 | Same: obsolete but documented and `fpga/*.cst` is protected. |
| `fpga/tang60k/tang60k_keyboard_placeholder.cst` | 1,996 | Fake pins, referenced by `docs/keyboard-input.md`, `docs/board-bringup.md`, `docs/tang-video-ui.md`; `fpga/*.cst` is protected. |
| `docs/vga-ps2-pinmap.md` | 3,369 | The older audit called this an orphan (0 refs). **That is stale:** at this `HEAD` it is referenced by `docs/tang60b-bringup.md`, `docs/tang60b-final-plan.md`, `docs/vga-board.md`, and two `.cst` comments. Keep. |
| `docs/rtl-status.md` | 31,397 | Historical 02.12 snapshot; audit recommends a banner, not deletion. Canonical doc, out of scope. |
| `docs/cleanup-plan.md` | 8,819 | Canonical plan; this report records what was executed. Keep as history. |
| `docs/project-audit.md` | 41,782 | Canonical audit snapshot. Keep. |
| `docs/diagrams/*.png` (7) + `docs/images/*.png` (7) | 1,259,975 | Generated, but referenced by the documentation; 14 PNGs total. Keep. |
| `synth/sta/results.txt` | 4,067 | Captured Sky130 area evidence (tool version + SHA-256). Keep. |

### Large ignored build trees in the main checkout (left for human)

These are clearly generated and reproducible, but each is large and could be
in active use, so they were **not** deleted:

| Path (main checkout) | Bytes | Note |
|---|---:|---|
| `verilator/build/` | 288,511,254 | Verilator C++ build + precompiled headers |
| `fpga/tang138k/logs/pnr-Full-20261205-222603/` | 235,574,217 | nextpnr routed JSON + `.fs` |
| `fpga/tang138k/logs/pnr-Full-20261205-233011/` | 234,495,836 | nextpnr routed JSON + `.fs` |
| `fpga/tang60k/logs/pnr-Full-20261205-165057/` | 219,279,257 | nextpnr routed JSON + `.fs` |
| `fpga/tang60k/logs/pnr-Full-20261205-143854/` | 166,903,596 | nextpnr routed JSON + `.fs` |
| `archive/synth/synthesis-attempt/artifacts/` | 55,761,726 | generic synthesis netlists |
| `fpga/*/logs/*.vvp`, `*.log` (many run dirs) | “tens of MB” | Icarus elaboration/smoke/paging outputs |
| `tapes/local/` | 327,680 | Local tape fixtures, intentionally gitignored |
| `besm6_disk.bin`, `besm6_drum.bin` | 327,680 | Local ignored images; may be in use |

---

## 4. Worktree inventory (no action taken)

29 worktrees exist including this cleanup worktree. “State” is read-only
`git status --porcelain` at audit time. **Nothing was removed or modified.**

| Worktree | Branch | HEAD | State |
|---|---|---|---|
| `C:\projects\b6-rtl-ee` | `master` | `a3dd2c9` | clean |
| `C:\projects\b6-rtl-ee-cleanup` | `chore/repo-cleanup` | `a3dd2c9` | this cleanup |
| `C:\projects\b6-rtl-ee-138k-full` | `feat/138k-full` | `a7f8b8c` | clean |
| `C:\projects\b6-rtl-ee-60b-bringup` | `docs/tang60b-bringup` | `6e24752` | clean |
| `C:\projects\b6-rtl-ee-60k-min` | `meas/60k-min` | `a3dd2c9` | **dirty** |
| `C:\projects\b6-rtl-ee-area` | `docs/area-audit` | `474dcf5` | clean |
| `C:\projects\b6-rtl-ee-arrow-menu` | `feat/arrow-menu` | `1841f28` | **dirty** |
| `C:\projects\b6-rtl-ee-audit` | `docs/project-audit` | `0d61584` | clean |
| `C:\projects\b6-rtl-ee-bringup` | `docs/board-bringup` | `6f01ea6` | clean |
| `C:\projects\b6-rtl-ee-cdc` | `test/cdc-verify` | `2033203` | clean |
| `C:\projects\b6-rtl-ee-debug-mem` | `feat/debug-mem` | `1841f28` | **dirty** |
| `C:\projects\b6-rtl-ee-dispatcher` | `docs/dispatcher-design` | `a83ee9c` | clean |
| `C:\projects\b6-rtl-ee-edu-manual` | `docs/edu-manual` | `a3dd2c9` | clean |
| `C:\projects\b6-rtl-ee-flow` | `feat/flow-opt` | `683616e` | clean |
| `C:\projects\b6-rtl-ee-font128` | `feat/font-128` | `0f061eb` | **dirty** |
| `C:\projects\b6-rtl-ee-fpu-dsp` | `feat/fpu-dsp` | `fbb3ce7` | clean |
| `C:\projects\b6-rtl-ee-hdmi-probe` | `feat/hdmi-oss-probe` | `74d25cc` | clean |
| `C:\projects\b6-rtl-ee-menu-boot` | `feat/menu-boot` | `96ec4f0` | clean |
| `C:\projects\b6-rtl-ee-multijob` | `feat/multijob-runner` | `636f17e` | clean |
| `C:\projects\b6-rtl-ee-native-monsys` | `feat/native-monsys` | `a3dd2c9` | **dirty** |
| `C:\projects\b6-rtl-ee-pnr` | `feat/pnr-harness` | `46df3b4` | clean |
| `C:\projects\b6-rtl-ee-print-media` | `feat/print-media` | `061427c` | clean |
| `C:\projects\b6-rtl-ee-sd-stream` | `feat/sd-stream` | `d04796e` | clean |
| `C:\projects\b6-rtl-ee-status` | `docs/status-parallel` | `59a0c02` | clean |
| `C:\projects\b6-rtl-ee-tang-sd` | `feat/tang-sd-menu` | `e3d9109` | clean |
| `C:\projects\b6-rtl-ee-tang-video-ui` | `feat/tang-video-ui` | `0aca2c1` | clean |
| `C:\projects\b6-rtl-ee-vga-board` | `feat/vga-board` | `32fe593` | clean |
| `C:\projects\b6-rtl-ee-vga-map` | `feat/vga-pinmap` | `2c46ebc` | clean |
| `...\Temp\opencode\b6-base-wt` | detached | `3e2cd4c` | clean |

The five **dirty** worktrees (`60k-min`, `arrow-menu`, `debug-mem`, `font128`,
`native-monsys`) look actively used. Do not retire them.

---

## 5. Local branch inventory (no action taken)

41 local branches exist. 39 are merged into `master`; 2 are **not**:
`fetch-control` (rejected experiment, 77 commits ahead) and
`chore/repo-cleanup` (this cleanup commit, intentionally unmerged).

| Branch | Tip | Subject |
|---|---|---|
| `master` | `a3dd2c9` | Rename machine to BESM-6-FPGA in plan text |
| `chore/repo-cleanup` | `a3dd2c9`+1 | this cleanup branch (unmerged by design) |
| `docs/area-audit` | `474dcf5` | docs: add 60K area breakdown and optimization backlog |
| `docs/board-bringup` | `6f01ea6` | Add honest Tang board bring-up plan (VGA/HDMI, keyboard, SD) |
| `docs/dispatcher-design` | `a83ee9c` | docs: add minimal multiprogramming dispatcher design |
| `docs/edu-manual` | `a3dd2c9` | Rename machine to BESM-6-FPGA in plan text |
| `docs/project-audit` | `0d61584` | docs: add evidence-based project audit and cleanup plan |
| `docs/status-parallel` | `59a0c02` | Update status for merged Tang video/UI and SD loader work |
| `docs/tang60b-bringup` | `6e24752` | Add Tang 60B bring-up pack and SD image helper |
| `feat/138k-full` | `a7f8b8c` | Clarify full-SoC synthesis status in the 138K note |
| `feat/arrow-menu` | `1841f28` | Add rendered simulation screenshots for menu and loaded program |
| `feat/debug-mem` | `1841f28` | Add rendered simulation screenshots for menu and loaded program |
| `feat/dock-pinout` | `13bbfa7` | Add real Tang 60K/138K Dock pin constraints |
| `feat/dub-loader` | `d3c3a6c` | Add SD FAT/menu dub-loader prototype |
| `feat/flow-opt` | `683616e` | Add measured Gowin flow-optimization study (share/ABC9, 60K core) |
| `feat/font-128` | `0f061eb` | Add professional menu UI design, renders and octal M0..M15 contract |
| `feat/fpu-dsp` | `fbb3ce7` | FPU: 45-bit divider in Gowin area build; final area report |
| `feat/hdmi-oss-probe` | `74d25cc` | Probe HDMI/TMDS PLL->IOLOGIC routing in the OSS flow |
| `feat/hdmi-phy` | `222ba48` | Add HDMI/DVI TX wrapper with portable TMDS encoder |
| `feat/keyboard` | `90360ac` | Add PS/2, Dock-key and UART terminal input RTL |
| `feat/menu-boot` | `96ec4f0` | Add simulated menu-boot proof; fix menu UART status path |
| `feat/multijob-runner` | `636f17e` | Add host-side sequential multi-job runner (Phase 0) |
| `feat/native-monsys` | `a3dd2c9` | Rename machine to BESM-6-FPGA in plan text |
| `feat/pnr-harness` | `46df3b4` | Add Tang 60K/138K nextpnr P&R harness and report parser |
| `feat/print-media` | `061427c` | Add print-only/media-only service build options and measure the print blocker |
| `feat/sd-loader-integration` | `8072894` | Add SD loader/media arbiter, UART menu and integration TB |
| `feat/sd-stream` | `d04796e` | SD media store: stream sector bytes instead of 4096-bit beats |
| `feat/tang-sd-menu` | `e3d9109` | Wire FAT/.JOB SD menu loader into Tang board path |
| `feat/tang-video-ui` | `0aca2c1` | Keep unused Tang video status inputs referenced |
| `feat/vga-board` | `32fe593` | Add VGA-only board path and placeholder camera-header pin map |
| `feat/vga-pinmap` | `2c46ebc` | Merge Tang SD menu integration |
| `feat/video-text` | `274aa0a` | Add 5-BSRAM compact text video mode |
| `fix/sd-page-bsram` | `3be8a1b` | Map SD page cache to one-write-port BSRAM |
| `fpu-div-pack` | `378e4fd` | Group slow FPU path: radix-4 DIV, 8-bit PACK/UNPACK, parallel COUNT/ANX |
| `fpu-pipeline` | `3e2cd4c` | Retime fetch FIFO with index-order storage (18.37 -> 21.65 MHz) |
| `meas/60k-min` | `a3dd2c9` | Rename machine to BESM-6-FPGA in plan text |
| `paper-fpga` | `2b53a29` | Sync FPGA timing references with 21.65 MHz branch result |
| `paper-rev` | `ce929ed` | Revise FPGA BESM-6 paper per peer review (M1-M12, S1-S10) |
| `test/bsram-mapping` | `75efdd9` | test: verify Gowin GW5A BSRAM mapping for besm6_mem_bsram |
| `test/cdc-verify` | `2033203` | test: add randomized CDC stress for Tang video/UI |
| **`fetch-control`** | **`18a11ae`** | **Experimental fetch-control: 21.41 MHz, +0.489 CPI; rejected — UNMERGED** |

---

## 6. Notes on the earlier audit

- The audit’s `.gitignore` gaps are **already fixed** at this `HEAD` by commit
  `ae5701e` (“Ignore FPGA bitstreams, P&R outputs and probe artifacts”):
  `*.fs`, `*.bit`, `*.rpt`, `fpga/tang60k/probe/*.json`, and the logs dirs are
  present.
- `docs/vga-ps2-pinmap.md` is no longer an orphan (see §3).
- `docs/vga-board.md`, `docs/tang60b-*.md`, and `feat/vga-board` post-date the
  audit and add references to it.
- The audit’s “31 worktrees / 30 branches” is now 29 worktrees / 41 branches;
  several dirty worktrees are active.

### Repository health observation (not fixed here)

`git count-objects -v` in the main checkout prints several
`warning: no corresponding .pack` messages: `.git/objects/pack` contains
`.idx` files without matching `.pack` files (2 valid packs, ~7 orphan `.idx`).
Git commands still work normally. This looks like an interrupted/concurrent
repack. **`.git` was not touched** (out of scope); a human should verify and,
if safe, let a single `git gc`/`git repack` run when no agents are active.

---

## 7. Recommended next steps

1. **Reclaim the large ignored build trees** in the main checkout after
   confirming no agent is using them (§3). This is the only large,
   low-risk space win left (~1.27 GiB): `verilator/build/`,
   `fpga/{tang60k,tang138k}/logs/pnr-*/`, `archive/synth/.../artifacts/`.
2. **Decide `tapes/transport.24`:** compute SHA-256 and either add it to
   `tapes/manifest.json` with provenance or remove it in a dedicated commit.
3. **Retire merged worktrees/branches in a coordinated pass** once the five
   dirty worktrees are committed/abandoned. The audit’s `docs/cleanup-plan.md`
   §4 has the ordered commands; preserve `fetch-control` (tag it first).
4. **Archive the placeholder CSTs** (`tang138k_placeholder.cst`,
   `tang60k_placeholder.cst`, optionally `tang60k_keyboard_placeholder.cst`)
   after updating the docs/tcl comments — this needs explicit sign-off to
   change `fpga/*.cst`.
5. **Optional history cleanup:** the deleted 9.5 MB SV dump, 5.4 MB C# dump
   and 412 KB `.vvp` are still in `master` ancestry; `git filter-repo` would
   rewrite every hash and requires a coordinated re-clone. Not recommended as
   part of this cleanup.
6. **Doc drift (out of scope):** `README.md:179` still says “359 ran”, and
   `docs/README.md:12,44,51` still say “three FPGA profiles”. Fix in a
   docs-only change.
