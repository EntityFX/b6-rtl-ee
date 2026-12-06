# BESM-6 on Sipeed Tang Mega 138K Dock

Board: **Sipeed Tang Mega 138K Dock**, Gowin **GW5AST-LV138PG484A** (22 nm).
Target resources: 138 240 LUT4 / 138 240 FF, 6 120 Kb B-SRAM (340 blocks),
298 DSP 18x18, 1 GB DDR3 on the SOM, a hard **RISC-V AE350** core, and a
1-bit SDIO/MMC or SPI SD slot.  The 60K and 138K Dock share the same dockboard:
**HDMI/DVI TX/RX**, USB3 CH569 (device), USB-JTAG/UART, SD, PMOD, 3 user keys.
There is **no PS/2 and no USB host**; the HDMI/DVI TMDS pins and keyboard
options are listed in [`../tang60k/README.md`](../tang60k/README.md) §1.1.
The optional 640×480 TMDS wrapper and Dock pin constraint file are shared
with the 60K profile; see [`../../docs/hdmi-tx.md`](../../docs/hdmi-tx.md).
The text video/UI and keyboard inputs are integrated here too: the 138K top
defaults to full three-page video history (`VIDEO_COMPACT=0`), takes the 50 MHz
V22 oscillator through `besm6_tang_clock`, and uses the active-low AA13 reset
key.  See [`../../docs/tang-video-ui.md`](../../docs/tang-video-ui.md).

This directory adds the board profile **without changing the default 32K
direct/identity behavior** of the BESM-6 SoC.  It is primarily a
source/elaboration deliverable: Gowin EDA is not installed in this
environment, so there is no full-design fit, board-level fmax, timing closure,
DDR3 calibration or board bitstream.  OSS nextpnr gives a pipeline-core OOC
fit and `gowin_pack` a tiny-design bitstream; see §8.

## 1. PS/PL split

### PL (implemented here)

`besm6_tang138k_top` contains the complete BESM-6 SoC on the FPGA fabric:

- `besm6_soc_complete_top`: CPU, MMU pair, bus, boot ROM/copy, IRQ,
  supervisor, hosted math/print/media services, UART and timer;
- one of the three physical memory backends;
- the pure-RTL SD SPI block device and the 6144-byte media page cache
  (canonical 1024×48 single-write-port BSRAM: **3 SPX9** in `synth_gowin`);
- a startup CSR writer that programs the real UART baud divider;
- reset synchroniser and LED/debug observability.

### PS-like hard core (optional, not instantiated)

The GW5AST hard **RISC-V AE350** can own SD/FAT and swap policy the way a PS
owns storage.  That path is deliberately **not** instantiated in this PL-only
build.  The SD SPI backend below keeps the design self-contained and makes the
media service simulatable.  A future AE350 variant can share the same raw
sector contract (512-byte block read/write) and take over the E70 swap policy.

## 2. Memory profiles

`besm6_soc_complete_top` is parametrized by `MEM_WORDS` and `PHYS_ADDR_W`.
The CPU virtual address remains 15 bits; the MMU page map composes the wider
physical address.  The Tang top selects:

| `MEM_PROFILE` | Words | Size | `PHYS_ADDR_W` | Backend |
|---|---:|---:|---:|---|
| `0` | 32 768 | 1.5 Mb | 15 | on-chip B-SRAM (`besm6_mem_bsram`) |
| `1` | 65 536 | 3.0 Mb | 16 | on-chip B-SRAM (`besm6_mem_bsram`) |
| `2` | 131 072 | 6.29 Mb | 17 | off-chip: external SRAM default, DDR3 seam optional |

- Gowin BSRAM mapping (`synth_gowin -family gw5a`; a canonical 48-bit RAM
  maps to 3 SPX9 per 1024 words): **32K = 96 SP blocks, 64K = 192,
  128K = 384**.  The GW5AST-138 has 340 blocks, so 128K does not fit.  These
  are mapping measurements, not placement/fit.
- 32K and 64K fit the 6.12 Mb B-SRAM budget with room for the rest of the
  design (32K: 96/340 ≈ 28 %; 64K: 192/340 ≈ 56 %).
- **128K x 48 = 6.29 Mb does not fit the 6.12 Mb B-SRAM** (and 384 > 340
  blocks).  The top never selects an inferred 131072 x 48 on-chip array.
  `MEM_PROFILE=2` uses `besm6_mem_extsram` (fully RTL, external 1M x 48-class
  SRAM daughterboard) when `MEM_128K_BACKEND=1`, or the DDR3 seam when
  `MEM_128K_BACKEND=0`.
