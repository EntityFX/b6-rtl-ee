`timescale 1ns/1ps
// tb_besm6_rtc -- directed test for the time-of-day / calendar clock.
//
// CLK_HZ=100 gives one 10 Hz tick every 10 cycles.  The three DUTs start at
// 23:59:59 on a normal day, on 2024-02-28 (leap year) and on 2023-02-28
// (non-leap) so the date rollover is checked in one run.
`ifndef TB_BESM6_RTC_SV
`define TB_BESM6_RTC_SV

module tb_besm6_rtc;
  localparam int CLK_HZ = 100;

  logic clk = 1'b0;
  logic rst = 1'b1;

  logic [47:0] date_main, date_leap, date_nonleap;
  logic [47:0] sec_main, sec_leap, sec_nonleap;
  logic        tick_main, tick_leap, tick_nonleap;

  always #5 clk = ~clk;

  besm6_rtc #(.CLK_HZ(CLK_HZ), .DATE_INIT(48'h101C92359590)) dut_main (
    .clk(clk), .rst(rst),
    .date_word_o(date_main), .seconds_o(sec_main), .tick_o(tick_main)
  );

  besm6_rtc #(.CLK_HZ(CLK_HZ), .DATE_INIT(48'hA00892359590)) dut_leap (
    .clk(clk), .rst(rst),
    .date_word_o(date_leap), .seconds_o(sec_leap), .tick_o(tick_leap)
  );

  besm6_rtc #(.CLK_HZ(CLK_HZ), .DATE_INIT(48'hA0088E359590)) dut_nonleap (
    .clk(clk), .rst(rst),
    .date_word_o(date_nonleap), .seconds_o(sec_nonleap), .tick_o(tick_nonleap)
  );

  int errors = 0;
  int ticks = 0;

  always @(posedge clk)
    if (tick_main) ticks = ticks + 1;

  task automatic check(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("RTC_TB FAIL %s", what);
        errors = errors + 1;
      end
    end
  endtask

  task automatic wait_cycles(input int n);
    begin
      repeat (n) @(posedge clk);
      #1;
    end
  endtask

  initial begin
    $display("RTC_TB start");
    wait_cycles(3);
    rst = 1'b0;

    // Initial reset value, before the first tick.
    check(date_main == 48'h101C92359590, "main init word");
    check(date_leap   == 48'hA00892359590, "leap init word");
    check(date_nonleap== 48'hA0088E359590, "nonleap init word");

    // One 10 Hz tick: decisecond only.
    wait_cycles(10);
    check(date_main == 48'h101C92359591, "main decisecond");
    check(sec_main == 48'd0, "main seconds before rollover");

    // Nine more ticks: 23:59:59.9 -> next day 00:00:00.0.
    wait_cycles(90);
    check(date_main == 48'h141C90000000, "main day rollover");
    check(date_leap == 48'hA40890000000, "leap day rollover");
    check(date_nonleap == 48'h040C8C000000, "non-leap day rollover");
    check(sec_main == 48'd1, "main elapsed second");
    check(sec_leap == 48'd1, "leap elapsed second");
    check(sec_nonleap == 48'd1, "non-leap elapsed second");


    // One more second: 00:00:01.0.
    wait_cycles(100);
    check(date_main == 48'h141C90000010, "main next second");
    check(sec_main == 48'd2, "main elapsed second 2");


    if (errors == 0)
      $display("RTC_TB PASS");
    else
      $display("RTC_TB FAIL errors=%0d", errors);
    $finish;
  end

endmodule

`endif  // TB_BESM6_RTC_SV


