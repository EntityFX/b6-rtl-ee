// besm6_uart_key -- 8N1 UART receiver with terminal key mapping.
//
// A PC terminal on the onboard USB-JTAG/UART is the primary keyboard path for
// the Tang Dock (there is no PS/2 and no USB host).  This block wraps the
// existing besm6_uart receiver with a terminal-key layer.  The divider is
// derived from CLK_HZ / BAUD, so both clock and baud are parameters; DIV_W is
// the width of the existing UART divider port.
//
// Output interface:
//   page_sel_o    2-bit video page (0=АЦПУ, 1=Терминал, 2=Debug)
//   char_o        last printable byte (0x20..0x7E)
//   char_valid_o  one-cycle pulse when char_o is valid
//   special_o     one-cycle special event, 0 when special_valid_o is low
//   special_valid_o qualifier for special_o
//   raw_o/raw_valid_o  raw received byte for diagnostics/menus
//   frame_error_o one-cycle pulse for a bad UART stop bit
//   menu_up_o/menu_down_o/menu_enter_o/menu_rescan_o/menu_cancel_o
//                 clean one-cycle menu events (separate from special_o)
//
// Special event encoding (special_o):
//   0 NONE, 1 ENTER, 2 BACKSPACE, 3 ESC, 4 TAB, 5 F1, 6 F2, 7 F3.
//
// F1/F2/F3 select a page directly and also emit the matching special event:
//   F1 -> page 0 (АЦПУ), F2 -> page 1 (Терминал), F3 -> page 2 (Debug).
//
// Accepted escape sequences (documented on purpose):
//   F1: ESC O P   or  ESC [ 1 1 ~
//   F2: ESC O Q   or  ESC [ 1 2 ~
//   F3: ESC O R   or  ESC [ 1 3 ~
//   Up: ESC [ A    Down: ESC [ B
// The first function-key form is the xterm SS3 form; the second is the
// Linux-console CSI form.  Other CSI sequences (F4+, modifiers) are consumed
// and ignored.  A bare ESC followed by an unrecognized byte emits
// SPECIAL_ESC, a menu_cancel pulse and drops that byte.
//
// ESC has a timeout (ESC_TIMEOUT clocks, default CLK_HZ/50 = 20 ms) so a
// single ESC key-press cancels the file menu instead of waiting forever for a
// following byte.  The timeout applies only while the parser is in the bare
// ESC state; a partial F-key/arrow sequence is abandoned silently.
//
// Enter is CR (0x0D) or LF (0x0A); Backspace is BS (0x08) or DEL (0x7F).
// R/r emits menu_rescan_o (and remains a normal printable character for the
// terminal path).  Other control bytes (<0x20) are ignored.  The UART itself
// remains the existing fixed 8N1 block with a two-flop synchronizer and
// mid-bit sampling.
//
// No host call, DPI hook or simulation system task is used.
`ifndef BESM6_UART_KEY_SV
`define BESM6_UART_KEY_SV

