# All-`.dub` RTL regression runner

`tools/dub_regression.py` runs discovered `examples/**/*.dub` jobs through the
hosted C# reference (`tools/CSharpBridge`) and the `besm6_machine_tb` RTL
harness, then compares final state, final memory and decoded output.

This is a hosted functional fixture comparison. It is **not** a native MONSYS
OS boot and it makes no synthesis or timing claim.

## Usage

```powershell
# Discover jobs without running them.
python -X utf8 tools/dub_regression.py --list --out-root "$env:TEMP\dub-reg"

# One short job with explicit limits.
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\dub-reg" --only assem `
  --instr-limit 2000000 --maxc 6000000

# All 13 jobs. Use a fresh root; each invocation creates a new run directory.
python -X utf8 tools/dub_regression.py --out-root D:\besm6-regression
```

Required inputs:

- a C# repository containing `tapes/` (`--csharp-repo`, default
  `../besm6.net` next to this project);
- either a built `tools/CSharpBridge/bin/Release/net8.0/CSharpBridge.exe` or
  `dotnet` on `PATH` (`--csharp-mode`, `--csharp-exe`);
- Icarus Verilog (`IVERILOG_BIN`, `--iverilog-bin`, or a discoverable install).

`--only`/`--exclude` accept a glob, a filename, or a substring of the relative
path. `--pattern` changes the discovery glob. `--run-id` names the run
directory; an existing directory is never reused. Job results are written as
`<run>/summary.json`, `<run>/summary.md`, and `<run>/<job>/result.json`.

## Statuses

| Status | Meaning |
|---|---|
| `PASS` | RTL reached STOP and K/H/A/Y/R/C, every final-memory word and the decoded output match C#. |
| `BLOCKED` | Trap, stalled blocker, or STOP with a failed required comparison. |
| `UNSUPPORTED` | Unsupported RTL opcode, or a fixture mount the current simulation memory model cannot represent. |
| `TIMEOUT` | RTL hit `+MAXC`, or the C# reference hit its instruction limit. |
| `TOOL_ERROR` | Build/export/parse/invocation failure, including a missing input image. |

M1..M15 are reported and warned about on mismatch, but they are not part of the
required `PASS` checks (the harness halt line does not print C-active, historical
ApplyC / `c_active`, so that
field is also informational only).

## Media mapping

The tool reads the C# fixture's initial mounts and refuses to invent a mount:

- `Disk` unit 24 -> `+DISK` with `+TAPE_ID` and `+DISK_RW`;
- other `Disk` units (for example the B tape on unit 31) ->
  `+VOLUME1`/`+VOLUME2` with `_ID`, `_RW` and `_PRESENT`;
- known runtime tapes requested by the job but absent from the load-time
  fixture (`bemsh.739`, `b.7`, `librar.12/37`) -> next free `+VOLUME<n>` with
  the real `TapeImage` volume id; missing image or exhausted slots are explicit
  errors, never a fake mount;
- `Drum` units 0/1/14/16/17 -> `+DRUM0/1/14/16/17`.

BEMSH is now a verified PASS through this runner: `1 043 000` retired, STOP,
state/memory/output exact.

Drum hex images are rewritten at absolute bank addresses (`unit * 32768`)
because `$readmemh` treats `@address` as an absolute array index; `+DRUM1`
therefore starts at `@008000`. Disk/volume images stay relative and are staged
by `besm6_media_mem_sim`.

## Known limitations

- Only drum units 0/1/14/16/17 can be preloaded by the current simulation
  memory model; other initial drum units are `UNSUPPORTED`.
- At most two non-unit-24 disk volumes fit in the free catalog slots.
- `besm6_machine_tb` cannot preload a non-zero initial A/Y/R/C/M state, so such
  a fixture is `UNSUPPORTED`.
- C# and RTL run independently; there is no lockstep instruction comparison.
  `--maxc` limits RTL cycles while `--instr-limit` limits C# instructions.
- Output equality is exact after `tools/gost_decode.py`. Known RTL print-buffer
  rendering defects make some otherwise-correct jobs `BLOCKED` on output.
- Long jobs are CPU-bound; use a fresh output root and allow enough
  `--sim-timeout`/`--csharp-timeout`.
