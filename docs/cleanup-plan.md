# Cleanup plan — safe commands (not executed)

This file accompanies [`project-audit.md`](project-audit.md). **None of the
commands below were run during the audit.** They are ordered by risk. Run
them from the repository root, one step at a time, and only when no other
agent is using the affected worktree.

## 0. Preconditions

```powershell
# Confirm the worktree/branch state before touching anything.
git worktree list
git branch --merged master
git status --porcelain
```

Do not use:

- `git clean -fdx` — it would delete `reports/`, local tapes, build caches,
  and other agents' untracked work.
- `git worktree remove --force` — only after confirming the tree is dirty for
  a known reason.
- `git branch -D fetch-control` — that branch is an unmerged experiment.
- `git filter-repo` — see §5; it rewrites every commit hash.

## 1. `.gitignore` additions (safe, recommended first)

Add to the root `.gitignore`:

```gitignore
# FPGA bitstreams and P&R reports
*.fs
*.bit
*.rbf
*.rpt

# Diagram exports that are not checked in
docs/diagrams/*.pdf

# Throw-away probe outputs (fpga/tang60k/probe/run_probe.ps1)
fpga/tang60k/probe/*.fs
fpga/tang60k/probe/*.json
```

Verify without staging:

```powershell
git check-ignore -v fpga/tang60k/probe/tmds_pll.fs
git check-ignore -v synth/example.bit
```

After this change, `git status` should remain clean (the patterns only affect
future files).

## 2. Documentation-only fixes (safe)

These are text edits, no code movement:

1. `README.md:179` — replace the bare “359 ran” with “359 ran on 03.12.2026”
   or update to the current 431/432 count.
2. `CHANGELOG.md` — rewrite `Unreleased` for the 5 Dec merges; add Tang 60K,
   SD FAT/menu loader, video/UI + keyboard, multijob runner, PnR harness,
   HDMI OSS probe, and `BESM6_NO_HOSTED_MATH`. Change “три платы” to four.
3. `docs/README.md:12,43,58,64-65` — four profiles; add Gowin OOC to the
   measured class; state that Tang fmax is core-only OOC, not board-level.
4. `docs/architecture-diagrams.md:125` and `docs/diagrams/README.md:72-73` —
   replace “only ECP5-85F” with the ECP5/Gowin distinction.
5. `docs/rtl-status.md` — add a top banner:
   “Historical 02.12.2026 snapshot. Current verified/measured claims are in
   `status.md`; ECP5 timing, Sky130 area and Gowin core-only OOC are measured
   after this snapshot.” Do not delete the file.
6. `docs/paper-fpga-besm6.md:39` — “board-level fmax is measured only on
   ECP5; Gowin core-only OOC is in §10” (numbers unchanged).

Check Markdown links after edits:

```powershell
python -X utf8 -m pytest --collect-only -q tests
```

## 3. Archive, do not delete

### 3.1 Orphan VGA/PS/2 note

`docs/vga-ps2-pinmap.md` has zero references and is superseded, but contains
unique mapping options. Archive it and leave a pointer:

```powershell
New-Item -ItemType Directory -Force archive/docs | Out-Null
git mv docs/vga-ps2-pinmap.md archive/docs/vga-ps2-pinmap.md
```

Then add one line to `docs/README.md` (or `docs/dock-pinout.md`) saying the
historical mapping note is in `archive/docs/vga-ps2-pinmap.md`.

### 3.2 Unused placeholder constraints

Only after updating the two comments that mention them
(`fpga/tang138k/tang138k.gowin.tcl:9`, `fpga/tang60k/tang60k.gowin.tcl:9`,
`docs/keyboard-input.md`, `docs/board-bringup.md`):

```powershell
New-Item -ItemType Directory -Force archive/fpga/tang138k, archive/fpga/tang60k | Out-Null
git mv fpga/tang138k/tang138k_placeholder.cst archive/fpga/tang138k/
git mv fpga/tang60k/tang60k_placeholder.cst archive/fpga/tang60k/
# optional, has a doc reference:
git mv fpga/tang60k/tang60k_keyboard_placeholder.cst archive/fpga/tang60k/
```

Keep `tang60k_oss_experimental.cst` — it is documented as a valid manual
experiment, not an obsolete template input.

### 3.3 Tape anomaly (verify first)

```powershell
Get-FileHash tapes/transport.24 -Algorithm SHA256
python -X utf8 tools/verify_tapes.py tapes
# If valid: add an entry to tapes/manifest.json (name, bytes, sha256, source).
# If not valid: remove in a dedicated commit with the hash/evidence in the log.
```

Do not delete `tapes/transport.24` until it is identified.

## 4. Worktrees and merged branches (coordinate first)

`git worktree remove` refuses to remove a dirty tree, which is a useful safety
net. Remove the worktree first, then delete the merged branch with
`git branch -d` (lower-case `-d` refuses unmerged commits).

### 4.1 Clean, merged worktrees (24 stale + 3 redundant)

