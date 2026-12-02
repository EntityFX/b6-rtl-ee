// tb_besm6_soc -- first end-to-end SoC smoke harness.
//
// Instantiates besm6_soc_top (CPU -> bus -> memory controller -> SRAM) with a
// simple synchronous 32K x 48 SRAM model.  The service master and refresh hook
// are held inactive; extracode requests are acknowledged by a minimal stand-in
// so the hello/smoke/zero fixtures can reach STOP.  This is not a MONSYS boot
// test and does not include peripherals yet.
`ifndef TB_BESM6_SOC_SV
`define TB_BESM6_SOC_SV

module tb_besm6_soc;
  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        clear_i;
  logic        privileged_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;

  logic        boot_overlay_en_i;
  logic        boot_copy_start_i;
  logic        boot_copy_busy_o;
  logic        boot_copy_done_o;
  logic [14:0] boot_reset_k_o;
  logic        boot_reset_h_o;
  logic        boot_ov_hit_o;
  logic [47:0] boot_ov_rdata_o;

  logic        refresh_req_i;
  logic        refresh_ack_o;

  logic        service_req_i;
  logic        service_write_i;
  logic [23:0] service_addr_i;
  logic [47:0] service_wdata_i;
  logic [5:0]  service_be_i;
  logic [1:0]  service_size_i;
  logic        service_ready_o;
  logic [47:0] service_rdata_o;
  logic        service_error_o;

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
  logic        xc_done_i;
  logic [47:0] xc_a_i;
  logic        xc_a_we_i;
  logic [5:0]  xc_r_i;
  logic        xc_r_we_i;
  logic        xc_halt_i;
  logic        xc_trap_i;
  logic        xc_unsupported_i;
  logic        xc_vector_i;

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

  logic        sup_profile_hosted_i;
  logic [79:0] sup_service_present_i;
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

  logic        dbg_arm_valid_i;
  logic [14:0] dbg_arm_xfer_i;
  logic [1:0]  dbg_arm_mode_i;
  logic [14:0] dbg_arm_watch_i;
  logic [14:0] dbg_arm_cont_i;
  logic [14:0] dbg_prev_abort_o;
  logic        dbg_fetch_armed_o;
  logic        dbg_mem_armed_o;
  logic [1:0]  dbg_mode_o;
  logic [14:0] dbg_watch_addr_o;
  logic        dbg_hit_o;
  logic [14:0] dbg_hit_cont_o;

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

  logic [47:0] mem [0:32767];
  logic [8*256-1:0] mem_file;
  logic        sram_ready_q;

  integer i;
  integer cycles;
  integer commits;
  integer sram_cycles;
  integer boot_k_arg;
  integer boot_overlay_arg;
  integer max_cycles_arg;
  logic xc_req_seen;

  always #5 clk = ~clk;

  // One-cycle synchronous SRAM: one access is started by sram_req_o, the
  // controller sees ready on the following cycle with stable addr/wdata.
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

  // Minimal service stand-in: acknowledge non-vector extracodes as done.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      xc_done_i <= 1'b0;
    end else if (!xc_vector_i && xc_req_o) begin
      xc_done_i <= 1'b1;
    end else begin
      xc_done_i <= 1'b0;
    end
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      commits      <= 0;
      sram_cycles  <= 0;
      xc_req_seen  <= 1'b0;
    end else begin
      if (commit_o)
        commits <= commits + 1;
      if (sram_req_o && sram_ready_i)
        sram_cycles <= sram_cycles + 1;
      if (xc_req_o)
        xc_req_seen <= 1'b1;
    end
  end

  besm6_soc_top dut (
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

    .service_req_i(service_req_i),
    .service_write_i(service_write_i),
    .service_addr_i(service_addr_i),
    .service_wdata_i(service_wdata_i),
    .service_be_i(service_be_i),
    .service_size_i(service_size_i),
    .service_ready_o(service_ready_o),
    .service_rdata_o(service_rdata_o),
    .service_error_o(service_error_o),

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
    .xc_done_i(xc_done_i),
    .xc_a_i(xc_a_i),
    .xc_a_we_i(xc_a_we_i),
    .xc_r_i(xc_r_i),
    .xc_r_we_i(xc_r_we_i),
    .xc_halt_i(xc_halt_i),
    .xc_trap_i(xc_trap_i),
    .xc_unsupported_i(xc_unsupported_i),
    .xc_vector_i(xc_vector_i),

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

    .sup_profile_hosted_i(sup_profile_hosted_i),
    .sup_service_present_i(sup_service_present_i),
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

    .dbg_arm_valid_i(dbg_arm_valid_i),
    .dbg_arm_xfer_i(dbg_arm_xfer_i),
    .dbg_arm_mode_i(dbg_arm_mode_i),
    .dbg_arm_watch_i(dbg_arm_watch_i),
    .dbg_arm_cont_i(dbg_arm_cont_i),
    .dbg_prev_abort_o(dbg_prev_abort_o),
    .dbg_fetch_armed_o(dbg_fetch_armed_o),
    .dbg_mem_armed_o(dbg_mem_armed_o),
    .dbg_mode_o(dbg_mode_o),
    .dbg_watch_addr_o(dbg_watch_addr_o),
    .dbg_hit_o(dbg_hit_o),
    .dbg_hit_cont_o(dbg_hit_cont_o),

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

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;
    if ($value$plusargs("MEM=%s", mem_file))
      $readmemh(mem_file, mem);

    if (!$value$plusargs("BOOT_K=%d", boot_k_arg))
      boot_k_arg = 512;
    if (!$value$plusargs("BOOT_OVERLAY=%d", boot_overlay_arg))
      boot_overlay_arg = 0;
    if (!$value$plusargs("MAX_CYCLES=%d", max_cycles_arg))
      max_cycles_arg = 20000;

    clear_i             = 1'b0;
    privileged_i        = 1'b0;
    boot_load_i         = 1'b0;
    boot_k_i            = boot_k_arg[14:0];
    boot_h_i            = 1'b0;
    boot_overlay_en_i   = boot_overlay_arg[0];
    boot_copy_start_i   = 1'b0;
    refresh_req_i       = 1'b0;
    service_req_i       = 1'b0;
    service_write_i     = 1'b0;
    service_addr_i      = 24'd0;
    service_wdata_i     = 48'd0;
    service_be_i        = 6'd0;
    service_size_i      = 2'd0;
    dram_refresh_busy_i = 1'b0;
    xc_a_i              = 48'd0;
    xc_a_we_i           = 1'b0;
    xc_r_i              = 6'd0;
    xc_r_we_i           = 1'b0;
    xc_halt_i           = 1'b0;
    xc_trap_i           = 1'b0;
    xc_unsupported_i    = 1'b0;
    xc_vector_i         = 1'b0;
    irq_src_i           = 8'd0;
    irq_mask_i          = 8'hFF;
    irq_vector_base_i   = 9'd0;
    sup_profile_hosted_i = 1'b1;   // conservative SoC default: hosted
    sup_service_present_i = 80'd0;
    mmu_bypass_i        = 1'b1;    // identity/bypass only in this step
    mmu_csr_we_i        = 1'b0;
    mmu_csr_addr_i      = 6'd0;
    mmu_csr_wdata_i     = 13'd0;
    mmu_rom_en_i        = 1'b0;
    mmu_rom_base_i      = 6'd0;
    mmu_rom_end_i       = 6'd0;
    dbg_arm_valid_i     = 1'b0;
    dbg_arm_xfer_i      = 15'd0;
    dbg_arm_mode_i      = 2'd0;
    dbg_arm_watch_i     = 15'd0;
    dbg_arm_cont_i      = 15'd0;
    cycles              = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load_i = 1'b1;
    @(posedge clk);
    boot_load_i = 1'b0;

    $display("SOC_TOP_BOOT_VECTOR K=%0o H=%0d overlay=%0d",
             boot_reset_k_o, boot_reset_h_o, boot_overlay_en_i);
    $display("SOC_TOP_CONST sram_be=%h page_fault=%b write_error=%b",
             sram_be_o, page_fault_o, write_error_o);

    forever begin
      @(posedge clk);
      cycles = cycles + 1;
      if (trap_o || unsupported_o) begin
        $display("SOC_TOP_BLOCK cycles=%0d commits=%0d retired=%0d K=%0o H=%0d opcode=%0o trap=%0d unsupported=%0d",
                 cycles, commits, retired_o, k_o, h_o, opcode_o, trap_o,
                 unsupported_o);
        $finish;
      end
      if (halt_o) begin
        $display("SOC_TOP_HALT cycles=%0d commits=%0d retired=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o M14=%0o M15=%0o MEM0=%h MEM1=%h sram_cycles=%0d xc_req_seen=%0d page_fault=%b write_error=%b",
                 cycles, commits, retired_o, k_o, h_o, a_o, y_o, r_o, c_o,
                 m_flat_o[195 +: 15], m_flat_o[210 +: 15], mem[0], mem[1],
                 sram_cycles, xc_req_seen, page_fault_o, write_error_o);
        $finish;
      end
      if (cycles > max_cycles_arg) begin
        $display("SOC_TOP_TIMEOUT cycles=%0d commits=%0d retired=%0d stage=%0d K=%0o H=%0d opcode=%0o trap=%0d halt=%0d sram_cycles=%0d",
                 cycles, commits, retired_o, stage_o, k_o, h_o, opcode_o,
                 trap_o, halt_o, sram_cycles);
        $finish;
      end
    end
  end
endmodule

`endif  // TB_BESM6_SOC_SV
