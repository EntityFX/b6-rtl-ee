// External asynchronous 48-bit word SRAM adapter for the BESM-6 SoC.
//
// This is the concrete, vendor-neutral 128K-word backend: 131072 x 48 =
// 6.29 Mb, which exceeds the GW5AST 6.12 Mb B-SRAM budget.  A 1M x 48 (or
// larger) external SRAM on a daughterboard is required; the Tang Mega 138K
// Dock itself does not carry this device.  Use this backend when the board
// revision has external SRAM instead of (or in addition to) the SOM DDR3.
//
// The adapter converts the SoC's held req/ready word handshake into one
// asynchronous SRAM access.  Address, chip select and output/write enables are
// asserted in the request cycle; data is captured and ready_o is raised one
// cycle later.  At 33 MHz this leaves a 30 ns cycle for the external part.
// Byte enables are exposed but BESM-6 words are written as full 48-bit words
// (all six byte lanes low during a write).
`ifndef BESM6_MEM_EXTSRAM_SV
`define BESM6_MEM_EXTSRAM_SV

module besm6_mem_extsram #(
  parameter int WORDS  = 131072,
  parameter int ADDR_W = 17
) (
  input  logic              clk,
  input  logic              rst,

  // SoC word port.
  input  logic              req_i,
  input  logic              write_i,
  input  logic [ADDR_W-1:0] addr_i,
  input  logic [47:0]       wdata_i,
  output logic              ready_o,
  output logic [47:0]       rdata_o,
  output logic              error_o,

  // External SRAM pins (top level drives the inout dq bus).
  output logic [ADDR_W-1:0] sram_addr_o,
  output logic [47:0]       sram_dq_o,
  input  logic [47:0]       sram_dq_i,
  output logic              sram_dq_oe_o,
  output logic [5:0]        sram_be_n_o,
  output logic              sram_cs_n_o,
  output logic              sram_oe_n_o,
  output logic              sram_we_n_o
);
  logic        active_q;
  logic [47:0] rdata_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      active_q <= 1'b0;
      rdata_q  <= 48'd0;
    end else begin
      active_q <= req_i && !active_q;
      if (req_i && !active_q && !write_i)
        rdata_q <= sram_dq_i;
    end
  end

  assign sram_addr_o  = addr_i;
  assign sram_dq_o    = wdata_i;
  assign sram_dq_oe_o = req_i && write_i;
  assign sram_be_n_o  = write_i ? 6'b000000 : 6'b111111;
  assign sram_cs_n_o  = ~req_i;
  assign sram_oe_n_o  = ~(req_i && !write_i);
  assign sram_we_n_o  = ~(req_i && write_i);

  // ready_o is a one-cycle pulse after the request is accepted.  A held req_i
  // therefore cannot restart a second access until the SoC deasserts it.
  assign ready_o = active_q;
  assign rdata_o = rdata_q;
  assign error_o = 1'b0;
endmodule

`endif  // BESM6_MEM_EXTSRAM_SV
