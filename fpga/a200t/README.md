# BESM-6 on Artix-7 XC7A200T (pure FPGA profile)

This directory is the board-facing A200T profile: the complete SoC, a
synthesizable 48-bit block-RAM main memory, and SD-card media storage.  It is
additive: the default 32K configuration and the existing 13/13 hosted `.dub`
configuration are unchanged.

**Scope warning.** There is no Vivado installation here.  Nothing in this
directory has been synthesized, placed, routed, timed or turned into a
bitstream.  The pin assignments in `besm6_a200t_top.xdc` are placeholders.
No utilization, fmax, fit or hardware-boot figure is claimed.

## Files

| File | Purpose |
| --- | --- |
| `besm6_a200t_top.sv` | Board top: reset sync, SoC, BRAM, SD backend, catalog, console FIFO/UART, LEDs. |
| `besm6_a200t.f` | Synthesizable file list (relative to repository root). |
| `besm6_a200t_sim.f` | File list for the memory-backed SD-store smoke test. |
| `besm6_a200t_paging_sim.f` | Full RTL + paged-MMU CSR integration smoke test. |
| `besm6_a200t_top.xdc` | Placeholder pin/clock constraints (33 MHz target). |
| `synth_a200t.tcl` | Vivado batch script, not run here. |
| `README.md` | This document. |

New reusable RTL lives in `sv/rtl/`:

* `besm6_a200t_mem.sv` — parameterized single-port 48-bit block RAM;
* `besm6_sd_spi.sv` — SD SPI mode-0 master, CMD0/CMD8/ACMD41/CMD58/CMD16,
  CMD17 single-block read, CMD24 single-block write;
* `besm6_sd_zone_store.sv` — media word map, 2-way zone cache, write-back;
* `besm6_sd_catalog.sv` — static three-slot E57 volume catalog and explicit
  file-catalog refusal;
* `besm6_mmu_paged.sv` — imported from `master`/`f5a1160` (not duplicated
  here): present/modified/referenced PTEs, page faults, RP/RZ import;
* `besm6_paging_csr.sv` — PTE/RP/RZ and fault-latch CSR window, with the
  fetch/data-copy status OR described below.

The simulation-only `sv/tb/besm6_block_mem_sim.sv` and
`sv/tb/tb_besm6_sd_zone_store.sv` test the store without an SD card.

## Main memory configurations

The top exposes two parameters that must agree:

| Build switch | `MEM_WORDS` | `PHYS_ADDR_W` | Capacity | 48-bit bits |
| --- | --- | --- | --- | --- |
| 32K (default) | `32768` | `15` | 32K x 48 | 1.57 Mb |
| 64K | `65536` | `16` | 64K x 48 | 3.15 Mb |
| 128K | `131072` | `17` | 128K x 48 | 6.29 Mb |

The XC7A200T has 13.1 Mb of block RAM (365 x 36 Kb), so all three fit.  This is
a capacity statement only, not a placed result.  The 128K image is 6.29 Mb,
48% of the available B-SRAM before any other storage.

`besm6_soc_complete_top` now has a `MEM_ADDR_W` parameter (default 15).  Wider
profiles carry the full translated 24-bit bus address to the memory controller,
which truncates to the configured physical width only at the SRAM port.  The
MMU page table itself can produce a 19-bit physical frame; this profile maps
`PHYS_ADDR_W` low bits (15/16/17).  A software page table that maps above the
implemented memory therefore aliases rather than creating new memory.

Build with the default 32K image:

```text
vivado -mode batch -source fpga/a200t/synth_a200t.tcl
```

or select 64K / 128K:

```text
vivado -mode batch -source fpga/a200t/synth_a200t.tcl -tclargs 65536 16
vivado -mode batch -source fpga/a200t/synth_a200t.tcl -tclargs 131072 17
```

Environment variables `BESM6_MEM_WORDS` / `BESM6_PHYS_ADDR_W` are equivalent.
An optional third Tcl argument (or `BESM6_PAGED_MMU`) selects paged MMU `0/1`;
the A200T default is `1` but the CSR still resets direct.
The Tcl rejects mismatched values.  If the installed Vivado does not accept
`-generic` on `synth_design`, change the defaults in `besm6_a200t_top.sv`
instead; do not silently use a different image.

