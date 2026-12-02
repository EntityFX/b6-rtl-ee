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
| `besm6_a200t_top.xdc` | Placeholder pin/clock constraints (33 MHz target). |
| `synth_a200t.tcl` | Vivado batch script, not run here. |
| `README.md` | This document. |

New reusable RTL lives in `sv/rtl/`:

* `besm6_a200t_mem.sv` — parameterized single-port 48-bit block RAM;
* `besm6_sd_spi.sv` — SD SPI mode-0 master, CMD0/CMD8/ACMD41/CMD58/CMD16,
  CMD17 single-block read, CMD24 single-block write;
* `besm6_sd_zone_store.sv` — media word map, 2-way zone cache, write-back;
* `besm6_sd_catalog.sv` — static three-slot E57 volume catalog and explicit
  file-catalog refusal.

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

* Slang elaboration/check of `besm6_a200t_top` and the new blocks;
* Yosys `read_verilog -sv` + `hierarchy`/`check` on the A200T top;
* Icarus elaboration of the top;
* Icarus smoke simulation `tb_besm6_sd_zone_store` against
  `besm6_block_mem_sim` (packed words, two-way cache, write-back flush,
  disk-slot zone, out-of-range error);
* the existing complete-SoC test (default 32K port) and the repository test
  suite.

These are elaboration/functional checks only.  They do not test a physical SD
card, electrical timing, pin assignment or a bitstream.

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
* `besm6_media` still owns its documented simplified media model; this
  profile replaces only its external memory backend, not the emulated device
  controller semantics.
