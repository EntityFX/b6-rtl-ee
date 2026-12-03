// Single-port 48-bit block RAM for the Artix-7 A200T profile.
//
// The SoC memory controller holds req/addr/wdata stable for a whole memory
// cycle and expects a one-cycle ready completion, so this adapter registers
// the request and returns registered read data on the following cycle.  The
// memory itself has no reset and no initial block: the SoC boot ROM writes
// the bootstrap image through the normal SRAM write port.
//
// ADDR_W is the physical word-address width: 15 = 32K, 16 = 64K, 17 = 128K.
// The ram_style attribute asks Vivado to infer block RAM; this file does not
// claim a mapped implementation.
`ifndef BESM6_A200T_MEM_SV
`define BESM6_A200T_MEM_SV

module besm6_a200t_mem #(
  parameter int ADDR_W = 15,
  // Actual depth.  Normally WORDS == 1<<ADDR_W; the A200T top passes its
  // MEM_WORDS switch here while ADDR_W comes from PHYS_ADDR_W.
  parameter int WORDS  = (1 << ADDR_W)
) (
  input  logic                clk,
  input  logic                rst,
  input  logic                req_i,
  input  logic                write_i,
  input  logic [ADDR_W-1:0]   addr_i,
  input  logic [47:0]         wdata_i,
  input  logic [5:0]          be_i,
  output logic                ready_o,
  output logic [47:0]         rdata_o,
  output logic                error_o
);
  (* ram_style = "block" *) logic [47:0] mem [0:WORDS-1];

  logic                req_q;
  logic [47:0]         rdata_q;

  // BESM-6 words are full 48-bit words on this path.  be_i is accepted for
  // interface compatibility but is not used to mask writes.
  assign ready_o = req_q;
  assign rdata_o = rdata_q;
  assign error_o = 1'b0;

  always_ff @(posedge clk) begin
    if (rst) begin
      req_q   <= 1'b0;
      rdata_q <= 48'd0;
    end else begin
      req_q <= req_i;
      if (req_i) begin
        if (write_i)
          mem[addr_i] <= wdata_i;
        rdata_q <= mem[addr_i];
      end
    end
  end
endmodule

`endif  // BESM6_A200T_MEM_SV
