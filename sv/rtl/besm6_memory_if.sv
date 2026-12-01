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
  output logic [399:0]             store_buffer_flat_o
);
  import besm6_pkg::*;

  logic [2:0] slot;
  logic [49:0] store_q [0:7];
  genvar si;

  // Icarus Verilog 12 does not support unpacked-array module ports.
  for (si = 0; si < STORE_COUNT; si++) begin : gen_store_flat
    assign store_buffer_flat_o[si*50 +: 50] = store_q[si];
  end

  assign slot = addr_i[2:0];
  assign ready_o = req_i && ext_ready_i;
  assign store_word_o = {2'b00, wdata_i};
  // C# ProcessorMemoryAccess treats address 0 as the zero operand: reads
  // return zero and stores are ignored (the zero cell is never writable).
  assign rdata_o = (addr_i == 15'd0) ? 48'd0
                                      : (write_i ? store_q[slot][47:0] : ext_rdata_i);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      for (int i = 0; i < STORE_COUNT; i++) begin
        store_q[i] <= 50'd0;
      end
    end else if (clear_i) begin
      for (int i = 0; i < STORE_COUNT; i++) begin
        store_q[i] <= 50'd0;
      end
    end else if (req_i && write_i && ext_ready_i && addr_i != 15'd0) begin
      // Control bits 48/49 are hardwired zero in the frozen composite.
      store_q[slot] <= {2'b00, wdata_i};
    end
  end
endmodule

`endif  // BESM6_MEMORY_IF_SV
