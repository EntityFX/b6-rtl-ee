// besm6_mem_debug_mux -- CPU-port idle-cycle debug read for the MEMORY page.
//
// The main memory has a single CPU port.  A true second read port would infer
// a dual-port BSRAM and double the main-memory block count (measured 192 DPB
// for 32K x 48 instead of 96), which does not fit the 60K budget.  This wrapper
// therefore shares the single port without ever stealing a cycle from a CPU
// access:
//
//   * a debug read is issued only in a cycle where cpu_req_i is low and no
//     debug read is already pending;
//   * cpu_ready_o is qualified with the previous-cycle CPU request, so the
//     one-cycle-later ready pulse from a debug read can never be mistaken for
//     the completion of a CPU access;
//   * a CPU request that arrives while a debug read is in flight is issued to
//     the memory in the very next cycle and sees its normal one-cycle-later
//     ready.  The CPU does not lose a cycle: the debug read occupied an idle
//     port cycle.
//
// The debug side is a req/ack handshake: hold dbg_req_i until dbg_ack_o; the
// word is valid on dbg_rdata_o in the ack cycle.
`ifndef BESM6_MEM_DEBUG_MUX_SV
`define BESM6_MEM_DEBUG_MUX_SV

module besm6_mem_debug_mux #(
  parameter int ADDR_W = 15
) (
  input  logic              clk,
  input  logic              rst,

  // CPU side (the SoC's sram_* port).
  input  logic              cpu_req_i,
  input  logic              cpu_write_i,
  input  logic [ADDR_W-1:0] cpu_addr_i,
  input  logic [47:0]       cpu_wdata_i,
  output logic              cpu_ready_o,
  output logic [47:0]       cpu_rdata_o,
  output logic              cpu_error_o,

  // Debug read side (SoC domain).
  input  logic              dbg_req_i,
  input  logic [ADDR_W-1:0] dbg_addr_i,
  output logic              dbg_ack_o,
  output logic [47:0]       dbg_rdata_o,

  // Single physical memory port.
  output logic              mem_req_o,
  output logic              mem_write_o,
  output logic [ADDR_W-1:0] mem_addr_o,
  output logic [47:0]       mem_wdata_o,
  input  logic              mem_ready_i,
  input  logic [47:0]       mem_rdata_i,
  input  logic              mem_error_i
);

  logic cpu_req_d;
  logic dbg_pending_q;
  logic dbg_accept;

  // A debug read may start only on a CPU-idle cycle.
  assign dbg_accept = dbg_req_i && !cpu_req_i && !dbg_pending_q;

  // The CPU always has priority; debug fills an otherwise idle port cycle.
  assign mem_req_o   = cpu_req_i | dbg_accept;
  assign mem_write_o = cpu_req_i ? cpu_write_i : 1'b0;
  assign mem_addr_o  = cpu_req_i ? cpu_addr_i : dbg_addr_i;
  assign mem_wdata_o = cpu_wdata_i;

  // Qualified so a debug read's ready pulse is not seen as a CPU completion.
  assign cpu_ready_o = mem_ready_i && cpu_req_d;
  assign cpu_rdata_o = mem_rdata_i;
  assign cpu_error_o = mem_error_i;

  // The debug word is valid in the same cycle as the acknowledgement.
  assign dbg_ack_o   = dbg_pending_q && mem_ready_i;
  assign dbg_rdata_o = mem_rdata_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      cpu_req_d     <= 1'b0;
      dbg_pending_q <= 1'b0;
    end else begin
      cpu_req_d <= cpu_req_i;
      if (dbg_accept)
        dbg_pending_q <= 1'b1;
      else if (dbg_pending_q && mem_ready_i)
        dbg_pending_q <= 1'b0;
    end
  end

endmodule

`endif  // BESM6_MEM_DEBUG_MUX_SV
