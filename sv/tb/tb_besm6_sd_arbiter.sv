// tb_besm6_sd_arbiter -- directed request/grant and safe-idle checks.
//
// Two synthetic clients drive fake CS/SCLK/MOSI pins.  The bench verifies:
//   * exactly one grant and one active CS at a time;
//   * client 0 priority, but never a preemption of a busy client;
//   * guarded idle cycles between owners;
//   * the selected client owns CS/SCLK/MOSI;
//   * MISO is broadcast;
//   * no requests leaves the pins in the safe idle state.
`ifndef TB_BESM6_SD_ARBITER_SV
`define TB_BESM6_SD_ARBITER_SV

module tb_besm6_sd_arbiter;
  localparam int IDLE_CYCLES = 2;

  logic clk = 1'b0;
  logic rst = 1'b1;

  logic c0_req, c0_busy, c0_cs_n, c0_sclk, c0_mosi, c0_grant;
  logic c1_req, c1_busy, c1_cs_n, c1_sclk, c1_mosi, c1_grant;

  logic sd_sclk, sd_mosi, sd_cs_n, sd_miso_i, sd_miso_o;
  logic [1:0] owner;
  logic owner_change;

  integer errors = 0;
  integer cycles = 0;
  integer idle_run;

  always #5 clk = ~clk;
  always @(posedge clk) if (!rst) cycles = cycles + 1;

  besm6_sd_arbiter #(
    .IDLE_CYCLES(IDLE_CYCLES)
  ) dut (
    .clk(clk), .rst(rst),
    .c0_req_i(c0_req), .c0_busy_i(c0_busy), .c0_cs_n_i(c0_cs_n),
    .c0_sclk_i(c0_sclk), .c0_mosi_i(c0_mosi), .c0_grant_o(c0_grant),
    .c1_req_i(c1_req), .c1_busy_i(c1_busy), .c1_cs_n_i(c1_cs_n),
    .c1_sclk_i(c1_sclk), .c1_mosi_i(c1_mosi), .c1_grant_o(c1_grant),
    .sd_sclk_o(sd_sclk), .sd_mosi_o(sd_mosi), .sd_cs_n_o(sd_cs_n),
    .sd_miso_i(sd_miso_i), .sd_miso_o(sd_miso_o),
    .owner_o(owner), .owner_change_o(owner_change)
  );

  task automatic fail(input [8*64-1:0] label);
    begin
      errors = errors + 1;
      $display("ARB_ERROR %0s cycles=%0d owner=%0d c0g=%b c1g=%b cs=%b",
               label, cycles, owner, c0_grant, c1_grant, sd_cs_n);
    end
  endtask

  // Runs every cycle (falling edge, after TB drives settle): core invariants.
  always @(negedge clk) begin
    if (!rst) begin
      if (c0_grant && c1_grant) fail("both grants high");
      if ((sd_cs_n == 1'b0) && (owner == 2'd0)) fail("CS low with no owner");
      if (c0_grant && (sd_cs_n !== c0_cs_n)) fail("CS not from client 0");
      if (c1_grant && (sd_cs_n !== c1_cs_n)) fail("CS not from client 1");
    end
  end

  initial begin
    c0_req = 0; c0_busy = 0; c0_cs_n = 1; c0_sclk = 0; c0_mosi = 0;
    c1_req = 0; c1_busy = 0; c1_cs_n = 1; c1_sclk = 0; c1_mosi = 0;
    sd_miso_i = 1;

    repeat (3) @(posedge clk);
    rst = 1'b0;

    // ---------------------------------------------------------------
    // 1. Both idle: safe idle pins.
    // ---------------------------------------------------------------
    repeat (4) @(posedge clk);
    if (owner !== 2'd0) fail("owner not idle at reset");
    if (sd_cs_n !== 1'b1 || sd_sclk !== 1'b0 || sd_mosi !== 1'b1)
      fail("bad safe idle pins");

    // ---------------------------------------------------------------
    // 2. Client 1 requests and owns the pins.
    // ---------------------------------------------------------------
    c1_req = 1'b1;
    wait (c1_grant);
    c1_cs_n = 1'b0;
    c1_sclk = 1'b1;
    c1_mosi = 1'b0;
    @(posedge clk);
    if (!c1_grant || c0_grant) fail("client 1 not granted");
    if (sd_cs_n !== 1'b0 || sd_sclk !== 1'b1 || sd_mosi !== 1'b0)
      fail("pins not from client 1");
    c1_busy = 1'b1;

    // ---------------------------------------------------------------
    // 3. Client 0 has priority but must wait for client 1 to go idle,
    //    and the switch inserts the guarded idle window.
    // ---------------------------------------------------------------
    c0_req = 1'b1;
    repeat (6) begin
      @(posedge clk);
      if (c0_grant) fail("preempted busy client 1");
    end

    idle_run = 0;
    c1_busy = 1'b0;
    c1_cs_n = 1'b1;
    while (!c0_grant) begin
      @(posedge clk);
      if (owner == 2'd0) idle_run = idle_run + 1;
    end
    if (idle_run < IDLE_CYCLES)
      fail("switch to client 0 without idle window");

    c0_cs_n = 1'b0;
    c0_sclk = 1'b0;
    c0_mosi = 1'b1;
    @(posedge clk);
    if (!c0_grant || c1_grant) fail("client 0 not granted");
    if (sd_cs_n !== 1'b0 || sd_sclk !== 1'b0 || sd_mosi !== 1'b1)
      fail("pins not from client 0");
    c0_busy = 1'b1;

    // ---------------------------------------------------------------
    // 4. Client 1 requests while client 0 is busy: no preemption.
    // ---------------------------------------------------------------
    c0_req = 1'b0;
    c1_req = 1'b1;
    repeat (6) begin
      @(posedge clk);
      if (c1_grant) fail("preempted busy client 0");
    end
    c0_busy = 1'b0;
    c0_cs_n = 1'b1;

    // Measure the guarded idle window on this handover.
    idle_run = 0;
    while (!c1_grant) begin
      @(posedge clk);
      if (owner == 2'd0) idle_run = idle_run + 1;
    end
    if (idle_run < IDLE_CYCLES)
      fail("switch to client 1 without idle window");

    // ---------------------------------------------------------------
    // 5. MISO broadcast.
    // ---------------------------------------------------------------
    sd_miso_i = 1'b1;
    #1;
    if (sd_miso_o !== 1'b1) fail("MISO not broadcast high");
    sd_miso_i = 1'b0;
    #1;
    if (sd_miso_o !== 1'b0) fail("MISO not broadcast low");
    sd_miso_i = 1'b1;

    // No requests -> safe idle and no grant.
    c0_req = 0; c1_req = 0;
    c1_busy = 0; c1_cs_n = 1;
    wait (owner == 2'd0);
    @(posedge clk);
    if (c0_grant || c1_grant) fail("grant without request");
    if (sd_cs_n !== 1'b1 || sd_sclk !== 1'b0 || sd_mosi !== 1'b1)
      fail("bad idle pins after traffic");

    if (errors == 0)
      $display("TB_BESM6_SD_ARBITER PASS cycles=%0d", cycles);
    else
      $display("TB_BESM6_SD_ARBITER FAIL errors=%0d cycles=%0d", errors, cycles);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SD_ARBITER_SV
