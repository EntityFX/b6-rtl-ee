// BESM-6 Tang Mega 138K Dock board top (GW5AST-LV138PG484A).
//
// PL side: besm6_soc_complete_top (CPU, MMU, bus, boot, hosted services,
// peripherals) + one of three physical memory profiles:
//
//   MEM_PROFILE = 0  32768 x 48   1.5 Mb   on-chip B-SRAM
//   MEM_PROFILE = 1  65536 x 48   3.0 Mb   on-chip B-SRAM
//   MEM_PROFILE = 2 131072 x 48   6.29 Mb  off-chip (external SRAM or DDR3)
//
// The 32/64K profiles use inferred B-SRAM (besm6_mem_bsram).  The 128K profile
// cannot fit the 6.12 Mb B-SRAM budget; it selects either the fully-RTL
// external-SRAM adapter (default backend 1) or the DDR3 seam (backend 0).
// The DDR3 seam requires the Gowin DDR3 Memory Controller IP and a word/burst
// bridge; it is deliberately a non-functional placeholder in this repository.
// No fit, fmax or bitstream claim follows from either choice.
//
// Clocking: the Dock oscillator is 50 MHz (V22).  PLL_IMPL=0 builds the SoC and
// pixel clocks as independent integer dividers of that oscillator:
// clk_pix = 50/2 = 25 MHz and clk_soc = 50/SOC_CLK_DIV.  SOC_CLK_DIV=2 is the
// legacy 25 MHz stub; 4/5/6 select 12.5/10/8.33 MHz for timing closure (see
// docs/tang138k-clocking.md).  SOC_CLK_HZ is propagated to the UART divider,
// the SD init/fast dividers, the RTC and the video/UI keyboard timing.  The
// startup sequencer programs the real UART divider (0xFF0B00 + 0x00) to the
// requested baud before the guest can use it; the reset input is synchronised
// and stretched.  PLL_IMPL=1 keeps the vendor PLLA path.
//
// Media: besm6_media's external mem_rd_*/mem_wr_* word port is split by
// besm6_media_router.  The first 24*32768 words (drum controllers 0..23) go
// either to the SD store (DRUM_ON_SD=1, the default buildable full-media
// configuration) or to besm6_drum_store (DRUM_ON_SD=0: BSRAM fallback now,
// with the same word interface reserved for a future DDR3 controller).  The
// remaining range (dense disk and tape images) goes to besm6_media_sd_store,
// a pure-RTL SPI SD card block device with a 12-sector (1024-word / 6144-byte)
// page cache.  This matches the paging/swap format: page = 12 SD sectors,
// E70 sector = 3 SD sectors.  See fpga/tang138k/README.md.
//
// Paging: the SoC is built with PAGED_MMU=1 and the merged besm6_mmu_paged
// pair.  assignment_blocked is forced by paging_enable_i=0 or mmu_bypass_i=1,
// so the default board mode is still direct/identity.  The board top exposes
// the PTE/RP/RZ CSR bundle, the M17 assignment/protection bits, the ROM window
// and a sticky page-fault cause/address latch for a future AE350 swap handler.
// Do not duplicate besm6_mmu_paged in this file.
//
// This top is structural RTL and contains no vendor primitive and no simulation
// task.  The only initial blocks are elaboration-time parameter checks
// ($error, ignored by synthesis); the BESM6_SIM stub replaces only the SD
// backend for simulation and is not part of a synthesis build.
`ifndef BESM6_TANG138K_TOP_SV
`define BESM6_TANG138K_TOP_SV

