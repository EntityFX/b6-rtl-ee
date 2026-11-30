// besm6_irq_ctrl -- self-contained external interrupt controller.
//
// Eight asynchronous level inputs are synchronized with a two-flop chain
// (meta_q -> sync_q) and captured into a sticky pending register on a rising
// edge.  This is the explicit policy:
//
//   * pending bit i is set on a 0 -> 1 transition of synchronized source i;
//   * a masked source still latches pending; the mask only gates the request;
//   * irq_ack_i is a one-cycle acknowledge.  It clears the highest-priority
//     *visible* pending bit.  While that source stays asserted it is blocked
//     from re-latching; it re-latches on the next rising edge after the source
//     returns low.  Holding irq_ack_i high acknowledges the next priority on
//     each following clock, so a normal driver pulses it once;
//   * bit 7 is the highest priority, bit 0 the lowest;
//   * irq_vector_o = irq_vector_base_i + selected_index.  With no visible
//     pending bit it is irq_vector_base_i and irq_o/irq_valid_o are low.
//
// All registers reset to zero and every combinational output has a default
// assignment, so no output depends on an X propagation from an uninitialized
// input or state bit.  The module owns only its synchronizer, pending, mask,
// base and ack policy; it contains no CPU state or CPU instance.
`ifndef BESM6_IRQ_CTRL_SV
`define BESM6_IRQ_CTRL_SV

module besm6_irq_ctrl (
  input  logic       clk,
  input  logic       rst,
  input  logic       clear_i,

  // External level inputs (asynchronous to clk).
  input  logic [7:0] irq_src_i,
  // Per-source enable: 1 = visible, 0 = masked.
  input  logic [7:0] irq_mask_i,
  // One-cycle acknowledge of the selected pending bit.
  input  logic       irq_ack_i,
  // Vector base; the selected index is added without any implied alignment.
  input  logic [8:0] irq_vector_base_i,

  output logic       irq_o,
  output logic [8:0] irq_vector_o,
  output logic [7:0] pending_o,
  // Selected visible index and its valid flag (irq_o is the same condition).
  output logic [2:0] irq_index_o,
  output logic       irq_valid_o
);

  // Two-flop synchronizer plus previous-level edge detector.
  logic [7:0] meta_q;
  logic [7:0] sync_q;
  logic [7:0] prev_q;
  // Set when an acknowledged source remains asserted; cleared when it drops.
  logic [7:0] blocked_q;
  logic [7:0] pending_q;

  // Masked view and priority encoder (bit 7 highest).
  logic [7:0] visible;
  logic [2:0] sel;
  logic       found;

  integer pri_i;
  integer sync_i;

  assign pending_o = pending_q;

  always_comb begin
    visible = pending_q & irq_mask_i;
    sel     = 3'd0;
    found   = 1'b0;
    // Ascending order deliberately leaves the highest asserted index in sel.
    for (pri_i = 0; pri_i < 8; pri_i = pri_i + 1) begin
      if (visible[pri_i]) begin
        sel   = pri_i;
        found = 1'b1;
      end
    end

    irq_o        = found;
    irq_valid_o  = found;
    irq_index_o  = found ? sel : 3'd0;
    irq_vector_o = found ? (irq_vector_base_i + {6'd0, sel})
                         : irq_vector_base_i;
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      meta_q    <= 8'd0;
      sync_q    <= 8'd0;
      prev_q    <= 8'd0;
      blocked_q <= 8'd0;
      pending_q <= 8'd0;
    end else if (clear_i) begin
      // clear_i drops captured causes and the synchronizer history.  Mask and
      // vector base are CSR configuration and intentionally survive it.
      meta_q    <= 8'd0;
      sync_q    <= 8'd0;
      prev_q    <= 8'd0;
      blocked_q <= 8'd0;
      pending_q <= 8'd0;
    end else begin
      meta_q <= irq_src_i;
      sync_q <= meta_q;
      prev_q <= sync_q;

      for (sync_i = 0; sync_i < 8; sync_i = sync_i + 1) begin
        // A source that returned low re-arms the edge detector.
        if (!sync_q[sync_i])
          blocked_q[sync_i] <= 1'b0;

        // Rising edge of a synchronized level captures one pending cause.
        if (sync_q[sync_i] && !prev_q[sync_i] && !blocked_q[sync_i])
          pending_q[sync_i] <= 1'b1;

        // The acknowledge wins over the set in this same cycle and blocks a
        // still-asserted level from recreating the cause immediately.
        if (irq_ack_i && found && (sel == sync_i)) begin
          pending_q[sync_i] <= 1'b0;
          if (sync_q[sync_i])
            blocked_q[sync_i] <= 1'b1;
        end
      end
    end
  end

endmodule

`endif  // BESM6_IRQ_CTRL_SV
