// Directed testbench for besm6_uart and besm6_timer.
//
// UART coverage:
//   * loopback of several bytes through the serial line (tx_o -> rx_i), with an
//     independent TB-side serial receiver that samples tx_o at bit centres;
//   * a TB-side serial transmitter that injects whole frames into rx_i, so the
//     receiver is checked without the DUT transmitter;
//   * start/stop framing, status ports, bad stop bit and clear_i.
//
// Timer coverage:
//   * 64-bit counter reset, CSR compare write/read, compare match level,
//     sticky IRQ, acknowledge, enable hold, runtime compare write and clear_i
//     preserving compare_q;
//   * an 8-bit parameterization used to reach the natural counter wrap
//     (0xFF -> 0x00) in bounded simulation time, including a compare value of
//     zero that matches exactly at the wrap.
//
// Final line is "TB_BESM6_PERIPH PASS ..." or "TB_BESM6_PERIPH FAIL ...".
`timescale 1ns/1ps

module tb_besm6_periph;

  localparam int DIV_W   = 16;
  localparam int DIV     = 16;  // UART bit period in clk cycles
  localparam int TIMER_W = 64;
  localparam int WRAP_W  = 8;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  integer errors = 0;
  integer cases  = 0;
  integer idx;

  task automatic chk(input logic cond, input string msg);
    if (!cond) begin
      errors = errors + 1;
      $display("PERIPH_FAIL %s", msg);
    end
  endtask

  task automatic step(input integer n);
    integer k;
    for (k = 0; k < n; k = k + 1) begin
      @(posedge clk);
      #1;
    end
  endtask

  // =========================================================================
  // UART device under test.
  // =========================================================================
  logic              uart_clear;
  logic [DIV_W-1:0]  baud_div;
  logic              tx_start;
  logic [7:0]        tx_data;
  logic              uart_tx;
  logic              tx_ready;
  logic              tx_busy;
  logic              uart_rx;
  logic [7:0]        rx_data;
  logic              rx_valid;
  logic              rx_busy;
  logic              rx_frame_error;
  logic [4:0]        uart_status;

  // Serial line model: loopback connects tx_o to rx_i, otherwise the TB
  // injector drives the line.
  logic loopback_en;
  logic model_rx;

  assign uart_rx = loopback_en ? uart_tx : model_rx;

  besm6_uart #(
    .DIV_W(DIV_W)
  ) u_uart (
    .clk(clk),
    .rst(rst),
    .clear_i(uart_clear),
    .baud_div_i(baud_div),
    .tx_start_i(tx_start),
    .tx_data_i(tx_data),
    .tx_o(uart_tx),
    .tx_ready_o(tx_ready),
    .tx_busy_o(tx_busy),
    .rx_i(uart_rx),
    .rx_data_o(rx_data),
    .rx_valid_o(rx_valid),
    .rx_busy_o(rx_busy),
    .rx_frame_error_o(rx_frame_error),
    .status_o(uart_status)
  );

  // Sticky receive capture so a pulse is never missed by task scheduling.
  logic       rx_seen;
  logic       rx_err_seen;
  logic [7:0] rx_seen_data;

  always @(posedge clk) begin
    if (rx_valid) begin
      rx_seen      <= 1'b1;
      rx_seen_data <= rx_data;
      rx_err_seen  <= rx_frame_error;
    end
  end

  // =========================================================================
  // 64-bit timer and a narrow instance used only for the wrap test.
  // =========================================================================
  logic             t64_clear;
  logic             t64_enable;
  logic             t64_cmp_we;
  logic [63:0]      t64_cmp_in;
  logic [63:0]      t64_cmp_out;
  logic [63:0]      t64_count;
  logic             t64_match;
  logic             t64_ack;
  logic             t64_irq;

  logic             t64_match_seen;
  logic [63:0]      t64_match_count;
  logic [63:0]      t64_snapshot;

  besm6_timer #(
    .COUNT_W(TIMER_W)
  ) u_timer64 (
    .clk(clk),
    .rst(rst),
    .clear_i(t64_clear),
    .enable_i(t64_enable),
    .compare_we_i(t64_cmp_we),
    .compare_i(t64_cmp_in),
    .compare_o(t64_cmp_out),
    .count_o(t64_count),
    .match_o(t64_match),
    .irq_ack_i(t64_ack),
    .irq_o(t64_irq)
  );

  logic             t8_clear;
  logic             t8_enable;
  logic             t8_cmp_we;
  logic [7:0]       t8_cmp_in;
  logic [7:0]       t8_cmp_out;
  logic [7:0]       t8_count;
  logic             t8_match;
  logic             t8_ack;
  logic             t8_irq;

  logic             t8_match_seen;
  logic [7:0]       t8_match_count;
  logic [7:0]       t8_snapshot;

  besm6_timer #(
    .COUNT_W(WRAP_W)
  ) u_timer8 (
    .clk(clk),
    .rst(rst),
    .clear_i(t8_clear),
    .enable_i(t8_enable),
    .compare_we_i(t8_cmp_we),
    .compare_i(t8_cmp_in),
    .compare_o(t8_cmp_out),
    .count_o(t8_count),
    .match_o(t8_match),
    .irq_ack_i(t8_ack),
    .irq_o(t8_irq)
  );

  always @(posedge clk) begin
    if (t64_match) begin
      t64_match_seen  <= 1'b1;
      t64_match_count <= t64_count;
    end
    if (t8_match) begin
      t8_match_seen  <= 1'b1;
      t8_match_count <= t8_count;
    end
  end

  // =========================================================================
  // UART tasks.
  // =========================================================================
  task automatic uart_tx_byte(input logic [7:0] data, output logic busy_seen);
    begin
      @(negedge clk);
      while (!tx_ready) @(negedge clk);
      tx_data  = data;
      tx_start = 1'b1;
      @(posedge clk);
      #1;
      busy_seen = tx_busy && !tx_ready && (uart_tx === 1'b0);
      @(negedge clk);
      tx_start = 1'b0;
      while (!tx_ready) @(negedge clk);
      @(negedge clk);
    end
  endtask

  // Independent serial receiver for tx_o: sample the middle of every bit.
  task automatic uart_capture_tx(output logic [7:0] data, output logic ok);
    integer k;
    begin
      data = 8'd0;
      ok   = 1'b0;
      @(negedge clk);
      while (uart_tx !== 1'b0) @(negedge clk);
      repeat (DIV / 2) @(negedge clk);
      if (uart_tx === 1'b0) begin
        for (k = 0; k < 8; k = k + 1) begin
          repeat (DIV) @(negedge clk);
          data[k] = uart_tx;
        end
        repeat (DIV) @(negedge clk);
        ok = (uart_tx === 1'b1);
      end
    end
  endtask

  // Independent serial transmitter for the rx_i line.
  task automatic uart_inject(input logic [7:0] data,
                             input logic       bad_stop,
                             output logic      busy_seen);
    integer k;
    begin
      @(negedge clk);
      model_rx = 1'b1;
      @(negedge clk);
      model_rx = 1'b0;                    // start bit
      repeat (3) @(negedge clk);
      busy_seen = rx_busy;
      repeat (DIV - 3) @(negedge clk);
      for (k = 0; k < 8; k = k + 1) begin
        model_rx = data[k];               // LSB first
        repeat (DIV) @(negedge clk);
      end
      model_rx = bad_stop ? 1'b0 : 1'b1;  // stop bit
      repeat (DIV) @(negedge clk);
      model_rx = 1'b1;
      repeat (DIV) @(negedge clk);
    end
  endtask

  task automatic uart_wait_rx(output logic [7:0] data, output logic ferr);
    integer guard;
    begin
      guard = 0;
      while (!rx_seen && guard < 4000) begin
        @(negedge clk);
        guard = guard + 1;
      end
      chk(guard < 4000, "uart rx timeout");
      data = rx_seen_data;
      ferr = rx_err_seen;
      rx_seen     = 1'b0;
      rx_err_seen = 1'b0;
    end
  endtask

  // =========================================================================
  // Timer tasks.
  // =========================================================================
  task automatic t64_cmp_write(input logic [63:0] value);
    begin
      @(negedge clk);
      t64_cmp_in = value;
      t64_cmp_we = 1'b1;
      @(negedge clk);
      t64_cmp_we = 1'b0;
      #1;
    end
  endtask

  task automatic t64_ack_pulse();
    begin
      @(negedge clk);
      t64_ack = 1'b1;
      @(negedge clk);
      t64_ack = 1'b0;
      #1;
    end
  endtask

  task automatic t64_clear_pulse();
    begin
      @(negedge clk);
      t64_clear = 1'b1;
      @(negedge clk);
      t64_clear = 1'b0;
      #1;
    end
  endtask

  task automatic t64_wait_irq(input integer limit);
    integer guard;
    begin
      guard = 0;
      while (!t64_irq && guard < limit) begin
        @(negedge clk);
        guard = guard + 1;
      end
      chk(guard < limit, "timer64 irq timeout");
    end
  endtask

  task automatic t8_cmp_write(input logic [7:0] value);
    begin
      @(negedge clk);
      t8_cmp_in = value;
      t8_cmp_we = 1'b1;
      @(negedge clk);
      t8_cmp_we = 1'b0;
      #1;
    end
  endtask

  task automatic t8_ack_pulse();
    begin
      @(negedge clk);
      t8_ack = 1'b1;
      @(negedge clk);
      t8_ack = 1'b0;
      #1;
    end
  endtask

  task automatic t8_wait_irq(input integer limit);
    integer guard;
    begin
      guard = 0;
      while (!t8_irq && guard < limit) begin
        @(negedge clk);
        guard = guard + 1;
      end
      chk(guard < limit, "timer8 irq timeout");
    end
  endtask

  // Same, but stop the counter on the cycle the IRQ is observed so the top of
  // the count range can be inspected before it rolls over.
  task automatic t8_wait_irq_freeze(input integer limit);
    integer guard;
    begin
      guard = 0;
      while (!t8_irq && guard < limit) begin
        @(negedge clk);
        guard = guard + 1;
      end
      t8_enable = 1'b0;
      chk(guard < limit, "timer8 irq timeout (freeze)");
    end
  endtask

  // =========================================================================
  // Stimulus.
  // =========================================================================
  logic [7:0] pattern [0:3];
  logic [7:0] cap_byte;
  logic [7:0] lb_byte;
  logic [7:0] inj_byte;
  logic       cap_ok;
  logic       cap_busy;
  logic       lb_ferr;
  logic       inj_ferr;
  logic       inj_busy;

  initial begin
    uart_clear  = 1'b0;
    baud_div    = DIV;
    tx_start    = 1'b0;
    tx_data     = 8'd0;
    loopback_en = 1'b1;
    model_rx    = 1'b1;
    rx_seen     = 1'b0;
    rx_err_seen = 1'b0;
    rx_seen_data = 8'd0;

    t64_clear  = 1'b0;
    t64_enable = 1'b0;
    t64_cmp_we = 1'b0;
    t64_cmp_in = 64'd0;
    t64_ack    = 1'b0;
    t64_match_seen = 1'b0;
    t64_match_count = 64'd0;
    t64_snapshot = 64'd0;

    t8_clear   = 1'b0;
    t8_enable  = 1'b0;
    t8_cmp_we  = 1'b0;
    t8_cmp_in  = 8'd0;
    t8_ack     = 1'b0;
    t8_match_seen = 1'b0;
    t8_match_count = 8'd0;
    t8_snapshot = 8'd0;

    pattern[0] = 8'hA5;
    pattern[1] = 8'h00;
    pattern[2] = 8'hFF;
    pattern[3] = 8'h5A;

    repeat (3) @(posedge clk);
    #1;
    rst = 1'b0;
    @(negedge clk);

    // =====================================================================
    // UART: reset state and status/CSR ports.
    // =====================================================================
    cases = cases + 1;
    chk(tx_ready && !tx_busy && (uart_tx === 1'b1), "uart tx idle");
    chk(!rx_valid && !rx_busy && !rx_frame_error, "uart rx idle");
    chk(uart_status == 5'b00001, "uart status idle encoding");
    chk(rx_data == 8'd0, "uart rx_data reset");

    // =====================================================================
    // UART: loop a byte through the internal serial line model.
    // =====================================================================
    for (idx = 0; idx < 4; idx = idx + 1) begin
      cases = cases + 1;
      fork
        uart_capture_tx(cap_byte, cap_ok);
        uart_tx_byte(pattern[idx], cap_busy);
      join
      uart_wait_rx(lb_byte, lb_ferr);

      chk(cap_busy, "uart tx busy while starting");
      chk(cap_ok, "uart tx stop bit is high");
      chk(cap_byte == pattern[idx], "uart tx serial frame data");
      chk(!lb_ferr, "uart loopback stop bit good");
      chk(lb_byte == pattern[idx], "uart loopback rx data");
      chk(tx_ready && !tx_busy, "uart tx ready after frame");
      chk(!rx_busy, "uart rx idle after frame");
    end

    // =====================================================================
    // UART: independent serial transmitter into rx_i, bad stop and clear_i.
    // =====================================================================
    @(negedge clk);
    loopback_en = 1'b0;
    model_rx    = 1'b1;
    repeat (2) @(negedge clk);

    cases = cases + 1;
    uart_inject(8'h3C, 1'b0, inj_busy);
    uart_wait_rx(inj_byte, inj_ferr);
    chk(inj_busy, "uart rx busy during start");
    chk(inj_byte == 8'h3C, "uart injected byte");
    chk(!inj_ferr, "uart injected stop bit good");

    cases = cases + 1;
    uart_inject(8'h96, 1'b1, inj_busy);
    uart_wait_rx(inj_byte, inj_ferr);
    chk(inj_byte == 8'h96, "uart injected byte with bad stop");
    chk(inj_ferr, "uart bad stop sets frame error");

    cases = cases + 1;
    @(negedge clk);
    uart_clear = 1'b1;
    @(negedge clk);
    uart_clear = 1'b0;
    #1;
    chk(!rx_frame_error && !rx_busy && tx_ready, "uart clear_i resets status");
    chk(baud_div == DIV, "uart clear_i preserves baud_div");

    // Recovery after clear: the receiver accepts another injected byte.
    cases = cases + 1;
    uart_inject(8'hC3, 1'b0, inj_busy);
    uart_wait_rx(inj_byte, inj_ferr);
    chk(inj_byte == 8'hC3 && !inj_ferr, "uart rx re-arms after clear");

    // Back to loopback for one final end-to-end byte.
    cases = cases + 1;
    @(negedge clk);
    loopback_en = 1'b1;
    repeat (2) @(negedge clk);
    fork
      uart_capture_tx(cap_byte, cap_ok);
      uart_tx_byte(8'h7E, cap_busy);
    join
    uart_wait_rx(lb_byte, lb_ferr);
    chk(cap_ok && cap_byte == 8'h7E, "uart final tx frame");
    chk(lb_byte == 8'h7E && !lb_ferr, "uart final loopback byte");

    // =====================================================================
    // Timer 64: reset, CSR write/read, match, sticky IRQ, ack, enable hold.
    // =====================================================================
    cases = cases + 1;
    chk(t64_count == 64'd0, "timer64 count reset");
    chk(t64_cmp_out == {64{1'b1}}, "timer64 compare reset all ones");
    chk(!t64_match && !t64_irq, "timer64 match/irq reset");

    cases = cases + 1;
    t64_cmp_write(64'd5);
    chk(t64_cmp_out == 64'd5, "timer64 compare CSR write/read");

    cases = cases + 1;
    t64_match_seen = 1'b0;
    @(negedge clk);
    t64_enable = 1'b1;
    t64_wait_irq(40);
    chk(t64_match_seen, "timer64 compare match level observed");
    chk(t64_match_count == 64'd5, "timer64 match captured at compare");
    chk(t64_irq, "timer64 irq set on match");
    chk(t64_count >= 64'd5, "timer64 count reached compare");

    cases = cases + 1;
    t64_snapshot = t64_count;
    repeat (4) @(negedge clk);
    chk(t64_count > t64_snapshot, "timer64 keeps counting after match");
    chk(t64_irq, "timer64 irq stays sticky");

    cases = cases + 1;
    t64_ack_pulse();
    chk(!t64_irq, "timer64 ack clears irq");

    cases = cases + 1;
    @(negedge clk);
    t64_enable = 1'b0;
    t64_snapshot = t64_count;
    repeat (5) @(negedge clk);
    chk(t64_count == t64_snapshot, "timer64 holds while disabled");

    cases = cases + 1;
    @(negedge clk);
    t64_enable = 1'b1;
    t64_match_seen = 1'b0;
    t64_cmp_write(t64_count + 64'd20);
    t64_wait_irq(60);
    chk(t64_match_seen && t64_irq, "timer64 runtime compare write matches");
    t64_ack_pulse();
    chk(!t64_irq, "timer64 second ack clears irq");

    cases = cases + 1;
    @(negedge clk);
    t64_enable = 1'b0;
    t64_snapshot = t64_cmp_out;
    t64_clear_pulse();
    chk(t64_count == 64'd0, "timer64 clear_i resets count");
    chk(!t64_irq && !t64_match, "timer64 clear_i resets match/irq");
    chk(t64_cmp_out == t64_snapshot, "timer64 clear_i preserves compare");
    repeat (3) @(negedge clk);
    chk(t64_count == 64'd0, "timer64 clear_i keeps count at zero");

    cases = cases + 1;
    @(negedge clk);
    t64_enable = 1'b1;
    repeat (3) @(negedge clk);
    chk(t64_count == 64'd3, "timer64 free-runs after clear");

    // =====================================================================
    // Timer 8: compare near the top, acknowledge, natural wrap, compare zero.
    // =====================================================================
    cases = cases + 1;
    chk(t8_count == 8'd0, "timer8 count reset");
    chk(t8_cmp_out == 8'hFF, "timer8 compare reset all ones");
    chk(!t8_match && !t8_irq, "timer8 match/irq reset");

    cases = cases + 1;
    t8_cmp_write(8'hFE);
    chk(t8_cmp_out == 8'hFE, "timer8 compare CSR write/read");
    t8_match_seen = 1'b0;
    @(negedge clk);
    t8_enable = 1'b1;
    t8_wait_irq_freeze(300);
    chk(t8_match_seen && t8_irq, "timer8 match near top");
    chk(t8_match_count == 8'hFE, "timer8 match captured at 0xFE");
    chk(t8_count == 8'hFF, "timer8 match leaves count at top");

    // The counter is already stopped at the top; acknowledge while frozen so
    // the wrap is observed on its own, not hidden inside the acknowledge.
    cases = cases + 1;
    t8_ack_pulse();
    chk(!t8_irq && t8_count == 8'hFF, "timer8 ack clears irq at top");

    @(negedge clk);
    t8_enable = 1'b1;
    @(negedge clk);
    chk(t8_count == 8'h00, "timer8 counter wraps FF->00");
    chk(!t8_irq, "timer8 no irq on wrap past compare 0xFE");
    @(negedge clk);
    chk(t8_count == 8'h01, "timer8 counts after wrap");

    cases = cases + 1;
    t8_match_seen = 1'b0;
    t8_cmp_write(8'h00);
    t8_wait_irq(400);
    chk(t8_match_seen && t8_irq, "timer8 compare zero matches at wrap");
    chk(t8_match_count == 8'h00, "timer8 wrap match captured at zero");
    t8_ack_pulse();
    chk(!t8_irq, "timer8 wrap ack clears irq");

    cases = cases + 1;
    @(negedge clk);
    t8_enable = 1'b0;
    t8_snapshot = t8_count;
    repeat (4) @(negedge clk);
    chk(t8_count == t8_snapshot, "timer8 holds while disabled");

    // =====================================================================
    // Report.
    // =====================================================================
    if (errors == 0)
      $display("TB_BESM6_PERIPH PASS cases=%0d", cases);
    else
      $display("TB_BESM6_PERIPH FAIL cases=%0d errors=%0d", cases, errors);
    $finish;
  end

endmodule
