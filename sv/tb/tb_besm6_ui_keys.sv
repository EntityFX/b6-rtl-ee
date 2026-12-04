// Directed testbench for besm6_ui_keys.
//
// The three user keys are modeled as active-low board buttons.  The debounce
// parameter is reduced to 4 clk cycles so the test is fast.  Coverage:
//   * reset page 0 and idle-high keys;
//   * next: 0 -> 1 -> 2 -> 0;
//   * previous: 0 -> 2 -> 1 -> 0;
//   * home key -> 0;
//   * a short bounce produces no press;
//   * a long hold produces exactly one press;
//   * the optional reset key emits reset_req_o and does not move the page.
//
// Final line: "TB_BESM6_UI_KEYS PASS ..." or "... FAIL ...".
`timescale 1ns/1ps

module tb_besm6_ui_keys;

  localparam int DEBOUNCE = 4;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic [2:0] key_i = 3'b111;
  logic       reset_key_i = 1'b1;

  logic [1:0] page_sel;
  logic [2:0] key_pressed;
  logic       reset_req;

  besm6_ui_keys #(
    .DEBOUNCE_CYCLES(DEBOUNCE),
    .ACTIVE_LOW(1'b1)
  ) dut (
    .clk          (clk),
    .rst          (rst),
    .key_i        (key_i),
    .reset_key_i  (reset_key_i),
    .page_sel_o   (page_sel),
    .key_pressed_o(key_pressed),
    .reset_req_o  (reset_req)
  );

  integer errors = 0;
  integer cases  = 0;
  integer press_count [0:2];
  integer reset_count = 0;

  always @(posedge clk) begin
    if (key_pressed[0]) press_count[0] = press_count[0] + 1;
    if (key_pressed[1]) press_count[1] = press_count[1] + 1;
    if (key_pressed[2]) press_count[2] = press_count[2] + 1;
    if (reset_req)      reset_count = reset_count + 1;
  end

  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("UI_FAIL %s", msg);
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

  task automatic tap(input integer idx);
    begin
      key_i[idx] = 1'b0;
      idle(DEBOUNCE + 8);
      key_i[idx] = 1'b1;
      idle(DEBOUNCE + 8);
    end
  endtask

  initial begin
    press_count[0] = 0;
    press_count[1] = 0;
    press_count[2] = 0;

    rst = 1'b1;
    idle(6);
    rst = 1'b0;
    idle(6);

    chk(page_sel == 2'd0, "reset page is not 0");
    chk(press_count[0] == 0, "press at reset");

    // Next key cycles 0 -> 1 -> 2 -> 0.
    tap(0);
    chk(page_sel == 2'd1, "next did not reach page 1");
    tap(0);
    chk(page_sel == 2'd2, "next did not reach page 2");
    tap(0);
    chk(page_sel == 2'd0, "next did not wrap to page 0");
    chk(press_count[0] == 3, "next press count");

    // Previous key cycles 0 -> 2 -> 1 -> 0.
    tap(1);
    chk(page_sel == 2'd2, "previous did not wrap to page 2");
    tap(1);
    chk(page_sel == 2'd1, "previous did not reach page 1");
    tap(1);
    chk(page_sel == 2'd0, "previous did not reach page 0");
    chk(press_count[1] == 3, "previous press count");

    // Home key from page 2 returns to page 0.
    tap(0);
    tap(0);
    chk(page_sel == 2'd2, "setup for home failed");
    tap(2);
    chk(page_sel == 2'd0, "home did not select page 0");
    chk(press_count[2] == 1, "home press count");

    // Bounce shorter than the debounce window must not create a press.
    key_i[0] = 1'b0; idle(2);
    key_i[0] = 1'b1; idle(2);
    key_i[0] = 1'b0; idle(2);
    key_i[0] = 1'b1; idle(2);
    key_i[0] = 1'b0; idle(2);
    key_i[0] = 1'b1; idle(DEBOUNCE + 8);
    chk(page_sel == 2'd0, "bounce moved the page");
    chk(press_count[0] == 5, "bounce created a press");

    // A long hold is a single press.
    key_i[0] = 1'b0;
    idle(4 * DEBOUNCE + 20);
    chk(page_sel == 2'd1, "long hold did not move the page");
    chk(press_count[0] == 6, "long hold repeated a press");
    key_i[0] = 1'b1;
    idle(DEBOUNCE + 8);
    chk(press_count[0] == 6, "release created a press");

    // Optional reset key: one pulse, page unchanged.
    reset_key_i = 1'b0;
    idle(DEBOUNCE + 8);
    reset_key_i = 1'b1;
    idle(DEBOUNCE + 8);
    chk(reset_count == 1, "reset key pulse count");
    chk(page_sel == 2'd1, "reset key moved the page");

    if (errors == 0)
      $display("TB_BESM6_UI_KEYS PASS cases=%0d errors=%0d", cases, errors);
    else
      $display("TB_BESM6_UI_KEYS FAIL cases=%0d errors=%0d", cases, errors);
    $finish;
  end

endmodule
