# Fast Verilator L1 harness (OS Dubna native boot)

This directory is the fast Verilator counterpart of
`sv/tb/tb_besm6_os_boot.sv`.  It exists because the Icarus L1 run needs on the
order of 10^8 RTL cycles and is far too slow for the DD verify/monitor phase.

It does **not** change RTL behavior.  It instantiates the same
`besm6_native_soc_top` (CPU + MMU + 128K `besm6_mem_sim128k` +
`besm6_native_io` + `besm6_pult` + `besm6_bus`) with the same parameters as the
SV testbench, and replaces only the simulation-only media backend and the SV
testbench process with a C++ harness.

## Files

| File | Role |
|---|---|
| `sim_l1vl_main.cpp` | C++ TB: raw `eval()` clock loop, C++ `besm6_os_media` model, boot sequence, progress counters, console capture |
| `build_l1vl.ps1` | Verilator `--cc --exe --build` wrapper (pins the SoC parameters) |
| `run_l1vl.ps1` | Regenerates the boot-extract images, finds the raw drums, runs to first console or `--max-cycles` |
| `README.md` | This file |

There is no new RTL and no new SV testbench.  The compiled source set is the
same native block list used by `tests/test_besm6_os_boot.py`:

```
sv/rtl/common/besm6_pkg.sv
sv/rtl/cpu/besm6_core_pipe.sv
sv/rtl/cpu/besm6_cpu_top_pipe.sv
sv/rtl/soc/besm6_mem_controller.sv
sv/rtl/soc/besm6_bus.sv
sv/rtl/soc/besm6_mem_bsram.sv
sv/rtl/soc/besm6_mem_sim128k.sv
sv/rtl/soc/besm6_native_io.sv
sv/rtl/platform/besm6_pult.sv
sv/rtl/soc/besm6_native_soc_top.sv
```

The SoC is elaborated with the TB parameter set:

```
MEM_PROFILE=2  MEM_WORDS=131072  PHYS_ADDR_W=17
EXT32_ENABLE=1 TIMER_RATE_HZ=300 TIMER_DIV=0
PULT_SEQUENCER=1
```

## Image provenance (read this before comparing L1 runs)

The SIMH drum units are attached read/write.  A SIMH boot (and its DD
selftest) permanently writes test patterns into
`BUILD/data/base/dubdrum1.bin`/`dubdrum2.bin`; a later `boot-extract` then
bakes them into `dd-drum25.hex`.  The tracked golden images are
`dubdrum2.bin = d856aec8...` / `dubdrum1.bin = 9a92e3fa...`
(`docs/traces/os-dubna/manifest.json`).  `run_l1vl.ps1` now:

* compares the working drum SHA-256 with the golden manifest;
* if dirty, recovers the pristine blobs from the os-dubna git HEAD into
  `<images>/pristine-src` (never boots the dirty working copy);
* regenerates `dd-drum25.hex` from the pristine drum and checks the
  manifest `source_sha256`.

`-AllowDirtyImages` is an explicit experiment-only escape hatch and is off by
default.  `tests/test_l1vl_boot_images.py` pins the guard and the
`BUILD/boot_dubna-25.b6` switch registers (including TR7 = `0o0000030001401200`).

## Build

Requires the OSS CAD Suite Verilator and MinGW g++ (the same tools as the
other `verilator/*` scripts):

```powershell
cd C:\projects\b6-rtl-ee-opt-l1vl
pwsh -NoProfile -File verilator/l1vl/build_l1vl.ps1
# optional: -Force, -Opt 3, -Jobs 8, -OutDir <dir>
```

Result:

```
%TEMP%\opencode\l1vl-build\Vbesm6_native_soc_top.exe
```

Clean build is ~16 s on this machine (Verilator elaboration + C++ compile).
The generated C++ is built at `-Os`; no `--timing` scheduler and no VCD.

## Run

