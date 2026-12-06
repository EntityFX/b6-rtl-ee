# BESM-6 on Sipeed Tang Mega 60K Dock

Board: **Sipeed Tang Mega 60K Dock**, Gowin **GW5AT-LV60PG484A** (Arora V),
partnumber in the OSS chipdb: `GW5AT-LV60PG484AC1/I0`, package `PBGA484A`.

This profile reuses the shared Tang BESM-6 SoC top and is deliberately a
**32K-only** build.  It does not duplicate the RTL: `besm6_tang60k_top` is a
thin board wrapper around `besm6_tang138k_top`.

## 1. Device resources

| Resource | GW5AT-60B |
|---|---:|
| LUT4 | **59 904** |
| DFF | **59 904** |
| BSRAM | **118 blocks** (2,124 Kbit) |
| DSP / 18x18 multiplier | **118** (vendor; OSS chipdb does not expose them) |
| PLL | **8** (vendor; OSS chipdb shows 3 PLLA) |
| IOB | **308** |
| DDR3 | **512 MiB** |
| HDMI/DVI | **1x TX/RX** |
| USB3 | CH569 (device, not host) |
| SD | 1x SDIO/MMC or SPI |
| User keys | 3 + reconfig |

The LUT/BSRAM/IOB rows are OSS chipdb counts; the DSP/PLL/DDR3/HDMI rows are
from the Sipeed wiki and are not fit results.  The 60K device is roughly 43 %
of the 138K LUT/FF budget and about 35 % of its BSRAM.  The BSRAM word counts
below (96 / 192 / 384) are `synth_gowin -family gw5a` mapping measurements for
the current `besm6_mem_bsram`, not placement/fit results.

### 1.1. Monitor, HDMI and keyboard

The 60K and 138K Dock share the same dockboard (`TANG MEGA NEO`).  The
**HDMI/DVI TX** TMDS pins from the Sipeed `cam_dvi` example (`NEO_DOCK.cst`)
are:

| Signal | Pins |
|---|---|
| `tmds_d_p_0[0]` | J14, H14 |
| `tmds_d_p_0[1]` | J15, H15 |
| `tmds_d_p_0[2]` | K17, J17 |
| `tmds_clk_p_0` | G15, G16 |
| `hpd_en` | K13 |

The Sipeed `cam_dvi` demo drives 720p60/30 TMDS using the **Gowin DVI TX IP**
(`DVI_TX_Top.v`) plus a TMDS PLL; it is a vendor-IP flow, not an OSS
`nextpnr` drop-in.  The 60K demo also requires the Gowin `VCCX` setting to
1.8 V.  The Sipeed example is CC BY-SA 4.0; the generated DVI TX/TMDS PLL
sources may also carry Gowin IP terms, so check licensing before importing
them into this MIT repo.

This repository now has an optional **640×480@60** HDMI/DVI TX wrapper
(`sv/rtl/video/besm6_hdmi_tx.sv`, `sv/rtl/video/besm6_tmds_encoder.sv`) with a portable
TMDS encoder and a Gowin `OSER10`/`ELVDS_OBUF` PHY behind `PHY_IMPL=1`.
The default `PHY_IMPL=0` ties the TMDS outputs low.  The wrapper is
**not board-tested**, and there is still no video timing controller: the
caller supplies `pclk`, `rgb`, `hsync`, `vsync`, `de`.  See
[`docs/hdmi-tx.md`](../../docs/hdmi-tx.md) for the pin table, clocking,
VCCX/HPD, licensing and the Gowin-EDA versus OSS integration path.  The
Dock TMDS/HPD constraints are in `tang60k_hdmi.cst`.

**Keyboard:** the Dock has no PS/2 and no USB host port.  The USB3 port is a
CH569 device; the USB-C debug port is JTAG/UART.  Practical options:

1. **UART terminal** on a PC via the onboard USB-JTAG/UART (easiest).
2. **PS/2 keyboard** on PMOD/2x20P with a level shifter or USB-to-PS/2
   adapter; add a PS/2 receiver to the design.
3. **USB keyboard** via a USB-to-PS/2 adapter; a native USB host controller
   is not available on this Dock.

The three user keys can switch video pages (АЦПУ / терминал / debug) without
a keyboard.

The merged text video/UI core (`besm6_video_text`) measures **5 312 LUT +
11 BSRAM** in full mode and **3 849 LUT + 5 BSRAM** with
`COMPACT_PAGES=1`.  On the 60K, compact video gives **96 main + 5 video + 3 SD
= 104/118 BSRAM** (14 free); full mode is 110/118.  The full SoC fit still
decides whether video fits; the 138K (340 BSRAM) is the safe target.

