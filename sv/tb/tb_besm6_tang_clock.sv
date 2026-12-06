// tb_besm6_tang_clock -- directed divider/UART test for the 50 MHz wrapper.
//
// Checks, for every supported stub SoC profile:
//   * clk_pix is always 50/2 = 25 MHz (40 ns period);
//   * clk_soc is 50/SOC_CLK_DIV (SOC_CLK_DIV * 20 ns period; /3 = 60 ns);
//   * the UART start-bit width equals the round-to-nearest divider for that
//     SoC clock (rounded SOC_CLK_HZ / 115200), i.e. the baud divider follows
//     the clock and matches besm6_tang138k_top / besm6_uart_key.
//
// The optional 20 MHz PLL profile is checked with a direct 20 MHz test clock
// because the integer stub cannot generate 20 MHz.
//
// Timescale 1 ns.  The 50 MHz board clock therefore has a 20 ns period.
`timescale 1ns/1ps
`ifndef TB_BESM6_TANG_CLOCK_SV
`define TB_BESM6_TANG_CLOCK_SV

module tb_besm6_tang_clock;
  logic clk50 = 1'b0;
  always #10 clk50 = ~clk50;   // 50 MHz
  // Direct 20 MHz clock for the optional PLL profile divider check.  The stub
  // cannot generate 20 MHz; this validates the UART divisor that the PLL
  // profile uses (20 000 000 / 115200 = 173).
  logic clk20 = 1'b0;
  always #25 clk20 = ~clk20;   // 20 MHz

  logic rst = 1'b1;

  // Clock wrapper outputs.
  logic soc2, soc3, soc4, soc5, soc6;
  logic pix2, pix3, pix4, pix5, pix6;
  logic p5_2, p5_3, p5_4, p5_5, p5_6;
  logic lk2, lk3, lk4, lk5, lk6;
  logic st2, st3, st4, st5, st6;

  besm6_tang_clock #(.SOC_CLK_DIV(2)) u_clk2 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc2), .clk_pix_o(pix2),
    .clk_pix_5x_o(p5_2), .pll_locked_o(lk2), .clock_stub_o(st2));

  besm6_tang_clock #(.SOC_CLK_DIV(3)) u_clk3 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc3), .clk_pix_o(pix3),
    .clk_pix_5x_o(p5_3), .pll_locked_o(lk3), .clock_stub_o(st3));

  besm6_tang_clock #(.SOC_CLK_DIV(4)) u_clk4 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc4), .clk_pix_o(pix4),
    .clk_pix_5x_o(p5_4), .pll_locked_o(lk4), .clock_stub_o(st4));

  besm6_tang_clock #(.SOC_CLK_DIV(5)) u_clk5 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc5), .clk_pix_o(pix5),
    .clk_pix_5x_o(p5_5), .pll_locked_o(lk5), .clock_stub_o(st5));

  besm6_tang_clock #(.SOC_CLK_DIV(6)) u_clk6 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc6), .clk_pix_o(pix6),
    .clk_pix_5x_o(p5_6), .pll_locked_o(lk6), .clock_stub_o(st6));

  // -----------------------------------------------------------------------
  // Period measurement in ns.
  // -----------------------------------------------------------------------
  time t_soc2, t_soc3, t_soc4, t_soc5, t_soc6;
  time p_soc2, p_soc3, p_soc4, p_soc5, p_soc6;
  time t_pix2, t_pix3, t_pix4, t_pix5, t_pix6;
  time p_pix2, p_pix3, p_pix4, p_pix5, p_pix6;

  always @(posedge soc2) begin
    if (t_soc2 != 0) p_soc2 = $time - t_soc2;
    t_soc2 = $time;
  end
  always @(posedge soc3) begin
    if (t_soc3 != 0) p_soc3 = $time - t_soc3;
    t_soc3 = $time;
  end
  always @(posedge soc4) begin
    if (t_soc4 != 0) p_soc4 = $time - t_soc4;
    t_soc4 = $time;
  end
  always @(posedge soc5) begin
    if (t_soc5 != 0) p_soc5 = $time - t_soc5;
    t_soc5 = $time;
  end
  always @(posedge soc6) begin
    if (t_soc6 != 0) p_soc6 = $time - t_soc6;
    t_soc6 = $time;
  end

  always @(posedge pix2) begin
    if (t_pix2 != 0) p_pix2 = $time - t_pix2;
    t_pix2 = $time;
  end
  always @(posedge pix3) begin
    if (t_pix3 != 0) p_pix3 = $time - t_pix3;
    t_pix3 = $time;
  end
  always @(posedge pix4) begin
    if (t_pix4 != 0) p_pix4 = $time - t_pix4;
    t_pix4 = $time;
  end
  always @(posedge pix5) begin
    if (t_pix5 != 0) p_pix5 = $time - t_pix5;
    t_pix5 = $time;
  end
  always @(posedge pix6) begin
    if (t_pix6 != 0) p_pix6 = $time - t_pix6;
    t_pix6 = $time;
  end

  // -----------------------------------------------------------------------
  // UARTs clocked by each SoC clock.  The baud divider is round-to-nearest,
  // matching besm6_tang138k_top / besm6_uart_key / besm6_sd_loader_top.
  // -----------------------------------------------------------------------
  localparam int BAUD = 115200;
  localparam int SOC_HZ2 = 50_000_000 / 2;
  localparam int SOC_HZ3 = 50_000_000 / 3;
  localparam int SOC_HZ4 = 50_000_000 / 4;
  localparam int SOC_HZ5 = 50_000_000 / 5;
  localparam int SOC_HZ6 = 50_000_000 / 6;
  localparam int SOC_HZ20 = 20_000_000;
  localparam int DIV2 = (SOC_HZ2 + BAUD / 2) / BAUD;   // 217
  localparam int DIV3 = (SOC_HZ3 + BAUD / 2) / BAUD;   // 145
  localparam int DIV4 = (SOC_HZ4 + BAUD / 2) / BAUD;   // 109
  localparam int DIV5 = (SOC_HZ5 + BAUD / 2) / BAUD;   // 87
  localparam int DIV6 = (SOC_HZ6 + BAUD / 2) / BAUD;   // 72
  localparam int DIV20 = (SOC_HZ20 + BAUD / 2) / BAUD; // 174 (20 MHz PLL)

  logic u2_start, u3_start, u4_start, u5_start, u6_start;
  logic u20_start;
  logic u2_tx, u3_tx, u4_tx, u5_tx, u6_tx, u20_tx;

  besm6_uart #(.DIV_W(16)) u_uart2 (
    .clk(soc2), .rst(rst), .clear_i(1'b0), .baud_div_i(16'(DIV2)),
    .tx_start_i(u2_start), .tx_data_i(8'hFF), .tx_o(u2_tx),
    .tx_ready_o(), .tx_busy_o(), .rx_i(1'b1), .rx_data_o(), .rx_valid_o(),
    .rx_busy_o(), .rx_frame_error_o(), .status_o());

  besm6_uart #(.DIV_W(16)) u_uart3 (
    .clk(soc3), .rst(rst), .clear_i(1'b0), .baud_div_i(16'(DIV3)),
    .tx_start_i(u3_start), .tx_data_i(8'hFF), .tx_o(u3_tx),
    .tx_ready_o(), .tx_busy_o(), .rx_i(1'b1), .rx_data_o(), .rx_valid_o(),
    .rx_busy_o(), .rx_frame_error_o(), .status_o());

  besm6_uart #(.DIV_W(16)) u_uart4 (
    .clk(soc4), .rst(rst), .clear_i(1'b0), .baud_div_i(16'(DIV4)),
    .tx_start_i(u4_start), .tx_data_i(8'hFF), .tx_o(u4_tx),
    .tx_ready_o(), .tx_busy_o(), .rx_i(1'b1), .rx_data_o(), .rx_valid_o(),
    .rx_busy_o(), .rx_frame_error_o(), .status_o());

  besm6_uart #(.DIV_W(16)) u_uart5 (
    .clk(soc5), .rst(rst), .clear_i(1'b0), .baud_div_i(16'(DIV5)),
    .tx_start_i(u5_start), .tx_data_i(8'hFF), .tx_o(u5_tx),
    .tx_ready_o(), .tx_busy_o(), .rx_i(1'b1), .rx_data_o(), .rx_valid_o(),
    .rx_busy_o(), .rx_frame_error_o(), .status_o());

  besm6_uart #(.DIV_W(16)) u_uart6 (
    .clk(soc6), .rst(rst), .clear_i(1'b0), .baud_div_i(16'(DIV6)),
    .tx_start_i(u6_start), .tx_data_i(8'hFF), .tx_o(u6_tx),
    .tx_ready_o(), .tx_busy_o(), .rx_i(1'b1), .rx_data_o(), .rx_valid_o(),
    .rx_busy_o(), .rx_frame_error_o(), .status_o());

  // Optional 20 MHz PLL profile divisor (direct 20 MHz TB clock).
  besm6_uart #(.DIV_W(16)) u_uart20 (
    .clk(clk20), .rst(rst), .clear_i(1'b0), .baud_div_i(16'(DIV20)),
    .tx_start_i(u20_start), .tx_data_i(8'hFF), .tx_o(u20_tx),
    .tx_ready_o(), .tx_busy_o(), .rx_i(1'b1), .rx_data_o(), .rx_valid_o(),
    .rx_busy_o(), .rx_frame_error_o(), .status_o());

  // 0xFF data keeps tx high after the start bit, so the low pulse is exactly
  // one bit period.
  time f2, f3, f4, f5, f6, f20;
  time w2, w3, w4, w5, w6, w20;
  logic meas_en = 1'b0;
  always @(negedge u2_tx) if (meas_en) f2 = $time;
  always @(posedge u2_tx) if (meas_en && f2 != 0) w2 = $time - f2;
  always @(negedge u3_tx) if (meas_en) f3 = $time;
  always @(posedge u3_tx) if (meas_en && f3 != 0) w3 = $time - f3;
  always @(negedge u4_tx) if (meas_en) f4 = $time;
  always @(posedge u4_tx) if (meas_en && f4 != 0) w4 = $time - f4;
  always @(negedge u5_tx) if (meas_en) f5 = $time;
  always @(posedge u5_tx) if (meas_en && f5 != 0) w5 = $time - f5;
  always @(negedge u6_tx) if (meas_en) f6 = $time;
  always @(posedge u6_tx) if (meas_en && f6 != 0) w6 = $time - f6;
  always @(negedge u20_tx) if (meas_en) f20 = $time;
  always @(posedge u20_tx) if (meas_en && f20 != 0) w20 = $time - f20;

  // -----------------------------------------------------------------------
  // Stimulus / checks.
  // -----------------------------------------------------------------------
  integer errors = 0;

  task automatic check_time(input string name, input time got, input time exp);
    begin
      if (got != exp) begin
        errors = errors + 1;
        $display("CLK_FAIL %s got=%0t want=%0t", name, got, exp);
      end else begin
        $display("CLK_OK %s = %0t", name, got);
      end
    end
  endtask

  initial begin
    t_soc2 = 0; t_soc3 = 0; t_soc4 = 0; t_soc5 = 0; t_soc6 = 0;
    t_pix2 = 0; t_pix3 = 0; t_pix4 = 0; t_pix5 = 0; t_pix6 = 0;
    p_soc2 = 0; p_soc3 = 0; p_soc4 = 0; p_soc5 = 0; p_soc6 = 0;
    p_pix2 = 0; p_pix3 = 0; p_pix4 = 0; p_pix5 = 0; p_pix6 = 0;
    u2_start = 1'b0; u3_start = 1'b0; u4_start = 1'b0;
    u5_start = 1'b0; u6_start = 1'b0;
    u20_start = 1'b0;
    f2 = 0; f3 = 0; f4 = 0; f5 = 0; f6 = 0; f20 = 0;
    w2 = 0; w3 = 0; w4 = 0; w5 = 0; w6 = 0; w20 = 0;

    repeat (10) @(posedge clk50);
    rst = 1'b0;

    // Let the dividers settle, then start all six UART frames.
    repeat (40) @(posedge clk50);
    meas_en = 1'b1;
    @(negedge soc2); u2_start = 1'b1;
    @(negedge soc3); u3_start = 1'b1;
    @(negedge soc4); u4_start = 1'b1;
    @(negedge soc5); u5_start = 1'b1;
    @(negedge soc6); u6_start = 1'b1;
    @(negedge soc2); u2_start = 1'b0;
    @(negedge soc3); u3_start = 1'b0;
    @(negedge soc4); u4_start = 1'b0;
    @(negedge soc5); u5_start = 1'b0;
    @(negedge soc6); u6_start = 1'b0;
    // Optional 20 MHz PLL profile UART divisor on a direct 20 MHz TB clock.
    @(negedge clk20); u20_start = 1'b1;
    @(negedge clk20); u20_start = 1'b0;

    // Wait for all six frames (10 bits each).  The 8.33 MHz frame dominates
    // this budget at ~86 us; /3 is ~87 us.
    #(DIV6 * 6 * 20 * 12 + 2000);

    check_time("clk_pix_div2", p_pix2, 40);
    check_time("clk_pix_div3", p_pix3, 40);
    check_time("clk_pix_div4", p_pix4, 40);
    check_time("clk_pix_div5", p_pix5, 40);
    check_time("clk_pix_div6", p_pix6, 40);

    check_time("clk_soc_div2", p_soc2, 2 * 20);
    check_time("clk_soc_div3", p_soc3, 3 * 20);
    check_time("clk_soc_div4", p_soc4, 4 * 20);
    check_time("clk_soc_div5", p_soc5, 5 * 20);
    check_time("clk_soc_div6", p_soc6, 6 * 20);

    check_time("uart_div2_bit", w2, DIV2 * 2 * 20);
    check_time("uart_div3_bit", w3, DIV3 * 3 * 20);
    check_time("uart_div4_bit", w4, DIV4 * 4 * 20);
    check_time("uart_div5_bit", w5, DIV5 * 5 * 20);
    check_time("uart_div6_bit", w6, DIV6 * 6 * 20);
    check_time("uart_div20_bit", w20, DIV20 * 50);

    if (lk2 !== 1'b1 || lk3 !== 1'b1 || lk4 !== 1'b1 ||
        lk5 !== 1'b1 || lk6 !== 1'b1) begin
      errors = errors + 1;
      $display("CLK_FAIL pll_locked stub outputs not high");
    end
    if (st2 !== 1'b1 || st3 !== 1'b1 || st4 !== 1'b1 ||
        st5 !== 1'b1 || st6 !== 1'b1) begin
      errors = errors + 1;
      $display("CLK_FAIL clock_stub outputs not high");
    end
    if (p5_2 !== 1'b0 || p5_3 !== 1'b0 || p5_4 !== 1'b0 ||
        p5_5 !== 1'b0 || p5_6 !== 1'b0) begin
      errors = errors + 1;
      $display("CLK_FAIL clk_pix_5x must be low in the stub");
    end

    $display("CLK_TABLE div2=%0dHz div3=%0dHz div4=%0dHz div5=%0dHz div6=%0dHz",
             SOC_HZ2, SOC_HZ3, SOC_HZ4, SOC_HZ5, SOC_HZ6);
    $display("UART_DIV div2=%0d div3=%0d div4=%0d div5=%0d div6=%0d",
             DIV2, DIV3, DIV4, DIV5, DIV6);
    $display("UART_DIV20 div20=%0d (optional 20 MHz PLL profile)", DIV20);

    if (errors == 0)
      $display("TB_BESM6_TANG_CLOCK PASS");
    else
      $display("TB_BESM6_TANG_CLOCK FAIL errors=%0d", errors);
    $finish;
  end

endmodule

`endif  // TB_BESM6_TANG_CLOCK_SV
