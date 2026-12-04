# Phase 0: host-side sequential multi-job runner

Status: **host-side tooling only**. No RTL change, no synthesis, no
place-and-route, no native OS. This is Phase 0 of
[`dispatcher-design.md`](dispatcher-design.md) §7.

> **This is sequential batch execution, not multiprogramming.**
> A job runs to completion (or to its host timeout) before the next job starts.
> There is no shared memory between jobs, no PCB, no scheduler, no context
> switch, no timer preemption, no I/O overlap, no native OS and no
> simultaneous execution. The runner proves job packaging, isolation of host
> state and per-job reporting. It does not prove a dispatcher.

## 1. What Phase 0 does

`tools/run_jobs.py` is a host-side queue over the existing one-job simulator
paths:

1. Resolve `.dub` jobs from paths, a directory, or a text/JSON manifest.
2. For each job, in order:
   - create a **fresh** work directory below `--out`;
   - render `--sim-command` and start it as a **fresh child process**;
   - enforce a hard per-job host timeout;
   - capture stdout and stderr to separate files;
   - parse `retired`, `cycles` and `CPI` when the simulator reports them;
   - merge a simulator `summary.json`/`result.json` when present;
3. Write `results.json` and `summary.md`.

The next job starts only after the previous process has exited or was killed.
Wall-clock is therefore the sum of the jobs (plus process startup), not the
maximum.

Phase 0 differs from the later dispatcher phases:

| Phase | What runs | Switching | Isolation |
|---|---|---|---|
| **0 (this tool)** | host process per `.dub`, one at a time | process exit; no guest context switch | fresh process and work directory; no shared guest memory |
| 1 | RTL cooperative dispatcher, two tasks | voluntary SVC/yield | cooperative only; no preemption |
| 2 | RTL timer preemption and I/O interrupts | timer/IRQ context switch | per-task MMU/IRQ state only after the CSR paths exist |
| 3 | native OS/dispatcher image | OS-defined | native media, MMU, privilege and boot path are still blocked |

Phase 0 does **not** implement any row below Phase 0. The RTL is unchanged.

## 2. What one `.dub` job is, and the exact commands

A `.dub` is text. The existing hosted path turns it into a COSY job script on
media drum 1 and boots the hosted MONSYS job flow. The C# reference is the
reference implementation; the RTL path compares against a load-time C# fixture.
Neither is a native OS boot.

There is no single ``.dub -> vvp`` command in this tree. `tools/rtl_sim.py`
preloads a `.mem` fixture and cannot parse a `.dub`. The required hook is the
C# load-time fixture export: either `tools/dub_regression.py` (hosted
`besm6_machine_tb`, one job) or `tools/monsys_retire_compare.py --job`
(hosted MONSYS top). Both are exact one-job invocations; the first is the
runner default.

### 2.1 C# reference CLI

Exact one-job command (verified in this worktree):

```powershell
dotnet C:\projects\besm6.net\src\Besm6.Cli\bin\Release\net8.0\besm6.dll `
  run examples/assem.dub `
  --speed max --limit 900000 --no-wall-clock --stats --machine-state
```

- run it from `C:\projects\besm6.net` (or otherwise make its `tapes/`
  directory available);
- exit `0` means `Halted by STOP`;
- exit `2` means the instruction limit was reached;
- exit `1` means an error;
- stdout contains `Halted by STOP ... after N instructions` and an
  `Execution stats: {...}` JSON line with `completedInstructions` and
  `modelCycles`.

Observed for `examples/assem.dub` in this worktree:

```text
Halted by STOP at 0202 after 880205 instructions
Execution stats: {"statistics":{"completedInstructions":880206,...,"modelCycles":1471155,...}}
```

The prose count and the statistics count can differ by one (STOP accounting);
`run_jobs.py` prefers the JSON `completedInstructions` field. `modelCycles` is
the C# **model** cycle count, not RTL cycles, so its CPI is not comparable with
the RTL CPI tables in [`regression.md`](regression.md).

### 2.2 Hosted RTL harness

Exact canonical one-job command (from [`monsys.md`](monsys.md), with a **new**
output directory):

```powershell
python -u -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-assem-<new>" `
  --job examples/assem.dub --count 900000 --max-cycles 8000000 --allow-stop
