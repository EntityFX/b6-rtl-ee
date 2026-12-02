// tb_besm6_soc_irq -- directed interrupt integration test through the SoC top.
//
// Program:
//   0x200: UJ 0x200       (self-loop; one RETIRE per iteration)
//   0x141: IJ reg=3       (return; the IRQ vector field is only 9 bits)
//
// The test drives only the SoC-level IRQ CSR ports:
//   * irq_mask_i     = 8'hFF (all sources visible)
//   * irq_vector_base_i = 0x141 (index 0 selects 0x141)
//   * irq_src_i[0]   = one rising pulse after two UJ retires
//
// It then checks through besm6_soc_top that:
//   * the controller selects index 0 / vector 0x141 and reports valid;
//   * the CPU accepts exactly one interrupt (one-cycle irq_ack_o);
//   * on entry K=0x141, H=0, saved return K=0x200, irq_supervisor_o=1;
//   * the handler executes IJ reg=3 and returns to K=0x200 with supervisor=0;
//   * the supervisor profile is hosted and the MMU is in identity/bypass mode.
`ifndef TB_BESM6_SOC_IRQ_SV
`define TB_BESM6_SOC_IRQ_SV

module tb_besm6_soc_irq;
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
  logic        sram_ready_q;

  integer i;
  integer cycles;
  integer commits;
  integer ack_count;
  integer errors;
  logic   entered_handler;
  logic   returned;
  logic   saw_valid;

  always #5 clk = ~clk;

  // One-cycle synchronous SRAM, matching tb_besm6_soc.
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

  // Minimal service stand-in: acknowledge non-vector extracodes as done.  IJ
  // reg=3 is still decoded as an extracode; the IRQ return path wins at RETIRE.
  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      xc_done_i <= 1'b0;
    else if (!xc_vector_i && xc_req_o)
      xc_done_i <= 1'b1;
    else
      xc_done_i <= 1'b0;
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

  task automatic check(input logic cond, input string msg);
    begin
      if (!cond) begin
        errors = errors + 1;
        $display("SOC_IRQ_ERROR %s cycles=%0d commits=%0d K=%0o H=%0d ack=%0d active=%0d pending=%h valid=%0d",
                 msg, cycles, commits, k_o, h_o, irq_ack_o, irq_supervisor_o,
                 irq_pending_o, irq_valid_o);
      end
    end
  endtask

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      commits         <= 0;
      ack_count       <= 0;
      entered_handler <= 1'b0;
      returned        <= 1'b0;
      saw_valid       <= 1'b0;
    end else begin
      if (commit_o)
        commits <= commits + 1;
      if (irq_ack_o)
        ack_count <= ack_count + 1;
      if (irq_valid_o)
        saw_valid <= 1'b1;

      if (irq_supervisor_o && (k_o == 15'o501))
        entered_handler <= 1'b1;
      if (entered_handler && !irq_supervisor_o && (k_o == 15'o1000))
        returned <= 1'b1;
    end
  end

  // Entry observations on the cycle after irq_ack_o.
  always @(posedge clk) begin
    if (!rst && irq_ack_o) begin
      check(irq_index_o == 3'd0, "selected IRQ index must be 0");
      check(irq_vector_o == 9'o501, "selected vector must be 0x141");
      check(irq_pending_o[0], "source 0 pending at acknowledge");
      check(k_o == 15'o501, "entry K must be vector 0x141");
      check(h_o == 1'b0, "entry H must be 0");
      check(irq_return_k_o == 15'o1000, "saved return K must be 0x200");
      check(irq_supervisor_o == 1'b1, "entry must activate supervisor");
    end
    if (!rst && entered_handler && !irq_supervisor_o && !returned) begin
      check(k_o == 15'o1000, "return K must be 0x200");
      check(irq_return_k_o == 15'o1000, "saved return K must still be 0x200");
    end
  end

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;

    // UJ 0x200 in both halves (long opcode 72, reg=0, address 0x200).
    mem[15'h0200] = 48'h0C02000C0200;
    // IJ reg=3: long opcode 74, reg=3; the IRQ return path owns K/H at RETIRE.
    // The 9-bit IRQ vector field selects this handler at 0x141.
    mem[15'h0141] = 48'h3D0000000000;

    clear_i              = 1'b0;
    privileged_i         = 1'b0;
    boot_load_i          = 1'b0;
    boot_k_i             = 15'o1000;  // 0x200
    boot_h_i             = 1'b0;
    boot_overlay_en_i    = 1'b0;
    boot_copy_start_i    = 1'b0;
    refresh_req_i        = 1'b0;
    service_req_i        = 1'b0;
    service_write_i      = 1'b0;
    service_addr_i       = 24'd0;
    service_wdata_i      = 48'd0;
    service_be_i         = 6'd0;
    service_size_i       = 2'd0;
    dram_refresh_busy_i  = 1'b0;
    xc_a_i               = 48'd0;
    xc_a_we_i            = 1'b0;
    xc_r_i               = 6'd0;
    xc_r_we_i            = 1'b0;
    xc_halt_i            = 1'b0;
    xc_trap_i            = 1'b0;
    xc_unsupported_i     = 1'b0;
    xc_vector_i          = 1'b0;

    irq_src_i            = 8'd0;
    irq_mask_i           = 8'hFF;
    irq_vector_base_i    = 9'o501;    // 0x141

    sup_profile_hosted_i = 1'b1;      // conservative SoC default: hosted
    sup_service_present_i = 80'd0;

    mmu_bypass_i         = 1'b1;      // identity/bypass only in this step
    mmu_csr_we_i         = 1'b0;
    mmu_csr_addr_i       = 6'd0;
    mmu_csr_wdata_i      = 13'd0;
    mmu_rom_en_i         = 1'b0;
    mmu_rom_base_i       = 6'd0;
    mmu_rom_end_i        = 6'd0;

    dbg_arm_valid_i      = 1'b0;
    dbg_arm_xfer_i       = 15'd0;
    dbg_arm_mode_i       = 2'd0;
    dbg_arm_watch_i      = 15'd0;
    dbg_arm_cont_i       = 15'd0;

    cycles               = 0;
    errors               = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load_i = 1'b1;
    @(posedge clk);
    boot_load_i = 1'b0;

    // Configuration/status sanity before any interrupt.
    @(negedge clk);
    check(sup_profile_hosted_o == 1'b1, "supervisor must default to hosted");
    check(mmu_active_o == 1'b0, "MMU must start in bypass mode");
    check(mmu_fault_o == 1'b0, "MMU bypass must not fault");
    check(mmu_paddr_o == mmu_sys_addr_o[14:0],
          "MMU bypass must be identity on the low address bits");

    // Let the CPU execute a couple of self-loop retires, then assert one
    // source.  The controller synchronizes and edge-latches it.
    wait (commits >= 2);
    @(negedge clk);
    irq_src_i[0] = 1'b1;
    repeat (4) @(negedge clk);
    irq_src_i[0] = 1'b0;

    // Wait for the handler to execute IJ and return, with a hard watchdog so a
    // broken entry/return fails clearly instead of hanging the test.
    wait (returned || (cycles > 2000));
    repeat (10) @(posedge clk);

    check(saw_valid, "IRQ controller never reported a valid request");
    check(ack_count == 1, "exactly one IRQ acknowledge");
    check(entered_handler, "IRQ handler at 0x141 was not entered");
    check(returned, "IRQ handler did not return to 0x200");
    check(irq_supervisor_o == 1'b0, "supervisor must be clear after return");
    check(k_o == 15'o1000, "post-return K must be 0x200");
    check(trap_o == 1'b0, "unexpected CPU trap");
    check(unsupported_o == 1'b0, "unexpected unsupported opcode");
    check(page_fault_o == 1'b0, "unexpected memory page fault");
    check(write_error_o == 1'b0, "unexpected memory write error");

    if (errors == 0)
      $display("TB_BESM6_SOC_IRQ PASS commits=%0d cycles=%0d ack=%0d vector=%o",
               commits, cycles, ack_count, irq_vector_o);
    else
      $display("TB_BESM6_SOC_IRQ FAIL errors=%0d commits=%0d cycles=%0d K=%0o H=%0d ack=%0d entered=%0d returned=%0d",
               errors, commits, cycles, k_o, h_o, ack_count,
               entered_handler, returned);
    $finish;
  end

  // Cycle counter and final watchdog.
  initial begin
    forever begin
      @(posedge clk);
      cycles = cycles + 1;
      if (!rst && (trap_o || unsupported_o)) begin
        $display("SOC_IRQ_CPU_STOP cycles=%0d K=%0o opcode=%0o trap=%0d unsupported=%0d",
                 cycles, k_o, opcode_o, trap_o, unsupported_o);
      end
    end
  end

  initial begin
    repeat (8000) @(posedge clk);
    $display("TB_BESM6_SOC_IRQ TIMEOUT cycles=%0d commits=%0d K=%0o H=%0d ack=%0d entered=%0d returned=%0d",
             cycles, commits, k_o, h_o, ack_count, entered_handler, returned);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SOC_IRQ_SV