- The DDR3 seam (`besm6_mem_ddr3` + `besm6_gowin_ddr3_word_bridge`) exposes
  the SOM DDR3 pins and a 48-bit word port.  The checked-in bridge is an
  **explicit non-functional placeholder**: it never asserts ready and reports
  an error.  A real build must generate the Gowin DDR3 Memory Controller IP
  and implement the word <-> AXI/native burst adapter there.  It is not
  acceptable to replace it with an inferred on-chip array.
- 32K/64K use one-cycle registered B-SRAM reads; the 128K external-SRAM
  adapter uses a one-cycle asynchronous access at 33 MHz.

The memory controller (`besm6_mem_controller #(.ADDR_W(...))`), the MMU
(`besm6_mmu #(.PADDR_W(...))` / `besm6_mmu_paged`) and the SRAM adapter all
carry the selected physical width.  The bus address is zero-extended to 24
bits, so 15/16/17-bit physical addresses remain word addresses.

**Drums are not main memory.**  They occupy the first `24 × 32768` words of
the media map and are routed by `besm6_media_router`.  The default Tang
configuration (`DRUM_ON_SD=1`) puts drums on the SD store, which makes a
complete media set buildable without DDR3.  Setting `DRUM_ON_SD=0` selects
`besm6_drum_store` instead: one 32K-word drum bank can be mapped to BSRAM next
to 32K main on the 138K (`DRUM_BSRAM_BANKS=1`, prototype only), and the same
word interface is reserved for a future DDR3 controller.  Disks/tapes
(`≥0xC0000`) always stay on SD.

The shared top defaults to **`PIPE_CORE=1`** (pipeline core, CPI 2.9194);
`PIPE_CORE=0` restores the golden core (CPI 4.190).  Boot smoke and paging
pass with both.  `besm6_cpu_top_pipe` still ties off `xc_return_k/h`, `ea` and
`xc_privileged` (M4b2), so hosted `.dub` through the SoC top is not yet
claimed; the 13/13 pipeline `.dub` result is on `besm6_machine`.

## 3. Paging and swap integration

The Tang top instantiates the merged `besm6_mmu_paged` pair
(`PAGED_MMU=1`).  `besm6_soc_complete_top` keeps `PAGED_MMU=0` as its default
so the original 13/13 direct path is unchanged; the Tang profile opts in.

- `paging_enable_i=0` **or** `mmu_bypass_i=1` selects the paged MMU's
  `assignment_blocked` compatibility mode: direct physical addressing, no PTE
  lookup, no faults.  This is the board default.
- Software first initializes PTEs/RZ, then sets `paging_enable_i=1` and
  `mmu_bypass_i=0`.  M17 bit 1 is exposed as `protection_blocked_i`.
- PTE CSR: 16-bit data, 5-bit index.  The PTE layout is
  `{present, modified, referenced, supervisor, x, w, r, ppn[PPN_W-1:0]}`.
  The SoC exposes the decoded PTE/RP/RZ write strobes directly: PTE
  `pte_we_i`/`pte_index_i[4:0]`/`pte_wdata_i[15:0]`, RP
  `rp_we_i`/`rp_group_i[2:0]`/`rp_wdata_i[47:0]`, RZ
  `rz_we_i`/`rz_group_i[1:0]`/`rz_wdata_i[47:0]`.  A host/AE350 can decode its
  own MMIO window onto these pins.  The legacy 13-bit `mmu_csr_*` window is
  only used by the `PAGED_MMU=0` direct-MMU path.
- RP0..RP7 and RZ0..RZ3 import ports are exposed.  RP writes only the PPN;
  RZ bit `n` protects virtual page `8g+n` for operand accesses.
- Two paged MMU copies share the broadcast PTE/RP/RZ write port.  PTE reads
  are OR-combined, so the fetch copy's `referenced` bit and the data copy's
  `modified` bit are both visible; software never observes half the status.
- `mmu_page_fault_o` is a sticky latch (cleared by `clear_i`) with
  `mmu_page_fault_cause_o[2:0]` and `mmu_page_fault_addr_o[14:0]` for a swap
  handler.  Causes: 0 none, 1 not-present, 2 protection, 3 supervisor,
  4 ROM write, 5 bad access.