The 60K top now instantiates the video/UI glue with `VIDEO_COMPACT=1` and
drives both the SoC and pixel domains from `besm6_tang_clock`.  The default
`PLL_IMPL=0` stub divides the 50 MHz V22 oscillator by 2 to 25 MHz; it is not
the exact 25.175 MHz VGA clock and the 5x HDMI clock is unavailable.  See
[`docs/tang-video-ui.md`](../../docs/tang-video-ui.md) for the PLL seam, CDC
policy and reset polarity.

The PS/2 receiver, page selector and UART terminal key mapper are described in
[`docs/keyboard-input.md`](../../docs/keyboard-input.md) and are now wired into
this board top through `besm6_tang_video_ui` / `besm6_tang_input`.  The real
user-key locations are in [`tang60k_dock.cst`](tang60k_dock.cst):
`key_i[0]`=AB13, `key_i[1]`=Y12, and AA13=`dock_rst_n_i` (active-low reset).
`key_i[2]`/home is not separately mapped on the Dock; add a PMOD key if needed.
The PS/2 pins are not assigned because the PMOD/2x20P map must come from the
Dock schematic.  The board has no USB host, so a USB keyboard needs a
USB-to-PS/2 adapter.  No on-board keyboard input is claimed.

## 2. Memory architecture

| Region | Backend | Fits? |
|---|---|---|
| main 32K × 48 (1.5 Mbit) | on-chip BSRAM, **96 SP blocks** (measured mapping) | **yes, ~81 % of BSRAM** |
| main 64K × 48 (3.0 Mbit) | on-chip BSRAM, **192 blocks** | **no** (118 blocks) |
| main 128K × 48 (6.29 Mbit) | DDR3 / external SRAM | **no on-chip** (384 blocks) |
| drums 0..23 (24 × 32K words, 4.72 MB) | **SD store by default** (`DRUM_ON_SD=1`); DDR3 seam optional | yes (SD capacity); no BSRAM fit |
| tapes/disks (dense images) | SD SPI store | yes, SD capacity |
| SD page cache (1024 × 48) | **3 SPX9** (single-write-port BSRAM; measured `synth_gowin`) | yes |

`synth_gowin -family gw5a -top besm6_media_sd_store` maps the page cache to
**3 SPX9** with exactly **one memory write port**.  That run includes the whole
SD store plus `besm6_sd_spi` and the 4096-bit sector buffers, so its module
totals are 19,481 LUT1–4 + 2,557 MUX2_LUT5–8, 12,720 DFFCE + 20 DFFPE, 249 ALU;
these are mapping counts, not a fit or timing result.

`besm6_tang60k_top` fixes `MEM_PROFILE=0`, `DRUM_BSRAM_BANKS=0`,
`DRUM_ON_SD=1` and `PIPE_CORE=1`:

- 32K main memory is on-chip BSRAM;
- the **pipeline core** (`besm6_cpu_top_pipe`, CPI 2.9194) is selected;
  `PIPE_CORE=0` restores the golden core (CPI 4.190) for comparison;
- drums, tapes and disks all live on the SD-backed dense media store; the SD
  image covers the 4.72 MB drum range, and the 1024-word page cache bounds the
  12-sector page-change cost;
- a drum bank is **not** mapped to BSRAM (one 32K-word bank would need another
  96 blocks, which does not fit next to 32K main);
- `DRUM_ON_SD=0` selects `besm6_drum_store` instead (no BSRAM bank fits on the
  60K; the word interface is reserved for a future DDR3 controller).

The media split is implemented by `besm6_media_router`: without `DRUM_ON_SD`,
`addr < 0xC0000` goes to the drum backend and `addr >= 0xC0000` to the SD
dense-disk store.  With the 60K default `DRUM_ON_SD=1`, the whole map
(including drums) goes to SD.

The 60K wrapper also defaults `MEDIA_SD_BASE_SECTOR = 24576` (12 MiB), which
leaves LBA 0..24575 free for the FAT/menu image described in
[`docs/dub-loader.md`](../../docs/dub-loader.md).  Set it to 0 for the legacy
media-only card image.

`besm6_tang60k_top` also defaults **`SD_MENU = 1`**.  This wires the merged
FAT/`.JOB` loader in through `besm6_tang_sd_menu`:

- SD init -> FAT scan -> UART terminal menu (`F1`/`F2`/`F3` select, `Enter`
  load, `R` rescan) -> selected `.JOB` to media drum 1 (`0x008000`) -> flush ->
  hand the card to `besm6_media_sd_store` -> re-init -> released SoC;
- the physical USB-JTAG/UART is owned by the menu until handover; the hosted
  SoC is held in reset and then takes the same UART;
