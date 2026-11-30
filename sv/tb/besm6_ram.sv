// Simple single-cycle 32K x 48 external RAM for the RTL harness.
// This is a functional model, not a DRAM with RAS/CAS/refresh/arbitration.
`ifndef BESM6_RAM_SV
`define BESM6_RAM_SV

module besm6_ram #(
  parameter int WORDS = 32768
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         req_i,
  input  logic         write_i,
  input  logic [14:0]  addr_i,
  input  logic [47:0]  wdata_i,
  input  logic [14:0]  fetch_addr_i,
  output logic         ready_o,
  output logic [47:0]  rdata_o,
  output logic [47:0]  fetch_data_o
);
  logic [47:0] mem [0:WORDS-1];
  logic [8*256-1:0] mem_file;
  integer i;

  assign ready_o = req_i;
  // Architectural zero operand (C# ProcessorMemoryAccess.MemLoad/MemStore).
  assign rdata_o = (addr_i == 15'd0) ? 48'd0 : mem[addr_i];
  assign fetch_data_o = mem[fetch_addr_i];

  always_ff @(posedge clk) begin
    if (rst) begin
      // Reset contents are intentionally not cleared on every reset; the
      // testbench loads an explicit image before releasing reset.
    end else if (req_i && write_i && addr_i != 15'd0) begin
      mem[addr_i] <= wdata_i;
    end
  end

  initial begin
    for (i = 0; i < WORDS; i++) mem[i] = 48'd0;
    if ($value$plusargs("MEM=%s", mem_file)) begin
      $readmemh(mem_file, mem);
    end
  end
endmodule

`endif  // BESM6_RAM_SV
