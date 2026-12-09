// besm6_timer_tb -- directed timer / slow-clock contract for OS Dubna.
//
// The L1 harness drives timer_tick_i from the retired-instruction count
// (SIMH fast_clk: one tick per CLK_DELAY=4000 guest instructions).  This TB
// checks the synthesizable device side of that contract with TIMER_DIV=0:
//
//   * one tick sets GRP bit 39 (GRP_TIMER);
//   * the slow clock (GRP bit 9) is raised on every fourth tick;
//   * 002 037 clears both, and the divider phase keeps counting;
//   * an unmasked GRP bit 39 raises irq (the native 0501 source).
`timescale 1ns/1ps

module besm6_timer_tb;

  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        cmd_valid;
  logic [5:0]  cmd_opcode;
  logic [14:0] aex;
  logic [47:0] acc_in;
  logic        supervisor;
  logic        enable;
  logic        ext32_en;
  logic [47:0] acc_out;
  logic        acc_we;
  logic [47:0] grp;
  logic [23:0] prp;
  logic        irq;
  logic        busy;
  logic        done;
  logic        priv_fault, illegal, stub;
  logic        rp_we, rz_we;
  logic [2:0]  rp_index;
  logic [47:0] rp_data;
  logic [1:0]  rz_index;
  logic [7:0]  rz_data;
  logic        ruu_bro, ruu_pkp, ruu_pkl;
  logic [47:0] panel1_i, panel2_i, panel3_i, panel4_i;
  logic [47:0] panel5_i, panel6_i, panel7_i;
  logic [47:0] panel1_o, panel2_o, panel3_o, panel4_o;
  logic [47:0] panel5_o, panel6_o, panel7_o;
  logic        panel_req_i;
  logic        timer_tick_i;
  logic        mem_req, mem_we;
  logic [16:0] mem_addr;
  logic [47:0] mem_wdata, mem_rdata;
  logic        mem_ready;
  logic        media_req, media_we;
  logic [1:0]  media_ctrl;
  logic [11:0] media_zone;
  logic [10:0] media_word;
  logic [47:0] media_wdata, media_rdata;
  logic        media_ready;
  logic [3:0]  media_present_i;
  logic [7:0]  consul_rx_data_i;
  logic [1:0]  consul_rx_valid_i;
  logic [7:0]  consul_tx_data_o;
  logic [1:0]  consul_tx_unit_o;
  logic        consul_tx_we_o;
  logic [3:0]  prn_ctrl_o;
  logic        prn_unit_o, prn_ctrl_we_o;
  logic [15:0] prn_hammer_o;
  logic [2:0]  prn_hammer_pos_o;
  logic        prn_hammer_unit_o, prn_hammer_we_o;
  logic [15:0] mux_tx_o;
  logic        mux_tx_we_o;
  logic [15:0] mux_rx_i;
  logic        mux_rx_valid_i;
  logic [23:0] tty_out_o;
  logic        tty_out_we_o;
  logic [23:0] tty_in_i;
  logic [23:0] ready_o, ready2_o, oshm_o, tableau_o;

  integer errors = 0;
  integer n;

  assign mem_ready   = mem_req;
  assign mem_rdata   = 48'd0;
  assign media_ready = media_req;
  assign media_rdata = 48'd0;

  always #5 clk = ~clk;

  besm6_native_io #(
    .EXT32_ENABLE    (1'b1),
    .PRINTER_PRESENT (1'b0),
    .CONSUL_PRESENT  (1'b0),
    .MUX_PRESENT     (1'b0),
    .TIMER_RATE_HZ   (300),
    .TIMER_DIV       (0)          // external retired-instruction tick
  ) dut (
    .clk, .rst,
    .cmd_valid, .cmd_opcode, .aex, .acc_in, .supervisor, .enable, .ext32_en,
    .acc_out, .acc_we, .grp, .prp, .irq, .busy, .done,
    .priv_fault, .illegal, .stub,
    .rp_we, .rp_index, .rp_data, .rz_we, .rz_index, .rz_data,
    .ruu_bro, .ruu_pkp, .ruu_pkl,
    .panel1_i, .panel2_i, .panel3_i, .panel4_i,
    .panel5_i, .panel6_i, .panel7_i,
    .panel1_o, .panel2_o, .panel3_o, .panel4_o,
    .panel5_o, .panel6_o, .panel7_o,
    .panel_req_i, .timer_tick_i,
    .mem_req, .mem_we, .mem_addr, .mem_wdata, .mem_rdata, .mem_ready,
    .media_req, .media_we, .media_ctrl, .media_zone, .media_word,
    .media_wdata, .media_rdata, .media_ready, .media_present_i,
    .consul_rx_data_i, .consul_rx_valid_i,
    .consul_tx_data_o, .consul_tx_unit_o, .consul_tx_we_o,
    .prn_ctrl_o, .prn_unit_o, .prn_ctrl_we_o,
    .prn_hammer_o, .prn_hammer_pos_o, .prn_hammer_unit_o, .prn_hammer_we_o,
    .mux_tx_o, .mux_tx_we_o, .mux_rx_i, .mux_rx_valid_i,
    .tty_out_o, .tty_out_we_o, .tty_in_i,
    .ready_o, .ready2_o, .oshm_o, .tableau_o
  );

  task automatic check(input logic cond, input string label);
    begin
      if (!cond) begin
        errors = errors + 1;
        $display("FAIL %s (time %0t)", label, $time);
      end
    end
  endtask

  task automatic cmd(input logic [5:0] op, input logic [14:0] a,
                     input logic [47:0] d);
    begin
      @(negedge clk);
      cmd_opcode = op;
      aex        = a;
      acc_in     = d;
      supervisor = 1'b1;
      enable     = 1'b1;
      cmd_valid  = 1'b1;
      @(posedge clk);
      #1;
      cmd_valid  = 1'b0;
      @(negedge clk);
    end
  endtask

  // One external interval-timer tick on the next posedge.
  task automatic tick();
    begin
      @(negedge clk);
      timer_tick_i = 1'b1;
      @(posedge clk);
      #1;
      timer_tick_i = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic grp_clear();
    begin
      cmd(6'o02, 15'o037, 48'd0);
      #1;
      check(grp == 48'd0, "002 037 clears the whole GRP");
    end
  endtask

  initial begin
    cmd_valid = 1'b0;
    cmd_opcode = 6'd0;
    aex = 15'd0;
    acc_in = 48'd0;
    supervisor = 1'b1;
    enable = 1'b1;
    ext32_en = 1'b1;
    panel1_i = 48'd0; panel2_i = 48'd0; panel3_i = 48'd0; panel4_i = 48'd0;
    panel5_i = 48'd0; panel6_i = 48'd0; panel7_i = 48'd0;
    panel_req_i = 1'b0;
    timer_tick_i = 1'b0;
    media_present_i = 4'd0;
    consul_rx_data_i = 8'd0;
    consul_rx_valid_i = 2'd0;
    mux_rx_i = 16'd0;
    mux_rx_valid_i = 1'b0;
    tty_in_i = 24'd0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    repeat (2) @(posedge clk);

    // Tick 1: GRP_TIMER only.
    tick();
    check(grp[39], "tick 1 sets GRP_TIMER (bit 39)");
    check(!grp[9], "tick 1 does not set the slow clock");
    grp_clear();

    // Tick 2.
    tick();
    check(grp[39], "tick 2 sets GRP_TIMER");
    check(!grp[9], "tick 2 does not set the slow clock");
    grp_clear();

    // Tick 3.
    tick();
    check(grp[39], "tick 3 sets GRP_TIMER");
    check(!grp[9], "tick 3 does not set the slow clock");
    grp_clear();

    // Tick 4: slow clock is SIMH's (counter & 3) == 0.
    tick();
    check(grp[39], "tick 4 sets GRP_TIMER");
    check(grp[9], "tick 4 sets GRP_SLOW_CLK (bit 9)");
    grp_clear();

    // Tick 8: the divider phase is not reset by 002 037.
    for (n = 5; n < 8; n = n + 1) begin
      tick();
      check(grp[39], "intermediate tick sets GRP_TIMER");
      check(!grp[9], "intermediate tick has no slow clock");
      grp_clear();
    end
    tick();
    check(grp[9], "tick 8 sets GRP_SLOW_CLK after a GRP clear");

    // Unmasked timer -> native external interrupt.
    cmd(6'o02, 15'o036, 48'h1 << 39);
    #1;
    check(irq, "unmasked GRP_TIMER raises irq");
    cmd(6'o02, 15'o036, 48'd0);
    cmd(6'o02, 15'o037, 48'd0);
    #1;
    check(!irq, "MGRP/GRP clear drops the timer irq");

    if (errors == 0)
      $display("TB_BESM6_TIMER PASS");
    else
      $display("TB_BESM6_TIMER FAIL errors=%0d", errors);
    $finish;
  end

endmodule