## Clock and reset assumptions

* `clk` is assumed to be **33 MHz** directly (period 30.303 ns).  There is no
  MMCM/PLL in this RTL.  A board with only a 100 MHz oscillator needs a clocking
  primitive and a matching XDC/console-divider change.
* `rst_n_i` is active low and asynchronous at the pin.  The top synchronizes it
  with a two-flop chain before using the SoC's active-high `rst`.
* `flush_i` is a level input used to request a media write-back flush; the
  store finishes its current operation and then flushes all dirty zones.
* `CONSOLE_BAUD_DIV` defaults to 286 (33 MHz / 115200).  Change it together
  with the clock.

## Pin assumptions (all placeholders)

`besm6_a200t_top.xdc` uses the common Nexys A7-200T pin names as a starting
point, but every `PACKAGE_PIN` is marked **PLACEHOLDER**.  Replace them with
the actual board netlist and confirm I/O bank voltage before building.

| Port | Placeholder | Notes |
| --- | --- | --- |
| `clk` | `E3` | Must actually be 33 MHz, or add a clock generator. |
| `rst_n_i` | `C12` | Active-low CPU reset. |
| `flush_i` | `D9` | Any button/switch; high requests flush. |
| `console_tx_o` | `D4` | Hosted `*64`/`*71` character stream, 8N1. |
| `uart_rx_i` | `C4` | Feeds the SoC CSR UART receiver. |
| `uart_tx_o` | `J15` | SoC CSR UART transmitter on a spare/debug pin. |
| `sd_cs_o` | `D2` | SD DAT3 / SPI CS. |
| `sd_clk_o` | `B1` | SD CLK. |
| `sd_mosi_o` | `C1` | SD CMD / SPI MOSI. |
| `sd_miso_i` | `C2` | SD DAT0 / SPI MISO. |
| `sd_cd_i` | `A1` | Card detect, active high by default. |
| `led_o[0]` | `H17` | SoC boot done. |
| `led_o[1]` | `K15` | SD initialisation ready. |
| `led_o[2]` | `J13` | SD/store/boot error. |
| `led_o[3]` | `N14` | Media cache dirty (write-back pending). |

Set `SD_CD_INVERT=1` if the board's card-detect switch is active low.

`console_tx_o` and `uart_tx_o` are intentionally separate: the first is the
hosted character stream, the second is the SoC's memory-mapped UART.  A board
with one USB-UART normally wires `console_tx_o` to it and leaves `uart_tx_o` on
a spare pin.  The character FIFO is 16 bytes deep and drops bytes if the
console is slower than the guest; it is a debug console, not a flow-controlled
terminal.

## SD wiring and card image

Only SPI mode is used: CS = DAT3, CLK = CLK, MOSI = CMD, MISO = DAT0.  The
controller initialises at roughly 200 kHz and moves data at roughly 4 MHz for
a 33 MHz clock (`DIV_INIT=80`, `DIV_DATA=4`).

The media word map is exactly `besm6_media`'s external memory map:

```text
drums 0..23       32768 words each            words 0x000000..0x0BFFFF
disk slot 0..2    294912 words each           words 0x0C0000..0x197FFF
physIo clone      294912 words                words 0x198000..0x1FFFFF
total             1,966,080 words             (3 volume slots)
```

Storage geometry:

```text
zone          = 1024 words = 6144 bytes = 12 sectors
sector drum   = 256 words = 1536 bytes = 3 sectors (subrange of a zone)
word packing  = 6 bytes per word, low byte first, packed continuously
card LBA      = SD_BASE_LBA + zone*12 + sector
SD_BASE_LBA   = 2048 (1 MiB) by default
```

A word can cross a 512-byte sector boundary; the store and the test model use
the same packed-byte layout.  The required card span is about 11.8 MiB.  The
physIo clone is just another zone range on the card; the image must contain the
bootstrap disk copy there.  The RTL does not copy slot 0 to the clone at
runtime.

