  // ---------------------------------------------------------------------
  // Board 50 MHz oscillator -> SoC and pixel clocks.
  // ---------------------------------------------------------------------
  logic clk_soc;
  logic clk_pix;
  logic clk_pix_5x;
  logic pll_locked;
  logic clock_stub;
  logic rst_async;

  assign rst_async = ~dock_rst_n_i;

  besm6_tang_clock #(
    .PLL_IMPL(PLL_IMPL),
    .SOC_CLK_DIV(SOC_CLK_DIV)
  ) u_clock (
    .clk_50m_i   (clk_50m_i),
    .rst_i       (rst_async),
    .clk_soc_o   (clk_soc),
    .clk_pix_o   (clk_pix),
    .clk_pix_5x_o(clk_pix_5x),
    .pll_locked_o(pll_locked),
    .clock_stub_o(clock_stub)
  );

