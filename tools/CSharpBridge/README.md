# CSharpBridge — C# reference fixtures

`CSharpBridge` exports a C# reference fixture and, with an instruction limit,
runs the same job so RTL/hybrid results can be compared. It writes
`fixture.json` (load-time state) and, when executed, `reference.json`
(`result`/`cpu`/`memory`/`output`/`finalMedia`) into a **new** output directory.

## Build

From the repository root (the worktree):

```powershell
dotnet build tools/CSharpBridge -c Release
```

The project defaults `Besm6Root` to `..\..\..\besm6.net`; override with
`--property:Besm6Root=C:\projects\besm6.net` if your layout differs.

## Usage

```text
CSharpBridge <besm6.net directory> <job.dub> <new-output-directory>
             [reference-instruction-limit] [trace-file] [trace-start-step]
             [mem-watch-addresses-octal-comma] [trace-stride] [trace-hashes]
             [memory-dump-step] [memory-dump-file] [--native-hardware]
             [--keys <csv-or-string>] [--keys-file <path>]
             [--keys-eof <throw|eof>]
```

The first three positional arguments are required. The output directory must
not already exist. `steps = 0` exports the load-time fixture only (no
`reference.json`).

Options:

| Option | Meaning |
| --- | --- |
| `--native-hardware` | Use the native hardware supervisor owner instead of the hosted functional reference. |
| `--keys <csv-or-string>` | Queue guest input lines for the DubnaLoader/E71 terminal read. Commas separate lines; a value without commas is one line. `\,` and `\\` escape a literal comma/backslash; `\n`, `\r`, `\t` expand to control characters. |
| `--keys-file <path>` | Append one input line per file line (UTF-8; blank lines become empty input lines). May be combined with `--keys`. |
| `--keys-eof <mode>` | What to return when the queue is empty: `throw` (default) preserves the existing `InvalidOperationException` refusal; `eof` returns the empty string that `CernLibFixture` uses for host EOF. |

Without any scripted-input option the bridge keeps its original behavior: the
first E71 `flags = 6` (terminal input) read throws
`Interactive host input is not allowed in a reference fixture.`

`reference.json` gains a `scriptedInput` object only when scripted input is
enabled (`lines`, `linesConsumed`, `eof`, `source`). Default output is
unchanged.

## Example: interactive 2048

`2048.dub` reads one line per move through E71 (`readc`); commands are
`W`/`A`/`S`/`D`/`Q` followed by the host's line submit (Enter). The bridge
returns the line text **without** a trailing newline, matching the Web/Android
hosts; E71 converts it to KOI-7 and appends a NUL terminator.

```powershell
$repo = "C:\projects\besm6.net"
$job  = "$repo\examples\games\2048.dub"
$out  = "$env:TEMP\opencode\cskeys-2048"
$exe  = "tools\CSharpBridge\bin\Release\net8.0\CSharpBridge.exe"

& $exe $repo $job $out 20000000 --keys "W,A,S,D,Q"
```

Expected: `result.success = true`, `result.stopped = true`,
`scriptedInput.linesConsumed = 5`, and `output` ends with
`FINAL SCORE:      8  MOVES:      4` (fill changes; exact score depends on
the key sequence).

## E71 line semantics and residual risk

- Input is **line-oriented**, not per character. Each callback call consumes one
  queued line.
- The line is returned as-is (no `\n`). E71 (`HostedTerminalService`) encodes
  it as KOI-7, appends a NUL if it fits, and the guest sees that buffer.
- An **empty line** is meaningful: 2048's `readc` leaves `cmd = ' '` and loops
  for another read. `--keys-eof eof` therefore does not terminate 2048 — it
  spins until the instruction limit. Use `Q` (or another guest quit command)
  to end the program cleanly.
- The shared E71 service emits its standard `-\r` prompt before each read. The
  bridge does not suppress it, so it appears in `output` after the game's own
  `MOVE (W/A/S/D/Q):` prompt.
- `--keys` feeds `DubnaLoader.Input` (hosted functional reference). The
  `--native-hardware` supervisor console path is not wired to this queue.
