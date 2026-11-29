// Logical memory interface for operand words.  The eight 50-bit store-buffer
// registers mirror the BRZ owner in the gate composite.  External storage is
// a ready/valid port: this module does not model RAS/CAS, refresh or DRAM
// arbitration and does not execute guest instructions.
`ifndef BESM6_MEMORY_IF_SV
`define BESM6_MEMORY_IF_SV

module besm6_memory_if (
  input  logic                     clk,
  input  logic                     rst,
  input  logic                     clear_i,
  input  logic                     req_i,
  input  logic                     write_i,
  input  logic [14:0]              addr_i,
  input  logic [47:0]              wdata_i,
  input  logic                     ext_ready_i,
  input  logic [47:0]              ext_rdata_i,

  output logic                     ready_o,
  output logic [47:0]              rdata_o,
  output logic [49:0]              store_word_o,
  output logic [49:0]              store_buffer_o [0:7]
);
  import besm6_pkg::*;

  logic [2:0] slot;

  assign slot = addr_i[2:0];
  assign ready_o = req_i && ext_ready_i;
  assign store_word_o = {2'b00, wdata_i};
  assign rdata_o = write_i ? store_buffer_o[slot][47:0] : ext_rdata_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst || clear_i) begin
      for (int i = 0; i < STORE_COUNT; i++) begin
        store_buffer_o[i] <= 50'd0;
      end
    end else if (req_i && write_i && ext_ready_i) begin
      // Control bits 48/49 are hardwired zero in the frozen composite.
      store_buffer_o[slot] <= {2'b00, wdata_i};
    end
  end
endmodule

`endif  // BESM6_MEMORY_IF_SV
