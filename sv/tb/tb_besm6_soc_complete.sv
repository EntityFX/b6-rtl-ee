// tb_besm6_soc_complete -- directed integration test for the unified SoC top.
//
// Four scenarios exercise all four proven slices in one top:
//
//   1. cold boot: the ROM copy writes all 21 MONSYS bootstrap words through
//      the service bus, the CPU is held until copy+drain, is released at
//      K=1032/H=0 with the overlay off, and its first fetch from SRAM is
//      48'h1A7FFB038602;
//   2. hosted services: hello.mem (loaded from +MEM=) runs through
//      besm6_xc_wrapper, prints the GOST bytes 2D 42 FE, and halts at
//      K=0o1001/H=1;
//   3. MMU: page 0 is mapped identity, then data pages 1/2 are remapped; a
//      load/store pair observes the translated physical words and leaves the
//      virtual decoys untouched;
//   4. timer/IRQ: the real timer is programmed through the sys_* CSR master
//      (compare + control), its compare IRQ travels through the bridge into
//      the SoC irq controller, and the CPU acknowledges exactly one interrupt
//      at vector 0x141 and returns to its self-loop.
//
// The top starts in internal-boot mode for scenario 1 and in external
// direct-entry mode for scenarios 2-4, so a preloaded image can be run without
// the ROM copy overwriting the reset vector region.
`ifndef TB_BESM6_SOC_COMPLETE_SV
`define TB_BESM6_SOC_COMPLETE_SV