The built-in catalog has three compile-time slots (`VOL0_*`, `VOL1_*`,
`VOL2_*`).  Slot 0 is present and writable by default and is attached as disk
unit 24.  Read-only slots are selected with `VOLn_WRITABLE=0`; `besm6_media`
then refuses guest writes before they reach the store, so read-only images do
not accumulate write-back data.  The file catalog (E57 `0o77777` FILE_*)
acknowledges "not found"/error 8 rather than inventing files.

The store is a 2-way zone cache with write-back.  A dirty zone is written on
eviction and on `flush_i`.  The E57 ASSIGN image copy alternates two zones, so
the two ways avoid thrashing.  Power loss before a flush can lose dirty media
writes; press/assert `flush_i` or ensure the software flushes before power-off.

## Paging and E70 swap integration

The paged MMU is taken from `master` at `f5a1160` (`besm6_mmu_paged.sv`); this
branch does not duplicate it.  `besm6_soc_complete_top` has a `PAGED_MMU`
parameter (default `0`, legacy `besm6_mmu` pair).  `besm6_a200t_top` sets
`PAGED_MMU=1` and instantiates the paged pair with `PHYS_PAGES` derived from
`PHYS_ADDR_W`:

| `PHYS_ADDR_W` | `PHYS_PAGES` | PPN width | PTE CSR readback |
| --- | --- | --- | --- |
| 15 | 32 | 5 | 16 bits (low PTE_W used) |
| 16 | 64 | 6 | 16 bits |
| 17 | 128 | 7 | 16 bits |

The paging CSR is decoded in the peripheral bridge's existing math window at
`0xFF0800`.  Guest code reaches it through the normal `*77` MMIO path; there
are no extra board pins.  Register map (8-bit window offset):

| Offset | Register | Meaning |
| --- | --- | --- |
| `0x00..0x1F` | `PTE[0..31]` | 16-bit PTE, low `PTE_W` bits used. |
| `0x20..0x27` | `RP[0..7]` | Raw RP group word (four pages/group). |
| `0x28..0x2B` | `RZ[0..3]` | Raw RZ group word (eight page-protect bits). |
| `0x30` | `CONTROL` | bit0 `assignment_blocked` (reset **1**), bit1 `protection_blocked` (reset 0), bit2 clear fault latch. |
| `0x31` | `FAULT_CAUSE` | RO `{valid, cause[2:0]}`. |
| `0x32` | `FAULT_ADDR` | RO virtual address captured with the fault. |

PTE layout for PPN width `p`:
`{present, modified, referenced, supervisor, x, w, r, ppn[p-1:0]}`.
Reset has `assignment_blocked=1` and all PTEs unmapped, so the board boots
direct/identity exactly like the 32K profile.  Software programs PTEs, then
writes `CONTROL[0]=0` to enable paging.

Additional integration points:

* `mmu_bypass_i` is ORed with the CSR `assignment_blocked` bit; the A200T top
  drives `mmu_bypass_i=0` in paged mode so the CSR is authoritative.
* M17 bit 1 (`protection_blocked`) is the CSR control bit, ORed with the
  `mmu_protection_blocked_i` top hook (tied 0 on this board).
* `besm6_mmu_paged` sets referenced on any successful access and modified on a
  write.  The fetch and data MMUs hold independent copies, so the CSR PTE read
  ORs exactly the referenced and modified bits from both copies.  PTE writes
  are mirrored to both copies; a swap handler clears settled status bits by
  writing the PTE back.
* E70 page/sector geometry already matches the store: page = 1024 words = 12
  SD sectors; sector = 256 words = 3 SD sectors.  Dirty write-back is the
  store's normal zone flush; the swap handler reads `modified`, writes the
  page, then clears `modified` through the PTE CSR.
* The paged MMU's `fault_cause_o`/`fault_addr_o` are latched in the CSR and
  also exported as `paging_fault_*` on the complete top; the A200T top uses
  the valid bit on LED[2].  No automatic swap is implemented: the guest OS or
  host handler must perform it.

This is the **mechanism** integration only.  No native OS swap handler, E70
end-to-end swap test, or hardware boot is claimed.

## Boot flow

1. FPGA reset holds the CPU; the internal `besm6_boot_rom` copy engine writes
   the 21 bootstrap words into the 48-bit BRAM through the service bus.
