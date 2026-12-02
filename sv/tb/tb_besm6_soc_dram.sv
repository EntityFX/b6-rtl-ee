// tb_besm6_soc_dram -- CPU -> bus -> MC -> DRAM controller -> DRAM model.
//
// The DRAM model is the same abstract 4-bank device used by tb_besm6_dram.
// It is initialized with a smoke fixture, then the SoC boots at K=0x200.  The
// test checks the architectural result, the stored word, zero timing
// violations, and at least one refresh burst while the CPU is halted.
`ifndef TB_BESM6_SOC_DRAM_SV
`define TB_BESM6_SOC_DRAM_SV

module tb_besm6_soc_dram;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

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

  logic        bus_refresh_req_i;
  logic        bus_refresh_ack_o;

  logic        service_req_i;
  logic        service_write_i;
  logic [23:0] service_addr_i;
  logic [47:0] service_wdata_i;
  logic [5:0]  service_be_i;
  logic [1:0]  service_size_i;
  logic        service_ready_o;
  logic [47:0] service_rdata_o;
  logic        service_error_o;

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

  logic [8:0]  page_index_o;
  logic        page_fault_o;
  logic        write_error_o;

  logic        csr_we_i;
  logic [3:0]  csr_addr_i;
  logic [15:0] csr_wdata_i;
  logic [15:0] csr_rdata_o;

  logic        dram_cs_n;
  logic        dram_ras_n;
  logic        dram_cas_n;
  logic        dram_we_n;
  logic [1:0]  dram_ba;
  logic [13:0] dram_a;
  logic [47:0] dram_dq_o;
  logic [47:0] dram_dq_i;
  logic [5:0]  dram_dqm;
  logic        dram_rdy_i;

  logic        dram_refresh_active_o;
  logic        dram_refresh_pending_o;
  logic [7:0]  dram_refresh_row_o;
  logic [15:0] dram_refresh_count_o;
  logic [15:0] dram_dma_starve_o;
  logic        dram_dma_starved_o;

  logic [47:0] prog [0:32767];
  logic [8*256-1:0] mem_file;
  integer i;
  integer cycles;
  integer errors;
  integer max_cycles_arg;

  integer m_trcd = 3;
  integer m_tras = 8;
  integer m_trp  = 3;
  integer m_tcas = 2;
  integer viol_count;
  integer ref_count;
  integer act_count;
  integer rd_count;
  integer wr_count;
  integer pre_count;
  logic [3:0] bank_open;
  integer last_act_cycle;

  besm6_soc_dram_top dut (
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
    .bus_refresh_req_i(bus_refresh_req_i),
    .bus_refresh_ack_o(bus_refresh_ack_o),
    .service_req_i(service_req_i),
    .service_write_i(service_write_i),
    .service_addr_i(service_addr_i),
    .service_wdata_i(service_wdata_i),
    .service_be_i(service_be_i),
    .service_size_i(service_size_i),
    .service_ready_o(service_ready_o),
    .service_rdata_o(service_rdata_o),
    .service_error_o(service_error_o),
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
    .m_flat_o(m_flat_o),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o),
    .csr_we_i(csr_we_i),
    .csr_addr_i(csr_addr_i),
    .csr_wdata_i(csr_wdata_i),
    .csr_rdata_o(csr_rdata_o),
    .dram_cs_n(dram_cs_n),
    .dram_ras_n(dram_ras_n),
    .dram_cas_n(dram_cas_n),
    .dram_we_n(dram_we_n),
    .dram_ba(dram_ba),
    .dram_a(dram_a),
    .dram_dq_o(dram_dq_o),
    .dram_dq_i(dram_dq_i),
    .dram_dqm(dram_dqm),
    .dram_rdy_i(dram_rdy_i),
    .dram_refresh_active_o(dram_refresh_active_o),
    .dram_refresh_pending_o(dram_refresh_pending_o),
    .dram_refresh_row_o(dram_refresh_row_o),
    .dram_refresh_count_o(dram_refresh_count_o),
    .dram_dma_starve_o(dram_dma_starve_o),
    .dram_dma_starved_o(dram_dma_starved_o)
  );

  besm6_dram_model u_dram (
    .clk(clk),
    .rst(rst),
    .cfg_trcd(m_trcd),
    .cfg_tras(m_tras),
    .cfg_trp(m_trp),
    .cfg_tcas(m_tcas),
    .cs_n(dram_cs_n),
    .ras_n(dram_ras_n),
    .cas_n(dram_cas_n),
    .we_n(dram_we_n),
    .ba(dram_ba),
    .a(dram_a),
    .dq_o(dram_dq_o),
    .dq_i(dram_dq_i),
    .dqm(dram_dqm),
    .rdy_o(dram_rdy_i),
    .viol_count(viol_count),
    .ref_count(ref_count),
    .act_count(act_count),
    .rd_count(rd_count),
    .wr_count(wr_count),
    .pre_count(pre_count),
    .bank_open_o(bank_open),
    .last_act_cycle_o(last_act_cycle)
  );

  task automatic check(input logic cond, input string msg);
    if (!cond) begin
      errors = errors + 1;
      $display("SOC_DRAM_ERROR %s", msg);
    end
  endtask

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      prog[i] = 48'd0;
    if ($value$plusargs("MEM=%s", mem_file))
      $readmemh(mem_file, prog);
    if (!$value$plusargs("MAX_CYCLES=%d", max_cycles_arg))
      max_cycles_arg = 20000;

    clear_i             = 1'b0;
    privileged_i        = 1'b0;
    boot_load_i         = 1'b0;
    boot_k_i            = 15'o1000;
    boot_h_i            = 1'b0;
    boot_overlay_en_i   = 1'b0;
    boot_copy_start_i   = 1'b0;
    bus_refresh_req_i   = 1'b0;
    service_req_i       = 1'b0;
    service_write_i     = 1'b0;
    service_addr_i      = 24'd0;
    service_wdata_i     = 48'd0;
    service_be_i        = 6'd0;
    service_size_i      = 2'd0;
    xc_done_i           = 1'b0;
    xc_a_i              = 48'd0;
    xc_a_we_i           = 1'b0;
    xc_r_i              = 6'd0;
    xc_r_we_i           = 1'b0;
    xc_halt_i           = 1'b0;
    xc_trap_i           = 1'b0;
    xc_unsupported_i    = 1'b0;
    xc_vector_i         = 1'b0;
    irq_i               = 1'b0;
    irq_vector_i        = 9'd0;
    dbg_arm_valid_i     = 1'b0;
    dbg_arm_xfer_i      = 15'd0;
    dbg_arm_mode_i      = 2'd0;
    dbg_arm_watch_i     = 15'd0;
    dbg_arm_cont_i      = 15'd0;
    csr_we_i            = 1'b0;
    csr_addr_i          = 4'd0;
    csr_wdata_i         = 16'd0;
    cycles              = 0;
    errors              = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    for (i = 0; i < 32768; i = i + 1)
      u_dram.mem[i] = prog[i];

    boot_load_i = 1'b1;
    @(posedge clk);
    boot_load_i = 1'b0;

    wait (halt_o || trap_o || unsupported_o || (cycles > max_cycles_arg));
    // Let the DRAM controller run at least one refresh burst while idle.
    repeat (600) @(posedge clk);

    check(halt_o, "CPU did not halt");
    check(!trap_o && !unsupported_o, "unexpected trap/unsupported");
    check(retired_o == 64'd3, "retired count must be 3");
    check(a_o == 48'h123456789ABC, "A mismatch");
    check(u_dram.mem[15'h0001] == 48'h123456789ABC, "MEM1 mismatch");
    check(u_dram.mem[15'h0000] == 48'd0, "MEM0 must stay zero");
    check(viol_count == 0, "DRAM timing violations");
    check(ref_count > 0, "no DRAM refresh burst observed");
    check(!page_fault_o && !write_error_o, "memory-controller status fault");

    if (errors == 0)
      $display("TB_BESM6_SOC_DRAM PASS cycles=%0d retired=%0d A=%h MEM1=%h ref=%0d act=%0d rd=%0d wr=%0d pre=%0d",
               cycles, retired_o, a_o, u_dram.mem[15'h0001], ref_count,
               act_count, rd_count, wr_count, pre_count);
    else
      $display("TB_BESM6_SOC_DRAM FAIL errors=%0d cycles=%0d retired=%0d A=%h MEM1=%h ref=%0d viol=%0d",
               errors, cycles, retired_o, a_o, u_dram.mem[15'h0001], ref_count,
               viol_count);
    $finish;
  end

  always @(posedge clk) begin
    if (!rst)
      cycles = cycles + 1;
  end
endmodule

`endif  // TB_BESM6_SOC_DRAM_SV
