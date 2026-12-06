// besm6_ps2_rx -- PS/2 device-to-host receiver (scancode set 2).
//
// The PS/2 device drives 11 bits on the bidirectional bus: one low start bit,
// eight data bits (LSB first), one odd-parity bit and one high stop bit.  The
// host samples data on the falling edge of PS/2 clock.  This block contains the
// receive half only; it never drives the bus and never requests a resend.
//
// Input conditioning:
//   * ps2_clk_i and ps2_data_i pass through two-flop synchronizers;
//   * the synchronized clock is filtered for FILTER_CYCLES clk cycles before
//     a falling edge is accepted (a small glitch filter, not a full debounce);
//   * data is sampled from the synchronized data line at that falling edge.
//
// Frame check:
//   * start bit must be 0, stop bit must be 1;
//   * parity is odd over the eight data bits and the parity bit, so
//     (^data ^ parity) == 1;
//   * a bad frame asserts frame_error_o for one clk cycle and emits no key.
//
// Scancode handling (set 2):
//   * 0xE0 prefixes an extended key;
//   * 0xF0 prefixes a release (break) code;
//   * E0/F0 state is attached to the next key event, so E0 75 is an extended
//     make and E0 F0 75 is an extended release;
//   * protocol bytes 0xFA (ACK), 0xAA (BAT), 0xFC (resend), 0xFD, 0xFE and
//     0xEE (echo) are not reported as keys;
//   * 0xE1 (Pause/Break prefix) and its multi-byte sequence are not decoded;
//     the prefix is consumed and the following bytes are reported as ordinary
//     codes.  A terminal/UI layer must not rely on Pause/Break.
//
// Outputs are one-cycle pulses (key_valid_o, frame_error_o).  key_code_o,
// key_ext_o and key_release_o hold the last event and are stable until the
// next event.  No host call, DPI hook or simulation system task is used.
`ifndef BESM6_PS2_RX_SV
`define BESM6_PS2_RX_SV

