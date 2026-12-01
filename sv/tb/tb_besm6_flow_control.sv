// Randomized valid/ready/backpressure scoreboard for besm6_bus and
// besm6_service_arbiter.
//
// This is a test-only, Icarus (-g2012) testbench.  It drives both DUTs with
// independent randomized request streams and randomized slave ready delays,
// while an in-testbench transaction model checks:
//
//   * no lost transaction: every issued request eventually completes exactly
//     once, and the issued/completed counters agree at the end;
//   * no double completion for a held request (including an intentionally
//     held req after the ready pulse);
//   * stable ownership/payload: mc_* and s_* keep write/addr/wdata/be/size
//     and src/owner stable until ready, and a completion belongs to the
//     master that owns the transaction;
//   * read data matches an independent shadow memory updated from the
//     transaction model (the slave memory is written from the DUT payload,
//     so an address/data corruption shows up as a later read mismatch);
//   * arbiter owner/grant one-hot, boot_active exclusivity, blocked_o latch,
//     and the documented starvation promotion.
//
// Reproducibility:
//   +SEED=<n> selects the seed (default 0x00B6C0DE).  The stimulus, the bus
//   ready-delay and the arbiter ready-delay each have their own deterministic
//   LFSR stream, so a seed reproduces the same run.  The seed and every
//   failing transaction are printed.  There is no random clock jitter: the
//   clock is a fixed 10 ns period.
//
//   +FAULT=1 is a test-only negative control: read data returned by the mock
//   slave is inverted, which the shadow-memory scoreboard must catch.  It is
//   0 by default; the checked-in smoke run uses 0.
//
// Coverage counters are printed as FLOW_COV lines and asserted at the end:
// single/multi requester, stall, backpressure, read, write, simultaneous
// read+write, refresh (bus), boot exclusivity (arbiter), starvation.
`ifndef TB_BESM6_FLOW_CONTROL_SV
`define TB_BESM6_FLOW_CONTROL_SV

