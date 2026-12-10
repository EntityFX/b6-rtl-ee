# Native OS Dubna SoC and L1 boot harness

Status: **first integration + first honest boot run**.  Branch `opt/ossoc`,
base `804b3a6` (kernel ABI `21924d2` + console `033 4155/4173` `dc6f334`).
No P&R, no commit.

Files added:

| File | Role |
|---|---|
| `sv/rtl/soc/besm6_native_soc_top.sv` | PIPE_CORE SoC: CPU + 128K sim memory + native I/O + pult + bus |
| `sv/tb/besm6_os_media.sv` | simulation-only drum/disk zone backend (boot-extract HEX) |
| `sv/tb/tb_besm6_os_boot.sv` | OS Dubna boot harness and ODT/1 trace emitter |
| `tests/test_besm6_os_boot.py` | static checks + opt-in slow L1 runner |

Minimal core pass-throughs (no pipeline logic changed):

* `besm6_core_pipe.sv`: `reg002_we_o/addr_o/data_o` (002 write commit mirror)
  and `ext_vector_commit_o/k_o/h_o` (exact guest-vector retire tag).
* `besm6_cpu_top_pipe.sv`: the same ports plus `ext_vector_valid_o/addr_o`.
* `sv/rtl/platform/besm6_tang138k_memory.svh`: optional
  `BESM6_MEM_SIM128K` generate branch selecting `besm6_mem_sim128k`.

## Wiring

### CPU / native privileged completion

The pipeline core owns the architectural part of `002` (RP/RZ, MGRP/GRP,
RUU, GRP read).  For `033` and `032` it now exposes the clean extracode
req/done service with `xc_native_i = 1`: `besm6_extracode` suppresses the
guest vector for `OP_S33`/`OP_EXT`, holds the instruction in `EX_REQ`, and
waits for `xc_done_i`.  The SoC:

1. issues one `cmd_valid` pulse to `besm6_native_io` with the registered
   `xc_opcode/ea/A`, `supervisor=1`, `ext32_en=1`;
2. returns `native_io.done`, `acc_out` and `acc_we` on
   `xc_done_i/xc_a_i/xc_a_we_i`; the core commits A on reads and advances to
   the sequential next half on reads and writes, flushing the abandoned
   guest-vector fetch stream through the normal extracode EX redirect;
3. keeps the legacy `002` guest-vector tap for OP_MOD addresses the core does
   not own.  The tap and native 032/033 command share one mutually-exclusive
   `native_io.cmd_valid` stream.

The core's internal `002 036/037` writes never reach that vector.  The SoC
therefore mirrors `reg002_we_o` for addresses `036/037` into `native_io` so its
MGRP/GRP and device interrupt mask stay coherent.  `002 0237` remains handled
inside the core and reads `mmu_grp_o`, which is fed with
`grp_wired_i = native_grp` (device free/timer/panel bits).

### Interrupt 0501

The core has the native external-interrupt entry:
`irq_i` is edge-latched, `irq_vector_i` selects the guest PC, `SPSW/ERET`
are saved by the ABI gate.  The SoC drives:

```systemverilog
.irq_i(native_irq_o),          // |(native GRP & native MGRP)
.irq_vector_i(9'o501)          // external interrupt entry
```

`002 036/037` are mirrored into `native_io`, so `native_irq_o` uses the same
mask the OS writes.  The ABI document still calls the external `0501` vector
"deferred"; here it is the existing IRQ/vector interface, not a new core path.

### Pult and panel

`besm6_pult` supplies TR1..TR7, the request latch and pult-9.  Two instances
are used: the fetch side and the data side.  Both receive the same switch
writes/program; this is necessary because pult-9 fetches a bootstrap word and
reads ROM word 6 (`ARX 6`) in the same cycle.  Physical supervisor reads of
1..7 are bypassed to the panel words; writes to 1..7 are acknowledged and
dropped (the core/БРЗ rule).

The SoC supports both pult paths:

* `PULT_SEQUENCER=0`: the CPU executes pult-9 from the ROM (the faithful path).
* `PULT_SEQUENCER=1`: the documented page-load sequencer reads the same 32
  zones from drum 25 and writes memory.  The harness uses this path for the
  first L1 run because the CPU pult loop loads all 32 pages but does not reach
  its `STOP 1` cleanly (see divergence below).

### Memory

`MEM_PROFILE=2` instantiates `besm6_mem_sim128k` (`131072 x 48`, 17-bit word
address) behind `besm6_bus` + `besm6_mem_controller`.  The pipeline now exposes
the full MMU `fetch_paddr_o`/`mem_paddr_o` 17-bit outputs; the SoC uses them
for the bus and gates the low-memory switch panel on `paddr[16:15] == 0`.
Pages 64/127 are covered by the core-MMU directed scenarios 18/19.

### Media

The TB loads `dd-drum25.hex` (35 zones) at drum 2 zone `0240`, and
`ms-drum21/22.hex` at disk 3 physical zones 4 and 36.  The media loader must
read the **whole** HEX file and distribute each 1024-word zone; a 1024-word
`$readmemh` silently keeps only the first zone (fixed here).

### Console

`033 0174/0175`, `033 0140` and the new `033 4155/4173` aliases all reach
`besm6_native_io`'s Consul source.  `033 4155` with `C=016`/ApplyC presents
`04173` to the SoC, and the block returns `cons_rx0_q` for both `4173` and
`4155`.  The harness captures `consul_tx_*` into the ODT/1 `con` stream.

## Exact boot command

```powershell
cd C:\projects\b6-rtl-ee-opt-ossoc
$env:IVERILOG_BIN = "C:\tools\b6-toolchain\iverilog-portable\app\bin"
python -X utf8 tools/osdubna_images.py boot-extract `
  --out "$env:TEMP\opencode\osdubna-l1-ossoc"

& "$env:IVERILOG_BIN\iverilog.exe" -g2012 -s tb_besm6_os_boot -I sv/rtl `
  -o "$env:TEMP\tb_besm6_os_boot.vvp" `
  sv/rtl/common/besm6_pkg.sv sv/rtl/cpu/besm6_core_pipe.sv `
  sv/rtl/cpu/besm6_cpu_top_pipe.sv sv/rtl/soc/besm6_mem_controller.sv `
  sv/rtl/soc/besm6_bus.sv sv/rtl/soc/besm6_mem_bsram.sv `
  sv/rtl/soc/besm6_mem_sim128k.sv sv/rtl/soc/besm6_native_io.sv `
  sv/rtl/platform/besm6_pult.sv sv/rtl/soc/besm6_native_soc_top.sv `
  sv/tb/besm6_os_media.sv sv/tb/tb_besm6_os_boot.sv

& "$env:IVERILOG_BIN\vvp.exe" "$env:TEMP\tb_besm6_os_boot.vvp" `
  "+DD_HEX=$env:TEMP\opencode\osdubna-l1-ossoc\dd-drum25.hex" `
  "+MS21_HEX=$env:TEMP\opencode\osdubna-l1-ossoc\ms-drum21.hex" `
  "+MS22_HEX=$env:TEMP\opencode\osdubna-l1-ossoc\ms-drum22.hex" `
  "+TRACE=$env:TEMP\opencode\osdubna-ossoc-trace.jsonl" `
  "+CLEAR_MAX=40000" "+PULT_MAX=8000000" "+DD_MAX=2000000"
```

The opt-in pytest wrapper is:

```powershell
$env:BESM6_OS_BOOT = "1"
python -X utf8 -m pytest tests/test_besm6_os_boot.py -q -s
```

## L1 result after the GRP / `002 0237` fix

Before the `0o175` sentinel fix, the opt-in run
(`BESM6_OS_BOOT=1`, `BESM6_OS_BOOT_CYCLES=3500000`, Icarus) reported:

```
OSBOOT_PULT_PAGES ok=32/32
OSBOOT_FIRST_033_READ cyc=1783105 ea=0o4035 op=0o33 target=ERROR_OSHM
OSBOOT_PHASE dd ok=1 why=halt cycles=1794987 pc=0o216 h=1 halted=1 retired=203234
```

(See "New L1 result" below for the state after the sentinel fix.)

The `0o351` poll now exits.  At the poll the GRP is `0x108000000200`
(drum2-FREE bit 44 + timer bit 39 + slow-clock bit 9), the `AAX 702(1)`
reads `0o400000000000000` (bit 44) and produces a nonzero A exactly as SIMH
does, and the `U1A 355(14)` is taken.  The core then reaches the first
`033 4035` (the OSHM status read) at cycle 1,783,105.

The number of `0o351`/`0o352`/`0o353` poll iterations is smaller than SIMH
because the native drum completion is immediate (the task's accepted ABI);
this changes the timeout counter M5 only and does not change the branch
outcome.

### Root cause and fixes

1. **GRP reset value.**  `besm6_native_io` pre-seeded the drum/channel FREE
   bits at reset.  SIMH `cpu_reset()` clears GRP; a FREE bit is raised only
   by a completed exchange and lowered again when the next exchange starts.
   Reset now drives `grp_q <= 48'd0`.
2. **Drum FREE semantics.**  Starting a 033 drum/disk exchange clears the
   matching FREE bit, completion sets it, and `002 037`/`033 030` cannot
   clear it (it is in `GRP_WIRED_MASK`).  Directed native-IO tests cover
   reset-low, start-clear, completion-set, and survival of `002 037`.
3. **Slow clock.**  SIMH raises the non-standard slow-clock GRP bit 9 on
   every fourth timer tick.  Added `GRP_SLOW_CLK = 9` and a 2-bit divider;
   the timer bit is GRP bit 39.  `+TIMER_PERIOD=<clk>` is the simulation
   accelerator.
4. **`002 0237` A writeback.**  The core publishes the GRP read through the
   MMU002 commit path, not the ordinary WB ALU result.  The hazard unit now
   marks MMU002 GRP reads as A writers in EX2/WB/EX1, and ID forwarding
   selects `grp_q | grp_wired_i` for those slots.  This is what lets the
   immediately following `AAX` consume the GRP image.

### MGRP / IRQ observability

The SoC taps the core-owned `002 036/037` writes (`cpu_reg002_we`) and
mirrors them into `besm6_native_io`, so MGRP and the device interrupt mask
stay coherent.  `native_io.irq` does drive the core's external `0501` entry:
the timer run counts `irq_rises` on `native_irq_o` and reaches `0o501`
(`K_501` hits are the two halves of each entry).  The first entries are the
`033 031` imitation write; later ones are the timer bit.  The IRQ entry/return
semantics are also covered by `tests/test_besm6_core_pipe_lockstep.py`
(cases 29/31/36) and `tests/test_besm6_irq_native.py`.  Documented in
`besm6_native_soc_top.sv`.

### Timer contract: instruction tick, not RTL cycles

The OS does not use the timer as a free-running RTL-clock divider.  The
SIMH model is `fast_clk()` in `BESM6/besm6_cpu.c`:

```c
#define CLK_TPS 250                     /* Fast Clock Ticks Per Second */
#define CLK_DELAY 4000                  /* Uncalibrated instructions/tick */
GRP |= GRP_TIMER;                       /* bit 39, every tick */
if ((counter & 3) == 0)
    GRP |= GRP_SLOW_CLK;                /* bit 9, every fourth tick */
```

SIMH schedules the tick with `sim_activate_after(1000000/CLK_TPS)`, which it
converts to the calibrated instruction rate.  At the BESM-6's nominal 1 MIPS
this is the source's own `CLK_DELAY = 4000` retired guest instructions.  The
L1 harness therefore drives `timer_tick_i` from `retired_o` with period 4000
(`--timer-instr-period`, default 4000), not from RTL cycles.  The RTL CPI on
this workload is ~8.4, so any fixed cycle period has the wrong phase relative
to the guest program.

The OS **polls** the GRP; it does not rely on a separate timer vector.  At the
DD monitor interrupt entry the handler at `0o501` reaches:

```text
0o4074 L: 002 0237      A = GRP
0o4074 R: ATX 02114     save GRP
0o4075 L: AND 02027     A &= 0o90A0000000 (39,36,31,29)
0o4075 R: UZA 04431     if no pending bit, idle
0o4100 L: ANX 0           A = 48 - highest_bit(A)
0o4100 R: ATI 016         M14 = A
0o4101 L: XTA 00677
0o4101 R: XOR 04440
0o4102 R: 002 037         GRP &= A
0o4103 L: UJ 04124(M14)   target = 04124 + M14
```

`ANX` returns `48 - bit_index` of the highest pending bit.  Thus:

| GRP source | highest bit | M14 | UJ target | path |
|---|---:|---:|---:|---|
| `GRP_TIMER` (39) + imitation (29) | 39 | 0o11 | **0o4135** | console/printer bring-up |
| imitation only (29) | 29 | 0o23 | 0o4147 | diagnostic checksum, later STOP |

The SIMH golden trace shows exactly this at its first `0o4074` read:
`GRP = 0x308020000200` (timer 39 + imitation 29 + slow clock 9 + drum frees)
and `M16` (M14) `= 0o11`.  The RTL before this fix read
`GRP = 0x300020000000` (no timer, no slow clock), produced `M14 = 0o23`, and
took `0o4147`.

The timer interrupt *is* the external `0501` entry: `native_irq_o` is
`|(native GRP & native MGRP)`, and the core takes the `irq_i` edge at the
external vector.  The L1 run now counts these edges (`irq_rises`); the first
`0o501` entry comes from the `033 031` simulated-interrupt write of imitation
bit 29, and later entries from the timer bit.  `002 036/037` are mirrored into
`besm6_native_io`, so the mask seen by `native_irq_o` is the OS mask.

Directed checks:

* `sv/tb/besm6_timer_tb.sv`: with `TIMER_DIV=0`, one external tick sets
  GRP bit 39 only; the fourth tick sets bit 9; `002 037` clears both without
  resetting the four-tick phase; an unmasked bit 39 raises `irq`.
* `besm6_core_pipe_mmu_tb.sv` scenario 21: the real `0o4074` dispatch with
  GRP bit 39 -> M14=0o11 and GRP bit 29 alone -> M14=0o23.

### The `0o175` sentinel check and the raw-drum load

The DD helper verifies each transferred zone by comparing the last word of the
read (`memory[0o77777]`) with the sentinel at `memory[0o405]`:

```
00175 L: xta -1          ; ACC = memory[0o77777]
00175 R: aex 405(14)     ; ACC ^= memory[0o405]
00176 L: uza 217(14)     ; branch iff ACC == 0
```

SIMH's drum debug for the read just before the check is:

```
### read drum 20 zone 35 mem 76000-77777   ; controller 2, zone 29
### read drum 20 zone 34 mem 76000-77777   ; controller 2, zone 28
### read drum 10 zone 00 mem 76000-77777   ; controller 1, dubdrum1 zone 0
```

The last read wins for page 31, and `dubdrum1.bin` zone 0 data word 1023 is
`0x4437_3849_4e50` (`"D78INP"`), which equals `memory[0o405]`.  So the
sentinel word is written by the **DD helper's controller-1 drum read**, not by
the pult: the pult's zone 31 (drum 25 zone 191) data[1023] is zero in both
SIMH and the RTL.

The RTL executed the same three commands (`033 ea=2 acc=...7f074`,
`...7f070`, then `033 ea=1 acc=0x00800007f000` at cycle 1,793,876), but the
harness only loaded the 35-zone drum-25 extract from `dubdrum2.bin` into media
bank 1.  Media bank 0 (drum 1 / `dubdrum1.bin`) was empty, so the third DMA
wrote `0` to `memory[0o77777]` and the check fell through to `0o216`
`STOP 52525`.

Fix:

* `sv/tb/besm6_os_media.sv` gains `load_bin()`, which loads a full raw SIMH
  `.bin` (8-byte little-endian words, parity byte above bit 47) into a bank.
* `sv/tb/tb_besm6_os_boot.sv` accepts `+DRUM1_BIN=` and `+DRUM2_BIN=` and
  loads them into banks 0 and 1 before the DD boot-extract.
* `tests/test_besm6_os_boot.py` derives the raw paths from the boot-extract
  manifest and passes them; it now also asserts that the DD run does not stop
  at `0o216`.
* `tests/test_besm6_os_media.py` + `sv/tb/besm6_os_media_tb.sv` are a directed
  regression for the little-endian/parity handling of `load_bin`.

### New L1 result (3.5M cycles)

With the raw drums loaded, the `0o175` check passes and the boot no longer
halts at `0o216`:

```
OSBOOT_PULT_PAGES ok=32/32
OSBOOT_FIRST_033_READ cyc=1783105 ea=0o4035 op=0o33 target=ERROR_OSHM
OSBOOT_PHASE dd ok=0 why=timeout cycles=3500000 pc=0o347 ...
```

At 1.85M cycles the run is already at `0o276` (past the sentinel); at 3.5M it
is at `0o347` with a native transfer in flight.  A longer 12M-cycle run is in
the DD page-verify loop (`0o275`/`0o276 u1a 320(14)`/`0o300 vlm (4)`), with
`retired=1421243`, and has not reached the console.

Concrete remaining blockers, in priority order:

1. **DD load/verify throughput.**  The boot now executes the real DD page
   walk/checksum loop; it needs more simulation time (the per-word media
   handshake makes each 033 transfer much slower than SIMH) or the next real
   divergence after the DD load.  The `0o175` sentinel blocker is fixed.
2. **MGRP/IRQ delivery.**  Now verified for the console window: MGRP is
   `0x0090A0000000` just before the first `0o4074`, `native_irq_o` edges,
   and the core enters `0o501`.  The return/IRET branch through the whole
   L1 is not separately asserted.
3. **Pult CPU path stop.**  With `PULT_SEQUENCER=0`, the CPU pult-9 loop
   loads 32/32 pages but does not reach `STOP 1` at word 5; L1 uses the
   sequencer.
4. **Pult trace fidelity.**  The synthetic 32-page pult trace still differs
   from the golden pult 002/033 sequence, so the SIMH trace comparator stops
   in the pult phase (coverage stays low).