module besm6_uart_key #(
  parameter int CLK_HZ      = 33_000_000,
  parameter int BAUD        = 115200,
  parameter int DIV_W       = 16,
  // 0 selects CLK_HZ/50 (20 ms at 33/25/1 MHz).  A non-zero value is an
  // explicit clock count; testbenches may shorten it.
  parameter int ESC_TIMEOUT = 0
) (
  input  logic       clk,
  input  logic       rst,
  input  logic       uart_rx_i,

  output logic [1:0] page_sel_o,
  // Direct function-key page request (0..3) and cursor/navigation events.
  output logic [1:0] page_key_o,
  output logic       page_key_valid_o,
  output logic [2:0] nav_o,
  output logic       nav_valid_o,
  output logic [7:0] char_o,
  output logic       char_valid_o,
  output logic [2:0] special_o,
  output logic       special_valid_o,

  // Clean file-menu events.  These are one-cycle pulses and are also emitted
  // for the normal terminal bytes/keys above, so a caller that wants both
  // paths can consume whichever interface it needs.
  output logic       menu_up_o,
  output logic       menu_down_o,
  output logic       menu_page_up_o,
  output logic       menu_page_down_o,
  output logic       menu_home_o,
  output logic       menu_end_o,
  output logic       menu_enter_o,
  output logic       menu_rescan_o,
  output logic       menu_cancel_o,

  output logic [7:0] raw_o,
  output logic       raw_valid_o,
  output logic       frame_error_o
);

  localparam logic [2:0] SPECIAL_NONE      = 3'd0;
  localparam logic [2:0] SPECIAL_ENTER     = 3'd1;
  localparam logic [2:0] SPECIAL_BACKSPACE = 3'd2;
  localparam logic [2:0] SPECIAL_ESC       = 3'd3;
  localparam logic [2:0] SPECIAL_TAB       = 3'd4;
  localparam logic [2:0] SPECIAL_F1        = 3'd5;
  localparam logic [2:0] SPECIAL_F2        = 3'd6;
  localparam logic [2:0] SPECIAL_F3        = 3'd7;

  localparam logic [2:0] NAV_UP    = 3'd1;
  localparam logic [2:0] NAV_DOWN  = 3'd2;
  localparam logic [2:0] NAV_PGUP  = 3'd3;
  localparam logic [2:0] NAV_PGDN  = 3'd4;
  localparam logic [2:0] NAV_HOME  = 3'd5;

  localparam int BAUD_EFF = (BAUD < 1) ? 1 : BAUD;
  // Round-to-nearest, matching besm6_tang138k_top's UART_DIV.
  localparam int DIV_INT =
      ((CLK_HZ + BAUD_EFF / 2) / BAUD_EFF) < 1
          ? 1 : ((CLK_HZ + BAUD_EFF / 2) / BAUD_EFF);
  localparam logic [DIV_W-1:0] BAUD_DIV = DIV_INT;
  localparam int ESC_DEFAULT = (CLK_HZ / 50) < 16 ? 16 : (CLK_HZ / 50);
  localparam int ESC_LIMIT   = (ESC_TIMEOUT > 0) ? ESC_TIMEOUT : ESC_DEFAULT;

  localparam logic [1:0] ST_NORMAL = 2'd0;
  localparam logic [1:0] ST_ESC    = 2'd1;
  localparam logic [1:0] ST_SS3    = 2'd2;
  localparam logic [1:0] ST_CSI    = 2'd3;

  logic [1:0]  esc_state_q;
  logic [7:0]  csi_num_q;
  logic [31:0] esc_timer_q;

  logic       u_rx_valid;
  logic [7:0] u_rx_data;
  logic       u_rx_busy;
  logic       u_rx_frame_error;

  besm6_uart #(
    .DIV_W(DIV_W)
  ) u_uart (
    .clk            (clk),
    .rst            (rst),
    .clear_i        (1'b0),
    .baud_div_i     (BAUD_DIV),
    .tx_start_i     (1'b0),
    .tx_data_i      (8'd0),
    .tx_o           (),
    .tx_ready_o     (),
    .tx_busy_o      (),
    .rx_i           (uart_rx_i),
    .rx_data_o      (u_rx_data),
    .rx_valid_o     (u_rx_valid),
    .rx_busy_o      (u_rx_busy),
    .rx_frame_error_o (u_rx_frame_error),
    .status_o       ()
  );

  // The UART error flag is a level for the most recent frame; pulse it only
  // when that frame completes.
  assign frame_error_o = u_rx_valid && u_rx_frame_error;
  assign raw_o = u_rx_data;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      page_sel_o       <= 2'd0;
      page_key_o       <= 2'd0;
      page_key_valid_o <= 1'b0;
      nav_o            <= 3'd0;
      nav_valid_o      <= 1'b0;
      char_o           <= 8'd0;
      char_valid_o     <= 1'b0;
      special_o        <= SPECIAL_NONE;
      special_valid_o  <= 1'b0;
      menu_up_o        <= 1'b0;
      menu_down_o      <= 1'b0;
      menu_page_up_o   <= 1'b0;
      menu_page_down_o <= 1'b0;
      menu_home_o      <= 1'b0;
      menu_end_o       <= 1'b0;
      menu_enter_o     <= 1'b0;
      menu_rescan_o    <= 1'b0;
      menu_cancel_o    <= 1'b0;
      raw_valid_o      <= 1'b0;
      esc_state_q      <= ST_NORMAL;
      csi_num_q        <= 8'd0;
      esc_timer_q      <= 32'd0;
    end else begin
      // Event outputs are one-cycle pulses by default.
      char_valid_o     <= 1'b0;
      special_valid_o  <= 1'b0;
      special_o        <= SPECIAL_NONE;
      page_key_valid_o <= 1'b0;
      nav_valid_o      <= 1'b0;
      nav_o            <= 3'd0;
      menu_up_o        <= 1'b0;
      menu_down_o      <= 1'b0;
      menu_page_up_o   <= 1'b0;
      menu_page_down_o <= 1'b0;
      menu_home_o      <= 1'b0;
      menu_end_o       <= 1'b0;
      menu_enter_o     <= 1'b0;
      menu_rescan_o    <= 1'b0;
      menu_cancel_o    <= 1'b0;
      raw_valid_o      <= 1'b0;

      // A lone ESC is a valid cancel key.  While a sequence is in flight the
      // timer is reset by every received byte; if the parser stalls in the
      // bare-ESC state it emits ESC/cancel instead of latching forever.
      if (esc_state_q == ST_NORMAL) begin
        esc_timer_q <= 32'd0;
      end else if (u_rx_valid) begin
        esc_timer_q <= 32'd0;
      end else if (esc_timer_q >= 32'(ESC_LIMIT)) begin
        esc_timer_q <= 32'd0;
        esc_state_q <= ST_NORMAL;
        if (esc_state_q == ST_ESC) begin
          special_o       <= SPECIAL_ESC;
          special_valid_o <= 1'b1;
          menu_cancel_o   <= 1'b1;
        end
      end else begin
        esc_timer_q <= esc_timer_q + 32'd1;
      end

      if (u_rx_valid) begin
        raw_valid_o <= 1'b1;

        // A bad stop bit is reported on frame_error_o; do not turn the byte
        // into a terminal key event.
        if (!u_rx_frame_error) begin
          case (esc_state_q)
            ST_NORMAL: begin
              if (u_rx_data == 8'h1B) begin
                esc_state_q <= ST_ESC;
              end else if ((u_rx_data == 8'h0D) ||
                           (u_rx_data == 8'h0A)) begin
                special_o       <= SPECIAL_ENTER;
                special_valid_o <= 1'b1;
                menu_enter_o    <= 1'b1;
              end else if ((u_rx_data == 8'h08) ||
                           (u_rx_data == 8'h7F)) begin
                special_o       <= SPECIAL_BACKSPACE;
                special_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h09) begin
                special_o       <= SPECIAL_TAB;
                special_valid_o <= 1'b1;
              end else if ((u_rx_data >= 8'h20) &&
                           (u_rx_data <= 8'h7E)) begin
                char_o       <= u_rx_data;
                char_valid_o <= 1'b1;
                if ((u_rx_data == 8'h52) || (u_rx_data == 8'h72))
                  menu_rescan_o <= 1'b1;   // 'R' / 'r'
              end
            end

            ST_ESC: begin
              if (u_rx_data == 8'h4F) begin          // 'O' -> SS3
                esc_state_q <= ST_SS3;
              end else if (u_rx_data == 8'h5B) begin // '[' -> CSI
                esc_state_q <= ST_CSI;
                csi_num_q   <= 8'd0;
              end else begin
                // Bare ESC: report it, drop the following byte.  This is the
                // Alt-key/unrecognized form; a lone ESC is handled by the
                // timeout above.
                special_o       <= SPECIAL_ESC;
                special_valid_o <= 1'b1;
                menu_cancel_o   <= 1'b1;
                esc_state_q     <= ST_NORMAL;
              end
            end

            ST_SS3: begin
              esc_state_q <= ST_NORMAL;
              if (u_rx_data == 8'h50) begin          // 'P'
                special_o       <= SPECIAL_F1;
                special_valid_o <= 1'b1;
                page_sel_o      <= 2'd0;
                page_key_o      <= 2'd0;
                page_key_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h51) begin // 'Q'
                special_o       <= SPECIAL_F2;
                special_valid_o <= 1'b1;
                page_sel_o      <= 2'd1;
                page_key_o      <= 2'd1;
                page_key_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h52) begin // 'R'
                special_o       <= SPECIAL_F3;
                special_valid_o <= 1'b1;
                page_sel_o      <= 2'd2;
                page_key_o      <= 2'd2;
                page_key_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h48) begin // 'H' Home
                menu_home_o <= 1'b1;
                nav_o       <= NAV_HOME;
                nav_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h46) begin // 'F' End
                menu_end_o <= 1'b1;
              end else if (u_rx_data == 8'h53) begin // 'S' -> F4 (MENU)
                page_sel_o      <= 2'd3;
                page_key_o      <= 2'd3;
                page_key_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h41) begin // 'A' -> Up
                menu_up_o   <= 1'b1;
                nav_o       <= NAV_UP;
                nav_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h42) begin // 'B' -> Down
                menu_down_o <= 1'b1;
                nav_o       <= NAV_DOWN;
                nav_valid_o <= 1'b1;
              end
            end

            ST_CSI: begin
              if ((u_rx_data >= 8'h30) &&
                  (u_rx_data <= 8'h39)) begin
                if (csi_num_q < 8'd200)
                  csi_num_q <= (csi_num_q * 10) +
                               (u_rx_data - 8'h30);
              end else if (u_rx_data == 8'h3B) begin
                // ';' modifier separator: keep accumulating the first number.
              end else if (u_rx_data == 8'h41) begin
                // 'A' = up arrow.
                esc_state_q <= ST_NORMAL;
                menu_up_o   <= 1'b1;
                nav_o       <= NAV_UP;
                nav_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h42) begin
                // 'B' = down arrow.
                esc_state_q <= ST_NORMAL;
                menu_down_o <= 1'b1;
                nav_o       <= NAV_DOWN;
                nav_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h48) begin
                // 'H' = Home.
                esc_state_q <= ST_NORMAL;
                menu_home_o <= 1'b1;
                nav_o       <= NAV_HOME;
                nav_valid_o <= 1'b1;
              end else if (u_rx_data == 8'h46) begin
                // 'F' = End.
                esc_state_q <= ST_NORMAL;
                menu_end_o <= 1'b1;
              end else if (u_rx_data == 8'h7E) begin
                esc_state_q <= ST_NORMAL;
                if (csi_num_q == 8'd11) begin
                  special_o       <= SPECIAL_F1;
                  special_valid_o <= 1'b1;
                  page_sel_o      <= 2'd0;
                  page_key_o      <= 2'd0;
                  page_key_valid_o <= 1'b1;
                end else if (csi_num_q == 8'd12) begin
                  special_o       <= SPECIAL_F2;
                  special_valid_o <= 1'b1;
                  page_sel_o      <= 2'd1;
                  page_key_o      <= 2'd1;
                  page_key_valid_o <= 1'b1;
                end else if (csi_num_q == 8'd13) begin
                  special_o       <= SPECIAL_F3;
                  special_valid_o <= 1'b1;
                  page_sel_o      <= 2'd2;
                  page_key_o      <= 2'd2;
                  page_key_valid_o <= 1'b1;
                end else if (csi_num_q == 8'd14) begin
                  page_sel_o      <= 2'd3;
                  page_key_o      <= 2'd3;
                  page_key_valid_o <= 1'b1;
                end else if (csi_num_q == 8'd5) begin
                  menu_page_up_o <= 1'b1;
                  nav_o       <= NAV_PGUP;
                  nav_valid_o <= 1'b1;
                end else if (csi_num_q == 8'd6) begin
                  menu_page_down_o <= 1'b1;
                  nav_o       <= NAV_PGDN;
                  nav_valid_o <= 1'b1;
                end else if ((csi_num_q == 8'd1) || (csi_num_q == 8'd7)) begin
                  menu_home_o <= 1'b1;
                  nav_o       <= NAV_HOME;
                  nav_valid_o <= 1'b1;
                end else if ((csi_num_q == 8'd4) || (csi_num_q == 8'd8)) begin
                  menu_end_o <= 1'b1;
                end
              end else begin
                // Arrow/Home/End/etc. terminate the sequence.
                esc_state_q <= ST_NORMAL;
              end
            end

            default: esc_state_q <= ST_NORMAL;
          endcase
        end
      end
    end
  end

endmodule

`endif  // BESM6_UART_KEY_SV
