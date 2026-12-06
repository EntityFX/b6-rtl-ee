// besm6_a200t_top - pure-FPGA Artix-7 XC7A200T profile for the BESM-6 SoC.
//
// This top is the board-facing integration of:
//   * besm6_soc_complete_top (shared CPU/MMU/bus/boot/hosted/peripheral top;
//     MEM_WORDS, PHYS_ADDR_W and PAGED_MMU select the profile);
//   * besm6_mem_bsram (shared inferred 48-bit block RAM);
//   * besm6_media_sd_store + shared besm6_sd_spi (external media on SD);
//   * besm6_sd_catalog (static three-slot E57 volume catalog);
//   * a small character FIFO and console UART for the hosted *64/*71 stream.
//
// Memory configuration
// --------------------
// MEM_WORDS / PHYS_ADDR_W select the main memory and must agree:
//   32768  / 15   32K x 48 = 1.57 Mb
//   65536  / 16   64K x 48 = 3.15 Mb
//   131072 / 17  128K x 48 = 6.29 Mb
// XC7A200T has 13.1 Mb of block RAM (365 x 36Kb), so all three fit.  32K is
// the default and preserves the historical 13/13 hosted configuration.
//
// This file makes no Vivado, utilization, timing or bitstream claim.  The XDC
// pin assignments are placeholders and the SD backend is not exercised against
// a physical card here.
`ifndef BESM6_A200T_TOP_SV
`define BESM6_A200T_TOP_SV

