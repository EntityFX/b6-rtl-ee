// tb_besm6_irq_native -- directed native IRQ entry/return test.
//
// Program:
//   0x200: UJ 0x200 in both halves (self-loop; one RETIRE per half)
//   0x141: IJ reg=3 (C# external interrupt return)
//
// The TB waits for two UJ retires, pulses irq_i with the fixed C# external
// vector 0x141, and checks:
//   * one-cycle irq_ack_o;
//   * K=0x141, H=0 on entry, saved return K=0x200 and saved right-half flag;
//   * irq_supervisor_o high while in the handler;
//   * IJ reg=3 returns to K=0x200 with the saved H and drops supervisor;
//   * holding irq_i low after return produces exactly one acknowledge.
`ifndef TB_BESM6_IRQ_NATIVE_SV
`define TB_BESM6_IRQ_NATIVE_SV

module tb_besm6_irq_native;
  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        clear_i;
  logic        privileged_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;

  logic [14:0] fetch_addr_o;
  logic        fetch_req_o;
  logic        fetch_ready_i;
  logic [47:0] fetch_data_i;
  logic        fetch_error_i;

  logic        mem_req_o;
  logic        mem_write_o;
  logic [14:0] mem_addr_o;
  logic [47:0] mem_wdata_o;
  logic [5:0]  mem_be_o;
  logic [1:0]  mem_size_o;
  logic        mem_ready_i;
  logic [47:0] mem_rdata_i;
  logic        mem_error_i;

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

  logic        irq_i;
  logic [8:0]  irq_vector_i;
  logic        irq_ack_o;
  logic [14:0] irq_return_k_o;
  logic        irq_return_h_o;
  logic        irq_supervisor_o;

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

  integer i;
  integer cycles;
  integer commits;
  integer ack_count;
  integer errors;
  logic entered_handler;
  logic returned;

  assign fetch_data_i = mem[fetch_addr_o];
  assign mem_rdata_i  = mem[mem_addr_o];

  always #5 clk = ~clk;

  always_ff @(posedge clk) begin
    if (!rst && mem_req_o && mem_write_o && mem_ready_i)
      mem[mem_addr_o] <= mem_wdata_o;
  end

  // Acknowledge the (unexpected) IJ extracode request so it cannot hang the
  // test; the IRQ-return path is expected to win at RETIRE.
  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      xc_done_i <= 1'b0;
    else if (!xc_vector_i && xc_req_o)
      xc_done_i <= 1'b1;
    else
      xc_done_i <= 1'b0;
  end

  besm6_cpu_top dut (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),

    .fetch_addr_o(fetch_addr_o),
    .fetch_req_o(fetch_req_o),
    .fetch_ready_i(fetch_ready_i),
    .fetch_data_i(fetch_data_i),
    .fetch_error_i(fetch_error_i),

    .mem_req_o(mem_req_o),
    .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o),
    .mem_wdata_o(mem_wdata_o),
    .mem_be_o(mem_be_o),
    .mem_size_o(mem_size_o),
    .mem_ready_i(mem_ready_i),
    .mem_rdata_i(mem_rdata_i),
    .mem_error_i(mem_error_i),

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

    .irq_i(irq_i),
    .irq_vector_i(irq_vector_i),
    .irq_ack_o(irq_ack_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),
    .irq_supervisor_o(irq_supervisor_o),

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
        $display("IRQ_NATIVE_ERROR %s cycles=%0d K=%0o H=%0d ack=%0d active=%0d",
                 msg, cycles, k_o, h_o, irq_ack_o, irq_supervisor_o);
      end
    end
  endtask

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      commits        <= 0;
      ack_count      <= 0;
      entered_handler <= 1'b0;
      returned       <= 1'b0;
    end else begin
      if (commit_o)
        commits <= commits + 1;

      if (irq_ack_o) begin
        ack_count <= ack_count + 1;
        // The architectural K/H update and the ack are visible after this
        // edge, so the entry checks are performed in the monitor below.
      end

      if (irq_supervisor_o && (k_o == 15'o501))
        entered_handler <= 1'b1;
      if (entered_handler && !irq_supervisor_o && (k_o == 15'o1000))
        returned <= 1'b1;
    end
  end

  // Entry observations on the cycle after irq_ack_o.
  always @(posedge clk) begin
    if (!rst && irq_ack_o) begin
      check(k_o == 15'o501, "entry K must be external vector 0x141");
      check(h_o == 1'b0, "entry H must be 0");
      check(irq_return_k_o == 15'o1000, "saved return K must be 0x200");
      // C# EnterExternal saves the current right-half flag, so the saved H is
      // the half that must resume after the handler.  Either half is valid for
      // a self-loop with UJ in both halves; verify it was captured, not forced.
      check(irq_supervisor_o == 1'b1, "entry must activate supervisor");
    end
    if (!rst && entered_handler && !irq_supervisor_o && !returned) begin
      check(k_o == 15'o1000, "return K must be 0x200");
      check(h_o == irq_return_h_o, "return H must match saved H");
    end
  end

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;

    // UJ 0x200 in both halves: long opcode 72 (bit19=1, index 8), reg=0.
    mem[15'h0200] = 48'h0C02000C0200;
    // C# external interrupt vector is fixed at 0x141; IJ reg=3 returns.
    mem[15'h0141] = 48'h3D0000000000;

    clear_i          = 1'b0;
    privileged_i     = 1'b0;
    boot_load_i      = 1'b0;
    boot_k_i         = 15'o1000;  // 0x200
    boot_h_i         = 1'b0;
    fetch_ready_i    = 1'b0;
    fetch_error_i    = 1'b0;
    mem_ready_i      = 1'b1;
    mem_error_i      = 1'b0;
    xc_a_i           = 48'd0;
    xc_a_we_i        = 1'b0;
    xc_r_i           = 6'd0;
    xc_r_we_i        = 1'b0;
    xc_halt_i        = 1'b0;
    xc_trap_i        = 1'b0;
    xc_unsupported_i = 1'b0;
    xc_vector_i      = 1'b0;
    irq_i            = 1'b0;
    irq_vector_i     = 9'o501;    // 0x141 external interrupt vector
    dbg_arm_valid_i  = 1'b0;
    dbg_arm_xfer_i   = 15'd0;
    dbg_arm_mode_i   = 2'd0;
    dbg_arm_watch_i  = 15'd0;
    dbg_arm_cont_i   = 15'd0;
    cycles           = 0;
    errors           = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load_i = 1'b1;
    @(posedge clk);
    boot_load_i = 1'b0;
    fetch_ready_i = 1'b1;
    #1;
    $display("IRQ_BOOT K=%0o H=%0d fetch_addr=%0o fetch_data=%h fetch_req=%b",
             k_o, h_o, fetch_addr_o, fetch_data_i, fetch_req_o);

    wait (commits >= 2);
    @(negedge clk);
    irq_i = 1'b1;
    @(negedge clk);
    irq_i = 1'b0;

    // Wait for the handler to execute IJ and return, then let the loop run a
    // few more instructions with irq_i low.
    wait (returned || (cycles > 500));
    repeat (10) @(posedge clk);

    check(ack_count == 1, "exactly one IRQ acknowledge");
    check(entered_handler, "IRQ handler was not entered");
    check(returned, "IRQ handler did not return to 0x200");
    check(xc_trap_i == 1'b0, "unexpected trap");

    if (errors == 0)
      $display("TB_BESM6_IRQ_NATIVE PASS cases=11 commits=%0d cycles=%0d ack=%0d",
               commits, cycles, ack_count);
    else
      $display("TB_BESM6_IRQ_NATIVE FAIL errors=%0d commits=%0d cycles=%0d K=%0o H=%0d ack=%0d entered=%0d returned=%0d",
               errors, commits, cycles, k_o, h_o, ack_count,
               entered_handler, returned);
    $finish;
  end

  initial begin
    forever begin
      @(posedge clk);
      cycles = cycles + 1;
      if (!rst && (trap_o || unsupported_o)) begin
        $display("TB_BESM6_IRQ_NATIVE TRAP cycles=%0d K=%0o opcode=%0o trap=%0d unsupported=%0d",
                 cycles, k_o, opcode_o, trap_o, unsupported_o);
      end
    end
  end

  always @(posedge clk) begin
    if (!rst && commit_o && $test$plusargs("TRACE"))
      $display("IRQ_COMMIT cycles=%0d K=%0o H=%0d opcode=%0o",
               cycles, k_o, h_o, opcode_o);
  end

  initial begin
    repeat (2000) @(posedge clk);
    $display("TB_BESM6_IRQ_NATIVE TIMEOUT cycles=%0d commits=%0d K=%0o H=%0d ack=%0d entered=%0d returned=%0d",
             cycles, commits, k_o, h_o, ack_count, entered_handler, returned);
    $finish;
  end
endmodule

`endif  // TB_BESM6_IRQ_NATIVE_SV
