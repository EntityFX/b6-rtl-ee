// besm6_rtc -- free-running time-of-day / calendar clock for the E50 067
// (DATE*) and CTIME/STIME services.
//
// The BESM-6 DATE word layout (HostedClockService.DateWord / E50_Date_Time):
//   [47:46] day_hi  [45:42] day_lo
//   [41:38] month_hi[37:34] month_lo
//   [33:30] year_hi [29:26] year_lo   (year % 100)
//   [25:24] hour_hi [23:20] hour_lo
//   [19:16] min_hi  [15:12] min_lo
//   [11:8]  sec_hi  [7:4]   sec_lo
//   [3:0]   decisec
// Every field is a BCD digit; `DATE_INIT` is the reset value.
//
// The module is structural RTL: it derives a 10 Hz tick from CLK_HZ and keeps
// binary counters internally.  It never reads a host clock, never uses DPI or
// a simulation system task, so the same code runs in synthesis and simulation.
//
// `seconds_o` is an elapsed-time counter (one increment per second) for the
// CTIME/STIME subcommands.  It is not time-of-day seconds.
`ifndef BESM6_RTC_SV
`define BESM6_RTC_SV

module besm6_rtc #(
  parameter int          CLK_HZ    = 25_000_000,
  parameter logic [47:0] DATE_INIT = 48'h101C92345560  // 04.07.2024 23:45:56
) (
  input  logic        clk,
  input  logic        rst,

  output logic [47:0] date_word_o,
  output logic [47:0] seconds_o,
  output logic        tick_o        // one-cycle pulse at 10 Hz
);

  localparam int DIV = (CLK_HZ / 10) < 1 ? 1 : (CLK_HZ / 10);

  function automatic int bcd2(input logic [3:0] hi, input logic [3:0] lo);
    bcd2 = int'(hi) * 10 + int'(lo);
  endfunction

  // Inputs are 0..99.  Keeping the division at seven bits instead of `int`
  // avoids a 32-bit divider per decimal field.
  function automatic logic [3:0] hi_digit(input logic [6:0] v);
    hi_digit = 4'(v / 7'd10);
  endfunction

  function automatic logic [3:0] lo_digit(input logic [6:0] v);
    lo_digit = 4'(v - (7'(v / 7'd10) * 7'd10));
  endfunction

  function automatic int days_in_month(input logic [3:0] month,
                                       input logic [6:0] year);
    case (month)
      4'd2:       days_in_month = ((year % 7'd4) == 0) ? 29 : 28;  // 2000+year
      4'd4, 4'd6, 4'd9, 4'd11: days_in_month = 30;
      default: days_in_month = 31;
    endcase
  endfunction

  // Reset date/time, decoded from the BCD DATE_INIT word.
  int init_dsec;
  int init_sec;
  int init_min;
  int init_hour;
  int init_day;
  int init_month;
  int init_year;

  always_comb begin
    init_dsec  = int'(DATE_INIT[3:0]);
    init_sec   = bcd2(DATE_INIT[11:8],  DATE_INIT[7:4]);
    init_min   = bcd2(DATE_INIT[19:16], DATE_INIT[15:12]);
    init_hour  = bcd2(DATE_INIT[25:24], DATE_INIT[23:20]);
    init_year  = bcd2(DATE_INIT[33:30], DATE_INIT[29:26]);
    init_month = bcd2(DATE_INIT[41:38], DATE_INIT[37:34]);
    init_day   = bcd2(DATE_INIT[47:46], DATE_INIT[45:42]);
  end

  // Small counters: decisecond/second/minute 0..59, hour 0..23, day 1..31,
  // month 1..12, year 0..99.
  logic [6:0] dsec_q, sec_q, min_q, hour_q, day_q, month_q, year_q;
  logic [47:0] elapsed_q;
  logic [31:0] div_q;
  logic        tick_q;

  assign tick_o = tick_q;

  // One /10 per displayed field, shared by the high and low BCD digit.
  logic [6:0] q10_sec, q10_min, q10_hour, q10_day, q10_month, q10_year;
  assign q10_sec   = sec_q   / 7'd10;
  assign q10_min   = min_q   / 7'd10;
  assign q10_hour  = hour_q  / 7'd10;
  assign q10_day   = day_q   / 7'd10;
  assign q10_month = month_q / 7'd10;
  assign q10_year  = year_q  / 7'd10;

  always_comb begin
    date_word_o = 48'd0;
    date_word_o[3:0]   = 4'(dsec_q);
    date_word_o[7:4]   = 4'(sec_q   - (q10_sec   * 7'd10));
    date_word_o[11:8]  = 4'(q10_sec);
    date_word_o[15:12] = 4'(min_q   - (q10_min   * 7'd10));
    date_word_o[19:16] = 4'(q10_min);
    date_word_o[23:20] = 4'(hour_q  - (q10_hour  * 7'd10));
    date_word_o[25:24] = 2'(q10_hour);
    date_word_o[29:26] = 4'(year_q  - (q10_year  * 7'd10));
    date_word_o[33:30] = 4'(q10_year);
    date_word_o[37:34] = 4'(month_q - (q10_month * 7'd10));
    date_word_o[41:38] = 4'(q10_month);
    date_word_o[45:42] = 4'(day_q   - (q10_day   * 7'd10));
    date_word_o[47:46] = 2'(q10_day);
  end

  assign seconds_o = elapsed_q;

  // Synchronous reset: the calendar registers reset to the BCD DATE_INIT
  // value, which is not a legal asynchronous reset value for the Gowin
  // DFF legalizer.  The board reset is already synchronised to clk, so a
  // synchronous reset costs no behaviour there and keeps the full 138K
  // synthesis legal.  It also keeps the directed RTC test's "init date is
  // visible immediately after reset" contract.
  always_ff @(posedge clk) begin
    if (rst) begin
      dsec_q   <= init_dsec;
      sec_q    <= init_sec;
      min_q    <= init_min;
      hour_q   <= init_hour;
      day_q    <= init_day;
      month_q  <= init_month;
      year_q   <= init_year;
      elapsed_q <= 48'd0;
      div_q    <= 32'd0;
      tick_q   <= 1'b0;
    end else begin
      tick_q <= 1'b0;

      if (div_q == 32'(DIV - 1)) begin
        div_q <= 32'd0;
        tick_q <= 1'b1;

        // Elapsed seconds (CTIME/STIME).
        if (dsec_q == 9)
          elapsed_q <= elapsed_q + 48'd1;

        // 10 Hz tick: carry decisecond -> second -> minute -> hour -> date.
        if (dsec_q != 9) begin
          dsec_q <= dsec_q + 1;
        end else begin
          dsec_q <= 0;
          if (sec_q != 59) begin
            sec_q <= sec_q + 1;
          end else begin
            sec_q <= 0;
            if (min_q != 59) begin
              min_q <= min_q + 1;
            end else begin
              min_q <= 0;
              if (hour_q != 23) begin
                hour_q <= hour_q + 1;
              end else begin
                hour_q <= 0;
                if (day_q != days_in_month(month_q, year_q)) begin
                  day_q <= day_q + 1;
                end else begin
                  day_q <= 1;
                  if (month_q != 12) begin
                    month_q <= month_q + 1;
                  end else begin
                    month_q <= 1;
                    year_q  <= (year_q == 99) ? 0 : (year_q + 1);
                  end
                end
              end
            end
          end
        end
      end else begin
        div_q <= div_q + 32'd1;
      end
    end
  end

endmodule

`endif  // BESM6_RTC_SV
