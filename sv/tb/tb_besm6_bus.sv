// Standalone Icarus testbench for besm6_bus and besm6_mem_controller.
//
// Covers bus arbitration order (fetch > data > service, refresh first), the
// starvation promotion of service/DMA, held request payload under slave
// backpressure, no re-issue of a stuck request, error propagation, then the
// controller write queue (8 entries, full/backpressure, store-to-load
// forwarding, newest-match forwarding), fetch priority over queue drain,
// page/refresh/error hooks, and a small bus+controller integration.
//
// Stimulus changes happen on the falling edge; handshakes are sampled on the
// rising edge (before the DUT's nonblocking updates), which keeps the
// combinational ready pulse observable and the testbench race-free.
`ifndef TB_BESM6_BUS_SV
`define TB_BESM6_BUS_SV

module tb_besm6_bus;

  // ---------------------------------------------------------------------
  // Clock / common.
  // ---------------------------------------------------------------------
  logic clk = 1'b0;
  always #5 clk = ~clk;

  integer errors = 0;
  integer checks = 0;

  task automatic check(input logic cond, input string label);
    checks = checks + 1;
    if (!cond) begin
      errors = errors + 1;
      $display("FAIL %s", label);
    end
  endtask

  // ---------------------------------------------------------------------
  // Bus unit-test harness.
  // ---------------------------------------------------------------------
  logic        rst = 1'b1;

  logic        refresh_req;
  logic        refresh_ack;

  logic        f_req, f_write;
  logic [23:0] f_addr;
  logic [47:0] f_wdata;
  logic [5:0]  f_be;
  logic [1:0]  f_size;
  logic        f_ready;
  logic [47:0] f_rdata;
  logic        f_error;

  logic        d_req, d_write;
  logic [23:0] d_addr;
  logic [47:0] d_wdata;
  logic [5:0]  d_be;
  logic [1:0]  d_size;
  logic        d_ready;
  logic [47:0] d_rdata;
  logic        d_error;

  logic        svc_req, svc_write;
  logic [23:0] svc_addr;
  logic [47:0] svc_wdata;
  logic [5:0]  svc_be;
  logic [1:0]  svc_size;
  logic        svc_ready;
  logic [47:0] svc_rdata;
  logic        svc_error;

  logic        mc_req, mc_write;
  logic [23:0] mc_addr;
  logic [47:0] mc_wdata;
  logic [5:0]  mc_be;
  logic [1:0]  mc_size, mc_src;
  logic        mc_ready;
  logic [47:0] mc_rdata;
  logic        mc_error;

  logic [47:0] slave_mem [0:32767];
  logic [7:0]  slave_wait;
  logic        slave_err;

  assign mc_ready = mc_req && (slave_wait == 8'd0);
  assign mc_rdata = slave_mem[mc_addr[14:0]];
  assign mc_error = mc_req && slave_err;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      slave_wait <= 8'd0;
    end else if (mc_req && !mc_ready && (slave_wait != 8'd0)) begin
      slave_wait <= slave_wait - 8'd1;
    end
  end

  always_ff @(posedge clk) begin
    if (!rst && mc_req && mc_write && mc_ready)
      slave_mem[mc_addr[14:0]] <= mc_wdata;
  end

  besm6_bus dut (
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

  task automatic bus_reset();
    f_req = 0; f_write = 0; f_addr = 0; f_wdata = 0; f_be = 0; f_size = 0;
    d_req = 0; d_write = 0; d_addr = 0; d_wdata = 0; d_be = 0; d_size = 0;
    svc_req = 0; svc_write = 0; svc_addr = 0; svc_wdata = 0;
    svc_be = 0; svc_size = 0;
    refresh_req = 0; slave_wait = 0; slave_err = 0;
    rst = 1;
    repeat (3) @(negedge clk);
    rst = 0;
    @(negedge clk);
  endtask

  // Wait one completed transaction.  which: 0=fetch, 1=data, 2=service,
  // 3=refresh.  Returns -1 on timeout.
  task automatic bus_wait_any(output integer which);
    integer g;
    which = -1;
    for (g = 0; g < 400 && which < 0; g = g + 1) begin
      @(posedge clk);
      if (refresh_ack)   which = 3;
      else if (f_ready)  which = 0;
      else if (d_ready)  which = 1;
      else if (svc_ready) which = 2;
    end
  endtask

  // ---------------------------------------------------------------------
  // Memory-controller unit-test harness.
  // ---------------------------------------------------------------------
  logic        crst = 1'b1;
  logic        cclear;

  logic        c_req, c_write;
  logic [23:0] c_addr;
  logic [47:0] c_wdata;
  logic [5:0]  c_be;
  logic [1:0]  c_size;
  logic        c_ready;
  logic [47:0] c_rdata;
  logic        c_error;

  logic        cf_req;
  logic [23:0] cf_addr;
  logic        cf_ready;
  logic [47:0] cf_rdata;
  logic        cf_error;

  logic        cm_req, cm_write;
  logic [14:0] cm_addr;
  logic [47:0] cm_wdata;
  logic [5:0]  cm_be;
  logic        cm_ready, cm_error;
  logic [47:0] cm_rdata;

  logic        c_page_prot;
  logic        c_refresh_busy;
  logic [8:0]  c_page_index;
  logic        c_page_fault;
  logic        c_write_error;

  logic [47:0] cmem [0:32767];
  logic        cmem_err;
  integer      sram_reads = 0;
  integer      sram_writes = 0;

  assign cm_ready = cm_req;
  assign cm_rdata = cmem[cm_addr];
  assign cm_error = cm_req && cmem_err;

  always @(posedge clk) begin
    if (cm_req && cm_ready) begin
      if (cm_write) begin
        cmem[cm_addr] = cm_wdata;
        sram_writes = sram_writes + 1;
      end else begin
        sram_reads = sram_reads + 1;
      end
    end
  end

  besm6_mem_controller ctrl (
    .clk(clk), .rst(crst), .clear_i(cclear),
    .data_req_i(c_req), .data_write_i(c_write), .data_addr_i(c_addr),
    .data_wdata_i(c_wdata), .data_be_i(c_be), .data_size_i(c_size),
    .data_ready_o(c_ready), .data_rdata_o(c_rdata), .data_error_o(c_error),
    .fetch_req_i(cf_req), .fetch_addr_i(cf_addr),
    .fetch_ready_o(cf_ready), .fetch_rdata_o(cf_rdata),
    .fetch_error_o(cf_error),
    .mem_req_o(cm_req), .mem_write_o(cm_write), .mem_addr_o(cm_addr),
    .mem_wdata_o(cm_wdata), .mem_be_o(cm_be),
    .mem_ready_i(cm_ready), .mem_rdata_i(cm_rdata), .mem_error_i(cm_error),
    .page_write_protect_i(c_page_prot), .refresh_busy_i(c_refresh_busy),
    .page_index_o(c_page_index), .page_fault_o(c_page_fault),
    .write_error_o(c_write_error)
  );

  task automatic ctrl_reset();
    crst = 1; cclear = 0;
    c_req = 0; c_write = 0; c_addr = 0; c_wdata = 0; c_be = 0; c_size = 0;
    cf_req = 0; cf_addr = 0;
    c_page_prot = 0; c_refresh_busy = 0; cmem_err = 0;
    sram_reads = 0; sram_writes = 0;
    repeat (3) @(negedge clk);
    crst = 0;
    @(negedge clk);
  endtask

  task automatic ctrl_store(input [23:0] a, input [47:0] d,
                            output logic ok, output logic err);
    @(negedge clk);
    c_req = 1; c_write = 1; c_addr = a; c_wdata = d;
    c_be = 6'h3F; c_size = 2'd0;
    @(posedge clk);
    ok = c_ready;
    err = c_error;
    @(negedge clk);
    c_req = 0; c_write = 0;
    @(negedge clk);
  endtask

  // Bounded load; ok=0 means the controller did not complete in time.
  task automatic ctrl_load_bounded(input [23:0] a, input integer max_wait,
                                   output [47:0] d, output logic ok,
                                   output logic err, output integer waited);
    integer g;
    d = 48'd0; ok = 0; err = 0; waited = 0;
    @(negedge clk);
    c_req = 1; c_write = 0; c_addr = a; c_wdata = 48'd0;
    c_be = 6'h3F; c_size = 2'd0;
    for (g = 0; g <= max_wait && !ok; g = g + 1) begin
      @(posedge clk);
      if (c_ready) begin
        ok = 1;
        d = c_rdata;
        err = c_error;
      end else begin
        waited = waited + 1;
      end
    end
    @(negedge clk);
    c_req = 0;
    @(negedge clk);
  endtask

  task automatic ctrl_load(input [23:0] a, output [47:0] d, output logic ok,
                           output logic err, output integer waited);
    ctrl_load_bounded(a, 200, d, ok, err, waited);
  endtask

  task automatic ctrl_wait_writes(input integer n, input string label);
    integer g;
    g = 0;
    while ((sram_writes < n) && (g < 300)) begin
      @(negedge clk);
      g = g + 1;
    end
    check(sram_writes >= n, label);
  endtask

  // ---------------------------------------------------------------------
  // Integration harness: one bus MC port demuxed to the controller's two
  // ports by mc_src_o (0=refresh, 1=fetch, 2=data, 3=service).
  // ---------------------------------------------------------------------
  logic        irst = 1'b1;
  logic        i_f_req, i_f_write;
  logic [23:0] i_f_addr;
  logic [47:0] i_f_wdata;
  logic [5:0]  i_f_be;
  logic [1:0]  i_f_size;
  logic        i_f_ready;
  logic [47:0] i_f_rdata;
  logic        i_f_error;

  logic        i_d_req, i_d_write;
  logic [23:0] i_d_addr;
  logic [47:0] i_d_wdata;
  logic [5:0]  i_d_be;
  logic [1:0]  i_d_size;
  logic        i_d_ready;
  logic [47:0] i_d_rdata;
  logic        i_d_error;

  logic        imc_req, imc_write;
  logic [23:0] imc_addr;
  logic [47:0] imc_wdata;
  logic [5:0]  imc_be;
  logic [1:0]  imc_size, imc_src;
  logic        imc_ready;
  logic [47:0] imc_rdata;
  logic        imc_error;

  logic        ic_data_req, ic_data_write, ic_data_ready, ic_data_error;
  logic [23:0] ic_data_addr;
  logic [47:0] ic_data_wdata, ic_data_rdata;
  logic        ic_fetch_req, ic_fetch_ready, ic_fetch_error;
  logic [23:0] ic_fetch_addr;
  logic [47:0] ic_fetch_rdata;
  logic        icm_req, icm_write, icm_ready, icm_error;
  logic [14:0] icm_addr;
  logic [47:0] icm_wdata, icm_rdata;
  logic [5:0]  icm_be;

  logic [47:0] imem [0:32767];

  assign ic_data_req   = imc_req && (imc_src != 2'd1);
  assign ic_data_write = imc_write;
  assign ic_data_addr  = imc_addr;
  assign ic_data_wdata = imc_wdata;
  assign ic_fetch_req  = imc_req && (imc_src == 2'd1);
  assign ic_fetch_addr = imc_addr;

  assign imc_ready = (imc_src == 2'd1) ? ic_fetch_ready : ic_data_ready;
  assign imc_rdata = (imc_src == 2'd1) ? ic_fetch_rdata : ic_data_rdata;
  assign imc_error = (imc_src == 2'd1) ? ic_fetch_error : ic_data_error;

  assign icm_ready = icm_req;
  assign icm_rdata = imem[icm_addr];
  assign icm_error = 1'b0;

  always @(posedge clk) begin
    if (icm_req && icm_write && icm_ready)
      imem[icm_addr] = icm_wdata;
  end

  besm6_bus ibus (
    .clk(clk), .rst(irst),
    .refresh_req_i(1'b0), .refresh_ack_o(),
    .fetch_req_i(i_f_req), .fetch_write_i(i_f_write),
    .fetch_addr_i(i_f_addr), .fetch_wdata_i(i_f_wdata),
    .fetch_be_i(i_f_be), .fetch_size_i(i_f_size),
    .fetch_ready_o(i_f_ready), .fetch_rdata_o(i_f_rdata),
    .fetch_error_o(i_f_error),
    .data_req_i(i_d_req), .data_write_i(i_d_write),
    .data_addr_i(i_d_addr), .data_wdata_i(i_d_wdata),
    .data_be_i(i_d_be), .data_size_i(i_d_size),
    .data_ready_o(i_d_ready), .data_rdata_o(i_d_rdata),
    .data_error_o(i_d_error),
    .service_req_i(1'b0), .service_write_i(1'b0),
    .service_addr_i(24'd0), .service_wdata_i(48'd0),
    .service_be_i(6'd0), .service_size_i(2'd0),
    .service_ready_o(), .service_rdata_o(), .service_error_o(),
    .mc_req_o(imc_req), .mc_write_o(imc_write), .mc_addr_o(imc_addr),
    .mc_wdata_o(imc_wdata), .mc_be_o(imc_be), .mc_size_o(imc_size),
    .mc_src_o(imc_src), .mc_ready_i(imc_ready),
    .mc_rdata_i(imc_rdata), .mc_error_i(imc_error)
  );

  besm6_mem_controller ictrl (
    .clk(clk), .rst(irst), .clear_i(1'b0),
    .data_req_i(ic_data_req), .data_write_i(ic_data_write),
    .data_addr_i(ic_data_addr), .data_wdata_i(ic_data_wdata),
    .data_be_i(imc_be), .data_size_i(imc_size),
    .data_ready_o(ic_data_ready), .data_rdata_o(ic_data_rdata),
    .data_error_o(ic_data_error),
    .fetch_req_i(ic_fetch_req), .fetch_addr_i(ic_fetch_addr),
    .fetch_ready_o(ic_fetch_ready), .fetch_rdata_o(ic_fetch_rdata),
    .fetch_error_o(ic_fetch_error),
    .mem_req_o(icm_req), .mem_write_o(icm_write), .mem_addr_o(icm_addr),
    .mem_wdata_o(icm_wdata), .mem_be_o(icm_be),
    .mem_ready_i(icm_ready), .mem_rdata_i(icm_rdata),
    .mem_error_i(icm_error),
    .page_write_protect_i(1'b0), .refresh_busy_i(1'b0),
    .page_index_o(), .page_fault_o(), .write_error_o()
  );

  task automatic int_reset();
    irst = 1;
    i_f_req = 0; i_f_write = 0; i_f_addr = 0; i_f_wdata = 0;
    i_f_be = 0; i_f_size = 0;
    i_d_req = 0; i_d_write = 0; i_d_addr = 0; i_d_wdata = 0;
    i_d_be = 0; i_d_size = 0;
    repeat (3) @(negedge clk);
    irst = 0;
    @(negedge clk);
  endtask

  // ---------------------------------------------------------------------
  // Scenarios.
  // ---------------------------------------------------------------------
  integer w, g, i, waited, writes_before;
  logic   ok, err, ready_seen, seen_req, reissue;
  logic [47:0] rdata;
  logic [23:0] cap_addr;
  logic [47:0] cap_wdata;
  logic [5:0]  cap_be;
  logic [1:0]  cap_size;
  logic        cap_write;

  initial begin
    for (i = 0; i < 32768; i = i + 1) begin
      slave_mem[i] = 48'd0;
      cmem[i]      = 48'd0;
      imem[i]      = 48'd0;
    end

    // ------------------------------------------------------------------
    // 1. Fixed priority: fetch, then data, then service.  Requests stay
    //    asserted, so this also exercises the no-re-issue latch.
    // ------------------------------------------------------------------
    bus_reset();
    f_req = 1; f_addr = 24'h000010; f_write = 0; f_size = 2'd1;
    d_req = 1; d_addr = 24'h000020; d_write = 0; d_size = 2'd0;
    svc_req = 1; svc_addr = 24'h000030; svc_write = 0; svc_size = 2'd0;

    bus_wait_any(w);
    check(w == 0, "priority: fetch wins first");
    check(mc_src == 2'd1, "priority: fetch src sideband");
    check(mc_addr == 24'h000010, "priority: fetch address");
    @(negedge clk);

    bus_wait_any(w);
    check(w == 1, "priority: data wins second");
    check(mc_src == 2'd2, "priority: data src sideband");
    check(mc_addr == 24'h000020, "priority: data address");
    @(negedge clk);

    bus_wait_any(w);
    check(w == 2, "priority: service wins third");
    check(mc_src == 2'd3, "priority: service src sideband");
    check(mc_addr == 24'h000030, "priority: service address");
    @(negedge clk);
    f_req = 0; d_req = 0; svc_req = 0;
    @(negedge clk);

    // ------------------------------------------------------------------
    // 2. Refresh has the highest priority and is acknowledged.
    // ------------------------------------------------------------------
    bus_reset();
    f_req = 1; f_addr = 24'h000040; f_write = 0;
    svc_req = 1; svc_addr = 24'h000041; svc_write = 0;
    refresh_req = 1;
    bus_wait_any(w);
    check(w == 3, "refresh: acknowledged before fetch");
    check(mc_src == 2'd0, "refresh: src sideband");
    @(negedge clk);
    refresh_req = 0;
    bus_wait_any(w);
    check(w == 0, "refresh: fetch follows refresh");
    @(negedge clk);
    f_req = 0; svc_req = 0;
    @(negedge clk);

    // ------------------------------------------------------------------
    // 3. Held request under slave backpressure + write payload stability.
    // ------------------------------------------------------------------
    bus_reset();
    slave_wait = 8'd3;
    d_req = 1; d_write = 1; d_addr = 24'h000123;
    d_wdata = 48'hA5A5_5A5A_1234;
    d_be = 6'h3F; d_size = 2'd0;

    seen_req = 0; ready_seen = 0; cap_addr = 0; cap_wdata = 0;
    cap_be = 0; cap_size = 0; cap_write = 0; g = 0;
    while (!ready_seen && (g < 40)) begin
      @(posedge clk);
      if (mc_req) begin
        if (!seen_req) begin
          seen_req = 1;
          cap_addr = mc_addr; cap_wdata = mc_wdata;
          cap_be = mc_be; cap_size = mc_size; cap_write = mc_write;
        end else begin
          check(mc_addr == cap_addr, "hold: address stable");
          check(mc_wdata == cap_wdata, "hold: wdata stable");
          check(mc_be == cap_be, "hold: be stable");
          check(mc_size == cap_size, "hold: size stable");
          check(mc_write == cap_write, "hold: write stable");
        end
        if (d_ready) begin
          ready_seen = 1;
          check(d_error == 1'b0, "hold: completion error clear");
        end else begin
          check(d_ready == 1'b0, "hold: no early ready");
        end
      end
      g = g + 1;
    end
    check(seen_req, "hold: slave request asserted");
    check(ready_seen, "hold: completion after backpressure");
    check(g >= 4, "hold: backpressure lasted multiple cycles");
    check(cap_addr == 24'h000123, "hold: captured address");
    check(cap_write == 1'b1, "hold: captured write");
    @(negedge clk);
    d_req = 0; d_write = 0;
    @(negedge clk);
    check(slave_mem[15'h123] == 48'hA5A5_5A5A_1234,
          "hold: write reached slave");

    // ------------------------------------------------------------------
    // 4. Read data and error propagation.
    // ------------------------------------------------------------------
    bus_reset();
    slave_mem[15'h200] = 48'h0123_4567_89AB;
    slave_wait = 0;
    svc_req = 1; svc_addr = 24'h000200; svc_write = 0;
    bus_wait_any(w);
    check(w == 2, "read: service completion");
    check(svc_rdata == 48'h0123_4567_89AB, "read: rdata forwarded");
    check(svc_error == 1'b0, "read: no error");
    @(negedge clk);
    svc_req = 0;
    @(negedge clk);

    slave_err = 1;
    svc_req = 1; svc_addr = 24'h000200; svc_write = 0;
    bus_wait_any(w);
    check(w == 2, "error: service completion");
    check(svc_error == 1'b1, "error: propagated to master");
    @(negedge clk);
    svc_req = 0; slave_err = 0;
    @(negedge clk);

    // ------------------------------------------------------------------
    // 5. A request held high after ready must not be re-issued.
    // ------------------------------------------------------------------
    bus_reset();
    f_req = 1; f_addr = 24'h000011; f_write = 0;
    bus_wait_any(w);
    check(w == 0, "re-issue: first fetch completes");
    reissue = 0;
    for (g = 0; g < 6; g = g + 1) begin
      @(posedge clk);
      if (mc_req || f_ready) reissue = 1;
    end
    check(!reissue, "re-issue: stuck req is blocked");
    @(negedge clk);
    f_req = 0;
    @(negedge clk);
    f_req = 1; f_addr = 24'h000012;
    bus_wait_any(w);
    check(w == 0, "re-issue: new req after deassert");
    check(mc_addr == 24'h000012, "re-issue: new address");
    @(negedge clk);
    f_req = 0;
    @(negedge clk);

    // ------------------------------------------------------------------
    // 6. Starvation counter: a service request that ages during a long
    //    backpressured fetch is promoted ahead of the younger data request
    //    (fixed priority alone would serve data first).
    // ------------------------------------------------------------------
    bus_reset();
    slave_wait = 8'd12;
    f_req = 1; f_addr = 24'h000400; f_write = 0;
    @(posedge clk);          // bus enters ACTIVE
    @(negedge clk);
    svc_req = 1; svc_addr = 24'h000300; svc_write = 0;
    repeat (4) @(negedge clk);
    d_req = 1; d_addr = 24'h000350; d_write = 0;

    w = -1;
    for (g = 0; (g < 80) && (w < 0); g = g + 1) begin
      @(posedge clk);
      if (f_ready) w = 0;
    end
    check(w == 0, "starvation: long fetch completes");
    @(negedge clk);
    f_req = 0;

    w = -1;
    for (g = 0; (g < 80) && (w < 0); g = g + 1) begin
      @(posedge clk);
      if (svc_ready) w = 2;
      else if (d_ready) w = 1;
    end
    check(w == 2, "starvation: aged service promoted ahead of data");
    @(negedge clk);
    svc_req = 0;

    w = -1;
    for (g = 0; (g < 80) && (w < 0); g = g + 1) begin
      @(posedge clk);
      if (d_ready) w = 1;
    end
    check(w == 1, "starvation: data completes after service");
    @(negedge clk);
    d_req = 0;
    @(negedge clk);

    // ------------------------------------------------------------------
    // 7. Controller write queue: 8 entries, full, newest-match forwarding.
    // ------------------------------------------------------------------
    ctrl_reset();
    c_refresh_busy = 1;   // hold the drain so the queue can fill
    for (i = 0; i < 8; i = i + 1) begin
      if (i == 7)
        ctrl_store(24'h000100, 48'hDEAD_BEEF_CAFE, ok, err);
      else
        ctrl_store(24'h000100 + i, 48'h0000_0000_1000 + i, ok, err);
      check(ok == 1'b1, "queue: store accepted while space");
      check(err == 1'b0, "queue: store accepted without error");
    end

    ctrl_store(24'h000180, 48'h9999, ok, err);
    check(ok == 1'b0, "queue: ninth store backpressured");
    check(err == 1'b0, "queue: full store has no error");

    sram_reads = 0;
    ctrl_load(24'h000100, rdata, ok, err, waited);
    check(ok == 1'b1, "forward: load completes");
    check(rdata == 48'hDEAD_BEEF_CAFE, "forward: newest queued store wins");
    check(waited == 0, "forward: served without memory wait");
    check(err == 1'b0, "forward: no error");
    check(sram_reads == 0, "forward: no SRAM read issued");

    // A non-queued address cannot complete while refresh_busy blocks the SRAM.
    ctrl_load_bounded(24'h000300, 4, rdata, ok, err, waited);
    check(ok == 1'b0, "refresh hook: load stalled while busy");

    c_refresh_busy = 0;
    ctrl_wait_writes(8, "queue: all stores drained");
    for (i = 1; i < 7; i = i + 1)
      check(cmem[15'h100 + i] == (48'h0000_0000_1000 + i),
            "queue: drained store value");
    check(cmem[15'h100] == 48'hDEAD_BEEF_CAFE,
          "queue: newest duplicate store is final memory value");

    ctrl_store(24'h000180, 48'h9999, ok, err);
    check(ok == 1'b1, "queue: store accepted after drain");
    ctrl_wait_writes(9, "queue: post-drain store drained");
    check(cmem[15'h180] == 48'h9999, "queue: post-drain value");

    // ------------------------------------------------------------------
    // 8. Fetch priority over write-queue drain.
    // ------------------------------------------------------------------
    ctrl_reset();
    c_refresh_busy = 1;
    ctrl_store(24'h000400, 48'hAAAA, ok, err);
    ctrl_store(24'h000401, 48'hBBBB, ok, err);
    check(ok == 1'b1, "fetch-prio: stores queued");
    cmem[15'h500] = 48'hFEED_FACE_0001;

    @(negedge clk);
    c_refresh_busy = 0;
    cf_req = 1; cf_addr = 24'h000500;
    writes_before = 0;
    ready_seen = 0;
    for (g = 0; (g < 20) && !ready_seen; g = g + 1) begin
      @(posedge clk);
      if (cf_ready) begin
        ready_seen = 1;
        rdata = cf_rdata;
      end else if (cm_req && cm_write && cm_ready) begin
        writes_before = writes_before + 1;
      end
    end
    check(ready_seen, "fetch-prio: fetch completes");
    check(rdata == 48'hFEED_FACE_0001, "fetch-prio: fetch data");
    check(writes_before == 0, "fetch-prio: no drain before fetch");
    @(negedge clk);
    cf_req = 0;
    @(negedge clk);
    ctrl_wait_writes(2, "fetch-prio: queued writes drain afterwards");
    check(cmem[15'h400] == 48'hAAAA, "fetch-prio: first queued write");
    check(cmem[15'h401] == 48'hBBBB, "fetch-prio: second queued write");

    // ------------------------------------------------------------------
    // 9. Direct read, fetch error and SRAM error propagation.
    // ------------------------------------------------------------------
    ctrl_reset();
    cmem[15'h300] = 48'hC0FF_EE00_0001;
    ctrl_load(24'h000300, rdata, ok, err, waited);
    check(ok == 1'b1, "read: controller completes");
    check(rdata == 48'hC0FF_EE00_0001, "read: controller data");
    check(err == 1'b0, "read: controller no error");

    cmem_err = 1;
    ctrl_load(24'h000300, rdata, ok, err, waited);
    check(ok == 1'b1, "read: error still completes");
    check(err == 1'b1, "read: SRAM error propagated to data port");
    cmem_err = 0;

    cmem[15'h301] = 48'h0000_0000_5555;
    @(negedge clk);
    cf_req = 1; cf_addr = 24'h000301;
    ready_seen = 0;
    for (g = 0; (g < 20) && !ready_seen; g = g + 1) begin
      @(posedge clk);
      if (cf_ready) begin
        ready_seen = 1;
        rdata = cf_rdata;
        check(cf_error == 1'b0, "fetch: no error");
      end
    end
    check(ready_seen && (rdata == 48'h0000_0000_5555),
          "fetch: controller data");
    @(negedge clk);
    cf_req = 0;
    @(negedge clk);

    cmem_err = 1;
    @(negedge clk);
    cf_req = 1; cf_addr = 24'h000301;
    ready_seen = 0;
    for (g = 0; (g < 20) && !ready_seen; g = g + 1) begin
      @(posedge clk);
      if (cf_ready) begin
        ready_seen = 1;
        check(cf_error == 1'b1, "fetch: SRAM error propagated");
      end
    end
    check(ready_seen, "fetch: error completion");
    @(negedge clk);
    cf_req = 0; cmem_err = 0;
    @(negedge clk);

    // ------------------------------------------------------------------
    // 10. Page-protection stub and physical address 0.
    // ------------------------------------------------------------------
    ctrl_reset();
    c_page_prot = 1;
    cmem[15'h100] = 48'h0;
    // Page 1 (addr[23:15] != 0) is the protection-stub target; the low
    // 15-bit word address is 0x0100.
    ctrl_store(24'h008100, 48'hBAD0, ok, err);
    check(ok == 1'b1, "protect: blocked store acknowledged");
    check(err == 1'b1, "protect: blocked store reports error");
    check(c_page_index == 9'h1, "protect: page-1 index exposed");
    ctrl_store(24'h000000, 48'h7777, ok, err);
    check(ok == 1'b1, "protect: page-zero store allowed");
    check(err == 1'b0, "protect: page-zero store no error");
    c_page_prot = 0;
    ctrl_wait_writes(1, "protect: page-zero store drains");
    check(cmem[15'h000] == 48'h7777, "protect: physical address 0 writable");
    check(cmem[15'h100] == 48'h0, "protect: blocked store not written");
    check(c_page_fault == 1'b1, "protect: sticky page fault");
    check(c_page_index == 9'h0, "protect: page index exposed");

    begin
      cclear = 1;
      @(negedge clk);
      cclear = 0;
      @(negedge clk);
      check(c_page_fault == 1'b0, "protect: clear_i clears page fault");
    end

    // ------------------------------------------------------------------
    // 11. Posted-write error is sticky until clear_i.
    // ------------------------------------------------------------------
    ctrl_reset();
    c_refresh_busy = 1;
    ctrl_store(24'h000600, 48'h1234, ok, err);
    check(ok == 1'b1, "write-error: store queued");
    cmem_err = 1;
    c_refresh_busy = 0;
    ctrl_wait_writes(1, "write-error: drain attempted");
    check(c_write_error == 1'b1, "write-error: sticky error set");
    cmem_err = 0;

    // ------------------------------------------------------------------
    // 12. Integration: bus merge -> controller fetch/data ports.
    // ------------------------------------------------------------------
    int_reset();
    imem[15'h005] = 48'h1234_5678_9ABC;
    i_f_req = 1; i_f_addr = 24'h000005; i_f_write = 0;
    i_f_be = 6'h3F; i_f_size = 2'd1;
    w = -1;
    for (g = 0; (g < 50) && (w < 0); g = g + 1) begin
      @(posedge clk);
      if (i_f_ready) w = 0;
    end
    check(w == 0, "integration: fetch completes through bus");
    check(i_f_rdata == 48'h1234_5678_9ABC, "integration: fetch data");
    @(negedge clk);
    i_f_req = 0;
    @(negedge clk);

    i_d_req = 1; i_d_write = 1; i_d_addr = 24'h000010;
    i_d_wdata = 48'hCAFE_0000_1111; i_d_be = 6'h3F; i_d_size = 2'd0;
    w = -1;
    for (g = 0; (g < 50) && (w < 0); g = g + 1) begin
      @(posedge clk);
      if (i_d_ready) w = 0;
    end
    check(w == 0, "integration: posted store accepted");
    @(negedge clk);
    i_d_req = 0; i_d_write = 0;
    @(negedge clk);

    i_d_req = 1; i_d_write = 0; i_d_addr = 24'h000010;
    w = -1;
    for (g = 0; (g < 50) && (w < 0); g = g + 1) begin
      @(posedge clk);
      if (i_d_ready) w = 0;
    end
    check(w == 0, "integration: load completes");
    check(i_d_rdata == 48'hCAFE_0000_1111, "integration: load data");
    @(negedge clk);
    i_d_req = 0;
    @(negedge clk);

    // ------------------------------------------------------------------
    if (errors == 0)
      $display("TB_BESM6_BUS PASS checks=%0d", checks);
    else
      $display("TB_BESM6_BUS FAIL checks=%0d errors=%0d", checks, errors);
    $finish;
  end

endmodule

`endif  // TB_BESM6_BUS_SV
