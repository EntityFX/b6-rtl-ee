// Keyboard and terminal input front-end.
//
// This block owns the three input sources (board keys, PS/2 and UART) and the
// SoC-domain combiner.  ENABLE=0 removes every input submodule and ties all
// guest-visible outputs to their idle value, so a video-only or headless
// profile never pays for the input logic.
`ifndef BESM6_INPUT_FRONTEND_SV
`define BESM6_INPUT_FRONTEND_SV

module besm6_input_frontend #(
  parameter bit ENABLE       = 1'b1,
  parameter int CLK_HZ       = 33_000_000,
  parameter int UART_BAUD    = 115200,
  parameter int UART_DIV_W   = 16,
  parameter int KEY_DEBOUNCE = 330_000
) (
  input  logic       clk,
  input  logic       rst,
  input  logic [2:0] key_i,
  input  logic       ps2_clk_i,
  input  logic       ps2_data_i,
  input  logic       uart_rx_i,

  output logic [1:0] page_sel_o,
  output logic [7:0] term_char_o,
  output logic       term_we_o,
  output logic [2:0] nav_o,
  output logic       nav_valid_o,
  output logic [7:0] mem_key_o,
  output logic       mem_key_valid_o,
  output logic       mem_view_o,
  output logic       menu_up_o,
  output logic       menu_down_o,
  output logic       menu_page_up_o,
  output logic       menu_page_down_o,
  output logic       menu_home_o,
  output logic       menu_end_o,
  output logic       menu_enter_o,
  output logic       menu_rescan_o,
  output logic       menu_cancel_o,

  // XOR of otherwise-unused diagnostic bits; keeps RTL lint quiet without
  // exposing the internal front-end state.
  output logic       unused_o
);

  generate
    if (ENABLE) begin : g_input
      logic [1:0] ui_page;
      logic [2:0] ui_key_pressed;
      logic       ui_reset_req;

      besm6_ui_keys #(
        .DEBOUNCE_CYCLES(KEY_DEBOUNCE),
        .ACTIVE_LOW    (1'b1)
      ) u_ui_keys (
        .clk          (clk),
        .rst          (rst),
        .key_i        (key_i),
        .reset_key_i  (1'b1),
        .page_sel_o   (ui_page),
        .key_pressed_o(ui_key_pressed),
        .reset_req_o  (ui_reset_req)
      );

      logic       ps2_key_valid;
      logic [7:0] ps2_key_code;
      logic       ps2_key_ext;
      logic       ps2_key_release;
      logic       ps2_frame_error;

      besm6_ps2_rx #(
        .FILTER_CYCLES(2)
      ) u_ps2_rx (
        .clk          (clk),
        .rst          (rst),
        .ps2_clk_i    (ps2_clk_i),
        .ps2_data_i   (ps2_data_i),
        .key_valid_o  (ps2_key_valid),
        .key_code_o   (ps2_key_code),
        .key_ext_o    (ps2_key_ext),
        .key_release_o(ps2_key_release),
        .frame_error_o(ps2_frame_error)
      );

      logic [1:0] uart_page;
      logic [1:0] uart_page_key;
      logic       uart_page_key_valid;
      logic [2:0] uart_nav;
      logic       uart_nav_valid;
      logic [7:0] uart_char;
      logic       uart_char_valid;
      logic [2:0] uart_special;
      logic       uart_special_valid;
      logic       uart_menu_up;
      logic       uart_menu_down;
      logic       uart_menu_page_up;
      logic       uart_menu_page_down;
      logic       uart_menu_home;
      logic       uart_menu_end;
      logic       uart_menu_enter;
      logic       uart_menu_rescan;
      logic       uart_menu_cancel;
      logic [7:0] uart_raw;
      logic       uart_raw_valid;
      logic       uart_frame_error;

      besm6_uart_key #(
        .CLK_HZ(CLK_HZ),
        .BAUD  (UART_BAUD),
        .DIV_W (UART_DIV_W)
      ) u_uart_key (
        .clk            (clk),
        .rst            (rst),
        .uart_rx_i      (uart_rx_i),
        .page_sel_o     (uart_page),
        .page_key_o     (uart_page_key),
        .page_key_valid_o(uart_page_key_valid),
        .nav_o          (uart_nav),
        .nav_valid_o    (uart_nav_valid),
        .char_o         (uart_char),
        .char_valid_o   (uart_char_valid),
        .special_o      (uart_special),
        .special_valid_o(uart_special_valid),
        .menu_up_o      (uart_menu_up),
        .menu_down_o    (uart_menu_down),
        .menu_page_up_o (uart_menu_page_up),
        .menu_page_down_o(uart_menu_page_down),
        .menu_home_o    (uart_menu_home),
        .menu_end_o     (uart_menu_end),
        .menu_enter_o   (uart_menu_enter),
        .menu_rescan_o  (uart_menu_rescan),
        .menu_cancel_o  (uart_menu_cancel),
        .raw_o          (uart_raw),
        .raw_valid_o    (uart_raw_valid),
        .frame_error_o  (uart_frame_error)
      );

      besm6_tang_input u_input (
        .clk              (clk),
        .rst              (rst),
        .uart_page_key    (uart_page_key),
        .uart_page_key_valid(uart_page_key_valid),
        .uart_nav         (uart_nav),
        .uart_nav_valid   (uart_nav_valid),
        .uart_special     (uart_special),
        .uart_special_valid(uart_special_valid),
        .uart_char        (uart_char),
        .uart_char_valid  (uart_char_valid),
        .uart_menu_up       (uart_menu_up),
        .uart_menu_down     (uart_menu_down),
        .uart_menu_page_up  (uart_menu_page_up),
        .uart_menu_page_down(uart_menu_page_down),
        .uart_menu_home     (uart_menu_home),
        .uart_menu_end      (uart_menu_end),
        .uart_menu_enter    (uart_menu_enter),
        .uart_menu_rescan   (uart_menu_rescan),
        .uart_menu_cancel   (uart_menu_cancel),
        .ps2_key_valid    (ps2_key_valid),
        .ps2_key_code     (ps2_key_code),
        .ps2_key_ext      (ps2_key_ext),
        .ps2_key_release  (ps2_key_release),
        .ui_key_pressed   (ui_key_pressed),
        .page_sel_o       (page_sel_o),
        .term_char_o      (term_char_o),
        .term_we_o        (term_we_o),
        .menu_up_o        (menu_up_o),
        .menu_down_o      (menu_down_o),
        .menu_page_up_o   (menu_page_up_o),
        .menu_page_down_o (menu_page_down_o),
        .menu_home_o      (menu_home_o),
        .menu_end_o       (menu_end_o),
        .menu_enter_o     (menu_enter_o),
        .menu_rescan_o    (menu_rescan_o),
        .menu_cancel_o    (menu_cancel_o),
        .nav_o            (nav_o),
        .nav_valid_o      (nav_valid_o),
        .mem_key_o        (mem_key_o),
        .mem_key_valid_o  (mem_key_valid_o),
        .mem_view_o       (mem_view_o)
      );

      assign unused_o = ui_page[0] ^ ui_page[1] ^ ui_reset_req ^
                        uart_page[0] ^ uart_page[1] ^
                        uart_raw[0] ^ uart_raw_valid ^ uart_frame_error ^
                        ps2_frame_error;
    end else begin : g_no_input
      assign page_sel_o     = 2'd0;
      assign term_char_o    = 8'd0;
      assign term_we_o      = 1'b0;
      assign nav_o          = 3'd0;
      assign nav_valid_o    = 1'b0;
      assign mem_key_o      = 8'd0;
      assign mem_key_valid_o= 1'b0;
      assign mem_view_o     = 1'b0;
      assign menu_up_o      = 1'b0;
      assign menu_down_o    = 1'b0;
      assign menu_page_up_o = 1'b0;
      assign menu_page_down_o = 1'b0;
      assign menu_home_o    = 1'b0;
      assign menu_end_o     = 1'b0;
      assign menu_enter_o   = 1'b0;
      assign menu_rescan_o  = 1'b0;
      assign menu_cancel_o  = 1'b0;
      assign unused_o       = 1'b0;
    end
  endgenerate

endmodule

`endif  // BESM6_INPUT_FRONTEND_SV
