  // Shared status words.  Each word is selected once per formatter call and
  // then sliced, instead of duplicating a per-letter ternary at every column.
  function automatic logic [31:0] status_core_text(input logic mode);
    status_core_text = mode ? "PIPE" : "GOLD";
  endfunction

  function automatic logic [31:0] status_state_text(input logic halt,
                                                    input logic trap);
    if (trap)
      status_state_text = "TRAP";
    else if (halt)
      status_state_text = "HALT";
    else
      status_state_text = "RUN ";
  endfunction

  function automatic logic [31:0] status_page_text(input logic [1:0] p);
    case (p)
      2'd0: status_page_text = "ACPU";
      2'd1: status_page_text = "TERM";
      2'd2: status_page_text = "DBG ";
      default: status_page_text = "MENU";
    endcase
  endfunction

  function automatic logic [15:0] status_ok_text(input logic ok);
    status_ok_text = ok ? "OK" : "NO";
  endfunction

  // CPI hex field, shared by the status bar and the DEBUG page.
  function automatic logic [7:0] cpi_hex_char(input int start,
                                              input logic [6:0] col);
    cpi_hex_char = hex_at({48'd0, cpi_value}, start, 4, col);
  endfunction

  // Same narrow-index intent as oct_field_char: `STATUS_OCT_DIGITS` is a
  // constant, so off/loc/n stay small unsigned and the status formatter does
  // not build a 32-bit signed adder chain between the digit store and the
  // status RAM.
  function automatic logic [7:0] status_oct_field(input logic which,
                                                   input int start,
                                                   input logic [6:0] col);
    automatic logic [6:0] off, loc;
    automatic logic [5:0] lead;
    automatic logic [6:0] n;
    automatic logic [2:0] d;
    begin
      status_oct_field = SPACE;
      if (int'(col) >= start) begin
        off = 7'(int'(col) - start);
        lead = 6'(STATUS_OCT_DIGITS % 3);
        if (lead == 0)
          lead = 6'd3;
        if (off < lead) begin
          d = which ? cycles_digits_q[off] : retired_digits_q[off];
          status_oct_field = 8'h30 + {5'd0, d};
        end else begin
          loc = off - lead;
          if ((loc % 4) != 0) begin
            n = lead + 7'((loc / 4) * 3 + (loc % 4) - 1);
            if (n < 7'(STATUS_OCT_DIGITS)) begin
              d = which ? cycles_digits_q[n] : retired_digits_q[n];
              status_oct_field = 8'h30 + {5'd0, d};
            end
          end
        end
      end
    end
  endfunction

  function automatic logic [7:0] status_char(input logic [ROW_W-1:0] row,
                                             input logic [COL_W-1:0] col);
    automatic logic [7:0]  c;
    automatic logic [31:0] core_w, state_w;
    automatic logic [31:0] page_w;
    automatic logic [15:0] sd_w, fat_w;
    c = SPACE;

    core_w  = status_core_text(core_mode_i);
    state_w = status_state_text(halt_i, trap_i);
    page_w  = status_page_text(page_sel_i);
    sd_w    = status_ok_text(sd_ok_i);
    fat_w   = status_ok_text(fat_ok_i);

    if (row == ROW_W'(0)) begin
      // BESM-6  UP HH:MM:SS  RET <22 octal>  CPI(h) <4 hex>
      case (col)
        7'd0:  c = "B";
        7'd1:  c = "E";
        7'd2:  c = "S";
        7'd3:  c = "M";
        7'd4:  c = "-";
        7'd5:  c = "6";
        7'd7:  c = "U";
        7'd8:  c = "P";
        7'd10: c = 8'h30 + {4'd0, up_h10};
        7'd11: c = 8'h30 + {4'd0, up_h1};
        7'd12: c = ":";
        7'd13: c = 8'h30 + {4'd0, up_m10};
        7'd14: c = 8'h30 + {4'd0, up_m1};
        7'd15: c = ":";
        7'd16: c = 8'h30 + {4'd0, up_s10};
        7'd17: c = 8'h30 + {4'd0, up_s1};
        7'd19: c = "R";
        7'd20: c = "E";
        7'd21: c = "T";
        7'd53: c = "C";
        7'd54: c = "P";
        7'd55: c = "I";
        7'd56: c = "(";
        7'd57: c = "h";
        7'd58: c = ")";
        default: begin
          if (col >= 7'd23 && col <= 7'd51)
            c = status_oct_field(1'b0, 23, col);
          else if (col >= 7'd60 && col <= 7'd63)
            c = cpi_hex_char(60, col);
        end
      endcase
    end else if (row == ROW_W'(1)) begin
      // CORE PIPE  SD OK  FAT OK  RUN   PAGE 0 ACPU  CYC <22 octal>
      case (col)
        7'd0: c = "C";
        7'd1: c = "O";
        7'd2: c = "R";
        7'd3: c = "E";
        7'd5: c = core_w[31:24];
        7'd6: c = core_w[23:16];
        7'd7: c = core_w[15:8];
        7'd8: c = core_w[7:0];
        7'd10: c = "S";
        7'd11: c = "D";
        7'd13: c = sd_w[15:8];
        7'd14: c = sd_w[7:0];
        7'd16: c = "F";
        7'd17: c = "A";
        7'd18: c = "T";
        7'd20: c = fat_w[15:8];
        7'd21: c = fat_w[7:0];
        7'd23: c = state_w[31:24];
        7'd24: c = state_w[23:16];
        7'd25: c = state_w[15:8];
        7'd26: c = state_w[7:0];
        7'd28: c = "P";
        7'd29: c = "A";
        7'd30: c = "G";
        7'd31: c = "E";
        7'd33: c = 8'h30 + {6'd0, page_sel_i};
        7'd35: c = page_w[31:24];
        7'd36: c = page_w[23:16];
        7'd37: c = page_w[15:8];
        7'd38: c = page_w[7:0];
        7'd40: c = "C";
        7'd41: c = "Y";
        7'd42: c = "C";
        default: begin
          if (col >= 7'd44 && col <= 7'd72)
            c = status_oct_field(1'b1, 44, col);
          else
            c = SPACE;
        end
      endcase
    end

    status_char = c;
  endfunction
