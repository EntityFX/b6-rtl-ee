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

### CPU / native privileged tap

The pipeline core owns the architectural part of `002` (RP/RZ, MGRP/GRP,
RUU, GRP read) and treats supervisor `002`, `033` and `032` as guest-vector
transfers (`xc_req_o` never pulses, `ext_vector_valid_o` does).  The SoC:

1. taps the rising edge of `ext_vector_valid_o` for opcodes `002/033/032`;
2. presents one `cmd_valid` pulse to `besm6_native_io` with the registered
   `xc_opcode/ea/A`, `supervisor=1`, `ext32_en=1`;
3. on the exact vector retirement (`ext_vector_commit_o`, edge-detected)
   replaces the guest-vector branch with the sequential next half-word using
   the existing `boot_load_i/K/H` port.  This is why no pipeline internals were
   touched.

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
address) behind `besm6_bus` + `besm6_mem_controller`.  The pipeline currently
exposes only 15-bit physical addresses, so the upper 2 bits are wired but not
reachable from the core yet.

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

The opt-in pytest runner reports:

```
OSBOOT_L1_REPORT
  pult_pages=32/32
  dd_ok=1 dd_why=halt dd_cycles=1631713 dd_pc=0o216
  trace_events=36 privileged=0
  first_privileged=none
  simh_trace_coverage=0.0
  first_divergence={'op': 'delete', 'goldRange': [0, 347],
                    'gold': ['IO:033:write:drum2', 'IO:033:write:drum1',
                             'REG:002:read:GRP', ...], 'cand': []}
```

The 32 pult page loads are recorded as `033 drum2` events (the documented
sequencer performs the same page reads), so the trace has 36 events
(32 pult + PC/window).  The DD emits **no** privileged `002/033` event.

## First divergence vs SIMH

The golden trace (`docs/traces/os-dubna/trace.jsonl`) after `pc 0o1000` has
its first DD device event at:

* `002 020` (RP0) at `PC 0o25416`, half R;
* `033 34` / MPRP at `0o25473`;
* `033 1` (drum 1) at `0o347`.

Our trace has **no privileged `002/033` event at all**.  The DD executes the
entry at `1000` and `25403`, takes the `VJM 25646(13)` call at `25407`, runs
the memory loop at `25646..25652`, exits through `25653 UJ 1273`, and finally
halts at `PC 0o216` after 1,631,713 cycles / 200,409 retired instructions.
It never executes the golden `002 RP0` at `PC 0o25416`.  The first missing
token from the SIMH comparator is therefore the DD's first `002 020` /
`033` sequence; the first observed stop is the `PC 0o216` path.

The `VJM` return address and the `V1M` loop both work: `I13 = 0o25410` at
`0o25652`, and the right-half `UJ 0(13)` returns to `25410`.  Execution then
reaches the `VJM 103(13)` at `0o25412`, which sets `I13 = 0o25413` and calls
the routine at `0o103`.  That routine **does not return**: it stops at
`0o216` with `STOP 52525` (stop-code field `0o52525`) instead of returning to
`25413`/`25416`.

So the first concrete divergence is the **`0o103` initialization/diagnostic
routine called from `0o25412`**: it takes the STOP path at `0o216`, while the
golden DD returns to `25413` and reaches the first `002 020` at `25416`.
This happens before any `033`/device access, so it is a condition/register
check inside DD, not a native-I/O response.

Concrete blockers, in priority order:

1. **Native 033/032 read completion.** `besm6_native_io` produces the read
   value on `acc_out`, but the pipeline has no A-writeback for a guest-vector
   transfer.  A core native-completion port is required for `002 0237`-style
   reads and for `033 4173/4155` console reads.  Writes and DMA work today.
2. **002 read/write observability beyond 036/037.** `002 020..033`,
   `002 0237` and the ABI `M[021]/M[027]` path are internal to the core.  We
   now mirror 002 writes, but the OS's RP/RZ readback and trap path must be
   compared against the ABI implementation (the first golden event is an RP0
   write, so this is measurable on the next run).
3. **The 128K upper physical address bits.** The pipeline exposes 15-bit
   physical addresses; `MEM_PROFILE=2` instantiates 128K but the DD cannot
   reach pages above 32K until the high MMU paddr bits are passed through.
4. **Pult CPU path stop.** With `PULT_SEQUENCER=0`, the CPU pult-9 loop loads
   32/32 pages but does not reach `STOP 1` at word 5; it runs into the low
   memory/vector area.  The harness therefore uses the documented sequencer
   for the first L1 run.  This is a separate pult/core divergence to fix.
5. **0501 / MGRP.** The IRQ/vector interface and `0501` mapping are wired,
   and 002 036/037 are mirrored into `native_io`; the external-vector edge on
   the ABI side is still marked deferred in `docs/native-mmu-integration.md`.

## Testing

```powershell
$env:IVERILOG_BIN = "C:\tools\b6-toolchain\iverilog-portable\app\bin"
python -X utf8 -m unittest tests.test_besm6_native_io tests.test_besm6_pult `
  tests.test_besm6_core_pipe_mmu tests.test_besm6_cpu_top_pipe_lockstep -v
python -X utf8 -m pytest tests/test_besm6_mem_sim128k.py -q
python -X utf8 -m pytest tests/test_besm6_os_boot.py -q
```

`tests/test_besm6_native_io` (6), `test_besm6_pult` (8),
`test_besm6_core_pipe_mmu` (4), `test_besm6_cpu_top_pipe_lockstep` (4) and
`test_besm6_mem_sim128k` (5) pass.  The opt-in L1 runner reports
`pult_pages=32/32`, `first_privileged=none`, and a SIMH comparator first
divergence at the DD's first missing `002/033` sequence.