```powershell
pwsh -NoProfile -File verilator/l1vl/run_l1vl.ps1
# 150M cycles is the default L1 cap; stops on first console TX character.

# Reproduce the current 84.3M-cycle STOP with compact output:
pwsh -NoProfile -File verilator/l1vl/run_l1vl.ps1 -MaxCycles 85000000 `
  -ProgressEvery 10000000 -DmaLogLimit 64 -GrpLogLimit 32 -Quiet

pwsh -NoProfile -File verilator/l1vl/run_l1vl.ps1 -MaxCycles 12000000
pwsh -NoProfile -File verilator/l1vl/run_l1vl.ps1 -RegenImages -TimerPeriod 100000
```

On this machine the C++ eval loop runs at roughly 0.3–0.6M RTL cycles/s;
the 84.3M-cycle halt takes a few minutes instead of the hours an Icarus run
of the same length would need.

The run script calls `tools/osdubna_images.py boot-extract`, reads the manifest
for the `dubdrum2.bin` source, derives `dubdrum1.bin` next to it, and passes the
same five images as the Icarus TB:

```
+DD_HEX=dd-drum25.hex  (drum 2, zone 0240, 35 zones)
+MS21_HEX=ms-drum21.hex (disk 3, zone 4, 32 zones)
+MS22_HEX=ms-drum22.hex (disk 3, zone 36, 32 zones)
+DRUM1_BIN=dubdrum1.bin (bank 0, raw)
+DRUM2_BIN=dubdrum2.bin (bank 1, raw)
```

The C++ media model uses the exact `besm6_os_media` layout: four banks, 256
zones, 1032 words/zone (8 service + 1024 data), one-cycle registered
`ready`/`rdata`, little-endian 64-bit raw images with the low 48 bits kept.

The parallel Consul console is captured from
`console_tx_we_o`/`console_tx_data_o`.  The OS Dubna operator console on the
DD bootstrap is the **bit-serial** `033 0140` channel, not `033 0174`; the
harness therefore treats the decoded `tty_sample` stream as console output too.
`L1VL_FIRST_TTYCHAR` is the first decoded line-serial character and
`L1VL_TTY_TEXT` is the captured text.  `--tty-drain-cycles=N` keeps running
for N cycles after that first character (default 0 stops immediately; use
e.g. 2000000 for a banner).  The parallel path still uses
`L1VL_CONSOLE`/`L1VL_CONSOLE_TEXT`.

`--timer-instr-phase=N` adds a one-time retired-instruction offset to the
first `fast_clk` tick (default 0 keeps `CLK_DELAY=4000`).  It is a calibration
knob for comparing against SIMH's calibrated real-time clock, not part of the
documented timer model.

`--console-drain-cycles=N` keeps the run alive for N cycles after the first
parallel Consul (`033 0174/0175`) character, instead of stopping at the first
line or at the `!!!` milestone.  It is used to capture the complete OS Dubna
operator banner.

## Timer model (SIMH fast_clk)

SIMH does not tie the interval timer to host or RTL clock cycles.  Its
`fast_clk()` runs at `CLK_TPS = 250` Hz and is scheduled with
`sim_activate_after(1000000/CLK_TPS)`, which SIMH converts to the calibrated
instruction rate.  On the BESM-6's nominal 1 MIPS this is the source's
`CLK_DELAY = 4000`: **one tick per 4000 retired guest instructions**, with
the non-standard slow clock (`GRP` bit 9) raised on every fourth tick.

The L1 harness therefore drives `timer_tick_i` from `retired_o`, not from
`cyc`.  The default is `--timer-instr-period=4000`; `0` disables the timer.
`--timer-period=N` is kept as a legacy RTL-cycle accelerator for experiments
(it cannot match SIMH's guest-instruction phase at CPI ~8.4).  A non-zero
`--timer-period` takes precedence and uses the cycle model.

`L1VL_TIMER` logs the first 16 ticks; `L1VL_TIMER_TOTAL` reports the tick
count and `irq_rises`, the number of native `0501` interrupt-level edges.
The 0o4074 dispatch is visible in `L1VL_CONSOLEPATH`:

```
GRP & 0o2027   -> ANX -> M14 = 48 - highest_bit
GRP_TIMER (39) -> M14 = 0o11 -> UJ 04124(14) = 04135 (console)
only bit 29    -> M14 = 0o23 -> UJ 04124(14) = 04147 (checksum/STOP)
```

## Markers

```
L1VL_PHASE clear ...       clear page 0
L1VL_PHASE pult ...        pult-9 sequencer page load
L1VL_PHASE dd ...          DD phase (stop reason)
L1VL_TIMER ...             first 16 retired-instruction timer ticks
L1VL_MGRP ...              native MGRP changes (the 0501 mask)
L1VL_CONSOLEPATH ...       GRP/A/memory at the 0o4074..0o4115 dispatch
L1VL_TTYWR ...             033 0140 bit-serial line writes (raw mask)
L1VL_TTYCHAR ...           decoded 50-baud tty characters
L1VL_FIRST_033_READ ...    first native 033 read (ERROR_OSHM / 04035)
L1VL_DMA ...               native 033/032 read/write commands (capped)
L1VL_PROGRESS ...          every --progress-every cycles
L1VL_KEY_HITS ...          hits at the known DD/verify PCs
L1VL_TOP_PCS ...           top 16 PCs by commit count
L1VL_LAST_COMMITS ...      last 64 commits
L1VL_RESULT ...            final status/cycles/console/DMA counts
L1VL_TIMER_TOTAL ...       timer ticks and native IRQ edges
L1VL_CONSOLE_TEXT ...      last partial console line
```

`L1VL_KEY_HITS` includes `VERIFY_275/276/300` (the DD page verify loop) and
`DD_ENTRY` (0o1000), `SENTINEL_175`, `DD_347`, etc.

## Result after the timer fix (base `84bf415`)

With the instruction-based timer (`--timer-instr-period=4000`) the first
`0o4074` GRP read is at cycle 113,211,590 and sees
`GRP=0x308000000200` (GRP_TIMER bit 39).  The mask `0o90A0000000` leaves
`A=0x008000000000`; `ANX` gives 9, `ATI 016` sets `M14=0o11`, and
`UJ 04124(14)` reaches `0o4135` (18 hits).  A later imitation-only dispatch
reaches `0o4147` once, matching SIMH.  There is no `0o25411` halt.  The run
reaches the 150M-cycle cap in the `0o25646..0o25652` checksum loop
(`retired=18,907,447`).  Native MGRP becomes `0x0090A0000000` just before
the first `0o4074` (same as SIMH) and `native_irq_o` has 10 edges; the OS
keeps MGRP zero outside the console window, so the timer is polled.

No console character is captured yet.  `033 0140` writes are all zero in
the nine calls the RTL makes; the first `0o75024` call is identical to
SIMH (`M13=0`, `mem[77537]=0`, `mem[70024]=0`).  The remaining blocker is
the console service/queue path after `0o75024`, plus the checksum loop.

## Historical result (2026-12-09, base `d2fe2e8`)

The default run (`--max-cycles=150000000 --timer-period=0`) stops before the
cap because the RTL raises `halt_o`:

```
L1VL_PHASE clear ok=1 why=halt cycles=14321
L1VL_PHASE pult  ok=1 why=sequencer cycles=132096
L1VL_FIRST_033_READ cyc=1783092 ea=0o4035 op=0o33 target=ERROR_OSHM
L1VL_PHASE dd    ok=0 why=halt cycles=84171141 pc=0o25411 h=1
L1VL_STATE end   cyc=84317891 retired=9946139 k=0o25411 h=1 op=0o113
                 a=0x9F4725EC8D9C psw=0o2013 sup=1 grp=0x300000000000 irq=1