2. The CPU is released at K=1032/H=0 with the overlay off and starts MONSYS.
3. In parallel, the SD SPI controller initialises the card.  Until it is ready,
   media requests wait; a missing/failed card raises the error LED and makes
   media requests fail explicitly rather than returning zero data.
4. After reset, the top issues one media-configuration write that attaches
   catalog slot 0 to disk unit 24.  Later E57 ASSIGN queries use the static
   three-slot catalog.
5. Guest `*70` drum/disk traffic is served by the zone store; dirty zones are
   written back on eviction or when `flush_i` is asserted.

## Static checks performed in this repository

With `. C:\tools\b6-toolchain\env.ps1`:

* Slang `--single-unit` elaboration of `besm6_a200t_top` (0 errors);
* Yosys `read_slang` + `hierarchy -check` on the full A200T top completed; the
  subsequent full `check -assert`/`stat` did not finish within 15 minutes in
  this environment (it stalls in `CHECK`, not in parsing).  Module-level Yosys
  checks for `besm6_paging_csr`, `besm6_a200t_mem`, `besm6_sd_zone_store` and
  `besm6_sd_spi` report 0 structural problems.  None of this is mapped
  synthesis;
* Icarus elaboration of the top for 32K and wrapper elaboration for 64K/128K;
* Icarus smoke simulation `tb_besm6_sd_zone_store` against
  `besm6_block_mem_sim` (packed words, two-way cache, write-back flush,
  disk-slot zone, out-of-range error);
* Icarus `tb_besm6_a200t_paging`: sys_* write/read of PTE/RP/RZ via
  `0xFF0800`, direct mode, paging enable, 32K vpage→ppn remap, data-copy
  modified-bit OR, unmapped-page fault latch;
* the existing complete-SoC test (default 32K legacy MMU) and the repository
  test suite, including the upstream `besm6_mmu_paged` test.

These are elaboration/functional checks only.  They do not test a physical SD
card, electrical timing, pin assignment or a bitstream.

Reproduce the two directed simulations:

```powershell
. C:\tools\b6-toolchain\env.ps1
iverilog -g2012 -s tb_besm6_sd_zone_store -I sv/rtl `
  -o $env:TEMP\store.vvp sv/rtl/besm6_sd_zone_store.sv `
  sv/tb/besm6_block_mem_sim.sv sv/tb/tb_besm6_sd_zone_store.sv
vvp $env:TEMP\store.vvp

python -X utf8 -m unittest tests.test_besm6_a200t tests.test_besm6_mmu_paged `
  tests.test_besm6_soc_complete -v
```

The `python` tests use `IVERILOG_BIN` and skip when Icarus is unavailable.

## Caveats / blockers

* No Vivado: no synthesis report, placement, routing, STA, fmax, utilization or
  bitstream is available or claimed.
* The XDC pins and 33 MHz clock are placeholders; no board definition exists.
* SD SPI is compiled but not tested against a real card.  The zone store is
  tested only against the memory-backed block model.  Card-specific timing,
  CMD58/CCS behaviour and hot-plug are unverified.
* A card image with the packed layout is required.  The repository does not
  ship a raw card image.
* Main-memory sizes above 32K are electrically capacity-feasible but not
  placed/timed; the 128K image uses about half of the A200T B-SRAM.
* The zone cache is behavioral: Yosys currently reports that it replaces the
  byte cache with registers (`Replacing memory \zbyte with list of registers`).
  Functional simulation passes, but the final BRAM/FF mapping and capacity are
  unverified until a real Vivado implementation.  The main BRAM module itself
  has no such warning.
* `besm6_media` still owns its documented simplified media model; this
  profile replaces only its external memory backend, not the emulated device
  controller semantics.
* Paging is opt-in and direct by default.  The fetch/data PTE copies are not a
  single shared table; referenced/modified are ORed on CSR read.  A real swap
  policy (when to evict, which disk zone, clearing status after write-back) is
  guest/host software and is not implemented or end-to-end simulated here.
* The `0xFF0800` math window is repurposed as the paging CSR in `PAGED_MMU=1`;
  it is no longer a free math window in that profile.
* Upstream paging landing is `master` `f5a1160`; this worktree merged it but
  did not merge `master` further after that point.
