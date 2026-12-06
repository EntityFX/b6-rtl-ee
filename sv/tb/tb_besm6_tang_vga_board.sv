// tb_besm6_tang_vga_board -- VGA-only video-path proof for the Tang board.
//
// The testbench drives `besm6_tang_vga_video`, the VGA-only version of the
// board video path (same text core, keyboard/UART receivers, character CDC,
// status/debug CDC).  It proves:
//
//   * VGA timing on the 12-bit output port: hsync period/low, vsync
//     period/low and DE high for exactly the visible area; the committed
//     default is a reduced 160x120 frame for Icarus speed, and
//     -DTB_VGA_FULL_FRAME selects the real 640x480@60 timing;
//   * nonzero RGB text in the visible frame with no X on the pixel stream;
//   * print-stream text on the ACPU page;
//   * UART F2 -> TERM page, typed terminal text, UART F1 -> ACPU;
//   * Dock key next -> DEBUG page and key previous -> TERM.
//
// It also prints a small captured window (top-left 160x48 pixels, 2x2
// downsampled) and the 8x16 bitmap of the first text cell, so the run leaves a
// human-readable transcript.  This is simulation evidence, not a monitor or
// board test.
//
// The SoC clock is 1 MHz and the pixel clock is 100 MHz.  Real VGA timing is
// kept so the hsync/vsync/DE assertions are the actual 640x480 values; the
// faster pixel clock only shortens wall-clock simulation time.
`timescale 1ns/1ps
`ifndef TB_BESM6_TANG_VGA_BOARD_SV
`define TB_BESM6_TANG_VGA_BOARD_SV

module tb_besm6_tang_vga_board;
  localparam int CLK_HZ        = 1_000_000;
  localparam int VID_CLK_HZ    = 100_000_000;
  localparam int BAUD          = 100_000;
  localparam int BIT_CYCLES    = CLK_HZ / BAUD;
  localparam int KEY_DEBOUNCE  = 8;
  localparam int KEY_HOLD      = 20;
  // The default committed run uses a reduced 160x120 visible area so the
  // Icarus simulation stays fast (the core's 640x480 defaults are unchanged).
  // Compile with -DTB_VGA_FULL_FRAME for the real 640x480@60 timing; both modes
  // keep the standard hsync width (96) and vsync width (2 lines).
`ifdef TB_VGA_FULL_FRAME
  localparam int H_VISIBLE     = 640;
  localparam int V_VISIBLE     = 480;
