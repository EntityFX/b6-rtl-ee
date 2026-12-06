// Integration smoke test for besm6_tang_video_ui.
//
// This exercises the board glue rather than the bare video core:
//   * GOST print bytes -> character CDC -> ACPU page;
//   * UART F2/F3 escape sequences -> page selection -> TERM/DEBUG pages;
//   * UART printable bytes -> terminal CDC -> TERM page;
//   * a Dock user key -> page selection;
//   * the status/debug bundled CDC and the VGA pixel stream.
//
// The video timing is deliberately shortened (64x32 visible) to keep the
// simulation fast.  The test uses only top-level ports and the integration's
// test observability outputs (page, idle, pixel-ready); it does not probe deep
// hierarchy, which keeps it portable across Icarus versions.
`timescale 1ns/1ps
`ifndef TB_BESM6_TANG_VIDEO_UI_SV
`define TB_BESM6_TANG_VIDEO_UI_SV

module tb_besm6_tang_video_ui;
  // 1 MHz SoC clock / 100 kHz UART keeps the serial task short.  100 MHz video
  // clock with the 64x32 fast timing gives ~6.4k pixel clocks per frame.
  localparam int CLK_HZ       = 1_000_000;
  localparam int BAUD         = 100_000;
  localparam int BIT_CYCLES   = CLK_HZ / BAUD;
  localparam int KEY_DEBOUNCE = 8;
  localparam int KEY_HOLD     = 20;
  localparam int FRAME_CLKS   = (64 + 4 + 8 + 4) * (32 + 4 + 2 + 42);

  function automatic logic [15:0] fb_cell(input logic [11:0] s);
    fb_cell = {s[11], s[10], 4'b0, s[9:8], s[7:0]};
  endfunction

  logic clk = 1'b0;
  logic vid_clk = 1'b0;
  always #500 clk = ~clk;       // 1 MHz
  always #5   vid_clk = ~vid_clk; // 100 MHz

  logic rst = 1'b1;

  // SoC-side inputs.
  logic [63:0]  retired = 64'h0000_0000_0000_03E8;
  logic [47:0]  a_reg = 48'h0000_0000_0123;
  logic [47:0]  y_reg = 48'h0000_0000_0456;
  logic [47:0]  k_reg = 48'h0000_0000_0789;
  logic [47:0]  h_reg = 48'h0000_0000_0001;
  logic [47:0]  opcode_i = 48'h0000_0000_0000;
  logic [47:0]  pte_i = 48'h0000_0000_0000;
  logic [224:0] m_i = 225'd0;
  logic [14:0]  pc_i = 15'h0123;
  logic [5:0]   r_reg = 6'h2A;
  logic [5:0]   irq_i = 6'h05;
  logic [2:0]   stage_i = 3'd3;
  logic [14:0]  c_i = 15'h1234;
  logic         c_active_i = 1'b1;
  logic         halt_i = 1'b0;
  logic         trap_i = 1'b1;
  logic         sd_ok_i = 1'b1;
  logic         fat_ok_i = 1'b0;
  logic         mmu_fault_i = 1'b1;
  logic         core_mode_i = 1'b1;

  logic [7:0] print_char_i = 8'h00;
  logic       print_we_i = 1'b0;

  logic       uart_rx_i = 1'b1;
  logic [2:0] key_i = 3'b111;
  logic       ps2_clk_i = 1'b1;
  logic       ps2_data_i = 1'b1;

  // Video outputs and test observability.
  logic        pclk_o, hsync_o, vsync_o, de_o;
  logic [23:0] rgb_o;
  logic [1:0]  page_sel_o;
  logic        print_idle_o, term_idle_o, vid_ready_o;

  besm6_tang_video_ui #(
    .COMPACT_PAGES(1'b1),
    .CLK_HZ       (CLK_HZ),
    .VID_CLK_HZ   (100_000_000),
    .UART_BAUD    (BAUD),
    .KEY_DEBOUNCE (KEY_DEBOUNCE),
    .H_VISIBLE    (64),
    .H_FRONT      (4),
    .H_SYNC       (8),
    .H_BACK       (4),
    .V_VISIBLE    (32),
    .V_FRONT      (4),
    .V_SYNC       (2),
    .V_BACK       (42)
  ) dut (
    .clk         (clk),
    .rst         (rst),
    .retired_i   (retired),
    .a_i         (a_reg),
    .y_i         (y_reg),
    .k_i         (k_reg),
    .h_i         (h_reg),
    .opcode_i    (opcode_i),
    .pte_i       (pte_i),
    .m_i         (m_i),
    .pc_i        (pc_i),
    .r_i         (r_reg),
    .irq_i       (irq_i),
    .stage_i     (stage_i),
    .c_i         (c_i),
    .c_active_i  (c_active_i),
    .halt_i      (halt_i),
    .trap_i      (trap_i),
    .sd_ok_i     (sd_ok_i),
    .fat_ok_i    (fat_ok_i),
    .mmu_fault_i (mmu_fault_i),
    .core_mode_i (core_mode_i),
    .print_char_i(print_char_i),
    .print_we_i  (print_we_i),
    .uart_rx_i   (uart_rx_i),
    .key_i       (key_i),
    .ps2_clk_i   (ps2_clk_i),
    .ps2_data_i  (ps2_data_i),
    // No boot menu in this page/CDC smoke test.
    .menu_names_i    ({8*88{1'b0}}),
    .menu_job_count_i(8'd0),
    .menu_selected_i (8'd0),
    .menu_page_i     (8'd0),
    .menu_state_i    (3'd0),
    .menu_active_i   (1'b0),
    .vid_clk_i   (vid_clk),
    .vid_rst_i   (rst),
    .pclk_o      (pclk_o),
    .hsync_o     (hsync_o),
    .vsync_o     (vsync_o),
    .de_o        (de_o),
    .rgb_o       (rgb_o),
    .page_sel_o  (page_sel_o),
    .menu_up_o       (),
    .menu_down_o     (),
    .menu_page_up_o  (),
    .menu_page_down_o(),
    .menu_home_o     (),
    .menu_end_o      (),
    .menu_enter_o    (),
    .menu_rescan_o   (),
    .menu_cancel_o   (),
    .print_idle_o(print_idle_o),
    .term_idle_o (term_idle_o),
    .vid_ready_o (vid_ready_o)
  );

  integer failures = 0;

  task automatic chk(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("TANG_VIDEO FAIL: %s", what); $fflush();
        failures = failures + 1;
      end
    end
  endtask

  task automatic print_byte(input logic [7:0] c);
    begin
      @(negedge clk);
      print_char_i = c;
      print_we_i   = 1'b1;
      @(negedge clk);
      print_we_i   = 1'b0;
      print_char_i = 8'h00;
    end
  endtask

  task automatic uart_send(input logic [7:0] data);
    integer k;
    begin
      @(negedge clk);
      uart_rx_i = 1'b0;                     // start bit
      repeat (BIT_CYCLES) @(posedge clk);
      for (k = 0; k < 8; k = k + 1) begin
        uart_rx_i = data[k];
        repeat (BIT_CYCLES) @(posedge clk);
      end
      uart_rx_i = 1'b1;                     // stop bit
      repeat (BIT_CYCLES * 2) @(posedge clk);
    end
  endtask

  task automatic uart_ss3(input logic [7:0] final_char);
    begin
      uart_send(8'h1B);
      uart_send(8'h4F);
      uart_send(final_char);
    end
  endtask

  task automatic key_press(input int idx);
    begin
      @(negedge clk);
      key_i[idx] = 1'b0;
      repeat (KEY_HOLD) @(posedge clk);
      @(negedge clk);
      key_i[idx] = 1'b1;
      repeat (KEY_HOLD) @(posedge clk);
    end
  endtask

  task automatic wait_frames(input int n);
    begin
      repeat (n * FRAME_CLKS) @(posedge vid_clk);
    end
  endtask

  // Measure the horizontal period and low pulse in vid_clk cycles from the
  // top-level pixel stream only.  vid_clk has a 10 ns period.
  task automatic measure_hsync(output int period, output int low);
    time t0, t1, t2;
    begin
      @(posedge hsync_o); t0 = $time;
      @(negedge hsync_o); t1 = $time;
      @(posedge hsync_o); t2 = $time;
      period = int'((t2 - t0) / 10);
      low    = int'((t2 - t1) / 10);
    end
  endtask

  // Measure one frame from the end of vertical sync to the next sync start.
  task automatic measure_frame(output int de_count, output int nonzero,
                               output int x_count);
    begin
      @(negedge vsync_o);
      @(posedge vsync_o);
      de_count = 0;
      nonzero = 0;
      x_count = 0;
      while (vsync_o == 1'b1) begin
        @(posedge vid_clk);
        if (de_o) de_count = de_count + 1;
        if (de_o && (rgb_o != 24'd0)) nonzero = nonzero + 1;
        if ((^{rgb_o, de_o, hsync_o, vsync_o}) === 1'bx)
          x_count = x_count + 1;
      end
    end
  endtask

  integer h_period, h_low;
  integer de_count, nonzero, x_count;

  initial begin
    // Hold reset through a few clocks, then release.  Deassert on the SoC
    // clock edge so the FIFO/CDC resets are synchronous to the source domain
    // (the board top supplies an already-synchronized reset).
    repeat (8) @(posedge clk);
    rst = 1'b0;

    // Wait for the pixel-domain initialization guard.
    while (!vid_ready_o)
      @(posedge vid_clk);
    $display("TB: vid ready"); $fflush();
    repeat (10000) @(posedge vid_clk);

    // ---- ACPU/print page: write two GOST bytes -------------------------
    print_byte(8'h20);                  // GOST 'A'
    print_byte(8'h21);                  // GOST 'B'
    repeat (10000) @(posedge vid_clk);
    $display("TB: print done idle=%b", print_idle_o); $fflush();
    chk(print_idle_o, "print CDC returned to idle");

    // ---- UART F2 -> TERM page, then terminal text ----------------------
    uart_ss3(8'h51);                    // ESC O Q -> F2
    $display("TB: F2 sent page=%0d", page_sel_o); $fflush();
    chk(page_sel_o == 2'd1, "UART F2 selects TERM page");
    repeat (10000) @(posedge vid_clk);
    uart_send("H");
    uart_send("i");
    repeat (10000) @(posedge vid_clk);
    $display("TB: term done idle=%b", term_idle_o); $fflush();
    chk(term_idle_o, "terminal CDC returned to idle");
    $display("TERMROW %c%c", dut.u_video.fb[2 * 80 + 0][7:0],
             dut.u_video.fb[2 * 80 + 1][7:0]);
    $display("TERMCUR %04x", fb_cell(dut.u_video.fb[2 * 80 + 2]));
    $fflush();
    chk(dut.u_video.fb[2 * 80 + 0][7:0] == "H", "typed H is visible");
    chk(dut.u_video.fb[2 * 80 + 1][7:0] == "i", "typed i is visible");
    chk(dut.u_video.fb[2 * 80 + 2][10] == 1'b1, "cursor follows typed line");

    // ---- Dock key home -> ACPU page, write new print bytes -------------
    key_press(2);                       // key_i[2] home
    $display("TB: home page=%0d", page_sel_o); $fflush();
    chk(page_sel_o == 2'd0, "home key selects ACPU page");
    print_byte(8'h22);                  // GOST 'V'
    print_byte(8'h23);                  // GOST 'G'
    repeat (10000) @(posedge vid_clk);

    // ---- UART F3 -> DEBUG page -----------------------------------------
    uart_ss3(8'h52);                    // ESC O R -> F3
    $display("TB: F3 sent page=%0d", page_sel_o); $fflush();
    chk(page_sel_o == 2'd2, "UART F3 selects DEBUG page");
    repeat (10000) @(posedge vid_clk);

    // ---- Dock key next from DEBUG goes to MEM, then wraps to ACPU -------
    key_press(0);                       // key_i[0] next: 2 -> 3
    $display("TB: next page=%0d", page_sel_o); $fflush();
    chk(page_sel_o == 2'd3, "next key selects MENU after DEBUG");
    key_press(0);                       // key_i[0] next: 3 -> 0
    $display("TB: next page=%0d", page_sel_o); $fflush();
    chk(page_sel_o == 2'd0, "next key wraps MENU to ACPU");

    // ---- Pixel stream and timing --------------------------------------
    $display("TB: measuring timing"); $fflush();
    measure_hsync(h_period, h_low);
    chk(h_period == 80, "hsync period is H_VISIBLE+H_FRONT+H_SYNC+H_BACK");
    chk(h_low == 8, "hsync low width is H_SYNC");

    measure_frame(de_count, nonzero, x_count);
    chk(de_count == 64 * 32, "DE is high for the visible pixels");
    chk(nonzero > 0, "visible RGB contains non-black pixels");
    chk(x_count == 0, "no X on the video pixel stream");

    if (failures == 0) begin
      $display("TB_BESM6_TANG_VIDEO_UI PASS"); $fflush();
    end else begin
      $display("TB_BESM6_TANG_VIDEO_UI FAIL (%0d checks)", failures); $fflush();
    end
    $finish;
  end

  initial begin
    #5_000_000;
    $display("TB_BESM6_TANG_VIDEO_UI FAIL: timeout"); $fflush();
    $finish;
  end
endmodule

`endif  // TB_BESM6_TANG_VIDEO_UI_SV
