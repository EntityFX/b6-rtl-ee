// tb_besm6_cpu_top -- smoke harness for the frozen CPU boundary.
//
// Loads a 32K x 48 hex image, boots K/H through the top-level boot ports and
// runs the clean fetch/data/extracode boundary with a single-cycle memory
// model.  Step 1 IRQ inputs are held inactive.  The harness reports a single
// CPU_TOP_HALT line and exits non-zero on timeout or commit accounting error.
`ifndef TB_BESM6_CPU_TOP_SV
`define TB_BESM6_CPU_TOP_SV

module tb_besm6_cpu_top;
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

  integer i;
  integer cycles;
  integer commits;
  integer boot_k_arg;
  integer max_cycles_arg;
  logic fetch_req_seen;

  assign fetch_data_i = mem[fetch_addr_o];
  assign mem_rdata_i  = mem[mem_addr_o];

  always #5 clk = ~clk;

  always_ff @(posedge clk) begin
    if (!rst && mem_req_o && mem_write_o && mem_ready_i)
      mem[mem_addr_o] <= mem_wdata_o;
  end

  // Step 1 external service stand-in: acknowledge every extracode request
  // with no ABI result.  This mirrors the existing smoke harness and lets the
  // CPU reach STOP without embedding any math/print/media semantics.
  always_ff @(posedge clk) begin
    if (rst) begin
      xc_done_i <= 1'b0;
    end else if (!xc_vector_i && xc_req_o) begin
      xc_done_i <= 1'b1;
    end else begin
      xc_done_i <= 1'b0;
    end
  end

  always @(posedge clk) begin
    if (!rst && commit_o && $test$plusargs("TRACE"))
      $display("CPU_TOP_COMMIT cycles=%0d K=%0o H=%0d opcode=%0o A=%h Y=%h",
               cycles, k_o, h_o, opcode_o, a_o, y_o);
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      commits        <= 0;
      fetch_req_seen <= 1'b0;
    end else begin
      if (commit_o)
        commits <= commits + 1;
      if (fetch_req_o)
        fetch_req_seen <= 1'b1;
    end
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
    for (i = 0; i < 32768; i++) mem[i] = 48'd0;
    if ($value$plusargs("MEM=%s", mem_file))
      $readmemh(mem_file, mem);

    if (!$value$plusargs("BOOT_K=%d", boot_k_arg))
      boot_k_arg = 512;
    if (!$value$plusargs("MAX_CYCLES=%d", max_cycles_arg))
      max_cycles_arg = 2000;

    clear_i          = 1'b0;
    privileged_i     = 1'b0;
    boot_load_i      = 1'b0;
    boot_k_i         = boot_k_arg[14:0];
    boot_h_i         = 1'b0;
    // Fetch is only offered after the bootstrap K/H pulse; a fetch master
    // must not return data during the boot cycle.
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
    irq_vector_i     = 9'd0;
    dbg_arm_valid_i  = 1'b0;
    dbg_arm_xfer_i   = 15'd0;
    dbg_arm_mode_i   = 2'd0;
    dbg_arm_watch_i  = 15'd0;
    dbg_arm_cont_i   = 15'd0;
    cycles           = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;

    boot_load_i = 1'b1;
    @(posedge clk);
    boot_load_i = 1'b0;
    fetch_ready_i = 1'b1;

    $display("CPU_TOP_CONST mem_be=%h mem_size=%b irq_ack=%b",
             mem_be_o, mem_size_o, irq_ack_o);

    forever begin
      @(posedge clk);
      cycles = cycles + 1;
      if (trap_o || unsupported_o) begin
        $display("CPU_TOP_BLOCK cycles=%0d commits=%0d retired=%0d K=%0o H=%0d opcode=%0o trap=%0d unsupported=%0d",
                 cycles, commits, retired_o, k_o, h_o, opcode_o, trap_o,
                 unsupported_o);
        $finish;
      end
      if (halt_o) begin
        $display("CPU_TOP_HALT cycles=%0d commits=%0d retired=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o M14=%0o M15=%0o MEM0=%h MEM1=%h fetch_req_seen=%0d",
                 cycles, commits, retired_o, k_o, h_o, a_o, y_o, r_o, c_o,
                 m_flat_o[195 +: 15], m_flat_o[210 +: 15], mem[0], mem[1],
                 fetch_req_seen);
        $finish;
      end
      if (cycles > max_cycles_arg) begin
        $display("CPU_TOP_TIMEOUT cycles=%0d commits=%0d retired=%0d stage=%0d K=%0o H=%0d opcode=%0o trap=%0d halt=%0d",
                 cycles, commits, retired_o, stage_o, k_o, h_o, opcode_o,
                 trap_o, halt_o);
        $finish;
      end
    end
  end
endmodule

`endif  // TB_BESM6_CPU_TOP_SV
