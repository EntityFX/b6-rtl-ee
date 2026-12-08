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
stay coherent.  `native_io.irq` is still not exercised by the L1 path
(`irq=0`); the external `0501` interrupt delivery remains untested, not
proven working.  Documented in `besm6_native_soc_top.sv`.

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
2. **MGRP/IRQ delivery.**  The write tap exists, but `native_irq` / the
   `0501` external interrupt return path is still unverified.
3. **Pult CPU path stop.**  With `PULT_SEQUENCER=0`, the CPU pult-9 loop
   loads 32/32 pages but does not reach `STOP 1` at word 5; L1 uses the
   sequencer.
4. **Pult trace fidelity.**  The synthetic 32-page pult trace still differs
   from the golden pult 002/033 sequence, so the SIMH trace comparator stops
   in the pult phase (coverage stays low).

## Testing

```powershell
$env:IVERILOG_BIN = "C:\tools\b6-toolchain\iverilog-portable\app\bin"
python -X utf8 -m pytest tests/test_besm6_os_media.py `
  tests/test_besm6_native_io.py tests/test_besm6_core_pipe_mmu.py `
  tests/test_besm6_pult.py tests/test_besm6_mem_sim128k.py `
  tests/test_besm6_os_boot.py tests/test_besm6_fetch_redirect.py -q
```

Passing: `test_besm6_os_media` (directed raw-bin loader), `test_besm6_native_io`
(6), `test_besm6_core_pipe_mmu` (4; scenario 20 is the `mod 237` -> `AAX` ->
`U1A` poll), `test_besm6_pult`, `test_besm6_mem_sim128k`, `test_besm6_os_boot`,
and `test_besm6_fetch_redirect`.  The opt-in L1 runner reports the `0o351`
poll exit, the `033 4035` OSHM read, and the `0o175` sentinel pass.
