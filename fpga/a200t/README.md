# BESM-6 on Artix-7 XC7A200T (pure FPGA profile)

This directory is the board-facing A200T profile for the BESM-6 SoC.  It reuses
the shared Tang/SoC layer landed on `master` at `e840e9b`:

* `besm6_mem_bsram` for 32K/64K/128K x 48 block RAM;
* `besm6_sd_spi` and `besm6_media_sd_store` for the SD card media backend;
* the parameterised `besm6_soc_complete_top` (`MEM_WORDS`, `PHYS_ADDR_W`,
  `PAGED_MMU`, paging bundle);
* `besm6_mmu` / `besm6_mmu_paged`, `besm6_mem_controller` and the rest of the
  complete SoC.

The A200T-specific files are the board wrapper, the static E57 catalog and the
constraints/build flow listed below.  No Vivado, placement, routing, STA, fmax,
utilization or bitstream result is available or claimed here.

## Files

| File | Purpose |
| --- | --- |
| `besm6_a200t_top.sv` | Board top: reset sync, shared SoC, BSRAM, SD store, catalog, console FIFO/UART, LEDs, paging bundle. |
| `besm6_a200t.f` | Synthesizable A200T file list (shared RTL + board top). |
| `besm6_a200t_paging_sim.f` | Full RTL + paged-MMU integration smoke test. |
| `besm6_a200t_top.xdc` | Placeholder pin/clock constraints (33 MHz target). |
| `synth_a200t.tcl` | Vivado batch script, not run here. |
| `README.md` | This document. |

A200T-specific reusable RTL is only `sv/rtl/storage/besm6_sd_catalog.sv` (static
three-slot E57 volume catalog and explicit file-catalog refusal).  The old
A200T copies of the memory, SD SPI, zone store and paging CSR are removed;
those functions now come from the shared layer.

## Main memory configurations

`MEM_WORDS` and `PHYS_ADDR_W` must agree:

| Build switch | `MEM_WORDS` | `PHYS_ADDR_W` | Capacity | 48-bit bits |
| --- | --- | --- | --- | --- |
| 32K (default) | `32768` | `15` | 32K x 48 | 1.57 Mb |
| 64K | `65536` | `16` | 64K x 48 | 3.15 Mb |
| 128K | `131072` | `17` | 128K x 48 | 6.29 Mb |

The XC7A200T has 13.1 Mb of block RAM (365 x 36 Kb), so all three fit.  This is
a capacity statement, not a placed result; 128K uses about half of the B-SRAM
before any other storage.  `besm6_mem_bsram` is the selected backend.

`PAGED_MMU` defaults to **0** (the historical direct/identity MMU pair) and is
opt-in.  Set `PAGED_MMU=1` for the shared paged pair and its PTE/RP/RZ bundle.

Build with the default 32K image:

```text
vivado -mode batch -source fpga/a200t/synth_a200t.tcl
```

or select 64K / 128K and optionally paging:

```text
vivado -mode batch -source fpga/a200t/synth_a200t.tcl -tclargs 65536 16
vivado -mode batch -source fpga/a200t/synth_a200t.tcl -tclargs 131072 17
vivado -mode batch -source fpga/a200t/synth_a200t.tcl -tclargs 32768 15 1
```

Environment variables `BESM6_MEM_WORDS`, `BESM6_PHYS_ADDR_W` and
`BESM6_PAGED_MMU` are equivalent.  The Tcl rejects mismatched values.  If the
installed Vivado does not accept `-generic` on `synth_design`, change the
defaults in `besm6_a200t_top.sv` instead; do not silently use a different image.

## Clock and reset assumptions

* `clk` is assumed to be **33 MHz** directly (period 30.303 ns).  There is no
  MMCM/PLL in this RTL.  A board with only a 100 MHz oscillator needs a clocking
  primitive and a matching XDC/divider change.
* `rst_n_i` is active low and asynchronous at the pin.  The top synchronizes it
  with a two-flop chain before using the shared SoC's active-high `rst`.
* `flush_i` requests a media write-back flush; the shared store finishes its
  current operation and flushes dirty sectors.
* `CONSOLE_BAUD_DIV` defaults to 286 (33 MHz / 115200).  The top also writes the
  shared SoC UART divider (`0xFF0B00`) once at startup from `CLK_HZ/UART_BAUD`.

## Pin assumptions (all placeholders)

`besm6_a200t_top.xdc` uses common Nexys A7-200T pin names as a starting point,
but every `PACKAGE_PIN` is marked **PLACEHOLDER**.  Replace them with the actual
board netlist and confirm I/O bank voltage before building.

