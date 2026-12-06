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
  parameter int          PLL_IMPL          = 0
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
  output logic [13:0] ddr3_a,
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
  inout  wire  [15:0] ddr3_dq,
  inout  wire  [1:0]  ddr3_dqs_p,
  inout  wire  [1:0]  ddr3_dqs_n,
  output logic [1:0]  ddr3_dm,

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

  // ---------------------------------------------------------------------
  // Board 50 MHz oscillator -> SoC and pixel clocks.
  // ---------------------------------------------------------------------
  logic clk_soc;
  logic clk_pix;
  logic clk_pix_5x;
  logic pll_locked;
  logic clock_stub;
  logic rst_async;

  assign rst_async = ~dock_rst_n_i;

  besm6_tang_clock #(
    .PLL_IMPL(PLL_IMPL),
    .SOC_CLK_DIV(SOC_CLK_DIV)
  ) u_clock (
    .clk_50m_i   (clk_50m_i),
    .rst_i       (rst_async),
    .clk_soc_o   (clk_soc),
    .clk_pix_o   (clk_pix),
    .clk_pix_5x_o(clk_pix_5x),
    .pll_locked_o(pll_locked),
    .clock_stub_o(clock_stub)
  );

  // ---------------------------------------------------------------------
  // Reset synchroniser + power-on stretch, replicated per distribution
  // region.
  //
  // The 486Tang port showed that Gowin does not replicate a reset net on its
  // own: one reset synchronizer output dominated the routed delay.  Keep the
  // logic identical but build eight independent synchronizer copies, all
  // clocked by clk_soc and asynchronously asserted by rst_async.  Because the
  // copies see the same clock and the same raw reset they release on the same
  // edge; only the physical net that reaches each subsystem changes.
  //
  //   rst_copy[0..3]  SoC reset copies (soc_rst + menu_hold)
  //   rst_copy[4]     memory (BSRAM/DDR3/ext SRAM) reset
  //   rst_copy[5]     SD menu / loader / media-store reset
  //   rst_copy[6]     video/UI reset
  //   rst_copy[7]     media router / drum reset
  //
  // `rst` stays as the local compatibility name used by the few top-level
  // registers and by the soc_rst OR; it is no longer handed to the large
  // subsystems directly.
  // ---------------------------------------------------------------------
  localparam int RST_COPIES = 8;
  logic [RST_COPIES-1:0] rst_copy;

  genvar rst_gi;
  generate
    for (rst_gi = 0; rst_gi < RST_COPIES; rst_gi++) begin : g_rst_sync
      (* keep = "true" *) besm6_reset_sync u_sync (
        .clk       (clk_soc),
        .rst_async (rst_async),
        .rst_o     (rst_copy[rst_gi])
      );
    end
  endgenerate

  wire rst       = rst_copy[0];   // top-level local registers / soc_rst base
  wire rst_mem   = rst_copy[4];
  wire rst_menu  = rst_copy[5];
  wire rst_video = rst_copy[6];
  wire rst_aux   = rst_copy[7];

  // ---------------------------------------------------------------------
  // FAT/.JOB menu boot gate (SD_MENU=1).
  //
  // The menu loader and the hosted SoC share one physical UART and one SD
  // card.  While the menu owns them the SoC is held in reset; at handover
  // `sd_menu_done` releases the SoC, switches the UART back to the SoC and
  // lets the media attachment edge fire once.  With SD_MENU=0 these signals
  // collapse to the legacy always-on behaviour.
  // ---------------------------------------------------------------------
  logic       sd_menu_done;
  logic       sd_menu_done_d;
  logic       sd_menu_tx;
  logic       sd_menu_media_init_done;
  logic       sd_menu_media_init_error;
  logic [1:0] sd_menu_owner;
  logic [3:0] sd_menu_loader_state;
  logic [2:0] sd_menu_menu_state;
  logic [7:0] sd_menu_job_count;
  logic [7:0] sd_menu_selected;
  logic [7:0] sd_menu_page;
  logic [8*88-1:0] sd_menu_visible_names;
  logic       sd_menu_ready;
  logic       sd_menu_error;
  logic       sd_menu_busy;

  // PS/2-derived menu pulses from the always-on video/keyboard wrapper.  They
  // are in the SoC clock domain and are ORed with the loader's own UART decode.
  logic       kbd_menu_up;
  logic       kbd_menu_down;
  logic       kbd_menu_page_up;
  logic       kbd_menu_page_down;
  logic       kbd_menu_home;
  logic       kbd_menu_end;
  logic       kbd_menu_enter;
  logic       kbd_menu_rescan;
  logic       kbd_menu_cancel;

  wire menu_hold = USE_SD_MENU && !sd_menu_done;
  wire soc_rst   = rst_copy[0] | menu_hold;
  // Four independent, functionally identical SoC reset copies.  The SoC top
  // hands a different copy to each submodule group; see besm6_soc_complete_top.
  wire [3:0] soc_rst_rep = {
    rst_copy[3] | menu_hold,
    rst_copy[2] | menu_hold,
    rst_copy[1] | menu_hold,
    rst_copy[0] | menu_hold
  };
  wire uart_rx_soc = USE_SD_MENU ? (sd_menu_done ? uart_rx_i : 1'b1)
                                 : uart_rx_i;

  // ---------------------------------------------------------------------
  // SoC core and memory profile.
  // ---------------------------------------------------------------------
  logic                    sram_req;
  logic                    sram_write;
  logic [PHYS_ADDR_W-1:0]  sram_addr;
  logic [47:0]             sram_wdata;
  logic [5:0]              sram_be;
  logic                    sram_ready;
  logic [47:0]             sram_rdata;
  logic                    sram_error;

  // Idle-cycle debug-memory port (video MEMORY page).  besm6_mem_debug_mux
  // shares the single CPU memory port and only issues a debug read when the
  // CPU is not requesting.  No second BSRAM read port is inferred.
  logic                    dbg_mem_req;
  logic [16:0]             dbg_mem_addr;
  logic                    dbg_mem_ack;
  logic [47:0]             dbg_mem_rdata;

  logic                    uart_tx;

  logic                    media_rd_req;
  logic [20:0]             media_rd_addr;
  logic                    media_rd_ready;
  logic [47:0]             media_rd_rdata;
  logic                    media_rd_error;
  logic                    media_wr_req;
  logic [20:0]             media_wr_addr;
  logic [47:0]             media_wr_wdata;
  logic                    media_wr_ready;
  logic                    media_wr_error;

  logic                    boot_done;
  logic                    boot_error;
  logic                    halt;
  logic                    trap;
  logic                    mmu_data_fault;

  // SoC observability used by the text video/UI debug page and status bar.
  logic [63:0]  soc_retired;
  logic [6:0]   soc_opcode;
  logic [1:0]   soc_stage;
  logic [47:0]  soc_a;
  logic [47:0]  soc_y;
  logic [5:0]   soc_r;
  logic [14:0]  soc_ea;
  logic [14:0]  soc_k;
  logic         soc_h;
  logic [14:0]  soc_c;
  logic         soc_c_active;
  logic [224:0] soc_m;
  logic [8:0]   soc_irq_vector;
  logic [7:0]   soc_char;
  logic         soc_char_we;
  logic         video_print_idle;
  logic         video_term_idle;
  logic         video_ready;

  // Startup CSR master: programs the UART baud divider once.
  logic        sys_req;
  logic        sys_write;
  logic [23:0] sys_addr;
  logic [47:0] sys_wdata;
  logic        sys_ready;
  logic [47:0] sys_rdata;
  logic        sys_error;

  // UART bit-period divider: round-to-nearest SoC clocks per bit.  Rounding
  // (rather than floor) slightly lowers the baud error; it is used by the
  // startup CSR writer and must match besm6_uart_key / besm6_sd_loader_top.
  localparam int UART_BAUD_EFF = (UART_BAUD < 1) ? 1 : UART_BAUD;
  localparam int UART_DIV_RAW =
      (SOC_CLK_HZ + UART_BAUD_EFF / 2) / UART_BAUD_EFF;
  localparam int UART_DIV = (UART_DIV_RAW < 1) ? 1 : UART_DIV_RAW;

  localparam logic [2:0] CFG_DELAY = 3'd0;
  localparam logic [2:0] CFG_REQ   = 3'd1;
  localparam logic [2:0] CFG_WAIT  = 3'd2;
  localparam logic [2:0] CFG_DONE  = 3'd3;
  logic [2:0]  cfg_state;
  logic [9:0]  cfg_delay_q;

  always_ff @(posedge clk_soc or posedge rst) begin
    if (rst) begin
      cfg_state   <= CFG_DELAY;
      cfg_delay_q <= 10'd0;
      sys_req     <= 1'b0;
      sys_write   <= 1'b0;
      sys_addr    <= 24'd0;
      sys_wdata   <= 48'd0;
    end else begin
      case (cfg_state)
        CFG_DELAY: begin
          sys_req <= 1'b0;
          // In SD_MENU mode the SoC (and therefore its CSR target) is held in
          // reset until the loader hands over, so stall the divider write.
          if ((cfg_delay_q == 10'd255) && !menu_hold)
            cfg_state <= CFG_REQ;
          else if (!menu_hold)
            cfg_delay_q <= cfg_delay_q + 10'd1;
        end
        CFG_REQ: begin
          sys_req   <= 1'b1;
          sys_write <= 1'b1;
          sys_addr  <= 24'hFF0B00;      // real UART CSR window
          sys_wdata <= {32'd0, UART_DIV[15:0]}; // baud divider, offset 0
          cfg_state <= CFG_WAIT;
        end
        CFG_WAIT: begin
          if (sys_ready) begin
            sys_req   <= 1'b0;
            sys_write <= 1'b0;
            cfg_state <= CFG_DONE;
          end
        end
        CFG_DONE: begin
          sys_req <= 1'b0;
        end
        default: cfg_state <= CFG_DONE;
      endcase
    end
  end

  // SD card initialisation one-shot and media attachment.
  logic [9:0] sd_start_cnt_q;
  logic       sd_start_q;
  logic       sd_started_q;
  logic       sd_init_done;
  logic       sd_init_error;
  logic       sd_init_done_d;
  logic       media_config_we;
  logic       media_present;
  logic       media_store_busy;
  logic       media_flush_done;

  always_ff @(posedge clk_soc or posedge rst) begin
    if (rst) begin
      sd_start_cnt_q <= 10'd0;
      sd_start_q     <= 1'b0;
      sd_started_q   <= 1'b0;
      sd_init_done_d <= 1'b0;
      sd_menu_done_d <= 1'b0;
    end else begin
      sd_start_q <= 1'b0;
      sd_init_done_d <= sd_init_done;
      sd_menu_done_d <= sd_menu_done;
      if (!sd_started_q) begin
        if (sd_start_cnt_q == 10'd1023) begin
          sd_start_q   <= 1'b1;
          sd_started_q <= 1'b1;
        end else begin
          sd_start_cnt_q <= sd_start_cnt_q + 10'd1;
        end
      end
    end
  end

  // The menu loader performs its own media-store init and handover re-init, so
  // the one-shot above is only used by the legacy path.  The media attachment
  // edge must fire after the menu has handed over (the SoC is in reset and
  // would otherwise miss an early sd_init_done edge).
  assign media_present   = MEDIA_PRESENT && sd_init_done &&
                           (!USE_SD_MENU || sd_menu_done);
  assign media_config_we = USE_SD_MENU
                           ? (sd_menu_done & ~sd_menu_done_d)
                           : (sd_init_done & ~sd_init_done_d);

  besm6_soc_complete_top #(
    .MEM_WORDS(MEM_WORDS),
    .PHYS_ADDR_W(PHYS_ADDR_W),
    // The Tang profile is the integration target for the paged MMU.  With
    // paging_enable_i=0 or mmu_bypass_i=1 the paged MMU's assignment_blocked
    // compatibility mode keeps the default direct/identity behavior.
    .PAGED_MMU(1'b1),
    .PIPE_CORE(PIPE_CORE),
    .ENABLE_MATH(ENABLE_MATH),
    .ENABLE_PRINT(ENABLE_PRINT),
    .ENABLE_MEDIA(ENABLE_MEDIA),
    // Time-of-day RTC divider and any other clock-derived service timing.
    .CLK_HZ(SOC_CLK_HZ)
  ) u_soc (
    .clk(clk_soc),
    .rst(soc_rst),
    .rst_repl_i(soc_rst_rep),
    .clear_i(1'b0),
    .privileged_i(1'b1),

    .boot_enable_i(1'b1),
    .boot_done_o(boot_done),
    .boot_error_o(boot_error),

    .refresh_req_i(1'b0),

    .sram_req_o(sram_req),
    .sram_write_o(sram_write),
    .sram_addr_o(sram_addr),
    .sram_wdata_o(sram_wdata),
    .sram_be_o(sram_be),
    .sram_ready_i(sram_ready),
    .sram_rdata_i(sram_rdata),
    .sram_error_i(sram_error),

    .uart_tx_o(uart_tx),
    .uart_rx_i(uart_rx_soc),

    .sys_req_i(sys_req),
    .sys_write_i(sys_write),
    .sys_addr_i(sys_addr),
    .sys_wdata_i(sys_wdata),
    .sys_be_i(6'h3F),
    .sys_size_i(2'd0),
    .sys_ready_o(sys_ready),
    .sys_rdata_o(sys_rdata),
    .sys_error_o(sys_error),

    .media_config_we_i(media_config_we),
    .media_unit_i(MEDIA_UNIT),
    .media_tape_id_i(MEDIA_TAPE_ID),
    .media_present_i(media_present),
    .media_writable_i(MEDIA_WRITABLE),

    .media_mem_rd_req_o(media_rd_req),
    .media_mem_rd_addr_o(media_rd_addr),
    .media_mem_rd_ready_i(media_rd_ready),
    .media_mem_rd_rdata_i(media_rd_rdata),
    .media_mem_rd_error_i(media_rd_error),
    .media_mem_wr_req_o(media_wr_req),
    .media_mem_wr_addr_o(media_wr_addr),
    .media_mem_wr_wdata_o(media_wr_wdata),
    .media_mem_wr_ready_i(media_wr_ready),
    .media_mem_wr_error_i(media_wr_error),

    .halt_o(halt),
    .trap_o(trap),
    .mmu_data_fault_o(mmu_data_fault),

    // Text video/UI observability.
    .retired_o(soc_retired),
    .opcode_o(soc_opcode),
    .stage_o(soc_stage),
    .a_o(soc_a),
    .y_o(soc_y),
    .r_o(soc_r),
    .effective_addr_o(soc_ea),
    .k_o(soc_k),
    .h_o(soc_h),
    .c_o(soc_c),
    .c_active_o(soc_c_active),
    .m_flat_o(soc_m),
    .irq_vector_o(soc_irq_vector),
    .char_o(soc_char),
    .char_we_o(soc_char_we),

    // Paged-MMU / swap CSR hooks.
    .paging_enable_i(paging_enable_i),
    .mmu_bypass_i(mmu_bypass_i),
    .assignment_blocked_i(assignment_blocked_i),
    .protection_blocked_i(protection_blocked_i),
    .mmu_rom_en_i(mmu_rom_en_i),
    .mmu_rom_base_i({1'b0, mmu_rom_base_i}),
    .mmu_rom_end_i({1'b0, mmu_rom_end_i}),
    .pte_we_i(pte_we_i),
    .pte_index_i(pte_index_i),
    .pte_wdata_i(pte_wdata_i),
    .pte_rdata_o(pte_rdata_o),
    .rp_we_i(rp_we_i),
    .rp_group_i(rp_group_i),
    .rp_wdata_i(rp_wdata_i),
    .rz_we_i(rz_we_i),
    .rz_group_i(rz_group_i),
    .rz_wdata_i(rz_wdata_i),
    .mmu_page_fault_o(page_fault_o),
    .mmu_page_fault_cause_o(page_fault_cause_o),
    .mmu_page_fault_addr_o(page_fault_addr_o)
  );

  assign uart_tx_o = USE_SD_MENU ? (sd_menu_done ? uart_tx : sd_menu_tx)
                                 : uart_tx;

  // ---------------------------------------------------------------------
  // Physical memory profile.
  // ---------------------------------------------------------------------
  logic [47:0] ext_dq_o;
  logic        ext_dq_oe;
  logic [47:0] ext_dq_i;

  generate
    if (MEM_PROFILE < 2) begin : g_bsram
      logic                    mem_req;
      logic                    mem_write;
      logic [PHYS_ADDR_W-1:0]  mem_addr;
      logic [47:0]             mem_wdata;
      logic                    mem_ready;
      logic [47:0]             mem_rdata;
      logic                    mem_error;

      besm6_mem_debug_mux #(
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem_mux (
        .clk          (clk_soc),
        .rst          (rst_mem),
        .cpu_req_i    (sram_req),
        .cpu_write_i  (sram_write),
        .cpu_addr_i   (sram_addr),
        .cpu_wdata_i  (sram_wdata),
        .cpu_ready_o  (sram_ready),
        .cpu_rdata_o  (sram_rdata),
        .cpu_error_o  (sram_error),
        .dbg_req_i    (dbg_mem_req),
        .dbg_addr_i   (dbg_mem_addr[PHYS_ADDR_W-1:0]),
        .dbg_ack_o    (dbg_mem_ack),
        .dbg_rdata_o  (dbg_mem_rdata),
        .mem_req_o    (mem_req),
        .mem_write_o  (mem_write),
        .mem_addr_o   (mem_addr),
        .mem_wdata_o  (mem_wdata),
        .mem_ready_i  (mem_ready),
        .mem_rdata_i  (mem_rdata),
        .mem_error_i  (mem_error)
      );

      besm6_mem_bsram #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem (
        .clk(clk_soc),
        .rst(rst_mem),
        .req_i(mem_req),
        .write_i(mem_write),
        .addr_i(mem_addr),
        .wdata_i(mem_wdata),
        .ready_o(mem_ready),
        .rdata_o(mem_rdata),
        .error_o(mem_error)
      );

      assign ddr3_a       = 14'd0;
      assign ddr3_ba      = 3'd0;
      assign ddr3_cas_n   = 1'b1;
      assign ddr3_cke     = 1'b0;
      assign ddr3_ck_p    = 1'b0;
      assign ddr3_ck_n    = 1'b1;
      assign ddr3_cs_n    = 1'b1;
      assign ddr3_ras_n   = 1'b1;
      assign ddr3_reset_n = 1'b0;
      assign ddr3_we_n    = 1'b1;
      assign ddr3_odt     = 1'b0;
      assign ddr3_dm      = 2'b00;
      assign ddr3_dq      = 16'bz;
      assign ddr3_dqs_p   = 2'bz;
      assign ddr3_dqs_n   = 2'bz;

      assign ext_sram_addr_o = 17'd0;
      assign ext_sram_dq_io  = 48'bz;
      assign ext_sram_be_n_o = 6'h3F;
      assign ext_sram_cs_n_o = 1'b1;
      assign ext_sram_oe_n_o = 1'b1;
      assign ext_sram_we_n_o = 1'b1;
    end else if (MEM_128K_BACKEND == 0) begin : g_ddr3
      besm6_mem_ddr3 #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem (
        .clk(clk_soc),
        .rst(rst_mem),
        .req_i(sram_req),
        .write_i(sram_write),
        .addr_i(sram_addr),
        .wdata_i(sram_wdata),
        .ready_o(sram_ready),
        .rdata_o(sram_rdata),
        .error_o(sram_error),
        .ddr3_a(ddr3_a),
        .ddr3_ba(ddr3_ba),
        .ddr3_cas_n(ddr3_cas_n),
        .ddr3_cke(ddr3_cke),
        .ddr3_ck_p(ddr3_ck_p),
        .ddr3_ck_n(ddr3_ck_n),
        .ddr3_cs_n(ddr3_cs_n),
        .ddr3_ras_n(ddr3_ras_n),
        .ddr3_reset_n(ddr3_reset_n),
        .ddr3_we_n(ddr3_we_n),
        .ddr3_odt(ddr3_odt),
        .ddr3_dq(ddr3_dq),
        .ddr3_dqs_p(ddr3_dqs_p),
        .ddr3_dqs_n(ddr3_dqs_n),
        .ddr3_dm(ddr3_dm)
      );

      assign ext_sram_addr_o = 17'd0;
      assign ext_sram_dq_io  = 48'bz;
      assign ext_sram_be_n_o = 6'h3F;
      assign ext_sram_cs_n_o = 1'b1;
      assign ext_sram_oe_n_o = 1'b1;
      assign ext_sram_we_n_o = 1'b1;
      // The debug word window is only offered by the on-chip BSRAM profiles;
      // external backends acknowledge immediately with zero and are
      // documented as not observable.
      assign dbg_mem_ack   = dbg_mem_req;
      assign dbg_mem_rdata = 48'd0;
    end else begin : g_extsram
      besm6_mem_extsram #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_mem (
        .clk(clk_soc),
        .rst(rst_mem),
        .req_i(sram_req),
        .write_i(sram_write),
        .addr_i(sram_addr),
        .wdata_i(sram_wdata),
        .ready_o(sram_ready),
        .rdata_o(sram_rdata),
        .error_o(sram_error),
        .sram_addr_o(ext_sram_addr_o),
        .sram_dq_o(ext_dq_o),
        .sram_dq_i(ext_dq_i),
        .sram_dq_oe_o(ext_dq_oe),
        .sram_be_n_o(ext_sram_be_n_o),
        .sram_cs_n_o(ext_sram_cs_n_o),
        .sram_oe_n_o(ext_sram_oe_n_o),
        .sram_we_n_o(ext_sram_we_n_o)
      );
      assign ext_dq_i       = ext_sram_dq_io;
      assign ext_sram_dq_io = ext_dq_oe ? ext_dq_o : 48'bz;

      assign ddr3_a       = 14'd0;
      assign ddr3_ba      = 3'd0;
      assign ddr3_cas_n   = 1'b1;
      assign ddr3_cke     = 1'b0;
      assign ddr3_ck_p    = 1'b0;
      assign ddr3_ck_n    = 1'b1;
      assign ddr3_cs_n    = 1'b1;
      assign ddr3_ras_n   = 1'b1;
      assign ddr3_reset_n = 1'b0;
      assign ddr3_we_n    = 1'b1;
      assign ddr3_odt     = 1'b0;
      assign ddr3_dm      = 2'b00;
      assign ddr3_dq      = 16'bz;
      assign ddr3_dqs_p   = 2'bz;
      assign ddr3_dqs_n   = 2'bz;
      assign dbg_mem_ack   = dbg_mem_req;
      assign dbg_mem_rdata = 48'd0;
    end
  endgenerate

  // ---------------------------------------------------------------------
  // Media: drums (BSRAM fallback / DDR3 seam) + SD dense-disk store.
  //
  // besm6_media's first 24*32768 words are the 24 drum controllers; the
  // remaining range is dense disk/tape images.  The router splits the two.
  // `besm6_drum_store` is a BSRAM fallback in this prototype; a future DDR3
  // wrapper (Gowin DDR3 Memory Controller IP) replaces it with the same
  // req/ready/addr/wdata/rdata/error word interface.  Simulation selects the
  // full behavioural drum model inside besm6_drum_store.
  // ---------------------------------------------------------------------
  logic                    drum_rd_req;
  logic [20:0]             drum_rd_addr;
  logic                    drum_rd_ready;
  logic [47:0]             drum_rd_rdata;
  logic                    drum_rd_error;
  logic                    drum_wr_req;
  logic [20:0]             drum_wr_addr;
  logic [47:0]             drum_wr_wdata;
  logic                    drum_wr_ready;
  logic                    drum_wr_error;
  logic                    drum_flush_done;

  logic                    disk_rd_req;
  logic [20:0]             disk_rd_addr;
  logic                    disk_rd_ready;
  logic [47:0]             disk_rd_rdata;
  logic                    disk_rd_error;
  logic                    disk_wr_req;
  logic [20:0]             disk_wr_addr;
  logic [47:0]             disk_wr_wdata;
  logic                    disk_wr_ready;
  logic                    disk_wr_error;
  logic                    disk_flush_done;
  logic                    disk_busy;

  besm6_media_router #(
    .MEDIA_ADDR_W(21),
    .DRUM_LIMIT(21'hC0000),
    .ROUTE_DRUMS_TO_SD(USE_SD_DRUMS)
  ) u_media_router (
    .rd_req_i(media_rd_req),
    .rd_addr_i(media_rd_addr),
    .rd_ready_o(media_rd_ready),
    .rd_rdata_o(media_rd_rdata),
    .rd_error_o(media_rd_error),
    .wr_req_i(media_wr_req),
    .wr_addr_i(media_wr_addr),
    .wr_wdata_i(media_wr_wdata),
    .wr_ready_o(media_wr_ready),
    .wr_error_o(media_wr_error),
    .drum_rd_req_o(drum_rd_req),
    .drum_rd_addr_o(drum_rd_addr),
    .drum_rd_ready_i(drum_rd_ready),
    .drum_rd_rdata_i(drum_rd_rdata),
    .drum_rd_error_i(drum_rd_error),
    .drum_wr_req_o(drum_wr_req),
    .drum_wr_addr_o(drum_wr_addr),
    .drum_wr_wdata_o(drum_wr_wdata),
    .drum_wr_ready_i(drum_wr_ready),
    .drum_wr_error_i(drum_wr_error),
    .disk_rd_req_o(disk_rd_req),
    .disk_rd_addr_o(disk_rd_addr),
    .disk_rd_ready_i(disk_rd_ready),
    .disk_rd_rdata_i(disk_rd_rdata),
    .disk_rd_error_i(disk_rd_error),
    .disk_wr_req_o(disk_wr_req),
    .disk_wr_addr_o(disk_wr_addr),
    .disk_wr_wdata_o(disk_wr_wdata),
    .disk_wr_ready_i(disk_wr_ready),
    .disk_wr_error_i(disk_wr_error)
  );

  generate
    if (!USE_SD_DRUMS) begin : g_drum_store
      besm6_drum_store #(
        .MEDIA_ADDR_W(21),
        .DRUM_WORDS(32768),
        .DRUM_BANKS(24),
        .BSRAM_BANKS(DRUM_BSRAM_BANKS),
        .ALIAS_BANKS(DRUM_ALIAS_BANKS)
      ) u_drum_store (
        .clk(clk_soc),
        .rst(rst_aux),
        .rd_req_i(drum_rd_req),
        .rd_addr_i(drum_rd_addr),
        .rd_ready_o(drum_rd_ready),
        .rd_rdata_o(drum_rd_rdata),
        .rd_error_o(drum_rd_error),
        .wr_req_i(drum_wr_req),
        .wr_addr_i(drum_wr_addr),
        .wr_wdata_i(drum_wr_wdata),
        .wr_ready_o(drum_wr_ready),
        .wr_error_o(drum_wr_error),
        .flush_i(1'b0),
        .flush_done_o(drum_flush_done)
      );
    end else begin : g_no_drum_store
      // Drums are routed to the SD store; the drum side is unused.
      assign drum_rd_ready  = 1'b0;
      assign drum_rd_rdata  = 48'd0;
      assign drum_rd_error  = 1'b1;
      assign drum_wr_ready  = 1'b0;
      assign drum_wr_error  = 1'b1;
      assign drum_flush_done = 1'b0;
    end
  endgenerate

  // ---------------------------------------------------------------------
  // SD backend selection.
  //
  // SD_MENU=1: one besm6_tang_sd_menu owns the card, the FAT/menu loader and a
  //            besm6_media_sd_store; it exposes the same disk word port.  The
  //            hosted SoC is held in reset until the loader has flushed the
  //            selected .JOB and handed the bus back (menu_done_o).
  // SD_MENU=0: legacy media-only path (single media store, or the BESM6_SIM
  //            stub).  MEDIA_* semantics and BASE_SECTOR are unchanged.
  //
  // The job image is written at DEST_WORD_BASE = drum 1.  With DRUM_ON_SD=1
  // (the Tang 60K default) the router sends drum reads back to this same SD
  // store, so the loaded image is visible to the hosted job.  With
  // DRUM_ON_SD=0 the drums live in besm6_drum_store and the menu job load is
  // not visible; keep DRUM_ON_SD=1 when SD_MENU=1.
  // ---------------------------------------------------------------------
  generate
    if (USE_SD_MENU) begin : g_sd_menu
      besm6_tang_sd_menu #(
        .CLK_HZ        (SOC_CLK_HZ),
        .UART_BAUD     (UART_BAUD),
        .BASE_SECTOR   (MEDIA_SD_BASE_SECTOR),
        .MEDIA_ADDR_W  (21),
        .DEST_WORD_BASE(21'h008000)
      ) u_sd_menu (
        .clk(clk_soc),
        .rst(rst_menu),
        .uart_rx_i(uart_rx_i),
        .uart_tx_o(sd_menu_tx),

        .ext_menu_up_i       (kbd_menu_up),
        .ext_menu_down_i     (kbd_menu_down),
        .ext_menu_page_up_i  (kbd_menu_page_up),
        .ext_menu_page_down_i(kbd_menu_page_down),
        .ext_menu_home_i     (kbd_menu_home),
        .ext_menu_end_i      (kbd_menu_end),
        .ext_menu_enter_i    (kbd_menu_enter),
        .ext_menu_rescan_i   (kbd_menu_rescan),
        .ext_menu_cancel_i   (kbd_menu_cancel),

        .media_rd_req_i  (disk_rd_req),
        .media_rd_addr_i (disk_rd_addr),
        .media_rd_ready_o(disk_rd_ready),
        .media_rd_rdata_o(disk_rd_rdata),
        .media_rd_error_o(disk_rd_error),

        .media_wr_req_i  (disk_wr_req),
        .media_wr_addr_i (disk_wr_addr),
        .media_wr_wdata_i(disk_wr_wdata),
        .media_wr_ready_o(disk_wr_ready),
        .media_wr_error_o(disk_wr_error),

        .media_flush_i     (1'b0),
        .media_flush_done_o(disk_flush_done),

        .sd_sclk_o(sd_sclk_o),
        .sd_mosi_o(sd_mosi_o),
        .sd_miso_i(sd_miso_i),
        .sd_cs_n_o(sd_cs_n_o),

        .menu_done_o       (sd_menu_done),
        .menu_error_o      (sd_menu_error),
        .menu_ready_o      (sd_menu_ready),
        .menu_job_count_o  (sd_menu_job_count),
        .menu_selected_o   (sd_menu_selected),
        .menu_page_o       (sd_menu_page),
        .menu_state_o      (sd_menu_menu_state),
        .menu_visible_names_o(sd_menu_visible_names),
        .sd_owner_o        (sd_menu_owner),
        .media_init_done_o (sd_menu_media_init_done),
        .media_init_error_o(sd_menu_media_init_error),
        .loader_state_o    (sd_menu_loader_state),
        .busy_o            (sd_menu_busy)
      );

      assign sd_init_done  = sd_menu_media_init_done;
      assign sd_init_error = sd_menu_media_init_error;
      assign disk_busy     = sd_menu_busy;
    end else begin : g_sd_legacy
      // No menu: the SoC starts immediately and the UART belongs to it.
      assign sd_menu_done             = 1'b1;
      assign sd_menu_tx               = 1'b1;
      assign sd_menu_error            = 1'b0;
      assign sd_menu_ready            = 1'b0;
      assign sd_menu_job_count        = 8'd0;
      assign sd_menu_selected         = 8'd0;
      assign sd_menu_page             = 8'd0;
      assign sd_menu_menu_state       = 3'd0;
      assign sd_menu_visible_names    = {8*88{1'b0}};
      assign sd_menu_owner            = 2'd0;
      assign sd_menu_media_init_done  = 1'b0;
      assign sd_menu_media_init_error = 1'b0;
      assign sd_menu_loader_state     = 4'd0;
      assign sd_menu_busy             = 1'b0;

      if (ENABLE_SD) begin : g_sd_store
`ifdef BESM6_SIM
      besm6_media_stub u_disk_store (
        .clk(clk_soc),
        .rst(rst_menu),
        .init_start_i(sd_start_q),
        .init_done_o(sd_init_done),
        .init_error_o(sd_init_error),
        .busy_o(disk_busy),
        .rd_req_i(disk_rd_req),
        .rd_addr_i(disk_rd_addr),
        .rd_ready_o(disk_rd_ready),
        .rd_rdata_o(disk_rd_rdata),
        .rd_error_o(disk_rd_error),
        .wr_req_i(disk_wr_req),
        .wr_addr_i(disk_wr_addr),
        .wr_wdata_i(disk_wr_wdata),
        .wr_ready_o(disk_wr_ready),
        .wr_error_o(disk_wr_error),
        .flush_i(1'b0),
        .flush_done_o(disk_flush_done),
        .sd_sclk_o(sd_sclk_o),
        .sd_mosi_o(sd_mosi_o),
        .sd_miso_i(sd_miso_i),
        .sd_cs_n_o(sd_cs_n_o)
      );
`else
      besm6_media_sd_store #(
        .MEDIA_ADDR_W(21),
        .BASE_SECTOR(MEDIA_SD_BASE_SECTOR),
        .CLK_HZ(SOC_CLK_HZ)
      ) u_disk_store (
        .clk(clk_soc),
        .rst(rst_menu),
        .init_start_i(sd_start_q),
        .init_done_o(sd_init_done),
        .init_error_o(sd_init_error),
        .busy_o(disk_busy),
        .rd_req_i(disk_rd_req),
        .rd_addr_i(disk_rd_addr),
        .rd_ready_o(disk_rd_ready),
        .rd_rdata_o(disk_rd_rdata),
        .rd_error_o(disk_rd_error),
        .wr_req_i(disk_wr_req),
        .wr_addr_i(disk_wr_addr),
        .wr_wdata_i(disk_wr_wdata),
        .wr_ready_o(disk_wr_ready),
        .wr_error_o(disk_wr_error),
        .flush_i(1'b0),
        .flush_done_o(disk_flush_done),
        .sd_sclk_o(sd_sclk_o),
        .sd_mosi_o(sd_mosi_o),
        .sd_miso_i(sd_miso_i),
        .sd_cs_n_o(sd_cs_n_o)
      );
`endif
      end else begin : g_no_sd
        assign sd_init_done    = 1'b1;
        assign sd_init_error   = 1'b0;
        assign disk_busy       = 1'b0;
        assign disk_rd_ready   = 1'b0;
        assign disk_rd_rdata   = 48'd0;
        assign disk_rd_error   = 1'b1;
        assign disk_wr_ready   = 1'b0;
        assign disk_wr_error   = 1'b1;
        assign disk_flush_done = 1'b1;
        assign sd_sclk_o       = 1'b0;
        assign sd_mosi_o       = 1'b0;
        assign sd_cs_n_o       = 1'b1;
      end
    end
  endgenerate

  assign media_store_busy  = disk_busy;
  assign media_flush_done  = disk_flush_done | drum_flush_done;

  assign sd_init_done_o  = sd_init_done;
  assign sd_init_error_o = sd_init_error;

  // ---------------------------------------------------------------------
  // Text video/UI integration (SoC clock -> pixel clock CDC inside the
  // helper) and optional TMDS wrapper.
  //
  // FAT is not parsed in the PL; "FAT OK" is the SD-ready proxy on this board
  // profile.  A future AE350/FAT owner can drive a dedicated port instead.
  // ---------------------------------------------------------------------
  generate
    if (VIDEO_ENABLE) begin : g_video_ui
      besm6_tang_video_ui #(
        .ENABLE_INPUT (ENABLE_INPUT),
        .COMPACT_PAGES(VIDEO_COMPACT),
        .WIDE128      (VIDEO_WIDE128),
        .CLK_HZ       (SOC_CLK_HZ),
        .VID_CLK_HZ   (PIX_CLK_HZ),
        .UART_BAUD    (UART_BAUD),
        .MEM_WORDS    (MEM_WORDS),
        .MEM_ADDR_W   (PHYS_ADDR_W)
      ) u_video_ui (
        .clk         (clk_soc),
        .rst         (rst_video),
        .retired_i   (soc_retired),
        .a_i         (soc_a),
        .y_i         (soc_y),
        .k_i         ({33'd0, soc_k}),
        .h_i         ({47'd0, soc_h}),
        .opcode_i    ({41'd0, soc_opcode}),
        .pte_i       ({32'd0, pte_rdata_o}),
        .m_i         (soc_m),
        .pc_i        (soc_k),
        .ea_i        (soc_ea),
        .r_i         (soc_r),
        .irq_i       (soc_irq_vector[5:0]),
        .stage_i     ({1'b0, soc_stage}),
        .c_i         (soc_c),
        .c_active_i  (soc_c_active),
        .halt_i      (halt),
        .trap_i      (trap),
        .sd_ok_i     (sd_init_done),
        .fat_ok_i    (sd_init_done & ~sd_init_error),
        .mmu_fault_i (mmu_data_fault | page_fault_o),
        .core_mode_i (PIPE_CORE),
        .print_char_i(soc_char),
        .print_we_i  (soc_char_we),
        .dbg_mem_req_o(dbg_mem_req),
        .dbg_mem_addr_o(dbg_mem_addr),
        .dbg_mem_ack_i(dbg_mem_ack),
        .dbg_mem_rdata_i(dbg_mem_rdata),
        .uart_rx_i   (uart_rx_soc),
        .key_i       (key_i),
        .ps2_clk_i   (ps2_clk_i),
        .ps2_data_i  (ps2_data_i),
        .menu_names_i    (sd_menu_visible_names),
        .menu_job_count_i(sd_menu_job_count),
        .menu_selected_i (sd_menu_selected),
        .menu_page_i     (sd_menu_page),
        .menu_state_i    (sd_menu_menu_state),
        .menu_active_i   (USE_SD_MENU && !sd_menu_done),
        .vid_clk_i   (clk_pix),
        .vid_rst_i   (rst_async),
        .pclk_o      (pclk_o),
        .hsync_o     (hsync_o),
        .vsync_o     (vsync_o),
        .de_o        (de_o),
        .rgb_o       (rgb_o),
        .page_sel_o  (page_sel_o),
        .menu_up_o       (kbd_menu_up),
        .menu_down_o     (kbd_menu_down),
        .menu_page_up_o  (kbd_menu_page_up),
        .menu_page_down_o(kbd_menu_page_down),
        .menu_home_o     (kbd_menu_home),
        .menu_end_o      (kbd_menu_end),
        .menu_enter_o    (kbd_menu_enter),
        .menu_rescan_o   (kbd_menu_rescan),
        .menu_cancel_o   (kbd_menu_cancel),
        .print_idle_o(video_print_idle),
        .term_idle_o (video_term_idle),
        .vid_ready_o (video_ready)
      );
    end else begin : g_no_video_ui
      assign pclk_o     = clk_pix;
      assign hsync_o    = 1'b1;
      assign vsync_o    = 1'b1;
      assign de_o       = 1'b0;
      assign rgb_o      = 24'd0;
      assign page_sel_o = 2'd0;
      assign kbd_menu_up        = 1'b0;
      assign kbd_menu_down      = 1'b0;
      assign kbd_menu_page_up   = 1'b0;
      assign kbd_menu_page_down = 1'b0;
      assign kbd_menu_home      = 1'b0;
      assign kbd_menu_end       = 1'b0;
      assign kbd_menu_enter     = 1'b0;
      assign kbd_menu_rescan    = 1'b0;
      assign kbd_menu_cancel    = 1'b0;
      assign video_print_idle = 1'b1;
      assign video_term_idle  = 1'b1;
      assign video_ready      = 1'b0;
      assign dbg_mem_en       = 1'b0;
      assign dbg_mem_addr     = 17'd0;
    end
  endgenerate

  generate
    if (ENABLE_HDMI) begin : g_hdmi
      besm6_hdmi_tx #(
        .PHY_IMPL(HDMI_PHY_IMPL)
      ) u_hdmi_tx (
        .pclk_i      (pclk_o),
        .pclk_5x_i   (clk_pix_5x),
        .rst_i       (rst_async),
        .de_i        (de_o),
        .hsync_i     (hsync_o),
        .vsync_i     (vsync_o),
        .rgb_i       (rgb_o),
        .tmds_d_p_o  (tmds_d_p_o),
        .tmds_d_n_o  (tmds_d_n_o),
        .tmds_clk_p_o(tmds_clk_p_o),
        .tmds_clk_n_o(tmds_clk_n_o),
        .hpd_en_o    (hpd_en_o),
        .tmds_symbol_o()
      );
    end else begin : g_no_hdmi
      assign tmds_d_p_o   = 3'd0;
      assign tmds_d_n_o   = 3'd0;
      assign tmds_clk_p_o = 1'b0;
      assign tmds_clk_n_o = 1'b0;
      assign hpd_en_o     = 1'b0;
    end
  endgenerate

  // ---------------------------------------------------------------------
  // LEDs / observability.
  // ---------------------------------------------------------------------
  logic [26:0] heartbeat_q;
  always_ff @(posedge clk_soc or posedge rst) begin
    if (rst)
      heartbeat_q <= 27'd0;
    else
      heartbeat_q <= heartbeat_q + 27'd1;
  end

  assign boot_done_o = boot_done;
  assign boot_error_o = boot_error;
  assign soc_halt_o = halt;
  assign soc_trap_o = trap;

  assign led_o[0] = boot_done;
  assign led_o[1] = boot_error;
  assign led_o[2] = heartbeat_q[26];
  assign led_o[3] = sd_init_done;
  assign led_o[4] = sd_init_error;
  assign led_o[5] = media_store_busy;
  // While the SD menu owns the boot phase, LED6/LED7 show "menu ready" and
  // "menu error" instead of the SoC halt/trap and MMU-fault flags.  They return
  // to the normal meaning at handover (or immediately when SD_MENU=0).
  assign led_o[6] = USE_SD_MENU ? (sd_menu_done ? (halt | trap) : sd_menu_ready)
                                : (halt | trap);
  assign led_o[7] = USE_SD_MENU ? (sd_menu_done ? mmu_data_fault : sd_menu_error)
                                : mmu_data_fault;

  // Card-detect/write-protect are not routed to the FPGA on this dockboard;
  // the media_present path already gates the attach.  The clock stub/lock bits
  // are kept observable for a future board status LED.
  logic unused_board;
  assign unused_board = pll_locked ^ clock_stub ^ video_print_idle ^
                        video_term_idle ^ video_ready;
endmodule

`endif  // BESM6_TANG138K_TOP_SV