L1VL_RESULT      status=halt first_console=0 console_chars=0
                 dmas=3061(r=1528,w=1533) retired=9946139 cycles=84317891
```

`0o25411` is a deliberate conditional STOP:

```
0o25410: vtm (16), aex 101      ; compare A with memory[0101]
0o25411: uza 25412, stop        ; branch on A==0, otherwise STOP
```

The last drum test command before the failure is at cycle 82,475,115
(`033 ea=1`, zone 0o2FC / 191, `acc=0x00800007F2FC`); its status read is at
82,479,277.  The monitor then sets MPRP/PRP and reads the `04035` OSHM status
at 82,686,284.  The checksum routine at `0o25646..0o25652` then runs; the
final `uza` sees a nonzero A and executes the STOP.  No console character is
ever transmitted (`console_chars=0`).

The failing comparison is exact:

```
0o25410: vtm (16), aex 101   ; A = memory[076000] XOR memory[0o101]
0o25411: uza 25412, stop

computed checksum word (M16 -> 076000) = 0x9F4725EC8D9C
expected memory[0o101]                 = 0xD79DE9F17167  (DD image zone 0, word 0o101)
aex result (0o25410 h=1 A)             = 0x48DACC1DFCFB != 0 -> STOP
```

`memory[076000]` is page 31 of the DD image (the page the drum-1 test writes
and reads back for zones 2..191).  The checksum routine is the loop at
`0o25646/0o25647/0o25650/0o25651/0o25652` (`arx`/`utm`/`atx`/`v1m`).  This
means the first actionable divergence is the checksum result, not a timeout.
The SIMH golden trace's `033 4035` reads return `0` during the drum test and
`0x18`/`0x8` much later; this harness does not expose the internal extracode
result A, so that comparison needs a debug port or a core probe.

The Icarus comparison points are exact or very close:

| point | Icarus (`tb_besm6_os_boot`) | Verilator `l1vl` |
|---|---:|---:|
| clear phase cycles | 14,321 | 14,321 |
| pult sequencer cycles | 132,096 | 132,096 |
| first 033 read cycle | 1,783,105 | 1,783,092 |
| 12M-cycle retired | 1,421,243 (docs) | 1,404,633 |
| 12M-cycle loop PCs | 0o275/0o276/0o300 | 0o275/0o276/0o300 |

The 12M retired difference is ~1.2%; the clear/pult and first-033 points show
the clock/media model is faithful.  The `0o25411` STOP is therefore a real RTL
state, not a harness artifact.  This is the current L1 blocker: the run does
not get to the console, it stops in the DD verify/checksum path at 84.3M
cycles.

A formal ODT/1 trace comparison is not available from this harness because
the C++ TB does not expose the internal `002` read / tap hierarchy.  The
observable DD command sequence matches the documented SIMH sequence (two
drum-2 reads of zones 0o35/0o34, drum-1 zone 0 sentinel, then the drum-1
write/read test loop).  In the golden trace the post-test flow continues with
`033 31 GRP_SIM` at pc 0o25500 and then the console; the RTL stops at
`0o25411` before reaching 0o25500.  That checksum STOP is the first observable
command-stream divergence.  The known pult-trace `delete` divergence remains
the same as in the Icarus trace.

## Known differences from the SV TB

* No internal 128K memory readback: the C++ TB cannot read
  `dut.g_mem128.u_mem.mem` through Verilator without adding public/debug ports.
  The pult page-load check is therefore the sequencer's `done/jump` completion
  (and the DD phase reaching the first 033 read), not the 32/32 word compare.
* No ODT/1-compatible JSONL trace and no ring/window/fetch traces (those
  depend on deep hierarchical references).  The optional `--trace` file is a
  compact `l1vl/1` event log (phases, `033`/`032` commands, console); the
  `L1VL_*` markers and the golden SIMH trace are enough for the L1
  first-divergence check.
* The pult phase uses the sequencer (`PULT_SEQUENCER=1`), exactly as the SV TB.
* `timer_tick_i` defaults to 0, matching the SV TB default (`TIMER_PERIOD=0`).