module besm6_ps2_rx #(
  // Number of clk cycles the synchronized PS/2 clock must remain stable
  // before the edge is accepted.  One disables filtering.
  parameter int FILTER_CYCLES = 2
) (
  input  logic       clk,
  input  logic       rst,
  // PS/2 bus, device-to-host direction only.  Both lines are open-drain and
  // idle high on the board.
  input  logic       ps2_clk_i,
  input  logic       ps2_data_i,

  // Decoded key event.
  output logic       key_valid_o,
  output logic [7:0] key_code_o,
  output logic       key_ext_o,
  output logic       key_release_o,

  // Bad start/stop/parity frame.  One-cycle pulse; no key is emitted.
  output logic       frame_error_o
);

  // -------------------------------------------------------------------------
  // Input synchronizers and glitch filter.
  // -------------------------------------------------------------------------
  localparam int FILT_EFF =
      (FILTER_CYCLES < 1) ? 1 : FILTER_CYCLES;
  localparam int FILT_W =
      (FILT_EFF <= 1) ? 1 : $clog2(FILT_EFF);
  localparam logic [FILT_W-1:0] FILT_LIMIT = FILT_EFF - 1;

  logic             clk_meta_q;
  logic             clk_sync_q;
  logic             data_meta_q;
  logic             data_sync_q;
  logic             clk_filt_q;
  logic             clk_filt_d_q;
  logic [FILT_W-1:0] filt_cnt_q;
  logic             clk_fall;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      clk_meta_q  <= 1'b1;
      clk_sync_q  <= 1'b1;
      data_meta_q <= 1'b1;
      data_sync_q <= 1'b1;
      clk_filt_q  <= 1'b1;
      clk_filt_d_q <= 1'b1;
      filt_cnt_q  <= {FILT_W{1'b0}};
    end else begin
      clk_meta_q  <= ps2_clk_i;
      clk_sync_q  <= clk_meta_q;
      data_meta_q <= ps2_data_i;
      data_sync_q <= data_meta_q;

      // Accept a new level only after it has been stable for FILT_EFF cycles.
      if (clk_sync_q != clk_filt_q) begin
        if (filt_cnt_q >= FILT_LIMIT) begin
          clk_filt_q <= clk_sync_q;
          filt_cnt_q <= {FILT_W{1'b0}};
        end else begin
          filt_cnt_q <= filt_cnt_q + {{(FILT_W-1){1'b0}}, 1'b1};
        end
      end else begin
        filt_cnt_q <= {FILT_W{1'b0}};
      end

      clk_filt_d_q <= clk_filt_q;
    end
  end

  assign clk_fall = clk_filt_d_q && !clk_filt_q;

  // -------------------------------------------------------------------------
  // 11-bit frame capture and scancode decode.
  // -------------------------------------------------------------------------
  logic [3:0] bit_idx_q;      // 0=start, 1..8=data, 9=parity, 10=stop
  logic [7:0] shift_q;
  logic       start_q;
  logic       parity_q;
  logic       ext_pending_q;
  logic       rel_pending_q;

  logic [7:0] frame_code;
  logic       frame_good;

  assign frame_code = shift_q;
  assign frame_good = !start_q && data_sync_q &&
                      ((^shift_q) ^ parity_q);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      bit_idx_q    <= 4'd0;
      shift_q      <= 8'd0;
      start_q      <= 1'b1;
      parity_q     <= 1'b0;
      ext_pending_q <= 1'b0;
      rel_pending_q <= 1'b0;
      key_valid_o  <= 1'b0;
      key_code_o   <= 8'd0;
      key_ext_o    <= 1'b0;
      key_release_o <= 1'b0;
      frame_error_o <= 1'b0;
    end else begin
      // Both event outputs are one-cycle pulses.
      key_valid_o   <= 1'b0;
      frame_error_o <= 1'b0;

      if (clk_fall) begin
        case (bit_idx_q)
          4'd0: begin
            start_q <= data_sync_q;
          end
          4'd1, 4'd2, 4'd3, 4'd4,
          4'd5, 4'd6, 4'd7, 4'd8: begin
            // LSB first.
            shift_q <= {data_sync_q, shift_q[7:1]};
          end
          4'd9: begin
            parity_q <= data_sync_q;
          end
          default: begin
            // Stop bit is sampled combinationally in frame_good.
          end
        endcase

        if (bit_idx_q == 4'd10) begin
          bit_idx_q <= 4'd0;

          if (frame_good) begin
            if (frame_code == 8'hE0) begin
              ext_pending_q <= 1'b1;
            end else if (frame_code == 8'hF0) begin
              rel_pending_q <= 1'b1;
            end else if (frame_code == 8'hE1) begin
              // Pause/Break prefix: consume, do not report a key.
              ext_pending_q <= 1'b0;
              rel_pending_q <= 1'b0;
            end else if ((frame_code == 8'hFA) ||
                         (frame_code == 8'hAA) ||
                         (frame_code == 8'hFC) ||
                         (frame_code == 8'hFD) ||
                         (frame_code == 8'hFE) ||
                         (frame_code == 8'hEE)) begin
              // Keyboard protocol response, not a key.
              ext_pending_q <= 1'b0;
              rel_pending_q <= 1'b0;
            end else begin
              key_code_o    <= frame_code;
              key_ext_o     <= ext_pending_q;
              key_release_o <= rel_pending_q;
              key_valid_o   <= 1'b1;
              ext_pending_q <= 1'b0;
              rel_pending_q <= 1'b0;
            end
          end else begin
            // Drop the frame and any prefix state so the next frame starts
            // from a clean make/break decode.
            frame_error_o <= 1'b1;
            ext_pending_q <= 1'b0;
            rel_pending_q <= 1'b0;
          end
        end else begin
          bit_idx_q <= bit_idx_q + 4'd1;
        end
      end
    end
  end

endmodule

`endif  // BESM6_PS2_RX_SV