`else
  localparam int H_VISIBLE     = 160;
  localparam int V_VISIBLE     = 120;
`endif
  localparam int H_FRONT       = 16;
  localparam int H_SYNC        = 96;
  localparam int H_BACK        = 48;
  localparam int V_FRONT       = 10;
  localparam int V_SYNC        = 2;
  localparam int V_BACK        = 33;
  localparam int H_TOTAL       = H_VISIBLE + H_FRONT + H_SYNC + H_BACK; // 800
  localparam int V_TOTAL       = V_VISIBLE + V_FRONT + V_SYNC + V_BACK; // 525
  localparam int WIN_W         = 160; // first 20 character columns
  localparam int WIN_H         = 48;  // status rows + first text row

  logic clk = 1'b0;
  logic vid_clk = 1'b0;
  always #500 clk = ~clk;        // 1 MHz SoC clock
  always #5   vid_clk = ~vid_clk; // 100 MHz pixel clock

  logic rst = 1'b1;

  // SoC-side observability.
  logic [63:0]  retired = 64'h0000_0000_0000_03E8;
  logic [47:0]  a_reg   = 48'h0000_0000_0123;
  logic [47:0]  y_reg   = 48'h0000_0000_0456;
  logic [47:0]  k_reg   = 48'h0000_0000_0789;
  logic [47:0]  h_reg   = 48'h0000_0000_0001;
  logic [47:0]  opcode  = 48'h0000_0000_0011;
  logic [47:0]  pte     = 48'h0000_0000_0022;
  logic [224:0] m_reg   = 225'd0;
  logic [14:0]  pc_reg  = 15'h0123;
  logic [5:0]   r_reg   = 6'h2A;
  logic [5:0]   irq_reg = 6'h05;
  logic [2:0]   stage   = 3'd3;
  logic [14:0]  c_reg   = 15'h0123;
  logic         c_active = 1'b1;
  logic         halt    = 1'b0;
  logic         trap    = 1'b1;
  logic         sd_ok   = 1'b1;
  logic         fat_ok  = 1'b0;
  logic         mmu_fault = 1'b1;
  logic         core_mode = 1'b1;

  logic [7:0] print_char = 8'h00;
  logic       print_we   = 1'b0;

  logic       uart_rx = 1'b1;
  logic [2:0] key_i   = 3'b111;
  logic       ps2_clk = 1'b1;
  logic       ps2_data = 1'b1;

  // VGA output.
  logic [3:0] vga_r, vga_g, vga_b;
  logic       vga_hsync, vga_vsync, vga_de;

  logic print_idle, term_idle, vid_ready;

  besm6_tang_vga_video #(
    .COMPACT_PAGES(1'b1),      // 60B compact path
    .CLK_HZ       (CLK_HZ),
    .VID_CLK_HZ   (VID_CLK_HZ),
    .UART_BAUD    (BAUD),
    .UART_DIV_W   (16),
    .KEY_DEBOUNCE (KEY_DEBOUNCE),
    .H_VISIBLE    (H_VISIBLE),
    .H_FRONT      (H_FRONT),
    .H_SYNC       (H_SYNC),
    .H_BACK       (H_BACK),
    .V_VISIBLE    (V_VISIBLE),
    .V_FRONT      (V_FRONT),
    .V_SYNC       (V_SYNC),
    .V_BACK       (V_BACK)
  ) dut (
    .clk         (clk),
    .rst         (rst),
    .retired_i   (retired),
    .a_i         (a_reg),
    .y_i         (y_reg),
    .k_i         (k_reg),
    .h_i         (h_reg),
    .opcode_i    (opcode),
    .pte_i       (pte),
    .m_i         (m_reg),
    .pc_i        (pc_reg),
    .r_i         (r_reg),
    .irq_i       (irq_reg),
    .stage_i     (stage),
    .c_i         (c_reg),
    .c_active_i  (c_active),
    .halt_i      (halt),
    .trap_i      (trap),
    .sd_ok_i     (sd_ok),
    .fat_ok_i    (fat_ok),
    .mmu_fault_i (mmu_fault),
    .core_mode_i (core_mode),
    .print_char_i(print_char),
    .print_we_i  (print_we),
    .uart_rx_i   (uart_rx),
    .key_i       (key_i),
    .ps2_clk_i   (ps2_clk),
    .ps2_data_i  (ps2_data),
    .vid_clk_i   (vid_clk),
    .vid_rst_i   (rst),
    .vga_r_o     (vga_r),
    .vga_g_o     (vga_g),
    .vga_b_o     (vga_b),
    .vga_hsync_o (vga_hsync),
    .vga_vsync_o (vga_vsync),
    .vga_de_o    (vga_de),
    .print_idle_o(print_idle),
    .term_idle_o (term_idle),
    .vid_ready_o (vid_ready)
  );

  integer failures = 0;

  // Captured top-left window from the last capture_frame().
  logic [11:0] win [0:WIN_W*WIN_H-1];

  task automatic chk(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("VGA_BOARD FAIL: %s", what); $fflush();
        failures = failures + 1;
      end
    end
  endtask

  task automatic print_byte(input logic [7:0] c);
    begin
      @(negedge clk);
      print_char = c;
      print_we   = 1'b1;
      @(negedge clk);
      print_we   = 1'b0;
      print_char = 8'h00;
    end
  endtask

  task automatic uart_send(input logic [7:0] data);
    integer k;
    begin
      @(negedge clk);
      uart_rx = 1'b0;
      repeat (BIT_CYCLES) @(posedge clk);
      for (k = 0; k < 8; k = k + 1) begin
        uart_rx = data[k];
        repeat (BIT_CYCLES) @(posedge clk);
      end
      uart_rx = 1'b1;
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

  // Wait n complete vertical periods, using the VGA vsync edge itself.
  task automatic wait_frames(input int n);
    int i;
    begin
      for (i = 0; i < n; i = i + 1) begin
        @(negedge vga_vsync);
        @(posedge vga_vsync);
        @(negedge vga_vsync);
      end
    end
  endtask

  task automatic measure_hsync(output int period, output int low);
    time t0, t1, t2;
    begin
      @(posedge vga_hsync); t0 = $time;
      @(negedge vga_hsync); t1 = $time;
      @(posedge vga_hsync); t2 = $time;
      period = int'((t2 - t0) / 10);
      low    = int'((t2 - t1) / 10);
    end
  endtask

  task automatic measure_vsync(output int period, output int low);
    time t0, t1, t2;
    begin
      @(negedge vga_vsync); t0 = $time;
      @(posedge vga_vsync); t1 = $time;
      @(negedge vga_vsync); t2 = $time;
      period = int'((t2 - t0) / 10);
      low    = int'((t1 - t0) / 10);
    end
  endtask

  // Capture one frame: timing/pixel counts, colour classes, and the top-left
  // window used for the transcript.
  task automatic capture_frame(
    output int de_count,
    output int lit_count,
    output int x_count,
    output int green_count,
    output int cyan_count,
    output int amber_count,
    output int white_count
  );
    int x, y;
    begin
      @(negedge vga_vsync);
      @(posedge vga_vsync);
      de_count    = 0;
      lit_count   = 0;
      x_count     = 0;
      green_count = 0;
      cyan_count  = 0;
      amber_count = 0;
      white_count = 0;
      x = 0;
      y = 0;
      while (vga_vsync == 1'b1) begin
        @(posedge vid_clk);
        if ((^{vga_r, vga_g, vga_b, vga_hsync, vga_vsync, vga_de}) === 1'bx)
          x_count = x_count + 1;
        if (vga_de) begin
          de_count = de_count + 1;
          if (|{vga_r, vga_g, vga_b})
            lit_count = lit_count + 1;
          // Classify the 12-bit colour by the high nibble of each channel.
          if (!vga_r[3] &&  vga_g[3] && !vga_b[3]) green_count = green_count + 1;
          else if (!vga_r[3] &&  vga_g[3] &&  vga_b[3]) cyan_count  = cyan_count  + 1;
          else if ( vga_r[3] &&  vga_g[3] && !vga_b[3]) amber_count = amber_count + 1;
          else if ( vga_r[3] &&  vga_g[3] &&  vga_b[3]) white_count = white_count + 1;

          if (x < WIN_W && y < WIN_H)
            win[y*WIN_W + x] = {vga_r, vga_g, vga_b};
          x = x + 1;
          if (x == H_VISIBLE) begin
            x = 0;
            y = y + 1;
          end
        end
      end
    end
  endtask

  function automatic int glyph_lit(input int cy, input int cx);
    int dx, dy, count;
    begin
      count = 0;
      for (dy = 0; dy < 16; dy = dy + 1)
        for (dx = 0; dx < 8; dx = dx + 1)
          if (win[(cy*16 + dy)*WIN_W + (cx*8 + dx)][11] |
              win[(cy*16 + dy)*WIN_W + (cx*8 + dx)][7]  |
              win[(cy*16 + dy)*WIN_W + (cx*8 + dx)][3])
            count = count + 1;
      glyph_lit = count;
    end
  endfunction

  task automatic print_window_ascii;
    int x, y;
    logic lit;
    begin
      $display("VGA_CAPTURE window 160x48 (2x2 downsample, '#'=bright):");
      for (y = 0; y < WIN_H; y = y + 2) begin
        $write("VGA|");
        for (x = 0; x < WIN_W; x = x + 2) begin
          lit = win[y*WIN_W + x][11] | win[y*WIN_W + x][7] | win[y*WIN_W + x][3] |
                win[y*WIN_W + x + 1][11] | win[y*WIN_W + x + 1][7] | win[y*WIN_W + x + 1][3] |
                win[(y+1)*WIN_W + x][11] | win[(y+1)*WIN_W + x][7] | win[(y+1)*WIN_W + x][3] |
                win[(y+1)*WIN_W + x + 1][11] | win[(y+1)*WIN_W + x + 1][7] |
                win[(y+1)*WIN_W + x + 1][3];
          $write("%s", lit ? "#" : ".");
        end
        $write("\n");
      end
      $fflush();
    end
  endtask

  task automatic print_glyph(input int cy, input int cx);
    int dx, dy;
    begin
      $display("VGA_CAPTURE glyph row=%0d col=%0d (8x16):", cy, cx);
      for (dy = 0; dy < 16; dy = dy + 1) begin
        $write("VGA|");
        for (dx = 0; dx < 8; dx = dx + 1)
          $write("%s", (win[(cy*16 + dy)*WIN_W + (cx*8 + dx)][11] |
                        win[(cy*16 + dy)*WIN_W + (cx*8 + dx)][7]  |
                        win[(cy*16 + dy)*WIN_W + (cx*8 + dx)][3]) ? "#" : ".");
        $write("\n");
      end
      $fflush();
    end
  endtask

  int h_period, h_low, v_period, v_low;
  int de_count, lit_count, x_count;
  int green_count, cyan_count, amber_count, white_count;
  int frame_green, frame_cyan, frame_amber, frame_white;
  int frame_lit;
  int glyph_acpu, glyph_term;

  initial begin
    // Reset through several SoC clocks, then release.
    repeat (8) @(posedge clk);
    rst = 1'b0;

    while (!vid_ready)
      @(posedge vid_clk);
    $display("TB: VGA video ready"); $fflush();
    wait_frames(2);

    // ---- ACPU/print page: write GOST A, B, C and a newline -------------
    print_byte(8'h20);                  // GOST 'A'
    print_byte(8'h21);                  // GOST 'B'
    print_byte(8'h36);                  // GOST 'C'
    print_byte(8'hFE);                  // end of line
    while (!print_idle)
      @(posedge vid_clk);
    wait_frames(2);

    capture_frame(de_count, lit_count, x_count,
                  green_count, cyan_count, amber_count, white_count);
    $display("TB: ACPU page=%0d de=%0d lit=%0d green=%0d cyan=%0d amber=%0d white=%0d X=%0d",
             dut.u_ui.page_q, de_count, lit_count, green_count,
             cyan_count, amber_count, white_count, x_count); $fflush();
    chk(dut.u_ui.page_q == 2'd0, "ACPU page selected after reset");
    chk(de_count == H_VISIBLE * V_VISIBLE, "ACPU frame DE equals the visible area");
    chk(green_count > 0, "ACPU frame contains green text pixels");
    chk(lit_count > 0, "ACPU frame contains nonzero RGB pixels");
    chk(x_count == 0, "no X on the VGA pixel stream");
    glyph_acpu = glyph_lit(2, 0);       // text row 0 = character row 2
    chk(glyph_acpu > 0, "ACPU first text cell has a visible glyph");
    print_glyph(2, 0);
    print_window_ascii();

    // ---- UART F2 -> TERM page, type "Hi" -------------------------------
    uart_ss3(8'h51);                    // ESC O Q -> F2
    repeat (20) @(posedge clk);
    $display("TB: after F2 page=%0d", dut.u_ui.page_q); $fflush();
    chk(dut.u_ui.page_q == 2'd1, "UART F2 selects TERM page");
    wait_frames(2);
    uart_send("H");
    uart_send("i");
    while (!term_idle)
      @(posedge vid_clk);
    wait_frames(2);

    capture_frame(de_count, lit_count, x_count,
                  frame_green, frame_cyan, frame_amber, frame_white);
    frame_lit = lit_count;
    $display("TB: TERM page=%0d de=%0d lit=%0d green=%0d cyan=%0d amber=%0d white=%0d X=%0d",
             dut.u_ui.page_q, de_count, frame_lit, frame_green,
             frame_cyan, frame_amber, frame_white, x_count); $fflush();
    chk(dut.u_ui.page_q == 2'd1, "TERM page remains selected after typing");
    chk(frame_cyan > 0, "TERM frame contains cyan terminal text pixels");
    chk(x_count == 0, "no X on the TERM VGA pixel stream");
    glyph_term = glyph_lit(2, 0);
    chk(glyph_term > 0, "TERM first text cell has a visible glyph");
    print_glyph(2, 0);

    // ---- Dock key next -> DEBUG page -----------------------------------
    key_press(0);                       // key_i[0] next: 1 -> 2
    $display("TB: after next key page=%0d", dut.u_ui.page_q); $fflush();
    chk(dut.u_ui.page_q == 2'd2, "Dock next key selects DEBUG page");
    wait_frames(2);
    capture_frame(de_count, lit_count, x_count,
                  frame_green, frame_cyan, frame_amber, frame_white);
    $display("TB: DEBUG page=%0d de=%0d lit=%0d green=%0d cyan=%0d amber=%0d white=%0d X=%0d",
             dut.u_ui.page_q, de_count, lit_count, frame_green,
             frame_cyan, frame_amber, frame_white, x_count); $fflush();
    chk(frame_amber > 0, "DEBUG frame contains amber debug text pixels");
    chk(x_count == 0, "no X on the DEBUG VGA pixel stream");

    // ---- Dock key previous -> TERM page, then UART F1 -> ACPU ----------
    key_press(1);                       // key_i[1] previous: 2 -> 1
    $display("TB: after previous key page=%0d", dut.u_ui.page_q); $fflush();
    chk(dut.u_ui.page_q == 2'd1, "Dock previous key returns to TERM page");
    uart_ss3(8'h50);                    // ESC O P -> F1
    repeat (20) @(posedge clk);
    $display("TB: after F1 page=%0d", dut.u_ui.page_q); $fflush();
    chk(dut.u_ui.page_q == 2'd0, "UART F1 returns to ACPU page");

    // ---- Timing on the actual 12-bit VGA port --------------------------
    measure_hsync(h_period, h_low);
    measure_vsync(v_period, v_low);
    $display("TB: hsync period=%0d low=%0d; vsync period=%0d low=%0d",
             h_period, h_low, v_period, v_low); $fflush();
    chk(h_period == H_TOTAL, "hsync period equals H_TOTAL pixel clocks");
    chk(h_low == H_SYNC, "hsync low width is H_SYNC pixel clocks");
    chk(v_period == H_TOTAL * V_TOTAL, "vsync period equals H_TOTAL*V_TOTAL pixel clocks");
    chk(v_low == H_TOTAL * V_SYNC, "vsync low width is V_SYNC lines");
    chk((v_period / h_period) == V_TOTAL, "vsync period equals V_TOTAL lines");
    chk((v_low / h_period) == V_SYNC, "vsync low width is V_SYNC lines");

    if (failures == 0) begin
      $display("TB_BESM6_TANG_VGA_BOARD PASS"); $fflush();
    end else begin
      $display("TB_BESM6_TANG_VGA_BOARD FAIL (%0d checks)", failures); $fflush();
    end
    $finish;
  end

  initial begin
    #300_000_000;
    $display("TB_BESM6_TANG_VGA_BOARD FAIL: timeout"); $fflush();
    $finish;
  end
endmodule

`endif  // TB_BESM6_TANG_VGA_BOARD_SV
