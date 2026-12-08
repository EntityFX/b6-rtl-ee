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

    // Extracode policy.  In the native build the supervisor and the hosted
    // wrapper both power up non-hosted, so every non-math extracode is routed
    // to its guest vector.  The service-present bitmap stays all ones: the
    // math sub-op policy (BESM6_MATH_HW_MASK) is the authoritative selector
    // for E50..E56 and a cleared bitmap bit would otherwise mask a compiled-in
    // sqrt/RTC service.  The hosted build keeps all services present.
    .profile_hosted_i(~NATIVE_XC),
    .sup_profile_hosted_i(~NATIVE_XC),
    .service_present_i({80{1'b1}}),
    .sup_service_present_i({80{1'b1}}),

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