module tb_besm6_soc_complete;
  localparam logic [47:0] FIRST_LOADER = 48'h1A7FFB038602;

  localparam logic [23:0] IRQ    = 24'hFF0100;
  localparam logic [23:0] TPORT  = 24'hFF0C00;
  localparam logic [23:0] DBG    = 24'hFF0500;

  // Short instruction half: {6'b0, opcode[5:0], address[11:0]}.
  // Long instruction half:  {4'b0, 1'b1, opcode[3:0], address[14:0]}.
  localparam logic [23:0] H_XTA_400  = 24'h008400;  // XTA 0x400
  localparam logic [23:0] H_ATX_800  = 24'h000800;  // ATX 0x800
  localparam logic [23:0] H_STOP     = 24'h0D8000;  // STOP

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  // DUT ports.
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
  logic [14:0] sram_addr_o;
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

  logic        uart_tx_o;
  logic        uart_rx_i;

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
  logic        sup_xc_vector_valid_o;
  logic [8:0]  sup_xc_vector_o;
  logic        sup_service_select_o;
  logic        sup_xc_trap_o;
  logic [79:0] sup_service_present_o;
  logic [2:0]  sup_fault_count_o;
  logic        sup_fault_overflow_o;
  logic [3:0]  sup_fault_last_code_o;

  logic        mmu_bypass_i;
  logic        mmu_supervisor_i;
  logic        mmu_csr_we_i;
  logic [5:0]  mmu_csr_addr_i;
  logic [12:0] mmu_csr_wdata_i;
  logic        mmu_rom_en_i;
  logic [5:0]  mmu_rom_base_i;
  logic [5:0]  mmu_rom_end_i;
  logic [14:0] mmu_fetch_paddr_o;
  logic [23:0] mmu_fetch_sys_addr_o;
  logic        mmu_fetch_fault_o;
  logic [2:0]  mmu_fetch_fault_code_o;
  logic [14:0] mmu_data_paddr_o;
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

  logic        profile_hosted_i;
  logic [79:0] service_present_i;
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

  logic        dbg_arm_valid_o;
  logic [14:0] dbg_arm_xfer_o;
  logic [1:0]  dbg_arm_mode_o;
  logic [14:0] dbg_arm_watch_o;
  logic [14:0] dbg_arm_cont_o;
  logic        dbg_arm_print_o;
  logic [14:0] dbg_prev_abort_o;
  logic        dbg_fetch_armed_o;
  logic        dbg_mem_armed_o;
  logic [1:0]  dbg_mode_o;
  logic [14:0] dbg_watch_addr_o;
  logic        dbg_hit_o;
  logic [14:0] dbg_hit_cont_o;

  logic        xc_req_o;
  logic [6:0]  xc_opcode_o;
  logic [14:0] xc_ea_o;
  logic [14:0] xc_m14_o;
  logic [47:0] xc_a_o;
  logic [5:0]  xc_r_o;
  logic [14:0] xc_return_k_o;
  logic        xc_return_h_o;
  logic        xc_supervisor_o;
  logic        xc_privileged_o;
  logic        xc_service_o;
  logic        xc_vector_valid_o;
  logic [8:0]  xc_vector_o;

  logic        commit_o;
  logic        halt_o;
  logic        trap_o;
  logic        unsupported_o;
  logic        valid_o;
  logic        hold_o;
  logic [63:0] retired_o;
  logic [6:0]  opcode_o;
  logic [1:0]  stage_o;
  logic [47:0] a_o;
  logic [47:0] y_o;
  logic [5:0]  r_o;
  logic [14:0] k_o;
  logic        h_o;
  logic [14:0] c_o;
  logic        c_active_o;
  logic [14:0] ea_o;
  logic [14:0] effective_addr_o;
  logic [224:0] m_flat_o;

  // One-cycle synchronous 32K x 48 SRAM, same model as the other SoC tests.
  logic [47:0] mem [0:32767];
  logic        sram_ready_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      sram_ready_q <= 1'b0;
    else
      sram_ready_q <= sram_req_o;
  end

  assign sram_ready_i = sram_ready_q;
  assign sram_rdata_i = mem[sram_addr_o];
  assign sram_error_i = 1'b0;

  // The independent ROM fetch view relies on the CPU's phase contract:
  // fetch and operand requests must never be active simultaneously.
  always @(posedge clk) begin
    if (!rst && dut.cpu_fetch_req && dut.cpu_mem_req) begin
      $display("COMPLETE_FAIL simultaneous fetch and operand requests");
      $fatal(1);
    end
  end

  always_ff @(posedge clk) begin
    if (!rst && sram_req_o && sram_write_o && sram_ready_i)
      mem[sram_addr_o] <= sram_wdata_o;
  end

  // Device-side media maintenance port (unused here).
  logic        media_we_i;
  logic [1:0]  media_sel_i;
  logic [18:0] media_addr_i;
  logic [47:0] media_wdata_i;
  logic [47:0] media_rdata_i;

  besm6_media_mem_sim u_media_mem (
    .clk(clk),
    .rst(rst),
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
    .media_we_i(media_we_i),
    .media_sel_i(media_sel_i),
    .media_drum_unit_i(media_unit_i),
    .media_addr_i(media_addr_i),
    .media_wdata_i(media_wdata_i),
    .media_rdata_o(media_rdata_i)
  );

  // ---------------------------------------------------------------------
  // DUT.
  // ---------------------------------------------------------------------
  besm6_soc_complete_top dut (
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
    .mmu_rom_base_i(mmu_rom_base_i),
    .mmu_rom_end_i(mmu_rom_end_i),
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
    .profile_hosted_i(profile_hosted_i),
    .service_present_i(service_present_i),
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
    .media_mem_rd_req_o(media_mem_rd_req_o),
    .media_mem_rd_addr_o(media_mem_rd_addr_o),
    .media_mem_rd_ready_i(media_mem_rd_ready_i),
    .media_mem_rd_rdata_i(media_mem_rd_rdata_i),
    .media_mem_rd_error_i(media_mem_rd_error_i),
    .media_mem_wr_req_o(media_mem_wr_req_o),
    .media_mem_wr_addr_o(media_mem_wr_addr_o),
    .media_mem_wr_wdata_o(media_mem_wr_wdata_o),
    .media_mem_wr_ready_i(media_mem_wr_ready_i),
    .media_mem_wr_error_i(media_mem_wr_error_i),
    .dbg_arm_valid_o(dbg_arm_valid_o),
    .dbg_arm_xfer_o(dbg_arm_xfer_o),
    .dbg_arm_mode_o(dbg_arm_mode_o),
    .dbg_arm_watch_o(dbg_arm_watch_o),
    .dbg_arm_cont_o(dbg_arm_cont_o),
    .dbg_arm_print_o(dbg_arm_print_o),
    .dbg_prev_abort_o(dbg_prev_abort_o),
    .dbg_fetch_armed_o(dbg_fetch_armed_o),
    .dbg_mem_armed_o(dbg_mem_armed_o),
    .dbg_mode_o(dbg_mode_o),
    .dbg_watch_addr_o(dbg_watch_addr_o),
    .dbg_hit_o(dbg_hit_o),
    .dbg_hit_cont_o(dbg_hit_cont_o),
    .xc_req_o(xc_req_o),
    .xc_opcode_o(xc_opcode_o),
    .xc_ea_o(xc_ea_o),
    .xc_m14_o(xc_m14_o),
    .xc_a_o(xc_a_o),
    .xc_r_o(xc_r_o),
    .xc_return_k_o(xc_return_k_o),
    .xc_return_h_o(xc_return_h_o),
    .xc_supervisor_o(xc_supervisor_o),
    .xc_privileged_o(xc_privileged_o),
    .xc_service_o(xc_service_o),
    .xc_vector_valid_o(xc_vector_valid_o),
    .xc_vector_o(xc_vector_o),
    .commit_o(commit_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .valid_o(valid_o),
    .hold_o(hold_o),
    .retired_o(retired_o),
    .opcode_o(opcode_o),
    .stage_o(stage_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .effective_addr_o(effective_addr_o),
    .m_flat_o(m_flat_o)
  );

  // ---------------------------------------------------------------------
  // Observation.
  // ---------------------------------------------------------------------
  integer errors;
  integer cases;
  integer cycles;
  integer boot_writes;
  integer nchars;
  integer ack_count;
  integer char_i;
  logic [7:0] chars [0:31];
  logic       fetch_seen;
  logic [47:0] fetch_data_q;
  logic       overlay_en_at_fetch_q;
  logic       halt_seen_q;
  logic       trap_seen_q;
  logic       entered_handler;
  logic       returned;
  logic [8:0] ack_vector;
  logic [14:0] ack_k;
  logic       ack_supervisor;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      boot_writes <= 0;
      nchars      <= 0;
      ack_count   <= 0;
      fetch_seen  <= 1'b0;
      fetch_data_q <= 48'd0;
      overlay_en_at_fetch_q <= 1'b0;
      halt_seen_q <= 1'b0;
      trap_seen_q <= 1'b0;
      entered_handler <= 1'b0;
      returned        <= 1'b0;
      ack_vector      <= 9'd0;
      ack_k           <= 15'd0;
      ack_supervisor  <= 1'b0;
      for (char_i = 0; char_i < 32; char_i = char_i + 1)
        chars[char_i] <= 8'd0;
    end else begin
      if (!boot_done_o && sram_req_o && sram_write_o && sram_ready_i)
        boot_writes <= boot_writes + 1;

      if (char_we_o) begin
        if (nchars < 32)
          chars[nchars] <= char_o;
        nchars <= nchars + 1;
      end

      // First post-boot fetch of 0o2010 is a read from SRAM.
      if (!fetch_seen && boot_done_o && sram_req_o && sram_ready_i &&
          !sram_write_o && (sram_addr_o == 15'd1032)) begin
        fetch_seen            <= 1'b1;
        fetch_data_q          <= sram_rdata_i;
        overlay_en_at_fetch_q <= boot_overlay_en_o;
      end

      if (halt_o)
        halt_seen_q <= 1'b1;
      if (trap_o)
        trap_seen_q <= 1'b1;

      if (irq_ack_o) begin
        ack_count      <= ack_count + 1;
        ack_vector     <= irq_vector_o;
        ack_k          <= k_o;
        ack_supervisor <= irq_supervisor_o;
      end

      if (irq_supervisor_o && (k_o == 15'o501))
        entered_handler <= 1'b1;
      if (entered_handler && !irq_supervisor_o && (k_o == 15'o1000))
        returned <= 1'b1;
    end
  end

  always_ff @(posedge clk) begin
    if (!rst)
      cycles <= cycles + 1;
  end

  initial begin
    #400000;
    $display("TB_BESM6_SOC_COMPLETE FAIL timeout cycles=%0d K=%0o H=%0d ack=%0d",
             cycles, k_o, h_o, ack_count);
    $finish;
  end

  // ---------------------------------------------------------------------
  // Helper tasks.
  // ---------------------------------------------------------------------
  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("COMPLETE_FAIL %s cases=%0d cycles=%0d K=%0o H=%0d",
                 msg, cases, cycles, k_o, h_o);
      end
    end
  endtask

  task automatic mem_clear();
    integer k;
    begin
      for (k = 0; k < 32768; k = k + 1)
        mem[k] = 48'd0;
    end
  endtask

  task automatic setup_reset(
      input logic        boot_en,
      input logic [14:0] ext_k,
      input logic        ext_h,
      input logic        bypass);
    begin
      rst             = 1'b1;
      clear_i         = 1'b0;
      privileged_i    = 1'b0;
      boot_enable_i   = boot_en;
      boot_load_i     = 1'b1;       // external entry holds the CPU until told
      boot_k_i        = ext_k;
      boot_h_i        = ext_h;
      refresh_req_i   = 1'b0;
      dram_refresh_busy_i = 1'b0;
      sys_req_i       = 1'b0;
      sys_write_i     = 1'b0;
      sys_addr_i      = 24'd0;
      sys_wdata_i     = 48'd0;
      sys_be_i        = 6'd0;
      sys_size_i      = 2'd0;
      irq_mask_i      = 8'hFF;
      mmu_bypass_i    = bypass;
      mmu_supervisor_i = 1'b0;
      mmu_csr_we_i    = 1'b0;
      mmu_csr_addr_i  = 6'd0;
      mmu_csr_wdata_i = 13'd0;
      mmu_rom_en_i    = 1'b0;
      mmu_rom_base_i  = 6'd0;
      mmu_rom_end_i   = 6'd0;
      profile_hosted_i = 1'b1;
      service_present_i = {80{1'b1}};
      print_deferred_i = 1'b0;
      print_finish_now_i = 1'b0;
      media_config_we_i = 1'b0;
      media_unit_i    = 6'd24;
      media_tape_id_i = 48'd0;
      media_present_i = 1'b0;
      media_writable_i = 1'b1;
      media_we_i      = 1'b0;
      media_sel_i     = 2'd0;
      media_addr_i    = 19'd0;
      media_wdata_i   = 48'd0;
      repeat (4) @(posedge clk);
    end
  endtask

  task automatic release_reset();
    begin
      @(negedge clk);
      #1;
      rst = 1'b0;
      @(posedge clk);
      #1;
    end
  endtask

  task automatic release_external_boot();
    begin
      @(negedge clk);
      boot_load_i = 1'b0;
    end
  endtask

  task automatic write_page(input int idx, input logic [8:0] ppn,
                            input logic r, input logic w,
                            input logic x, input logic sup);
    begin
      @(negedge clk);
      mmu_csr_we_i    = 1'b1;
      mmu_csr_addr_i  = idx[5:0];
      mmu_csr_wdata_i = {sup, x, w, r, ppn};
      @(posedge clk);
      #1;
      mmu_csr_we_i    = 1'b0;
      mmu_csr_addr_i  = 6'd0;
      mmu_csr_wdata_i = 13'd0;
    end
  endtask

  task automatic bus_xfer(
      input  logic        wr,
      input  logic [23:0] a,
      input  logic [47:0] wd,
      output logic [47:0] rd,
      output logic        err);
    begin
      @(negedge clk);
      sys_req_i   = 1'b1;
      sys_write_i = wr;
      sys_addr_i  = a;
      sys_wdata_i = wd;
      sys_be_i    = 6'h3F;
      sys_size_i  = 2'd0;
      @(posedge clk);
      #1;
      while (!sys_ready_o) begin
        @(posedge clk);
        #1;
      end
      rd  = sys_rdata_o;
      err = sys_error_o;
      @(negedge clk);
      sys_req_i = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic sys_wr(input logic [23:0] a, input logic [47:0] wd);
    logic [47:0] d;
    logic        e;
    begin
      bus_xfer(1'b1, a, wd, d, e);
      chk(!e, "sys write error");
    end
  endtask

  task automatic sys_rd_chk(input logic [23:0] a, input logic [47:0] exp,
                            input string msg);
    logic [47:0] d;
    logic        e;
    begin
      bus_xfer(1'b0, a, 48'd0, d, e);
      chk(!e, msg);
      chk(d == exp, msg);
    end
  endtask

  function automatic logic [47:0] expected_word(input logic [14:0] addr);
    begin
      case (addr)
        15'd1032: expected_word = 48'h1A7FFB038602;
        15'd1033: expected_word = 48'h0080FF000608;
        15'd1034: expected_word = 48'h0080F3000040;
        15'd1035: expected_word = 48'hFA5701090000;
        15'd1036: expected_word = 48'h138608090000;
        15'd1037: expected_word = 48'h1F840C02200F;
        15'd1038: expected_word = 48'h0001CE0381CF;
        15'd1039: expected_word = 48'h00800F02000E;
        15'd1040: expected_word = 48'hE0000200B601;
        15'd1041: expected_word = 48'h00000F008600;
        15'd1042: expected_word = 48'hE00000DA03BB;
        15'd1043: expected_word = 48'hFC0000090000;
        15'd1536: expected_word = 48'hA6EC35D2386C;
        15'd1537: expected_word = 48'h000000000008;
        15'd1538: expected_word = 48'h80C000011081;
        15'd1539: expected_word = 48'h000000010000;
        15'd1540: expected_word = 48'h00C000011007;
        15'd1541: expected_word = 48'h000000011000;
        15'd1542: expected_word = 48'h00C000011008;
        15'd1543: expected_word = 48'h000000011001;
        15'd1544: expected_word = 48'h00C00001101D;
        default:  expected_word = 48'd0;
      endcase
    end
  endfunction

  string mem_file;
  integer i;

  initial begin
    errors       = 0;
    cases        = 0;
    cycles       = 0;
    boot_writes  = 0;
    nchars       = 0;
    ack_count    = 0;
    fetch_seen   = 1'b0;
    fetch_data_q = 48'd0;
    overlay_en_at_fetch_q = 1'b0;
    halt_seen_q  = 1'b0;
    trap_seen_q  = 1'b0;
    entered_handler = 1'b0;
    returned     = 1'b0;
    ack_vector   = 9'd0;
    ack_k        = 15'd0;
    ack_supervisor = 1'b0;
    uart_rx_i    = 1'b1;

    if (!$value$plusargs("MEM=%s", mem_file))
      mem_file = "sv/tb/fixtures/hello.mem";

    // =====================================================================
    // 1. Cold boot: ROM copy -> SRAM, reset vector, first fetch from RAM.
    // =====================================================================
    setup_reset(1'b1, 15'd0, 1'b0, 1'b1);
    mem_clear;
    // Probe both ROM views while reset keeps the CPU quiescent. The fetch
    // data must not depend on the separate operand address/selector.
    force dut.cpu_fetch_addr = 15'd1032;
    force dut.cpu_mem_req = 1'b1;
    force dut.cpu_mem_addr = 15'd1536;
    #1;
    chk(dut.cpu_fetch_data == expected_word(15'd1032), "independent ROM fetch view");
    chk(dut.cpu_mem_rdata == expected_word(15'd1536), "independent ROM data view");
    release dut.cpu_fetch_addr;
    release dut.cpu_mem_req;
    release dut.cpu_mem_addr;
    release_reset;

    begin : boot_wait
      integer w;
      w = 0;
      while (!boot_done_o && !boot_error_o && w < 4000) begin
        @(negedge clk);
        w = w + 1;
      end
    end

    chk(boot_done_o && !boot_error_o, "cold boot completed without error");
    chk(boot_reset_k_o == 15'd1032 && !boot_reset_h_o,
        "boot reset vector is K=2010 H=0");
    chk(k_o == 15'd1032 && !h_o, "CPU released at K=2010 H=0");
    chk(!boot_overlay_en_o, "overlay disabled at release");
    chk(service_boot_mode_o == 1'b0, "service bus returned to wrapper");
    chk(boot_copy_done_o && !boot_copy_busy_o,
        "boot copy terminal done and idle");
    chk(boot_writes == 21, "exactly 21 bootstrap service writes");
    $display("COMPLETE_BOOT done=%0d K=%0o H=%0d writes=%0d overlay=%0d",
             boot_done_o, k_o, h_o, boot_writes, boot_overlay_en_o);

    for (i = 0; i < 12; i = i + 1)
      chk(mem[15'd1032 + i] == expected_word(15'd1032 + i),
          "loader word copied");
    for (i = 0; i < 9; i = i + 1)
      chk(mem[15'd1536 + i] == expected_word(15'd1536 + i),
          "table word copied");
    chk(mem[15'd1031] == 48'd0, "loader neighbour low zero");
    chk(mem[15'd1044] == 48'd0, "loader neighbour high zero");
    chk(mem[15'd1535] == 48'd0, "table neighbour low zero");
    chk(mem[15'd1545] == 48'd0, "table neighbour high zero");

    begin : fetch_wait
      integer w;
      w = 0;
      while (!fetch_seen && w < 300) begin
        @(negedge clk);
        w = w + 1;
      end
    end

    chk(fetch_seen, "first post-boot fetch observed");
    chk(fetch_data_q == FIRST_LOADER,
        "first fetch reads 1A7FFB038602 from SRAM");
    chk(overlay_en_at_fetch_q == 1'b0, "first fetch did not use overlay");
    chk(!trap_seen_q && !trap_o && !unsupported_o,
        "no trap in first post-boot cycles");
    $display("COMPLETE_BOOT_FETCH addr=2010 data=%h overlay=%0d",
             fetch_data_q, overlay_en_at_fetch_q);

    // =====================================================================
    // 2. Hosted services: hello.mem prints 2D 42 FE and halts.
    // =====================================================================
    setup_reset(1'b0, 15'h0200, 1'b0, 1'b1);
    mem_clear;
    $readmemh(mem_file, mem);
    release_reset;
    release_external_boot;

    begin : hello_wait
      integer w;
      w = 0;
      while (!halt_seen_q && !trap_seen_q && !unsupported_o && w < 4000) begin
        @(negedge clk);
        w = w + 1;
      end
    end

    chk(halt_seen_q, "hello.mem halted");
    chk(!trap_seen_q && !trap_o && !unsupported_o,
        "hello.mem no trap/unsupported");
    chk(nchars == 3, "hello emitted exactly 3 chars");
    chk(chars[0] == 8'h2D, "hello char0 = 0x2D (H)");
    chk(chars[1] == 8'h42, "hello char1 = 0x42 (I)");
    chk(chars[2] == 8'hFE, "hello char2 = 0xFE (EOL)");
    chk(k_o == 15'o1001 && h_o == 1'b1, "hello halt K=1001 H=1");
    chk(retired_o == 64'd2, "hello retired=2");
    chk(a_o == 48'd0, "hello A=0");
    chk(service_boot_mode_o == 1'b0, "wrapper owns service memory");
    $display("COMPLETE_HELLO chars=%0d %02x %02x %02x K=%0o H=%0d retired=%0d",
             nchars, chars[0], chars[1], chars[2], k_o, h_o, retired_o);

    // =====================================================================
    // 3. MMU: page 0 identity; data page 1 -> PPN 2, page 2 -> PPN 3.
    //    Load from virtual 0x400 reads physical 0x800; store of that value to
    //    virtual 0x800 writes physical 0xC00.  Virtual decoys stay intact.
    // =====================================================================
    setup_reset(1'b0, 15'h0200, 1'b0, 1'b0);
    mem_clear;
    mem[15'h400] = 48'hDEADBEEF0000;
    mem[15'h800] = 48'h112233445566;
    mem[15'hC00] = 48'hFFFFFFFFFFFF;
    mem[15'h200] = {H_XTA_400, H_ATX_800};
    mem[15'h201] = {H_STOP, 24'd0};
    release_reset;

    write_page(0, 9'h000, 1'b1, 1'b1, 1'b1, 1'b0);
    write_page(1, 9'h002, 1'b1, 1'b1, 1'b1, 1'b0);
    write_page(2, 9'h003, 1'b1, 1'b1, 1'b1, 1'b0);
    release_external_boot;

    begin : mmu_wait
      integer w;
      w = 0;
      while (!halt_seen_q && !trap_seen_q && w < 4000) begin
        @(negedge clk);
        w = w + 1;
      end
    end

    chk(halt_seen_q, "MMU program halted");
    chk(!trap_seen_q && !trap_o, "MMU program no trap");
    chk(mmu_active_o == 1'b1, "MMU translation active");
    chk(mmu_last_fault_o == 1'b0, "MMU no last fault");
    chk(a_o == 48'h112233445566, "MMU remapped load value");
    chk(mem[15'hC00] == 48'h112233445566, "MMU remapped store target");
    chk(mem[15'h800] == 48'h112233445566, "MMU physical source unchanged");
    chk(mem[15'h400] == 48'hDEADBEEF0000, "MMU virtual decoy untouched");
    chk(mem[15'hC00] != 48'hFFFFFFFFFFFF, "MMU virtual store decoy untouched");
    $display("COMPLETE_MMU A=%012h MEM[C00]=%012h active=%0d fault=%0d",
             a_o, mem[15'hC00], mmu_active_o, mmu_last_fault_o);

    // =====================================================================
    // 4. Timer CSR through sys_* -> bridge IRQ -> SoC irq_ctrl -> CPU.
    // =====================================================================
    setup_reset(1'b0, 15'h0200, 1'b0, 1'b1);
    mem_clear;
    mem[15'h200] = 48'h0C02000C0200;  // UJ 0x200 in both halves
    mem[15'h141] = 48'h3D0000000000;  // IJ reg=3 handler
    release_reset;
    release_external_boot;

    sys_rd_chk(DBG + 24'h00, 48'hB6B6_0000_0001,
               "bridge debug ID via sys_*");
    sys_wr(IRQ + 24'h00, 48'h01);
    sys_rd_chk(IRQ + 24'h00, 48'h01, "bridge irq mask readback");
    sys_wr(IRQ + 24'h02, 48'h141);
    sys_rd_chk(IRQ + 24'h02, 48'h141, "bridge irq vector base readback");

    sys_wr(TPORT + 24'h10, 48'h2);              // timer clear
    sys_rd_chk(TPORT + 24'h00, 48'd0, "real timer count cleared");
    sys_wr(TPORT + 24'h08, 48'd200);            // compare
    sys_rd_chk(TPORT + 24'h08, 48'd200, "real timer compare readback");
    sys_wr(TPORT + 24'h10, 48'h1);              // enable
    repeat (240) @(negedge clk);

    begin : timer_status
      logic [47:0] d;
      logic        e;
      bus_xfer(1'b0, TPORT + 24'h18, 48'd0, d, e);
      chk(!e, "real timer status read");
      chk(d[2] && d[0], "real timer compare IRQ and enable");
    end

    sys_rd_chk(IRQ + 24'h01, 48'h01, "bridge timer pending bit");
    chk(periph_irq_o && (periph_irq_vector_o == 9'h141),
        "bridge aggregate IRQ at vector 0x141");

    begin : irq_wait
      integer w;
      w = 0;
      while ((ack_count < 1) && w < 4000) begin
        @(negedge clk);
        w = w + 1;
      end
    end

    chk(ack_count == 1, "exactly one CPU IRQ acknowledge");
    chk(ack_vector == 9'h141, "CPU IRQ vector 0x141");
    chk(ack_k == 15'o501, "CPU entered handler at 0x141");
    chk(ack_supervisor, "handler entry activated supervisor");
    chk(irq_return_k_o == 15'o1000, "saved return K is 0x200");
    $display("COMPLETE_IRQ ack=%0d vector=%03h K=%0o ret=%0o sup=%0d",
             ack_count, ack_vector, ack_k, irq_return_k_o, ack_supervisor);

    begin : return_wait
      integer w;
      w = 0;
      while (!returned && w < 4000) begin
        @(negedge clk);
        w = w + 1;
      end
    end

    chk(entered_handler, "CPU handler status observed");
    chk(returned, "IJ reg=3 returned to 0x200");
    chk(!irq_supervisor_o, "CPU left handler/supervisor mode");
    chk(!trap_o && !unsupported_o, "no CPU trap/unsupported");

    sys_wr(TPORT + 24'h10, 48'h4);  // real timer IRQ ack
    sys_wr(IRQ + 24'h01, 48'h01);   // bridge pending W1C
    repeat (8) @(negedge clk);
    chk(!periph_irq_o, "bridge aggregate IRQ deasserted");
    chk(!irq_pending_o[0], "SoC IRQ pending cleared");
    chk(!periph_busy_o, "bridge idle");

    chk(page_fault_o == 1'b0 && write_error_o == 1'b0,
        "no memory page/write error");
    chk(sup_fault_overflow_o == 1'b0, "no supervisor fault overflow");

    repeat (4) @(negedge clk);
    if (errors == 0)
      $display("TB_BESM6_SOC_COMPLETE PASS cases=%0d cycles=%0d",
               cases, cycles);
    else
      $display("TB_BESM6_SOC_COMPLETE FAIL errors=%0d cases=%0d cycles=%0d",
               errors, cases, cycles);
    $finish;
  end

endmodule

`endif  // TB_BESM6_SOC_COMPLETE_SV
