// Control probe: no PLL.  Two input clocks drive OSER10 FCLK/PCLK so the
// OSER10 + ELVDS_OBUF packing can be tested without any PLL placement.
module tmds_clk_probe (
  input  wire       pclk,
  input  wire       fclk,
  input  wire [9:0] d,
  output wire       tmds_d_p,
  output wire       tmds_d_n,
  output wire       tmds_clk_p,
  output wire       tmds_clk_n
);
  wire ser;
  OSER10 u_oser (
    .Q(ser),
    .D0(d[0]), .D1(d[1]), .D2(d[2]), .D3(d[3]), .D4(d[4]),
    .D5(d[5]), .D6(d[6]), .D7(d[7]), .D8(d[8]), .D9(d[9]),
    .PCLK(pclk), .FCLK(fclk), .RESET(1'b0)
  );
  ELVDS_OBUF u_data (.I(ser),   .O(tmds_d_p),   .OB(tmds_d_n));
  ELVDS_OBUF u_clk  (.I(pclk),  .O(tmds_clk_p), .OB(tmds_clk_n));
endmodule