```powershell
# Stale feature/doc worktrees, all merged into master:
git worktree remove C:\projects\b6-rtl-ee-area
git worktree remove C:\projects\b6-rtl-ee-bringup
git worktree remove C:\projects\b6-rtl-ee-bsram-test
git worktree remove C:\projects\b6-rtl-ee-cdc
git worktree remove C:\projects\b6-rtl-ee-dispatcher
git worktree remove C:\projects\b6-rtl-ee-dock-cst
git worktree remove C:\projects\b6-rtl-ee-dub-loader
git worktree remove C:\projects\b6-rtl-ee-flow
git worktree remove C:\projects\b6-rtl-ee-fpu
git worktree remove C:\projects\b6-rtl-ee-fpu-dsp
git worktree remove C:\projects\b6-rtl-ee-fpu-fast
git worktree remove C:\projects\b6-rtl-ee-hdmi
git worktree remove C:\projects\b6-rtl-ee-hdmi-probe
git worktree remove C:\projects\b6-rtl-ee-keyboard
git worktree remove C:\projects\b6-rtl-ee-meas
git worktree remove C:\projects\b6-rtl-ee-multijob
git worktree remove C:\projects\b6-rtl-ee-paper
git worktree remove C:\projects\b6-rtl-ee-paper-rev
git worktree remove C:\projects\b6-rtl-ee-pnr
git worktree remove C:\projects\b6-rtl-ee-sd-bsram
git worktree remove C:\projects\b6-rtl-ee-sd-loader
git worktree remove C:\projects\b6-rtl-ee-status
git worktree remove C:\projects\b6-rtl-ee-tang-sd
git worktree remove C:\projects\b6-rtl-ee-tang-video-ui
git worktree remove C:\projects\b6-rtl-ee-vga-map
git worktree remove C:\projects\b6-rtl-ee-video
git worktree remove C:\Users\sysadm\AppData\Local\Temp\opencode\b6-base-wt
```

Then delete the merged branches:

```powershell
git branch -d docs/area-audit docs/board-bringup docs/dispatcher-design docs/status-parallel
git branch -d feat/dock-pinout feat/dub-loader feat/flow-opt feat/fpu-dsp
git branch -d feat/hdmi-oss-probe feat/hdmi-phy feat/keyboard feat/multijob-runner
git branch -d feat/pnr-harness feat/sd-loader-integration
git branch -d feat/tang-sd-menu feat/tang-video-ui feat/vga-pinmap feat/video-text
git branch -d fix/sd-page-bsram fpu-div-pack fpu-pipeline meas paper-fpga paper-rev
git branch -d test/bsram-mapping test/cdc-verify
```

Do **not** delete `feat/sd-stream` yet: it is checked out in the dirty
`sd-stream` worktree. Commit/abandon that streaming-SD work first, then delete
the branch with `-d` (it is currently at `master`, so this is safe once the
worktree is clean/removed).

### 4.2 Do not remove yet

| Worktree | Reason |
|---|---|
| `C:\projects\b6-rtl-ee` | main; has untracked console files |
| `C:\projects\b6-rtl-ee-audit` | this audit branch |
| `C:\projects\b6-rtl-ee-fetch` | `fetch-control` is unmerged (rejected experiment) |
| `C:\projects\b6-rtl-ee-sd-stream` | has uncommitted streaming-SD work |

For `fetch-control`, preserve the experiment as a tag before any deletion:

```powershell
git tag archive/fetch-control fetch-control
# only after sign-off:
# git worktree remove C:\projects\b6-rtl-ee-fetch
# git branch -D fetch-control
```

## 5. History blobs (optional, destructive to hashes)

Only if clone size matters and all worktrees are retired:

```powershell
# BACK UP THE REPOSITORY FIRST; this rewrites every commit hash.
# git filter-repo --invert-paths `
#   --path sv/generated `
#   --path tools/GeneratedGateSim `
#   --path synth/soc/logs
```

The deleted blobs are in `master` ancestry:
`sv/generated/composite/besm6_gate_machine.sv` (9.5 MB),
`tools/GeneratedGateSim/Generated.cs` (5.4 MB), and
`synth/soc/logs/besm6_soc_elab_20261130-183523.vvp` (412 KB). A normal
`git gc` will not remove them while the commits are reachable.

## 6. Test and CI follow-up

```powershell
# Collection only — no simulator required.
python -m pytest --collect-only -q tests

# Full run requires Icarus, Yosys/Verilator for some tests, the C# bridge,
# and the external reports/ tree. Expect skips on a clean checkout.
python -X utf8 -m unittest discover -s tests -v
```

Recommended doc note: fast CI runs only `tests.test_ci_contract`,
`tests.test_monsys_compare`, and `tests.test_dhrystone_output.GostDecoderTest`
(`tools/ci_run.py:79-83`). The “6 skipped” figure in `status.md`/papers is a
full-environment snapshot, not a clean-checkout result.
