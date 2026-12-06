// Standalone Icarus testbench for besm6_video_text in WIDE128 mode.
//
// WIDE128=1 is the 128x48 grid of 5x10 cells at 640x480.  A fast instance
// (reduced visible area) exercises the АЦПУ 128-character record, terminal
// wrap/scroll, status and debug text.  A second instance uses the real
// 640x480@60 timing and captures the actual pixel stream for the first text
// row, proving that all 128 cells (640 pixels) are rendered and that the
// last cell is not truncated.
//
// Transcript tags are plain text for tests/test_besm6_video_text_wide.py.
`ifndef TB_BESM6_VIDEO_TEXT_WIDE_SV
`define TB_BESM6_VIDEO_TEXT_WIDE_SV

module tb_besm6_video_text_wide;
  import besm6_video_pkg::*;

  function automatic logic [15:0] fb_cell(input logic [11:0] s);
    fb_cell = {s[11], s[10], 4'b0, s[9:8], s[7:0]};
  endfunction

  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic rst_fast = 1'b1;
  logic rst_real = 1'b1;

  logic [31:0] clk_hz_fast = 32'd100;
  logic [31:0] clk_hz_real = 32'd25175000;

  logic [1:0]  page_fast = 2'd0;
  logic [7:0]  print_char_fast = 8'h00;
  logic        print_we_fast = 1'b0;
  logic [7:0]  term_char_fast = 8'h00;
  logic        term_we_fast = 1'b0;
  logic [63:0] retired_fast = 64'd0;
  logic [63:0] cycles_fast = 64'd0;
  logic        core_mode_fast = 1'b0;
  logic        halt_fast = 1'b0;
  logic        trap_fast = 1'b0;
  logic        sd_ok_fast = 1'b0;
  logic        fat_ok_fast = 1'b0;
  besm6_video_dbg_t dbg_fast;
  logic [574:0] dbg_fast_flat;

  logic [1:0]  page_real = 2'd0;
  logic [7:0]  print_char_real = 8'h00;
  logic        print_we_real = 1'b0;
  logic [7:0]  term_char_real = 8'h00;
  logic        term_we_real = 1'b0;
  logic [63:0] retired_real = 64'h0123456789ABCDEF;
  logic [63:0] cycles_real = 64'hFEDCBA9876543210;
  logic        core_mode_real = 1'b1;
  logic        halt_real = 1'b0;
  logic        trap_real = 1'b0;
  logic        sd_ok_real = 1'b1;
  logic        fat_ok_real = 1'b1;
  besm6_video_dbg_t dbg_real;
  logic [574:0] dbg_real_flat;

  logic        pclk_fast, hs_fast, vs_fast, de_fast;
  logic [23:0] rgb_fast;
  logic        pclk_real, hs_real, vs_real, de_real;
  logic [23:0] rgb_real;

  // Reduced visible area for the functional instance.  The renderer still
  // writes the full 128x48 framebuffer; only the scanned window is small.
  besm6_video_text #(
    .H_VISIBLE(64), .H_FRONT(4), .H_SYNC(8), .H_BACK(4),
    .V_VISIBLE(48), .V_FRONT(4), .V_SYNC(2), .V_BACK(120),
    .CLK_HZ(25175000), .WIDE128(1'b1), .COMPACT_PAGES(1'b0)
  ) dut_fast (
    .clk(clk), .rst(rst_fast), .clk_hz_i(clk_hz_fast),
    .page_sel_i(page_fast),
    .print_char_i(print_char_fast), .print_we_i(print_we_fast),
    .term_char_i(term_char_fast), .term_we_i(term_we_fast),
    .retired_i(retired_fast), .cycles_i(cycles_fast),
    .core_mode_i(core_mode_fast), .halt_i(halt_fast), .trap_i(trap_fast),
    .sd_ok_i(sd_ok_fast), .fat_ok_i(fat_ok_fast),
    .dbg_i(dbg_fast_flat),
    .pclk(pclk_fast), .hsync(hs_fast), .vsync(vs_fast), .de(de_fast),
    .rgb(rgb_fast)
  );

  besm6_video_text #(
    .WIDE128(1'b1), .COMPACT_PAGES(1'b0)
  ) dut_real (
    .clk(clk), .rst(rst_real), .clk_hz_i(clk_hz_real),
    .page_sel_i(page_real),
    .print_char_i(print_char_real), .print_we_i(print_we_real),
    .term_char_i(term_char_real), .term_we_i(term_we_real),
    .retired_i(retired_real), .cycles_i(cycles_real),
    .core_mode_i(core_mode_real), .halt_i(halt_real), .trap_i(trap_real),
    .sd_ok_i(sd_ok_real), .fat_ok_i(fat_ok_real),
    .dbg_i(dbg_real_flat),
    .pclk(pclk_real), .hsync(hs_real), .vsync(vs_real), .de(de_real),
    .rgb(rgb_real)
  );

  assign dbg_fast_flat = dbg_fast;
  assign dbg_real_flat = dbg_real;

  // Pixel-position delay: rgb_real/de_real are two clocks behind hc/vc.
  logic [11:0] hc_tb_d1, hc_tb_d2, vc_tb_d1, vc_tb_d2;
  always_ff @(posedge clk) begin
    if (rst_real) begin
      hc_tb_d1 <= 12'd0; hc_tb_d2 <= 12'd0;
      vc_tb_d1 <= 12'd0; vc_tb_d2 <= 12'd0;
    end else begin
      hc_tb_d1 <= dut_real.hc; hc_tb_d2 <= hc_tb_d1;
      vc_tb_d1 <= dut_real.vc; vc_tb_d2 <= vc_tb_d1;
    end
  end

  // Standalone font instance used for the 5x10 glyph capture.
  logic [7:0] cap_code;
  logic [3:0] cap_row;
  logic [7:0] cap_bitmap;

  besm6_font5x10 u_cap_font (
    .code  (cap_code),
    .row   (cap_row),
    .bitmap(cap_bitmap)
  );

  task automatic tick();
    @(posedge clk);
    #1;
  endtask

  task automatic print_fast(input logic [7:0] c);
    @(negedge clk);
    print_char_fast = c;
    print_we_fast = 1'b1;
    @(posedge clk);
    #1;
    print_we_fast = 1'b0;
  endtask

  task automatic term_fast(input logic [7:0] c);
    @(negedge clk);
    term_char_fast = c;
    term_we_fast = 1'b1;
    @(posedge clk);
    #1;
    term_we_fast = 1'b0;
  endtask

  task automatic print_real(input logic [7:0] c);
    @(negedge clk);
    print_char_real = c;
    print_we_real = 1'b1;
    @(posedge clk);
    #1;
    print_we_real = 1'b0;
  endtask

  task automatic wait_fast_frame();
    while (dut_fast.rnd_active) tick();
    wait (dut_fast.rnd_active);
    while (dut_fast.rnd_active) tick();
    repeat (3) tick();
  endtask

  task automatic wait_real_frame();
    while (dut_real.rnd_active) tick();
    wait (dut_real.rnd_active);
    while (dut_real.rnd_active) tick();
    repeat (3) tick();
  endtask

  task automatic dump_fb(input string tag, input int first_row, input int rows);
    for (int r = first_row; r < first_row + rows; r = r + 1) begin
      $write("WFB %s %0d ", tag, r);
      for (int c = 0; c < 128; c = c + 1)
        $write("%04x", fb_cell(dut_fast.fb[r * 128 + c]));
      $write("\n");
    end
  endtask

  task automatic dump_real_fb(input string tag, input int first_row, input int rows);
    for (int r = first_row; r < first_row + rows; r = r + 1) begin
      $write("WRFB %s %0d ", tag, r);
      for (int c = 0; c < 128; c = c + 1)
        $write("%04x", fb_cell(dut_real.fb[r * 128 + c]));
      $write("\n");
    end
  endtask

  task automatic measure_real_timing();
    integer hlow, hhigh, vlow, de_count, nz, blank_nz, x_count;
    integer cell_idx, lit_cells, line_pix;
    logic [127:0] line_lit;
    logic [7:0]   cap_ch;

    // H low width and full period.
    while (hs_real !== 1'b0) @(posedge clk);
    hlow = 1;
    while (hs_real === 1'b0) begin
      @(posedge clk);
      #1;
      hlow = hlow + 1;
    end
    hhigh = 0;
    while (hs_real === 1'b1) begin
      @(posedge clk);
      #1;
      hhigh = hhigh + 1;
    end
    $display("WTIMING HPERIOD %0d HLOW %0d", hlow + hhigh, hlow);

    // V low width.
    while (vs_real !== 1'b0) @(posedge clk);
    vlow = 1;
    while (vs_real === 1'b0) begin
      @(posedge clk);
      #1;
      vlow = vlow + 1;
    end
    $display("WTIMING VLOW %0d", vlow);

    // One full frame from a vsync falling edge.  The first text row is
    // vc_d2 20..29 (two status rows of 10 pixels); cell = x/5.
    while (vs_real !== 1'b0) @(posedge clk);
    de_count = 0; nz = 0; blank_nz = 0; x_count = 0;
    lit_cells = 0; line_pix = 0; line_lit = 128'd0;
    for (int i = 0; i < 525 * 800; i = i + 1) begin
      @(posedge clk);
      #1;
      if ((^rgb_real) === 1'bx)
        x_count = x_count + 1;
      if (de_real) begin
        de_count = de_count + 1;
        if (rgb_real !== 24'h000000)
          nz = nz + 1;
        if (vc_tb_d2 >= 12'd20 && vc_tb_d2 < 12'd30) begin
          cell_idx = int'(hc_tb_d2) / 5;
          if (cell_idx >= 0 && cell_idx < 128) begin
            if (rgb_real !== 24'h000000) begin
              line_lit[cell_idx] = 1'b1;
              line_pix = line_pix + 1;
            end
          end
        end
      end else begin
        if (rgb_real !== 24'h000000)
          blank_nz = blank_nz + 1;
      end
    end
    for (int c = 0; c < 128; c = c + 1)
      if (line_lit[c]) lit_cells = lit_cells + 1;

    $display("WTIMING DEPER %0d", de_count);
    $display("WPIX NONZERO %0d BLANK_NONZERO %0d X %0d", nz, blank_nz, x_count);
    $display("WLINE CELLS %0d PIXELS %0d", lit_cells, line_pix);
    $write("WLINE_LIT ");
    for (int c = 0; c < 128; c = c + 1)
      $write("%0d", line_lit[c]);
    $write("\n");
    $display("WLINE_LAST_CELL_X 635");
    $display("WLINE_LAST_CELL_LIT %0d", line_lit[127]);

    // 5x10 glyph capture for the first character ('0') of the text row.
    cap_ch = dut_real.fb[2 * 128 + 0][7:0];
    $display("WGLYPH CODE %02x", cap_ch);
    cap_code = cap_ch;
    for (int r = 0; r < 10; r = r + 1) begin
      cap_row = 4'(r);
      #1;
      $write("WGLYPH|");
      for (int b = 4; b >= 0; b = b - 1)
        $write("%0d", cap_bitmap[b]);
      $write("\n");
    end
  endtask

  integer errors = 0;

  initial begin
    dbg_fast = '0;
    dbg_real = '0;
    repeat (4) tick();
    rst_fast = 1'b0;
    rst_real = 1'b0;

    wait (dut_fast.page_ready);
    wait_fast_frame();

    // 1. ACPU: a 128-character record must fill one row and stop there.
    page_fast = 2'd0;
    for (int i = 0; i < 128; i = i + 1)
      print_fast(8'(i % 10));            // GOST 0..9 -> ASCII '0'..'9'
    print_fast(8'hFE);
    wait_fast_frame();
    dump_fb("ACPU128", 2, 2);
    $display("WSTATE ROW=%0d COL=%0d WRAPPED=%0b",
             dut_fast.row0, dut_fast.col0, dut_fast.p0_wrapped);

    // 2. The next short record starts on the following row, not after a
    //    blank line left by the exact-fill wrap.
    print_fast(8'h20);                   // 'A'
    print_fast(8'hFE);
    wait_fast_frame();
    dump_fb("ACPU_NEXT", 2, 2);

    // 3. TERM: wrap at 128 columns, not 80.
    page_fast = 2'd1;
    term_fast(8'h0C);
    for (int i = 0; i < 128; i = i + 1)
      term_fast("X");
    term_fast("Y");
    wait_fast_frame();
    dump_fb("TERM_WRAP", 2, 2);

    // 4. TERM: 46 full lines, then one more character scrolls the ring.
    term_fast(8'h0C);
    for (int r = 0; r < 46; r = r + 1) begin
      term_fast(8'h41 + r[7:0]);
      for (int c = 1; c < 128; c = c + 1)
        term_fast(".");
    end
    term_fast("Z");
    wait_fast_frame();
    dump_fb("SCROLL", 2, 2);
    dump_fb("SCROLL_LAST", 47, 1);
    $display("WSCROLL_STATE TOP=%0d ROW=%0d COL=%0d",
             dut_fast.top1, dut_fast.row1, dut_fast.col1);

    // 5. Status formatting on the 128-column bar.
    retired_fast = 64'h1122334455667788;
    cycles_fast  = 64'h99AABBCCDDEEFF00;
    core_mode_fast = 1'b1;
    halt_fast = 1'b0;
    trap_fast = 1'b0;
    sd_ok_fast = 1'b1;
    fat_ok_fast = 1'b0;
    page_fast = 2'd0;
    wait_fast_frame();
    dump_fb("STATUS", 0, 2);

    // 6. Debug page.
    dbg_fast.a = 48'h0123456789AB;
    dbg_fast.y = 48'hFEDCBA987654;
    dbg_fast.k = 48'h00000000000A;
    dbg_fast.h = 48'h0000000000F5;
    dbg_fast.opcode = 48'h123456789ABC;
    dbg_fast.pte = 48'h00000000BEEF;
    dbg_fast.m = {15'd15, 15'd14, 15'd13, 15'd12, 15'd11,
                  15'd10, 15'd9, 15'd8, 15'd7, 15'd6,
                  15'd5, 15'd4, 15'd3, 15'd2, 15'd1};
    dbg_fast.pc = 15'h1234;
    dbg_fast.r = 6'h2A;
    dbg_fast.irq = 6'h05;
    dbg_fast.stage = 3'h3;
    dbg_fast.c_o = 15'h1234;
    dbg_fast.c_active = 1'b1;
    dbg_fast.mmu_fault = 1'b1;
    halt_fast = 1'b0;
    trap_fast = 1'b1;
    page_fast = 2'd2;
    wait_fast_frame();
    dump_fb("DEBUG", 2, 40);

    // 7. Terminal cursor.
    page_fast = 2'd1;
    term_fast(8'h0C);
    for (int i = 0; i < 5; i = i + 1)
      term_fast("X");
    wait_fast_frame();
    $display("WCURSOR ROW=%0d COL=%0d CELL=%04x",
             dut_fast.row1, dut_fast.col1,
             fb_cell(dut_fast.fb[(2 + dut_fast.row1) * 128 + dut_fast.col1]));
    dump_fb("CURSOR_ROW", 2, 1);

    // 8. Real 640x480 timing, 128-character line and pixel capture.
    rst_real = 1'b1;
    repeat (4) tick();
    rst_real = 1'b0;
    wait (dut_real.page_ready);
    wait_real_frame();
    page_real = 2'd0;
    for (int i = 0; i < 128; i = i + 1)
      print_real(8'(i % 10));
    print_real(8'hFE);
    wait_real_frame();
    dump_real_fb("REAL128", 2, 2);
    measure_real_timing();

    if (errors == 0)
      $display("TB_BESM6_VIDEO_TEXT_WIDE DONE errors=0");
    else
      $display("TB_BESM6_VIDEO_TEXT_WIDE DONE errors=%0d", errors);
    $finish;
  end

endmodule

`endif  // TB_BESM6_VIDEO_TEXT_WIDE_SV