### New L1 result: timer fix reaches the console path, not yet text

Baseline on the same base with the timer off (`--timer-period=0`): the first
`0o4074` GRP read sees `GRP=0x300020000000` (no bit 39), `A=0x20000000`
after the `AND 02027`, `ANX` gives `M14=0o23`, and `UJ 04124(14)` goes to
`0o4147`; the run stops at `0o25411` after 114,696,404 cycles /
13,546,041 retired instructions.

With `--timer-instr-period=4000`:

```text
L1VL_CONSOLEPATH cyc=113211590 k=0o4074 h=0 op=0o2 a=0x000000000000
                 grp=0x308000000200 m2027=0x0090A0000000 ...
L1VL_CONSOLEPATH cyc=113211617 k=0o4075 h=1 op=0o106 a=0x008000000000
```

The GRP now has `GRP_TIMER` (bit 39).  `ANX` returns 9, `ATI 016` writes
`M14=0o11`, and `UJ 04124(14)` reaches **`0o4135`** (18 hits) and then the
console routine at `0o75024`/`0o75030`.  The later imitation-only dispatch
does reach `0o4147` once, matching the golden SIMH second `0o4074` read
(`GRP=0x300020000200`, `M16/M14=0o23`).  `0o25411` is no longer reached.

The run continues to the DD checksum loop at `0o25646..0o25652` and reaches
the 150M-cycle cap (`why=cyclelimit`, `pc=0o25652`, retired 18,907,447).  The
timer and external `0501` path are exercised and coherent: just before the
first `0o4074` the native MGRP becomes `0x0090A0000000` (the same value SIMH
has at the first `0o75024`); `native_irq_o` is high for 2383 cycles and has
10 edges, and `K_501` hits 20 (both halves of 10 entries).  The OS enables
MGRP only around the console/interrupt window and keeps it zero elsewhere,
so the timer is mostly **polled** through `002 0237`, as in the SIMH model.

The first console character is still not captured, but the timer/GRP/IRQ
dispatch is no longer the blocker.  `0o75030` writes the `033 0140`
bit-serial line and `0o75036` polls `033 4100`.  The SoC now exposes
`tty_out`/`tty_in`, and the harness decodes `TTY_OUT` with SIMH's 50-baud
`tt_print` state machine.  A SIMH breakpoint at the first `0o75024` shows
`M13=0`, `M14=0o13`, `M15=0o4`, `mem[77537]=0`, `mem[70024]=0`, so the
first call legitimately writes a zero line mask; RTL matches that call
(the same `ACC`, and the same `0o1133`/`0o3507`/`0o4015` masks) and then
runs nine such calls with `TTY_OUT[23:0]=0` before entering the
`0o75314/0o75315/0o75322` loop (about 53k iterations) and the `0o25646`
checksum loop.  The remaining work is the console service/queue path after
`0o75024` (and the checksum loop it falls into), not the timer or the `0501`
entry.

## Testing

```powershell
$env:IVERILOG_BIN = "C:\tools\b6-toolchain\iverilog-portable\app\bin"
python -X utf8 -m pytest tests/test_besm6_os_media.py `
  tests/test_besm6_native_io.py tests/test_besm6_core_pipe_mmu.py `
  tests/test_besm6_pult.py tests/test_besm6_mem_sim128k.py `
  tests/test_besm6_os_boot.py tests/test_besm6_fetch_redirect.py -q
```

Passing: `test_besm6_os_media` (directed raw-bin loader), `test_besm6_native_io`
(now 7; the new `besm6_timer_tb` checks GRP bit 39 / slow clock bit 9 cadence
with `TIMER_DIV=0`), `test_besm6_core_pipe_mmu` (scenario 20 is the
`mod 237` -> `AAX` -> `U1A` poll; scenario 21 is the `0o4074` ANX/ATI/M14
dispatch), `test_besm6_pult`, `test_besm6_mem_sim128k`, `test_besm6_os_boot`,
and `test_besm6_fetch_redirect`.  The opt-in L1 runner reports the `0o351`
poll exit, the `033 4035` OSHM read, and the `0o175` sentinel pass.

## Bit-serial console model after `0o75024`

Branch `opt/console`, base `0d9b1af`.  Worktree
`C:\projects\b6-rtl-ee-opt-console`.  No P&R, no commit.

### The device (`033 0140` / `033 4100`)

`besm6_native_io` already matches SIMH `besm6_tty.c` for the telegraph
channel:

* `033 0140` (`tty_send`) writes `ACC[23:0]` to a **level register**.  It is
  not a byte port and has no per-character done/ready flag: bit `24-n` is the
  current output level of line `n`, line 1 = `ACC[23]`.  The RTL drives
  `tty_out_o[23:0]` and a one-cycle `tty_out_we_o`; the value is held in
  `tty_out_q`.
* `033 4100` (`tty_query`) returns the 24 input levels, `TTY_IN`, on
  `ACC[23:0]`.  In the RTL this is `tty_in_i`; the L1 harness ties it to 0,
  which is what SIMH does when no terminal has typed.
* There is no line-done bit to poll.  The OS makes the timing itself: it
  writes the line mask with `033 0140`, waits, and reads the echoed input
  word with `033 4100`.  `0o75036` is that poll; it must not gate console
  readiness.

The OS Dubna console is the bit-serial engine, not the parallel Consul:

```text
75024 L  xta 77537        ; phase counter (0..0o73)
75024 R  a-x 757          ; 0o757 = 1: decrement, or wrap by +0o74
75026 L  ati 15
75026 R  atx 77537
75027 L  xta 77540(15)    ; 60-word line-state table at 0o77540
75027 R  aax 1133         ; mask the 24 line bits + the two top bits
75030 L  aex 70024        ; XOR with the previous 0140 level
75030 R  ext 140          ; 033 0140: drive the 24 lines
75031 L  atx 70024
75031 R  xta 77540(15)
75032 L  asn 130
75032 R  uza 75036
75036 L  ext 4100         ; 033 4100: read the echoed input levels
```

`0o77540..0o77633` is a 60-phase waveform table, one 48-bit word per bit
cell.  The OS fills it from the console output queue; while it is empty the
engine correctly emits **nine zero masks**, one per timer tick.  The first
`0o75024` call is therefore not supposed to print anything, and the RTL's
`TTY_OUT=0` for those nine writes is faithful, not a data-latch bug.

### Why the RTL still never prints

The first external interrupt is taken one instruction too early.  SIMH
trace evidence (`win01.trace`, first `0o4074`):

```text
04406 R  mod 36        ; MGRP = 0o90A0000000
04407 L  ati
04407 R  uj (15)
25477 L  xta
25477 R  atx 4124
25500 L  xta 752       ; A = 0o40
25500 R  033 031       ; GRP |= IMITATION (bit 29)
...
04074 L  002 0237      ; GRP = 0o308020000200 (timer + IMITATION)
```

SIMH reads `M21` (PSW) = `0o2017` at `0o4406`, i.e. `PSW_INTR_DISABLE`
(`0o2000`) is set while the bootstrap runs.  Therefore the `MGRP` write does
not take an interrupt immediately; the CPU reaches `0o25500`, sets the
IMITATION bit, and only then enters `0o501`/`0o4074`.  The RTL reads PSW at
`0o4406` as `0o17` (no disable bit), so `native_irq_o` is accepted at
`0o4407`, before `0o25500`:

```text
113211431  0o4406 L  psw=0o17       ; RTL, no PSW_INTR_DISABLE
113211448  0o4407 R  -> 0o501
113211676  0o75030   TTY_OUT=0      ; first timer IRQ, GRP=0x308000000200
113212821  0o25500   IMITATION is written too late
113212974  0o4074    GRP=0x300020000200 -> 0o4147 (diagnostic path)
```

Consequently the `0o75024` engine runs with an empty table, and the
`0o1223` poll sees `GRP=0x300000000200` without IMITATION.  The OS does not
queue the banner and eventually falls into the `0o25646` checksum loop.

The missing bit is the architectural `UTC`/`UTM reg=0` PSW write: SIMH
`besm6_cpu.c` cases `0220`/`0230` do

```c
if (IS_SUPERVISOR (RUU) && reg == 0) {
    M[PSW] &= ~(PSW_INTR_DISABLE | PSW_MMAP_DISABLE | PSW_PROT_DISABLE);
    M[PSW] |= addr & (PSW_INTR_DISABLE | PSW_MMAP_DISABLE | PSW_PROT_DISABLE);
}
```

The pipeline core decodes `OP_UTC`/`OP_UTM` but currently writes only C
(`OP_UTC`) or the ordinary M index (`OP_UTM`); it does not publish the
`reg=0` PSW form.  This is a CPU instruction/PSW issue, not the console
device.  A correct fix must merge this write with the existing M[17] PSW
owner: a first attempt that drove the dedicated `psw_we/psw_next` port from
`ex_wb_ea_q` clobbered the OS's `ATI/STI 17` writes and booted only to
`0o71376`; it was reverted.  The next step is to give the `reg=0` form the
same PSW write port as `ATI/STI 17` (or OR the disable bits into the final
PSW value after the M[17] write) and re-run the L1.

### Harness changes (no RTL behaviour change)

`verilator/l1vl/sim_l1vl_main.cpp` now:

* treats the decoded bit-serial stream (`tty_sample`/`tty_emit`) as console
  output, with `L1VL_FIRST_TTYCHAR`, `L1VL_TTY_TEXT`, and an optional
  `--tty-drain-cycles`;
* reports `first_tty`, `first_tty_cyc`, and `tty_chars` in `L1VL_RESULT`;
* has `--timer-instr-phase` for calibrating the first SIMH `fast_clk` tick
  (default 0 preserves the documented `CLK_DELAY=4000` model);
* adds scripted Consul-0 operator input via `--console-in='\\r'` (SIMH
  `send \"...\"` on tty25).  One character is delivered through
  `console_rx_valid_i/data_i` at a time, gated on the OS arming the Consul-1
  input interrupt (MPRP bit 11) and on the guest having read the previous
  character.  Escapes (`\\r`, `\\n`, `\\t`, `\\\\`, `\\xNN`) are decoded;
  CR→0x03 (ETX=Enter) with even-parity bit 7 set.  The first character is
  injected only after the OS has printed the device list milestone `W23`,
  mirroring `go until "W23"` in the SIMH trace script.  The command sequence
  to reach `!!!` is: `\\r` → `040489D\\r` → `T\\r` → `A1P\\r` → `D\\r`.

### New L1 markers (150M cycles, baseline RTL)

```text
L1VL_PHASE clear ok=1 why=halt cycles=14321
L1VL_PHASE pult  ok=1 why=sequencer cycles=132096
L1VL_FIRST_033_READ cyc=1783092 ea=0o4035
L1VL_MGRP cyc=113211445 mgrp=0x0090A0000000 irq=1
L1VL_TTYWR cyc=113211764 k=0o75030 data=0x000000
L1VL_TTYWR cyc=113230819 k=0o75030 data=0x000000
L1VL_TTYWR cyc=113263335 k=0o75030 data=0x000000
L1VL_TTYWR cyc=113295862 k=0o75030 data=0x000000
L1VL_TTYWR cyc=113328219 k=0o75030 data=0x000000
L1VL_TTYWR cyc=113360740 k=0o75030 data=0x000000
L1VL_TTYWR cyc=113393247 k=0o75030 data=0x000000
L1VL_TTYWR cyc=113425800 k=0o75030 data=0x000000
L1VL_TTYWR cyc=113458757 k=0o75030 data=0x000000
L1VL_PHASE dd ok=0 why=cyclelimit cycles=149853250 pc=0o25651 retired=18907447
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
             first_tty=0 tty_chars=0 retired=18907447 cycles=150000000
L1VL_TIMER_TOTAL ticks=4726 instr_period=4000 irq_rises=10
L1VL_TTY_TEXT ""
```

So the L1 still does not produce the SIMH golden banner (`!!!`,
`040489D`, `04/04/89`, `Д-2500 МС-Ф10`).  The console device and the
bit-serial engine are modelled correctly; the remaining blocker was the
`UTC/UTM reg=0` PSW write, which lets the first timer IRQ preempt the DD
bootstrap before `0o25500`.

## PSW status-register form fix (opt/psw, base e8d4ce7)

### SIMH evidence: the OS actually uses `втм` (VTM) reg=0

The DD bootstrap writes M[17] with the long supervisor `0240` (VTM) form, not
`0220`/`0230` (which are `utc`/`wtc`).  In `win00.trace` the exact sequence is:

```text
04377 L: 00 24 02003 vtm 2003
04400 L: 00 033 0030 ext 30
04402 L: 00 033 0034 ext 34
04403 L: 00 24 02003 vtm 2003
04404 L: 00 002 0037 mod 37
04405 L: 00 24 02003 vtm 2003
04406 R: 00 002 0036 mod 36      ; MGRP = 0o90A0000000
04407 L: 00 040 0000 ati
04407 R: 15 30 00000 uj (15)     ; -> 0o25477 -> 0o25500
```

`win00` has `RUU = 044` (supervisor, РежЭ) and `M21 = 02017` at `0o4406`.
The SIMH cases are `0240`/`0250` (`vtm`/`utm`), not `0220`/`0230`:

```c
/* besm6_cpu.c case 0240 (VTM), same in 0250 (UTM) */
Aex = addr; M[reg] = addr; M[0] = 0;
if (IS_SUPERVISOR (RUU) && reg == 0) {
    M[PSW] &= ~(PSW_INTR_DISABLE | PSW_MMAP_DISABLE | PSW_PROT_DISABLE);
    M[PSW] |= addr & (PSW_INTR_DISABLE | PSW_MMAP_DISABLE | PSW_PROT_DISABLE);
}
```

The mask is `0o2003` = `PSW_INTR_DISABLE|MMAP_DISABLE|PROT_DISABLE`, and
`PSW_INTR_DISABLE` is `0o2000` = bit 10 (SIMH `besm6_defs.h`), not bit 13.

### The real RTL defect was the bit number, not a missing branch

The pipeline already contained a merged `psw_vtm_commit` write, but every PSW
address-control mask used `15'h2003` (bit 13) where the architecture has
`15'h0403` (`0o2003`, bit 10).  The same transposition was in `spsw_next`
(БлПр packed at bit 13) and in the reset image (`15'h200F`).  VTM `0o2003`
therefore set only `БлП|БлЗ` and cleared bit 13, leaving PSW `0o20017` and
finally `0o17` - no `PSW_INTR_DISABLE`.  In addition, the IRQ acceptance path
did not test the PSW bit at all, so the first timer IRQ was taken at `0o4407`
even after VTM.

### RTL change

* `besm6_core_pipe_mmu.svh`: PSW address-control mask `15'h2003` ->
  `15'h0403` for the VTM/UTM form, trap force, IRQ/extracode force, IJ restore
  and SPSW save; SPSW now copies PSW bit 10 for БлПр.
* `besm6_arch_regs.sv`: new `psw_reset_i` selects the kernel-ABI power-on
  image `15'h040F` (`0o2017`) in the pipeline when `kernel_abi_i=1`; the plain
  legacy core keeps `15'h200F`.
* `besm6_core_pipe_irq.svh`: external interrupts are blocked while
  `psw_arch[10]` is set in kernel-ABI mode, matching SIMH
  `! (M[PSW] & PSW_INTR_DISABLE) && (GRP & MGRP)`.
* `besm6_core.sv`: the plain reference core no longer traps VTM/UTM reg=0.
  The otherwise-dead M0 write is redirected to M17 with the same `0o2003`
  read-modify-write, so it does not add a second PSW owner.
* `besm6_extracode.sv`: native `032`/`033` no longer publish `M14 = EA`.
  SIMH does not set M14 for the 033 IO path; the clobber broke the OS's VJM
  subroutine call at `0o25511` (`VJM 0o72663(14)` ... `UJ (14)`), which is how
  the OS reaches the `ATI 21` that clears `PSW_INTR_DISABLE`.

This avoids both earlier failures: it keeps the single PSW owner and its
priority chain (no new `psw_we` driver and no ATI/STI bypass), and it does not
route the form through the ordinary M[17] port with a merged value.  The
correction lives inside the already-merged VTM/UTM branch.

### Directed regression

`besm6_core_pipe_mmu_tb` scenarios 22/23 add the supervisor form directly:
VTM reg=0 with V=`0o2003` sets exactly `0o2003` (bit 10, not bit 13) and does
not trap; UTM reg=0 with V=`0o0003` clears БлПр again.  Scenario 14 still
checks ATI/STI 17.

### New L1 result

With the fix, the first `0o4074` is no longer the pre-`0o25500` diagnostic
path.  On the 150M/400M-cycle runs:

```text
L1VL_MGRP cyc=113211445 mgrp=0x0090A0000000 irq=1
PSW at 0o4406 = 0o2017
L1VL_CONSOLEPATH cyc=113341952 k=0o4074 h=0 op=0o2
                 grp=0x308020000200 m2027=0x0090A0000000
                 m4442=0x000000000000 m0710=0x008000000000
L1VL_CONSOLEPATH ... k=0o4100 h=1 ... M14=0o11 -> 0o4135
L1VL_TTYWR cyc=113342126 k=0o75030 data=0x000000
L1VL_TTY_TOTAL writes=8209 samples=2316 chars=0
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
             retired=46322309 cycles=400000000
```

The first `0o4074` now has `GRP_TIMER` and imitation, `M14=0o11`, and reaches
`0o4135` (console) instead of `0o4147`.  The timer/IRQ path is coherent, but
every `0o75030` write is still zero: the OS's `0o77540` 60-phase waveform
table stays empty.  The 400M-cycle run then spends its time in the
`0o1220`/`0o1460` DMA-write loop (`dma_write=128652`) and never emits a
non-zero phase or console text.

## Console path correction: the banner is Consul `033 0174/0175`, not `033 0140`

Investigation of the golden SIMH run (`docs/traces/os-dubna`) shows that the
operator console transcript (`tty25`) is the **parallel Consul** channel, not
the 24-line bit-serial telegraph channel:

* `attach tty25 console` makes unit 25 the SIMH console.  `besm6_tty.c`
  `line_kind(25)` returns `LINE_CONSUL` (`CONSUL_FIRST = TTY_MAX + 1 = 031`),
  so `033 0174` / `033 0175` (`besm6_cpu.c: case 0174/0175 -> consul_print`)
  are the bytes that reach `run-log.txt` / `operator-console-trace.txt`.
* `033 0140` (`case 0140 -> tty_send`) is the separate 24-line telegraph
  register.  It is real and must stay unchanged, but it does **not** carry the
  banner.  The `0o77540..0o77633` 60-word table is that telegraph channel's
  line-state waveform table; it is also physically inside DD load page 31
  (`0o76000..0o77777`), so every DD page-31 read legitimately overwrites it.
* `docs/native-io.md` already documents this split (`033 0140` telegraph vs
  `033 0174/0175` Consul print).  The earlier L1 notes confused the two.

Therefore the empty `0o77540` table is **not** why no console text appears.
The `033 0140`/`033 4100` device needs no change (confirmed again).

## Harness instrumentation (no RTL behaviour change)

`verilator/l1vl/sim_l1vl_main.cpp` now logs, in addition to the existing
console/queue probes:

* every change of `mem[0o77540..0o77633]` (`L1VL_PHASE_TAB`) and the first
  non-zero cell (`L1VL_FIRST_PHASE`, `L1VL_PHASE_TABLE`), with the committing
  PC;
* the first non-zero `033 0140` write (`L1VL_FIRST_NONZERO_0140`);
* the imitation/console-queue PCs `0o75055` (telegraph table producer),
  `0o75220/0o75234/0o75241`, `0o6425`, `0o75710` (Consul output entry),
  `0o4403/0o4407` and `0o74605` (disk/console setup), together with
  `mem[0o2031]/[0o2032]/[0o70027]/[0o70030]/[0o70031]`, `mem[0o700/701/752]`
  and M11..M15/PSW (`L1VL_QUEUE`, `L1VL_QUEUE_REG`).

## Actual L1 blocker after the console-path correction

With the corrected view, the run to 115M cycles shows:

```text
L1VL_PHASE dd ok=0 why=cyclelimit cycles=... retired=13549563
L1VL_KEY CONS_4135         hits=96
L1VL_KEY DIAG_4147         hits=796
L1VL_KEY IMIT_5234         hits=1592
L1VL_KEY IMIT_SET_5241     hits=1592
L1VL_KEY PRODUCER_75055    hits=0
L1VL_KEY CONSOLE_5710      hits=0
L1VL_KEY GRPSET_4403       hits=2
L1VL_KEY DISKCMD_74605     hits=0
L1VL_KEY EXT_5446          hits=4
```

`dma_write` is dominated by `033 031` `GRP_SIM` writes from `0o75241`
(`acc=0x20`, sets GRP bit 29 = IMITATION).  A 400M-cycle run reaches
`dma_write=128652`; those are almost all `0o75241` imitation writes, not
drum writes.  The OS is in a software-interrupt (imitation) storm: the
pending mask `0o2031 & 0o2032` keeps a bit set, so `0o75234` keeps re-arming
`0o75241`.  The service path never reaches the Consul output routine
(`0o757xx`/`0o571xx`) nor the disk/console setup continuation at `0o74605`.

The first missing transition versus SIMH is therefore after the `0o5446`
status reads (`033 4105/4106/4103`) and before the `0o74602 -> 0o4403 ->
0o74605` console/disk setup.  The golden executes `0o74605 033 20(M16)` with
EA `0o23` (disk 3 command); the RTL never executes any `033 23/24` or
`033 3/4` command, so the disk controller never completes and the OS never
gets past the imitation wait.  `0o74605` is the continuation called through
`0o74602` (`vjm 74602(17)` at `0o64476`/`0o64536` and their copies) after the
drum/console service; the RTL reaches `0o4403`/`0o4407` only on the earlier
bootstrap MGRP write, not on the `0o74602` call, and never selects the
`0o4140`/`0o4145` dispatch entries that lead into that service.

So the next blocker is the **OS console/disk service path**, not the
`033 0140` phase table and not the PSW/timer/`0501` path.  `033 0140` and
`033 4100` need no change.

The `!!!` is not reached; the full banner text is still empty.  A directed
source-level regression now pins the correct split (`033 0174/0175` Consul
output vs `033 0140` telegraph) in `tests/test_besm6_native_io.py`.

## `033 4103..4106` tape status and the one-hot queue (opt/service)

Branch `opt/service`, base `ef38763` (master).  Worktree
`C:\projects\b6-rtl-ee-opt-service`.  No P&R, no commit.

### Divergence 1: the tape-status reads returned zero, SIMH returns `0xFF00`

The OS Dubna status poll at `0o5446` is

```text
05446 L: 033 4100(16)   ; ext 4105, M16 = 5
05446 R: aex 3503(16)   ; A ^= previous snapshot at 0o3510
05447 L: aax 4034       ; keep the low 24 bits
05447 R: aex 3503(16)
05450 L: atx 3503(16)   ; store the new snapshot
05450 R: uj 5500
```

`033 4103/4104/4105/4106` are SIMH `case 04103..04106 -> mg_state(Aex -
04103)`.  With no tape images attached `mg_state()` returns the controller
offline bitmap `BITS(8) << 8 = 0xFF00`; `033 4107` (write-check) reads zero.
`besm6_native_io` decoded the low seven bits and fell into the generic "stub
read returns zero" list, so the RTL stored `0` in the peripheral snapshot
(`0o3510..0o3513`) where SIMH stores `0xFF00`.  The golden SIMH trace confirms
the value: `docs/traces/os-dubna/trace.jsonl` seq 87/91/92,

```text
{"pc":"0o5446","ea":"0o4105","class":"033_4105","result":"0xFF00"}
{"pc":"0o5446","ea":"0o4106","class":"033_4106","result":"0xFF00"}
{"pc":"0o5446","ea":"0o4103","class":"033_4103","result":"0xFF00"}
```

The immediate `aex 3503(16)` compares the new status with the previous
snapshot; when both are equal the XOR is zero, so the first poll takes the
same branch in SIMH and in the RTL either way.  The fix below is therefore a
real status-word correction, **not** the cause of the imitation storm: with
the fix the RTL does return `0xFF00` (verified in the L1 trace), but the run
still stalls in the storm and never reaches `0o74605`.

Fix (`sv/rtl/soc/besm6_native_io.sv`): decode `7'o103..7'o106` to
`48'h0000_0000_FF00` and `7'o107` to zero instead of the generic stub.  A
directed check was added to `sv/tb/besm6_native_io_tb.sv` (and runs through
`tests/test_besm6_native_io.py`).

### Divergence 2: the `0o700` one-hot dispatch table is overwritten

The imitation handler at `0o75234` clears one pending bit per call:

```text
75234 L: xta 2031        ; A = pending
75234 R: aax 2032        ; A &= enable
75235 L: uza 1223        ; idle if none
75235 R: anx 4032        ; A = 48 - msb
75236 L: ati 16          ; M16 = index
75236 R: xta 700(16)     ; one-hot word for that bit
75237 L: aex 2031        ; pending ^= one-hot
75237 R: atx 2031
75240 L: aax 2032
75240 R: uza 75243(16)   ; more pending? re-arm
75241 L: xta 752
75241 R: ext 31          ; 033 031: GRP |= IMITATION
```

The table at `0o700..0o707` is the SIMH one-hot image `bit47..bit40`
(`doc/traces` and the pult image agree).  In the RTL run the pending mask is
`0o2031 = 0x180000000000` (bits 44 and 43), so the first clear needs
`mem[0o703] = 0x100000000000`.  A Verilator watch of `0o700..0o707` shows:

```text
L1VL_WATCH cyc=16197  addr=0o703 data=0x100000000000   ; pult load
L1VL_WATCH cyc=113340089 addr=0o703 data=0x000000000000 ; overwritten
L1VL_WATCH cyc=113340102 addr=0o704 data=0x000000000000
L1VL_WATCH cyc=113340115 addr=0o705 data=0x0000000002B1
```

The store is attributed to PC `0o75142` (a `0o75000`-page routine).  SIMH's
raw trace for the same console path never executes `0o75142`; its `0o700`
table stays intact, so `0o75234` drains the pending mask.  With
`mem[0o703] = 0`, the RTL's `aex 2031` is a no-op, the pending mask never
drains, and `0o75241` re-arms `033 031` every iteration: the observed
`IMIT_5234 = IMIT_SET_5241` storm (5712 at 120M, 13956 at 130M after the tape
status fix).  The storm is therefore a **symptom** of the overwritten queue
word, not the cause.

The first console interrupt itself is correct: the RTL takes `0o4074` with
`GRP = 0x308020000200` (timer 39 + imitation 29 + frees), `ANX`/`ATI` gives
`M16 = 0o11`, `UJ 04124(16)` reaches `0o4135`, and the `0o75024` telegraph
engine writes the first (empty) `033 0140` mask at `cyc = 113342126`.  The
`0o77540` phase table is correctly empty (the operator console is the
parallel Consul `033 0174/0175`, not the telegraph line).

### New L1 result (Verilator, 130M cycles)

```text
L1VL_PHASE clear ok=1 why=halt cycles=14321
L1VL_PHASE pult  ok=1 why=sequencer cycles=132096
L1VL_FIRST_033_READ cyc=1783092 ea=0o4035
L1VL_PHASE dd ok=0 why=cyclelimit cycles=129853250 pc=0o3307 retired=15274468
L1VL_KEY  DISP_4074=412  CONS_4135=956  DIAG_4147=6978
L1VL_KEY  IMIT_5234=13956  IMIT_SET_5241=13956
L1VL_KEY  PRODUCER_75055=0  CONSOLE_5710=0  DISKCMD_74605=0
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
```

`033 4105/4106/4103` now return `0xFF00` (SIMH value).  The `!!!` banner is
still not reached: the next blocker is the `0o700` one-hot dispatch-table
overwrite before the first timer/interrupt window, which keeps `0o2031`
non-empty and prevents the OS from reaching the disk/console service at
`0o74605`.  The suspects are the `0o75000` overlay routine at `0o75142`
(which SIMH does not execute on this path) and its stack/overlay entry; this
is not a `033 0140`/`033 4100`, PSW, timer or `0501` issue.

## `0o75142` context save, `0o700`, and IJ/IRET (opt/dispatch, base 2c9774e)

Worktree `C:\projects\b6-rtl-ee-opt-dispatch`, branch `opt/dispatch`, base
`2c9774e`.  No P&R, no commit.

### Decoded routine `0o75137..0o75167`

`0o75137` is a monitor/context-save entry, reached through the low-memory
vector `0o560 UJ 75137`:

```text
75137 L: XTA 75140        R: UJ 73324
75140 L: XTA 00000        R: AMX 05141
75141 L: ITA 00017        R: WTC 02025    ; C = mem[02025] = 0o601, ApplyC
75142 L: VTM 00102(M15)   R: ITS 00016    ; M15 = 0o102; push A at M15
75143 L: ITS 00027        R: XTS 01012    ; push two more context words
75144 L: AND 02117        R: UZA 75151
...
```

The routine builds a small scratch stack at `0o102..` for the monitor
context.  `0o700..0o707` is **not** part of that stack: it is the OS one-hot
software-interrupt table (bit 47..40), loaded by the pult at
`cyc=16197`.  `VTM` must set `I[r]` from the raw address field (SIMH
`besm6_cpu.c` case `0240`: `Aex = addr; M[reg] = addr`).  The pipeline had
`MS_FIELD = c_applied` (`addr + ApplyC*C`), so the `WTC 02025` at `0o75141`
left `C=0o601` armed and `VTM 00102(M15)` wrote `M15 = 0o102 + 0o601 =
0o703`.  The following `ITS`/`ITS`/`XTS` wrote `0o703/0o704/0o705`,
clobbering the one-hot table.  With `mem[0o703]=0`, `0o75234`'s `aex 2031`
cannot clear bit 44, and `0o75241` re-arms `033 031` forever.

### RTL vs SIMH entry path

At `0o1272 R` the OS executes `IJ 0(M3)` = long `0320` IRET through
`M[033]`.  Before `0o1272`, `0o1271 L MTJ 00033(M12)` had loaded `M33` with
`M12 = 0o1000`, and `0o1272 L MTJ 00027(M12)` had loaded the SPSW image
`M23 = 0o13`.

SIMH accepts the IRET because `IS_SUPERVISOR(RUU)` is true (`RUU = 0o50`),
returns to `0o1000`, executes `0o1000 R UJ 1273`, then `0o1273 V1M
1274(M12)` -> `0o1274`, and continues through the monitor to `0o74602`/
`0o74605` and the Consul output at `0o75710`.

The RTL's `sup_mode` tag was `0` (Mathematical) even though `RUU` was
supervisor.  `wb_sup_ret` was gated on `sup_mode != 0`, so the IRET was
classified as an extracode.  The CPU vectored through the `0o560`/`0o612`
path, entered `0o75137`, and executed the context save with the C-applied
stack base.  `DISP_4074`/`K_501` were never hit on that path.

### Fix

* `besm6_core_pipe.sv`, `besm6_core_pipe_id.svh`,
  `besm6_core_pipe_src_req.svh`, `besm6_core_pipe_irq.svh`: IJ is a
  supervisor return whenever `mmu_supervisor` is true, matching SIMH
  `IS_SUPERVISOR(RUU)`; the plain `besm6_core` uses `privileged_eff`.
* `besm6_core_pipe_ex2.svh`: `MS_FIELD` uses `ex2_ea_field_q` (raw field),
  and `besm6_core.sv` uses `ea_field`; VTM no longer absorbs ApplyC.
* Directed regressions: `besm6_core_pipe_mmu_tb` scenarios 24 (VTM ignores
  ApplyC; `M1=0o102`, not `0o703`), 25 (IJ reg=3 returns through `M33` in
  supervisor Mathematical mode, the OS `0o1272` form), and 26 (back-to-back
  VTM -> V1M on `M12`).  The lockstep golden `PROG=8` supervisor seed was
  aligned with the pipeline's reset `RUU=РежЭ` so the sparse opcode sweep
  compares instruction semantics rather than reset mode.

All directed/regression suites pass:
`core_pipe_mmu` (26 scenarios), `core_pipe_lockstep` (programs 1..50),
`core_pipe_isa_sweep` (80 opcodes), `native_io` (incl. timer),
`pult`, `os_media`, `os_boot` (static), `fetch_redirect`, `mem_sim128k`,
`irq_native`, `native_supervisor_return`, `native_dispatch`, `cpu_top`,
`core_pipe_random`, `machine_pipe`.

### New L1 result

The Verilator L1 (`verilator/l1vl`, `--max-cycles=600000000`,
`--console-drain-cycles=4000000`) no longer shows the imitation storm:
`IMIT_5234=232`, `IMIT_SET_5241=2`, and the pending mask `0o2031` drains.
A 114M-cycle run with a direct watch on `0o700/0o701/0o703` shows only the
original pult image (`0o700=0x8000_0000_0000`, `0o701=0x4000_0000_0000`,
`0o703=0x1000_0000_0000`) and no later overwrite.  The first timer dispatch
still has `GRP=0x308020000200`, `M14=0o11`, and reaches `0o4135`.

However, the L1 still does not reach `0o74605`/`0o75710` and does not emit
the `!!!` banner.  The 600M-cycle run ends:

```text
L1VL_PHASE dd ok=0 why=cyclelimit cycles=599853250 pc=0o4407 h=1
             halt=0 trap=0 unsup=0 retired=72092008
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
             first_tty=0 tty_chars=0 dmas=517802
             retired=72092008 cycles=600000000
L1VL_TIMER_TOTAL ticks=18023 instr_period=4000 irq_rises=14799
L1VL_KEY DD_ENTRY=482856 GRPSET_4403=482732 DISKCMD_74605=0
L1VL_KEY DISP_4074=0 CONSOLE_5710=0 CONS_4135=29366
L1VL_KEY IMIT_5234=232 IMIT_SET_5241=2
L1VL_TOP_PC 0o1456=5794224 0o3312=3862816 0o3313=3862816
            0o3314=2172834 0o3310=1931408 0o3311=1207130
```

After the IRET fix the CPU follows `0o1000 -> 0o1273 -> 0o1274`, but then
re-enters the `0o3312..0o3314` `VLM 03312(M13)` block loop 3.86M times and
the `0o1456 STI/VLM` loop 5.79M times; `0o1000` is re-entered 482,856
times and the disk/console continuation is never selected.  The `0o700`
one-hot table is not overwritten and the imitation storm is gone
(`IMIT_SET_5241=2`), so the next blocker is this post-IRET monitor/block
loop (the `M13` loop counter / block-copy continuation), not the
`0o700` dispatch table.  The Consul `033 0174/0175` path is therefore not
yet exercised and the banner text is still empty.

The exact next step is to compare the `M13` value entering `0o3310` with
SIMH at the same guest-instruction index and find why the block-copy loop
does not terminate at the expected count; `0o3314 R UJ 0(M14)` and the
`VLM 03312(M13)` increment are the first candidates.  The `0o1000` entry is
the monitor continuation/return target, so the repeat count also points at
the status word that gates the `0o74602` call (the `0o5446`/`0o5500`
path) or a media-completion edge: the RTL polls `0o5446` 2,754 times but
never reaches `0o74605`.

The next section resolves this: the `0o3310`/`0o3312` counts are *correct*
(4 and 8 iterations, exactly SIMH), and the real cause is the supervisor
`STI 0o033` target being truncated to four bits during the `0o1460`
context restore.

## Monitor-loop root cause: supervisor `STI 0o033` truncated to M11

Branch `opt/monitor`, worktree `C:\projects\b6-rtl-ee-opt-monitor`, base
`7faf55e`.  No P&R, no commit.

### 1. The decoded loop is bounded and matches SIMH

