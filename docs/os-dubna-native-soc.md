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

## First-run result (L1)

Run `DD_MAX=2000000` on `804b3a6`:

```
OSBOOT_PHASE clear ok=1 why=halt cycles=14321 pc=0o4
OSBOOT_PHASE pult ok=1 why=sequencer cycles=132096 pc=0o0
OSBOOT_PULT_PAGES ok=32/32
OSBOOT_PATCH m2257=0xffffffffffff
OSBOOT_PHASE dd ok=1 why=halt cycles=1631713 pc=0o216 retired=200409
```

What works:

* supervisor physical fetch of pult words 1..7 and the clear-page loop
  (`XTA 0`/`VTM 1777`/`ATX`/`UTM`/`V1M`);
* pult page load of 32 DD banks from drum 25 (32/32, word-by-word compare);
* start at `1000`, entry stub `VTM 25403 / UJ`, jump to `25403`;
* the checksum patch at `2257`;
* native `033` drum DMA and the media/bus/memory path (used by the pult
  sequencer and by the DD when it reaches a device).

The current opt-in run (3,000,000 DD cycles) reports:

```
OSBOOT_L1_REPORT
  pult_pages=32/32
  dd_ok=0 dd_why=timeout dd_cycles=3000000 dd_pc=0o351
  trace_events=46 privileged=32
  first_privileged=io 033 write drum2 pc=0o2
  first_divergence={'goldRange': [1, 347],
                    'gold': ['IO:033:write:drum1',
                             'REG:002:read:GRP', ...], 'cand': []}
```

The DD now passes the old `0o103` STOP path and reaches the real native
command.  The native 033 write at `0o347 R` completes and execution continues
at `0o350 L`; the first 033 read is:

```
OSBOOT_FIRST_033_READ cyc=2053459 ea=0o4035 op=0o33 target=ERROR_OSHM
```

The core then executes the `0o351` GRP poll loop and times out there.  The
SIMH trace shows the same loop:

```
00351 L: 00 002 0237 mod 237          GRP = 0010 0000 0000 1000
00351 R: 01 011 0702 aax 702(1)      ACC = 0000 ...
00352 L: 14 27 00355 u1a 355(14)
00353 L: 05 37 00000 vlm (5)
...
      GRP = 0410 0000 0000 1000      # drum2-free transition
00352 L: ...                          U1A taken -> 00355
00355 L: 00 033 4035 ext 4035
```

Our RTL reaches the same `0o355` 033 read once, then re-enters the `0o351`
poll.  The remaining difference is the **GRP device-readiness/timer bit
transition**, not the native completion path: SIMH's GRP is
`0x0000008000000200` initially and gains bit 44 (`0x0000100000000000`) when
the drum operation frees, while our `native_io` GRP reset value is
`0x0000300018000000` (drum/channel free bits set at reset).  The loop's
floating `AAX` test therefore does not see the expected edge.  This is a
device-model/readiness blocker.

Trace-only caveat: the 32 pult page loads are still emitted as synthetic
`033 drum2` events, while the golden pult sequence contains drum1/GRP/PRP
events.  The SIMH comparator therefore stops in the pult phase.  The DD
native events are now captured in the ODT/1 stream when the native command
issues at a sampled edge; the instruction-level ring is authoritative for
the `0o347`/`0o350`/`0o351` window.

Concrete blockers, in priority order:

1. **GRP/device readiness for the `0o351` poll.** Match SIMH's drum-free /
   timer bit transitions (or implement the missing drum completion edge) so
   the loop exits consistently and reaches the console.
2. **002/MGRP/IRQ observability.** The OS still has `irq=0`; the core's
   MGRP and external interrupt path need the same ABI completion/observability
   treatment as 033/032.
3. **Pult CPU path stop.** With `PULT_SEQUENCER=0`, the CPU pult-9 loop loads
   32/32 pages but does not reach `STOP 1` at word 5.  The harness uses the
   documented sequencer for L1.
4. **Pult trace fidelity.** The synthetic 32-page pult trace should be
   replaced by the actual pult-9 002/033 sequence if full golden comparison is
   required.

## Testing

```powershell
$env:IVERILOG_BIN = "C:\tools\b6-toolchain\iverilog-portable\app\bin"
python -X utf8 -m unittest tests.test_besm6_native_io tests.test_besm6_pult `
  tests.test_besm6_core_pipe_mmu tests.test_besm6_cpu_top_pipe_lockstep -v
python -X utf8 -m pytest tests/test_besm6_mem_sim128k.py -q
python -X utf8 -m pytest tests/test_besm6_os_boot.py -q
```

`tests/test_besm6_native_io`, `test_besm6_pult`,
`test_besm6_core_pipe_mmu` (scenarios 15-19 now cover 033 write/read, 032,
and 17-bit page 64/127), `test_besm6_cpu_top_pipe_lockstep` and
`test_besm6_mem_sim128k` pass.  The opt-in L1 runner reports
`pult_pages=32/32`, the real DD 033 write/read events, and times out in the
`0o351` GRP/device-readiness poll after the first `033 4035` read.