- The page/swap format is 1024 words/page = 6144 B = **12 SD sectors**;
  an E70 sector is 256 words = 1536 B = **3 SD sectors**.  Dirty write-back is
  a policy decision made by the OS/AE350; the SD store only performs raw
  page/sector movement and a dirty-sector write-back on cache eviction.

The reserved hook ports are board-level, so the paging branch can be integrated
without changing the CST again.  See `docs/paging-swap.md` for the model.

## 4. SD/media backend

`besm6_media` already externalizes storage through its 21-bit word port.  The
Tang top splits that port with `besm6_media_router`:

- **drums, `0x00000–0xBFFFF`** (24 controllers × 32768 words) are routed
  either to the SD store (`DRUM_ON_SD=1`, the default buildable full-media
  configuration; drums use the same 6-byte/word image and page cache as
  disks/tapes) or to `besm6_drum_store` (`DRUM_ON_SD=0`: BSRAM fallback or a
  future DDR3 controller).  The SD path costs a 12-sector page change on a
  drum page miss, so latency and card wear are prototype-level, not
  historical drum timing.
- **disks and tapes, `≥0xC0000`** go to the SD-backed dense store:
  `besm6_sd_spi` (SPI-mode SD/MMC block device; CMD0, CMD8, CMD55/ACMD41,
  CMD58, CMD16, CMD17, CMD24; 400 kHz init then the fast divider) and
  `besm6_media_sd_store` (6 bytes per BESM word, 1024-word page cache,
  12 sectors per page, dirty write-back on page change).

Image format: word `w` occupies bytes `6*w .. 6*w+5`; a page is
`1024` words / `6144` bytes / `12` sectors.  No FAT layer is required for raw
media; the AE350 alternative may add FAT on top of the same block device.

**SD menu option:** the shared top has `SD_MENU` (default 0 = the path above).
Set `SD_MENU=1` (and `MEDIA_SD_BASE_SECTOR=24576` for the FAT layout) to
replace the single store with `besm6_tang_sd_menu`: SD init -> FAT scan -> UART
menu -> selected `.JOB` into drum 1 -> flush -> handover -> hosted SoC release.
The SoC is held in reset and the UART is owned by the menu until handover.  No
pin/CST change is needed; the menu reuses the existing SD SPI pins and UART.
This mode assumes `DRUM_ON_SD=1`.  It is verified in simulation/elaboration
(`tests/test_besm6_tang_sd_menu.py`, `run_checks.ps1`), not on a real card or
in a fit.  The 60K wrapper enables it by default; the 138K
`check_wrappers.sv` profiles keep the legacy default.

Simulation cannot access a real card.  Compile the top with
`-DBESM6_SIM` to replace the SD store with `sv/tb/besm6_media_stub.sv`
(a small word memory that reports init done immediately).

### SD wiring (SPI mode)

| Top port | SD card pin | Notes |
|---|---|---|
| `sd_sclk_o` | CLK | SPI clock |
| `sd_mosi_o` | CMD / DI | host -> card |
| `sd_miso_i` | DAT0 / DO | card -> host |
| `sd_cs_n_o` | DAT3 / CS | active low |
| `sd_cd_n_i` | card detect | active low, board option |
| `sd_wp_i` | write protect | active high, board option |

The native 1-bit SDIO/MMC mode is not implemented; use the SPI header.

## 5. Clock, reset and startup

- The Dock oscillator on V22 is **50 MHz**, not 33 MHz.  `besm6_tang_clock`
  generates two independent stub clocks: `clk_pix = 50/2 = 25 MHz` (VGA pixel
  clock, never lowered) and `clk_soc = 50/SOC_CLK_DIV` (SoC/UART/SD/RTC/timer).
  The profiles are 25/16.67/12.5/10/8.33 MHz for `SOC_CLK_DIV=2/3/4/5/6`; see
  [`docs/tang138k-clocking.md`](../../docs/tang138k-clocking.md).  The
  recommended first bitstream is `SOC_CLK_DIV=6` (8.33 MHz SoC, 25 MHz pixel)
  via `besm6_tang138k_full_8m33_top`; the full-machine pre-route estimate is
  9.09 MHz, so this is a starting point, not a timing-closure claim.
- The intermediate **16.667 MHz** profile (`SOC_CLK_DIV=3`, 50/3 = 60 ns) needs
  no vendor PLL: `besm6_tang138k_full_16m67_top`, UART 145, SD init half 21,
  RTC 1 666 666, pixel still 25 MHz.  It is the next timing experiment after
  8.33 MHz and is above the 9.09 MHz estimate.
