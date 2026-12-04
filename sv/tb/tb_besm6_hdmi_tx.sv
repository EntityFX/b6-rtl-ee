// Directed testbench for besm6_tmds_encoder and the besm6_hdmi_tx wrapper.
//
// Covered:
//   * all four DVI control symbols in the TMDS bit order used by OSER10;
//   * directed 8b/10b data vectors, including running-disparity changes
//     across a sequence and a disparity reset in a control period;
//   * absence of X/Z on all 256 data values at disparity zero;
//   * wrapper lane mapping (blue/green/red), control mapping on lane 0,
//     HPD enable, and the inactive PHY stub outputs.
//
// The directed vectors and the control-symbol behaviour were cross-checked
// against hdl-util/hdmi's independent tmds_channel implementation
// (MIT/Apache-2.0) during development; that reference is not vendored here.
//
// Not covered: the Gowin OSER10/ELVDS physical layer, board timing, PLL
// lock, cable/monitor behaviour.  Those need Gowin EDA and hardware.
`timescale 1ns/1ps

module tb_besm6_hdmi_tx;

  logic clk = 1'b0;
  logic clk5 = 1'b0;
  logic rst = 1'b1;

  always #5 clk  = ~clk;
  always #1 clk5 = ~clk5;

  // -----------------------------------------------------------------------
  // Encoder under direct test.
  // -----------------------------------------------------------------------
  logic        enc_de;
  logic [1:0]  enc_ctrl;
  logic [7:0]  enc_data;
  logic [9:0]  enc_tmds;

  besm6_tmds_encoder u_enc (
    .clk_i (clk),
    .rst_i (rst),
    .de_i  (enc_de),
    .ctrl_i(enc_ctrl),
    .data_i(enc_data),
    .tmds_o(enc_tmds)
  );

  // -----------------------------------------------------------------------
  // Wrapper under test (inactive stub PHY).
  // -----------------------------------------------------------------------
  logic        wr_de;
  logic        wr_hsync;
  logic        wr_vsync;
  logic [23:0] wr_rgb;
  logic [2:0]  wr_d_p;
  logic [2:0]  wr_d_n;
  logic        wr_clk_p;
  logic        wr_clk_n;
  logic        wr_hpd;
  logic [29:0] wr_symbols;

  besm6_hdmi_tx #(
    .PHY_IMPL(0)
  ) u_dut (
    .pclk_i      (clk),
    .pclk_5x_i   (clk5),
    .rst_i       (rst),
    .de_i        (wr_de),
    .hsync_i     (wr_hsync),
    .vsync_i     (wr_vsync),
    .rgb_i       (wr_rgb),
    .tmds_d_p_o  (wr_d_p),
    .tmds_d_n_o  (wr_d_n),
    .tmds_clk_p_o(wr_clk_p),
    .tmds_clk_n_o(wr_clk_n),
    .hpd_en_o    (wr_hpd),
    .tmds_symbol_o(wr_symbols)
  );

  // -----------------------------------------------------------------------
  // Helpers.
  // -----------------------------------------------------------------------
  task automatic check_enc(input logic       de_v,
                           input logic [1:0] ctrl_v,
                           input logic [7:0] data_v,
                           input logic [9:0] expected,
                           input string      name);
    begin
      @(negedge clk);
      enc_de   = de_v;
      enc_ctrl = ctrl_v;
      enc_data = data_v;
      @(posedge clk);
      #1;
      if (enc_tmds !== expected) begin
        $display("FAIL: encoder %s: got %b (%03h), expected %b (%03h)",
                 name, enc_tmds, enc_tmds, expected, expected);
        $finish;
      end
    end
  endtask

  task automatic drive_pixel(input logic       de_v,
                             input logic       hs_v,
                             input logic       vs_v,
                             input logic [23:0] rgb_v);
    begin
      @(negedge clk);
      wr_de    = de_v;
      wr_hsync = hs_v;
      wr_vsync = vs_v;
      wr_rgb   = rgb_v;
      @(posedge clk);
      #1;
    end
  endtask

  task automatic check_lanes(input logic [9:0] b,
                             input logic [9:0] g,
                             input logic [9:0] r,
                             input string    name);
    begin
      if (wr_symbols[9:0] !== b ||
          wr_symbols[19:10] !== g ||
          wr_symbols[29:20] !== r) begin
        $display("FAIL: wrapper %s: got {r=%03h,g=%03h,b=%03h}, expected {r=%03h,g=%03h,b=%03h}",
                 name, wr_symbols[29:20], wr_symbols[19:10], wr_symbols[9:0],
                 r, g, b);
        $finish;
      end
    end
  endtask

  // -----------------------------------------------------------------------
  // Test sequence.
  // -----------------------------------------------------------------------
  integer i;

  initial begin
    enc_de   = 1'b0;
    enc_ctrl = 2'b00;
    enc_data = 8'h00;
    wr_de    = 1'b0;
    wr_hsync = 1'b0;
    wr_vsync = 1'b0;
    wr_rgb   = 24'h000000;

    rst = 1'b1;
    repeat (4) @(posedge clk);
    #1;
    rst = 1'b0;

    // Control symbols and their disparity reset.
    check_enc(1'b0, 2'b00, 8'h00, 10'b1101010100, "control 00");
    check_enc(1'b0, 2'b01, 8'h00, 10'b0010101011, "control 01");
    check_enc(1'b0, 2'b10, 8'h00, 10'b0101010100, "control 10");
    check_enc(1'b0, 2'b11, 8'h00, 10'b1010101011, "control 11");

    // Directed data vectors.  The expected values were produced from the
    // DVI 1.0 Figure 3-5 flow and include the accumulated disparity.
    check_enc(1'b1, 2'b00, 8'h00, 10'h100, "data 00, cnt 0");
    check_enc(1'b1, 2'b00, 8'h00, 10'h3ff, "data 00, cnt -8");
    check_enc(1'b1, 2'b00, 8'h55, 10'h133, "data 55");
    check_enc(1'b1, 2'b00, 8'hAA, 10'h233, "data AA");
    check_enc(1'b1, 2'b00, 8'h12, 10'h10e, "data 12");
    check_enc(1'b1, 2'b00, 8'h34, 10'h1ec, "data 34");
    check_enc(1'b1, 2'b00, 8'h56, 10'h098, "data 56");
    check_enc(1'b1, 2'b00, 8'h78, 10'h27d, "data 78");
    check_enc(1'b1, 2'b00, 8'h9A, 10'h223, "data 9A");
    check_enc(1'b1, 2'b00, 8'hBC, 10'h2c1, "data BC");
    check_enc(1'b1, 2'b00, 8'hDE, 10'h21f, "data DE");
    check_enc(1'b1, 2'b00, 8'hF0, 10'h205, "data F0");
    check_enc(1'b1, 2'b00, 8'h0F, 10'h3fa, "data 0F");
    check_enc(1'b1, 2'b00, 8'hFF, 10'h200, "data FF");
    check_enc(1'b1, 2'b00, 8'h01, 10'h1ff, "data 01");
    check_enc(1'b1, 2'b00, 8'h02, 10'h301, "data 02");
    check_enc(1'b1, 2'b00, 8'h03, 10'h3fe, "data 03");
    check_enc(1'b1, 2'b00, 8'h7F, 10'h280, "data 7F");
    check_enc(1'b1, 2'b00, 8'h80, 10'h180, "data 80");
    check_enc(1'b1, 2'b00, 8'hCC, 10'h0ee, "data CC");

    // A control period must force the disparity back to zero.
    check_enc(1'b0, 2'b01, 8'h00, 10'h0ab, "control 01 resets disparity");
    check_enc(1'b1, 2'b00, 8'hAA, 10'h233, "data AA after blank");

    // All 256 data values must produce a defined 10-bit symbol.  This does
    // not prove every code is legal; the directed vectors do that for the
    // interesting disparity cases.
    for (i = 0; i < 256; i = i + 1) begin
      check_enc(1'b0, 2'b00, 8'h00, 10'b1101010100, "reset before sweep");
      @(negedge clk);
      enc_de   = 1'b1;
      enc_ctrl = 2'b00;
      enc_data = i[7:0];
      @(posedge clk);
      #1;
      if ($isunknown(enc_tmds)) begin
        $display("FAIL: encoder produced X/Z for data %02h", i[7:0]);
        $finish;
      end
    end

    // Wrapper: reset and drive a known pixel.  Blue=0x56, green=0x34,
    // red=0x12, all at disparity zero.
    drive_pixel(1'b0, 1'b0, 1'b0, 24'h000000);
    drive_pixel(1'b1, 1'b0, 1'b0, 24'h123456);
    check_lanes(10'h267, 10'h1ec, 10'h10e, "RGB lane mapping");

    // Control period mapping: lane 0 carries {vsync,hsync}; green/red
    // carry control 00.
    drive_pixel(1'b0, 1'b1, 1'b0, 24'h000000);
    check_lanes(10'h0ab, 10'h354, 10'h354, "hsync=1 blanking");
    drive_pixel(1'b0, 1'b0, 1'b1, 24'h000000);
    check_lanes(10'h154, 10'h354, 10'h354, "vsync=1 blanking");
    drive_pixel(1'b0, 1'b1, 1'b1, 24'h000000);
    check_lanes(10'h2ab, 10'h354, 10'h354, "hsync=1 vsync=1 blanking");

    // Inactive stub must not drive the connector, but HPD must be high.
    if (wr_d_p !== 3'b000 || wr_d_n !== 3'b000 ||
        wr_clk_p !== 1'b0 || wr_clk_n !== 1'b0) begin
      $display("FAIL: inactive PHY is driving TMDS outputs: p=%b n=%b clk=%b/%b",
               wr_d_p, wr_d_n, wr_clk_p, wr_clk_n);
      $finish;
    end
    if (wr_hpd !== 1'b1) begin
      $display("FAIL: hpd_en_o is %b, expected 1", wr_hpd);
      $finish;
    end

    $display("PASS: besm6 HDMI/DVI TX encoder + wrapper");
    $finish;
  end

endmodule