| Port | Placeholder | Notes |
| --- | --- | --- |
| `clk` | `E3` | Must actually be 33 MHz, or add a clock generator. |
| `rst_n_i` | `C12` | Active-low CPU reset. |
| `flush_i` | `D9` | Any button/switch; high requests flush. |
| `console_tx_o` | `D4` | Hosted `*64`/`*71` character stream, 8N1. |
| `uart_rx_i` | `C4` | Feeds the SoC CSR UART receiver. |
| `uart_tx_o` | `J15` | SoC CSR UART transmitter on a spare/debug pin. |
| `sd_cs_n_o` | `D2` | SD DAT3 / SPI CS (active low). |
| `sd_sclk_o` | `B1` | SD CLK. |
| `sd_mosi_o` | `C1` | SD CMD / SPI MOSI. |
| `sd_miso_i` | `C2` | SD DAT0 / SPI MISO. |
| `sd_cd_i` | `A1` | Card detect, active high by default. |
| `led_o[0]` | `H17` | SoC boot done. |
| `led_o[1]` | `K15` | SD initialisation ready (and card present). |
| `led_o[2]` | `J13` | SD/boot/page-fault error. |
| `led_o[3]` | `N14` | SD media store busy. |

Set `SD_CD_INVERT=1` if the board's card-detect switch is active low.

`console_tx_o` and `uart_tx_o` are intentionally separate: the first is the
hosted character stream, the second is the SoC's memory-mapped UART.  A board
with one USB-UART normally wires `console_tx_o` to it and leaves `uart_tx_o` on
a spare pin.  The character FIFO is 16 bytes deep and drops bytes if the console
is slower than the guest; it is a debug console, not a flow-controlled terminal.

The paged-MMU bundle (`paging_enable_i`, `mmu_bypass_i`, `assignment_blocked_i`,
`protection_blocked_i`, PTE/RP/RZ write/read ports and `mmu_page_fault_*`) is
exposed at the board top for a future host/debug header.  The placeholder XDC
deliberately does not assign those pins; they must be allocated (or tied) before
a real implementation.  Defaults are direct mode (`paging_enable_i=0`,
`mmu_bypass_i=1`).

## SD wiring and card image

Only SPI mode is used: CS = DAT3, CLK = CLK, MOSI = CMD, MISO = DAT0.  The
shared `besm6_sd_spi` initialises at roughly 400 kHz and moves data at roughly
8 MHz for a 33 MHz clock (`DIV_INIT_HALF=41`, `DIV_FAST_HALF=2`).

The media word map is exactly `besm6_media`'s external memory map:

```text
drums 0..23       32768 words each            words 0x000000..0x0BFFFF
disk slot 0..2    294912 words each           words 0x0C0000..0x197FFF
physIo clone      294912 words                words 0x198000..0x1FFFFF
total             1,966,080 words             (3 volume slots)
```

Storage geometry (shared `besm6_media_sd_store`):

```text
page          = 1024 words = 6144 bytes = 12 SD sectors
E70 sector    =  256 words = 1536 bytes = 3 SD sectors
word packing  = 6 bytes per word, low byte first, packed continuously
card sector   = page*12 + sector, page 0 at card sector 0 (LBA 0)
```

A word can cross a 512-byte sector boundary; the shared store packs/unpacks the
bytes exactly.  The required card span is about 11.8 MiB starting at LBA 0.  The
physIo clone is another page range on the card; the image must contain the
bootstrap disk copy there.  The RTL does not copy slot 0 to the clone at runtime.
The shared store has one 12-sector page cache and writes back dirty sectors on
a page change or `flush_i`.

The A200T catalog has three compile-time slots (`VOL0_*`, `VOL1_*`, `VOL2_*`).
Slot 0 is present and writable by default and is attached as disk unit 24.
Read-only slots are selected with `VOLn_WRITABLE=0`; `besm6_media` refuses guest
writes before they reach the store.  The file catalog (E57 `0o77777` FILE_*)
acknowledges "not found"/error 8 rather than inventing files.

## Paging and E70 swap integration

Paging reuses the shared `besm6_soc_complete_top` parameters and ports:

| `PHYS_ADDR_W` | physical pages | PPN width |
| --- | --- | --- |
| 15 | 32 | 5 |
| 16 | 64 | 6 |
| 17 | 128 | 7 |

* `PAGED_MMU=1` selects the shared `besm6_mmu_paged` pair.
* `paging_enable_i` and `mmu_bypass_i` gate the shared assignment-blocked logic;
  the default board mode is direct/identity.
* `assignment_blocked_i` and `protection_blocked_i` are the M17 compatibility
  bits.
