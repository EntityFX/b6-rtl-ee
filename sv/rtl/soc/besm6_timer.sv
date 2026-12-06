// besm6_timer -- free-running counter with a compare match and a sticky IRQ.
//
// COUNT_W defaults to 64.  When enable_i is high the counter increments every
// clk and wraps naturally from all-ones to zero; when enable_i is low it holds
// its value.  compare_q is a separate CSR register, reset to all-ones so that
// no match is reported before software writes a useful value.
//
// Conceptual CSR map for a bus wrapper:
//   0x00  count_o          RO  current counter value
//   0x08  compare_o        RW  compare value (write with compare_we_i)
//   0x10  control          WO  {irq_ack_i, clear_i, enable_i}
//   0x18  status_o         RO  {irq_o, match_o}
//
// Policy:
//   * match_o = (count_q == compare_q), a level valid while the values agree;
//   * irq_o is sticky and is set on the rising edge of match_o, i.e. once per
//     pass through the compare value, so a later acknowledge is not undone by
//     the counter still being equal;
//   * irq_ack_i wins over a simultaneous set and clears irq_o;
//   * clear_i clears the counter, the match history and irq_o, but preserves
//     compare_q and enable_i, which are CSR configuration;
//   * rst restores count_q = 0, compare_q = all-ones and irq_o = 0.
//
// No host clock, host time call, external-language hook or simulation system
// task is used.
`ifndef BESM6_TIMER_SV
`define BESM6_TIMER_SV

module besm6_timer #(
  parameter int COUNT_W = 64
) (
  input  logic             clk,
  input  logic             rst,
  // CSR control: clear count and IRQ, preserve compare and enable.
  input  logic             clear_i,
  // CSR control: count enable.  Tie high for a free-running counter.
  input  logic             enable_i,

  // CSR: compare register write port and readback.
  input  logic             compare_we_i,
  input  logic [COUNT_W-1:0] compare_i,
  output logic [COUNT_W-1:0] compare_o,

  // CSR: counter readback.
  output logic [COUNT_W-1:0] count_o,

  // Compare match level and sticky interrupt.
  output logic             match_o,
  input  logic             irq_ack_i,
  output logic             irq_o
);

  localparam logic [COUNT_W-1:0] COUNT_ONE =
      {{(COUNT_W-1){1'b0}}, 1'b1};

  logic [COUNT_W-1:0] count_q;
  logic [COUNT_W-1:0] compare_q;
  logic               match_d_q;
  logic               irq_q;
  logic               match_i;

  assign match_i   = (count_q == compare_q);
  assign match_o   = match_i;
  assign count_o   = count_q;
  assign compare_o = compare_q;
  assign irq_o     = irq_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      count_q   <= {COUNT_W{1'b0}};
      compare_q <= {COUNT_W{1'b1}};
      match_d_q <= 1'b0;
      irq_q     <= 1'b0;
    end else if (clear_i) begin
      count_q   <= {COUNT_W{1'b0}};
      match_d_q <= 1'b0;
      irq_q     <= 1'b0;
    end else begin
      // Free-running: the natural vector addition performs the wrap.
      if (enable_i)
        count_q <= count_q + COUNT_ONE;

      if (compare_we_i)
        compare_q <= compare_i;

      // Remember whether the level was already true, so irq_q is set once on
      // entry into match rather than on every clock while values agree.
      match_d_q <= enable_i && match_i;

      if (irq_ack_i)
        irq_q <= 1'b0;
      else if (enable_i && match_i && !match_d_q)
        irq_q <= 1'b1;
    end
  end

endmodule

`endif  // BESM6_TIMER_SV
