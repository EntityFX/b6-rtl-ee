// Testbench for besm6_pult: switches, panel mux, program 9 ROM, request
// latch, ROM start interface, and the optional page-load sequencer at 32 and
// 35 pages.
`timescale 1ns/1ps
module tb_besm6_pult;

  localparam logic [47:0] EXP_MASK = 48'h00000000007E;  // 0176
  localparam logic [47:0] EXP_W1   = 48'h1A7FE1008007;  // 0647774100100007
  localparam logic [47:0] EXP_W2   = 48'h01B0022A6000;  // 0033000212460000
  localparam logic [47:0] EXP_W3   = 48'h0200002F8003;  // 0040000013700003
  localparam logic [47:0] EXP_W4   = 48'h00B0061F8002;  // 0013000607700002
  localparam logic [47:0] EXP_W5   = 48'h0D80010C0005;  // 0330000103000005
  localparam logic [47:0] EXP_W6   = 48'h000000001004;  // 0000000000010004
  localparam logic [47:0] EXP_W1_35 = 48'h1A7FDE008007; // 35-page experiment
  localparam logic [47:0] EXP_TR7  = 48'o0000000001401200;
  localparam logic [14:0] EXP_JUMP = 15'o1000;

  logic clk = 0;
  logic rst = 1;
  always #5 clk = ~clk;

  // ---------------- DUT 1: 32 pages, sequencer enabled ---------------------
  logic        sw32_we;
  logic [2:0]  sw32_sel;
  logic [47:0] sw32_data;
  logic [47:0] tr1_32, tr2_32, tr3_32, tr4_32, tr5_32, tr6_32, tr7_32;
  logic [2:0]  panel32_addr;
  logic [47:0] panel32_rdata;
  logic        panel32_hit;
  logic [47:0] p1_32, p2_32, p3_32, p4_32, p5_32, p6_32, p7_32;
  logic        req32_btn, req32_clr, req32_out;
  logic [3:0]  prog32;
  logic        boot32_start, boot32_h, boot32_go;
  logic [14:0] boot32_k;
  logic [2:0]  rom32_addr;
  logic [47:0] rom32_rdata;
  logic        rom32_hit;
  logic        seq32_start, seq32_busy, seq32_done, seq32_jump;
  logic [14:0] seq32_jump_addr;
  logic        seq32_media_req, seq32_media_ready;
  logic [11:0] seq32_zone;
  logic [10:0] seq32_word;
  logic [47:0] seq32_rdata;
  logic        seq32_mem_we, seq32_mem_ready;
  logic [16:0] seq32_addr;
  logic [47:0] seq32_wdata;

  // ---------------- DUT 2: 35 pages, sequencer enabled ---------------------
  logic        sw35_we;
  logic [2:0]  sw35_sel;
  logic [47:0] sw35_data;
  logic [2:0]  panel35_addr;
  logic [47:0] panel35_rdata;
  logic        panel35_hit;
  logic        req35_btn, req35_clr, req35_out;
  logic [3:0]  prog35;
  logic        boot35_start, boot35_h, boot35_go;
  logic [14:0] boot35_k;
  logic [2:0]  rom35_addr;
  logic [47:0] rom35_rdata;
  logic        rom35_hit;
  logic        seq35_start, seq35_busy, seq35_done, seq35_jump;
  logic [14:0] seq35_jump_addr;
  logic        seq35_media_req, seq35_media_ready;
  logic [11:0] seq35_zone;
  logic [10:0] seq35_word;
  logic [47:0] seq35_rdata;
  logic        seq35_mem_we, seq35_mem_ready;
  logic [16:0] seq35_addr;
  logic [47:0] seq35_wdata;

  besm6_pult #(.PAGES(32), .BOOT_SEQUENCER(1'b1)) dut32 (
    .clk(clk), .rst(rst),
    .sw_we_i(sw32_we), .sw_sel_i(sw32_sel), .sw_data_i(sw32_data),
    .tr1_o(tr1_32), .tr2_o(tr2_32), .tr3_o(tr3_32), .tr4_o(tr4_32),
    .tr5_o(tr5_32), .tr6_o(tr6_32), .tr7_o(tr7_32),
    .panel_addr_i(panel32_addr), .panel_rdata_o(panel32_rdata),
    .panel_hit_o(panel32_hit),
    .panel1_o(p1_32), .panel2_o(p2_32), .panel3_o(p3_32), .panel4_o(p4_32),
    .panel5_o(p5_32), .panel6_o(p6_32), .panel7_o(p7_32),
    .req_button_i(req32_btn), .req_clear_i(req32_clr), .panel_req_o(req32_out),
    .program_i(prog32), .boot_start_i(boot32_start), .boot_k_o(boot32_k),
    .boot_h_o(boot32_h), .boot_go_o(boot32_go),
    .rom_addr_i(rom32_addr), .rom_rdata_o(rom32_rdata), .rom_hit_o(rom32_hit),
    .seq_start_i(seq32_start), .seq_busy_o(seq32_busy), .seq_done_o(seq32_done),
    .seq_jump_o(seq32_jump), .seq_jump_addr_o(seq32_jump_addr),
    .seq_media_req_o(seq32_media_req), .seq_media_zone_o(seq32_zone),
    .seq_media_word_o(seq32_word), .seq_media_rdata_i(seq32_rdata),
    .seq_media_ready_i(seq32_media_ready),
    .seq_mem_we_o(seq32_mem_we), .seq_mem_addr_o(seq32_addr),
    .seq_mem_wdata_o(seq32_wdata), .seq_mem_ready_i(seq32_mem_ready)
  );

  besm6_pult #(.PAGES(35), .BOOT_SEQUENCER(1'b1)) dut35 (
    .clk(clk), .rst(rst),
    .sw_we_i(sw35_we), .sw_sel_i(sw35_sel), .sw_data_i(sw35_data),
    .tr1_o(), .tr2_o(), .tr3_o(), .tr4_o(), .tr5_o(), .tr6_o(), .tr7_o(),
    .panel_addr_i(panel35_addr), .panel_rdata_o(panel35_rdata),
    .panel_hit_o(panel35_hit), .panel1_o(), .panel2_o(), .panel3_o(),
    .panel4_o(), .panel5_o(), .panel6_o(), .panel7_o(),
    .req_button_i(req35_btn), .req_clear_i(req35_clr), .panel_req_o(req35_out),
    .program_i(prog35), .boot_start_i(boot35_start), .boot_k_o(boot35_k),
    .boot_h_o(boot35_h), .boot_go_o(boot35_go),
    .rom_addr_i(rom35_addr), .rom_rdata_o(rom35_rdata), .rom_hit_o(rom35_hit),
    .seq_start_i(seq35_start), .seq_busy_o(seq35_busy), .seq_done_o(seq35_done),
    .seq_jump_o(seq35_jump), .seq_jump_addr_o(seq35_jump_addr),
    .seq_media_req_o(seq35_media_req), .seq_media_zone_o(seq35_zone),
    .seq_media_word_o(seq35_word), .seq_media_rdata_i(seq35_rdata),
    .seq_media_ready_i(seq35_media_ready),
    .seq_mem_we_o(seq35_mem_we), .seq_mem_addr_o(seq35_addr),
    .seq_mem_wdata_o(seq35_wdata), .seq_mem_ready_i(seq35_mem_ready)
  );

  // ---------------- media / memory models ----------------------------------
  function automatic logic [47:0] media_data(input logic [11:0] z,
                                              input logic [10:0] w);
    media_data = {13'h1A5, z, w, 12'h000};
  endfunction

  assign seq32_media_ready = seq32_media_req;
  assign seq32_rdata        = media_data(seq32_zone, seq32_word);
  assign seq32_mem_ready    = seq32_mem_we;
  assign seq35_media_ready = seq35_media_req;
  assign seq35_rdata        = media_data(seq35_zone, seq35_word);
  assign seq35_mem_ready    = seq35_mem_we;

  logic [47:0] mem32 [0:40000];
  logic [47:0] mem35 [0:40000];

  integer pages32 = 0, pages35 = 0;

  logic [11:0] last_zone32 = 0, last_zone35 = 0;
  logic map_ok = 1'b1;
  logic saw_jump32 = 1'b0, saw_jump35 = 1'b0;

  always @(posedge clk) begin
    if (seq32_mem_we) mem32[seq32_addr] <= seq32_wdata;
    if (seq35_mem_we) mem35[seq35_addr] <= seq35_wdata;

    if (seq32_media_req && (seq32_word == 11'd0)) begin
      pages32      <= pages32 + 1;
      last_zone32  <= seq32_zone;
    end
    if (seq35_media_req && (seq35_word == 11'd0)) begin
      pages35      <= pages35 + 1;
      last_zone35  <= seq35_zone;
    end

    // Service words map to 020..027, data words to page*1024.
    if (seq32_mem_we) begin
      if ((seq32_word < 11'd8) && (seq32_addr != (17'd16 + {14'd0, seq32_word})))
        map_ok <= 1'b0;
    end

    if (seq32_jump) begin
      saw_jump32 <= 1'b1;
      if (seq32_jump_addr != EXP_JUMP) map_ok <= 1'b0;
    end
    if (seq35_jump) begin
      saw_jump35 <= 1'b1;
      if (seq35_jump_addr != EXP_JUMP) map_ok <= 1'b0;
    end
  end

  task automatic check(input logic condition, input string label);
    if (condition !== 1'b1) begin
      $display("PULT FAIL %s", label);
      $fatal(1);
    end
  endtask

  integer i;
  integer guard;

  initial begin
    // ---------------- reset and switch defaults ---------------------------
    sw32_we = 0; sw32_sel = 0; sw32_data = 0;
    sw35_we = 0; sw35_sel = 0; sw35_data = 0;
    panel32_addr = 0; prog32 = 0; rom32_addr = 0;
    req32_btn = 0; req32_clr = 0; boot32_start = 0; seq32_start = 0;
    panel35_addr = 0; prog35 = 0; rom35_addr = 0;
    req35_btn = 0; req35_clr = 0; boot35_start = 0; seq35_start = 0;

    @(negedge clk); rst = 0;
    @(negedge clk);

    check(tr1_32 == 48'o2000000040000364, "TR1 default");
    check(tr2_32 == 48'o0730000000000001, "TR2 default");
    check(tr3_32 == 48'd0,               "TR3 default");
    check(tr4_32 == 48'o0000000077777777, "TR4 default");
    check(tr5_32 == 48'o0000000100000000, "TR5 default");
    check(tr6_32 == 48'o7417777700000160, "TR6 default");
    check(tr7_32 == EXP_TR7,             "TR7 default (drum 25 KUS)");

    // Program 0: physical 1..7 read the switches; address 0 is the hole.
    prog32 = 4'd0;
    for (i = 1; i <= 7; i = i + 1) begin
      panel32_addr = i[2:0];
      #1;
      check(panel32_hit == 1'b1, "switch panel hit");
      case (i)
        1: check(panel32_rdata == tr1_32, "panel 1 = TR1");
        2: check(panel32_rdata == tr2_32, "panel 2 = TR2");
        3: check(panel32_rdata == tr3_32, "panel 3 = TR3");
        4: check(panel32_rdata == tr4_32, "panel 4 = TR4");
        5: check(panel32_rdata == tr5_32, "panel 5 = TR5");
        6: check(panel32_rdata == tr6_32, "panel 6 = TR6");
        default: check(panel32_rdata == tr7_32, "panel 7 = TR7");
      endcase
    end
    panel32_addr = 3'd0; #1;
    check(panel32_hit == 1'b0, "address 0 is not a panel word");
    check(panel32_rdata == 48'd0, "address 0 reads zero");

    // ---------------- switch-register host write --------------------------
    @(negedge clk);
    sw32_we = 1'b1; sw32_sel = 3'd3; sw32_data = 48'h0123456789AB;
    @(negedge clk);
    sw32_we = 1'b0;
    #1;
    check(tr3_32 == 48'h0123456789AB, "TR3 host write");
    panel32_addr = 3'd3; #1;
    check(panel32_rdata == 48'h0123456789AB, "panel 3 follows TR3 write");

    // ---------------- operator request latch ------------------------------
    @(negedge clk);
    req32_btn = 1'b1;
    @(negedge clk);
    req32_btn = 1'b0;
    #1;
    check(req32_out == 1'b1, "request sets and holds");
    @(negedge clk);
    req32_clr = 1'b1;
    @(negedge clk);
    req32_clr = 1'b0;
    #1;
    check(req32_out == 1'b0, "request clear");

    // ---------------- program 9 ROM and panel overlay ---------------------
    prog32 = 4'd9;
    for (i = 0; i <= 6; i = i + 1) begin
      rom32_addr = i[2:0]; #1;
      check(rom32_hit == 1'b1, "ROM hit 0..6");
      case (i)
        0: check(rom32_rdata == EXP_MASK, "ROM word 0 mask");
        1: check(rom32_rdata == EXP_W1, "ROM word 1");
        2: check(rom32_rdata == EXP_W2, "ROM word 2");
        3: check(rom32_rdata == EXP_W3, "ROM word 3");
        4: check(rom32_rdata == EXP_W4, "ROM word 4");
        5: check(rom32_rdata == EXP_W5, "ROM word 5");
        default: check(rom32_rdata == EXP_W6, "ROM word 6");
      endcase
    end
    rom32_addr = 3'd7; #1;
    check(rom32_hit == 1'b0, "ROM word 7 is not hardwired");

    for (i = 1; i <= 7; i = i + 1) begin
      panel32_addr = i[2:0]; #1;
      check(panel32_hit == 1'b1, "program 9 panel hit");
      case (i)
        1: check(panel32_rdata == EXP_W1, "program 9 panel 1");
        2: check(panel32_rdata == EXP_W2, "program 9 panel 2");
        3: check(panel32_rdata == EXP_W3, "program 9 panel 3");
        4: check(panel32_rdata == EXP_W4, "program 9 panel 4");
        5: check(panel32_rdata == EXP_W5, "program 9 panel 5");
        6: check(panel32_rdata == EXP_W6, "program 9 panel 6");
        default: check(panel32_rdata == EXP_TR7, "program 9 panel 7 = TR7");
      endcase
    end

    // 35-page ROM variant only changes the VTM loop constant in word 1.
    rom35_addr = 3'd1; prog35 = 4'd9; #1;
    check(rom35_rdata == EXP_W1_35, "35-page ROM word 1");
    rom35_addr = 3'd6; #1;
    check(rom35_rdata == EXP_W6, "35-page ROM word 6 unchanged");

    // ---------------- boot start interface --------------------------------
    prog32 = 4'd9;
    @(negedge clk);
    boot32_start = 1'b1;
    @(posedge clk); #1;
    check(boot32_k == 15'd1, "boot K = 1");
    check(boot32_h == 1'b0, "boot H = 0");
    check(boot32_go == 1'b1, "program 9 boot_go pulse");
    @(negedge clk);
    boot32_start = 1'b0;
    @(posedge clk); #1;
    check(boot32_go == 1'b0, "boot_go is one cycle");

    prog32 = 4'd0;
    @(negedge clk);
    boot32_start = 1'b1;
    @(posedge clk); #1;
    check(boot32_go == 1'b0, "program 0 does not auto-start");
    @(negedge clk);
    boot32_start = 1'b0;

    // ---------------- fallback sequencer: 32 and 35 pages ------------------
    @(negedge clk);
    seq32_start = 1'b1;
    seq35_start = 1'b1;
    @(negedge clk);
    seq32_start = 1'b0;
    seq35_start = 1'b0;

    guard = 0;
    while (!(seq32_done && seq35_done) && (guard < 300000)) begin
      @(posedge clk);
      guard = guard + 1;
    end
    check(guard < 300000, "sequencer completion timeout");
    @(posedge clk); #1;

    check(seq32_done && !seq32_busy, "32-page sequencer done");
    check(seq35_done && !seq35_busy, "35-page sequencer done");
    check(pages32 == 32, "32 page requests");
    check(pages35 == 35, "35 page requests");
    check(last_zone32 == 12'o277, "32-page last zone = 0240+31 = 0277");
    check(last_zone35 == 12'o302, "35-page last zone = 0240+34 = 0302");
    check(saw_jump32 && saw_jump35, "sequencer jump to 1000 seen");
    check(map_ok == 1'b1, "service/data memory mapping");

    // Service words land in 020..027 (16..23); the last page wins.
    check(mem32[16] == media_data(12'o277, 11'd0), "32 service word 0");
    check(mem32[23] == media_data(12'o277, 11'd7), "32 service word 7");
    // Data: page 0 word 0 is media word 8; last page word 1023.
    check(mem32[0] == media_data(12'o240, 11'd8), "32 page 0 word 0");
    check(mem32[1023] == media_data(12'o240, 11'd1031), "32 page 0 word 1023");
    check(mem32[1024] == media_data(12'o241, 11'd8), "32 page 1 word 0");
    check(mem32[32767] == media_data(12'o277, 11'd1031), "32 last word");

    check(mem35[16] == media_data(12'o302, 11'd0), "35 service word 0");
    check(mem35[0] == media_data(12'o240, 11'd8), "35 page 0 word 0");
    check(mem35[1024] == media_data(12'o241, 11'd8), "35 page 1 word 0");
    check(mem35[35839] == media_data(12'o302, 11'd1031), "35 last word");

    $display("TB_BESM6_PULT PASS");
    $finish;
  end

endmodule