- The optional **20 MHz performance profile** uses the vendor PLLA
  (`PLL_IMPL=1`, `besm6_tang138k_full_20m_pll_top`): `IDIV=2, MDIV=32,
  ODIV=40` → 20.000 MHz SoC (VCO 800 MHz), pixel 25.175 MHz, UART 174,
  SD init half 25, RTC 2 000 000.  It is far above the 9.09 MHz estimate and
  is **not** a bring-up profile.  Without the generated Gowin PLLA IP the PLL
  branch holds the clocks low.  The integer stub cannot make a true 20 MHz
  clock (2.5-cycle period; the shortest 50 MHz-edge period is 40 ns = 25 MHz).
- `tang138k.sdc` constrains the 50 MHz input and the stub generated clocks.
  For `SOC_CLK_DIV!=2` change the `clk_soc_stub` `-divide_by` and use the
  `u_clock/g_soc_div.soc_clk_q` pin (see the comment in the SDC; `/3` uses
  `-divide_by 3`).  For a PLL SoC clock, set `PLL_IMPL=1` and supply the
  generated PLLA.
- `rst_btn_i`/`dock_rst_n_i`: asynchronous active-low reset key (AA13) is
  inverted, synchronised and stretched on-chip.
- After reset the startup FSM writes the real UART divider at `0xFF0B00`
  (offset 0) from `round(SOC_CLK_HZ/UART_BAUD)`, so the default 115200 baud
  follows the selected SoC clock.  The SD init divider is also derived from
  `SOC_CLK_HZ` (`ceil(CLK_HZ/800000)`), and the RTC gets the real clock.
- The SD card receives an init pulse after reset; `media_present` is gated by
  `sd_init_done`.  `besm6_sd_spi`'s standalone defaults (41/2) are the legacy
  33 MHz values; the board modules pass the derived values.

## 6. Files

| File | Purpose |
|---|---|
| `sv/rtl/platform/besm6_tang138k_top.sv` | board top, memory mux, SD/media, LEDs |
| `besm6_tang138k_full_top.sv` | full-machine board wrapper (64K, SD menu, 128x48 video) |
| `besm6_tang138k_full_8m33_top.sv` | recommended 8.33 MHz SoC / 25 MHz pixel profile |
| `besm6_tang138k_full_16m67_top.sv` | intermediate 16.667 MHz SoC / 25 MHz pixel profile |
| `besm6_tang138k_full_20m_pll_top.sv` | optional 20 MHz SoC / 25.175 MHz pixel PLL profile |
| `besm6_tang138k_full_16m67.ys` | 16.667 MHz synthesis recipe (nomath; not run here) |
| `sv/rtl/soc/besm6_mem_bsram.sv` | inferred 48-bit B-SRAM backend |
| `sv/rtl/soc/besm6_mem_extsram.sv` | external 48-bit SRAM adapter |
| `sv/rtl/soc/besm6_mem_ddr3.sv` | 128K DDR3 word port + SIM behavioral model |
| `sv/rtl/soc/besm6_gowin_ddr3_word_bridge.sv` | explicit DDR3 integration placeholder |
| `sv/rtl/storage/besm6_sd_spi.sv` | SPI SD block device |
| `sv/rtl/storage/besm6_media_sd_store.sv` | word/page cache over the SD device |
| `sv/rtl/platform/besm6_tang_sd_menu.sv` | board adapter: loader + arbiter + store, media port, menu UART/status |
| `sv/tb/besm6_media_stub.sv` | simulation-only SD stub |
| `sv/tb/tb_besm6_tang138k.sv` | boot smoke |
| `sv/tb/tb_besm6_tang138k_paging.sv` | paged-MMU integration test |
| `besm6_tang138k.f` | synthesis filelist |
| `check_wrappers.sv` | profile wrappers for static checks |
| `tang138k.gowin.tcl` | Gowin project template (uses `tang138k_dock.cst`) |
| `tang138k_dock.cst` | **real Dock pin locations** from Sipeed (not board-tested) |
| `tang138k_placeholder.cst` | legacy fake pins; not used by the template |
| `tang138k.sdc` | 50 MHz input + stub generated clocks (pixel /2, SoC /N); PLL notes |
| `run_checks.ps1` | Icarus + optional Yosys/Slang checks |

## 7. Checks

Run from the repository root:

```powershell
. C:\tools\b6-toolchain\env.ps1
pwsh -NoProfile -File fpga/tang138k/run_checks.ps1
# optional word-level Slang/Yosys per profile (slow):
pwsh -NoProfile -File fpga/tang138k/run_checks.ps1 -Yosys -YosysProfiles 32k,64k,128k-sram,128k-ddr3
```

The Icarus checks compile `besm6_tang138k_top` and the 64K/128K wrappers,
elaborate the five clock profiles, the 8.33 MHz full-machine wrapper, the
intermediate 16.667 MHz wrapper and the optional 20 MHz PLL wrapper, run the
`BESM6_SIM` boot smoke at both 25 MHz and 8.33 MHz, and run the forced
paged-MMU integration test.  `tests/test_besm6_tang_clock.py` adds the directed
clock/UART and SD-init divider simulations (including /3 and the 20 MHz PLL
divisors).  The Yosys/Slang pass reads `besm6_tang138k.f`, runs
`hierarchy -check` and `stat` with `--no-proc`; it is word-level elaboration
only and produces no area/fmax claim.  A full `proc`/`check -assert` pass over
the whole board top (hosted services + media + SD + memory) is extremely
memory-hungry in this environment; the core SoC's `check -assert` remains in
`synth/complete`.

The checked run for this profile is logged under
`fpga/tang138k/logs/` (ignored by git): Icarus 32K/64K/128K-SRAM/128K-DDR3
elaboration, boot smoke, paging integration, and Yosys/Slang
`read_slang --no-proc; hierarchy -check; stat` for all four profile selections
all exited 0.

Default regression remains `besm6_soc_complete_top` with `PAGED_MMU=0`:
the historical `besm6_mmu` pair and 13/13 direct path are unchanged.

## 8. Caveats / blockers

- **No full-design Gowin fit, fmax, timing closure or board bitstream.** Gowin
  EDA is not installed.  OSS nextpnr on GW5AST-138C gives a **pipeline-core
  OOC** fit (`besm6_core_pipe_ooc`: 20.31 MHz, 24,967 LUT4, 4,484 FF,
  experimental CST, hold/timing warnings); the board top uses the **golden**
  `besm6_core`, whose full-SoC fmax is not measured.  `gowin_pack` produces a
  bitstream on a tiny design.  Neither is a board sign-off.
- **No P&R at the recommended 8.33 MHz profile yet.** The full-machine
  pre-route estimate is 9.09 MHz (`docs/performance.md` §2.9), so
  `SOC_CLK_DIV=6` is the first profile below it, but the 8.33 MHz netlist has
  not been routed.  Treat it as the first P&R attempt, not a closure claim.
- **The 16.667 MHz profile is an unmeasured timing experiment.** It is above
  the 9.09 MHz pre-route estimate and has not been routed; it needs no vendor
  PLL, so it is the next integer step after 8.33 MHz.
- **The 20 MHz PLL profile is optional and unmeasured.** It is above the
  9.09 MHz pre-route estimate and depends on the vendor PLLA / 25.175 MHz pixel
  PLL.  It is for later performance work, not bring-up.
- No module-level LUT/DFF/BSRAM count is claimed for `besm6_tang_sd_menu` yet:
  the `synth_gowin` attempt was stopped to protect a concurrent full-SoC
  synthesis that owns the host RAM.
- **DDR3 is a seam, not a working controller.** The Gowin DDR3 Memory
  Controller IP and the word/burst bridge are not present.  This is the
  optional fast drum path; the default Tang build routes drums to SD
  (`DRUM_ON_SD=1`).  `besm6_drum_store` provides the word interface, a full
  simulation model and a BSRAM fallback, but not a working DDR3 controller.  The external-SRAM
  backend is the fully implemented 128K RTL path.
- The external-SRAM backend is not on the Dock; it needs a 48-bit SRAM
  daughterboard and a real pinout.  The external-SRAM CST pins are still
  placeholders (the Dock signal pins are in `tang138k_dock.cst`).
- The dock CST has real Sipeed pin locations but is not board-tested; the
  active-low keys need inversion for `rst_btn_i`, card-detect/write-protect
  are not routed, and the 50 MHz board clock needs the `CLK_HZ`/PLL decision.
  See [`docs/dock-pinout.md`](../../docs/dock-pinout.md).
- A real SD card is not available to the simulator; the smoke/regression use
  the stub.  SPI electrical timing, card compatibility and hot-plug are not
  verified.
- No AE350 PS-side software, FAT driver or E70 swap policy is included.
- No native OS boot, ECC, DDR3 calibration or hardware media signoff claim.