```

Successful completion prints:

```text
Matching STOP before limit: 880206 retire boundaries
RETIRE_OK instructions=880206
MEMORY_OK words=32768
OUTPUT_OK chars=1302
```

This requires a built `tools/CSharpBridge` (`.exe` or `dotnet`), the
`C:\projects\besm6.net` reference repository with `tapes/`, and Icarus
Verilog. It is a hosted fixture comparison, not a native OS boot.

### 2.3 Default command used by `run_jobs.py`

When `--sim-command` is omitted, the runner invokes the existing one-job
comparison for exactly one job:

```powershell
python -X utf8 tools/dub_regression.py `
  --out-root <job-workdir> --run-id run `
  --pattern examples/assem.dub --csharp-repo <besm6.net> `
  --instr-limit 20000000 --maxc 40000000 --sim-timeout <timeout>
```

`dub_regression.py` exports the C# load-time fixture, runs the hosted
`besm6_machine_tb` RTL harness with `+EXPECT=3`, and compares STOP, final
CPU state, all 32K memory words and the decoded output. It writes
`<job-workdir>/run/summary.json`; `run_jobs.py` merges that evidence into its
own result. This is the closest existing one-job invocation to the Phase 0
design text.

The default command is only for jobs **inside this repository** because
`dub_regression.py` discovers jobs relative to the project root. For an
external `.dub`, pass an explicit `--sim-command`.

### 2.4 Verilator/hybrid or any other one-job command

`--sim-command` is deliberately generic. For example, the existing hybrid
executable can be used through `dub_regression.py`:

```powershell
python -X utf8 tools/run_jobs.py --out "$env:TEMP\jobs-hybrid" `
  --jobs examples/assem.dub `
  --sim-command "python ""{root}/tools/dub_regression.py"" --out-root ""{workdir}"" --run-id run --only ""{dub_rel}"" --hybrid-exe ""C:/path/to/Vbesm6_machine_tb.exe"" --instr-limit {instr_limit} --maxc {max_cycles}"
```

The runner does not assume a particular simulator: it captures the process,
parses common counter spellings, and trusts the exit status plus any
`summary.json`/`result.json` evidence the command writes.

## 3. Usage

```powershell
# Resolve and render commands, execute nothing.
python -X utf8 tools/run_jobs.py --out "$env:TEMP\jobs-dry" --dry-run `
  examples/assem.dub examples/b/hello.dub

# Sequential hosted RTL runs, one fresh process per job.
python -X utf8 tools/run_jobs.py --out "$env:TEMP\jobs-rtl" `
  --jobs examples/assem.dub --jobs examples/b/hello.dub `
  --timeout 7200

# A directory (recursive *.dub).
python -X utf8 tools/run_jobs.py --out "$env:TEMP\jobs-dir" `
  --directory examples --timeout 7200

# A manifest.
python -X utf8 tools/run_jobs.py --out "$env:TEMP\jobs-manifest" `
  --manifest jobs.txt --timeout 7200

# C# reference CLI via a custom command template and its working directory.
$template = '["dotnet", "{csharp_cli}", "run", "{dub}", "--speed", "max", "--limit", "{instr_limit}", "--no-wall-clock", "--stats", "--machine-state"]'
python -X utf8 tools/run_jobs.py --out "$env:TEMP\jobs-cs" `
  --jobs examples/assem.dub --jobs examples/algol.dub `
  --sim-command $template --sim-cwd C:\projects\besm6.net `
  --instr-limit 900000 --timeout 120
```

`--jobs` is a **repeatable job input**, not a worker count. Phase 0 always has
concurrency `1`; there is no parallel option. Use `--fail-fast` to stop the
queue after the first non-PASS job (default: continue).

### 3.1 Inputs

- Positional paths: files, directories or globs.
- `--jobs` / `--job`: one path per flag, repeatable.
- `--directory` / `--dir`: recursively adds `*.dub`.
- `--manifest`: text or JSON. Paths are resolved relative to the manifest.
  - text: one path per line; `#` comments; optional `path<TAB>name`;
  - JSON: a list, or `{"jobs": [...]}`; entries are strings or
    `{"dub": "...", "name": "..."}`.