module besm6_tang138k_top #(
  parameter int MEM_PROFILE       = 0,   // 0=32K, 1=64K, 2=128K
  parameter int MEM_128K_BACKEND  = 1,   // 0=DDR3 seam, 1=external SRAM
  // Board oscillator frequency (Dock V22).  The stub divides this; the PLL
  // path is defined by the generated IP, not by this parameter.
  parameter int BOARD_CLK_HZ      = 50_000_000,
  // PLL_IMPL=0 stub only: clk_soc = BOARD_CLK_HZ / SOC_CLK_DIV, while
  // clk_pix stays BOARD_CLK_HZ / 2.  Supported profiles: 2 (25 MHz),
  // 3 (16.667 MHz), 4 (12.5 MHz), 5 (10 MHz), 6 (8.33 MHz, recommended for
  // the full machine).
  parameter int SOC_CLK_DIV       = 2,
  // Actual SoC clock for PLL_IMPL=1.  For PLL_IMPL=0 it must equal the derived
  // BOARD_CLK_HZ/SOC_CLK_DIV; the elaboration check below enforces that so a
  // build cannot quietly use the wrong UART/SD/RTC divider.
  parameter int CLK_HZ            = 25_000_000,
  parameter int UART_BAUD         = 115200,
  parameter logic [5:0]  MEDIA_UNIT     = 6'd24,
  parameter logic [47:0] MEDIA_TAPE_ID  = 48'd0,
  parameter bit          MEDIA_PRESENT  = 1'b1,
  parameter bit          MEDIA_WRITABLE = 1'b1,
  // Drum backend selection.  DRUM_ON_SD=1 routes the whole media map to the
  // SD store (buildable without DDR3); DRUM_ON_SD=0 uses besm6_drum_store,
  // whose BSRAM fallback is sized by DRUM_BSRAM_BANKS (0 = no on-chip drums).
  parameter int          DRUM_BSRAM_BANKS = 0,
  parameter bit          DRUM_ALIAS_BANKS = 1'b0,
  parameter bit          DRUM_ON_SD      = 1'b1,
  // SD backend block switch.  0 ties the card pins idle and makes every disk
  // access an explicit error; drums then fall back to the on-chip store.
  parameter bit          ENABLE_SD       = 1'b1,
  // Board top uses the pipeline core by default (CPI 2.9194 vs 4.190).
  // Set 0 to restore the golden four-phase core.
  parameter bit          PIPE_CORE       = 1'b1,
  // Select hosted services independently; legacy compile-time defines may
  // still force individual services off in the wrapper.
  parameter bit          ENABLE_MATH     = 1'b1,
  parameter bit          ENABLE_PRINT    = 1'b1,
  parameter bit          ENABLE_MEDIA    = 1'b1,
  // First raw SD sector of the media map (see besm6_media_sd_store).  The
  // FAT/menu image uses 24576 (12 MiB); 0 is the legacy media-only layout.
  parameter int          MEDIA_SD_BASE_SECTOR = 0,
  // FAT/.JOB menu integration.  SD_MENU=0 keeps the legacy media-only path
  // (one besm6_media_sd_store, or the BESM6_SIM stub).  SD_MENU=1 replaces
  // that store with besm6_tang_sd_menu: SD init -> FAT scan -> UART menu ->
  // selected .JOB into drum 1 -> flush -> card handover -> hosted SoC start.
  // The board wrapper (Tang 60K) enables it; the shared top defaults to the
  // legacy behaviour so existing media-only builds are unchanged.
  parameter bit          SD_MENU         = 1'b0,
  // Text video/UI integration.  The 138K profile defaults to the full
  // three-page text history; the 60K wrapper selects COMPACT_PAGES=1 to save
  // six BSRAM blocks.  VIDEO_ENABLE=0 is an elaboration-only escape hatch.
  parameter bit          VIDEO_ENABLE      = 1'b1,
  // Input front-end (board keys, PS/2, UART key stream).  Disabling it ties
  // every guest-visible input to idle while keeping the video core.
  parameter bit          ENABLE_INPUT      = 1'b1,
  // Optional TMDS/HDMI wrapper.  VGA remains available when this is 0.
  parameter bit          ENABLE_HDMI       = 1'b1,
  parameter bit          VIDEO_COMPACT     = 1'b0,
  // 1 = 128x48 grid of 5x10 cells (128-column АЦПУ page).  This is a 138K
  // option; the 60B compact profile keeps it 0.
  parameter bit          VIDEO_WIDE128     = 1'b0,
  parameter int          VIDEO_CLK_HZ      = 25_175_000,
  // 0 ties the TMDS pins low (no PLL/vendor PHY in the OSS flow).  A board
  // build can set 1 only after adding the Gowin PLLA / OSER10 constraints.
  parameter int          HDMI_PHY_IMPL     = 0,
  // 50 MHz Dock oscillator wrapper.  0 = integer-divider stub (no vendor IP;
  // clk_pix = 50/2, clk_soc = 50/SOC_CLK_DIV); 1 = generated Gowin PLLA
  // wrapper, which must be supplied separately.
  parameter int          PLL_IMPL          = 0,
  // Extracode profile.  0 = hosted services (default, legacy behavior);
  // 1 = native: every extracode transfers to a guest vector (0500+opcode,
  // 0560/0561 for *20/*21) and no hosted math/print/media service is entered.
  // The board recipe pairs this with BESM6_EXTERNAL_SERVICES so the service
  // logic is tied off rather than merely bypassed.
  parameter bit          NATIVE_XC         = 1'b0
) (
  // 50 MHz Dock oscillator (V22) and active-low reset/user key (AA13).
  input  logic        clk_50m_i,
  input  logic        dock_rst_n_i,

  // UART.
  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  // SD card in SPI mode (CLK/CMD/DAT0/DAT3).  The Dock does not route card
  // detect or write protect to the FPGA; the wrapper ties them to the safe
  // "card present / not protected" values.
  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  output logic        sd_cs_n_o,

  // User LEDs.
  output logic [7:0]  led_o,

  // Text video / UI.  The pixel clock and reset are generated by the 50 MHz
  // clock wrapper; the VGA pixel stream is always available.  The optional
  // TMDS wrapper is tied low unless HDMI_PHY_IMPL=1 and a board PLL/PHY is
  // supplied.
  input  logic [2:0]  key_i     = 3'b111,
  input  logic        ps2_clk_i = 1'b1,
  input  logic        ps2_data_i = 1'b1,
  output logic        pclk_o,
  output logic        hsync_o,
  output logic        vsync_o,
  output logic        de_o,
  output logic [23:0] rgb_o,
  output logic [1:0]  page_sel_o,
  output logic [2:0]  tmds_d_p_o,
  output logic [2:0]  tmds_d_n_o,
  output logic        tmds_clk_p_o,
  output logic        tmds_clk_n_o,
  output logic        hpd_en_o,

  // 1 GB DDR3 on the SOM (raw pins; used only by MEM_PROFILE=2 backend 0).
  // Two x16 devices: 32-bit DQ, 15-bit row, four byte lanes.
  output logic [14:0] ddr3_a,
  output logic [2:0]  ddr3_ba,
  output logic        ddr3_cas_n,
  output logic        ddr3_cke,
  output logic        ddr3_ck_p,
  output logic        ddr3_ck_n,
  output logic        ddr3_cs_n,
  output logic        ddr3_ras_n,
  output logic        ddr3_reset_n,
  output logic        ddr3_we_n,
  output logic        ddr3_odt,
  inout  wire  [31:0] ddr3_dq,
  inout  wire  [3:0]  ddr3_dqs_p,
  inout  wire  [3:0]  ddr3_dqs_n,
  output logic [3:0]  ddr3_dm,

  // External 48-bit SRAM daughterboard (used only by MEM_PROFILE=2 backend 1).
  output logic [16:0] ext_sram_addr_o,
  inout  wire  [47:0] ext_sram_dq_io,
  output logic [5:0]  ext_sram_be_n_o,
  output logic        ext_sram_cs_n_o,
  output logic        ext_sram_oe_n_o,
  output logic        ext_sram_we_n_o,

  // Reserved paged-MMU / RP-RZ / swap CSR hooks.  See docs/paging-swap.md §5.
  // These are board-level ports so the paging branch can be integrated without
  // changing the Tang constraints again.
  input  logic        paging_enable_i = 1'b0,
  input  logic        mmu_bypass_i = 1'b1,
  input  logic        assignment_blocked_i = 1'b0,
  input  logic        protection_blocked_i = 1'b0,
  input  logic        mmu_rom_en_i = 1'b0,
  input  logic [4:0]  mmu_rom_base_i = 5'd0,
  input  logic [4:0]  mmu_rom_end_i = 5'd0,
  input  logic        pte_we_i = 1'b0,
  input  logic [4:0]  pte_index_i = 5'd0,
  input  logic [15:0] pte_wdata_i = 16'd0,
  output logic [15:0] pte_rdata_o,
  input  logic        rp_we_i = 1'b0,
  input  logic [2:0]  rp_group_i = 3'd0,
  input  logic [47:0] rp_wdata_i = 48'd0,
  input  logic        rz_we_i = 1'b0,
  input  logic [1:0]  rz_group_i = 2'd0,
  input  logic [47:0] rz_wdata_i = 48'd0,
  output logic        page_fault_o,
  output logic [2:0]  page_fault_cause_o,
  output logic [14:0] page_fault_addr_o,

  // Debug/observability.
  output logic        boot_done_o,
  output logic        boot_error_o,
  output logic        soc_halt_o,
  output logic        soc_trap_o,
  output logic        sd_init_done_o,
  output logic        sd_init_error_o
);
  localparam int MEM_WORDS = (MEM_PROFILE == 0) ? 32768 :
                             (MEM_PROFILE == 1) ? 65536 : 131072;
  localparam int PHYS_ADDR_W = (MEM_PROFILE == 0) ? 15 :
                               (MEM_PROFILE == 1) ? 16 : 17;

