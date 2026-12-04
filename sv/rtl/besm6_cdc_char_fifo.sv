// besm6_cdc_char_fifo -- character FIFO with a two-phase CDC handshake.
//
// A small synchronous FIFO lives in the source (SoC) clock domain.  One word is
// transferred at a time to the destination (pixel) clock domain through a
// bundled-data toggle handshake:
//
//   * the source latches the FIFO head and flips send_toggle;
//   * the destination synchronizes send_toggle with two flops, captures the
//     stable word when the toggle changes and dst_ready is high, pulses
//     dst_valid for one destination clock and flips ack_toggle;
//   * the source synchronizes ack_toggle, pops the FIFO head and starts the
//     next word.
//
// The word bus is held stable from send_toggle until ack_toggle returns, so
// only the two toggle bits are metastability sources.  This is the same
// bundled-data policy as besm6_cdc_bundle, extended with a source-side queue so
// a print burst is not lost.  It avoids a dual-clock memory read entirely.
//
// The source queue is a packed shift register, not a RAM array.  That keeps the
// block portable across simulators that have trouble with nested dual-clock
// memory arrays; 16 x 8 bits is only 128 flops.
//
// Resets: the SoC and pixel resets must be asserted together at power-up (the
// Tang top ORs the board reset into both).  A one-sided reset flushes the
// in-flight word.
`ifndef BESM6_CDC_CHAR_FIFO_SV
`define BESM6_CDC_CHAR_FIFO_SV

module besm6_cdc_char_fifo #(
  // Depth is 2**ADDR_W.  ADDR_W=4 -> 16 characters.
  parameter int ADDR_W = 4,
  parameter int DEPTH  = 1 << ADDR_W
) (
  // Source (SoC) domain.
  input  logic       src_clk,
  input  logic       src_rst,
  input  logic       src_we,
  input  logic [7:0] src_data,
  output logic       src_full,
  output logic       src_idle,

  // Destination (pixel) domain.
  input  logic       dst_clk,
  input  logic       dst_rst,
  input  logic       dst_ready,
  output logic       dst_valid,
  output logic [7:0] dst_data
);

  localparam int QW = 8 * DEPTH;

  // -----------------------------------------------------------------------
  // Source-side synchronous queue (packed shift register).
  // -----------------------------------------------------------------------
  logic [QW-1:0] q_flat_q, q_flat_d;
  logic [ADDR_W:0] wr_count_q;      // number of occupied entries
  logic [ADDR_W:0] count_next;
  logic [ADDR_W:0] push_idx;
  localparam logic [ADDR_W:0] DEPTH_COUNT = DEPTH[ADDR_W:0];

  logic [7:0] head;
  assign head = q_flat_q[7:0];

  // Handshake state.
  logic       send_busy_q;
  logic       send_toggle_q;
  logic [7:0] send_data_q;

  logic       ack_meta_q, ack_sync_q, ack_seen_q;
  logic       ack_pulse;
  logic       ack_toggle_q;   // destination acknowledgement, synchronized here

  assign ack_pulse = (ack_sync_q != ack_seen_q);
  assign src_full  = (wr_count_q == DEPTH_COUNT);
  assign src_idle  = (wr_count_q == {ADDR_W+1{1'b0}}) && !send_busy_q;

  logic src_push;
  assign src_push = src_we && !src_full;

  // Index of the new word after any simultaneous pop.
  assign push_idx = wr_count_q - (ack_pulse ? {{ADDR_W{1'b0}}, 1'b1}
                                             : {ADDR_W+1{1'b0}});

  always_comb begin
    count_next = wr_count_q;
    if (src_push)
      count_next = count_next + {{ADDR_W{1'b0}}, 1'b1};
    if (ack_pulse)
      count_next = count_next - {{ADDR_W{1'b0}}, 1'b1};

    // Shift on pop, then insert the new word at the tail.
    q_flat_d = q_flat_q;
    if (ack_pulse)
      q_flat_d = {{8{1'b0}}, q_flat_d[QW-1:8]};
    if (src_push) begin
      case (push_idx[ADDR_W-1:0])
        4'd0:  q_flat_d[7:0]       = src_data;
        4'd1:  q_flat_d[15:8]      = src_data;
        4'd2:  q_flat_d[23:16]     = src_data;
        4'd3:  q_flat_d[31:24]     = src_data;
        4'd4:  q_flat_d[39:32]     = src_data;
        4'd5:  q_flat_d[47:40]     = src_data;
        4'd6:  q_flat_d[55:48]     = src_data;
        4'd7:  q_flat_d[63:56]     = src_data;
        4'd8:  q_flat_d[71:64]     = src_data;
        4'd9:  q_flat_d[79:72]     = src_data;
        4'd10: q_flat_d[87:80]     = src_data;
        4'd11: q_flat_d[95:88]     = src_data;
        4'd12: q_flat_d[103:96]    = src_data;
        4'd13: q_flat_d[111:104]   = src_data;
        4'd14: q_flat_d[119:112]   = src_data;
        default: q_flat_d[127:120] = src_data;
      endcase
    end
  end

  always_ff @(posedge src_clk or posedge src_rst) begin
    if (src_rst) begin
      q_flat_q      <= {QW{1'b0}};
      wr_count_q    <= {ADDR_W+1{1'b0}};
      send_busy_q   <= 1'b0;
      send_toggle_q <= 1'b0;
      send_data_q   <= 8'd0;
      ack_meta_q    <= 1'b0;
      ack_sync_q    <= 1'b0;
      ack_seen_q    <= 1'b0;
    end else begin
      // Acknowledge synchronizer.
      ack_meta_q <= ack_toggle_q;
      ack_sync_q <= ack_meta_q;

      q_flat_q  <= q_flat_d;
      wr_count_q <= count_next;

      if (ack_pulse) begin
        ack_seen_q  <= ack_sync_q;
        send_busy_q <= 1'b0;
      end

      // Start a transfer when a word is queued and no transfer is in flight.
      if (!send_busy_q && (wr_count_q != {ADDR_W+1{1'b0}}) && !ack_pulse) begin
        send_data_q   <= head;
        send_toggle_q <= ~send_toggle_q;
        send_busy_q   <= 1'b1;
      end
    end
  end

  // -----------------------------------------------------------------------
  // Destination-side capture and acknowledgement.
  // -----------------------------------------------------------------------
  logic send_meta_q, send_sync_q, dst_seen_q;

  always_ff @(posedge dst_clk or posedge dst_rst) begin
    if (dst_rst) begin
      send_meta_q  <= 1'b0;
      send_sync_q  <= 1'b0;
      dst_seen_q   <= 1'b0;
      ack_toggle_q <= 1'b0;
      dst_data     <= 8'd0;
      dst_valid    <= 1'b0;
    end else begin
      send_meta_q <= send_toggle_q;
      send_sync_q <= send_meta_q;
      dst_valid   <= 1'b0;

      if ((send_sync_q != dst_seen_q) && dst_ready) begin
        dst_data     <= send_data_q;
        dst_seen_q   <= send_sync_q;
        ack_toggle_q <= ~ack_toggle_q;
        dst_valid    <= 1'b1;
      end
    end
  end

endmodule

`endif  // BESM6_CDC_CHAR_FIFO_SV