Example text manifest:

```text
# path relative to this manifest
examples/assem.dub
examples/b/hello.dub	hello
```

Example JSON manifest:

```json
{"jobs": [
  {"dub": "examples/assem.dub", "name": "assem"},
  "examples/b/hello.dub"
]}
```

Duplicate resolved paths are run once (a warning is printed). Jobs are run in
the order they were collected; directory scans are sorted deterministically.

### 3.2 Command-template placeholders

| Placeholder | Value |
|---|---|
| `{python}` | current Python interpreter |
| `{root}` | this repository root |
| `{reference}` | C# reference repository |
| `{csharp_cli}` | `<reference>/src/Besm6.Cli/bin/Release/net8.0/besm6.dll` |
| `{dub}` / `{job}` | absolute `.dub` path |
| `{dub_rel}` | path relative to `{root}` when possible |
| `{name}` | job name (manifest name or file stem) |
| `{index}` | 1-based queue position |
| `{workdir}` | fresh per-job work directory |
| `{out}` | run output directory |
| `{timeout}` | per-job host timeout in seconds |
| `{instr_limit}` | `--instr-limit` |
| `{max_cycles}` | `--max-cycles` |

The template is split before substitution, so a placeholder that expands to a
path with spaces stays one argument. A JSON array of tokens is accepted and is
the safest form on Windows. A literal Windows backslash in the template itself
should be written with forward slashes or as a JSON token array.

### 3.3 Options that matter for a batch