* `pte_*`, `rp_*` and `rz_*` are the shared PTE/RP/RZ write/read bundle.
* The shared top OR-merges the fetch-copy referenced bit and data-copy modified
  bit on `pte_rdata_o`; writes go to both copies.  A swap handler clears settled
  status bits by writing the PTE back.
* `mmu_page_fault_o`, `mmu_page_fault_cause_o` and `mmu_page_fault_addr_o` are
  the sticky fault latch; the A200T top uses the valid bit on LED[2].

E70 page/sector geometry already matches the shared store: page = 12 sectors,
sector = 3 sectors.  Dirty write-back is the store's normal page flush; the swap
handler reads `modified`, writes the page, then clears `modified` through the
PTE bundle.  This is mechanism integration only: no native OS swap handler,
E70 end-to-end swap test or hardware boot is claimed.

## Boot flow

1. FPGA reset holds the CPU; the internal `besm6_boot_rom` copy engine writes
   the bootstrap words into the shared BSRAM through the service bus.
2. The CPU is released at K=1032/H=0 with the overlay off and starts MONSYS.
3. In parallel, the shared SD store initialises the card after a short
   power-on delay.  A missing/failed card raises the error LED and media
   requests fail explicitly rather than returning zero data.
4. The top issues one media-configuration write that attaches catalog slot 0 to
   disk unit 24.  Later E57 ASSIGN queries use the static three-slot catalog.
5. Guest `*70` drum/disk traffic is served by the shared SD store; dirty pages
   are written back on page change or when `flush_i` is asserted.

## Static checks performed in this repository

With `. C:\tools\b6-toolchain\env.ps1`:

* Slang `--single-unit` elaboration of `besm6_a200t_top` (0 errors);
* Yosys module-level check for `besm6_mem_bsram` (0 structural problems); the
  shared SD-store `check` did not finish in the 3-minute local budget, so no
  complete-store Yosys result is claimed.  The full flattened A200T
  `check`/`stat` is likewise slow here and not claimed as complete;
* Icarus elaboration of the A200T top and of 64K/128K parameter wrappers;
* Icarus `tb_besm6_a200t_paging`: shared PTE read-back, direct mode, 32K
  vpage→ppn remap, data-copy modified-bit OR, unmapped-page fault latch;
* the existing complete-SoC, paged-MMU and repository test suites.

These are elaboration/functional checks only.  They do not test a physical SD
card, electrical timing, pin assignment or a bitstream.

Reproduce the directed paging simulation:

```powershell
. C:\tools\b6-toolchain\env.ps1
iverilog -g2012 -s tb_besm6_a200t_paging -I sv/rtl `
  -o $env:TEMP\a200t_paging.vvp `
  -f fpga/a200t/besm6_a200t_paging_sim.f
vvp $env:TEMP\a200t_paging.vvp

python -X utf8 -m unittest tests.test_besm6_a200t tests.test_besm6_mmu_paged `
  tests.test_besm6_soc_complete -v
```

The `python` tests use `IVERILOG_BIN` and skip when Icarus is unavailable.

## Caveats / blockers

* No Vivado: no synthesis report, placement, routing, STA, fmax, utilization or
  bitstream is available or claimed.
* The XDC pins and 33 MHz clock are placeholders; no board definition exists.
  The paged-MMU CSR bundle is deliberately left for a future header and must be
  constrained before a real implementation.
* SD SPI is compiled but not tested against a real card.  Card-specific timing,
  CMD58/CCS behaviour and hot-plug are unverified.
* A card image with the packed 6-byte layout is required.  The repository does
  not ship a raw card image.
* Main-memory sizes above 32K are electrically capacity-feasible but not
  placed/timed; the 128K image uses about half of the A200T B-SRAM.  For
  **Gowin GW5A**, `synth_gowin` now maps the shared `besm6_mem_bsram` to
  BSRAM (32K = 96 SP, 64K = 192, 128K = 384; regression
  `tests/test_besm6_bsram_gowin.py`).  A200T/Vivado inference is still
  unverified; the `ram_style="block"` hint remains for Vivado.
* The shared SD store is a single 12-sector page cache with sector write-back;
  its page cache is also behavioral in this tree and its final BRAM/FF mapping
  is unverified.
* `besm6_media` still owns its documented simplified media model; this profile
  replaces only its external memory backend, not the emulated device-controller
  semantics.
* Paging is opt-in and direct by default.  The fetch/data PTE copies are not a
  single shared table; referenced/modified are ORed on PTE read.  A real swap
  policy (when to evict, which disk page, clearing status after write-back) is
  guest/host software and is not implemented or end-to-end simulated here.
* This worktree merged `master` up to `e840e9b` (shared Tang layer) and does not
  claim further merges.
