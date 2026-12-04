// besm6_cdc_bundle -- bundled-data CDC with a toggle handshake.
//
// The source registers a wide, slowly changing bundle and toggles a single
// control bit.  The destination synchronizes that bit with two flops and
// captures the bundle when the synchronized bit changes.  Because the source
// holds the bundle stable until the next accepted send, and the send rate is
// slower than the destination clock, the capture is a conventional
// bundled-data transfer: only the toggle is a metastability source, and the
// data bus is stable for many destination cycles around it.
//
// Use this for status/debug/configuration bundles, not for streaming data.
// The caller must rate-limit src_send so that the toggle period is at least a
// few destination clocks (the Tang wrapper sends at most once per 4096 SoC
// clocks or on a user page change).
`ifndef BESM6_CDC_BUNDLE_SV
`define BESM6_CDC_BUNDLE_SV

module besm6_cdc_bundle #(
  parameter int WIDTH = 1
) (
  // Source domain.
  input  logic             src_clk,
  input  logic             src_rst,
  input  logic [WIDTH-1:0] src_data,
  input  logic             src_send,   // one-cycle pulse

  // Destination domain.
  input  logic             dst_clk,
  input  logic             dst_rst,
  output logic [WIDTH-1:0] dst_data,
  output logic             dst_valid   // one-cycle pulse on capture
);

  logic [WIDTH-1:0] src_hold_q;
  logic             src_toggle_q;

  always_ff @(posedge src_clk or posedge src_rst) begin
    if (src_rst) begin
      src_hold_q   <= {WIDTH{1'b0}};
      src_toggle_q <= 1'b0;
    end else if (src_send) begin
      src_hold_q   <= src_data;
      src_toggle_q <= ~src_toggle_q;
    end
  end

  // Two-flop synchronizer for the toggle; the first flop may go metastable,
  // the second resolves it.  dst_seen_q remembers the last resolved value.
  logic toggle_meta_q;
  logic toggle_sync_q;
  logic dst_seen_q;

  always_ff @(posedge dst_clk or posedge dst_rst) begin
    if (dst_rst) begin
      toggle_meta_q <= 1'b0;
      toggle_sync_q <= 1'b0;
      dst_seen_q    <= 1'b0;
      dst_data      <= {WIDTH{1'b0}};
      dst_valid     <= 1'b0;
    end else begin
      toggle_meta_q <= src_toggle_q;
      toggle_sync_q <= toggle_meta_q;
      dst_valid     <= 1'b0;

      if (toggle_sync_q != dst_seen_q) begin
        dst_data   <= src_hold_q;
        dst_seen_q <= toggle_sync_q;
        dst_valid  <= 1'b1;
      end
    end
  end

endmodule

`endif  // BESM6_CDC_BUNDLE_SV