`0o3307..0o3314` is the monitor's MMU/context restore, called by
`VJM 03307(M14)` from `0o1447`, `0o32440`, `0o44157`, `0o44276` and
`0o55571`:

```text
3307 L  UTM 00044(M15)    ; M15 += 0o44 (reserve the saved context block)
3307 R  VTM 77775(M13)    ; M13 = -3 (0o77775)
3310 L  XTA 00000(M15)    ; pop one word (M15--, A = Mem[M15])
3310 R  MOD 00033(M13)    ; write protection register RZ[0o30..0o33]
3311 L  VLM 03310(M13)    ; while M13 != 0: M13++, branch to 0o3310
3311 R  VTM 77771(M13)    ; M13 = -7 (0o77771)
3312 L  XTA 00000(M15)    ; pop
3312 R  ASN 00070         ; A >>= 8
3313 L  UNPACK 04041      ; extract the packed page descriptor
3313 R  MOD 00027(M13)    ; write RP[0o20..0o27]
3314 L  VLM 03312(M13)    ; while M13 != 0: M13++, branch to 0o3312
3314 R  UJ 00000(M14)     ; return to the caller's link (M14)
```

`VLM` uses the raw field and no index register as an address; the register
is only the counter.  `VTM` sets the counter from the raw field.  SIMH shows
the counters exactly at `0o77775, 0o77776, 0o77777, 0` (4 bodies) and
`0o77771..0` (8 bodies).  (The counter is register index 13 decimal.  SIMH's
register dump prints it as `M15` because its `M%o` names are octal; the L1
harness `m15` reads the same cell.)  The RTL's top-PC counts are exactly 2:1
(`0o3312 = 3,862,816` vs `0o3310 = 1,931,408`), i.e. 8 vs 4 bodies, so the
`VLM` increment and the `0o3314 R UJ 0(M14)` return are correct.  The loop
is not the bug; it is called ~482k times because the monitor re-enters
`0o1000` that many times.

`0o1456` is the matching stack pop into M1..M13:

```text
1456 L  STI 00014(M14)    ; target = (0o14 + M14) & 0o37; A = Mem[M15-1]
1456 R  VLM 01456(M14)    ; M14 = 0o77765..0 (12 bodies, targets 1..12)
1457 L  VTM 01223(M14)    ; M14 = 0o1223 (the dispatcher)
1460..1465 STX/STI       ; restore M27 (SPSW), M32 (ERET), M33 (IRET), then
                          ; UJ 0(M14) -> 0o1223
```

`0o1223` is the interrupt/idle dispatcher: `MOD 0237` reads GRP, `AND
02027` masks it, `U1A 04076` branches to the cause dispatch when
`GRP & MGRP != 0`; otherwise `0o1257 R IJ 0(M3)` returns through IRET.

The monitor re-entry loop is therefore:

```text
0o1000 (NTR 3; UJ 1273)
  -> 0o1273 V1M 01274(M14)  ; taken iff M14 (register index 12) != 0
  -> 0o1274 monitor continuation ... -> 0o1456 restore -> 0o1223
  -> 0o1257 IJ reg=3 (IRET) -> 0o1000
```

### 2. RTL vs SIMH at `0o1273` and `0o1463`

SIMH at the same guest instruction has:

```text
0o1271 L  MTJ 00033(M14)   M33 = M14 = 0o1000   (monitor return link)
0o1271 R  VTM 00013(M14)   M14 = 0o13
0o1272 L  MTJ 00027(M14)   M27 = 0o13
0o1272 R  IJ 0(M3)         PC = M33 = 0o1000
0o1000 L  NTR 3
0o1000 R  UJ 1273
0o1273 L  V1M 01274(M14)   M14 = 0o13 != 0 -> 0o1274   (SIMH continues)
```

The RTL reached `0o1273` with register index 12 = 0 and fell through to
`0o1273 R VJM 04371(M13)`, i.e. the `0o4371` "no pending GRP" path
(`0o4371..0o4407`), and then back into `0o1274 ... 0o1456 -> 0o1223 ->
0o1257 IJ -> 0o1000`.  That is the 482,856-entry loop.

The register that actually kept the RTL in the loop is **M33 (IRET)**.
`0o1463 L STI 00033` is the OS's final context-restore step: it must
overwrite the monitor link in IRET with the interrupted task's return
address (`0o10112` in the SIMH trace).  The RTL's MEM-WB stack form used
`wb_stack_m_b_addr = wb_stack_ea[3:0]`, truncating `0o033` to `0o013`:

```text
expected (SIMH):  M33 (register index 27) = 0o10112
RTL:              M11 (register index 11) = 0o10112; M33 stays 0o1000
```

The same truncation hit `STI 00027` (SPSW -> M7) and `STI 00032`
(ERET -> M2).  The subsequent `0o1223 -> 0o1257 IJ` therefore returned to
`0o1000` instead of the task, and the monitor re-entered the trampoline
forever.  The `M14 = 0` at `0o1273` is a symptom of the same missing task
return: `0o1260..0o1272` is only executed on a fresh interrupt entry and
sets `M14 = 0o13` at `0o1271 R`; the RTL never got there again.

### 3. Fix

`sv/rtl/cpu/besm6_core_pipe_mem_wb.svh`: use the full five-bit supervisor
stack index when the kernel ABI is enabled and the instruction retires in
supervisor mode; keep the historical four-bit form for user/legacy mode:

```systemverilog
wire [4:0] wb_stack_rg = (abi_sup && mmu_supervisor)
                         ? wb_stack_ea[4:0]
                         : {1'b0, wb_stack_ea[3:0]};
assign wb_sti_t15        = (wb_stack_rg == 5'd15);
assign wb_stack_m_b_addr = wb_stack_rg;
```

`wb_sti_t15` now also distinguishes the real `M15` (`0o017`) from the
supervisor `0o037` target.  The `ITS` read remains on the historical
four-bit path: the OS Dubna context restore uses `STI`, and changing the
ITS read in the same step made the random core lockstep diverge from the
legacy `besm6_core` (which has only the 16-register file), so that change
was reverted.

Directed regression: `besm6_core_pipe_mmu_tb` scenario 27 executes
`VTM 12,0o2060; ITA 12; VTM 15,0o2070; STI 0o33; IJ reg=3` and checks the
branch returns to `0o2060` (M1 marker `0o1234`) with M11 still zero.  With
the old four-bit target it writes M11 and returns to zero (loop).

### 4. New L1 result (clean 250M-cycle run)

With the final fix (`--max-cycles=250000000`, `--timer-instr-period=4000`,
`--timer-period=0`):

```text
L1VL_PHASE clear ok=1 why=halt cycles=14321 pc=0o3
L1VL_PHASE pult  ok=1 why=sequencer cycles=132096 pc=0o3
L1VL_FIRST_033_READ cyc=1783092 ea=0o4035 op=0o33 target=ERROR_OSHM
L1VL_CHAN cyc=113413567 m1=0o77777 m1530=0x000000000000
L1VL_PHASE dd ok=0 why=cyclelimit cycles=249853250 pc=0o71267 h=0
             halt=0 trap=0 unsup=0 retired=35267685
L1VL_TIMER_TOTAL ticks=8816 instr_period=4000 irq_rises=6262
L1VL_KEY DD_ENTRY=822 K_501=12436 DISP_4074=12436
L1VL_KEY DISP_4103=6266 CONS_4135=10952 DIAG_4147=790
L1VL_KEY IMIT_5234=1580 IMIT_SET_5241=2
L1VL_KEY GRPSET_4403=2 EXT_5446=1026
L1VL_KEY DISKCMD_74605=0 CONSOLE_5710=0
L1VL_TOP_PC 0o71315=1484005 0o71326=1483988 0o71266=1483940
            0o71327=1483861 0o71325=1483742 0o71314=1483733
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
             first_tty=0 tty_chars=0 dmas=16468
             retired=35267685 cycles=250000000
L1VL_CONSOLE_TEXT ""
L1VL_TTY_TEXT ""
```

The 482,856-entry `0o1000` loop is gone (`DD_ENTRY` 822,
`GRPSET_4403` 2) and `0o1456`/`0o3310`/`0o3312` no longer appear in the
top PCs.  The OS now returns to the interrupted task and services the
timer every 4000 instructions (`DISP_4074=12436`,
`CONS_4135=10952`).

The first `0o71264` channel-program scan starts at cycle 113,413,567
with `M1=-1` (the five-word index into the `0o1530` table) and
`mem[0o1527]=0`; it scans backwards by 5 and repeats instead of
selecting `0o74602`.  A 700M-cycle run was also made; it was stopped at
500M cycles still in the same `0o713xx` scan (last progress
`cyc=500000000 k=0o71322`), with no console output.  The RTL still does
not reach `0o74602`/`0o74605` (`DISKCMD_74605=0`) and Consul
`033 0174/0175` is not exercised (`CONSOLE_5710=0`).  The next blocker is
therefore the `0o71264` channel/printer service loop: the OS is waiting
for a device/buffer-completion edge, not for the monitor return.  The
first SIMH disk3 command is at `0o74605 033 0023` immediately after the
`0o5446` tape-status polls (`trace.jsonl` seq 87/91/92 -> 94), so the
missing transition is the one that fills the `0o1530` channel table
before that call.




## `0o71264` channel scan: decoded (and the premise correction)

Branch `opt/chan`, worktree `C:\projects\b6-rtl-ee-opt-chan`, base
`99f50e3` (master).  No P&R, no commit.

### 1. The code at `0o71264` is a drum-loaded user job, not the monitor

`0o71073` (the IRET target before the scan) and `0o71264` are in the
**user area** (short-format segment `070000..077777`).  The bytes are not
in the archived DD/MS source; they match `dubdrum2.bin` word 33796
(zone 0o40, data word 0o772, low 48 bits) exactly.  The RTL memory at
`0o71000..0o71377` is a valid user program; the **SIMH memory at the same
addresses is data** (`0o71073 = 0o240`, `0o71074 = 0o40`, ...).  SIMH never
executes `0o712xx` in the whole 5446 -> 74605 window.

So `0o71264..0o71327` is a **user job's channel-status scanner**, not the
monitor's channel/printer service.  It is not on SIMH's path to
`0o74602`/`0o74605`.

### 2. The scan and the `0o1530` table

The scanner is:

```text
71256 L XTA 72061        R ATX 5136
71257 L VTM 3            R XTA 0
71260 L ATX 1074         R ATX 72051
71261 L ATX 72044        R ATX 72045
71262 L ATX 72052        R ATX 72053
71263 L WTC 1023         R VTM -1(1)        ; M1 = -1
71264 L XTA 72013        R UZA 71273         ; job-active gate
71265 L ITA 1            R ASN 105
71266 L UZA 71273        R VJM 71314(13)
71267 L U1A 71303        R XTA 72047
71270 L AEX 5137         R UZA 71303
71271 L XTA 72052        R ARX 757
71272 L ATX 72052        R UJ 71303
71303 L UTM -5(1)        R VZM 71352(1)      ; M1 -= 5, stop at M1 == 0
71304 L UTM 4(1)         R UJ 71264           ; net -1 per iteration
71314 L XTA 1530(1)      R ASN 133           ; table[M1]
71315 L AAX 4013         R U1A 71325
71316 L XTA 6157(2)      R WTC 5137
71317 L AAX 654          R UZA 71321
71321 L XTA 5136         R AEX 757
71322 L UZA 71325
71325 L ATX 72047        R ITA 1
71326 L AEX 75700        R UZA 71341
71327 L XTA 1530(1)      R AAX 72021
71330 L UJ (13)                              ; return to caller
71331 L XTA 1530(1)      R ASN 133
71332 L AAX 4013         R ATI 3
71333 L WTC 2025(3)      R XTA 41
71334 L AAX 4014         R U1A (13)
71335 L WTC 2025(3)      R XTA 5
71336 L AAX 4011         R UZA 71314
71342 L ITA 1            R ATX 72051
71343 L ATX 72045        R XTA 72052
...
71352 L VTM 2003         R XTA 75673
...
71376 L ATX 1530(1)      R XTA 6157(2)      ; write a table word
```

* `0o1530(1)` is indexed by **M1**.  The table is a set of
  **bitmaps/status words**, not 5-word descriptors.  The visible entries
  in this boot are `0o1530..0o1534` and `0o1563..0o1570` (the 1 bits),
  and later `0o1541`/`0o1571` (large values written by the job).
* The loop tail is `UTM -5(1); VZM 71352(1); UTM 4(1)` = **net -1 per
  iteration**, with the `VZM` exit when `M1 - 5 == 0`.  It therefore
  scans the entire 15-bit address space (`0o1527, 0o1526, ... 0,
  0o77777, ...`) before wrapping to `0o1530`.  There is no 5-word stride;
  the `-5` is cancelled by the `+4`.
* `mem[0o1527]` is just the first slot read with `M1 = -1`; it is **0 in
  both SIMH and RTL** and is not the gate.
* Nothing in this routine selects `0o74602`.  The `0o74602` call in SIMH
  comes from the **monitor/idle task path** (`0o73540 -> 0o1223 ->
  0o10112 -> 0o5536 -> ... -> 0o74602`), not from `0o71264`.

### 3. Exact RTL-vs-SIMH state at the same point

SIMH at `0o74605` (`probe_chan3-run.log`) and RTL at 114.2M cycles
(`mem.bin`) differ in the low data table:

```text
addr    SIMH                 RTL
01530   0000000000000001     0000000000000001
01531   0000000000000000     0000000000000001   <<<
01532   0000000000000000     0000000000000001   <<<
01533   0000000000000000     0000000000000001   <<<
01534   0000000000000000     0000000000000001   <<<
01541   0000000260000000     0000000000000000   <<<
01563   0000000000000001     0000000000000001
01564   0000000000000000     0000000000000001   <<<
...
01570   0000000000000000     0000000000000001   <<<
01571   0000037160000000     0000000000000000   <<<
01627   0000000000000001     0000000000000001
```

The RTL's extra 1s come from the **DD drum page 0** loaded by the pult:
`dubdrum2.bin` zone 0o240 data words 0o1530..0o1534 are all 1.  SIMH has
the same 1s immediately after the pult (checked at a `break 01000`), so
the pult/page load itself is faithful.  SIMH later rewrites
`0o1531..0o1534` to 0 and writes the job descriptors at `0o1541`/`0o1571`
during the DD/monitor initialisation; the RTL does not.

### 4. The gate now reaches `0o73540`, but IRET returns to the user job

The 0o5500 service gate was instrumented:

```text
0o5520 XTA 3524        ; M1 = slow-clock/scan counter
0o5520 U1A 5522
0o5521 XTA 757         ; 1
0o5521 ATX 2507
0o5522 AEX 753         ; ^ 0o20
0o5522 AOX 2510        ; | 0
0o5523 U1A (15)        ; branch to M15 = 0o1223 -> IRET
0o5523 MTJ 17(15)
0o5524 XTA 712
0o5524 UJ 73540        ; disk/console service
```

`mem[0o3524]` is incremented by `0o5420` once per `0o75422` tick and
cycles 0..0o37; the branch at `0o5523` is taken while
`mem[3524] != mem[753] (0o20)`.  A 250M-cycle run shows
`L1VL_BR_TOTAL hit5523=685 hit73540=21`, so the RTL **does** reach
`0o73540` 21 times.  It still never reaches `0o74605`:

```text
L1VL_KEY DISKCMD_74605=0 CONSOLE_5710=0
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
L1VL_PHASE dd ok=0 why=cyclelimit cycles=249853250 pc=0o71267
             retired=35267685
```

The reason is the **interrupted task**.  `0o73540` returns to `0o1223`,
which does an IRET through M33.  In SIMH M33 = `0o10112` (the monitor
task that calls `0o5536` and later `0o74602`); in the RTL M33 =
`0o71073` (the user job that scans `0o1530`).  The RTL therefore resumes
the user job instead of the monitor.

The task at `0o71073` is loaded from `dubdrum2.bin` zone 0o40 and is a
**real user job**; SIMH's task at this point is the idle/monitor loop at
`0o72172` (`XTA COUNT, ARX BIT1, ATX COUNT, AEX MAXCOUNT, U1A`).  The
remaining divergence is therefore **which task the OS dispatches**, not
the `0o1530` table and not a missing `033` DMA completion.

### 5. Next blocker

The next item is the **job/task dispatch state** that makes the RTL run
the drum-zone-0o40 user job while SIMH runs the monitor/idle task.  The
candidate inputs are the DD page-0 job table (`0o1530..0o1571`) and the
task queue words at `0o1500..0o1523`; the RTL table is missing the
descriptors at `0o1541`/`0o1571` and retains the pult image at
`0o1531..0o1534`/`0o1564..0o1570`.  The `0o5500` slow-clock gate and the
`0o73540` service routine themselves are now confirmed to execute.

No `!!!` was reached in this branch; `CONSOLE_5710` and
`DISKCMD_74605` remain 0.

## Task/M33 divergence: corrected memory analysis and boot-switch fix

Branch `opt/task`, worktree `C:\projects\b6-rtl-ee-opt-task`, base `7d8f932`.
No P&R, no commit.

### 1. The `0o71000` "memory divergence" is not real

The previous section compared SIMH's `examine` output with the RTL physical
memory dump and concluded that SIMH had data at `0o71073` while the RTL had
code.  That comparison was invalid for three reasons:

* SIMH prints a 48-bit word as four octal groups.  The "`0o71073 = 0o240`,
  `0o71074 = 0o40`" observation read only the first group of
  `0240 0003 0010 5141` and `0040 0006 0036 0152`.  The full 48-bit words are
  `0o240000300105141` / `0o40000600360152`, exactly the RTL values
  `0x0A0003008A61` / `0x02000601E06A`.
* `examine` prints `1531: thru 1534: same as above` for repeated values.  The
  previous section read that as ``0o1531..0o1534 = 0``.  It means the values
  are the **same as `0o1530`**, i.e. all `1`.  SIMH therefore keeps the pult
  `1`s at `0o1531..0o1534` and `0o1564..0o1570` too.  The job table is not
  different.