| Option | Meaning |
|---|---|
| `--out DIR` | new output directory; an existing non-empty directory is refused |
| `--timeout S` | hard per-job host timeout; timeout is never PASS |
| `--dry-run` | resolve/render/write a report, execute nothing |
| `--list` | list resolved jobs and exit |
| `--sim-command TEMPLATE` | one-job command template |
| `--sim-cwd DIR` | child working directory (use the C# repo for its CLI) |
| `--env K=V` | add an environment variable (repeatable) |
| `--instr-limit N` | reference instruction limit for the default template |
| `--max-cycles N` | RTL cycle limit for the default template |
| `--fail-fast` | stop after the first non-PASS job |

Exit codes: `0` all PASS or DRY_RUN, `1` any FAIL/ERROR, `2` usage/input error,
`3` at least one host TIMEOUT.

## 4. Results

Every run writes:

| Artifact | Meaning |
|---|---|
| `<out>/results.json` | machine-readable queue and per-job records |
| `<out>/summary.md` | human-readable table plus explicit non-claims |
| `<out>/jobs/NNN-name/stdout.log` | captured stdout |
| `<out>/jobs/NNN-name/stderr.log` | captured stderr |
| `<out>/jobs/NNN-name/command.txt` | exact rendered command |
| `<out>/jobs/NNN-name/job-run.json` | same per-job record as in `results.json` |
| `<out>/jobs/NNN-name/...` | simulator evidence (`summary.json`, traces, memory) |

`results.json` starts with:

```json
{
  "schema": "besm6-multijob-runner-v1",
  "phase": 0,
  "mode": "sequential",
  "concurrency": 1,
  "isMultiprogramming": false,
  "counts": {"PASS": 2},
  "totals": {"wallSeconds": 1.447, "retired": 1667872, "cycles": 2831645},
  "jobs": [
    {
      "index": 1,
      "name": "assem",
      "dub": "examples/assem.dub",
      "status": "PASS",
      "simStatus": null,
      "exitCode": 0,
      "timedOut": false,
      "wallSeconds": 0.756,
      "retired": 880206,
      "cycles": 1471155,
      "cpi": 1.671,
      "checks": {},
      "stdoutLog": ".../stdout.log",
      "stderrLog": ".../stderr.log",
      "command": ["dotnet", "...", "run", "..."]
    }
  ]
}
```

Statuses:

- `PASS`: process exit 0 and no failure marker/evidence conflict;
- `FAIL`: nonzero exit, a simulator `summary.json` status other than PASS, or a
  negative comparison marker;
- `TIMEOUT`: the **host** killed the job at `--timeout`;
- `ERROR`: the command could not be rendered/started or the work directory
  could not be created;
- `DRY_RUN`: no process was started.

A simulator's own `TIMEOUT` (for example `dub_regression.py` hitting `+MAXC`)
is reported as `FAIL` with `simStatus: "TIMEOUT"`; it is not confused with a
host timeout.

`CPI` is used as reported if the simulator prints it; otherwise it is
`cycles / retired` when both counters are present. C# model cycles and RTL
cycles are different quantities, so do not compare their CPI directly.

## 5. Tests

`tests/test_multijob_runner.py` uses a tiny fake simulator and does not need
Icarus, Verilator or the C# bridge:

```powershell
python -X utf8 -m unittest tests.test_multijob_runner -v
```

Covered:

- queue order and one fresh work directory/process per job;
- separate stdout/stderr logs and no cross-job log leakage;
- retired/cycles/CPI parsing, including merging a simulator `summary.json`;
- host timeout is `TIMEOUT`, is killed, and is never PASS;
- simulator failure is `FAIL`, the queue continues by default, `--fail-fast`
  stops it;
- `--dry-run` renders but executes nothing;
- directory and JSON-manifest discovery, including relative paths;
- an external job requires `--sim-command` for the default RTL path;
- unknown template placeholders are a usage error.

Current result in this worktree: **8 tests, OK**.

### 5.1 Real C# smoke run

The runner was also exercised against the real C# CLI on two examples
(`assem`, `algol`) with `--instr-limit 900000`, `--timeout 120`, and
`--sim-cwd C:\projects\besm6.net`. Both jobs were `PASS`; the runner parsed:

| Job | retired | model cycles | CPI (C# model) | wall |
|---|---:|---:|---:|---:|
| `assem` | 880206 | 1471155 | 1.671 | 0.756 s |
| `algol` | 787666 | 1360490 | 1.727 | 0.691 s |

This proves the runner's process/timeout/report path against a real simulator.
It is the C# model, not the RTL harness, and not a dispatcher.

The default hosted RTL command was **not** run end-to-end in this Phase 0
worktree: it needs a built `tools/CSharpBridge` and an Icarus compile/run, which
takes minutes per job and shares the host with the existing SoC synthesis job.
The exact invocation is in §2.2/§2.3; the missing local hook at the time was
`tools/CSharpBridge/bin/Release/net8.0/CSharpBridge.exe` (the tool can also
build it with `dotnet run --project tools/CSharpBridge -c Release`) plus the
Icarus run. No RTL result is claimed from this Phase 0 work.

## 6. Verified, estimated, not claimed

**Verified in this worktree**

- `tools/run_jobs.py` dry-run over two repository jobs;
- eight fake-simulator tests, including timeout, failure and summary evidence;
- two real sequential C# CLI jobs with parsed counters.

**Estimate / expected**

- wall-clock is the sum of jobs plus small process-start overhead;
- memory is one simulator process at a time; no concurrent guest state;
- the default RTL command's per-job cost is the existing `dub_regression.py`
  cost (C# fixture + one Icarus compile + one RTL run).

**Not claimed**

- no multiprogramming, no native OS, no PCB, no context switch, no scheduler;
- no timer preemption, no I/O overlap, no fairness, no memory isolation;
- no RTL change and no Phase 1–3 implementation;
- no native MONSYS OS boot; the hosted fixture path remains the only proven
  functional path;
- no synthesis, place-and-route, timing, fmax or area result;
- a simulator `PASS` is only what that simulator reported; the runner does not
  independently re-compare state, memory or output.

## 7. What would make the default RTL path runnable here

1. Build the bridge once:
   `dotnet build tools/CSharpBridge -c Release`.
2. Make Icarus discoverable (`IVERILOG_BIN`, `--iverilog-bin`, or the portable
   temp install used by the tests).
3. Ensure `C:\projects\besm6.net\tapes` exists (or pass `--reference`).
4. Run one short job first, for example:
   `python -X utf8 tools/run_jobs.py --out "$env:TEMP\jobs-one" --jobs examples/assem.dub --timeout 7200`.

The next real Phase 0 acceptance step is then to run at least
`examples/assem.dub` and `examples/b/hello.dub` sequentially and check that
each per-job result is identical to its single-job run, with no cross-job
memory or output leakage. That check is not claimed yet; it is the remaining
Phase 0 evidence task.