`ifdef BESM6_SIM
  localparam bit SIM_BUILD = 1'b1;
`else
  localparam bit SIM_BUILD = 1'b0;
`endif
  // The BESM6_SIM build always uses the word-memory stub, even if the board
  // parameter enables the menu, so the boot smoke and paging tests keep the
  // deterministic no-card environment.  The loader itself is covered by its
  // own integration TB.
  localparam bit USE_SD_MENU  = ENABLE_SD && SD_MENU && !SIM_BUILD;
  localparam bit USE_SD_DRUMS = ENABLE_SD && DRUM_ON_SD;

  // PLL_IMPL=0 is the documented integer-divider stub: the pixel clock is
  // always 50/2 = 25 MHz, and the SoC clock is 50/SOC_CLK_DIV.  PLL_IMPL=1
  // uses the nominal parameters supplied by the caller (CLK_HZ / VIDEO_CLK_HZ).
  localparam int STUB_SOC_CLK_HZ = BOARD_CLK_HZ / SOC_CLK_DIV;
  localparam int STUB_PIX_CLK_HZ = BOARD_CLK_HZ / 2;
  localparam int SOC_CLK_HZ = (PLL_IMPL == 0) ? STUB_SOC_CLK_HZ : CLK_HZ;
  localparam int PIX_CLK_HZ = (PLL_IMPL == 0) ? STUB_PIX_CLK_HZ : VIDEO_CLK_HZ;

  // Elaboration checks.  They reject a profile whose advertised SoC frequency
  // disagrees with the stub divider, and a UART baud that would not be
  // oversampled.  Icarus/Verilator evaluate these; synthesis ignores them.
  initial begin
    if (PLL_IMPL == 0 && CLK_HZ != STUB_SOC_CLK_HZ) begin
      $error("besm6_tang138k_top: PLL_IMPL=0 ignores CLK_HZ for frequency; set CLK_HZ=%0d (BOARD_CLK_HZ/SOC_CLK_DIV) or use PLL_IMPL=1",
             STUB_SOC_CLK_HZ);
    end
    if (PLL_IMPL == 0 && (SOC_CLK_DIV < 2 || SOC_CLK_DIV > 64)) begin
      $error("besm6_tang138k_top: SOC_CLK_DIV must be in 2..64");
    end
    if (UART_BAUD < 1 || (SOC_CLK_HZ / UART_BAUD) < 16) begin
      $error("besm6_tang138k_top: UART_BAUD too high for SOC_CLK_HZ (need >=16 clocks/bit)");
    end
    if (PLL_IMPL == 1 && (CLK_HZ < 1 || VIDEO_CLK_HZ < 1)) begin
      $error("besm6_tang138k_top: PLL_IMPL=1 needs a positive CLK_HZ and VIDEO_CLK_HZ");
    end
  end

  `include "platform/besm6_tang138k_clock.svh"
  `include "platform/besm6_tang138k_reset.svh"
  `include "platform/besm6_tang138k_menu.svh"
  `include "platform/besm6_tang138k_soc.svh"
  `include "platform/besm6_tang138k_memory.svh"
  `include "platform/besm6_tang138k_media.svh"
  `include "platform/besm6_tang138k_sd.svh"
  `include "platform/besm6_tang138k_video.svh"
  `include "platform/besm6_tang138k_led.svh"
endmodule

`endif  // BESM6_TANG138K_TOP_SV
