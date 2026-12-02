// tb_besm6_soc_full -- self-checking harness for the hosted-service SoC.
//
// Instantiates besm6_soc_full_top with a simple synchronous 32K x 48 SRAM
// model (the same model used by tb_besm6_soc) and besm6_media_mem_sim on the
// wrapper's external media port.
//
// Modes:
//   +EXPECT=1  hello.mem -> GOST chars 2D 42 FE ("HI" + end-of-line), STOP at
//                           K=0o1001/H=1, retired=2, A=0, and the *64 request
//                           must route to a hosted service (not a vector).
//   +EXPECT=2  smoke.mem -> no characters, A=0x123456789ABC, MEM1=0x123456789ABC,
//                           K=0o1001/H=1, retired=3, no hosted service used.
//
// The testbench drives the SoC at its external SRAM/media pins; it never
// acknowledges extracodes itself.  The wrapper inside the DUT owns the entire
// xc request/result handshake.
`ifndef TB_BESM6_SOC_FULL_SV
`define TB_BESM6_SOC_FULL_SV

module tb_besm6_soc_full;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  // Machine/CPU control.
  logic        clear_i;
  logic        privileged_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;

  // Bootstrap ROM.
  logic        boot_overlay_en_i;
  logic        boot_copy_start_i;
  logic        boot_copy_busy_o;
  logic        boot_copy_done_o;
  logic [14:0] boot_reset_k_o;
  logic        boot_reset_h_o;
  logic        boot_ov_hit_o;
  logic [47:0] boot_ov_rdata_o;

  // Refresh hook.
  logic        refresh_req_i;
  logic        refresh_ack_o;

  // External SRAM.
  logic        sram_req_o;
  logic        sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i;
  logic [47:0] sram_rdata_i;
  logic        sram_error_i;

  // Memory-controller status.
  logic        dram_refresh_busy_i;
  logic [8:0]  page_index_o;
  logic        page_fault_o;
  logic        write_error_o;

  // Hosted-service policy.
  logic        profile_hosted_i;
  logic [79:0] service_present_i;

  // Deferred print lifecycle.
  logic        print_deferred_i;
  logic        print_finish_now_i;
  logic        print_finished_o;

  // Character stream.
  logic [7:0]  char_o;
  logic        char_we_o;

  // Media configuration.
  logic        media_config_we_i;
  logic [5:0]  media_unit_i;
  logic [47:0] media_tape_id_i;
  logic        media_present_i;
  logic        media_writable_i;

  // External media image memory.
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

  // IRQ CSR boundary.
  logic [7:0]  irq_src_i;
  logic [7:0]  irq_mask_i;
  logic [8:0]  irq_vector_base_i;
  logic        irq_ack_o;
  logic [7:0]  irq_pending_o;
  logic [2:0]  irq_index_o;
  logic        irq_valid_o;
  logic [8:0]  irq_vector_o;
  logic        irq_supervisor_o;
  logic [14:0] irq_return_k_o;
  logic        irq_return_h_o;

  // Supervisor status.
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

  // MMU CSR/status.
  logic        mmu_bypass_i;
  logic        mmu_csr_we_i;
  logic [5:0]  mmu_csr_addr_i;
  logic [12:0] mmu_csr_wdata_i;
  logic        mmu_rom_en_i;
  logic [5:0]  mmu_rom_base_i;
  logic [5:0]  mmu_rom_end_i;
  logic [14:0] mmu_paddr_o;
  logic [23:0] mmu_sys_addr_o;
  logic        mmu_fault_o;
  logic [2:0]  mmu_fault_code_o;
  logic        mmu_active_o;

  // Debug-watch observability.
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

  // Extracode route observability.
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

  // Architectural observability.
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

  // Device-side media maintenance port (unused here).
  logic        media_we_i;
  logic [1:0]  media_sel_i;
  logic [18:0] media_addr_i;
  logic [47:0] media_wdata_i;
  logic [47:0] media_rdata_i;

  logic [47:0] mem [0:32767];
  string       mem_file;
  logic        sram_ready_q;

  logic [7:0]  chars [0:255];
  integer      init_i;
  integer      char_i;
  integer      nchars;
  integer      cycles;
  integer      expect_mode;
  integer      max_cycles;
  integer      errors;
  string       fail_reason;
  logic        service_seen;
  logic        vector_seen;

  // ---------------------------------------------------------------------
  // Simple one-cycle synchronous SRAM: sram_req_o starts an access, ready is
  // seen on the following cycle with stable address/data.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      sram_ready_q <= 1'b0;
    else
      sram_ready_q <= sram_req_o;
  end

  assign sram_ready_i = sram_ready_q;
  assign sram_rdata_i = mem[sram_addr_o];
  assign sram_error_i = 1'b0;

  always_ff @(posedge clk) begin
    if (!rst && sram_req_o && sram_write_o && sram_ready_i)
      mem[sram_addr_o] <= sram_wdata_o;
  end

  // ---------------------------------------------------------------------
  // Character and route capture.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      nchars       <= 0;
      service_seen <= 1'b0;
      vector_seen  <= 1'b0;
    end else begin
      if (char_we_o) begin
        if (nchars < 256)
          chars[nchars] <= char_o;
        nchars <= nchars + 1;
      end
      if (xc_req_o && xc_service_o)
        service_seen <= 1'b1;
      if (xc_req_o && xc_vector_valid_o)
        vector_seen <= 1'b1;
    end
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      cycles <= 0;
    else
      cycles <= cycles + 1;
  end

  // ---------------------------------------------------------------------
  // DUT.
  // ---------------------------------------------------------------------
  besm6_soc_full_top dut (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .boot_overlay_en_i(boot_overlay_en_i),
    .boot_copy_start_i(boot_copy_start_i),
    .boot_copy_busy_o(boot_copy_busy_o),
    .boot_copy_done_o(boot_copy_done_o),
    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_ov_hit_o(boot_ov_hit_o),
    .boot_ov_rdata_o(boot_ov_rdata_o),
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
    .irq_src_i(irq_src_i),
    .irq_mask_i(irq_mask_i),
    .irq_vector_base_i(irq_vector_base_i),
    .irq_ack_o(irq_ack_o),
    .irq_pending_o(irq_pending_o),
    .irq_index_o(irq_index_o),
    .irq_valid_o(irq_valid_o),
    .irq_vector_o(irq_vector_o),
    .irq_supervisor_o(irq_supervisor_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),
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
    .mmu_csr_we_i(mmu_csr_we_i),
    .mmu_csr_addr_i(mmu_csr_addr_i),
    .mmu_csr_wdata_i(mmu_csr_wdata_i),
    .mmu_rom_en_i(mmu_rom_en_i),
    .mmu_rom_base_i(mmu_rom_base_i),
    .mmu_rom_end_i(mmu_rom_end_i),
    .mmu_paddr_o(mmu_paddr_o),
    .mmu_sys_addr_o(mmu_sys_addr_o),
    .mmu_fault_o(mmu_fault_o),
    .mmu_fault_code_o(mmu_fault_code_o),
    .mmu_active_o(mmu_active_o),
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

  // External media image memory.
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

  task automatic fail(input string why);
    errors = errors + 1;
    if (fail_reason == "")
      fail_reason = why;
  endtask

  initial begin
    for (init_i = 0; init_i < 32768; init_i = init_i + 1)
      mem[init_i] = 48'd0;
    if ($value$plusargs("MEM=%s", mem_file))
      $readmemh(mem_file, mem);

    if (!$value$plusargs("EXPECT=%d", expect_mode))
      expect_mode = 0;
    if (!$value$plusargs("MAX_CYCLES=%d", max_cycles))
      max_cycles = 20000;

    clear_i             = 1'b0;
    privileged_i        = 1'b0;
    boot_load_i         = 1'b0;
    boot_k_i            = 15'o1000;
    boot_h_i            = 1'b0;
    boot_overlay_en_i   = 1'b0;
    boot_copy_start_i   = 1'b0;
    refresh_req_i       = 1'b0;
    dram_refresh_busy_i = 1'b0;
    profile_hosted_i    = 1'b1;
    service_present_i   = {80{1'b1}};
    print_deferred_i    = 1'b0;
    print_finish_now_i  = 1'b0;
    media_config_we_i   = 1'b0;
    media_unit_i        = 6'd24;
    media_tape_id_i     = 48'd0;
    media_present_i     = 1'b0;
    media_writable_i    = 1'b1;
    media_we_i          = 1'b0;
    media_sel_i         = 2'd0;
    media_addr_i        = 19'd0;
    media_wdata_i       = 48'd0;
    irq_src_i           = 8'd0;
    irq_mask_i          = 8'hFF;
    irq_vector_base_i   = 9'd0;
    mmu_bypass_i        = 1'b1;
    mmu_csr_we_i        = 1'b0;
    mmu_csr_addr_i      = 6'd0;
    mmu_csr_wdata_i     = 13'd0;
    mmu_rom_en_i        = 1'b0;
    mmu_rom_base_i      = 6'd0;
    mmu_rom_end_i       = 6'd0;
    errors              = 0;
    fail_reason         = "";

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load_i = 1'b1;
    @(posedge clk);
    boot_load_i = 1'b0;

    $display("FULL_SOC_BOOT K=%0o H=%0d overlay=%0d",
             boot_reset_k_o, boot_reset_h_o, boot_overlay_en_i);

    while (!halt_o && !trap_o && !unsupported_o && cycles < max_cycles)
      @(posedge clk);

    #1;

    if (!halt_o) begin
      $display("FULL_SOC_BLOCK cycles=%0d retired=%0d stage=%0d K=%0o H=%0d opcode=%0o EA=%0o trap=%0d unsupported=%0d",
               cycles, retired_o, stage_o, k_o, h_o, opcode_o, ea_o,
               trap_o, unsupported_o);
      $display("FULL_SOC_TB FAIL expect=%0d errors=1 first=no-stop", expect_mode);
      $finish;
    end

    $write("FULL_SOC_CHARS n=%0d", nchars);
    for (char_i = 0; char_i < nchars && char_i < 256; char_i = char_i + 1)
      $write(" %02x", chars[char_i]);
    $write("\n");

    if (expect_mode == 1) begin
      // hello.mem: GOST "HI" followed by the print end-of-line marker.
      if (nchars != 3)                        fail("hello char count");
      if (nchars > 0 && chars[0] !== 8'h2D)   fail("hello char0 != H");
      if (nchars > 1 && chars[1] !== 8'h42)   fail("hello char1 != I");
      if (nchars > 2 && chars[2] !== 8'hFE)   fail("hello char2 != EOL");
      if (k_o !== 15'o1001 || h_o !== 1'b1)   fail("hello K/H");
      if (retired_o !== 64'd2)                fail("hello retired");
      if (a_o !== 48'd0)                      fail("hello A");
      if (!service_seen)                      fail("hello not hosted-service routed");
      if (vector_seen)                        fail("hello unexpected vector route");
    end else if (expect_mode == 2) begin
      // smoke.mem: XTA 0; ATX 1; STOP.
      if (nchars != 0)                        fail("smoke unexpected chars");
      if (a_o !== 48'h123456789ABC)           fail("smoke A");
      if (mem[1] !== 48'h123456789ABC)        fail("smoke MEM1");
      if (k_o !== 15'o1001 || h_o !== 1'b1)   fail("smoke K/H");
      if (retired_o !== 64'd3)                fail("smoke retired");
      if (service_seen)                       fail("smoke unexpected service");
      if (vector_seen)                        fail("smoke unexpected vector");
    end else begin
      fail("unknown EXPECT mode");
    end

    if (trap_o)        fail("trap");
    if (unsupported_o) fail("unsupported");

    $display("FULL_SOC_ROUTE service_seen=%0d vector_seen=%0d xc_service=%0d xc_vector_valid=%0d",
             service_seen, vector_seen, xc_service_o, xc_vector_valid_o);
    $display("FULL_SOC_HALT cycles=%0d retired=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o M14=%0o MEM1=%h trap=%0d unsupported=%0d page_fault=%b write_error=%b",
             cycles, retired_o, k_o, h_o, a_o, y_o, r_o, c_o,
             m_flat_o[195 +: 15], mem[1], trap_o, unsupported_o,
             page_fault_o, write_error_o);

    if (errors == 0)
      $display("FULL_SOC_TB PASS expect=%0d", expect_mode);
    else
      $display("FULL_SOC_TB FAIL expect=%0d errors=%0d first=%s",
               expect_mode, errors, fail_reason);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SOC_FULL_SV