module besm6_a200t_top #(
  // Main memory configuration (see table above).
  parameter int MEM_WORDS    = 32768,
  parameter int PHYS_ADDR_W  = 15,

  // Paged MMU integration is opt-in.  PAGED_MMU=0 keeps the shared historical
  // besm6_mmu pair and the default direct/identity path.  PAGED_MMU=1 selects
  // the shared besm6_mmu_paged pair; the board paging bundle below is then
  // authoritative.
  parameter bit PAGED_MMU    = 1'b0,

  // SD card media map.  The shared besm6_media_sd_store maps page 0 to LBA 0.
  parameter int VOLUME_SLOTS = 3,
  parameter int SD_CD_INVERT = 0,

  // Startup UART divider (SoC CSR UART at 0xFF0B00).
  parameter int CLK_HZ       = 33_000_000,
  parameter int UART_BAUD    = 115200,

  // Static E57 volume catalog.  Slot 0 is the bootstrap disk.
  parameter logic [47:0] VOL0_ID = 48'd0,
  parameter logic [47:0] VOL1_ID = 48'd0,
  parameter logic [47:0] VOL2_ID = 48'd0,
  parameter bit VOL0_PRESENT  = 1'b1,
  parameter bit VOL1_PRESENT  = 1'b0,
  parameter bit VOL2_PRESENT  = 1'b0,
  parameter bit VOL0_WRITABLE = 1'b1,
  parameter bit VOL1_WRITABLE = 1'b0,
  parameter bit VOL2_WRITABLE = 1'b0,

  // Console UART divider (clk cycles per bit).  Default 33 MHz / 115200.
  parameter int CONSOLE_BAUD_DIV = 286
) (
  input  logic        clk,
  input  logic        rst_n_i,
  input  logic        flush_i,

  // Board console.  uart_tx_o is the SoC's CSR UART; console_tx_o is the
  // hosted *64/*71 character stream.  Both are 8N1 at the configured divider.
  output logic        uart_tx_o,
  input  logic        uart_rx_i,
  output logic        console_tx_o,

  // SD card in SPI mode (shared besm6_sd_spi names).
  output logic        sd_cs_n_o,
  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  input  logic        sd_cd_i,

  // Reserved paged-MMU / RP-RZ / swap CSR bundle.  These follow the shared
  // besm6_soc_complete_top ports (same contract as the Tang profile).  They
  // default to the direct/identity profile; PTE/RP/RZ writes are opt-in.
  // The XDC leaves this bundle to a future board/debug header.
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
  output logic        mmu_page_fault_o,
  output logic [2:0]  mmu_page_fault_cause_o,
  output logic [14:0] mmu_page_fault_addr_o,

  // Status LEDs.
  output logic [3:0]  led_o
);
  localparam int SD_MEDIA_ADDR_W = 21;
  localparam int UART_DIV = (CLK_HZ / (UART_BAUD < 1 ? 1 : UART_BAUD)) < 1
                            ? 1 : (CLK_HZ / (UART_BAUD < 1 ? 1 : UART_BAUD));

  // ---------------------------------------------------------------------
  // Reset and simple input synchronization.
  // ---------------------------------------------------------------------
  logic [1:0] rst_sync_q;
  logic [1:0] flush_sync_q;
  logic       rst;
  logic       flush_sync;

  always_ff @(posedge clk or negedge rst_n_i) begin
    if (!rst_n_i) begin
      rst_sync_q  <= 2'b00;
      flush_sync_q<= 2'b00;
    end else begin
      rst_sync_q  <= {rst_sync_q[0], 1'b1};
      flush_sync_q<= {flush_sync_q[0], flush_i};
    end
  end
  assign rst        = ~rst_sync_q[1];
  assign flush_sync = flush_sync_q[1];

  // ---------------------------------------------------------------------
  // SoC boundary nets.
  // ---------------------------------------------------------------------
  logic        clear_i;
  logic        privileged_i;
  logic        boot_enable_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;
  logic        boot_done_o;
  logic        boot_error_o;
  logic        boot_copy_busy_o;
  logic        boot_copy_done_o;
  logic [14:0] boot_reset_k_o;
  logic        boot_reset_h_o;
  logic        boot_overlay_en_o;
  logic        boot_ov_hit_o;
  logic [47:0] boot_ov_rdata_o;
  logic        service_boot_mode_o;

  logic        refresh_req_i;
  logic        refresh_ack_o;

  logic        sram_req_o;
  logic        sram_write_o;
  logic [PHYS_ADDR_W-1:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i;
  logic [47:0] sram_rdata_i;
  logic        sram_error_i;

  logic        dram_refresh_busy_i;
  logic [8:0]  page_index_o;
  logic        page_fault_o;
  logic        write_error_o;

  logic        sys_req_i;
  logic        sys_write_i;
  logic [23:0] sys_addr_i;
  logic [47:0] sys_wdata_i;
  logic [5:0]  sys_be_i;
  logic [1:0]  sys_size_i;
  logic        sys_ready_o;
  logic [47:0] sys_rdata_o;
  logic        sys_error_o;

  logic [7:0]  irq_mask_i;
  logic        irq_ack_o;
  logic [7:0]  irq_pending_o;
  logic [2:0]  irq_index_o;
  logic        irq_valid_o;
  logic [8:0]  irq_vector_o;
  logic        irq_supervisor_o;
  logic [14:0] irq_return_k_o;
  logic        irq_return_h_o;
  logic        periph_irq_o;
  logic [8:0]  periph_irq_vector_o;
  logic [3:0]  periph_sel_o;
  logic        periph_busy_o;

  logic        sup_profile_hosted_o;
  logic        sup_privileged_o;
  logic        sup_saved_privileged_o;
  logic [1:0]  sup_mode_o;
  logic [14:0] sup_saved_flags_o;
  logic [14:0] sup_m26_o;
  logic [14:0] sup_m27_o;
  logic [14:0] sup_status_o;
  logic        sup_ret_o;
  logic        sup_xc_vector_valid_o;
  logic [8:0]  sup_xc_vector_o;
  logic        sup_service_select_o;
  logic        sup_xc_trap_o;
  logic [79:0] sup_service_present_o;
  logic [2:0]  sup_fault_count_o;
  logic        sup_fault_overflow_o;
  logic [3:0]  sup_fault_last_code_o;

  logic        mmu_supervisor_i;
  logic        mmu_csr_we_i;
  logic [5:0]  mmu_csr_addr_i;
  logic [12:0] mmu_csr_wdata_i;
  logic [PHYS_ADDR_W-1:0] mmu_fetch_paddr_o;
  logic [23:0] mmu_fetch_sys_addr_o;
  logic        mmu_fetch_fault_o;
  logic [2:0]  mmu_fetch_fault_code_o;
  logic [PHYS_ADDR_W-1:0] mmu_data_paddr_o;
  logic [23:0] mmu_data_sys_addr_o;
  logic        mmu_data_fault_o;
  logic [2:0]  mmu_data_fault_code_o;
  logic        mmu_fault_o;
  logic [2:0]  mmu_fault_code_o;
  logic        mmu_last_fault_o;
  logic [2:0]  mmu_last_fault_code_o;
  logic        mmu_fetch_active_o;
  logic        mmu_data_active_o;
  logic        mmu_active_o;

  logic        print_deferred_i;
  logic        print_finish_now_i;
  logic        print_finished_o;
  logic [7:0]  char_o;
  logic        char_we_o;

  logic        media_config_we_i;
  logic [5:0]  media_unit_i;
  logic [47:0] media_tape_id_i;
  logic        media_present_i;
  logic        media_writable_i;

  logic        volume_query_req_o;
  logic [1:0]  volume_query_index_o;
  logic        volume_query_ack_i;
  logic [47:0] volume_query_id_i;
  logic        volume_query_present_i;
  logic        volume_query_writable_i;
  logic [1:0]  volume_attach_index_o;
  logic [5:0]  volume_attach_unit_o;
  logic        volume_attach_writable_o;

  logic        file_req_o;
  logic [1:0]  file_op_o;
  logic [47:0] file_disc_o;
  logic [47:0] file_name_o;
  logic [5:0]  file_unit_o;
  logic [28:0] file_index_o;
  logic [13:0] file_zones_o;
  logic        file_write_o;
  logic        file_ack_i;
  logic [28:0] file_offset_i;
  logic [5:0]  file_error_i;
  logic [1:0]  file_slot_i;
  logic        file_slot_valid_i;
  logic [8:0]  file_slot_zones_i;
  logic        release_pulse_o;
  logic [47:0] release_mask_o;
  logic        attach_pulse_o;
  logic [47:0] attach_mask_o;
  logic [5:0]  attach_unit_o;
  logic [1:0]  attach_slot_o;
  logic        attach_writable_o;
  logic [1:0]  attach_kind_o;
  logic        attach_zero_o;

  logic        media_mem_rd_req_o;
  logic [20:0] media_mem_rd_addr_o;
  logic        media_mem_rd_ready_i;
  logic [47:0] media_mem_rd_rdata_i;
  logic        media_mem_rd_error_i;
  logic        media_mem_wr_req_o;
  logic [20:0] media_mem_wr_addr_o;
  logic [47:0] media_mem_wr_wdata_o;
  logic        media_mem_wr_ready_i;
  logic        media_mem_wr_error_i;

  // ---------------------------------------------------------------------
  // Main memory.
  // ---------------------------------------------------------------------
  besm6_mem_bsram #(
    .WORDS(MEM_WORDS),
    .ADDR_W(PHYS_ADDR_W)
  ) u_mem (
    .clk(clk),
    .rst(rst),
    .req_i(sram_req_o),
    .write_i(sram_write_o),
    .addr_i(sram_addr_o),
    .wdata_i(sram_wdata_o),
    .ready_o(sram_ready_i),
    .rdata_o(sram_rdata_i),
    .error_o(sram_error_i)
  );

  // ---------------------------------------------------------------------
  // Shared SD media backend: besm6_media_sd_store owns besm6_sd_spi and the
  // 12-sector (1024-word) page cache.  Page 0 maps to card sector 0.
  // ---------------------------------------------------------------------
  logic        card_present;
  logic        sd_start_q;
  logic        sd_started_q;
  logic [9:0]  sd_start_cnt_q;
  logic        sd_init_done;
  logic        sd_init_error;
  logic        store_busy;
  logic        store_flush_done;

  assign card_present = SD_CD_INVERT ? ~sd_cd_i : sd_cd_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      sd_start_cnt_q <= 10'd0;
      sd_start_q     <= 1'b0;
      sd_started_q   <= 1'b0;
    end else begin
      sd_start_q <= 1'b0;
      if (!sd_started_q && card_present) begin
        if (sd_start_cnt_q == 10'd1023) begin
          sd_start_q   <= 1'b1;
          sd_started_q <= 1'b1;
        end else begin
          sd_start_cnt_q <= sd_start_cnt_q + 10'd1;
        end
      end
    end
  end

  besm6_media_sd_store #(
    .MEDIA_ADDR_W(SD_MEDIA_ADDR_W)
  ) u_media_store (
    .clk(clk),
    .rst(rst),
    .init_start_i(sd_start_q),
    .init_done_o(sd_init_done),
    .init_error_o(sd_init_error),
    .busy_o(store_busy),
    .rd_req_i(media_mem_rd_req_o),
    .rd_addr_i(media_mem_rd_addr_o),
    .rd_ready_o(media_mem_rd_ready_i),
    .rd_rdata_o(media_mem_rd_rdata_i),
    .rd_error_o(media_mem_rd_error_i),
    .wr_req_i(media_mem_wr_req_o),
    .wr_addr_i(media_mem_wr_addr_o),
    .wr_wdata_i(media_mem_wr_wdata_o),
    .wr_ready_o(media_mem_wr_ready_i),
    .wr_error_o(media_mem_wr_error_i),
    .flush_i(flush_sync),
    .flush_done_o(store_flush_done),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o)
  );

  // ---------------------------------------------------------------------
  // E57 volume/file catalog.
  // ---------------------------------------------------------------------
  besm6_sd_catalog #(
    .VOLUME_SLOTS(VOLUME_SLOTS),
    .VOL0_ID(VOL0_ID),
    .VOL1_ID(VOL1_ID),
    .VOL2_ID(VOL2_ID),
    .VOL0_PRESENT(VOL0_PRESENT),
    .VOL1_PRESENT(VOL1_PRESENT),
    .VOL2_PRESENT(VOL2_PRESENT),
    .VOL0_WRITABLE(VOL0_WRITABLE),
    .VOL1_WRITABLE(VOL1_WRITABLE),
    .VOL2_WRITABLE(VOL2_WRITABLE)
  ) u_catalog (
    .volume_query_req_i(volume_query_req_o),
    .volume_query_index_i(volume_query_index_o),
    .volume_query_ack_o(volume_query_ack_i),
    .volume_query_id_o(volume_query_id_i),
    .volume_query_present_o(volume_query_present_i),
    .volume_query_writable_o(volume_query_writable_i),
    .file_req_i(file_req_o),
    .file_op_i(file_op_o),
    .file_disc_i(file_disc_o),
    .file_name_i(file_name_o),
    .file_unit_i(file_unit_o),
    .file_index_i(file_index_o),
    .file_zones_i(file_zones_o),
    .file_write_i(file_write_o),
    .file_ack_o(file_ack_i),
    .file_offset_o(file_offset_i),
    .file_error_o(file_error_i),
    .file_slot_o(file_slot_i),
    .file_slot_valid_o(file_slot_valid_i),
    .file_slot_zones_o(file_slot_zones_i),
    .release_pulse_i(release_pulse_o),
    .release_mask_i(release_mask_o),
    .attach_pulse_i(attach_pulse_o),
    .attach_mask_i(attach_mask_o)
  );

  // ---------------------------------------------------------------------
  // One-time device-side media configuration after reset: attach slot 0
  // (bootstrap disk) as disk unit 24.  The static catalog remains
  // authoritative for E57 ASSIGN.
  // ---------------------------------------------------------------------
  logic [3:0] cfg_cnt_q;
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      cfg_cnt_q         <= 4'd0;
      media_config_we_i <= 1'b0;
    end else begin
      media_config_we_i <= 1'b0;
      if (cfg_cnt_q < 4'd12) begin
        cfg_cnt_q <= cfg_cnt_q + 4'd1;
        if (cfg_cnt_q == 4'd4)
          media_config_we_i <= 1'b1;
      end
    end
  end

  assign media_unit_i     = 6'd24;
  assign media_tape_id_i  = VOL0_ID;
  assign media_present_i  = VOL0_PRESENT;
  assign media_writable_i = VOL0_WRITABLE;

  // ---------------------------------------------------------------------
  // SoC.
  // ---------------------------------------------------------------------
  assign clear_i            = 1'b0;
  assign privileged_i       = 1'b0;
  assign boot_enable_i      = 1'b1;
  assign boot_load_i        = 1'b0;
  assign boot_k_i           = 15'd0;
  assign boot_h_i           = 1'b0;
  assign refresh_req_i      = 1'b0;
  assign dram_refresh_busy_i= 1'b0;
  assign sys_be_i           = 6'h3F;
  assign sys_size_i         = 2'd0;
  assign irq_mask_i         = 8'hFF;
  assign mmu_supervisor_i   = 1'b0;
  assign mmu_csr_we_i       = 1'b0;
  assign mmu_csr_addr_i     = 6'd0;
  assign mmu_csr_wdata_i    = 13'd0;
  assign print_deferred_i   = 1'b0;
  assign print_finish_now_i = 1'b0;

  // Startup CSR master: program the real UART baud divider once (0xFF0B00).
  localparam logic [1:0] CFG_DELAY = 2'd0;
  localparam logic [1:0] CFG_REQ   = 2'd1;
  localparam logic [1:0] CFG_WAIT  = 2'd2;
  localparam logic [1:0] CFG_DONE  = 2'd3;
  logic [1:0] cfg_state_q;
  logic [9:0] cfg_delay_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      cfg_state_q <= CFG_DELAY;
      cfg_delay_q <= 10'd0;
      sys_req_i   <= 1'b0;
      sys_write_i <= 1'b0;
      sys_addr_i  <= 24'd0;
      sys_wdata_i <= 48'd0;
    end else begin
      case (cfg_state_q)
        CFG_DELAY: begin
          sys_req_i <= 1'b0;
          if (cfg_delay_q == 10'd255)
            cfg_state_q <= CFG_REQ;
          else
            cfg_delay_q <= cfg_delay_q + 10'd1;
        end
        CFG_REQ: begin
          sys_req_i   <= 1'b1;
          sys_write_i <= 1'b1;
          sys_addr_i  <= 24'hFF0B00;
          sys_wdata_i <= {32'd0, UART_DIV[15:0]};
          cfg_state_q <= CFG_WAIT;
        end
        CFG_WAIT: begin
          if (sys_ready_o) begin
            sys_req_i   <= 1'b0;
            sys_write_i <= 1'b0;
            cfg_state_q <= CFG_DONE;
          end
        end
        default: sys_req_i <= 1'b0;
      endcase
    end
  end

  besm6_soc_complete_top #(
    .MEM_WORDS(MEM_WORDS),
    .PHYS_ADDR_W(PHYS_ADDR_W),
    .PAGED_MMU(PAGED_MMU),
    .CLK_HZ(CLK_HZ)
  ) u_soc (
    .clk(clk),
    .rst(rst),
    .rst_repl_i({4{rst}}),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_enable_i(boot_enable_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .boot_done_o(boot_done_o),
    .boot_error_o(boot_error_o),
    .boot_copy_busy_o(boot_copy_busy_o),
    .boot_copy_done_o(boot_copy_done_o),
    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_overlay_en_o(boot_overlay_en_o),
    .boot_ov_hit_o(boot_ov_hit_o),
    .boot_ov_rdata_o(boot_ov_rdata_o),
    .service_boot_mode_o(service_boot_mode_o),

    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),

    .dram_refresh_busy_i(dram_refresh_busy_i),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o),

    .sys_req_i(sys_req_i),
    .sys_write_i(sys_write_i),
    .sys_addr_i(sys_addr_i),
    .sys_wdata_i(sys_wdata_i),
    .sys_be_i(sys_be_i),
    .sys_size_i(sys_size_i),
    .sys_ready_o(sys_ready_o),
    .sys_rdata_o(sys_rdata_o),
    .sys_error_o(sys_error_o),

    .uart_tx_o(uart_tx_o),
    .uart_rx_i(uart_rx_i),

    .irq_mask_i(irq_mask_i),
    .irq_ack_o(irq_ack_o),
    .irq_pending_o(irq_pending_o),
    .irq_index_o(irq_index_o),
    .irq_valid_o(irq_valid_o),
    .irq_vector_o(irq_vector_o),
    .irq_supervisor_o(irq_supervisor_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),
    .periph_irq_o(periph_irq_o),
    .periph_irq_vector_o(periph_irq_vector_o),
    .periph_sel_o(periph_sel_o),
    .periph_busy_o(periph_busy_o),

    .sup_profile_hosted_i(1'b1),
    .sup_service_present_i({80{1'b1}}),
    .sup_profile_hosted_o(sup_profile_hosted_o),
    .sup_privileged_o(sup_privileged_o),
    .sup_saved_privileged_o(sup_saved_privileged_o),
    .sup_mode_o(sup_mode_o),
    .sup_saved_flags_o(sup_saved_flags_o),
    .sup_m26_o(sup_m26_o),
    .sup_m27_o(sup_m27_o),
    .sup_status_o(sup_status_o),
    .sup_ret_o(sup_ret_o),
    .sup_xc_vector_valid_o(sup_xc_vector_valid_o),
    .sup_xc_vector_o(sup_xc_vector_o),
    .sup_service_select_o(sup_service_select_o),
    .sup_xc_trap_o(sup_xc_trap_o),
    .sup_service_present_o(sup_service_present_o),
    .sup_fault_count_o(sup_fault_count_o),
    .sup_fault_overflow_o(sup_fault_overflow_o),
    .sup_fault_last_code_o(sup_fault_last_code_o),

    .mmu_bypass_i(mmu_bypass_i),
    .mmu_supervisor_i(mmu_supervisor_i),
    .mmu_csr_we_i(mmu_csr_we_i),
    .mmu_csr_addr_i(mmu_csr_addr_i),
    .mmu_csr_wdata_i(mmu_csr_wdata_i),
    .mmu_rom_en_i(mmu_rom_en_i),
    .mmu_rom_base_i({1'b0, mmu_rom_base_i}),
    .mmu_rom_end_i({1'b0, mmu_rom_end_i}),
    .mmu_fetch_paddr_o(mmu_fetch_paddr_o),
    .mmu_fetch_sys_addr_o(mmu_fetch_sys_addr_o),
    .mmu_fetch_fault_o(mmu_fetch_fault_o),
    .mmu_fetch_fault_code_o(mmu_fetch_fault_code_o),
    .mmu_data_paddr_o(mmu_data_paddr_o),
    .mmu_data_sys_addr_o(mmu_data_sys_addr_o),
    .mmu_data_fault_o(mmu_data_fault_o),
    .mmu_data_fault_code_o(mmu_data_fault_code_o),
    .mmu_fault_o(mmu_fault_o),
    .mmu_fault_code_o(mmu_fault_code_o),
    .mmu_last_fault_o(mmu_last_fault_o),
    .mmu_last_fault_code_o(mmu_last_fault_code_o),
    .mmu_fetch_active_o(mmu_fetch_active_o),
    .mmu_data_active_o(mmu_data_active_o),
    .mmu_active_o(mmu_active_o),

    // Paged-MMU / swap hooks (shared bundle; reset direct/identity).
    .paging_enable_i(paging_enable_i),
    .assignment_blocked_i(assignment_blocked_i),
    .protection_blocked_i(protection_blocked_i),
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
    .mmu_page_fault_o(mmu_page_fault_o),
    .mmu_page_fault_cause_o(mmu_page_fault_cause_o),
    .mmu_page_fault_addr_o(mmu_page_fault_addr_o),

    .profile_hosted_i(1'b1),
    .service_present_i({80{1'b1}}),
    .print_deferred_i(print_deferred_i),
    .print_finish_now_i(print_finish_now_i),
    .print_finished_o(print_finished_o),
    .char_o(char_o),
    .char_we_o(char_we_o),

    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i),
    .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i),
    .media_writable_i(media_writable_i),

    .volume_query_req_o(volume_query_req_o),
    .volume_query_index_o(volume_query_index_o),
    .volume_query_ack_i(volume_query_ack_i),
    .volume_query_id_i(volume_query_id_i),
    .volume_query_present_i(volume_query_present_i),
    .volume_query_writable_i(volume_query_writable_i),
    .volume_attach_index_o(volume_attach_index_o),
    .volume_attach_unit_o(volume_attach_unit_o),
    .volume_attach_writable_o(volume_attach_writable_o),

    .file_req_o(file_req_o),
    .file_op_o(file_op_o),
    .file_disc_o(file_disc_o),
    .file_name_o(file_name_o),
    .file_unit_o(file_unit_o),
    .file_index_o(file_index_o),
    .file_zones_o(file_zones_o),
    .file_write_o(file_write_o),
    .file_ack_i(file_ack_i),
    .file_offset_i(file_offset_i),
    .file_error_i(file_error_i),
    .file_slot_i(file_slot_i),
    .file_slot_valid_i(file_slot_valid_i),
    .file_slot_zones_i(file_slot_zones_i),
    .release_pulse_o(release_pulse_o),
    .release_mask_o(release_mask_o),
    .attach_pulse_o(attach_pulse_o),
    .attach_mask_o(attach_mask_o),
    .attach_unit_o(attach_unit_o),
    .attach_slot_o(attach_slot_o),
    .attach_writable_o(attach_writable_o),
    .attach_kind_o(attach_kind_o),
    .attach_zero_o(attach_zero_o),

    .media_mem_rd_req_o(media_mem_rd_req_o),
    .media_mem_rd_addr_o(media_mem_rd_addr_o),
    .media_mem_rd_ready_i(media_mem_rd_ready_i),
    .media_mem_rd_rdata_i(media_mem_rd_rdata_i),
    .media_mem_rd_error_i(media_mem_rd_error_i),
    .media_mem_wr_req_o(media_mem_wr_req_o),
    .media_mem_wr_addr_o(media_mem_wr_addr_o),
    .media_mem_wr_wdata_o(media_mem_wr_wdata_o),
    .media_mem_wr_ready_i(media_mem_wr_ready_i),
    .media_mem_wr_error_i(media_mem_wr_error_i)
  );

  // ---------------------------------------------------------------------
  // Hosted *64/*71 character stream -> console FIFO -> console UART.
  // ---------------------------------------------------------------------
  localparam int FIFO_DEPTH = 16;
  logic [7:0]  fifo_mem [0:FIFO_DEPTH-1];
  logic [4:0]  fifo_wr_q;
  logic [4:0]  fifo_rd_q;
  logic [4:0]  fifo_count_q;
  logic [7:0]  fifo_tx_data_q;
  logic        fifo_tx_start_q;
  logic        console_tx_ready;
  logic [7:0]  console_tx_data;
  logic        console_tx_start;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      fifo_wr_q      <= 5'd0;
      fifo_rd_q      <= 5'd0;
      fifo_count_q   <= 5'd0;
      fifo_tx_data_q <= 8'd0;
      fifo_tx_start_q<= 1'b0;
    end else begin
      if (fifo_tx_start_q)
        fifo_tx_start_q <= 1'b0;

      if (char_we_o && (fifo_count_q < FIFO_DEPTH)) begin
        fifo_mem[fifo_wr_q[3:0]] <= char_o;
        fifo_wr_q    <= fifo_wr_q + 5'd1;
        fifo_count_q <= fifo_count_q + 5'd1;
      end

      if (!fifo_tx_start_q && (fifo_count_q != 5'd0) &&
          console_tx_ready) begin
        fifo_tx_data_q  <= fifo_mem[fifo_rd_q[3:0]];
        fifo_tx_start_q <= 1'b1;
        fifo_rd_q       <= fifo_rd_q + 5'd1;
        fifo_count_q    <= fifo_count_q - 5'd1;
      end
    end
  end

  assign console_tx_start = fifo_tx_start_q;
  assign console_tx_data  = fifo_tx_data_q;

  localparam logic [15:0] CONSOLE_DIV = CONSOLE_BAUD_DIV;

  besm6_uart #(
    .DIV_W(16)
  ) u_console (
    .clk(clk),
    .rst(rst),
    .clear_i(1'b0),
    .baud_div_i(CONSOLE_DIV),
    .tx_start_i(console_tx_start),
    .tx_data_i(console_tx_data),
    .tx_o(console_tx_o),
    .tx_ready_o(console_tx_ready),
    .tx_busy_o(),
    .rx_i(1'b1),
    .rx_data_o(),
    .rx_valid_o(),
    .rx_busy_o(),
    .rx_frame_error_o(),
    .status_o()
  );

  // ---------------------------------------------------------------------
  // Status LEDs (active high).
  // ---------------------------------------------------------------------
  always_comb begin
    led_o[0] = boot_done_o;
    led_o[1] = sd_init_done & card_present;
    led_o[2] = sd_init_error | boot_error_o | page_fault_o |
               mmu_page_fault_o;
    led_o[3] = store_busy;
  end

endmodule

`endif  // BESM6_A200T_TOP_SV
