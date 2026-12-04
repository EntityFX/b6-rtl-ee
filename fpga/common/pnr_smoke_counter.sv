// Tiny counter used only by fpga/*/run_pnr.ps1 -Mode Smoke.
//
// The port names intentionally match the active IO_LOC entries in
// fpga/tang60k/tang60k_dock.cst and fpga/tang138k/tang138k_dock.cst, so the
// smoke run exercises the real CST parser and the real OSS chipdb without
// synthesising the BESM-6 SoC.  It is not a board top and is not part of the
// product RTL.
`ifndef PNR_SMOKE_COUNTER_SV
`define PNR_SMOKE_COUNTER_SV

module pnr_smoke_counter (
  input  wire       clk_50m_i,
  input  wire       dock_rst_n_i,
  input  wire [1:0] key_i,
  input  wire       uart_rx_i,
  input  wire       sd_miso_i,

  output wire       uart_tx_o,
  output wire       sd_sclk_o,
  output wire       sd_mosi_o,
  output wire       sd_cs_n_o,
  output wire [7:0] led_o
);

  reg [23:0] cnt_q;

  always @(posedge clk_50m_i) begin
    if (!dock_rst_n_i)
      cnt_q <= 24'd0;
    else
      cnt_q <= cnt_q + 24'd1;
  end

  assign led_o     = cnt_q[23:16] ^ {6'd0, key_i};
  assign uart_tx_o = cnt_q[10] ^ uart_rx_i;
  assign sd_sclk_o = cnt_q[5];
  assign sd_mosi_o = cnt_q[4] ^ sd_miso_i;
  assign sd_cs_n_o = ~cnt_q[6];

endmodule

`endif  // PNR_SMOKE_COUNTER_SV
