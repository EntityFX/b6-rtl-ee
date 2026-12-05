// besm6_tang_input -- SoC-domain keyboard event combiner for the Tang UI.
//
// Keeps the PS/2 ASCII/function-key decode, the unified page register and the
// terminal-character arbitration out of the video glue module.  All ports are
// synchronous to clk (the SoC domain); the raw PS/2 and UART receivers are
// instantiated by the caller.
`ifndef BESM6_TANG_INPUT_SV
`define BESM6_TANG_INPUT_SV

module besm6_tang_input (
  input  logic       clk,
  input  logic       rst,

  // UART terminal key events (besm6_uart_key).
  input  logic [1:0] uart_page_key,
  input  logic       uart_page_key_valid,
  input  logic [2:0] uart_nav,
  input  logic       uart_nav_valid,
  input  logic [2:0] uart_special,
  input  logic       uart_special_valid,
  input  logic [7:0] uart_char,
  input  logic       uart_char_valid,
  input  logic       uart_menu_up,
  input  logic       uart_menu_down,
  input  logic       uart_menu_page_up,
  input  logic       uart_menu_page_down,
  input  logic       uart_menu_home,
  input  logic       uart_menu_end,
  input  logic       uart_menu_enter,
  input  logic       uart_menu_rescan,
  input  logic       uart_menu_cancel,

  // PS/2 set-2 events (besm6_ps2_rx).
  input  logic       ps2_key_valid,
  input  logic [7:0] ps2_key_code,
  input  logic       ps2_key_ext,
  input  logic       ps2_key_release,

  // Three debounced Dock keys.
  input  logic [2:0] ui_key_pressed,

  // Unified outputs.
  output logic [1:0] page_sel_o,
  output logic [7:0] term_char_o,
  output logic       term_we_o,
  // Clean one-cycle file-menu events.  UART pulses come from besm6_uart_key;
  // PS/2 set-2 E0 75 (up), E0 72 (down), 5A (Enter), R/r and 76 (Esc) are
  // decoded here.  The loader ORs these with its own UART decoder.
  output logic       menu_up_o,
  output logic       menu_down_o,
  output logic       menu_page_up_o,
  output logic       menu_page_down_o,
  output logic       menu_home_o,
  output logic       menu_end_o,
  output logic       menu_enter_o,
  output logic       menu_rescan_o,
  output logic       menu_cancel_o,

  // Memory-page navigation (up/down/page/home) and jump/refresh keys.
  output logic [2:0] nav_o,
  output logic       nav_valid_o,
  output logic [7:0] mem_key_o,
  output logic       mem_key_valid_o,
  // DEBUG sub-view: 0 = registers, 1 = MEMORY dump (M toggles on page 2).
  output logic       mem_view_o
);
  // PS/2 set-2 makes for F1..F4: F1=0x05, F2=0x06, F3=0x04, F4=0x0B.
  logic       ps2_fkey_valid;
  logic [1:0] ps2_fkey_page;
  assign ps2_fkey_valid = ps2_key_valid && !ps2_key_release &&
                          !ps2_key_ext;
  always_comb begin
    ps2_fkey_page = 2'd0;
    case (ps2_key_code)
      8'h05:   ps2_fkey_page = 2'd0;  // F1
      8'h06:   ps2_fkey_page = 2'd1;  // F2
      8'h04:   ps2_fkey_page = 2'd2;  // F3
      8'h0B:   ps2_fkey_page = 2'd3;  // F4 -> MEMORY
      default: ps2_fkey_page = 2'd0;
    endcase
  end

  // PS/2 extended cursor/navigation keys (E0-prefixed make codes).
  logic       ps2_nav_valid;
  logic [2:0] ps2_nav;
  always_comb begin
    ps2_nav_valid = 1'b0;
    ps2_nav = 3'd0;
    if (ps2_key_valid && ps2_key_ext && !ps2_key_release) begin
      case (ps2_key_code)
        8'h75: begin ps2_nav_valid = 1'b1; ps2_nav = 3'd1; end // Up
        8'h72: begin ps2_nav_valid = 1'b1; ps2_nav = 3'd2; end // Down
        8'h7D: begin ps2_nav_valid = 1'b1; ps2_nav = 3'd3; end // Page Up
        8'h7A: begin ps2_nav_valid = 1'b1; ps2_nav = 3'd4; end // Page Down
        8'h6C: begin ps2_nav_valid = 1'b1; ps2_nav = 3'd5; end // Home
        default: ;
      endcase
    end
  end

  function automatic logic is_mem_key(input logic [7:0] c);
    is_mem_key = (c == "P") || (c == "p") ||
                 (c == "E") || (c == "e") ||
                 (c == "N") || (c == "n") ||
                 (c == "R") || (c == "r");
  endfunction

  function automatic logic is_mem_toggle(input logic [7:0] c);
    is_mem_toggle = (c == "M") || (c == "m");
  endfunction

  // Shift state for the convenience ASCII table.
  logic ps2_shift_q;

  // US set-2 make code -> ASCII.  Returns 0 for keys this table does not map.
  function automatic logic [7:0] ps2_ascii(input logic [7:0] code,
                                            input logic       shift);
    logic [7:0] c;
    c = 8'h00;
    case (code)
      8'h1C: c = shift ? "A" : "a";
      8'h32: c = shift ? "B" : "b";
      8'h21: c = shift ? "C" : "c";
      8'h23: c = shift ? "D" : "d";
      8'h24: c = shift ? "E" : "e";
      8'h2B: c = shift ? "F" : "f";
      8'h34: c = shift ? "G" : "g";
      8'h33: c = shift ? "H" : "h";
      8'h43: c = shift ? "I" : "i";
      8'h3B: c = shift ? "J" : "j";
      8'h42: c = shift ? "K" : "k";
      8'h4B: c = shift ? "L" : "l";
      8'h3A: c = shift ? "M" : "m";
      8'h31: c = shift ? "N" : "n";
      8'h44: c = shift ? "O" : "o";
      8'h4D: c = shift ? "P" : "p";
      8'h15: c = shift ? "Q" : "q";
      8'h2D: c = shift ? "R" : "r";
      8'h1B: c = shift ? "S" : "s";
      8'h2C: c = shift ? "T" : "t";
      8'h3C: c = shift ? "U" : "u";
      8'h2A: c = shift ? "V" : "v";
      8'h1D: c = shift ? "W" : "w";
      8'h22: c = shift ? "X" : "x";
      8'h35: c = shift ? "Y" : "y";
      8'h1A: c = shift ? "Z" : "z";
      8'h16: c = shift ? "!" : "1";
      8'h1E: c = shift ? "@" : "2";
      8'h26: c = shift ? "#" : "3";
      8'h25: c = shift ? "$" : "4";
      8'h2E: c = shift ? "%" : "5";
      8'h36: c = shift ? "^" : "6";
      8'h3D: c = shift ? "&" : "7";
      8'h3E: c = shift ? "*" : "8";
      8'h46: c = shift ? "(" : "9";
      8'h45: c = shift ? ")" : "0";
      8'h29: c = " ";
      8'h5A: c = 8'h0D;               // Enter
      8'h66: c = 8'h08;               // Backspace
      8'h0D: c = 8'h09;               // Tab
      8'h76: c = 8'h1B;               // Esc
      8'h4E: c = shift ? "_" : "-";
      8'h55: c = shift ? "+" : "=";
      8'h54: c = shift ? "{" : "[";
      8'h5B: c = shift ? "}" : "]";
      8'h5D: c = shift ? "|" : "\\";
      8'h4C: c = shift ? ":" : ";";
      8'h52: c = shift ? "\"" : "'";
      8'h41: c = shift ? "<" : ",";
      8'h49: c = shift ? ">" : ".";
      8'h4A: c = shift ? "?" : "/";
      8'h0E: c = shift ? "~" : "`";
      default: c = 8'h00;
    endcase
    ps2_ascii = c;
  endfunction

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      ps2_shift_q <= 1'b0;
    else if (ps2_key_valid && !ps2_key_ext) begin
      if ((ps2_key_code == 8'h12) || (ps2_key_code == 8'h59))
        ps2_shift_q <= !ps2_key_release;
    end
  end

  logic       ps2_char_valid;
  logic [7:0] ps2_char;
  always_comb begin
    ps2_char       = ps2_ascii(ps2_key_code, ps2_shift_q);
    ps2_char_valid = ps2_key_valid && !ps2_key_release && !ps2_key_ext &&
                     (ps2_char != 8'h00);
  end

  // PS/2 set-2 file-menu keys.  Arrows are the extended E0 75 / E0 72 make
  // codes; Enter is 5A; R/r and Esc ride the existing ASCII decode.  Release
  // events and auto-repeat are debounced by the keyboard; a break code only
  // clears the shift latch and never fires a menu pulse.
  logic ps2_menu_up;
  logic ps2_menu_down;
  logic ps2_menu_page_up;
  logic ps2_menu_page_down;
  logic ps2_menu_home;
  logic ps2_menu_end;
  logic ps2_menu_enter;
  logic ps2_menu_rescan;
  logic ps2_menu_cancel;

  always_comb begin
    ps2_menu_up     = ps2_key_valid && !ps2_key_release && ps2_key_ext &&
                      (ps2_key_code == 8'h75);
    ps2_menu_down   = ps2_key_valid && !ps2_key_release && ps2_key_ext &&
                      (ps2_key_code == 8'h72);
    // Set-2 extended Page Up/Down/Home/End make codes.
    ps2_menu_page_up   = ps2_key_valid && !ps2_key_release && ps2_key_ext &&
                         (ps2_key_code == 8'h7D);
    ps2_menu_page_down = ps2_key_valid && !ps2_key_release && ps2_key_ext &&
                         (ps2_key_code == 8'h7A);
    ps2_menu_home      = ps2_key_valid && !ps2_key_release && ps2_key_ext &&
                         (ps2_key_code == 8'h6C);
    ps2_menu_end       = ps2_key_valid && !ps2_key_release && ps2_key_ext &&
                         (ps2_key_code == 8'h69);
    ps2_menu_enter  = ps2_key_valid && !ps2_key_release && !ps2_key_ext &&
                      (ps2_key_code == 8'h5A);
    ps2_menu_rescan = ps2_char_valid &&
                      ((ps2_char == "R") || (ps2_char == "r"));
    ps2_menu_cancel = ps2_char_valid && (ps2_char == 8'h1B);
  end

  // ---------------------------------------------------------------------
  // Unified page selection.  UART F1..F4 has priority, then PS/2 F1..F4,
  // then the Dock keys (next / previous / home).  Page 3 is MENU; the
  // MEMORY dump is the DEBUG page's mem_view sub-view.
  // ---------------------------------------------------------------------
  logic [1:0] page_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      page_q <= 2'd0;
    end else if (uart_page_key_valid) begin
      page_q <= uart_page_key;             // F1->0, F2->1, F3->2, F4->3
    end else if (ps2_fkey_valid &&
                 ((ps2_key_code == 8'h05) || (ps2_key_code == 8'h06) ||
                  (ps2_key_code == 8'h04) || (ps2_key_code == 8'h0B))) begin
      page_q <= ps2_fkey_page;
    end else if (ui_key_pressed[0]) begin
      page_q <= (page_q == 2'd3) ? 2'd0 : (page_q + 2'd1);
    end else if (ui_key_pressed[1]) begin
      page_q <= (page_q == 2'd0) ? 2'd3 : (page_q - 2'd1);
    end else if (ui_key_pressed[2]) begin
      page_q <= 2'd0;
    end
  end

  assign page_sel_o = page_q;

  // DEBUG sub-view.  M toggles registers/MEMORY on page 2 only.  The
  // arrow-menu integration owns page 3; MEMORY is not a top-level page.
  logic mem_view_q;
  logic mem_view_toggle;
  always_comb begin
    mem_view_toggle = 1'b0;
    if (page_q == 2'd2) begin
      if (uart_char_valid && is_mem_toggle(uart_char))
        mem_view_toggle = 1'b1;
      else if (ps2_char_valid && is_mem_toggle(ps2_char))
        mem_view_toggle = 1'b1;
    end
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      mem_view_q <= 1'b0;
    else if (mem_view_toggle)
      mem_view_q <= ~mem_view_q;
  end

  assign mem_view_o = mem_view_q;

  // Navigation has UART priority, then PS/2.  The debug-memory engine only
  // acts on these when page 2 and the MEMORY sub-view are selected.
  always_comb begin
    nav_valid_o = uart_nav_valid;
    nav_o       = uart_nav;
    if (!uart_nav_valid && ps2_nav_valid) begin
      nav_valid_o = 1'b1;
      nav_o       = ps2_nav;
    end
  end

  // ---------------------------------------------------------------------
  // Terminal character stream (UART and PS/2).  UART has priority over PS/2
  // in the rare cycle where both produce a byte.  On the DEBUG page M toggles
  // registers/MEMORY; in the MEMORY sub-view P/E/N/R are consumed as commands
  // instead of being typed into the terminal page.
  // ---------------------------------------------------------------------
  always_comb begin
    term_we_o       = 1'b0;
    term_char_o     = 8'h00;
    mem_key_o       = 8'h00;
    mem_key_valid_o = 1'b0;
    if (uart_char_valid) begin
      if ((page_q == 2'd2) && is_mem_toggle(uart_char)) begin
        // consumed by the mem_view toggle
      end else if ((page_q == 2'd2) && mem_view_q && is_mem_key(uart_char)) begin
        mem_key_o       = uart_char;
        mem_key_valid_o = 1'b1;
      end else begin
        term_we_o   = 1'b1;
        term_char_o = uart_char;
      end
    end else if (uart_special_valid &&
                 ((uart_special == 3'd1) || (uart_special == 3'd2) ||
                  (uart_special == 3'd4))) begin
      term_we_o   = 1'b1;
      term_char_o = (uart_special == 3'd1) ? 8'h0D :
                    (uart_special == 3'd2) ? 8'h08 : 8'h09;
    end else if (ps2_char_valid) begin
      if ((page_q == 2'd2) && is_mem_toggle(ps2_char)) begin
        // consumed by the mem_view toggle
      end else if ((page_q == 2'd2) && mem_view_q && is_mem_key(ps2_char)) begin
        mem_key_o       = ps2_char;
        mem_key_valid_o = 1'b1;
      end else begin
        term_we_o   = 1'b1;
        term_char_o = ps2_char;
      end
    end
  end

  // UART and PS/2 are independent receivers, so a simultaneous event is
  // legitimate; the pulse is a single-cycle OR of the two sources.
  assign menu_up_o       = uart_menu_up       | ps2_menu_up;
  assign menu_down_o     = uart_menu_down     | ps2_menu_down;
  assign menu_page_up_o  = uart_menu_page_up  | ps2_menu_page_up;
  assign menu_page_down_o= uart_menu_page_down| ps2_menu_page_down;
  assign menu_home_o     = uart_menu_home     | ps2_menu_home;
  assign menu_end_o      = uart_menu_end      | ps2_menu_end;
  assign menu_enter_o    = uart_menu_enter    | ps2_menu_enter;
  assign menu_rescan_o   = uart_menu_rescan   | ps2_menu_rescan;
  assign menu_cancel_o   = uart_menu_cancel   | ps2_menu_cancel;

endmodule

`endif  // BESM6_TANG_INPUT_SV
