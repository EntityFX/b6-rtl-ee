// Gowin DDR3 word-bridge integration placeholder.
//
// This file is intentionally NOT a DDR3 controller.  The GW5AST SOM DDR3
// interface needs the Gowin DDR3 Memory Controller IP (pin/PHY/training/
// timing configuration generated in Gowin EDA) and a word-to-burst adapter.
// That IP is not installed in this environment, so this checked-in module is
// an explicit failure seam:
//
//   * ready_o is never asserted;
//   * error_o is asserted to make a software-visible "no DDR3 backend" fault;
//   * all DDR3 outputs are held inactive.
//
// Replace this module (or its body) with the generated Gowin IP wrapper when
// building the 128K DDR3 backend.  The 128K external-SRAM backend in
// besm6_mem_extsram.sv is fully RTL and is the simulation/board-contingency
// path.  Do not replace this placeholder with an inferred 131072 x 48 array:
// that would exceed the 6.12 Mb B-SRAM budget and is exactly what the profile
// split is meant to avoid.
`ifndef BESM6_GOWIN_DDR3_WORD_BRIDGE_SV
`define BESM6_GOWIN_DDR3_WORD_BRIDGE_SV

module besm6_gowin_ddr3_word_bridge #(
  parameter int WORDS  = 131072,
  parameter int ADDR_W = 17
) (
  input  logic               clk,
  input  logic               rst,
  input  logic               req_i,
  input  logic               write_i,
  input  logic [ADDR_W-1:0]  addr_i,
  input  logic [47:0]        wdata_i,
  output logic               ready_o,
  output logic [47:0]        rdata_o,
  output logic               error_o,

  output logic [13:0]        ddr3_a,
  output logic [2:0]         ddr3_ba,
  output logic               ddr3_cas_n,
  output logic               ddr3_cke,
  output logic               ddr3_ck_p,
  output logic               ddr3_ck_n,
  output logic               ddr3_cs_n,
  output logic               ddr3_ras_n,
  output logic               ddr3_reset_n,
  output logic               ddr3_we_n,
  output logic               ddr3_odt,
  inout  wire  [15:0]        ddr3_dq,
  inout  wire  [1:0]         ddr3_dqs_p,
  inout  wire  [1:0]         ddr3_dqs_n,
  output logic [1:0]         ddr3_dm
);
  assign ready_o = 1'b0;
  assign rdata_o = 48'd0;
  assign error_o = req_i;

  assign ddr3_a       = 14'd0;
  assign ddr3_ba      = 3'd0;
  assign ddr3_cas_n   = 1'b1;
  assign ddr3_cke     = 1'b0;
  assign ddr3_ck_p    = 1'b0;
  assign ddr3_ck_n    = 1'b1;
  assign ddr3_cs_n    = 1'b1;
  assign ddr3_ras_n   = 1'b1;
  assign ddr3_reset_n = 1'b0;
  assign ddr3_we_n    = 1'b1;
  assign ddr3_odt     = 1'b0;
  assign ddr3_dm      = 2'b00;

  // Keep the unused inputs referenced without implying a controller.
  logic unused;
  assign unused = clk ^ rst ^ write_i ^ addr_i[0] ^ wdata_i[0];
endmodule

`endif  // BESM6_GOWIN_DDR3_WORD_BRIDGE_SV