* SIMH's `examine` is a virtual access through the TLB; the RTL dump is
  physical.  At `0o5446` SIMH has `M21 = 0o2013` (physical mode) but the
  read path still applies `TLB[addr >> 10]`, so virtual and physical views can
  differ when page 0 is remapped.

A direct side-by-side comparison of SIMH at `0o74605` with the RTL 250M dump
shows the same user overlay: `0o71000..0o71777` is the block copied from
`0o60000..0o67777` (drum zone `0o270`/`0o30`) in both machines.  The only
differences are later job-state writes (`0o1516`, `0o1530`, `0o1541`,
`0o1571`) that the RTL writes while running the overlay.

### 2. Both machines dispatch the `0o71073` overlay

A full SIMH debug trace (`probe_boot.trace`, pristine images) shows that SIMH
also sets `M33 = 0o71073`, at the `0o1463 STI 00033` context restore:

```text
01462 R: sti 32   Memory Read [05146] = 0o71073   ; task context word
01463 L: sti 33   M33 = 0o71073
```

The context block is at `0o5145..0o5153`, not the low `0o333` idle block.
SIMH then runs `0o71073`, returns to the monitor and later has
`M33 = 0o10112` at `0o74605`.  The RTL runs the same overlay but never
returns: it loops in the `0o71264` channel scan
(`L1VL_FIRST_71073 cyc=113348372`, top PCs `0o71314..0o71327`).  The M33
difference in the previous table is therefore a **later snapshot** of a
stuck task, not the first cause.

### 3. Confirmed harness bug: boot switch register 7

`verilator/l1vl/sim_l1vl_main.cpp` restored the **pult** TR7
(`0o0000000001401200`, the drum КУС) after the pult instead of the
`BUILD/boot_dubna-25.b6` switch register 7
(`0000 0300 0140 1200` = `0o0000030001401200`).  The missing `0300` group is
the machine/dispatcher configuration (bits 35:24, including the dispatcher
instance and the КУС used when the monitor calls the dispatcher from disk).
The fix:

```cpp
static const uint64_t TR7_BOOT = 0x0000C0060280ULL;  // 0o0000030001401200
```

Directed regression: `tests/test_l1vl_boot_images.py::
test_boot_switch_registers_match_b6` parses `boot_dubna-25.b6` and checks all
seven `TRn_BOOT` constants.  It fails on the previous value and passes now.

### 4. Image provenance: the SIMH drums are read/write

The SIMH drum units are attached `-e` and the DD selftest writes test
patterns into `BUILD/data/base/dubdrum1.bin`/`dubdrum2.bin`.  A later
`boot-extract` then bakes those patterns into `dd-drum25.hex`.  The tracked
golden images are `dubdrum2.bin = d856aec8...` and
`dubdrum1.bin = 9a92e3fa...` (`docs/traces/os-dubna/manifest.json`); the
working copies are `9ed31ba2...`/`84cccb6d...` after a SIMH run, and the old
`dd-drum25.hex` differed in 3072 words (the last three DD zones,
`0o300..0o302`, were the `E739CE739CE7` selftest pattern instead of the
image data).

`verilator/l1vl/run_l1vl.ps1` now checks the drum SHA-256 against the golden
manifest, recovers the pristine blobs from the os-dubna git HEAD when the
working copy is dirty, and regenerates `dd-drum25.hex` from the pristine
drum.  `tests/test_l1vl_boot_images.py` pins this
(`test_dd_extract_has_no_selftest_pattern`,
`test_run_script_guards_image_provenance`).  This is reproducibility hygiene;
it does **not** by itself change the `0o71073` dispatch (the pristine run
still enters `0o71073` at cycle 113,348,372).

### 5. New L1 result (pristine images + TR7 fix)

The full 250M-cycle run (`run_l1vl.ps1`, pristine images, TR7 fix) gives:

```text
L1VL_PHASE dd ok=0 why=cyclelimit cycles=249853250 pc=0o71322 h=0
             retired=35269505
L1VL_FIRST_71073 cyc=113348372 retired=13361314
L1VL_TIMER_TOTAL ticks=8817 irq_rises=6180
L1VL_BR_TOTAL hit5523=685 hit73540=21
L1VL_KEY DD_ENTRY=738 K_501=12274 DISP_4074=12274
         CONSOLE_5710=0 DISKCMD_74605=0 EXT_5446=1026
L1VL_TOP_PC 0o71315=1484331 0o71266=1484257 0o71326=1484254
            0o71327=1484188 0o71325=1484076 0o71314=1484041
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
            first_tty=0 tty_chars=0 dmas=16388 retired=35269505
            cycles=250000000
L1VL_CONSOLE_TEXT ""
L1VL_TTY_TEXT ""
```

The `opt/aax` worktree reproduces this run bit-for-bit (same
`FIRST_71073 = 113348372`, `retired = 35269505`, `dmas = 16388`,
`CONSOLE_5710 = 0`), so the state is not a stale build.

The TR7 switch value is now faithful, but the `0o71073` overlay still runs and
still loops in `0o71264`; no console character is produced.  The image and
switch fixes are necessary (the previous values were wrong) but not
sufficient.

### 6. ApplyC/MOD is not the blocker

At 114M the RTL physical page 0 has (SIMH at `0o74605` in parentheses):

```text
0o1516 = 0o2003   (0o2013)   -- not overwritten by the 0o1420 ATX
0o1530..0o1534 = 1          (1)
0o1541 = 0        (0o260000000)
0o1563 = 1        (1)
0o1564..0o1570 = 1          (1)
0o1571 = 0        (0o37160000000)
```

The earlier ApplyC/MOD hypothesis was tested against the SIMH source and a
full SIMH instruction trace, and it is **wrong**:

* `0o1414 R` is `002 101` (`mod 101`, the "рег" instruction).  In SIMH
  `cmd_002` it only writes the RUU control bits (`BRO`/`PKP`/`PKL`) from the
  address; it does **not** load `M[020]` and does **not** set `RUU_MOD_RK`.
  `M[020]`/C and `RUU_MOD_RK` are installed only by `UTC` (`0220`) and
  `WTC` (`0230`, SIMH's "мод").
* `AAX 754` is opcode `011` = logical **AND**, not addition.  `XTA 6`
  loads `TR6 = 0o7417 7777 0000 0160`; `ASN 103` shifts **right by 3**
  (`n = (0o103 & 0o177) - 64`, exactly as `besm6_cpu.c` case `036`), so
  `A = 0o0741 7777 7000 0016`; `AAX 754` ANDs it with `Mem[0o754] = 0o10`
  and yields `0o10`.  `AOX 4021` ORs `0o2003`, so the SIMH value at
  `0o1420` is `0o2013`.
* The `0o1416..0o1420` half-words are only executed when the preceding
  `0o1415 R UZA 1442` does **not** branch.  `UZA` is a logical-mode branch
  on `A == 0`; after `0o1415 L AAX 4036` the RTL's A is exactly zero, so
  it branches.  The full SIMH trace shows the same branch in most
  interrupt entries; it falls through only when the interrupted program
  left A with bits overlapping `Mem[0o4036]` (e.g. the `M15 = 0o37`
  entry, where A is `0o3700 0000 0216 7603`).  The RTL's interrupt entry
  catches the DD loop at `M15 = 0o24` (A = `0o2400 0000 0000 5143`), a
  state SIMH also visits (and branches in).  The root cause is therefore
  the interrupt catch point / interrupted DD state, not the effective
  address of `AAX 754`.

A directed pipe-core regression (`prog 90`) now pins the correct
arithmetic.  With `TR6`, `Mem[0o754]=0o10` and `Mem[0o4021]=0o2003` it
executes `XTA 6; ASN 103; AAX 754; ATX 2114; AOX 4021; ATX 1516` and
checks `0o2114 = 0o10` and `0o1516 = 0o2013`; it is also lockstepped
against the golden core.  Two further directed cases prove the real
ApplyC rules:

* `prog 92` — `WTC` installs C and ApplyC; the following `AAX` uses
  `field + C` as its effective address (`0xFF00 & 0d0F0F` at
  `0o200+0o200 = 0o400`, not the `0o200` distractor).
* `prog 91` — `WTC` with a zero operand leaves C unchanged but clears
  ApplyC, so the next instruction must not apply C.

Both pass on the pipe and on the golden core, and `tests/
test_besm6_core_pipe_lockstep.py` runs all three.  The `0o1541`/`0o1571`
job descriptors remain zero because the `0o1416..0o1420` PSW save is
never reached in the RTL run, not because a MOD/ApplyC load is wrong.

The next investigation is therefore the interrupt catch point (why the
RTL's DD-loop interrupt always lands on `M15 = 0o24`) and the writer of
`0o1541`/`0o1571` before the first `0o71073` dispatch.  Everything else
(drum/page mapping, the `0o60000 -> 0o70000` overlay copy, the pult
`1` bitmap, and the `0o5500` gate) is confirmed identical.

### 7. Tests

* `python -m pytest tests/test_l1vl_boot_images.py` -> 4 passed
  (image provenance, no DD selftest pattern, `.b6` switch registers, script
  guard).
* Directed core-pipe regression: `test_besm6_core_pipe_lockstep.py`
  (now including the `XTA 6; ASN 103; AAX 754; ...` image and the
  `WTC`/ApplyC cases), `core_pipe_mmu`, `isa_sweep`, `native_dispatch`,
  `native_supervisor_return`, `cpu_top_pipe_lockstep`,
  `core_pipe_random`, `fpu_unit`, `machine_pipe`, `cpu_top`,
  `pipeline_lockstep_compare`: 58 passed.
* Baseline subset (as before, excluding the documented
  `test_besm6_mem_sim128k` `0xC0000135` DLL environment issue and the
  `test_besm6_rtc` Yosys techmap env issue): green.

No `!!!` is reached in this branch; `CONSOLE_5710` and `DISKCMD_74605` remain
0.

## Interrupt catch-point diagnosis (`opt/irq`, base `0419cff`)

Branch `opt/irq`, worktree `C:\projects\b6-rtl-ee-opt-irq`.  No RTL commit, no
P&R.  The previous section left one question: why does the RTL's `K=0o501`
timer interrupt catch the guest at `M15=0o24` (so `0o1415 R UZA 01442`
branches and `0o1416..0o1420` never runs)?  This section answers it with an
opt-in harness trace (`--irq-trace`, no RTL behaviour change) and a full-debug
SIMH trace.

### Harness instrumentation (`--irq-trace`, harness only)

`verilator/l1vl/sim_l1vl_main.cpp` gained an opt-in mode that logs:

* `L1VL_IRQACCEPT`: the instruction that is interrupted (pre-edge `irq_take`,
  so the saved return word is `K+H` and the interrupted `M15`/`A`/PSW are the
  post-commit values).  Also counts the `A & Mem[0o4036]` branch split.
* `L1VL_IRQDISP`: every commit in the interrupt handlers
  `0o1301..0o1320`, `0o1361..0o1376`, `0o1413..0o1421`, with `M15`, `M16`,
  `GRP`, `MGRP`, `Mem[0o1043]`, `Mem[0o677+M15]`, `Mem[0o1516]` and the
  branch decision.  `M15` here is the BESM-6 octal register M15 (decimal
  register 13, `m_q[014]` in the Verilator register file).

### M15 is not stuck; `0o24` is the handler's task-switch value

Over a 114M-cycle run the interrupt-accept log shows the **interrupted** M15
take only two values, `0o0` and `0o1261`, and the interrupted K is the monitor
trampoline `0o1000 R` or the `0o71073` overlay (`0o712xx`).  `M15=0o24` at
`0o1414` is not the interrupted state: it is written by the handler itself.
The 0o1361 dispatch does

```text
1361 L XTA 01043          R AND 00677(M15)
1362 L UZA 01366          R WTC 02025(M15)   ; branch iff pending bit clear
1363 L VTM 00000(M17)     R V1M 01376(M17)
1364 L XOR 01043          R ATX 01043        ; clear the pending bit
1365 L UJ 01274           R UTC 00000
...
1366 L XTA 02025(M15) ... 1372 R VTM 00024(M15)  ; M15 = 0o24
```

When `0o1362 L UZA` branches (pending bit clear) the RTL takes the
`0o1366` path, `0o1372 R VTM 00024` overwrites M15 with `0o24`, and `0o1413 L
XTA 02025(M15)` reads `Mem[0o2051] = 0o2400000000005143`.  That is exactly the
observed `M15=0o24`, `A=0o2400000000005143`.  The `0o1415 L AAX 04036`
(`Mem[0o4036]=0o0000007777700000`) is then zero and `UZA 01442` branches.  So
this is a **CPU counter/loop is fine** result: M15 advances and is rewritten
by the handler, it is not stuck.

### Where RTL and SIMH actually diverge: the interrupted task and its mask

The full-debug SIMH window (`win03b.trace`) shows the external interrupt is
taken at the monitor idle loop:

```text
72172 R: arx 757        ; idle task
72172 L: u1a 72172
----- 72172L: external interrupt -----
00501 L: atx 2106       ; M21 = 02003
00501 R: uj 4066
```

The RTL instead interrupts `0o1000 R` (`NTR 3`) or the `0o71073` overlay
(`0o712xx`).  That is the previously documented **task-dispatch divergence**:
SIMH's monitor returns to the idle task at `0o72172`, the RTL stays in the
`0o71073` overlay.  The immediate consequence is the handler's pending-cause
work list.  The `0o1301` front end builds `Mem[0o4003]` from
`Mem[0o2026]`:

```text
1276 L xta 5131     R u1a 1300
1277 L xta 2026     R uj 1302
1302 L aox 71062    R aex 71062
1303 L aax 71061    R aax 2033
1304 L aox 757      R uj (M2)
1305 L atx 4003
```

* SIMH at this point: `Mem[0o2026]=0o0000000600000001`, `Mem[0o4003]=
  0o0000000600000001`, so `0o1310/0o1311` leaves a nonzero A, `0o1314 R ANX`
  selects a real cause (e.g. `0o26`, `0o60`).
* RTL: `Mem[0o2026]=0o1` and `Mem[0o4003]=0o1`, so `0o1311 R U1A 01314` is
  not taken, the `0o1313` mask is zero, `0o1314 L UZA 01316` branches to the
  `M15=0o60` sentinel, and `0o1362 UZA` later takes the `0o1366`/`M15=0o24`
  path.

So the catch point is different because the **channel-free/done cause state**
in the software mask (`Mem[0o2026]`, `Mem[0o1043]`, `Mem[0o4003]`) differs, not
because the timer tick lands on the wrong half-word.

### SIMH `0o1414` also branches on the sampled causes

A scan of all `0o1414 R` entries in the full-debug `win03b.trace` (17
entries) gives handler M15 values `0o26, 0o27, 0o60, 0o13, 0o24`; every one
has `Mem[0o2025+M15] & 0o0000007777700000 == 0`, so `UZA 01442` branches there
too.  The `0o1415` fall-through is not the normal path; the golden
`Mem[0o1516]=0o2013` is produced on a different cause entry (the
`0o1420 R ATX 01516` write is the only writer of `Mem[0o1516]`).  The
`0o2064` entry used by cause `0o37` has `0o3700000002167603` (the
`A & 0o4036` value the earlier analysis quotes) and is the one whose mask is
nonzero, so that path does execute `0o1416..0o1420` when it is selected.

### Timer phase is not the lever

The task's `--timer-instr-phase` knob was swept on the unchanged RTL
(`--timer-instr-period=4000`, 114M cycles):

| phase | IRQ accepts | `0o1416` executed | `Mem[0o1516]` |
|---|---:|---:|---|
| `0` | 72 | 0 | `0o2003` |
| `1000` | 51 | 0 | `0o2003` |
| `2000` | 31 | 0 | `0o2003` |
| `3000` | 65 | 0 | `0o2003` |

Phase changes the number of IRQs and some DMA addresses, but never makes the
`0o1415` fall-through happen (`0o1416`/`0o1420` never commit and `0o1516`
stays `0o2003`).  SIMH's `fast_clk` (`besm6_cpu.c` `CLK_TPS=250`,
`CLK_DELAY=4000`) is real-time based; the harness's 4000-retired-instruction
model is already the documented approximation and moving its phase does not
reproduce the SIMH cause set.  The root is the channel/task state, not the
timer phase.

### Latent CPU divergence found: VTM ignores ApplyC

While tracing `0o1363` a second, real CPU deviation was found (and reverted):
SIMH applies ApplyC at the top of `cpu_one_inst` (`addr = ADDR(addr +
M[MOD])`) before `case 0240` (VTM), and the C# reference does the same via
`ModifiedInstructionAddress` before `ControlInstructionExecutor` VTM.  At
`0o1362 R WTC 02025(M15)` the handler installs C and ApplyC; the following
`0o1363 L VTM 00000(M17)` must therefore write `M17 = C` (e.g. `0o361`), so
`0o1363 R V1M 01376(M17)` takes the `0o1376` save/return path.  The RTL and
`besm6_core` use the raw field (`MS_FIELD = ex2_ea_field_q`/`ea_field`) and
write `M17 = 0`, so `V1M` falls through into the `0o1364` clear-bit path.

A trial change (`MS_FIELD = ex2_c_applied_q`/`c_applied_addr`, and mmu
scenario 24 expecting `M1=0o703`) does make the dispatcher preserve the ANX
index and reach `0o1376`; but the run then halts at `0o2` because the
interrupted task is still the `0o71073` overlay, whose saved context is not
the monitor idle context that SIMH restores.  The change was reverted: it is
a genuine latent bug, but it is not sufficient while the task dispatch still
differs, and it is outside the "do not change MOD/ApplyC" constraint of this
task.

### Directed regression

`tests/test_besm6_core_pipe_lockstep.py` gains program `94`
(`program_vtm_irq1414`): it sets `M15=0o37`, executes the literal
`0o1414 R 002 101` / `0o1415 AAX 04036` / `UZA 01442` / `0o1416 XTA 6` /
`ASN 103` / `AAX 754` / `ATX 2114` / `OR 4021` / `ATX 1516` block against
`Mem[0o2064]=0o3700000002167603`, and asserts `Mem[0o1516]=0o2013` and
`Mem[0o2114]=0o10` (`PIPE_IRQ1414 PASS`).  It is lockstepped against
`besm6_core` and passes on both.  This pins the half-word sequence the real
handler must reach; the remaining work is selecting `M15=0o37` from the
channel/cause dispatcher.

### Result and next blocker

The 150M-cycle Verilator L1 (pristine images, `--timer-instr-period=4000`,
phase 0) still ends inside the overlay channel scan:

```text
L1VL_FIRST_71073 cyc=113348372 retired=13361314
L1VL_PHASE dd ok=0 why=cyclelimit cycles=149853250 pc=0o71325 h=0
             halt=0 trap=0 unsup=0 retired=19206216
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
             retired=19206216 cycles=150000000
L1VL_CONSOLE_TEXT ""   L1VL_TTY_TEXT ""
```

`!!!` is not reached; `CONSOLE_5710` and `DISKCMD_74605` remain 0, and the
run ends in the `0o71264..0o71327` channel scan of the `0o71073` overlay.
Root cause class: **task/interrupt-cause dispatch**, not a stuck CPU loop, not
the IRQ acknowledge half-word, and not the timer phase.  The next work item is
the `0o71073` overlay/task dispatch that keeps the RTL on the user overlay
instead of the monitor idle task `0o72172`; the `Mem[0o2026]`/`Mem[0o4003]`
mask divergence is its first observable symptom.

## VTM ApplyC restored and the cause-dispatch trace (opt/cause, base 18e4095)

Branch `opt/cause`, worktree `C:\projects\b6-rtl-ee-opt-cause`.  No P&R, no
commit.

### 1. VTM ApplyC

`besm6_core.sv` and `besm6_core_pipe_ex2.svh` used the raw 15-bit address field
for `MS_FIELD` ("VTM ignores ApplyC").  That was a workaround for the
premature `0o75142` path; the IJ/IRET-privilege fix at `b172524` is the real
owner of that symptom.  `MS_FIELD` is now `c_applied_addr` (plain core) and
`ex2_c_applied_q` (pipe), matching C# `ModifiedInstructionAddress` and SIMH's
`addr = ADDR(addr + M[MOD])` before `case 0240`.

Directed regressions (`besm6_core_pipe_mmu_tb`, `test_besm6_core_pipe_mmu.py`):

* scenario 24 now expects `WTC 0o3002` (`C=0o601`) followed by
  `VTM 0102(1)` to write `M1=0o703`;
* scenario 27 still pins supervisor `STI 00033` -> IRET, now with the correct
  long-instruction register encoding;
* new scenario 28 is the real OS `0o1362..0o1363` sequence:
  `WTC` arms C, `VTM 0(17)` copies C into M17, and `V1M 01376(17)` takes the
  `0o1376` context-save path;
* new scenario 29 proves `VTM 00060(15)` writes octal M15 (register field 13),
  the `0o1316` pending-cause sentinel.

The testbench `enc()` long-form encoder was also corrected: the opcode index
is four bits (`half[18:15]`), not six.  The old six-bit concatenation dropped
the top two register-field bits, so a request for M17 silently encoded M15.
This is a testbench bug, not an RTL change.

### 2. Exact cause-mask divergence

The first external/interrupt cause dispatch after the DD console writes
`Mem[0o4003]` from `Mem[0o2026]` at `0o1305`:

```text
RTL:  Mem[0o2026] = 0o000000000001 -> Mem[0o4003] = 0o1
SIMH: Mem[0o2026] = 0o0000000600000001 -> Mem[0o4003] = 0o600000001
```

Writers of the observed words, from the SIMH full-debug trace and the RTL
`L1VL_WATCH`/`L1VL_IRQDISP` probes:

| word | writer | value |
|---|---|---|
| `0o2026` bit25 | `0o75253` console output entry | `| 0o2000000001` |
| `0o2026` bit26 | `0o73546 XTA 2026; AOX 725; ATX 2026` (word `0o725 = 0o0000000400000000`) | `| 0o2000000001` |
| `0o2025` | `0o1265 ATX 2025`, then `0o1413 R ATX 2025` | tagged context pointer |
| `0o2025+M15` slot | `0o1300..0o1305` cause select / `0o1413` | context pointer for the selected cause |
| `0o2105` (= `0o2025+0o60`) | initial page-2 image | `0o6000000000361` SIMH; `0xC000000000F1` RTL |
| `0o333` | `0o25517 ATX 333` = `0o72613`, later `0o1210 ITS 33` | idle trampoline context |
| `0o2031` bits 44/43 | `0o6425/0o6426` from `0o70027|0o70030|0o70031` | drum completion work list; drained at `0o75237` |

The missing bit is **bit26**, set only by `0o73546` inside the `0o73540`
disk/console service.  SIMH reaches `0o73540` before the software dispatch;
the RTL does not.  The gate is `0o5523`:

```text
0o5520 XTA 3524 ; U1A 5522
0o5522 AEX 753  ; AOX 2510 ; U1A (15)   ; A=0 -> fall through to 73540
```

`Mem[0o3524]` must be `0o753 = 0o20` for the service to run.  In the RTL first
attempt it is `1` (`L1VL_BR ... m3524=0x1 m753=0x10`), so `U1A (15)` returns
to `0o1223` and the service is skipped.  `0o3524` is incremented at `0o5421`
once per `0o75422` console/slow-clock pass; the accelerated native media
finishes the DD phase after far fewer such passes than SIMH.

The skipped service has two consequences:

1. `Mem[0o2026]` lacks bit26, so the next software dispatch at `0o1223 ->
   0o1300/0o1302` computes `ANX` from the incomplete mask and selects cause
   index `0o13` instead of a real channel/console cause.
2. The cause slot `Mem[0o2025+0o13]` then contains `0x2C00000000D8`
   (low 15 = `0o330`).  The `0o1363 VTM` / `0o1376` save path copies that low
   pointer into M17 (`0o330`), and `0o1413 R ATX 2025` stores the same tagged
   pointer.  The next interrupt entry (`0o1205 XTA 2025; ATI 17`) therefore
   saves its context at `0o333` and the `0o1210 ITS 33` zeroes the idle
   trampoline context.  The final `0o1463 STI 00033` pops `0`, `0o1257 IJ (3)`
   returns to `0o0`, and the machine halts at `0o2`.

With VTM ApplyC the hardware side is now correct (`0o1363 R V1M` has
`branch=1`, `M16=0o361`/`M17=C`), so the remaining failure is purely the
missing `0o73540` service/bit26, not a CPU instruction semantic.

### 3. New L1 results

Pristine images, TR7 from `boot_dubna-25.b6`, Verilator `l1vl`.

Default instruction timer (`--timer-instr-period=4000`, phase 0, 130M cap):

```text
L1VL_PHASE dd ok=0 why=halt cycles=113347040 pc=0o2 h=0
             halt=1 trap=0 unsup=0 retired=13361153
L1VL_BR_TOTAL hit5523=1 hit73540=0
L1VL_KEY DISP_4074=0 K_501=0 DISKCMD_74605=0 CONSOLE_5710=0
L1VL_WATCH addr=0o2026 data=0x000000000001 (only bit0)
L1VL_WATCH addr=0o4003 data=0x000000000001
L1VL_RESULT status=halt first_console=0 console_chars=0
```

The legacy cycle timer (`--timer-period=250`, `--timer-instr-period=0`)
delivers many more `0o75422` passes and reaches the service:

```text
L1VL_WATCH addr=0o2026 data=0x100000000000 at 0o2204
L1VL_WATCH addr=0o2026 data=0x100000000000... (bit25 at 0o75253)
L1VL_WATCH cyc=113447129 k=0o73546 addr=0o2026 data=0x000006020001
L1VL_BR_TOTAL hit5523=101 hit73540=3
L1VL_KEY EXT_5446=34178
L1VL_PHASE dd ok=0 why=cyclelimit cycles=259853250 pc=0o75413
             retired=32586885
L1VL_KEY DISKCMD_74605=0 CONSOLE_5710=0
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
```

So bit26 can be populated and `0o73540/0o73546` runs, but the run then sits in
the `0o73573`/`0o5446` tape/disk status poll (`EXT_5446=34178`) and never
issues the disk3 command at `0o74605` or reaches Consul.  `DISP_4074`/`K_501`
remain 0: the OS keeps PSW БлПр set (`0o2013`) and the external `0501` entry
is not taken; only the software imitation path drives `0o1223`.

`!!!` is not reached.  Next blocker: the **slow-clock/service gate and the
missing external `0501` entry**.  The next concrete items are (a) why
`0o3524` only advances once per console pass instead of reaching `0o20` under
the documented 4000-instruction timer, i.e. how `0o75422` is meant to be
driven, and (b) why PSW БлПр stays set so `native_irq_o` never produces the
`0o501 -> 0o4074 -> 0o4135 -> 0o75024` dispatch.  The cause mask itself and
the VTM/ApplyC/context semantics are now pinned by directed tests.

### 4. Tests

`test_besm6_core_pipe_mmu.py` (scenarios 1..29), `core_pipe_lockstep`,
`core_pipe_isa_sweep`, `core_pipe_random`, `cpu_top_pipe_lockstep`,
`native_io`, `native_dispatch`, `native_supervisor_return`: **46 passed**.
`test_besm6_rtl`: 10/12 passed; the two known pre-existing failures remain
(`besm6_core` instance omits `.native_completion_i`; the arch-regs source
contract string still expects the old `m_q[m_write_addr_i]` form).

## Slow-clock gate `0o3524`/`0o75422`: IRQ/PSW root cause and fix

Ветка `opt/svc`, worktree `C:\projects\b6-rtl-ee-opt-svc`, база `9a43ae0`.
P&R и commit не выполнялись.  Образы — pristine (SHA-совпадают с
`docs/traces/os-dubna/manifest.json`), TR7 из `boot_dubna-25.b6`.

### 1. Сколько проходов `0o75422` делает SIMH до первого `0o5446`

По `probe_boot.trace` (полный CPU-debug до первого `0o5446`, 36 684 967
строк) за DD-фазу **два** прохода `0o75422`:

* проход 1: `Mem[0o3524]` 0 → 1; `0o5424 AAX 677(16)` даёт `A=0`, поэтому
  `UZA 5520` уходит на служебный гейт `0o5520`; `0o5523 U1A (15)` возвращает
  в `0o1223`;
* проход 2: `Mem[0o3524]` 1 → 2; `Mem[0o677+5]=0o0200000000000000`, `A≠0`,
  поэтому `0o5424` **не** уходит на `0o5520`, а падает в `0o5425…0o5446`
  (канальный сервис).

То есть до первого `0o5446` SIMH инкрементирует `0o3524` **дважды**, а не
один раз; `0o20` набирается уже в сервисном цикле `0o5446/0o5500/0o73540`.
В `probe5446.trace` видно ровно эту последовательность: каждый проход
`0o75365 → 0o73551…0o73576 → 0o75422 → 0o5420` даёт +1 (`2,3,…,0o17,0o20`),
и на `0o3524=0o20` гейт `0o5523` падает на `0o5524 UJ 73540`; тогда
`0o73546 XTA 2026; AOX 725; ATX 2026` ставит бит 26
(`0o2026 = 0o0000000600000001`, `0o725 = 0o0000000400000000`), и только
после этого исполняется `0o74605`.

Первый внешний вход `0o501` в SIMH происходит **до** обоих проходов: на
`0o1272` программа делает `MTJ 027(14)` (SPSW = 0o13, БлПр снят) и
`IJ (3)`; PSW становится `0o3`, затем на левой границе 0o1000 срабатывает
`GRP & MGRP ≠ 0`, и CPU входит в `0o501 → 0o4066 → 0o4074`.

### 2. Почему `0o3524` оставался равен 1

Две независимые ошибки RTL, обе в IRQ/PSW-взаимодействии, не в таймере и
не в `0o75422`:

1. **IJ не восстанавливал БлПр после программной записи SPSW.**
   `besm6_core_pipe_mmu.svh` разрешал восстановление PSW на `IJ` только при
   `psw_saved_valid_q=1`, а этот флаг ставился лишь аппаратным входом
   (trap/IRQ/extracode).  OS Dubna пишет SPSW **программно**:
   `0o1272 MTJ 027(14)`, затем `IJ (3)`.  В RTL после `MTJ` было
   `spsw_q=0o13`, но `psw_saved_valid_q=0`, поэтому `IJ` оставлял
   PSW `0o2013` (БлПр = 1).  `native_irq_o` был высоким, но `irq_block`
   всегда истинен → `K_501=0`, внешний диспетчер не запускался, и первый же
   проход `0o75422` уводил управление в программный `0o1300`, выбирал
   причину `0o13` и в итоге останавливался на `0o2`.
   SIMH `case 0320` восстанавливает БлПр из `M[SPSW]` без каких-либо
   «valid»-флагов.

2. **Запрос IRQ был фронтовой, а источник — уровневый.**
   CPU (`besm6_core_pipe`) защёлкивает внешний запрос по фронту `irq_i`
   и снимает `irq_pending_q` после приёма; это контракт с контроллером,
   который обязан снять запрос по `irq_ack_o`.  `GRP_TIMER` (бит 39) и
   `GRP_SLOW_CLK` (бит 9) — уровневые регистры: они остаются
   установленными, пока обработчик их не погасит.  `besm6_native_io`
   выдавал `irq = |(grp & mgrp)` и **не использовал** `irq_ack`, поэтому
   после первого приёма уровень оставался высоким (в прогоне
   `irq_high_cycles ≈ 207M`) и новых фронтов не было: `accepts=0…2`.
   C#-эталон проверяет `PendingExternalInterrupts != 0` на каждом fetch,
   SIMH — `GRP & MGRP` на каждой инструкции.

### 3. Исправление

* `sv/rtl/cpu/besm6_core_pipe_mmu.svh`: запись SPSW (`MTJ`/`STI` в
  octal 027 = decimal 23) теперь ставит `psw_saved_valid_q=1`; `IJ`
  восстанавливает БлПр из гостевой SPSW, как SIMH `case 0320`.
* `sv/rtl/soc/besm6_native_io.sv` + `sv/rtl/soc/besm6_native_soc_top.sv`:
  у контроллера появился вход `irq_ack_i` (подключён к `irq_ack_o` CPU).
  После подтверждения линия `irq` принудительно опускается на один такт
  (`irq_rearm_q`), и если причина всё ещё в `GRP & MGRP`, следующий такт
  даёт новый фронт 0→1.  Это ровно тот контракт, который уже предполагал
  комментарий ядра («external controller clears its own pending bit on
  irq_ack_o»), и он не меняет фронтовую семантику ядра, C#-lockstep и
  SoC-тесты одиночного ack.
  Попытка сделать ядро уровненым (`irq_pending_q <= irq_i`) тоже
  запускала сервис, но ломала lockstep с golden-ядром и тесты
  «exactly one IRQ acknowledge» (`test_besm6_soc_irq/periph/complete`),
  поэтому исправление локализовано на границе контроллера.
* `verilator/l1vl/sim_l1vl_main.cpp`: диагностический `L1VL_SUPRET`
  (под `--irq-trace`, до 400 строк) печатает PSW/SPSW/
  `psw_saved_valid`/`irq_pending`/`irq_take`/`wb_sup_ret` на
  `0o1223/0o1252…0o1274/0o501/0o1000`.

Таймер не менялся: `--timer-instr-period=4000`, фаза 0, модель SIMH
`fast_clk` (`CLK_DELAY=4000`, slow clock каждый 4-й тик).

### 4. Новый результат L1 (pristine, 4000 инструкций/тик, 250M циклов)

```text
L1VL_PHASE dd ok=0 why=cyclelimit cycles=249853250 pc=0o4074 h=0
             halt=0 trap=0 unsup=0 retired=28495685
L1VL_TIMER_TOTAL ticks=7123 irq_rises=110051 irq_high_cycles=12867111
L1VL_IRQ_TOTAL accepts=108027
L1VL_BR_TOTAL hit5523=468 hit73540=15
L1VL_KEY DISP_4074=216053 K_501=216054 EXT_5446=702
L1VL_KEY DISKCMD_74605=0 CONSOLE_5710=0
L1VL_WATCH cyc=117744793 k=0o73546 addr=0o2026 data=0x002006020001
```

Ключевые проверки directed-регрессии выполнены: `0o3524` проходит
`0o0…0o17`, затем `0o20`, гейт `0o5523` вызывает `0o73540` (15 раз),
`0o73546` ставит бит 26 (`0o2026` меняется с `0x002002020001` на
`0x002006020001`), внешний `0o501/0o4074` работает (216k входов), а не
только программная имитация.  Остановки на `0o2` больше нет.

`!!!` пока не достигнут.  Следующий блокер — не гейт, а **доставка
причины в `0o4074`/`0o5446`**: после `0o73540` цепочка
`0o75234 → 0o75237 → 0o1272 → 0o1000 → 0o501 → 0o4074` приходит с
`GRP = 0x300000000200` (бит 29 `CHAN3_FREE` уже погашен), `MGRP =
0x0090A0000000`, поэтому `0o4075 AAX 2027` даёт 0 и `UZA 4431` уводит в
пустой путь; `0o74605` не выдаётся.  Нужен анализ того, кто и когда
гасит бит 29 (`033 03/04`, `033 23/24`, `033 31`) относительно
`0o73540`, и почему канальный сервис `0o5446` не доходит до
`0o74602/0o74605`.  Это отдельный дефект device-completion/M33-диспетчера,
не таймер и не `0o3524`.

### 5. Тесты

Направленный регресс добавлен в `test_besm6_core_pipe_mmu.py` (сценарий 30):
PSW `0o2013` засевается перед `MTJ 027` + `IJ (3)`, проверяется, что
`IJ` восстанавливает БлПр из гостевой SPSW (`psw & 0x400 == 0`) и
возвращается по M33.  Сценарии 1..30, `core_pipe_lockstep`,
`core_pipe_random`, `cpu_top_pipe_lockstep`, `native_supervisor_return`,
`native_io`, `soc_irq`, `soc_periph`, `soc_complete`: **56 passed**.

Полный `python -X utf8 -m unittest discover -s tests` (IVERILOG_BIN из
`C:\tools\b6-toolchain\iverilog-portable\app\bin`): всего **632 теста,
4 падения, 7 skip, 621 OK**.  Падения — известные pre-existing/unrelated:
`test_besm6_rtl::test_datapath_blocks_have_explicit_contracts`
(arch-regs source-contract строка),
`test_besm6_rtl::test_instance_port_names_match_module_declarations`
(`u_extracode` без `.native_completion_i`),
`test_docs_status::test_status_files_are_current` (`docs/status.md`
устарел уже в базе) и `test_make_tang60b_sd::test_examples_dir_recursive…`
(`examples` содержит 23 `.dub`, манифест ждёт 13).  Три SoC-теста
(`soc_irq/periph/complete`), которые ломала первая (уровневая) версия
исправления в ядре, после переноса на границу контроллера проходят.

## `CHAN3_FREE`/IMITATION: ложный диспетчер `0o4074` и его исправление

Ветка `opt/chan3`, worktree `C:\projects\b6-rtl-ee-opt-chan3`, база `6acafba`.
P&R и commit не выполнялись.

### 1. Нумерация битов: `CHAN3_FREE` здесь ни при чём

В `besm6_defs.h` (SIMH, как и в `besm6_native_io.sv`) `BBIT(n) = 1 << (n-1)`.
Поэтому:

* 1-based бит **29** = `GRP_CHAN3_FREE` = `0x0000000010000000` (2^28);
* 1-based бит **30** = `GRP_IMITATION` = `0x0000000020000000` (2^29).

Маска диспетчера `MGRP = 0x0090A0000000` — это 1-based биты
{40 TIMER, 37 SLAVE, 32 PANEL_REQ, 30 IMITATION} (0-based {39,36,31,29}).
`CHAN3_FREE` в неё **не входит**.  Наблюдаемый в RTL
`GRP = 0x300020000200` содержит именно `0x20000000` — это **IMITATION**
(0-based 29 / 1-based 30), а не `CHAN3_FREE`.  И `MGRP = 0x0090A0000000`
пересекается с ним именно по IMITATION.

Поэтому прежняя формулировка «бит 29 `CHAN3_FREE` погашен перед `0o4074`»
неверна на единицу: реально гасится **IMITATION**, и гасит его сам монитор.

### 2. Что показывает SIMH

`probe5446.trace` (полный CPU-debug от первого `0o5446` до первого
`0o74605`) и `probe_boot.trace`:

* первый `0o5446`: `GRP = 0x300000000200` (SLOW_CLK + DRUM1/2_FREE),
  `MGRP = 0x0090A0000800`; `CHAN3_FREE` **не установлен**;
* `0o74605`: `GRP` всё ещё `0x300000000200`, но `MGRP = 0x0090B0400000`
  (добавлен `CHAN3_FREE`); сам `0o74605 033 23` (выбор устройства)
  только **после** этого ставит `CHAN3_FREE` (`GRP |= mask_grp`);
* путь к `0o74605` идёт не через пустой `0o4074`, а по обычной ветке
  `0o1223` (`AAX 2027` = 0) `→ 0o1225 → … → 0o1257 IJ → 0o10112 → … →
  0o74535 → 0o74602 → 0o74605`;
* когда `GRP & MGRP ≠ 0`, SIMH берёт прерывание **по уровню** на границе
  инструкции (`besm6_cpu.c`: `! (M[PSW] & PSW_INTR_DISABLE) && (GRP & MGRP)`);
  отдельной защёлки «pending» через заблокированное окно нет.

`0o1223` в SIMH с `GRP = 0x300020000200` (IMITATION) действительно уходит
на быстрый путь `U1A 4076 → 0o4076 → 0o4102` (`GRP &= …` гасит IMITATION)
`→ 0o4147 → 0o75234`.  То есть IMITATION обслуживается **опросом**, без
входа в `0o501`.

### 3. Что делает RTL (база `6acafba`)

Точки из `--chan3-trace` (250M, `--timer-instr-period=4000`, фаза 0):

```text
0o5446   cyc=117744474 grp=0x300020000200 mgrp=0x0090A0000000 irq=1 ipend=1 psw=0o2013
0o73540  cyc=117744702 grp=0x300020000200 ... ipend=1
0o73547  cyc=117744814 ... ipend=1
0o1223   cyc=117744824 grp=0x300020000200  (A=0x20000000 -> U1A 4076)
0o75234  cyc=117744917 grp=0x300000000200 irq=0 ipend=1   (IMITATION уже погашен)
0o1000   cyc=117745687 psw=0o13 grp=0x300000000200 irq=0 ipend=1
0o501    cyc=117745698 ... ipend=0
0o4074   cyc=117745829 grp=0x300000000200 mgrp=0x0090A0000000 irq=0
         -> AAX 2027 = 0 -> UZA 4431 (пустой путь)
```

`0o4076/0o4102` корректно гасит IMITATION (как SIMH), но ядро хранит
`irq_pending_q = 1` (защёлка по фронту `irq_i`).  Когда `IJ` в `0o1272`
снимает БлПр (`PSW = 0o13`), защёлка срабатывает в `0o1000`, и CPU входит
в `0o501 → 0o4074` с уже нулевой причиной.  `CHAN3_FREE` (`0x10000000`)
за весь прогон не появляется ни разу — он не участвует.

**Корень:** не «FREE погашен слишком рано» и не «не выставлен по
завершению», а **ложный фронтовой запрос**: ядро принимает внешнее
прерывание по защёлке, хотя уровень `GRP & MGRP` уже снят опросом
монитора.  Это SEMANTICS ГРП/диспетчеризации, а не таймер и не `0o3524`.

### 4. Исправление

`sv/rtl/cpu/besm6_core_pipe.sv`:

```diff
-assign irq_take = irq_pending_q && retire && !irq_block;
+assign irq_take = irq_pending_q && retire && !irq_block && irq_i;
```

`irq_pending_q` по-прежнему ловит короткий импульс (контракт с
контроллером), но вход разрешён только при **ещё поднятом** уровне
`irq_i` — ровно SIMH-условие `GRP & MGRP` на границе инструкции.  Причина,
которую монитор уже забрал опросом, больше не даёт пустой `0o501/0o4074`;
причина, ещё стоящая на границе, принимается как раньше.  Контроллер
`irq_ack`/rearm, SPSW, VTM/AAX/MOD не менялись.

### 5. Новый результат L1 и следующий блокер

С исправлением ложный `0o4074` исчезает, но прогон уходит на обычную
ветку и упирается в следующий дефект:

```text
L1VL_PHASE dd ok=0 why=cyclelimit cycles=249853250 pc=0o72172 h=0
             halt=0 trap=0 unsup=0 retired=26799330
L1VL_KEY DISP_4074=4 K_501=4 EXT_5446=0
L1VL_KEY DISKCMD_74605=0 CONSOLE_5710=0 hit73540=0
L1VL_BR_TOTAL hit5523=1 hit73540=0
L1VL_TIMER_TOTAL ticks=6699 irq_rises=5
L1VL_GRP/MGRP: grp=0x300000000200 mgrp=0x0090A0000800
```

То есть spurious-диспетчер убран (было `DISP_4074=216053`,
`hit73540=15`, `EXT_5446=702`), но загрузка теперь **не доходит до
`0o73540`**: на `0o1257 IJ` `spsw=0o13` (БлПр снят), однако
`psw_saved_valid_q=0`, поэтому `IJ` не восстанавливает PSW, и монитор
входит в idle-петлю `0o72172…0o72174` с `PSW=0o2013` (БлПр=1).  Таймер
не может разбудить машину.  Если снять гейт `psw_saved_valid_q`, `IJ`
восстанавливает `PSW=0o3`, но конвейер зависает на `0o72164`
(`retired` перестаёт расти) — это отдельный дефект IJ/SPSW-восстановления,
который в данной задаче запрещено менять.

`!!!` не достигнут.  Следующий блокер — **`IJ`/`psw_saved_valid_q`**:
`IJ` должен восстанавливать `PSW` из SPSW как SIMH `case 0320` (без
«valid»-флага), но при этом не должен вешать конвейер.  Это уже не
`CHAN3_FREE`/DMA и не таймер.

### 6. Тесты

Направленный регресс — `tests/test_besm6_irq_native.py`
(`NativeIrqLevelContractTests`): контракт `irq_take` с уровнем `irq_i`.
`core_pipe_lockstep`, `core_pipe_mmu`, `irq_native`, `soc_irq`,
`cpu_top_pipe_lockstep`: **18 passed**.  Полный
`python -X utf8 -m unittest discover -s tests`
(IVERILOG_BIN из `C:\tools\b6-toolchain\iverilog-portable\app\bin`):
**633 теста, 4 pre-existing падения, 10 skip**; падения те же
(`test_besm6_rtl::port_names`, `test_besm6_rtl::datapath_contracts`,
`test_docs_status`, `test_make_tang60b_sd` 23-vs-13).

## SPSW/IJ restore: единый M027 и turnaround шины данных (`opt/ij`)

Ветка `opt/ij`, worktree `C:\projects\b6-rtl-ee-opt-ij`, база `b751a90`.
P&R и commit не выполнялись.

### 1. Трассировка `psw_saved_valid_q`

Флаг `psw_saved_valid_q` (внутренний, не архитектурный) ставился в трёх
местах и снимался в одном:

* `mmu_trap_entry` (внутренний trap/IRQ-вход) — `1`;
* `irq_take && abi_sup` (внешний IRQ) — `1`;
* EnterExtracode — `1`;
* программная запись `MTJ 027` (`wb_m_write_23`) — `1`;
* `sup_ret_take` (IJ) — `0`.

**`STI 027` его не ставил.** Именно так OS Dubna восстанавливает SPSW в
контексте `0o1460..0o1465`: значение приходит через второй M-порт
(`wb_stack_m_b_*`), а `wb_m_write_23` требовал `!ex_wb_stack_q`. Поэтому к
`0o1257 IJ` флаг был `0`, хотя `spsw_q` уже содержал `0o13` (его записал
`MTJ 027(M14)` на предыдущем входе). RTL пропускал восстановление, PSW
оставался `0o2013` (БлПр=1), и таймер не мог разбудить idle-монитор.

### 2. Расхождение RTL с SIMH `case 0320`

SIMH не имеет понятия «valid»: `IJ` всегда делает

```c
M[PSW] = (M[PSW] & PSW_WRITE_WATCH) |
         (M[SPSW] & (SPSW_INTR_DISABLE|SPSW_MMAP_DISABLE|SPSW_PROT_DISABLE));
```

и берёт режим/полушарие из `M[SPSW]` (`SPSW_EXTRACODE|SPSW_INTERRUPT`,
`SPSW_RIGHT_INSTR`). В RTL было две копии SPSW:

* `arch_regs.sup_flags_q` — архитектурный M027: его читают `ITA/ITS`,
  пишут `MTJ/ATI/STI`, он же используется для возврата режима/статуса;
* `besm6_core_pipe_mmu.svh::spsw_q` — «аппаратный» дубль, который обновляли
  только trap/IRQ/extracode и `MTJ 027`, но **не** `STI 027`; `IJ`
  восстанавливал PSW именно из него и только при `psw_saved_valid_q=1`.

То есть архитектурная запись SPSW (`STI 027`) и источник восстановления
(`spsw_q`) расходились. SIMH-верного «valid» нет, поэтому гейт убран.

### 3. Исправление

* `besm6_arch_regs.sv`: M027 — единственный владелец `sup_flags_q`;
  `m_hi_flat_o[23]` читает `sup_flags_q` (порт `spsw_i` удалён); reset
  M[SPSW] = `0o2007` (SIMH `MMAP|PROT|EXTRACODE|INTR_DISABLE`). Запись
  через оба M-порта (`MTJ/ATI` и `STI`) обновляет один и тот же регистр.
* `besm6_core_pipe_mmu.svh`: убраны `spsw_q`, `spsw_on_irq/ext`,
  `psw_saved_valid_q` и `wb_m_write_23`. `IJ` (`spsw_restore_now =
  sup_ret_take && (mmu_fault_entry_valid_q || abi_sup)`) безусловно
  восстанавливает PSW из `sup_saved_flags & 0o2003` и `ruu_q[3:2]` из
  `sup_saved_flags[3:2]`; `mmu_spsw_o = sup_saved_flags`. `M[SPSW]` при
  `IJ` не меняется, как в SIMH.
* `sup_capture_flags` оставлен на `sup_status_q` (это уже проверенный
  контракт `native_supervisor_return`); менять формулу входа не
  потребовалось.

### 4. Зависание `0o72164` — это не IJ, а протокол шины данных

После снятия гейта PSW корректно становился `0o13`, CPU возвращался в
idle-код и исполнял `0o72163 R ATX 72212` (запись) → `0o72164 L XTA 757`
(чтение). Оба используют **один** порт данных CPU:

```text
L1VL_STALL ... k=0o72164 h=0 ifv=1 idv=1 ex2v=0 wbv=0
L1VL_PIPE2  rreq=1 racc=0 rdone=0 ... mrep=1 mwrp=0 wbhold=0 e2hold=1
L1VL_BUS    bus_state=0(IDLE) sel_q=0 q_addr=0o72212 ddone=1
```

`mem_req_pending` (и `data_req_o`) оставался высоким без паузы между
store и load. Шина `besm6_bus` требует после завершения **опустить req
хотя бы на такт** (latch `data_done_q` «no re-issue»); для fetch это
учтено сравнением адреса, для data — нет. Смена адреса при непрерывном
`req` навсегда блокировала выдачу чтения: `mc` IDLE, `data_done_q=1`,
новых транзакций нет → `ex2_local_hold`, `retired` стоит.

Исправление — в CPU, по контракту шины (`besm6_core_pipe.sv`):

```systemverilog
logic data_port_gap_q;
always_ff @(posedge clk or posedge rst)
  if (rst || clear_i) data_port_gap_q <= 1'b0;
  else                data_port_gap_q <= mem_req_pending && mem_ready;
assign data_req_o = mem_req_pending && !data_port_gap_q;
```

После каждой принятой транзакции порт данных даёт один такт `req=0`;
`data_done_q` сбрасывается, следующая (в т.ч. чтение по другому адресу)
выдаётся штатно. Это не маскировка: восстановлен документированный
контракт мастера, который комбинационный mux порта нарушал.

### 5. Новый результат L1 и следующий блокер

Pristine images, TR7 из `boot_dubna-25.b6`, `--timer-instr-period=4000`,
`--max-cycles=300000000`:

```text
L1VL_PHASE dd ok=0 why=cyclelimit cycles=299853250 pc=0o73445 h=0
             halt=0 trap=0 unsup=0 retired=41941175
L1VL_TIMER_TOTAL ticks=10485 ... irq_rises=9635
L1VL_KEY DISP_4074=2588 K_501=2588 CONS_4135=14276 DIAG_4147=1261
L1VL_KEY EXT_5446=1338 hit73540=28 IMIT_5234=2522
L1VL_KEY DISKCMD_74605=0 CONSOLE_5710=0
L1VL_RESULT status=cyclelimit first_console=0 console_chars=0
```

Зависание `0o72164` исчезло: `retired` растёт до 42M, монитор просыпается
на таймере (`K_501=2588`, context restore `0o1456..0o1465`, `IJ`), сервис
`0o73540` исполняется 28 раз, канальный сервис `0o5446` — 1338 раз.

`!!!` пока не достигнут, и это уже **не** IJ/SPSW. На `0o1462..0o1463`
контекст восстанавливает `M33=0o1000` и `SPSW=0o2` (супервизор, mmap
включён): сохранённый контекст — это сам монитор/задача `0o1000`, а не
idle-задача `0o72172`. Монитор снова и снова возвращается в `0o1000`
(верхние PC `0o1223..0o1234`, ~927k входов за 300M), не доходит до
`0o74605`/`0o5710`. Это прежний класс **task/context dispatch** (какая
задача сохраняется/восстанавливается и кто получает M33), а не семантика
`IJ`/`M[SPSW]`.

### 6. Тесты

* `test_besm6_core_pipe_mmu.py`, сценарии 30 (`MTJ 027` + `IJ`) и новые
  31 (`STI 00027` + `IJ` — реальная форма `0o1460`) и 32 (`IJ` без
  программной записи SPSW, восстановление из reset M[SPSW] `0o2007`):
  `mmu`, `core_pipe_lockstep`, `native_dispatch`,
  `native_supervisor_return`, `irq_native` — **29 passed**.
* Полный `python -X utf8 -m unittest discover -s tests`
  (IVERILOG_BIN из `C:\tools\b6-toolchain\iverilog-portable\app\bin`):
  **633 теста, 4 pre-existing падения, 10 skip**; падения те же
  (`test_besm6_rtl::port_names`, `test_besm6_rtl::datapath_contracts`,
  `test_docs_status`, `test_make_tang60b_sd` 23-vs-13).

## Task/context selection: supervisor `ITS` high-index read (`opt/task2`, base `30bc473`)

### 1. Intended task save/restore

The OS Dubna task save is a high-register (M27/M32/M33) operation.  The
read-only Macro-67 sources in `C:\projects\os-dubna\besmdisp` confirm the
intended block (`ПОЛУПР: LC,BLOCK,AC,SR,AR,M33,M32,M27,I16,I15,I14,I13`,
`TASKSAV:`) and the high-register transfers:

```text
save:    XTA M33; ATI 33B; XTA M32; ATI 32B; XTA M27; ATI 27B; ...
restore: XTA M33; ATI 33B; XTA M27; ATI 27B; XTA M32; ATI 32B; ...
```

(`tasksav.dd2` ~16960-16985 / 17470-17500; the restore order differs from
the save order, and the octal RTL PCs are not literal `.map` symbols.)
The corresponding native interrupt stack form is the `0o1205..0o1210`
save and the `0o1456..0o1465` restore in `probe_boot.trace`.  In SIMH
`besm6_cpu.c` both `STI` and `ITS` address `Aex & (IS_SUPERVISOR(RUU) ?
037 : 017)`; the write side (`STI`) was already fixed in `opt/ij`, but the
read side (`ITS`) still truncated the target to four bits.

### 2. Per-instruction diff (save side)

`docs/traces/os-dubna/trace.jsonl` and `probe_boot.trace` give the SIMH
sequence; the L1 `--pctrace-cyc-lo/--pctrace-cyc-hi` harness option logs
the same PCs in the RTL.  The first differing architectural result is at
**`0o1207` right half, `ITS 00033`**:

| PC/half | instruction | SIMH result | RTL (before fix) |
|---|---|---|---|
| `0o1207` R | `ITS 00033` | `A = M33` (`0o72163`/`0o72172` idle IRET) | `A = M13` (`0o18D6`/`0o1000`) |
| `0o1210` L | `ITS 00032` | `A = M32` (`0`) | `A = M12` (`0o2`) |
| `0o1210` R | `ITS 00027` | `A = M27/SPSW` (`0o13`/`0o2013`) | `A = M7` (`0o2`) |

The alias is exactly `target & 0o17`: `0o33 -> 0o13` (M13), `0o32 ->
0o12` (M12), `0o27 -> 0o7` (M7).  These values are pushed into the
persistent task frame (`0o364/0o365/0o366` in the traced iteration,
`0o333/0o335` for the idle task's pre-seeded IRET/SPSW).  The restore
then executes the matching `0o1462`/`0o1463`:

| PC/half | instruction | register | SIMH source/value | RTL (before fix) |
|---|---|---|---|---|
| `0o1461` R | `STX 02115` (pop) | `A <- [366]` | `0o13` | `0o2` (M7) |
| `0o1462` L | `STI 00027` | `M27 <- old A` | `[366]=0o13` SPSW | `[366]=0o2` SPSW |
| `0o1462` R | `STI 00032` | `M32 <- old A` | `[365]=0` M32 | `[365]=0o2` M32 |
| `0o1463` L | `STI 00033` | `M33 <- old A` | `[364]=0o72163` M33 | `[364]=0o18D6`/`0o1000` M33 |

so `IJ` at `0o1257` (reg=3) returns to the stale monitor link `0o1000`
instead of the interrupted idle task.  At `0o1456` the idle task's frame
is the one written by `0o72656` (`atx 333` = `0o72613` M33, `atx 335` =
`0o2013` SPSW); `M15=0`, `M16=0o77765..0`, `M17=0o355..0o327` all match
SIMH.  The divergence is the saved values, not the stack walk, timer
phase, GRP/MGRP or the `0o1223` cause select.

### 3. Root cause

A context-save bug, not timing/fidelity:

```text
ITS:  A = M[EA & (supervisor ? 0o37 : 0o17)]
```

`besm6_core_pipe_mem_wb.svh` used `m_arch[wb_stack_ea[3:0]]`, so a
supervisor `ITS 00033/00032/00027` read the four-bit aliases
M13/M12/M7.  The OS then saved those aliases instead of M33/M32/M27;
the later `STI` restore loaded them into M33/M32/SPSW and `IJ` returned
through the stale `0o1000` monitor link.  This is the read-side
counterpart of the already-fixed `STI` write side.

### 4. Fix

`sv/rtl/cpu/besm6_core_pipe_mem_wb.svh`:

```diff
-assign wb_stack_a_next = (ex_wb_opcode_q == OP_ITS)
-    ? {{(WORD_W-ADDR_W){1'b0}}, m_arch[wb_stack_ea[3:0]]}
-    : stk_operand_q;
+assign wb_stack_a_next = (ex_wb_opcode_q == OP_ITS)
+    ? {{(WORD_W-ADDR_W){1'b0}},
+       ((abi_sup && mmu_supervisor && (wb_stack_rg >= 5'd16))
+          ? m_hi_arch[wb_stack_rg]
+          : m_arch[wb_stack_rg[3:0]])}
+    : stk_operand_q;
```

`wb_stack_rg` is the same 5-bit supervisor index already used by the
`STI` write port; user/legacy mode keeps the four-bit read, exactly like
SIMH's `017` mask.  No task number, memory address or timer phase is
hard-coded.

### 5. Directed regression

`sv/tb/besm6_core_pipe_mmu_tb.sv` scenario 33 seeds `M33=0o1234` through
`STI 00033`, poisons M13/M12/M7, then executes `ITS 00033`; it must leave
`A=0o1234` (M33), not M13.  `tests/test_besm6_core_pipe_mmu.py` asserts
`a == 0o1234`.  Control: with the old `m_arch[wb_stack_ea[3:0]]` line the
scenario fails (`a=0`/poison), with the fix it passes.  The L1 trace also
shows the idle task restored: `0o1464` with `M33=0o72172`, `SPSW=0o413`,
and `DD_ENTRY` drops from ~927k to a handful.  Post-fix save-side values
are visible at `0o1210 L` (`A=0o72172`, loaded from M33) and `0o1211 L`
(`A=0o413`, loaded from M27/SPSW); before the fix they were the four-bit
aliases (`0o18D6`/`0o2`).

### 6. Pipeline deadlock at `0o23603`: E70 had no responder

Pristine images, TR7 from `boot_dubna-25.b6`, `--timer-instr-period=4000`,
`--max-cycles=300000000`.  The freeze reproduces exactly:

```text
L1VL_PHASE dd ok=0 why=cyclelimit cycles=114546294 pc=0o23603 h=1
L1VL_PIPE id_ex(k=0o23603 h=1 op=0o70)
          ex2(k=0o23603 h=0 op=0o44)
          wb (k=0o23603 h=0 op=0o44 ea=0o2042 reg=16 sup=1 fault=0)
L1VL_PIPE2 rreq=0 racc=0 e2hold=1 chold=0
L1VL_BUS   bus_state=0(IDLE) fdone=0 ddone=0
L1VL_STALL idv=1 ex2v=0 wbv=0 ipend=1 irq=0 take=0
```

There is **no MTJ/extracode hazard here**: `wbv=0` and `ex2v=0`, so the
`ex2`/`wb` MTJ payloads are stale register contents.  The only live
instruction is the E70 at `0o23603 h=1` in ID/EX.  `e2hold` is
`ex2_local_hold = ex_mem_hold || ex_ext_hold`; with `rreq=0`, `mrep=0`
and no fault/fatal/halt, `ex_mem_hold=0`.  The hold is `ex_ext_hold`:
the E70 service never reaches a boundary.

`besm6_native_soc_top` tied `xc_vector_i` low, and its only native
completion (`xc_native_done`) answers 032/033.  For E70 the controller
therefore takes `start_service` (`is_known_ext`, not supervisor, not
E20/E21) -> `EX_REQ` -> `req_o=1`, and no block ever asserts `ext_done`.
`ext_boundary_done` stays 0 and `ex_ext_hold` freezes EX1/ID forever, so
nothing retires.

The SIMH reference does **not** request an external service for E70.  In
`docs/traces/os-dubna/trace.jsonl` the same instruction is
`xc pc=0o23603 half=R op=070 ... vector=0o570`, followed by
`pc 0o570`.  Ordinary extracodes E50..E77 (and E20/E21) take the
architectural supervisor vector `0o140 + opcode`.

**Fix** (`sv/rtl/soc/besm6_native_soc_top.sv`):

```diff
-    .xc_vector_i(1'b0),
+    .xc_vector_i(1'b1),
     .xc_native_i(1'b1),
```

`xc_native_i` still wins for 032/033 (`is_native_privileged`), so those
two keep the clean req/done completion path; every other known extracode
now vectors exactly as in SIMH.

### 7. High-register M read hazard (also fixed)

While validating the MTJ path, a separate correctness bug surfaced:
M16..M31 bypass the four-bit forwarding network and `arch_regs` updates
their image only at RETIRE.  A supervisor `MTJ 020(14)` (M16 = M14)
followed by `ITA 020` therefore read the stale M16 (directed scenario 35:
`A=0` before the fix, `A=0o1234` after).

**Fix** (`sv/rtl/cpu/besm6_core_pipe_src_req.svh`,
`besm6_core_pipe_hazard.svh`): `hi_m_stall` holds ID while any EX1, EX2
or WB writer targets the same five-bit M index, and is added to
`stall_if_total`.  This is a real hazard fix (scenario 35) but it is
**not** the `0o23603` deadlock and it does not change the L1 trace below
(cycle-identical with and without it), so the DD path does not exercise
it before the next blocker.

### 8. New L1 result: Consul banner reached, `!!!` still blocked

Pristine images, TR7, `--timer-instr-period=4000`,
`--max-cycles=150000000`:

```text
L1VL_FIRST_CONSOLE cyc=131601873 data=0o212 ch='.'
L1VL_KEY name=K_570 pc=0o570 hits=1
L1VL_KEY name=DISKCMD_74605 pc=0o74605 hits=3
L1VL_KEY name=CONSOLE_5710 pc=0o75710 hits=0
L1VL_PHASE dd ok=0 why=cyclelimit cycles=149853250 pc=0o72173 h=1
             halt=0 trap=0 unsup=0 retired=17433307
L1VL_RESULT status=console first_console=1 first_console_cyc=131601873
            console_chars=86 first_tty=0 tty_chars=0
            dmas=7383 dma_read=3404 dma_write=3979 retired=17433307
```

The deadlock is gone: E70 vectors to `0o570` (`K_570=1`), `DD_ENTRY`
stays small (68), the idle task is reached (`0o72172`), and the first
Consul output arrives at cycle 131,601,873.  The banner bytes use the
BESM-6 KOI-7 console code (bit 7 set); stripping bit 7 and decoding
KOI-7 gives:

```text
ОИЯИ. ОС ДУБНА ОТ 04/04/89 Д1
```

which matches the reference milestone M2.  `DISKCMD_74605` is executed
(3 hits) and the banner is emitted through Consul `033 0174` writes.

The monitor then prints, five times, the KOI-7 text `КЧ БРЗ-0` (a
checksum/self-test diagnostic) and falls into the idle task at
`0o72172`; it never emits the expected `W10..W23` catalog listing or
`!!!`, and never reaches the operator-input poll at `0o75710`
(`CONSOLE_5710=0`).  **Next blocker:** the post-banner DD "БРЗ"
checksum/diagnostic fails before the catalog listing; this is a data /
catalog-read correctness issue, not the extracode deadlock and not the
M16..M31 read hazard.  `!!!` and `CONSOLE_5710 > 0` are therefore still
not reached.

### 9. Tests

* `test_besm6_core_pipe_mmu` (new scenarios 33, 34, 35), `core_pipe_lockstep`,
  `irq_native`, `soc_irq`, `cpu_top_pipe_lockstep`, `core_pipe_isa_sweep`,
  `core_pipe_random`, `native_dispatch`, `native_supervisor_return`.
* Scenario 34 is the directed deadlock regression: a supervisor
  `MTJ 020(14)` followed by E70 must vector to `0o570` and retire.  With
  `+EXT_VECTOR=0` the same program freezes in `EX_REQ` (control).
* Scenario 35 is the high-register read regression: `MTJ 020(14)` then
  `ITA 020` must return `0o1234`.
* Full `python -X utf8 -m unittest discover -s tests`
  (`IVERILOG_BIN` from `C:\tools\b6-toolchain\iverilog-portable\app\bin`):
  **633 tests, 4 pre-existing failures, 10 skipped**; same failures as the
  baseline (`test_besm6_rtl::port_names`,
  `test_besm6_rtl::datapath_contracts`,
  `test_docs_status::test_root_doc_budget_is_frozen` for the unbudgeted
  `docs/os-dubna-dd-source-map.md`, and `test_make_tang60b_sd` 23-vs-13).
  `python -X utf8 tools/docs_status.py --write` regenerated `docs/status.md`
  after this L1 update so `test_status_files_are_current` stays green.

### 10. `КЧ БРЗ-0` after the banner: internal-fault ГРП bit encoding

Branch `opt/catalog`, base `c690832`, worktree
`C:\projects\b6-rtl-ee-opt-catalog`.  No P&R, no commit.

#### What the message is

`КЧ БРЗ-0` is not a catalog read error and not a media error.  It is printed by
the dispatcher's control-interrupt error routine (`besmdisp/macro67.dd1`,
`ERRPRI`; the literal is `T KЧБPЗ: ,ISO,12H'12'KЧ БPЗ-0'12'''`).  It is the
report for a **write-cache (БРЗ) parity error**: `GRP_CHECK` set,
`GRP_RAM_CHECK` clear, and the offending БРЗ line in `GRP` bits 0–2.  SIMH
raises exactly that combination only from `STOP_CACHE_CHECK` in
`mmu_load()`.  This RTL does not model свёртка/parity tags at all
(`besm6_mmu_rp.sv` scope note, `besm6_pipe_mem_if.sv` hardwires the control
bits), so the message could only be a **misdiagnosis of a different internal
fault**.

#### Root cause: internal-fault ГРП bits were one position too high

`besm6_core_pipe_mmu.svh` encoded every internal-fault ГРП field one bit above
the SIMH/`os-dubna-boot-plan` positions (`ГРП 20/14/13/15`, page `5–9`
1-based = bits `4–8` 0-based):

| fault | SIMH `besm6_cpu.c` | old RTL |
|---|---|---|
| `INSN_PROT` | `0o20000` = `0x2000` | `0x4000` |
| `OPRND_PROT` | `0o2000000` = `0x80000`, page bits 4–8 | `0x100000`, page bits 5–9 |
| `ILL_INSN` | `0o10000` = `0x1000` | `0x2000` |
| `INSN_CHECK` (default) | `0o40000` = `0x4000` | `0x8000` |

An operand-protection fault therefore set `GRP_CHECK` (`0x100000`), so the
dispatcher believed the write cache had a parity error, printed `КЧ БРЗ-0`
and abandoned the startup before the `W10..W23` device list.

The underlying fault is the dispatcher's protection self-test at `0o76530`:
`VTM 02000` (БлП=0, БлЗ=0) followed by `XTA 1(M14)` with
`M14 = 0o34000`, `RZ = FFFFFFFF`, i.e. a load from the closed page `0o16`.
SIMH classifies it as `STOP_OPERAND_PROT`, which is the intended event.

**Fix** (`sv/rtl/cpu/besm6_core_pipe_mmu.svh`):

```diff
-2'd1: grp_set = grp_q | 48'h0000_0000_0000_4000; // INSN_PROT
-2'd2: grp_set = (grp_q & ~48'h0000_0000_0000_03E0) |
-                ({43'd0, trap_page_sel} << 5) |
-                48'h0000_0000_0010_0000;         // OPRND_PROT
-2'd3: grp_set = grp_q | 48'h0000_0000_0000_2000; // ILL_INSN
-default: grp_set = grp_q | 48'h0000_0000_0000_8000; // CHECK
+2'd1: grp_set = grp_q | 48'h0000_0000_0000_2000; // INSN_PROT
+2'd2: grp_set = (grp_q & ~48'h0000_0000_0000_01F0) |
+                ({43'd0, trap_page_sel} << 4) |
+                48'h0000_0000_0008_0000;         // OPRND_PROT
+2'd3: grp_set = grp_q | 48'h0000_0000_0000_1000; // ILL_INSN
+default: grp_set = grp_q | 48'h0000_0000_0000_4000; // INSN_CHECK
```

#### Directed regression

* Scenario 36 (`besm6_core_pipe_mmu_tb.sv`): a right-half (`H=1`)
  operand-protection fault with a handler that does `IJ reg=3`.  It must
  land on the next half (`0o2017 L`, marker `M7=0x7777`) and report
  `GRP_OPRND_PROT` bit 19 with the page in bits 4–8.  This pins the SIMH
  `STOP_OPERAND_PROT` "advance PC" rule used by the `0o76530` self-test.
* The existing scenarios 3/4/8/11/12 assertions were corrected from the old
  `1<<14` / `1<<20` / `1<<13` / page `>>5` to `1<<13` / `1<<19` / `1<<12` /
  page `>>4`.
* Harness `L1VL_TRAP` / `L1VL_GRPINT` / `L1VL_RZWR` markers are
  diagnostic-only and do not change RTL behavior.

#### New L1 result (pristine images, TR7, `--timer-instr-period=4000`, 150M)

```text
L1VL_FIRST_CONSOLE cyc=127295526 data=0o212 ch='.'
L1VL_KEY K_500=101810 K_501=32 K_570=1
L1VL_KEY DISKCMD_74605=3 CONSOLE_5710=0
L1VL_PHASE dd ok=0 why=cyclelimit cycles=149853250 pc=0o4206 retired=18813168
L1VL_RESULT status=console first_console=1 console_chars=31 dmas=7420
L1VL_CONSOLE_TEXT " s dubna  4/4/8 d1"
```

The `КЧ БРЗ-0` lines are gone, the banner now appears about 4.3M cycles
earlier, and `DD_ENTRY` fell from 68 to 34.  `!!!` and `CONSOLE_5710 > 0` are
**still not reached**.

**Next blocker.** The `0o76530` protection self-test re-faults 101,810 times
(`K_500`) at the same instruction (`XTA 1(M14)`, `k=0o76530 h=1`,
`ea=0o34001`, page `0o16`, `RZ=FFFFFFFF`, `psw=0o2010`); the dispatcher
handler returns to the faulting half instead of the `0o76531` `VTM 02003`
that would disable protection.  A longer run (400M cycles) then reaches the
dispatcher's exchange timeout path (`macro67.dd1` `EN TIM` / `KO MД`) and
prints `НЕТ ПР.КМД-3` and `НЕТ ПР.КМД-4` (`console_chars=57`) before the cap,
still without the `W10..W23` list.  That is a separate device-completion /
task-context problem, not the ГРП encoding.
