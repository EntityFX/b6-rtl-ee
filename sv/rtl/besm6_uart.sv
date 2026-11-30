// besm6_uart -- small 8N1 console UART with explicit status/CSR ports.
//
// Frame format is fixed: one low start bit, eight data bits (LSB first) and
// one high stop bit.  The bit period is baud_div_i clock cycles.  baud_div_i
// is a CSR input; a value of zero is treated as one.  Each direction owns its
// own divider counter, so the transmitter and receiver do not share a phase.
//
// Conceptual CSR map for a bus wrapper:
//   0x00  baud_div_i        RW  divider in clk cycles (external CSR register)
//   0x04  tx_data_i         WO  byte latched by tx_start_i
//   0x08  tx_start_i        W1P one-cycle start pulse
//   0x0C  status_o          RO  {frame_error, rx_busy, rx_valid, tx_busy,
//                                tx_ready}
//   0x10  rx_data_o         RO  valid for the cycle rx_valid_o is high
//
// The receiver synchronizes rx_i with a two-flop chain and samples in the
// middle of the start bit and of every data/stop bit.  rx_valid_o is a
// one-cycle pulse; rx_frame_error_o is sticky for the most recent frame and
// is cleared by clear_i or by a good stop bit.  clear_i resets both datapaths
// and the error flag but does not touch baud_div_i, which is CSR configuration
// owned by the bus wrapper.
//
// No host call, file I/O, external-language hook or simulation system task is
// used, so the module is synthesizable.  All outputs have a defined idle value.
`ifndef BESM6_UART_SV
`define BESM6_UART_SV

