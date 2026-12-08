// 128K-word DDR3 backend seam for the BESM-6 Tang Mega 138K profile.
//
// 128K x 48 = 6.29 Mb, which does not fit the GW5AST 6.12 Mb B-SRAM budget.
// The SOM carries 1 GB of DDR3, so the physical word array belongs there.  A
// DDR3 PHY and memory controller are board/vendor IP, not something this
// repository can infer from an RTL array: doing so would silently create a
// 6.29 Mb on-chip memory and defeat the reason for this profile.
//
// This module therefore exposes the SoC's 48-bit word handshake and the raw
// DDR3 pins.  For synthesis it instantiates besm6_gowin_ddr3_word_bridge, the
// single integration seam that must be completed with the Gowin DDR3 Memory
// Controller IP (generated in Gowin EDA) plus a 48-bit word <-> AXI/native
// burst adapter.  The checked-in bridge is an explicit non-functional
// placeholder: it never asserts ready_o, so a 128K DDR3 build cannot silently
// "work" by aliasing internal RAM.  See fpga/tang138k/README.md.
//
// With BESM6_SIM defined a behavioral 48-bit array is used instead, which lets
// elaboration, parameter checks and small simulations run without the vendor
// IP.  That model is simulation-only and is never part of a bitstream.
`ifndef BESM6_MEM_DDR3_SV
`define BESM6_MEM_DDR3_SV

module besm6_mem_ddr3 #(
  parameter int WORDS  = 131072,
  parameter int ADDR_W = 17
) (
  input  logic               clk,
  input  logic               rst,

  // SoC word port.
  input  logic               req_i,
  input  logic               write_i,
  input  logic [ADDR_W-1:0]  addr_i,
  input  logic [47:0]        wdata_i,
  output logic               ready_o,
  output logic [47:0]        rdata_o,
  output logic               error_o,

  // DDR3 device pins (1 GB SOM, two x16 devices => 32-bit DQ, 15-bit row).
  output logic [14:0]        ddr3_a,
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
  inout  wire  [31:0]        ddr3_dq,
  inout  wire  [3:0]         ddr3_dqs_p,
  inout  wire  [3:0]         ddr3_dqs_n,
  output logic [3:0]         ddr3_dm
);
`ifdef BESM6_SIM
  logic [47:0] mem [0:WORDS-1];
  logic        ready_q;
  logic [47:0] rdata_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      ready_q <= 1'b0;
    end else begin
      ready_q <= req_i;
      if (req_i && write_i)
        mem[addr_i] <= wdata_i;
      else if (req_i)
        rdata_q <= mem[addr_i];
    end
  end

  assign ready_o = ready_q;
  assign rdata_o = rdata_q;
  assign error_o = 1'b0;

  // Keep the DDR3 pins defined and inactive in the behavioral model.
  assign ddr3_a       = 15'd0;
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
  assign ddr3_dm      = 4'b0000;
`else
  besm6_gowin_ddr3_word_bridge #(
    .WORDS(WORDS),
    .ADDR_W(ADDR_W)
  ) u_bridge (
    .clk(clk),
    .rst(rst),
    .req_i(req_i),
    .write_i(write_i),
    .addr_i(addr_i),
    .wdata_i(wdata_i),
    .ready_o(ready_o),
    .rdata_o(rdata_o),
    .error_o(error_o),
    .ddr3_a(ddr3_a),
    .ddr3_ba(ddr3_ba),
    .ddr3_cas_n(ddr3_cas_n),
    .ddr3_cke(ddr3_cke),
    .ddr3_ck_p(ddr3_ck_p),
    .ddr3_ck_n(ddr3_ck_n),
    .ddr3_cs_n(ddr3_cs_n),
    .ddr3_ras_n(ddr3_ras_n),
    .ddr3_reset_n(ddr3_reset_n),
    .ddr3_we_n(ddr3_we_n),
    .ddr3_odt(ddr3_odt),
    .ddr3_dq(ddr3_dq),
    .ddr3_dqs_p(ddr3_dqs_p),
    .ddr3_dqs_n(ddr3_dqs_n),
    .ddr3_dm(ddr3_dm)
  );
`endif
endmodule

`endif  // BESM6_MEM_DDR3_SV
