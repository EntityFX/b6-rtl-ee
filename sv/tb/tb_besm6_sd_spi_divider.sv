// tb_besm6_sd_spi_divider -- directed SD SPI identification-clock test.
//
// The SD card must see <= 400 kHz during identification.  The board modules
// derive the half-period divider from the SoC clock:
//
//   DIV_INIT_HALF = ceil(CLK_HZ / 800_000)
//
// This test clocks four streaming SD engines at the four supported SoC
// dividers and measures the SCLK high and low phase during the power-up
// 0xFF stream.  It checks the divider ratio (half period = DIV_INIT_HALF
// SoC cycles) rather than relying on a source-text assumption.
`timescale 1ns/1ps
`ifndef TB_BESM6_SD_SPI_DIVIDER_SV
`define TB_BESM6_SD_SPI_DIVIDER_SV

module tb_besm6_sd_spi_divider;
  logic clk50 = 1'b0;
  always #10 clk50 = ~clk50;   // 50 MHz
  // Direct 20 MHz clock for the optional PLL profile SD divisor.
  logic clk20 = 1'b0;
  always #25 clk20 = ~clk20;   // 20 MHz
  logic rst = 1'b1;

  logic soc2, soc4, soc5, soc6;
  logic soc3;
  logic pix2, pix4, pix5, pix6, pix3, p5, lk, stub;

  besm6_tang_clock #(.SOC_CLK_DIV(2)) u_clk2 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc2), .clk_pix_o(pix2),
    .clk_pix_5x_o(p5), .pll_locked_o(lk), .clock_stub_o(stub));
  besm6_tang_clock #(.SOC_CLK_DIV(3)) u_clk3 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc3), .clk_pix_o(pix3),
    .clk_pix_5x_o(), .pll_locked_o(), .clock_stub_o());
  besm6_tang_clock #(.SOC_CLK_DIV(4)) u_clk4 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc4), .clk_pix_o(pix4),
    .clk_pix_5x_o(), .pll_locked_o(), .clock_stub_o());
  besm6_tang_clock #(.SOC_CLK_DIV(5)) u_clk5 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc5), .clk_pix_o(pix5),
    .clk_pix_5x_o(), .pll_locked_o(), .clock_stub_o());
  besm6_tang_clock #(.SOC_CLK_DIV(6)) u_clk6 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc6), .clk_pix_o(pix6),
    .clk_pix_5x_o(), .pll_locked_o(), .clock_stub_o());

  localparam int HALF2 = (25_000_000 + 800_000 - 1) / 800_000;  // 32
  localparam int HALF3 = (16_666_666 + 800_000 - 1) / 800_000;  // 21
  localparam int HALF4 = (12_500_000 + 800_000 - 1) / 800_000;  // 16
  localparam int HALF5 = (10_000_000 + 800_000 - 1) / 800_000;  // 13
  localparam int HALF6 = (8_333_333 + 800_000 - 1) / 800_000;   // 11
  localparam int HALF20 = (20_000_000 + 800_000 - 1) / 800_000; // 25

  logic s2_clk, s3_clk, s4_clk, s5_clk, s6_clk, s20_clk;
  logic s2_cs, s3_cs, s4_cs, s5_cs, s6_cs, s20_cs;

  besm6_sd_spi_stream #(.DIV_INIT_HALF(HALF2), .DIV_FAST_HALF(2)) u_sd2 (
    .clk(soc2), .rst(rst), .start_i(1'b0), .ready_o(), .init_error_o(),
    .busy_o(), .status_o(),
    .rd_req_i(1'b0), .rd_sector_i(32'd0), .rd_start_o(),
    .rd_byte_valid_o(), .rd_byte_o(), .rd_byte_ready_i(1'b1),
    .rd_done_o(), .rd_error_o(),
    .wr_req_i(1'b0), .wr_sector_i(32'd0), .wr_start_o(),
    .wr_byte_valid_i(1'b0), .wr_byte_i(8'd0), .wr_byte_ready_o(),
    .wr_done_o(), .wr_error_o(),
    .sd_sclk_o(s2_clk), .sd_mosi_o(), .sd_miso_i(1'b1), .sd_cs_n_o(s2_cs));

  besm6_sd_spi_stream #(.DIV_INIT_HALF(HALF3), .DIV_FAST_HALF(2)) u_sd3 (
    .clk(soc3), .rst(rst), .start_i(1'b0), .ready_o(), .init_error_o(),
    .busy_o(), .status_o(),
    .rd_req_i(1'b0), .rd_sector_i(32'd0), .rd_start_o(),
    .rd_byte_valid_o(), .rd_byte_o(), .rd_byte_ready_i(1'b1),
    .rd_done_o(), .rd_error_o(),
    .wr_req_i(1'b0), .wr_sector_i(32'd0), .wr_start_o(),
    .wr_byte_valid_i(1'b0), .wr_byte_i(8'd0), .wr_byte_ready_o(),
    .wr_done_o(), .wr_error_o(),
    .sd_sclk_o(s3_clk), .sd_mosi_o(), .sd_miso_i(1'b1), .sd_cs_n_o(s3_cs));

  besm6_sd_spi_stream #(.DIV_INIT_HALF(HALF4), .DIV_FAST_HALF(2)) u_sd4 (
    .clk(soc4), .rst(rst), .start_i(1'b0), .ready_o(), .init_error_o(),
    .busy_o(), .status_o(),
    .rd_req_i(1'b0), .rd_sector_i(32'd0), .rd_start_o(),
    .rd_byte_valid_o(), .rd_byte_o(), .rd_byte_ready_i(1'b1),
    .rd_done_o(), .rd_error_o(),
    .wr_req_i(1'b0), .wr_sector_i(32'd0), .wr_start_o(),
    .wr_byte_valid_i(1'b0), .wr_byte_i(8'd0), .wr_byte_ready_o(),
    .wr_done_o(), .wr_error_o(),
    .sd_sclk_o(s4_clk), .sd_mosi_o(), .sd_miso_i(1'b1), .sd_cs_n_o(s4_cs));

  besm6_sd_spi_stream #(.DIV_INIT_HALF(HALF5), .DIV_FAST_HALF(2)) u_sd5 (
    .clk(soc5), .rst(rst), .start_i(1'b0), .ready_o(), .init_error_o(),
    .busy_o(), .status_o(),
    .rd_req_i(1'b0), .rd_sector_i(32'd0), .rd_start_o(),
    .rd_byte_valid_o(), .rd_byte_o(), .rd_byte_ready_i(1'b1),
    .rd_done_o(), .rd_error_o(),
    .wr_req_i(1'b0), .wr_sector_i(32'd0), .wr_start_o(),
    .wr_byte_valid_i(1'b0), .wr_byte_i(8'd0), .wr_byte_ready_o(),
    .wr_done_o(), .wr_error_o(),
    .sd_sclk_o(s5_clk), .sd_mosi_o(), .sd_miso_i(1'b1), .sd_cs_n_o(s5_cs));

  besm6_sd_spi_stream #(.DIV_INIT_HALF(HALF6), .DIV_FAST_HALF(2)) u_sd6 (
    .clk(soc6), .rst(rst), .start_i(1'b0), .ready_o(), .init_error_o(),
    .busy_o(), .status_o(),
    .rd_req_i(1'b0), .rd_sector_i(32'd0), .rd_start_o(),
    .rd_byte_valid_o(), .rd_byte_o(), .rd_byte_ready_i(1'b1),
    .rd_done_o(), .rd_error_o(),
    .wr_req_i(1'b0), .wr_sector_i(32'd0), .wr_start_o(),
    .wr_byte_valid_i(1'b0), .wr_byte_i(8'd0), .wr_byte_ready_o(),
    .wr_done_o(), .wr_error_o(),
    .sd_sclk_o(s6_clk), .sd_mosi_o(), .sd_miso_i(1'b1), .sd_cs_n_o(s6_cs));

  // Optional 20 MHz PLL profile: direct 20 MHz TB clock, derived half=25.
  besm6_sd_spi_stream #(.DIV_INIT_HALF(HALF20), .DIV_FAST_HALF(2)) u_sd20 (
    .clk(clk20), .rst(rst), .start_i(1'b0), .ready_o(), .init_error_o(),
    .busy_o(), .status_o(),
    .rd_req_i(1'b0), .rd_sector_i(32'd0), .rd_start_o(),
    .rd_byte_valid_o(), .rd_byte_o(), .rd_byte_ready_i(1'b1),
    .rd_done_o(), .rd_error_o(),
    .wr_req_i(1'b0), .wr_sector_i(32'd0), .wr_start_o(),
    .wr_byte_valid_i(1'b0), .wr_byte_i(8'd0), .wr_byte_ready_o(),
    .wr_done_o(), .wr_error_o(),
    .sd_sclk_o(s20_clk), .sd_mosi_o(), .sd_miso_i(1'b1), .sd_cs_n_o(s20_cs));

  // Measure one complete high phase and the following low phase of each SCLK.
  // meas_en is set between pulses, so the first captured rising edge starts a
  // full phase.
  logic meas_en = 1'b0;
  time e2_hi, e3_hi, e4_hi, e5_hi, e6_hi;   // first rising edge
  time e2_lo, e3_lo, e4_lo, e5_lo, e6_lo;   // first falling edge
  time e2_hi2, e3_hi2, e4_hi2, e5_hi2, e6_hi2; // second rising edge
  time e20_hi, e20_lo, e20_hi2;

  always @(posedge s2_clk) if (meas_en) begin
    if (e2_hi == 0) e2_hi = $time;
    else if (e2_lo != 0 && e2_hi2 == 0) e2_hi2 = $time;
  end
  always @(negedge s2_clk) if (meas_en && e2_hi != 0 && e2_lo == 0)
    e2_lo = $time;

  always @(posedge s3_clk) if (meas_en) begin
    if (e3_hi == 0) e3_hi = $time;
    else if (e3_lo != 0 && e3_hi2 == 0) e3_hi2 = $time;
  end
  always @(negedge s3_clk) if (meas_en && e3_hi != 0 && e3_lo == 0)
    e3_lo = $time;

  always @(posedge s4_clk) if (meas_en) begin
    if (e4_hi == 0) e4_hi = $time;
    else if (e4_lo != 0 && e4_hi2 == 0) e4_hi2 = $time;
  end
  always @(negedge s4_clk) if (meas_en && e4_hi != 0 && e4_lo == 0)
    e4_lo = $time;

  always @(posedge s5_clk) if (meas_en) begin
    if (e5_hi == 0) e5_hi = $time;
    else if (e5_lo != 0 && e5_hi2 == 0) e5_hi2 = $time;
  end
  always @(negedge s5_clk) if (meas_en && e5_hi != 0 && e5_lo == 0)
    e5_lo = $time;

  always @(posedge s6_clk) if (meas_en) begin
    if (e6_hi == 0) e6_hi = $time;
    else if (e6_lo != 0 && e6_hi2 == 0) e6_hi2 = $time;
  end
  always @(negedge s6_clk) if (meas_en && e6_hi != 0 && e6_lo == 0)
    e6_lo = $time;

  always @(posedge s20_clk) if (meas_en) begin
    if (e20_hi == 0) e20_hi = $time;
    else if (e20_lo != 0 && e20_hi2 == 0) e20_hi2 = $time;
  end
  always @(negedge s20_clk) if (meas_en && e20_hi != 0 && e20_lo == 0)
    e20_lo = $time;

  integer errors = 0;

  task automatic check_time(input string name, input time got, input time exp);
    begin
      if (got != exp) begin
        errors = errors + 1;
        $display("SD_DIV_FAIL %s got=%0t want=%0t", name, got, exp);
      end else begin
        $display("SD_DIV_OK %s = %0t", name, got);
      end
    end
  endtask

  initial begin
    e2_hi = 0; e3_hi = 0; e4_hi = 0; e5_hi = 0; e6_hi = 0;
    e2_lo = 0; e3_lo = 0; e4_lo = 0; e5_lo = 0; e6_lo = 0;
    e2_hi2 = 0; e3_hi2 = 0; e4_hi2 = 0; e5_hi2 = 0; e6_hi2 = 0;
    e20_hi = 0; e20_lo = 0; e20_hi2 = 0;

    repeat (10) @(posedge clk50);
    rst = 1'b0;
    repeat (40) @(posedge clk50);
    meas_en = 1'b1;

    // The power-up phase sends ten 0xFF bytes; 20 us captures several clocks
    // at every profile without reaching the first command.
    #20_000;

    // The byte engine spends DIV cycles in the high phase and DIV+1 in the
    // low phase (SB_RISE = DIV, SB_FALL + SB_DRIVE = DIV+1).  The resulting
    // SCLK is CLK_HZ/(2*DIV+1), still <= 400 kHz for every profile.
    check_time("sd_init_high_soc2", e2_lo - e2_hi, HALF2 * 2 * 20);
    check_time("sd_init_low_soc2",  e2_hi2 - e2_lo, (HALF2 + 1) * 2 * 20);
    check_time("sd_init_high_soc3", e3_lo - e3_hi, HALF3 * 3 * 20);
    check_time("sd_init_low_soc3",  e3_hi2 - e3_lo, (HALF3 + 1) * 3 * 20);
    check_time("sd_init_high_soc4", e4_lo - e4_hi, HALF4 * 4 * 20);
    check_time("sd_init_low_soc4",  e4_hi2 - e4_lo, (HALF4 + 1) * 4 * 20);
    check_time("sd_init_high_soc5", e5_lo - e5_hi, HALF5 * 5 * 20);
    check_time("sd_init_low_soc5",  e5_hi2 - e5_lo, (HALF5 + 1) * 5 * 20);
    check_time("sd_init_high_soc6", e6_lo - e6_hi, HALF6 * 6 * 20);
    check_time("sd_init_low_soc6",  e6_hi2 - e6_lo, (HALF6 + 1) * 6 * 20);
    check_time("sd_init_high_20m", e20_lo - e20_hi, HALF20 * 50);
    check_time("sd_init_low_20m",  e20_hi2 - e20_lo, (HALF20 + 1) * 50);

    $display("SD_DIV_TABLE 25MHz=%0d 16.67MHz=%0d 12.5MHz=%0d 10MHz=%0d 8.33MHz=%0d 20MHz=%0d (init half cycles)",
             HALF2, HALF3, HALF4, HALF5, HALF6, HALF20);

    if (errors == 0)
      $display("TB_BESM6_SD_SPI_DIVIDER PASS");
    else
      $display("TB_BESM6_SD_SPI_DIVIDER FAIL errors=%0d", errors);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SD_SPI_DIVIDER_SV
