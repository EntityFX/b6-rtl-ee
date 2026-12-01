// Directed assertion / monitor testbench for the BESM-6 SoC blocks.
//
// It instantiates the real RTL blocks (besm6_bus, besm6_mem_controller,
// besm6_mmu, besm6_irq_ctrl, besm6_boot_rom) together with the reusable
// checkers from sv/tb/besm6_checkers.sv, drives positive scenarios, and then
// runs one deliberate negative control per checker.  The negative controls
// must make their checker report errors; the positive run must leave every
// main checker at zero.  Final line:
//
//   TB_BESM6_ASSERTIONS PASS checks=N
//   TB_BESM6_ASSERTIONS FAIL errors=N
//
// Checker summary lines:
//   CHECKER     bus|mmu|irq|boot errors=N
//   NEG_CHECKER bus|mmu|irq|boot errors=N
//
// Icarus 12 note: stimulus changes on the falling edge, observations sample the
// rising edge before the DUT's nonblocking updates.  The checkers themselves
// are clocked always_ff observers (see besm6_checkers.sv).
`timescale 1ns/1ps

module tb_besm6_assertions;

  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic rst = 1'b1;

  integer errors = 0;
  integer checks = 0;
  integer init_i;

  task automatic chk(input logic cond, input string label);
    begin
      checks = checks + 1;
      if (cond !== 1'b1) begin
        errors = errors + 1;
        $display("ASSERT_FAIL %s", label);
      end
    end
  endtask

  // =========================================================================
  // Bus + memory controller (real RTL, small SRAM model).
  // =========================================================================
  logic        b_refresh_req;
  logic        b_refresh_ack;

  logic        b_f_req, b_f_write;
  logic [23:0] b_f_addr;
  logic [47:0] b_f_wdata;
  logic [5:0]  b_f_be;
  logic [1:0]  b_f_size;
  logic        b_f_ready;
  logic [47:0] b_f_rdata;
  logic        b_f_error;

  logic        b_d_req, b_d_write;
  logic [23:0] b_d_addr;
  logic [47:0] b_d_wdata;
  logic [5:0]  b_d_be;
  logic [1:0]  b_d_size;
  logic        b_d_ready;
  logic [47:0] b_d_rdata;
  logic        b_d_error;

  logic        b_s_req, b_s_write;
  logic [23:0] b_s_addr;
  logic [47:0] b_s_wdata;
  logic [5:0]  b_s_be;
  logic [1:0]  b_s_size;
  logic        b_s_ready;
  logic [47:0] b_s_rdata;
  logic        b_s_error;

  logic        b_mc_req, b_mc_write;
  logic [23:0] b_mc_addr;
  logic [47:0] b_mc_wdata;
  logic [5:0]  b_mc_be;
  logic [1:0]  b_mc_size;
  logic [1:0]  b_mc_src;
  logic        b_mc_ready;
  logic [47:0] b_mc_rdata;
  logic        b_mc_error;

  besm6_bus u_bus (
    .clk(clk), .rst(rst),
    .refresh_req_i(b_refresh_req), .refresh_ack_o(b_refresh_ack),
    .fetch_req_i(b_f_req), .fetch_write_i(b_f_write),
    .fetch_addr_i(b_f_addr), .fetch_wdata_i(b_f_wdata),
    .fetch_be_i(b_f_be), .fetch_size_i(b_f_size),
    .fetch_ready_o(b_f_ready), .fetch_rdata_o(b_f_rdata),
    .fetch_error_o(b_f_error),
    .data_req_i(b_d_req), .data_write_i(b_d_write),
    .data_addr_i(b_d_addr), .data_wdata_i(b_d_wdata),
    .data_be_i(b_d_be), .data_size_i(b_d_size),
    .data_ready_o(b_d_ready), .data_rdata_o(b_d_rdata),
    .data_error_o(b_d_error),
    .service_req_i(b_s_req), .service_write_i(b_s_write),
    .service_addr_i(b_s_addr), .service_wdata_i(b_s_wdata),
    .service_be_i(b_s_be), .service_size_i(b_s_size),
    .service_ready_o(b_s_ready), .service_rdata_o(b_s_rdata),
    .service_error_o(b_s_error),
    .mc_req_o(b_mc_req), .mc_write_o(b_mc_write),
    .mc_addr_o(b_mc_addr), .mc_wdata_o(b_mc_wdata),
    .mc_be_o(b_mc_be), .mc_size_o(b_mc_size), .mc_src_o(b_mc_src),
    .mc_ready_i(b_mc_ready), .mc_rdata_i(b_mc_rdata),
    .mc_error_i(b_mc_error)
  );

  // Combinational bus -> controller bridge.  The bus holds mc_req_i for the
  // whole transaction (one level per transaction); the controller consumes a
  // store in the cycle data_req_i is high, so the bridge must not re-pulse a
  // store.  Because the bus drops mc_req_i as soon as mc_ready_i completes,
  // the level is exactly one pulse for stores and a held request for
  // loads/fetches, which is what the controller expects.
  logic        c_req, c_write;
  logic [23:0] c_addr;
  logic [47:0] c_wdata;
  logic [5:0]  c_be;
  logic [1:0]  c_size;
  logic        c_ready, c_error;
  logic [47:0] c_rdata;

  logic        cf_req;
  logic [23:0] cf_addr;
  logic        cf_ready, cf_error;
  logic [47:0] cf_rdata;

  assign c_req    = b_mc_req && ((b_mc_src == 2'd2) || (b_mc_src == 2'd3));
  assign c_write  = b_mc_write;
  assign c_addr   = b_mc_addr;
  assign c_wdata  = b_mc_wdata;
  assign c_be     = b_mc_be;
  assign c_size   = b_mc_size;

  assign cf_req   = b_mc_req && (b_mc_src == 2'd1);
  assign cf_addr  = b_mc_addr;

  assign b_mc_ready = (b_mc_src == 2'd1) ? cf_ready :
                      (b_mc_src == 2'd0) ? 1'b1     : c_ready;
  assign b_mc_rdata = (b_mc_src == 2'd1) ? cf_rdata : c_rdata;
  assign b_mc_error = (b_mc_src == 2'd1) ? cf_error : c_error;

  // Controller SRAM adapter.
  logic        mc_mem_req, mc_mem_write;
  logic [14:0] mc_mem_addr;
  logic [47:0] mc_mem_wdata;
  logic [5:0]  mc_mem_be;
  logic        mc_mem_ready;
  logic [47:0] mc_mem_rdata;
  logic        mc_mem_error;
  logic [8:0]  mc_page_index;
  logic        mc_page_fault, mc_write_error;

  logic [47:0] mem [0:32767];
  logic [7:0]  sram_wait;
  logic        sram_err;

  assign mc_mem_ready = mc_mem_req && (sram_wait == 8'd0);
  assign mc_mem_rdata = mem[mc_mem_addr];
  assign mc_mem_error = sram_err && mc_mem_req;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      sram_wait <= 8'd0;
    else if (mc_mem_req && !mc_mem_ready && (sram_wait != 8'd0))
      sram_wait <= sram_wait - 8'd1;
  end

  always @(posedge clk) begin
    if (!rst && mc_mem_req && mc_mem_write && mc_mem_ready)
      mem[mc_mem_addr] = mc_mem_wdata;
  end

  besm6_mem_controller u_mc (
    .clk(clk), .rst(rst), .clear_i(1'b0),
    .data_req_i(c_req), .data_write_i(c_write), .data_addr_i(c_addr),
    .data_wdata_i(c_wdata), .data_be_i(c_be), .data_size_i(c_size),
    .data_ready_o(c_ready), .data_rdata_o(c_rdata), .data_error_o(c_error),
    .fetch_req_i(cf_req), .fetch_addr_i(cf_addr),
    .fetch_ready_o(cf_ready), .fetch_rdata_o(cf_rdata),
    .fetch_error_o(cf_error),
    .mem_req_o(mc_mem_req), .mem_write_o(mc_mem_write),
    .mem_addr_o(mc_mem_addr), .mem_wdata_o(mc_mem_wdata),
    .mem_be_o(mc_mem_be), .mem_ready_i(mc_mem_ready),
    .mem_rdata_i(mc_mem_rdata), .mem_error_i(mc_mem_error),
    .page_write_protect_i(1'b0), .refresh_busy_i(1'b0),
    .page_index_o(mc_page_index), .page_fault_o(mc_page_fault),
    .write_error_o(mc_write_error)
  );

  logic [31:0] bus_errors;
  besm6_bus_checker u_bus_checker (
    .clk(clk), .rst(rst), .enable_i(1'b1),
    .refresh_req_i(b_refresh_req), .refresh_ack_i(b_refresh_ack),
    .fetch_req_i(b_f_req), .fetch_ready_i(b_f_ready),
    .fetch_error_i(b_f_error),
    .data_req_i(b_d_req), .data_ready_i(b_d_ready),
    .data_error_i(b_d_error),
    .service_req_i(b_s_req), .service_ready_i(b_s_ready),
    .service_error_i(b_s_error),
    .mc_req_i(b_mc_req), .mc_write_i(b_mc_write),
    .mc_addr_i(b_mc_addr), .mc_wdata_i(b_mc_wdata),
    .mc_be_i(b_mc_be), .mc_size_i(b_mc_size), .mc_src_i(b_mc_src),
    .mc_ready_i(b_mc_ready), .mc_error_i(b_mc_error),
    .errors_o(bus_errors)
  );

  // Dedicated negative-control checker: synthetic protocol violations.
  logic        nb_f_req, nb_f_ready, nb_f_error;
  logic [31:0] neg_bus_errors;

  besm6_bus_checker u_bus_checker_neg (
    .clk(clk), .rst(rst), .enable_i(1'b1),
    .refresh_req_i(1'b0), .refresh_ack_i(1'b0),
    .fetch_req_i(nb_f_req), .fetch_ready_i(nb_f_ready),
    .fetch_error_i(nb_f_error),
    .data_req_i(1'b0), .data_ready_i(1'b0), .data_error_i(1'b0),
    .service_req_i(1'b0), .service_ready_i(1'b0), .service_error_i(1'b0),
    .mc_req_i(1'b0), .mc_write_i(1'b0), .mc_addr_i(24'd0),
    .mc_wdata_i(48'd0), .mc_be_i(6'd0), .mc_size_i(2'd0),
    .mc_src_i(2'd1), .mc_ready_i(1'b0), .mc_error_i(1'b0),
    .errors_o(neg_bus_errors)
  );

  task automatic bus_idle();
    begin
      b_refresh_req = 1'b0;
      b_f_req = 1'b0; b_f_write = 1'b0; b_f_addr = 24'd0;
      b_f_wdata = 48'd0; b_f_be = 6'h3F; b_f_size = 2'd0;
      b_d_req = 1'b0; b_d_write = 1'b0; b_d_addr = 24'd0;
      b_d_wdata = 48'd0; b_d_be = 6'h3F; b_d_size = 2'd0;
      b_s_req = 1'b0; b_s_write = 1'b0; b_s_addr = 24'd0;
      b_s_wdata = 48'd0; b_s_be = 6'h3F; b_s_size = 2'd0;
      sram_wait = 8'd0;
      sram_err  = 1'b0;
    end
  endtask

  task automatic bus_fetch_read(input logic [23:0] a,
                                output logic [47:0] d,
                                output logic err, output logic ok);
    integer g;
    begin
      ok = 1'b0; d = 48'd0; err = 1'b0;
      @(negedge clk);
      b_f_req = 1'b1; b_f_write = 1'b0; b_f_addr = a;
      b_f_wdata = 48'd0; b_f_be = 6'h3F; b_f_size = 2'd0;
      for (g = 0; g < 400 && !ok; g = g + 1) begin
        @(posedge clk);
        if (b_f_ready) begin
          d = b_f_rdata; err = b_f_error; ok = 1'b1;
        end
      end
      @(negedge clk);
      b_f_req = 1'b0;
    end
  endtask

  task automatic bus_data_write(input logic [23:0] a, input logic [47:0] d,
                                output logic ok, output logic err);
    integer g;
    begin
      ok = 1'b0; err = 1'b0;
      @(negedge clk);
      b_d_req = 1'b1; b_d_write = 1'b1; b_d_addr = a;
      b_d_wdata = d; b_d_be = 6'h3F; b_d_size = 2'd0;
      for (g = 0; g < 400 && !ok; g = g + 1) begin
        @(posedge clk);
        if (b_d_ready) begin err = b_d_error; ok = 1'b1; end
      end
      @(negedge clk);
      b_d_req = 1'b0; b_d_write = 1'b0;
    end
  endtask

  task automatic bus_data_read(input logic [23:0] a,
                               output logic [47:0] d,
                               output logic err, output logic ok);
    integer g;
    begin
      ok = 1'b0; d = 48'd0; err = 1'b0;
      @(negedge clk);
      b_d_req = 1'b1; b_d_write = 1'b0; b_d_addr = a;
      b_d_wdata = 48'd0; b_d_be = 6'h3F; b_d_size = 2'd0;
      for (g = 0; g < 400 && !ok; g = g + 1) begin
        @(posedge clk);
        if (b_d_ready) begin d = b_d_rdata; err = b_d_error; ok = 1'b1; end
      end
      @(negedge clk);
      b_d_req = 1'b0;
    end
  endtask

  task automatic bus_service_write(input logic [23:0] a, input logic [47:0] d,
                                   output logic ok, output logic err);
    integer g;
    begin
      ok = 1'b0; err = 1'b0;
      @(negedge clk);
      b_s_req = 1'b1; b_s_write = 1'b1; b_s_addr = a;
      b_s_wdata = d; b_s_be = 6'h3F; b_s_size = 2'd0;
      for (g = 0; g < 400 && !ok; g = g + 1) begin
        @(posedge clk);
        if (b_s_ready) begin err = b_s_error; ok = 1'b1; end
      end
      @(negedge clk);
      b_s_req = 1'b0; b_s_write = 1'b0;
    end
  endtask

  task automatic bus_service_read(input logic [23:0] a,
                                  output logic [47:0] d,
                                  output logic err, output logic ok);
    integer g;
    begin
      ok = 1'b0; d = 48'd0; err = 1'b0;
      @(negedge clk);
      b_s_req = 1'b1; b_s_write = 1'b0; b_s_addr = a;
      b_s_wdata = 48'd0; b_s_be = 6'h3F; b_s_size = 2'd0;
      for (g = 0; g < 400 && !ok; g = g + 1) begin
        @(posedge clk);
        if (b_s_ready) begin d = b_s_rdata; err = b_s_error; ok = 1'b1; end
      end
      @(negedge clk);
      b_s_req = 1'b0;
    end
  endtask

  task automatic bus_refresh(output logic ok);
    integer g;
    begin
      ok = 1'b0;
      @(negedge clk);
      b_refresh_req = 1'b1;
      for (g = 0; g < 40 && !ok; g = g + 1) begin
        @(posedge clk);
        if (b_refresh_ack) ok = 1'b1;
      end
      @(negedge clk);
      b_refresh_req = 1'b0;
    end
  endtask

  task automatic bus_held_request();
    integer g;
    integer pulses;
    begin
      pulses = 0;
      @(negedge clk);
      b_f_req = 1'b1; b_f_write = 1'b0; b_f_addr = 24'h0258;
      b_f_wdata = 48'd0; b_f_be = 6'h3F; b_f_size = 2'd0;
      for (g = 0; g < 40; g = g + 1) begin
        @(posedge clk);
        if (b_f_ready) pulses = pulses + 1;
      end
      @(negedge clk);
      b_f_req = 1'b0;
      chk(pulses == 1, "bus: held request completed exactly once");
    end
  endtask

  task automatic bus_arbitration();
    integer g;
    integer first;
    logic got_f, got_d;
    begin
      got_f = 1'b0; got_d = 1'b0; first = -1;
      @(negedge clk);
      b_f_req = 1'b1; b_f_write = 1'b0; b_f_addr = 24'h02BC;
      b_f_wdata = 48'd0; b_f_be = 6'h3F; b_f_size = 2'd0;
      b_d_req = 1'b1; b_d_write = 1'b0; b_d_addr = 24'h02C0;
      b_d_wdata = 48'd0; b_d_be = 6'h3F; b_d_size = 2'd0;
      for (g = 0; g < 400 && !(got_f && got_d); g = g + 1) begin
        @(posedge clk);
        if (b_f_ready && !got_f) begin got_f = 1'b1; if (first < 0) first = 0; end
        if (b_d_ready && !got_d) begin got_d = 1'b1; if (first < 0) first = 1; end
      end
      @(negedge clk);
      b_f_req = 1'b0;
      b_d_req = 1'b0;
      chk(got_f && got_d, "bus: both competing masters completed");
      chk(first == 0, "bus: fetch wins at equal age");
    end
  endtask

  task automatic bus_negative_control();
    integer errors_before;
    begin
      errors_before = neg_bus_errors;
      // Ready with no active transaction, held for a second cycle so the
      // duplicate-completion check also fires.
      @(negedge clk);
      nb_f_req = 1'b1; nb_f_ready = 1'b1; nb_f_error = 1'b0;
      @(posedge clk);
      @(posedge clk);
      @(negedge clk);
      nb_f_ready = 1'b0;
      // Error without ready.
      @(negedge clk);
      nb_f_error = 1'b1;
      @(posedge clk);
      @(negedge clk);
      nb_f_error = 1'b0;
      nb_f_req = 1'b0;
      @(posedge clk);
      chk(neg_bus_errors > errors_before, "bus checker negative control fired");
    end
  endtask

  // =========================================================================
  // MMU.
  // =========================================================================
  localparam logic [1:0] AK_FETCH = 2'd0;
  localparam logic [1:0] AK_READ  = 2'd1;
  localparam logic [1:0] AK_WRITE = 2'd2;

  localparam logic [2:0] FC_NONE       = 3'd0;
  localparam logic [2:0] FC_UNMAPPED   = 3'd1;
  localparam logic [2:0] FC_SUPERVISOR = 3'd2;
  localparam logic [2:0] FC_ROM_WRITE  = 3'd3;
  localparam logic [2:0] FC_WRITE      = 3'd4;
  localparam logic [2:0] FC_READ       = 3'd5;
  localparam logic [2:0] FC_EXEC       = 3'd6;
  localparam logic [2:0] FC_BAD_ACCESS = 3'd7;

  logic        mmu_clear;
  logic        mmu_csr_we;
  logic [5:0]  mmu_csr_addr;
  logic [12:0] mmu_csr_wdata;
  logic        mmu_bypass;
  logic [14:0] mmu_vaddr;
  logic [1:0]  mmu_access;
  logic        mmu_supervisor;
  logic        mmu_rom_en;
  logic [5:0]  mmu_rom_base, mmu_rom_end;
  logic [14:0] mmu_paddr;
  logic [23:0] mmu_sys;
  logic        mmu_fault;
  logic [2:0]  mmu_fault_code;

  logic        mmu_req_intent;
  logic        mmu_bus_req;
  assign mmu_bus_req = mmu_req_intent && !mmu_fault;

  logic [14:0] mmu_neg_inject;
  logic [31:0] mmu_errors, neg_mmu_errors;

  besm6_mmu u_mmu (
    .clk(clk), .rst(rst), .clear_i(mmu_clear),
    .csr_we_i(mmu_csr_we), .csr_addr_i(mmu_csr_addr),
    .csr_wdata_i(mmu_csr_wdata),
    .bypass_i(mmu_bypass),
    .vaddr_i(mmu_vaddr), .access_i(mmu_access),
    .supervisor_i(mmu_supervisor),
    .rom_en_i(mmu_rom_en), .rom_base_i(mmu_rom_base),
    .rom_end_i(mmu_rom_end),
    .paddr_o(mmu_paddr), .sys_addr_o(mmu_sys),
    .fault_o(mmu_fault), .fault_code_o(mmu_fault_code)
  );

  besm6_mmu_checker u_mmu_checker (
    .clk(clk), .rst(rst), .clear_i(mmu_clear), .enable_i(1'b1),
    .csr_we_i(mmu_csr_we), .csr_addr_i(mmu_csr_addr),
    .csr_wdata_i(mmu_csr_wdata),
    .bypass_i(mmu_bypass), .vaddr_i(mmu_vaddr), .access_i(mmu_access),
    .supervisor_i(mmu_supervisor),
    .rom_en_i(mmu_rom_en), .rom_base_i(mmu_rom_base),
    .rom_end_i(mmu_rom_end),
    .paddr_i(mmu_paddr), .sys_addr_i(mmu_sys),
    .fault_i(mmu_fault), .fault_code_i(mmu_fault_code),
    .bus_req_i(mmu_bus_req), .inject_paddr_xor_i(15'd0),
    .errors_o(mmu_errors)
  );

  besm6_mmu_checker u_mmu_checker_neg (
    .clk(clk), .rst(rst), .clear_i(mmu_clear), .enable_i(1'b1),
    .csr_we_i(mmu_csr_we), .csr_addr_i(mmu_csr_addr),
    .csr_wdata_i(mmu_csr_wdata),
    .bypass_i(mmu_bypass), .vaddr_i(mmu_vaddr), .access_i(mmu_access),
    .supervisor_i(mmu_supervisor),
    .rom_en_i(mmu_rom_en), .rom_base_i(mmu_rom_base),
    .rom_end_i(mmu_rom_end),
    .paddr_i(mmu_paddr), .sys_addr_i(mmu_sys),
    .fault_i(mmu_fault), .fault_code_i(mmu_fault_code),
    .bus_req_i(mmu_bus_req), .inject_paddr_xor_i(mmu_neg_inject),
    .errors_o(neg_mmu_errors)
  );

  task automatic mmu_write_page(input int idx, input logic [8:0] ppn,
                                input logic r, input logic w,
                                input logic x, input logic sup);
    begin
      @(negedge clk);
      mmu_csr_we = 1'b1;
      mmu_csr_addr = idx[5:0];
      mmu_csr_wdata = {sup, x, w, r, ppn};
      @(posedge clk);
      @(negedge clk);
      mmu_csr_we = 1'b0;
      mmu_csr_addr = 6'd0;
      mmu_csr_wdata = 13'd0;
    end
  endtask

  task automatic mmu_probe(input logic [14:0] va, input logic [1:0] ak,
                           input logic sup,
                           input logic exp_f, input logic [2:0] exp_c,
                           input logic [14:0] exp_p, input logic [23:0] exp_s,
                           input string label);
    begin
      @(negedge clk);
      mmu_vaddr = va;
      mmu_access = ak;
      mmu_supervisor = sup;
      mmu_req_intent = 1'b1;
      #1;
      checks = checks + 1;
      if (mmu_fault !== exp_f) begin
        errors = errors + 1;
        $display("ASSERT_FAIL %s fault=%b exp=%b", label, mmu_fault, exp_f);
      end else if (mmu_fault_code !== exp_c) begin
        errors = errors + 1;
        $display("ASSERT_FAIL %s code=%0d exp=%0d", label, mmu_fault_code, exp_c);
      end else if (!exp_f && ((mmu_paddr !== exp_p) || (mmu_sys !== exp_s))) begin
        errors = errors + 1;
        $display("ASSERT_FAIL %s paddr=%05h sys=%06h", label, mmu_paddr, mmu_sys);
      end else if (exp_f && ((mmu_paddr !== 15'd0) || (mmu_sys !== 24'd0))) begin
        errors = errors + 1;
        $display("ASSERT_FAIL %s faulted address not zero", label);
      end
      if (mmu_bus_req !== (mmu_req_intent && !mmu_fault)) begin
        errors = errors + 1;
        $display("ASSERT_FAIL %s bus request gate", label);
      end
      @(posedge clk);
    end
  endtask

  // =========================================================================
  // IRQ controller.
  // =========================================================================
  logic       irq_clear;
  logic [7:0] irq_src;
  logic [7:0] irq_mask;
  logic       irq_ack;
  logic [8:0] irq_base;
  logic       irq_o;
  logic [8:0] irq_vec;
  logic [7:0] irq_pending;
  logic [2:0] irq_idx;
  logic       irq_valid;

  logic [8:0]  irq_neg_inject;
  logic [31:0] irq_errors, neg_irq_errors;

  besm6_irq_ctrl u_irq (
    .clk(clk), .rst(rst), .clear_i(irq_clear),
    .irq_src_i(irq_src), .irq_mask_i(irq_mask), .irq_ack_i(irq_ack),
    .irq_vector_base_i(irq_base),
    .irq_o(irq_o), .irq_vector_o(irq_vec), .pending_o(irq_pending),
    .irq_index_o(irq_idx), .irq_valid_o(irq_valid)
  );

  besm6_irq_checker u_irq_checker (
    .clk(clk), .rst(rst), .clear_i(irq_clear), .enable_i(1'b1),
    .irq_src_i(irq_src), .irq_mask_i(irq_mask), .irq_ack_i(irq_ack),
    .irq_vector_base_i(irq_base),
    .irq_o_i(irq_o), .irq_vector_i(irq_vec), .pending_i(irq_pending),
    .irq_index_i(irq_idx), .irq_valid_i(irq_valid),
    .inject_vector_xor_i(9'd0), .errors_o(irq_errors)
  );

  besm6_irq_checker u_irq_checker_neg (
    .clk(clk), .rst(rst), .clear_i(irq_clear), .enable_i(1'b1),
    .irq_src_i(irq_src), .irq_mask_i(irq_mask), .irq_ack_i(irq_ack),
    .irq_vector_base_i(irq_base),
    .irq_o_i(irq_o), .irq_vector_i(irq_vec), .pending_i(irq_pending),
    .irq_index_i(irq_idx), .irq_valid_i(irq_valid),
    .inject_vector_xor_i(irq_neg_inject), .errors_o(neg_irq_errors)
  );

  task automatic irq_pulse(input logic [7:0] mask);
    begin
      @(negedge clk);
      irq_src = irq_src | mask;
      repeat (4) @(posedge clk);
      @(negedge clk);
      irq_src = irq_src & ~mask;
      repeat (4) @(posedge clk);
    end
  endtask

  task automatic irq_wait_valid(output logic ok);
    integer g;
    begin
      ok = 1'b0;
      for (g = 0; g < 40 && !ok; g = g + 1) begin
        @(posedge clk);
        if (irq_valid) ok = 1'b1;
      end
    end
  endtask

  task automatic irq_ack_once();
    begin
      @(negedge clk);
      irq_ack = 1'b1;
      @(posedge clk);
      @(negedge clk);
      irq_ack = 1'b0;
    end
  endtask

  // =========================================================================
  // Boot ROM / MONSYS copy loader.
  // =========================================================================
  logic        boot_rd_req;
  logic [14:0] boot_rd_addr;
  logic        boot_rd_ready;
  logic [47:0] boot_rd_rdata;
  logic        boot_rd_hit;
  logic [14:0] boot_reset_k;
  logic        boot_reset_h;
  logic [14:0] boot_ov_addr;
  logic [47:0] boot_ov_rdata;
  logic        boot_ov_hit;
  logic        copy_start;
  logic        copy_busy;
  logic        copy_done;
  logic        copy_valid;
  logic [14:0] copy_addr;
  logic [47:0] copy_wdata;
  logic        copy_ready;

  logic        boot_fetch_req;
  logic [23:0] boot_fetch_addr;
  logic        boot_neg_fetch_req;

  logic [31:0] boot_errors, neg_boot_errors;

  besm6_boot_rom u_boot (
    .clk(clk), .rst(rst),
    .rd_req_i(boot_rd_req), .rd_addr_i(boot_rd_addr),
    .rd_ready_o(boot_rd_ready), .rd_rdata_o(boot_rd_rdata),
    .rd_hit_o(boot_rd_hit),
    .reset_k_o(boot_reset_k), .reset_h_o(boot_reset_h),
    .ov_addr_i(boot_ov_addr), .ov_rdata_o(boot_ov_rdata),
    .ov_hit_o(boot_ov_hit),
    .copy_start_i(copy_start), .copy_busy_o(copy_busy),
    .copy_done_o(copy_done), .copy_valid_o(copy_valid),
    .copy_addr_o(copy_addr), .copy_wdata_o(copy_wdata),
    .copy_ready_i(copy_ready)
  );

  besm6_boot_checker u_boot_checker (
    .clk(clk), .rst(rst), .enable_i(1'b1),
    .reset_k_i(boot_reset_k), .reset_h_i(boot_reset_h),
    .copy_start_i(copy_start), .copy_busy_i(copy_busy),
    .copy_done_i(copy_done), .copy_valid_i(copy_valid),
    .copy_addr_i(copy_addr), .copy_wdata_i(copy_wdata),
    .copy_ready_i(copy_ready),
    .fetch_req_i(boot_fetch_req), .fetch_addr_i(boot_fetch_addr),
    .boot_done_i(copy_done),
    .errors_o(boot_errors)
  );

  besm6_boot_checker u_boot_checker_neg (
    .clk(clk), .rst(rst), .enable_i(1'b1),
    .reset_k_i(boot_reset_k), .reset_h_i(boot_reset_h),
    .copy_start_i(copy_start), .copy_busy_i(copy_busy),
    .copy_done_i(copy_done), .copy_valid_i(copy_valid),
    .copy_addr_i(copy_addr), .copy_wdata_i(copy_wdata),
    .copy_ready_i(copy_ready),
    .fetch_req_i(boot_neg_fetch_req), .fetch_addr_i(boot_fetch_addr),
    .boot_done_i(copy_done),
    .errors_o(neg_boot_errors)
  );

  logic [47:0] boot_ram [0:2047];
  integer      handshakes = 0;

  always @(posedge clk) begin
    if (!rst && copy_valid && copy_ready) begin
      boot_ram[copy_addr] = copy_wdata;
      handshakes = handshakes + 1;
    end
  end

  task automatic boot_run_copy();
    integer g;
    begin
      handshakes = 0;
      @(negedge clk);
      copy_start = 1'b1;
      copy_ready = 1'b0;
      @(posedge clk);
      @(negedge clk);
      copy_start = 1'b0;

      for (g = 0; g < 400 && !copy_done; g = g + 1) begin
        @(negedge clk);
        // Four idle cycles at index 0 and five around index 4 exercise the
        // valid/address/data hold under backpressure.
        if ((g < 4) || ((g >= 8) && (g <= 12)))
          copy_ready = 1'b0;
        else
          copy_ready = 1'b1;
        // Negative control: a synthetic CPU fetch before boot_done.
        if (g == 6)
          boot_neg_fetch_req = 1'b1;
        if (g == 8)
          boot_neg_fetch_req = 1'b0;
        @(posedge clk);
      end
      @(negedge clk);
      copy_ready = 1'b0;
      boot_neg_fetch_req = 1'b0;
    end
  endtask

  // =========================================================================
  // Stimulus.
  // =========================================================================
  initial begin
    // Clear memory models (testbench arrays only; no RTL initial blocks).
    for (init_i = 0; init_i < 32768; init_i = init_i + 1)
      mem[init_i] = 48'd0;
    for (init_i = 0; init_i < 2048; init_i = init_i + 1)
      boot_ram[init_i] = 48'd0;

    bus_idle();
    nb_f_req = 1'b0; nb_f_ready = 1'b0; nb_f_error = 1'b0;

    mmu_clear = 1'b0;
    mmu_csr_we = 1'b0;
    mmu_csr_addr = 6'd0;
    mmu_csr_wdata = 13'd0;
    mmu_bypass = 1'b0;
    mmu_vaddr = 15'd0;
    mmu_access = AK_READ;
    mmu_supervisor = 1'b0;
    mmu_rom_en = 1'b0;
    mmu_rom_base = 6'd0;
    mmu_rom_end = 6'd0;
    mmu_req_intent = 1'b0;
    mmu_neg_inject = 15'd0;

    irq_clear = 1'b0;
    irq_src = 8'd0;
    irq_mask = 8'd0;
    irq_ack = 1'b0;
    irq_base = 9'h100;
    irq_neg_inject = 9'd0;

    boot_rd_req = 1'b0;
    boot_rd_addr = 15'd0;
    boot_ov_addr = 15'd0;
    copy_start = 1'b0;
    copy_ready = 1'b0;
    boot_fetch_req = 1'b0;
    boot_fetch_addr = 24'd0;
    boot_neg_fetch_req = 1'b0;

    repeat (5) @(negedge clk);
    rst = 1'b0;
    @(negedge clk);

    // ---------------------------------------------------------------------
    // Bus / MC positive scenarios.
    // ---------------------------------------------------------------------
    begin
      logic [47:0] d;
      logic err, ok;

      bus_fetch_read(24'h000064, d, err, ok);
      chk(ok && !err && (d === 48'd0), "bus: fetch read");
      chk(bus_errors == 0, "bus: checker clean after fetch");

      bus_data_write(24'h0000C8, 48'h000000001234, ok, err);
      chk(ok && !err, "bus: data write completes");
      bus_data_read(24'h0000C8, d, err, ok);
      chk(ok && !err && (d === 48'h000000001234), "bus: data readback/forwarding");

      bus_service_write(24'h00012C, 48'h00000000AA55, ok, err);
      chk(ok && !err, "bus: service write completes");
      bus_service_read(24'h00012C, d, err, ok);
      chk(ok && !err && (d === 48'h00000000AA55), "bus: service readback");

      // Held payload under SRAM backpressure.
      @(negedge clk);
      sram_wait = 8'd3;
      bus_fetch_read(24'h000190, d, err, ok);
      chk(ok && !err, "bus: fetch completes after backpressure");
      @(negedge clk);
      sram_wait = 8'd0;

      // Error is reported together with ready.
      @(negedge clk);
      sram_err = 1'b1;
      bus_fetch_read(24'h0001F4, d, err, ok);
      chk(ok && err, "bus: fetch error reported with ready");
      @(negedge clk);
      sram_err = 1'b0;

      bus_refresh(ok);
      chk(ok, "bus: refresh acknowledged");

      bus_held_request();
      bus_arbitration();
      chk(bus_errors == 0, "bus: checker clean after directed traffic");
      bus_negative_control();
    end

    // ---------------------------------------------------------------------
    // MMU positive scenarios.
    // ---------------------------------------------------------------------
    // Reset: all entries unmapped.
    mmu_probe(15'h0000, AK_READ, 1'b0, 1'b1, FC_UNMAPPED,
              15'd0, 24'd0, "mmu: reset entry unmapped");

    // Page 0: rwx user, ppn 5.
    mmu_write_page(0, 9'h005, 1'b1, 1'b1, 1'b1, 1'b0);
    mmu_probe(15'h0000, AK_READ, 1'b0, 1'b0, FC_NONE,
              15'h1400, 24'h001400, "mmu: page0 read composition");
    mmu_probe(15'h0000, 2'b11, 1'b0, 1'b1, FC_BAD_ACCESS,
              15'd0, 24'd0, "mmu: reserved access kind");

    // Negative MMU control: corrupt only the negative checker's expected
    // paddr for one successful translation.  The main checker stays clean.
    begin
      integer errors_before;
      errors_before = neg_mmu_errors;
      @(negedge clk);
      mmu_vaddr = 15'h0000;
      mmu_access = AK_READ;
      mmu_supervisor = 1'b0;
      mmu_req_intent = 1'b1;
      mmu_neg_inject = 15'h0001;
      #1;
      @(posedge clk);
      #1;
      mmu_neg_inject = 15'd0;
      chk(neg_mmu_errors > errors_before, "mmu checker negative control fired");
    end

    // Page 1: read/execute only.
    mmu_write_page(1, 9'h00A, 1'b1, 1'b0, 1'b1, 1'b0);
    mmu_probe(15'h0400, AK_READ, 1'b0, 1'b0, FC_NONE,
              15'h2800, 24'h002800, "mmu: page1 read");
    mmu_probe(15'h0401, AK_WRITE, 1'b0, 1'b1, FC_WRITE,
              15'd0, 24'd0, "mmu: page1 write protected");

    // Page 2: no execute.
    mmu_write_page(2, 9'h010, 1'b1, 1'b1, 1'b0, 1'b0);
    mmu_probe(15'h0800, AK_FETCH, 1'b0, 1'b1, FC_EXEC,
              15'd0, 24'd0, "mmu: page2 execute protected");
    mmu_probe(15'h0800, AK_READ, 1'b0, 1'b0, FC_NONE,
              15'h4000, 24'h004000, "mmu: page2 read");

    // Page 3: supervisor-only.
    mmu_write_page(3, 9'h020, 1'b1, 1'b0, 1'b1, 1'b1);
    mmu_probe(15'h0C00, AK_READ, 1'b0, 1'b1, FC_SUPERVISOR,
              15'd0, 24'd0, "mmu: supervisor page user read");
    mmu_probe(15'h0C00, AK_WRITE, 1'b1, 1'b0, FC_NONE,
               15'h0000, 24'h008000, "mmu: supervisor write bypass");

    // Page 4: still unmapped, supervisor is not a bypass for mapping.
    mmu_probe(15'h1000, AK_FETCH, 1'b1, 1'b1, FC_UNMAPPED,
              15'd0, 24'd0, "mmu: unmapped page in supervisor mode");

    // Page 5: ROM write window.
    mmu_write_page(5, 9'h030, 1'b1, 1'b1, 1'b1, 1'b0);
    @(negedge clk);
    mmu_rom_en = 1'b1;
    mmu_rom_base = 6'd5;
    mmu_rom_end = 6'd5;
    mmu_probe(15'h1400, AK_READ, 1'b0, 1'b0, FC_NONE,
               15'h4000, 24'h00C000, "mmu: ROM window read");
    mmu_probe(15'h1400, AK_WRITE, 1'b0, 1'b1, FC_ROM_WRITE,
              15'd0, 24'd0, "mmu: ROM window write");
    mmu_probe(15'h1400, AK_WRITE, 1'b1, 1'b1, FC_ROM_WRITE,
              15'd0, 24'd0, "mmu: ROM window supervisor write");
    @(negedge clk);
    mmu_rom_en = 1'b0;

    // Wide PPN: 24-bit system address, 15-bit paddr truncation.
    mmu_write_page(6, 9'h1FF, 1'b1, 1'b1, 1'b1, 1'b0);
    mmu_probe(15'h182A, AK_READ, 1'b0, 1'b0, FC_NONE,
              15'h7C2A, 24'h07FC2A, "mmu: wide ppn");

    // Bring-up bypass: identity, including vaddr 0.
    @(negedge clk);
    mmu_bypass = 1'b1;
    mmu_probe(15'h0000, AK_READ, 1'b0, 1'b0, FC_NONE,
              15'h0000, 24'h000000, "mmu: bypass vaddr 0");
    mmu_probe(15'h1234, AK_READ, 1'b0, 1'b0, FC_NONE,
              15'h1234, 24'h001234, "mmu: bypass identity");
    @(negedge clk);
    mmu_bypass = 1'b0;
    @(negedge clk);
    mmu_req_intent = 1'b0;

    // Soft clear removes all mappings.
    @(negedge clk);
    mmu_clear = 1'b1;
    @(posedge clk);
    @(negedge clk);
    mmu_clear = 1'b0;
    mmu_probe(15'h0000, AK_READ, 1'b0, 1'b1, FC_UNMAPPED,
              15'd0, 24'd0, "mmu: soft clear unmaps");
    chk(mmu_errors == 0, "mmu: checker clean after directed scenarios");

    // ---------------------------------------------------------------------
    // IRQ positive scenarios.
    // ---------------------------------------------------------------------
    begin
      logic ok;
      integer errors_before;

      @(negedge clk);
      irq_mask = 8'hFF;
      irq_base = 9'h100;

      // One event, vector and pending.
      irq_pulse(8'h04);
      irq_wait_valid(ok);
      chk(ok, "irq: source 2 requests");
      chk(irq_idx === 3'd2, "irq: source 2 index");
      chk(irq_vec === 9'h102, "irq: source 2 vector");
      chk(irq_pending[2] === 1'b1, "irq: source 2 pending set");
      irq_ack_once();
      @(posedge clk);
      chk(!irq_valid, "irq: request drops after ack");
      chk(irq_pending[2] === 1'b0, "irq: pending clears on ack");

      // Masked source latches pending but does not request.
      @(negedge clk);
      irq_mask = 8'h00;
      irq_pulse(8'h20);
      repeat (4) @(posedge clk);
      chk(irq_pending[5] === 1'b1, "irq: masked source still pending");
      chk(!irq_valid, "irq: masked source does not request");
      chk(irq_vec === irq_base, "irq: idle vector is the base");
      @(negedge clk);
      irq_mask = 8'hFF;
      irq_wait_valid(ok);
      chk(ok && (irq_idx === 3'd5) && (irq_vec === 9'h105),
          "irq: unmasked source selects index 5");
      irq_ack_once();
      @(posedge clk);
      chk(irq_pending[5] === 1'b0, "irq: masked event clears on ack");

      // Priority: bit 7 is highest.
      irq_pulse(8'h42);  // bits 1 and 6
      irq_wait_valid(ok);
      chk(ok && (irq_idx === 3'd6) && (irq_vec === 9'h106),
          "irq: highest visible index wins");
      irq_ack_once();
      @(posedge clk);
      chk(irq_valid && (irq_idx === 3'd1) && (irq_vec === 9'h101),
          "irq: next pending index after ack");
      irq_ack_once();
      @(posedge clk);
      chk(!irq_valid, "irq: no request after both acks");

      // A held source is blocked until it returns low, then re-latches.
      @(negedge clk);
      irq_src = irq_src | 8'h08;
      repeat (4) @(posedge clk);
      irq_wait_valid(ok);
      chk(ok && (irq_idx === 3'd3), "irq: held source requests once");
      irq_ack_once();
      repeat (4) @(posedge clk);
      chk(!irq_valid, "irq: held source remains blocked after ack");
      @(negedge clk);
      irq_src = irq_src & ~8'h08;
      repeat (4) @(posedge clk);
      @(negedge clk);
      irq_src = irq_src | 8'h08;
      repeat (4) @(posedge clk);
      irq_wait_valid(ok);
      chk(ok && (irq_idx === 3'd3), "irq: source re-arms after returning low");
      @(negedge clk);
      irq_src = irq_src & ~8'h08;
      irq_ack_once();
      @(posedge clk);
      chk(!irq_valid, "irq: re-armed event acknowledged");

      // Negative IRQ control: corrupt only the negative checker's expected
      // vector during one visible interrupt.
      irq_pulse(8'h10);
      irq_wait_valid(ok);
      chk(ok, "irq: negative-control source visible");
      errors_before = neg_irq_errors;
      @(negedge clk);
      irq_neg_inject = 9'h001;
      @(posedge clk);
      #1;
      irq_neg_inject = 9'd0;
      chk(neg_irq_errors > errors_before, "irq checker negative control fired");
      irq_ack_once();
      @(posedge clk);
      chk(!irq_valid, "irq: negative-control event acknowledged");

      chk(irq_errors == 0, "irq: checker clean after directed scenarios");
    end

    // ---------------------------------------------------------------------
    // Boot ROM positive scenarios + negative fetch-before-done control.
    // ---------------------------------------------------------------------
    begin
      integer neg_before;
      neg_before = neg_boot_errors;

      chk(boot_reset_k === 15'd1032, "boot: reset K is 1032");
      chk(boot_reset_h === 1'b0, "boot: reset H is 0");
      boot_ov_addr = 15'd1032;
      #1;
      chk(boot_ov_hit && (boot_ov_rdata === 48'h1A7FFB038602),
          "boot: overlay word 1032");

      boot_run_copy();

      chk(copy_done === 1'b1, "boot: copy completes");
      chk(handshakes == 21, "boot: exactly 21 copy writes");
      chk(boot_ram[15'd1032] === 48'h1A7FFB038602,
          "boot: loader base word landed");
      chk(boot_ram[15'd1544] === 48'h00C00001101D,
          "boot: table end word landed");
      chk(neg_boot_errors > neg_before,
          "boot checker negative control fired (pre-boot fetch)");

      // A CPU fetch after boot_done is allowed and must not raise an error.
      @(negedge clk);
      boot_fetch_req = 1'b1;
      boot_fetch_addr = 24'd1032;
      repeat (2) @(posedge clk);
      @(negedge clk);
      boot_fetch_req = 1'b0;
      chk(boot_errors == 0, "boot: checker clean after copy");
    end

    // ---------------------------------------------------------------------
    // Final checker accounting.
    // ---------------------------------------------------------------------
    repeat (3) @(posedge clk);

    $display("CHECKER bus errors=%0d", bus_errors);
    $display("CHECKER mmu errors=%0d", mmu_errors);
    $display("CHECKER irq errors=%0d", irq_errors);
    $display("CHECKER boot errors=%0d", boot_errors);
    $display("NEG_CHECKER bus errors=%0d", neg_bus_errors);
    $display("NEG_CHECKER mmu errors=%0d", neg_mmu_errors);
    $display("NEG_CHECKER irq errors=%0d", neg_irq_errors);
    $display("NEG_CHECKER boot errors=%0d", neg_boot_errors);

    chk(bus_errors == 0, "final: bus checker zero errors");
    chk(mmu_errors == 0, "final: mmu checker zero errors");
    chk(irq_errors == 0, "final: irq checker zero errors");
    chk(boot_errors == 0, "final: boot checker zero errors");
    chk(neg_bus_errors > 0, "final: bus negative control produced errors");
    chk(neg_mmu_errors > 0, "final: mmu negative control produced errors");
    chk(neg_irq_errors > 0, "final: irq negative control produced errors");
    chk(neg_boot_errors > 0, "final: boot negative control produced errors");

    if (errors == 0)
      $display("TB_BESM6_ASSERTIONS PASS checks=%0d", checks);
    else
      $display("TB_BESM6_ASSERTIONS FAIL errors=%0d checks=%0d", errors, checks);

    $finish;
  end

endmodule
