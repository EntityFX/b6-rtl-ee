# Tang 60K / 138K OSS P&R flow (`nextpnr-himbaechel`)

Status: **harness ready, tiny-design smoke measured on both devices, full-SoC
P&R not run**.  There is no full-SoC JSON in the tree yet and the host RAM is
shared with a running SoC synthesis, so this document deliberately prepares the
exact flow instead of claiming a full fit.

Labels used here:

- **measured** — produced by a command in this branch on the development host;
- **estimate** — arithmetic or expectation, not a tool result;
- **not claimed** — no evidence yet.

## 1. What is ready

| File | Purpose |
|---|---|
| `fpga/tang60k/run_pnr.ps1` | GW5AT-60B smoke/full P&R harness |
| `fpga/tang138k/run_pnr.ps1` | GW5AST-138C smoke/full P&R harness |
| `fpga/common/pnr_smoke_counter.sv` | tiny counter whose ports match the real Dock CSTs |
| `tools/pnr_report.py` | nextpnr JSON+log → Markdown summary |
| `tests/test_pnr_harness.py` | existence/flag/parser tests; no heavy P&R |

The scripts use the real Dock CSTs (`tang60k_dock.cst`,
`tang138k_dock.cst`), the real SDC constraints in full mode, and the OSS
`nextpnr-himbaechel` + `gowin_pack` tools.  They do not modify RTL or the CST pin
locations.

## 2. Exact device and tool strings

These strings were discovered from the existing docs, the installed OSS
chipdb filenames, and the `apycula`/`gowin_pack` device names.  They are not
guesses:

| Item | Tang 60K | Tang 138K |
|---|---|---|
| `nextpnr-himbaechel --device` | `GW5AT-LV60PG484AC1/I0` | `GW5AST-LV138PG484AC1/I0` |
| OSS chipdb file | `chipdb-GW5AT-60B.bin` | `chipdb-GW5AST-138C.bin` |
| `gowin_pack -d` | `GW5AT-60B` | `GW5AST-138C` |
| real CST | `fpga/tang60k/tang60k_dock.cst` | `fpga/tang138k/tang138k_dock.cst` |
| SDC | `fpga/tang60k/tang60k.sdc` | `fpga/tang138k/tang138k.sdc` |
| full-SoC top | `besm6_tang60k_top` | `besm6_tang138k_top` |
| default full JSON | `fpga/tang60k/logs/besm6_tang60k.json` | `fpga/tang138k/logs/besm6_tang138k.json` |

Notes:

- The vendor EDA name `GW5AST-LV138PG484A` is **not** the OSS `--device`
  string.  `docs/dock-pinout.md` already records the OSS form
  `GW5AST-LV138PG484AC1/I0`.
- **Do not pass `--vopt family=GW5A`** to this nextpnr build.  The older
  example in `docs/dock-pinout.md` §5 includes it; with this exact tool version
  that was measured to write `packer.chipdb=GW5A` into the routed JSON, and
  `gowin_pack` then rejects the netlist with “generated for chip GW5A, but
  chip … is specified”.  Omitting `--vopt family` lets nextpnr infer the
  family and writes the exact `GW5AT-60B` / `GW5AST-138C` string expected by
  `gowin_pack`.
- `gowin_pack` prints Python warnings about Numpy/Msgspec/fastcrc being
  unavailable.  They are performance warnings, not pack failures.

## 3. Modes

### 3.1 Smoke mode — tiny counter on the real CST

Smoke mode synthesises `fpga/common/pnr_smoke_counter.sv`, then runs
`nextpnr-himbaechel` pack/place/route and `gowin_pack`.  It exercises the CST
parser and chipdb but is **not** a BESM-6 fit and **not** a board test.

```powershell
# 60K
pwsh -NoProfile -File fpga/tang60k/run_pnr.ps1 `
  -Mode Smoke -Beta 0.8 -Freq 50

# 138K
pwsh -NoProfile -File fpga/tang138k/run_pnr.ps1 `
  -Mode Smoke -Beta 0.8 -Freq 50
```

Useful smoke switches:

- `-Beta 0.5,0.8,1.0` — sweep the heap-placer beta (the default);
- `-Seed N` and `-Threads N`;
- `-NoBitstream` — skip `gowin_pack`;
- `-PackOnly` — stop after packing;
- `-NoRoute` — place but do not route;
- `-OutDir <path>` — keep artifacts outside the ignored `logs/` directory.

**Measured** on 2026-12-05 (OSS CAD Suite, nextpnr-0.11.1-134-ge8cf7979,
beta 0.8, seed 1, `-Freq 50`):