- while the menu is active LED6 shows `menu_ready` and LED7 shows
  `menu_error`; after handover they return to halt/trap and MMU-fault;
- no pin/CST change is required.  This mode assumes `DRUM_ON_SD=1` (the 60K
  default); with `DRUM_ON_SD=0` the loaded drum image would live in the SD
  store but drum reads would go to `besm6_drum_store` instead.

Set `SD_MENU=0` to restore the legacy single-store media-only path.  The
simulation smoke/paging runs still use `besm6_media_stub` regardless of this
parameter.  The loader path is verified by
`tests/test_besm6_tang_sd_menu.py`; it is **not** a real-card or fit result.

## 3. What is verified

- Icarus elaboration of `besm6_tang60k_top` (32K wrapper) with `SD_MENU=1`;
- the shared Tang boot smoke (`TB_BESM6_TANG138K PASS`) under the 60K filelist;
- the paged-MMU integration test (`TB_BESM6_TANG138K_PAGING PASS`);
- the SD-menu board-wrapper integration bench
  (`tests/test_besm6_tang_sd_menu.py`: FAT scan, UART F1+Enter, drum-1 job
  write, handover owner/idle state, post-handover media write/flush/read);
- the media-router/drum-store directed TB
  (`sv/tb/tb_besm6_media_router.sv`): drum bank 0 read/write, absent-bank error,
  and drum/disk isolation;
- OSS tooling accepts the device for P&R and bitstream packing:
  `nextpnr-himbaechel --device GW5AT-LV60PG484AC1/I0` and
  `gowin_pack -d GW5AT-60B` (validated on a tiny design).
- **Core-only pipeline P&R** (`besm6_core_pipe_ooc`) on GW5AT-60B:
  **21.37 MHz** (beta=0.8), 24 967 LUT4 (41.7 %), 4 484 FF, 0 BSRAM,
  3 504 ALU; bitstream 17.3 MB.  The **default heap placer failed** to find
  a legal placement; `--placer-heap-beta 0.8` was required.  175 hold/min
  violations and 11 warnings; experimental CST, **not board sign-off**.

## 4. What is not claimed

- No Gowin fit/P&R, timing closure, board-level fmax or full-design bitstream
  for this profile.
- No module-level resource count yet for the new `besm6_tang_sd_menu` wrapper
  (the `synth_gowin` run was postponed to protect a concurrent full-SoC job).
- No working DDR3 drum controller: the default 60K build routes drums to SD;
  `besm6_drum_store` is the optional BSRAM/behavioural/drum-controller seam.
- No real SD card, SPI electrical timing or hot-plug test.
- Pin locations in `tang60k_dock.cst` are the real Sipeed Dock locations, but
  the file is not board-tested and the 60K UART RX IO standard, key polarity
  inversion and CD/WP tie-offs still need review.  See
  [`docs/dock-pinout.md`](../../docs/dock-pinout.md).  The old
  `tang60k_placeholder.cst` is fake and is no longer used by the Gowin
  template.
- The OSS experiment file `tang60k_oss_experimental.cst` uses valid GW5AT-60B
  I/O tokens but is **not** the Dock pinout; it also uses
  `disable_gp_clock_routing`, so its timing would be an estimate, not a board
  sign-off.

## 5. Files

| File | Purpose |
|---|---|
| `besm6_tang60k_top.sv` | 32K board wrapper around the shared Tang top |
| `besm6_tang60k.f` | synthesis filelist (shared Tang RTL + wrapper) |
| `tang60k_dock.cst` | **real Dock pin locations** from Sipeed (not board-tested) |
| `tang60k_placeholder.cst` | legacy fake pins; not used by the template |
| `tang60k_oss_experimental.cst` | valid OSS I/O tokens for a fit experiment (not board) |
| `tang60k_hdmi.cst` | Dock TMDS/HPD pins for the optional HDMI wrapper |
| `hdmi_tx.f` | optional file list for `besm6_hdmi_tx` |
| `tang60k.sdc` | 50 MHz board clock constraint + 50->33 MHz PLL note |
| `tang60k.gowin.tcl` | Gowin EDA project template (uses `tang60k_dock.cst`) |
| `run_checks.ps1` | Icarus elaboration + boot smoke + paging (+ optional Yosys) |

## 6. Checks

```powershell
. C:\tools\b6-toolchain\env.ps1
pwsh -NoProfile -File fpga/tang60k/run_checks.ps1
# optional hierarchy/stat pass:
pwsh -NoProfile -File fpga/tang60k/run_checks.ps1 -Yosys
```

The Icarus path compiles the 32K wrapper and runs the shared Tang boot smoke
and paged-MMU integration test.  The Yosys path is a hierarchy/stat check, not
a fit and not an fmax claim.