`timescale 1ns/1ps

module tb_besm6_flow_control;

  localparam integer BUS_STARVE_LIMIT = 8;
  localparam integer ARB_STARVE_LIMIT = 8;
  localparam integer MAX_MC_DELAY     = 3;
  localparam integer MAX_S_DELAY      = 3;

  // Generous upper bounds; the directed phases and the RTL comments predict
  // much tighter values, but the bound is intentionally slack so that a slow
  // but live promotion is not misreported as starvation lockout.
  localparam integer BUS_STARVE_BOUND = 40;
  localparam integer ARB_STARVE_BOUND = 40;

  localparam integer MAX_CYCLES = 30000;
  localparam integer MEM_WORDS  = 1024;

  // ---------------------------------------------------------------------
  // Clock and common bookkeeping.
  // ---------------------------------------------------------------------
  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic rst = 1'b1;

  integer seed       = 32'h00B6C0DE;
  integer fault_mode = 0;
  integer cycle      = 0;
  integer checks     = 0;
  integer errors     = 0;
  integer bus_done   = 0;
  integer arb_done   = 0;

  // ---------------------------------------------------------------------
  // Deterministic LFSR streams (one per independent process).
  // ---------------------------------------------------------------------
  integer lfsr_stim  = 1;
  integer lfsr_mc    = 1;
  integer lfsr_s     = 1;

  function automatic integer lfsr_next(input integer state);
    integer x;
    begin
      x = state;
      x = x ^ (x << 13);
      x = x ^ (x >> 17);
      x = x ^ (x << 5);
      x = x & 32'sh7fff_ffff;
      if (x == 0) x = 1;
      lfsr_next = x;
    end
  endfunction

  function automatic integer stim_next();
    begin
      lfsr_stim = lfsr_next(lfsr_stim);
      stim_next = lfsr_stim;
    end
  endfunction

  function automatic integer mc_next();
    begin
      lfsr_mc = lfsr_next(lfsr_mc);
      mc_next = lfsr_mc;
    end
  endfunction

  function automatic integer s_next();
    begin
      lfsr_s = lfsr_next(lfsr_s);
      s_next = lfsr_s;
    end
  endfunction

  function automatic integer stim_range(input integer n);
    begin
      if (n <= 1) stim_range = 0;
      else stim_range = stim_next() % n;
    end
  endfunction

  function automatic integer mc_range(input integer n);
    begin
      if (n <= 1) mc_range = 0;
      else mc_range = mc_next() % n;
    end
  endfunction

  function automatic integer s_range(input integer n);
    begin
      if (n <= 1) s_range = 0;
      else s_range = s_next() % n;
    end
  endfunction

  task automatic init_random();
    begin
      lfsr_stim = lfsr_next((seed ^ 32'h9E37_79B9) & 32'sh7fff_ffff);
      lfsr_mc   = lfsr_next((seed ^ 32'h85EB_CA6B) & 32'sh7fff_ffff);
      lfsr_s    = lfsr_next((seed ^ 32'hC2B2_AE35) & 32'sh7fff_ffff);
    end
  endtask

  // ---------------------------------------------------------------------
  // Diagnostics.  A failure always names the seed, cycle and transaction.
  // ---------------------------------------------------------------------
  task automatic flow_error(input string note, input integer master,
                            input integer txn, input [23:0] addr,
                            input [47:0] data);
    begin
      errors = errors + 1;
      if (errors <= 25)
        $display("FLOW_FAIL seed=%0d cycle=%0d master=%0d txn=%0d addr=%06h data=%012h note=%s",
                 seed, cycle, master, txn, addr, data, note);
    end
  endtask

  task automatic check(input logic cond, input string note);
    begin
      checks = checks + 1;
      if (!cond)
        flow_error(note, -1, -1, 24'd0, 48'd0);
    end
  endtask

  function automatic logic [1:0] owner_from_grant(input logic [2:0] grant);
    begin
      if (grant == 3'b001)      owner_from_grant = 2'd1; // boot
      else if (grant == 3'b010) owner_from_grant = 2'd2; // wrap
      else if (grant == 3'b100) owner_from_grant = 2'd3; // ext
      else                      owner_from_grant = 2'd0;
    end
  endfunction

  // =====================================================================
  // bus_besm6_bus DUT and harness
  // =====================================================================
  logic        refresh_req = 1'b0;
  logic        refresh_ack;

  logic        f_req = 1'b0, f_write = 1'b0;
  logic [23:0] f_addr = 24'd0;
  logic [47:0] f_wdata = 48'd0;
  logic [5:0]  f_be = 6'd0;
  logic [1:0]  f_size = 2'd0;
  logic        f_ready, f_error;
  logic [47:0] f_rdata;

  logic        d_req = 1'b0, d_write = 1'b0;
  logic [23:0] d_addr = 24'd0;
  logic [47:0] d_wdata = 48'd0;
  logic [5:0]  d_be = 6'd0;
  logic [1:0]  d_size = 2'd0;
  logic        d_ready, d_error;
  logic [47:0] d_rdata;

  logic        svc_req = 1'b0, svc_write = 1'b0;
  logic [23:0] svc_addr = 24'd0;
  logic [47:0] svc_wdata = 48'd0;
  logic [5:0]  svc_be = 6'd0;
  logic [1:0]  svc_size = 2'd0;
  logic        svc_ready, svc_error;
  logic [47:0] svc_rdata;

  logic        mc_req, mc_write;
  logic [23:0] mc_addr;
  logic [47:0] mc_wdata;
  logic [5:0]  mc_be;
  logic [1:0]  mc_size, mc_src;
  logic        mc_ready;
  logic [47:0] mc_rdata;
  logic        mc_error;

  integer      mc_delay = 0;
  logic        mc_fixed = 1'b0;
  integer      mc_force_delay = 4;

  assign mc_ready = mc_req && (mc_delay == 0);
  assign mc_rdata = (fault_mode == 1) ? ~bus_mem[mc_addr[9:0]]
                                      : bus_mem[mc_addr[9:0]];
  assign mc_error = 1'b0;

  logic [47:0] bus_mem    [0:MEM_WORDS-1];
  logic [47:0] bus_shadow [0:MEM_WORDS-1];

  always @(negedge clk) begin
    if (rst) begin
      mc_delay <= 0;
    end else if (!mc_req) begin
      mc_delay <= mc_fixed ? mc_force_delay : mc_range(MAX_MC_DELAY + 1);
    end else if (mc_delay != 0) begin
      mc_delay <= mc_delay - 1;
    end
  end

  // The slave memory is written from the DUT payload.  The shadow memory in
  // the checker is written from the transaction model, so an address or data
  // corruption in the DUT breaks a later read comparison.
  always @(posedge clk) begin
    if (!rst && mc_req && mc_ready && mc_write)
      bus_mem[mc_addr[9:0]] <= mc_wdata;
  end

  besm6_bus dut_bus (
    .clk(clk), .rst(rst),
    .refresh_req_i(refresh_req), .refresh_ack_o(refresh_ack),
    .fetch_req_i(f_req), .fetch_write_i(f_write), .fetch_addr_i(f_addr),
    .fetch_wdata_i(f_wdata), .fetch_be_i(f_be), .fetch_size_i(f_size),
    .fetch_ready_o(f_ready), .fetch_rdata_o(f_rdata), .fetch_error_o(f_error),
    .data_req_i(d_req), .data_write_i(d_write), .data_addr_i(d_addr),
    .data_wdata_i(d_wdata), .data_be_i(d_be), .data_size_i(d_size),
    .data_ready_o(d_ready), .data_rdata_o(d_rdata), .data_error_o(d_error),
    .service_req_i(svc_req), .service_write_i(svc_write),
    .service_addr_i(svc_addr), .service_wdata_i(svc_wdata),
    .service_be_i(svc_be), .service_size_i(svc_size),
    .service_ready_o(svc_ready), .service_rdata_o(svc_rdata),
    .service_error_o(svc_error),
    .mc_req_o(mc_req), .mc_write_o(mc_write), .mc_addr_o(mc_addr),
    .mc_wdata_o(mc_wdata), .mc_be_o(mc_be), .mc_size_o(mc_size),
    .mc_src_o(mc_src), .mc_ready_i(mc_ready), .mc_rdata_i(mc_rdata),
    .mc_error_i(mc_error)
  );

  // ---- Bus transaction model / driver state ---------------------------
  logic        f_active = 1'b0, d_active = 1'b0, svc_active = 1'b0;
  logic        rf_pending = 1'b0;
  integer      f_gap = 0, d_gap = 0, svc_gap = 0, rf_gap = 0;
  integer      f_hold = 0, d_hold = 0, svc_hold = 0;
  integer      f_issued = 0, d_issued = 0, svc_issued = 0, rf_issued = 0;
  integer      f_txn = 0, d_txn = 0, svc_txn = 0;
  integer      f_completed = 0, d_completed = 0, svc_completed = 0;
  integer      rf_completed = 0, rf_seen = 0;

  logic [23:0] f_head_addr, d_head_addr, svc_head_addr;
  logic [47:0] f_head_wdata, d_head_wdata, svc_head_wdata;
  logic [5:0]  f_head_be, d_head_be, svc_head_be;
  logic [1:0]  f_head_size, d_head_size, svc_head_size;
  logic        f_head_write, d_head_write, svc_head_write;

  // Monitor-side completion/duplicate latches.
  logic        f_done_seen = 1'b0, d_done_seen = 1'b0;
  logic        svc_done_seen = 1'b0, rf_done_seen = 1'b0;

  integer      bus_req_now = 0;
  integer      bus_wait = 0;
  integer      bus_sum_ready = 0;

  logic        prev_bus_req = 1'b0, prev_bus_ready = 1'b0;
  logic        prev_bus_write = 1'b0;
  logic [23:0] prev_bus_addr = 24'd0;
  logic [47:0] prev_bus_wdata = 48'd0;
  logic [5:0]  prev_bus_be = 6'd0;
  logic [1:0]  prev_bus_size = 2'd0, prev_bus_src = 2'd0;

  // Bus coverage counters.
  integer cov_bus_single = 0, cov_bus_multi = 0;
  integer cov_bus_stall = 0, cov_bus_backpressure = 0;
  integer cov_bus_read = 0, cov_bus_write = 0;
  integer cov_bus_simultaneous_rw = 0, cov_bus_refresh = 0;
  integer cov_bus_starvation = 0;

  // ---- Checks on the bus slave (mc_*) port ----------------------------
  task automatic bus_check_payload(input logic [1:0] src, input string ctx);
    begin
      if (src == 2'd0) begin
        if (!refresh_req)
          flow_error({ctx, ": refresh src without refresh request"}, 3,
                     rf_completed, mc_addr, mc_wdata);
        if (mc_write !== 1'b0 || mc_addr !== 24'd0 ||
            mc_wdata !== 48'd0 || mc_be !== 6'd0 || mc_size !== 2'd0)
          flow_error({ctx, ": refresh payload is not benign zero"}, 3,
                     rf_completed, mc_addr, mc_wdata);
      end else if (src == 2'd1) begin
        if (!f_active || !f_req)
          flow_error({ctx, ": fetch src without active fetch"}, 0,
                     f_txn, mc_addr, mc_wdata);
        if (mc_write !== f_head_write || mc_addr !== f_head_addr ||
            mc_wdata !== f_head_wdata || mc_be !== f_head_be ||
            mc_size !== f_head_size)
          flow_error({ctx, ": mc fetch payload differs from model"}, 0,
                     f_txn, mc_addr, mc_wdata);
      end else if (src == 2'd2) begin
        if (!d_active || !d_req)
          flow_error({ctx, ": data src without active data"}, 1,
                     d_txn, mc_addr, mc_wdata);
        if (mc_write !== d_head_write || mc_addr !== d_head_addr ||
            mc_wdata !== d_head_wdata || mc_be !== d_head_be ||
            mc_size !== d_head_size)
          flow_error({ctx, ": mc data payload differs from model"}, 1,
                     d_txn, mc_addr, mc_wdata);
      end else if (src == 2'd3) begin
        if (!svc_active || !svc_req)
          flow_error({ctx, ": service src without active service"}, 2,
                     svc_txn, mc_addr, mc_wdata);
        if (mc_write !== svc_head_write || mc_addr !== svc_head_addr ||
            mc_wdata !== svc_head_wdata || mc_be !== svc_head_be ||
            mc_size !== svc_head_size)
          flow_error({ctx, ": mc service payload differs from model"}, 2,
                     svc_txn, mc_addr, mc_wdata);
      end else begin
        flow_error({ctx, ": illegal mc_src"}, -1, -1, mc_addr, mc_wdata);
      end
    end
  endtask

  // ---- Bus monitor / scoreboard ---------------------------------------
  always @(posedge clk) begin
    if (rst) begin
      cycle = 0;
      prev_bus_req <= 1'b0;   prev_bus_ready <= 1'b0;
      prev_bus_write <= 1'b0; prev_bus_addr <= 24'd0;
      prev_bus_wdata <= 48'd0; prev_bus_be <= 6'd0;
      prev_bus_size <= 2'd0;  prev_bus_src <= 2'd0;
      f_done_seen <= 1'b0; d_done_seen <= 1'b0;
      svc_done_seen <= 1'b0; rf_done_seen <= 1'b0;
      bus_wait = 0;
    end else begin
      cycle = cycle + 1;

      // Held transaction: req and payload must remain stable.
      if (prev_bus_req && !prev_bus_ready) begin
        if (!mc_req)
          flow_error("mc_req dropped before mc_ready", -1, -1,
                     prev_bus_addr, prev_bus_wdata);
        if (mc_write !== prev_bus_write || mc_addr !== prev_bus_addr ||
            mc_wdata !== prev_bus_wdata || mc_be !== prev_bus_be ||
            mc_size !== prev_bus_size || mc_src !== prev_bus_src)
          flow_error("mc payload or src changed while waiting", -1, -1,
                     mc_addr, mc_wdata);
      end

      // Observe issue (mc_req rises one cycle after the DUT enters ACTIVE)
      // and accumulate slave wait cycles.
      if (mc_req && !prev_bus_req) begin
        bus_wait = 0;
        bus_req_now = (f_req ? 1 : 0) + (d_req ? 1 : 0) +
                      (svc_req ? 1 : 0) + (refresh_req ? 1 : 0);
        if (bus_req_now == 1) cov_bus_single = cov_bus_single + 1;
        else if (bus_req_now > 1) cov_bus_multi = cov_bus_multi + 1;
      end else if (mc_req && prev_bus_req && !prev_bus_ready) begin
        bus_wait = bus_wait + 1;
      end

      // Owner/payload checks for every active slave cycle.
      if (mc_req)
        bus_check_payload(mc_src, "active");

      // Simultaneous read/write on the two CPU masters.
      if (f_req && !f_write && d_req && d_write)
        cov_bus_simultaneous_rw = cov_bus_simultaneous_rw + 1;

      // Completion legality and per-master checks.
      bus_sum_ready = (refresh_ack ? 1 : 0) + (f_ready ? 1 : 0) +
                      (d_ready ? 1 : 0) + (svc_ready ? 1 : 0);
      if (bus_sum_ready > 1)
        flow_error("more than one bus completion in a cycle", -1,
                   -1, mc_addr, mc_wdata);
      if ((bus_sum_ready > 0) && !(mc_req && mc_ready))
        flow_error("completion without an active mc transaction", -1,
                   -1, mc_addr, mc_wdata);

      if (f_ready) begin
        if (!f_active || !f_req)
          flow_error("fetch completion without request", 0, f_txn,
                     mc_addr, mc_wdata);
        if (f_done_seen)
          flow_error("duplicate fetch completion for held request", 0,
                     f_txn, f_addr, f_wdata);
        if (mc_src !== 2'd1)
          flow_error("fetch completion with wrong mc_src", 0, f_txn,
                     mc_addr, mc_wdata);
        if (mc_addr !== f_head_addr || mc_wdata !== f_head_wdata ||
            mc_write !== f_head_write || mc_be !== f_head_be ||
            mc_size !== f_head_size)
          flow_error("fetch completion payload differs from model", 0,
                     f_txn, mc_addr, mc_wdata);
        if (f_head_write) begin
          bus_shadow[f_head_addr[9:0]] = f_head_wdata;
          cov_bus_write = cov_bus_write + 1;
        end else begin
          cov_bus_read = cov_bus_read + 1;
          if (mc_rdata !== bus_shadow[f_head_addr[9:0]])
            flow_error("fetch read data differs from shadow", 0, f_txn,
                       f_head_addr, mc_rdata);
        end
        if (bus_wait > 0) cov_bus_stall = cov_bus_stall + 1;
        if (bus_wait >= 2) cov_bus_backpressure = cov_bus_backpressure + 1;
        f_completed = f_completed + 1;
        bus_done = bus_done + 1;
        f_done_seen <= 1'b1;
      end

      if (d_ready) begin
        if (!d_active || !d_req)
          flow_error("data completion without request", 1, d_txn,
                     mc_addr, mc_wdata);
        if (d_done_seen)
          flow_error("duplicate data completion for held request", 1,
                     d_txn, d_addr, d_wdata);
        if (mc_src !== 2'd2)
          flow_error("data completion with wrong mc_src", 1, d_txn,
                     mc_addr, mc_wdata);
        if (mc_addr !== d_head_addr || mc_wdata !== d_head_wdata ||
            mc_write !== d_head_write || mc_be !== d_head_be ||
            mc_size !== d_head_size)
          flow_error("data completion payload differs from model", 1,
                     d_txn, mc_addr, mc_wdata);
        if (d_head_write) begin
          bus_shadow[d_head_addr[9:0]] = d_head_wdata;
          cov_bus_write = cov_bus_write + 1;
        end else begin
          cov_bus_read = cov_bus_read + 1;
          if (mc_rdata !== bus_shadow[d_head_addr[9:0]])
            flow_error("data read data differs from shadow", 1, d_txn,
                       d_head_addr, mc_rdata);
        end
        if (bus_wait > 0) cov_bus_stall = cov_bus_stall + 1;
        if (bus_wait >= 2) cov_bus_backpressure = cov_bus_backpressure + 1;
        d_completed = d_completed + 1;
        bus_done = bus_done + 1;
        d_done_seen <= 1'b1;
      end

      if (svc_ready) begin
        if (!svc_active || !svc_req)
          flow_error("service completion without request", 2, svc_txn,
                     mc_addr, mc_wdata);
        if (svc_done_seen)
          flow_error("duplicate service completion for held request", 2,
                     svc_txn, svc_addr, svc_wdata);
        if (mc_src !== 2'd3)
          flow_error("service completion with wrong mc_src", 2, svc_txn,
                     mc_addr, mc_wdata);
        if (mc_addr !== svc_head_addr || mc_wdata !== svc_head_wdata ||
            mc_write !== svc_head_write || mc_be !== svc_head_be ||
            mc_size !== svc_head_size)
          flow_error("service completion payload differs from model", 2,
                     svc_txn, mc_addr, mc_wdata);
        if (svc_head_write) begin
          bus_shadow[svc_head_addr[9:0]] = svc_head_wdata;
          cov_bus_write = cov_bus_write + 1;
        end else begin
          cov_bus_read = cov_bus_read + 1;
          if (mc_rdata !== bus_shadow[svc_head_addr[9:0]])
            flow_error("service read data differs from shadow", 2, svc_txn,
                       svc_head_addr, mc_rdata);
        end
        if (bus_wait > 0) cov_bus_stall = cov_bus_stall + 1;
        if (bus_wait >= 2) cov_bus_backpressure = cov_bus_backpressure + 1;
        svc_completed = svc_completed + 1;
        bus_done = bus_done + 1;
        svc_done_seen <= 1'b1;
      end

      if (refresh_ack) begin
        if (!rf_pending)
          flow_error("refresh ack without refresh request", 3,
                     rf_completed, mc_addr, mc_wdata);
        if (rf_done_seen)
          flow_error("duplicate refresh ack for held request", 3,
                     rf_completed, mc_addr, mc_wdata);
        if (mc_src !== 2'd0)
          flow_error("refresh ack with wrong mc_src", 3, rf_completed,
                     mc_addr, mc_wdata);
        cov_bus_refresh = cov_bus_refresh + 1;
        rf_completed = rf_completed + 1;
        bus_done = bus_done + 1;
        rf_done_seen <= 1'b1;
      end

      // Clear a duplicate latch only after the master has dropped req.
      if (!f_req)   f_done_seen   <= 1'b0;
      if (!d_req)   d_done_seen   <= 1'b0;
      if (!svc_req) svc_done_seen <= 1'b0;
      if (!refresh_req) rf_done_seen <= 1'b0;

      prev_bus_req   <= mc_req;
      prev_bus_ready <= mc_ready;
      prev_bus_write <= mc_write;
      prev_bus_addr  <= mc_addr;
      prev_bus_wdata <= mc_wdata;
      prev_bus_be    <= mc_be;
      prev_bus_size  <= mc_size;
      prev_bus_src   <= mc_src;
    end
  end

  // ---- Bus stimulus helpers -------------------------------------------
  integer bus_rtmp = 0;
  integer bus_solo_wr = 0;

  task automatic bus_start_fetch(input logic wr);
    begin
      bus_rtmp = stim_range(MEM_WORDS);
      f_addr = bus_rtmp[23:0];
      bus_rtmp = stim_next();
      f_wdata = {16'd0, bus_rtmp[31:0]};
      f_write = wr; f_be = 6'h3F; f_size = stim_range(4);
      f_head_write = wr; f_head_addr = f_addr; f_head_wdata = f_wdata;
      f_head_be = f_be; f_head_size = f_size;
      f_txn = f_issued; f_issued = f_issued + 1;
      f_hold = stim_range(2);
      f_req = 1'b1; f_active = 1'b1;
    end
  endtask

  task automatic bus_start_data(input logic wr);
    begin
      bus_rtmp = stim_range(MEM_WORDS);
      d_addr = bus_rtmp[23:0];
      bus_rtmp = stim_next();
      d_wdata = {16'd0, bus_rtmp[31:0]};
      d_write = wr; d_be = 6'h3F; d_size = stim_range(4);
      d_head_write = wr; d_head_addr = d_addr; d_head_wdata = d_wdata;
      d_head_be = d_be; d_head_size = d_size;
      d_txn = d_issued; d_issued = d_issued + 1;
      d_hold = stim_range(2);
      d_req = 1'b1; d_active = 1'b1;
    end
  endtask

  task automatic bus_start_service(input logic wr);
    begin
      bus_rtmp = stim_range(MEM_WORDS);
      svc_addr = bus_rtmp[23:0];
      bus_rtmp = stim_next();
      svc_wdata = {16'd0, bus_rtmp[31:0]};
      svc_write = wr; svc_be = 6'h3F; svc_size = stim_range(4);
      svc_head_write = wr; svc_head_addr = svc_addr;
      svc_head_wdata = svc_wdata;
      svc_head_be = svc_be; svc_head_size = svc_size;
      svc_txn = svc_issued; svc_issued = svc_issued + 1;
      svc_hold = stim_range(2);
      svc_req = 1'b1; svc_active = 1'b1;
    end
  endtask

  task automatic bus_try_start(input integer pct, input logic en_f,
                               input logic en_d, input logic en_s);
    begin
      if (en_f && !f_active) begin
        if (f_gap > 0) f_gap = f_gap - 1;
        else if (stim_range(100) < pct) bus_start_fetch(stim_range(2));
        else f_gap = stim_range(3);
      end
      if (en_d && !d_active) begin
        if (d_gap > 0) d_gap = d_gap - 1;
        else if (stim_range(100) < pct) bus_start_data(stim_range(2));
        else d_gap = stim_range(3);
      end
      if (en_s && !svc_active) begin
        if (svc_gap > 0) svc_gap = svc_gap - 1;
        else if (stim_range(100) < pct) bus_start_service(stim_range(2));
        else svc_gap = stim_range(3);
      end
    end
  endtask

  task automatic bus_retire_all();
    begin
      if (f_active && f_done_seen) begin
        if (f_hold > 0) f_hold = f_hold - 1;
        else begin f_req = 1'b0; f_active = 1'b0; f_gap = 2 + stim_range(3); end
      end
      if (d_active && d_done_seen) begin
        if (d_hold > 0) d_hold = d_hold - 1;
        else begin d_req = 1'b0; d_active = 1'b0; d_gap = 2 + stim_range(3); end
      end
      if (svc_active && svc_done_seen) begin
        if (svc_hold > 0) svc_hold = svc_hold - 1;
        else begin svc_req = 1'b0; svc_active = 1'b0;
                   svc_gap = 2 + stim_range(3); end
      end
    end
  endtask

  task automatic bus_refresh_step(input integer enable);
    begin
      if (rf_pending) begin
        if (rf_completed > rf_seen) begin
          refresh_req = 1'b0; rf_pending = 1'b0;
          rf_seen = rf_completed; rf_gap = 4 + stim_range(12);
        end
      end else if (enable) begin
        if (rf_gap > 0) rf_gap = rf_gap - 1;
        else begin
          refresh_req = 1'b1; rf_pending = 1'b1;
          rf_issued = rf_issued + 1;
        end
      end
    end
  endtask

  task automatic bus_all_idle();
    begin
      f_req = 1'b0; d_req = 1'b0; svc_req = 1'b0; refresh_req = 1'b0;
      f_active = 1'b0; d_active = 1'b0; svc_active = 1'b0;
      rf_pending = 1'b0;
      f_gap = 0; d_gap = 0; svc_gap = 0; rf_gap = 0;
      f_hold = 0; d_hold = 0; svc_hold = 0;
      repeat (2) @(negedge clk);
    end
  endtask

  task automatic bus_drain();
    integer g;
    begin
      g = 0;
      while ((f_active || d_active || svc_active || rf_pending) && (g < 1000)) begin
        @(negedge clk);
        bus_retire_all();
        bus_refresh_step(0);
        g = g + 1;
      end
      if (g >= 1000)
        flow_error("bus drain timeout", -1, -1, mc_addr, mc_wdata);
      bus_all_idle();
    end
  endtask

  task automatic bus_solo_phase(input integer which, input integer budget);
    integer start_done;
    begin
      bus_all_idle();
      start_done = bus_done;
      bus_solo_wr = 0;
      while ((bus_done - start_done) < budget) begin
        @(negedge clk);
        if (which == 0 && !f_active) begin
          if (f_gap > 0) f_gap = f_gap - 1;
          else begin bus_start_fetch(bus_solo_wr); bus_solo_wr = ~bus_solo_wr; end
        end else if (which == 1 && !d_active) begin
          if (d_gap > 0) d_gap = d_gap - 1;
          else begin bus_start_data(bus_solo_wr); bus_solo_wr = ~bus_solo_wr; end
        end else if (which == 2 && !svc_active) begin
          if (svc_gap > 0) svc_gap = svc_gap - 1;
          else begin bus_start_service(bus_solo_wr); bus_solo_wr = ~bus_solo_wr; end
        end
        bus_retire_all();
      end
      bus_drain();
    end
  endtask

  task automatic bus_random_phase(input integer budget);
    integer start_done;
    begin
      bus_all_idle();
      start_done = bus_done;
      rf_gap = 4 + stim_range(8);
      while ((bus_done - start_done) < budget) begin
        @(negedge clk);
        bus_try_start(55, 1'b1, 1'b1, 1'b1);
        bus_retire_all();
        bus_refresh_step(1);
      end
      bus_drain();
    end
  endtask

  // Static priority with all three masters young: fetch, then data, then
  // service.  This is a behavioral ordering check, not a cycle-count match.
  task automatic bus_priority_phase();
    integer g, count, first, second, third;
    integer f_rec, d_rec, s_rec;
    begin
      bus_all_idle();
      mc_fixed = 1'b1;
      mc_force_delay = 1;
      bus_start_fetch(1'b0);
      bus_start_data(1'b1);
      bus_start_service(1'b0);
      g = 0; count = 0; first = -1; second = -1; third = -1;
      f_rec = 0; d_rec = 0; s_rec = 0;
      while ((count < 3) && (g < 200)) begin
        @(negedge clk);
        if (f_done_seen && !f_rec) begin
          f_rec = 1;
          if (count == 0) first = 0;
          else if (count == 1) second = 0;
          else third = 0;
          count = count + 1;
        end
        if (d_done_seen && !d_rec) begin
          d_rec = 1;
          if (count == 0) first = 1;
          else if (count == 1) second = 1;
          else third = 1;
          count = count + 1;
        end
        if (svc_done_seen && !s_rec) begin
          s_rec = 1;
          if (count == 0) first = 2;
          else if (count == 1) second = 2;
          else third = 2;
          count = count + 1;
        end
        bus_retire_all();
        g = g + 1;
      end
      check(count == 3, "bus priority: all three masters completed");
      check(first == 0 && second == 1 && third == 2,
            "bus static priority is fetch > data > service");
      bus_drain();
      mc_fixed = 1'b0;
    end
  endtask

  // Three masters all request continuously; fixed long backpressure keeps a
  // higher-priority transaction in flight long enough for service to age.
  task automatic bus_contention_phase(input integer budget);
    integer start_done, t0, svc0, first_svc, waited;
    begin
      bus_all_idle();
      start_done = bus_done;
      mc_fixed = 1'b1;
      mc_force_delay = 4;
      bus_start_fetch(1'b0);
      bus_start_data(1'b1);
      bus_start_service(stim_range(2));
      t0 = cycle;
      svc0 = svc_completed;
      first_svc = 0;
      while ((bus_done - start_done) < budget) begin
        @(negedge clk);
        bus_try_start(100, 1'b1, 1'b1, 1'b1);
        bus_retire_all();
        if (!first_svc && (svc_completed > svc0)) begin
          first_svc = 1;
          waited = cycle - t0;
          if (waited >= BUS_STARVE_LIMIT)
            cov_bus_starvation = cov_bus_starvation + 1;
          check(waited <= BUS_STARVE_BOUND,
                "bus service starvation upper bound");
        end
      end
      bus_drain();
      mc_fixed = 1'b0;
    end
  endtask

  // Directed aging scenario: service waits behind a long backpressured fetch,
  // a younger data request appears, then service must be promoted ahead of
  // data after the fetch completes (same invariant as the directed TB).
  task automatic bus_starve_phase();
    integer g;
    begin
      bus_all_idle();
      mc_fixed = 1'b1;
      mc_force_delay = 12;
      bus_start_fetch(1'b0);
      repeat (2) @(negedge clk);
      bus_start_service(1'b0);
      repeat (4) @(negedge clk);
      bus_start_data(1'b1);
      g = 0;
      while (!f_done_seen && (g < 300)) begin
        @(negedge clk);
        g = g + 1;
      end
      check(g < 300, "bus starve: backpressured fetch completed");
      @(negedge clk);
      f_req = 1'b0; f_active = 1'b0; f_gap = 2;
      g = 0;
      while (!svc_done_seen && !d_done_seen && (g < 300)) begin
        @(negedge clk);
        g = g + 1;
      end
      if (svc_done_seen) begin
        cov_bus_starvation = cov_bus_starvation + 1;
      end else begin
        flow_error("bus starve: aged service not promoted ahead of data", 2,
                   svc_txn, svc_addr, svc_wdata);
      end
      bus_drain();
      mc_fixed = 1'b0;
    end
  endtask

  // =====================================================================
  // besm6_service_arbiter DUT and harness
  // =====================================================================
  logic        boot_active = 1'b0;

  logic        b_req = 1'b0, b_write = 1'b0;
  logic [23:0] b_addr = 24'd0;
  logic [47:0] b_wdata = 48'd0;
  logic [5:0]  b_be = 6'd0;
  logic [1:0]  b_size = 2'd0;
  logic        b_ready, b_error;
  logic [47:0] b_rdata;

  logic        w_req = 1'b0, w_write = 1'b0;
  logic [23:0] w_addr = 24'd0;
  logic [47:0] w_wdata = 48'd0;
  logic [5:0]  w_be = 6'd0;
  logic [1:0]  w_size = 2'd0;
  logic        w_ready, w_error;
  logic [47:0] w_rdata;

  logic        e_req = 1'b0, e_write = 1'b0;
  logic [23:0] e_addr = 24'd0;
  logic [47:0] e_wdata = 48'd0;
  logic [5:0]  e_be = 6'd0;
  logic [1:0]  e_size = 2'd0;
  logic        e_ready, e_error;
  logic [47:0] e_rdata;

  logic        s_req, s_write;
  logic [23:0] s_addr;
  logic [47:0] s_wdata;
  logic [5:0]  s_be;
  logic [1:0]  s_size;
  logic        s_ready;
  logic [47:0] s_rdata;
  logic        s_error;
  logic [1:0]  owner;
  logic [2:0]  grant;
  logic        busy, complete;
  logic [2:0]  blocked;

  integer      s_delay = 0;
  logic        s_fixed = 1'b0;
  integer      s_force_delay = 4;

  assign s_ready = s_req && (s_delay == 0);
  assign s_rdata = (fault_mode == 1) ? ~arb_mem[s_addr[9:0]]
                                     : arb_mem[s_addr[9:0]];
  assign s_error = 1'b0;

  logic [47:0] arb_mem    [0:MEM_WORDS-1];
  logic [47:0] arb_shadow [0:MEM_WORDS-1];

  always @(negedge clk) begin
    if (rst) begin
      s_delay <= 0;
    end else if (!s_req) begin
      s_delay <= s_fixed ? s_force_delay : s_range(MAX_S_DELAY + 1);
    end else if (s_delay != 0) begin
      s_delay <= s_delay - 1;
    end
  end

  always @(posedge clk) begin
    if (!rst && s_req && s_ready && s_write)
      arb_mem[s_addr[9:0]] <= s_wdata;
  end

  besm6_service_arbiter dut_arb (
    .clk(clk), .rst(rst), .clear_i(1'b0),
    .boot_active_i(boot_active),
    .m_boot_req_i(b_req), .m_boot_write_i(b_write),
    .m_boot_addr_i(b_addr), .m_boot_wdata_i(b_wdata),
    .m_boot_be_i(b_be), .m_boot_size_i(b_size),
    .m_boot_ready_o(b_ready), .m_boot_rdata_o(b_rdata),
    .m_boot_error_o(b_error),
    .m_wrap_req_i(w_req), .m_wrap_write_i(w_write),
    .m_wrap_addr_i(w_addr), .m_wrap_wdata_i(w_wdata),
    .m_wrap_be_i(w_be), .m_wrap_size_i(w_size),
    .m_wrap_ready_o(w_ready), .m_wrap_rdata_o(w_rdata),
    .m_wrap_error_o(w_error),
    .m_ext_req_i(e_req), .m_ext_write_i(e_write),
    .m_ext_addr_i(e_addr), .m_ext_wdata_i(e_wdata),
    .m_ext_be_i(e_be), .m_ext_size_i(e_size),
    .m_ext_ready_o(e_ready), .m_ext_rdata_o(e_rdata),
    .m_ext_error_o(e_error),
    .s_req_o(s_req), .s_write_o(s_write), .s_addr_o(s_addr),
    .s_wdata_o(s_wdata), .s_be_o(s_be), .s_size_o(s_size),
    .s_ready_i(s_ready), .s_rdata_i(s_rdata), .s_error_i(s_error),
    .owner_o(owner), .grant_o(grant), .busy_o(busy),
    .complete_o(complete), .blocked_o(blocked)
  );

  // ---- Arbiter transaction model / driver state -----------------------
  logic        b_active = 1'b0, w_active = 1'b0, e_active = 1'b0;
  integer      b_gap = 0, w_gap = 0, e_gap = 0;
  integer      b_hold = 0, w_hold = 0, e_hold = 0;
  integer      b_issued = 0, w_issued = 0, e_issued = 0;
  integer      b_txn = 0, w_txn = 0, e_txn = 0;
  integer      b_completed = 0, w_completed = 0, e_completed = 0;

  logic [23:0] b_head_addr, w_head_addr, e_head_addr;
  logic [47:0] b_head_wdata, w_head_wdata, e_head_wdata;
  logic [5:0]  b_head_be, w_head_be, e_head_be;
  logic [1:0]  b_head_size, w_head_size, e_head_size;
  logic        b_head_write, w_head_write, e_head_write;

  logic        b_done_seen = 1'b0, w_done_seen = 1'b0, e_done_seen = 1'b0;

  integer      arb_wait = 0;
  integer      arb_sum_ready = 0;

  logic        prev_s_req = 1'b0, prev_s_ready = 1'b0;
  logic        prev_s_write = 1'b0;
  logic [23:0] prev_s_addr = 24'd0;
  logic [47:0] prev_s_wdata = 48'd0;
  logic [5:0]  prev_s_be = 6'd0;
  logic [1:0]  prev_s_size = 2'd0, prev_owner = 2'd0;
  logic [2:0]  prev_grant = 3'd0;

  // Arbiter coverage counters.
  integer cov_arb_boot = 0, cov_arb_wrap = 0, cov_arb_ext = 0;
  integer cov_arb_single = 0, cov_arb_multi = 0;
  integer cov_arb_stall = 0, cov_arb_backpressure = 0;
  integer cov_arb_read = 0, cov_arb_write = 0;
  integer cov_arb_simultaneous_rw = 0, cov_arb_boot_exclusive = 0;
  integer cov_arb_starvation = 0;

  task automatic arb_check_payload(input string ctx);
    begin
      if (owner == 2'd1) begin
        if (!b_active || !b_req)
          flow_error({ctx, ": boot owner without active boot"}, 0,
                     b_txn, s_addr, s_wdata);
        if (s_write !== b_head_write || s_addr !== b_head_addr ||
            s_wdata !== b_head_wdata || s_be !== b_head_be ||
            s_size !== b_head_size)
          flow_error({ctx, ": arb boot payload differs from model"}, 0,
                     b_txn, s_addr, s_wdata);
      end else if (owner == 2'd2) begin
        if (!w_active || !w_req)
          flow_error({ctx, ": wrap owner without active wrap"}, 1,
                     w_txn, s_addr, s_wdata);
        if (s_write !== w_head_write || s_addr !== w_head_addr ||
            s_wdata !== w_head_wdata || s_be !== w_head_be ||
            s_size !== w_head_size)
          flow_error({ctx, ": arb wrap payload differs from model"}, 1,
                     w_txn, s_addr, s_wdata);
      end else if (owner == 2'd3) begin
        if (!e_active || !e_req)
          flow_error({ctx, ": ext owner without active ext"}, 2,
                     e_txn, s_addr, s_wdata);
        if (s_write !== e_head_write || s_addr !== e_head_addr ||
            s_wdata !== e_head_wdata || s_be !== e_head_be ||
            s_size !== e_head_size)
          flow_error({ctx, ": arb ext payload differs from model"}, 2,
                     e_txn, s_addr, s_wdata);
      end else begin
        flow_error({ctx, ": busy with owner NONE"}, -1, -1,
                   s_addr, s_wdata);
      end
    end
  endtask

  always @(posedge clk) begin
    if (rst) begin
      prev_s_req <= 1'b0; prev_s_ready <= 1'b0;
      prev_s_write <= 1'b0; prev_s_addr <= 24'd0;
      prev_s_wdata <= 48'd0; prev_s_be <= 6'd0;
      prev_s_size <= 2'd0; prev_owner <= 2'd0; prev_grant <= 3'd0;
      b_done_seen <= 1'b0; w_done_seen <= 1'b0; e_done_seen <= 1'b0;
      arb_wait = 0;
    end else begin
      // Held slave transaction: request, ownership and payload must be stable.
      if (prev_s_req && !prev_s_ready) begin
        if (!s_req)
          flow_error("s_req dropped before s_ready", -1, -1,
                     prev_s_addr, prev_s_wdata);
        if (s_write !== prev_s_write || s_addr !== prev_s_addr ||
            s_wdata !== prev_s_wdata || s_be !== prev_s_be ||
            s_size !== prev_s_size || owner !== prev_owner)
          flow_error("arb slave payload or owner changed while waiting",
                     -1, -1, s_addr, s_wdata);
      end

      // Grant legality, one-hot and owner follow-up.
      if (prev_grant == 3'b001)
        check(owner == 2'd1, "arbiter owner does not follow boot grant");
      if (prev_grant == 3'b010)
        check(owner == 2'd2, "arbiter owner does not follow wrap grant");
      if (prev_grant == 3'b100)
        check(owner == 2'd3, "arbiter owner does not follow ext grant");

      if ((grant[0] ? 1 : 0) + (grant[1] ? 1 : 0) + (grant[2] ? 1 : 0) > 1)
        flow_error("arbiter grant is not one-hot", -1, -1, s_addr, s_wdata);
      if (grant != 3'b000) begin
        bus_rtmp = (b_req ? 1 : 0) + (w_req ? 1 : 0) + (e_req ? 1 : 0);
        if (bus_rtmp == 1) cov_arb_single = cov_arb_single + 1;
        else if (bus_rtmp > 1) cov_arb_multi = cov_arb_multi + 1;
        if (boot_active && (grant != 3'b001))
          flow_error("arbiter granted non-boot during boot_active", -1,
                     -1, s_addr, s_wdata);
      end
      if (boot_active && (w_ready || e_ready))
        flow_error("wrap/ext completion during boot exclusivity", -1,
                   -1, s_addr, s_wdata);
      if (boot_active && busy && (owner == 2'd1))
        cov_arb_boot_exclusive = cov_arb_boot_exclusive + 1;

      // Wait accumulation (one transaction outstanding).
      if (s_req && !prev_s_req) begin
        arb_wait = 0;
      end else if (s_req && prev_s_req && !prev_s_ready) begin
        arb_wait = arb_wait + 1;
      end

      if (s_req)
        arb_check_payload("active");
      if (busy !== s_req)
        flow_error("arbiter busy_o does not equal s_req", -1, -1,
                   s_addr, s_wdata);
      if (complete !== (s_req && s_ready))
        flow_error("arbiter complete_o does not equal slave completion",
                   -1, -1, s_addr, s_wdata);

      // Simultaneous read/write between wrapper and external DMA.
      if (w_req && !w_write && e_req && e_write)
        cov_arb_simultaneous_rw = cov_arb_simultaneous_rw + 1;

      arb_sum_ready = (b_ready ? 1 : 0) + (w_ready ? 1 : 0) +
                      (e_ready ? 1 : 0);
      if (arb_sum_ready > 1)
        flow_error("more than one arbiter completion in a cycle", -1,
                   -1, s_addr, s_wdata);
      if ((arb_sum_ready > 0) && !(s_req && s_ready))
        flow_error("arbiter completion without slave transaction", -1,
                   -1, s_addr, s_wdata);

      if (b_ready) begin
        if (!b_active || !b_req)
          flow_error("arb boot completion without request", 0, b_txn,
                     s_addr, s_wdata);
        if (b_done_seen)
          flow_error("duplicate arb boot completion", 0, b_txn,
                     b_addr, b_wdata);
        if (owner !== 2'd1)
          flow_error("arb boot completion with wrong owner", 0, b_txn,
                     s_addr, s_wdata);
        if (s_addr !== b_head_addr || s_wdata !== b_head_wdata ||
            s_write !== b_head_write)
          flow_error("arb boot completion payload differs from model", 0,
                     b_txn, s_addr, s_wdata);
        if (b_head_write) begin
          arb_shadow[b_head_addr[9:0]] = b_head_wdata;
          cov_arb_write = cov_arb_write + 1;
        end else begin
          cov_arb_read = cov_arb_read + 1;
          if (s_rdata !== arb_shadow[b_head_addr[9:0]])
            flow_error("arb boot read data differs from shadow", 0, b_txn,
                       b_head_addr, s_rdata);
        end
        if (arb_wait > 0) cov_arb_stall = cov_arb_stall + 1;
        if (arb_wait >= 2) cov_arb_backpressure = cov_arb_backpressure + 1;
        b_completed = b_completed + 1; arb_done = arb_done + 1;
        cov_arb_boot = cov_arb_boot + 1;
        b_done_seen <= 1'b1;
      end

      if (w_ready) begin
        if (!w_active || !w_req)
          flow_error("arb wrap completion without request", 1, w_txn,
                     s_addr, s_wdata);
        if (w_done_seen)
          flow_error("duplicate arb wrap completion", 1, w_txn,
                     w_addr, w_wdata);
        if (owner !== 2'd2)
          flow_error("arb wrap completion with wrong owner", 1, w_txn,
                     s_addr, s_wdata);
        if (s_addr !== w_head_addr || s_wdata !== w_head_wdata ||
            s_write !== w_head_write)
          flow_error("arb wrap completion payload differs from model", 1,
                     w_txn, s_addr, s_wdata);
        if (w_head_write) begin
          arb_shadow[w_head_addr[9:0]] = w_head_wdata;
          cov_arb_write = cov_arb_write + 1;
        end else begin
          cov_arb_read = cov_arb_read + 1;
          if (s_rdata !== arb_shadow[w_head_addr[9:0]])
            flow_error("arb wrap read data differs from shadow", 1, w_txn,
                       w_head_addr, s_rdata);
        end
        if (arb_wait > 0) cov_arb_stall = cov_arb_stall + 1;
        if (arb_wait >= 2) cov_arb_backpressure = cov_arb_backpressure + 1;
        w_completed = w_completed + 1; arb_done = arb_done + 1;
        cov_arb_wrap = cov_arb_wrap + 1;
        w_done_seen <= 1'b1;
      end

      if (e_ready) begin
        if (!e_active || !e_req)
          flow_error("arb ext completion without request", 2, e_txn,
                     s_addr, s_wdata);
        if (e_done_seen)
          flow_error("duplicate arb ext completion", 2, e_txn,
                     e_addr, e_wdata);
        if (owner !== 2'd3)
          flow_error("arb ext completion with wrong owner", 2, e_txn,
                     s_addr, s_wdata);
        if (s_addr !== e_head_addr || s_wdata !== e_head_wdata ||
            s_write !== e_head_write)
          flow_error("arb ext completion payload differs from model", 2,
                     e_txn, s_addr, s_wdata);
        if (e_head_write) begin
          arb_shadow[e_head_addr[9:0]] = e_head_wdata;
          cov_arb_write = cov_arb_write + 1;
        end else begin
          cov_arb_read = cov_arb_read + 1;
          if (s_rdata !== arb_shadow[e_head_addr[9:0]])
            flow_error("arb ext read data differs from shadow", 2, e_txn,
                       e_head_addr, s_rdata);
        end
        if (arb_wait > 0) cov_arb_stall = cov_arb_stall + 1;
        if (arb_wait >= 2) cov_arb_backpressure = cov_arb_backpressure + 1;
        e_completed = e_completed + 1; arb_done = arb_done + 1;
        cov_arb_ext = cov_arb_ext + 1;
        e_done_seen <= 1'b1;
      end

      // blocked_o must show a held request that already completed.
      // blocked_o is {ext_done, wrap_done, boot_done}.
      if (w_done_seen && w_req && !blocked[1])
        flow_error("arb blocked_o[wrap] not set for held request", 1,
                   w_txn, w_addr, w_wdata);
      if (e_done_seen && e_req && !blocked[2])
        flow_error("arb blocked_o[ext] not set for held request", 2,
                   e_txn, e_addr, e_wdata);
      if (b_done_seen && b_req && !blocked[0])
        flow_error("arb blocked_o[boot] not set for held request", 0,
                   b_txn, b_addr, b_wdata);

      if (!b_req) b_done_seen <= 1'b0;
      if (!w_req) w_done_seen <= 1'b0;
      if (!e_req) e_done_seen <= 1'b0;

      prev_s_req   <= s_req;
      prev_s_ready <= s_ready;
      prev_s_write <= s_write;
      prev_s_addr  <= s_addr;
      prev_s_wdata <= s_wdata;
      prev_s_be    <= s_be;
      prev_s_size  <= s_size;
      prev_owner   <= owner;
      prev_grant   <= grant;
    end
  end

  integer arb_rtmp = 0;
  integer arb_solo_wr = 0;

  task automatic arb_start_boot(input logic wr);
    begin
      arb_rtmp = stim_range(MEM_WORDS);
      b_addr = arb_rtmp[23:0];
      arb_rtmp = stim_next();
      b_wdata = {16'd0, arb_rtmp[31:0]};
      b_write = wr; b_be = 6'h3F; b_size = stim_range(4);
      b_head_write = wr; b_head_addr = b_addr; b_head_wdata = b_wdata;
      b_head_be = b_be; b_head_size = b_size;
      b_txn = b_issued; b_issued = b_issued + 1;
      b_hold = stim_range(2);
      b_req = 1'b1; b_active = 1'b1;
    end
  endtask

  task automatic arb_start_wrap(input logic wr);
    begin
      arb_rtmp = stim_range(MEM_WORDS);
      w_addr = arb_rtmp[23:0];
      arb_rtmp = stim_next();
      w_wdata = {16'd0, arb_rtmp[31:0]};
      w_write = wr; w_be = 6'h3F; w_size = stim_range(4);
      w_head_write = wr; w_head_addr = w_addr; w_head_wdata = w_wdata;
      w_head_be = w_be; w_head_size = w_size;
      w_txn = w_issued; w_issued = w_issued + 1;
      w_hold = stim_range(2);
      w_req = 1'b1; w_active = 1'b1;
    end
  endtask

  task automatic arb_start_ext(input logic wr);
    begin
      arb_rtmp = stim_range(MEM_WORDS);
      e_addr = arb_rtmp[23:0];
      arb_rtmp = stim_next();
      e_wdata = {16'd0, arb_rtmp[31:0]};
      e_write = wr; e_be = 6'h3F; e_size = stim_range(4);
      e_head_write = wr; e_head_addr = e_addr; e_head_wdata = e_wdata;
      e_head_be = e_be; e_head_size = e_size;
      e_txn = e_issued; e_issued = e_issued + 1;
      e_hold = stim_range(2);
      e_req = 1'b1; e_active = 1'b1;
    end
  endtask

  task automatic arb_try_start(input integer pct, input logic en_b,
                               input logic en_w, input logic en_e);
    begin
      if (en_b && !b_active) begin
        if (b_gap > 0) b_gap = b_gap - 1;
        else if (stim_range(100) < pct) arb_start_boot(stim_range(2));
        else b_gap = stim_range(3);
      end
      if (en_w && !w_active) begin
        if (w_gap > 0) w_gap = w_gap - 1;
        else if (stim_range(100) < pct) arb_start_wrap(stim_range(2));
        else w_gap = stim_range(3);
      end
      if (en_e && !e_active) begin
        if (e_gap > 0) e_gap = e_gap - 1;
        else if (stim_range(100) < pct) arb_start_ext(stim_range(2));
        else e_gap = stim_range(3);
      end
    end
  endtask

  task automatic arb_retire_all();
    begin
      if (b_active && b_done_seen) begin
        if (b_hold > 0) b_hold = b_hold - 1;
        else begin b_req = 1'b0; b_active = 1'b0; b_gap = 2 + stim_range(3); end
      end
      if (w_active && w_done_seen) begin
        if (w_hold > 0) w_hold = w_hold - 1;
        else begin w_req = 1'b0; w_active = 1'b0; w_gap = 2 + stim_range(3); end
      end
      if (e_active && e_done_seen) begin
        if (e_hold > 0) e_hold = e_hold - 1;
        else begin e_req = 1'b0; e_active = 1'b0; e_gap = 2 + stim_range(3); end
      end
    end
  endtask

  task automatic arb_all_idle();
    begin
      b_req = 1'b0; w_req = 1'b0; e_req = 1'b0;
      b_active = 1'b0; w_active = 1'b0; e_active = 1'b0;
      b_gap = 0; w_gap = 0; e_gap = 0;
      b_hold = 0; w_hold = 0; e_hold = 0;
      boot_active = 1'b0;
      repeat (2) @(negedge clk);
    end
  endtask

  task automatic arb_drain();
    integer g;
    begin
      g = 0;
      while ((b_active || w_active || e_active) && (g < 1000)) begin
        @(negedge clk);
        arb_retire_all();
        g = g + 1;
      end
      if (g >= 1000)
        flow_error("arbiter drain timeout", -1, -1, s_addr, s_wdata);
      arb_all_idle();
    end
  endtask

  task automatic arb_solo_phase(input integer which, input integer budget);
    integer start_done;
    begin
      arb_all_idle();
      start_done = arb_done;
      arb_solo_wr = 0;
      while ((arb_done - start_done) < budget) begin
        @(negedge clk);
        if (which == 0 && !b_active) begin
          if (b_gap > 0) b_gap = b_gap - 1;
          else begin arb_start_boot(arb_solo_wr); arb_solo_wr = ~arb_solo_wr; end
        end else if (which == 1 && !w_active) begin
          if (w_gap > 0) w_gap = w_gap - 1;
          else begin arb_start_wrap(arb_solo_wr); arb_solo_wr = ~arb_solo_wr; end
        end else if (which == 2 && !e_active) begin
          if (e_gap > 0) e_gap = e_gap - 1;
          else begin arb_start_ext(arb_solo_wr); arb_solo_wr = ~arb_solo_wr; end
        end
        arb_retire_all();
      end
      arb_drain();
    end
  endtask

  task automatic arb_random_phase(input integer budget);
    integer start_done;
    begin
      arb_all_idle();
      start_done = arb_done;
      // Start a read + a write together so simultaneous R/W is deterministic.
      arb_start_wrap(1'b0);
      arb_start_ext(1'b1);
      while ((arb_done - start_done) < budget) begin
        @(negedge clk);
        arb_try_start(55, 1'b1, 1'b1, 1'b1);
        arb_retire_all();
      end
      arb_drain();
    end
  endtask

  // Static priority while the external master is young: wrapper before DMA.
  task automatic arb_priority_phase();
    integer g, count, first, second, w_rec, e_rec;
    begin
      arb_all_idle();
      s_fixed = 1'b1;
      s_force_delay = 1;
      arb_start_wrap(1'b0);
      arb_start_ext(1'b1);
      g = 0; count = 0; first = -1; second = -1;
      w_rec = 0; e_rec = 0;
      while ((count < 2) && (g < 200)) begin
        @(negedge clk);
        if (w_done_seen && !w_rec) begin
          w_rec = 1;
          if (count == 0) first = 1;
          else second = 1;
          count = count + 1;
        end
        if (e_done_seen && !e_rec) begin
          e_rec = 1;
          if (count == 0) first = 2;
          else second = 2;
          count = count + 1;
        end
        arb_retire_all();
        g = g + 1;
      end
      check(count == 2, "arb priority: both masters completed");
      check(first == 1 && second == 2,
            "arb static priority is wrapper > external while young");
      arb_drain();
      s_fixed = 1'b0;
    end
  endtask

  task automatic arb_boot_phase(input integer budget);
    integer start_done;
    begin
      arb_all_idle();
      start_done = arb_done;
      boot_active = 1'b1;
      // Hold wrapper and DMA requests for the whole boot window.
      arb_start_wrap(1'b0);
      arb_start_ext(1'b1);
      while ((arb_done - start_done) < budget) begin
        @(negedge clk);
        arb_try_start(100, 1'b1, 1'b0, 1'b0);
        arb_retire_all();
      end
      boot_active = 1'b0;
      arb_drain();
    end
  endtask

  // Directed aging escape: the external master ages while boot_active holds
  // it off, then boot is released and the wrapper requests with static
  // priority.  The aged external master must be promoted first.
  task automatic arb_starve_phase();
    integer g;
    begin
      arb_all_idle();
      boot_active = 1'b1;
      arb_start_ext(1'b0);
      repeat (12) @(negedge clk);
      check(!e_done_seen, "arb starve: no ext grant during boot");
      boot_active = 1'b0;
      arb_start_wrap(1'b0);
      g = 0;
      while (!e_done_seen && !w_done_seen && (g < 200)) begin
        @(negedge clk);
        g = g + 1;
      end
      if (e_done_seen) begin
        cov_arb_starvation = cov_arb_starvation + 1;
      end else begin
        flow_error("arb starve: aged ext not promoted ahead of wrap", 2,
                   e_txn, e_addr, e_wdata);
      end
      // The wrapper request must still complete exactly once afterwards.
      g = 0;
      while (!w_done_seen && (g < 200)) begin
        @(negedge clk);
        g = g + 1;
      end
      check(g < 200, "arb starve: wrapper completes after escape");
      arb_drain();
    end
  endtask

  // =====================================================================
  // Final report
  // =====================================================================
  task automatic final_report();
    begin
      $display("FLOW_SEED_ECHO seed=%0d", seed);
      $display("FLOW_COV bus single=%0d multi=%0d stall=%0d backpressure=%0d read=%0d write=%0d simultaneous_rw=%0d refresh=%0d starvation=%0d completions=%0d",
               cov_bus_single, cov_bus_multi, cov_bus_stall,
               cov_bus_backpressure, cov_bus_read, cov_bus_write,
               cov_bus_simultaneous_rw, cov_bus_refresh, cov_bus_starvation, bus_done);
      $display("FLOW_COV arb boot=%0d wrap=%0d ext=%0d single=%0d multi=%0d stall=%0d backpressure=%0d read=%0d write=%0d simultaneous_rw=%0d boot_exclusive=%0d starvation=%0d completions=%0d",
               cov_arb_boot, cov_arb_wrap, cov_arb_ext,
               cov_arb_single, cov_arb_multi, cov_arb_stall,
               cov_arb_backpressure, cov_arb_read, cov_arb_write,
               cov_arb_simultaneous_rw, cov_arb_boot_exclusive, cov_arb_starvation, arb_done);

      // Lost/duplicated transaction accounting.
      check(f_issued == f_completed, "bus fetch issued != completed");
      check(d_issued == d_completed, "bus data issued != completed");
      check(svc_issued == svc_completed, "bus service issued != completed");
      check(rf_issued == rf_completed,
            "bus refresh issued != completed");
      check(bus_done == f_completed + d_completed + svc_completed +
                        rf_completed, "bus completion total mismatch");
      check(b_issued == b_completed, "arb boot issued != completed");
      check(w_issued == w_completed, "arb wrap issued != completed");
      check(e_issued == e_completed, "arb ext issued != completed");
      check(arb_done == b_completed + w_completed + e_completed,
            "arb completion total mismatch");

      // Functional coverage bins.
      check(cov_bus_single >= 1, "coverage: bus single requester");
      check(cov_bus_multi >= 1, "coverage: bus multiple requesters");
      check(cov_bus_stall >= 1, "coverage: bus stall");
      check(cov_bus_backpressure >= 1, "coverage: bus backpressure");
      check(cov_bus_read >= 1, "coverage: bus read");
      check(cov_bus_write >= 1, "coverage: bus write");
      check(cov_bus_simultaneous_rw >= 1, "coverage: bus simultaneous read/write");
      check(cov_bus_refresh >= 1, "coverage: bus refresh");
      check(cov_bus_starvation >= 1, "coverage: bus starvation promotion");

      check(cov_arb_boot >= 1, "coverage: arb boot transaction");
      check(cov_arb_wrap >= 1, "coverage: arb wrap transaction");
      check(cov_arb_ext >= 1, "coverage: arb ext transaction");
      check(cov_arb_single >= 1, "coverage: arb single requester");
      check(cov_arb_multi >= 1, "coverage: arb multiple requesters");
      check(cov_arb_stall >= 1, "coverage: arb stall");
      check(cov_arb_backpressure >= 1, "coverage: arb backpressure");
      check(cov_arb_read >= 1, "coverage: arb read");
      check(cov_arb_write >= 1, "coverage: arb write");
      check(cov_arb_simultaneous_rw >= 1, "coverage: arb simultaneous read/write");
      check(cov_arb_boot_exclusive >= 1, "coverage: arb boot exclusivity");
      check(cov_arb_starvation >= 1, "coverage: arb starvation promotion");

      if (errors == 0)
        $display("TB_BESM6_FLOW_CONTROL PASS seed=%0d checks=%0d cycles=%0d",
                 seed, checks, cycle);
      else
        $display("TB_BESM6_FLOW_CONTROL FAIL seed=%0d errors=%0d checks=%0d cycles=%0d",
                 seed, errors, checks, cycle);
      $finish;
    end
  endtask

  // =====================================================================
  // Watchdog and main sequence
  // =====================================================================
  initial begin
    repeat (MAX_CYCLES) @(posedge clk);
    $display("FLOW_FAIL seed=%0d cycle=%0d note=watchdog timeout", seed, cycle);
    $display("TB_BESM6_FLOW_CONTROL FAIL seed=%0d note=watchdog", seed);
    $finish;
  end

  integer mi;
  initial begin
    if (!$value$plusargs("SEED=%d", seed))
      seed = 32'h00B6C0DE;
    if (!$value$plusargs("FAULT=%d", fault_mode))
      fault_mode = 0;
    init_random();
    $display("FLOW_SEED seed=%0d", seed);
    $display("FLOW_FAULT mode=%0d", fault_mode);

    for (mi = 0; mi < MEM_WORDS; mi = mi + 1) begin
      bus_mem[mi] = 48'd0;
      bus_shadow[mi] = 48'd0;
      arb_mem[mi] = 48'd0;
      arb_shadow[mi] = 48'd0;
    end

    rst = 1'b1;
    repeat (4) @(negedge clk);
    rst = 1'b0;
    @(negedge clk);

    // Bus: single-requester bins, random traffic, contention/starvation,
    // then a directed aging check.
    bus_solo_phase(0, 4);
    bus_solo_phase(2, 4);
    bus_priority_phase();
    bus_random_phase(50);
    bus_contention_phase(24);
    bus_starve_phase();

    // Arbiter: single-requester bins, static priority, random traffic, boot
    // exclusivity, then a directed aging escape.
    arb_solo_phase(1, 3);
    arb_solo_phase(2, 3);
    arb_priority_phase();
    arb_random_phase(40);
    arb_boot_phase(12);
    arb_starve_phase();

    final_report();
  end

endmodule

`endif  // TB_BESM6_FLOW_CONTROL_SV



