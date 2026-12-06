// Standalone Icarus testbench for besm6_video_text in COMPACT_PAGES mode.
//
// A fast instance exercises the shared 24-row page, page switching, scroll,
// status and debug rendering.  A second instance uses the real 640x480 timing
// for hsync/vsync/de and pixel-stream checks.  Framebuffer rows are printed as
// 16-bit cells for tests/test_besm6_video_text_compact.py.
`ifndef TB_BESM6_VIDEO_TEXT_COMPACT_SV
`define TB_BESM6_VIDEO_TEXT_COMPACT_SV

module tb_besm6_video_text_compact;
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

  logic pclk_fast, hs_fast, vs_fast, de_fast;
  logic [23:0] rgb_fast;
  logic pclk_real, hs_real, vs_real, de_real;
  logic [23:0] rgb_real;

  besm6_video_text #(
    .H_VISIBLE(64), .H_FRONT(4), .H_SYNC(8), .H_BACK(4),
    .V_VISIBLE(32), .V_FRONT(4), .V_SYNC(2), .V_BACK(42),
    .CLK_HZ(25175000), .COMPACT_PAGES(1'b1)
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
    .COMPACT_PAGES(1'b1)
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
      $write("CFB %s %0d ", tag, r);
      for (int c = 0; c < 80; c = c + 1)
        $write("%04x", fb_cell(dut_fast.fb[r * 80 + c]));
      $write("\n");
    end
  endtask

  task automatic dump_real_fb(input string tag, input int first_row, input int rows);
    for (int r = first_row; r < first_row + rows; r = r + 1) begin
      $write("CRFB %s %0d ", tag, r);
      for (int c = 0; c < 80; c = c + 1)
        $write("%04x", fb_cell(dut_real.fb[r * 80 + c]));
      $write("\n");
    end
  endtask

  task automatic measure_real_timing();
    integer hlow, hhigh, vlow, de_count, nz, blank_nz, x_count;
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
    $display("CTIMING HPERIOD %0d HLOW %0d", hlow + hhigh, hlow);

    while (vs_real !== 1'b0) @(posedge clk);
    vlow = 1;
    while (vs_real === 1'b0) begin
      @(posedge clk);
      #1;
      vlow = vlow + 1;
    end
    $display("CTIMING VLOW %0d", vlow);

    while (vs_real !== 1'b0) @(posedge clk);
    de_count = 0; nz = 0; blank_nz = 0; x_count = 0;
    for (int i = 0; i < 525 * 800; i = i + 1) begin
      @(posedge clk);
      #1;
      if ((^rgb_real) === 1'bx)
        x_count = x_count + 1;
      if (de_real) begin
        de_count = de_count + 1;
        if (rgb_real !== 24'h000000)
          nz = nz + 1;
      end else begin
        if (rgb_real !== 24'h000000)
          blank_nz = blank_nz + 1;
      end
    end
    $display("CTIMING DEPER %0d", de_count);
    $display("CPIX NONZERO %0d BLANK_NONZERO %0d X %0d", nz, blank_nz, x_count);
  endtask

  initial begin
    dbg_fast = '0;
    dbg_real = '0;
    repeat (4) tick();
    rst_fast = 1'b0;

    wait (dut_fast.page_ready);
    wait_fast_frame();

    // Page 0 ACPU.
    page_fast = 2'd0;
    print_fast(8'h20);
    print_fast(8'h21);
    print_fast(8'hFE);
    print_fast(8'h22);
    print_fast(8'h23);
    wait_fast_frame();
    dump_fb("ACPU", 2, 2);

    // Page 0 -> 1 clears the shared page; terminal writes are visible.
    page_fast = 2'd1;
    wait_fast_frame();
    dump_fb("SWITCH_CLEAR", 2, 1);
    term_fast("H");
    term_fast("e");
    term_fast("l");
    term_fast("l");
    term_fast("o");
    wait_fast_frame();
    dump_fb("TERM", 2, 1);

    // Debug -> terminal preserves the active shared page.
    page_fast = 2'd2;
    wait_fast_frame();
    page_fast = 2'd1;
    wait_fast_frame();
    dump_fb("PRESERVE", 2, 1);

    // 24 full terminal lines, then one more character: scroll.
    term_fast(8'h0C);
    for (int r = 0; r < 24; r = r + 1) begin
      term_fast(8'h41 + r[7:0]);
      for (int c = 1; c < 80; c = c + 1)
        term_fast(".");
    end
    term_fast("Z");
    wait_fast_frame();
    dump_fb("SCROLL", 2, 2);
    dump_fb("SCROLL_TAIL", 25, 5);
    $display("CSCROLL_STATE TOP=%0d ROW=%0d COL=%0d",
             dut_fast.c_top, dut_fast.c_row, dut_fast.c_col);

    // Status formatting.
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

    // Debug page.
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
    dump_fb("DEBUG", 2, 26);

    // Cursor on the terminal page.
    page_fast = 2'd1;
    term_fast(8'h0C);
    for (int i = 0; i < 5; i = i + 1)
      term_fast("X");
    wait_fast_frame();
    $display("CCURSOR ROW=%0d COL=%0d CELL=%04x",
             dut_fast.c_row, dut_fast.c_col,
             fb_cell(dut_fast.fb[(2 + dut_fast.c_row) * 80 + dut_fast.c_col]));
    dump_fb("CURSOR_ROW", 2, 1);

    // Real compact timing and pixel stream.
    rst_real = 1'b1;
    repeat (4) tick();
    rst_real = 1'b0;
    wait (dut_real.page_ready);
    wait_real_frame();
    print_real(8'h20);
    print_real(8'h21);
    print_real(8'hFE);
    print_real(8'h22);
    print_real(8'h23);
    wait_real_frame();
    dump_real_fb("REAL", 2, 2);
    measure_real_timing();

    $display("TB_BESM6_VIDEO_TEXT_COMPACT DONE");
    $finish;
  end

endmodule

`endif  // TB_BESM6_VIDEO_TEXT_COMPACT_SV

