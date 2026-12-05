// besm6_cdc_word_fifo -- generic word FIFO with the same bundled-data CDC
// policy as besm6_cdc_char_fifo.
//
// The source (SoC) domain keeps a small synchronous shift-register queue.  One
// word at a time crosses to the destination (pixel) domain through a two-phase
// toggle handshake: the source holds the word stable and flips send_toggle;
// the destination synchronizes that bit with two flops, captures the stable
// word when dst_ready is high, pulses dst_valid and flips ack_toggle; the
// source synchronizes ack_toggle, pops the queue and starts the next word.
//
// Only the two toggle bits are metastability sources.  The data bus is stable
// from send until acknowledge, so this is a safe bundled-data transfer.  The
// queue is a packed shift register, not a dual-clock RAM; DEPTH is deliberately
// small because the caller only uses this for a slow debug snapshot stream.
`ifndef BESM6_CDC_WORD_FIFO_SV
`define BESM6_CDC_WORD_FIFO_SV

module besm6_cdc_word_fifo #(
  parameter int WIDTH  = 48,
  parameter int ADDR_W = 2
) (
  // Source domain.
  input  logic             src_clk,
  input  logic             src_rst,
  input  logic             src_we,
  input  logic [WIDTH-1:0] src_data,
  output logic             src_full,
  output logic             src_idle,

  // Destination domain.
  input  logic             dst_clk,
  input  logic             dst_rst,
  input  logic             dst_ready,
  output logic             dst_valid,
  output logic [WIDTH-1:0] dst_data
);

  localparam int DEPTH = 1 << ADDR_W;
  localparam int QW    = WIDTH * DEPTH;

  // -----------------------------------------------------------------------
  // Source-side synchronous queue.
  // -----------------------------------------------------------------------
  logic [QW-1:0]       q_flat_q, q_flat_d;
  logic [ADDR_W:0]     wr_count_q, count_next, push_idx;
  localparam logic [ADDR_W:0] DEPTH_COUNT = DEPTH[ADDR_W:0];

  logic [WIDTH-1:0] head;
  assign head = q_flat_q[WIDTH-1:0];

  logic       send_busy_q;
  logic       send_toggle_q;
  logic [WIDTH-1:0] send_data_q;

  logic       ack_meta_q, ack_sync_q, ack_seen_q;
  logic       ack_pulse;
  logic       ack_toggle_q;

  assign ack_pulse = (ack_sync_q != ack_seen_q);
  assign src_full  = (wr_count_q == DEPTH_COUNT);
  assign src_idle  = (wr_count_q == {ADDR_W+1{1'b0}}) && !send_busy_q;

  logic src_push;
  assign src_push = src_we && !src_full;

  assign push_idx = wr_count_q - (ack_pulse ? {{ADDR_W{1'b0}}, 1'b1}
                                             : {ADDR_W+1{1'b0}});

  always_comb begin
    count_next = wr_count_q;
    if (src_push)
      count_next = count_next + {{ADDR_W{1'b0}}, 1'b1};
    if (ack_pulse)
      count_next = count_next - {{ADDR_W{1'b0}}, 1'b1};

    q_flat_d = q_flat_q;
    if (ack_pulse)
      q_flat_d = {{WIDTH{1'b0}}, q_flat_d[QW-1:WIDTH]};
    if (src_push) begin
      for (int i = 0; i < DEPTH; i = i + 1) begin
        if (push_idx[ADDR_W-1:0] == i[ADDR_W-1:0])
          q_flat_d[i*WIDTH +: WIDTH] = src_data;
      end
    end
  end

  always_ff @(posedge src_clk or posedge src_rst) begin
    if (src_rst) begin
      q_flat_q      <= {QW{1'b0}};
      wr_count_q    <= {ADDR_W+1{1'b0}};
      send_busy_q   <= 1'b0;
      send_toggle_q <= 1'b0;
      send_data_q   <= {WIDTH{1'b0}};
      ack_meta_q    <= 1'b0;
      ack_sync_q    <= 1'b0;
      ack_seen_q    <= 1'b0;
    end else begin
      ack_meta_q <= ack_toggle_q;
      ack_sync_q <= ack_meta_q;

      q_flat_q   <= q_flat_d;
      wr_count_q <= count_next;

      if (ack_pulse) begin
        ack_seen_q  <= ack_sync_q;
        send_busy_q <= 1'b0;
      end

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
      dst_data     <= {WIDTH{1'b0}};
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

`endif  // BESM6_CDC_WORD_FIFO_SV
