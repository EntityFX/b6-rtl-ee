// Standalone Icarus testbench for besm6_video_text.
//
// Two instances share a clock:
//   * dut_fast uses reduced timing parameters so the functional tests can
//     inspect the canonical framebuffer after a few thousand cycles.  The
//     character geometry and renderer are the same as production.
//   * dut_real uses the default 640x480@60 timing for hsync/vsync/de and pixel
//     stream checks.
//
// The framebuffer is read hierarchically.  Every harness line is plain text so
// tests/test_besm6_video_text.py can assert on it without a VCD.
`ifndef TB_BESM6_VIDEO_TEXT_SV
`define TB_BESM6_VIDEO_TEXT_SV

module tb_besm6_video_text;
  import besm6_video_pkg::*;

  // The DUT stores the 12 bits the scan reads; expand to the legacy 16-bit
  // cell layout for the transcript assertions.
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

  besm6_video_text #(
    .H_VISIBLE(64), .H_FRONT(4), .H_SYNC(8), .H_BACK(4),
    .V_VISIBLE(32), .V_FRONT(4), .V_SYNC(2), .V_BACK(42),
    .CLK_HZ(25175000)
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

  besm6_video_text dut_real (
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

  integer errors = 0;

  assign dbg_fast_flat = dbg_fast;
  assign dbg_real_flat = dbg_real;

  task automatic fast_tick();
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

  // Wait for a complete framebuffer render pass that starts after this call.
  task automatic wait_fast_frame();
    while (dut_fast.rnd_active) fast_tick();
    wait (dut_fast.rnd_active);
    while (dut_fast.rnd_active) fast_tick();
    repeat (3) fast_tick();
  endtask

  task automatic wait_real_frame();
    while (dut_real.rnd_active) fast_tick();
    wait (dut_real.rnd_active);
    while (dut_real.rnd_active) fast_tick();
    repeat (3) fast_tick();
  endtask

  task automatic dump_fb(input string tag, input int first_row, input int rows);
    for (int r = first_row; r < first_row + rows; r = r + 1) begin
      $write("FB %s %0d ", tag, r);
      for (int c = 0; c < 80; c = c + 1)
        $write("%04x", fb_cell(dut_fast.fb[r * 80 + c]));
      $write("\n");
    end
  endtask

  task automatic dump_real_fb(input string tag, input int first_row, input int rows);
    for (int r = first_row; r < first_row + rows; r = r + 1) begin
      $write("RFB %s %0d ", tag, r);
      for (int c = 0; c < 80; c = c + 1)
        $write("%04x", fb_cell(dut_real.fb[r * 80 + c]));
      $write("\n");
    end
  endtask

  task automatic measure_real_timing();
    integer hlow, hhigh, vlow, de_count, nz, blank_nz, x_count;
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
    $display("TIMING HPERIOD %0d HLOW %0d", hlow + hhigh, hlow);

    // V low width.
    while (vs_real !== 1'b0) @(posedge clk);
    vlow = 1;
    while (vs_real === 1'b0) begin
      @(posedge clk);
      #1;
      vlow = vlow + 1;
    end
    $display("TIMING VLOW %0d", vlow);

    // One full frame from a vsync falling edge: count DE and non-black pixels.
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
    $display("TIMING DEPER %0d", de_count);
    $display("PIX NONZERO %0d BLANK_NONZERO %0d X %0d", nz, blank_nz, x_count);
  endtask

  initial begin
    dbg_fast = '0;
    dbg_real = '0;
    repeat (4) fast_tick();
    rst_fast = 1'b0;
    rst_real = 1'b0;

    wait (dut_fast.page_ready);
    wait_fast_frame();

    // 1. ACPU page: GOST transliteration, line feed, newline.
    page_fast = 2'd0;
    print_fast(8'h20);   // GOST A
    print_fast(8'h21);   // GOST B
    print_fast(8'hFE);   // end of record
    print_fast(8'h22);   // GOST V
    print_fast(8'h23);   // GOST G
    wait_fast_frame();
    dump_fb("ACPU", 2, 2);

    // 2. Terminal page: 80-column wrap.
    page_fast = 2'd1;
    for (int i = 0; i < 80; i = i + 1)
      term_fast("A");
    term_fast("B");
    wait_fast_frame();
    dump_fb("WRAP", 2, 2);

    // 3. Terminal page: form feed, then 28 full lines and one more character.
    term_fast(8'h0C);
    for (int r = 0; r < 28; r = r + 1) begin
      term_fast(8'h41 + r[7:0]);
      for (int c = 1; c < 80; c = c + 1)
        term_fast(".");
    end
    term_fast("Z");
    wait_fast_frame();
    dump_fb("SCROLL", 2, 2);
    dump_fb("SCROLL_LAST", 29, 1);
    $display("SCROLL_STATE TOP=%0d ROW=%0d COL=%0d",
             dut_fast.top1, dut_fast.row1, dut_fast.col1);

    // 4. Page switch preserves both pages.
    page_fast = 2'd0;
    wait_fast_frame();
    dump_fb("P0_AGAIN", 2, 2);
    page_fast = 2'd1;
    wait_fast_frame();
    dump_fb("P1_AGAIN", 2, 1);

    // 5. Status formatting.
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

    // 6. CPI divider: 2770 cycles / 1000 retired = 2.
    retired_fast = 64'd1000;
    cycles_fast  = 64'd2770;
    clk_hz_fast  = 32'd100;
    repeat (300) fast_tick();
    wait_fast_frame();
    dump_fb("CPI", 0, 1);

    // 7. Debug page.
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

    // 8. Terminal cursor attribute at the current cursor position.
    page_fast = 2'd1;
    term_fast(8'h0C);
    for (int i = 0; i < 5; i = i + 1)
      term_fast("X");
    wait_fast_frame();
    $display("CURSOR ROW=%0d COL=%0d CELL=%04x",
             dut_fast.row1, dut_fast.col1,
             fb_cell(dut_fast.fb[(2 + dut_fast.row1) * 80 + dut_fast.col1]));
    dump_fb("CURSOR_ROW", 2, 1);

    // 9. Real 640x480 timing and pixel stream.
    rst_real = 1'b1;
    repeat (4) fast_tick();
    rst_real = 1'b0;
    wait (dut_real.page_ready);
    wait_real_frame();
    print_real(8'h20);   // A on the ACPU page
    print_real(8'h21);   // B
    print_real(8'hFE);
    print_real(8'h22);
    print_real(8'h23);
    wait_real_frame();
    dump_real_fb("REAL", 2, 2);
    measure_real_timing();

    if (errors == 0)
      $display("TB_BESM6_VIDEO_TEXT DONE errors=0");
    else
      $display("TB_BESM6_VIDEO_TEXT DONE errors=%0d", errors);
    $finish;
  end

endmodule

`endif  // TB_BESM6_VIDEO_TEXT_SV
