// Static-check wrappers for the three Tang memory profiles.
//
// These wrappers have no board ports: they exist only so Icarus/Yosys can
// elaborate each parameterization without a board harness.  The synthesis
// source list (besm6_tang138k.f) does not include this file.
`ifndef BESM6_TANG138K_CHECK_WRAPPERS_SV
`define BESM6_TANG138K_CHECK_WRAPPERS_SV

module besm6_tang138k_32k_check;
  besm6_tang138k_top #(
    .MEM_PROFILE(0),
    .MEM_128K_BACKEND(1)
  ) dut ();
endmodule

module besm6_tang138k_64k_check;
  besm6_tang138k_top #(
    .MEM_PROFILE(1),
    .MEM_128K_BACKEND(1)
  ) dut ();
endmodule

module besm6_tang138k_128k_sram_check;
  besm6_tang138k_top #(
    .MEM_PROFILE(2),
    .MEM_128K_BACKEND(1)
  ) dut ();
endmodule

module besm6_tang138k_128k_ddr3_check;
  besm6_tang138k_top #(
    .MEM_PROFILE(2),
    .MEM_128K_BACKEND(0)
  ) dut ();
endmodule

// 138K full machine: 64K BSRAM, SD menu, full print/media/math, no PLL.
// VIDEO_ENABLE is selectable; both parameterizations must elaborate.
module besm6_tang138k_full_video_check;
  besm6_tang138k_full_top #(
    .VIDEO_ENABLE(1'b1)
  ) dut ();
endmodule

module besm6_tang138k_full_novideo_check;
  besm6_tang138k_full_top #(
    .VIDEO_ENABLE(1'b0)
  ) dut ();
endmodule

module besm6_tang138k_full_compact_check;
  besm6_tang138k_full_top #(
    .VIDEO_ENABLE(1'b1),
    .VIDEO_COMPACT(1'b1)
  ) dut ();
endmodule

// Clock-profile wrappers: every supported stub divider must elaborate with a
// matching CLK_HZ, and the pixel clock stays 50/2.
module besm6_tang138k_clk25_check;
  besm6_tang138k_top #(
    .SOC_CLK_DIV(2),
    .CLK_HZ(25_000_000)
  ) dut ();
endmodule

module besm6_tang138k_clk12m5_check;
  besm6_tang138k_top #(
    .SOC_CLK_DIV(4),
    .CLK_HZ(12_500_000)
  ) dut ();
endmodule

module besm6_tang138k_clk10_check;
  besm6_tang138k_top #(
    .SOC_CLK_DIV(5),
    .CLK_HZ(10_000_000)
  ) dut ();
endmodule

module besm6_tang138k_clk8m33_check;
  besm6_tang138k_top #(
    .SOC_CLK_DIV(6),
    .CLK_HZ(8_333_333)
  ) dut ();
endmodule

module besm6_tang138k_clk16m67_check;
  besm6_tang138k_top #(
    .SOC_CLK_DIV(3),
    .CLK_HZ(16_666_666)
  ) dut ();
endmodule

// Cheap clock-divider profile elaboration: the stub instances only, no SoC.
module besm6_tang138k_clk_profiles_check;
  logic clk50, rst, soc2, soc3, soc4, soc5, soc6;
  logic pix2, pix3, pix4, pix5, pix6;
  logic p5a, p5b, p5c, p5d, p5e, lk2, lk3, lk4, lk5, lk6;
  logic st2, st3, st4, st5, st6;

  besm6_tang_clock #(.SOC_CLK_DIV(2)) u_div2 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc2), .clk_pix_o(pix2),
    .clk_pix_5x_o(p5a), .pll_locked_o(lk2), .clock_stub_o(st2));
  besm6_tang_clock #(.SOC_CLK_DIV(3)) u_div3 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc3), .clk_pix_o(pix3),
    .clk_pix_5x_o(p5e), .pll_locked_o(lk3), .clock_stub_o(st3));
  besm6_tang_clock #(.SOC_CLK_DIV(4)) u_div4 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc4), .clk_pix_o(pix4),
    .clk_pix_5x_o(p5b), .pll_locked_o(lk4), .clock_stub_o(st4));
  besm6_tang_clock #(.SOC_CLK_DIV(5)) u_div5 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc5), .clk_pix_o(pix5),
    .clk_pix_5x_o(p5c), .pll_locked_o(lk5), .clock_stub_o(st5));
  besm6_tang_clock #(.SOC_CLK_DIV(6)) u_div6 (
    .clk_50m_i(clk50), .rst_i(rst), .clk_soc_o(soc6), .clk_pix_o(pix6),
    .clk_pix_5x_o(p5d), .pll_locked_o(lk6), .clock_stub_o(st6));
endmodule

// 138K VGA board top: full machine, 6:6:6 RGB, HDMI/PS2/page_sel dropped.
module besm6_tang138k_vga_board_check;
  besm6_tang138k_vga_board_top dut ();
endmodule

// Recommended first-bitstream profile wrapper.
module besm6_tang138k_full_8m33_check;
  besm6_tang138k_full_8m33_top dut ();
endmodule

// 32K main-memory variant of the 8.33 MHz full machine (real 32768 words).
module besm6_tang138k_full_8m33_32k_check;
  besm6_tang138k_full_8m33_32k_top dut ();
endmodule

// Intermediate 16.667 MHz integer profile.
module besm6_tang138k_full_16m67_check;
  besm6_tang138k_full_16m67_top dut ();
endmodule

// Optional 20 MHz PLL performance profile (elaborates with clocks held low
// until the vendor PLLA wrapper is supplied; no simulation claim).
module besm6_tang138k_full_20m_pll_check;
  besm6_tang138k_full_20m_pll_top dut ();
endmodule

`endif  // BESM6_TANG138K_CHECK_WRAPPERS_SV
