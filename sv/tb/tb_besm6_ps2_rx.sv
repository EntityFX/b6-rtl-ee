// Directed testbench for besm6_ps2_rx.
//
// A device-side PS/2 model drives 11-bit set-2 frames on the open-drain bus:
// data is changed while clock is high, then clock is pulsed low/high.  The DUT
// samples on the filtered falling edge.
//
// Coverage: F1 make (0x05), 'A' make (0x1C), 'A' break (F0 1C), an extended
// make (E0 75), an extended break (E0 F0 75), protocol bytes (FA/AA), a parity
// error, a bad start/stop frame and recovery of the E0 prefix after an error.
//
// Final line: "TB_BESM6_PS2_RX PASS ..." or "... FAIL ...".
`timescale 1ns/1ps

module tb_besm6_ps2_rx;

  localparam int PS2_HALF_NS = 500;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic ps2_clk  = 1'b1;
  logic ps2_data = 1'b1;

  logic       key_valid;
  logic [7:0] key_code;
  logic       key_ext;
  logic       key_release;
  logic       frame_error;

  besm6_ps2_rx #(
    .FILTER_CYCLES(2)
  ) dut (
    .clk          (clk),
    .rst          (rst),
    .ps2_clk_i    (ps2_clk),
    .ps2_data_i   (ps2_data),
    .key_valid_o  (key_valid),
    .key_code_o   (key_code),
    .key_ext_o    (key_ext),
    .key_release_o(key_release),
    .frame_error_o(frame_error)
  );

  integer errors = 0;
  integer cases  = 0;
  integer key_count = 0;
  integer err_count = 0;

  logic [7:0] seen_code [0:15];
  logic       seen_ext  [0:15];
  logic       seen_rel  [0:15];

  always @(posedge clk) begin
    if (key_valid) begin
      if (key_count < 16) begin
        seen_code[key_count] = key_code;
        seen_ext[key_count]  = key_ext;
        seen_rel[key_count]  = key_release;
      end
      key_count = key_count + 1;
    end
    if (frame_error)
      err_count = err_count + 1;
  end

  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("PS2_FAIL %s", msg);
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

  // One PS/2 bit: data is valid while clock is high, then clock falls/rises.
  task automatic ps2_bit(input logic b);
    begin
      ps2_data = b;
      #(PS2_HALF_NS);
      ps2_clk = 1'b0;
      #(PS2_HALF_NS);
      ps2_clk = 1'b1;
      #(PS2_HALF_NS);
    end
  endtask

  task automatic ps2_frame_full(input logic [7:0] data,
                                input logic       parity_bit,
                                input logic       stop_bit);
    integer k;
    begin
      ps2_bit(1'b0);                 // start
      for (k = 0; k < 8; k = k + 1)
        ps2_bit(data[k]);            // LSB first
      ps2_bit(parity_bit);
      ps2_bit(stop_bit);
      #(PS2_HALF_NS * 2);
    end
  endtask

  task automatic ps2_frame(input logic [7:0] data);
    begin
      // Odd parity: ~^data (XNOR) is 1 when data has an even number of ones.
      ps2_frame_full(data, ~(^data), 1'b1);
    end
  endtask

  task automatic expect_key(input integer idx,
                            input logic [7:0] code,
                            input logic ext,
                            input logic rel,
                            input string msg);
    begin
      chk(key_count > idx, {msg, ": missing key event"});
      if (key_count > idx) begin
        chk(seen_code[idx] === code, {msg, ": wrong code"});
        chk(seen_ext[idx]  === ext,  {msg, ": wrong ext"});
        chk(seen_rel[idx]  === rel,  {msg, ": wrong release"});
      end
    end
  endtask

  initial begin
    // Reset.
    rst = 1'b1;
    idle(4);
    rst = 1'b0;
    idle(4);

    // F1 make: 0x05.
    ps2_frame(8'h05);
    idle(4);
    expect_key(0, 8'h05, 1'b0, 1'b0, "F1 make");

    // 'A' make: 0x1C.
    ps2_frame(8'h1C);
    idle(4);
    expect_key(1, 8'h1C, 1'b0, 1'b0, "A make");

    // 'A' break: F0 1C.
    ps2_frame(8'hF0);
    ps2_frame(8'h1C);
    idle(4);
    expect_key(2, 8'h1C, 1'b0, 1'b1, "A break");

    // Extended make: E0 75.
    ps2_frame(8'hE0);
    ps2_frame(8'h75);
    idle(4);
    expect_key(3, 8'h75, 1'b1, 1'b0, "extended make");

    // Extended break: E0 F0 75.
    ps2_frame(8'hE0);
    ps2_frame(8'hF0);
    ps2_frame(8'h75);
    idle(4);
    expect_key(4, 8'h75, 1'b1, 1'b1, "extended break");

    // Protocol bytes FA (ACK) and AA (BAT) must not create key events.
    ps2_frame(8'hFA);
    ps2_frame(8'hAA);
    idle(4);
    chk(key_count == 5, "protocol bytes emitted a key");

    // Bad parity: same data as 'A' but inverted parity.  No key, one error.
    ps2_frame_full(8'h1C, ^(8'h1C), 1'b1);
    idle(4);
    chk(key_count == 5, "bad-parity frame emitted a key");
    chk(err_count == 1, "bad-parity frame did not raise frame_error");

    // E0 prefix followed by a parity error must not leak into the next key.
    ps2_frame(8'hE0);
    ps2_frame_full(8'h1C, ^(8'h1C), 1'b1);
    idle(4);
    chk(key_count == 5, "post-prefix parity error emitted a key");
    chk(err_count == 2, "post-prefix parity error not counted");
    ps2_frame(8'h1C);
    idle(4);
    expect_key(5, 8'h1C, 1'b0, 1'b0, "prefix recovery");

    // Bad stop bit: no key, one more error.
    ps2_frame_full(8'h1C, ~(^8'h1C), 1'b0);
    idle(4);
    chk(key_count == 6, "bad-stop frame emitted a key");
    chk(err_count == 3, "bad-stop frame not counted");

    if (errors == 0)
      $display("TB_BESM6_PS2_RX PASS cases=%0d keys=%0d errors=%0d",
               cases, key_count, err_count);
    else
      $display("TB_BESM6_PS2_RX FAIL cases=%0d keys=%0d errors=%0d",
               cases, key_count, errors);
    $finish;
  end

endmodule
