// Directed testbench for besm6_periph_bridge.
//
// Coverage:
//   * system-bus single-outstanding handshake and one-cycle ready pulse;
//   * supervisor CSR read/write (privilege/profile and the 80-bit service
//     bitmap), including byte and half writes/reads;
//   * narrow-CSR byte-lane contract: lane-only writes to UART baud, SUP_SVC_HI
//     and MMU entry, plus explicit rejection of high lanes / out-of-field data;
//   * fault-log index/data/status access and unmapped-address logging;
//   * IRQ mask/pending/vector/ack, including a masked pending source;
//   * MMU index/entry/control/ROM-window CSRs;
//   * timer compare/control/status/counter;
//   * UART baud/TX/RX/status/control;
//   * debug ID/control/status/last-address/last-select;
//   * explicit unmapped and bad-width errors;
//   * one request/done transaction on each peripheral port
//     (math, print, media, UART, timer) with periph_sel_o checked.
//
// Final line is "TB_BESM6_PERIPH_BRIDGE PASS ..." or "... FAIL ...".
`timescale 1ns/1ps

module tb_besm6_periph_bridge;

  localparam logic [23:0] SUP    = 24'hFF0000;
  localparam logic [23:0] IRQ    = 24'hFF0100;
  localparam logic [23:0] MMU    = 24'hFF0200;
  localparam logic [23:0] TIM    = 24'hFF0300;
  localparam logic [23:0] UART   = 24'hFF0400;
  localparam logic [23:0] DBG    = 24'hFF0500;
  localparam logic [23:0] MATH   = 24'hFF0800;
  localparam logic [23:0] PRINT  = 24'hFF0900;
  localparam logic [23:0] MEDIA  = 24'hFF0A00;
  localparam logic [23:0] UPORT  = 24'hFF0B00;
  localparam logic [23:0] TPORT  = 24'hFF0C00;

  localparam logic [3:0] SEL_NONE  = 4'd0;
  localparam logic [3:0] SEL_MATH  = 4'd7;
  localparam logic [3:0] SEL_PRINT = 4'd8;
  localparam logic [3:0] SEL_MEDIA = 4'd9;
  localparam logic [3:0] SEL_UPORT = 4'd10;
  localparam logic [3:0] SEL_TPORT = 4'd11;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  integer errors = 0;
  integer cases  = 0;

  // System-bus slave.
  logic        req;
  logic        write;
  logic [23:0] addr;
  logic [47:0] wdata;
  logic [5:0]  be;
  logic [1:0]  size;
  logic        ready;
  logic [47:0] rdata;
  logic        error;

  // IRQ / UART receive model.
  logic [7:0]  irq_src;
  logic        irq;
  logic [8:0]  irq_vec;
  logic        uart_rx_valid;
  logic [7:0]  uart_rx_data;

  // Peripheral request ports.
  logic        math_req, math_write;
  logic [14:0] math_addr;
  logic [47:0] math_wdata;
  logic        math_done;
  logic [47:0] math_rdata;

  logic        print_req, print_write;
  logic [14:0] print_addr;
  logic [47:0] print_wdata;
  logic        print_done;
  logic [47:0] print_rdata;

  logic        media_req, media_write;
  logic [14:0] media_addr;
  logic [47:0] media_wdata;
  logic        media_done;
  logic [47:0] media_rdata;

  logic        uart_req, uart_write;
  logic [7:0]  uart_addr;
  logic [47:0] uart_wdata;
  logic        uart_done;
  logic [47:0] uart_rdata;

  logic        timer_req, timer_write;
  logic [7:0]  timer_addr;
  logic [47:0] timer_wdata;
  logic        timer_done;
  logic [47:0] timer_rdata;

  logic [3:0]  periph_sel;
  logic        periph_busy;

  besm6_periph_bridge #(
    .ATTACH_MATH (1'b1),
    .ATTACH_PRINT(1'b1),
    .ATTACH_MEDIA(1'b1)
  ) u_dut (
    .clk(clk),
    .rst(rst),
    .req_i(req),
    .write_i(write),
    .addr_i(addr),
    .wdata_i(wdata),
    .be_i(be),
    .size_i(size),
    .ready_o(ready),
    .rdata_o(rdata),
    .error_o(error),
    .irq_src_i(irq_src),
    .irq_o(irq),
    .irq_vector_o(irq_vec),
    .uart_rx_valid_i(uart_rx_valid),
    .uart_rx_data_i(uart_rx_data),
    .math_req_o(math_req),
    .math_write_o(math_write),
    .math_addr_o(math_addr),
    .math_wdata_o(math_wdata),
    .math_done_i(math_done),
    .math_rdata_i(math_rdata),
    .print_req_o(print_req),
    .print_write_o(print_write),
    .print_addr_o(print_addr),
    .print_wdata_o(print_wdata),
    .print_done_i(print_done),
    .print_rdata_i(print_rdata),
    .media_req_o(media_req),
    .media_write_o(media_write),
    .media_addr_o(media_addr),
    .media_wdata_o(media_wdata),
    .media_done_i(media_done),
    .media_rdata_i(media_rdata),
    .uart_req_o(uart_req),
    .uart_write_o(uart_write),
    .uart_addr_o(uart_addr),
    .uart_wdata_o(uart_wdata),
    .uart_done_i(uart_done),
    .uart_rdata_i(uart_rdata),
    .timer_req_o(timer_req),
    .timer_write_o(timer_write),
    .timer_addr_o(timer_addr),
    .timer_wdata_o(timer_wdata),
    .timer_done_i(timer_done),
    .timer_rdata_i(timer_rdata),
    .periph_sel_o(periph_sel),
    .periph_busy_o(periph_busy)
  );

  task automatic chk(input logic cond, input string msg);
    if (!cond) begin
      errors = errors + 1;
      $display("BRIDGE_FAIL %s", msg);
    end
  endtask

  // Drive one bus transaction.  ready/error/rdata are sampled in the cycle
  // ready is high; req is then dropped so the bridge can accept the next one.
  task automatic bus_xfer(
      input  logic        wr,
      input  logic [23:0] a,
      input  logic [47:0] wd,
      input  logic [5:0]  wbe,
      input  logic [1:0]  wsz,
      output logic [47:0] rd,
      output logic        err);
    begin
      @(negedge clk);
      req   = 1'b1;
      write = wr;
      addr  = a;
      wdata = wd;
      be    = wbe;
      size  = wsz;

      @(posedge clk);
      #1;
      while (!ready) begin
        @(posedge clk);
        #1;
      end
      rd  = rdata;
      err = error;

      @(negedge clk);
      req = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic rd_chk(
      input logic [23:0] a,
      input logic [5:0]  wbe,
      input logic [1:0]  wsz,
      input logic [47:0] exp,
      input logic        exp_err,
      input string       msg);
    logic [47:0] d;
    logic        e;
    begin
      cases = cases + 1;
      bus_xfer(1'b0, a, 48'd0, wbe, wsz, d, e);
      chk(e == exp_err, msg);
      if (!exp_err)
        chk(d == exp, msg);
    end
  endtask

  task automatic wr_chk(
      input logic [23:0] a,
      input logic [47:0] wd,
      input logic [5:0]  wbe,
      input logic [1:0]  wsz,
      input logic        exp_err,
      input string       msg);
    logic [47:0] d;
    logic        e;
    begin
      cases = cases + 1;
      bus_xfer(1'b1, a, wd, wbe, wsz, d, e);
      chk(e == exp_err, msg);
    end
  endtask

  // Respond to whichever peripheral request is selected.  The payload is
  // checked while the request is held, then done is returned after two clocks.
  task automatic periph_respond(
      input logic [3:0]  sel,
      input logic        exp_write,
      input logic [14:0] exp_addr,
      input logic [47:0] exp_wdata,
      input logic [47:0] ret_data);
    begin
      wait (periph_busy);
      @(negedge clk);
      chk(periph_sel == sel, "peripheral select");
      case (sel)
        SEL_MATH: begin
          chk(math_write == exp_write, "math write direction");
          chk(math_addr == exp_addr, "math address");
          chk(math_wdata == exp_wdata, "math write data");
          math_rdata = ret_data;
        end
        SEL_PRINT: begin
          chk(print_write == exp_write, "print write direction");
          chk(print_addr == exp_addr, "print address");
          chk(print_wdata == exp_wdata, "print write data");
          print_rdata = ret_data;
        end
        SEL_MEDIA: begin
          chk(media_write == exp_write, "media write direction");
          chk(media_addr == exp_addr, "media address");
          chk(media_wdata == exp_wdata, "media write data");
          media_rdata = ret_data;
        end
        SEL_UPORT: begin
          chk(uart_write == exp_write, "uart port write direction");
          chk(uart_addr == exp_addr[7:0], "uart port address");
          chk(uart_wdata == exp_wdata, "uart port write data");
          uart_rdata = ret_data;
        end
        SEL_TPORT: begin
          chk(timer_write == exp_write, "timer port write direction");
          chk(timer_addr == exp_addr[7:0], "timer port address");
          chk(timer_wdata == exp_wdata, "timer port write data");
          timer_rdata = ret_data;
        end
        default: chk(1'b0, "unexpected peripheral select");
      endcase

      repeat (2) @(negedge clk);
      case (sel)
        SEL_MATH:  math_done  = 1'b1;
        SEL_PRINT: print_done = 1'b1;
        SEL_MEDIA: media_done = 1'b1;
        SEL_UPORT: uart_done  = 1'b1;
        SEL_TPORT: timer_done = 1'b1;
        default: ;
      endcase
      @(negedge clk);
      case (sel)
        SEL_MATH:  math_done  = 1'b0;
        SEL_PRINT: print_done = 1'b0;
        SEL_MEDIA: media_done = 1'b0;
        SEL_UPORT: uart_done  = 1'b0;
        SEL_TPORT: timer_done = 1'b0;
        default: ;
      endcase
    end
  endtask

  logic [47:0] d;
  logic        e;
  integer      pulses;

  initial begin
    #200000;
    $display("TB_BESM6_PERIPH_BRIDGE FAIL timeout");
    $finish;
  end

  initial begin
    req   = 1'b0;
    write = 1'b0;
    addr  = 24'd0;
    wdata = 48'd0;
    be    = 6'd0;
    size  = 2'd0;

    irq_src       = 8'd0;
    uart_rx_valid = 1'b0;
    uart_rx_data  = 8'd0;

    math_done  = 1'b0;
    math_rdata = 48'd0;
    print_done = 1'b0;
    print_rdata = 48'd0;
    media_done = 1'b0;
    media_rdata = 48'd0;
    uart_done  = 1'b0;
    uart_rdata = 48'd0;
    timer_done = 1'b0;
    timer_rdata = 48'd0;

    repeat (3) @(posedge clk);
    #1;
    rst = 1'b0;
    @(negedge clk);

    // =====================================================================
    // Reset state.
    // =====================================================================
    cases = cases + 1;
    chk(!ready && !error, "idle ready/error low");
    chk(periph_sel == SEL_NONE && !periph_busy, "idle peripheral select");
    chk(!irq && irq_vec == 9'd0, "idle irq");

    // =====================================================================
    // Supervisor CSRs and byte/half enables.
    // =====================================================================
    wr_chk(SUP + 24'h00, 48'h3, 6'h3F, 2'd0, 1'b0, "supervisor ctrl write");
    rd_chk(SUP + 24'h00, 6'h3F, 2'd0, 48'h3, 1'b0, "supervisor ctrl readback");

    wr_chk(SUP + 24'h01, 48'h1122_3344_5566, 6'h3F, 2'd0, 1'b0,
           "service bitmap low write");
    rd_chk(SUP + 24'h01, 6'h3F, 2'd0, 48'h1122_3344_5566, 1'b0,
           "service bitmap low readback");

    wr_chk(SUP + 24'h02, 48'h0000_AABB_CCDD, 6'h3F, 2'd0, 1'b0,
           "service bitmap high write");
    rd_chk(SUP + 24'h02, 6'h3F, 2'd0, 48'h0000_AABB_CCDD, 1'b0,
           "service bitmap high readback");

    // Half write replaces only the low 24 bits.
    wr_chk(SUP + 24'h01, 48'h0000_00AA_BBCC, 6'b000111, 2'd1, 1'b0,
           "service bitmap low half write");
    rd_chk(SUP + 24'h01, 6'h3F, 2'd0, 48'h1122_33AA_BBCC, 1'b0,
           "service bitmap low half merge");
    rd_chk(SUP + 24'h01, 6'b000111, 2'd1, 48'h0000_00AA_BBCC, 1'b0,
           "service bitmap low half read mask");

    // Byte write to the top lane.
    wr_chk(SUP + 24'h01, 48'h5A00_0000_0000, 6'b100000, 2'd2, 1'b0,
           "service bitmap high byte write");
    rd_chk(SUP + 24'h01, 6'h3F, 2'd0, 48'h5A22_33AA_BBCC, 1'b0,
           "service bitmap high byte merge");

    // Width/be mismatch is an explicit error, not a silent access.
    rd_chk(SUP + 24'h01, 6'b000011, 2'd1, 48'd0, 1'b1,
           "half with wrong be errors");

    // Narrow-CSR byte-lane contract: SUP_SVC_HI is the 32-bit field
    // sup_service[79:48], exposed in wdata[31:0] over lanes 0..3.
    // Lane 0 only.
    wr_chk(SUP + 24'h02, 48'h0000_0000_0011, 6'b000001, 2'd2, 1'b0,
           "service bitmap high lane0 write");
    rd_chk(SUP + 24'h02, 6'h3F, 2'd0, 48'h0000_AABB_CC11, 1'b0,
           "service bitmap high lane0 merge");
    // Lane 2 only.
    wr_chk(SUP + 24'h02, 48'h0000_0077_0000, 6'b000100, 2'd2, 1'b0,
           "service bitmap high lane2 write");
    rd_chk(SUP + 24'h02, 6'h3F, 2'd0, 48'h0000_AA77_CC11, 1'b0,
           "service bitmap high lane2 merge");
    // Lane 4 is above the 32-bit field: explicit error, no update.
    wr_chk(SUP + 24'h02, 48'h0000_3300_0000, 6'b010000, 2'd2, 1'b1,
           "service bitmap high lane4 rejected");
    rd_chk(SUP + 24'h02, 6'h3F, 2'd0, 48'h0000_AA77_CC11, 1'b0,
           "service bitmap high unchanged after lane reject");
    // Non-zero data above the field on a full-word write is also rejected.
    wr_chk(SUP + 24'h02, 48'h8000_0000_0000, 6'h3F, 2'd0, 1'b1,
           "service bitmap high out-of-field data rejected");
    rd_chk(SUP + 24'h02, 6'h3F, 2'd0, 48'h0000_AA77_CC11, 1'b0,
           "service bitmap high unchanged after data reject");

    // =====================================================================
    // Fault log access.
    // =====================================================================
    cases = cases + 1;
    bus_xfer(1'b0, SUP + 24'h05, 48'd0, 6'h3F, 2'd0, d, e);
    chk(!e, "fault status readable");
    wr_chk(SUP + 24'h03, 48'd1, 6'h3F, 2'd0, 1'b0, "fault index write");
    wr_chk(SUP + 24'h04, 48'hC0DE_0000_0001, 6'h3F, 2'd0, 1'b0,
           "fault data write");
    rd_chk(SUP + 24'h04, 6'h3F, 2'd0, 48'hC0DE_0000_0001, 1'b0,
           "fault data readback");

    // =====================================================================
    // IRQ CSRs: mask, vector base, pending, ack and a masked source.
    // =====================================================================
    wr_chk(IRQ + 24'h00, 48'h05, 6'h3F, 2'd0, 1'b0, "irq mask write");
    rd_chk(IRQ + 24'h00, 6'h3F, 2'd0, 48'h05, 1'b0, "irq mask readback");
    wr_chk(IRQ + 24'h02, 48'h140, 6'h3F, 2'd0, 1'b0, "irq vector base write");
    rd_chk(IRQ + 24'h02, 6'h3F, 2'd0, 48'h140, 1'b0, "irq vector base readback");

    @(negedge clk);
    irq_src = 8'h01;
    repeat (3) @(negedge clk);
    irq_src = 8'h00;
    repeat (2) @(negedge clk);

    rd_chk(IRQ + 24'h01, 6'h3F, 2'd0, 48'h01, 1'b0, "irq pending bit 0");
    cases = cases + 1;
    chk(irq && irq_vec == 9'h140, "irq visible at vector base");

    wr_chk(IRQ + 24'h03, 48'h1, 6'h3F, 2'd0, 1'b0, "irq ack write");
    @(negedge clk);
    cases = cases + 1;
    chk(!irq, "irq ack clears visible request");
    rd_chk(IRQ + 24'h01, 6'h3F, 2'd0, 48'h00, 1'b0, "irq pending cleared");

    // Mask bit 2, latch it, verify it is pending but not visible, then unmask.
    wr_chk(IRQ + 24'h00, 48'h00, 6'h3F, 2'd0, 1'b0, "irq mask clear");
    @(negedge clk);
    irq_src = 8'h04;
    repeat (3) @(negedge clk);
    irq_src = 8'h00;
    repeat (2) @(negedge clk);
    rd_chk(IRQ + 24'h01, 6'h3F, 2'd0, 48'h04, 1'b0,
           "masked source still pending");
    cases = cases + 1;
    chk(!irq, "masked source not visible");
    wr_chk(IRQ + 24'h00, 48'h04, 6'h3F, 2'd0, 1'b0, "irq index 2 unmask");
    @(negedge clk);
    cases = cases + 1;
    chk(irq && irq_vec == 9'h142, "unmasked source visible");
    wr_chk(IRQ + 24'h03, 48'h1, 6'h3F, 2'd0, 1'b0, "irq index 2 ack");
    @(negedge clk);
    cases = cases + 1;
    chk(!irq, "irq index 2 ack clears");

    // =====================================================================
    // MMU CSRs.
    // =====================================================================
    wr_chk(MMU + 24'h00, 48'd5, 6'h3F, 2'd0, 1'b0, "mmu index write");
    rd_chk(MMU + 24'h00, 6'h3F, 2'd0, 48'd5, 1'b0, "mmu index readback");
    wr_chk(MMU + 24'h01, 48'h1ABC, 6'h3F, 2'd0, 1'b0, "mmu entry write");
    rd_chk(MMU + 24'h01, 6'h3F, 2'd0, 48'h1ABC, 1'b0, "mmu entry readback");

    wr_chk(MMU + 24'h00, 48'd6, 6'h3F, 2'd0, 1'b0, "mmu index 6 write");
    rd_chk(MMU + 24'h01, 6'h3F, 2'd0, 48'd0, 1'b0, "mmu entry 6 reset");
    wr_chk(MMU + 24'h02, 48'h3, 6'h3F, 2'd0, 1'b0, "mmu ctrl write");
    rd_chk(MMU + 24'h02, 6'h3F, 2'd0, 48'h3, 1'b0, "mmu ctrl readback");
    wr_chk(MMU + 24'h03, 48'd5, 6'h3F, 2'd0, 1'b0, "mmu rom base write");
    wr_chk(MMU + 24'h04, 48'd9, 6'h3F, 2'd0, 1'b0, "mmu rom end write");
    rd_chk(MMU + 24'h03, 6'h3F, 2'd0, 48'd5, 1'b0, "mmu rom base readback");
    rd_chk(MMU + 24'h04, 6'h3F, 2'd0, 48'd9, 1'b0, "mmu rom end readback");

    // Narrow-CSR byte-lane contract: MMU entry is 13 bits [12:0] over lanes 0
    // and 1; lane 1 is partial and its bits [15:13] are above the field.
    wr_chk(MMU + 24'h00, 48'd5, 6'h3F, 2'd0, 1'b0, "mmu index 5 reselect");
    // Lane 1 only updates entry[12:8] (this used to be a silent no-op).
    wr_chk(MMU + 24'h01, 48'h0000_0000_0F00, 6'b000010, 2'd2, 1'b0,
           "mmu entry lane1 write");
    rd_chk(MMU + 24'h01, 6'h3F, 2'd0, 48'h0FBC, 1'b0,
           "mmu entry lane1 merge");
    // Lane 0 only updates entry[7:0].
    wr_chk(MMU + 24'h01, 48'h0000_0000_0034, 6'b000001, 2'd2, 1'b0,
           "mmu entry lane0 write");
    rd_chk(MMU + 24'h01, 6'h3F, 2'd0, 48'h0F34, 1'b0,
           "mmu entry lane0 merge");
    // Bits above the 13-bit field are rejected, not silently dropped.
    wr_chk(MMU + 24'h01, 48'h0000_0000_2000, 6'h3F, 2'd0, 1'b1,
           "mmu entry out-of-field bit rejected");
    rd_chk(MMU + 24'h01, 6'h3F, 2'd0, 48'h0F34, 1'b0,
           "mmu entry unchanged after bit reject");
    // A lane entirely above the field is also an explicit error.
    wr_chk(MMU + 24'h01, 48'h0000_0012_0000, 6'b000100, 2'd2, 1'b1,
           "mmu entry high lane rejected");
    rd_chk(MMU + 24'h01, 6'h3F, 2'd0, 48'h0F34, 1'b0,
           "mmu entry unchanged after lane reject");

    // =====================================================================
    // Timer CSR: compare, enable, sticky IRQ, acknowledge, clear.
    // =====================================================================
    wr_chk(TIM + 24'h01, 48'd3, 6'h3F, 2'd0, 1'b0, "timer compare write");
    rd_chk(TIM + 24'h01, 6'h3F, 2'd0, 48'd3, 1'b0, "timer compare readback");
    wr_chk(TIM + 24'h02, 48'h1, 6'h1, 2'd2, 1'b0, "timer enable");
    repeat (6) @(negedge clk);
    wr_chk(TIM + 24'h02, 48'h0, 6'h1, 2'd2, 1'b0, "timer disable");
    cases = cases + 1;
    bus_xfer(1'b0, TIM + 24'h00, 48'd0, 6'h3F, 2'd0, d, e);
    chk(!e && (d >= 48'd3), "timer counted to compare");
    bus_xfer(1'b0, TIM + 24'h03, 48'd0, 6'h3F, 2'd0, d, e);
    chk(!e && d[2], "timer sticky irq set");
    wr_chk(TIM + 24'h02, 48'h4, 6'h1, 2'd2, 1'b0, "timer irq ack");
    rd_chk(TIM + 24'h03, 6'h3F, 2'd0, 48'h0, 1'b0, "timer irq cleared");
    wr_chk(TIM + 24'h02, 48'h2, 6'h1, 2'd2, 1'b0, "timer clear");
    rd_chk(TIM + 24'h00, 6'h3F, 2'd0, 48'd0, 1'b0, "timer clear count");

    // =====================================================================
    // UART CSRs.
    // =====================================================================
    wr_chk(UART + 24'h00, 48'd16, 6'h3F, 2'd0, 1'b0, "uart baud write");
    rd_chk(UART + 24'h00, 6'h3F, 2'd0, 48'd16, 1'b0, "uart baud readback");
    wr_chk(UART + 24'h01, 48'hA5, 6'h1, 2'd2, 1'b0, "uart tx write");
    rd_chk(UART + 24'h01, 6'h3F, 2'd0, 48'hA5, 1'b0, "uart tx readback");
    cases = cases + 1;
    bus_xfer(1'b0, UART + 24'h03, 48'd0, 6'h3F, 2'd0, d, e);
    chk(!e && d[1], "uart tx busy after write");
    repeat (20) @(negedge clk);
    bus_xfer(1'b0, UART + 24'h03, 48'd0, 6'h3F, 2'd0, d, e);
    chk(!e && d[0] && !d[1], "uart tx ready after busy");

    @(negedge clk);
    uart_rx_data  = 8'h3C;
    uart_rx_valid = 1'b1;
    @(negedge clk);
    uart_rx_valid = 1'b0;
    @(negedge clk);
    bus_xfer(1'b0, UART + 24'h03, 48'd0, 6'h3F, 2'd0, d, e);
    chk(!e && d[2], "uart rx_valid status");
    rd_chk(UART + 24'h02, 6'h3F, 2'd0, 48'h3C, 1'b0, "uart rx data");
    bus_xfer(1'b0, UART + 24'h03, 48'd0, 6'h3F, 2'd0, d, e);
    chk(!e && !d[2], "uart rx_valid clears on read");
    wr_chk(UART + 24'h04, 48'h1, 6'h1, 2'd2, 1'b0, "uart clear");
    rd_chk(UART + 24'h03, 6'h3F, 2'd0, 48'h1, 1'b0, "uart clear status");

    // Narrow-CSR byte-lane contract: UART baud is a 16-bit field over lanes 0
    // and 1.  A high-byte-only write now updates the divider instead of being
    // a silent no-op; lanes/data above bit 15 are rejected.
    wr_chk(UART + 24'h00, 48'h0000_0000_00AB, 6'b000001, 2'd2, 1'b0,
           "uart baud lane0 write");
    rd_chk(UART + 24'h00, 6'h3F, 2'd0, 48'h00AB, 1'b0,
           "uart baud lane0 merge");
    wr_chk(UART + 24'h00, 48'h0000_0000_CD00, 6'b000010, 2'd2, 1'b0,
           "uart baud lane1 write");
    // Lane 1 replaces bits [15:8]; the lane-0 byte written above is held.
    rd_chk(UART + 24'h00, 6'h3F, 2'd0, 48'hCDAB, 1'b0,
           "uart baud lane1 merge");
    wr_chk(UART + 24'h00, 48'h0000_0012_0000, 6'b000100, 2'd2, 1'b1,
           "uart baud high lane rejected");
    rd_chk(UART + 24'h00, 6'h3F, 2'd0, 48'hCDAB, 1'b0,
           "uart baud unchanged after lane reject");
    wr_chk(UART + 24'h00, 48'h0000_0001_0000, 6'h3F, 2'd0, 1'b1,
           "uart baud out-of-field data rejected");
    rd_chk(UART + 24'h00, 6'h3F, 2'd0, 48'hCDAB, 1'b0,
           "uart baud unchanged after data reject");

    // =====================================================================
    // Debug CSRs and error observation.
    // =====================================================================
    rd_chk(DBG + 24'h00, 6'h3F, 2'd0, 48'hB6B6_0000_0001, 1'b0,
           "debug id");
    wr_chk(DBG + 24'h01, 48'hC0FF_EE01_2345, 6'h3F, 2'd0, 1'b0,
           "debug ctrl write");
    rd_chk(DBG + 24'h01, 6'h3F, 2'd0, 48'hC0FF_EE01_2345, 1'b0,
           "debug ctrl readback");
    rd_chk(DBG + 24'h03, 6'h3F, 2'd0, {24'd0, (DBG + 24'h01)}, 1'b0,
           "debug last address");
    rd_chk(DBG + 24'h04, 6'h3F, 2'd0, 48'h6, 1'b0, "debug last select");
    bus_xfer(1'b0, DBG + 24'h02, 48'd0, 6'h3F, 2'd0, d, e);
    chk(!e && (d[15:0] != 16'd0), "debug error count nonzero");

    // =====================================================================
    // Unmapped and unimplemented accesses are explicit errors.
    // =====================================================================
    rd_chk(24'hFE0000, 6'h3F, 2'd0, 48'd0, 1'b1, "unmapped high address");
    rd_chk(24'hFF0F00, 6'h3F, 2'd0, 48'd0, 1'b1, "reserved window");
    rd_chk(IRQ + 24'h05, 6'h3F, 2'd0, 48'd0, 1'b1, "unimplemented offset");
    wr_chk(24'hFF0000 + 24'h0700, 48'h1, 6'h3F, 2'd0, 1'b1,
           "unmapped write");

    // =====================================================================
    // Single outstanding: a held req is not accepted twice.
    // =====================================================================
    @(negedge clk);
    req   = 1'b1;
    write = 1'b0;
    addr  = DBG + 24'h00;
    wdata = 48'd0;
    be    = 6'h3F;
    size  = 2'd0;
    pulses = 0;
    repeat (5) begin
      @(posedge clk);
      #1;
      if (ready) pulses = pulses + 1;
    end
    @(negedge clk);
    req = 1'b0;
    @(negedge clk);
    cases = cases + 1;
    chk(pulses == 1, "held request completes exactly once");

    // =====================================================================
    // Peripheral request/done transactions, one per select.
    // =====================================================================
    fork
      bus_xfer(1'b1, MATH + 24'h05, 48'h0123_4567_89AB, 6'h3F, 2'd0, d, e);
      periph_respond(SEL_MATH, 1'b1, 15'h005, 48'h0123_4567_89AB, 48'd0);
    join
    cases = cases + 1;
    chk(!e, "math write completes without error");

    fork
      bus_xfer(1'b0, MATH + 24'h06, 48'd0, 6'h3F, 2'd0, d, e);
      periph_respond(SEL_MATH, 1'b0, 15'h006, 48'd0, 48'hDEAD_BEEF);
    join
    cases = cases + 1;
    chk(!e && d == 48'hDEAD_BEEF, "math read returns done data");

    fork
      bus_xfer(1'b0, PRINT + 24'h10, 48'd0, 6'h3F, 2'd0, d, e);
      periph_respond(SEL_PRINT, 1'b0, 15'h010, 48'd0, 48'h1111);
    join
    cases = cases + 1;
    chk(!e && d == 48'h1111, "print read returns done data");

    fork
      bus_xfer(1'b1, MEDIA + 24'h20, 48'h2222, 6'h3F, 2'd0, d, e);
      periph_respond(SEL_MEDIA, 1'b1, 15'h020, 48'h2222, 48'd0);
    join
    cases = cases + 1;
    chk(!e, "media write completes without error");

    fork
      bus_xfer(1'b0, UPORT + 24'h03, 48'd0, 6'h3F, 2'd0, d, e);
      periph_respond(SEL_UPORT, 1'b0, 15'h003, 48'd0, 48'h55);
    join
    cases = cases + 1;
    chk(!e && d == 48'h55, "uart port read returns done data");

    fork
      bus_xfer(1'b0, TPORT + 24'h07, 48'd0, 6'h3F, 2'd0, d, e);
      periph_respond(SEL_TPORT, 1'b0, 15'h007, 48'd0, 48'h66);
    join
    cases = cases + 1;
    chk(!e && d == 48'h66, "timer port read returns done data");

    // =====================================================================
    // Report.
    // =====================================================================
    repeat (2) @(negedge clk);
    if (errors == 0)
      $display("TB_BESM6_PERIPH_BRIDGE PASS cases=%0d", cases);
    else
      $display("TB_BESM6_PERIPH_BRIDGE FAIL cases=%0d errors=%0d",
               cases, errors);
    $finish;
  end

endmodule
