// besm6_cpu_top_pipe_lockstep_tb -- M4b1 SoC-boundary integration test.
//
// Two complete CPU boundaries run the same directed program through real
// `besm6_mem_controller` + `besm6_ram` instances:
//
//   golden : besm6_cpu_top       -> controller -> 32K x 48 RAM
//   pipe   : besm6_cpu_top_pipe  -> controller -> 32K x 48 RAM
//
// Every RAM starts from an identical image, both CPUs boot K/H through the
// same ports, and the final K/H/A/Y/R/C/ApplyC/M1..M15, retired count, full
// 32768-word memory image and halt/trap/unsupported status are compared.
//
// The directed program is ordinary ISA only (no extracodes): an FPU
// subtraction loop with a store/load round trip, a backward branch and STOP.
//
// Output: CPU_TOP_PIPE_LOCKSTEP PASS ... or precise CPU_TOP_PIPE_DIVERGE lines
// followed by a non-zero exit via $fatal.
`timescale 1ns/1ps

module besm6_cpu_top_pipe_lockstep_tb;
  import besm6_pkg::*;

  localparam int MEM_WORDS = 32768;
  localparam logic [14:0] BOOT_K = 15'h0020;
  localparam int MAX_CYCLES = 20000;
  localparam int MAX_DRAIN  = 512;

  logic clk = 1'b0;
  logic rst = 1'b1;

  // Shared environment / boot controls.
  logic        clear_i;
  logic        privileged_i;
  logic        boot_load_i;
  logic [14:0] boot_k_i;
  logic        boot_h_i;

  // Shared external-service / interrupt / debug ties.
  logic        xc_done_i;
  logic [47:0] xc_a_i;
  logic        xc_a_we_i;
  logic [5:0]  xc_r_i;
  logic        xc_r_we_i;
  logic        xc_halt_i;
  logic        xc_trap_i;
  logic        xc_unsupported_i;
  logic        xc_vector_i;
  logic        xc_intercept_set_i;
  logic        irq_i;
  logic [8:0]  irq_vector_i;
  logic        dbg_arm_valid_i;
  logic [14:0] dbg_arm_xfer_i;
  logic [1:0]  dbg_arm_mode_i;
  logic [14:0] dbg_arm_watch_i;
  logic [14:0] dbg_arm_cont_i;

  // ---------------------------------------------------------------
  // Golden CPU boundary.
  // ---------------------------------------------------------------
  logic [14:0] g_fetch_addr;
  logic        g_fetch_req, g_fetch_ready, g_fetch_error;
  logic [47:0] g_fetch_data;
  logic        g_mem_req, g_mem_write, g_mem_ready, g_mem_error;
  logic [14:0] g_mem_addr;
  logic [47:0] g_mem_wdata, g_mem_rdata;
  logic [5:0]  g_mem_be;
  logic [1:0]  g_mem_size;

  logic        g_xc_req;
  logic [6:0]  g_xc_opcode;
  logic [14:0] g_xc_ea, g_xc_m14, g_xc_return_k;
  logic [47:0] g_xc_a;
  logic [5:0]  g_xc_r;
  logic        g_xc_return_h, g_xc_supervisor, g_xc_privileged;
  logic        g_irq_ack, g_irq_return_h, g_irq_supervisor;
  logic [14:0] g_irq_return_k;
  logic [1:0]  g_sup_mode;
  logic [14:0] g_sup_flags, g_sup_m26, g_sup_m27, g_sup_status;
  logic        g_sup_ret;
  logic [14:0] g_dbg_prev, g_dbg_watch, g_dbg_cont;
  logic        g_dbg_fetch_armed, g_dbg_mem_armed;
  logic [1:0]  g_dbg_mode;
  logic        g_dbg_hit;

  logic        g_commit, g_halt, g_trap, g_unsupported;
  logic        g_valid, g_hold;
  logic [63:0] g_retired;
  logic [6:0]  g_opcode;
  logic [1:0]  g_stage;
  logic [47:0] g_a, g_y;
  logic [5:0]  g_r;
  logic [14:0] g_k, g_c;
  logic        g_h, g_c_active;
  logic [14:0] g_ea, g_effective_addr;
  logic [224:0] g_m_flat;

  // ---------------------------------------------------------------
  // Pipeline CPU boundary under test.
  // ---------------------------------------------------------------
  logic [14:0] p_fetch_addr;
  logic        p_fetch_req, p_fetch_ready, p_fetch_error;
  logic [47:0] p_fetch_data;
  logic        p_mem_req, p_mem_write, p_mem_ready, p_mem_error;
  logic [14:0] p_mem_addr;
  logic [47:0] p_mem_wdata, p_mem_rdata;
  logic [5:0]  p_mem_be;
  logic [1:0]  p_mem_size;

  logic        p_xc_req;
  logic [6:0]  p_xc_opcode;
  logic [14:0] p_xc_ea, p_xc_m14, p_xc_return_k;
  logic [47:0] p_xc_a;
  logic [5:0]  p_xc_r;
  logic        p_xc_return_h, p_xc_supervisor, p_xc_privileged;
  logic        p_irq_ack, p_irq_return_h, p_irq_supervisor;
  logic [14:0] p_irq_return_k;
  logic [1:0]  p_sup_mode;
  logic [14:0] p_sup_flags, p_sup_m26, p_sup_m27, p_sup_status;
  logic        p_sup_ret;
  logic [14:0] p_dbg_prev, p_dbg_watch, p_dbg_cont;
  logic        p_dbg_fetch_armed, p_dbg_mem_armed;
  logic [1:0]  p_dbg_mode;
  logic        p_dbg_hit;

  logic        p_commit, p_halt, p_trap, p_unsupported;
  logic        p_valid, p_hold;
  logic [63:0] p_retired;
  logic [6:0]  p_opcode;
  logic [1:0]  p_stage;
  logic [47:0] p_a, p_y;
  logic [5:0]  p_r;
  logic [14:0] p_k, p_c;
  logic        p_h, p_c_active;
  logic [14:0] p_ea, p_effective_addr;
  logic [224:0] p_m_flat;

  // Controller / RAM port signals.
  logic        g_ctrl_mem_req, g_ctrl_mem_write, g_ctrl_mem_ready;
  logic [14:0] g_ctrl_mem_addr;
  logic [47:0] g_ctrl_mem_wdata, g_ctrl_mem_rdata;
  logic [5:0]  g_ctrl_mem_be;
  logic        g_ctrl_mem_error;
  logic        g_ctrl_page_fault, g_ctrl_write_error;
  logic [8:0]  g_ctrl_page_index;

  logic        p_ctrl_mem_req, p_ctrl_mem_write, p_ctrl_mem_ready;
  logic [14:0] p_ctrl_mem_addr;
  logic [47:0] p_ctrl_mem_wdata, p_ctrl_mem_rdata;
  logic [5:0]  p_ctrl_mem_be;
  logic        p_ctrl_mem_error;
  logic        p_ctrl_page_fault, p_ctrl_write_error;
  logic [8:0]  p_ctrl_page_index;

  logic [47:0] g_ram_rdata, g_ram_fetch_data;
  logic [47:0] p_ram_rdata, p_ram_fetch_data;

  // The functional RAM model has no error port; the SRAM-side error inputs
  // must be explicitly zero.  Leaving them undriven would make the controller
  // error outputs X and, through the golden fault OR, freeze the CPU.
  assign g_ctrl_mem_error = 1'b0;
  assign p_ctrl_mem_error = 1'b0;

  int g_commits = 0;
  int p_commits = 0;
  int cycles = 0;
  int drain_cycles = 0;
  int errors = 0;
  int i;

  always #5 clk = ~clk;

  // Optional diagnostic trace (does not affect the normal PASS path).
  always @(posedge clk) begin
    if (!$test$plusargs("TRACE"))
      ;
    else if (!rst && (g_commit || p_commit))
      $display("TRACE gK=%0o gH=%0d gRet=%0d pK=%0o pH=%0d pRet=%0d",
               g_k, g_h, g_retired, p_k, p_h, p_retired);
  end

  // ---------------------------------------------------------------
  // Golden CPU, controller and RAM.
  // ---------------------------------------------------------------
  besm6_cpu_top u_g_cpu (
    .clk(clk), .rst(rst),
    .clear_i(clear_i), .privileged_i(privileged_i),
    .boot_load_i(boot_load_i), .boot_k_i(boot_k_i), .boot_h_i(boot_h_i),

    .fetch_addr_o(g_fetch_addr), .fetch_req_o(g_fetch_req),
    .fetch_ready_i(g_fetch_ready), .fetch_data_i(g_fetch_data),
    .fetch_error_i(g_fetch_error),

    .mem_req_o(g_mem_req), .mem_write_o(g_mem_write),
    .mem_addr_o(g_mem_addr), .mem_wdata_o(g_mem_wdata),
    .mem_be_o(g_mem_be), .mem_size_o(g_mem_size),
    .mem_ready_i(g_mem_ready), .mem_rdata_i(g_mem_rdata),
    .mem_error_i(g_mem_error),

    .xc_req_o(g_xc_req), .xc_opcode_o(g_xc_opcode), .xc_ea_o(g_xc_ea),
    .xc_m14_o(g_xc_m14), .xc_a_o(g_xc_a), .xc_r_o(g_xc_r),
    .xc_return_k_o(g_xc_return_k), .xc_return_h_o(g_xc_return_h),
    .xc_supervisor_o(g_xc_supervisor), .xc_privileged_o(g_xc_privileged),
    .xc_done_i(xc_done_i), .xc_a_i(xc_a_i), .xc_a_we_i(xc_a_we_i),
    .xc_r_i(xc_r_i), .xc_r_we_i(xc_r_we_i), .xc_halt_i(xc_halt_i),
    .xc_trap_i(xc_trap_i), .xc_unsupported_i(xc_unsupported_i),
    .xc_vector_i(xc_vector_i), .xc_intercept_set_i(xc_intercept_set_i),

    .irq_i(irq_i), .irq_vector_i(irq_vector_i), .irq_ack_o(g_irq_ack),
    .irq_return_k_o(g_irq_return_k), .irq_return_h_o(g_irq_return_h),
    .irq_supervisor_o(g_irq_supervisor),

    .sup_mode_o(g_sup_mode), .sup_saved_flags_o(g_sup_flags),
    .sup_m26_o(g_sup_m26), .sup_m27_o(g_sup_m27),
    .sup_status_o(g_sup_status), .sup_ret_o(g_sup_ret),

    .dbg_arm_valid_i(dbg_arm_valid_i), .dbg_arm_xfer_i(dbg_arm_xfer_i),
    .dbg_arm_mode_i(dbg_arm_mode_i), .dbg_arm_watch_i(dbg_arm_watch_i),
    .dbg_arm_cont_i(dbg_arm_cont_i), .dbg_prev_abort_o(g_dbg_prev),
    .dbg_fetch_armed_o(g_dbg_fetch_armed), .dbg_mem_armed_o(g_dbg_mem_armed),
    .dbg_mode_o(g_dbg_mode), .dbg_watch_addr_o(g_dbg_watch),
    .dbg_hit_o(g_dbg_hit), .dbg_hit_cont_o(g_dbg_cont),

    .commit_o(g_commit), .halt_o(g_halt), .trap_o(g_trap),
    .unsupported_o(g_unsupported), .valid_o(g_valid), .hold_o(g_hold),
    .retired_o(g_retired), .opcode_o(g_opcode), .stage_o(g_stage),
    .a_o(g_a), .y_o(g_y), .r_o(g_r), .k_o(g_k), .h_o(g_h), .c_o(g_c),
    .c_active_o(g_c_active), .ea_o(g_ea), .effective_addr_o(g_effective_addr),
    .m_flat_o(g_m_flat)
  );

  besm6_mem_controller u_g_ctrl (
    .clk(clk), .rst(rst), .clear_i(clear_i),
    .data_req_i(g_mem_req), .data_write_i(g_mem_write),
    .data_addr_i({9'd0, g_mem_addr}), .data_wdata_i(g_mem_wdata),
    .data_be_i(g_mem_be), .data_size_i(g_mem_size),
    .data_ready_o(g_mem_ready), .data_rdata_o(g_mem_rdata),
    .data_error_o(g_mem_error),
    .fetch_req_i(g_fetch_req), .fetch_addr_i({9'd0, g_fetch_addr}),
    .fetch_ready_o(g_fetch_ready), .fetch_rdata_o(g_fetch_data),
    .fetch_error_o(g_fetch_error),
    .mem_req_o(g_ctrl_mem_req), .mem_write_o(g_ctrl_mem_write),
    .mem_addr_o(g_ctrl_mem_addr), .mem_wdata_o(g_ctrl_mem_wdata),
    .mem_be_o(g_ctrl_mem_be), .mem_ready_i(g_ctrl_mem_ready),
    .mem_rdata_i(g_ctrl_mem_rdata), .mem_error_i(g_ctrl_mem_error),
    .page_write_protect_i(1'b0), .refresh_busy_i(1'b0),
    .page_index_o(g_ctrl_page_index), .page_fault_o(g_ctrl_page_fault),
    .write_error_o(g_ctrl_write_error)
  );

  besm6_ram u_g_ram (
    .clk(clk), .rst(rst),
    .req_i(g_ctrl_mem_req), .write_i(g_ctrl_mem_write),
    .addr_i(g_ctrl_mem_addr), .wdata_i(g_ctrl_mem_wdata),
    .fetch_addr_i(g_ctrl_mem_addr),
    .ready_o(g_ctrl_mem_ready), .rdata_o(g_ctrl_mem_rdata),
    .fetch_data_o(g_ram_fetch_data)
  );

  // ---------------------------------------------------------------
  // Pipeline CPU, controller and RAM.
  // ---------------------------------------------------------------
  besm6_cpu_top_pipe u_p_cpu (
    .clk(clk), .rst(rst),
    .clear_i(clear_i), .privileged_i(privileged_i),
    .boot_load_i(boot_load_i), .boot_k_i(boot_k_i), .boot_h_i(boot_h_i),
    .kernel_abi_i(1'b0),

    .fetch_addr_o(p_fetch_addr), .fetch_req_o(p_fetch_req),
    .fetch_ready_i(p_fetch_ready), .fetch_data_i(p_fetch_data),
    .fetch_error_i(p_fetch_error),

    .mem_req_o(p_mem_req), .mem_write_o(p_mem_write),
    .mem_addr_o(p_mem_addr), .mem_wdata_o(p_mem_wdata),
    .mem_be_o(p_mem_be), .mem_size_o(p_mem_size),
    .mem_ready_i(p_mem_ready), .mem_rdata_i(p_mem_rdata),
    .mem_error_i(p_mem_error),

    .xc_req_o(p_xc_req), .xc_opcode_o(p_xc_opcode), .xc_ea_o(p_xc_ea),
    .xc_m14_o(p_xc_m14), .xc_a_o(p_xc_a), .xc_r_o(p_xc_r),
    .xc_return_k_o(p_xc_return_k), .xc_return_h_o(p_xc_return_h),
    .xc_supervisor_o(p_xc_supervisor), .xc_privileged_o(p_xc_privileged),
    .xc_done_i(xc_done_i), .xc_a_i(xc_a_i), .xc_a_we_i(xc_a_we_i),
    .xc_r_i(xc_r_i), .xc_r_we_i(xc_r_we_i), .xc_halt_i(xc_halt_i),
    .xc_trap_i(xc_trap_i), .xc_unsupported_i(xc_unsupported_i),
    .xc_vector_i(xc_vector_i), .xc_intercept_set_i(xc_intercept_set_i),

    .irq_i(irq_i), .irq_vector_i(irq_vector_i), .irq_ack_o(p_irq_ack),
    .irq_return_k_o(p_irq_return_k), .irq_return_h_o(p_irq_return_h),
    .irq_supervisor_o(p_irq_supervisor),

    .sup_mode_o(p_sup_mode), .sup_saved_flags_o(p_sup_flags),
    .sup_m26_o(p_sup_m26), .sup_m27_o(p_sup_m27),
    .sup_status_o(p_sup_status), .sup_ret_o(p_sup_ret),

    .dbg_arm_valid_i(dbg_arm_valid_i), .dbg_arm_xfer_i(dbg_arm_xfer_i),
    .dbg_arm_mode_i(dbg_arm_mode_i), .dbg_arm_watch_i(dbg_arm_watch_i),
    .dbg_arm_cont_i(dbg_arm_cont_i), .dbg_prev_abort_o(p_dbg_prev),
    .dbg_fetch_armed_o(p_dbg_fetch_armed), .dbg_mem_armed_o(p_dbg_mem_armed),
    .dbg_mode_o(p_dbg_mode), .dbg_watch_addr_o(p_dbg_watch),
    .dbg_hit_o(p_dbg_hit), .dbg_hit_cont_o(p_dbg_cont),

    .commit_o(p_commit), .halt_o(p_halt), .trap_o(p_trap),
    .unsupported_o(p_unsupported), .valid_o(p_valid), .hold_o(p_hold),
    .retired_o(p_retired), .opcode_o(p_opcode), .stage_o(p_stage),
    .a_o(p_a), .y_o(p_y), .r_o(p_r), .k_o(p_k), .h_o(p_h), .c_o(p_c),
    .c_active_o(p_c_active), .ea_o(p_ea), .effective_addr_o(p_effective_addr),
    .m_flat_o(p_m_flat)
  );

  besm6_mem_controller u_p_ctrl (
    .clk(clk), .rst(rst), .clear_i(clear_i),
    .data_req_i(p_mem_req), .data_write_i(p_mem_write),
    .data_addr_i({9'd0, p_mem_addr}), .data_wdata_i(p_mem_wdata),
    .data_be_i(p_mem_be), .data_size_i(p_mem_size),
    .data_ready_o(p_mem_ready), .data_rdata_o(p_mem_rdata),
    .data_error_o(p_mem_error),
    .fetch_req_i(p_fetch_req), .fetch_addr_i({9'd0, p_fetch_addr}),
    .fetch_ready_o(p_fetch_ready), .fetch_rdata_o(p_fetch_data),
    .fetch_error_o(p_fetch_error),
    .mem_req_o(p_ctrl_mem_req), .mem_write_o(p_ctrl_mem_write),
    .mem_addr_o(p_ctrl_mem_addr), .mem_wdata_o(p_ctrl_mem_wdata),
    .mem_be_o(p_ctrl_mem_be), .mem_ready_i(p_ctrl_mem_ready),
    .mem_rdata_i(p_ctrl_mem_rdata), .mem_error_i(p_ctrl_mem_error),
    .page_write_protect_i(1'b0), .refresh_busy_i(1'b0),
    .page_index_o(p_ctrl_page_index), .page_fault_o(p_ctrl_page_fault),
    .write_error_o(p_ctrl_write_error)
  );

  besm6_ram u_p_ram (
    .clk(clk), .rst(rst),
    .req_i(p_ctrl_mem_req), .write_i(p_ctrl_mem_write),
    .addr_i(p_ctrl_mem_addr), .wdata_i(p_ctrl_mem_wdata),
    .fetch_addr_i(p_ctrl_mem_addr),
    .ready_o(p_ctrl_mem_ready), .rdata_o(p_ctrl_mem_rdata),
    .fetch_data_o(p_ram_fetch_data)
  );

  // ---------------------------------------------------------------
  // Commit accounting (a second view of retired_o).
  // ---------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (rst) begin
      g_commits <= 0;
      p_commits <= 0;
    end else begin
      if (g_commit)
        g_commits <= g_commits + 1;
      if (p_commit)
        p_commits <= p_commits + 1;
    end
  end

  // ---------------------------------------------------------------
  // Instruction/image helpers.
  // ---------------------------------------------------------------
  function automatic logic [23:0] enc(
      input int op,
      input int rf,
      input int addr
  );
    logic [3:0] lng;
    logic [5:0] sop;
    if (op < 64) begin
      sop = op[5:0];
      enc = {rf[3:0], 1'b0, 1'b0, sop, addr[11:0]};
    end else begin
      lng = op - 64;
      enc = {rf[3:0], 1'b1, lng, addr[14:0]};
    end
  endfunction

  task automatic set_word(input int wa, input logic [47:0] value);
    u_g_ram.mem[wa] = value;
    u_p_ram.mem[wa] = value;
  endtask

  task automatic poke(
      input int wa,
      input int hf,
      input int op,
      input int rf,
      input int addr
  );
    logic [23:0] e;
    e = enc(op, rf, addr);
    if (hf)
      set_word(wa, {u_g_ram.mem[wa][47:24], e});
    else
      set_word(wa, {e, u_g_ram.mem[wa][23:0]});
  endtask

  task automatic check_scalar(
      input string name,
      input logic [63:0] golden,
      input logic [63:0] pipe
  );
    if (golden !== pipe) begin
      errors = errors + 1;
      $display("CPU_TOP_PIPE_DIVERGE %0s golden=%h pipe=%h",
               name, golden, pipe);
    end
  endtask

  initial begin
    // Quiet, non-interrupting external environment.
    clear_i            = 1'b0;
    privileged_i       = 1'b0;
    boot_load_i        = 1'b0;
    boot_k_i           = BOOT_K;
    boot_h_i           = 1'b0;
    xc_done_i          = 1'b0;
    xc_a_i             = 48'd0;
    xc_a_we_i          = 1'b0;
    xc_r_i             = 6'd0;
    xc_r_we_i          = 1'b0;
    xc_halt_i          = 1'b0;
    xc_trap_i          = 1'b0;
    xc_unsupported_i   = 1'b0;
    xc_vector_i        = 1'b0;
    xc_intercept_set_i = 1'b0;
    irq_i              = 1'b0;
    irq_vector_i       = 9'd0;
    dbg_arm_valid_i    = 1'b0;
    dbg_arm_xfer_i     = 15'd0;
    dbg_arm_mode_i     = 2'd0;
    dbg_arm_watch_i    = 15'd0;
    dbg_arm_cont_i     = 15'd0;

    // Let both RAM initial blocks clear, then install the identical program
    // image into both banks.
    #1;
    for (i = 0; i < MEM_WORDS; i = i + 1) begin
      u_g_ram.mem[i] = 48'd0;
      u_p_ram.mem[i] = 48'd0;
    end

    // Directed program: FPU subtraction loop (3 -> 2 -> 1 -> 0), a store/
    // load round trip, a backward conditional branch and STOP.  No extracodes.
    //   0x20L VTM  M2 <- 0x0123
    //   0x20R XTA  A <- [0x100] = 3.0
    //   0x21L A-X  A <- A - [0x101] = A - 1.0
    //   0x21R ATX  [0x200] <- A
    //   0x22L NTR  R <- 4 (A!=0 branch mode)
    //   0x22R U1A  0x21 while A != 0
    //   0x23L XTA  A <- [0x200] (final stored zero)
    //   0x23R AOX  A <- A | [0x102] = 5
    //   0x24L STOP
    poke(15'h0020, 0, OP_VTM,       2, 15'h0123);
    poke(15'h0020, 1, OP_XTA,       0, 15'h0100);
    poke(15'h0021, 0, OP_A_MINUS_X, 0, 15'h0101);
    poke(15'h0021, 1, OP_ATX,       0, 15'h0200);
    poke(15'h0022, 0, OP_NTR,       0, 15'h0004);
    poke(15'h0022, 1, OP_U1A,       0, 15'h0021);
    poke(15'h0023, 0, OP_XTA,       0, 15'h0200);
    poke(15'h0023, 1, OP_AOX,       0, 15'h0102);
    poke(15'h0024, 0, OP_STOP,      0, 15'h0000);

    set_word(15'h0100, 48'h04C000000000);  // +3.0 (exp=2, mant=0.75)
    set_word(15'h0101, 48'h028000000000);  // +1.0 (exp=1, mant=0.5)
    set_word(15'h0102, 48'h000000000005);  // integer 5
    set_word(15'h0200, 48'h0000DEADBEEF);  // overwritten by the loop

    // Prove both banks start identical before either CPU runs.
    for (i = 0; i < MEM_WORDS; i = i + 1) begin
      if (u_g_ram.mem[i] !== u_p_ram.mem[i]) begin
        $display("CPU_TOP_PIPE_INIT_DIVERGE addr=%0d golden=%h pipe=%h",
                 i, u_g_ram.mem[i], u_p_ram.mem[i]);
        errors = errors + 1;
      end
    end
    if (errors != 0)
      $fatal(1, "CPU_TOP_PIPE_LOCKSTEP FAIL initial memory mismatch");

    // Reset both controllers/CPUs, then pulse the same bootstrap K/H.
    repeat (3) @(posedge clk);
    rst         = 1'b0;
    boot_load_i = 1'b1;
    @(posedge clk);
    boot_load_i = 1'b0;

    // Run until both CPUs halt (or timeout).
    while ((!g_halt || !p_halt) && cycles < MAX_CYCLES) begin
      @(posedge clk);
      cycles = cycles + 1;
    end

    if (!g_halt || !p_halt) begin
      $display("CPU_TOP_PIPE_TIMEOUT cycles=%0d g_halt=%0d p_halt=%0d",
               cycles, g_halt, p_halt);
      $fatal(1, "CPU_TOP_PIPE_LOCKSTEP FAIL timeout");
    end

    // Posted writes may still be in either controller queue when STOP halts
    // the CPU.  Drain both before comparing the full memory image.
    while (((u_g_ctrl.state != 2'd0) || (u_g_ctrl.count != 4'd0) ||
            (u_p_ctrl.state != 2'd0) || (u_p_ctrl.count != 4'd0)) &&
           drain_cycles < MAX_DRAIN) begin
      @(posedge clk);
      drain_cycles = drain_cycles + 1;
    end
    if ((u_g_ctrl.state != 2'd0) || (u_g_ctrl.count != 4'd0) ||
        (u_p_ctrl.state != 2'd0) || (u_p_ctrl.count != 4'd0)) begin
      $display("CPU_TOP_PIPE_DRAIN_TIMEOUT g_state=%0d g_count=%0d p_state=%0d p_count=%0d",
               u_g_ctrl.state, u_g_ctrl.count, u_p_ctrl.state, u_p_ctrl.count);
      $fatal(1, "CPU_TOP_PIPE_LOCKSTEP FAIL drain timeout");
    end

    // Architectural and terminal comparison.
    check_scalar("retired",     g_retired,     p_retired);
    check_scalar("g_commits",   g_commits,     g_retired);
    check_scalar("p_commits",   p_commits,     p_retired);
    check_scalar("commits",     g_commits,     p_commits);
    check_scalar("k",           {49'd0, g_k},  {49'd0, p_k});
    check_scalar("h",           {63'd0, g_h},  {63'd0, p_h});
    check_scalar("a",           g_a,           p_a);
    check_scalar("y",           g_y,           p_y);
    check_scalar("r",           {58'd0, g_r},  {58'd0, p_r});
    check_scalar("c",           {49'd0, g_c},  {49'd0, p_c});
    check_scalar("c_active",    {63'd0, g_c_active}, {63'd0, p_c_active});
    if (g_m_flat !== p_m_flat) begin
      errors = errors + 1;
      $display("CPU_TOP_PIPE_DIVERGE m_flat golden=%h pipe=%h",
               g_m_flat, p_m_flat);
    end
    check_scalar("halt",        {63'd0, g_halt}, {63'd0, p_halt});
    check_scalar("trap",        {63'd0, g_trap}, {63'd0, p_trap});
    check_scalar("unsupported", {63'd0, g_unsupported},
                                 {63'd0, p_unsupported});

    // Full 32768-word memory comparison.
    for (i = 0; i < MEM_WORDS; i = i + 1) begin
      if (u_g_ram.mem[i] !== u_p_ram.mem[i]) begin
        errors = errors + 1;
        if (errors <= 8)
          $display("CPU_TOP_PIPE_DIVERGE mem[%0d] golden=%h pipe=%h",
                   i, u_g_ram.mem[i], u_p_ram.mem[i]);
      end
    end

    if (errors != 0)
      $fatal(1, "CPU_TOP_PIPE_LOCKSTEP FAIL errors=%0d", errors);

    $display("CPU_TOP_PIPE_LOCKSTEP PASS retired=%0d commits=%0d K=%0o H=%0d A=%h Y=%h R=%h C=%0o ApplyC=%0d M2=%0o MEM200=%h memory_words=%0d halt=%0d trap=%0d unsupported=%0d cycles=%0d",
             p_retired, p_commits, p_k, p_h, p_a, p_y, p_r, p_c,
             p_c_active, p_m_flat[15 +: 15], u_p_ram.mem[15'h0200],
             MEM_WORDS, p_halt, p_trap, p_unsupported, cycles);
    $finish;
  end

  // Hard simulation guard independent of the CPU timeout path.
  initial begin
    #(MAX_CYCLES * 10 + 10000);
    $display("CPU_TOP_PIPE_WATCHDOG");
    $fatal(1, "CPU_TOP_PIPE_LOCKSTEP FAIL watchdog");
  end

endmodule