| Device | `--device` | LUT4 | DFF | BSRAM | ALU | IOB | BUFG | PLL | fmax | WNS | warnings/errors | bitstream |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 60K | `GW5AT-LV60PG484AC1/I0` | 8 / 59,904 | 24 / 59,904 | 0 / 118 | 26 / 44,928 | 18 / 285 | 1 / 16 | 0 / 3 | 402.58 MHz | +17.52 ns | 0 / 0 | 17,307,358 B |
| 138K | `GW5AST-LV138PG484AC1/I0` | 9 / 138,240 | 24 / 138,240 | 0 / 340 | 24 / 103,680 | 18 / 297 | 1 / 1 | n/a | 396.04 MHz | +17.47 ns | 0 / 0 | 34,690,078 B |

The 138K tiny run is **not too heavy** on this host: pack/place/route completed
in well under a minute.  A full-SoC 138K run will still be much larger; if RAM
is tight use `-PackOnly` or `-NoRoute` and say which step was run.

### 3.2 Full mode — existing full-SoC JSON

Full mode does **no synthesis**.  It requires a JSON produced by
`synth_gowin` for the board top.  The expected producer command is:

```powershell
# 60K (not run in this branch)
yosys -p "plugin -i slang; read_slang -I sv/rtl --top besm6_tang60k_top -f fpga/tang60k/besm6_tang60k.f; synth_gowin -family gw5a -top besm6_tang60k_top -json fpga/tang60k/logs/besm6_tang60k.json"

# 138K (not run in this branch)
yosys -p "plugin -i slang; read_slang -I sv/rtl --top besm6_tang138k_top -f fpga/tang138k/besm6_tang138k.f; synth_gowin -family gw5a -top besm6_tang138k_top -json fpga/tang138k/logs/besm6_tang138k.json"
```

Then run (recommended: 138K first, then 60K):

```powershell
# 138K full SoC — exact command when the JSON lands
pwsh -NoProfile -File fpga/tang138k/run_pnr.ps1 `
  -Mode Full `
  -Json fpga/tang138k/logs/besm6_tang138k.json `
  -Beta 0.5,0.8,1.0 -Seed 1 -Threads 8

# 60K full SoC — exact command when the JSON lands
pwsh -NoProfile -File fpga/tang60k/run_pnr.ps1 `
  -Mode Full `
  -Json fpga/tang60k/logs/besm6_tang60k.json `
  -Beta 0.5,0.8,1.0 -Seed 1 -Threads 8
```

If the host is RAM-constrained, run one beta at a time:

```powershell
pwsh -NoProfile -File fpga/tang138k/run_pnr.ps1 -Mode Full `
  -Json <json> -Beta 0.8 -Seed 1 -Threads 8
```

A full-SoC fit, timing closure and board bitstream are **not claimed** until
these commands actually run and the resulting reports are reviewed.

## 4. Inputs, outputs and naming

Inputs:

- a synth JSON whose top module is `besm6_tang60k_top` /
  `besm6_tang138k_top`;
- the real CST (fixed in the script);
- the real SDC in full mode (disable with `-NoSdc`);
- the OSS chipdb and tools.

Outputs in `-OutDir` (default
`fpga/tang{60k,138k}/logs/pnr-<mode>-<timestamp>/`, which is git-ignored):

| Output | Meaning |
|---|---|
| `<base>-routed-b<beta>-s<seed>.json` | nextpnr `--write` routed design |
| `<base>-report-b<beta>-s<seed>.json` | nextpnr `--report` utilisation/timing JSON |
| `<base>-pnr-b<beta>-s<seed>.log` | nextpnr `--log` |
| `<base>-b<beta>-s<seed>.fs` | `gowin_pack` bitstream (unless `-NoBitstream`) |
| `summary.md` | Markdown table from `tools/pnr_report.py` |
| `synth-gowin.log` | smoke-mode synthesis log only |

Each beta/seed gets its own tag, so a sweep cannot overwrite an earlier run.

## 5. How to read the report

`tools/pnr_report.py` accepts one or more `--report`/`--log` pairs and emits:

- LUT4, DFF, BSRAM, ALU, IOB, DSP, BUFG, PLL as `used / available (percent)`;
- worst-clock `fmax` and its `target`;
- `WNS = 1000 / target - 1000 / fmax` in ns;
- `Warnings` and `Errors` counted from `Warning:` / `ERROR:` log lines;
- seed, beta and device passed by the harness.

```powershell
python tools/pnr_report.py `
  --report fpga/tang138k/logs/pnr-Full-.../x-report-b0.8-s1.json `
  --log    fpga/tang138k/logs/pnr-Full-.../x-pnr-b0.8-s1.log `
  --device GW5AST-LV138PG484AC1/I0 --seed 1 --beta 0.8
```

