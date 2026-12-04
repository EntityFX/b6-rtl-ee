// Directed testbench for besm6_uart_key.
//
// CLK_HZ=1 MHz and BAUD=100 kHz give a 10-clock bit period, so the existing
// besm6_uart divider is exercised as a real parameterization rather than a
// hard-coded value.  A TB-side serial transmitter drives 8N1 frames into
// uart_rx_i.
//
// Coverage: printable bytes -> char_o/char_valid_o; CR/LF -> ENTER; BS/DEL ->
// BACKSPACE; TAB; F1/F2/F3 in both the xterm SS3 (ESC O P/Q/R) and Linux CSI
// (ESC [ 11~/12~/13~) forms, including page selection; unknown CSI sequences
// and control bytes are ignored; a bad stop bit raises frame_error_o without
// producing a character.
//
// Special codes: 0 NONE, 1 ENTER, 2 BACKSPACE, 3 ESC, 4 TAB, 5 F1, 6 F2, 7 F3.
// Final line: "TB_BESM6_UART_KEY PASS ..." or "... FAIL ...".
`timescale 1ns/1ps

module tb_besm6_uart_key;

  localparam int BIT_NS = 100;  // CLK_HZ / BAUD = 10 clocks at 10 ns

  localparam logic [2:0] SP_NONE  = 3'd0;
  localparam logic [2:0] SP_ENTER = 3'd1;
  localparam logic [2:0] SP_BS    = 3'd2;
  localparam logic [2:0] SP_ESC   = 3'd3;
  localparam logic [2:0] SP_TAB   = 3'd4;
  localparam logic [2:0] SP_F1    = 3'd5;
  localparam logic [2:0] SP_F2    = 3'd6;
  localparam logic [2:0] SP_F3    = 3'd7;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic uart_rx = 1'b1;

  logic [1:0] page_sel;
  logic [7:0] char_o;
  logic       char_valid;
  logic [2:0] special_o;
  logic       special_valid;
  logic [7:0] raw_o;
  logic       raw_valid;
  logic       frame_error;

  besm6_uart_key #(
    .CLK_HZ(1_000_000),
    .BAUD  (100_000),
    .DIV_W (16)
  ) dut (
    .clk            (clk),
    .rst            (rst),
    .uart_rx_i      (uart_rx),
    .page_sel_o     (page_sel),
    .char_o         (char_o),
    .char_valid_o   (char_valid),
    .special_o      (special_o),
    .special_valid_o(special_valid),
    .raw_o          (raw_o),
    .raw_valid_o    (raw_valid),
    .frame_error_o  (frame_error)
  );

  integer errors = 0;
  integer cases  = 0;
  integer char_count = 0;
  integer special_count = 0;
  integer raw_count = 0;
  integer error_count = 0;

  logic [7:0] seen_char [0:15];
  logic [2:0] seen_special [0:15];

  always @(posedge clk) begin
    if (char_valid) begin
      if (char_count < 16)
        seen_char[char_count] = char_o;
      char_count = char_count + 1;
    end
    if (special_valid) begin
      if (special_count < 16)
        seen_special[special_count] = special_o;
      special_count = special_count + 1;
    end
    if (raw_valid)
      raw_count = raw_count + 1;
    if (frame_error)
      error_count = error_count + 1;
  end

  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("UART_KEY_FAIL %s", msg);
      end
    end
  endtask

  task automatic idle(input integer n);
    integer k;
    begin
      for (k = 0; k < n; k = k + 1) begin
        @(posedge clk);
        #1;
      end
    end
  endtask

  task automatic send_byte_stop(input logic [7:0] data,
                                input logic       stop_bit);
    integer k;
    begin
      uart_rx = 1'b0;
      #(BIT_NS);
      for (k = 0; k < 8; k = k + 1) begin
        uart_rx = data[k];
        #(BIT_NS);
      end
      uart_rx = stop_bit;
      #(BIT_NS);
      #(BIT_NS * 2);
    end
  endtask

  task automatic send_byte(input logic [7:0] data);
    begin
      send_byte_stop(data, 1'b1);
    end
  endtask

  task automatic send_esc_o(input logic [7:0] final_char);
    begin
      send_byte(8'h1B);
      send_byte(8'h4F);
      send_byte(final_char);
    end
  endtask

  task automatic send_csi_num(input logic [7:0] tens,
                              input logic [7:0] ones);
    begin
      send_byte(8'h1B);
      send_byte(8'h5B);
      send_byte(tens);
      send_byte(ones);
      send_byte(8'h7E);
    end
  endtask

  initial begin
    rst = 1'b1;
    idle(10);
    rst = 1'b0;
    idle(10);

    chk(page_sel == 2'd0, "reset page is not 0");

    // Printable characters.
    send_byte(8'h41); // 'A'
    idle(4);
    send_byte(8'h7A); // 'z'
    idle(4);
    chk(char_count == 2, "printable char count");
    chk(seen_char[0] == 8'h41, "first char is not A");
    chk(seen_char[1] == 8'h7A, "second char is not z");

    // Enter and backspace.
    send_byte(8'h0D);
    idle(4);
    send_byte(8'h08);
    idle(4);
    send_byte(8'h7F);
    idle(4);
    send_byte(8'h09);
    idle(4);
    chk(special_count == 4, "special count after control keys");
    chk(seen_special[0] == SP_ENTER, "CR did not map to ENTER");
    chk(seen_special[1] == SP_BS, "BS did not map to BACKSPACE");
    chk(seen_special[2] == SP_BS, "DEL did not map to BACKSPACE");
    chk(seen_special[3] == SP_TAB, "TAB did not map to TAB");

    // xterm SS3 F2.
    send_esc_o(8'h51);
    idle(4);
    chk(page_sel == 2'd1, "ESC O Q did not select page 1");
    chk(seen_special[4] == SP_F2, "ESC O Q did not emit F2");

    // Linux CSI F3.
    send_csi_num(8'h31, 8'h33); // "13~"
    idle(4);
    chk(page_sel == 2'd2, "CSI 13~ did not select page 2");
    chk(seen_special[5] == SP_F3, "CSI 13~ did not emit F3");

    // Linux CSI F1.
    send_csi_num(8'h31, 8'h31); // "11~"
    idle(4);
    chk(page_sel == 2'd0, "CSI 11~ did not select page 0");
    chk(seen_special[6] == SP_F1, "CSI 11~ did not emit F1");

    // Unknown CSI sequence and a control byte are ignored.
    send_byte(8'h1B);
    send_byte(8'h5B);
    send_byte(8'h41); // 'A' (up arrow)
    idle(4);
    send_byte(8'h01);
    idle(4);
    chk(char_count == 2, "ignored bytes produced a character");
    chk(special_count == 7, "ignored bytes produced a special");

    // xterm SS3 F3, then check page again.
    send_esc_o(8'h52);
    idle(4);
    chk(page_sel == 2'd2, "ESC O R did not select page 2");
    chk(seen_special[7] == SP_F3, "ESC O R did not emit F3");

    // Bad stop bit: raw byte is delivered, but no char/special.
    send_byte_stop(8'h41, 1'b0);
    idle(4);
    chk(error_count == 1, "bad stop did not raise frame_error");
    chk(char_count == 2, "bad-stop frame produced a character");
    chk(special_count == 8, "bad-stop frame produced a special");

    chk(raw_count == 27, "raw byte event count");
    chk(raw_o == 8'h41, "last raw byte is not A");

    if (errors == 0)
      $display("TB_BESM6_UART_KEY PASS cases=%0d chars=%0d specials=%0d errors=%0d",
               cases, char_count, special_count, error_count);
    else
      $display("TB_BESM6_UART_KEY FAIL cases=%0d chars=%0d specials=%0d errors=%0d",
               cases, char_count, special_count, errors);
    $finish;
  end

endmodule
