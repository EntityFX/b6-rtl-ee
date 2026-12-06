// Directed long-output and scrollback testbench for the ACPU page.
//
// Default: 128x48 (46 text rows, 92-row retained ring, 46-row max view).
// Compile with -DTB_SCROLL_80 for 80x30 full mode (28 rows, 56-row ring,
// 28-row max view).
//
// The bench feeds 200 records, then PgUp/PgDn/Home/End exercise the retained
// history while new output arrives.  Tests/test_besm6_video_text_scroll.py
// checks the exact visible records.
//
// Simulation-only: no board, VGA PHY or timing sign-off is implied.
`ifndef TB_BESM6_VIDEO_TEXT_SCROLL_SV
`define TB_BESM6_VIDEO_TEXT_SCROLL_SV

module tb_besm6_video_text_scroll;
  import besm6_video_pkg::*;

`ifdef TB_SCROLL_80
  localparam bit WIDE = 1'b0;
`else
  localparam bit WIDE = 1'b1;
`endif
  localparam int COLS      = WIDE ? 128 : 80;
  localparam int PAGE_ROWS = WIDE ? 46 : 28;
  localparam int DEPTH     = PAGE_ROWS * 2;
  localparam int VIEW_MAX  = DEPTH - PAGE_ROWS;
  localparam int STEP      = (PAGE_ROWS / 2) < 1 ? 1 : (PAGE_ROWS / 2);
  localparam int LINES     = 200;

  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic rst = 1'b1;
  logic [31:0] clk_hz = 32'd100;
  logic [1:0]  page_sel = 2'd0;
  logic [7:0]  print_char = 8'h00;
  logic        print_we = 1'b0;
  logic [7:0]  term_char = 8'h00;
  logic        term_we = 1'b0;
  logic        scroll_pgup = 1'b0;
  logic        scroll_pgdn = 1'b0;
  logic        scroll_home = 1'b0;
  logic        scroll_end = 1'b0;
  logic [63:0] retired = 64'd0;
  logic [63:0] cycles = 64'd0;
  logic        core_mode = 1'b1;
  logic        halt = 1'b0;
  logic        trap = 1'b0;
  logic        sd_ok = 1'b1;
  logic        fat_ok = 1'b1;
  besm6_video_dbg_t dbg;
  logic [574:0] dbg_flat;

  logic pclk, hs, vs, de;
  logic [23:0] rgb;

  besm6_video_text #(
    .H_VISIBLE(64), .H_FRONT(4), .H_SYNC(8), .H_BACK(4),
    .V_VISIBLE(48), .V_FRONT(4), .V_SYNC(2), .V_BACK(120),
    .CLK_HZ(25175000), .WIDE128(WIDE), .COMPACT_PAGES(1'b0),
    .ACPU_HIST_PAGES(2)
  ) dut (
    .clk(clk), .rst(rst), .clk_hz_i(clk_hz),
    .page_sel_i(page_sel),
    .print_char_i(print_char), .print_we_i(print_we),
    .term_char_i(term_char), .term_we_i(term_we),
    .scroll_pgup_i(scroll_pgup), .scroll_pgdn_i(scroll_pgdn),
    .scroll_home_i(scroll_home), .scroll_end_i(scroll_end),
    .retired_i(retired), .cycles_i(cycles),
    .core_mode_i(core_mode), .halt_i(halt), .trap_i(trap),
    .sd_ok_i(sd_ok), .fat_ok_i(fat_ok), .dbg_i(dbg_flat),
    .pclk(pclk), .hsync(hs), .vsync(vs), .de(de), .rgb(rgb)
  );

  assign dbg_flat = dbg;

  task automatic tick();
    @(posedge clk);
    #1;
  endtask

  task automatic print_byte(input logic [7:0] c);
    @(negedge clk);
    print_char = c;
    print_we = 1'b1;
    @(posedge clk);
    #1;
    print_we = 1'b0;
  endtask

  // GOST display-code encoder, same subset as the capture bench.
  function automatic logic [7:0] gost_enc(input logic [7:0] a);
    case (a)
      8'h30: gost_enc = 8'h00; 8'h31: gost_enc = 8'h01;
      8'h32: gost_enc = 8'h02; 8'h33: gost_enc = 8'h03;
      8'h34: gost_enc = 8'h04; 8'h35: gost_enc = 8'h05;
      8'h36: gost_enc = 8'h06; 8'h37: gost_enc = 8'h07;
      8'h38: gost_enc = 8'h08; 8'h39: gost_enc = 8'h09;
      8'h20: gost_enc = 8'h0F;
      8'h41: gost_enc = 8'h20; 8'h42: gost_enc = 8'h21;
      8'h43: gost_enc = 8'h36; 8'h44: gost_enc = 8'h24;
      8'h45: gost_enc = 8'h25; 8'h46: gost_enc = 8'h34;
      8'h47: gost_enc = 8'h23; 8'h49: gost_enc = 8'h28;
      8'h4C: gost_enc = 8'h2B; 8'h4D: gost_enc = 8'h2C;
      8'h4E: gost_enc = 8'h2D; 8'h4F: gost_enc = 8'h2E;
      8'h53: gost_enc = 8'h31; 8'h59: gost_enc = 8'h3A;
      default: gost_enc = 8'h0F;
    endcase
  endfunction

  task automatic print_text(input string s);
    for (int i = 0; i < s.len(); i = i + 1)
      print_byte(gost_enc(s[i]));
  endtask

  task automatic print_record(input int n, input logic eol);
    string line;
    line = $sformatf("MONSYS LINE %03d", n);
    print_text(line);
    if (eol)
      print_byte(8'hFE);
  endtask

  task automatic press_pgup;
    @(negedge clk); scroll_pgup = 1'b1;
    @(posedge clk); #1; scroll_pgup = 1'b0;
  endtask

  task automatic press_pgdn;
    @(negedge clk); scroll_pgdn = 1'b1;
    @(posedge clk); #1; scroll_pgdn = 1'b0;
  endtask

  task automatic press_home;
    @(negedge clk); scroll_home = 1'b1;
    @(posedge clk); #1; scroll_home = 1'b0;
  endtask

  task automatic press_end;
    @(negedge clk); scroll_end = 1'b1;
    @(posedge clk); #1; scroll_end = 1'b0;
  endtask

  task automatic wait_frame();
    while (dut.rnd_active) tick();
    wait (dut.rnd_active);
    while (dut.rnd_active) tick();
    repeat (3) tick();
  endtask

  task automatic dump_rows(input string tag);
    for (int r = 2; r < 2 + PAGE_ROWS; r = r + 1) begin
      $write("LONGFB %s %0d ", tag, r);
      for (int c = 0; c < COLS; c = c + 1)
        $write("%04x", dut.fb[r * COLS + c]);
      $write("\n");
    end
  endtask

  task automatic dump_state(input string tag);
    $display("LONGSTATE %s TOP=%0d VIEW=%0d HIST=%0d ROW=%0d COL=%0d",
             tag, dut.top0, dut.p0_view, dut.p0_hist,
             dut.row0, dut.col0);
  endtask

  initial begin
    dbg = '0;
    repeat (4) tick();
    rst = 1'b0;
    wait (dut.page_ready);
    wait_frame();

    $display("LONGGEOM WIDE=%0d COLS=%0d DEPTH=%0d VIEWMAX=%0d PAGE=%0d STEP=%0d",
             WIDE, COLS, DEPTH, VIEW_MAX, PAGE_ROWS, STEP);

    page_sel = 2'd0;
    for (int n = 0; n < LINES; n = n + 1)
      print_record(n, n < (LINES - 1));
    wait_frame();
    dump_rows("NEWEST");
    dump_state("NEWEST");

    // PgUp steps half a screen: view = 23 at 128x48.
    press_pgup;
    wait_frame();
    dump_rows("PGUP1");
    dump_state("PGUP1");

    // PgDn from half-page view returns to the newest window.
    press_pgdn;
    wait_frame();
    dump_rows("PGDN");
    dump_state("PGDN");

    // Back to the half-page view before testing freeze-on-new-output.
    press_pgup;
    wait_frame();
    dump_state("PGUP2");

    // New output while offset must freeze the viewed window: one FE scroll
    // increments view by one and leaves the same records visible.
    print_byte(8'hFE);
    print_record(200, 1'b0);
    wait_frame();
    dump_rows("FREEZE");
    dump_state("FREEZE");

    // Home = oldest retained window.
    press_home;
    wait_frame();
    dump_rows("HOME");
    dump_state("HOME");

    // Feed ten more records: the oldest history rows roll off.
    for (int n = 201; n < 211; n = n + 1) begin
      print_byte(8'hFE);
      print_record(n, 1'b0);
    end
    wait_frame();
    dump_rows("MORE");
    dump_state("MORE");

    // End returns to the newest window.
    press_end;
    wait_frame();
    dump_rows("END");
    dump_state("END");

    $display("TB_BESM6_VIDEO_TEXT_SCROLL DONE errors=0");
    $finish;
  end

endmodule

`endif  // TB_BESM6_VIDEO_TEXT_SCROLL_SV