Reading rules:

- **`n/a`** means the bucket is absent from that report/device (for example,
  the 60K OSS report has no DSP bucket and the 138C tiny report has no PLL
  bucket), or no log was supplied.  It does not mean zero.
- If several clocks exist, the table shows the clock with the **worst WNS**.
  Inspect the JSON `fmax` object for every clock before claiming closure.
- `--timing-allow-fail` makes nextpnr return 0 even when timing fails.
  **Exit 0 is not timing closure.**  A negative WNS is the timing result.
- Warnings/errors are log-line counts, not a substitute for reading the log.
  Hold/min violations may appear as informational lines rather than `ERROR:`;
  the parser notes hold-related lines in the Markdown footer.

## 6. Known caveats

1. **Default heap placer can fail at high LUT occupancy.**  The measured 60K
   pipeline-core OOC run used **24,967 LUT4 = 41.7 %** of 59,904 and the
   default heap placer failed to find a legal placement; `--placer-heap-beta
   0.8` was required.  This is why the harness defaults to a
   `0.5,0.8,1.0` sweep.  **Measured** (OOC core, not full SoC).
2. **60K OOC timing is below the board clock choices.**  The pipeline-core OOC
   result was **21.37 MHz** at beta 0.8, with **175 hold/min violations** and
   11 warnings.  That is below the 25 MHz stub and far below 33 MHz.
   **Measured** OOC, **not claimed** for the full board top.
3. **138C OOC timing is also unclosed.**  The pipeline-core OOC result was
   **20.31 MHz**, 24,967 LUT4, 4,484 FF, experimental CST, hold/timing
   warnings.  **Measured** OOC, **not claimed** for the full SoC or board.
4. **Hold violations are real in the existing OOC experiments.**  nextpnr's
   JSON report does not carry a hold summary; read the log and the footer
   notes.  A routed design with hold violations is not a board sign-off.
5. **The CST pin locations are real but experimental for this OSS flow.**  The
   Dock CST has Sipeed locations, but it has not been fitted in Gowin EDA or
   tested on a board; UART RX revision, key polarity, SD CD/WP tie-offs and
   bank VCCIO still need review.  The scripts do not change any pin.
6. **Clock target is a policy choice.**  The default `-Freq` is 25 MHz because
   the OSS `besm6_tang_clock` stub divides the 50 MHz V22 oscillator by 2.
   The SDC also constrains the 50 MHz input.  For the 33 MHz PLL path, change
   the SDC/generated-clock names and pass the desired `-Freq`; do not treat
   the default 25 MHz as a board claim.
7. **Full-SoC capacity is not proven.**  The 60K is a 32K-only profile with
   tight BSRAM (96 main + video + SD) and a 41.7 %-LUT core already; the 138K
   is the safer target.  A full fit is **not claimed** for either until the
   JSON exists and this flow runs.
8. **No vendor EDA, DDR3, HDMI or board test.**  This is an OSS
   `nextpnr-himbaechel` + `gowin_pack` flow only.  It does not generate the
   Gowin DDR3 controller IP, does not close HDMI/TMDS, and does not program or
   test a board.
9. **Do not pass `--vopt family=GW5A`.**  See §2; it breaks `gowin_pack` with
   this nextpnr version.
10. **Run one full-SoC P&R at a time.**  A beta sweep is three independent
    place/route runs; the host RAM and runtime cost multiply.  The scripts do
    not run in parallel.

## 7. Validation record

**Measured** on 2026-12-05 in the `feat/pnr-harness` worktree:

- 60K smoke: synth + pack/place/route + `gowin_pack` exit 0, bitstream written,
  summary generated.
- 138K smoke: same, full tiny run (not `--pack-only`/`--no-route`), exit 0,
  bitstream written.
- `python -m pytest tests/test_pnr_harness.py -q` → **7 passed**.
- Full-SoC mode without a JSON exits 127 and prints the producer command
  (checked on both board scripts).

**Not claimed:** any full-SoC fit, full-SoC fmax, full-SoC bitstream, board
test, or timing closure.  Those require the JSON and a real run.

## 8. Files

| File | Purpose |
|---|---|
| `fpga/tang60k/run_pnr.ps1` | 60K smoke/full harness |
| `fpga/tang138k/run_pnr.ps1` | 138K smoke/full harness |
| `fpga/common/pnr_smoke_counter.sv` | tiny CST-compatible smoke design |
| `tools/pnr_report.py` | JSON+log → Markdown report |
| `tests/test_pnr_harness.py` | no-P&R tests |
| `docs/pnr-flow.md` | this document |
