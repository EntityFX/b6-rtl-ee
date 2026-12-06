// Directed long-output testbench for the 128x48 ACPU page.
//
// The АЦПУ page is a 46-row circular ring.  This bench feeds 60 full records,
// so 14 records must roll off before the visible page.  It dumps the whole
// visible text area and the ring state so tests/test_besm6_video_text_scroll.py
// can prove the retained depth (46 rows) and the last-line behaviour.
//
// Simulation-only: no board, VGA PHY or timing sign-off is implied.
`ifndef TB_BESM6_VIDEO_TEXT_SCROLL_SV
`define TB_BESM6_VIDEO_TEXT_SCROLL_SV

module tb_besm6_video_text_scroll;
  import besm6_video_pkg::*;

  localparam int LINES = 60;

  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic rst = 1'b1;
  logic [31:0] clk_hz = 32'd100;
  logic [1:0]  page_sel = 2'd0;
  logic [7:0]  print_char = 8'h00;
  logic        print_we = 1'b0;
  logic [7:0]  term_char = 8'h00;
  logic        term_we = 1'b0;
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
    .CLK_HZ(25175000), .WIDE128(1'b1), .COMPACT_PAGES(1'b0)
  ) dut (
    .clk(clk), .rst(rst), .clk_hz_i(clk_hz),
    .page_sel_i(page_sel),
    .print_char_i(print_char), .print_we_i(print_we),
    .term_char_i(term_char), .term_we_i(term_we),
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
    line = $sformatf("MONSYS LINE %02d", n);
    print_text(line);
    if (eol)
      print_byte(8'hFE);
  endtask

  task automatic wait_frame();
    while (dut.rnd_active) tick();
    wait (dut.rnd_active);
    while (dut.rnd_active) tick();
    repeat (3) tick();
  endtask

  task automatic dump_rows(input string tag, input int first_row, input int rows);
    for (int r = first_row; r < first_row + rows; r = r + 1) begin
      $write("LONGFB %s %0d ", tag, r);
      for (int c = 0; c < 128; c = c + 1)
        $write("%04x", dut.fb[r * 128 + c]);
      $write("\n");
    end
  endtask

  initial begin
    dbg = '0;
    repeat (4) tick();
    rst = 1'b0;
    wait (dut.page_ready);
    wait_frame();

    page_sel = 2'd0;
    for (int n = 0; n < LINES; n = n + 1)
      print_record(n, n < (LINES - 1));
    wait_frame();

    dump_rows("LONG", 2, 46);
    $display("LONGSTATE TOP=%0d ROW=%0d COL=%0d WRAPPED=%0b",
             dut.top0, dut.row0, dut.col0, dut.p0_wrapped);
    $write("LONGTOP_LINE ");
    for (int c = 0; c < 128; c = c + 1)
      $write("%02x", dut.fb[2 * 128 + c][7:0]);
    $write("\n");
    $write("LONGBOTTOM_LINE ");
    for (int c = 0; c < 128; c = c + 1)
      $write("%02x", dut.fb[47 * 128 + c][7:0]);
    $write("\n");
    $display("TB_BESM6_VIDEO_TEXT_SCROLL DONE errors=0");
    $finish;
  end

endmodule

`endif  // TB_BESM6_VIDEO_TEXT_SCROLL_SV