module besm6_uart #(
  parameter int DIV_W = 16
) (
  input  logic             clk,
  input  logic             rst,
  // Soft clear of both datapaths and the frame-error flag.
  input  logic             clear_i,

  // CSR: bit period in clk cycles.  Zero is treated as one.
  input  logic [DIV_W-1:0] baud_div_i,

  // Transmit side.
  input  logic             tx_start_i,
  input  logic [7:0]       tx_data_i,
  output logic             tx_o,
  output logic             tx_ready_o,
  output logic             tx_busy_o,

  // Receive side.
  input  logic             rx_i,
  output logic [7:0]       rx_data_o,
  output logic             rx_valid_o,
  output logic             rx_busy_o,
  output logic             rx_frame_error_o,

  // Aggregate status for a CSR read mux.
  output logic [4:0]       status_o
);

  // -------------------------------------------------------------------------
  // Divider values shared by both directions.
  // -------------------------------------------------------------------------
  logic [DIV_W-1:0] div_eff;   // at least 1
  logic [DIV_W-1:0] div_half;  // at least 1, used to reach a bit centre

  assign div_eff  = (baud_div_i == {DIV_W{1'b0}}) ? {{(DIV_W-1){1'b0}}, 1'b1}
                                                  : baud_div_i;
  assign div_half = (div_eff > {{(DIV_W-1){1'b0}}, 1'b1})
                    ? {1'b0, div_eff[DIV_W-1:1]}
                    : {{(DIV_W-1){1'b0}}, 1'b1};

  assign status_o = {rx_frame_error_o, rx_busy_o, rx_valid_o,
                     tx_busy_o, tx_ready_o};

  // -------------------------------------------------------------------------
  // Transmitter: start -> 8 data bits -> stop -> idle.
  // -------------------------------------------------------------------------
  localparam logic [1:0] TX_IDLE  = 2'd0;
  localparam logic [1:0] TX_START = 2'd1;
  localparam logic [1:0] TX_DATA  = 2'd2;
  localparam logic [1:0] TX_STOP  = 2'd3;

  logic [1:0]       tx_state_q;
  logic [DIV_W-1:0] tx_cnt_q;
  logic [7:0]       tx_shift_q;
  logic [2:0]       tx_bits_q;
  logic             tx_tick;

  assign tx_tick    = (tx_cnt_q == {DIV_W{1'b0}});
  assign tx_ready_o = (tx_state_q == TX_IDLE);
  assign tx_busy_o  = (tx_state_q != TX_IDLE);

  // Idle and stop drive high, start drives low, data drives the LSB.
  assign tx_o = (tx_state_q == TX_START) ? 1'b0 :
                (tx_state_q == TX_DATA)  ? tx_shift_q[0] : 1'b1;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      tx_state_q <= TX_IDLE;
      tx_cnt_q   <= {DIV_W{1'b0}};
      tx_shift_q <= 8'd0;
      tx_bits_q  <= 3'd0;
    end else if (clear_i) begin
      tx_state_q <= TX_IDLE;
      tx_cnt_q   <= {DIV_W{1'b0}};
      tx_shift_q <= 8'd0;
      tx_bits_q  <= 3'd0;
    end else begin
      case (tx_state_q)
        TX_IDLE: begin
          tx_cnt_q <= {DIV_W{1'b0}};
          if (tx_start_i) begin
            tx_shift_q <= tx_data_i;
            tx_bits_q  <= 3'd0;
            tx_cnt_q   <= div_eff - {{(DIV_W-1){1'b0}}, 1'b1};
            tx_state_q <= TX_START;
          end
        end

        TX_START: begin
          if (tx_tick) begin
            tx_state_q <= TX_DATA;
            tx_cnt_q   <= div_eff - {{(DIV_W-1){1'b0}}, 1'b1};
          end else begin
            tx_cnt_q <= tx_cnt_q - {{(DIV_W-1){1'b0}}, 1'b1};
          end
        end

        TX_DATA: begin
          if (tx_tick) begin
            // Current bit was tx_shift_q[0]; advance to the next bit.
            tx_shift_q <= {1'b0, tx_shift_q[7:1]};
            tx_cnt_q   <= div_eff - {{(DIV_W-1){1'b0}}, 1'b1};
            if (tx_bits_q == 3'd7) begin
              tx_bits_q  <= 3'd0;
              tx_state_q <= TX_STOP;
            end else begin
              tx_bits_q <= tx_bits_q + 3'd1;
            end
          end else begin
            tx_cnt_q <= tx_cnt_q - {{(DIV_W-1){1'b0}}, 1'b1};
          end
        end

        TX_STOP: begin
          if (tx_tick) begin
            tx_state_q <= TX_IDLE;
            tx_cnt_q   <= {DIV_W{1'b0}};
          end else begin
            tx_cnt_q <= tx_cnt_q - {{(DIV_W-1){1'b0}}, 1'b1};
          end
        end

        default: begin
          tx_state_q <= TX_IDLE;
          tx_cnt_q   <= {DIV_W{1'b0}};
        end
      endcase
    end
  end

  // -------------------------------------------------------------------------
  // Receiver: synchronize, detect start, sample data, check stop.
  // -------------------------------------------------------------------------
  localparam logic [1:0] RX_IDLE  = 2'd0;
  localparam logic [1:0] RX_START = 2'd1;
  localparam logic [1:0] RX_DATA  = 2'd2;
  localparam logic [1:0] RX_STOP  = 2'd3;

  logic        rx_meta_q;
  logic        rx_sync_q;
  logic [1:0]  rx_state_q;
  logic [DIV_W-1:0] rx_cnt_q;
  logic [7:0]  rx_shift_q;
  logic [2:0]  rx_bits_q;
  logic        rx_tick;

  assign rx_tick   = (rx_cnt_q == {DIV_W{1'b0}});
  assign rx_busy_o = (rx_state_q != RX_IDLE);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rx_meta_q       <= 1'b1;
      rx_sync_q       <= 1'b1;
      rx_state_q      <= RX_IDLE;
      rx_cnt_q        <= {DIV_W{1'b0}};
      rx_shift_q      <= 8'd0;
      rx_bits_q       <= 3'd0;
      rx_data_o       <= 8'd0;
      rx_valid_o      <= 1'b0;
      rx_frame_error_o <= 1'b0;
    end else if (clear_i) begin
      rx_meta_q       <= 1'b1;
      rx_sync_q       <= 1'b1;
      rx_state_q      <= RX_IDLE;
      rx_cnt_q        <= {DIV_W{1'b0}};
      rx_shift_q      <= 8'd0;
      rx_bits_q       <= 3'd0;
      rx_data_o       <= 8'd0;
      rx_valid_o      <= 1'b0;
      rx_frame_error_o <= 1'b0;
    end else begin
      // Two-flop synchronizer for the asynchronous serial input.
      rx_meta_q <= rx_i;
      rx_sync_q <= rx_meta_q;

      // rx_valid_o is a pulse: default low, set only on the stop sample.
      rx_valid_o <= 1'b0;

      case (rx_state_q)
        RX_IDLE: begin
          rx_cnt_q <= {DIV_W{1'b0}};
          // Falling edge of the idle-high line starts a frame.  Counting from
          // the half-bit point puts the next sample in the start-bit centre.
          if (!rx_sync_q) begin
            rx_state_q <= RX_START;
            rx_cnt_q   <= div_half - {{(DIV_W-1){1'b0}}, 1'b1};
          end
        end

        RX_START: begin
          if (rx_tick) begin
            if (rx_sync_q) begin
              // Short low glitch, not a start bit.
              rx_state_q <= RX_IDLE;
              rx_cnt_q   <= {DIV_W{1'b0}};
            end else begin
              rx_state_q <= RX_DATA;
              rx_bits_q  <= 3'd0;
              rx_cnt_q   <= div_eff - {{(DIV_W-1){1'b0}}, 1'b1};
            end
          end else begin
            rx_cnt_q <= rx_cnt_q - {{(DIV_W-1){1'b0}}, 1'b1};
          end
        end

        RX_DATA: begin
          if (rx_tick) begin
            // LSB first: the first sampled bit ends up at bit 0.
            rx_shift_q <= {rx_sync_q, rx_shift_q[7:1]};
            rx_cnt_q   <= div_eff - {{(DIV_W-1){1'b0}}, 1'b1};
            if (rx_bits_q == 3'd7) begin
              rx_bits_q  <= 3'd0;
              rx_state_q <= RX_STOP;
            end else begin
              rx_bits_q <= rx_bits_q + 3'd1;
            end
          end else begin
            rx_cnt_q <= rx_cnt_q - {{(DIV_W-1){1'b0}}, 1'b1};
          end
        end

        RX_STOP: begin
          if (rx_tick) begin
            // rx_shift_q already holds the complete byte.
            rx_data_o        <= rx_shift_q;
            rx_valid_o       <= 1'b1;
            rx_frame_error_o <= !rx_sync_q;
            rx_state_q       <= RX_IDLE;
            rx_cnt_q         <= {DIV_W{1'b0}};
            rx_bits_q        <= 3'd0;
          end else begin
            rx_cnt_q <= rx_cnt_q - {{(DIV_W-1){1'b0}}, 1'b1};
          end
        end

        default: begin
          rx_state_q <= RX_IDLE;
          rx_cnt_q   <= {DIV_W{1'b0}};
        end
      endcase
    end
  end

endmodule

`endif  // BESM6_UART_SV
